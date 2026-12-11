"""Look and feel for the Legion 7a window: the dark theme, icons and a few widgets of its own.

Everything here is presentation only. The pages in kbdlight-gui keep all the logic.
"""
import os

from PySide6.QtCore import QByteArray, QEasingCurve, QEvent, QObject, QPointF, QRectF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import (
    QBrush, QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QDoubleSpinBox, QProxyStyle, QSlider, QSpinBox, QStyle, QStyleFactory, QStyleOptionSpinBox, QToolTip, QAbstractButton, QCheckBox, QTabWidget, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

# Palette, matching the app icon.
BG = "#0e1118"
SIDEBAR = "#11151e"
CARD = "#161b27"
CARD_BORDER = "#252d3e"
FIELD = "#121620"
FIELD_BORDER = "#2a3245"
TRACK = "#2a3245"
TEXT = "#e8ebf2"
TEXT_SOFT = "#b7bfd0"
MUTED = "#8b94a9"
FAINT = "#6f7890"
CYAN = "#22e1ff"
VIOLET = "#6d5dfc"
MAGENTA = "#ff3dbb"
GREEN = "#3ddc97"
AMBER = "#ffb020"
ACCENT = "#8f84ff"  # violet, lifted for icons and small text on dark

BODY_FONTS = ["Inter", "Noto Sans", "Cantarell", "sans-serif"]
HEADING_FONTS = ["Space Grotesk", "Inter", "Noto Sans", "sans-serif"]
MONO_FONTS = ["JetBrains Mono", "Noto Sans Mono", "DejaVu Sans Mono", "monospace"]


def _qss_families(fams):
    return ", ".join(f'"{f}"' if " " in f else f for f in fams)


GRAD_QSS = (f"qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {CYAN}, "
            f"stop:0.55 {VIOLET}, stop:1 {MAGENTA})")

STYLESHEET = f"""
QWidget {{
    background: {BG};
    color: {TEXT};
    font-family: {_qss_families(BODY_FONTS)};
    font-size: 10.5pt;
}}
QToolTip {{ background: #1b2130; color: {TEXT}; border: 1px solid {CARD_BORDER}; padding: 6px 8px; }}
QLabel {{ background: transparent; }}
QLabel:disabled {{ color: #5b647a; }}
QLabel[role="title"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 24pt; font-weight: 700; }}
QLabel[role="subtitle"] {{ color: #a9b1c3; font-size: 11pt; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="eyebrow"] {{ color: {MUTED}; font-size: 9pt; }}
QLabel[role="status"] {{ color: {MUTED}; padding: 4px 2px; }}
QLabel[role="brand"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 13pt; font-weight: 700; }}
QLabel[role="value"] {{ font-family: {_qss_families(MONO_FONTS)}; font-size: 11pt; }}
QGroupBox[metric="true"] {{ padding: 18px 20px 16px 20px; }}
QGroupBox[dressed="true"] {{ padding: 14px 20px 12px 20px; }}
QGroupBox QLabel[role="headTitle"]:disabled, QGroupBox QLabel[role="headSub"]:disabled {{ color: #5b647a; }}
QLabel[role="headTile"]:disabled {{ background: #151925; border-color: #20263a; }}
QLabel[role="headTile"] {{ background: #1d2240; border: 1px solid #2c3463; border-radius: 10px; }}
QGroupBox QLabel[role="headTitle"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 12.5pt;
                                     font-weight: 700; color: {TEXT}; }}
QGroupBox QLabel[role="headSub"] {{ color: {MUTED}; font-size: 9pt; }}
QGroupBox QLabel[role="hero"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 20pt;
                                font-weight: 700; color: white; }}
QGroupBox QLabel[role="heroCaption"] {{ color: {MUTED}; font-size: 9pt; font-weight: 600; }}
QGroupBox QLabel[role="rowLabel"] {{ color: {MUTED}; }}
QGroupBox QLabel[role="reading"] {{ font-family: {_qss_families(MONO_FONTS)}; font-size: 10.5pt; color: {TEXT}; }}
QGroupBox QLabel[role="note"] {{ color: {MUTED}; font-size: 9.5pt; }}
QGroupBox QLabel[role="empty"] {{ color: {TEXT_SOFT}; font-size: 10.5pt; }}
QGroupBox QFrame[role="rule"] {{ background: #20283a; border: none; }}
QGroupBox[metric="true"] QWidget {{ font-size: 11.5pt; }}
QGroupBox[metric="true"] QLabel[role="headTitle"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 13.5pt;
                                                   font-weight: 700; color: {TEXT}; }}
QGroupBox[metric="true"] QLabel[role="headSub"] {{ color: {MUTED}; font-size: 10pt; }}
QGroupBox[metric="true"] QLabel[role="hero"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 22pt;
                                               font-weight: 700; color: white; }}
QGroupBox[metric="true"] QLabel[role="heroCaption"] {{ color: {MUTED}; font-size: 9.5pt; font-weight: 600; }}
QGroupBox[metric="true"] QLabel[role="rowLabel"] {{ color: {MUTED}; font-size: 11.5pt; }}
QGroupBox[metric="true"] QLabel[role="reading"] {{ font-family: {_qss_families(MONO_FONTS)}; font-size: 11.5pt;
                                                  color: {TEXT}; }}
QGroupBox[metric="true"] QLabel[role="note"] {{ color: {MUTED}; font-size: 10.5pt; }}
QGroupBox[metric="true"] QLabel[role="empty"] {{ color: {TEXT_SOFT}; font-size: 11.5pt; }}
QLabel[role="warning"] {{ background: #3a1620; color: #ffd6de; border: 1px solid #6b2232;
                         border-radius: 12px; padding: 10px 14px; }}

QFrame#Sidebar {{ background: {SIDEBAR}; border: none; border-right: 1px solid #1f2635; }}
QFrame#StatusCard {{ background: {CARD}; border: 1px solid #222a3a; border-radius: 14px; }}
QScrollArea, QScrollArea > QWidget > QWidget#Page {{ background: {BG}; border: none; }}

QGroupBox {{
    background: {CARD};
    border: 1px solid {CARD_BORDER};
    border-radius: 18px;
    margin-top: 0px;
    padding: 46px 20px 18px 20px;
    font-size: 12pt;
    font-weight: 600;
}}
QGroupBox[compact="true"] {{ padding: 8px 20px 8px 20px; }}
QGroupBox QLabel[role="cardtitle"] {{ color: {TEXT}; font-size: 12pt; font-weight: 600; padding-right: 10px; }}
QGroupBox::title {{
    subcontrol-origin: padding;
    subcontrol-position: top left;
    left: 20px;
    top: 16px;
    color: {TEXT};
}}
QGroupBox QWidget {{ background: transparent; font-weight: 400; font-size: 10.5pt; }}
QGroupBox QLabel {{ color: {TEXT_SOFT}; }}
QGroupBox::title:disabled, QGroupBox QLabel:disabled {{ color: #5b647a; }}
QGroupBox QSpinBox, QGroupBox QLineEdit {{ background: {FIELD}; font-family: {_qss_families(MONO_FONTS)}; }}

QPushButton {{
    background: transparent;
    color: {TEXT};
    border: 1px solid #2f384c;
    border-radius: 12px;
    padding: 9px 18px;
    min-height: 24px;
}}
QPushButton:hover {{ background: #171c28; border-color: #3a4560; }}
QPushButton:pressed {{ background: #1d2335; }}
QPushButton:disabled {{ color: #5b647a; border-color: #232a3a; }}
QPushButton[primary="true"] {{ background: {GRAD_QSS}; border: none; color: white; font-weight: 600; }}
QPushButton[primary="true"]:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
    stop:0 #4be8ff, stop:0.55 #8576ff, stop:1 #ff5fc8); }}
QPushButton[primary="true"]:disabled {{ background: #252d3e; color: #6f7890; }}

QPushButton[nav="true"] {{
    text-align: left;
    padding: 10px 14px;
    border: 1px solid transparent;
    color: {TEXT_SOFT};
    font-size: 10.5pt;
}}
QPushButton[nav="true"]:hover {{ background: #171c28; }}
QPushButton[nav="true"]:checked {{ background: #1d2240; border-color: #343e7a; color: white; font-weight: 600; }}

QPushButton[card="true"] {{
    background: {CARD};
    border: 1px solid {CARD_BORDER};
    border-radius: 18px;
    padding: 0px;
    min-height: 0px;  /* ModeCard sizes itself to its text (176 px at least) */
    text-align: left;
}}
QPushButton[card="true"]:hover {{ border-color: #3a4560; background: #181e2b; }}
QPushButton[card="true"]:checked {{ background: #1b2040; border: 2px solid {VIOLET}; }}
QPushButton[card="true"]:disabled {{ background: #131722; border-color: #1f2635; }}
QPushButton[card="true"] QLabel {{ background: transparent; }}
QLabel[role="cardTitle"] {{ font-family: {_qss_families(HEADING_FONTS)}; font-size: 13pt; font-weight: 700; color: white; }}
QLabel[role="cardDesc"] {{ color: #a9b1c3; font-size: 9.5pt; }}
QLabel[role="badge"] {{ background: {TRACK}; color: {TEXT_SOFT}; border-radius: 9px;
                       padding: 2px 8px; font-size: 9pt; font-weight: 600; }}
QLabel[role="iconTile"] {{ background: #222838; border-radius: 12px; }}
QLabel[role="iconTile"][on="true"] {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
    stop:0 {CYAN}, stop:0.55 {VIOLET}, stop:1 {MAGENTA}); }}

QPushButton[segment="true"] {{ padding: 9px 16px; }}
QPushButton[segment="true"]:checked {{ background: #1d2240; border: 1px solid {VIOLET}; color: white;
                                      font-weight: 600; }}
QPushButton[swatch="true"] {{ border-radius: 10px; padding: 0px; min-height: 0px; }}

QSpinBox, QLineEdit {{
    background: {FIELD};
    border: 1px solid {FIELD_BORDER};
    border-radius: 10px;
    padding: 6px 10px;
    min-height: 22px;
    color: white;
    font-family: {_qss_families(MONO_FONTS)};
    selection-background-color: {VIOLET};
}}
QSpinBox:focus, QLineEdit:focus {{ border-color: {VIOLET}; }}
QSpinBox:disabled, QLineEdit:disabled {{ color: #5b647a; border-color: #20263a; }}
QSpinBox::up-button, QSpinBox::down-button {{ width: 0px; border: none; }}
/* Steppers (StepSpinBox): clickable up/down halves on the right, chevrons drawn in code. */
QAbstractSpinBox[stepper="true"] {{ padding-right: 30px; }}
QAbstractSpinBox[stepper="true"]::up-button, QAbstractSpinBox[stepper="true"]::down-button {{
    subcontrol-origin: border; width: 26px; border: none; background: transparent; }}
QAbstractSpinBox[stepper="true"]::up-button {{ subcontrol-position: top right; margin-top: 3px; }}
QAbstractSpinBox[stepper="true"]::down-button {{ subcontrol-position: bottom right; margin-bottom: 3px; }}
QAbstractSpinBox[stepper="true"]::up-arrow, QAbstractSpinBox[stepper="true"]::down-arrow {{
    image: none; width: 0px; height: 0px; }}

QComboBox {{
    background: {FIELD};
    border: 1px solid {FIELD_BORDER};
    border-radius: 10px;
    padding: 6px 10px;
    min-height: 22px;
    color: white;
}}
QComboBox:focus, QComboBox:on {{ border-color: {VIOLET}; }}
QComboBox:disabled {{ color: #5b647a; border-color: #20263a; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox QAbstractItemView {{ background: #1b2130; color: {TEXT}; border: 1px solid {CARD_BORDER};
                              selection-background-color: #1d2240; outline: 0; padding: 4px; }}
QGroupBox QComboBox {{ background: {FIELD}; }}

QSlider {{ min-height: 26px; outline: 0; }}  /* no focus ring */
QSlider::groove:horizontal {{ height: 6px; background: {TRACK}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {GRAD_QSS}; border-radius: 3px; }}
QSlider::sub-page:horizontal:disabled {{ background: #39415a; }}
QSlider::handle:horizontal {{
    background: white;
    border: 4px solid {VIOLET};
    width: 12px;
    height: 12px;
    margin: -7px 0;
    border-radius: 10px;
}}
QSlider::handle:horizontal:disabled {{ border-color: #4a5370; background: #9aa3b8; }}
/* A value being tried out but not saved yet (the undervolt test): grey. */
QSlider[unsaved="true"]::sub-page:horizontal {{ background: #6b7280; }}
QSlider[unsaved="true"]::handle:horizontal {{ border-color: #6b7280; background: #d1d5db; }}

QTabWidget::pane {{ border: none; background: transparent; }}
QTabWidget::tab-bar {{ left: 0px; }}
QTabBar {{ background: transparent; qproperty-drawBase: 0; }}
QTabBar::tab {{
    background: {CARD};
    color: {TEXT_SOFT};
    border: 1px solid {CARD_BORDER};
    border-radius: 12px;
    padding: 9px 18px;
    margin: 1px 7px 13px 1px;  /* 1 px top/left so the rounded border isn't clipped */
}}
QTabBar::tab:hover {{ border-color: #3a4560; }}
QTabBar::tab:selected {{ background: #1d2240; color: white; border: 1px solid {VIOLET}; font-weight: 600; }}
QTabBar::tab:disabled {{ color: #4a5268; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
QScrollBar::handle:vertical {{ background: #2a3245; border-radius: 3px; min-height: 40px; }}
QScrollBar::handle:vertical:hover {{ background: #39425a; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
"""


def apply_theme(app: QApplication):
    font = QFont()
    font.setFamilies(BODY_FONTS)
    font.setPointSizeF(10.5)
    app.setFont(font)
    app.setStyle(_NoSliderFocusStyle())  # Fusion, so the stylesheet looks the same under any Plasma style
    app.setStyleSheet(STYLESHEET)


class _NoSliderFocusStyle(QProxyStyle):
    """Fusion without the focus rectangle around sliders (the keyboard still works)."""

    def __init__(self):
        super().__init__(QStyleFactory.create("Fusion"))

    def drawPrimitive(self, element, option, painter, widget=None):
        if element == QStyle.PE_FrameFocusRect and isinstance(widget, QSlider):
            return
        super().drawPrimitive(element, option, painter, widget)


def gradient(x0, y0, x1, y1):
    g = QLinearGradient(x0, y0, x1, y1)
    g.setColorAt(0.0, QColor(CYAN))
    g.setColorAt(0.55, QColor(VIOLET))
    g.setColorAt(1.0, QColor(MAGENTA))
    return g


def set_role(widget, role):
    widget.setProperty("role", role)
    return widget


def repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


# Icons: 24x24 stroke drawings, rendered in any colour.
ICONS = {
    "power": '<path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.8 0"/>',
    "tuning": '<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12"/><circle cx="16" cy="6" r="2"/>'
              '<circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
    "fan": '<circle cx="12" cy="12" r="2"/><path d="M12 10c0-4 1-7 4-7 2 0 3 2 2 4l-4 4"/>'
           '<path d="M14 12c4 0 7 1 7 4 0 2-2 3-4 2l-4-4"/><path d="M12 14c0 4-1 7-4 7-2 0-3-2-2-4l4-4"/>'
           '<path d="M10 12c-4 0-7-1-7-4 0-2 2-3 4-2l4 4"/>',
    "display": '<rect x="2" y="4" width="20" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>',
    "keyboard": '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
    "power-saver": '<path d="M11 20A7 7 0 0 1 4 13c0-6 6-9 16-9 0 10-3 16-9 16zM4 20l7-7"/>',
    "balanced": '<path d="M12 3v18M5 7h14M5 7l-3 7a3 3 0 0 0 6 0zM19 7l-3 7a3 3 0 0 0 6 0z"/>',
    "performance": '<path d="M12 14l4-4M3.5 18a10 10 0 1 1 17 0"/>',
    "extreme": '<path d="M12 2c1 4 6 6 6 12a6 6 0 0 1-12 0c0-3 2-5 3-6 0 2 1 3 3 3 0-3-2-6 0-9z"/>',
    "check": '<path d="M5 12l5 5 9-10"/>',
    "system": '<circle cx="12" cy="12" r="3"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3'
              'M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/>',
    "chevron": '<path d="M6 9l6 6 6-6"/>',
    "chevron-up": '<path d="M6 15l6-6 6 6"/>',
    "monitor": '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    "arrow": '<path d="M5 12h14M13 6l6 6-6 6"/>',
    "plug": '<path d="M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0z"/><path d="M12 18v4"/>',
    "battery": '<rect x="2" y="7" width="17" height="10" rx="2"/><path d="M22 11v2"/>',
    "cpu": '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1"/>'
           '<path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
    "gpu": '<rect x="2" y="6" width="20" height="12" rx="2"/><circle cx="9" cy="12" r="3"/>'
           '<path d="M15 10h3M15 14h3M6 18v3M10 18v3"/>',
    "memory": '<rect x="2" y="7" width="20" height="10" rx="1.5"/>'
              '<path d="M6 10.5v3M10 10.5v3M14 10.5v3M18 10.5v3M5 17v3M9 17v3M15 17v3M19 17v3"/>',
    "layers": '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    "gamepad": '<path d="M7 7h10a5 5 0 0 1 4.9 6l-.6 3a2.5 2.5 0 0 1-4.3 1.2L15 15H9l-2 2.2A2.5 2.5 0 0 1 2.7 16l-.6-3'
               'A5 5 0 0 1 7 7z"/><path d="M7 10v4M5 12h4M15.5 11h.01M18 13h.01"/>',
    "overlay": '<rect x="2" y="4" width="20" height="14" rx="2"/><rect x="5" y="7" width="7" height="4" rx="1"/>'
               '<path d="M8 22h8M12 18v4"/>',
    "cross": '<path d="M6 6l12 12M18 6L6 18"/>',
    "wifi": '<path d="M2 8.5a15 15 0 0 1 20 0M5 12a10 10 0 0 1 14 0M8.5 15.5a5 5 0 0 1 7 0"/><path d="M12 19h.01"/>',
    "sync": '<path d="M20 11a8 8 0 0 0-14.3-4.9L4 8"/><path d="M4 3v5h5"/><path d="M4 13a8 8 0 0 0 14.3 4.9L20 16"/>'
            '<path d="M20 21v-5h-5"/>',
    "bolt": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
    "undervolt": '<path d="M3 7l6 6 4-4 8 8"/><path d="M21 11v6h-6"/>',
    "chart": '<path d="M3 3v18h18"/><path d="M6 16l4-5 4 2 5-7"/>',
    "points": '<circle cx="6" cy="17" r="2"/><circle cx="12" cy="9" r="2"/><circle cx="18" cy="6" r="2"/>'
              '<path d="M7.2 15.4l3.6-4.8M13.9 8.1l2.2-1.2"/>',
    "thermo": '<path d="M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z"/><path d="M12 9v7"/>',
    "toggle": '<rect x="2" y="7" width="20" height="10" rx="5"/><circle cx="16" cy="12" r="3"/>',
    "restart": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    "laptop": '<rect x="4" y="4" width="16" height="11" rx="1.5"/><path d="M2 19h20"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4'
           'M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "bulb": '<path d="M9 18h6M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.1V17h6v-.2c0-.8.4-1.6 1-2.1A7 7 0 0 0 12 2z"/>',
    "palette": '<path d="M12 22a10 10 0 1 1 10-10c0 2.8-2.2 4-4 4h-2a2 2 0 0 0-1.5 3.3A1.7 1.7 0 0 1 12 22z"/>'
               '<circle cx="7.5" cy="11" r="1"/><circle cx="11" cy="7" r="1"/><circle cx="16" cy="8.5" r="1"/>',
}

# Readings: temperatures turn amber, then red, as they climb.
HOT = "#ff5c7a"


def temp_color(c):
    """Text colour for a temperature in degrees C (None: the normal colour)."""
    if c is None or c < 75:
        return TEXT
    return AMBER if c < 90 else HOT


def reading(number, unit="", color=TEXT):
    """Rich text for a live value: the number bright, its unit smaller and muted."""
    u = f'<span style="color:{MUTED}; font-size:9.5pt;">&#8202;{unit}</span>' if unit else ""
    return f'<span style="color:{color};">{number}</span>{u}'


class Meter(QWidget):
    """A slim bar for a share of something (load, memory in use), in the app's gradient."""

    H = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self._v = 0.0
        self.setFixedHeight(self.H)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def setValue(self, frac):
        frac = 0.0 if frac is None else max(0.0, min(1.0, float(frac)))
        if frac != self._v:
            self._v = frac
            self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        r = QRectF(self.rect())
        p.setBrush(QColor(TRACK))
        p.drawRoundedRect(r, self.H / 2, self.H / 2)
        if self._v > 0:
            fill = QRectF(r.x(), r.y(), max(self.H, r.width() * self._v), r.height())
            p.setBrush(QBrush(gradient(0, 0, r.width(), 0)))
            p.drawRoundedRect(fill, self.H / 2, self.H / 2)


# Each titled card's heading: card title (or the start of it) -> (icon, new title, muted line).
# A title not listed keeps Qt's plain title.
CARD_HEADS = (
    ("Active mode", "power", "Active mode", "What the laptop is running now"),
    ("Kept in sync", "sync", "Kept in sync", "Other switches that follow this one"),
    ("Battery charging", "battery", "Battery charging", "How the battery charges while plugged in"),
    ("Power limits:", "bolt", "Power limits", "The firmware always overrides these in this mode"),
    ("Power limits", "bolt", "Power limits", "Sustained and boost power, shared by CPU and GPU"),
    ("GPU (Radeon graphics)", "gpu", "GPU", "Radeon graphics clocks"),
    ("Undervolt", "undervolt", "Undervolt", "Curve Optimizer offset for all cores"),
    ("CPU clock", "cpu", "CPU clock", "Boost and the clock range"),
    ("Fan curve", "chart", "Fan curve", "CPU temperature to fan speed"),
    ("Points", "points", "Points", "Temperature and fan speed for each point"),
    ("Temperature smoothing", "thermo", "Temperature smoothing", "Averages the temperature before the fans react"),
    ("Keyboard, USB and camera", "toggle", "Keyboard, USB and camera", "Firmware switches, kept after a restart"),
    ("BIOS setup and Windows", "restart", "BIOS setup and Windows", "Restart into the firmware setup or Windows"),
    ("BIOS setup", "restart", "BIOS setup", "Restart into the firmware setup"),
    ("CPU scheduler", "cpu", "CPU scheduler", "sched_ext scheduler for AC and battery"),
    ("Battery health", "battery", "Battery health", "Wear and charge cycles"),
    ("This laptop", "laptop", "This laptop", "Model and firmware versions"),
    ("Screen", "display", "Screen", "Refresh rate, sync and HDR"),
    ("KDE energy saving", "sun", "KDE energy saving", "Brightness and power profile in KDE"),
    ("Preview", "keyboard", "Preview", "How the backlight looks now"),
    ("Lighting", "bulb", "Lighting", "Colour and effects"),
    ("Brightness", "sun", "Brightness", "Keyboard and power button light"),
    ("Show", "overlay", "Show", "What the HUD shows, left to right"),
    ("Appearance", "palette", "Appearance", "Size, spacing and colours of the HUD"),
)


def dress_card(box, icon_name, title, subtitle=""):
    """Swap a card's plain Qt title for the icon heading. The card's own layout
    moves, untouched, into a body under the heading (so its alignment and
    stretches still work), and the heading stays on top."""
    box.setTitle("")
    box.setProperty("dressed", True)
    old = box.layout()
    body = QWidget()
    if old is not None:
        l, _t, r, b = old.getContentsMargins()
        body.setLayout(old)  # takes the layout and its widgets over from the card
        old.setContentsMargins(l, 0, r, b)
    outer = QVBoxLayout(box)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(10)
    head = card_header(icon_name, title, subtitle)
    right = getattr(box, "head_right", None)  # a control that belongs in the heading, on the right
    if right is not None:
        head.addWidget(right, 0, Qt.AlignVCenter)
    outer.addLayout(head)
    outer.addWidget(body, 1)
    repolish(box)


def dress_cards(root):
    """Give every titled card under root its icon heading (see CARD_HEADS)."""
    for box in root.findChildren(QGroupBox):
        if box.property("dressed"):
            continue
        t = box.title()
        for start, icon_name, title, sub in CARD_HEADS:
            if t and t.startswith(start):
                dress_card(box, icon_name, title, sub)
                break


def tab_icons(root, labels):
    """Put an icon beside every tab whose text is in labels (text -> icon name)."""
    for tabs in root.findChildren(QTabWidget):
        for i in range(tabs.count()):
            name = labels.get(tabs.tabText(i))
            if name and tabs.tabIcon(i).isNull():
                tabs.setTabIcon(i, icon(name, TEXT_SOFT, 16))


def flash_saved(button, ok=True):
    """Confirm a Save on the button itself: it reads "Saved" with a tick and a green
    edge (red "Not saved" on failure) that fades back to normal over about 1.6 s."""
    old = getattr(button, "_flash", None)
    if old is not None:  # pressed again mid-flash: finish the last one first
        old.stop()
        old.finished.emit()
    rgb = QColor(GREEN if ok else HOT)
    r, g, b = rgb.red(), rgb.green(), rgb.blue()
    primary = bool(button.property("primary"))
    text, ico = button.text(), button.icon()
    min_w, max_w = button.minimumWidth(), button.maximumWidth()
    button.setFixedWidth(button.width())  # the button keeps its size while it says Saved
    button.setText("Saved" if ok else "Not saved")
    button.setIcon(icon("check" if ok else "cross", "white" if primary else (GREEN if ok else HOT), 16))
    anim = QVariantAnimation(button)
    anim.setStartValue(1.0)
    anim.setEndValue(0.0)
    anim.setDuration(1600)
    anim.setEasingCurve(QEasingCurve.InCubic)  # holds, then fades

    def mix(hex_color, a):  # hex_color blended toward the flash colour by a (0..1)
        c = QColor(hex_color)
        return (f"rgb({round(c.red() + (r - c.red()) * a)},{round(c.green() + (g - c.green()) * a)},"
                f"{round(c.blue() + (b - c.blue()) * a)})")

    def paint(a):
        a = float(a)
        if primary:  # the gradient turns green, then flows back (no border: nothing moves)
            button.setStyleSheet(
                "QPushButton { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, "
                f"stop:0 {mix(CYAN, a)}, stop:0.55 {mix(VIOLET, a * 0.9)}, stop:1 {mix(MAGENTA, a)}); }}")
        else:
            button.setStyleSheet(f"QPushButton {{ border: 1px solid rgba({r},{g},{b},{a:.2f});"
                                 f" background: rgba({r},{g},{b},{0.16 * a:.3f}); }}")

    def done():
        button.setStyleSheet("")
        button.setText(text)
        button.setIcon(ico)
        button.setMinimumWidth(min_w)
        button.setMaximumWidth(max_w)
        button._flash = None

    anim.valueChanged.connect(paint)
    anim.finished.connect(done)
    button._flash = anim
    paint(1.0)
    anim.start(QVariantAnimation.DeleteWhenStopped)


def fit_saved(button):
    """Make a Save button wide enough, from the start, for the tick and "Saved" it shows
    after a save, so it never changes size."""
    button.ensurePolished()
    text, ico = button.text(), button.icon()
    button.setText("Not saved")  # the longest thing it can say
    button.setIcon(icon("check", TEXT, 16))
    need = button.sizeHint().width()
    button.setText(text)
    button.setIcon(ico)
    button.setMinimumWidth(max(button.minimumWidth(), need))


def action_bar(left=(), right=()):
    """The row of page buttons, the same on every page that has one: Refresh and
    Reset/Revert on the left, Save and the main action on the right. Pages put it last,
    after a stretch, so it always sits at the very bottom in the same place."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 10, 0, 0)
    row.setSpacing(10)
    for w in left:
        row.addWidget(w)
    row.addStretch(1)
    for w in right:
        if isinstance(w, QPushButton) and w.text().startswith("Save"):
            fit_saved(w)  # room for "Saved" from the start: no resizing on click
        row.addWidget(w)
    return row


def head_tile(icon_name, size=36):
    """The violet icon tile that starts a card's heading (also used inline on slim cards)."""
    tile = set_role(QLabel(), "headTile")
    tile.setFixedSize(size, size)
    tile.setAlignment(Qt.AlignCenter)
    tile.setPixmap(icon_pixmap(icon_name, ACCENT, round(size * 0.56), 1.8))
    return tile


def inline_title(icon_name, text):
    """A slim card's name with its icon tile, for the start of its one row."""
    w = QWidget()
    row = QHBoxLayout(w)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(10)
    row.addWidget(head_tile(icon_name, 30), 0, Qt.AlignVCenter)
    row.addWidget(set_role(QLabel(text), "cardtitle"), 0, Qt.AlignVCenter)
    return w


def card_header(icon_name, title, subtitle=""):
    """A card's heading: an icon tile, the name, and a muted line under it.
    Returns the row's layout; add anything for the right-hand side to it."""
    row = QHBoxLayout()
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(12)
    row.addWidget(head_tile(icon_name), 0, Qt.AlignVCenter)
    text = QVBoxLayout()
    text.setSpacing(1)
    text.addWidget(set_role(QLabel(title), "headTitle"))
    if subtitle:
        text.addWidget(set_role(QLabel(subtitle), "headSub"))
    row.addLayout(text, 1)
    return row


def icon_pixmap(name, color=TEXT_SOFT, size=18, stroke=2.0):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
           f'stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round">{ICONS[name]}</svg>')
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    app = QApplication.instance()
    dpr = app.devicePixelRatio() if app else 1.0
    pix = QPixmap(int(size * dpr), int(size * dpr))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    renderer.render(p, QRectF(0, 0, size, size))
    p.end()
    return pix


def icon(name, color=TEXT_SOFT, size=18, checked_color=None):
    ic = QIcon(icon_pixmap(name, color, size))
    if checked_color:
        ic.addPixmap(icon_pixmap(name, checked_color, size), QIcon.Normal, QIcon.On)
    return ic


class TipPlacer(QObject):
    """Keeps tooltips beside the mouse on Wayland. Qt (6.12) places them there without
    applying QT_SCALE_FACTOR, which this app sets to shrink its layout, so they opened
    further off the further right the mouse was. This hands Qt the scaled point instead.
    If a later Qt fixes it, tooltips open too far left: then delete this class."""

    def __init__(self, root):
        super().__init__(root)
        self.scale = float(os.environ.get("QT_SCALE_FACTOR") or 1)
        if self.scale == 1 or not QApplication.platformName().startswith("wayland"):
            return
        for w in root.findChildren(QWidget):
            # Buttons too: some get their tooltip later.
            if w.toolTip() or isinstance(w, QAbstractButton):
                w.installEventFilter(self)

    def eventFilter(self, w, ev):
        if ev.type() != QEvent.ToolTip or not w.toolTip():
            return False
        win = w.window()
        at = QPointF(w.mapTo(win, ev.pos())) * self.scale
        QToolTip.showText(win.mapToGlobal(at.toPoint()), w.toolTip(), w)
        return True


def page_header(title, subtitle):
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 6)
    lay.setSpacing(6)
    lay.addWidget(set_role(QLabel(title), "title"))
    sub = set_role(QLabel(subtitle), "subtitle")
    sub.setWordWrap(True)
    lay.addWidget(sub)
    return w


class ToggleSwitch(QCheckBox):
    """A QCheckBox drawn as an on/off switch, with its text to the right."""

    W, H = 44, 24
    M = 4  # margin around the track (it once held a focus ring; kept so layouts stay put)

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def sizeHint(self):
        fm = self.fontMetrics()
        w = self.W + (12 + fm.horizontalAdvance(self.text()) if self.text() else 0)
        return QSize(w + 2 * self.M, max(self.H + 2 * self.M, fm.height() + 8))

    def minimumSizeHint(self):
        return QSize(self.W + 2 * self.M, self.H + 2 * self.M)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        enabled = self.isEnabled()
        y = (self.height() - self.H) / 2
        track = QRectF(self.M, y, self.W, self.H)
        if not enabled:
            p.setOpacity(0.4)
        if self.isChecked():
            p.setBrush(QBrush(gradient(track.left(), 0, track.right(), 0)))
        else:
            p.setBrush(QColor(TRACK))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(track, self.H / 2, self.H / 2)
        d = self.H - 6
        x = track.right() - d - 3 if self.isChecked() else track.left() + 3
        p.setBrush(QColor("white"))
        p.drawEllipse(QRectF(x, y + 3, d, d))
        p.setOpacity(1.0)
        if self.text():
            p.setPen(QColor(TEXT if enabled else "#5b647a"))
            p.setFont(self.font())
            r = QRectF(self.M + self.W + 12, 0, self.width() - self.M - self.W - 12, self.height())
            p.drawText(r, Qt.AlignVCenter | Qt.AlignLeft | Qt.TextWordWrap, self.text())


class ComboBox(QComboBox):
    """A QComboBox with a drawn chevron (the stylesheet hides the style's own arrow)."""

    def paintEvent(self, ev):
        super().paintEvent(ev)
        p = QPainter(self)
        if not self.isEnabled():
            p.setOpacity(0.4)
        size = 14
        p.drawPixmap(self.width() - size - 12, (self.height() - size) // 2,
                     icon_pixmap("chevron", TEXT_SOFT, size, 2.2))


def _paint_steppers(box):
    """Small up and down chevrons in a stepper's button halves, like ComboBox's chevron."""
    opt = QStyleOptionSpinBox()
    box.initStyleOption(opt)
    p = QPainter(box)
    size = 11
    for sc, name, enabled in ((QStyle.SC_SpinBoxUp, "chevron-up", box.value() < box.maximum()),
                              (QStyle.SC_SpinBoxDown, "chevron", box.value() > box.minimum())):
        r = box.style().subControlRect(QStyle.CC_SpinBox, opt, sc, box)
        p.setOpacity(1.0 if enabled and box.isEnabled() else 0.35)
        p.drawPixmap(r.center().x() - size // 2 + 1, r.center().y() - size // 2 + (1 if sc == QStyle.SC_SpinBoxUp else 0),
                     icon_pixmap(name, TEXT_SOFT, size, 2.4))


class StepSpinBox(QSpinBox):
    """A spin box with clickable up/down chevrons on the right (the app hides Qt's own)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("stepper", True)

    def paintEvent(self, ev):
        super().paintEvent(ev)
        _paint_steppers(self)


class StepDoubleSpinBox(QDoubleSpinBox):
    """StepSpinBox for decimals."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty("stepper", True)

    def paintEvent(self, ev):
        super().paintEvent(ev)
        _paint_steppers(self)


class LevelBars(QWidget):
    """Brightness as a row of rising bars; click a bar (or use the arrow keys) to pick it."""

    valueChanged = Signal(int)

    def __init__(self, levels=8, parent=None):
        super().__init__(parent)
        self.levels = levels
        self._value = levels
        self.setMinimumHeight(84)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def value(self):
        return self._value

    def setValue(self, v):
        v = max(1, min(self.levels, int(v)))
        if v != self._value:
            self._value = v
            self.update()
            self.valueChanged.emit(v)

    def _bars(self):
        gap = 8
        w = (self.width() - gap * (self.levels - 1)) / self.levels
        h = self.height() - 4
        for i in range(self.levels):
            bh = h * (0.28 + 0.72 * (i + 1) / self.levels)
            yield i + 1, QRectF(i * (w + gap), self.height() - bh, w, bh)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        p.setPen(Qt.NoPen)
        for n, r in self._bars():
            if n <= self._value:
                g = QLinearGradient(0, self.height(), 0, 0)
                g.setColorAt(0, QColor(CYAN))
                g.setColorAt(0.55, QColor(VIOLET))
                g.setColorAt(1, QColor(MAGENTA))
                p.setBrush(QBrush(g))
            else:
                p.setBrush(QColor(CARD_BORDER))
            p.drawRoundedRect(r, 7, 7)

    def mousePressEvent(self, ev):
        x = ev.position().x()
        for n, r in self._bars():
            if x <= r.right() + 4:
                self.setValue(n)
                return
        self.setValue(self.levels)

    def mouseMoveEvent(self, ev):
        if ev.buttons() & Qt.LeftButton:
            self.mousePressEvent(ev)

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Left, Qt.Key_Down):
            self.setValue(self._value - 1)
        elif ev.key() in (Qt.Key_Right, Qt.Key_Up):
            self.setValue(self._value + 1)
        else:
            super().keyPressEvent(ev)


class KeyboardPreview(QWidget):
    """A drawn keyboard that glows in the profile's colour and brightness."""

    # Key positions measured off a photo of the 15ASH11 keyboard, in its pixels:
    # each row is (top, bottom, [(left, right), ...]).
    SPAN = (36, 727, 76, 374)
    ROWS = [
        (76, 102, [(36, 77), (84, 119), (125, 160), (166, 202), (208, 244), (257, 292), (298, 334),
                   (340, 376), (382, 418), (430, 465), (472, 507), (513, 548), (555, 590),
                   (601, 639), (645, 683), (688, 727)]),
        (109, 150, [(36, 77), (84, 126), (132, 174), (180, 222), (228, 269), (276, 317), (323, 365),
                    (371, 413), (419, 461), (467, 509), (514, 556), (562, 604), (610, 652), (658, 727)]),
        (156, 196, [(36, 102), (109, 150), (156, 198), (204, 246), (252, 294), (299, 341), (347, 389),
                    (395, 437), (443, 484), (490, 532), (538, 580), (586, 628), (634, 676), (682, 727)]),
        (202, 243, [(36, 114), (121, 162), (168, 210), (216, 258), (264, 306), (312, 353), (359, 401),
                    (407, 449), (455, 497), (502, 545), (550, 592), (598, 640), (647, 727)]),
        (249, 290, [(36, 138), (146, 187), (193, 235), (241, 282), (289, 330), (336, 378), (384, 426),
                    (432, 474), (480, 521), (527, 569), (575, 617), (625, 727)]),
        (295, 336, [(36, 90), (98, 139), (146, 187), (193, 235), (241, 473), (480, 521), (528, 569)]),
        (295, 328, [(578, 618), (632, 673), (682, 727)]),
        (335, 374, [(578, 618), (632, 673), (682, 727)]),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.on, self.builtin, self.color, self.level, self.levels = True, False, QColor("#6d5dfc"), 8, 8
        self.setMinimumHeight(240)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_state(self, on, builtin, color, level, levels=8):
        self.on, self.builtin, self.level, self.levels = on, builtin, level, levels
        self.color = QColor(color) if QColor(color).isValid() else QColor("#000000")
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # The keys keep the real keyboard's proportions, centred on a deck that fits them.
        pad = 16
        x0, x1, y0, y1 = self.SPAN
        s = min((self.width() - 2 * pad - 1) / (x1 - x0), (self.height() - 2 * pad - 1) / (y1 - y0))
        kw, kh = (x1 - x0) * s, (y1 - y0) * s
        inner = QRectF((self.width() - kw) / 2, (self.height() - kh) / 2, kw, kh)
        deck = inner.adjusted(-pad, -pad, pad, pad)
        p.setPen(QPen(QColor("#1c2230"), 1))
        p.setBrush(QColor("#0a0c12"))
        p.drawRoundedRect(deck, 16, 16)
        sx = sy = s
        frac = self.level / self.levels
        for ri, (top, bottom, keys) in enumerate(self.ROWS):
            for key in keys:
                left, right = key
                r = QRectF(inner.left() + (left - x0) * sx, inner.top() + (top - y0) * sy,
                           (right - left) * sx, (bottom - top) * sy)
                mid = (r.center().x() - inner.left()) / inner.width()
                if not self.on:
                    fill, glow = QColor("#1a1f2b"), None
                elif self.builtin:
                    hue = int(190 + mid * 150 + min(ri, 5) * 6) % 360
                    fill = QColor.fromHsl(hue, 230, int(255 * (0.30 + 0.30 * frac)))
                    glow = QColor.fromHsl(hue, 230, 140)
                else:
                    fill = QColor(self.color)
                    fill.setAlphaF(0.2 + 0.8 * frac)
                    glow = QColor(self.color)
                if glow is not None:
                    glow.setAlphaF(0.10 + 0.30 * frac)
                    p.setPen(Qt.NoPen)
                    p.setBrush(glow)
                    p.drawRoundedRect(r.adjusted(-3, -3, 3, 3), 8, 8)
                p.setPen(Qt.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(r, 6, 6)
                p.setBrush(QColor(0, 0, 0, 70))
                p.drawRect(QRectF(r.left() + 3, r.bottom() - 2, r.width() - 6, 2))

class ModeCard(QPushButton):
    """A large checkable button: icon tile, name, one-line description and an optional badge."""

    def __init__(self, key, title, desc, badge=None, parent=None):
        super().__init__(parent)
        self.key = key
        self.setCheckable(True)
        self.setProperty("card", True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumWidth(150)
        # Grow to fit the description when the cards get narrow (five on AC).
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName(title)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 16)
        lay.setSpacing(8)
        self.tile = set_role(QLabel(), "iconTile")
        self.tile.setFixedSize(42, 42)
        self.tile.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.tile)
        lay.addSpacing(2)
        lay.addWidget(set_role(QLabel(title), "cardTitle"))
        d = set_role(QLabel(desc), "cardDesc")
        d.setWordWrap(True)
        lay.addWidget(d)
        lay.addStretch()
        if badge:
            lay.addSpacing(6)
            row = QHBoxLayout()
            row.addWidget(set_role(QLabel(badge), "badge"))
            row.addStretch()
            lay.addLayout(row)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(self._restyle)
        self._restyle(False)

    MIN_HEIGHT = 176

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(self.MIN_HEIGHT, self.layout().totalHeightForWidth(width))

    def sizeHint(self):
        return QSize(180, self.heightForWidth(180))

    def minimumSizeHint(self):
        return QSize(150, self.MIN_HEIGHT)

    def _restyle(self, on):
        self.tile.setProperty("on", bool(on))
        self.tile.setPixmap(icon_pixmap(self.key, "white" if on else TEXT_SOFT, 22))
        repolish(self.tile)

    def setChecked(self, on):
        super().setChecked(on)
        self._restyle(on)


class FlowRow(QWidget):
    """Mode cards side by side; they share the width equally."""

    def __init__(self, widgets, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)
        for w in widgets:
            lay.addWidget(w, 1)


def center_group_boxes(root):
    """Centre every card's (QGroupBox's) contents vertically: when a card is taller
    than its contents (a neighbour in the same row is taller), the spare room goes
    above and below instead of all below."""
    for box in root.findChildren(QGroupBox):
        lay = box.layout()
        if isinstance(lay, QFormLayout):
            lay.setFormAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        elif isinstance(lay, QBoxLayout) and lay.direction() in (QBoxLayout.TopToBottom,
                                                                QBoxLayout.BottomToTop):
            # Drop the stretches at either end and centre by alignment instead: a
            # stretch would make the card grow to fill the page.
            for i in (lay.count() - 1, 0):
                if lay.count() and lay.itemAt(i).spacerItem() is not None:
                    lay.takeAt(i)
            lay.setAlignment(Qt.AlignVCenter)


def card_point(painter, pt, radius, selected=False):
    """A curve point: dark centre, white ring."""
    painter.setPen(QPen(QColor("white"), 3))
    painter.setBrush(QColor(BG))
    r = radius + (3 if selected else 0)
    painter.drawEllipse(QPointF(pt), r, r)
