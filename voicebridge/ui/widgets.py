from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from .theme import ThemePalette, get_palette


class ToggleSwitch(QAbstractButton):
    """Crisp native-style pill toggle switch (track + knob + label).

    API-compatible with QCheckBox / checkable QPushButton (.isChecked(), .setChecked(), .toggled).
    """

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._palette: ThemePalette = get_palette("dark")
        self._hovered: bool = False
        self._track_w: int = 34
        self._track_h: int = 19
        self._gap: int = 8

    def set_palette(self, palette: ThemePalette) -> None:
        self._palette = palette
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802
        fm = self.fontMetrics()
        txt_w = fm.horizontalAdvance(self.text()) + 6 if self.text() else 0
        w = self._track_w + (self._gap + txt_w if txt_w else 0) + 4
        h = max(self._track_h + 10, fm.height() + 8, 30)
        return QSize(w, h)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self._palette
        checked = self.isChecked()
        enabled = self.isEnabled()

        # Track geometry
        ty = (self.height() - self._track_h) / 2.0
        track_rect = QRectF(1.0, ty, float(self._track_w), float(self._track_h))
        radius = self._track_h / 2.0

        if not enabled:
            track_color = QColor(pal.border)
            track_color.setAlpha(150)
        elif checked:
            track_color = QColor(pal.accent_hover if self._hovered else pal.accent)
        else:
            track_color = QColor(pal.border_strong if self._hovered else pal.switch_off)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track_color)
        p.drawRoundedRect(track_rect, radius, radius)

        # Subtle outline on OFF track so it stays legible on both dark & light surfaces
        if not checked and enabled:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(pal.border_strong), 1.0))
            p.drawRoundedRect(track_rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

        # White knob (left = OFF, right = ON)
        knob_d = self._track_h - 4.0
        kx = (track_rect.right() - knob_d - 2.0) if checked else (track_rect.left() + 2.0)
        ky = track_rect.top() + 2.0
        knob_rect = QRectF(kx, ky, knob_d, knob_d)

        # Soft subtle drop shadow under knob
        shadow = QColor(0, 0, 0, 48 if pal.name == "light" else 85)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(shadow)
        p.drawEllipse(knob_rect.translated(0.0, 0.8))

        p.setBrush(QColor("#FFFFFF" if enabled else pal.text_muted))
        p.drawEllipse(knob_rect)

        # Label text
        if self.text():
            font = QFont(self.font())
            font.setWeight(QFont.Weight.DemiBold if checked else QFont.Weight.Medium)
            p.setFont(font)
            text_color = QColor(
                pal.text_muted
                if not enabled
                else (pal.text if checked else pal.text_secondary)
            )
            p.setPen(text_color)
            text_rect = QRectF(
                track_rect.right() + self._gap,
                0.0,
                max(0.0, self.width() - (track_rect.right() + self._gap)),
                float(self.height()),
            )
            p.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.text(),
            )

        p.end()
