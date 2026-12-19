"""Color roles shared by the live desk, editors and floating dialogs."""
import re
from PySide6.QtGui import QColor, QPalette, QFont
from PySide6.QtWidgets import QApplication, QWidget

DARK = dict(bg="#0d121f", card="#171e30", ink="#f1f3ff", sub="#afbdd7", line="#303a50",
            well="#1e273d", soft="#302f55", accent="#afa9ff", ok="#50dbb3", warn="#ffc665", red="#ff8796")
LIGHT = dict(bg="#f1f4fa", card="#ffffff", ink="#17213b", sub="#526481", line="#dbe2ed",
             well="#f6f8fc", soft="#eeedff", accent="#5145d8", ok="#04795c", warn="#965500", red="#bc2840")
# Existing dialogs use these literal roles. Keep their style declarations
# reversible when switching without rebuilding widgets or interrupting audio.
LIGHT_INK = {"#e8eaf0":"#17213b", "#9aaec9":"#526481", "#3ecf8e":"#04795c", "#f5a623":"#965500",
             "#ff5d5d":"#bc2840", "#60a5fa":"#5145d8", "#ffd400":"#8c5700", "#c9f2dc":"#12614e",
             "#2fd19b":"#04795c", "#ff6262":"#bc2840", "#ffd97a":"#744c06"}
LIGHT_SURFACE = {"#0f1d33":"#eff5ff", "#2a2010":"#fff8ec", "#131f32":"#ffffff", "#0b1220":"#f1f4fa", "#0f1626":"#f8f9ff", "#0d1a17":"#f1faf7",
                 "#16233a":"#ffffff", "#1f3150":"#eeedff", "#2a2410":"#fff8e8", "#3a3216":"#fff0cd",
                 "#3a3210":"#fff0cd", "#2b2410":"#fff8e8", "#3d3317":"#fff0cd", "#232a3a":"#dbe2ed",
                 "#2a3348":"#dbe2ed", "#2a3040":"#dbe2ed", "#232936":"#f6f8fc", "#1d2330":"#f6f8fc",
                 "#243552":"#eeedff", "#3d4a63":"#c4ccdf", "#101c31":"#eeedff", "#291e0d":"#fff8e8"}


def colors():
    return LIGHT if QApplication.instance().property("daylight") else DARK


def style(widget, text):
    """Remember unmodified styles for live switching, including late-created dialogs."""
    widget._desk_css = text
    if colors() is LIGHT:
        text = re.sub(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{6})",
                      lambda m: "color: " + LIGHT_INK.get(m[1].lower(), m[1]), text)
        text = re.sub(r"#[0-9a-fA-F]{6}", lambda m: LIGHT_SURFACE.get(m[0].lower(), m[0]), text)
    widget.setStyleSheet(text)


def apply_theme(theme):
    app = QApplication.instance()
    app.setProperty("daylight", theme == "light")
    c = colors()
    app.setFont(QFont("Microsoft YaHei UI", 10))
    palette = app.style().standardPalette()
    for role, key in ((QPalette.Window, "bg"), (QPalette.WindowText, "ink"), (QPalette.Base, "card"),
                      (QPalette.AlternateBase, "well"), (QPalette.Button, "card"), (QPalette.Text, "ink"),
                      (QPalette.ButtonText, "ink"), (QPalette.PlaceholderText, "sub"), (QPalette.Link, "accent")):
        palette.setColor(role, QColor(c[key]))
    palette.setColor(QPalette.Highlight, QColor("#5b50e4"))
    palette.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)
    app.setStyleSheet("""
    QMainWindow,QDialog,QWidget#desk,QWidget#sheet { background: $bg; }
    QWidget { color: $ink; font-family: "Microsoft YaHei UI","Segoe UI Symbol","Segoe UI Emoji"; }
    QFrame#surface, QFrame#dock, QFrame#speaker, QFrame#assistant {
        background:$card;border:1px solid $line;border-radius:15px;
    }
    QLabel { background:transparent; border:none; }
    QLabel#brand { font-size:20px; font-weight:700; }
    QLabel#title { font-size:17px; font-weight:600; }
    QLabel#purple { font-size:18px; font-weight:700; color:$accent; }
    QLabel#dim { color:$sub; font-size:13px; }
    QPushButton, QToolButton { background:$card; border:1px solid $line; border-radius:8px;
        padding:6px 11px; color:$ink; }
    QPushButton:hover,QToolButton:hover { background:$soft; color:$accent; border-color:$accent; }
    QPushButton:checked, QPushButton#selected { background:$soft; border-color:$soft; color:$accent; font-weight:600; }
    QPushButton#primaryButton { background:#5b50e4; color:white; border-color:#5b50e4; font-weight:600; }
    QPushButton#primaryButton:hover { background:#4c42ce; }
    QPushButton#primaryButton:checked { background:#ba344c; border-color:#ba344c; }
    QPushButton#flat {border:0; background:transparent;color:$sub;}
    QPushButton#flat:hover {background:$soft; color:$accent;}
    QPushButton#nav {border:none; background:transparent; padding:8px 12px; font-size:15px; font-weight:600; color:$sub;}
    QPushButton#nav:checked,QPushButton#nav:hover {color:$accent; background:$soft;}
    QPushButton:disabled,QToolButton:disabled { color:$sub; background:$well; border-color:$line; }
    QLineEdit,QPlainTextEdit,QTextEdit,QSpinBox,QDoubleSpinBox,QComboBox,QListWidget,QTableView {
        background:$well; border:1px solid $line; border-radius:8px; padding:5px 7px;
        selection-background-color:#5b50e4; selection-color:white;
    }
    QAbstractItemView, QMenu { background:$card; color:$ink; outline:none; }
    QMenu::item:selected,QAbstractItemView::item:selected {background:#5b50e4;color:white;}
    QTableWidget { gridline-color:$line; alternate-background-color:$well; background:$card; padding:2px; }
    QHeaderView::section {background:$well;color:$sub;padding:5px;border:0;border-bottom:1px solid $line;}
    QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus { border-color:$accent; }
    QScrollArea,QTextBrowser#feed { border:none; background:transparent; padding:0; }
    QScrollBar:vertical { width:8px; background:transparent; margin:0; }
    QScrollBar::handle:vertical { background:$line; border-radius:4px; min-height:25px; }
    QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
    QSplitter::handle { background:transparent; }
    QTabWidget::pane { border:0; }
    QTabBar::tab { padding:6px 12px; color:$sub; background:transparent; }
    QTabBar::tab:selected { background:$soft;color:$accent;border-radius:7px; }
    QStatusBar {color:$sub; padding:2px 8px; background:$bg; }
    QStatusBar::item {border:none;}
    QToolTip {background:$card;color:$ink;border:1px solid $line;padding:6px;}
    QProgressBar {background:$line;border:none;border-radius:3px;}
    QProgressBar::chunk {background:#655af0;border-radius:3px;}
    QCheckBox:disabled,QLabel:disabled {color:$sub;}
    """.replace("$bg", c["bg"]).replace("$card", c["card"]).replace("$ink", c["ink"])
    .replace("$sub", c["sub"]).replace("$accent", c["accent"]).replace("$line", c["line"])
    .replace("$well", c["well"]).replace("$soft", c["soft"]))
    for widget in app.allWidgets():
        if isinstance(widget, QWidget) and hasattr(widget, "_desk_css"):
            style(widget, widget._desk_css)
