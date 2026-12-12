"""Small widgets used by the Wrestlers page: field rows, option combos, controller
icons, the parameter radar chart, palette chips and segmented buttons."""
import math
import struct

from PyQt6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QButtonGroup, QComboBox, QDialog, QFrame,
                             QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QScrollBar, QSizePolicy,
                             QSpinBox, QTabBar, QToolTip, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.widgets import availability_badge_width, button, label, paint_availability, tool_button

LABEL_WIDTH = 150
FRAME_PADDING = 12       # every frame (Card) on the Wrestlers page: the same inset on all four sides
FRAME_GAP = 10           # between neighbouring frames (and splitter handles between them)
TAB_MARGINS = (0, 12, 0, 6)   # every tab's content: flush with the header frame's edges, below the tab bar
POPUP_WIDTH = 460        # the availability popups (Wrestlers and Promotions): one size


# ------------------------------------------------------------------ field rows
EXTRAS_WIDTH = 72        # room for three colour swatches or a Play button, so rows line up


class OverlayScrollArea(QScrollArea):
    """A scroll area of frames whose vertical bar floats over the content's right edge (inside the frames'
    padding) instead of taking a column of its own, so frames keep the full width (and line up with the
    header and footer frames) whether or not the content scrolls."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.overlay = QScrollBar(Qt.Orientation.Vertical, self)
        self.overlay.setVisible(False)
        inner = self.verticalScrollBar()
        inner.rangeChanged.connect(self._range_changed)
        inner.valueChanged.connect(self.overlay.setValue)
        self.overlay.valueChanged.connect(inner.setValue)

    def _range_changed(self, low, high):
        self.overlay.setRange(low, high)
        self.overlay.setPageStep(self.verticalScrollBar().pageStep())
        self.overlay.setSingleStep(self.verticalScrollBar().singleStep())
        self.overlay.setVisible(high > low)
        self.overlay.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = self.overlay.sizeHint().width()
        self.overlay.setGeometry(self.width() - width, 0, width, self.height())
        self.overlay.raise_()


def _reset_icon():
    """Reset icon in the accent colour: clearly visible on the highlighted (changed) rows."""
    from koctool.qt import icons
    t = theme.tokens()
    return icons.icon('undo', t.accent_hover, active=t.accent, size=15)


def reset_button(clicked, tooltip='Reset to the game default'):
    """The editors' reset arrow (FieldRow's): accent-tinted, compact, keeping its room while hidden (shown by its
    owner when there is something to reset)."""
    widget = tool_button('undo', tooltip, clicked, size=15)
    widget.setProperty('reset', 'true')         # (flat, the one button that is not drawn as one: theme)
    widget.setProperty('koc_icon', None)
    widget.setIcon(_reset_icon())
    # Compact padding: the default tool-button padding left no room in 26 px, so the icon was never drawn.
    widget.setProperty('compact', True)
    widget.setFixedSize(26, 26)
    size = widget.sizePolicy()
    size.setRetainSizeWhenHidden(True)
    widget.setSizePolicy(size)
    widget.setVisible(False)
    return widget


class FieldRow(QWidget):
    """Label · control(s) · optional extras · reset. Paints its edit state.

    state: '' (unchanged), 'changed' (draft, tokens().changed) or 'applied'
    (differs from the game's default, tokens().applied).
    """
    reset_requested = pyqtSignal()

    def __init__(self, text, *controls, tooltip=None, label_width=LABEL_WIDTH, reset=True, extras_width=None,
                 parent=None):
        super().__init__(parent)
        self.state = ''
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 4, 3)
        layout.setSpacing(8)
        self.caption = label(text)
        self.caption.setFixedWidth(label_width)
        self.caption.setWordWrap(True)
        if tooltip:
            self.caption.setToolTip(tooltip)
            self.setToolTip(tooltip)
        layout.addWidget(self.caption)
        self.body = QHBoxLayout()
        self.body.setSpacing(6)
        layout.addLayout(self.body, 1)
        for control in controls:
            self.add(control)
        # Colour swatches / Play buttons. A fixed width keeps every field in a form ending at the same edge
        # and every swatch in the same column, whether or not a row has any.
        extras_host = QWidget()
        self.extras = QHBoxLayout(extras_host)
        self.extras.setContentsMargins(0, 0, 0, 0)
        self.extras.setSpacing(4)
        if extras_width is not None:
            extras_host.setFixedWidth(extras_width)
            self.extras.addStretch(1)
        layout.addWidget(extras_host)
        self.extras_fixed = extras_width is not None
        self.reset_button = reset_button(self.reset_requested.emit)
        self.resettable = reset
        if reset:
            layout.addWidget(self.reset_button)
        else:                                   # (a row whose frame holds its reset arrow: never shown, nor its own
            self.reset_button.setParent(self)   # window — an unparented button shown is a window of its own)
            self.reset_button.hide()
        self.setMinimumHeight(34)

    def add(self, control, stretch=1):
        if isinstance(control, QWidget):
            self.body.addWidget(control, stretch)
        else:
            self.body.addLayout(control, stretch)
        return control

    def add_extra(self, widget):
        if self.extras_fixed:
            self.extras.insertWidget(self.extras.count() - 1, widget)    # before the trailing stretch
        else:
            self.extras.addWidget(widget)
        return widget

    def set_state(self, state, resettable=False):
        if state != self.state:
            self.state = state
            self.update()
        self.reset_button.setVisible(bool(resettable) and self.resettable)

    def paintEvent(self, event):
        if not self.state:
            return
        t = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.changed if self.state == 'changed' else t.applied))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 7, 7)
        painter.end()


class StateCell(QWidget):
    """Paints the edit state behind a grid row cell (Moves / COM tables)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = ''
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, event):
        if not self.state:
            return
        t = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(t.changed if self.state == 'changed' else t.applied))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.end()


class _WheelGuard(QObject):
    """Spin boxes inside scroll areas ignore the wheel unless focused. (Combo boxes: the app's rule, widgets
    ``_ComboBehaviour``: the wheel steps a box's value unless the page is being scrolled.)"""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus() and not isinstance(obj, QComboBox):
            event.ignore()
            return True
        return False


_WHEEL_GUARD = None


def guard_wheel(widget):
    global _WHEEL_GUARD
    if _WHEEL_GUARD is None:
        _WHEEL_GUARD = _WheelGuard()
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    widget.installEventFilter(_WHEEL_GUARD)
    return widget


class OptionCombo(QComboBox):
    """A combo over native (value, label) options; unknown stored values stay visible."""
    value_changed = pyqtSignal(object)

    def __init__(self, options=(), value=None, parent=None, *, minimum_width=120):
        super().__init__(parent)
        self.options = []
        self.tips = {}                 # value -> hover text given by the page (e.g. a game caption's English)
        self._auto_tips = {}           # value -> the direct English of a Japanese option (caption_english)
        self.setMinimumWidth(minimum_width)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.setMaxVisibleItems(24)
        guard_wheel(self)
        self.activated.connect(self._activated)
        if options:
            self.set_options(options, value)

    def set_options(self, options, value=None):
        options = list(options)
        if value is not None and value not in {v for v, _ in options}:
            options.append((value, f'Stored value {value}'))
        if options != self.options:
            from koctool.model.caption_english import describe
            self.blockSignals(True)
            self.clear()
            self.options = options
            self.addItems([str(text) for _, text in options])
            self.blockSignals(False)
            # Every Japanese option shows its English on hover (in the list and on the box).
            self._auto_tips = {v: tip for v, text in options if (tip := describe(str(text)))}
            self._apply_tips()
        self.set_value(value)

    def set_tips(self, tips):
        """Hover text per value, in the list and on the box for the current value."""
        self.tips = dict(tips)
        self._apply_tips()

    def set_muted(self, values):
        """The options ``values`` greyed in the list (still choosable: e.g. moves the game's own Move Edit hides)."""
        from PyQt6.QtGui import QColor
        from koctool.qt import theme
        values = set(values)
        for index, (value, _) in enumerate(self.options):
            self.setItemData(index, QColor(theme.tokens().text_faint) if value in values else None,
                             Qt.ItemDataRole.ForegroundRole)

    def _tip(self, value):
        return self.tips.get(value) or self._auto_tips.get(value)

    def current_tip(self):
        """The current value's hover (its English), for pages that set the box's tooltip themselves."""
        return self._tip(self.value()) or ''

    def _apply_tips(self):
        if not self.tips and not self._auto_tips:
            return
        for index, (value, _) in enumerate(self.options):
            self.setItemData(index, self._tip(value), Qt.ItemDataRole.ToolTipRole)
        self.setToolTip(self._tip(self.value()) or '')

    def set_value(self, value):
        if value is None:
            return
        index = next((i for i, (v, _) in enumerate(self.options) if v == value), -1)
        if index < 0:
            self.set_options(self.options, value)
            return
        if index != self.currentIndex():
            self.blockSignals(True)
            self.setCurrentIndex(index)
            self.blockSignals(False)
            if self.tips or self._auto_tips:
                self.setToolTip(self._tip(value) or '')

    def value(self):
        index = self.currentIndex()
        return self.options[index][0] if 0 <= index < len(self.options) else None

    def _activated(self, index):
        if 0 <= index < len(self.options):
            if self.tips or self._auto_tips:
                self.setToolTip(self._tip(self.options[index][0]) or '')
            self.value_changed.emit(self.options[index][0])


class NumberBox(QSpinBox):
    """A spin box that reports changes after typing settles (Enter / focus out / arrows)."""
    value_committed = pyqtSignal(int)

    def __init__(self, minimum=0, maximum=255, value=0, parent=None, *, suffix=''):
        super().__init__(parent)
        self.setRange(minimum, maximum)
        self.setValue(int(value))
        if suffix:
            self.setSuffix(suffix)
        self.setKeyboardTracking(False)
        self.setAccelerated(True)
        self.setMinimumWidth(84)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.UpDownArrows)
        guard_wheel(self)
        self.valueChanged.connect(self.value_committed.emit)

    def set_value(self, value):
        try:
            value = int(value)
        except (TypeError, ValueError):
            return
        if value != self.value():
            self.blockSignals(True)
            if not self.minimum() <= value <= self.maximum():
                self.setRange(min(self.minimum(), value), max(self.maximum(), value))
            self.setValue(value)
            self.blockSignals(False)


# ------------------------------------------------------------- segmented
class Segmented(QWidget):
    """A row (or column) of exclusive checkable buttons."""
    changed = pyqtSignal(int)

    def __init__(self, labels=(), parent=None, *, vertical=False, columns=0):
        super().__init__(parent)
        self.vertical = vertical
        self.columns = columns
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idClicked.connect(self._clicked)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(4)
        self.buttons = []
        self.set_labels(labels)

    def set_labels(self, labels, current=0):
        if [b.text() for b in self.buttons] == [str(text) for text in labels]:
            self.set_current(current)
            return
        for widget in self.buttons:
            self.group.removeButton(widget)
            self.grid.removeWidget(widget)
            widget.hide()
            widget.deleteLater()
        self.buttons = []
        for index, text in enumerate(labels):
            widget = button(text, checkable=True)
            widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            self.group.addButton(widget, index)
            if self.vertical:
                self.grid.addWidget(widget, index, 0)
            elif self.columns:
                self.grid.addWidget(widget, index // self.columns, index % self.columns)
            else:
                self.grid.addWidget(widget, 0, index)
            self.buttons.append(widget)
        self.set_current(current)

    def set_current(self, index):
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)

    def style_buttons(self, tints=(), minimum=110):
        """Same width for every button; optional per-button tint ('red', 'green')."""
        width = max([minimum] + [b.sizeHint().width() for b in self.buttons])
        for index, widget in enumerate(self.buttons):
            widget.setFixedWidth(width)
            widget.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            tint = tints[index] if index < len(tints) else None
            if widget.property('tint') != tint:
                widget.setProperty('tint', tint)
                theme.repolish(widget)

    def current(self):
        return self.group.checkedId()

    def _clicked(self, index):
        self.changed.emit(index)


class _SlotButton(QPushButton):
    """A slot of SlotButtons. An empty slot is a box of broken lines with a + in it: muted where a record can
    be added (accent under the pointer or with the focus), faint where none can."""

    def paintEvent(self, event):
        if self.property('slot') != 'empty':
            super().paintEvent(event)
            return
        t = theme.tokens()
        active = self.isEnabled() and (self.underMouse() or self.hasFocus())
        colour = QColor(t.accent if active else t.text_muted if self.isEnabled() else t.border_strong)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)       # a one-pixel line, like the buttons' edge
        if self.isEnabled() and (self.underMouse() or self.isDown()):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.border if self.isDown() else t.hover))
            painter.drawRoundedRect(box, 6, 6)
        pen = QPen(colour, 1.0)
        pen.setDashPattern([3.0, 3.0])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 6, 6)
        painter.setPen(QPen(colour, 1.2))
        centre, arm = box.center(), 4.5
        painter.drawLine(QPointF(centre.x() - arm, centre.y()), QPointF(centre.x() + arm, centre.y()))
        painter.drawLine(QPointF(centre.x(), centre.y() - arm), QPointF(centre.x(), centre.y() + arm))
        painter.end()


class SlotButtons(QWidget):
    """A fixed row of square slots (a wrestler's four TYPE / attire records): a numbered, exclusive button per
    stored record and a dashed + box per empty slot. The first + adds the next record (one at a time); where
    none can be added every + is disabled. A stored slot can show an edit state ('changed' / 'applied')."""
    changed = pyqtSignal(int)
    add = pyqtSignal()
    SIZE = 30

    def __init__(self, slots=4, parent=None):
        super().__init__(parent)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idClicked.connect(self.changed.emit)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.buttons = []
        self.count = 0
        for _ in range(slots):
            widget = _SlotButton('')
            widget.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            widget.setFixedSize(self.SIZE, self.SIZE)
            widget.setProperty('slot', 'empty')
            widget.clicked.connect(lambda _=False, w=widget: self._pressed(w))
            row.addWidget(widget)
            self.buttons.append(widget)

    NOTES = {'changed': ' It has edits that are not applied yet.', 'applied': ' It was added in this project.'}

    def set_slots(self, labels, current=0, *, can_add=False, tips=('', '', ''), states=()):
        """``labels``: the stored records. ``tips``: (stored, the empty slot that adds, empty and locked).
        ``states``: '' / 'changed' (edits not applied yet) / 'applied' (not in the game: added) per record."""
        labels = [str(text) for text in labels][:len(self.buttons)]
        self.count = len(labels)
        for index, widget in enumerate(self.buttons):
            stored = index < self.count
            kind = 'stored' if stored else 'empty'
            state = (states[index] if index < len(states) else '') if stored else ''
            if widget.property('state') != state:
                widget.setProperty('state', state)
                theme.repolish(widget)
            if widget.property('slot') != kind or widget.isCheckable() != stored:
                if stored:
                    widget.setCheckable(True)
                    self.group.addButton(widget, index)
                else:
                    self.group.removeButton(widget)
                    widget.setChecked(False)
                    widget.setCheckable(False)
                widget.setProperty('slot', kind)
                theme.repolish(widget)
            widget.setText(labels[index] if stored else '+')
            adds = can_add and index == self.count          # records are added one at a time, in order
            widget.setEnabled(stored or adds)
            widget.setToolTip(tips[0] + self.NOTES.get(state, '') if stored else tips[1] if adds else
                              f'Add attire {self.count + 1} first.' if can_add else tips[2])
        if 0 <= current < self.count:
            self.buttons[current].setChecked(True)

    def current(self):
        return self.group.checkedId()

    def _pressed(self, widget):
        if widget.property('slot') == 'empty':
            self.add.emit()


# ----------------------------------------------------------- controller icons
# PlayStation face-button glyph colours are part of the symbols themselves; button
# bodies, outlines and text follow the theme tokens.
GLYPHS = {'square': '#e586cf', 'cross': '#7ea8f5', 'circle': '#ef6f6b', 'triangle': '#4fc6a6'}
_PIXMAPS = {}


def controller_pixmap(tokens, size=22, ratio=1.0):
    """Controller buttons in the app's style. Face buttons and the direction pad use the theme; 魂, R1 / R2 /
    L1 / L2 and the right-stick arrows take their colours and text from the game's artwork (move_badges)."""
    from koctool.qt.pages import move_badges
    tokens = tuple(tokens)
    t = theme.tokens()
    key = (tokens, size, ratio, t.name, move_badges.generation)
    cached = _PIXMAPS.get(key)
    if cached is not None:
        return cached
    step = size + 3
    width = max(1, len(tokens) * step - 3)
    pixmap = QPixmap(int(width * ratio), int(size * ratio))
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    p = QPainter(pixmap)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 24.0
    body, outline, ink = QColor(t.surface_alt), QColor(t.border_strong), QColor(t.text)
    for i, token in enumerate(tokens):
        x = i * step
        def pen(color, w=2.0):
            return QPen(QColor(color), w * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        if token == 'plus':
            p.setPen(pen(t.text_muted))
            p.drawLine(QPointF(x + 7 * s, 12 * s), QPointF(x + 17 * s, 12 * s))
            p.drawLine(QPointF(x + 12 * s, 7 * s), QPointF(x + 12 * s, 17 * s))
            continue
        if token in ('square', 'cross', 'circle', 'triangle', 'direction'):
            p.setPen(QPen(outline, 1.2 * s))
            p.setBrush(body)
            p.drawEllipse(QRectF(x + 1 * s, 1 * s, 22 * s, 22 * s))
            p.setBrush(Qt.BrushStyle.NoBrush)
        if token == 'square':
            p.setPen(pen(GLYPHS['square']))
            p.drawRect(QRectF(x + 7 * s, 7 * s, 10 * s, 10 * s))
        elif token == 'circle':
            p.setPen(pen(GLYPHS['circle']))
            p.drawEllipse(QRectF(x + 6.5 * s, 6.5 * s, 11 * s, 11 * s))
        elif token == 'cross':
            p.setPen(pen(GLYPHS['cross']))
            p.drawLine(QPointF(x + 7 * s, 7 * s), QPointF(x + 17 * s, 17 * s))
            p.drawLine(QPointF(x + 17 * s, 7 * s), QPointF(x + 7 * s, 17 * s))
        elif token == 'triangle':
            p.setPen(pen(GLYPHS['triangle']))
            p.drawPolygon(QPolygonF([QPointF(x + 12 * s, 6.5 * s), QPointF(x + 17.5 * s, 16.5 * s),
                                     QPointF(x + 6.5 * s, 16.5 * s)]))
        elif token == 'direction':
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ink)
            wedge = ((9, 3), (15, 3), (15, 6.5), (12, 10), (9, 6.5))
            for turn in range(4):
                points = []
                for px, py in wedge:
                    for _ in range(turn):
                        px, py = 24 - py, px
                    points.append(QPointF(x + px * s, py * s))
                p.drawPolygon(QPolygonF(points))
            p.setBrush(Qt.BrushStyle.NoBrush)
        elif token.startswith('stick_'):
            # The game's right-stick icon (05C4) in the app's colours: the stick cap tilted towards
            # the arrow, with the stick's shadow showing behind it.
            p.setPen(QPen(outline, 1.2 * s))
            p.setBrush(body)
            p.drawEllipse(QRectF(x + 1 * s, 1 * s, 22 * s, 22 * s))
            cap = QColor(body)
            cap.setRgbF(*(b * 0.72 + i * 0.28 for b, i in zip(body.getRgbF()[:3], ink.getRgbF()[:3])))
            p.save()
            p.translate(x + 12 * s, 12 * s)
            p.rotate({'stick_up': 0, 'stick_right': 90, 'stick_down': 180, 'stick_left': 270}[token])
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(body.darker(165))
            p.drawEllipse(QRectF(-8 * s, -3.5 * s, 16 * s, 13.5 * s))
            p.setPen(QPen(outline, 1.0 * s))
            p.setBrush(cap)
            p.drawEllipse(QRectF(-8 * s, -9.5 * s, 16 * s, 14 * s))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(ink)
            p.drawPolygon(QPolygonF([QPointF(0, -7.5 * s), QPointF(5 * s, 1.5 * s), QPointF(-5 * s, 1.5 * s)]))
            p.restore()
            p.setBrush(Qt.BrushStyle.NoBrush)
        else:
            spirit = token == 'spirit'
            rect = QRectF(x + 1 * s, (1 if spirit else 3) * s, 22 * s, (22 if spirit else 18) * s)
            if spirit:
                # The artwork's colours and text (05C4), centred on its ink.
                move_badges.paint_badge(p, rect, 'spirit', move_badges.SPIRIT, radius=4 * s)
                continue
            p.setPen(QPen(QColor(t.border_strong), 1.0 * s))
            p.setBrush(QColor(t.hover))
            p.drawRoundedRect(rect, 4 * s, 4 * s)
            font = QFont(theme.UI_FONT)
            font.setPixelSize(max(6, int((9 if len(token) > 2 else 10) * s)))
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor(t.text))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, token)
    p.end()
    if len(_PIXMAPS) > 256:
        _PIXMAPS.clear()
    _PIXMAPS[key] = pixmap
    return pixmap


class ControllerIcons(QLabel):
    def __init__(self, tokens=(), parent=None, *, size=20):
        super().__init__(parent)
        self.size = size
        self.tokens = ()
        self.set_tokens(tokens)
        # A bound method (not a lambda): the connection ends with the widget,
        # so rebuilt rows never receive theme changes after deletion.
        theme.signals.changed.connect(self._theme_changed)
        from koctool.qt.pages import move_badges
        move_badges.signals.changed.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self._render()

    def set_tokens(self, tokens):
        self.tokens = tuple(tokens)
        self._render()

    def _render(self):
        if not self.tokens:
            self.clear()
            return
        ratio = self.devicePixelRatioF() if self.window() else 1.0
        self.setPixmap(controller_pixmap(self.tokens, self.size, ratio))
        sticks = any(t.startswith('stick_') for t in self.tokens)
        self.setToolTip('Right stick' if sticks else '')


# ----------------------------------------------------------- parameter chart
class RadarChart(QWidget):
    """Eleven-axis parameter chart in the classic colours (red Offense, blue Defense, yellow values). No axis
    labels: the INDEX column beside it names them, and hovering an axis shows its name and value."""

    def __init__(self, labels, *, defence=False, parent=None):
        super().__init__(parent)
        self.labels = list(labels)
        self.values = [0] * len(self.labels)
        self.defence = defence
        self.setMinimumSize(220, 200)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        theme.signals.changed.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self.update()

    def set_values(self, values):
        values = [max(0, min(10, int(v))) for v in values]
        if values != self.values:
            self.values = values
            self.update()

    def sizeHint(self):
        return QSize(280, 250)

    def _geometry(self):
        rect = self.rect()
        radius = max(10.0, min(rect.width(), rect.height()) / 2 - 8)     # no axis labels: hover shows them
        return QPointF(rect.center()), radius

    def _point(self, center, radius, index, scale):
        angle = -math.pi / 2 + index * math.tau / len(self.labels)
        return QPointF(center.x() + radius * scale * math.cos(angle), center.y() + radius * scale * math.sin(angle))

    # The classic editor's colours: a red Offence wheel, a blue Defence wheel, the values in yellow.
    OFFENCE = QColor(140, 58, 58)
    DEFENCE = QColor(44, 90, 124)
    VALUE = QColor(246, 214, 46)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        center, radius = self._geometry()
        n = len(self.labels)
        base = self.DEFENCE if self.defence else self.OFFENCE
        # Concentric bands, lighter outside and darker towards the centre.
        for ring, factor in zip((1.0, 0.8, 0.6, 0.4, 0.2), (112, 100, 88, 76, 64)):
            p.setPen(QPen(base.darker(150), 1))
            p.setBrush(base.lighter(factor) if factor >= 100 else base.darker(int(10000 / factor)))
            p.drawPolygon(QPolygonF([self._point(center, radius, i, ring) for i in range(n)]))
        p.setPen(QPen(base.darker(170), 1))
        for i in range(n):
            p.drawLine(center, self._point(center, radius, i, 1.0))
        p.setPen(QPen(QColor(128, 128, 128), 2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF([self._point(center, radius, i, 1.0) for i in range(n)]))
        points = [self._point(center, radius, i, v / 10) for i, v in enumerate(self.values)]
        p.setPen(QPen(self.VALUE, 2.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolygon(QPolygonF(points))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.VALUE)
        for point in points:
            p.drawEllipse(point, 3, 3)
        p.end()

    def mouseMoveEvent(self, event):
        center, radius = self._geometry()
        position = event.position()
        angle = (math.atan2(position.y() - center.y(), position.x() - center.x()) + math.pi / 2) % math.tau
        index = round(angle / math.tau * len(self.labels)) % len(self.labels)
        QToolTip.showText(event.globalPosition().toPoint(), f'{self.labels[index]}: {self.values[index]} / 10', self)


# ------------------------------------------------------------- palettes
def palette_dimensions(assets, kind):
    return (10, 1) if kind == 'opacity' else assets.palette_engine.dimensions(kind)


def opacity_level(assets, value):
    return assets.palette_engine.exe[0x2A93A8 + value]


def chip_rgb(assets, kind, value, base=False):
    """Native swatch colours (viewers.palette_picker.chip_rgb, without Tk)."""
    from koctool.model.edit_palettes import hsv_rgb
    engine = assets.palette_engine
    colour = value & 255
    if engine.modern:
        if kind == 'eyes':
            return struct.unpack_from('<3i', assets.text.read(1450), (47 + colour) * 44 + 4)
        if base:
            value = colour | (6 << 8)
        if kind == 'skin':
            return tuple(engine.ramp('skin', value)[256:259])
        h, s, v, _ = engine.delta(kind, value)
        if kind == 'fabric':
            s += 50
            v += 150
        else:
            target = struct.unpack_from('<I', engine.exe, 0x2AB280 + colour * 4)[0]
            if target == 0x159558:
                s += 30; v += 30
            elif target == 0x159570:
                s += 150; v += 140
            elif target == 0x159590:
                h += 24; s += 120; v += 120
            elif target == 0x1595A8:
                h += 16; s += 120; v += 120
        return hsv_rgb(h, s, v)
    ramp = engine.ramp(kind, value)
    index = {'skin': 64, 'hair': 16, 'fabric': 16, 'eyes': 32}[kind]
    return tuple(ramp[index * 4:index * 4 + 3])


def rgb_color(rgb):
    return QColor(*(max(0, min(255, int(c))) for c in rgb[:3]))


def opacity_color(rgb, alpha, background):
    back = QColor(background)
    mix = [round((c * alpha + b * (128 - alpha)) / 128) for c, b in zip(rgb, (back.red(), back.green(), back.blue()))]
    return rgb_color(mix)


class Swatch(QAbstractButton):
    def __init__(self, color, size=22, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.selected = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def set_selected(self, selected):
        self.selected = selected
        self.update()

    def paintEvent(self, event):
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        p.setPen(QPen(QColor(t.accent if self.selected else t.border_strong), 2.4 if self.selected else 1))
        p.setBrush(self.color if self.isEnabled() else QColor(t.surface))
        p.drawRoundedRect(rect, 4, 4)
        if self.hasFocus():
            p.setPen(QPen(QColor(t.text), 1, Qt.PenStyle.DotLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(-1, -1, 1, 1), 5, 5)
        p.end()


class PaletteChip(Swatch):
    """One native colour control. ``command(value, action)`` with action in
    'begin' (may return False), 'preview', 'accept', 'cancel'."""

    def __init__(self, assets, kind, text, value, command, *, default=None, opacity_rgb=None, parent=None):
        super().__init__(QColor(0, 0, 0), 20, parent)
        self.assets, self.kind, self.text, self.command = assets, kind, text, command
        self.default, self.opacity_rgb = default, opacity_rgb
        self.value = None
        self.setToolTip(text)
        self.clicked.connect(self.open)
        self.set(value)

    def set(self, value, assets=None):
        if assets is not None:
            self.assets = assets
        self.value = value
        try:
            if self.kind == 'opacity':
                rgb = self.opacity_rgb() if self.opacity_rgb else (128, 128, 128)
                self.set_color(opacity_color(rgb, opacity_level(self.assets, value), theme.tokens().surface))
                self.setToolTip(f'{self.text}: {opacity_level(self.assets, value) * 100 // 128}%')
            else:
                self.set_color(rgb_color(chip_rgb(self.assets, self.kind, value)))
                self.setToolTip(f'{self.text} · colour {(value & 255) + 1}, shade {(value >> 8) + 1}')
        except (ValueError, IndexError, KeyError, struct.error):
            self.set_color(QColor(theme.tokens().surface))

    def open(self):
        if not self.isEnabled():
            return
        if self.command(self.value, 'begin') is False:
            return
        dialog = PaletteDialog(self, self.window())
        dialog.exec()


class PaletteDialog(QDialog):
    def __init__(self, chip, parent=None):
        super().__init__(parent)
        self.chip = chip
        self.setWindowTitle(chip.text)
        self.setModal(True)
        self.pending = chip.value
        self.use_default = False
        self.done_ = False
        assets, kind = chip.assets, chip.kind
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(label(chip.text, 'h2'))
        colours, shades = palette_dimensions(assets, kind)
        grid = QGridLayout()
        grid.setSpacing(5)
        self.colour_boxes = []
        for n in range(colours):
            if kind == 'opacity':
                rgb = chip.opacity_rgb() if chip.opacity_rgb else (128, 128, 128)
                color = opacity_color(rgb, opacity_level(assets, n), theme.tokens().surface)
            else:
                color = rgb_color(chip_rgb(assets, kind, n, base=True))
            box = Swatch(color, 26)
            box.clicked.connect(lambda _=False, n=n: self.choose_colour(n))
            grid.addWidget(box, (n // 10) * (2 if kind == 'opacity' else 1), n % 10)
            if kind == 'opacity':
                caption = label(f'{opacity_level(assets, n) * 100 // 128}%', 'faint')
                caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
                grid.addWidget(caption, (n // 10) * 2 + 1, n % 10)
            self.colour_boxes.append(box)
        if colours < 10:            # (a short row packed left at the grid's pitch, not spread over the window)
            grid.setColumnStretch(colours, 1)
        layout.addLayout(grid)
        self.shade_boxes = []
        if kind != 'opacity':
            layout.addWidget(label('SHADE', 'section'))
            shade_row = QGridLayout()
            shade_row.setSpacing(5)
            for n in range(shades):
                box = Swatch(QColor(0, 0, 0), 26)
                box.clicked.connect(lambda _=False, n=n: self.choose_shade(n))
                shade_row.addWidget(box, 0, n)
                number = label(str(n + 1), 'faint')
                number.setAlignment(Qt.AlignmentFlag.AlignCenter)
                shade_row.addWidget(number, 1, n)
                self.shade_boxes.append(box)
            if shades < 10:         # (Red / Green's three shades under the first three colours, as KOC II's ten)
                shade_row.setColumnStretch(shades, 1)
            layout.addLayout(shade_row)
        actions = QHBoxLayout()
        if chip.default:
            actions.addWidget(button('Default', 'undo', variant='ghost', clicked=self.reset_default,
                                     tooltip='The native default for this part'))
        actions.addStretch(1)
        ok = button('OK', 'check', variant='primary', clicked=self.accept)
        ok.setDefault(True)
        actions.addWidget(ok)
        actions.addWidget(button('Cancel', clicked=self.reject))
        layout.addLayout(actions)
        self.refresh()

    def refresh(self):
        assets, kind = self.chip.assets, self.chip.kind
        for n, box in enumerate(self.colour_boxes):
            box.set_selected(n == self.pending & 255)
        for n, box in enumerate(self.shade_boxes):
            try:
                box.set_color(rgb_color(chip_rgb(assets, kind, (self.pending & 255) | (n << 8))))
            except (ValueError, IndexError, struct.error):
                pass
            box.set_selected(n == self.pending >> 8)

    def choose_colour(self, n):
        self.use_default = False
        self.pending = n | (self.pending & 0xFF00) if self.chip.kind != 'opacity' else n
        self.refresh()
        self.chip.command(self.pending, 'preview')

    def choose_shade(self, n):
        self.use_default = False
        self.pending = (self.pending & 255) | (n << 8)
        self.refresh()
        self.chip.command(self.pending, 'preview')

    def reset_default(self):
        try:
            self.pending = self.chip.default()
        except (ValueError, IndexError, KeyError):
            return
        self.use_default = True
        self.refresh()
        self.chip.command(self.pending, 'preview')

    def accept(self):
        if not self.done_:
            self.done_ = True
            self.chip.command(self.pending, 'accept')
        super().accept()

    def reject(self):
        if not self.done_:
            self.done_ = True
            self.chip.command(self.pending, 'cancel')
        super().reject()


# ------------------------------------------------------------------ tabs
class AvailabilityButton(QAbstractButton):
    """The wrestler's availability badge (Available / Unlockable / Hidden) as a button: it opens the
    availability popup. The badge alone answers: its hover, its click and the hand pointer inside the pill, the badge
    brighter, nothing round it (the user, 2026-10-24: "Any that are buttons, hover effect only inside the badge, not
    outside it")."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = None
        self._inside = False
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setMouseTracking(True)

    def set_state(self, state):
        if state != self.state:
            self.state = state
            self.update()

    def sizeHint(self):
        return QSize(availability_badge_width(self), 30)

    def _box(self):
        width = availability_badge_width(self)
        return QRect((self.width() - width) // 2, 0, width, self.height())

    def _pill(self):
        from koctool.qt.widgets import availability_pill
        return availability_pill(self._box(), self.font())

    def hitButton(self, pos):
        return self._pill().contains(pos)

    def _hover_at(self, inside):
        if inside != self._inside:
            self._inside = inside
            self.setCursor(Qt.CursorShape.PointingHandCursor if inside else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseMoveEvent(self, event):
        self._hover_at(self._pill().contains(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_at(False)
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = theme.tokens()
        box = self._box()
        if self.state is None:
            painter.setPen(QColor(t.text_faint))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, '—')
        else:
            paint_availability(painter, box, self.state,
                               hover=self.isEnabled() and (self._inside or self.hasFocus()))
        painter.end()


class EqualTabBar(QTabBar):
    """Every tab the same fixed width, in every game: the widest label in the selected (bold) style, so
    nothing moves when the selection changes or another game's project opens."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fixed = 0

    # Every game's tabs share one width: room for the longest stock caption (Red / Green's パラメータエディット),
    # wider only when a caption needs it (e.g. a translated disc).
    REFERENCE = 'パラメータエディット'

    def fix_widths(self):
        from PyQt6.QtGui import QFontMetrics
        font = QFont(self.font())
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        widest = max([metrics.horizontalAdvance(self.REFERENCE)] +
                     [metrics.horizontalAdvance(self.tabText(i).replace('&&', '&')) for i in range(self.count())])
        self.fixed = widest + 2 * 14 + 12          # the tab padding (theme.py) and some air
        self.updateGeometry()
        self.update()

    def tabSizeHint(self, index):
        hint = super().tabSizeHint(index)
        if not self.fixed:
            self.fix_widths()
        return QSize(self.fixed, hint.height())

    def minimumTabSizeHint(self, index):
        return self.tabSizeHint(index)

    def tabInserted(self, index):
        super().tabInserted(index)
        self.fixed = 0


class TabStrip(QObject):
    """A QTabBar and a QStackedWidget used like a QTabWidget, so the bar can span
    the whole detail area while the pages share it with a side panel."""
    currentChanged = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QStackedWidget
        self.bar = EqualTabBar()
        self.bar.setDrawBase(False)
        self.bar.setExpanding(False)
        self.bar.setUsesScrollButtons(True)
        self.bar.setElideMode(Qt.TextElideMode.ElideNone)
        self.stack = QStackedWidget()
        self.bar.currentChanged.connect(self._changed)

    def addTab(self, widget, text):
        self.stack.addWidget(widget)
        return self.bar.addTab(text)

    def clear(self):
        """Remove every tab (and delete its page)."""
        self.bar.blockSignals(True)
        while self.bar.count():
            self.bar.removeTab(0)
        self.bar.blockSignals(False)
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.deleteLater()

    def fix_widths(self):
        self.bar.fix_widths()

    def _changed(self, index):
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
        self.currentChanged.emit(index)

    def currentIndex(self):
        return self.bar.currentIndex()

    def setCurrentIndex(self, index):
        self.bar.setCurrentIndex(index)

    def count(self):
        return self.bar.count()

    def tabText(self, index):
        return self.bar.tabText(index)

    def widget(self, index):
        return self.stack.widget(index)


# ------------------------------------------------------------------ misc
def section_label(text):
    return label(text.upper(), 'section')


def hex_id(value):
    return f'{value:04X}'
