from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


class TestControllerIntegration(unittest.TestCase):
    """End-to-end integration tests wiring the REAL VoiceBridgeController, MainWindow,
    FloatingOverlay, ASRManager, HistoryStore, DictationPipeline, and LLMServerManager.

    Mocks only OS/hardware edges (hotkey listener, tray icon, QTimer startup probes,
    and disk config persistence) so method-name mismatches like `self.asr.close()` vs
    `close_all()` or broken Qt signal signatures are caught immediately.
    """

    def test_full_controller_lifecycle_modes_settings_history_and_quit(self) -> None:
        from PySide6.QtWidgets import QApplication

        from voicebridge.config import AppSettings, ModeConfig, default_presets
        from voicebridge.llm_server import ServerStatus
        from voicebridge.storage import HistoryStore
        from voicebridge.ui.app import VoiceBridgeController

        app = QApplication.instance() or QApplication([])

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            g_dir = root / "gigaam-v4-e2e-rnnt"
            g_dir.mkdir()
            (g_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            p_dir = root / "sherpa-parakeet"
            p_dir.mkdir()
            (p_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            (p_dir / "tokens.txt").write_text("a\n", encoding="utf-8")
            w_dir = root / "sherpa-whisper"
            w_dir.mkdir()
            (w_dir / "encoder.int8.onnx").write_bytes(b"onnx")
            (w_dir / "tokens.txt").write_text("a\n", encoding="utf-8")

            saved_settings: list[AppSettings] = []
            initial_settings = AppSettings(
                asr_provider="auto",
                asr_auto_default="parakeet",
                gigaam_model_dir=str(g_dir),
                sherpa_parakeet_dir=str(p_dir),
                sherpa_whisper_dir=str(w_dir),
                whisper_cli_exe=str(root / "missing.exe"),
                whisper_model_path=str(root / "missing.bin"),
                llm_auto_start=False,
                start_minimized=True,
                show_overlay=False,
                hotkey="<ctrl>+<win>",
            )
            store = HistoryStore(root / "history.db")
            idle_status = ServerStatus(
                state="stopped",
                base_url=initial_settings.llm_base_url,
                active_model="",
                we_started=False,
                message="Stopped",
            )

            hotkey_events: list[tuple[str, str]] = []
            quit_called: list[bool] = []

            with (
                patch("voicebridge.ui.app.load_settings", return_value=initial_settings),
                patch("voicebridge.ui.app.save_settings", side_effect=saved_settings.append),
                patch("voicebridge.ui.app.load_presets", return_value=default_presets()),
                patch("voicebridge.ui.app.save_presets"),
                patch("voicebridge.ui.app.load_dictionary", return_value=[]),
                patch("voicebridge.ui.app.save_dictionary"),
                patch("voicebridge.ui.app.HistoryStore", return_value=store),
                patch("voicebridge.ui.app.QTimer.singleShot"),
                patch("voicebridge.ui.app.QSystemTrayIcon.show"),
                patch("voicebridge.ui.app.QSystemTrayIcon.hide"),
                patch(
                    "voicebridge.hotkey.GlobalHotkeyManager.start",
                    side_effect=lambda combo: hotkey_events.append(("start", combo)),
                ),
                patch(
                    "voicebridge.hotkey.GlobalHotkeyManager.stop",
                    side_effect=lambda: hotkey_events.append(("stop", "")),
                ),
                patch(
                    "voicebridge.llm_server.LLMServerManager.refresh_status",
                    return_value=idle_status,
                ),
                patch(
                    "voicebridge.llm_server.LLMServerManager.shutdown_if_owned",
                    return_value=None,
                ),
                patch.object(app, "quit", side_effect=lambda: quit_called.append(True)),
            ):
                ctrl = VoiceBridgeController(app)

                # 1. Verify smart routing across languages through real ASRManager
                self.assertEqual(ctrl.asr.resolve_provider_id("auto"), "sherpa_onnx")
                self.assertEqual(ctrl.asr.resolve_provider_id("ru"), "gigaam")
                self.assertEqual(ctrl.asr.resolve_provider_id("en"), "gigaam")
                self.assertEqual(ctrl.asr.resolve_provider_id("uk"), "sherpa_onnx")
                self.assertEqual(ctrl.asr.resolve_provider_id("be"), "sherpa_onnx")

                # 2. Switch modes via real controller method (verifies UI + overlay sync)
                for lang in ("ru", "uk", "be", "en", "auto"):
                    ctrl.update_mode(
                        ModeConfig(
                            source_lang=lang,
                            translate_enabled=False,
                            target_lang="en",
                            cleanup_enabled=True,
                        )
                    )
                    self.assertEqual(ctrl.settings.source_lang, lang)
                    self.assertEqual(ctrl.window.mode_src_combo.currentData(), lang)

                # 3. Toggle theme Dark <-> Light & adaptive nav_layout
                ctrl.set_theme("light")
                self.assertEqual(ctrl.settings.theme, "light")
                ctrl.set_theme("dark")
                self.assertEqual(ctrl.settings.theme, "dark")
                ctrl.set_nav_layout("right")
                self.assertEqual(ctrl.settings.nav_layout, "right")
                ctrl.set_nav_layout("auto")
                self.assertEqual(ctrl.settings.nav_layout, "auto")
                ctrl.set_color_scheme("nordic")
                self.assertEqual(ctrl.settings.color_scheme, "nordic")
                ctrl.set_color_scheme("aurora")
                self.assertEqual(ctrl.settings.color_scheme, "aurora")

                # 4. Save settings via real MainWindow._save_settings() signal
                ctrl.window.st_asr_auto_default.setCurrentIndex(
                    ctrl.window.st_asr_auto_default.findData("gigaam")
                )
                ctrl.window._save_settings()
                self.assertEqual(ctrl.settings.asr_auto_default, "gigaam")
                self.assertEqual(ctrl.asr.resolve_provider_id("auto"), "gigaam")
                self.assertTrue(len(saved_settings) > 0)

                # 5. Hotkey capture pauses and restores real GlobalHotkeyManager
                hotkey_events.clear()
                ctrl._on_hotkey_capture_toggled(True)
                ctrl._on_hotkey_capture_toggled(False)
                self.assertEqual(hotkey_events[0][0], "stop")
                self.assertEqual(hotkey_events[1], ("start", "<ctrl>+<win>"))

                # 6. History sync + delete through real HistoryStore and controller
                e1 = store.add(
                    raw_text="Привет мир",
                    dict_text="Привет мир",
                    final_text="Привет мир",
                    source_lang="ru",
                    target_lang="same",
                    preset_id="raw_asr",
                    preset_name="RU (как есть)",
                    asr_model="onnx-asr gigaam-v4-e2e-rnnt (CPU)",
                    llm_model="",
                    duration_sec=1.5,
                )
                ctrl.window.sync_history(store.list_entries())
                self.assertEqual(ctrl.window.hist_table.rowCount(), 1)
                ctrl._delete_history([e1.id])
                self.assertEqual(store.list_entries(), [])

                # 7. Real quit_app() must execute cleanly with REAL ASRManager and call app.quit()
                ctrl.asr.get_provider("ru")
                self.assertTrue(len(ctrl.asr._providers) == 1)
                ctrl.quit_app()
                self.assertEqual(ctrl.asr._providers, {})
                self.assertEqual(quit_called, [True])


if __name__ == "__main__":
    unittest.main()
