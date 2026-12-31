from __future__ import annotations

import ctypes
import sys
import threading
from pathlib import Path

import pyperclip
from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .. import APP_NAME
from ..asr.manager import ASRManager
from ..audio import AudioRecorder, CrashTracker, LogDedup, MicLevelTester, is_no_mic_error, resolve_input_device
from ..clipboard import copy_and_optionally_paste
from ..config import (
    DATA_DIR,
    MODELS_DIR,
    TMP_DIR,
    AppSettings,
    DictionaryRule,
    ModeConfig,
    Preset,
    load_dictionary,
    load_presets,
    load_settings,
    save_dictionary,
    save_presets,
    save_settings,
)
from ..dictionary import hotwords_from_rules
from ..hotkey import GlobalHotkeyManager
from ..live_preview import LivePreviewWorker, is_preview_fresh_enough
from ..llm_server import LLMServerManager, ServerStatus
from ..local_api import LocalAPIServer
from ..logging_utils import append_error_trace
from ..model_downloader import apply_downloaded_models_to_settings, has_any_asr_model
from ..pipeline import DictationPipeline
from ..sound_fx import play_start_sound, play_stop_sound
from ..storage import HistoryEntry, HistoryStore
from ..stream_pipeline import ChunkedStreamSession
from ..subtitles import process_media_file
from .main_window import MainWindow
from .model_wizard import ModelManagerDialog
from .overlay import FloatingOverlay
from .single_instance import SingleInstanceGuard
from .theme import build_qss, load_bundled_fonts, normalize_color_scheme


def _set_windows_app_id() -> None:
    """Assign an explicit AppUserModelID so Windows taskbar shows VoiceBridge's icon, not Python's."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VoiceBridge.Desktop.App")
    except Exception:
        pass


def _load_app_icon() -> QIcon:
    assets_dir = Path(__file__).resolve().parent.parent / "assets"
    for name in ("icon.ico", "icon.png"):
        p = assets_dir / name
        if p.exists():
            icon = QIcon(str(p))
            if not icon.isNull():
                return icon
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#ff922b"))
    p.setPen(QColor("#ffe8bf"))
    p.drawRoundedRect(4, 4, 56, 56, 16, 16)
    p.setBrush(QColor("#fffdf9"))
    p.setPen(Qt.PenStyle.NoPen)
    bars = [(18, 22, 6, 20), (29, 14, 6, 36), (40, 24, 6, 16)]
    for x, y, w, h in bars:
        p.drawRoundedRect(x, y, w, h, 3, 3)
    p.end()
    return QIcon(pix)


class _Bridge(QObject):
    """Thread-safe signal bridge from background threads to the Qt UI thread."""

    hotkey_fired = Signal()
    mic_level = Signal(float)
    mic_test_level = Signal(float)
    server_status = Signal(object)  # ServerStatus
    dictation_state = Signal(str, str)  # state, message
    dictation_done = Signal(object, bool, float)  # HistoryEntry, auto_pasted, elapsed_sec
    live_preview = Signal(str, str)
    files_log = Signal(str)
    files_progress = Signal(int, bool)
    history_changed = Signal()


class VoiceBridgeController:
    def __init__(self, app: QApplication) -> None:
        self.app = app
        self.app.setQuitOnLastWindowClosed(False)
        load_bundled_fonts()

        self.settings = load_settings()
        self.app.setStyleSheet(build_qss(self.settings.theme, self.settings.color_scheme))
        self.presets = load_presets()
        self.rules = load_dictionary()
        self.history = HistoryStore()
        self.llm = LLMServerManager(self.settings)
        self.asr = ASRManager(self.settings)
        self.recorder = AudioRecorder()
        self.mic_tester = MicLevelTester()
        self.mic_crash = CrashTracker(DATA_DIR / "mic_crash.json", threshold=2)
        self.mic_log = LogDedup()
        self.pipeline = DictationPipeline(self.asr, self.llm, self.history)
        self.local_api: LocalAPIServer | None = None
        self.bridge = _Bridge()
        self._busy_dictation = False
        self._busy_files = False
        self._last_text = ""
        self._preview_worker: LivePreviewWorker | None = None
        self._stream_session: ChunkedStreamSession | None = None

        self.icon = _load_app_icon()
        self.app.setWindowIcon(self.icon)

        self.window = MainWindow(self.settings, self.presets, self.rules)
        self.window.setWindowIcon(self.icon)
        self.window.set_server_backend_label(self.llm.backend_label())
        self.window.set_asr_capabilities(self.asr.supports_forced_language())

        self.overlay = FloatingOverlay()
        self.overlay.apply_theme(self.settings.theme, self.settings.color_scheme)
        self.overlay.set_mode(self.settings.current_mode())

        self.tray = QSystemTrayIcon(self.icon, self.app)
        self.tray.setToolTip(APP_NAME)
        self._build_tray_menu()
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        self.hotkey = GlobalHotkeyManager(on_trigger=self.bridge.hotkey_fired.emit)

        # Debounced pre-warm timer for CPU <-> GPU switches (cancels if user flips back within 2.5s)
        self._gpu_prewarm_timer = QTimer(self.app)
        self._gpu_prewarm_timer.setSingleShot(True)
        self._gpu_prewarm_timer.timeout.connect(self._on_gpu_prewarm_timeout)

        self._connect_signals()
        self.window.sync_history(self.history.list_entries())

        if self.settings.show_overlay:
            self.overlay.show()
        if not self.settings.start_minimized:
            self.window.show()

        self._apply_hotkey()
        self._startup_check_server()
        self._sync_local_api(self.settings)
        self._sync_asr_hotwords()
        if not has_any_asr_model(self.settings):
            QTimer.singleShot(450, lambda: self.open_model_manager(first_run=True))
        else:
            # Pre-warm fast ASR model quietly in background ~1s after launch so the 1st phrase is instant
            QTimer.singleShot(1000, self._warmup_asr_async)

    def _build_tray_menu(self) -> None:
        menu = QMenu()
        menu.addAction("Открыть окно", self.show_main)
        menu.addAction("Показать / скрыть оверлей", self.toggle_overlay)
        menu.addAction("Старт / Стоп записи", self.toggle_record)
        menu.addAction("Вставить последнее", self.insert_last)
        menu.addSeparator()
        menu.addAction("Выход (полностью)", self.quit_app)
        self.tray.setContextMenu(menu)

    def _connect_signals(self) -> None:
        self.bridge.hotkey_fired.connect(self.toggle_record)
        self.bridge.mic_level.connect(self.overlay.set_level)
        self.bridge.mic_test_level.connect(self.window.set_mic_test_level)
        self.bridge.server_status.connect(self._on_server_status)
        self.bridge.dictation_state.connect(self._on_dictation_state)
        self.bridge.dictation_done.connect(self._on_dictation_done)
        self.bridge.live_preview.connect(self._on_live_preview)
        self.bridge.files_log.connect(self.window.append_files_log)
        self.bridge.files_progress.connect(self.window.set_files_progress)
        self.bridge.history_changed.connect(
            lambda: self.window.sync_history(self.history.list_entries())
        )

        self.overlay.toggle_record.connect(self.toggle_record)
        self.overlay.mode_changed.connect(self.update_mode)
        self.overlay.open_main.connect(self.show_main)
        self.overlay.copy_last.connect(self._copy_last)
        self.overlay.hide_requested.connect(self.overlay.hide)
        self.overlay.quit_requested.connect(self.quit_app)

        self.window.toggle_record.connect(self.toggle_record)
        self.window.server_check_requested.connect(self.check_server_async)
        self.window.server_start_requested.connect(self.start_server_async)
        self.window.server_stop_requested.connect(self.stop_server_async)
        self.window.mode_changed.connect(self.update_mode)
        self.window.theme_changed.connect(self.set_theme)
        self.window.color_scheme_changed.connect(self.set_color_scheme)
        self.window.nav_layout_changed.connect(self.set_nav_layout)
        self.window.compute_mode_changed.connect(self.set_compute_mode)
        self.window.settings_saved.connect(self._on_settings_saved)
        self.window.presets_saved.connect(self._on_presets_saved)
        self.window.dictionary_saved.connect(self._on_dictionary_saved)
        self.window.history_rerun_requested.connect(self._rerun_history_async)
        self.window.history_delete_requested.connect(self._delete_history)
        self.window.history_clear_requested.connect(self._clear_history)
        self.window.files_start_requested.connect(self._process_files_async)
        self.window.copy_text_requested.connect(self._copy_text)
        self.window.mic_test_toggled.connect(self.toggle_mic_test)
        self.window.hotkey_capture_toggled.connect(self._on_hotkey_capture_toggled)
        self.window.model_manager_requested.connect(lambda: self.open_model_manager(first_run=False))

    def _on_hotkey_capture_toggled(self, capturing: bool) -> None:
        if capturing:
            self.hotkey.stop()
        else:
            self._apply_hotkey()

    def open_model_manager(self, *, first_run: bool = False) -> None:
        def _release_before_delete(spec) -> None:
            if spec.category == "asr":
                self.asr.close_all()
            elif spec.category == "translator" and self.llm.we_started:
                self.llm.shutdown_if_owned()

        dlg = ModelManagerDialog(
            models_dir=MODELS_DIR,
            theme=self.settings.theme,
            color_scheme=self.settings.color_scheme,
            first_run=first_run,
            on_before_delete=_release_before_delete,
            parent=self.window,
        )
        dlg.exec()
        if dlg.downloaded_ids or dlg.deleted_ids:
            updated = apply_downloaded_models_to_settings(
                self.settings,
                MODELS_DIR,
                newly_downloaded_ids=set(dlg.downloaded_ids),
            )
            self.settings = updated
            save_settings(updated)
            self.asr.update_settings(updated)
            self.llm.update_settings(updated)
            self.window.set_asr_capabilities(self.asr.supports_forced_language())
            self.window.sync_settings(updated)
            if has_any_asr_model(updated):
                self._warmup_asr_async()
            self.check_server_async()

    def _find_preset(self, pid: str) -> Preset:
        for p in self.presets:
            if p.id == pid:
                return p
        return self.presets[0]

    def _startup_check_server(self) -> None:
        if self.settings.llm_auto_start and self.settings.translate_enabled:
            self.start_server_async()
        else:
            self.check_server_async()

    def _warmup_asr_async(self) -> None:
        def job() -> None:
            try:
                self.asr.warmup(language=self.settings.source_lang)
            except Exception:
                pass

        threading.Thread(target=job, daemon=True).start()

    def _on_gpu_prewarm_timeout(self) -> None:
        """Start/restart translator on Vulkan GPU only if user kept GPU + Translate selected."""
        if self.settings.llm_backend != "vulkan" or not self.settings.translate_enabled:
            return
        if self.llm.we_started:
            def restart() -> None:
                self.llm.shutdown_if_owned()
                st = self.llm.ensure_started(on_status=self.bridge.server_status.emit)
                self.bridge.server_status.emit(st)

            threading.Thread(target=restart, daemon=True).start()
        elif self.settings.llm_auto_start:
            self.start_server_async()

    def check_server_async(self) -> None:
        def job() -> None:
            st = self.llm.refresh_status()
            self.bridge.server_status.emit(st)

        threading.Thread(target=job, daemon=True).start()

    def start_server_async(self) -> None:
        def job() -> None:
            st = self.llm.ensure_started(on_status=self.bridge.server_status.emit)
            self.bridge.server_status.emit(st)

        threading.Thread(target=job, daemon=True).start()

    def stop_server_async(self) -> None:
        def job() -> None:
            self.llm.shutdown_if_owned()
            self.bridge.server_status.emit(self.llm.refresh_status())

        threading.Thread(target=job, daemon=True).start()

    def _on_server_status(self, st: ServerStatus) -> None:
        self.window.update_server_status(st)

    def _apply_hotkey(self) -> None:
        try:
            self.hotkey.start(self.settings.hotkey)
        except Exception as exc:
            append_error_trace("hotkey", exc)
            self.bridge.dictation_state.emit("error", f"Ошибка хоткея: {exc}")

    def toggle_mic_test(self, preferred_name: str = "") -> None:
        if self.mic_tester.is_running:
            self.mic_tester.stop()
            self.window.set_mic_test_state(False, "Тест остановлен.")
            return
        if self.recorder.is_recording:
            self.window.set_mic_test_state(False, "Сначала остановите запись диктовки.")
            return
        resolved = resolve_input_device(preferred_name, None)
        if not resolved.available:
            self.window.set_mic_test_state(False, resolved.message)
            return
        try:
            self.mic_tester.start(
                device=resolved.device_index,
                on_level=self.bridge.mic_test_level.emit,
            )
            self.window.set_mic_test_state(
                True, f"Слушаю «{resolved.display_name}» — скажите пару слов…"
            )
        except Exception as exc:
            append_error_trace("mic_test", exc)
            msg = "Микрофон отключён." if is_no_mic_error(exc) else f"Ошибка теста микрофона: {exc}"
            self.window.set_mic_test_state(False, msg)

    def toggle_record(self) -> None:
        if self._busy_dictation:
            return
        if not self.recorder.is_recording:
            if self.mic_tester.is_running:
                self.mic_tester.stop()
                self.window.set_mic_test_state(False)
            resolved = resolve_input_device(
                self.settings.mic_device_name,
                self.settings.mic_device,
            )
            if not resolved.available:
                if self.mic_log.should_log(resolved.message):
                    append_error_trace("mic_resolve", RuntimeError(resolved.message))
                    self.bridge.dictation_state.emit("error", resolved.message)
                return
            try:
                self.recorder.start(
                    device=resolved.device_index,
                    on_level=self.bridge.mic_level.emit,
                )
                self.mic_crash.record_success()
                self.mic_log.reset()
                if self.settings.sound_feedback:
                    play_start_sound()
                # Chunked VAD streaming for fast CPU ASR engines (GigaAM / Parakeet); single-shot for Whisper langs
                if self.settings.live_preview and self.settings.source_lang not in ("ja", "zh", "be"):
                    if self.asr.resolve_provider_id(self.settings.source_lang) in ("sherpa_onnx", "gigaam"):
                        self._stream_session = ChunkedStreamSession(
                            recorder=self.recorder,
                            asr=self.asr,
                            processor=self.pipeline.processor,
                            mode=self.settings.current_mode(),
                            rules=list(self.rules),
                            on_preview=self.bridge.live_preview.emit,
                        )
                        self._stream_session.start()
                    else:
                        preview_wav = TMP_DIR / "_vb_live_preview.wav"
                        self._preview_worker = LivePreviewWorker(
                            recorder=self.recorder,
                            asr=self.asr,
                            wav_path=preview_wav,
                            language=self.settings.source_lang,
                            on_preview=lambda txt: self.bridge.live_preview.emit(txt, ""),
                            interval_sec=1.1,
                        )
                        self._preview_worker.start()
                msg = (
                    f"Запись ({resolved.display_name})… нажмите хоткей ещё раз"
                    if not resolved.fallback_used
                    else f"Запись (резерв: {resolved.display_name})…"
                )
                self.bridge.dictation_state.emit("recording", msg)
            except Exception as exc:
                err_text = str(exc)
                if is_no_mic_error(exc):
                    msg = f"Микрофон «{resolved.display_name}» отключён или недоступен."
                else:
                    msg = f"Ошибка микрофона: {err_text}"
                if self.settings.mic_device_name and self.mic_crash.record_failure(
                    self.settings.mic_device_name
                ):
                    old_name = self.settings.mic_device_name
                    self.settings.mic_device_name = ""
                    self.settings.mic_device = None
                    save_settings(self.settings)
                    self.window.sync_settings(self.settings)
                    msg = f"Два сбоя подряд на «{old_name}» — сбросил на микрофон по умолчанию."
                if self.mic_log.should_log(msg):
                    append_error_trace("mic_start", exc)
                    self.bridge.dictation_state.emit("error", msg)
            return

        if self._stream_session is not None:
            session = self._stream_session
            self._stream_session = None
            self._busy_dictation = True
            mode = self.settings.current_mode()
            if self.settings.sound_feedback:
                play_stop_sound()
            self.bridge.dictation_state.emit("translating" if mode.translate_enabled else "transcribing", "")

            def stream_job() -> None:
                try:
                    stream_res = session.finish()
                    if stream_res.audio_sec < 0.25 and not stream_res.raw_text.strip():
                        self.bridge.dictation_state.emit("idle", "Слишком короткая запись.")
                        return
                    res = self.pipeline.record_stream_result(stream_res, mode)
                    pasted = copy_and_optionally_paste(
                        res.entry.final_text,
                        auto_paste=self.settings.auto_paste,
                        delay_ms=self.settings.paste_delay_ms,
                    )
                    total_sec = (res.asr_ms + res.mt_ms) / 1000.0
                    self.bridge.dictation_done.emit(res.entry, pasted, total_sec)
                except Exception as exc:
                    append_error_trace("dictation_stream", exc)
                    self.bridge.dictation_state.emit("error", f"Ошибка: {exc}")
                finally:
                    session.cleanup()
                    self._busy_dictation = False

            threading.Thread(target=stream_job, daemon=True).start()
            return

        preview_text, preview_dur = "", 0.0
        if self._preview_worker is not None:
            preview_text, preview_dur = self._preview_worker.stop()
            self._preview_worker = None

        self._busy_dictation = True
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        wav_path = TMP_DIR / "_vb_dictation.wav"
        dur = self.recorder.stop_to_wav(wav_path)
        if self.settings.sound_feedback:
            play_stop_sound()
        if dur < 0.25:
            self._busy_dictation = False
            self.bridge.dictation_state.emit("idle", "Слишком короткая запись.")
            return

        mode = self.settings.current_mode()
        rules = list(self.rules)
        use_prefetched = is_preview_fresh_enough(dur, preview_dur, preview_text, max_gap_sec=0.35)

        def job() -> None:
            try:
                res = self.pipeline.process_mode_wav(
                    wav_path,
                    mode,
                    rules,
                    on_stage=lambda stage: self.bridge.dictation_state.emit(stage, ""),
                    prefetched_text=preview_text if use_prefetched else None,
                    prefetched_duration_sec=dur,
                    prefetched_model_name=f"{self.asr.describe_route(mode.source_lang)} (live)" if use_prefetched else "",
                )
                pasted = copy_and_optionally_paste(
                    res.entry.final_text,
                    auto_paste=self.settings.auto_paste,
                    delay_ms=self.settings.paste_delay_ms,
                )
                total_sec = (res.asr_ms + res.mt_ms) / 1000.0
                self.bridge.dictation_done.emit(res.entry, pasted, total_sec)
            except Exception as exc:
                append_error_trace("dictation_wav", exc)
                self.bridge.dictation_state.emit("error", f"Ошибка: {exc}")
            finally:
                self._busy_dictation = False
                if wav_path.exists():
                    try:
                        wav_path.unlink()
                    except OSError:
                        pass

        threading.Thread(target=job, daemon=True).start()

    def _on_dictation_state(self, state: str, message: str) -> None:
        self.overlay.set_state(state, message)
        self.window.set_dictation_state(state, message)

    def _on_live_preview(self, raw_text: str, final_text: str = "") -> None:
        if not raw_text and not final_text:
            return
        self.window.set_live_preview_text(raw_text, final_text)
        self.overlay.set_live_preview_text(raw_text, final_text)
        shown = final_text or raw_text
        snippet = shown[-80:] if len(shown) > 80 else shown
        self.overlay.setToolTip(f"… {snippet}")

    def _on_dictation_done(
        self,
        entry: HistoryEntry,
        pasted: bool = False,
        elapsed_sec: float = 0.0,
    ) -> None:
        self._last_text = entry.final_text
        self.window.set_last_result(entry)
        self.overlay.set_state("done", entry.final_text[:120])
        t_lbl = f" за {elapsed_sec:.2f} с" if elapsed_sec > 0 else ""
        msg = (
            f"Готово{t_lbl} (вставлено в активное окно)."
            if pasted
            else f"Готово{t_lbl} (в буфере — выберите окно и нажмите Ctrl+V)."
        )
        self.window.set_dictation_state("idle", msg)
        self.bridge.history_changed.emit()

    def update_mode(self, mode: ModeConfig) -> None:
        was_translating = bool(self.settings.translate_enabled)
        self.settings.source_lang = mode.source_lang
        self.settings.translate_enabled = mode.translate_enabled
        self.settings.target_lang = mode.target_lang
        self.settings.cleanup_enabled = mode.cleanup_enabled
        save_settings(self.settings)
        self.overlay.set_mode(mode)
        self.window.sync_mode(mode)
        # Keep translator lifecycle in sync with the Translate checkbox
        if was_translating and not mode.translate_enabled:
            self._gpu_prewarm_timer.stop()
            self.stop_server_async()
        elif (not was_translating) and mode.translate_enabled and self.settings.llm_auto_start:
            self._gpu_prewarm_timer.stop()
            self.start_server_async()

    def set_theme(self, theme: str) -> None:
        normalized = "light" if (theme or "").strip().lower() == "light" else "dark"
        self.settings.theme = normalized
        save_settings(self.settings)
        self.app.setStyleSheet(build_qss(normalized, self.settings.color_scheme))
        self.window.apply_theme(normalized, self.settings.color_scheme)
        self.overlay.apply_theme(normalized, self.settings.color_scheme)

    def set_color_scheme(self, scheme: str) -> None:
        normalized = normalize_color_scheme(scheme)
        self.settings.color_scheme = normalized
        save_settings(self.settings)
        self.app.setStyleSheet(build_qss(self.settings.theme, normalized))
        self.window.apply_theme(self.settings.theme, normalized)
        self.overlay.apply_theme(self.settings.theme, normalized)

    def set_nav_layout(self, nav_layout: str) -> None:
        val = (nav_layout or "auto").strip().lower()
        normalized = val if val in ("auto", "top", "left", "right") else "auto"
        self.settings.nav_layout = normalized
        save_settings(self.settings)
        self.window.set_nav_layout(normalized)

    def set_compute_mode(self, backend: str) -> None:
        """Toggle CPU (0 VRAM) <-> GPU (Vulkan) with a 2.5s cancellable debounce before GPU load."""
        mode = "vulkan" if (backend or "").strip().lower() == "vulkan" else "cpu"
        self._gpu_prewarm_timer.stop()
        self.settings.llm_backend = mode
        self.settings.asr_device = mode
        save_settings(self.settings)
        self.llm.update_settings(self.settings)
        self.asr.update_settings(self.settings)
        self.window.set_server_backend_label(self.llm.backend_label())
        self.window.sync_compute_button(mode)
        self.window.sync_settings(self.settings)

        if mode == "vulkan" and self.settings.translate_enabled and self.settings.llm_auto_start:
            # Wait 2.5s before loading weights into VRAM; cancelled if user switches back to CPU
            self.window.update_server_status(
                ServerStatus(
                    state="starting",
                    base_url=self.settings.llm_base_url,
                    active_model=self.llm.get_status().active_model,
                    we_started=self.llm.we_started,
                    message="Загружу переводчик на GPU через 2.5 с (переключение на CPU отменит)…",
                )
            )
            self._gpu_prewarm_timer.start(2500)
            return

        def sync_cpu() -> None:
            if self.llm.we_started:
                self.llm.shutdown_if_owned()
                if self.settings.translate_enabled and self.settings.llm_auto_start:
                    st = self.llm.ensure_started(on_status=self.bridge.server_status.emit)
                    self.bridge.server_status.emit(st)
                    return
            self.bridge.server_status.emit(self.llm.refresh_status())

        threading.Thread(target=sync_cpu, daemon=True).start()

    def _on_settings_saved(self, s: AppSettings) -> None:
        self.settings = s
        save_settings(s)
        self.app.setStyleSheet(build_qss(s.theme, s.color_scheme))
        self.llm.update_settings(s)
        self.asr.update_settings(s)
        self._sync_asr_hotwords()
        self.window.set_server_backend_label(self.llm.backend_label())
        self.window.set_asr_capabilities(self.asr.supports_forced_language())
        self.window.sync_settings(s)
        self.overlay.apply_theme(s.theme, s.color_scheme)
        self.overlay.set_mode(s.current_mode())
        self._sync_local_api(s)
        self._apply_hotkey()
        if s.show_overlay:
            self.overlay.show()
        else:
            self.overlay.hide()
        self.check_server_async()

    def _sync_asr_hotwords(self) -> None:
        hw = hotwords_from_rules(self.rules) if self.settings.asr_hotwords_enabled else ""
        self.asr.set_hotwords(hw)

    def _sync_local_api(self, s: AppSettings) -> None:
        if self.local_api is not None:
            self.local_api.stop()
        self.local_api = None
        if not s.local_api_enabled:
            return
        self.local_api = LocalAPIServer(
            asr=self.asr,
            processor=self.pipeline.processor,
            history=self.history,
            get_rules=lambda: self.rules,
            set_rules=self._on_dictionary_saved,
            port=s.local_api_port,
        )
        try:
            self.local_api.start()
        except OSError as exc:
            append_error_trace("local_api", exc)
            self.local_api = None
            self.bridge.dictation_state.emit(
                "error", f"Локальный API не запущен: порт {s.local_api_port} занят."
            )

    def _on_presets_saved(self, presets: list[Preset]) -> None:
        self.presets = presets
        save_presets(presets)
        if not any(p.id == self.settings.active_preset_id for p in presets):
            self.settings.active_preset_id = presets[0].id
            save_settings(self.settings)
        self.window.sync_presets(presets, self.settings.active_preset_id)

    def _on_dictionary_saved(self, rules: list[DictionaryRule]) -> None:
        self.rules = rules
        save_dictionary(rules)
        self.window.sync_dictionary(rules)
        self._sync_asr_hotwords()

    def _rerun_history_async(self, entry_id: int, preset_id: str, save_as_new: bool = False) -> None:
        entry = self.history.get(entry_id)
        if not entry:
            return
        preset = self._find_preset(preset_id)
        rules = list(self.rules)

        def job() -> None:
            try:
                self.bridge.dictation_state.emit("translating", "Повторный перевод записи…")
                res = self.pipeline.rerun_text(entry, preset, rules, save_as_new=bool(save_as_new))
                self._last_text = res.entry.final_text
                self.bridge.history_changed.emit()
                self.bridge.dictation_done.emit(res.entry, False, 0.0)
            except Exception as exc:
                append_error_trace("history_rerun", exc)
                self.bridge.dictation_state.emit("error", f"Ошибка перевода: {exc}")

        threading.Thread(target=job, daemon=True).start()

    def _delete_history(self, ids: list[int]) -> None:
        self.history.delete_many(ids)
        self.bridge.history_changed.emit()

    def _clear_history(self) -> None:
        self.history.clear_all()
        self.bridge.history_changed.emit()

    def _process_files_async(
        self,
        paths: list[str],
        preset_id: str,
        out_dir_str: str,
        write_ass: bool,
        write_txt: bool,
    ) -> None:
        if self._busy_files:
            return
        self._busy_files = True
        preset = self._find_preset(preset_id)
        rules = list(self.rules)

        def job() -> None:
            total = len(paths)
            try:
                self.bridge.files_progress.emit(0, True)
                for idx, raw_p in enumerate(paths, start=1):
                    mp = Path(raw_p)
                    out_dir = Path(out_dir_str) if out_dir_str else mp.parent
                    self.bridge.files_log.emit(f"[{idx}/{total}] {mp.name}")
                    process_media_file(
                        mp,
                        asr=self.asr,
                        llm=self.llm,
                        preset=preset,
                        rules=rules,
                        output_dir=out_dir,
                        mpv_path=self.settings.mpv_path,
                        write_ass=write_ass,
                        write_txt=write_txt,
                        on_log=self.bridge.files_log.emit,
                    )
                    self.bridge.files_progress.emit(int(idx * 100 / total), True)
                self.bridge.files_log.emit("Готово.")
            except Exception as exc:
                self.bridge.files_log.emit(f"ОШИБКА: {exc}")
            finally:
                self._busy_files = False
                self.bridge.files_progress.emit(100 if total else 0, False)

        threading.Thread(target=job, daemon=True).start()

    def _copy_last(self) -> None:
        if self._last_text:
            self._copy_text(self._last_text)

    def insert_last(self) -> None:
        """Re-paste the last dictation result into the active window (Insert Last).

        Guards prevent a double paste while a stop is in flight and a surprising
        re-paste mid-recording.
        """
        if self._busy_dictation or self.recorder.is_recording:
            return
        if not self._last_text:
            return
        copy_and_optionally_paste(
            self._last_text, auto_paste=True, delay_ms=self.settings.paste_delay_ms
        )

    def _copy_text(self, text: str) -> None:
        if text:
            pyperclip.copy(text)

    def show_main(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def toggle_overlay(self) -> None:
        if self.overlay.isVisible():
            self.overlay.hide()
        else:
            self.overlay.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_main()

    def quit_app(self) -> None:
        def _safe(fn) -> None:
            try:
                fn()
            except Exception as exc:
                append_error_trace("quit_app", exc)

        try:
            _safe(self._gpu_prewarm_timer.stop)
            if self._preview_worker is not None:
                pw = self._preview_worker
                self._preview_worker = None
                _safe(pw.stop)
            if self._stream_session is not None:
                ss = self._stream_session
                self._stream_session = None
                _safe(ss.cleanup)
            _safe(self.hotkey.stop)
            local_api = getattr(self, "local_api", None)
            if local_api is not None:
                _safe(local_api.stop)
            if self.mic_tester.is_running:
                _safe(self.mic_tester.stop)
            if self.recorder.is_recording:
                _safe(self.recorder.stop_and_drain)
            _safe(self.asr.close_all)
            _safe(self.llm.shutdown_if_owned)
        finally:
            _safe(self.overlay.hide)
            _safe(self.tray.hide)
            _safe(self.window.allow_real_close)
            _safe(self.window.close)
            self.app.quit()


def main() -> int:
    _set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    guard = SingleInstanceGuard()
    if guard.try_notify_existing():
        return 0
    controller = VoiceBridgeController(app)
    guard._on_activate = controller.show_main
    guard.listen()
    app.aboutToQuit.connect(guard.close)
    app.aboutToQuit.connect(controller.llm.shutdown_if_owned)
    return app.exec()
