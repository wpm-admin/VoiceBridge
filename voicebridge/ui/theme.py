DARK_QSS = """
* {
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 13px;
    color: #e6edf3;
}

QMainWindow, QDialog {
    background-color: #0e1113;
}

#TopBar {
    background-color: #13171a;
    border-bottom: 1px solid #22282e;
}

#BrandLabel {
    font-size: 16px;
    font-weight: 700;
    color: #f0f6fc;
    padding: 0px;
}

#VersionBadge {
    color: #8b949e;
    font-size: 11px;
    padding: 1px 6px;
    border-radius: 6px;
    background-color: #1c2227;
}

#SectionTitle {
    font-size: 20px;
    font-weight: 650;
    color: #f0f6fc;
    padding-bottom: 4px;
}

#MutedText {
    color: #8b949e;
    font-size: 12px;
}

QPushButton#NavBtn {
    background: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    border-radius: 8px;
    text-align: center;
    padding: 6px 10px;
    color: #b1bac4;
    font-weight: 500;
}

QPushButton#NavBtn:hover {
    background-color: #1c2227;
    color: #f0f6fc;
}

QPushButton#NavBtn:checked {
    background-color: #1c2628;
    color: #ffb347;
    border-bottom: 2px solid #ff922b;
    font-weight: 600;
}

QFrame#Card {
    background-color: #161b1f;
    border: 1px solid #252c33;
    border-radius: 12px;
}

QFrame#AccentCard {
    background-color: #132122;
    border: 1px solid #1f6b64;
    border-radius: 12px;
}

QPushButton {
    background-color: #21282e;
    border: 1px solid #303942;
    border-radius: 8px;
    padding: 7px 14px;
    color: #e6edf3;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #2b343c;
    border-color: #414c57;
}

QPushButton:pressed {
    background-color: #1b2126;
}

QPushButton#PrimaryBtn {
    background-color: #2dd4bf;
    border: 1px solid #2dd4bf;
    color: #0b1414;
    font-weight: 650;
}

QPushButton#PrimaryBtn:hover {
    background-color: #4be4d1;
    border-color: #4be4d1;
}

QPushButton#DangerBtn {
    background-color: #361b1d;
    border: 1px solid #6e2f33;
    color: #ff9a9e;
}

QPushButton#DangerBtn:hover {
    background-color: #4a2326;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #101417;
    border: 1px solid #2a323a;
    border-radius: 8px;
    padding: 6px 10px;
    color: #e6edf3;
    selection-background-color: #1f6b64;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border-color: #2dd4bf;
}

QComboBox::drop-down {
    border: none;
    width: 22px;
}

QComboBox QAbstractItemView {
    background-color: #161b1f;
    border: 1px solid #2d363f;
    selection-background-color: #1f6b64;
    color: #e6edf3;
}

QTableWidget, QListWidget {
    background-color: #121619;
    border: 1px solid #252c33;
    border-radius: 10px;
    gridline-color: #1f252b;
    outline: none;
}

QTableWidget::item, QListWidget::item {
    padding: 6px;
}

QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #1a3736;
    color: #f0f6fc;
}

QHeaderView::section {
    background-color: #181e22;
    color: #9ba5b0;
    border: none;
    border-bottom: 1px solid #252c33;
    padding: 7px 8px;
    font-weight: 600;
}

QCheckBox {
    spacing: 8px;
}

QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid #3a444f;
    background-color: #101417;
}

QCheckBox::indicator:checked {
    background-color: #2dd4bf;
    border-color: #2dd4bf;
}

QProgressBar {
    background-color: #101417;
    border: 1px solid #252c33;
    border-radius: 6px;
    text-align: center;
    height: 12px;
}

QProgressBar::chunk {
    background-color: #2dd4bf;
    border-radius: 5px;
}

QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: #2c353e;
    border-radius: 5px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #3d4854;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QMenu {
    background-color: #181d22;
    border: 1px solid #2d363f;
    border-radius: 8px;
    padding: 4px;
}

QMenu::item {
    padding: 6px 14px;
    border-radius: 5px;
}

QMenu::item:selected {
    background-color: #1f6b64;
    color: #ffffff;
}
"""
