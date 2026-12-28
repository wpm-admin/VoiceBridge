from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


@dataclass(frozen=True)
class ThemePalette:
    name: str
    canvas: str
    topbar: str
    card: str
    surface_2: str
    accent_card: str
    accent_card_border: str
    input_bg: str
    border: str
    border_strong: str
    text: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    accent_soft: str
    accent_soft_fg: str
    btn_bg: str
    btn_hover: str
    btn_pressed: str
    btn_border: str
    danger_bg: str
    danger_hover: str
    danger_border: str
    danger_fg: str
    rec_bg: str
    rec_hover: str
    table_bg: str
    table_alt: str
    table_hover: str
    table_header: str
    table_grid: str
    table_sel: str
    scroll_thumb: str
    scroll_hover: str
    menu_bg: str
    badge_bg: str
    # Semantic statuses (paired with symbols/text — never color alone)
    ok_fg: str
    ok_soft: str
    external_fg: str
    warn_fg: str
    err_fg: str
    idle_fg: str
    # Floating overlay pill
    pill_bg: tuple[int, int, int, int]
    pill_border: str
    pill_fg: str
    pill_muted: str
    pill_hover: str


DARK_PALETTE = ThemePalette(
    name="dark",
    canvas="#111316",
    topbar="#0C0D10",
    card="#171A1F",
    surface_2="#1D2128",
    accent_card="#1B1714",
    accent_card_border="#4F321B",
    input_bg="#12151A",
    border="#222730",
    border_strong="#323946",
    text="#EEF0F4",
    text_secondary="#9BA3B2",
    text_muted="#6C7484",
    accent="#F48024",
    accent_hover="#FF9440",
    accent_pressed="#D96B12",
    accent_text="#160C04",
    accent_soft="#281D14",
    accent_soft_fg="#FFAA63",
    btn_bg="#1C2027",
    btn_hover="#242933",
    btn_pressed="#16191F",
    btn_border="#2B313D",
    danger_bg="#261518",
    danger_hover="#361B20",
    danger_border="#6E2A33",
    danger_fg="#FDA4AF",
    rec_bg="#DC2626",
    rec_hover="#EF4444",
    table_bg="#15181D",
    table_alt="#191D24",
    table_hover="#20252F",
    table_header="#12151A",
    table_grid="#1F242D",
    table_sel="#291F16",
    scroll_thumb="#2E3542",
    scroll_hover="#414B5C",
    menu_bg="#171B22",
    badge_bg="#1D2129",
    ok_fg="#34D399",
    ok_soft="#122720",
    external_fg="#38BDF8",
    warn_fg="#FBBF24",
    err_fg="#FB7185",
    idle_fg="#7D8696",
    pill_bg=(18, 20, 25, 240),
    pill_border="#323A46",
    pill_fg="#EEF0F4",
    pill_muted="#9BA3B2",
    pill_hover="rgba(255,255,255,0.08)",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    canvas="#FAF9F7",
    topbar="#F2F0EC",
    card="#FFFFFF",
    surface_2="#F4F2EE",
    accent_card="#FFF8F1",
    accent_card_border="#E5B991",
    input_bg="#F6F4F0",
    border="#E5E0D8",
    border_strong="#CCC4B8",
    text="#16171A",
    text_secondary="#525763",
    text_muted="#7E8594",
    accent="#D85A00",
    accent_hover="#EA670B",
    accent_pressed="#B84B00",
    accent_text="#FFFFFF",
    accent_soft="#FCEAD8",
    accent_soft_fg="#A64200",
    btn_bg="#F3F1ED",
    btn_hover="#EAE6DF",
    btn_pressed="#E0DBD3",
    btn_border="#D8D2C8",
    danger_bg="#FEF2F2",
    danger_hover="#FEE2E2",
    danger_border="#E5A5A5",
    danger_fg="#B91C1C",
    rec_bg="#DC2626",
    rec_hover="#B91C1C",
    table_bg="#FFFFFF",
    table_alt="#F8F6F2",
    table_hover="#F1EEE8",
    table_header="#F5F3EE",
    table_grid="#ECE8E1",
    table_sel="#FDECD8",
    scroll_thumb="#D1CAC0",
    scroll_hover="#B5ACA0",
    menu_bg="#FFFFFF",
    badge_bg="#EFECE6",
    ok_fg="#15803D",
    ok_soft="#E7F6EC",
    external_fg="#0369A1",
    warn_fg="#B45309",
    err_fg="#DC2626",
    idle_fg="#646B78",
    pill_bg=(255, 255, 255, 244),
    pill_border="#CFC8BC",
    pill_fg="#16171A",
    pill_muted="#525763",
    pill_hover="rgba(24,24,27,0.06)",
)

PALETTES: dict[str, ThemePalette] = {
    "dark": DARK_PALETTE,
    "light": LIGHT_PALETTE,
}


def get_palette(theme: str = "dark") -> ThemePalette:
    return PALETTES.get((theme or "dark").strip().lower(), DARK_PALETTE)


def _hex_to_colorref(hex_color: str) -> int:
    s = hex_color.lstrip("#")
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return r | (g << 8) | (b << 16)


def apply_windows_titlebar_theme(widget, theme: str = "dark") -> None:
    """Match native Windows 10/11 titlebar to the active app theme via Win32 DWM."""
    if sys.platform != "win32" or widget is None:
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        pal = get_palette(theme)
        dwmapi = ctypes.windll.dwmapi
        is_dark = ctypes.c_int(1 if pal.name == "dark" else 0)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win10 20H1+/Win11, 19 fallback for older Win10)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(is_dark),
                ctypes.sizeof(is_dark),
            )
        # Windows 11 exact caption & text tint (silently ignored on Windows 10)
        cap_color = ctypes.c_uint(_hex_to_colorref(pal.topbar))
        txt_color = ctypes.c_uint(_hex_to_colorref(pal.text))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),  # DWMWA_CAPTION_COLOR
            ctypes.byref(cap_color),
            ctypes.sizeof(cap_color),
        )
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(36),  # DWMWA_TEXT_COLOR
            ctypes.byref(txt_color),
            ctypes.sizeof(txt_color),
        )
    except Exception:
        pass


def build_qss(theme: str = "dark") -> str:
    p = get_palette(theme)
    check_file = "check_dark.png" if p.name == "dark" else "check_light.png"
    check_url = (_ASSETS_DIR / check_file).as_posix()
    return f"""
* {{
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 13px;
    color: {p.text};
}}

QMainWindow, QDialog {{
    background-color: {p.canvas};
}}

QWidget#PageBody, QStackedWidget > QWidget, QScrollArea > QWidget > QWidget {{
    background-color: {p.canvas};
}}

QScrollArea {{
    background-color: {p.canvas};
    border: none;
}}

/* ===== Single-row Top Navigation Bar & Adaptive Sidebars ===== */
#TopBar {{
    background-color: {p.topbar};
    border-bottom: 1px solid {p.border};
}}

QFrame#SideBar {{
    background-color: {p.topbar};
    border: none;
    border-right: 1px solid {p.border};
}}

QFrame#SideBar[side="right"] {{
    border-right: none;
    border-left: 1px solid {p.border};
}}

QFrame#SideDivider {{
    background-color: {p.border};
    max-height: 1px;
    min-height: 1px;
}}

QPushButton#SideNavBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    text-align: left;
    padding: 8px 11px;
    color: {p.text_secondary};
    font-size: 13px;
    font-weight: 600;
}}

QPushButton#SideNavBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#SideNavBtn:checked {{
    background-color: {p.surface_2};
    border-color: {p.border};
    color: {p.text};
}}

#BrandLabel {{
    font-size: 14px;
    font-weight: 700;
    color: {p.text};
    padding: 0px;
}}

QPushButton#NavBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    text-align: center;
    padding: 6px 14px;
    color: {p.text_secondary};
    font-size: 12.5px;
    font-weight: 600;
}}

QPushButton#NavBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#NavBtn:checked {{
    background-color: {p.surface_2};
    border-color: {p.border};
    color: {p.text};
}}

QPushButton#ThemeBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px;
    color: {p.text_secondary};
}}

QPushButton#ThemeBtn:hover {{
    background-color: {p.btn_bg};
    border-color: {p.border};
    color: {p.text};
}}

/* ===== Typography Roles ===== */
#SectionTitle {{
    font-size: 17px;
    font-weight: 600;
    color: {p.text};
}}

#CardTitle {{
    font-size: 13.5px;
    font-weight: 600;
    color: {p.text};
}}

#SubLabel {{
    font-size: 11.5px;
    font-weight: 600;
    color: {p.text_muted};
}}

#MutedText {{
    color: {p.text_muted};
    font-size: 12px;
}}

#SecondaryText {{
    color: {p.text_secondary};
    font-size: 12px;
}}

/* ===== Surfaces (soft layer separation, minimal borders) ===== */
QFrame#Card {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 12px;
}}

QFrame#CommandBar {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 11px;
}}

QFrame#DocCard {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 12px;
}}

QFrame#DocCard[recording="true"] {{
    border: 1px solid {p.accent};
}}

QFrame#DocSplitLeft {{
    background: transparent;
    border: none;
}}

QFrame#DocSplitRight {{
    background-color: {p.surface_2};
    border: none;
    border-left: 1px solid {p.border};
    border-top-right-radius: 11px;
    border-bottom-right-radius: 11px;
}}

QFrame#RawDrawer {{
    background: transparent;
    border: none;
    border-top: 1px solid {p.border};
}}

QPlainTextEdit#DocView {{
    background: transparent;
    border: none;
    padding: 0px;
    font-size: 14px;
    color: {p.text};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text};
}}

QPlainTextEdit#DocViewMuted {{
    background: transparent;
    border: none;
    padding: 0px;
    font-size: 13px;
    color: {p.text_secondary};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text};
}}

QFrame#AccentCard {{
    background-color: {p.accent_card};
    border: 1px solid {p.accent_card_border};
    border-radius: 12px;
}}

/* ===== Wide-screen Recent Rail ===== */
QFrame#RecentRail {{
    background-color: {p.topbar};
    border: none;
    border-left: 1px solid {p.border};
}}

QFrame#RecentRail[side="left"] {{
    border-left: none;
    border-right: 1px solid {p.border};
}}

QListWidget#RecentList {{
    background: transparent;
    border: none;
    outline: none;
}}

QListWidget#RecentList::item {{
    padding: 9px 10px;
    border-radius: 8px;
    margin: 2px 0px;
    color: {p.text_secondary};
}}

QListWidget#RecentList::item:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QListWidget#RecentList::item:selected {{
    background-color: {p.card};
    color: {p.text};
}}

/* ===== Quiet Bottom Status Bar ===== */
QFrame#StatusBar {{
    background-color: {p.topbar};
    border: none;
    border-top: 1px solid {p.border};
}}

QFrame#SrvDrawer {{
    background-color: {p.card};
    border: none;
    border-top: 1px solid {p.border};
}}

QFrame#StatusSep {{
    background-color: {p.border};
    max-width: 1px;
    min-width: 1px;
}}

QPushButton#StatusBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 8px;
    color: {p.text_secondary};
    font-size: 11.5px;
    font-weight: 500;
}}

QPushButton#StatusBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#StatusBtn:checked {{
    background-color: {p.accent_soft};
    color: {p.accent_soft_fg};
    font-weight: 600;
}}

/* ===== Buttons & Controls ===== */
QPushButton {{
    background-color: {p.btn_bg};
    border: 1px solid {p.btn_border};
    border-radius: 7px;
    padding: 6px 12px;
    color: {p.text};
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {p.btn_hover};
    border-color: {p.border_strong};
}}

QPushButton:pressed {{
    background-color: {p.btn_pressed};
}}

QPushButton:disabled {{
    color: {p.text_muted};
    border-color: {p.border};
}}

QPushButton#GhostBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 7px;
    padding: 5px 9px;
    color: {p.text_secondary};
    font-size: 12px;
    font-weight: 500;
}}

QPushButton#GhostBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#GhostBtn:checked {{
    background-color: {p.surface_2};
    border-color: {p.border};
    color: {p.text};
}}

QPushButton#LinkBtn {{
    background: transparent;
    border: none;
    padding: 3px 8px;
    color: {p.text_secondary};
    font-size: 12px;
    font-weight: 500;
    border-radius: 6px;
}}

QPushButton#LinkBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#TogglePill {{
    background: transparent;
    border: 1px solid {p.border};
    border-radius: 7px;
    padding: 5px 14px;
    color: {p.text_secondary};
    font-size: 12.5px;
    font-weight: 600;
}}

QPushButton#TogglePill:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
    border-color: {p.border_strong};
}}

QPushButton#TogglePill:checked {{
    background-color: {p.accent_soft};
    border-color: {p.accent_card_border};
    color: {p.accent_soft_fg};
}}

QPushButton#PrimaryBtn {{
    background-color: {p.accent};
    border: 1px solid {p.accent};
    border-radius: 8px;
    padding: 6px 14px;
    color: {p.accent_text};
    font-weight: 600;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {p.accent_hover};
    border-color: {p.accent_hover};
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: {p.accent_pressed};
    border-color: {p.accent_pressed};
}}

QPushButton#PrimaryBtn[recording="true"] {{
    background-color: {p.rec_bg};
    border-color: {p.rec_bg};
    color: #FFFFFF;
}}

QPushButton#PrimaryBtn[recording="true"]:hover {{
    background-color: {p.rec_hover};
    border-color: {p.rec_hover};
}}

QPushButton#DangerBtn {{
    background-color: {p.danger_bg};
    border: 1px solid {p.danger_border};
    color: {p.danger_fg};
    font-weight: 500;
}}

QPushButton#DangerBtn:hover {{
    background-color: {p.danger_hover};
}}

QPushButton#ComputeBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    padding: 2px 8px;
    color: {p.text_secondary};
    font-size: 11.5px;
    font-weight: 500;
}}

QPushButton#ComputeBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#ComputeBtn:checked {{
    background-color: {p.accent_soft};
    border-color: {p.accent_card_border};
    color: {p.accent_soft_fg};
    font-weight: 600;
}}

/* ===== Inputs & Dropdowns ===== */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {p.input_bg};
    border: 1px solid {p.border};
    border-radius: 7px;
    padding: 6px 10px;
    color: {p.text};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text};
}}

QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {p.border_strong};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {p.accent};
}}

QComboBox:disabled {{
    color: {p.text_muted};
    border-color: {p.border};
    background-color: {p.canvas};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {p.menu_bg};
    border: 1px solid {p.border_strong};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text};
    color: {p.text};
    padding: 4px;
    outline: none;
}}

/* ===== Tables & Lists (explicit dark/light zebra, never white flash) ===== */
QTableWidget, QListWidget {{
    background-color: {p.table_bg};
    alternate-background-color: {p.table_alt};
    border: 1px solid {p.border};
    border-radius: 10px;
    gridline-color: {p.table_grid};
    outline: none;
}}

QTableCornerButton::section {{
    background-color: {p.table_header};
    border: none;
    border-bottom: 1px solid {p.border};
}}

QTableWidget::item, QListWidget::item {{
    padding: 6px 10px;
    border: none;
}}

QTableWidget::item:hover, QListWidget::item:hover {{
    background-color: {p.table_hover};
}}

QTableWidget::item:selected, QListWidget::item:selected {{
    background-color: {p.table_sel};
    color: {p.text};
}}

QHeaderView::section {{
    background-color: {p.table_header};
    color: {p.text_muted};
    border: none;
    border-bottom: 1px solid {p.border};
    padding: 8px 10px;
    font-size: 11.5px;
    font-weight: 600;
}}

/* ===== Checkboxes ===== */
QCheckBox {{
    spacing: 8px;
    color: {p.text};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {p.border_strong};
    background-color: {p.input_bg};
}}

QCheckBox::indicator:hover {{
    border-color: {p.accent};
}}

QCheckBox::indicator:checked {{
    background-color: {p.accent};
    border-color: {p.accent};
    image: url("{check_url}");
}}

/* ===== Progress & Scrollbars ===== */
QProgressBar {{
    background-color: {p.input_bg};
    border: 1px solid {p.border};
    border-radius: 6px;
    text-align: center;
    height: 10px;
    color: {p.text_secondary};
    font-size: 11px;
}}

QProgressBar::chunk {{
    background-color: {p.accent};
    border-radius: 5px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 9px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {p.scroll_thumb};
    border-radius: 4px;
    min-height: 28px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p.scroll_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar:horizontal {{
    background: transparent;
    height: 9px;
    margin: 2px;
}}

QScrollBar::handle:horizontal {{
    background: {p.scroll_thumb};
    border-radius: 4px;
    min-width: 28px;
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

/* ===== Menus & Tooltips ===== */
QMenu {{
    background-color: {p.menu_bg};
    border: 1px solid {p.border_strong};
    border-radius: 9px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
    color: {p.text};
}}

QMenu::item:selected {{
    background-color: {p.accent_soft};
    color: {p.accent_soft_fg};
}}

QMenu::separator {{
    height: 1px;
    background: {p.border};
    margin: 4px 8px;
}}

QToolTip {{
    background-color: {p.menu_bg};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 12px;
}}
"""


DARK_QSS = build_qss("dark")
LIGHT_QSS = build_qss("light")
