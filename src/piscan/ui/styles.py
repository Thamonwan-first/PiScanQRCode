"""High-contrast dark QSS stylesheet tailored for 7-inch 480x800 portrait touchscreens."""

KIOSK_QSS = """
QMainWindow, QWidget#RootWidget {
    background-color: #0b111b;
    color: #f1f5f9;
    font-family: "Noto Sans Thai", "Noto Sans", "DejaVu Sans", sans-serif;
}

QFrame#TopBar {
    background-color: #111a28;
    border-bottom: 1px solid #223047;
}

QLabel#TitleLabel {
    font-size: 15px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel.Badge {
    border-radius: 9px;
    padding: 3px 8px;
    font-size: 11px;
    font-weight: 600;
    background-color: #1e293b;
    color: #cbd5e1;
}

QLabel.BadgeOk {
    background-color: #064e3b;
    color: #6ee7b7;
    border: 1px solid #10b981;
}

QLabel.BadgeWarn {
    background-color: #78350f;
    color: #fde68a;
    border: 1px solid #f59e0b;
}

QLabel.BadgeCyan {
    background-color: #164e63;
    color: #67e8f9;
    border: 1px solid #06b6d4;
}

QFrame#ResultCard {
    background-color: #111a28;
    border: 1px solid #24324a;
    border-radius: 12px;
}

QFrame#ResultCard[state="claimed"] {
    background-color: #052e16;
    border: 2px solid #22c55e;
}

QFrame#ResultCard[state="already_claimed"],
QFrame#ResultCard[state="invalid"] {
    background-color: #450a0a;
    border: 2px solid #ef4444;
}

QFrame#ResultCard[state="pending"] {
    background-color: #451a03;
    border: 2px solid #f59e0b;
}

QLabel#StatusBanner {
    font-size: 16px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel#WinnerLabel {
    font-size: 15px;
    font-weight: 700;
    color: #bbf7d0;
}

QLabel#PayloadLabel {
    font-size: 12px;
    color: #94a3b8;
}

QListWidget#HistoryList {
    background-color: #0f1724;
    border: 1px solid #1e293b;
    border-radius: 10px;
    font-size: 12px;
    color: #e2e8f0;
    padding: 4px;
}

QListWidget#HistoryList::item {
    padding: 6px 8px;
    border-bottom: 1px solid #1e293b;
}

QPushButton.ControlBtn {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 10px;
    min-height: 44px;
    font-size: 12px;
    font-weight: 600;
    padding: 4px 8px;
}

QPushButton.ControlBtn:pressed {
    background-color: #334155;
}

QPushButton.ControlBtn[active="true"] {
    background-color: #0f766e;
    border: 1px solid #14b8a6;
}
"""
