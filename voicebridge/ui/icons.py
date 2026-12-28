from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


def _render_icon_pixmap(name: str, color: str, size: int, scale: int = 2) -> QPixmap:
    px = size * scale
    pix = QPixmap(px, px)
    pix.setDevicePixelRatio(float(scale))
    pix.fill(Qt.GlobalColor.transparent)

    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Paint in logical 24x24 coordinates scaled to `size`
    s = size / 24.0
    p.scale(s, s)

    pen = QPen(QColor(color), 1.85, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if name == "mic":
        p.drawRoundedRect(QRectF(9.0, 2.5, 6.0, 10.5), 3.0, 3.0)
        arc = QPainterPath()
        arc.moveTo(5.5, 11.0)
        arc.arcTo(QRectF(5.5, 4.5, 13.0, 13.0), 180.0, 180.0)
        p.drawPath(arc)
        p.drawLine(QPointF(12.0, 17.5), QPointF(12.0, 21.0))
        p.drawLine(QPointF(8.5, 21.0), QPointF(15.5, 21.0))

    elif name == "stop":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(QRectF(6.5, 6.5, 11.0, 11.0), 2.5, 2.5)

    elif name == "clock":
        p.drawEllipse(QRectF(3.0, 3.0, 18.0, 18.0))
        p.drawLine(QPointF(12.0, 7.0), QPointF(12.0, 12.0))
        p.drawLine(QPointF(12.0, 12.0), QPointF(15.5, 14.0))

    elif name == "file":
        path = QPainterPath()
        path.moveTo(6.0, 2.5)
        path.lineTo(14.5, 2.5)
        path.lineTo(19.0, 7.0)
        path.lineTo(19.0, 20.0)
        path.quadTo(19.0, 21.5, 17.5, 21.5)
        path.lineTo(6.5, 21.5)
        path.quadTo(5.0, 21.5, 5.0, 20.0)
        path.lineTo(5.0, 4.0)
        path.quadTo(5.0, 2.5, 6.0, 2.5)
        p.drawPath(path)
        p.drawLine(QPointF(14.0, 2.5), QPointF(14.0, 7.5))
        p.drawLine(QPointF(14.0, 7.5), QPointF(19.0, 7.5))
        p.drawLine(QPointF(8.5, 13.0), QPointF(15.5, 13.0))
        p.drawLine(QPointF(8.5, 16.8), QPointF(13.5, 16.8))

    elif name == "sliders":
        p.drawLine(QPointF(4.0, 7.0), QPointF(20.0, 7.0))
        p.drawLine(QPointF(4.0, 12.0), QPointF(20.0, 12.0))
        p.drawLine(QPointF(4.0, 17.0), QPointF(20.0, 17.0))
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(9.0, 7.0), 2.1, 2.1)
        p.drawEllipse(QPointF(15.5, 12.0), 2.1, 2.1)
        p.drawEllipse(QPointF(10.5, 17.0), 2.1, 2.1)

    elif name == "book":
        path = QPainterPath()
        path.moveTo(5.0, 19.5)
        path.lineTo(5.0, 5.0)
        path.quadTo(5.0, 3.0, 7.0, 3.0)
        path.lineTo(19.0, 3.0)
        path.lineTo(19.0, 21.0)
        path.lineTo(7.0, 21.0)
        path.quadTo(5.0, 21.0, 5.0, 19.0)
        path.quadTo(5.0, 17.0, 7.0, 17.0)
        path.lineTo(19.0, 17.0)
        p.drawPath(path)
        p.drawLine(QPointF(9.0, 8.0), QPointF(15.0, 8.0))
        p.drawLine(QPointF(9.0, 11.5), QPointF(13.5, 11.5))

    elif name == "settings":
        p.drawEllipse(QRectF(9.0, 9.0, 6.0, 6.0))
        p.drawEllipse(QRectF(5.2, 5.2, 13.6, 13.6))
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1 = 12.0 + math.cos(rad) * 7.2
            y1 = 12.0 + math.sin(rad) * 7.2
            x2 = 12.0 + math.cos(rad) * 9.8
            y2 = 12.0 + math.sin(rad) * 9.8
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif name == "sun":
        p.drawEllipse(QRectF(8.0, 8.0, 8.0, 8.0))
        for deg in range(0, 360, 45):
            rad = math.radians(deg)
            x1 = 12.0 + math.cos(rad) * 6.5
            y1 = 12.0 + math.sin(rad) * 6.5
            x2 = 12.0 + math.cos(rad) * 9.5
            y2 = 12.0 + math.sin(rad) * 9.5
            p.drawLine(QPointF(x1, y1), QPointF(x2, y2))

    elif name == "moon":
        path = QPainterPath()
        path.moveTo(19.5, 14.5)
        path.cubicTo(16.5, 15.8, 12.2, 14.2, 10.6, 10.5)
        path.cubicTo(9.5, 8.0, 10.0, 5.2, 11.5, 3.2)
        path.cubicTo(6.8, 3.6, 3.3, 7.6, 3.5, 12.5)
        path.cubicTo(3.8, 17.5, 8.0, 21.0, 13.0, 20.8)
        path.cubicTo(16.2, 20.6, 18.7, 18.0, 19.5, 14.5)
        p.drawPath(path)

    elif name == "copy":
        p.drawRoundedRect(QRectF(9.0, 9.0, 11.0, 11.0), 2.0, 2.0)
        path = QPainterPath()
        path.moveTo(6.0, 15.0)
        path.lineTo(5.0, 15.0)
        path.quadTo(4.0, 15.0, 4.0, 14.0)
        path.lineTo(4.0, 5.0)
        path.quadTo(4.0, 4.0, 5.0, 4.0)
        path.lineTo(14.0, 4.0)
        path.quadTo(15.0, 4.0, 15.0, 5.0)
        path.lineTo(15.0, 6.0)
        p.drawPath(path)

    elif name == "eye":
        path = QPainterPath()
        path.moveTo(2.5, 12.0)
        path.quadTo(12.0, 3.5, 21.5, 12.0)
        path.quadTo(12.0, 20.5, 2.5, 12.0)
        p.drawPath(path)
        p.drawEllipse(QRectF(9.2, 9.2, 5.6, 5.6))

    elif name == "arrow_right":
        p.drawLine(QPointF(5.0, 12.0), QPointF(19.0, 12.0))
        p.drawLine(QPointF(13.5, 6.5), QPointF(19.0, 12.0))
        p.drawLine(QPointF(13.5, 17.5), QPointF(19.0, 12.0))

    elif name == "chevron_down":
        p.drawLine(QPointF(6.0, 9.0), QPointF(12.0, 15.0))
        p.drawLine(QPointF(12.0, 15.0), QPointF(18.0, 9.0))

    elif name == "chevron_up":
        p.drawLine(QPointF(6.0, 15.0), QPointF(12.0, 9.0))
        p.drawLine(QPointF(12.0, 9.0), QPointF(18.0, 15.0))

    elif name == "layout":
        p.drawRoundedRect(QRectF(3.0, 4.0, 18.0, 16.0), 2.5, 2.5)
        p.drawLine(QPointF(9.0, 4.0), QPointF(9.0, 20.0))

    elif name == "dot":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(QPointF(12.0, 12.0), 4.2, 4.2)

    elif name == "wave":
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        bars = ((4.0, 9.0, 2.4, 6.0), (8.2, 6.0, 2.4, 12.0), (12.4, 3.5, 2.4, 17.0), (16.6, 7.0, 2.4, 10.0), (20.8, 9.5, 2.4, 5.0))
        for bx, by, bw, bh in bars:
            p.drawRoundedRect(QRectF(bx - 1.2, by, bw, bh), 1.2, 1.2)

    p.end()
    return pix


def make_icon(name: str, color: str, size: int = 16) -> QIcon:
    """Create a crisp HiDPI vector QIcon using pure QtGui (works in PySide6-Essentials)."""
    icon = QIcon()
    icon.addPixmap(_render_icon_pixmap(name, color, size, scale=1))
    icon.addPixmap(_render_icon_pixmap(name, color, size, scale=2))
    return icon
