from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QHBoxLayout,
    QMenu,
    QPushButton,
    QWidget,
)

from ..config import Preset


class _DotsMeter(QWidget):
    """Compact 8-dot indicator matching FluidVoice's floating pill aesthetic."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(78, 24)
        self._state = "idle"
        self._level = 0.0
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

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
                color = QColor("#2dd4bf")
                p.setBrush(color)
                p.setPen(Qt.PenStyle.NoPen)
                p.drawRoundedRect(x - 2.0, cy - amp / 2.0, 4.0, amp, 2.0, 2.0)
            elif self._state in ("transcribing", "translating"):
                pulse = 0.35 + 0.65 * (0.5 + 0.5 * math.sin(self._phase * 1.4 - i * 0.65))
                color = QColor("#5eead4" if self._state == "transcribing" else "#fbbf24")
                color.setAlphaF(pulse)
                p.setBrush(color)
                p.setPen(Qt.PenStyle.NoPen)
                r = 2.0 + pulse * 1.4
                p.drawEllipse(x - r, cy - r, r * 2.0, r * 2.0)
            elif self._state == "done":
                p.setBrush(QColor("#34d399"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(x - 2.0, cy - 2.0, 4.0, 4.0)
            elif self._state == "error":
                p.setBrush(QColor("#f87171"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(x - 2.0, cy - 2.0, 4.0, 4.0)
            else:
                p.setBrush(QColor(210, 220, 230, 125))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(x - 1.9, cy - 1.9, 3.8, 3.8)


class FloatingOverlay(QWidget):
    """Minimal dark floating pill overlay (draggable, always on top)."""

    toggle_record = Signal()
    preset_selected = Signal(str)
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
        self._presets: list[Preset] = []
        self._active_preset_id = ""

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self.mic_btn = QPushButton("●")
        self.mic_btn.setFixedSize(26, 26)
        self.mic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_btn.setToolTip("Старт / Стоп записи")
        self.mic_btn.clicked.connect(self.toggle_record.emit)
        self._style_mic("idle")

        self.dots = _DotsMeter(self)

        self.preset_btn = QPushButton("RU → EN* ⌄")
        self.preset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.preset_btn.setStyleSheet(
            """
            QPushButton {
                background: transparent;
                border: none;
                color: #f0f6fc;
                font-size: 12px;
                font-weight: 600;
                padding: 3px 6px;
                border-radius: 6px;
            }
            QPushButton:hover { background: rgba(255,255,255,0.08); }
            """
        )
        self.preset_btn.clicked.connect(self._show_preset_menu)

        self.more_btn = QPushButton("•••")
        self.more_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.more_btn.setFixedWidth(26)
        self.more_btn.setStyleSheet(
            """
            QPushButton {
                background: transparent;
                border: none;
                color: #b1bac4;
                font-size: 12px;
                padding: 3px 2px;
                border-radius: 6px;
            }
            QPushButton:hover { background: rgba(255,255,255,0.08); color: #fff; }
            """
        )
        self.more_btn.clicked.connect(self._show_more_menu)

        layout.addWidget(self.mic_btn)
        layout.addWidget(self.dots)
        layout.addSpacing(4)
        layout.addWidget(self.preset_btn)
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

    def _style_mic(self, state: str) -> None:
        if state == "recording":
            border, bg, fg = "#2dd4bf", "#164e4a", "#5eead4"
        elif state in ("transcribing", "translating"):
            border, bg, fg = "#fbbf24", "#453311", "#fde68a"
        elif state == "error":
            border, bg, fg = "#f87171", "#4a1d1f", "#fecaca"
        elif state == "done":
            border, bg, fg = "#34d399", "#134330", "#6ee7b7"
        else:
            border, bg, fg = "#525d69", "rgba(255,255,255,0.06)", "#e6edf3"
        self.mic_btn.setStyleSheet(
            f"""
            QPushButton {{
                background: {bg};
                border: 1.5px solid {border};
                border-radius: 13px;
                color: {fg};
                font-size: 10px;
                padding: 0px;
            }}
            QPushButton:hover {{ border-color: #2dd4bf; }}
            """
        )

    def set_presets(self, presets: list[Preset], active_id: str) -> None:
        self._presets = [p for p in presets if not p.is_subtitle_preset]
        self._active_preset_id = active_id
        self._refresh_preset_label()

    def _refresh_preset_label(self) -> None:
        label = "Preset"
        for p in self._presets:
            if p.id == self._active_preset_id:
                label = p.short_label or p.name
                break
        if self._state == "recording":
            self.preset_btn.setText("Запись…")
        elif self._state == "transcribing":
            self.preset_btn.setText("ASR…")
        elif self._state == "translating":
            self.preset_btn.setText("LLM…")
        elif self._state == "done":
            self.preset_btn.setText("Готово ✓")
        elif self._state == "error":
            self.preset_btn.setText("Ошибка")
        else:
            self.preset_btn.setText(f"{label} ⌄")
        self.adjustSize()

    def set_state(self, state: str, tooltip: str = "") -> None:
        self._state = state
        self._style_mic(state)
        self.dots.set_state(state)
        if tooltip:
            self.setToolTip(tooltip)
        self._refresh_preset_label()
        if state in ("done", "error"):
            self._reset_timer.start(2200)
        else:
            self._reset_timer.stop()

    def set_level(self, level: float) -> None:
        self.dots.set_level(level)

    def _show_preset_menu(self) -> None:
        menu = QMenu(self)
        for p in self._presets:
            act = menu.addAction(p.name)
            act.setCheckable(True)
            act.setChecked(p.id == self._active_preset_id)
            act.triggered.connect(lambda _checked=False, pid=p.id: self.preset_selected.emit(pid))
        menu.exec(self.preset_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 6)))

    def _show_more_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Открыть окно VoiceBridge", self.open_main.emit)
        menu.addAction("Скопировать последний результат", self.copy_last.emit)
        menu.addSeparator()
        menu.addAction("Скрыть оверлей", self.hide_requested.emit)
        menu.addAction("Выход (полностью)", self.quit_requested.emit)
        menu.exec(self.more_btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 6)))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, 18, 18)
        p.fillPath(path, QColor(24, 27, 30, 232))
        border_color = QColor("#2dd4bf") if self._state == "recording" else QColor(72, 82, 92, 180)
        p.setPen(QPen(border_color, 1.2))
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
