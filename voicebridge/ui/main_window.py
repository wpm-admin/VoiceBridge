from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, __version__
from ..asr import asr_model_statuses, describe_asr_route
from ..audio import list_input_devices, resolve_input_device
from ..hotkey import HotkeyCaptureSession
from ..config import (
    SUPPORTED_LANGUAGES,
    AppSettings,
    DictionaryRule,
    ModeConfig,
    Preset,
    default_presets,
)
from ..dictionary import apply_dictionary, export_dictionary_json, import_dictionary_json
from ..llm_server import ServerStatus
from ..storage import HistoryEntry
from ..text_processor import detect_model_kind
from .theme import get_palette


class _IgnoreWheelFilter(QObject):
    """Prevents accidental mouse-wheel edits on numeric inputs & dropdowns while scrolling."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)


class MainWindow(QMainWindow):
    """Main dark control center for VoiceBridge. Closing (X) minimizes to tray."""

    toggle_record = Signal()
    server_check_requested = Signal()
    server_start_requested = Signal()
    server_stop_requested = Signal()
    preset_selected = Signal(str)
    mode_changed = Signal(object)  # ModeConfig
    theme_changed = Signal(str)  # "dark" | "light"
    compute_mode_changed = Signal(str)  # "cpu" | "vulkan"
    settings_saved = Signal(object)  # AppSettings
    presets_saved = Signal(list)  # list[Preset]
    dictionary_saved = Signal(list)  # list[DictionaryRule]
    history_rerun_requested = Signal(int, str, bool)  # entry_id, preset_id, save_as_new
    history_delete_requested = Signal(list)  # list[int]
    history_clear_requested = Signal()
    files_start_requested = Signal(list, str, str, bool, bool)  # paths, preset_id, out_dir, ass, txt
    copy_text_requested = Signal(str)
    mic_test_toggled = Signal(str)  # preferred mic name (empty = system default)
    mic_refresh_requested = Signal()
    hotkey_capture_toggled = Signal(bool)  # True while recording a new hotkey
    model_manager_requested = Signal()
    minimized_to_tray = Signal()
    _hk_capture_preview = Signal(str)
    _hk_capture_done = Signal(str)
    _hk_capture_cancel = Signal()

    def __init__(
        self,
        settings: AppSettings,
        presets: list[Preset],
        rules: list[DictionaryRule],
    ) -> None:
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{__version__}")
        self.resize(1120, 680)
        self.setMinimumSize(940, 560)

        self._allow_close = False
        self._settings = settings
        self._presets = list(presets)
        self._rules = list(rules)
        self._history_entries: list[HistoryEntry] = []
        self._selected_entry_id: int | None = None
        self._editing_preset_idx: int = -1
        self._asr_supports_forced_lang: bool = False
        self._theme: str = (settings.theme or "dark").strip().lower()
        self._last_server_status: ServerStatus | None = None
        self._last_mic_color_role: str = "muted"
        self._srv_expanded: bool = False
        self._no_wheel_filter = _IgnoreWheelFilter(self)
        self._hotkey_capture: HotkeyCaptureSession | None = None
        self._hotkey_before_capture: str = ""
        self._hk_capture_preview.connect(self._on_hotkey_capture_preview)
        self._hk_capture_done.connect(self._on_hotkey_capture_done)
        self._hk_capture_cancel.connect(self._on_hotkey_capture_cancel)

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_header())

        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)

        self.stack.addWidget(self._build_status_page())
        self.stack.addWidget(self._build_files_page())
        self.stack.addWidget(self._build_history_page())
        self.stack.addWidget(self._build_presets_page())
        self.stack.addWidget(self._build_dictionary_page())
        self.stack.addWidget(self._build_settings_page())

        self.nav_buttons[0].setChecked(True)
        self.sync_presets(self._presets, self._settings.active_preset_id)
        self.sync_mode(self._settings.current_mode())
        self.sync_dictionary(self._rules)
        self.sync_settings(self._settings)

    def allow_real_close(self) -> None:
        self._allow_close = True

    def closeEvent(self, event) -> None:  # noqa: N802
        if self._hotkey_capture is not None:
            self._cancel_hotkey_capture()
        if self._allow_close:
            event.accept()
            return
        event.ignore()
        self.hide()
        self.minimized_to_tray.emit()

    # ---------- Two-row header: Brand bar + full-width Nav bar ----------
    def _build_header(self) -> QWidget:
        wrapper = QWidget()
        v = QVBoxLayout(wrapper)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # Row 1: Compact brand icon + "VB" | translator status | theme toggle
        brand_bar = QWidget()
        brand_bar.setObjectName("BrandBar")
        b_lay = QHBoxLayout(brand_bar)
        b_lay.setContentsMargins(18, 9, 18, 9)
        b_lay.setSpacing(8)

        icon_lbl = QLabel()
        assets_dir = Path(__file__).resolve().parent.parent / "assets"
        icon_path = assets_dir / "icon.png"
        if icon_path.exists():
            icon_lbl.setPixmap(QIcon(str(icon_path)).pixmap(26, 26))
        brand = QLabel("VB")
        brand.setObjectName("BrandLabel")
        brand.setToolTip(f"{APP_NAME} v{__version__}")
        b_lay.addWidget(icon_lbl)
        b_lay.addWidget(brand)

        b_lay.addStretch(1)

        self.sidebar_server_lbl = QLabel("○ Выключен")
        self.sidebar_server_lbl.setObjectName("MutedText")
        b_lay.addWidget(self.sidebar_server_lbl)
        b_lay.addSpacing(8)

        is_gpu = (self._settings.llm_backend or "cpu").strip().lower() == "vulkan"
        self.btn_compute_toggle = QPushButton("Режим: GPU" if is_gpu else "Режим: CPU")
        self.btn_compute_toggle.setObjectName("ComputeBtn")
        self.btn_compute_toggle.setCheckable(True)
        self.btn_compute_toggle.setChecked(is_gpu)
        self.btn_compute_toggle.setMinimumWidth(104)
        self.btn_compute_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compute_toggle.setToolTip(
            "Режим вычислений: CPU (0 VRAM — удобно во время игр) / GPU (Vulkan — быстрее на видеокарте)."
        )
        self.btn_compute_toggle.toggled.connect(self._on_compute_toggled)
        b_lay.addWidget(self.btn_compute_toggle)
        b_lay.addSpacing(6)

        self.btn_theme_toggle = QPushButton("☀" if self._theme == "dark" else "☾")
        self.btn_theme_toggle.setObjectName("ThemeBtn")
        self.btn_theme_toggle.setFixedWidth(36)
        self.btn_theme_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme_toggle.setToolTip("Переключить тему (тёмная / светлая)")
        self.btn_theme_toggle.clicked.connect(self._on_theme_toggle_clicked)
        b_lay.addWidget(self.btn_theme_toggle)
        v.addWidget(brand_bar)

        # Row 2: Dedicated full-width navigation strip (buttons fit content cleanly)
        nav_bar = QWidget()
        nav_bar.setObjectName("NavBar")
        n_lay = QHBoxLayout(nav_bar)
        n_lay.setContentsMargins(14, 6, 14, 6)
        n_lay.setSpacing(4)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        items = [
            "Статус",
            "Файлы и субтитры",
            "История",
            "Пресеты",
            "Словарь замен",
            "Настройки",
        ]
        for idx, label in enumerate(items):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            # Ensure generous width so Qt never clips checked text (even with wider fonts like Rubik)
            btn.ensurePolished()
            fm = btn.fontMetrics()
            btn.setMinimumWidth(fm.horizontalAdvance(label) + 42)
            btn.clicked.connect(lambda _c=False, i=idx: self.stack.setCurrentIndex(i))
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            n_lay.addWidget(btn)
        n_lay.addStretch(1)
        v.addWidget(nav_bar)
        return wrapper

    # ---------- Page 0: Status (Dictation first -> Result -> Collapsible Translator) ----------
    def _build_status_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("PageBody")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 18, 24, 18)
        lay.setSpacing(14)

        title = QLabel("Быстрая диктовка")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        # 1. Hero Card: Speech language + Translate toggle + Cleanup + Record button
        rec_card = QFrame()
        rec_card.setObjectName("Card")
        r_lay = QVBoxLayout(rec_card)
        r_lay.setContentsMargins(18, 16, 18, 14)
        r_lay.setSpacing(10)

        row = QHBoxLayout()
        row.setSpacing(10)
        self.mode_src_combo = QComboBox()
        self.mode_src_combo.setMinimumWidth(130)
        for code, lbl in SUPPORTED_LANGUAGES.items():
            self.mode_src_combo.addItem(lbl, code)
        self.mode_src_combo.currentIndexChanged.connect(self._on_mode_control_changed)

        self.mode_translate_chk = QCheckBox("Переводить")
        self.mode_translate_chk.toggled.connect(self._on_mode_control_changed)

        self.mode_tgt_combo = QComboBox()
        self.mode_tgt_combo.setMinimumWidth(130)
        for code, lbl in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self.mode_tgt_combo.addItem(lbl, code)
        self.mode_tgt_combo.currentIndexChanged.connect(self._on_mode_control_changed)

        self.mode_cleanup_chk = QCheckBox("Очищать речь")
        self.mode_cleanup_chk.toggled.connect(self._on_mode_control_changed)

        self.hotkey_badge = QLabel(f"Хоткей: {self._settings.hotkey}")
        self.hotkey_badge.setObjectName("MutedText")

        self.btn_record = QPushButton("Начать запись")
        self.btn_record.setObjectName("PrimaryBtn")
        self.btn_record.setMinimumWidth(168)
        self.btn_record.clicked.connect(self.toggle_record.emit)

        row.addWidget(QLabel("Язык речи:"))
        row.addWidget(self.mode_src_combo)
        row.addSpacing(8)
        row.addWidget(self.mode_translate_chk)
        row.addWidget(self.mode_tgt_combo)
        row.addSpacing(8)
        row.addWidget(self.mode_cleanup_chk)
        row.addStretch(1)
        row.addWidget(self.btn_record)
        r_lay.addLayout(row)

        meta_row = QHBoxLayout()
        self.asr_state_lbl = QLabel("Готово к диктовке.")
        self.asr_state_lbl.setObjectName("SecondaryText")
        self.status_mic_lbl = QLabel("Микрофон: проверка…")
        self.status_mic_lbl.setObjectName("MutedText")
        meta_row.addWidget(self.asr_state_lbl)
        meta_row.addSpacing(14)
        meta_row.addWidget(self.status_mic_lbl, 1)
        meta_row.addWidget(self.hotkey_badge)
        r_lay.addLayout(meta_row)

        self.mode_hint_lbl = QLabel("")
        self.mode_hint_lbl.setObjectName("MutedText")
        self.mode_hint_lbl.setWordWrap(True)
        r_lay.addWidget(self.mode_hint_lbl)
        lay.addWidget(rec_card)

        # 2. Main working area: Last result
        last_card = QFrame()
        last_card.setObjectName("Card")
        l_lay = QVBoxLayout(last_card)
        l_lay.setContentsMargins(18, 16, 18, 16)
        l_lay.setSpacing(8)
        lh = QHBoxLayout()
        res_title = QLabel("Последний результат")
        res_title.setObjectName("CardTitle")
        lh.addWidget(res_title)
        lh.addStretch(1)
        btn_copy_last = QPushButton("Копировать")
        btn_copy_last.clicked.connect(
            lambda: self.copy_text_requested.emit(self.last_final_edit.toPlainText())
        )
        lh.addWidget(btn_copy_last)
        l_lay.addLayout(lh)

        self.last_raw_edit = QPlainTextEdit()
        self.last_raw_edit.setReadOnly(True)
        self.last_raw_edit.setPlaceholderText("Текст, который услышала программа…")
        self.last_raw_edit.setMaximumHeight(105)

        self.last_final_edit = QPlainTextEdit()
        self.last_final_edit.setReadOnly(True)
        self.last_final_edit.setPlaceholderText("Готовый очищенный или переведённый текст…")

        l_lay.addWidget(QLabel("Распознано:"))
        l_lay.addWidget(self.last_raw_edit)
        l_lay.addWidget(QLabel("Готовый текст:"))
        l_lay.addWidget(self.last_final_edit, 1)
        lay.addWidget(last_card, 1)

        # 3. Compact collapsible Translator bar (quiet when OFF; expands when needed/clicked)
        self.srv_card = QFrame()
        self.srv_card.setObjectName("Card")
        s_lay = QVBoxLayout(self.srv_card)
        s_lay.setContentsMargins(16, 10, 16, 10)
        s_lay.setSpacing(8)

        hdr = QHBoxLayout()
        self.srv_title_lbl = QLabel("Переводчик текста")
        self.srv_title_lbl.setObjectName("CardTitle")
        self.srv_badge = QLabel("○ Выключен")
        self.srv_badge.setStyleSheet(
            "border-radius: 10px; padding: 2px 10px; font-size: 12px;"
        )
        self.btn_srv_expand = QPushButton("Подробнее ⌄")
        self.btn_srv_expand.setObjectName("LinkBtn")
        self.btn_srv_expand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_srv_expand.clicked.connect(self._toggle_srv_details)

        self.btn_srv_quick_start = QPushButton("Включить")
        self.btn_srv_quick_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_srv_quick_start.setToolTip(
            "Запустит локальный переводчик (нужен только при включённой галочке «Переводить»)."
        )
        self.btn_srv_quick_start.clicked.connect(self.server_start_requested.emit)

        hdr.addWidget(self.srv_title_lbl)
        hdr.addSpacing(8)
        hdr.addWidget(self.srv_badge)
        hdr.addStretch(1)
        hdr.addWidget(self.btn_srv_expand)
        hdr.addWidget(self.btn_srv_quick_start)
        s_lay.addLayout(hdr)

        self.srv_details = QWidget()
        sd_lay = QVBoxLayout(self.srv_details)
        sd_lay.setContentsMargins(0, 4, 0, 2)
        sd_lay.setSpacing(8)

        self.srv_info = QLabel("Нужен только если включена галочка «Переводить».")
        self.srv_info.setObjectName("MutedText")
        self.srv_info.setWordWrap(True)
        sd_lay.addWidget(self.srv_info)

        s_btns = QHBoxLayout()
        self.btn_start_srv = QPushButton("Запустить")
        self.btn_start_srv.setToolTip("Запустит локальный переводчик (или подключится к уже запущенному).")
        self.btn_start_srv.clicked.connect(self.server_start_requested.emit)
        self.btn_stop_srv = QPushButton("Выключить")
        self.btn_stop_srv.setToolTip(
            "Выключит переводчик, только если его запустил сам VoiceBridge (чужие программы не тронет)."
        )
        self.btn_stop_srv.clicked.connect(self.server_stop_requested.emit)
        s_btns.addWidget(self.btn_start_srv)
        s_btns.addWidget(self.btn_stop_srv)
        s_btns.addStretch(1)
        sd_lay.addLayout(s_btns)

        self.srv_details.setVisible(False)
        s_lay.addWidget(self.srv_details)
        lay.addWidget(self.srv_card)
        return page

    # ---------- Page 1: Files & Subtitles ----------
    def _build_files_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)

        title = QLabel("Обработка аудио и видео (субтитры SRT / ASS)")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        top_btns = QHBoxLayout()
        btn_add = QPushButton("Добавить файлы…")
        btn_add.clicked.connect(self._add_media_files)
        btn_rm = QPushButton("Убрать выбранные")
        btn_rm.clicked.connect(self._remove_selected_media)
        btn_clr = QPushButton("Очистить список")
        btn_clr.clicked.connect(lambda: self.files_list.clear())
        top_btns.addWidget(btn_add)
        top_btns.addWidget(btn_rm)
        top_btns.addWidget(btn_clr)
        top_btns.addStretch(1)
        lay.addLayout(top_btns)

        self.files_list = QListWidget()
        self.files_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files_list.setMaximumHeight(170)
        lay.addWidget(self.files_list)

        opts = QFrame()
        opts.setObjectName("Card")
        ol = QFormLayout(opts)
        ol.setContentsMargins(16, 14, 16, 14)

        self.files_preset_combo = QComboBox()
        ol.addRow("Пресет перевода:", self.files_preset_combo)

        out_row = QHBoxLayout()
        self.files_out_edit = QLineEdit()
        self.files_out_edit.setPlaceholderText("Пусто = рядом с исходным файлом")
        btn_out = QPushButton("Папка…")
        btn_out.clicked.connect(self._pick_files_out_dir)
        btn_open_out = QPushButton("Открыть")
        btn_open_out.clicked.connect(self._open_files_out_dir)
        out_row.addWidget(self.files_out_edit, 1)
        out_row.addWidget(btn_out)
        out_row.addWidget(btn_open_out)
        ol.addRow("Куда сохранять:", out_row)

        fmt_row = QHBoxLayout()
        self.chk_write_ass = QCheckBox("Создавать .ass")
        self.chk_write_ass.setChecked(True)
        self.chk_write_txt = QCheckBox("Создавать .txt")
        fmt_row.addWidget(self.chk_write_ass)
        fmt_row.addWidget(self.chk_write_txt)
        fmt_row.addStretch(1)
        ol.addRow("Форматы:", fmt_row)
        lay.addWidget(opts)

        act_row = QHBoxLayout()
        self.btn_files_start = QPushButton("Обработать файлы")
        self.btn_files_start.setObjectName("PrimaryBtn")
        self.btn_files_start.clicked.connect(self._emit_files_start)
        self.files_progress = QProgressBar()
        self.files_progress.setValue(0)
        act_row.addWidget(self.btn_files_start)
        act_row.addWidget(self.files_progress, 1)
        lay.addLayout(act_row)

        self.files_log = QPlainTextEdit()
        self.files_log.setReadOnly(True)
        self.files_log.setPlaceholderText("Лог обработки…")
        lay.addWidget(self.files_log, 1)
        return page

    # ---------- Page 2: History ----------
    def _build_history_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("История записей (только текст)")
        title.setObjectName("SectionTitle")
        self.hist_count_lbl = QLabel("Записей: 0")
        self.hist_count_lbl.setObjectName("MutedText")
        hdr.addWidget(title)
        hdr.addSpacing(10)
        hdr.addWidget(self.hist_count_lbl)
        hdr.addStretch(1)
        btn_del = QPushButton("Удалить выбранные")
        btn_del.clicked.connect(self._delete_selected_history)
        btn_clear = QPushButton("Очистить всё")
        btn_clear.setObjectName("DangerBtn")
        btn_clear.clicked.connect(self._clear_all_history)
        hdr.addWidget(btn_del)
        hdr.addWidget(btn_clear)
        lay.addLayout(hdr)

        self.hist_search = QLineEdit()
        self.hist_search.setClearButtonEnabled(True)
        self.hist_search.setPlaceholderText("Поиск по тексту, результату, пресету или модели…")
        self.hist_search.textChanged.connect(self._filter_history_table)
        lay.addWidget(self.hist_search)

        self.hist_table = QTableWidget(0, 4)
        self.hist_table.setHorizontalHeaderLabels(["Время", "Режим", "Распознано", "Готовый текст"])
        self.hist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hist_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.hist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hist_table.setAlternatingRowColors(True)
        self.hist_table.setShowGrid(False)
        self.hist_table.setWordWrap(False)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.verticalHeader().setDefaultSectionSize(34)
        self.hist_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.hist_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.hist_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.hist_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.hist_table.itemSelectionChanged.connect(self._on_history_selection)
        self.hist_table.cellDoubleClicked.connect(self._on_history_double_clicked)
        lay.addWidget(self.hist_table, 2)

        detail = QFrame()
        detail.setObjectName("Card")
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(14, 12, 14, 12)
        dl.setSpacing(8)

        self.hist_meta_lbl = QLabel("Выберите запись в таблице (двойной клик — копировать итог).")
        self.hist_meta_lbl.setObjectName("MutedText")
        self.hist_meta_lbl.setWordWrap(True)
        dl.addWidget(self.hist_meta_lbl)

        d_row = QHBoxLayout()
        self.hist_rerun_combo = QComboBox()
        self.hist_save_as_new = QCheckBox("Сохранить как новую запись")
        self.hist_save_as_new.setToolTip(
            "Если включено — при перепрогоне создаётся отдельная запись, а исходная остаётся в истории."
        )
        self.btn_hist_rerun = QPushButton("Перевести заново")
        self.btn_hist_rerun.setObjectName("PrimaryBtn")
        self.btn_hist_rerun.setEnabled(False)
        self.btn_hist_rerun.clicked.connect(self._rerun_selected_history)
        d_row.addWidget(QLabel("Перепрогнать:"))
        d_row.addWidget(self.hist_rerun_combo)
        d_row.addWidget(self.hist_save_as_new)
        d_row.addStretch(1)
        d_row.addWidget(self.btn_hist_rerun)
        dl.addLayout(d_row)

        tx_row = QHBoxLayout()
        tx_row.setSpacing(12)

        raw_col = QVBoxLayout()
        raw_col.setSpacing(4)
        raw_hdr = QHBoxLayout()
        raw_lbl = QLabel("Исходное распознавание")
        raw_lbl.setStyleSheet("font-weight: 600;")
        self.btn_copy_hist_raw = QPushButton("Копировать")
        self.btn_copy_hist_raw.setEnabled(False)
        self.btn_copy_hist_raw.clicked.connect(
            lambda: self.copy_text_requested.emit(self.hist_raw_view.toPlainText())
        )
        raw_hdr.addWidget(raw_lbl)
        raw_hdr.addStretch(1)
        raw_hdr.addWidget(self.btn_copy_hist_raw)
        raw_col.addLayout(raw_hdr)
        self.hist_raw_view = QPlainTextEdit()
        self.hist_raw_view.setReadOnly(True)
        self.hist_raw_view.setPlaceholderText("Распознанный текст…")
        raw_col.addWidget(self.hist_raw_view)

        final_col = QVBoxLayout()
        final_col.setSpacing(4)
        final_hdr = QHBoxLayout()
        final_lbl = QLabel("Готовый текст")
        final_lbl.setStyleSheet("font-weight: 600;")
        self.btn_copy_hist_final = QPushButton("Копировать итог")
        self.btn_copy_hist_final.setEnabled(False)
        self.btn_copy_hist_final.clicked.connect(
            lambda: self.copy_text_requested.emit(self.hist_final_view.toPlainText())
        )
        final_hdr.addWidget(final_lbl)
        final_hdr.addStretch(1)
        final_hdr.addWidget(self.btn_copy_hist_final)
        final_col.addLayout(final_hdr)
        self.hist_final_view = QPlainTextEdit()
        self.hist_final_view.setReadOnly(True)
        self.hist_final_view.setPlaceholderText("Готовый текст…")
        final_col.addWidget(self.hist_final_view)

        tx_row.addLayout(raw_col, 1)
        tx_row.addLayout(final_col, 1)
        dl.addLayout(tx_row)
        lay.addWidget(detail, 1)
        return page

    # ---------- Page 3: Presets ----------
    def _build_presets_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Пресеты очистки и перевода")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)
        btn_new = QPushButton("Новый пресет")
        btn_new.clicked.connect(self._new_preset)
        btn_reset = QPushButton("Сбросить по умолчанию")
        btn_reset.clicked.connect(self._reset_presets)
        hdr.addWidget(btn_new)
        hdr.addWidget(btn_reset)
        lay.addLayout(hdr)

        body = QHBoxLayout()
        self.preset_list = QListWidget()
        self.preset_list.setFixedWidth(240)
        self.preset_list.currentRowChanged.connect(self._load_preset_editor)
        body.addWidget(self.preset_list)

        ed = QFrame()
        ed.setObjectName("Card")
        fl = QFormLayout(ed)
        fl.setContentsMargins(16, 14, 16, 14)

        self.pe_name = QLineEdit()
        self.pe_short = QLineEdit()
        self.pe_src = QComboBox()
        self.pe_tgt = QComboBox()
        for code, lbl in SUPPORTED_LANGUAGES.items():
            self.pe_src.addItem(lbl, code)
        self.pe_tgt.addItem("Same (без перевода)", "same")
        for code, lbl in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self.pe_tgt.addItem(lbl, code)
        self.pe_temp = QDoubleSpinBox()
        self.pe_temp.setRange(0.0, 1.5)
        self.pe_temp.setSingleStep(0.05)
        self.pe_use_dict = QCheckBox("Применять Custom Dictionary")
        self.pe_use_llm = QCheckBox("Обрабатывать через LLM")
        self.pe_is_sub = QCheckBox("Режим субтитров (JSON batch)")
        self.pe_prompt = QPlainTextEdit()
        self.pe_prompt.setMinimumHeight(170)

        fl.addRow("Название:", self.pe_name)
        fl.addRow("Короткая метка (HUD):", self.pe_short)
        fl.addRow("Исходный язык:", self.pe_src)
        fl.addRow("Целевой язык:", self.pe_tgt)
        fl.addRow("Температура:", self.pe_temp)
        fl.addRow("", self.pe_use_dict)
        fl.addRow("", self.pe_use_llm)
        fl.addRow("", self.pe_is_sub)
        fl.addRow("Инструкция (prompt):", self.pe_prompt)

        pbtns = QHBoxLayout()
        btn_save_p = QPushButton("Сохранить пресет")
        btn_save_p.setObjectName("PrimaryBtn")
        btn_save_p.clicked.connect(self._save_current_preset)
        btn_del_p = QPushButton("Удалить пресет")
        btn_del_p.setObjectName("DangerBtn")
        btn_del_p.clicked.connect(self._delete_current_preset)
        pbtns.addWidget(btn_save_p)
        pbtns.addWidget(btn_del_p)
        pbtns.addStretch(1)
        fl.addRow("", pbtns)

        body.addWidget(ed, 1)
        lay.addLayout(body, 1)
        return page

    # ---------- Page 4: Custom Dictionary ----------
    def _build_dictionary_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Custom Dictionary (словарь замен)")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)
        btn_imp = QPushButton("Импорт JSON")
        btn_imp.clicked.connect(self._import_dict)
        btn_exp = QPushButton("Экспорт JSON")
        btn_exp.clicked.connect(self._export_dict)
        hdr.addWidget(btn_imp)
        hdr.addWidget(btn_exp)
        lay.addLayout(hdr)

        add_card = QFrame()
        add_card.setObjectName("Card")
        al = QHBoxLayout(add_card)
        al.setContentsMargins(14, 12, 14, 12)
        self.dict_heard_edit = QLineEdit()
        self.dict_heard_edit.setPlaceholderText("Когда слышит (через запятую): чикауке, чекаут")
        self.dict_rep_edit = QLineEdit()
        self.dict_rep_edit.setPlaceholderText("Заменять на: checkout")
        self.dict_case_chk = QCheckBox("Регистр")
        btn_add_rule = QPushButton("Добавить")
        btn_add_rule.setObjectName("PrimaryBtn")
        btn_add_rule.clicked.connect(self._add_dict_rule)
        al.addWidget(self.dict_heard_edit, 2)
        al.addWidget(self.dict_rep_edit, 1)
        al.addWidget(self.dict_case_chk)
        al.addWidget(btn_add_rule)
        lay.addWidget(add_card)

        self.dict_table = QTableWidget(0, 4)
        self.dict_table.setHorizontalHeaderLabels(["Вкл", "Варианты распознавания", "Замена", "Регистр"])
        self.dict_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.dict_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.dict_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.dict_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.dict_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.dict_table, 1)

        row_btns = QHBoxLayout()
        btn_toggle_rule = QPushButton("Вкл / Выкл")
        btn_toggle_rule.clicked.connect(self._toggle_dict_rule)
        btn_del_rule = QPushButton("Удалить правило")
        btn_del_rule.setObjectName("DangerBtn")
        btn_del_rule.clicked.connect(self._delete_dict_rule)
        row_btns.addWidget(btn_toggle_rule)
        row_btns.addWidget(btn_del_rule)
        row_btns.addStretch(1)
        lay.addLayout(row_btns)

        test_card = QFrame()
        test_card.setObjectName("Card")
        tl = QVBoxLayout(test_card)
        tl.setContentsMargins(14, 10, 14, 10)
        tl.addWidget(QLabel("Проверка замен в реальном времени:"))
        self.dict_test_in = QLineEdit()
        self.dict_test_in.setPlaceholderText("Введите фразу, например: в чикауке упала фетка на prot")
        self.dict_test_in.textChanged.connect(self._update_dict_preview)
        self.dict_test_out = QLabel("—")
        self.dict_test_out.setStyleSheet(f"color: {get_palette(self._theme).accent}; padding-top: 2px;")
        tl.addWidget(self.dict_test_in)
        tl.addWidget(self.dict_test_out)
        lay.addWidget(test_card)
        return page

    # ---------- Page 5: Settings ----------
    def _build_settings_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("PageBody")
        scroll.viewport().setObjectName("PageBody")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(14)

        title = QLabel("Настройки")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)

        # LLM card
        llm_card = QFrame()
        llm_card.setObjectName("Card")
        lf = QFormLayout(llm_card)
        lf.setContentsMargins(16, 14, 16, 14)

        self.st_llama_exe = QLineEdit()
        self.st_llm_model = QComboBox()
        self.st_llm_model.setEditable(True)
        btn_browse_model = QPushButton("Файл…")
        btn_browse_model.clicked.connect(self._browse_llm_model)
        mrow = QHBoxLayout()
        mrow.addWidget(self.st_llm_model, 1)
        mrow.addWidget(btn_browse_model)

        self.st_llm_backend = QComboBox()
        self.st_llm_backend.addItem("CPU (0 VRAM, рекомендуется при занятой GPU)", "cpu")
        self.st_llm_backend.addItem("Vulkan (GPU: NVIDIA / AMD / Intel)", "vulkan")
        self.st_llm_model_kind = QComboBox()
        self.st_llm_model_kind.addItem("Автоопределение по имени файла", "auto")
        self.st_llm_model_kind.addItem("Переводчик (HY-MT / TranslateGemma)", "mt")
        self.st_llm_model_kind.addItem("Универсальная (Instruct LLM)", "instruct")
        self.st_llm_host = QLineEdit()
        self.st_llm_port = QSpinBox()
        self.st_llm_port.setRange(1024, 65535)
        self.st_llm_port.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.st_llm_port.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.st_llm_threads = QSpinBox()
        self.st_llm_threads.setRange(1, 64)
        self.st_llm_threads.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.st_llm_threads.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.st_llm_ctx = QSpinBox()
        self.st_llm_ctx.setRange(512, 32768)
        self.st_llm_ctx.setSingleStep(512)
        self.st_llm_ctx.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.st_llm_ctx.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.st_llm_autostart = QCheckBox(
            "Автоматически запускать llama-server при старте, если он ещё не запущен"
        )
        self.st_local_only = QCheckBox(
            "Только локальная сеть (local_only: блокировать внешние API-адреса)"
        )

        lf.addRow("llama-server.exe:", self.st_llama_exe)
        lf.addRow("GGUF модель:", mrow)
        lf.addRow("LLM backend:", self.st_llm_backend)
        lf.addRow("Тип модели:", self.st_llm_model_kind)
        lf.addRow("Host:", self.st_llm_host)
        lf.addRow("Port:", self.st_llm_port)
        lf.addRow("Потоки CPU:", self.st_llm_threads)
        lf.addRow("Контекст:", self.st_llm_ctx)
        lf.addRow("", self.st_llm_autostart)
        lf.addRow("", self.st_local_only)
        lay.addWidget(llm_card)

        # ASR card
        asr_card = QFrame()
        asr_card.setObjectName("Card")
        af = QFormLayout(asr_card)
        af.setContentsMargins(16, 14, 16, 14)
        self._asr_form = af
        self.st_asr_provider = QComboBox()
        self.st_asr_provider.addItem("Авто (GigaAM RU+EN · Parakeet UK/EU · Whisper BE/JA/ZH)", "auto")
        self.st_asr_provider.addItem("GigaAM v4 e2e (onnx-asr, CPU: RU + EN)", "gigaam")
        self.st_asr_provider.addItem("sherpa-onnx (CPU: Parakeet + Whisper ONNX)", "sherpa_onnx")
        self.st_asr_provider.addItem("whisper.cpp (CPU/Vulkan, фикс. язык)", "whisper_cpp")
        self.st_asr_provider.addItem("parakeet.dll (легаси, только автоязык)", "parakeet")
        self.st_asr_auto_default = QComboBox()
        self.st_asr_auto_default.addItem("Parakeet v3 (25 языков — по умолчанию)", "parakeet")
        self.st_asr_auto_default.addItem("GigaAM v4 e2e (RU + EN)", "gigaam")
        self.st_asr_route_hint = QLabel()
        self.st_asr_route_hint.setWordWrap(True)
        self.st_asr_route_hint.setObjectName("Muted")
        asr_actions_row = QHBoxLayout()
        self.btn_manage_models = QPushButton("Управление моделями…")
        self.btn_manage_models.clicked.connect(self.model_manager_requested.emit)
        self.btn_toggle_asr_paths = QPushButton("Пути к моделям ⌄")
        self.btn_toggle_asr_paths.setCheckable(True)
        self.btn_toggle_asr_paths.toggled.connect(self._on_toggle_asr_paths)
        asr_actions_row.addWidget(self.btn_manage_models)
        asr_actions_row.addWidget(self.btn_toggle_asr_paths)
        asr_actions_row.addStretch(1)
        self.st_asr_device = QComboBox()
        self.st_asr_device.addItem("CPU (0 VRAM, рекомендуется)", "cpu")
        self.st_asr_device.addItem("Vulkan (GPU для whisper.cpp)", "vulkan")
        self.st_asr_device.addItem("CUDA (GPU для parakeet.dll)", "cuda")
        self.st_gigaam_model = QComboBox()
        self.st_gigaam_model.setEditable(True)
        self.st_gigaam_model.addItems(["gigaam-v4-e2e-rnnt", "gigaam-v4-e2e-ctc", "gigaam-v3-e2e-rnnt"])
        self.st_gigaam_dir = QLineEdit()
        self.st_parakeet_model = QLineEdit()
        self.st_sherpa_parakeet = QLineEdit()
        self.st_sherpa_whisper = QLineEdit()
        self.st_whisper_cli = QLineEdit()
        self.st_whisper_model = QLineEdit()
        self.st_mpv_path = QLineEdit()
        af.addRow("Движок ASR:", self.st_asr_provider)
        af.addRow("В «Auto» предпочитать:", self.st_asr_auto_default)
        af.addRow("Активная модель:", self.st_asr_route_hint)
        af.addRow("", asr_actions_row)
        af.addRow("Устройство ASR:", self.st_asr_device)
        af.addRow("GigaAM модель:", self.st_gigaam_model)
        af.addRow("GigaAM папка:", self.st_gigaam_dir)
        af.addRow("sherpa Parakeet папка:", self.st_sherpa_parakeet)
        af.addRow("sherpa Whisper папка:", self.st_sherpa_whisper)
        af.addRow("Parakeet GGUF:", self.st_parakeet_model)
        af.addRow("whisper-cli.exe:", self.st_whisper_cli)
        af.addRow("Whisper модель (.bin):", self.st_whisper_model)
        af.addRow("mpv.com (для видео):", self.st_mpv_path)
        for sig in (
            self.st_asr_provider.currentIndexChanged,
            self.st_asr_auto_default.currentIndexChanged,
            self.st_asr_device.currentIndexChanged,
            self.st_gigaam_model.currentTextChanged,
            self.st_gigaam_dir.textChanged,
            self.st_sherpa_parakeet.textChanged,
            self.st_sherpa_whisper.textChanged,
            self.st_parakeet_model.textChanged,
            self.st_whisper_cli.textChanged,
            self.st_whisper_model.textChanged,
        ):
            sig.connect(self._refresh_asr_settings_ui)
        lay.addWidget(asr_card)

        # UX card
        ux_card = QFrame()
        ux_card.setObjectName("Card")
        uf = QFormLayout(ux_card)
        uf.setContentsMargins(16, 14, 16, 14)
        self.st_theme = QComboBox()
        self.st_theme.addItem("Тёмная (Obsidian + Amber)", "dark")
        self.st_theme.addItem("Светлая (Warm Paper + Tangerine)", "light")
        self.st_hotkey = QLineEdit()
        self.st_hotkey.setPlaceholderText("<alt>+<win>")
        self.btn_hotkey_capture = QPushButton("Записать клавиши")
        self.btn_hotkey_capture.setCheckable(True)
        self.btn_hotkey_capture.setToolTip(
            "Нажмите и сразу зажмите нужное сочетание на клавиатуре (Esc — отмена)"
        )
        self.btn_hotkey_capture.clicked.connect(self._on_hotkey_capture_clicked)
        hotkey_row = QHBoxLayout()
        hotkey_row.addWidget(self.st_hotkey, 1)
        hotkey_row.addWidget(self.btn_hotkey_capture)
        self.st_mic = QComboBox()
        mic_row = QHBoxLayout()
        mic_row.addWidget(self.st_mic, 1)
        self.btn_mic_refresh = QPushButton("Обновить")
        self.btn_mic_refresh.clicked.connect(self._on_mic_refresh_clicked)
        self.btn_mic_test = QPushButton("Тест микрофона")
        self.btn_mic_test.setCheckable(True)
        self.btn_mic_test.clicked.connect(self._on_mic_test_clicked)
        mic_row.addWidget(self.btn_mic_refresh)
        mic_row.addWidget(self.btn_mic_test)

        self.mic_level_bar = QProgressBar()
        self.mic_level_bar.setRange(0, 100)
        self.mic_level_bar.setValue(0)
        self.mic_level_bar.setFormat("%p%")
        self.mic_test_lbl = QLabel("Нажмите «Тест микрофона» и скажите пару слов.")
        self.mic_test_lbl.setObjectName("MutedText")

        self.st_autopaste = QCheckBox("Автовставка Ctrl+V (результат остаётся в буфере)")
        self.st_sound_feedback = QCheckBox("Короткий звуковой сигнал при старте и остановке записи")
        self.st_live_preview = QCheckBox("Живой предпросмотр речи во время записи (на лету)")
        self.st_paste_delay = QSpinBox()
        self.st_paste_delay.setRange(0, 1500)
        self.st_paste_delay.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.st_paste_delay.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.st_show_overlay = QCheckBox("Показывать плавающий HUD-оверлей")
        self.st_start_min = QCheckBox("Запускать свёрнутым в трей")
        uf.addRow("Тема интерфейса:", self.st_theme)
        uf.addRow("Глобальный хоткей (Toggle):", hotkey_row)
        uf.addRow("Микрофон:", mic_row)
        uf.addRow("Уровень сигнала:", self.mic_level_bar)
        uf.addRow("", self.mic_test_lbl)
        uf.addRow("Задержка перед Ctrl+V (мс):", self.st_paste_delay)
        uf.addRow("", self.st_autopaste)
        uf.addRow("", self.st_sound_feedback)
        uf.addRow("", self.st_live_preview)
        uf.addRow("", self.st_show_overlay)
        uf.addRow("", self.st_start_min)
        lay.addWidget(ux_card)

        btn_save = QPushButton("Сохранить настройки")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.clicked.connect(self._save_settings)
        lay.addWidget(btn_save, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

        # Block mouse-wheel scrolling from silently changing numbers or dropdowns in Settings
        for w in (
            self.st_llm_model,
            self.st_llm_backend,
            self.st_llm_model_kind,
            self.st_llm_port,
            self.st_llm_threads,
            self.st_llm_ctx,
            self.st_asr_provider,
            self.st_asr_auto_default,
            self.st_asr_device,
            self.st_gigaam_model,
            self.st_theme,
            self.st_mic,
            self.st_paste_delay,
        ):
            w.installEventFilter(self._no_wheel_filter)

        scroll.setWidget(inner)
        return scroll

    # ---------- Sync helpers ----------
    def apply_theme(self, theme: str = "dark") -> None:
        self._theme = "light" if (theme or "").strip().lower() == "light" else "dark"
        pal = get_palette(self._theme)
        self.btn_theme_toggle.setText("☀" if self._theme == "dark" else "☾")
        self.btn_theme_toggle.setToolTip(
            "Переключить на светлую тему" if self._theme == "dark" else "Переключить на тёмную тему"
        )
        self.dict_test_out.setStyleSheet(f"color: {pal.accent}; padding-top: 2px;")
        self._refresh_asr_settings_ui()
        ti = self.st_theme.findData(self._theme)
        if ti >= 0 and self.st_theme.currentIndex() != ti:
            self.st_theme.blockSignals(True)
            self.st_theme.setCurrentIndex(ti)
            self.st_theme.blockSignals(False)
        if self._last_server_status is not None:
            self.update_server_status(self._last_server_status)
        self._apply_mic_label_color()

    def _on_theme_toggle_clicked(self) -> None:
        next_theme = "light" if self._theme == "dark" else "dark"
        self.apply_theme(next_theme)
        self.theme_changed.emit(next_theme)

    def _on_compute_toggled(self, checked: bool) -> None:
        mode = "vulkan" if checked else "cpu"
        self.btn_compute_toggle.setText("Режим: GPU" if checked else "Режим: CPU")
        self.compute_mode_changed.emit(mode)

    def sync_compute_button(self, backend: str) -> None:
        is_gpu = (backend or "cpu").strip().lower() == "vulkan"
        self.btn_compute_toggle.blockSignals(True)
        self.btn_compute_toggle.setChecked(is_gpu)
        self.btn_compute_toggle.setText("Режим: GPU" if is_gpu else "Режим: CPU")
        self.btn_compute_toggle.blockSignals(False)

    def _apply_mic_label_color(self) -> None:
        pal = get_palette(self._theme)
        if self._last_mic_color_role == "error":
            color = pal.err_fg
        elif self._last_mic_color_role == "warn":
            color = pal.warn_fg
        else:
            color = pal.text_muted
        self.status_mic_lbl.setStyleSheet(f"color: {color}; font-size: 12px;")

    def update_server_status(self, st: ServerStatus) -> None:
        self._last_server_status = st
        pal = get_palette(self._theme)
        if st.state == "ready_external":
            badge, sym, color = "Внешний", "◇", pal.external_fg
            hint = "Работает через уже запущенный переводчик на этом ПК (при выходе мы его не закроем)."
        elif st.state == "ready_owned":
            badge, sym, color = "Включён", "●", pal.ok_fg
            hint = "Переводчик готов к работе."
        elif st.state == "starting":
            badge, sym, color = "Загрузка…", "◐", pal.warn_fg
            hint = "Загружаю модель перевода — это займёт пару секунд…"
        elif st.state == "error":
            badge, sym, color = "Ошибка", "▲", pal.err_fg
            hint = st.message or "Не удалось запустить переводчик."
        else:
            badge, sym, color = "Выключен", "○", pal.idle_fg
            hint = "Выключен (включается автоматически, когда нужна галочка «Переводить»)."

        self.srv_badge.setText(f"{sym} {badge}")
        self.srv_badge.setStyleSheet(
            f"background: {pal.badge_bg}; border: 1.5px solid {color}; color: {color}; "
            "border-radius: 10px; padding: 2px 10px; font-size: 12px; font-weight: 600;"
        )
        # Keep the translator bar calm when stopped; highlight subtly only when active or errored
        want_accent = st.state in ("ready_owned", "ready_external", "starting") or self.mode_translate_chk.isChecked()
        new_obj = "AccentCard" if want_accent else "Card"
        if self.srv_card.objectName() != new_obj:
            self.srv_card.setObjectName(new_obj)
            self.srv_card.style().unpolish(self.srv_card)
            self.srv_card.style().polish(self.srv_card)
        if st.state == "error":
            self._set_srv_expanded(True)

        self.btn_srv_quick_start.setVisible(st.state in ("stopped", "error") and not self._srv_expanded)

        model_info = f"Модель: {st.active_model}" if st.active_model else ""
        tech = " · ".join(x for x in (model_info, st.base_url) if x)
        self.srv_info.setText(f"{hint}\n{tech}" if tech else hint)
        self.sidebar_server_lbl.setText(f"{sym} Переводчик: {badge.lower()}")
        self.sidebar_server_lbl.setToolTip(f"Переводчик: {badge}")
        self.sidebar_server_lbl.setStyleSheet(f"color: {color}; font-size: 12px; font-weight: 600;")
        # Show only the single relevant action button (no clutter when already running!)
        self.btn_start_srv.setVisible(st.state in ("stopped", "error"))
        self.btn_stop_srv.setVisible(st.we_started and st.state in ("ready_owned", "starting"))
        self.btn_stop_srv.setEnabled(st.we_started and st.state in ("ready_owned", "starting"))

    def set_dictation_state(self, state: str, message: str = "") -> None:
        if state == "recording":
            self.btn_record.setText("Остановить запись")
            self.asr_state_lbl.setText(message or "Идёт запись с микрофона…")
        elif state == "transcribing":
            self.btn_record.setText("Распознаю…")
            self.asr_state_lbl.setText(message or "Превращаю речь в текст…")
        elif state == "translating":
            self.btn_record.setText("Перевожу…")
            self.asr_state_lbl.setText(message or "Очищаю и перевожу текст…")
        elif state == "error":
            self.btn_record.setText("Начать запись")
            self.asr_state_lbl.setText(message or "Ошибка")
        else:
            self.btn_record.setText("Начать запись")
            self.asr_state_lbl.setText(message or "Готово к диктовке.")

    def set_last_result(self, entry: HistoryEntry) -> None:
        self.last_raw_edit.setPlainText(entry.raw_text)
        self.last_final_edit.setPlainText(entry.final_text)

    def set_live_preview_text(self, raw_text: str, final_text: str = "") -> None:
        """Show live transcribed (and optionally translated) preview while recording."""
        if raw_text:
            self.last_raw_edit.setPlainText(f"{raw_text} …")
        if final_text:
            self.last_final_edit.setPlainText(f"{final_text} …")

    def set_server_backend_label(self, label: str) -> None:
        if "нет Vulkan" in label:
            short = "CPU (нет Vulkan-сборки)"
        elif "Vulkan" in label:
            short = "на видеокарте (Vulkan)"
        else:
            short = "локально · CPU / 0 VRAM"
        self.srv_title_lbl.setText(f"Переводчик · {short}")
        self.srv_title_lbl.setToolTip(f"Технический движок: {label}")

    def _toggle_srv_details(self) -> None:
        self._set_srv_expanded(not self._srv_expanded)

    def _set_srv_expanded(self, expanded: bool) -> None:
        self._srv_expanded = bool(expanded)
        self.srv_details.setVisible(self._srv_expanded)
        self.btn_srv_expand.setText("Свернуть ⌃" if self._srv_expanded else "Подробнее ⌄")
        stopped_or_err = self._last_server_status is None or self._last_server_status.state in ("stopped", "error")
        self.btn_srv_quick_start.setVisible(stopped_or_err and not self._srv_expanded)

    def set_asr_capabilities(self, supports_forced_lang: bool) -> None:
        self._asr_supports_forced_lang = bool(supports_forced_lang)
        self._refresh_mode_hint()

    def sync_mode(self, mode: ModeConfig) -> None:
        self.mode_src_combo.blockSignals(True)
        self.mode_translate_chk.blockSignals(True)
        self.mode_tgt_combo.blockSignals(True)
        self.mode_cleanup_chk.blockSignals(True)

        self.mode_src_combo.setCurrentIndex(max(0, self.mode_src_combo.findData(mode.source_lang)))
        self.mode_translate_chk.setChecked(bool(mode.translate_enabled))
        self.mode_tgt_combo.setCurrentIndex(max(0, self.mode_tgt_combo.findData(mode.target_lang)))
        self.mode_tgt_combo.setEnabled(bool(mode.translate_enabled))
        self.mode_cleanup_chk.setChecked(bool(mode.cleanup_enabled))

        self.mode_src_combo.blockSignals(False)
        self.mode_translate_chk.blockSignals(False)
        self.mode_tgt_combo.blockSignals(False)
        self.mode_cleanup_chk.blockSignals(False)
        self._refresh_mode_hint()

    def _refresh_mode_hint(self) -> None:
        src = str(self.mode_src_combo.currentData() or "auto")
        tgt = str(self.mode_tgt_combo.currentData() or "en")
        tr = self.mode_translate_chk.isChecked()
        cl = self.mode_cleanup_chk.isChecked()
        parts: list[str] = []
        if tr:
            src_lbl = "Auto" if src == "auto" else src.upper()
            clean_note = " + очистка" if cl else ""
            parts.append(f"Перевод: {src_lbl} → {tgt.upper()}{clean_note}.")
        elif cl:
            kind = detect_model_kind(self._settings.llm_model_path, override=self._settings.llm_model_kind)
            if kind == "mt":
                parts.append("Очистка: быстрый фильтр (0 мс), переводчик не нужен.")
        if src in ("be", "ja", "zh") and not self._asr_supports_forced_lang:
            parts.append("Для BE/JA/ZH подключите Whisper.")
        route = describe_asr_route(self._settings, src)
        parts.append(f"ASR: {route}.")
        self.mode_hint_lbl.setText(" ".join(parts) or "Перевод выкл. → текст останется на языке речи.")
        if hasattr(self, "_asr_form"):
            self._refresh_asr_settings_ui()

    def _draft_asr_settings(self) -> AppSettings:
        return AppSettings(
            asr_provider=str(self.st_asr_provider.currentData() or "auto"),
            asr_auto_default=str(self.st_asr_auto_default.currentData() or "parakeet"),
            asr_device=str(self.st_asr_device.currentData() or "cpu"),
            gigaam_model_dir=self.st_gigaam_dir.text().strip(),
            gigaam_model_name=self.st_gigaam_model.currentText().strip() or "gigaam-v4-e2e-rnnt",
            gigaam_quantization=self._settings.gigaam_quantization,
            parakeet_model_path=self.st_parakeet_model.text().strip(),
            parakeet_cpu_dir=self._settings.parakeet_cpu_dir,
            parakeet_cuda_dir=self._settings.parakeet_cuda_dir,
            sherpa_parakeet_dir=self.st_sherpa_parakeet.text().strip(),
            sherpa_whisper_dir=self.st_sherpa_whisper.text().strip(),
            asr_threads=self._settings.asr_threads,
            whisper_cli_exe=self.st_whisper_cli.text().strip(),
            whisper_model_path=self.st_whisper_model.text().strip(),
        )

    def _on_toggle_asr_paths(self, expanded: bool) -> None:
        self.btn_toggle_asr_paths.setText("Скрыть пути ⌃" if expanded else "Пути к моделям ⌄")
        self._refresh_asr_settings_ui()

    def _refresh_asr_settings_ui(self, *_args) -> None:
        if not hasattr(self, "_asr_form"):
            return
        draft = self._draft_asr_settings()
        provider = (draft.asr_provider or "auto").strip().lower()
        statuses = asr_model_statuses(draft)
        src = str(self.mode_src_combo.currentData() or self._settings.source_lang or "auto")
        src_lbl = "Auto" if src == "auto" else src.upper()
        active_route = describe_asr_route(draft, src)
        show_paths = self.btn_toggle_asr_paths.isChecked()

        self._asr_form.setRowVisible(self.st_asr_auto_default, provider == "auto")
        self._asr_form.setRowVisible(self.st_asr_device, provider in ("whisper_cpp", "parakeet"))
        self._asr_form.setRowVisible(self.st_gigaam_model, show_paths and provider in ("auto", "gigaam"))
        self._asr_form.setRowVisible(self.st_gigaam_dir, show_paths and provider in ("auto", "gigaam"))
        self._asr_form.setRowVisible(self.st_sherpa_parakeet, show_paths and provider in ("auto", "sherpa_onnx"))
        self._asr_form.setRowVisible(self.st_sherpa_whisper, show_paths and provider in ("auto", "sherpa_onnx"))
        self._asr_form.setRowVisible(self.st_parakeet_model, provider == "parakeet")
        show_wcpp = provider == "whisper_cpp" or (show_paths and provider == "auto" and statuses["whisper_cpp"])
        self._asr_form.setRowVisible(self.st_whisper_cli, show_wcpp)
        self._asr_form.setRowVisible(self.st_whisper_model, show_wcpp)

        def _mark(ok: bool, name: str) -> str:
            return f"{'✓' if ok else '✗'} {name}"

        badges = "  ·  ".join(
            [
                _mark(statuses["gigaam"], "GigaAM v4"),
                _mark(statuses["sherpa_parakeet"], "Parakeet ONNX"),
                _mark(statuses["sherpa_whisper"], "Whisper ONNX"),
            ]
        )
        lines = [f"Сейчас для «{src_lbl}» → {active_route}"]
        if provider == "auto":
            lines.append("Авто: RU/EN → GigaAM · UK/EU → Parakeet · BE/JA/ZH → Whisper")
        lines.append(f"На диске: {badges}")
        self.st_asr_route_hint.setText("\n".join(lines))
        pal = get_palette(self._theme)
        self.st_asr_route_hint.setStyleSheet(
            f"color: {pal.accent}; background: {pal.badge_bg}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; padding: 6px 10px;"
        )

    def _on_mode_control_changed(self, *_args) -> None:
        tr = self.mode_translate_chk.isChecked()
        self.mode_tgt_combo.setEnabled(tr)
        # Auto-expand translator details when translation is turned on; collapse softly when turned off
        if tr:
            self._set_srv_expanded(True)
        elif self._last_server_status is None or self._last_server_status.state != "error":
            self._set_srv_expanded(False)
        mode = ModeConfig(
            source_lang=str(self.mode_src_combo.currentData() or "auto"),
            translate_enabled=tr,
            target_lang=str(self.mode_tgt_combo.currentData() or "en"),
            cleanup_enabled=self.mode_cleanup_chk.isChecked(),
        )
        self._refresh_mode_hint()
        self.mode_changed.emit(mode)

    def sync_presets(self, presets: list[Preset], active_id: str) -> None:
        self._presets = list(presets)

        self.files_preset_combo.clear()
        for p in self._presets:
            if p.is_subtitle_preset or p.use_llm:
                self.files_preset_combo.addItem(p.name, p.id)
        sub_idx = self.files_preset_combo.findData("en_to_ru_subtitles")
        if sub_idx >= 0:
            self.files_preset_combo.setCurrentIndex(sub_idx)

        self.hist_rerun_combo.clear()
        for p in self._presets:
            if not p.is_subtitle_preset:
                self.hist_rerun_combo.addItem(p.name, p.id)

        self.preset_list.blockSignals(True)
        self.preset_list.clear()
        for p in self._presets:
            self.preset_list.addItem(p.name)
        self.preset_list.blockSignals(False)
        if self._presets:
            self.preset_list.setCurrentRow(0)
            self._load_preset_editor(0)

    def sync_history(self, entries: list[HistoryEntry]) -> None:
        self._history_entries = list(entries)
        self._filter_history_table(self.hist_search.text())

    def sync_dictionary(self, rules: list[DictionaryRule]) -> None:
        self._rules = list(rules)
        self.dict_table.setRowCount(len(self._rules))
        for row, r in enumerate(self._rules):
            en_item = QTableWidgetItem("Да" if r.enabled else "Нет")
            en_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.dict_table.setItem(row, 0, en_item)
            self.dict_table.setItem(row, 1, QTableWidgetItem(", ".join(r.heard)))
            self.dict_table.setItem(row, 2, QTableWidgetItem(r.replace_with))
            cs_item = QTableWidgetItem("Да" if r.case_sensitive else "Нет")
            cs_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.dict_table.setItem(row, 3, cs_item)
        self._update_dict_preview(self.dict_test_in.text())

    def sync_settings(self, s: AppSettings) -> None:
        self._settings = s
        self.st_llama_exe.setText(s.llama_server_exe)
        self.st_llm_model.clear()
        for m in s.extra_known_models():
            self.st_llm_model.addItem(m)
        if self.st_llm_model.findText(s.llm_model_path) < 0:
            self.st_llm_model.addItem(s.llm_model_path)
        self.st_llm_model.setCurrentText(s.llm_model_path)
        self.st_llm_backend.setCurrentIndex(max(0, self.st_llm_backend.findData(s.llm_backend)))
        self.st_llm_model_kind.setCurrentIndex(max(0, self.st_llm_model_kind.findData(s.llm_model_kind)))
        self.st_llm_host.setText(s.llm_host)
        self.st_llm_port.setValue(s.llm_port)
        self.st_llm_threads.setValue(s.llm_threads)
        self.st_llm_ctx.setValue(s.llm_context)
        self.st_llm_autostart.setChecked(s.llm_auto_start)
        self.st_local_only.setChecked(s.local_only)
        self.st_asr_provider.setCurrentIndex(max(0, self.st_asr_provider.findData(s.asr_provider)))
        self.st_asr_auto_default.setCurrentIndex(
            max(0, self.st_asr_auto_default.findData(s.asr_auto_default))
        )
        di = self.st_asr_device.findData(s.asr_device)
        self.st_asr_device.setCurrentIndex(max(0, di))
        if self.st_gigaam_model.findText(s.gigaam_model_name) < 0 and s.gigaam_model_name:
            self.st_gigaam_model.addItem(s.gigaam_model_name)
        self.st_gigaam_model.setCurrentText(s.gigaam_model_name or "gigaam-v4-e2e-rnnt")
        self.st_gigaam_dir.setText(s.gigaam_model_dir)
        self.st_parakeet_model.setText(s.parakeet_model_path)
        self.st_sherpa_parakeet.setText(s.sherpa_parakeet_dir)
        self.st_sherpa_whisper.setText(s.sherpa_whisper_dir)
        self.st_whisper_cli.setText(s.whisper_cli_exe)
        self.st_whisper_model.setText(s.whisper_model_path)
        self.st_mpv_path.setText(s.mpv_path)
        self._refresh_asr_settings_ui()
        self.st_hotkey.setText(s.hotkey)
        self.hotkey_badge.setText(f"Хоткей: {s.hotkey}")
        self.apply_theme(s.theme)
        self.sync_mode(s.current_mode())
        self.refresh_mic_list(refresh_audio=False, preferred_name=s.mic_device_name, preferred_index=s.mic_device)
        self.st_autopaste.setChecked(s.auto_paste)
        self.st_sound_feedback.setChecked(s.sound_feedback)
        self.st_live_preview.setChecked(s.live_preview)
        self.st_paste_delay.setValue(s.paste_delay_ms)
        self.sync_compute_button(s.llm_backend)
        self.st_show_overlay.setChecked(s.show_overlay)
        self.st_start_min.setChecked(s.start_minimized)

    def append_files_log(self, text: str) -> None:
        self.files_log.appendPlainText(text)

    def set_files_progress(self, pct: int, busy: bool) -> None:
        self.files_progress.setValue(max(0, min(100, pct)))
        self.btn_files_start.setEnabled(not busy)

    # ---------- Internal slots ----------
    def _add_media_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Выберите аудио или видео",
            "",
            "Media (*.mp4 *.mkv *.mov *.avi *.webm *.mp3 *.wav *.m4a *.ogg *.flac);;All (*.*)",
        )
        existing = {self.files_list.item(i).text() for i in range(self.files_list.count())}
        for f in files:
            if f not in existing:
                self.files_list.addItem(QListWidgetItem(f))

    def _remove_selected_media(self) -> None:
        for item in self.files_list.selectedItems():
            self.files_list.takeItem(self.files_list.row(item))

    def _pick_files_out_dir(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка для сохранения субтитров")
        if d:
            self.files_out_edit.setText(d)

    def _open_files_out_dir(self) -> None:
        d = self.files_out_edit.text().strip()
        if not d and self.files_list.count() > 0:
            d = str(Path(self.files_list.item(0).text()).parent)
        if d and Path(d).is_dir():
            os.startfile(d)

    def _emit_files_start(self) -> None:
        paths = [self.files_list.item(i).text() for i in range(self.files_list.count())]
        if not paths:
            QMessageBox.information(self, APP_NAME, "Добавьте хотя бы один аудио/видеофайл.")
            return
        pid = str(self.files_preset_combo.currentData() or "en_to_ru_subtitles")
        self.files_log.clear()
        self.files_start_requested.emit(
            paths,
            pid,
            self.files_out_edit.text().strip(),
            self.chk_write_ass.isChecked(),
            self.chk_write_txt.isChecked(),
        )

    def _filter_history_table(self, query: str) -> None:
        prev_id = self._selected_entry_id
        q = query.strip().lower()
        filtered = [
            e
            for e in self._history_entries
            if not q
            or q in e.raw_text.lower()
            or q in e.final_text.lower()
            or q in e.preset_name.lower()
            or q in (e.asr_model or "").lower()
            or q in (e.llm_model or "").lower()
        ]
        total = len(self._history_entries)
        if q:
            self.hist_count_lbl.setText(f"Найдено: {len(filtered)} из {total}")
        else:
            self.hist_count_lbl.setText(f"Записей: {total}")

        def _preview(text: str, limit: int = 110) -> str:
            one_line = " ".join((text or "").split())
            return (one_line[:limit] + "…") if len(one_line) > limit else one_line

        self.hist_table.setRowCount(len(filtered))
        reselect_row = -1
        for row, e in enumerate(filtered):
            ts = e.created_at
            try:
                ts = datetime.fromisoformat(e.created_at).astimezone().strftime("%d.%m %H:%M")
            except Exception:
                pass
            t_item = QTableWidgetItem(ts)
            t_item.setData(Qt.ItemDataRole.UserRole, e.id)
            mode_item = QTableWidgetItem(e.preset_name)
            raw_item = QTableWidgetItem(_preview(e.raw_text))
            raw_item.setToolTip(e.raw_text)
            final_item = QTableWidgetItem(_preview(e.final_text))
            final_item.setToolTip(e.final_text)
            self.hist_table.setItem(row, 0, t_item)
            self.hist_table.setItem(row, 1, mode_item)
            self.hist_table.setItem(row, 2, raw_item)
            self.hist_table.setItem(row, 3, final_item)
            if prev_id is not None and e.id == prev_id:
                reselect_row = row

        if reselect_row >= 0:
            self.hist_table.selectRow(reselect_row)
        elif filtered:
            self.hist_table.selectRow(0)
        else:
            self._selected_entry_id = None
            self.hist_raw_view.clear()
            self.hist_final_view.clear()
            self.hist_meta_lbl.setText(
                "Ничего не найдено по запросу." if q else "История пока пуста."
            )
            self.btn_hist_rerun.setEnabled(False)
            self.btn_copy_hist_raw.setEnabled(False)
            self.btn_copy_hist_final.setEnabled(False)

    def _on_history_selection(self) -> None:
        rows = self.hist_table.selectionModel().selectedRows()
        if not rows:
            self._selected_entry_id = None
            self.hist_raw_view.clear()
            self.hist_final_view.clear()
            self.hist_meta_lbl.setText("Выберите запись в таблице (двойной клик — копировать итог).")
            self.btn_hist_rerun.setEnabled(False)
            self.btn_copy_hist_raw.setEnabled(False)
            self.btn_copy_hist_final.setEnabled(False)
            return
        item = self.hist_table.item(rows[0].row(), 0)
        if item is None:
            return
        eid = item.data(Qt.ItemDataRole.UserRole)
        self._selected_entry_id = int(eid)
        for e in self._history_entries:
            if e.id == self._selected_entry_id:
                self.hist_raw_view.setPlainText(e.raw_text)
                self.hist_final_view.setPlainText(e.final_text)
                ts = e.created_at
                try:
                    ts = datetime.fromisoformat(e.created_at).astimezone().strftime("%d.%m.%Y %H:%M:%S")
                except Exception:
                    pass
                meta_parts = [ts, e.preset_name]
                if e.duration_sec > 0:
                    meta_parts.append(f"{e.duration_sec:.1f} с")
                if e.asr_model:
                    meta_parts.append(f"ASR: {e.asr_model}")
                if e.llm_model:
                    meta_parts.append(f"LLM: {e.llm_model}")
                self.hist_meta_lbl.setText("  ·  ".join(meta_parts))
                self.btn_hist_rerun.setEnabled(True)
                self.btn_copy_hist_raw.setEnabled(bool(e.raw_text.strip()))
                self.btn_copy_hist_final.setEnabled(bool(e.final_text.strip()))
                break

    def _on_history_double_clicked(self, row: int, _col: int) -> None:
        item = self.hist_table.item(row, 0)
        if item is None:
            return
        eid = int(item.data(Qt.ItemDataRole.UserRole))
        for e in self._history_entries:
            if e.id == eid:
                text = e.final_text.strip() or e.raw_text.strip()
                if text:
                    self.copy_text_requested.emit(text)
                break

    def _rerun_selected_history(self) -> None:
        if self._selected_entry_id is None:
            return
        pid = str(self.hist_rerun_combo.currentData() or "")
        if pid:
            self.history_rerun_requested.emit(
                self._selected_entry_id,
                pid,
                self.hist_save_as_new.isChecked(),
            )

    def _delete_selected_history(self) -> None:
        rows = self.hist_table.selectionModel().selectedRows()
        ids: list[int] = []
        for r in rows:
            item = self.hist_table.item(r.row(), 0)
            if item is not None:
                ids.append(int(item.data(Qt.ItemDataRole.UserRole)))
        if ids:
            self.history_delete_requested.emit(ids)

    def _clear_all_history(self) -> None:
        if not self._history_entries:
            return
        ans = QMessageBox.question(
            self,
            "Очистить историю",
            f"Удалить все записи истории ({len(self._history_entries)})?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.history_clear_requested.emit()

    def _load_preset_editor(self, row: int) -> None:
        if row < 0 or row >= len(self._presets):
            self._editing_preset_idx = -1
            return
        self._editing_preset_idx = row
        p = self._presets[row]
        self.pe_name.setText(p.name)
        self.pe_short.setText(p.short_label)
        self.pe_src.setCurrentIndex(max(0, self.pe_src.findData(p.source_lang)))
        self.pe_tgt.setCurrentIndex(max(0, self.pe_tgt.findData(p.target_lang)))
        self.pe_temp.setValue(p.temperature)
        self.pe_use_dict.setChecked(p.use_dictionary)
        self.pe_use_llm.setChecked(p.use_llm)
        self.pe_is_sub.setChecked(p.is_subtitle_preset)
        self.pe_prompt.setPlainText(p.system_prompt)

    def _new_preset(self) -> None:
        pid = f"custom_{int(datetime.now().timestamp())}"
        self._presets.append(
            Preset(
                id=pid,
                name="Новый пресет",
                short_label="Custom",
                source_lang="ru",
                target_lang="en",
                system_prompt="Clean filler words and translate into clear English. Return ONLY the result.",
            )
        )
        self.presets_saved.emit(list(self._presets))
        self.preset_list.setCurrentRow(len(self._presets) - 1)

    def _save_current_preset(self) -> None:
        if self._editing_preset_idx < 0 or self._editing_preset_idx >= len(self._presets):
            return
        old = self._presets[self._editing_preset_idx]
        self._presets[self._editing_preset_idx] = Preset(
            id=old.id,
            name=self.pe_name.text().strip() or old.name,
            short_label=self.pe_short.text().strip() or old.short_label,
            source_lang=str(self.pe_src.currentData() or "auto"),
            target_lang=str(self.pe_tgt.currentData() or "same"),
            system_prompt=self.pe_prompt.toPlainText().strip(),
            temperature=float(self.pe_temp.value()),
            use_dictionary=self.pe_use_dict.isChecked(),
            use_llm=self.pe_use_llm.isChecked(),
            is_subtitle_preset=self.pe_is_sub.isChecked(),
        )
        self.presets_saved.emit(list(self._presets))

    def _delete_current_preset(self) -> None:
        if len(self._presets) <= 1 or self._editing_preset_idx < 0:
            return
        self._presets.pop(self._editing_preset_idx)
        self.presets_saved.emit(list(self._presets))

    def _reset_presets(self) -> None:
        self._presets = default_presets()
        self.presets_saved.emit(list(self._presets))

    def _add_dict_rule(self) -> None:
        heard = [x.strip() for x in self.dict_heard_edit.text().split(",") if x.strip()]
        rep = self.dict_rep_edit.text().strip()
        if not heard or not rep:
            return
        self._rules.append(
            DictionaryRule(
                heard=heard,
                replace_with=rep,
                case_sensitive=self.dict_case_chk.isChecked(),
                enabled=True,
            )
        )
        self.dict_heard_edit.clear()
        self.dict_rep_edit.clear()
        self.dictionary_saved.emit(list(self._rules))

    def _toggle_dict_rule(self) -> None:
        rows = sorted({i.row() for i in self.dict_table.selectedItems()})
        for r in rows:
            if 0 <= r < len(self._rules):
                self._rules[r].enabled = not self._rules[r].enabled
        if rows:
            self.dictionary_saved.emit(list(self._rules))

    def _delete_dict_rule(self) -> None:
        rows = sorted({i.row() for i in self.dict_table.selectedItems()}, reverse=True)
        for r in rows:
            if 0 <= r < len(self._rules):
                self._rules.pop(r)
        if rows:
            self.dictionary_saved.emit(list(self._rules))

    def _import_dict(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт словаря JSON", "", "JSON (*.json)")
        if not path:
            return
        try:
            imported = import_dictionary_json(Path(path))
            if imported:
                self._rules.extend(imported)
                self.dictionary_saved.emit(list(self._rules))
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Ошибка импорта: {exc}")

    def _export_dict(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Экспорт словаря JSON", "voicebridge-dictionary.json", "JSON (*.json)"
        )
        if not path:
            return
        try:
            export_dictionary_json(self._rules, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Ошибка экспорта: {exc}")

    def _update_dict_preview(self, text: str) -> None:
        if not text:
            self.dict_test_out.setText("—")
            return
        res, hits = apply_dictionary(text, self._rules)
        self.dict_test_out.setText(f"{res}  (замен: {hits})")

    def _browse_llm_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Выберите модель GGUF", "", "GGUF (*.gguf)")
        if path:
            self.st_llm_model.setCurrentText(path)

    def set_mic_test_state(self, running: bool, message: str = "") -> None:
        self.btn_mic_test.blockSignals(True)
        self.btn_mic_test.setChecked(running)
        self.btn_mic_test.setText("Остановить тест" if running else "Тест микрофона")
        self.btn_mic_test.blockSignals(False)
        if not running:
            self.mic_level_bar.setValue(0)
        if message:
            self.mic_test_lbl.setText(message)

    def set_mic_test_level(self, level: float) -> None:
        pct = max(0, min(100, int(round(level * 100))))
        self.mic_level_bar.setValue(pct)
        if pct >= 8:
            self.mic_test_lbl.setText(f"Сигнал отличный ({pct}%) — микрофон работает.")

    def refresh_mic_list(
        self,
        *,
        refresh_audio: bool = True,
        preferred_name: str = "",
        preferred_index: int | None = None,
    ) -> None:
        devs = list_input_devices(refresh=refresh_audio)
        self.st_mic.blockSignals(True)
        self.st_mic.clear()
        self.st_mic.addItem("По умолчанию (система)", ("", None))
        selected_row = 0
        for idx, name in devs:
            self.st_mic.addItem(f"{name} [#{idx}]", (name, idx))
            if preferred_name and name.lower() == preferred_name.lower():
                selected_row = self.st_mic.count() - 1
            elif not preferred_name and preferred_index is not None and idx == preferred_index:
                selected_row = self.st_mic.count() - 1
        self.st_mic.setCurrentIndex(selected_row)
        self.st_mic.blockSignals(False)

        resolved = resolve_input_device(preferred_name, preferred_index, devices=devs)
        self._last_mic_color_role = (
            "error" if not resolved.available else ("warn" if resolved.fallback_used else "muted")
        )
        self.status_mic_lbl.setText(f"Микрофон: {resolved.message}")
        self._apply_mic_label_color()
        if not self.btn_mic_test.isChecked():
            self.mic_test_lbl.setText(resolved.message)

    def _on_hotkey_capture_clicked(self) -> None:
        if not self.btn_hotkey_capture.isChecked():
            self._cancel_hotkey_capture()
            return
        self._hotkey_before_capture = self.st_hotkey.text()
        self.btn_hotkey_capture.setText("Нажмите клавиши… (Esc)")
        self.st_hotkey.setReadOnly(True)
        self.st_hotkey.setText("Жду нажатие сочетания…")
        self.hotkey_capture_toggled.emit(True)
        sess = HotkeyCaptureSession(
            on_captured=self._hk_capture_done.emit,
            on_cancelled=self._hk_capture_cancel.emit,
            on_preview=self._hk_capture_preview.emit,
        )
        self._hotkey_capture = sess
        try:
            sess.start()
        except Exception:
            self._cancel_hotkey_capture()

    def _finish_hotkey_capture_ui(self) -> None:
        sess = self._hotkey_capture
        self._hotkey_capture = None
        if sess is not None:
            sess.stop()
        self.st_hotkey.setReadOnly(False)
        self.btn_hotkey_capture.blockSignals(True)
        self.btn_hotkey_capture.setChecked(False)
        self.btn_hotkey_capture.setText("Записать клавиши")
        self.btn_hotkey_capture.blockSignals(False)
        self.hotkey_capture_toggled.emit(False)

    def _cancel_hotkey_capture(self) -> None:
        was_active = self._hotkey_capture is not None or self.st_hotkey.isReadOnly()
        self._finish_hotkey_capture_ui()
        if was_active:
            self.st_hotkey.setText(self._hotkey_before_capture)

    def _on_hotkey_capture_preview(self, text: str) -> None:
        if self._hotkey_capture is None:
            return
        self.st_hotkey.setText(text or "Жду нажатие сочетания…")

    def _on_hotkey_capture_done(self, combo: str) -> None:
        self._finish_hotkey_capture_ui()
        self.st_hotkey.setText(combo)

    def _on_hotkey_capture_cancel(self) -> None:
        self._cancel_hotkey_capture()

    def _on_mic_refresh_clicked(self) -> None:
        data = self.st_mic.currentData() or ("", None)
        pref_name, pref_idx = data
        self.refresh_mic_list(refresh_audio=True, preferred_name=pref_name, preferred_index=pref_idx)
        self.mic_refresh_requested.emit()

    def _on_mic_test_clicked(self) -> None:
        data = self.st_mic.currentData() or ("", None)
        pref_name = str(data[0] or "")
        self.mic_test_toggled.emit(pref_name)

    def _save_settings(self) -> None:
        if self._hotkey_capture is not None:
            self._cancel_hotkey_capture()
        mic_data = self.st_mic.currentData() or ("", None)
        mic_name, mic_idx = str(mic_data[0] or ""), mic_data[1]
        s = AppSettings(
            llama_server_exe=self.st_llama_exe.text().strip(),
            llama_vulkan_exe=self._settings.llama_vulkan_exe,
            llm_model_path=self.st_llm_model.currentText().strip(),
            llm_backend=str(self.st_llm_backend.currentData() or "cpu"),
            llm_model_kind=str(self.st_llm_model_kind.currentData() or "auto"),
            llm_host=self.st_llm_host.text().strip() or "127.0.0.1",
            llm_port=int(self.st_llm_port.value()),
            llm_threads=int(self.st_llm_threads.value()),
            llm_context=int(self.st_llm_ctx.value()),
            llm_auto_start=self.st_llm_autostart.isChecked(),
            local_only=self.st_local_only.isChecked(),
            asr_provider=str(self.st_asr_provider.currentData() or "auto"),
            asr_auto_default=str(self.st_asr_auto_default.currentData() or "parakeet"),
            asr_device=str(self.st_asr_device.currentData() or "cpu"),
            gigaam_model_dir=self.st_gigaam_dir.text().strip(),
            gigaam_model_name=self.st_gigaam_model.currentText().strip() or "gigaam-v4-e2e-rnnt",
            gigaam_quantization=self._settings.gigaam_quantization,
            parakeet_model_path=self.st_parakeet_model.text().strip(),
            parakeet_cpu_dir=self._settings.parakeet_cpu_dir,
            parakeet_cuda_dir=self._settings.parakeet_cuda_dir,
            sherpa_parakeet_dir=self.st_sherpa_parakeet.text().strip(),
            sherpa_whisper_dir=self.st_sherpa_whisper.text().strip(),
            asr_threads=self._settings.asr_threads,
            whisper_cli_exe=self.st_whisper_cli.text().strip(),
            whisper_model_path=self.st_whisper_model.text().strip(),
            mpv_path=self.st_mpv_path.text().strip(),
            source_lang=str(self.mode_src_combo.currentData() or "auto"),
            translate_enabled=self.mode_translate_chk.isChecked(),
            target_lang=str(self.mode_tgt_combo.currentData() or "en"),
            cleanup_enabled=self.mode_cleanup_chk.isChecked(),
            theme=str(self.st_theme.currentData() or self._theme),
            sound_feedback=self.st_sound_feedback.isChecked(),
            live_preview=self.st_live_preview.isChecked(),
            hotkey=self.st_hotkey.text().strip() or "<alt>+<win>",
            active_preset_id=self._settings.active_preset_id,
            auto_paste=self.st_autopaste.isChecked(),
            paste_delay_ms=int(self.st_paste_delay.value()),
            show_overlay=self.st_show_overlay.isChecked(),
            start_minimized=self.st_start_min.isChecked(),
            mic_device=mic_idx,
            mic_device_name=mic_name,
        )
        self.settings_saved.emit(s)
