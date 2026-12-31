from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QBoxLayout,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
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
    QMenu,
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
from ..config import (
    SUPPORTED_LANGUAGES,
    AppSettings,
    DictionaryRule,
    ModeConfig,
    Preset,
    default_presets,
)
from ..dictionary import apply_dictionary, export_dictionary_json, import_dictionary_json
from ..hotkey import HotkeyCaptureSession
from ..llm_server import ServerStatus
from ..spoken_punctuation import apply_spoken_punctuation
from ..storage import HistoryEntry
from ..text_cleanup import apply_text_style, clean_fillers
from ..text_processor import detect_model_kind
from .icons import make_icon
from .theme import (
    COLOR_SCHEMES,
    apply_windows_titlebar_theme,
    get_palette,
    load_bundled_fonts,
    normalize_color_scheme,
)
from .widgets import ToggleSwitch


def _format_hotkey_label(combo: str) -> str:
    parts = [p.strip().strip("<>") for p in (combo or "").split("+") if p.strip()]
    mapping = {
        "ctrl": "Ctrl",
        "control": "Ctrl",
        "alt": "Alt",
        "shift": "Shift",
        "win": "Win",
        "cmd": "Win",
        "super": "Win",
        "space": "Space",
        "esc": "Esc",
        "tab": "Tab",
        "enter": "Enter",
    }
    pretty = [mapping.get(p.lower(), p.upper() if len(p) <= 2 else p.capitalize()) for p in parts]
    return "+".join(pretty) if pretty else "Alt+Win"


class _IgnoreWheelFilter(QObject):
    """Prevents accidental mouse-wheel edits on numeric inputs & dropdowns while scrolling."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel:
            event.ignore()
            return True
        return super().eventFilter(obj, event)


class MainWindow(QMainWindow):
    """Main control center for VoiceBridge. Closing (X) minimizes to tray."""

    toggle_record = Signal()
    server_check_requested = Signal()
    server_start_requested = Signal()
    server_stop_requested = Signal()
    preset_selected = Signal(str)
    mode_changed = Signal(object)  # ModeConfig
    theme_changed = Signal(str)  # "dark" | "light"
    color_scheme_changed = Signal(str)  # "aurora" | "soundstage" | "nordic"
    nav_layout_changed = Signal(str)  # "auto" | "top" | "left" | "right"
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

    _NAV_ITEMS: tuple[tuple[str, str], ...] = (
        ("Диктовка", "mic"),
        ("История", "clock"),
        ("Файлы", "file"),
        ("Пресеты", "sliders"),
        ("Словарь", "book"),
        ("Настройки", "settings"),
    )

    def __init__(
        self,
        settings: AppSettings,
        presets: list[Preset],
        rules: list[DictionaryRule],
    ) -> None:
        super().__init__()
        load_bundled_fonts()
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
        self._color_scheme: str = normalize_color_scheme(getattr(settings, "color_scheme", "orange"))
        self._nav_layout: str = self._normalize_nav_layout(getattr(settings, "nav_layout", "auto"))
        self._effective_nav_side: str = "top"
        self._last_server_status: ServerStatus | None = None
        self._last_mic_color_role: str = "muted"
        self._srv_expanded: bool = False
        self._doc_split_mode: bool = False
        self._dictation_state: str = "idle"
        self._last_dictation_msg: str = "Готово к диктовке"
        self._last_entry_had_translation: bool = False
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

        self._top_bar = self._build_header()
        root.addWidget(self._top_bar)

        body_host = QWidget()
        body_host.setObjectName("PageBody")
        self._body_layout = QHBoxLayout(body_host)
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._body_layout.setSpacing(0)

        self._sidebar = self._build_sidebar()
        self.stack = QStackedWidget()
        self._body_layout.addWidget(self._sidebar)
        self._body_layout.addWidget(self.stack, 1)
        root.addWidget(body_host, 1)

        self.stack.addWidget(self._build_status_page())
        self.stack.addWidget(self._build_history_page())
        self.stack.addWidget(self._build_files_page())
        self.stack.addWidget(self._build_presets_page())
        self.stack.addWidget(self._build_dictionary_page())
        self.stack.addWidget(self._build_settings_page())

        root.addWidget(self._build_srv_drawer())
        root.addWidget(self._build_statusbar())

        self.nav_buttons[0].setChecked(True)
        self.side_nav_buttons[0].setChecked(True)
        self._refresh_nav_icons()
        self.sync_presets(self._presets, self._settings.active_preset_id)
        self.sync_mode(self._settings.current_mode())
        self.sync_dictionary(self._rules)
        self.sync_settings(self._settings)
        self._apply_nav_layout_for_width()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        apply_windows_titlebar_theme(self, self._theme, self._color_scheme)
        self._apply_nav_layout_for_width()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_nav_layout_for_width()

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

    # ---------- Single-row Top Navigation Bar ----------
    def _build_header(self) -> QWidget:
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(48)
        lay = QHBoxLayout(top_bar)
        lay.setContentsMargins(16, 0, 14, 0)
        lay.setSpacing(6)

        icon_lbl = QLabel()
        assets_dir = Path(__file__).resolve().parent.parent / "assets"
        icon_path = assets_dir / "icon.png"
        if icon_path.exists():
            icon_lbl.setPixmap(QIcon(str(icon_path)).pixmap(22, 22))
        brand = QLabel("VoiceBridge")
        brand.setObjectName("BrandLabel")
        brand.setToolTip(f"{APP_NAME} v{__version__}")
        lay.addWidget(icon_lbl)
        lay.addWidget(brand)
        lay.addSpacing(14)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        self.nav_buttons: list[QPushButton] = []
        for idx, (label, _icon_name) in enumerate(self._NAV_ITEMS):
            btn = QPushButton(label)
            btn.setObjectName("NavBtn")
            btn.setCheckable(True)
            btn.setIconSize(QSize(14, 14))
            btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.ensurePolished()
            btn.setMinimumWidth(btn.fontMetrics().horizontalAdvance(label) + 46)
            btn.clicked.connect(lambda _c=False, i=idx: self._on_nav_clicked(i))
            self.nav_group.addButton(btn, idx)
            self.nav_buttons.append(btn)
            lay.addWidget(btn)

        lay.addStretch(1)

        self.btn_nav_layout_top = QPushButton("")
        self.btn_nav_layout_top.setObjectName("ThemeBtn")
        self.btn_nav_layout_top.setFixedSize(32, 32)
        self.btn_nav_layout_top.setIconSize(QSize(15, 15))
        self.btn_nav_layout_top.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_layout_top.setToolTip("Расположение меню (Авто / Сверху / Слева / Справа)")
        self.btn_nav_layout_top.clicked.connect(
            lambda: self._show_nav_layout_menu(self.btn_nav_layout_top)
        )
        lay.addWidget(self.btn_nav_layout_top)

        self.btn_theme_toggle = QPushButton("")
        self.btn_theme_toggle.setObjectName("ThemeBtn")
        self.btn_theme_toggle.setFixedSize(32, 32)
        self.btn_theme_toggle.setIconSize(QSize(15, 15))
        self.btn_theme_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme_toggle.setToolTip("Переключить тему (тёмная / светлая)")
        self.btn_theme_toggle.clicked.connect(self._on_theme_toggle_clicked)
        lay.addWidget(self.btn_theme_toggle)
        return top_bar

    def _build_sidebar(self) -> QFrame:
        bar = QFrame()
        bar.setObjectName("SideBar")
        bar.setProperty("side", "left")
        bar.setFixedWidth(198)
        lay = QVBoxLayout(bar)
        lay.setContentsMargins(10, 12, 10, 10)
        lay.setSpacing(3)

        brand_row = QHBoxLayout()
        brand_row.setContentsMargins(8, 2, 6, 10)
        brand_row.setSpacing(8)
        icon_lbl = QLabel()
        assets_dir = Path(__file__).resolve().parent.parent / "assets"
        icon_path = assets_dir / "icon.png"
        if icon_path.exists():
            icon_lbl.setPixmap(QIcon(str(icon_path)).pixmap(22, 22))
        brand = QLabel("VoiceBridge")
        brand.setObjectName("BrandLabel")
        brand.setToolTip(f"{APP_NAME} v{__version__}")
        brand_row.addWidget(icon_lbl)
        brand_row.addWidget(brand)
        brand_row.addStretch(1)
        lay.addLayout(brand_row)

        self.side_nav_group = QButtonGroup(self)
        self.side_nav_group.setExclusive(True)
        self.side_nav_buttons: list[QPushButton] = []
        side_labels = (
            "Диктовка",
            "История",
            "Файлы и субтитры",
            "Пресеты",
            "Словарь замен",
            "Настройки",
        )
        for idx, label in enumerate(side_labels):
            if idx == 5:
                lay.addStretch(1)
                div = QFrame()
                div.setObjectName("SideDivider")
                lay.addWidget(div)
                lay.addSpacing(4)
            btn = QPushButton(label)
            btn.setObjectName("SideNavBtn")
            btn.setCheckable(True)
            btn.setIconSize(QSize(15, 15))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, i=idx: self._on_nav_clicked(i))
            self.side_nav_group.addButton(btn, idx)
            self.side_nav_buttons.append(btn)
            lay.addWidget(btn)

        foot = QHBoxLayout()
        foot.setContentsMargins(6, 6, 2, 0)
        foot.setSpacing(4)
        self._side_layout_lbl = QLabel("Меню: Авто")
        self._side_layout_lbl.setObjectName("MutedText")
        foot.addWidget(self._side_layout_lbl, 1)

        self.btn_nav_layout_side = QPushButton("")
        self.btn_nav_layout_side.setObjectName("ThemeBtn")
        self.btn_nav_layout_side.setFixedSize(30, 30)
        self.btn_nav_layout_side.setIconSize(QSize(15, 15))
        self.btn_nav_layout_side.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_nav_layout_side.setToolTip("Расположение меню (Авто / Сверху / Слева / Справа)")
        self.btn_nav_layout_side.clicked.connect(
            lambda: self._show_nav_layout_menu(self.btn_nav_layout_side)
        )
        foot.addWidget(self.btn_nav_layout_side)

        self.btn_theme_toggle_side = QPushButton("")
        self.btn_theme_toggle_side.setObjectName("ThemeBtn")
        self.btn_theme_toggle_side.setFixedSize(30, 30)
        self.btn_theme_toggle_side.setIconSize(QSize(15, 15))
        self.btn_theme_toggle_side.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme_toggle_side.setToolTip("Переключить тему (тёмная / светлая)")
        self.btn_theme_toggle_side.clicked.connect(self._on_theme_toggle_clicked)
        foot.addWidget(self.btn_theme_toggle_side)
        lay.addLayout(foot)
        return bar

    @staticmethod
    def _normalize_nav_layout(mode: str | None) -> str:
        val = (mode or "auto").strip().lower()
        return val if val in ("auto", "top", "left", "right") else "auto"

    def _show_nav_layout_menu(self, anchor: QPushButton) -> None:
        menu = QMenu(self)
        options = (
            ("auto", "Авто (сверху на малых, слева на больших)"),
            ("top", "Сверху"),
            ("left", "Слева"),
            ("right", "Справа"),
        )
        for key, label in options:
            act = menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(self._nav_layout == key)
            act.triggered.connect(lambda _c=False, k=key: self._on_nav_layout_selected(k))
        pos = anchor.mapToGlobal(anchor.rect().bottomLeft())
        if anchor is self.btn_nav_layout_side:
            pos = anchor.mapToGlobal(anchor.rect().topLeft())
            pos.setY(pos.y() - menu.sizeHint().height() - 4)
        menu.exec(pos)

    def _on_nav_layout_selected(self, mode: str) -> None:
        norm = self._normalize_nav_layout(mode)
        self.set_nav_layout(norm)
        self.nav_layout_changed.emit(norm)

    def set_nav_layout(self, mode: str) -> None:
        self._nav_layout = self._normalize_nav_layout(mode)
        labels = {"auto": "Авто", "top": "Сверху", "left": "Слева", "right": "Справа"}
        if hasattr(self, "_side_layout_lbl"):
            self._side_layout_lbl.setText(f"Меню: {labels[self._nav_layout]}")
        if hasattr(self, "st_nav_layout"):
            idx = self.st_nav_layout.findData(self._nav_layout)
            if idx >= 0 and self.st_nav_layout.currentIndex() != idx:
                self.st_nav_layout.blockSignals(True)
                self.st_nav_layout.setCurrentIndex(idx)
                self.st_nav_layout.blockSignals(False)
        self._apply_nav_layout_for_width()

    def _apply_nav_layout_for_width(self) -> None:
        if not hasattr(self, "_sidebar"):
            return
        w = self.width()
        if self._nav_layout == "auto":
            effective = "left" if w >= 1280 else "top"
        else:
            effective = self._nav_layout
        self._effective_nav_side = effective

        if effective == "top":
            self._top_bar.setVisible(True)
            self._sidebar.setVisible(False)
        else:
            self._top_bar.setVisible(False)
            self._body_layout.removeWidget(self._sidebar)
            self._body_layout.removeWidget(self.stack)
            if effective == "right":
                self._body_layout.addWidget(self.stack, 1)
                self._body_layout.addWidget(self._sidebar)
                self._sidebar.setProperty("side", "right")
            else:
                self._body_layout.addWidget(self._sidebar)
                self._body_layout.addWidget(self.stack, 1)
                self._sidebar.setProperty("side", "left")
            self._sidebar.style().unpolish(self._sidebar)
            self._sidebar.style().polish(self._sidebar)
            self._sidebar.setVisible(True)

        self._update_recent_rail_visibility()

    def _on_nav_clicked(self, idx: int) -> None:
        self.stack.setCurrentIndex(idx)
        if 0 <= idx < len(self.nav_buttons):
            self.nav_buttons[idx].setChecked(True)
        if hasattr(self, "side_nav_buttons") and 0 <= idx < len(self.side_nav_buttons):
            self.side_nav_buttons[idx].setChecked(True)
        self._refresh_nav_icons()

    def _refresh_nav_icons(self) -> None:
        pal = get_palette(self._theme, self._color_scheme)
        for btn, (_label, icon_name) in zip(self.nav_buttons, self._NAV_ITEMS):
            color = pal.accent_icon if btn.isChecked() else pal.text_secondary
            btn.setIcon(make_icon(icon_name, color, 15))
        if hasattr(self, "side_nav_buttons"):
            for btn, (_label, icon_name) in zip(self.side_nav_buttons, self._NAV_ITEMS):
                color = pal.accent_icon if btn.isChecked() else pal.text_secondary
                btn.setIcon(make_icon(icon_name, color, 15))

    # ---------- Page 0: Dictation (Command Bar + Clean Transcript Canvas + Wide Recent Rail) ----------
    def _build_status_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("PageBody")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self._status_outer = outer

        # Main workspace container (centered with comfortable reading width on ultrawide monitors)
        ws_host = QWidget()
        ws_host.setObjectName("StatusWorkspace")
        self._status_ws_host = ws_host
        ws_outer = QHBoxLayout(ws_host)
        ws_outer.setContentsMargins(24, 20, 24, 18)
        ws_outer.setSpacing(0)

        ws = QWidget()
        ws.setObjectName("StatusInner")
        ws.setMaximumWidth(900)
        ws.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        lay = QVBoxLayout(ws)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        # 1. Unified Command Bar
        cmd_bar = QFrame()
        cmd_bar.setObjectName("CommandBar")
        row = QHBoxLayout(cmd_bar)
        row.setContentsMargins(12, 9, 12, 9)
        row.setSpacing(8)

        self.mode_src_combo = QComboBox()
        self.mode_src_combo.setMinimumWidth(132)
        self.mode_src_combo.setToolTip("Язык речи")
        for code, lbl in SUPPORTED_LANGUAGES.items():
            self.mode_src_combo.addItem(lbl, code)
        self.mode_src_combo.currentIndexChanged.connect(self._on_mode_control_changed)

        self._arrow_lbl = QLabel()
        self._arrow_lbl.setFixedWidth(16)
        self._arrow_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.mode_translate_chk = ToggleSwitch("Перевод")
        self.mode_translate_chk.setToolTip("Включить локальный офлайн-перевод")
        self.mode_translate_chk.toggled.connect(self._on_mode_control_changed)

        self.mode_tgt_combo = QComboBox()
        self.mode_tgt_combo.setMinimumWidth(124)
        self.mode_tgt_combo.setToolTip("Язык перевода")
        for code, lbl in SUPPORTED_LANGUAGES.items():
            if code != "auto":
                self.mode_tgt_combo.addItem(lbl, code)
        self.mode_tgt_combo.currentIndexChanged.connect(self._on_mode_control_changed)

        self.mode_cleanup_chk = ToggleSwitch("Очистка")
        self.mode_cleanup_chk.setToolTip("Мгновенно убирать слова-паразиты и повторы (0 мс)")
        self.mode_cleanup_chk.toggled.connect(self._on_mode_control_changed)

        self.btn_record = QPushButton("Записать")
        self.btn_record.setObjectName("PrimaryBtn")
        self.btn_record.setIconSize(QSize(14, 14))
        self.btn_record.setMinimumHeight(34)
        self.btn_record.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_record.clicked.connect(self.toggle_record.emit)

        row.addWidget(self.mode_src_combo)
        row.addWidget(self._arrow_lbl)
        row.addWidget(self.mode_translate_chk)
        row.addWidget(self.mode_tgt_combo)
        row.addSpacing(2)
        row.addWidget(self.mode_cleanup_chk)
        row.addStretch(1)
        row.addWidget(self.btn_record)
        lay.addWidget(cmd_bar)

        # 2. Canvas Header: signature acoustic wave + quiet status + Original toggle + Copy button
        meta_bar = QHBoxLayout()
        meta_bar.setContentsMargins(2, 4, 2, 0)
        meta_bar.setSpacing(8)

        self._wave_lbl = QLabel()
        self._wave_lbl.setFixedSize(16, 16)
        self._wave_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.asr_state_lbl = QLabel("Готово к диктовке")
        self.asr_state_lbl.setObjectName("SecondaryText")
        self.mode_hint_lbl = QLabel("")
        self.mode_hint_lbl.setObjectName("MutedText")
        self.hotkey_badge = QLabel("")
        self.hotkey_badge.setObjectName("MutedText")
        self.hotkey_badge.setVisible(False)  # kept for compatibility; hotkey shown on record button

        self.btn_show_raw = QPushButton("Оригинал")
        self.btn_show_raw.setObjectName("GhostBtn")
        self.btn_show_raw.setCheckable(True)
        self.btn_show_raw.setIconSize(QSize(14, 14))
        self.btn_show_raw.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_show_raw.setToolTip("Показать исходную расшифровку до очистки")
        self.btn_show_raw.toggled.connect(self._on_show_raw_toggled)

        self.btn_copy_last = QPushButton("Копировать")
        self.btn_copy_last.setIconSize(QSize(14, 14))
        self.btn_copy_last.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_last.clicked.connect(self._copy_last_result)

        meta_bar.addWidget(self._wave_lbl)
        meta_bar.addWidget(self.asr_state_lbl)
        meta_bar.addWidget(self.mode_hint_lbl, 1)
        meta_bar.addWidget(self.btn_show_raw)
        meta_bar.addWidget(self.btn_copy_last)
        lay.addLayout(meta_bar)

        # 3. Clean Transcript Document Canvas (single document by default; 2-col split when translating)
        self._doc_card = QFrame()
        self._doc_card.setObjectName("DocCard")
        doc_card_outer = QVBoxLayout(self._doc_card)
        doc_card_outer.setContentsMargins(0, 0, 0, 0)
        doc_card_outer.setSpacing(0)

        doc_panes = QWidget()
        doc_panes.setStyleSheet("background: transparent;")
        self._doc_layout = QBoxLayout(QBoxLayout.Direction.TopToBottom, doc_panes)
        self._doc_layout.setContentsMargins(0, 0, 0, 0)
        self._doc_layout.setSpacing(0)

        # Final text pane
        self._final_pane = QFrame()
        self._final_pane.setObjectName("DocSplitLeft")
        f_lay = QVBoxLayout(self._final_pane)
        f_lay.setContentsMargins(20, 18, 20, 16)
        f_lay.setSpacing(8)
        self._final_pane_lbl = QLabel("Перевод")
        self._final_pane_lbl.setObjectName("SubLabel")
        self._final_pane_lbl.setVisible(False)
        self.last_final_edit = QPlainTextEdit()
        self.last_final_edit.setObjectName("DocView")
        self.last_final_edit.setFrameShape(QFrame.Shape.NoFrame)
        self.last_final_edit.setReadOnly(True)
        self.last_final_edit.setPlaceholderText(
            "Нажмите горячую клавишу или «Записать» и начните говорить — готовый текст появится здесь и автоматически вставится в активное окно."
        )
        f_lay.addWidget(self._final_pane_lbl)
        f_lay.addWidget(self.last_final_edit, 1)

        # Raw / Original pane (collapsible drawer in clean mode; left column in translate split mode)
        self._raw_pane = QFrame()
        self._raw_pane.setObjectName("RawDrawer")
        r_lay = QVBoxLayout(self._raw_pane)
        r_lay.setContentsMargins(20, 14, 20, 14)
        r_lay.setSpacing(6)
        self._raw_pane_lbl = QLabel("Исходная расшифровка")
        self._raw_pane_lbl.setObjectName("SubLabel")
        self.last_raw_edit = QPlainTextEdit()
        self.last_raw_edit.setObjectName("DocViewMuted")
        self.last_raw_edit.setFrameShape(QFrame.Shape.NoFrame)
        self.last_raw_edit.setReadOnly(True)
        self.last_raw_edit.setPlaceholderText("Исходный распознанный текст…")
        r_lay.addWidget(self._raw_pane_lbl)
        r_lay.addWidget(self.last_raw_edit, 1)

        self._doc_layout.addWidget(self._final_pane, 1)
        self._doc_layout.addWidget(self._raw_pane, 0)
        self._raw_pane.setVisible(False)
        doc_card_outer.addWidget(doc_panes, 1)

        # Quiet Document Footer (word count + mode summary)
        doc_footer = QFrame()
        doc_footer.setObjectName("DocFooter")
        df_lay = QHBoxLayout(doc_footer)
        df_lay.setContentsMargins(20, 8, 20, 9)
        df_lay.setSpacing(10)
        hk_init = _format_hotkey_label(self._settings.hotkey)
        self._doc_footer_left = QLabel(f"Нажмите {hk_init} или «Записать»")
        self._doc_footer_left.setObjectName("MutedText")
        self._doc_footer_right = QLabel("")
        self._doc_footer_right.setObjectName("MutedText")
        df_lay.addWidget(self._doc_footer_left)
        df_lay.addStretch(1)
        df_lay.addWidget(self._doc_footer_right)
        doc_card_outer.addWidget(doc_footer)

        lay.addWidget(self._doc_card, 1)

        ws_outer.addStretch(1)
        ws_outer.addWidget(ws, 100)
        ws_outer.addStretch(1)
        outer.addWidget(ws_host, 1)

        # 4. Wide-screen Right Rail: Recent Dictations (auto-shown at width >= 1220px)
        self._recent_rail = QFrame()
        self._recent_rail.setObjectName("RecentRail")
        self._recent_rail.setFixedWidth(286)
        rail_lay = QVBoxLayout(self._recent_rail)
        rail_lay.setContentsMargins(14, 18, 12, 14)
        rail_lay.setSpacing(8)

        rail_hdr = QHBoxLayout()
        rail_title = QLabel("Недавние")
        rail_title.setObjectName("CardTitle")
        self._recent_count_lbl = QLabel("")
        self._recent_count_lbl.setObjectName("MutedText")
        rail_hdr.addWidget(rail_title)
        rail_hdr.addStretch(1)
        rail_hdr.addWidget(self._recent_count_lbl)
        rail_lay.addLayout(rail_hdr)

        self._recent_list = QListWidget()
        self._recent_list.setObjectName("RecentList")
        self._recent_list.setWordWrap(True)
        self._recent_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._recent_list.itemClicked.connect(self._on_recent_clicked)
        self._recent_list.itemDoubleClicked.connect(self._on_recent_double_clicked)
        rail_lay.addWidget(self._recent_list, 1)

        outer.addWidget(self._recent_rail)
        return page

    def _update_recent_rail_visibility(self) -> None:
        if not hasattr(self, "_recent_rail"):
            return
        w = self.width()
        min_w = 1340 if self._effective_nav_side in ("left", "right") else 1220
        show = w >= min_w
        if hasattr(self, "_status_outer") and hasattr(self, "_status_ws_host"):
            want_left = self._effective_nav_side == "right"
            want_prop = "left" if want_left else "right"
            if self._recent_rail.property("side") != want_prop:
                self._status_outer.removeWidget(self._recent_rail)
                self._status_outer.removeWidget(self._status_ws_host)
                if want_left:
                    self._status_outer.addWidget(self._recent_rail)
                    self._status_outer.addWidget(self._status_ws_host, 1)
                else:
                    self._status_outer.addWidget(self._status_ws_host, 1)
                    self._status_outer.addWidget(self._recent_rail)
                self._recent_rail.setProperty("side", want_prop)
                self._recent_rail.style().unpolish(self._recent_rail)
                self._recent_rail.style().polish(self._recent_rail)
        self._recent_rail.setVisible(show)

    def _copy_last_result(self) -> None:
        text = self.last_final_edit.toPlainText().strip() or self.last_raw_edit.toPlainText().strip()
        if text:
            self.copy_text_requested.emit(text)

    def _on_show_raw_toggled(self, checked: bool) -> None:
        if not self._doc_split_mode:
            self._raw_pane.setVisible(bool(checked))

    def _apply_doc_layout_mode(self, split: bool) -> None:
        self._doc_split_mode = bool(split)
        self._doc_layout.removeWidget(self._final_pane)
        self._doc_layout.removeWidget(self._raw_pane)
        if split:
            self._doc_layout.setDirection(QBoxLayout.Direction.LeftToRight)
            self._raw_pane.setObjectName("DocSplitLeft")
            self._final_pane.setObjectName("DocSplitRight")
            self._raw_pane.setMaximumHeight(16777215)
            src = str(self.mode_src_combo.currentData() or "auto")
            tgt = str(self.mode_tgt_combo.currentData() or "en")
            src_tag = "Auto" if src == "auto" else src.upper()
            self._raw_pane_lbl.setText(f"Оригинал · {src_tag}")
            self._final_pane_lbl.setText(f"Перевод · {tgt.upper()}")
            self._final_pane_lbl.setVisible(True)
            self._raw_pane.setVisible(True)
            self.btn_show_raw.setVisible(False)
            self._doc_layout.addWidget(self._raw_pane, 1)
            self._doc_layout.addWidget(self._final_pane, 1)
        else:
            self._doc_layout.setDirection(QBoxLayout.Direction.TopToBottom)
            self._final_pane.setObjectName("DocSplitLeft")
            self._raw_pane.setObjectName("RawDrawer")
            self._raw_pane.setMaximumHeight(175)
            self._raw_pane_lbl.setText("Исходная расшифровка (до очистки)")
            self._final_pane_lbl.setVisible(False)
            self.btn_show_raw.setVisible(True)
            self._raw_pane.setVisible(self.btn_show_raw.isChecked())
            self._doc_layout.addWidget(self._final_pane, 2)
            self._doc_layout.addWidget(self._raw_pane, 1)

        for w in (self._raw_pane, self._final_pane):
            w.style().unpolish(w)
            w.style().polish(w)

    def _on_recent_clicked(self, item: QListWidgetItem) -> None:
        eid = item.data(Qt.ItemDataRole.UserRole)
        for e in self._history_entries:
            if e.id == eid:
                self.set_last_result(e)
                ts = e.created_at
                try:
                    ts = datetime.fromisoformat(e.created_at).astimezone().strftime("%H:%M")
                except Exception:
                    pass
                self.asr_state_lbl.setText(f"{e.preset_name} · {ts}")
                break

    def _on_recent_double_clicked(self, item: QListWidgetItem) -> None:
        eid = item.data(Qt.ItemDataRole.UserRole)
        for e in self._history_entries:
            if e.id == eid:
                text = e.final_text.strip() or e.raw_text.strip()
                if text:
                    self.copy_text_requested.emit(text)
                break

    # ---------- Bottom Translator Drawer + Quiet Status Bar ----------
    def _build_srv_drawer(self) -> QWidget:
        self.srv_card = QFrame()
        self.srv_card.setObjectName("SrvDrawer")
        s_lay = QHBoxLayout(self.srv_card)
        s_lay.setContentsMargins(16, 8, 16, 8)
        s_lay.setSpacing(10)

        self.srv_title_lbl = QLabel("Переводчик")
        self.srv_title_lbl.setObjectName("CardTitle")
        self.srv_info = QLabel("Выключен (включается автоматически при включении перевода).")
        self.srv_info.setObjectName("MutedText")
        self.srv_info.setWordWrap(True)

        self.btn_start_srv = QPushButton("Запустить")
        self.btn_start_srv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_start_srv.setToolTip(
            "Запустит локальный переводчик (или подключится к уже запущенному)."
        )
        self.btn_start_srv.clicked.connect(self.server_start_requested.emit)

        self.btn_stop_srv = QPushButton("Выключить")
        self.btn_stop_srv.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_srv.setToolTip(
            "Выключит переводчик, только если его запустил сам VoiceBridge."
        )
        self.btn_stop_srv.clicked.connect(self.server_stop_requested.emit)

        s_lay.addWidget(self.srv_title_lbl)
        s_lay.addWidget(self.srv_info, 1)
        s_lay.addWidget(self.btn_start_srv)
        s_lay.addWidget(self.btn_stop_srv)

        self.srv_details = self.srv_card
        self.srv_card.setVisible(False)
        return self.srv_card

    def _build_statusbar(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("StatusBar")
        bar.setFixedHeight(38)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 0, 12, 0)
        lay.setSpacing(8)

        self.status_mic_lbl = QLabel("Микрофон: проверка…")
        self.status_mic_lbl.setObjectName("MutedText")

        sep1 = QFrame()
        sep1.setObjectName("StatusSep")
        sep1.setFixedHeight(14)

        self.status_asr_lbl = QLabel("ASR: авто")
        self.status_asr_lbl.setObjectName("MutedText")

        lay.addWidget(self.status_mic_lbl)
        lay.addWidget(sep1)
        lay.addWidget(self.status_asr_lbl)
        lay.addStretch(1)

        self.srv_badge = QLabel("○ Переводчик: выкл")
        self.srv_badge.setObjectName("MutedText")
        self.sidebar_server_lbl = self.srv_badge  # single status label — zero duplication

        self.btn_srv_quick_start = QPushButton("Включить")
        self.btn_srv_quick_start.setObjectName("StatusActionBtn")
        self.btn_srv_quick_start.setFixedHeight(26)
        self.btn_srv_quick_start.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_srv_quick_start.setToolTip("Запустить локальный переводчик")
        self.btn_srv_quick_start.clicked.connect(self.server_start_requested.emit)

        sep2 = QFrame()
        sep2.setObjectName("StatusSep")
        sep2.setFixedHeight(14)

        # Smart 2-segment compute switcher: active side shows full detail ("CPU · 0 VRAM" | "GPU")
        is_gpu = (self._settings.llm_backend or "cpu").strip().lower() == "vulkan"
        compute_seg = QFrame()
        compute_seg.setObjectName("ComputeSeg")
        compute_seg.setFixedHeight(26)
        seg_lay = QHBoxLayout(compute_seg)
        seg_lay.setContentsMargins(2, 2, 2, 2)
        seg_lay.setSpacing(2)

        self.btn_compute_cpu = QPushButton("CPU" if is_gpu else "CPU · 0 VRAM")
        self.btn_compute_cpu.setObjectName("SegBtn")
        self.btn_compute_cpu.setCheckable(True)
        self.btn_compute_cpu.setFixedHeight(20)
        self.btn_compute_cpu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compute_cpu.setToolTip("Запускать переводчик на процессоре (0 МБ VRAM)")

        self.btn_compute_gpu = QPushButton("GPU · Vulkan" if is_gpu else "GPU")
        self.btn_compute_gpu.setObjectName("SegBtn")
        self.btn_compute_gpu.setProperty("gpu", "true")
        self.btn_compute_gpu.setCheckable(True)
        self.btn_compute_gpu.setFixedHeight(20)
        self.btn_compute_gpu.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_compute_gpu.setToolTip("Ускорить переводчик на видеокарте (Vulkan GPU)")

        self._compute_group = QButtonGroup(self)
        self._compute_group.setExclusive(True)
        self._compute_group.addButton(self.btn_compute_cpu, 0)
        self._compute_group.addButton(self.btn_compute_gpu, 1)
        self.btn_compute_cpu.setChecked(not is_gpu)
        self.btn_compute_gpu.setChecked(is_gpu)
        self.btn_compute_toggle = self.btn_compute_gpu  # backwards-compatible alias
        self._compute_group.idClicked.connect(self._on_compute_segment_clicked)

        seg_lay.addWidget(self.btn_compute_cpu)
        seg_lay.addWidget(self.btn_compute_gpu)

        self.btn_srv_expand = QPushButton("Подробнее ▴")
        self.btn_srv_expand.setObjectName("StatusBtn")
        self.btn_srv_expand.setCheckable(True)
        self.btn_srv_expand.setFixedHeight(26)
        self.btn_srv_expand.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_srv_expand.setToolTip("Показать или скрыть подробную панель переводчика")
        self.btn_srv_expand.clicked.connect(self._toggle_srv_details)

        lay.addWidget(self.srv_badge)
        lay.addWidget(self.btn_srv_quick_start)
        lay.addWidget(sep2)
        lay.addWidget(compute_seg)
        lay.addWidget(self.btn_srv_expand)
        return bar

    # ---------- Page 1: History ----------
    def _build_history_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("PageBody")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(24, 18, 24, 16)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("История диктовок")
        title.setObjectName("SectionTitle")
        self.hist_count_lbl = QLabel("Записей: 0")
        self.hist_count_lbl.setObjectName("MutedText")
        hdr.addWidget(title)
        hdr.addSpacing(8)
        hdr.addWidget(self.hist_count_lbl)
        hdr.addStretch(1)

        self.hist_search = QLineEdit()
        self.hist_search.setClearButtonEnabled(True)
        self.hist_search.setFixedWidth(280)
        self.hist_search.setPlaceholderText("Поиск по тексту, режиму или модели…")
        self.hist_search.textChanged.connect(self._filter_history_table)
        hdr.addWidget(self.hist_search)
        hdr.addSpacing(6)

        btn_del = QPushButton("Удалить")
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(self._delete_selected_history)
        btn_clear = QPushButton("Очистить всё")
        btn_clear.setObjectName("DangerBtn")
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.clicked.connect(self._clear_all_history)
        hdr.addWidget(btn_del)
        hdr.addWidget(btn_clear)
        lay.addLayout(hdr)

        # Clean 3-column table (no duplicate Raw/Final columns, no blinding white zebra, no giant tooltips)
        self.hist_table = QTableWidget(0, 3)
        self.hist_table.setHorizontalHeaderLabels(["Время", "Режим", "Текст"])
        self.hist_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.hist_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.hist_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.hist_table.setAlternatingRowColors(True)
        self.hist_table.setShowGrid(False)
        self.hist_table.setWordWrap(False)
        self.hist_table.verticalHeader().setVisible(False)
        self.hist_table.verticalHeader().setDefaultSectionSize(38)
        self.hist_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.hist_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.hist_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.hist_table.itemSelectionChanged.connect(self._on_history_selection)
        self.hist_table.cellDoubleClicked.connect(self._on_history_double_clicked)
        lay.addWidget(self.hist_table, 2)

        detail = QFrame()
        detail.setObjectName("Card")
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(16, 12, 16, 14)
        dl.setSpacing(10)

        d_top = QHBoxLayout()
        d_top.setSpacing(8)
        self.hist_meta_lbl = QLabel("Выберите запись в списке (двойной клик — копировать).")
        self.hist_meta_lbl.setObjectName("MutedText")
        self.hist_meta_lbl.setWordWrap(True)
        d_top.addWidget(self.hist_meta_lbl, 1)

        self.btn_hist_original = QPushButton("Посмотреть оригинал")
        self.btn_hist_original.setObjectName("GhostBtn")
        self.btn_hist_original.setEnabled(False)
        self.btn_hist_original.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hist_original.setToolTip(
            "Исходное распознавание до очистки, словаря и перевода."
        )
        self.btn_hist_original.clicked.connect(self._show_history_original)
        d_top.addWidget(self.btn_hist_original)

        self.hist_rerun_combo = QComboBox()
        self.hist_rerun_combo.setMinimumWidth(160)
        self.hist_save_as_new = QCheckBox("Как новую запись")
        self.hist_save_as_new.setToolTip(
            "Если включено — при перепрогоне создаётся отдельная запись, а исходная остаётся в истории."
        )
        self.btn_hist_rerun = QPushButton("Перевести заново")
        self.btn_hist_rerun.setObjectName("PrimaryBtn")
        self.btn_hist_rerun.setEnabled(False)
        self.btn_hist_rerun.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_hist_rerun.clicked.connect(self._rerun_selected_history)
        d_top.addWidget(self.hist_rerun_combo)
        d_top.addWidget(self.hist_save_as_new)
        d_top.addWidget(self.btn_hist_rerun)
        dl.addLayout(d_top)

        tx_row = QHBoxLayout()
        tx_row.setSpacing(14)

        self._hist_raw_box = QWidget()
        raw_col = QVBoxLayout(self._hist_raw_box)
        raw_col.setContentsMargins(0, 0, 0, 0)
        raw_col.setSpacing(4)
        raw_hdr = QHBoxLayout()
        raw_lbl = QLabel("Исходное распознавание")
        raw_lbl.setObjectName("SubLabel")
        self.btn_copy_hist_raw = QPushButton("Копировать")
        self.btn_copy_hist_raw.setObjectName("GhostBtn")
        self.btn_copy_hist_raw.setEnabled(False)
        self.btn_copy_hist_raw.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_hist_raw.clicked.connect(
            lambda: self.copy_text_requested.emit(self.hist_raw_view.toPlainText())
        )
        raw_hdr.addWidget(raw_lbl)
        raw_hdr.addStretch(1)
        raw_hdr.addWidget(self.btn_copy_hist_raw)
        raw_col.addLayout(raw_hdr)
        self.hist_raw_view = QPlainTextEdit()
        self.hist_raw_view.setObjectName("DocViewMuted")
        self.hist_raw_view.setFrameShape(QFrame.Shape.NoFrame)
        self.hist_raw_view.setReadOnly(True)
        self.hist_raw_view.setPlaceholderText("Распознанный текст…")
        raw_col.addWidget(self.hist_raw_view, 1)

        self._hist_final_box = QWidget()
        final_col = QVBoxLayout(self._hist_final_box)
        final_col.setContentsMargins(0, 0, 0, 0)
        final_col.setSpacing(4)
        final_hdr = QHBoxLayout()
        final_lbl = QLabel("Готовый текст")
        final_lbl.setObjectName("SubLabel")
        self.btn_copy_hist_final = QPushButton("Копировать итог")
        self.btn_copy_hist_final.setObjectName("GhostBtn")
        self.btn_copy_hist_final.setEnabled(False)
        self.btn_copy_hist_final.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy_hist_final.clicked.connect(
            lambda: self.copy_text_requested.emit(self.hist_final_view.toPlainText())
        )
        final_hdr.addWidget(final_lbl)
        final_hdr.addStretch(1)
        final_hdr.addWidget(self.btn_copy_hist_final)
        final_col.addLayout(final_hdr)
        self.hist_final_view = QPlainTextEdit()
        self.hist_final_view.setObjectName("DocView")
        self.hist_final_view.setFrameShape(QFrame.Shape.NoFrame)
        self.hist_final_view.setReadOnly(True)
        self.hist_final_view.setPlaceholderText("Готовый текст…")
        final_col.addWidget(self.hist_final_view, 1)

        tx_row.addWidget(self._hist_raw_box, 1)
        tx_row.addWidget(self._hist_final_box, 1)
        dl.addLayout(tx_row, 1)
        lay.addWidget(detail, 1)
        return page

    # ---------- Page 2: Files & Subtitles ----------
    def _build_files_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("PageBody")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(24, 18, 24, 16)

        box = QWidget()
        box.setObjectName("PageBody")
        box.setMaximumWidth(1040)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Файлы и субтитры (SRT / ASS)")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)
        btn_add = QPushButton("Добавить файлы…")
        btn_add.setObjectName("PrimaryBtn")
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self._add_media_files)
        btn_rm = QPushButton("Убрать")
        btn_rm.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_rm.clicked.connect(self._remove_selected_media)
        btn_clr = QPushButton("Очистить")
        btn_clr.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clr.clicked.connect(lambda: self.files_list.clear())
        hdr.addWidget(btn_add)
        hdr.addWidget(btn_rm)
        hdr.addWidget(btn_clr)
        lay.addLayout(hdr)

        self.files_list = QListWidget()
        self.files_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.files_list.setMaximumHeight(160)
        lay.addWidget(self.files_list)

        opts = QFrame()
        opts.setObjectName("Card")
        ol = QFormLayout(opts)
        ol.setContentsMargins(16, 14, 16, 14)
        ol.setSpacing(10)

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
        self.btn_files_start.setCursor(Qt.CursorShape.PointingHandCursor)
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

        outer.addStretch(1)
        outer.addWidget(box, 100)
        outer.addStretch(1)
        return page

    # ---------- Page 3: Presets ----------
    def _build_presets_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("PageBody")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(24, 18, 24, 16)

        box = QWidget()
        box.setObjectName("PageBody")
        box.setMaximumWidth(1040)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Пресеты очистки и перевода")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)
        btn_new = QPushButton("Новый пресет")
        btn_new.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_new.clicked.connect(self._new_preset)
        btn_reset = QPushButton("Сбросить по умолчанию")
        btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_reset.clicked.connect(self._reset_presets)
        hdr.addWidget(btn_new)
        hdr.addWidget(btn_reset)
        lay.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(14)
        self.preset_list = QListWidget()
        self.preset_list.setFixedWidth(240)
        self.preset_list.currentRowChanged.connect(self._load_preset_editor)
        body.addWidget(self.preset_list)

        ed = QFrame()
        ed.setObjectName("Card")
        fl = QFormLayout(ed)
        fl.setContentsMargins(18, 16, 18, 16)
        fl.setSpacing(10)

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
        self.pe_use_dict = QCheckBox("Применять словарь замен")
        self.pe_use_llm = QCheckBox("Обрабатывать через LLM")
        self.pe_is_sub = QCheckBox("Режим субтитров (JSON batch)")
        self.pe_prompt = QPlainTextEdit()
        self.pe_prompt.setMinimumHeight(160)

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
        btn_save_p.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_p.clicked.connect(self._save_current_preset)
        btn_del_p = QPushButton("Удалить пресет")
        btn_del_p.setObjectName("DangerBtn")
        btn_del_p.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del_p.clicked.connect(self._delete_current_preset)
        pbtns.addWidget(btn_save_p)
        pbtns.addWidget(btn_del_p)
        pbtns.addStretch(1)
        fl.addRow("", pbtns)

        body.addWidget(ed, 1)
        lay.addLayout(body, 1)

        outer.addStretch(1)
        outer.addWidget(box, 100)
        outer.addStretch(1)
        return page

    # ---------- Page 4: Custom Dictionary ----------
    def _build_dictionary_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("PageBody")
        outer = QHBoxLayout(page)
        outer.setContentsMargins(24, 18, 24, 16)

        box = QWidget()
        box.setObjectName("PageBody")
        box.setMaximumWidth(1040)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)

        hdr = QHBoxLayout()
        title = QLabel("Словарь замен")
        title.setObjectName("SectionTitle")
        hdr.addWidget(title)
        hdr.addStretch(1)
        btn_imp = QPushButton("Импорт JSON")
        btn_imp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_imp.clicked.connect(self._import_dict)
        btn_exp = QPushButton("Экспорт JSON")
        btn_exp.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_exp.clicked.connect(self._export_dict)
        hdr.addWidget(btn_imp)
        hdr.addWidget(btn_exp)
        lay.addLayout(hdr)

        add_card = QFrame()
        add_card.setObjectName("Card")
        al = QHBoxLayout(add_card)
        al.setContentsMargins(14, 10, 14, 10)
        al.setSpacing(8)
        self.dict_heard_edit = QLineEdit()
        self.dict_heard_edit.setPlaceholderText("Когда слышит (через запятую): чикауке, чекаут")
        self.dict_rep_edit = QLineEdit()
        self.dict_rep_edit.setPlaceholderText("Заменять на: checkout")
        self.dict_case_chk = QCheckBox("Регистр")
        btn_add_rule = QPushButton("Добавить")
        btn_add_rule.setObjectName("PrimaryBtn")
        btn_add_rule.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add_rule.clicked.connect(self._add_dict_rule)
        al.addWidget(self.dict_heard_edit, 2)
        al.addWidget(self.dict_rep_edit, 1)
        al.addWidget(self.dict_case_chk)
        al.addWidget(btn_add_rule)
        lay.addWidget(add_card)

        self.dict_table = QTableWidget(0, 4)
        self.dict_table.setHorizontalHeaderLabels(["Вкл", "Варианты распознавания", "Замена", "Регистр"])
        self.dict_table.setAlternatingRowColors(True)
        self.dict_table.setShowGrid(False)
        self.dict_table.verticalHeader().setVisible(False)
        self.dict_table.verticalHeader().setDefaultSectionSize(36)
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
        tl.setContentsMargins(14, 10, 14, 12)
        tl.setSpacing(6)
        tl.addWidget(QLabel("Проверка замен в реальном времени:"))
        self.dict_test_in = QLineEdit()
        self.dict_test_in.setPlaceholderText("Введите фразу, например: в чикауке упала фетка на prot")
        self.dict_test_in.textChanged.connect(self._update_dict_preview)
        self.dict_test_out = QLabel("—")
        self.dict_test_out.setStyleSheet(f"color: {get_palette(self._theme).accent}; padding-top: 2px;")
        tl.addWidget(self.dict_test_in)
        tl.addWidget(self.dict_test_out)
        lay.addWidget(test_card)

        outer.addStretch(1)
        outer.addWidget(box, 100)
        outer.addStretch(1)
        return page

    # ---------- Page 5: Settings ----------
    def _build_settings_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner.setObjectName("PageBody")
        scroll.viewport().setObjectName("PageBody")

        outer = QHBoxLayout(inner)
        outer.setContentsMargins(24, 18, 24, 22)

        col = QWidget()
        col.setObjectName("PageBody")
        col.setMaximumWidth(860)
        lay = QVBoxLayout(col)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        hdr = QHBoxLayout()
        title = QLabel("Настройки")
        title.setObjectName("SectionTitle")
        btn_save_top = QPushButton("Сохранить настройки")
        btn_save_top.setObjectName("PrimaryBtn")
        btn_save_top.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save_top.clicked.connect(self._save_settings)
        hdr.addWidget(title)
        hdr.addStretch(1)
        hdr.addWidget(btn_save_top)
        lay.addLayout(hdr)

        # Group 1: Daily UX & Microphone (most frequent settings first)
        lbl_ux = QLabel("Управление и микрофон")
        lbl_ux.setObjectName("SubLabel")
        lay.addWidget(lbl_ux)

        ux_card = QFrame()
        ux_card.setObjectName("Card")
        uf = QFormLayout(ux_card)
        uf.setContentsMargins(18, 14, 18, 14)
        uf.setSpacing(10)
        self.st_theme = QComboBox()
        self.st_theme.addItem("Тёмная", "dark")
        self.st_theme.addItem("Светлая", "light")
        self.st_color_scheme = QComboBox()
        for sc_id, sc_lbl in COLOR_SCHEMES:
            self.st_color_scheme.addItem(sc_lbl, sc_id)
        self.st_color_scheme.currentIndexChanged.connect(self._on_color_scheme_combo_changed)
        self.st_nav_layout = QComboBox()
        self.st_nav_layout.addItem("Авто (сверху на малых, слева на больших)", "auto")
        self.st_nav_layout.addItem("Сверху (одна строка)", "top")
        self.st_nav_layout.addItem("Слева (сайдбар)", "left")
        self.st_nav_layout.addItem("Справа (сайдбар)", "right")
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
        uf.addRow("Цветовая схема:", self.st_color_scheme)
        uf.addRow("Расположение меню:", self.st_nav_layout)
        uf.addRow("Глобальный хоткей:", hotkey_row)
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

        # Group 1.5: Speech cleanup (0 ms regex)
        lbl_cl = QLabel("Очистка речи (0 мс regex)")
        lbl_cl.setObjectName("SubLabel")
        lay.addWidget(lbl_cl)

        cl_card = QFrame()
        cl_card.setObjectName("Card")
        cf = QFormLayout(cl_card)
        cf.setContentsMargins(18, 14, 18, 14)
        cf.setSpacing(10)

        self.st_cleanup_level = QComboBox()
        self.st_cleanup_level.addItem("Мягкая (только звуки ээ / эм / uh / um)", "soft")
        self.st_cleanup_level.addItem("Стандартная (+ запинки и повторы, рекомендуется)", "standard")
        self.st_cleanup_level.addItem("Сильная (+ слова-паразиты: в общем, короче, типа…)", "aggressive")
        self.st_cleanup_custom = QLineEdit()
        self.st_cleanup_custom.setPlaceholderText("Свои слова-паразиты через запятую (опционально): ну вот, как бы")
        self.st_spoken_punct = QCheckBox("Заменять произнесённые знаки («знак запятая» → ,)")
        self.st_spoken_punct.setToolTip(
            "Срабатывает только с префиксом ниже, чтобы обычные слова в диктовке не заменялись."
        )
        self.st_spoken_prefix = QLineEdit()
        self.st_spoken_prefix.setPlaceholderText("знак")
        self.st_spoken_prefix.setMaximumWidth(160)
        self.st_text_style = QComboBox()
        self.st_text_style.addItem("Обычный (как продиктовано)", "formal")
        self.st_text_style.addItem("Чат (без точки в конце)", "casual")
        self.st_text_style.addItem("Чат-минимализм (строчные, без пунктуации)", "very_casual")
        self.cleanup_test_in = QLineEdit()
        self.cleanup_test_in.setPlaceholderText("Проверка: Ээ, организовать, организовать работу на 10 mm, т.е. быстро")
        self.cleanup_test_out = QLabel("—")
        self.cleanup_test_out.setWordWrap(True)
        self.cleanup_test_out.setObjectName("SecondaryText")
        self.st_cleanup_level.currentIndexChanged.connect(self._update_cleanup_preview)
        self.st_cleanup_custom.textChanged.connect(self._update_cleanup_preview)
        self.st_spoken_punct.toggled.connect(self._update_cleanup_preview)
        self.st_spoken_prefix.textChanged.connect(self._update_cleanup_preview)
        self.st_text_style.currentIndexChanged.connect(self._update_cleanup_preview)
        self.cleanup_test_in.textChanged.connect(self._update_cleanup_preview)

        cf.addRow("Уровень очистки:", self.st_cleanup_level)
        cf.addRow("Свои паразиты:", self.st_cleanup_custom)
        cf.addRow("Голосовая пунктуация:", self.st_spoken_punct)
        cf.addRow("Префикс знаков:", self.st_spoken_prefix)
        cf.addRow("Стиль текста:", self.st_text_style)
        cf.addRow("Проверить фразу:", self.cleanup_test_in)
        cf.addRow("Результат:", self.cleanup_test_out)
        lay.addWidget(cl_card)

        # Group 2: ASR & Models
        lbl_asr = QLabel("Распознавание речи (ASR)")
        lbl_asr.setObjectName("SubLabel")
        lay.addWidget(lbl_asr)

        asr_card = QFrame()
        asr_card.setObjectName("Card")
        af = QFormLayout(asr_card)
        af.setContentsMargins(18, 14, 18, 14)
        af.setSpacing(10)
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
        self.st_asr_route_hint.setObjectName("MutedText")
        asr_actions_row = QHBoxLayout()
        self.btn_manage_models = QPushButton("Управление моделями…")
        self.btn_manage_models.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_manage_models.clicked.connect(self.model_manager_requested.emit)
        self.btn_toggle_asr_paths = QPushButton("Пути к моделям")
        self.btn_toggle_asr_paths.setCheckable(True)
        self.btn_toggle_asr_paths.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_asr_paths.toggled.connect(self._on_toggle_asr_paths)
        asr_actions_row.addWidget(self.btn_manage_models)
        asr_actions_row.addWidget(self.btn_toggle_asr_paths)
        asr_actions_row.addStretch(1)
        self.st_asr_device = QComboBox()
        self.st_asr_device.addItem("CPU (0 VRAM, рекомендуется)", "cpu")
        self.st_asr_device.addItem("Vulkan (GPU для whisper.cpp)", "vulkan")
        self.st_asr_device.addItem("CUDA (GPU для parakeet.dll)", "cuda")
        self.st_asr_hotwords = QCheckBox("Бустинг терминов словаря в Parakeet (hotwords, медленнее)")
        self.st_asr_hotwords.setToolTip(
            "Подаёт правильные написания из словаря как hotwords в Parakeet (beam search). "
            "Только для Parakeet; по умолчанию выключено."
        )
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
        self.st_mpv_path.setPlaceholderText("Пусто = автопоиск mpv / ffmpeg в PATH")
        af.addRow("Движок ASR:", self.st_asr_provider)
        af.addRow("В «Auto» предпочитать:", self.st_asr_auto_default)
        af.addRow("Активная модель:", self.st_asr_route_hint)
        af.addRow("", asr_actions_row)
        af.addRow("Устройство ASR:", self.st_asr_device)
        af.addRow("", self.st_asr_hotwords)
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

        # Group 3: Translator (llama.cpp)
        lbl_llm = QLabel("Офлайн-переводчик (llama.cpp)")
        lbl_llm.setObjectName("SubLabel")
        lay.addWidget(lbl_llm)

        llm_card = QFrame()
        llm_card.setObjectName("Card")
        lf = QFormLayout(llm_card)
        lf.setContentsMargins(18, 14, 18, 14)
        lf.setSpacing(10)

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
            "Автоматически запускать llama-server, когда включён перевод"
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

        lbl_api = QLabel("Локальный Bridge API")
        lbl_api.setObjectName("SubLabel")
        lay.addWidget(lbl_api)
        api_card = QFrame()
        api_card.setObjectName("Card")
        af = QFormLayout(api_card)
        af.setContentsMargins(18, 14, 18, 14)
        af.setSpacing(10)
        self.st_local_api_enabled = QCheckBox(
            "Включить локальный API для приложений и агентов (только 127.0.0.1)"
        )
        self.st_local_api_enabled.setToolTip(
            "OpenAI-совместимый POST /v1/audio/transcriptions, /v1/postprocess, "
            "GET /v1/history и словарь. Браузерные запросы (Origin) отклоняются."
        )
        self.st_local_api_port = QSpinBox()
        self.st_local_api_port.setRange(1024, 65535)
        self.st_local_api_port.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.st_local_api_port.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        af.addRow("", self.st_local_api_enabled)
        af.addRow("Порт API:", self.st_local_api_port)
        lay.addWidget(api_card)

        btn_save = QPushButton("Сохранить настройки")
        btn_save.setObjectName("PrimaryBtn")
        btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_save.clicked.connect(self._save_settings)
        lay.addWidget(btn_save, alignment=Qt.AlignmentFlag.AlignLeft)
        lay.addStretch(1)

        outer.addStretch(1)
        outer.addWidget(col, 100)
        outer.addStretch(1)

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
            self.st_color_scheme,
            self.st_nav_layout,
            self.st_cleanup_level,
            self.st_text_style,
            self.st_local_api_port,
            self.st_mic,
            self.st_paste_delay,
        ):
            w.installEventFilter(self._no_wheel_filter)

        scroll.setWidget(inner)
        return scroll

    # ---------- Theme & Icon Sync ----------
    def _refresh_toggle_icons(self) -> None:
        pal = get_palette(self._theme, self._color_scheme)
        self.mode_translate_chk.set_palette(pal)
        self.mode_cleanup_chk.set_palette(pal)

    def _refresh_action_icons(self) -> None:
        pal = get_palette(self._theme, self._color_scheme)
        theme_icon = make_icon("sun" if self._theme == "dark" else "moon", pal.text_secondary, 15)
        layout_icon = make_icon("layout", pal.text_secondary, 15)
        self.btn_theme_toggle.setIcon(theme_icon)
        if hasattr(self, "btn_theme_toggle_side"):
            self.btn_theme_toggle_side.setIcon(theme_icon)
        if hasattr(self, "btn_nav_layout_top"):
            self.btn_nav_layout_top.setIcon(layout_icon)
        if hasattr(self, "btn_nav_layout_side"):
            self.btn_nav_layout_side.setIcon(layout_icon)
        self._arrow_lbl.setPixmap(make_icon("arrow_right", pal.text_muted, 13).pixmap(13, 13))
        self._wave_lbl.setPixmap(make_icon("wave", pal.accent_icon, 14).pixmap(14, 14))
        self.btn_show_raw.setIcon(make_icon("eye", pal.text_secondary, 14))
        self.btn_copy_last.setIcon(make_icon("copy", pal.text_secondary, 14))
        is_rec = self._dictation_state == "recording"
        rec_icon = "stop" if is_rec else "mic"
        rec_color = (pal.accent if pal.name == "dark" else "#FFFFFF") if is_rec else pal.accent_text
        self.btn_record.setIcon(make_icon(rec_icon, rec_color, 14))
        self._refresh_toggle_icons()

    def _update_record_button_text(self) -> None:
        hk = _format_hotkey_label(self._settings.hotkey)
        if self._dictation_state == "recording":
            self.btn_record.setText("Остановить")
        elif self._dictation_state == "transcribing":
            self.btn_record.setText("Распознаю…")
        elif self._dictation_state == "translating":
            self.btn_record.setText("Перевожу…")
        else:
            self.btn_record.setText(f"Записать · {hk}")

    def apply_theme(self, theme: str = "dark", scheme: str | None = None) -> None:
        self._theme = "light" if (theme or "").strip().lower() == "light" else "dark"
        if scheme is not None:
            self._color_scheme = normalize_color_scheme(scheme)
        pal = get_palette(self._theme, self._color_scheme)
        apply_windows_titlebar_theme(self, self._theme, self._color_scheme)
        self.btn_theme_toggle.setToolTip(
            "Переключить на светлую тему" if self._theme == "dark" else "Переключить на тёмную тему"
        )
        self._refresh_nav_icons()
        self._refresh_action_icons()
        self.dict_test_out.setStyleSheet(f"color: {pal.accent_icon}; padding-top: 2px;")
        self._refresh_asr_settings_ui()
        ti = self.st_theme.findData(self._theme)
        if ti >= 0 and self.st_theme.currentIndex() != ti:
            self.st_theme.blockSignals(True)
            self.st_theme.setCurrentIndex(ti)
            self.st_theme.blockSignals(False)
        if hasattr(self, "st_color_scheme"):
            si = self.st_color_scheme.findData(self._color_scheme)
            if si >= 0 and self.st_color_scheme.currentIndex() != si:
                self.st_color_scheme.blockSignals(True)
                self.st_color_scheme.setCurrentIndex(si)
                self.st_color_scheme.blockSignals(False)
        if self._last_server_status is not None:
            self.update_server_status(self._last_server_status)
        self.set_dictation_state(self._dictation_state, self._last_dictation_msg)
        self._apply_mic_label_color()

    def _on_color_scheme_combo_changed(self, *_args) -> None:
        sc = normalize_color_scheme(str(self.st_color_scheme.currentData() or "orange"))
        if sc != self._color_scheme:
            self._color_scheme = sc
            self.color_scheme_changed.emit(sc)

    def _on_theme_toggle_clicked(self) -> None:
        next_theme = "light" if self._theme == "dark" else "dark"
        self.apply_theme(next_theme)
        self.theme_changed.emit(next_theme)

    def _apply_compute_segment_labels(self, is_gpu: bool) -> None:
        self.btn_compute_cpu.setText("CPU" if is_gpu else "CPU · 0 VRAM")
        self.btn_compute_gpu.setText("GPU · Vulkan" if is_gpu else "GPU")

    def _on_compute_segment_clicked(self, seg_id: int) -> None:
        is_gpu = seg_id == 1
        self._apply_compute_segment_labels(is_gpu)
        self.compute_mode_changed.emit("vulkan" if is_gpu else "cpu")

    def sync_compute_button(self, backend: str) -> None:
        is_gpu = (backend or "cpu").strip().lower() == "vulkan"
        self._compute_group.blockSignals(True)
        self.btn_compute_cpu.setChecked(not is_gpu)
        self.btn_compute_gpu.setChecked(is_gpu)
        self._apply_compute_segment_labels(is_gpu)
        self._compute_group.blockSignals(False)

    def _apply_mic_label_color(self) -> None:
        pal = get_palette(self._theme, self._color_scheme)
        if self._last_mic_color_role == "error":
            color = pal.err_fg
        elif self._last_mic_color_role == "warn":
            color = pal.warn_fg
        else:
            color = pal.text_muted
        self.status_mic_lbl.setStyleSheet(f"color: {color}; font-size: 11.5px;")

    def update_server_status(self, st: ServerStatus) -> None:
        self._last_server_status = st
        pal = get_palette(self._theme, self._color_scheme)
        if st.state == "ready_external":
            badge, sym, color = "внешний", "◇", pal.external_fg
            hint = "Подключён к внешнему серверу на этом ПК (при выходе не закрываем)."
        elif st.state == "ready_owned":
            badge, sym, color = "готов", "●", pal.ok_fg
            hint = "Локальный переводчик готов к работе."
        elif st.state == "starting":
            badge, sym, color = "загрузка…", "◐", pal.warn_fg
            hint = "Загружаю модель перевода…"
        elif st.state == "error":
            badge, sym, color = "ошибка", "▲", pal.err_fg
            hint = st.message or "Не удалось запустить переводчик."
        else:
            badge, sym, color = "выкл", "○", pal.idle_fg
            hint = "Выключен (включается автоматически, когда активен «Перевод»)."

        self.srv_badge.setText(f"{sym} Переводчик: {badge}")
        self.srv_badge.setToolTip(hint)
        self.srv_badge.setStyleSheet(f"color: {color}; font-size: 11.5px; font-weight: 500;")

        if st.state == "error":
            self._set_srv_expanded(True)

        self.btn_srv_quick_start.setVisible(st.state in ("stopped", "error") and not self._srv_expanded)

        model_info = f"Модель: {st.active_model}" if st.active_model else ""
        tech = " · ".join(x for x in (hint, model_info, st.base_url) if x)
        self.srv_info.setText(tech)

        self.btn_start_srv.setVisible(st.state in ("stopped", "error"))
        self.btn_stop_srv.setVisible(st.we_started and st.state in ("ready_owned", "starting"))
        self.btn_stop_srv.setEnabled(st.we_started and st.state in ("ready_owned", "starting"))

    def set_dictation_state(self, state: str, message: str = "") -> None:
        self._dictation_state = state
        self._last_dictation_msg = message
        pal = get_palette(self._theme, self._color_scheme)
        is_rec = state == "recording"

        self.btn_record.setProperty("recording", "true" if is_rec else "false")
        self.btn_record.style().unpolish(self.btn_record)
        self.btn_record.style().polish(self.btn_record)

        self._doc_card.setProperty("recording", "true" if is_rec else "false")
        self._doc_card.style().unpolish(self._doc_card)
        self._doc_card.style().polish(self._doc_card)

        self._update_record_button_text()
        self._refresh_action_icons()

        if is_rec:
            if not self.mode_translate_chk.isChecked():
                self._last_entry_had_translation = False
                self._apply_doc_layout_mode(False)
            self.asr_state_lbl.setText(message or "Идёт запись с микрофона…")
            self.asr_state_lbl.setStyleSheet(
                f"color: {pal.text}; font-size: 12px; font-weight: 600; background: transparent;"
            )
        elif state == "transcribing":
            self.asr_state_lbl.setText(message or "Распознаю речь…")
            self.asr_state_lbl.setStyleSheet(f"color: {pal.accent_icon}; font-size: 12px; font-weight: 500; background: transparent;")
        elif state == "translating":
            self.asr_state_lbl.setText(message or "Перевожу текст…")
            self.asr_state_lbl.setStyleSheet(f"color: {pal.warn_fg}; font-size: 12px; font-weight: 500; background: transparent;")
        elif state == "error":
            self.asr_state_lbl.setText(message or "Ошибка")
            self.asr_state_lbl.setStyleSheet(f"color: {pal.err_fg}; font-size: 12px; font-weight: 500; background: transparent;")
        else:
            txt = message or "Готово к диктовке"
            self.asr_state_lbl.setText(txt)
            # Quiet, refined metadata text (no loud green box)
            fg = pal.text if txt.startswith("Готово за") else pal.text_secondary
            weight = 500 if txt.startswith("Готово за") else 400
            self.asr_state_lbl.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: {weight}; background: transparent;")

    def _update_doc_footer(self, text: str, preset_name: str = "") -> None:
        if not hasattr(self, "_doc_footer_left"):
            return
        words = len((text or "").split())
        chars = len((text or "").strip())
        if words == 0:
            hk = _format_hotkey_label(self._settings.hotkey)
            self._doc_footer_left.setText(f"Нажмите {hk} или «Записать»")
            self._doc_footer_right.setText("")
            return
        self._doc_footer_left.setText(f"Слов: {words} · Символов: {chars}")
        self._doc_footer_right.setText(preset_name)

    def set_last_result(self, entry: HistoryEntry) -> None:
        self.last_raw_edit.setPlainText(entry.raw_text)
        self.last_final_edit.setPlainText(entry.final_text)
        self._update_doc_footer(entry.final_text or entry.raw_text, entry.preset_name)
        had_tr = bool(
            entry.target_lang
            and entry.target_lang != "same"
            and entry.raw_text.strip() != entry.final_text.strip()
        )
        self._last_entry_had_translation = had_tr
        self._apply_doc_layout_mode(self.mode_translate_chk.isChecked() or had_tr)

    def set_live_preview_text(self, raw_text: str, final_text: str = "") -> None:
        """Show live transcribed (and optionally translated) preview while recording."""
        if raw_text:
            self.last_raw_edit.setPlainText(f"{raw_text} …")
        shown = final_text or raw_text
        if shown:
            self.last_final_edit.setPlainText(f"{shown} …")

    def set_server_backend_label(self, label: str) -> None:
        if "нет Vulkan" in label:
            short = "CPU (нет Vulkan)"
        elif "Vulkan" in label:
            short = "GPU · Vulkan"
        else:
            short = "CPU · 0 VRAM"
        self.srv_title_lbl.setText(f"Переводчик ({short})")
        self.srv_title_lbl.setToolTip(f"Технический движок: {label}")

    def _toggle_srv_details(self) -> None:
        self._set_srv_expanded(not self._srv_expanded)

    def _set_srv_expanded(self, expanded: bool) -> None:
        self._srv_expanded = bool(expanded)
        self.srv_card.setVisible(self._srv_expanded)
        self.btn_srv_expand.setChecked(self._srv_expanded)
        self.btn_srv_expand.setText("Скрыть ▾" if self._srv_expanded else "Подробнее ▴")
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
        self._refresh_toggle_icons()
        if not mode.translate_enabled:
            self._last_entry_had_translation = False
        self._apply_doc_layout_mode(bool(mode.translate_enabled))
        self._refresh_mode_hint()

    def _refresh_mode_hint(self) -> None:
        src = str(self.mode_src_combo.currentData() or "auto")
        tgt = str(self.mode_tgt_combo.currentData() or "en")
        tr = self.mode_translate_chk.isChecked()
        cl = self.mode_cleanup_chk.isChecked()
        route = describe_asr_route(self._settings, src)

        short_asr = route.split("(")[0].strip() if "(" in route else route
        self.status_asr_lbl.setText(f"ASR: {short_asr}")
        self.status_asr_lbl.setToolTip(f"Активный движок распознавания: {route}")

        notes: list[str] = []
        if tr:
            src_lbl = "Auto" if src == "auto" else src.upper()
            notes.append(f"{src_lbl} → {tgt.upper()}" + (" + очистка" if cl else ""))
        elif cl:
            kind = detect_model_kind(self._settings.llm_model_path, override=self._settings.llm_model_kind)
            if kind == "mt":
                notes.append("Быстрая очистка (0 мс)")
        if src in ("be", "ja", "zh") and not self._asr_supports_forced_lang:
            notes.append("Для BE/JA/ZH подключите Whisper")
        self.mode_hint_lbl.setText(" · ".join(notes))

        if hasattr(self, "_asr_form"):
            self._refresh_asr_settings_ui()

    def _draft_asr_settings(self) -> AppSettings:
        return AppSettings(
            asr_provider=str(self.st_asr_provider.currentData() or "auto"),
            asr_auto_default=str(self.st_asr_auto_default.currentData() or "parakeet"),
            asr_device=str(self.st_asr_device.currentData() or "cpu"),
            asr_hotwords_enabled=self.st_asr_hotwords.isChecked(),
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
        self.btn_toggle_asr_paths.setText("Скрыть пути" if expanded else "Пути к моделям")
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
        pal = get_palette(self._theme, self._color_scheme)
        self.st_asr_route_hint.setStyleSheet(
            f"color: {pal.accent_icon}; background: {pal.badge_bg}; "
            f"border: 1px solid {pal.border}; border-radius: 8px; padding: 7px 10px; font-size: 12px;"
        )

    def _on_mode_control_changed(self, *_args) -> None:
        tr = self.mode_translate_chk.isChecked()
        self.mode_tgt_combo.setEnabled(tr)
        self._refresh_toggle_icons()
        if not tr:
            self._last_entry_had_translation = False
        self._apply_doc_layout_mode(tr)
        if not tr and (self._last_server_status is None or self._last_server_status.state != "error"):
            self._set_srv_expanded(False)
        mode = ModeConfig(
            source_lang=str(self.mode_src_combo.currentData() or "auto"),
            translate_enabled=tr,
            target_lang=str(self.mode_tgt_combo.currentData() or "en"),
            cleanup_enabled=self.mode_cleanup_chk.isChecked(),
            cleanup_level=self._settings.cleanup_level,
            cleanup_custom_words=self._settings.cleanup_custom_words,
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
        self._refresh_recent_rail()

    def _refresh_recent_rail(self) -> None:
        if not hasattr(self, "_recent_list"):
            return
        self._recent_list.clear()
        recent = self._history_entries[:14]
        self._recent_count_lbl.setText(f"{len(self._history_entries)}" if self._history_entries else "")
        for e in recent:
            ts = e.created_at
            try:
                ts = datetime.fromisoformat(e.created_at).astimezone().strftime("%H:%M")
            except Exception:
                pass
            txt = " ".join((e.final_text or e.raw_text or "").split())
            snippet = (txt[:88] + "…") if len(txt) > 88 else txt
            item = QListWidgetItem(f"{ts} · {e.preset_name}\n{snippet}")
            item.setData(Qt.ItemDataRole.UserRole, e.id)
            self._recent_list.addItem(item)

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
        self.st_local_api_enabled.setChecked(bool(getattr(s, "local_api_enabled", False)))
        self.st_local_api_port.setValue(int(getattr(s, "local_api_port", 18090)))
        self.st_asr_provider.setCurrentIndex(max(0, self.st_asr_provider.findData(s.asr_provider)))
        self.st_asr_auto_default.setCurrentIndex(
            max(0, self.st_asr_auto_default.findData(s.asr_auto_default))
        )
        di = self.st_asr_device.findData(s.asr_device)
        self.st_asr_device.setCurrentIndex(max(0, di))
        self.st_asr_hotwords.setChecked(bool(getattr(s, "asr_hotwords_enabled", False)))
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
        self._update_record_button_text()
        self.st_cleanup_level.setCurrentIndex(
            max(0, self.st_cleanup_level.findData(getattr(s, "cleanup_level", "standard")))
        )
        self.st_cleanup_custom.setText(getattr(s, "cleanup_custom_words", ""))
        self.st_spoken_punct.setChecked(bool(getattr(s, "spoken_punctuation_enabled", False)))
        self.st_spoken_prefix.setText(getattr(s, "spoken_punctuation_prefix", "знак"))
        self.st_text_style.setCurrentIndex(
            max(0, self.st_text_style.findData(getattr(s, "text_style", "formal")))
        )
        self._update_cleanup_preview()
        self.apply_theme(s.theme, getattr(s, "color_scheme", "orange"))
        self.set_nav_layout(getattr(s, "nav_layout", "auto"))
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

        def _preview(text: str, limit: int = 160) -> str:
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
            shown = e.final_text.strip() or e.raw_text.strip()
            text_item = QTableWidgetItem(_preview(shown))
            self.hist_table.setItem(row, 0, t_item)
            self.hist_table.setItem(row, 1, mode_item)
            self.hist_table.setItem(row, 2, text_item)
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
            self._hist_raw_box.setVisible(False)
            self.hist_meta_lbl.setText(
                "Ничего не найдено по запросу." if q else "История пока пуста."
            )
            self.btn_hist_rerun.setEnabled(False)
            self.btn_hist_original.setEnabled(False)
            self.btn_copy_hist_raw.setEnabled(False)
            self.btn_copy_hist_final.setEnabled(False)

    def _on_history_selection(self) -> None:
        rows = self.hist_table.selectionModel().selectedRows()
        if not rows:
            self._selected_entry_id = None
            self.hist_raw_view.clear()
            self.hist_final_view.clear()
            self._hist_raw_box.setVisible(False)
            self.hist_meta_lbl.setText("Выберите запись в списке (двойной клик — копировать).")
            self.btn_hist_rerun.setEnabled(False)
            self.btn_hist_original.setEnabled(False)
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
                differs = bool(e.raw_text.strip() and e.raw_text.strip() != e.final_text.strip())
                self._hist_raw_box.setVisible(differs)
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
                self.btn_hist_original.setEnabled(bool(e.raw_text.strip()))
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

    def _show_history_original(self) -> None:
        if self._selected_entry_id is None:
            return
        entry = next(
            (e for e in self._history_entries if e.id == self._selected_entry_id), None
        )
        if entry is None or not entry.raw_text.strip():
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Оригинал записи")
        dlg.setModal(True)
        dlg.resize(640, 420)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        ts = entry.created_at
        try:
            ts = datetime.fromisoformat(entry.created_at).astimezone().strftime("%d.%m.%Y %H:%M:%S")
        except Exception:
            pass
        meta = QLabel(f"{ts}  ·  {entry.preset_name}  ·  исходное распознавание без очистки и перевода")
        meta.setObjectName("MutedText")
        meta.setWordWrap(True)
        lay.addWidget(meta)

        view = QPlainTextEdit()
        view.setObjectName("DocViewMuted")
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setReadOnly(True)
        view.setPlainText(entry.raw_text)
        lay.addWidget(view, 1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_copy = QPushButton("Копировать")
        btn_copy.setObjectName("GhostBtn")
        btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_copy.clicked.connect(lambda: self.copy_text_requested.emit(view.toPlainText()))
        btn_close = QPushButton("Закрыть")
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.clicked.connect(dlg.accept)
        btn_row.addWidget(btn_copy)
        btn_row.addWidget(btn_close)
        lay.addLayout(btn_row)

        apply_windows_titlebar_theme(dlg, self._theme, self._color_scheme)
        dlg.exec()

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
            QMessageBox.StandardButton.No,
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

    def _update_cleanup_preview(self, *_args) -> None:
        if not hasattr(self, "cleanup_test_in"):
            return
        sample = self.cleanup_test_in.text()
        if not sample.strip():
            self.cleanup_test_out.setText("—")
            return
        lang = str(self.mode_src_combo.currentData() or self._settings.source_lang or "auto")
        sample = apply_spoken_punctuation(
            sample,
            language=lang,
            enabled=self.st_spoken_punct.isChecked(),
            prefix=self.st_spoken_prefix.text().strip() or "знак",
        )
        res = clean_fillers(
            sample,
            language=lang,
            level=str(self.st_cleanup_level.currentData() or "standard"),
            custom_fillers=self.st_cleanup_custom.text(),
        )
        res = apply_text_style(res, str(self.st_text_style.currentData() or "formal"))
        self.cleanup_test_out.setText(res)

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
        short_mic = resolved.message
        if len(short_mic) > 46:
            short_mic = short_mic[:45] + "…"
        dot = "▲" if not resolved.available else "●"
        self.status_mic_lbl.setText(f"{dot} {short_mic}")
        self.status_mic_lbl.setToolTip(f"Микрофон: {resolved.message}")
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
            local_api_enabled=self.st_local_api_enabled.isChecked(),
            local_api_port=int(self.st_local_api_port.value()),
            asr_provider=str(self.st_asr_provider.currentData() or "auto"),
            asr_auto_default=str(self.st_asr_auto_default.currentData() or "parakeet"),
            asr_device=str(self.st_asr_device.currentData() or "cpu"),
            asr_hotwords_enabled=self.st_asr_hotwords.isChecked(),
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
            cleanup_level=str(self.st_cleanup_level.currentData() or "standard"),
            cleanup_custom_words=self.st_cleanup_custom.text().strip(),
            spoken_punctuation_enabled=self.st_spoken_punct.isChecked(),
            spoken_punctuation_prefix=self.st_spoken_prefix.text().strip() or "знак",
            text_style=str(self.st_text_style.currentData() or "formal"),
            theme=str(self.st_theme.currentData() or self._theme),
            color_scheme=normalize_color_scheme(str(self.st_color_scheme.currentData() or self._color_scheme)),
            nav_layout=str(self.st_nav_layout.currentData() or self._nav_layout),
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
