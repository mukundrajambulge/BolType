"""Lekhani's window: a side menu and one page per thing you can do."""
import ctypes
import threading
import ctypes.wintypes as wt
import datetime
import json
import os
import time
from collections import OrderedDict
from copy import deepcopy
from math import cos, tau

from PySide6.QtCore import QEvent, QEasingCurve, QPoint, QPointF, QRect, QRectF, QSize, Qt, QSignalBlocker, QTimer, QUrl, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QFontMetrics, QGuiApplication, QIcon, QIconEngine, QKeySequence, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QLayout, QLineEdit, QListWidget, QMenu,
                               QPlainTextEdit, QProgressBar, QProxyStyle, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QStyle, QStyleOptionButton, QTabWidget, QVBoxLayout, QWidget)

from . import drive, meeting, win
from .core import levels

SPACE_4, SPACE_8, SPACE_12, SPACE_16, SPACE_24 = 4, 8, 12, 16, 24
PAGE_MARGIN = SPACE_16
CARD_PADDING = SPACE_16
CARD_RADIUS, CONTROL_RADIUS, SMALL_RADIUS = 16, 10, 6
TITLE_SIZE, HEADING_SIZE, BODY_SIZE, HINT_SIZE = 24, 14, 12, 11
ICON_SIZE, TILE_SIZE = 16, 24
FEEDBACK_MS = 150

TINT_STOPS = ((0, "tint"),)
ICON_COLOURS = ("#0063d6", "#197644", "#bd4d00", "#7943ba", "#bc326e", "#087987", "#4b4bb8", "#a86500", "#626875")
WAVE_COLOURS = ("#0064dc", "#7943ba", "#bc326e")
PAGE_ICONS = tuple(f"page_icon_{i}" for i in range(len(ICON_COLOURS)))
WAVE_TONES = ("wave_blue", "wave_purple", "wave_pink")
GLYPHS = dict(back="\ue72b", forward="\ue72a", down="\ue70d", up="\ue70e",
              check="\ue73e", close="\ue711", stop="\ue71a", mic="\ue720")

COMMON = dict(zip(PAGE_ICONS + WAVE_TONES, ICON_COLOURS + WAVE_COLOURS),
              on_fill="#ffffff", shadow="rgba(0, 0, 0, 24)", pill_hit="rgba(0, 0, 0, 1)")
LIGHT = dict(COMMON, ink="#1c1c1e", soft="#404044", base="#f2f2f4", tint="rgba(232, 246, 255, 212)",
             card="rgba(255, 255, 255, 230)", side="rgba(255, 255, 255, 221)",
             edge="#ffffff", rim="rgba(28, 28, 30, 26)", line="rgba(28, 28, 30, 36)",
             field="#fcfcfd", quiet="#ededf0", hover="#e6e6e9", selected="#cfe3ff", accent="#0a6cff",
             link="#003b8c", fill="#0055cf", fill_hover="#004cc0", pressed="#0046ad", down="#d6d6db", ring="#00439e",
             muted="#555559", track="#69696d", thumb="#ffffff")
DARK = dict(COMMON, ink="#f5f5f7", soft="#bdbdc2", base="#000000", tint="rgba(10, 19, 35, 223)",
            card="rgba(43, 43, 45, 228)", side="rgba(35, 35, 37, 221)",
            edge="rgba(255, 255, 255, 100)", rim="rgba(255, 255, 255, 29)", line="rgba(255, 255, 255, 42)",
            field="#202022", quiet="#29292c", hover="#343437", selected="#3c3c40", accent="#0a6cff",
            link="#a1c4ff", fill="#0055cf", fill_hover="#004cc0", pressed="#0046ad", down="#242426", ring="#a5c8ff",
            muted="#a9a9ae", track="#858589", thumb="#ffffff")
DEFAULT_THEME = "light"
look = {"dark": False}


def colours():
    return DARK if look["dark"] else LIGHT


def tone(name):
    value = colours()[name]
    if value.startswith("rgba("):  # the style sheet understands this form, QColor doesn't: it would silently be black
        return QColor(*(int(n) for n in value[5:-1].split(",")))
    return QColor(value)


def font(size=BODY_SIZE, weight=QFont.Normal):
    f = QFont()
    f.setFamilies(["Segoe UI Variable", "Segoe UI", "Nirmala UI"])
    f.setPointSize(size); f.setWeight(weight)
    return f


def style():
    palette = {}
    for name in colours():
        colour = tone(name)
        palette[name] = colour.name() if colour.alpha() == 255 else "rgba({}, {}, {}, {})".format(*colour.getRgb())
    return STYLE.format(**palette, title_size=TITLE_SIZE, heading_size=HEADING_SIZE, body_size=BODY_SIZE,
                        hint_size=HINT_SIZE, card_radius=CARD_RADIUS, control_radius=CONTROL_RADIUS,
                        small_radius=SMALL_RADIUS, capsule_radius=capsule_radius(32),
                        s4=SPACE_4, s8=SPACE_8, s12=SPACE_12, s16=SPACE_16, s24=SPACE_24)


def capsule_radius(height):
    return height / 2


STYLE = """
QWidget {{ color: {ink}; font-size: {body_size}pt; }}
QDialog {{ background: {base}; }}
QWidget#side, QFrame#card {{
    border: 1px solid {rim}; border-radius: {card_radius}px; background: {card};
}}
QWidget#side {{ background: {side}; }}
QLabel#brand, QLabel#head, QLabel#number {{ font-size: {heading_size}pt; font-weight: 600; }}
QLabel#brand {{ padding: 0 {s8}px {s8}px; }}
QLabel#title {{ font-size: {title_size}pt; font-weight: 700; }}
QLabel#hint {{ color: {soft}; font-size: {hint_size}pt; }}
QFrame[separator="true"] {{ background: {line}; border: 0; }}
QPushButton {{
    background: {quiet}; border: 2px solid transparent;
    border-radius: {control_radius}px; min-height: {s24}px; padding: {s4}px {s8}px;
    text-align: left;
}}
QPushButton[painted="true"] {{ background: transparent; }}
QPushButton#main, QPushButton#stop {{ color: {on_fill}; font-weight: 600; padding: {s4}px {s12}px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed {{ background: {down}; }}
QPushButton[painted="true"]:enabled:hover, QPushButton[painted="true"]:enabled:pressed {{ background: transparent; }}
QPushButton#nav {{ padding: 0 {s8}px; }}
QKeySequenceEdit QLineEdit {{ border-radius: {control_radius}px; }}
QPushButton#nav:checked {{ color: {link}; font-weight: 600; }}
QFrame#segments {{ border: 0; }}
QPushButton#choice:checked, QPushButton#seg:checked {{ border-color: {line}; font-weight: 600; }}
QPushButton#chip {{ color: {soft}; border-radius: {capsule_radius}px; }}
QPushButton[insights="true"] {{ color: {link}; }}
QPushButton:enabled:focus {{ border-color: {ring}; }}
QPushButton#main:enabled:focus, QPushButton#stop:enabled:focus,
QPushButton#seg:enabled:focus, QPushButton#choice:enabled:focus {{ border-color: {ring}; }}
QPushButton:disabled, QPushButton#main:disabled, QPushButton#stop:disabled {{
    color: {muted}; background: {quiet}; border-color: transparent;
}}
QLabel#key {{
    background: {quiet}; border: 1px solid {line}; border-radius: {small_radius}px;
    padding: {s4}px {s8}px; font-size: {hint_size}pt; font-weight: 600;
}}
QPushButton#setting {{ min-height: 56px; max-height: 56px; padding: 0; border: 0; }}
QProgressBar {{ background: {quiet}; border: 1px solid {line}; border-radius: {small_radius}px; min-height: {s12}px; max-height: {s12}px; }}
QProgressBar::chunk {{ background: {accent}; border-radius: {small_radius}px; }}
QComboBox, QPlainTextEdit, QLineEdit, QListWidget {{
    background: {field}; border: 1px solid {line}; border-radius: {control_radius}px; padding: {s4}px {s8}px;
    selection-background-color: {selected}; selection-color: {ink}; placeholder-text-color: {soft};
}}
QComboBox:hover, QPlainTextEdit:hover, QLineEdit:hover, QListWidget:hover {{ border-color: {track}; }}
QComboBox:enabled:focus, QPlainTextEdit:enabled:focus, QLineEdit:enabled:focus, QListWidget:enabled:focus {{ border-color: {ring}; }}
QComboBox:disabled, QPlainTextEdit:disabled, QLineEdit:disabled, QListWidget:disabled {{ color: {muted}; background: {quiet}; border-color: {line}; }}
QComboBox::drop-down {{ border: 0; width: {s24}px; }}
QComboBox:on {{ background: {down}; }}
QComboBox QAbstractItemView {{ background: {field}; selection-background-color: {selected}; selection-color: {ink}; }}
QListWidget::item {{ padding: {s8}px; border-radius: {control_radius}px; }}
QListWidget::item:hover {{ background: {hover}; }}
QListWidget::item:selected {{ background: {selected}; color: {ink}; }}
QTabWidget::pane {{ border: 0; }}
QTabBar::tab {{ border: 2px solid transparent; padding: {s4}px {s8}px; background: {quiet}; color: {soft}; border-radius: {control_radius}px; }}
QTabBar::tab:hover {{ background: {hover}; }}
QTabBar::tab:selected {{ color: {ink}; background: {selected}; font-weight: 600; }}
QTabBar::tab:pressed {{ background: {down}; }}
QTabBar::tab:focus {{ border-color: {ring}; }}
QTabBar::tab:disabled {{ color: {muted}; }}
QScrollBar {{ background: transparent; margin: 0; border: 0; }}
QScrollBar:vertical {{ width: {s8}px; }} QScrollBar:horizontal {{ height: {s8}px; }}
QScrollBar::handle {{ background: {track}; border-radius: {s4}px; }}
QScrollBar::handle:hover {{ background: {soft}; }}
QScrollBar::handle:pressed {{ background: {ink}; }}
QScrollBar::handle:vertical {{ min-height: {s24}px; }}
QScrollBar::handle:horizontal {{ min-width: {s24}px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QMenu {{ background: {field}; border: 1px solid {line}; padding: {s4}px; border-radius: {control_radius}px; }}
QMenu::item {{ padding: {s4}px {s16}px {s4}px {s24}px; border-radius: {small_radius}px; }}
QMenu::item:selected {{ background: {selected}; color: {ink}; }}
QMenu::item:disabled {{ color: {muted}; }}
QMenu::separator {{ background: {line}; height: 1px; margin: {s4}px {s8}px; }}
"""


def label(text, name="", select=False):
    x = QLabel(text, objectName=name, wordWrap=True, alignment=Qt.AlignLeft | Qt.AlignVCenter)
    x.setTextFormat(Qt.PlainText)
    x.setMinimumWidth(0)
    if select:
        x.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return x


def fitted_text(painter, area, text, alignment):
    width = max(1, painter.fontMetrics().horizontalAdvance(text))
    scale = min(1., area.width() / width)
    painter.save()
    painter.translate(area.topLeft())
    painter.scale(scale, 1)
    painter.drawText(QRectF(0, 0, area.width() / scale, area.height()), alignment, text)
    painter.restore()


class Button(QPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.feedback = QVariantAnimation(self, startValue=0., endValue=0., duration=FEEDBACK_MS,
                                          easingCurve=QEasingCurve.OutCubic)
        self.feedback.valueChanged.connect(lambda _: self.update())
        self._ready_text = None
        self.setProperty("painted", True)
        self.pressed.connect(self.update)
        self.released.connect(self.update)

    def loading(self, message=None):
        if message:
            if self._ready_text is None:
                self._ready_text = self.text()
            self.setText(message)
            self.setEnabled(False)
        elif self._ready_text is not None:
            self.setText(self._ready_text)
            self._ready_text = None
            self.setEnabled(True)

    def _feedback(self, end):
        start = self.feedback.currentValue()
        if self.feedback.endValue() == end:
            return
        self.feedback.stop()
        self.feedback.setStartValue(start if self.isVisible() and win.animations_enabled() else end)
        self.feedback.setEndValue(end)
        self.feedback.start() if self.feedback.startValue() != end else self.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.isEnabled():
            self._feedback(1.)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._feedback(0.)

    def hideEvent(self, event):
        self._feedback(0.)
        self.feedback.stop()
        super().hideEvent(event)

    def surface(self):
        name = self.objectName()
        primary = name in ("main", "stop")
        if self.isDown():
            return tone("pressed" if primary else "down")
        rest = "fill" if primary else "selected" if self.isChecked() else None if name in ("nav", "setting", "choice") else "quiet"
        end = tone("fill_hover" if primary else "hover")
        start = tone(rest) if rest else tone("hover")
        if rest is None:
            start.setAlpha(0)
        amount = self.feedback.currentValue()
        return QColor.fromRgbF(*(a + (b - a) * amount for a, b in zip(start.getRgbF(), end.getRgbF())))

    def paint_surface(self, painter):
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.surface() if self.isEnabled() else tone("quiet"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = capsule_radius(rect.height()) if self.objectName() == "chip" else CONTROL_RADIUS
        painter.drawRoundedRect(rect, radius, radius)

    def minimumSizeHint(self):
        size = super().minimumSizeHint()
        size.setWidth(min(size.width(), SPACE_24 * 10))
        return size

    def paintEvent(self, event):
        painter = QPainter(self)
        if self.isEnabled():
            self.paint_surface(painter)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        content = self.style().subElementRect(QStyle.SE_PushButtonContents, option, self)
        reserved = 0
        if not option.icon.isNull():
            reserved += option.iconSize.width() + SPACE_4
        if self.menu():
            reserved += ICON_SIZE
        option.text = self.fontMetrics().elidedText(option.text, Qt.ElideRight, max(0, content.width() - reserved))
        self.style().drawControl(QStyle.CE_PushButton, option, painter, self)


class ChoiceButton(Button):
    def __init__(self, text, checked):
        super().__init__(text, objectName="choice", checkable=True, checked=checked)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setCursor(Qt.PointingHandCursor)
        self.heading_font = font(BODY_SIZE, QFont.DemiBold)
        self.detail_font = font(HINT_SIZE)

    def minimumSizeHint(self):
        return QSize(104, 48)

    def heightForWidth(self, width):
        return sum(QFontMetrics(f).boundingRect(QRect(0, 0, max(1, width - 2 * SPACE_8), 0),
                                                Qt.TextWordWrap, line).height()
                   for f, line in zip((self.heading_font, self.detail_font), self.text().split("\n"))) + SPACE_24

    def sizeHint(self):
        return QSize(160, self.heightForWidth(160))

    def paintEvent(self, _):
        p = QPainter(self)
        self.paint_surface(p)
        p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus() or self.isChecked():
            p.setBrush(Qt.NoBrush)
            p.setPen(tone("ring" if self.hasFocus() else "line"))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), CONTROL_RADIUS, CONTROL_RADIUS)
        area = self.rect().adjusted(SPACE_8, (self.height() - self.heightForWidth(self.width())) // 2 + SPACE_8, -SPACE_8, 0)
        for f, name, line in zip((self.heading_font, self.detail_font), ("ink", "soft"), self.text().split("\n")):
            p.setFont(f)
            p.setPen(tone(name if self.isEnabled() else "muted"))
            bounds = p.drawText(area, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, line)
            area.setTop(bounds.bottom() + SPACE_4)


class NavButton(Button):
    def paintEvent(self, _):
        p = QPainter(self)
        self.paint_surface(p)
        p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(tone("ring"))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), CONTROL_RADIUS, CONTROL_RADIUS)
        self.icon().paint(p, QRect(SPACE_8, (self.height() - TILE_SIZE) // 2, TILE_SIZE, TILE_SIZE))
        p.setFont(font(BODY_SIZE, QFont.DemiBold if self.isChecked() else QFont.Normal))
        p.setPen(tone(("link" if self.isChecked() else "ink") if self.isEnabled() else "muted"))
        fitted_text(p, QRectF(self.rect()).adjusted(40, 0, -8, 0), self.text(), Qt.AlignLeft | Qt.AlignVCenter)


def button(text, do, name="", tip=""):
    b = Button(text, objectName=name)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda _=False: do())
    if tip:
        b.setToolTip(tip)
    return b


class FlowLayout(QLayout):
    """Wraps its items to the next line when narrow."""

    def __init__(self, parent=None, spacing=SPACE_8):
        super().__init__(parent)
        self._items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(spacing)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            if not item.isEmpty():
                size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        return size + QSize(m.left() + m.right(), m.top() + m.bottom())

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        area = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x, y, line_h, sp = area.x(), area.y(), 0, self.spacing()
        lines, line = [], []
        for item in self._items:
            if item.isEmpty():
                continue
            s = item.sizeHint()
            s.setWidth(max(0, min(s.width(), area.width())))
            if line and x + s.width() > area.right() + 1:
                lines.append((y, line_h, line))
                x, y, line_h, line = area.x(), y + line_h + sp, 0, []
            line.append((x, item, s))
            x += s.width() + sp
            line_h = max(line_h, s.height())
        if line:
            lines.append((y, line_h, line))
        if not test_only:
            for ly, lh, items in lines:
                for ix, item, s in items:
                    item.setGeometry(QRect(QPoint(ix, ly + (lh - s.height()) // 2), s))
        return (lines[-1][0] + lines[-1][1] - rect.y() + m.bottom()) if lines else m.top() + m.bottom()


def flow(*things, spacing=SPACE_8):
    f = FlowLayout(spacing=spacing)
    for t in things:
        if t is not None:
            f.addWidget(t)
    return f


def row(*things):
    r = QHBoxLayout(); r.setSpacing(SPACE_8)
    for t in things:
        r.addStretch() if t is None else r.addLayout(t) if hasattr(t, "addWidget") else r.addWidget(t)
    return r


class Card(QFrame):
    def __init__(self, name):
        super().__init__(objectName=name)
        self.shadow = None
        self.feedback = QVariantAnimation(self, duration=FEEDBACK_MS)

    def shade(self, value):
        if self.shadow:
            self.shadow.setColor(tone("shadow"))
            self.shadow.setYOffset(SPACE_4)

    def highlight(self, value):
        self.shade(value)

    def enterEvent(self, event):
        super().enterEvent(event)

    def leaveEvent(self, event):
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)


def card(*things, name="card"):
    f = Card(name)
    box = QVBoxLayout(f); box.setContentsMargins(*(CARD_PADDING,) * 4); box.setSpacing(SPACE_8)
    previous = None
    for t in things:
        if isinstance(t, Switch) and isinstance(previous, Switch):
            box.addWidget(hairline())
        box.addLayout(t) if hasattr(t, "addWidget") else box.addWidget(t)
        previous = t
    return f


def glass_shadow(panel):
    shadow = QGraphicsDropShadowEffect(panel, blurRadius=26, xOffset=0, yOffset=4, color=tone("shadow"))
    panel.setGraphicsEffect(shadow)
    return shadow


def hairline():
    line = QFrame()
    line.setProperty("separator", True)
    line.setFixedHeight(1)
    return line


def segments(columns):
    frame = QFrame(objectName="segments")
    grid = QGridLayout(frame); grid.setContentsMargins(0, 0, 0, 0); grid.setSpacing(SPACE_8)
    for i in range(columns):
        grid.setColumnStretch(i, 1)
    return frame, grid


class Switch(QCheckBox):
    def __init__(self, text, checked=False):
        super().__init__(text, checked=checked)
        self.setCursor(Qt.PointingHandCursor)
        policy = QSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred); policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self._slide = QVariantAnimation(self, duration=120, easingCurve=QEasingCurve.OutCubic)
        self._slide.valueChanged.connect(lambda _: self.update())
        self.toggled.connect(self._toggle)

    def _toggle(self, on):
        start = self._slide.currentValue() if self._slide.state() == QVariantAnimation.Running else 1.0 - on
        self._slide.stop()
        if self.isVisible() and win.animations_enabled():
            self._slide.setStartValue(start); self._slide.setEndValue(float(on)); self._slide.start()
        self.update()

    def hideEvent(self, event):
        self._slide.stop()
        super().hideEvent(event)

    def minimumSizeHint(self):
        return QSize(80, 30)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 56, 30)

    def heightForWidth(self, width):
        rect = QRect(0, 0, max(1, width - 56), 0)
        return max(30, self.fontMetrics().boundingRect(rect, Qt.TextWordWrap | Qt.TextShowMnemonic, self.text()).height() + 8)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.isEnabled() and (self.underMouse() or self.isDown()):
            p.setPen(Qt.NoPen); p.setBrush(tone("down" if self.isDown() else "hover")); p.drawRoundedRect(rect, 9, 9)
        if self.hasFocus():
            p.setPen(tone("ring")); p.setBrush(Qt.NoBrush); p.drawRoundedRect(rect, 9, 9)
        on = float(self.isChecked())
        animating = self._slide.state() == QVariantAnimation.Running and self._slide.endValue() == on
        pos = self._slide.currentValue() if animating else on
        y = self.height() / 2
        p.setPen(Qt.NoPen); p.setBrush(tone("accent" if on and self.isEnabled() else "track")); p.drawRoundedRect(QRectF(SPACE_4, y - 10, 36, 20), capsule_radius(20), capsule_radius(20))
        p.setBrush(tone("thumb")); p.drawEllipse(QRectF(7 + 16 * pos, y - 8, 16, 16))
        p.setPen(tone("ink" if self.isEnabled() else "muted"))
        p.drawText(self.rect().adjusted(48, SPACE_4, -SPACE_8, -SPACE_4), Qt.AlignVCenter | Qt.TextWordWrap | Qt.TextShowMnemonic, self.text())


class SlideStack(QStackedWidget):
    def __init__(self):
        super().__init__()
        self.entering = None
        self.slide = QVariantAnimation(self, duration=165, easingCurve=QEasingCurve.OutCubic, startValue=0., endValue=1.)
        self.slide.valueChanged.connect(self.advance)
        self.slide.finished.connect(self.settle)
        self.currentChanged.connect(self.enter)

    def enter(self, _):
        self.settle()
        if self.isVisible() and self.currentWidget() and win.animations_enabled():
            self.entering = self.currentWidget()
            self.advance(0.)
            self.slide.start()

    def advance(self, value):
        if self.entering:
            self.entering.move(int(SPACE_8 * (1 - value)), 0)

    def settle(self):
        self.slide.stop()
        if self.entering:
            self.entering.move(0, 0)
            self.entering = None

    def resizeEvent(self, event):
        self.settle()
        super().resizeEvent(event)

    def hideEvent(self, event):
        self.settle()
        super().hideEvent(event)


def empty(box):
    while box.count():
        item = box.takeAt(0)
        if item.widget():
            item.widget().hide(); item.widget().deleteLater()
        elif item.layout():
            empty(item.layout())


class EmptyState(QWidget):
    def __init__(self, glyph, message, action, activate):
        super().__init__()
        self.icon = GlyphLabel(glyph, PAGE_ICONS[3])
        self.message = label(message, "hint")
        self.action = button(action, activate, "small")
        box = row(self.icon, self.message, self.action)
        box.setStretch(1, 1)
        box.setContentsMargins(0, 0, 0, 0)
        self.setLayout(box)


def copy(text, b=None):
    QGuiApplication.clipboard().setText(text)
    if b:
        old = b.text(); b.setText("Copied"); b.setEnabled(False)
        QTimer.singleShot(1200, b, lambda: (b.setText(old), b.setEnabled(True)))


class FocusScroll(QScrollArea):
    def __init__(self):
        super().__init__(widgetResizable=True, frameShape=QScrollArea.NoFrame,
                         horizontalScrollBarPolicy=Qt.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        QApplication.instance().focusChanged.connect(self.focus_changed)
        QGuiApplication.inputMethod().keyboardRectangleChanged.connect(self.keyboard_changed)

    def focus_changed(self, _, widget):
        if not self.isVisible() or not self.widget() or not widget or not self.widget().isAncestorOf(widget):
            return
        field = widget
        while field is not self.widget():
            if isinstance(field, (QPlainTextEdit, QLineEdit, QKeySequenceEdit, QComboBox)):
                QTimer.singleShot(0, field, lambda: self.reveal_field(field))
                return
            field = field.parentWidget()

    def keyboard_changed(self):
        keyboard = QGuiApplication.inputMethod().keyboardRectangle()
        margins = self.viewportMargins()
        covered = 0
        if self.isVisible() and keyboard.isValid() and self.window() is QApplication.activeWindow():
            viewport_top = self.viewport().mapTo(self.window(), QPoint()).y()
            uncovered = max(SPACE_24, int(keyboard.top()) - viewport_top)
            covered = max(0, self.viewport().height() + margins.bottom() - uncovered)
        if covered != margins.bottom():
            self.setViewportMargins(margins.left(), margins.top(), margins.right(), covered)
        self.focus_changed(None, QApplication.focusWidget())

    def reveal_field(self, field):
        if not self.isVisible() or not self.widget() or not self.widget().isAncestorOf(field):
            return
        focus = QApplication.focusWidget()
        if focus is not field and not (focus and field.isAncestorOf(focus)):
            return
        top = field.mapTo(self.widget(), QPoint()).y()
        height = self.viewport().height()
        bar = self.verticalScrollBar()
        if top < bar.value():
            bar.setValue(top - SPACE_4)
        elif top + field.height() + SPACE_8 > bar.value() + height:
            bar.setValue(min(top - SPACE_4, top + field.height() + SPACE_8 - height))


def scrolling_content():
    scroll = FocusScroll()
    inner = QWidget()
    scroll.setWidget(inner)
    return scroll, QVBoxLayout(inner)


def prompt(parent, title, text, field=None, confirm=False):
    dialog = QDialog(parent.window())
    dialog.setWindowTitle(title)
    dialog.setMaximumHeight(480)
    dialog.resize(440, 240)
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(*(PAGE_MARGIN,) * 4)
    outer.setSpacing(SPACE_8)
    scroll, content = scrolling_content()
    content.setContentsMargins(0, 0, SPACE_8, 0)
    content.setSpacing(SPACE_12)
    content.addWidget(label(text))
    if field is not None:
        content.addWidget(field)
    content.addStretch()
    ok = button("OK" if not confirm else "Yes", dialog.accept, "main")
    cancel = button("No" if confirm else "Cancel", dialog.reject) if confirm or field is not None else None
    outer.addWidget(scroll, 1)
    outer.addLayout(row(ok, cancel, None) if cancel else row(ok, None))
    if field is not None:
        edit = field.lineEdit() if isinstance(field, QComboBox) else field
        edit.returnPressed.connect(dialog.accept)
        edit.selectAll()
        field.setFocus()
    elif cancel:
        cancel.setDefault(True)
        cancel.setFocus()
    else:
        ok.setDefault(True)
    accepted = dialog.exec() == QDialog.Accepted
    result = field.currentText() if isinstance(field, QComboBox) else field.text() if field is not None else ""
    return (result, accepted) if field is not None else accepted


class Page(FocusScroll):
    def __init__(self, w, title, about):
        super().__init__()
        self.w, self.c, self.store = w, w.c, w.c.store
        inner = QWidget(objectName="page")
        self.setWidget(inner)
        inner.setAutoFillBackground(False)  # setWidget() switches it on: a grey block
        self.box = QVBoxLayout(inner)
        self.box.setContentsMargins(*(PAGE_MARGIN,) * 4)
        self.box.setSpacing(SPACE_16)
        self.title, self.about = label(title, "title"), label(about, "hint")
        self.heading = QVBoxLayout()
        self.heading.setSpacing(SPACE_4)
        self.heading.addWidget(self.title)
        self.heading.addWidget(self.about)
        self.box.addLayout(self.heading)
        self.toolbar = None

    def pin(self, layout, with_heading=False):
        self.toolbar = QWidget(self)
        header = QVBoxLayout(self.toolbar)
        header.setContentsMargins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN, SPACE_4)
        header.setSpacing(SPACE_4)
        if with_heading:
            self.box.removeItem(self.heading)
            self.heading.setParent(None)
            header.addLayout(self.heading)
        header.addLayout(layout)
        self.toolbar.installEventFilter(self)
        self.toolbar.show()
        self.fit_toolbar()

    def fit_toolbar(self):
        if self.toolbar:
            width = self.contentsRect().width()
            layout = self.toolbar.layout()
            height = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else layout.sizeHint().height()
            if self.viewportMargins().top() != height:
                self.setViewportMargins(0, height, 0, self.viewportMargins().bottom())
            self.toolbar.setGeometry(0, 0, width, height)
            self.toolbar.raise_()

    def eventFilter(self, watched, event):
        if watched is getattr(self, "toolbar", None) and event.type() == QEvent.LayoutRequest:
            self.fit_toolbar()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_toolbar()

    def fill(self):
        """Called when the page is shown and when something changed."""

    def combo(self, options, name):
        b = QComboBox()
        b.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); b.setMinimumContentsLength(10)
        for value, text in options.items():
            b.addItem(text, value)
        b.setCurrentIndex(list(options).index(self.store[name]) if self.store[name] in options else 0)
        b.currentIndexChanged.connect(lambda _: self.w.change(name, b.currentData()))
        b.wheelEvent = lambda e: e.ignore()  # scrolling the page must not change a setting
        return b

    def check(self, name, text):
        b = Switch(text, bool(self.store[name]))
        b.toggled.connect(lambda on: self.w.change(name, on))
        return b

    def choices(self, options, name):
        group = QButtonGroup(self)
        frame, grid = segments(len(options))
        for i, (value, text) in enumerate(options.items()):
            b = ChoiceButton(text, self.store[name] == value)
            group.addButton(b); grid.addWidget(b, 0, i)
            b.clicked.connect(lambda _=False, v=value: self.w.change(name, v))
        return frame


class TalkButton(Button):
    def __init__(self):
        super().__init__("Start talking", objectName="main")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(144, 112)
        self.listening = False
        self.pulse = QVariantAnimation(self, startValue=0., endValue=1., duration=FEEDBACK_MS, loopCount=1)
        self.pulse.valueChanged.connect(lambda _: self.update())

    def minimumSizeHint(self):
        return QSize(144, 112)

    sizeHint = minimumSizeHint

    def listen(self, on):
        self.listening = on
        moving = on and self.isVisible() and win.animations_enabled()
        if moving and self.pulse.state() != QVariantAnimation.Running:
            self.pulse.start()
        elif not moving:
            self.pulse.stop()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.listen(self.listening)

    def hideEvent(self, event):
        self.pulse.stop()
        super().hideEvent(event)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        center = QPointF(self.width() / 2, 44)
        radius = 32
        if self.listening:
            wave = .5 - .5 * cos(tau * self.pulse.currentValue()) if self.pulse.state() == QVariantAnimation.Running else .5
            ring = tone("accent")
            ring.setAlphaF(.55 - .30 * wave)
            p.setPen(QPen(ring, 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, radius + 3 + 6 * wave, radius + 3 + 6 * wave)
        p.setPen(Qt.NoPen)
        p.setBrush(self.surface() if self.isEnabled() else tone("quiet"))
        p.drawEllipse(center, radius, radius)
        if self.hasFocus():
            p.setPen(QPen(tone("ring"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(center, radius + 3, radius + 3)
        draw_glyph(p, QRectF(center.x() - 16, center.y() - 16, 32, 32),
                   GLYPHS["mic"], "on_fill" if self.isEnabled() else "muted", 32)

        p.setFont(font(BODY_SIZE, QFont.DemiBold))
        p.setPen(tone("ink" if self.isEnabled() else "muted"))
        fitted_text(p, QRectF(self.rect()).adjusted(4, 84, -4, -2), self.text(), Qt.AlignHCenter | Qt.AlignTop)


class Menu(QMenu):
    def __init__(self, parent):
        super().__init__(parent)
        self.feedback = QVariantAnimation(self, startValue=0., endValue=1., duration=FEEDBACK_MS)
        self.feedback.valueChanged.connect(lambda _: self.update())
        self.hovered.connect(self.highlight)

    def highlight(self, _):
        if self.isVisible() and win.animations_enabled():
            self.feedback.stop()
            self.feedback.start()

    def hideEvent(self, event):
        self.feedback.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        action = self.activeAction()
        if action and action.isEnabled() and self.feedback.state() == QVariantAnimation.Running:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            accent = tone("ring")
            accent.setAlphaF(.35 * (1 - self.feedback.currentValue()))
            p.setPen(QPen(accent, 1))
            p.drawRoundedRect(QRectF(self.actionGeometry(action)).adjusted(2, 1, -2, -1), SMALL_RADIUS, SMALL_RADIUS)


class Home(Page):
    SPEAK = {"auto": "Auto", "mr": "Marathi + English", "hi": "Hindi + English", "en": "English"}

    def __init__(self, w):
        super().__init__(w, "Dictate", "Double-tap your dictation key for hands-free in any app.")
        self.talk = TalkButton()
        self.talk.clicked.connect(self.start)
        self.try_ = QPlainTextEdit(placeholderText="Try saying “उद्या lab किती वाजता आहे?”"); self.try_.setFixedHeight(SPACE_24 * 3)
        self.speak = {}
        group = QButtonGroup(self)
        for mode, text in self.SPEAK.items():
            b = self.speak[mode] = button(text, lambda m=mode: w.mode.setCurrentIndex(w.mode.findData(m)), "seg", "The language you speak. A fixed one is faster than Auto."); b.setCheckable(True); group.addButton(b)
        practice = QVBoxLayout(); practice.setSpacing(SPACE_8)
        practice.addWidget(label("I speak", "head"))
        practice.addLayout(flow(*self.speak.values()))
        practice.addWidget(self.try_)
        self.box.removeItem(self.heading)
        self.heading.setParent(None)
        header = row(self.heading, self.talk)
        header.setStretch(0, 1)
        self.pin(header)
        self.box.addWidget(card(practice))
        self.mic = button("", lambda: w.go("Settings", "Speaking"), "chip", "Choose or test the microphone")
        self.drive = button("", self.open_drive, "chip", "Everything you say, in your own Google Drive")
        self.calls = button("", lambda: w.go("Meetings"), "chip", "What happens when a call starts")
        self.speech = button("", lambda: w.go("Settings", "Server and speed"), "chip", "Where your speech becomes text")
        for chip, glyph, colour in ((self.mic, "\ue720", PAGE_ICONS[0]),
                                    (self.drive, "\ue753", PAGE_ICONS[1]),
                                    (self.calls, "\ue717", PAGE_ICONS[5]),
                                    (self.speech, "\ue950", PAGE_ICONS[3])):
            chip.setIcon(glyph_icon(glyph, colour))
            chip.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.box.addLayout(flow(self.mic, self.speech, self.drive, self.calls))
        w.c.drive_changed.connect(lambda _: self.chips())
        insights = button("View Insights", lambda: w.go("Insights"))
        insights.setProperty("insights", True)
        self.box.addLayout(row(insights, None))
        self.find = QLineEdit(placeholderText="Search what you said", clearButtonEnabled=True); self.find.textChanged.connect(lambda _: self.history())
        self.list = QVBoxLayout(); self.list.setSpacing(SPACE_8)
        self.box.addLayout(row(label("What you said", "head"), self.find))
        self.box.addLayout(self.list)
        self.box.addStretch()
        self.limit, self.editing = 25, None
        self.retry_button = None
        w.c.changed.connect(self.state)

    def open_drive(self):
        DriveSetup(self).exec()

    def chips(self):
        mic = self.store["mic"] or "Windows default"
        self.mic.setText(mic if len(mic) < 24 else mic[:22] + "\u2026")
        self.speech.setText(self.c.speech_place())
        self.drive.setText("Google Drive: " + ("connected" if self.c.drive.connected else "connect"))
        self.calls.setText("Call notes: " + {"start": "automatic", "ask": "remind me"}.get(self.store["auto_meeting"], "off"))

    def to_notes(self, h, action):
        self.store.notes().insert(0, {"id": str(time.time_ns()), "time": time.strftime("%Y-%m-%d %H:%M"), "text": h["text"]}); self.store.keep_notes()
        action.setText("Saved"); action.setEnabled(False)

    def start(self):
        if self.c.phase in ("idle", "note"):
            self.try_.setFocus()
        if self.c.phase in ("idle", "note", "free"):
            self.c.keys.click()

    def state(self):
        self.speech.setText(self.c.speech_place())
        self.speak[self.store["mode"]].setChecked(True)
        if self.retry_button:
            self.retry_button.setVisible(self.c.can_retry())
        on = self.c.phase in ("free", "recording")
        text = "Stop and write it" if on else "Writing…" if self.c.phase == "working" else "Start talking"
        if self.talk.text() != text:
            self.talk.setText(text); self.talk.setObjectName("stop" if on else "main"); self.talk.style().unpolish(self.talk); self.talk.style().polish(self.talk)
        self.talk.setEnabled(self.c.phase != "working")
        if self.talk.listening != on:
            self.talk.listen(on)

    def fill(self):
        key = self.store["key"]
        self.about.setText(f"Hold {key} to dictate, or double-tap for hands-free.")
        self.talk.setToolTip("Press Esc to cancel dictation.")
        self.state(); self.chips()
        self.history()

    def history(self):
        self.retry_button = None
        empty(self.list)
        q, day = self.find.text().lower(), None
        found = [h for h in self.store.history if q in h["text"].lower()]
        if not found:
            if q:
                self.list.addWidget(EmptyState("\ue721", "Nothing found.", "Clear search", self.find.clear))
            elif self.store["keep_history"]:
                self.list.addWidget(label("Your dictations appear here. They stay on this PC.", "hint"))
            else:
                self.list.addWidget(label("History is switched off in Settings.", "hint"))
        for i, h in enumerate(found[:self.limit]):
            if i:
                self.list.addWidget(hairline())
            if h["time"][:10] != day:
                day = h["time"][:10]; self.list.addWidget(label(nice_day(day), "hint"))
            if self.editing is h:
                box = QPlainTextEdit(h["text"]); box.setFixedHeight(96)
                self.list.addWidget(box)
                self.list.addLayout(row(None, button("Cancel", lambda: self.correct(None), "small"), button("Save", lambda h=h, box=box: self.corrected(h, box), "small")))
                QTimer.singleShot(0, box, box.setFocus)
                continue
            b = Button("Copy", objectName="small"); b.setCursor(Qt.PointingHandCursor); b.clicked.connect(lambda _=False, b=b, t=h["text"]: copy(t, b))
            tools = [label(h["time"][11:], "hint"), b, button("Correct", lambda h=h: self.correct(h), "small", "Fix a word here and Lekhani learns it"), self.history_menu(h)]
            if h is self.store.history[0]:
                tools.append(self.try_again())
            self.list.addWidget(label(h["text"], select=True))
            self.list.addLayout(flow(*tools))
        if self.retry_button is None:
            self.list.addLayout(row(self.try_again(), None))
        if len(found) > self.limit:
            self.list.addWidget(button("Show more", self.more))

    def history_menu(self, entry):
        more = Button("More", objectName="small")
        more.setCursor(Qt.PointingHandCursor)
        menu = Menu(more)
        if entry.get("raw"):
            menu.addAction("Copy my exact words", lambda: copy(entry["raw"]))
        notes = menu.addAction("To notes")
        notes.triggered.connect(lambda: self.to_notes(entry, notes))
        menu.addAction("Delete", lambda: self.delete_entry(entry))
        more.setMenu(menu)
        return more

    def delete_entry(self, entry):
        self.store.drop(entry)
        self.history()
        self.find.setFocus()

    def try_again(self):
        self.retry_button = b = Button("Try again", objectName="small")
        b.setCursor(Qt.PointingHandCursor)
        menu = Menu(b)
        self.c.retry_choices(menu)
        b.setMenu(menu)
        b.setVisible(self.c.can_retry())
        return b

    def correct(self, h):
        self.editing = h; self.history()
        if h is None:
            self.find.setFocus()

    def corrected(self, h, box):
        self.editing, text = None, box.toPlainText().strip()
        if text:
            self.c.fix_entry(h, text)
        self.history()
        self.find.setFocus()

    def more(self):
        self.limit += 50; self.history()


def nice_day(text):
    day, today = datetime.date.fromisoformat(text), datetime.date.today()
    return {0: "Today", 1: "Yesterday"}.get((today - day).days, f"{day:%A, %d %B %Y}")


class DriveSetup(QDialog):
    """Connects Google Drive. The user signs in at Google, in their own browser."""
    STEPS = (("Make a project. Name it Lekhani and press Create.", "https://console.cloud.google.com/projectcreate"),
             ("Switch on the Google Drive API: press Enable.", "https://console.cloud.google.com/apis/library/drive.googleapis.com"),
             ("Press Get started. App name: Lekhani, your email, Audience: External.", "https://console.cloud.google.com/auth/overview"),
             ("Press Publish app. Otherwise Google signs you out every 7 days.", "https://console.cloud.google.com/auth/audience"),
             ("Press Create client, choose Desktop app, then Create and Download JSON.", "https://console.cloud.google.com/auth/clients"))

    def __init__(self, page):
        super().__init__(page.window(), objectName="page")
        self.setWindowTitle("Google Drive")
        self.setMinimumWidth(560)
        self.setMaximumHeight(480)
        self.resize(640, 440)
        self.c, self.stopped, self.offered = page.c, False, []
        self.connecting = False
        shell = QVBoxLayout(self)
        shell.setContentsMargins(*(PAGE_MARGIN,) * 4)
        shell.setSpacing(SPACE_8)
        self.head, self.note = label("", "title"), label("", "hint")
        shell.addWidget(self.head)
        scroll, box = scrolling_content()
        box.setContentsMargins(0, 0, SPACE_8, 0)
        box.setSpacing(SPACE_12)
        self.privacy = label("Lekhani only writes into its own Drive folder.", "hint")
        box.addWidget(self.note)
        box.addWidget(self.privacy)
        self.one, self.two = label("Install Google Drive", "head"), label("Sign in to Google", "head")
        self.installed = GlyphLabel(GLYPHS["check"])
        self.get = button("Get it from Google", lambda: QDesktopServices.openUrl(QUrl("https://www.google.com/drive/download/")))
        self.app = button("Open Google Drive", self.open_app, "main")
        self.accounts = QVBoxLayout()
        self.accounts.setSpacing(SPACE_8)
        first = row(self.installed, self.one, self.get)
        first.setStretch(1, 1)
        second = row(self.two, self.app)
        second.setStretch(0, 1)
        self.easy = card(first, second, label("Lekhani creates and connects to its own notes folder.", "hint"), self.accounts)
        box.addWidget(self.easy)
        lines = [row(label(f"{i}.  {text}"), button("Open", lambda u=url: QDesktopServices.openUrl(QUrl(u)), "small"))
                 for i, (text, url) in enumerate(self.STEPS, 1)]
        for line in lines:
            line.setStretch(0, 1)
        self.go = button("6.  Choose the file and sign in", self.sign_in)
        self.steps = card(label("Connect without Drive", "head"), *lines)
        box.addWidget(self.steps)
        self.steps.hide()
        self.other = flow(button("My Drive is in another folder", self.choose, "small"),
                          button("Without Google's app (harder)", self.long_way, "small"))
        self.others = QWidget()
        self.others.setLayout(self.other)
        self.other.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.others)
        box.addStretch()
        self.look_in = button("Open the folder", self.show_folder, "main")
        self.off = button("Disconnect", self.disconnect)
        self.on = button("Close", self.close)
        shell.addLayout(row(self.look_in, self.off, self.go, self.on, None))
        shell.addWidget(scroll, 1)
        page.c.drive_changed.connect(self.done_)
        self.finished.connect(self.gone)
        self.watch = QTimer(self, interval=2000, timeout=self.look)
        self.state()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.stopped and not self.c.drive.connected:
            self.watch.start()
            QTimer.singleShot(0, self, self.look)

    def hideEvent(self, event):
        self.watch.stop()
        super().hideEvent(event)

    def gone(self, _=0):
        self.stopped = True; self.watch.stop(); self.c.drive_changed.disconnect(self.done_)

    def state(self, problem=""):
        on = self.c.drive.connected
        self.head.setText("Google Drive connected" if on else "Connect Google Drive")
        self.note.setText(problem or ("Save dictations, notes and meetings in your Google Drive." if on else
                                      "Connect once to save notes and meetings to Google Drive."))
        self.privacy.setText("Lekhani only writes into its own Drive folder. Dictations use one document per day." if on else "Lekhani only writes into its own Drive folder.")
        installed = bool(drive.drive_app())
        self.one.setText("Google Drive installed" if installed else "Install Google Drive")
        self.installed.setVisible(installed)
        self.get.setVisible(not installed)
        self.app.setVisible(installed)
        self.easy.setVisible(not on)
        self.others.setVisible(not on)
        self.steps.setVisible(not on and not self.steps.isHidden())
        self.go.setVisible(not on and not self.steps.isHidden())
        self.off.setVisible(on)
        self.look_in.setVisible(on)
        if on:
            self.watch.stop()

    def look(self):
        """Has the Drive app appeared? Then connect at once; with more than one account the user picks."""
        if self.c.drive.connected or self.stopped or self.connecting or not self.isVisible():
            return
        found = drive.places()
        if len(found) == 1:
            return self.connect_folder(found[0])
        if self.get.isVisible() and drive.drive_app():
            self.state()
        if found != self.offered:
            self.offered = found; empty(self.accounts)
            for p in found:
                self.accounts.addWidget(button(f"Use {p}", lambda p=p: self.connect_folder(p)))

    def open_app(self):
        try:
            os.startfile(drive.drive_app())
            self.note.setText("Google Drive is opening. Sign in there; this window notices by itself.")
        except OSError:
            self.note.setText("Google Drive didn't open. Start it from the Start menu.")

    def choose(self):
        path = QFileDialog.getExistingDirectory(self, "Your Google Drive folder")
        if path:
            self.connect_folder(os.path.normpath(path))

    def connect_folder(self, path):
        self.connecting = True
        self.easy.setEnabled(False)
        self.others.setEnabled(False)
        self.note.setText("Connecting to Google Drive…")
        self.note.repaint()
        try:
            self.c.use_drive_app(path)
        except Exception as error:
            self.done_(str(error) or "Couldn't connect. Try again.")

    def long_way(self):
        self.steps.setVisible(self.steps.isHidden())
        self.go.setVisible(not self.steps.isHidden())

    def show_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.c.drive.folder) if self.c.drive.folder else QUrl("https://drive.google.com/drive/search?q=notes"))

    def sign_in(self):
        path = QFileDialog.getOpenFileName(self, "The JSON file from Google", os.path.join(os.path.expanduser("~"), "Downloads"), "JSON (*.json)")[0]
        if path:
            self.connecting = True
            self.go.loading("Connecting…")
            self.easy.setEnabled(False)
            self.others.setEnabled(False)
            self.watch.stop()
            self.note.setText("Sign in at Google in your browser and allow access. If Google says the app isn't verified, choose Advanced, then continue to the app name you set in Google Cloud.")
            try:
                self.c.connect_drive(path, lambda: self.stopped)
            except Exception as error:
                self.done_(str(error) or "Couldn't connect. Try again.")

    def done_(self, problem):
        self.connecting = False
        self.go.loading()
        self.easy.setEnabled(True)
        self.others.setEnabled(True)
        self.state(problem)
        if not self.c.drive.connected and self.isVisible():
            self.watch.start()

    def disconnect(self):
        self.watch.stop()  # or it would connect again at once
        self.off.setEnabled(False); self.c.drive.disconnect(); self.off.setEnabled(True)
        self.c.store["drive"] = False; self.c.drive_changed.emit(""); self.close()


class Meetings(Page):
    def __init__(self, w):
        super().__init__(w, "Meetings", "Transcribe calls and lectures into summaries and to-dos.")
        self.shown, self.filling = None, False
        self.go = button("Start taking notes", self.toggle, "main")
        self.pc = self.check("meeting_pc", "Also write down what the PC plays (the others in a call, a video)")
        self.status = label("", "hint")
        self.where = label("", "hint")
        extra = [self.check("telegram", "Send the notes to my Telegram when they are ready")] if w.c.engine.telegram else []
        self.to_drive = self.check("drive", "Save the notes in my Google Drive when they are ready")
        self.all_drive = self.check("drive_all", "Also save everything I dictate and my Notes page there, one document per day")
        self.setup = button("Connect Google Drive", self.drive)
        self.knows = self.check("learn_voice", "")
        self.knows.toggled.connect(lambda _: self.voice_state())
        self.no_voice = button("Delete my voice", self.forget_voice, "small", "Deletes what was learned and switches this off")
        extra.insert(0, row(self.knows, self.no_voice))
        extra.insert(0, row(label("When a call starts (Google Meet, Zoom, Teams and others):"), self.combo({"start": "Take notes by itself", "ask": "Remind me", "off": "Do nothing"}, "auto_meeting")))
        extra.append(row(label("Write summaries in"), self.combo(meeting.LANGUAGES, "summary_language"), None))
        extra.append(row(label("Write notes as"), self.combo({"meeting": "Meeting: decisions and to-do list", "lecture": "Lecture: key points, terms and questions"}, "notes_kind"), None))
        self.more = button("Options", self.options)
        set_glyph(self.more, "down")
        self.pin(row(self.go, self.more, None), with_heading=True)
        self.box.addWidget(label("Only text is saved, never the sound. Tell others you’re taking notes.", "hint"))
        self.box.addWidget(self.status)
        self.box.addLayout(row(self.setup, None))
        self.extra = card(self.pc, *extra, self.to_drive, self.all_drive, self.where,
                          flow(button("Choose folder", self.folder, "small"), button("No folder", lambda: self.folder(""), "small")))
        self.box.addWidget(self.extra); self.extra.hide()
        self.folder(self.store["copy_to"]); self.drive_state(); w.c.drive_changed.connect(lambda _: self.drive_state())
        self.list = QListWidget(wordWrap=True); self.list.setFixedWidth(SPACE_24 * 7); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.list.currentRowChanged.connect(self.pick)
        self.find = QLineEdit(placeholderText="Search in all meetings", clearButtonEnabled=True); self.find.textChanged.connect(lambda _: self.fill())
        self.inside = QComboBox(); self.inside.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); self.inside.setMinimumContentsLength(10); self.inside.currentIndexChanged.connect(lambda _: self.fill())
        self.top = QWidget(); line = row(self.inside, self.find); line.setContentsMargins(0, 0, 0, 0); line.setStretch(1, 1); self.top.setLayout(line); self.box.addWidget(self.top)
        self.all_question = QLineEdit(placeholderText="Ask across meetings"); self.all_question.returnPressed.connect(self.ask_all)
        self.all_ask = button("Ask", self.ask_all)
        self.all_reply = label("", select=True); self.all_reply.hide()
        self.passages = QPlainTextEdit(readOnly=True); self.passages.setMaximumHeight(120); self.passages.hide()
        self.sources = flow()
        ask_row = row(self.all_question, self.all_ask); ask_row.setStretch(0, 1)
        self.box.addWidget(card(ask_row, self.all_reply, self.passages, self.sources))
        self.name = QLineEdit(placeholderText="Title")
        self.summary, self.notes, self.text = QPlainTextEdit(), QPlainTextEdit(placeholderText="Type your own notes here, also during the meeting. The summary uses them."), QPlainTextEdit(readOnly=True)
        self.tabs = QTabWidget()
        for page, name in ((self.summary, "Summary"), (self.notes, "My notes"), (self.text, "Transcript")):
            page.setMinimumHeight(190); self.tabs.addTab(page, name)
        self.copy = Button("Copy all", objectName="small"); self.copy.clicked.connect(lambda: self.shown and copy(meeting.markdown(self.shown), self.copy))
        self.again = Button("Write the summary again in…", objectName="small")
        self.again.setCursor(Qt.PointingHandCursor)
        choices = Menu(self.again)
        for language in meeting.LANGUAGES:
            choices.addAction(language, lambda language=language: self.redo(language))
        choices.addAction("Use summary settings", lambda: self.redo())
        self.again.setMenu(choices)
        self.tools = [self.copy, button("Save as file", self.export, "small"), self.again, button("Delete", self.delete, "small")]
        if w.c.engine.telegram:
            self.tools.append(button("Send to Telegram", lambda: self.shown and self.c.telegram(self.shown), "small", "To your own chat with your bot"))
        self.tools.append(button("Save to Drive", lambda: self.shown and (self.c.to_drive(self.shown) if self.c.drive.connected else self.drive()), "small", "As a document in your Google Drive"))
        self.people = FlowLayout(); self.known = None
        self.question = QLineEdit(placeholderText="Ask: When is the practical submission?"); self.question.returnPressed.connect(self.ask)
        self.askb = button("Ask", self.ask); self.reply = label("", select=True); self.reply.hide()
        self.minutes = QComboBox()
        self.minutes.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.minutes.setMinimumContentsLength(8)
        for name, minutes in (("Last 5 minutes", 5), ("Last 15 minutes", 15), ("Everything", 0)):
            self.minutes.addItem(name, minutes)
        self.catch = button("What did I miss?", self.missed, "small")
        self.catch_row = QWidget(); self.catch_row.setLayout(flow(self.minutes, self.catch))
        self.catch_row.layout().setContentsMargins(0, 0, 0, 0); self.catch_row.hide()
        right = QVBoxLayout(); right.setSpacing(SPACE_8)
        right.addLayout(row(self.name, button("Folder", self.file, "", "Put this meeting into a folder"))); right.addLayout(self.people); right.addWidget(self.tabs, 1); right.addLayout(flow(*self.tools)); right.addLayout(row(self.question, self.askb)); right.addWidget(self.reply)
        right.insertWidget(right.count() - 1, self.catch_row)
        self.right = QWidget(); self.right.setLayout(right); right.setContentsMargins(0, 0, 0, 0)
        self.none = label("No meetings yet. Start taking notes for a call or lecture.", "hint")
        self.no_results = EmptyState("\ue721", "Nothing found.", "Clear search", self.clear_search)
        self.details = row(self.list, self.right)
        self.details.setStretch(1, 1)
        self.box.addLayout(self.details, 1)
        self.box.addWidget(self.none)
        self.box.addWidget(self.no_results)
        self.saver = QTimer(self, singleShot=True, interval=700, timeout=self.save)
        for x in (self.name, self.summary, self.notes):
            x.textChanged.connect(lambda *_: None if self.filling else self.edited())
        self.clock = QTimer(self, interval=1000, timeout=self.state)
        w.c.meeting_changed.connect(lambda: self.fill() if self.isVisible() else None)
        w.c.changed.connect(lambda: self.state() if self.isVisible() else None)
        w.c.answered.connect(self.answered)
        w.c.meetings_answered.connect(self.all_answered)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "details"):
            self.fit_details()

    def fit_details(self):
        narrow = self.viewport().width() < 168 + 2 * PAGE_MARGIN + SPACE_8 + self.right.minimumSizeHint().width()
        self.details.setDirection(QBoxLayout.TopToBottom if narrow else QBoxLayout.LeftToRight)
        self.list.setMinimumWidth(0 if narrow else 168)
        self.list.setMaximumWidth(16777215 if narrow else 168)
        self.list.setMaximumHeight(112 if narrow else 16777215)


    def showEvent(self, event):
        super().showEvent(event)
        self.state()

    def hideEvent(self, event):
        self.clock.stop()
        super().hideEvent(event)

    def options(self):
        on = not self.extra.isVisible()
        self.extra.setVisible(on)
        set_glyph(self.more, "up" if on else "down")

    def who(self):
        """A button for everybody who spoke; press it to give them their name."""
        d = self.shown
        done = d and not (self.c.meeting and self.c.meeting.data is d and self.c.meeting.state != "done")
        now = (d["id"], *meeting.speakers(d)) if done and d["lines"] else ()
        if now == self.known:
            return
        self.known = now
        empty(self.people)
        if now:
            self.people.addWidget(label("Who spoke:", "hint"))
            for p in now[1:9]:
                self.people.addWidget(button(p, lambda p=p: self.call(p), "small", "Press to give this person a name"))

    def call(self, old):
        said = next(l["text"] for l in self.shown["lines"] if l["who"] == old)
        field = QLineEdit("" if old.startswith(("Speaker ", "Others")) else old)
        new, ok = prompt(self, "Who is this?", f"{old} said: \"{said[:90]}{'…' if len(said) > 90 else ''}\"\n\nName:", field)
        if ok and meeting.rename(self.shown, old, new):
            self.c.save_meeting(self.shown); self.fill()

    def drive(self):
        DriveSetup(self).exec()

    def drive_state(self):
        on = self.c.drive.connected
        self.to_drive.setVisible(on); self.all_drive.setVisible(on); self.setup.setText("Google Drive settings" if on else "Connect Google Drive")
        self.all_drive.blockSignals(True); self.all_drive.setChecked(bool(self.store["drive_all"])); self.all_drive.blockSignals(False)
        self.to_drive.blockSignals(True); self.to_drive.setChecked(bool(self.store["drive"])); self.to_drive.blockSignals(False)

    def folder(self, path=None):
        """Where a copy of every finished meeting goes."""
        if path is None:
            path = QFileDialog.getExistingDirectory(self, "Save a copy of every meeting in", self.store["copy_to"])
            if not path:
                return
        if path != self.store["copy_to"]:
            self.w.change("copy_to", path)
        self.where.setText(f"A copy of every finished meeting goes to {path}" if path else "No extra copy in a folder.")

    def toggle(self):
        if self.c.meeting and self.c.meeting.state == "listening":
            self.c.stop_meeting()
        else:
            self.c.start_meeting(self.started)
        self.fill()

    def started(self, m):
        self.find.clear(); self.inside.setCurrentIndex(0)
        self.shown = m.data; self.tabs.setCurrentIndex(2)
        self.fill()

    def state(self):
        m = self.c.meeting
        on = bool(m and m.state == "listening")
        busy = {"finishing": "Writing down the last words…", "summing up": "Writing the summary. A long meeting takes a few minutes; you can go on working."}
        starting = self.c.meeting_starting
        waiting = bool(m and m.state in busy)
        self.go.setEnabled(not waiting and not starting)
        self.go.setText("Stop and summarise" if on else "Summarising…" if waiting else "Starting…" if starting else "Start taking notes")
        if on and self.isVisible():
            if not self.clock.isActive():
                self.clock.start()
        else:
            self.clock.stop()
        if self.go.objectName() != ("stop" if on else "main"):
            self.go.setObjectName("stop" if on else "main"); self.go.style().unpolish(self.go); self.go.style().polish(self.go)
        self.pc.setEnabled(not on)
        if m and on:
            sides = ["your microphone"] + (["the PC's sound"] if m.loop else [])
            text = f"Listening to {' and '.join(sides)}: {meeting.clock(time.time() - m.began)}. You can close this window and use other apps." + (f"  ({m.problem})" if m.problem else "")
        elif m and m.state in busy:
            text = busy[m.state]
        elif m and m.problem:
            text = f"Something went wrong ({m.problem}). What was written down is saved."
        else:
            text = {"start": "Starts by itself when a call starts.", "ask": "Reminds you when a call starts."}.get(self.store["auto_meeting"], "Press the button when a call starts.") + (f" {self.c.hot('meeting')} starts and stops it in any app." if self.c.hot("meeting") else "") + ("" if self.c.engine.editor else " Summaries need your server.")
        if self.status.text() != text:
            self.status.setText(text)

    def forget_voice(self):
        self.c.forget_voice()
        self.voice_state()

    def voice_state(self):
        v, on = self.c.my_voice, bool(self.store["learn_voice"])
        self.knows.blockSignals(True); self.knows.setChecked(on); self.knows.blockSignals(False)
        state = "" if not on else ": learned" if v.centre is not None else f": {min(v.heard, 4)} of 5 dictations so far"
        self.knows.setText("Know my voice, learned from my dictations and kept only on this PC" + state)
        self.no_voice.setVisible(on or v.heard > 0)

    def fill(self):
        self.state()
        self.voice_state()
        every, m = self.c.meetings(), self.c.meeting
        names = meeting.folders(every)
        if [self.inside.itemData(i) for i in range(self.inside.count())] != ["", *names]:
            now = self.inside.currentData() or ""
            self.inside.blockSignals(True); self.inside.clear(); self.inside.addItem("All meetings", "")
            for n in names:
                self.inside.addItem(n, n)
            self.inside.setCurrentIndex(max(0, self.inside.findData(now))); self.inside.blockSignals(False)
        self.top.setVisible(bool(every)); self.inside.setVisible(bool(names))
        all_ = self.listed()
        if not any(d is self.shown for d in all_):
            self.save_now()
            self.shown = all_[0] if all_ else None
            self.reply.hide()
        rows = [f"{d['title']}\n{nice_day(d['started'][:10])}, {d['started'][11:]} · {max(1, d['seconds'] // 60)} min" + (f"\n{d['folder']}" if d.get("folder") and not self.inside.currentData() else "") for d in all_]
        if rows != [self.list.item(i).text() for i in range(self.list.count())]:
            self.list.blockSignals(True); self.list.clear(); self.list.addItems(rows); self.list.blockSignals(False)
        self.list.blockSignals(True); self.list.setCurrentRow(all_.index(self.shown) if self.shown else -1); self.list.blockSignals(False)
        self.list.setVisible(bool(all_)); self.right.setVisible(bool(all_))
        self.none.setVisible(not every)
        self.no_results.setVisible(bool(every) and not all_)
        d = self.shown
        if not self.c.thinking:
            for control in (self.all_ask, self.again, self.askb, self.catch):
                control.loading()
        self.all_ask.setEnabled(not self.c.thinking)
        if not d:
            return
        self.filling = True
        for box, text in ((self.summary, d["summary"]), (self.notes, d["notes"]), (self.text, meeting.transcript(d))):
            if box.toPlainText() != text and not (box.hasFocus() and box is not self.text and self.saver.isActive()):
                bar = box.verticalScrollBar(); end = bar.value() >= bar.maximum() - 2; at = bar.value()
                box.setPlainText(text); bar.setValue(bar.maximum() if end and box is self.text else at)
        if self.name.text() != d["title"] and not self.saver.isActive():
            self.name.setText(d["title"])
        self.filling = False
        self.who()
        self.fit_details()
        running = bool(m and m.data is d and m.state != "done")
        self.catch_row.setVisible(running and m.state == "listening")
        self.catch.setEnabled(not self.c.thinking)
        self.summary.setPlaceholderText("The summary appears here after the meeting." if running else "No summary yet. Try writing it again.")
        self.again.setVisible(not running)
        for b in (self.again, self.askb):
            b.setEnabled(not running and not self.c.thinking)
        self.tools[3].setEnabled(not running and not self.c.thinking)
        self.again.setEnabled(self.again.isEnabled() and bool(self.c.engine.editor)); self.askb.setEnabled(self.askb.isEnabled() and bool(self.c.engine.editor))

    def listed(self):
        return meeting.search(self.c.meetings(), self.find.text(), self.inside.currentData() or "")

    def clear_search(self):
        self.inside.setCurrentIndex(0)
        self.find.clear()

    def file(self):
        """Into a folder that is there, a new one, or out of it with an empty name."""
        d = self.shown
        if not d:
            return
        names = meeting.folders(self.c.meetings())
        field = QComboBox(editable=True)
        field.addItems(["", *names])
        field.setCurrentIndex(names.index(d["folder"]) + 1 if d.get("folder") in names else 0)
        name, ok = prompt(self, "Folder", "Choose or type a folder name. Leave it blank to remove the folder.", field)
        if ok:
            name = " ".join(name.split())[:40]
            d["folder"] = next((n for n in names if n.lower() == name.lower()), name)
            self.c.save_meeting(d); self.fill()

    def pick(self, i):
        self.save_now()
        all_ = self.listed()
        if 0 <= i < len(all_):
            self.shown = all_[i]; self.reply.hide(); self.tabs.setCurrentIndex(0 if self.shown["summary"] else 2); self.fill()

    def edited(self):
        d = self.shown
        if d:
            d["title"], d["summary"], d["notes"] = self.name.text().strip() or d["title"], self.summary.toPlainText(), self.notes.toPlainText()
            self.saver.start()

    def save_now(self):
        if self.saver.isActive():
            self.saver.stop(); self.save()

    def save(self):
        if self.shown in self.c.meetings():
            self.c.save_meeting(self.shown)

    def redo(self, language=None):
        if self.shown and self.again.isEnabled():
            self.save_now()
            kind = self.shown.get("kind", "meeting") if language else self.store["notes_kind"]
            self.reply.setText("Writing the summary…"); self.reply.show()
            self.again.loading("Writing…")
            self.c.rewrite_meeting(self.shown, language or self.store["summary_language"], kind)
            self.fill()

    def ask(self):
        q = self.question.text().strip()
        if q and self.shown and self.askb.isEnabled():
            self.reply.setText("Reading the meeting…"); self.reply.show()
            self.askb.loading("Reading…")
            self.c.think(self.shown, q)
            self.fill()

    def ask_all(self):
        question = self.all_question.text().strip()
        if question and self.all_ask.isEnabled():
            self.all_answered("Looking through your meetings…", "", [])
            self.c.ask_all_meetings(question, self.inside.currentData() or "")
            self.all_ask.loading("Searching…")

    def all_answered(self, text, passages, sources):
        if not self.c.thinking:
            self.all_ask.loading()
        self.all_reply.setText(text); self.all_reply.show()
        self.passages.setPlainText(passages); self.passages.setVisible(bool(passages))
        empty(self.sources)
        for key, title, date in sources:
            self.sources.addWidget(button(f"{title} ({date})", lambda key=key: self.open_meeting(key), "small"))
        self.all_ask.setEnabled(not self.c.thinking)

    def open_meeting(self, key):
        d = next((d for d in self.c.meetings() if d["id"] == key), None)
        if d is not None:
            self.save_now()
            self.find.clear()
            if self.inside.currentData() and self.inside.currentData() != d.get("folder", ""):
                self.inside.setCurrentIndex(0)
            self.pick(self.listed().index(d))

    def missed(self):
        m = self.c.meeting
        if m and m.data is self.shown and m.state == "listening" and self.catch.isEnabled():
            self.reply.setText("Reading what was said…"); self.reply.show()
            self.catch.loading("Reading…")
            self.c.missed(self.minutes.currentData()); self.fill()

    def answered(self, d, text):
        if d is self.shown:
            if not text:
                self.save_now()
            self.reply.setText(text); self.reply.setVisible(bool(text))
        self.fill()

    def export(self):
        d = self.shown
        if d:
            path, _ = QFileDialog.getSaveFileName(self, "Save meeting", "".join(x for x in d["title"] if x.isalnum() or x in " -_").strip() + ".md", "Text (*.md *.txt)")
            if path:
                try:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(meeting.markdown(d))
                except OSError as e:
                    prompt(self, "Lekhani", f"Couldn't save it there: {e.strerror}")

    def delete(self):
        d = self.shown
        if d and prompt(self, "Delete this meeting?", f"\"{d['title']}\" with its transcript and notes is deleted for good.", confirm=True):
            self.saver.stop(); self.c.delete_meeting(d); self.shown = None; self.fill()


class Notes(Page):
    def __init__(self, w):
        super().__init__(w, "Notes", "Dictate or type notes that save as you go.")
        self.shown, self.filling = None, False
        self.find = QLineEdit(placeholderText="Search your notes", clearButtonEnabled=True); self.find.textChanged.connect(lambda _: self.fill())
        self.pin(row(button("New note", self.new, "main"), None), with_heading=True)
        self.box.addWidget(self.find)
        self.list = QListWidget(wordWrap=True); self.list.setFixedWidth(SPACE_24 * 7); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.list.currentRowChanged.connect(self.pick)
        self.text = QPlainTextEdit(placeholderText="Dictate or type a note."); self.text.setMinimumHeight(192)
        self.saver = QTimer(self, singleShot=True, interval=600, timeout=self.save)
        self.text.textChanged.connect(lambda: None if self.filling else self.edited())
        self.none = label("No notes yet.", "hint")
        self.no_results = EmptyState("\ue721", "Nothing found.", "Clear search", self.find.clear)
        self.box.addWidget(self.none)
        self.box.addWidget(self.no_results)
        self.box.addLayout(row(self.list, self.text), 1)
        b = Button("Copy"); b.setCursor(Qt.PointingHandCursor); b.clicked.connect(lambda: copy(self.text.toPlainText(), b))
        self.bin = button("Delete", self.delete)
        self.box.addWidget(label("The first line becomes the note title.", "hint"))
        self.box.addLayout(flow(button("Dictate", self.talk), b, *([button("Send to Telegram", lambda: self.text.toPlainText().strip() and self.c.telegram(text=self.text.toPlainText()))] if w.c.engine.telegram else []), button("Save to Drive", self.drive), self.bin))

    def found(self):
        q = self.find.text().lower()
        return [n for n in self.store.notes() if q in n["text"].lower()]

    @staticmethod
    def name(n):
        return (n["text"].strip().split("\n")[0][:60] or "New note") + f"\n{nice_day(n['time'][:10])}, {n['time'][11:]}"

    def fill(self):
        notes = self.found()
        if not any(n is self.shown for n in notes):
            self.save_now(); self.shown = notes[0] if notes else None
        self.list.blockSignals(True); self.list.clear(); self.list.addItems([self.name(n) for n in notes])
        self.list.setCurrentRow(next((i for i, n in enumerate(notes) if n is self.shown), -1)); self.list.blockSignals(False)
        self.list.setVisible(bool(notes)); self.bin.setEnabled(bool(self.shown))
        searching = bool(self.find.text())
        self.none.setVisible(not notes and not searching)
        self.no_results.setVisible(not notes and searching)
        text = self.shown["text"] if self.shown else ""
        if self.text.toPlainText() != text:
            self.filling = True; self.text.setPlainText(text); self.filling = False

    def pick(self, i):
        notes = self.found()
        if 0 <= i < len(notes):
            self.save_now(); self.shown = notes[i]; self.fill()

    def new(self):
        self.save_now()
        empty_ = next((n for n in self.store.notes() if not n["text"].strip()), None)
        if not empty_:
            empty_ = {"id": str(time.time_ns()), "time": time.strftime("%Y-%m-%d %H:%M"), "text": ""}; self.store.notes().insert(0, empty_)
        self.shown = empty_; self.find.clear(); self.fill(); self.text.setFocus()

    def edited(self):
        if not self.shown:  # typed into the empty page
            self.shown = {"id": str(time.time_ns()), "time": "", "text": ""}; self.store.notes().insert(0, self.shown)
        self.shown["text"], self.shown["time"] = self.text.toPlainText(), time.strftime("%Y-%m-%d %H:%M")
        self.saver.start()

    def save(self):
        self.store.notes().sort(key=lambda n: n["time"], reverse=True); self.store.keep_notes()
        self.fill()

    def save_now(self):
        if self.saver.isActive():
            self.saver.stop(); self.store.keep_notes()

    def delete(self):
        n = self.shown
        if n and (not n["text"].strip() or prompt(self, "Delete this note?", f"\"{self.name(n).splitlines()[0]}\" is deleted for good.", confirm=True)):
            self.saver.stop(); self.store.notes()[:] = [x for x in self.store.notes() if x is not n]; self.store.keep_notes(); self.shown = None; self.fill()

    def drive(self):
        if not self.c.drive.connected:
            DriveSetup(self).exec()
        elif self.text.toPlainText().strip():
            self.c.to_drive(text=self.text.toPlainText())

    def talk(self):
        self.text.setFocus()
        if self.c.phase in ("idle", "free"):
            self.c.keys.click()


def pair_text(before, after):
    arrow = GlyphLabel(GLYPHS["forward"])
    group = QWidget()
    line = row(label(before), arrow, label(after))
    line.setContentsMargins(0, 0, 0, 0)
    line.setStretch(0, 1)
    line.setStretch(2, 2)
    group.setLayout(line)
    return group


class Pairs(Page):
    """A list of rows you can add to and delete from."""

    def table(self, title, about, name, fields, add, primary=True):
        """fields: placeholder texts; one = plain words, two = pairs."""
        inputs = [QLineEdit(placeholderText=f) if i == 0 or name != "snippets" else QPlainTextEdit(placeholderText=f) for i, f in enumerate(fields)]
        rows = QVBoxLayout(); rows.setSpacing(SPACE_4)
        text = lambda x: (x.text() if isinstance(x, QLineEdit) else x.toPlainText()).strip()

        def save():
            got = [text(x) for x in inputs]
            if not all(got):
                inputs[got.index("")].setFocus()
                return
            new = got if len(got) > 1 else got[0]
            old = [x for x in self.store[name] if (x[0] if len(got) > 1 else x).lower() != got[0].lower()]
            self.store[name] = [new] + old
            for x in inputs:
                x.clear()
            inputs[0].setFocus(); show()

        def drop(x):
            self.store[name] = [y for y in self.store[name] if y != x]; show()

        def change(x):
            for box, value in zip(inputs, x if len(inputs) > 1 else [x]):
                box.setText(value) if isinstance(box, QLineEdit) else box.setPlainText(value)
            inputs[0].setFocus()

        def show():
            empty(rows)
            for i, x in enumerate(self.store[name]):
                if i:
                    rows.addWidget(hairline())
                entry = label(x) if len(inputs) == 1 else pair_text(x[0], x[1] if len(x[1]) < 160 else x[1][:160] + "…")
                line = row(entry, button("Edit", lambda x=x: change(x), "small"),
                           button("Delete", lambda x=x: drop(x), "small"))
                line.setStretch(0, 1)
                rows.addLayout(line)
            if not self.store[name]:
                rows.addWidget(label({"dictionary": "No custom words yet.", "snippets": "No snippets yet.",
                                      "corrections": "No corrections yet.", "leave_out": "No excluded words."}[name], "hint"))
        inputs[0].returnPressed.connect(lambda: save() if len(inputs) == 1 else inputs[1].setFocus())
        if len(inputs) > 1 and isinstance(inputs[1], QLineEdit):
            inputs[1].returnPressed.connect(save)
        b = button(add, save, "main" if primary else "")
        if primary:
            self.pin(row(b, None), with_heading=True)
        if name == "snippets":
            inputs[1].setFixedHeight(SPACE_24 * 4)
        self.box.addWidget(label(title, "head"))
        self.box.addWidget(label(about, "hint"))
        if primary:
            for field in inputs:
                self.box.addWidget(field)
        else:
            self.box.addLayout(row(*inputs, b))
        self.box.addLayout(rows)
        show()
        self.shows = getattr(self, "shows", []) + [show]


class Dictionary(Pairs):
    def __init__(self, w):
        super().__init__(w, "Dictionary", "Teach Lekhani your names and words.")
        self.table("Names and terms", "Spelled your way. Words that sound the same are replaced.", "dictionary", ["Sayali Kulkarni"], "Add")
        self.lessons = QVBoxLayout(); self.lessons.setSpacing(SPACE_4)
        self.box.addWidget(label("Learned from you", "head"))
        self.box.addWidget(card(self.check("learn", "Learn when I fix a word right after dictating"),
                                label("Lekhani looks at the text box it typed into for up to 90 seconds, on this PC only and never in password boxes.", "hint"),
                                self.check("screen_names", "Spell names the way they appear in the text I'm writing in"),
                                label("Read only on this PC and never saved.", "hint")))
        self.box.addLayout(self.lessons)
        self.table("Corrections", "For a word it keeps getting wrong.", "corrections", ["What it hears: say lee", "What to write: Sayali"], "Add", primary=False)
        self.table("Words to leave out", "Lekhani always leaves out these words. Add only words you never need.", "leave_out", ["yaani"], "Add", primary=False)
        self.box.addStretch(); self.fill()
        w.c.lesson.connect(self.fill)

    def fill(self):
        s = self.store
        empty(self.lessons)
        do = lambda f, *a: lambda: (f(*a), self.fill())
        for heard, written, n in s["noticed"][:12]:
            self.lessons.addLayout(row(pair_text(heard, written), label("Always?", "hint"), button("Yes, always", do(s.accept, heard, written), "small"), button("No", do(s.unlearn, [heard, written]), "small")))
        for pair in s["learned"][:30]:
            self.lessons.addLayout(row(pair_text(*pair), button("Undo", do(s.unlearn, pair), "small")))
        if not s["noticed"] and not s["learned"]:
            self.lessons.addWidget(label("Nothing yet. Fix a wrong word in the text, or press Correct on the Home page.", "hint"))
        for show in self.shows:
            show()


class Snippets(Pairs):
    def __init__(self, w):
        super().__init__(w, "Snippets", "Expand spoken phrases into addresses, messages or links.")
        self.table("Your snippets", "Choose a phrase you wouldn't say by accident.", "snippets", ["You say: my address", "It types: Flat 4, Sample Residency, Kothrud, Pune 411038"], "Add snippet")
        self.box.addStretch()


class Style_(Page):
    def __init__(self, w):
        super().__init__(w, "Style", "How your words look when they are typed.")
        self.box.addWidget(card(label("Hindi and Marathi letters", "head"), self.choices({False: "मला report पाठव\nDevanagari + English", True: "mala report pathav\nEnglish letters"}, "roman")))
        looks = {"": "As spoken\nI can't come today.", "formal": "Formal\nI cannot come today.", "light": "Casual\nI can't come today", "small": "Very casual\ni can't come today"}
        for kind, title, about in (("email", "In email", "Outlook, Gmail, Thunderbird, Yahoo Mail"), ("chat", "In chats", "WhatsApp, Telegram, Instagram, Discord, Messenger"),
                                   ("work", "At work", "Teams, Slack, Word, PowerPoint, Google Docs, LinkedIn, Notion"), ("other", "Everywhere else", "")):
            group = QButtonGroup(self)
            frame, grid = segments(2)
            for i, (value, text) in enumerate(looks.items()):
                x = ChoiceButton(text, self.store["styles"][kind] == value)
                group.addButton(x); grid.addWidget(x, i // 2, i % 2)
                x.clicked.connect(lambda _=False, k=kind, v=value: w.change("styles", {**self.store["styles"], k: v}))
            self.box.addWidget(card(label(title, "head"), *([label(about, "hint")] if about else []), frame))
        self.box.addWidget(label("Formal and casual change English wording only; in Hindi and Marathi they change the full stop. AI writing follows them in every language.", "hint"))
        self.apps = QVBoxLayout(); self.apps.setSpacing(SPACE_8)
        self.box.addWidget(card(label("Your apps", "head"), label("Apps you dictated into since Lekhani started. Choose what kind each one is.", "hint"), self.apps))
        checks = [self.check("clean", 'Leave out "uh", "um", "अं" and stuttered words; "2, actually 3" writes 3')]
        if w.c.engine.editor or self.store["only_here"]:
            checks.append(self.check("grammar", "Fix the grammar of English sentences (takes 1 to 4 seconds longer)"))
        self.box.addWidget(card(label("Clean-up", "head"), *checks, self.check("marks", 'Say "comma", "full stop", "question mark" or "new line" to write them'),
                                self.check("guess_names", "Correct misheard names from the meaning of the sentence"),
                                self.check("paragraphs", "Split long dictations into paragraphs (not in chats)"),
                                self.check("fit", "Fit into the sentence I'm in (spaces and capitals)"),
                                self.check("code", "In code editors: variable and file names")))
        self.box.addStretch()

    def fill(self):
        empty(self.apps)
        own = self.store["apps"]
        names = list(dict.fromkeys(self.c.recent + list(own)))
        for p in names:
            box = QComboBox(); box.wheelEvent = lambda e: e.ignore()
            box.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon); box.setMinimumContentsLength(10)
            for k, text in (("email", "Email"), ("chat", "Chat"), ("work", "Work"), ("other", "Everywhere else")):
                box.addItem(text, k)
            box.setCurrentIndex(win.KINDS.index(win.kind_of(p, "", own)))
            box.currentIndexChanged.connect(lambda _, p=p, box=box: self.w.change("apps", {**self.store["apps"], p: box.currentData()}))
            self.apps.addLayout(row(label({"winword.exe": "Word", "powerpnt.exe": "PowerPoint", "olk.exe": "Outlook", "ms-teams.exe": "Teams", "whatsapp.root.exe": "WhatsApp"}.get(p, p.removesuffix(".exe").capitalize())), None, box))
        if not names:
            self.apps.addWidget(label("Dictate into an app and it appears here.", "hint"))


class Rewrite(Page):
    def __init__(self, w):
        super().__init__(w, "AI writing", "")
        key = self.store["key"]
        self.try_ = QPlainTextEdit(placeholderText="Try saying “Write to Rahul that I’ll be ten minutes late for the lab.”"); self.try_.setMinimumHeight(110)
        self.name = QLineEdit(self.store["my_name"], placeholderText="Your name, to sign emails with (optional)"); self.name.editingFinished.connect(lambda: w.change("my_name", self.name.text().strip()))
        self.talk = button("Say what to write", self.start, "main"); w.c.changed.connect(self.state)
        self.how, self.how_edit = label("", "hint"), label("", "hint")
        self.pin(row(self.talk, None), with_heading=True)
        self.box.addWidget(label("Write something new", "head"))
        self.box.addWidget(self.how)
        self.box.addWidget(card(self.try_, self.name))
        self.box.addWidget(label("Change selected text", "head"))
        self.box.addWidget(self.how_edit)
        self.saver = QTimer(self, singleShot=True, interval=600, timeout=self.save); self.rows = []
        grid = QGridLayout(); grid.setSpacing(SPACE_12)
        for i, (name, order) in enumerate(self.store["rewrites"]):
            a, b = QLineEdit(name), QPlainTextEdit(order); b.setFixedHeight(84)
            for x in (a, b):
                x.textChanged.connect(lambda *_: self.saver.start())
            self.rows.append((a, b))
            key = label(f"Ctrl+Shift+Alt+{i + 1}" if i in w.c.keys.rewrites else f"Ctrl+Shift+Alt+{i + 1} is taken by another app", "hint")
            fields = QVBoxLayout(); fields.setSpacing(SPACE_8)
            fields.addWidget(key); fields.addWidget(a); fields.addWidget(b)
            grid.addLayout(fields, i // 2, i % 2)
        self.box.addWidget(card(label("Rewrite shortcuts", "head"), grid)); self.box.addStretch()

    def fill(self):
        on = bool(self.c.engine.editor)
        self.about.setText("Draft or revise text by voice in any app." if on else "AI writing is off in laptop-only mode." if self.store["only_here"] else "This needs your server.")
        self.state()
        write, change, key = self.c.hot("write"), self.c.hot("edit"), self.store["key"]
        self.how.setText((f"Click where the text should go, press {write}, say what you need, and tap {key}." if write else "Its shortcut is off (Settings). The button above works.")
                         + " An email takes about 10 seconds. Say \"email\" to get a subject and greeting; otherwise it writes a short message."
                         + (f" {write} is taken by another app: choose another one in Settings." if self.c.keys.taken.get("write") else ""))
        self.how_edit.setText(f"Select text, press {change}, say what to change, for example \"make this shorter\" or \"मराठीत कर\", and tap {key}." if change else "Its shortcut is off. Choose one in Settings.")

    def start(self):
        if self.c.phase == "idle":
            self.try_.setFocus(); self.c.compose()
        elif self.c.phase == "free":
            self.c.keys.click()

    def state(self):
        self.talk.setEnabled(bool(self.c.engine.editor) and self.c.phase != "working")
        text = "Stop and write it" if self.c.phase in ("free", "recording") else "Writing…" if self.c.phase == "working" else "Say what to write"
        if self.talk.text() != text:
            self.talk.setText(text); self.talk.setObjectName("stop" if text[0] == "S" and "Stop" in text else "main"); self.talk.style().unpolish(self.talk); self.talk.style().polish(self.talk)

    def save(self):
        self.store["rewrites"] = [[a.text().strip() or "Rewrite", b.toPlainText().strip()] for a, b in self.rows]


class Bars(QWidget):
    """Words per day, the last 14 days."""

    def __init__(self, store):
        super().__init__()
        self.store = store; self.setFixedHeight(170); self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setFont(font(HINT_SIZE))
        stats, today = self.store.days(), datetime.date.today()
        days = [today - datetime.timedelta(13 - i) for i in range(14)]
        words = [stats.get(str(d), [0, 0])[0] for d in days]
        step, top = self.width() / 14, max(words + [1])
        for i, (d, n) in enumerate(zip(days, words)):
            h = 118 * n / top
            p.setPen(Qt.NoPen); p.setBrush(tone("accent") if n else tone("line"))
            radius = min(3, max(h, 3) * .45, step * .27)
            p.drawRoundedRect(QRectF(i * step + step * .2, 142 - max(h, 3), step * .6, max(h, 3)), radius, radius)
            p.setPen(tone("soft")); p.drawText(QRectF(i * step, 146, step, SPACE_24), Qt.AlignCenter, f"{d.day}")
            if n:
                p.setPen(tone("ink")); fitted_text(p, QRectF(i * step, 142 - h - SPACE_24, step, SPACE_24), f"{n:,}", Qt.AlignCenter)


class Insights(Page):
    def __init__(self, w):
        super().__init__(w, "Insights", "See your dictation activity on this PC.")
        self.grid = QGridLayout(); self.grid.setSpacing(SPACE_16); self.box.addLayout(self.grid)
        self.bars = Bars(self.store)
        self.box.addWidget(label("Words per day", "head"))
        self.box.addWidget(label("Last 14 days. Time saved is estimated at 40 typed words per minute.", "hint"))
        self.box.addWidget(self.bars)
        self.box.addStretch()

    def fill(self):
        empty(self.grid)
        for i, (n, what) in enumerate(self.store.numbers()):
            stat = QVBoxLayout(); stat.setSpacing(SPACE_4)
            stat.addWidget(label(n, "number")); stat.addWidget(label(what, "hint"))
            self.grid.addLayout(stat, i // 3, i % 3)
        self.bars.update()


class SettingsRow(Button):
    def __init__(self, name, detail, glyph, colour):
        super().__init__(name)
        self.detail = detail
        self.setAccessibleDescription(detail)
        self.setCursor(Qt.PointingHandCursor)
        self.setIcon(glyph_icon(glyph, colour))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setObjectName("setting")

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
            event.accept()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _):
        p = QPainter(self)
        self.paint_surface(p)
        p.setRenderHint(QPainter.Antialiasing)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(tone("ring"), 2))
            p.drawRoundedRect(QRectF(self.rect()).adjusted(2, 2, -2, -2), CONTROL_RADIUS, CONTROL_RADIUS)
        self.icon().paint(p, QRect(SPACE_8, (self.height() - TILE_SIZE) // 2, TILE_SIZE, TILE_SIZE))
        left = SPACE_8 * 2 + TILE_SIZE
        width = max(1, self.width() - left - SPACE_24)
        p.setPen(tone("ink" if self.isEnabled() else "muted"))
        p.setFont(font(BODY_SIZE, QFont.DemiBold))
        fitted_text(p, QRectF(left, SPACE_4, width, SPACE_24), self.text(), Qt.AlignLeft | Qt.AlignVCenter)
        p.setPen(tone("soft" if self.isEnabled() else "muted"))
        p.setFont(font(HINT_SIZE))
        fitted_text(p, QRectF(left, SPACE_4 + SPACE_24, width, SPACE_16 + SPACE_4), self.detail, Qt.AlignLeft | Qt.AlignVCenter)
        draw_glyph(p, QRectF(self.width() - SPACE_24, (self.height() - ICON_SIZE) / 2, ICON_SIZE, ICON_SIZE),
                   "\ue76c")



class Settings(SlideStack):
    def __init__(self, w, modes):
        super().__init__()
        self.w, self.c, self.store = w, w.c, w.c.store
        c = self.c
        self.index = Page(w, "Settings", "Choose how Lekhani works.")
        self.index.box.setSpacing(SPACE_8)
        self.addWidget(self.index)
        self.groups, self.rows = OrderedDict(), {}
        self.list = card(); self.list.layout().setContentsMargins(*(SPACE_4,) * 4)
        self.list.layout().setSpacing(SPACE_4)
        self.index.box.addWidget(self.list)
        speaking = self.add_group("Speaking", "Language, microphone and live words", "\ue720", 0)
        server = self.add_group("Server and speed", "Speech processing and memory", "\ue950", 3)
        appearance = self.add_group("Look", "Light, dark or automatic", "\ue790", 5)
        startup = self.add_group("Pill and startup", "Pill, beeps and starting with Windows", "\ue7e8", 4)
        self.extra = self.add_group("Shortcuts", "Dictation key and keyboard shortcuts", "\ue765", 6)
        self.more = self.rows["Shortcuts"]
        destinations = self.add_group("Meetings and Drive", "Where your words are saved", "\ue753", 1)
        data = self.add_group("Data and history", "Privacy, dictation history and backup", "\ue8b7", 2)
        info = self.add_group("About", "First-time guide and credits", "\ue946", 8)
        self.index.box.addStretch()

        form = QFormLayout(); form.setVerticalSpacing(SPACE_8); form.setHorizontalSpacing(SPACE_16)
        form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.mode = speaking.combo(modes, "mode"); form.addRow("I speak", self.mode)
        self.mic = speaking.combo({"": "Windows default"}, "mic")
        self.mic_list = None
        self.testb = button("Test", self.test); r = row(self.mic, self.testb); r.setStretch(0, 1); form.addRow("Microphone", r)
        self.meter = QProgressBar(textVisible=False, maximum=100); self.heard = label("", "hint"); self.meter.hide(); self.heard.hide()
        self.loud.connect(self.louder, Qt.QueuedConnection)  # comes from the microphone's thread
        self.trying, self.end = None, QTimer(self, singleShot=True, interval=5000, timeout=self.tested)
        self.test_started.connect(self.testing)
        self.test_stopped.connect(self.test_result)
        c.inputs_changed.connect(self.microphones)
        c.meeting_changed.connect(self.microphones)
        c.changed.connect(self.microphones)
        self.microphones()
        speaking.box.addWidget(card(label("Pick your language instead of Auto for faster results and fewer mix-ups between Hindi and Marathi.", "hint"), form, self.meter, self.heard,
                                    speaking.check("live", "Show words while I speak (double tap: at the cursor, hold: in the pill)"),
                                    speaking.check("say_enter", 'Say "press enter" at the end to press Enter (sends chat messages)'),
                                    speaking.check("quiet", "Mute other sound while I dictate")))
        self.place = label("", "hint")
        remote = getattr(c.engine, "links", (c.engine.remote,))[0]
        processing = [server.choices({False: "My server, else this laptop\nMost accurate; works offline too", True: "Only this laptop\nNothing goes to the server"}, "only_here")] if remote else []
        server.box.addWidget(label("Speech processing", "head"))
        for choice in processing:
            server.box.addWidget(card(choice))
        server.box.addWidget(self.place)
        memory = QFormLayout(); memory.setHorizontalSpacing(SPACE_16); memory.setVerticalSpacing(SPACE_8)
        memory.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.idle = server.combo({1: "after 1 minute", 5: "after 5 minutes", 30: "after 30 minutes", 0: "never"}, "idle_minutes")
        memory.addRow("Free up memory", self.idle)
        server.box.addLayout(memory)
        appearance.box.addWidget(card(appearance.choices({"": "Automatic\nLike Windows", "light": "Light\nWhite pages", "dark": "Dark\nEasier at night"}, "theme")))
        login = Switch("Start with Windows", win.starts_with_windows()); login.toggled.connect(win.start_with_windows)
        startup.box.addWidget(card(login, startup.check("show_pill", "Keep the pill on screen when it isn't in use (drag it to move it)"),
                                   startup.check("sounds", "Beep when listening starts and stops")))

        key_form = QFormLayout()
        key_form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        key_form.setHorizontalSpacing(SPACE_16)
        key_form.setVerticalSpacing(SPACE_8)
        key_cur = self.store["key"]
        key_opts = {k: k for k in win.KEYS}
        if key_cur and win.key_code(key_cur) is not None and key_cur not in key_opts:
            key_opts[key_cur] = key_cur
        self.key = self.extra.combo(key_opts, "key")
        self.key.currentIndexChanged.connect(lambda _: self.fill()); key_form.addRow("Dictation key", self.key)
        self.key_edits, self.keys_error = [], ""
        self.keys = QGridLayout(); self.keys.setHorizontalSpacing(SPACE_16); self.keys.setVerticalSpacing(SPACE_8); self.keys.setColumnStretch(1, 1)
        self.keys_hint = label("", "hint"); self.keys_hint.hide(); c.changed.connect(self.keys_state)
        self.extra.box.addWidget(card(key_form, self.keys, self.keys_hint))

        self.drive_text = label("", "hint")
        destinations.box.addWidget(card(label("Storage", "head"), self.drive_text,
                                        flow(button("Google Drive", lambda: DriveSetup(self).exec()),
                                             button("Meetings", lambda: w.go("Meetings")))))
        c.drive_changed.connect(lambda _: self.fill())
        self.keep = Switch("Keep my dictations on this PC", self.store["keep_history"]); self.keep.toggled.connect(self.keeping)
        clear = button("Delete all history", self.forget); self.private = label("", "hint")
        data.box.addWidget(card(label("Privacy", "head"), self.private, self.keep, row(clear, None)))
        self.save_backup_button = button("Save a backup", self.save_backup)
        self.load_backup_button = button("Load a backup", self.load_backup)
        self.backup_done.connect(self.backup_finished)
        data.box.addWidget(card(label("Backup", "head"), label("Saves your settings, dictionary, corrections, snippets, rewrites and app styles to a file. Does not include dictations, notes, meetings, server or Drive data.", "hint"), row(self.save_backup_button, self.load_backup_button, None)))
        info.box.addLayout(row(button("Show the guide", self.w.show_guide), None))
        about = (["Built with Indic-Transcribe-Flex from Bodhan AI / AI4Bharat (Indic Open Model License v1.0). Base model: Canary-1B-v2 by NVIDIA (CC-BY-4.0). Grammar, rewriting and summaries: Gemma 4 E2B by Google (Apache License 2.0), run by llama.cpp (MIT License)."] if getattr(c.engine, "links", (c.engine.remote,))[0] else [])
        for credit in about + ["Speech models on this PC: Shruti Hindi and Shruti Marathi by Udgam Labs, built on Cactus Whistle (Apache License 2.0). The idea follows SayPill by Universal Everything GmbH (PolyForm Shield License 1.0.0)."]:
            info.box.addWidget(label(credit, "hint"))
        for page in self.groups.values():
            page.box.addStretch()
        QApplication.instance().installEventFilter(self)

    def add_group(self, name, detail, glyph, icon):
        page = self.groups[name] = Page(self.w, name, "")
        page.about.hide()
        page.back_button = button("Back", self.back)
        set_glyph(page.back_button, "back")
        page.box.removeItem(page.heading)
        page.heading.setParent(None)
        page.pin(row(page.back_button, page.heading, None))
        self.addWidget(page)
        entry = self.rows[name] = SettingsRow(name, detail, glyph, PAGE_ICONS[icon])
        entry.clicked.connect(lambda: self.open(name))
        if len(self.rows) > 1:
            self.list.layout().addWidget(hairline())
        self.list.layout().addWidget(entry)
        return page

    def open(self, group_name):
        page = self.groups[group_name]
        self.setCurrentWidget(page)
        page.verticalScrollBar().setValue(0)
        page.back_button.setFocus(Qt.OtherFocusReason)

    def reveal(self, widget):
        for name, page in self.groups.items():
            if page.isAncestorOf(widget):
                self.open(name)
                page.ensureWidgetVisible(widget)
                return

    def show_list(self):
        self.setCurrentWidget(self.index)
        self.index.verticalScrollBar().setValue(0)

    def back(self):
        previous = self.currentWidget()
        self.show_list()
        if previous is not self.index:
            entry = self.rows[previous.title.text()]
            self.index.ensureWidgetVisible(entry)
            entry.setFocus(Qt.OtherFocusReason)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in (QEvent.KeyPress, QEvent.MouseButtonRelease):
            return super().eventFilter(watched, event)
        page = self.currentWidget()
        if (page is not self.index and self.isVisible() and isinstance(watched, QWidget)
                and (watched is page or page.isAncestorOf(watched))
                and not QApplication.activePopupWidget()):
            focus = QApplication.focusWidget()
            if kind == QEvent.KeyPress:
                if event.key() == Qt.Key_Escape or (event.key() == Qt.Key_Backspace and
                        not isinstance(focus, (QLineEdit, QPlainTextEdit, QKeySequenceEdit))):
                    self.back()
                    return True
            elif event.button() == Qt.BackButton:
                self.back()
                return True
        return super().eventFilter(watched, event)

    loud, test_started, test_stopped = Signal(float), Signal(object), Signal(object)
    backup_done = Signal(object, object, str)

    def microphones(self):
        if self.trying and not self.trying.stream:
            self.tested()
        selected = self.store["mic"]
        meeting = self.c.meeting
        recorders = (self.c.session and self.c.session["recorder"], self.trying,
                     meeting.recorder if meeting and meeting.state == "listening" else None)
        active = tuple(dict.fromkeys(r.name for r in recorders if r and r.stream))
        names = tuple(dict.fromkeys(n for n in (*self.c.inputs.names, selected, *active) if n))
        state = names, active, selected
        if state != self.mic_list:
            self.mic_list = state
            with QSignalBlocker(self.mic):
                self.mic.clear()
                self.mic.addItem("Windows default", "")
                for name in names:
                    self.mic.addItem(name + (" (in use)" if name in active else ""), name)
                self.mic.setCurrentIndex(self.mic.findData(selected))

    def louder(self, v):
        if self.trying:
            self.meter.setValue(int(v * 100))

    def fill(self):
        key = self.store["key"]
        server = bool(getattr(self.c.engine, "links", (self.c.engine.remote,))[0]) and not self.store["only_here"]  # the engine itself changes a moment later
        self.place.setText("Without internet Lekhani switches to this laptop by itself. Then dictation, notes and voices work, but not AI writing, grammar and summaries." if server else
                           "Dictation, meeting transcripts and voices work without internet. AI writing, grammar and summaries need your server, so they are off.")
        self.private.setText("Your voice goes encrypted to your own server, which turns it into text and stores nothing. English text, text you rewrite and meeting transcripts also go there. Without internet, this PC does the speech part. Sound is dropped as soon as it is text."
                             if server else "Your voice is turned into text on this PC and sent nowhere. " + ("The last 20 recordings stay here, encrypted, for up to 7 days." if self.store["keep_history"] else "Sound is dropped as soon as it is text."))
        self.drive_text.setText("On this PC and in your notes folder in Google Drive." if self.c.drive.connected else "On this PC. Google Drive isn't connected.")
        self.keys_state()
        if any(e.hasFocus() for e in self.key_edits):
            return
        self.key_edits = []
        empty(self.keys)
        rows = ((f"Hold {key}", "Dictate", None), (f"{key} twice", "Hands-free; tap once to stop", None), ("Esc", "Throw it away", None),
                ("", "Start or stop meeting notes", "meeting"), ("", "Say what you need, and it writes it", "write"),
                ("", "Change the selected text by voice", "edit"), ("", "Type the last dictation again", "again"),
                ("", "Switch the language I speak", "language"),
                ("Ctrl + Shift + Alt + 1 to 4", "Rewrite the selected text", None))
        for i, (k, what, action) in enumerate(rows):
            if action:
                cur = win.shortcut(self.store, action)
                edit = QKeySequenceEdit(QKeySequence(cur)); edit.setMaximumSequenceLength(1); edit.setClearButtonEnabled(True); edit.setFixedWidth(SPACE_24 * 6); edit.setToolTip("Click here and press the new keys. Empty: switched off")
                edit.editingFinished.connect(lambda a=action, e=edit: self.set_shortcut(a, e))
                self.key_edits.append(edit)
                self.keys.addWidget(edit, i, 0, Qt.AlignLeft)
                if cur != win.SHORTCUTS[action]:
                    self.keys.addWidget(button("Default", lambda a=action: self.reset_shortcut(a), "small", win.SHORTCUTS[action]), i, 2)
            else:
                cap = label(k, "key"); self.keys.addWidget(cap, i, 0)
            self.keys.addWidget(label(what), i, 1)

    def keys_state(self):
        taken = [win.shortcut(self.store, a) for a in win.SHORTCUTS if self.c.keys.taken.get(a)]
        hint = self.keys_error or ("Another app is already using: " + ", ".join(taken) + "." if taken else "")
        self.keys_hint.setText(hint); self.keys_hint.setVisible(bool(hint))

    def set_shortcut(self, action, edit):
        text = edit.keySequence().toString(QKeySequence.PortableText)
        old = win.shortcut(self.store, action)
        if text == old:
            return
        edit.clearFocus()
        parsed = win.parse_shortcut(text) if text else None
        if text and not parsed:
            edit.setKeySequence(QKeySequence(old))
            self.keys_error = "Use at least two of Ctrl, Alt, Shift plus A-Z, 0-9 or F1-F12 (no Win, and not Ctrl+Shift+Alt+1 to 4)."
            self.keys_hint.setText(self.keys_error); self.keys_hint.show()
            return
        if parsed and any(a != action and win.parse_shortcut(win.shortcut(self.store, a)) == parsed for a in win.SHORTCUTS):
            edit.setKeySequence(QKeySequence(old))
            self.keys_error = f"{text} is already used by another Lekhani shortcut."
            self.keys_hint.setText(self.keys_error); self.keys_hint.show()
            return
        self.keys_error = ""
        d = dict(self.store["shortcuts"]); d[action] = text
        self.w.change("shortcuts", d)
        QTimer.singleShot(0, self.fill)

    def reset_shortcut(self, action):
        self.keys_error = ""
        if any(a != action and win.shortcut(self.store, a) == win.SHORTCUTS[action] for a in win.SHORTCUTS):
            self.keys_error = f"{win.SHORTCUTS[action]} is already used by another Lekhani shortcut."
            return self.keys_state()
        d = dict(self.store["shortcuts"]); d.pop(action, None)
        self.w.change("shortcuts", d)
        QTimer.singleShot(0, self.fill)

    def test(self):
        """Listens for five seconds and shows how loud it is. The sound is dropped."""
        if self.trying:
            return self.tested()
        self.heard.show()
        if self.c.session:
            return self.heard.setText("Finish your dictation first.")
        self.testb.loading("Starting…")
        self.heard.setText("Starting the microphone…")
        try:
            self.c.opener.submit(self.c.test_microphone, self.loud.emit, self.test_started.emit)
        except RuntimeError:
            self.testing(None)

    def testing(self, r):
        self.testb.loading()
        if r is None:
            return self.heard.setText("The microphone didn't start. Check Windows Settings > Privacy > Microphone.")
        self.trying = r
        if not r.stream:
            return self.tested()
        self.meter.show()
        self.heard.setText("Say something now, as loud as you normally speak\u2026"); self.testb.setText("Stop"); self.end.start()
        self.microphones()

    def tested(self):
        r, self.trying = self.trying, None
        self.end.stop()
        self.testb.setText("Test")
        self.testb.loading("Checking…")
        self.meter.setValue(0)
        self.meter.hide()
        try:
            self.c.opener.submit(self._stop_test, r)
        except RuntimeError:
            self.test_result(None)

    def _stop_test(self, r):
        try:
            self.c.inputs.close(r)
            top = float(max(levels(r.take(True))))
        except Exception:
            top = None
        finally:
            if self.c.test_mic is r:
                self.c.test_mic = None
        self.test_stopped.emit(top)

    def test_result(self, top):
        self.testb.loading()
        if top is None:
            self.heard.setText("The microphone test failed. Try again.")
            return
        self.heard.setText("Good. I hear you well." if top > -42 else "I hear you, but quietly. Speak closer to the microphone, or raise its volume in Windows." if top > -60 else "I hear almost nothing. Choose another microphone, or check that it isn't muted.")
        self.microphones()

    def keeping(self, on):
        if not on and self.store.history and not prompt(self, "Stop keeping dictations?", "This also deletes all dictations saved on this PC, for good.", confirm=True):
            self.keep.blockSignals(True); self.keep.setChecked(True); self.keep.blockSignals(False)
            return
        self.w.change("keep_history", on)

    def forget(self):
        if prompt(self, "Delete all history?", "All saved dictations are deleted for good. Meetings and notes stay.", confirm=True):
            self.store.forget()

    def save_backup(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save a backup", "Lekhani backup.json", "JSON files (*.json)")
        if not path:
            return
        snapshot = deepcopy(self.store.backup())

        def write():
            with open(path, "w", encoding="utf-8") as file:
                json.dump(snapshot, file, ensure_ascii=False, indent=1)

        self.run_backup(self.save_backup_button, "Saving…", write)

    def load_backup(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load a backup", "", "JSON files (*.json)")
        if not path:
            return
        if not prompt(self, "Load a backup?", "Your settings will be replaced by the backup. Dictionary, corrections, snippets and leave-out lists will be merged.", confirm=True):
            return
        def read():
            with open(path, encoding="utf-8") as file:
                return json.load(file)

        self.run_backup(self.load_backup_button, "Loading…", read)

    def run_backup(self, control, message, work):
        control.loading(message)
        self.save_backup_button.setEnabled(False)
        self.load_backup_button.setEnabled(False)

        def run():
            result, error = None, ""
            try:
                result = work()
            except Exception as failure:
                error = str(failure) or type(failure).__name__
            self.backup_done.emit(control, result, error)

        try:
            threading.Thread(target=run, daemon=True, name="backup file").start()
        except RuntimeError as failure:
            self.backup_done.emit(control, None, str(failure))

    def backup_finished(self, control, result, error):
        control.loading()
        self.save_backup_button.setEnabled(True)
        self.load_backup_button.setEnabled(True)
        loading = control is self.load_backup_button
        title = "Couldn't load backup" if loading else "Couldn't save backup"
        if error:
            prompt(self, title, error)
        elif loading:
            try:
                restored = self.store.restore(result)
            except (OSError, ValueError) as failure:
                prompt(self, title, str(failure))
                return
            if not restored:
                prompt(self, title, "This file is not a valid Lekhani backup.")
                return
            prompt(self, "Backup loaded", "Restart Lekhani to see everything: right-click the pill, Quit Lekhani, then open it again.")


class Guide(QDialog):
    """Short 4-step first-time guide; never blocks the window."""

    def __init__(self, w):
        super().__init__(w, objectName="page")
        self.w, self.c, self.store = w, w.c, w.c.store
        self.setWindowTitle("Welcome to Lekhani")
        self.setMinimumWidth(480); self.setMaximumHeight(480); self.resize(540, 380)
        box = QVBoxLayout(self); box.setContentsMargins(SPACE_24, SPACE_24, SPACE_24, SPACE_24); box.setSpacing(SPACE_16)
        self.dots = [label("", "hint") for _ in range(4)]
        box.addLayout(row(*self.dots, None))
        self.pages = SlideStack(); box.addWidget(self.pages, 1)

        # 1. Language
        lang_group, lang_grid = QButtonGroup(self), QGridLayout(); lang_grid.setSpacing(SPACE_12)
        self.lang_buttons = {}
        for i, (mode, text) in enumerate(Home.SPEAK.items()):
            b = Button(text, objectName="choice", checkable=True, checked=self.store["mode"] == mode); b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=mode: w.mode.setCurrentIndex(w.mode.findData(m)))
            lang_group.addButton(b); lang_grid.addWidget(b, i // 2, i % 2); self.lang_buttons[mode] = b
        p1, l1 = scrolling_content(); l1.setContentsMargins(0, 0, SPACE_8, 0); l1.setSpacing(SPACE_12); l1.addWidget(label("Choose your language", "title"))
        t1 = label("You can change your language on Home.", "hint"); l1.addWidget(t1)
        l1.addWidget(card(lang_grid, name="card")); l1.addStretch(); self.pages.addWidget(p1)

        # 2. Try it
        key = self.store["key"]
        p2, l2 = scrolling_content(); l2.setContentsMargins(0, 0, SPACE_8, 0); l2.setSpacing(SPACE_12); l2.addWidget(label("Try dictation", "title"))
        t2 = label(f"Hold {key} while you speak.", "hint")
        l2.addWidget(t2)
        self.try_ = QPlainTextEdit(placeholderText="Try saying “कल का assignment जमा करना है।”"); self.try_.setMinimumHeight(110)
        l2.addWidget(self.try_)
        l2.addWidget(label(f"Tap {key} twice for hands-free dictation.", "hint"))
        l2.addStretch()
        self.pages.addWidget(p2)

        # 3. Calls and lectures
        p3, l3 = scrolling_content(); l3.setContentsMargins(0, 0, SPACE_8, 0); l3.setSpacing(SPACE_12); l3.addWidget(label("Calls and lectures", "title"))
        t3 = label("Lekhani transcribes calls and lectures and can summarise them.", "hint"); l3.addWidget(t3)
        l3.addWidget(label("Only text is saved, never the sound. Tell others you’re taking notes.", "hint"))
        call_group, call_row = QButtonGroup(self), QVBoxLayout(); call_row.setSpacing(SPACE_8)
        for value, text in (("start", "Start notes automatically"), ("ask", "Remind me when a call starts"), ("off", "Do nothing")):
            b = Button(text, objectName="choice", checkable=True, checked=self.store["auto_meeting"] == value); b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, v=value: w.change("auto_meeting", v))
            call_group.addButton(b); call_row.addWidget(b)
        l3.addWidget(card(call_row, name="card")); l3.addStretch(); self.pages.addWidget(p3)

        # 4. Done
        p4, l4 = scrolling_content(); l4.setContentsMargins(0, 0, SPACE_8, 0); l4.setSpacing(SPACE_12); l4.addWidget(label("You're all set", "title"))
        t4 = label("Use these shortcuts in any app.", "hint"); l4.addWidget(t4)
        sc = QVBoxLayout(); sc.setSpacing(SPACE_8)
        for action, what in (("meeting", "Start or stop meeting notes"), ("write", "Write something by voice"), ("again", "Type the last dictation again")):
            k = self.c.hot(action) or "Off"
            kl, wl = label(k, "key"), label(what)
            kl.setWordWrap(False); wl.setWordWrap(False)
            sc.addLayout(row(kl, wl, None))
        l4.addLayout(sc)
        t4b = label("Find shortcuts, microphone and more under Settings.", "hint"); l4.addWidget(t4b)
        l4.addStretch(); self.pages.addWidget(p4)

        self.skip = button("Skip", self.close)
        self.back = button("Back", lambda: self.show_step(self.step - 1))
        self.next = button("Next", self.advance, "main")
        set_glyph(self.back, "back")
        box.insertLayout(1, row(self.skip, self.back, self.next, None))
        self.finished.connect(self._mark)
        self.show_step(0)

    def show_step(self, i):
        self.step = max(0, min(3, i))
        self.pages.setCurrentIndex(self.step)
        for j, d in enumerate(self.dots):
            d.setText(f"Step {self.step + 1} of {len(self.dots)}" if j == 0 else "")
            d.setVisible(j == 0)
        self.back.setVisible(self.step > 0)
        self.next.setText("Done" if self.step == 3 else "Next")
        if self.step == 1:
            QTimer.singleShot(0, self.try_, self.try_.setFocus)

    def advance(self):
        if self.step < 3:
            self.show_step(self.step + 1)
        else:
            self.accept()

    def _mark(self, _=0):
        if not self.store["guided"]:
            self.store["guided"] = True

    def closeEvent(self, e):
        self._mark()
        super().closeEvent(e)


class Window(QWidget):
    system_look_changed = Signal()
    PAGES = (("Home", "\ue80f"), ("Meetings", "\ue716"), ("Notes", "\ue70b"), ("Dictionary", "\ue82d"), ("Snippets", "\ue77f"), ("Style", "\ue790"), ("AI writing", "\ue945"), ("Insights", "\ue9d9"), ("Settings", "\ue713"))

    def __init__(self, c, modes):
        super().__init__(objectName="window")
        self.setAttribute(Qt.WA_TranslucentBackground)
        self._backdrop = False
        qt = QApplication.instance()
        qt.setFont(font())
        if not isinstance(qt.style(), FluentStyle):
            qt.setStyle(FluentStyle(qt.style().name()))
        self.c, self.guide, self._guide_shown = c, None, False
        self.setWindowTitle("Lekhani")
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(760, 480); self.resize(min(1000, area.width() - 40), min(740, area.height() - 60))
        side = QWidget(objectName="side"); side.setFixedWidth(152); side.setAttribute(Qt.WA_StyledBackground)
        glass_shadow(side)
        nav = QVBoxLayout(side); nav.setContentsMargins(SPACE_8, SPACE_16, SPACE_8, SPACE_16); nav.setSpacing(SPACE_4); nav.addWidget(label("Lekhani", "brand"))
        self.stack, self.buttons, self.group = SlideStack(), {}, QButtonGroup(self)
        made = {"Home": Home, "Meetings": Meetings, "Notes": Notes, "Dictionary": Dictionary, "Snippets": Snippets, "Style": Style_, "AI writing": Rewrite, "Insights": Insights}
        self.pages = {}
        for (name, glyph), colour in zip(self.PAGES, PAGE_ICONS):
            if name == "Settings":
                nav.addStretch()
            b = NavButton(name, objectName="nav", checkable=True, iconSize=QSize(TILE_SIZE, TILE_SIZE))
            b.setCursor(Qt.PointingHandCursor); b.setIcon(glyph_icon(glyph, colour)); b.clicked.connect(lambda _=False, n=name: self.go(n))
            self.group.addButton(b); nav.addWidget(b); self.buttons[name] = b
            self.pages[name] = page = Settings(self, modes) if name == "Settings" else made[name](self)
            self.stack.addWidget(page)
        self.update_ = button("Update ready.\nPress to restart", c.update_now); self.update_.hide(); nav.insertWidget(nav.count() - 1, self.update_)
        c.newer.connect(self.update_.show)
        root = QHBoxLayout(self); root.setContentsMargins(SPACE_16, SPACE_16, SPACE_8, SPACE_16); root.setSpacing(SPACE_8); root.addWidget(side); root.addWidget(self.stack, 1)
        self.mode = self.pages["Settings"].mode
        c.changed.connect(self.follow_mode)
        c.finished.connect(self.refresh_home)
        c.retried.connect(self.refresh_home)
        self.go("Home"); self.scheme()
        self.setFocusPolicy(Qt.ClickFocus); self.setFocus()  # no focus ring before Tab is pressed
        QGuiApplication.styleHints().colorSchemeChanged.connect(lambda _: self.dress())

    def scheme(self):
        """Light, dark, or whatever Windows uses. Qt then also draws its own parts so: the title bar, menus and questions."""
        QGuiApplication.styleHints().setColorScheme({"light": Qt.ColorScheme.Light, "dark": Qt.ColorScheme.Dark}.get(self.c.store["theme"], Qt.ColorScheme.Unknown))
        self.dress()

    def dress(self):
        theme = self.c.store["theme"]
        look["dark"] = theme == "dark" or not theme and QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        qt, sheet = QApplication.instance(), style()
        if qt.styleSheet() != sheet:
            qt.setStyleSheet(sheet)
        if self.guide:
            self.guide.show_step(self.guide.step)
        if self.isVisible():
            self.material()

    def material(self):
        self._backdrop = QGuiApplication.platformName() == "windows" and win.backdrop(int(self.winId()), look["dark"])
        self.update()

    def paintEvent(self, _):
        # Clear the alpha backing store for DWM while keeping the native frame.
        p = QPainter(self); p.setCompositionMode(QPainter.CompositionMode_Source)
        colour = tone("tint")
        if not self._backdrop:
            colour.setAlpha(255)
        p.fillRect(self.rect(), colour)

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG" and wt.MSG.from_address(int(message)).message in (0x001A, 0x031E):
            QTimer.singleShot(0, self, self.system_appearance)
        return super().nativeEvent(event_type, message)

    def system_appearance(self):
        if not win.animations_enabled():
            self.stack.settle()
            self.pages["Settings"].settle()
            if self.guide:
                self.guide.pages.settle()
            for control in (*self.findChildren(Button), *self.findChildren(Menu)):
                control.feedback.setCurrentTime(control.feedback.duration())
                control.feedback.stop()
            for switch in self.findChildren(Switch):
                switch._slide.stop(); switch.update()
        talk = self.pages["Home"].talk
        talk.listen(talk.listening)
        self.dress()
        self.system_look_changed.emit()

    def show_guide(self):
        if self.guide and self.guide.isVisible():
            self.guide.raise_(); self.guide.activateWindow()
            return
        self.guide = Guide(self)
        self.guide.show()

    def go(self, name, group=None):
        page = self.pages[name]
        if name == "Settings":
            page.show_list()
        self.buttons[name].setChecked(True)
        self.stack.setCurrentWidget(page)
        page.fill()
        if group is not None:
            page.open(group)

    def follow_mode(self):
        if self.mode.currentData() != self.c.store["mode"]:
            with QSignalBlocker(self.mode):
                self.mode.setCurrentIndex(self.mode.findData(self.c.store["mode"]))

    def refresh_home(self, *_):
        home = self.pages["Home"]
        if self.isVisible() and self.stack.currentWidget() is home and home.editing is None:
            home.fill()

    def change(self, name, value):
        if name == "mode":
            self.c.set_mode(value)
            return
        self.c.store[name] = value
        if name == "only_here":
            self.c.only_here(value); self.pages["Settings"].fill()
        if name == "mic":
            self.c.opener.submit(self.c._open_ahead)
        if name == "theme":
            self.scheme()
        if name == "key":
            self.c.handle("cancel"); self.c.keys.set_key(win.key_code(value))
        if name == "shortcuts":
            self.c.keys.set_shortcuts(value)
        if name == "keep_history" and not value:
            self.c.store.forget()
        self.c.changed.emit()

    def showEvent(self, _):
        self.material()
        self.stack.currentWidget().fill()
        if not self._guide_shown and not self.c.store["guided"] and not self.c.store.history:
            self._guide_shown = True
            QTimer.singleShot(0, self, self.show_guide)


def draw_glyph(painter, rect, glyph, colour="ink", size=ICON_SIZE):
    painter.save()
    f = QFont()
    f.setFamilies(["Segoe Fluent Icons", "Segoe MDL2 Assets"])
    f.setPixelSize(size)
    painter.setFont(f)
    painter.setPen(tone(colour))
    painter.drawText(rect, Qt.AlignCenter, glyph)
    painter.restore()


class GlyphEngine(QIconEngine):
    def __init__(self, glyph, colour):
        super().__init__()
        self.glyph, self.colour = glyph, colour

    def clone(self):
        return GlyphEngine(self.glyph, self.colour)

    def paint(self, painter, rect, mode, state):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(rect)
        if self.colour:
            painter.setPen(Qt.NoPen)
            painter.setBrush(tone("quiet" if mode == QIcon.Disabled else self.colour))
            painter.drawRoundedRect(rect, SMALL_RADIUS, SMALL_RADIUS)
        foreground = "muted" if mode == QIcon.Disabled else "on_fill" if self.colour else "soft"
        draw_glyph(painter, rect, self.glyph, foreground, round(min(rect.width(), rect.height()) * (2 / 3 if self.colour else 1)))  # also at 150 % and more, where Qt asks for larger pictures
        painter.restore()

    def pixmap(self, size, mode, state):
        pixmap = QPixmap(size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        self.paint(painter, pixmap.rect(), mode, state)
        painter.end()
        return pixmap


def glyph_icon(glyph, colour=None, gap=0):
    return QIcon(GlyphEngine(glyph, colour))


class GlyphLabel(QLabel):
    def __init__(self, glyph, colour=None):
        super().__init__()
        self.glyph = glyph_icon(glyph, colour)
        size = TILE_SIZE if colour else ICON_SIZE
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        self.glyph.paint(painter, self.rect())


class FluentStyle(QProxyStyle):
    INDICATORS = {
        QStyle.PE_IndicatorArrowDown: "down",
        QStyle.PE_IndicatorArrowUp: "up",
        QStyle.PE_IndicatorArrowLeft: "back",
        QStyle.PE_IndicatorArrowRight: "forward",
        QStyle.PE_IndicatorColumnViewArrow: "forward",
        QStyle.PE_IndicatorMenuCheckMark: "check",
    }

    def drawPrimitive(self, element, option, painter, widget=None):
        name = self.INDICATORS.get(element)
        if name:
            draw_glyph(painter, option.rect, GLYPHS[name],
                       "soft" if option.state & QStyle.State_Enabled else "muted")
        else:
            super().drawPrimitive(element, option, painter, widget)

    def standardIcon(self, icon, option=None, widget=None):
        if icon in (QStyle.SP_LineEditClearButton, QStyle.SP_TitleBarCloseButton):
            return glyph_icon(GLYPHS["close"])
        return super().standardIcon(icon, option, widget)


def set_glyph(control, name):
    control.setIcon(glyph_icon(GLYPHS[name]))
    control.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
