from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent.parent / "assets"


@dataclass(frozen=True)
class ThemePalette:
    name: str
    canvas: str
    topbar: str
    card: str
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
    canvas="#0C0E12",
    topbar="#111419",
    card="#161A21",
    accent_card="#1C1814",
    accent_card_border="#6B421E",
    input_bg="#0E1116",
    border="#262D38",
    border_strong="#3B4554",
    text="#F2F4F7",
    text_secondary="#B4BDC9",
    text_muted="#8C96A5",
    accent="#FF922B",
    accent_hover="#FFA94D",
    accent_pressed="#E67700",
    accent_text="#1A0E04",
    accent_soft="#2A1F14",
    accent_soft_fg="#FFB870",
    btn_bg="#1F252E",
    btn_hover="#28303B",
    btn_pressed="#191E26",
    btn_border="#343E4C",
    danger_bg="#2B1618",
    danger_hover="#3D1D21",
    danger_border="#7F2F37",
    danger_fg="#FDA4AF",
    table_bg="#12161C",
    table_alt="#171C24",
    table_hover="#1E242E",
    table_header="#191E26",
    table_grid="#1F252F",
    table_sel="#2D2218",
    scroll_thumb="#323B49",
    scroll_hover="#465265",
    menu_bg="#181C24",
    badge_bg="#1E242D",
    ok_fg="#34D399",
    external_fg="#38BDF8",
    warn_fg="#FBBF24",
    err_fg="#FB7185",
    idle_fg="#94A3B8",
    pill_bg=(20, 23, 29, 236),
    pill_border="#3C4654",
    pill_fg="#F2F4F7",
    pill_muted="#A3ADB9",
    pill_hover="rgba(255,255,255,0.09)",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    canvas="#F5F3EF",
    topbar="#FFFFFF",
    card="#FFFFFF",
    accent_card="#FFF7EE",
    accent_card_border="#EAB98A",
    input_bg="#FAF8F5",
    border="#DDD7CD",
    border_strong="#B8AFA0",
    text="#18181B",
    text_secondary="#4B5563",
    text_muted="#6B7280",
    accent="#C85100",
    accent_hover="#DF5D05",
    accent_pressed="#A54300",
    accent_text="#FFFFFF",
    accent_soft="#FFEDD8",
    accent_soft_fg="#9A3B00",
    btn_bg="#F2EFEA",
    btn_hover="#E8E3DB",
    btn_pressed="#DFD8CE",
    btn_border="#CFC8BC",
    danger_bg="#FEF2F2",
    danger_hover="#FEE2E2",
    danger_border="#E59A9A",
    danger_fg="#B91C1C",
    table_bg="#FFFFFF",
    table_alt="#F8F6F2",
    table_hover="#F2EFE9",
    table_header="#F7F5F1",
    table_grid="#EBE7E0",
    table_sel="#FFEBD4",
    scroll_thumb="#CFC8BC",
    scroll_hover="#AEA596",
    menu_bg="#FFFFFF",
    badge_bg="#EFECE6",
    ok_fg="#15803D",
    external_fg="#0369A1",
    warn_fg="#B45309",
    err_fg="#DC2626",
    idle_fg="#52525B",
    pill_bg=(255, 255, 255, 242),
    pill_border="#CBC3B6",
    pill_fg="#18181B",
    pill_muted="#52525B",
    pill_hover="rgba(24,24,27,0.07)",
)

PALETTES: dict[str, ThemePalette] = {
    "dark": DARK_PALETTE,
    "light": LIGHT_PALETTE,
}


def get_palette(theme: str = "dark") -> ThemePalette:
    return PALETTES.get((theme or "dark").strip().lower(), DARK_PALETTE)


def build_qss(theme: str = "dark") -> str:
    p = get_palette(theme)
    check_file = "check_dark.png" if p.name == "dark" else "check_light.png"
    check_url = (_ASSETS_DIR / check_file).as_posix()
    return f"""
* {{
    font-family: "Rubik", "Segoe UI", system-ui, sans-serif;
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

#BrandBar {{
    background-color: {p.topbar};
    border-bottom: 1px solid {p.border};
}}

#NavBar {{
    background-color: {p.topbar};
    border-bottom: 1px solid {p.border};
}}

#BrandLabel {{
    font-size: 16px;
    font-weight: 700;
    color: {p.text};
    padding: 0px;
    letter-spacing: 0.4px;
}}

#SectionTitle {{
    font-size: 20px;
    font-weight: 700;
    color: {p.text};
    padding-bottom: 2px;
}}

#CardTitle {{
    font-size: 14px;
    font-weight: 600;
    color: {p.text};
}}

#MutedText {{
    color: {p.text_muted};
    font-size: 12px;
}}

#SecondaryText {{
    color: {p.text_secondary};
    font-size: 12px;
}}

QPushButton#NavBtn {{
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 7px;
    text-align: center;
    padding: 7px 14px;
    color: {p.text_secondary};
    font-weight: 600;
}}

QPushButton#NavBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#NavBtn:checked {{
    background-color: {p.accent_soft};
    color: {p.accent_soft_fg};
    border-bottom: 2px solid {p.accent};
    font-weight: 600;
}}

QPushButton#LinkBtn {{
    background: transparent;
    border: none;
    padding: 4px 8px;
    color: {p.text_secondary};
    font-weight: 500;
    border-radius: 6px;
}}

QPushButton#LinkBtn:hover {{
    background-color: {p.btn_bg};
    color: {p.text};
}}

QPushButton#ThemeBtn {{
    background-color: {p.btn_bg};
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    padding: 4px 9px;
    color: {p.text};
    font-size: 13px;
    font-weight: 600;
}}

QPushButton#ThemeBtn:hover {{
    background-color: {p.btn_hover};
    border-color: {p.accent};
}}

QPushButton#ComputeBtn {{
    background-color: {p.btn_bg};
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    padding: 4px 10px;
    color: {p.text_secondary};
    font-size: 12px;
    font-weight: 600;
}}

QPushButton#ComputeBtn:hover {{
    background-color: {p.btn_hover};
    border-color: {p.accent};
    color: {p.text};
}}

QPushButton#ComputeBtn:checked {{
    background-color: {p.accent_soft};
    border: 1px solid {p.accent};
    color: {p.accent_soft_fg};
}}

QFrame#Card {{
    background-color: {p.card};
    border: 1px solid {p.border};
    border-radius: 14px;
}}

QFrame#AccentCard {{
    background-color: {p.accent_card};
    border: 1px solid {p.accent_card_border};
    border-radius: 14px;
}}

QPushButton {{
    background-color: {p.btn_bg};
    border: 1px solid {p.btn_border};
    border-radius: 8px;
    padding: 7px 14px;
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

QPushButton#PrimaryBtn {{
    background-color: {p.accent};
    border: 1px solid {p.accent};
    color: {p.accent_text};
    font-weight: 650;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {p.accent_hover};
    border-color: {p.accent_hover};
}}

QPushButton#PrimaryBtn:pressed {{
    background-color: {p.accent_pressed};
    border-color: {p.accent_pressed};
}}

QPushButton#DangerBtn {{
    background-color: {p.danger_bg};
    border: 1px solid {p.danger_border};
    color: {p.danger_fg};
    font-weight: 550;
}}

QPushButton#DangerBtn:hover {{
    background-color: {p.danger_hover};
}}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background-color: {p.input_bg};
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    padding: 6px 10px;
    color: {p.text};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text};
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1.5px solid {p.accent};
}}

QComboBox:disabled {{
    color: {p.text_muted};
    border-color: {p.border};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {p.card};
    border: 1px solid {p.border_strong};
    selection-background-color: {p.accent_soft};
    selection-color: {p.text};
    color: {p.text};
}}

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
    padding: 6px;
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
    color: {p.text_secondary};
    border: none;
    border-bottom: 1px solid {p.border};
    padding: 7px 8px;
    font-weight: 600;
}}

QCheckBox {{
    spacing: 8px;
    color: {p.text};
}}

QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1.5px solid {p.border_strong};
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

QProgressBar {{
    background-color: {p.input_bg};
    border: 1px solid {p.border};
    border-radius: 6px;
    text-align: center;
    height: 12px;
    color: {p.text_secondary};
}}

QProgressBar::chunk {{
    background-color: {p.accent};
    border-radius: 5px;
}}

QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {p.scroll_thumb};
    border-radius: 5px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p.scroll_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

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

QToolTip {{
    background-color: {p.menu_bg};
    color: {p.text};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 4px 8px;
}}
"""


DARK_QSS = build_qss("dark")
LIGHT_QSS = build_qss("light")
