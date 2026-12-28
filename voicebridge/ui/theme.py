from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"

COLOR_SCHEMES: tuple[tuple[str, str], ...] = (
    ("aurora", "Aurora Ink (индиго + жемчуг)"),
    ("soundstage", "Soundstage Pro (титан + вермилион)"),
    ("nordic", "Nordic Fjord (бархатный сланец + лёд)"),
)


@dataclass(frozen=True)
class ThemePalette:
    name: str
    scheme: str
    canvas: str
    canvas_glow: str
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
    accent_end: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    accent_icon: str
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


_SCHEME_PALETTES: dict[tuple[str, str], ThemePalette] = {
    # ---------- 01. Aurora Ink (Default: deep ink indigo + pearl daylight) ----------
    ("aurora", "dark"): ThemePalette(
        name="dark",
        scheme="aurora",
        canvas="#0E1019",
        canvas_glow="#171B30",
        topbar="#090B12",
        card="#141724",
        surface_2="#1B1F30",
        accent_card="#171B2E",
        accent_card_border="#363F6B",
        input_bg="#101320",
        border="#23283D",
        border_strong="#323956",
        text="#EFF2FA",
        text_secondary="#98A1BD",
        text_muted="#66708E",
        accent="#6366F1",
        accent_end="#4F46E5",
        accent_hover="#7578F5",
        accent_pressed="#4338CA",
        accent_text="#FFFFFF",
        accent_icon="#818CF8",
        accent_soft="#1B203B",
        accent_soft_fg="#A5B4FC",
        btn_bg="#191D2E",
        btn_hover="#22273D",
        btn_pressed="#141726",
        btn_border="#2A304A",
        danger_bg="#26151C",
        danger_hover="#361C26",
        danger_border="#6E2B3E",
        danger_fg="#FDA4AF",
        rec_bg="#E11D48",
        rec_hover="#F43F5E",
        table_bg="#121521",
        table_alt="#161A29",
        table_hover="#1D2235",
        table_header="#0E111B",
        table_grid="#1D2235",
        table_sel="#1E2440",
        scroll_thumb="#2B324D",
        scroll_hover="#3D476B",
        menu_bg="#151826",
        badge_bg="#1A1E30",
        ok_fg="#38BDF8",
        ok_soft="#112433",
        external_fg="#38BDF8",
        warn_fg="#FBBF24",
        err_fg="#FB7185",
        idle_fg="#76809E",
        pill_bg=(14, 17, 28, 242),
        pill_border="#323956",
        pill_fg="#EFF2FA",
        pill_muted="#98A1BD",
        pill_hover="rgba(255,255,255,0.08)",
    ),
    ("aurora", "light"): ThemePalette(
        name="light",
        scheme="aurora",
        canvas="#F7F8FC",
        canvas_glow="#EAEEFA",
        topbar="#EFF1F8",
        card="#FFFFFF",
        surface_2="#F0F2FA",
        accent_card="#F3F4FE",
        accent_card_border="#C7CDF5",
        input_bg="#F5F6FB",
        border="#E1E5F2",
        border_strong="#C7CEE6",
        text="#121524",
        text_secondary="#505872",
        text_muted="#7E86A0",
        accent="#4F46E5",
        accent_end="#4338CA",
        accent_hover="#5B52ED",
        accent_pressed="#3730A3",
        accent_text="#FFFFFF",
        accent_icon="#4F46E5",
        accent_soft="#EAEBFD",
        accent_soft_fg="#3730A3",
        btn_bg="#F1F3FA",
        btn_hover="#E6E9F5",
        btn_pressed="#DCE0F0",
        btn_border="#D5DCF0",
        danger_bg="#FEF2F2",
        danger_hover="#FEE2E2",
        danger_border="#E5A5A5",
        danger_fg="#B91C1C",
        rec_bg="#E11D48",
        rec_hover="#BE123C",
        table_bg="#FFFFFF",
        table_alt="#F6F7FC",
        table_hover="#EEF0FA",
        table_header="#F2F4FA",
        table_grid="#E8EBF5",
        table_sel="#E6E9FB",
        scroll_thumb="#CBD2E6",
        scroll_hover="#AEB7D4",
        menu_bg="#FFFFFF",
        badge_bg="#EEF0F8",
        ok_fg="#0284C7",
        ok_soft="#E6F4FC",
        external_fg="#0369A1",
        warn_fg="#B45309",
        err_fg="#DC2626",
        idle_fg="#646D87",
        pill_bg=(255, 255, 255, 246),
        pill_border="#CBD2E6",
        pill_fg="#121524",
        pill_muted="#505872",
        pill_hover="rgba(18,21,36,0.06)",
    ),
    # ---------- 02. Soundstage Pro (Matte titanium/aluminum + vermilion REC) ----------
    ("soundstage", "dark"): ThemePalette(
        name="dark",
        scheme="soundstage",
        canvas="#151619",
        canvas_glow="#1C1E23",
        topbar="#0F1013",
        card="#1C1E23",
        surface_2="#24272F",
        accent_card="#221D1D",
        accent_card_border="#59332A",
        input_bg="#14161A",
        border="#282B33",
        border_strong="#393E4A",
        text="#F3F4F6",
        text_secondary="#9CA3AF",
        text_muted="#6E7480",
        accent="#FF642E",
        accent_end="#E64815",
        accent_hover="#FF7847",
        accent_pressed="#CC3D0E",
        accent_text="#FFFFFF",
        accent_icon="#FF642E",
        accent_soft="#282B33",
        accent_soft_fg="#F3F4F6",
        btn_bg="#21242B",
        btn_hover="#2A2E37",
        btn_pressed="#191B20",
        btn_border="#30343F",
        danger_bg="#291618",
        danger_hover="#3A1D20",
        danger_border="#702C33",
        danger_fg="#FDA4AF",
        rec_bg="#DC2626",
        rec_hover="#EF4444",
        table_bg="#181A1F",
        table_alt="#1D2026",
        table_hover="#242830",
        table_header="#131519",
        table_grid="#23262E",
        table_sel="#262933",
        scroll_thumb="#323642",
        scroll_hover="#464B5B",
        menu_bg="#1A1C21",
        badge_bg="#21242B",
        ok_fg="#34D399",
        ok_soft="#142921",
        external_fg="#38BDF8",
        warn_fg="#FBBF24",
        err_fg="#FB7185",
        idle_fg="#818794",
        pill_bg=(20, 22, 26, 242),
        pill_border="#363B47",
        pill_fg="#F3F4F6",
        pill_muted="#9CA3AF",
        pill_hover="rgba(255,255,255,0.08)",
    ),
    ("soundstage", "light"): ThemePalette(
        name="light",
        scheme="soundstage",
        canvas="#F3F2EE",
        canvas_glow="#FAF9F6",
        topbar="#EAE8E2",
        card="#FFFFFF",
        surface_2="#F1F0EB",
        accent_card="#FFF7F4",
        accent_card_border="#F0C0B0",
        input_bg="#F6F5F2",
        border="#DFDDD6",
        border_strong="#C9C6BC",
        text="#161719",
        text_secondary="#555860",
        text_muted="#82858E",
        accent="#FF5A1F",
        accent_end="#E0430E",
        accent_hover="#FF6D38",
        accent_pressed="#C4380A",
        accent_text="#FFFFFF",
        accent_icon="#E64815",
        accent_soft="#EFECE6",
        accent_soft_fg="#161719",
        btn_bg="#F1F0EB",
        btn_hover="#E7E5DE",
        btn_pressed="#DDDAD2",
        btn_border="#D5D2C9",
        danger_bg="#FEF2F2",
        danger_hover="#FEE2E2",
        danger_border="#E5A5A5",
        danger_fg="#B91C1C",
        rec_bg="#DC2626",
        rec_hover="#B91C1C",
        table_bg="#FFFFFF",
        table_alt="#F8F7F4",
        table_hover="#F1EFEA",
        table_header="#F2F1EC",
        table_grid="#E8E6DF",
        table_sel="#EFECE6",
        scroll_thumb="#CCC9BF",
        scroll_hover="#B2AEA2",
        menu_bg="#FFFFFF",
        badge_bg="#EFECE6",
        ok_fg="#15803D",
        ok_soft="#E7F6EC",
        external_fg="#0369A1",
        warn_fg="#B45309",
        err_fg="#DC2626",
        idle_fg="#666A73",
        pill_bg=(255, 255, 255, 246),
        pill_border="#CBC8BE",
        pill_fg="#161719",
        pill_muted="#555860",
        pill_hover="rgba(22,23,25,0.06)",
    ),
    # ---------- 03. Nordic Fjord (Velvety mid-dark polar slate + ice cyan) ----------
    ("nordic", "dark"): ThemePalette(
        name="dark",
        scheme="nordic",
        canvas="#1E242E",
        canvas_glow="#222D3C",
        topbar="#171C24",
        card="#262E3B",
        surface_2="#2E3847",
        accent_card="#22303D",
        accent_card_border="#35566E",
        input_bg="#1E2530",
        border="#323C4D",
        border_strong="#435066",
        text="#EEF3F7",
        text_secondary="#A9B8C9",
        text_muted="#77889C",
        accent="#38BDF8",
        accent_end="#0EA5E9",
        accent_hover="#56C9FA",
        accent_pressed="#0284C7",
        accent_text="#071B26",
        accent_icon="#38BDF8",
        accent_soft="#243546",
        accent_soft_fg="#7DD3FC",
        btn_bg="#2B3442",
        btn_hover="#343F50",
        btn_pressed="#222935",
        btn_border="#3B475C",
        danger_bg="#301E24",
        danger_hover="#40262E",
        danger_border="#783948",
        danger_fg="#FDA4AF",
        rec_bg="#E11D48",
        rec_hover="#F43F5E",
        table_bg="#222935",
        table_alt="#27303E",
        table_hover="#2E394A",
        table_header="#1B212B",
        table_grid="#2D3747",
        table_sel="#2B3E52",
        scroll_thumb="#3C485C",
        scroll_hover="#51617A",
        menu_bg="#232B38",
        badge_bg="#2B3544",
        ok_fg="#2DD4BF",
        ok_soft="#1B3438",
        external_fg="#38BDF8",
        warn_fg="#FBBF24",
        err_fg="#FB7185",
        idle_fg="#8A9BB0",
        pill_bg=(26, 32, 42, 242),
        pill_border="#435066",
        pill_fg="#EEF3F7",
        pill_muted="#A9B8C9",
        pill_hover="rgba(255,255,255,0.08)",
    ),
    ("nordic", "light"): ThemePalette(
        name="light",
        scheme="nordic",
        canvas="#F3F7FA",
        canvas_glow="#E5F1F8",
        topbar="#E8F0F5",
        card="#FFFFFF",
        surface_2="#EAF1F6",
        accent_card="#EDF6FB",
        accent_card_border="#B7D7EA",
        input_bg="#F2F6FA",
        border="#D6E2EB",
        border_strong="#BACCD9",
        text="#132230",
        text_secondary="#4B6275",
        text_muted="#7890A4",
        accent="#0284C7",
        accent_end="#0369A1",
        accent_hover="#0A95DB",
        accent_pressed="#075985",
        accent_text="#FFFFFF",
        accent_icon="#0284C7",
        accent_soft="#E0F1FA",
        accent_soft_fg="#0369A1",
        btn_bg="#EAF1F6",
        btn_hover="#DFEAEE",
        btn_pressed="#D3E1EA",
        btn_border="#C7D8E5",
        danger_bg="#FEF2F2",
        danger_hover="#FEE2E2",
        danger_border="#E5A5A5",
        danger_fg="#B91C1C",
        rec_bg="#E11D48",
        rec_hover="#BE123C",
        table_bg="#FFFFFF",
        table_alt="#F6FAFC",
        table_hover="#EDF4F8",
        table_header="#EEF4F8",
        table_grid="#E2ECF2",
        table_sel="#DFF0FA",
        scroll_thumb="#BED0DD",
        scroll_hover="#9DB7C9",
        menu_bg="#FFFFFF",
        badge_bg="#EAF1F6",
        ok_fg="#0D9488",
        ok_soft="#E2F5F2",
        external_fg="#0284C7",
        warn_fg="#B45309",
        err_fg="#DC2626",
        idle_fg="#60778A",
        pill_bg=(255, 255, 255, 246),
        pill_border="#BACCD9",
        pill_fg="#132230",
        pill_muted="#4B6275",
        pill_hover="rgba(19,34,48,0.06)",
    ),
}

DARK_PALETTE = _SCHEME_PALETTES[("aurora", "dark")]
LIGHT_PALETTE = _SCHEME_PALETTES[("aurora", "light")]

PALETTES: dict[str, ThemePalette] = {
    "dark": DARK_PALETTE,
    "light": LIGHT_PALETTE,
}


def normalize_color_scheme(scheme: str | None) -> str:
    val = (scheme or "aurora").strip().lower()
    valid = {k for k, _lbl in COLOR_SCHEMES}
    return val if val in valid else "aurora"


def get_palette(theme: str = "dark", scheme: str = "aurora") -> ThemePalette:
    mode = "light" if (theme or "dark").strip().lower() == "light" else "dark"
    sc = normalize_color_scheme(scheme)
    return _SCHEME_PALETTES.get((sc, mode), DARK_PALETTE)


def _hex_to_colorref(hex_color: str) -> int:
    s = hex_color.lstrip("#")
    r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    return r | (g << 8) | (b << 16)


def apply_windows_titlebar_theme(widget, theme: str = "dark", scheme: str = "aurora") -> None:
    """Match native Windows 10/11 titlebar to the active app theme via Win32 DWM."""
    if sys.platform != "win32" or widget is None:
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        pal = get_palette(theme, scheme)
        dwmapi = ctypes.windll.dwmapi
        is_dark = ctypes.c_int(1 if pal.name == "dark" else 0)
        for attr in (20, 19):
            dwmapi.DwmSetWindowAttribute(
                ctypes.c_void_p(hwnd),
                ctypes.c_uint(attr),
                ctypes.byref(is_dark),
                ctypes.sizeof(is_dark),
            )
        cap_color = ctypes.c_uint(_hex_to_colorref(pal.topbar))
        txt_color = ctypes.c_uint(_hex_to_colorref(pal.text))
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(35),  # DWMWA_CAPTION_COLOR (Win11+)
            ctypes.byref(cap_color),
            ctypes.sizeof(cap_color),
        )
        dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd),
            ctypes.c_uint(36),  # DWMWA_TEXT_COLOR (Win11+)
            ctypes.byref(txt_color),
            ctypes.sizeof(txt_color),
        )
    except Exception:
        pass


def build_qss(theme: str = "dark", scheme: str = "aurora") -> str:
    p = get_palette(theme, scheme)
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

/* Atmospheric top ambient wash on the primary dictation workspace */
QWidget#StatusWorkspace {{
    background: qlineargradient(
        x1: 0, y1: 0, x2: 0, y2: 1,
        stop: 0.0 {p.canvas_glow},
        stop: 0.38 {p.canvas},
        stop: 1.0 {p.canvas}
    );
}}

QWidget#StatusInner {{
    background: transparent;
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

QPushButton#SideNavBtn {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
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
    background: transparent;
}}

#SecondaryText {{
    color: {p.text_secondary};
    font-size: 12px;
    background: transparent;
}}

/* ===== Surfaces (soft layer separation, clean modern borders) ===== */
QFrame#Card {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 12px;
}}

QFrame#CommandBar {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 12px;
}}

QFrame#DocCard {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 12px;
}}

QFrame#DocCard[recording="true"] {{
    border: 1.5px solid {p.rec_bg};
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
}}

QFrame#RawDrawer {{
    background: transparent;
    border: none;
    border-top: 1px solid {p.border};
}}

QFrame#DocFooter {{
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
    background-color: {p.surface_2};
    color: {p.text};
    font-weight: 600;
}}

/* ===== Buttons & Controls ===== */
QPushButton {{
    background-color: {p.btn_bg};
    border: 1px solid {p.btn_border};
    border-radius: 8px;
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

/* Clean neutral toggle chips (accent shown via crisp indicator dot — zero muddy fills) */
QPushButton#TogglePill {{
    background: transparent;
    border: 1px solid {p.border};
    border-radius: 8px;
    padding: 5px 12px;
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
    background-color: {p.surface_2};
    border-color: {p.border_strong};
    color: {p.text};
}}

QPushButton#PrimaryBtn {{
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 {p.accent},
        stop: 1 {p.accent_end}
    );
    border: none;
    border-radius: 8px;
    padding: 6px 15px;
    color: {p.accent_text};
    font-weight: 600;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {p.accent_hover};
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: {p.accent_pressed};
}}

QPushButton#PrimaryBtn[recording="true"] {{
    background: {p.rec_bg};
    color: #FFFFFF;
}}

QPushButton#PrimaryBtn[recording="true"]:hover {{
    background: {p.rec_hover};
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
    background-color: {p.surface_2};
    border-color: {p.border_strong};
    color: {p.accent_icon};
    font-weight: 600;
}}

/* ===== Inputs & Dropdowns ===== */
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {p.input_bg};
    border: 1px solid {p.border};
    border-radius: 8px;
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


DARK_QSS = build_qss("dark", "aurora")
LIGHT_QSS = build_qss("light", "aurora")
