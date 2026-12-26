"""Tema visual QSS limpio y moderno para RollSync."""

APP_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #111318;
    color: #e8eaed;
    font-family: "Segoe UI", system-ui, sans-serif;
    font-size: 13px;
}

QFrame#HeaderBar {
    background-color: #181b22;
    border-bottom: 1px solid #262b36;
}

QFrame#Card {
    background-color: #181b22;
    border: 1px solid #262b36;
    border-radius: 10px;
}

QFrame#Card:hover {
    border-color: #394152;
}

QFrame#CardSelected {
    background-color: #1c2230;
    border: 1px solid #4f8cff;
    border-radius: 10px;
}

QFrame#SubPanel {
    background-color: #14171d;
    border: 1px solid #232833;
    border-radius: 8px;
}

QLabel#AppTitle {
    font-size: 18px;
    font-weight: 700;
    color: #f5f7fa;
    letter-spacing: -0.2px;
}

QLabel#SectionTitle {
    font-size: 15px;
    font-weight: 600;
    color: #f1f3f5;
}

QLabel#MutedText {
    color: #9aa3b2;
    font-size: 12px;
}

QLabel#BadgeOk {
    background-color: #142c1e;
    color: #4ade80;
    border: 1px solid #1f5434;
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

QLabel#BadgeWarn {
    background-color: #2c2314;
    color: #fbbf24;
    border: 1px solid #59441e;
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 12px;
    font-weight: 600;
}

QLabel#BadgeNeutral {
    background-color: #20242d;
    color: #b4bcc9;
    border: 1px solid #2e3442;
    border-radius: 10px;
    padding: 4px 10px;
    font-size: 12px;
}

QLabel#FolderPreview {
    color: #8ab4ff;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
}

QPushButton {
    background-color: #232834;
    color: #e8eaed;
    border: 1px solid #32394a;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 500;
}

QPushButton:hover {
    background-color: #2c3342;
    border-color: #434d63;
}

QPushButton:pressed {
    background-color: #1e232d;
}

QPushButton:disabled {
    background-color: #181b22;
    color: #5c6575;
    border-color: #232833;
}

QPushButton#PrimaryButton {
    background-color: #3b7bff;
    color: #ffffff;
    border: 1px solid #3b7bff;
    font-weight: 600;
    padding: 8px 18px;
}

QPushButton#PrimaryButton:hover {
    background-color: #4f8cff;
    border-color: #4f8cff;
}

QPushButton#PrimaryButton:disabled {
    background-color: #24355a;
    color: #7c93bf;
    border-color: #24355a;
}

QPushButton#DangerButton {
    background-color: #3b1d22;
    color: #f87171;
    border: 1px solid #6b2b34;
}

QPushButton#DangerButton:hover {
    background-color: #4a242b;
}

QTabWidget::pane {
    border: none;
    background-color: #111318;
}

QTabBar::tab {
    background-color: transparent;
    color: #9aa3b2;
    padding: 10px 18px;
    margin-right: 4px;
    border-bottom: 2px solid transparent;
    font-weight: 500;
}

QTabBar::tab:hover {
    color: #e8eaed;
}

QTabBar::tab:selected {
    color: #ffffff;
    border-bottom: 2px solid #4f8cff;
}

QLineEdit, QComboBox, QSpinBox {
    background-color: #12151b;
    color: #e8eaed;
    border: 1px solid #2b313e;
    border-radius: 6px;
    padding: 6px 10px;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #4f8cff;
}

QComboBox::drop-down {
    border: none;
    padding-right: 8px;
}

QCheckBox {
    spacing: 8px;
    color: #e8eaed;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #3c4454;
    background-color: #14171d;
}

QCheckBox::indicator:checked {
    background-color: #3b7bff;
    border-color: #3b7bff;
}

QProgressBar {
    background-color: #1a1e26;
    border: 1px solid #2a303d;
    border-radius: 6px;
    text-align: center;
    color: #f1f3f5;
    min-height: 18px;
}

QProgressBar::chunk {
    background-color: #3b7bff;
    border-radius: 5px;
}

QScrollArea {
    border: none;
    background-color: transparent;
}

QPlainTextEdit, QTextEdit, QListWidget {
    background-color: #0e1015;
    color: #cbd2dc;
    border: 1px solid #232833;
    border-radius: 7px;
    padding: 6px;
}
"""
