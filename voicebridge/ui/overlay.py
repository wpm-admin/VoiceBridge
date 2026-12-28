from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..config import SUPPORTED_LANGUAGES, ModeConfig
from .icons import make_icon
from .theme import ThemePalette, get_palette


class _DotsMeter(QWidget):
    """Compact 8-dot indicator matching a minimal floating pill aesthetic."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(78, 24)
        self._state = "idle"
        self._level = 0.0
        self._phase = 0.0
        self._palette = get_palette("dark")
        self._preview_banner = _LivePreviewBanner()
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def set_state(self, state: str) -> None:
        self._state = state
        if state == "idle":
            self._level = 0.0
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, level))

    def _tick(self) -> None:
        if self._state in ("recording", "transcribing", "translating"):
            self._phase += 0.35
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n = 8
        spacing = 9.0
        start_x = (self.width() - (n - 1) * spacing) / 2.0
        cy = self.height() / 2.0

        for i in range(n):
            x = start_x + i * spacing
            if self._state == "recording":
                wave = 0.5 + 0.5 * math.sin(self._phase + i * 0.7)
                amp = 3.2 + (self._level * 12.0 * (0.45 + 0.55 * wave))
                color = QColor(self._palette.accent)
                p.setBrush(color)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(QRectF(x - 2.0, cy - amp / 2.0, 4.0, amp), 2.0, 2.0)
            elif self._state in ("transcribing", "translating"):
                pulse = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self._phase * 1.4 - i * 0.65))
                color = QColor(self._palette.accent_hover if self._state == "transcribing" else self._palette.warn_fg)
                color.setAlphaF(pulse)
                p.setBrush(color)
                p.setPen(Qt.PenStyle.NoPen)
                r = 2.0 + pulse * 1.4
                p.drawEllipse(QRectF(x - r, cy - r, r * 2.0, r * 2.0))
            elif self._state == "done":
                p.setBrush(QColor(self._palette.ok_fg))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QRectF(x - 2.0, cy - 2.0, 4.0, 4.0))
            elif self._state == "error":
                p.setBrush(QColor(self._palette.err_fg))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QRectF(x - 2.0, cy - 2.0, 4.0, 4.0))
            else:
                idle_c = QColor(self._palette.pill_muted)
                idle_c.setAlpha(140)
                p.setBrush(idle_c)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QRectF(x - 1.9, cy - 1.9, 3.8, 3.8))


class _LivePreviewBanner(QWidget):
    """Click-through 1-2 line floating banner anchored above FloatingOverlay during recording."""

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self._palette = get_palette("dark")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setMaximumWidth(440)
        layout.addWidget(self.label)
        self.apply_theme("dark")

    def apply_theme(self, theme: str = "dark", scheme: str = "aurora") -> None:
        self._palette = get_palette(theme, scheme)
        self.label.setStyleSheet(
            f"color: {self._palette.pill_fg}; font-size: 12px; font-weight: 500; background: transparent;"
        )
        self.update()

    def set_preview(self, text: str) -> None:
        clean = " ".join((text or "").split())
        if len(clean) > 140:
            clean = f"… {clean[-137:]}"
        self.label.setText(f"{clean} …" if clean else "")
        self.adjustSize()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 12, 12)
        r, g, b, a = self._palette.pill_bg
        p.fillPath(path, QColor(r, g, b, min(255, a + 12)))
        p.setPen(QPen(QColor(self._palette.pill_border), 1.0))
        p.drawPath(path)


class FloatingOverlay(QWidget):
    """Minimal dark floating pill overlay (draggable, always on top)."""

    toggle_record = Signal()
    mode_changed = Signal(object)  # ModeConfig
    open_main = Signal()
    copy_last = Signal()
    hide_requested = Signal()
    quit_requested = Signal()

    def __init__(self) -> None:
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._drag_offset: QPoint | None = None
        self._state = "idle"
        self._error_text = ""
        self._mode = ModeConfig()
        self._palette = get_palette("dark")
        self._preview_banner = _LivePreviewBanner()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self.mic_btn = QPushButton("")
        self.mic_btn.setFixedSize(26, 26)
        self.mic_btn.setIconSize(QSize(13, 13))
        self.mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_btn.setToolTip("Старт / Стоп записи")
        self.mic_btn.clicked.connect(self.toggle_record.emit)

        self.dots = _DotsMeter(self)

        self.mode_btn = QPushButton("Auto · чист. ⌄")
        self.mode_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mode_btn.clicked.connect(self._show_mode_menu)

        self.more_btn = QPushButton("•••")
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setFixedWidth(26)
        self.more_btn.clicked.connect(self._show_more_menu)
        self.apply_theme("dark")

        layout.addWidget(self.mic_btn)
        layout.addWidget(self.dots)
        layout.addSpacing(4)
        layout.addWidget(self.mode_btn)
        layout.addWidget(self.more_btn)

        self.adjustSize()
        self._move_to_default_bottom_center()

        self._reset_timer = QTimer(self)
        self._reset_timer.setSingleShot(True)
        self._reset_timer.timeout.connect(lambda: self.set_state("idle"))

    def _move_to_default_bottom_center(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 28
        self.move(x, y)

    def apply_theme(self, theme: str = "dark", scheme: str = "aurora") -> None:
        pal = get_palette(theme, scheme)
        self._palette = pal
        self._preview_banner.apply_theme(theme, scheme)
        self.dots.set_palette(pal)
        self.mode_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: transparent;
                border: none;
                color: {pal.pill_fg};
                font-size: 12px;
                font-weight: 600;
                padding: 3px 6px;
                border-radius: 6px;
            }}
            QPushButton:hover {{ background: {pal.pill_hover}; }}
            """
        )
        self.more_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: transparent;
                border: none;
                color: {pal.pill_muted};
                font-size: 12px;
                padding: 3px 2px;
                border-radius: 6px;
            }}
            QPushButton:hover {{ background: {pal.pill_hover}; color: {pal.pill_fg}; }}
            """
        )
        self._style_mic(self._state)
        self.update()

    def _style_mic(self, state: str) -> None:
        pal = self._palette
        if state == "recording":
            border, bg, fg = pal.accent, pal.accent_soft, pal.accent
        elif state in ("transcribing", "translating"):
            border, bg, fg = pal.warn_fg, pal.badge_bg, pal.warn_fg
        elif state == "error":
            border, bg, fg = pal.err_fg, pal.danger_bg, pal.err_fg
        elif state == "done":
            border, bg, fg = pal.ok_fg, pal.badge_bg, pal.ok_fg
        else:
            border, bg, fg = pal.pill_border, "transparent", pal.pill_fg
        self.mic_btn.setIcon(make_icon("stop" if state == "recording" else "mic", fg, 13))
        self.mic_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: {bg};
                border: 1.5px solid {border};
                border-radius: 13px;
                padding: 0px;
            }}
            QPushButton:hover {{ border-color: {pal.accent}; }}
            """
        )

    def set_mode(self, mode: ModeConfig) -> None:
        self._mode = ModeConfig(
            source_lang=mode.source_lang,
            translate_enabled=mode.translate_enabled,
            target_lang=mode.target_lang,
            cleanup_enabled=mode.cleanup_enabled,
        )
        self._refresh_mode_label()

    def _emit_mode_update(self, **kwargs) -> None:
        updated = ModeConfig(
            source_lang=kwargs.get("source_lang", self._mode.source_lang),
            translate_enabled=kwargs.get("translate_enabled", self._mode.translate_enabled),
            target_lang=kwargs.get("target_lang", self._mode.target_lang),
            cleanup_enabled=kwargs.get("cleanup_enabled", self._mode.cleanup_enabled),
        )
        self.set_mode(updated)
        self.mode_changed.emit(updated)

    def _refresh_mode_label(self) -> None:
        if self._state == "recording":
            self.mode_btn.setText("Запись…")
        elif self._state == "transcribing":
            self.mode_btn.setText("Текст…")
        elif self._state == "translating":
            self.mode_btn.setText("Перевод…")
        elif self._state == "done":
            self.mode_btn.setText("Готово ✓")
        elif self._state == "error":
            low = self._error_text.lower()
            if "пустая запись" in low or "не распознана" in low:
                self.mode_btn.setText("Пусто")
            else:
                self.mode_btn.setText("Ошибка")
        else:
            self.mode_btn.setText(f"{self._mode.hud_label()} ⌄")
        self.adjustSize()

    def set_state(self, state: str, tooltip: str = "") -> None:
        self._state = state
        self._error_text = tooltip if state == "error" else ""
        self._style_mic(state)
        self.dots.set_state(state)
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh_mode_label()
        if state in ("idle", "done", "error"):
            self._preview_banner.hide()
            self._preview_banner.set_preview("")
        if state in ("done", "error"):
            self._reset_timer.start(2200)
        else:
            self._reset_timer.stop()

    def set_live_preview_text(self, raw_text: str, final_text: str = "") -> None:
        """Show live transcribed/translated snippet directly above the floating pill."""
        shown = (final_text or raw_text).strip()
        if not shown or self._state not in ("recording", "transcribing", "translating"):
            self._preview_banner.hide()
            return
        self._preview_banner.set_preview(shown)
        self._reposition_preview_banner()
        if self.isVisible():
            self._preview_banner.show()

    def _reposition_preview_banner(self) -> None:
        pill = self.geometry()
        bw = self._preview_banner.width()
        bh = self._preview_banner.height()
        x = pill.x() + (pill.width() - bw) // 2
        y = pill.y() - bh - 8
        screen = QGuiApplication.screenAt(pill.center()) or QGuiApplication.primaryScreen()
        if screen is not None:
            geo = screen.availableGeometry()
            x = max(geo.x() + 8, min(x, geo.right() - bw - 8))
            y = max(geo.y() + 8, y)
        self._preview_banner.move(x, y)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        if self._preview_banner.isVisible():
            self._reposition_preview_banner()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._preview_banner.hide()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._preview_banner.close()
        super().closeEvent(event)

    def set_level(self, level: float) -> None:
        self.dots.set_level(level)

    def _show_mode_menu(self) -> None:
        menu = QMenu(self)

        src_menu = menu.addMenu(f"Язык речи: {SUPPORTED_LANGUAGES.get(self._mode.source_lang, self._mode.source_lang)}")
        for code, lbl in SUPPORTED_LANGUAGES.items():
            act = src_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(self._mode.source_lang == code)
            act.triggered.connect(lambda _c=False, c=code: self._emit_mode_update(source_lang=c))

        menu.addSeparator()

        tr_act = menu.addAction("Переводить")
        tr_act.setCheckable(True)
        tr_act.setChecked(self._mode.translate_enabled)
        tr_act.triggered.connect(
            lambda checked=False: self._emit_mode_update(translate_enabled=bool(checked))
        )

        tgt_menu = menu.addMenu(
            f"На какой язык: {SUPPORTED_LANGUAGES.get(self._mode.target_lang, self._mode.target_lang)}"
        )
        tgt_menu.setEnabled(self._mode.translate_enabled)
        for code, lbl in SUPPORTED_LANGUAGES.items():
            if code == "auto":
                continue
            act = tgt_menu.addAction(lbl)
            act.setCheckable(True)
            act.setChecked(self._mode.target_lang == code)
            act.triggered.connect(
                lambda _c=False, c=code: self._emit_mode_update(target_lang=c, translate_enabled=True)
            )

        menu.addSeparator()

        cl_act = menu.addAction("Очищать речь (паразиты)")
        cl_act.setCheckable(True)
        cl_act.setChecked(self._mode.cleanup_enabled)
        cl_act.triggered.connect(
            lambda checked=False: self._emit_mode_update(cleanup_enabled=bool(checked))
        )

        menu.exec(self.mode_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 6)))

    def _show_more_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Открыть окно VoiceBridge", self.open_main.emit)
        menu.addAction("Скопировать последний результат", self.copy_last.emit)
        menu.addSeparator()
        menu.addAction("Скрыть оверлей", self.hide_requested.emit)
        menu.addAction("Выход (полностью)", self.quit_requested.emit)
        menu.exec(self.more_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 6)))

    def paintEvent(self, _event) -> None:  # noqa: N802
        pal = self._palette
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)
        r, g, b, a = pal.pill_bg
        p.fillPath(path, QColor(r, g, b, a))
        border_color = QColor(pal.accent) if self._state == "recording" else QColor(pal.pill_border)
        p.setPen(QPen(border_color, 1.3))
        p.drawPath(path)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_offset = None
        event.accept()
