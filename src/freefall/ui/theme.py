"""One visual system for every Freefall surface: colours, type, line icons and motion."""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap


@dataclass(frozen=True, slots=True)
class Palette:
    dark: bool
    surface: str
    raised: str
    hover: str
    line: str  # hairline, as #AARRGGBB
    text: str
    secondary: str
    muted: str
    accent: str
    accent_ink: str  # text or icons on the accent
    strong: str  # primary button fill
    strong_ink: str
    warn: str
    danger: str


DARK = Palette(
    dark=True, surface="#17181a", raised="#232427", hover="#2c2d31", line="#1affffff",
    text="#eceded", secondary="#a4a6aa", muted="#8b8d92",
    accent="#38bdf8", accent_ink="#06202d", strong="#eceded", strong_ink="#17181a",
    warn="#e3a94b", danger="#ef6a6e",
)
LIGHT = Palette(
    dark=False, surface="#ffffff", raised="#f2f3f4", hover="#e8e9eb", line="#1a000000",
    text="#18191b", secondary="#515459", muted="#6d7075",
    accent="#0284c7", accent_ink="#ffffff", strong="#18191b", strong_ink="#ffffff",
    warn="#96610a", danger="#c93237",
)


def palette() -> Palette:
    """Follow the Windows light or dark app setting."""
    app = QGuiApplication.instance()
    if app is not None and app.styleHints().colorScheme() == Qt.ColorScheme.Light:
        return LIGHT
    return DARK


def font(px: int = 14, medium: bool = False) -> QFont:
    f = QFont()
    f.setFamilies(["Segoe UI Variable Text", "Segoe UI Variable", "Segoe UI"])
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.Medium if medium else QFont.Weight.Normal)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def use_native_title_bar(hwnd: int, dark: bool) -> None:
    """Match the title bar to the theme and round the corners (Windows 11)."""
    for attr, value in ((20, int(dark)), (33, 2)):
        v = ctypes.c_int(value)
        try:
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(hwnd)), attr, ctypes.byref(v), 4)
        except OSError:
            pass


# ---------------------------------------------------------------- icons, drawn on a 16 unit grid


def _mark(p: QPainter) -> None:
    """Freefall's two falling chevrons, as solid shapes."""
    for y in (3.2, 7.8):
        path = QPainterPath(QPointF(2.4, y))
        for x, dy in ((8, 3.6), (13.6, 0), (13.6, 2.5), (8, 6.1), (2.4, 2.5)):
            path.lineTo(x, y + dy)
        path.closeSubpath()
        p.fillPath(path, p.pen().color())


def _mic(p: QPainter) -> None:
    p.drawRoundedRect(QRectF(5.75, 1.75, 4.5, 7.5), 2.25, 2.25)
    path = QPainterPath(QPointF(3.25, 7.5))
    path.cubicTo(3.25, 13.4, 12.75, 13.4, 12.75, 7.5)
    p.drawPath(path)
    p.drawLine(QPointF(8, 12), QPointF(8, 14.25))


def _lines(*segments):
    def draw(p: QPainter) -> None:
        for pts in segments:
            path = QPainterPath(QPointF(*pts[0]))
            for q in pts[1:]:
                path.lineTo(*q)
            p.drawPath(path)
    return draw


def _stop(p: QPainter) -> None:
    path = QPainterPath()
    path.addRoundedRect(QRectF(4.5, 4.5, 7, 7), 1.6, 1.6)
    p.fillPath(path, p.pen().color())


def _dot(p: QPainter) -> None:
    path = QPainterPath()
    path.addEllipse(QPointF(8, 8), 2.5, 2.5)
    p.fillPath(path, p.pen().color())


def _alert(p: QPainter) -> None:
    p.drawEllipse(QPointF(8, 8), 6, 6)
    p.drawLine(QPointF(8, 5), QPointF(8, 8.6))
    p.drawPoint(QPointF(8, 11))


_ICONS = {
    "mark": _mark,
    "mic": _mic,
    "stop": _stop,
    "dot": _dot,
    "alert": _alert,
    "send": _lines([(8, 13), (8, 3)], [(4, 7), (8, 3), (12, 7)]),
    "close": _lines([(4.5, 4.5), (11.5, 11.5)], [(11.5, 4.5), (4.5, 11.5)]),
    "check": _lines([(3.5, 8.5), (6.5, 11.5), (12.5, 5)]),
    "down": _lines([(4.5, 6.5), (8, 10), (11.5, 6.5)]),
    "up": _lines([(4.5, 9.5), (8, 6), (11.5, 9.5)]),
    "download": _lines([(8, 2.5), (8, 10)], [(4.5, 6.8), (8, 10.3), (11.5, 6.8)], [(3.5, 13.5), (12.5, 13.5)]),
    "none": lambda p: None,
    "play": _lines([(5.5, 3.5), (12, 8), (5.5, 12.5), (5.5, 3.5)]),
}


def paint_icon(p: QPainter, name: str, rect: QRectF, color: str | QColor) -> None:
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(rect.topLeft())
    p.scale(rect.width() / 16.0, rect.height() / 16.0)
    pen = QPen(QColor(color), 1.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    _ICONS[name](p)
    p.restore()


@lru_cache(maxsize=64)
def icon(name: str, color: str, size: int = 16) -> QIcon:
    """Drawn once per display scale, so Qt never has to resample a line."""
    result = QIcon()
    for dpr in (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0):
        px = round(size * dpr)
        pm = QPixmap(px, px)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        paint_icon(p, name, QRectF(0, 0, px, px), color)
        p.end()
        pm.setDevicePixelRatio(dpr)
        result.addPixmap(pm)
    return result


ICON_SIZE = QSize(16, 16)
