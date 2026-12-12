"""Small reusable building blocks for pages: cards, buttons, search, toasts and overlays."""
import re

from PyQt6.QtCore import QEvent, QObject, QPropertyAnimation, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                             QSizePolicy, QStyle, QStyledItemDelegate, QToolButton, QVBoxLayout, QWidget)

from koctool.qt import icons, theme


def label(text='', role=None, *, wrap=False, selectable=False, parent=None):
    widget = QLabel(text, parent)
    if role:
        widget.setProperty('role', role)
        if role.startswith(('badge', 'game-', 'avail-')):
            widget.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    if wrap:
        widget.setWordWrap(True)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def set_role(widget, role):
    widget.setProperty('role', role)
    theme.repolish(widget)


def edited_badge():
    """The Edited pill, hidden until ``set_edited`` gives it a state. It sits just left of its page's or window's
    Apply Changes (the user, 2026-10-24: "All "Edited" pill badges to be to the left of the Apply Changes buttons")."""
    badge = label('Edited', 'badge-changed')
    badge.hide()
    return badge


def set_edited(badge, state, what='This page'):
    """The Edited pill in ``state``: 'changed' — yellow, edits not applied yet; 'applied' — green, applied, so the
    project has ``what`` changed from the disc (the user, 2026-10-24: "when saved, anything edited the Edited pill
    badge to turn green"); '' — hidden."""
    if state not in ('changed', 'applied'):
        badge.hide()
        return
    role = 'badge-applied' if state == 'applied' else 'badge-changed'
    if badge.property('role') != role:
        set_role(badge, role)
    badge.setToolTip(f'{what} has edits that are not applied yet (Apply Changes)' if state == 'changed' else
                     f'{what} is changed in this project: its edits are applied (saved with Save Project)')
    badge.show()


def set_icon(widget, name, variant=None, size=16):
    """Give a button a theme-tinted icon that ``retint`` refreshes after a theme change."""
    widget.setProperty('koc_icon', name)
    t = theme.tokens()
    intent = widget.property('intent')
    if variant == 'primary' or (intent == 'create' and variant != 'ghost'):
        color = t.accent_text
    elif intent == 'create':
        color = t.create_hover
    else:
        color = None
    # (a segment's checked face is the accent colour: its icon in the accent's text colour there)
    plain = icons.icon(name, color, active=color, checked=t.accent_text if widget.property('segment') else None)
    widget.setIcon(plain)
    widget.setIconSize(QSize(size, size))
    # Delete / Remove / Clear (and danger buttons): the normal icon colour, red only under the pointer (the user,
    # 2026-10-23: "Make the red text and all the trash cans normal button color, red on hover")
    if intent == 'delete' or variant == 'danger':
        widget._koc_icons = (plain, icons.icon(name, t.delete_hover, active=t.delete_hover))
        if not getattr(widget, '_koc_hover_tint', False):
            widget.installEventFilter(_hover_tint())
            widget._koc_hover_tint = True
        if widget.underMouse() and widget.isEnabled():
            widget.setIcon(widget._koc_icons[1])
    else:
        widget._koc_icons = None


class _HoverTint(QObject):
    """A delete button's icon: red while the pointer is over it, the normal colour otherwise."""

    def eventFilter(self, widget, event):
        icons_ = getattr(widget, '_koc_icons', None)
        if icons_:
            kind = event.type()
            if kind == QEvent.Type.Enter and widget.isEnabled():
                widget.setIcon(icons_[1])
            elif kind in (QEvent.Type.Leave, QEvent.Type.EnabledChange) and not (
                    kind == QEvent.Type.EnabledChange and widget.isEnabled() and widget.underMouse()):
                widget.setIcon(icons_[0])
        return False


_HOVER_TINT = None


def _hover_tint():
    global _HOVER_TINT
    if _HOVER_TINT is None:
        from PyQt6.QtWidgets import QApplication
        _HOVER_TINT = _HoverTint(QApplication.instance())
    return _HOVER_TINT


CREATE_WORDS = ('create', 'add', 'new')
DELETE_WORDS = ('delete', 'remove')


def button_intent(text):
    """'create' for Create/Add/New buttons, 'delete' for Delete/Remove buttons, else None."""
    words = re.findall(r'[A-Za-z]+', (text or '').replace('&', ''))
    if not words:
        return None
    first = words[0].lower()
    return 'create' if first in CREATE_WORDS else 'delete' if first in DELETE_WORDS else None


def apply_intent(button, intent=None):
    """Colour Create/Add/New buttons green and Delete/Remove buttons red (``intent`` overrides the text)."""
    if button.property('variant') == 'link':
        return
    intent = intent or button_intent(button.text())
    if (button.property('intent') or None) == intent:
        return
    button.setProperty('intent', intent)
    name = button.property('koc_icon')
    if name:
        set_icon(button, name, button.property('variant'), button.iconSize().width())
    theme.repolish(button)


def retint(root):
    from PyQt6.QtWidgets import QAbstractButton
    for widget in root.findChildren(QAbstractButton):
        name = widget.property('koc_icon')
        if name:
            set_icon(widget, name, widget.property('variant'), widget.iconSize().width())


_WORD_START = re.compile(r'(^|[\s(/“"‘])([a-z])')


def title_case(text):
    """A button's words each with a capital first letter (the user, 2026-10-23: "All buttons to have the first letter
    of each word capitalised"); capitals, numbers, symbols and Japanese as they are ("Port To KOC II Slot")."""
    if not text or not isinstance(text, str):
        return text
    return _WORD_START.sub(lambda m: m.group(1) + m.group(2).upper(), text)


# Every push button's text title-cased however it is set later (Python calls of setText; button(), the segments and
# MainWindow.ask title-case what they are made with)
_PUSH_SET_TEXT = QPushButton.setText


def _push_set_text(self, text):
    _PUSH_SET_TEXT(self, title_case(text))


QPushButton.setText = _push_set_text


def button(text='', icon=None, *, variant=None, clicked=None, tooltip=None, parent=None, checkable=False,
           intent=None):
    """``intent``: None = from the text (Create/Add green, Delete/Remove red), False = never, or a name."""
    widget = QPushButton(title_case(text), parent)
    if icon:
        set_icon(widget, icon, variant)
    if variant:
        widget.setProperty('variant', variant)
    if clicked:
        widget.clicked.connect(clicked)
    if tooltip:
        widget.setToolTip(tooltip)
    if checkable:
        widget.setCheckable(True)
    elif intent is not False:
        apply_intent(widget, intent)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


class Segmented(QWidget):
    """A two-or-more-way toggle (joined buttons, one selected). ``options`` = [(key, text, tooltip), …]."""
    changed = pyqtSignal(str)

    def __init__(self, options, current=None, parent=None):
        from PyQt6.QtWidgets import QButtonGroup
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = {}
        for number, (key, text, tip) in enumerate(options):
            widget = QPushButton(title_case(text))
            widget.setCheckable(True)
            widget.setToolTip(tip)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            widget.setProperty('segment', 'first' if number == 0 else 'last' if number == len(options) - 1 else 'middle')
            widget.toggled.connect(self._toggled)       # (a method, never a lambda: see _ColumnFitter)
            self.group.addButton(widget)
            layout.addWidget(widget)
            self.buttons[key] = widget
        self.set_value(current if current in self.buttons else options[0][0])

    def _toggled(self, on):
        if on:
            sender = self.sender()
            key = next((k for k, widget in self.buttons.items() if widget is sender), None)
            if key is not None:
                self.changed.emit(key)

    def value(self):
        return next(key for key, widget in self.buttons.items() if widget.isChecked())

    def set_value(self, key):
        self.buttons[key].setChecked(True)


def join_segments(*buttons):
    """Checkable buttons that choose one of a few, joined as one control: the look of ``Segmented`` (every
    such choice in the tool looks the same: the user, 2026-10-19, "Ensure all button styling is consistent")."""
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    for number, widget in enumerate(buttons):
        widget.setProperty('segment', 'first' if number == 0 else 'last' if number == len(buttons) - 1 else 'middle')
        name = widget.property('koc_icon')
        if name:
            set_icon(widget, name, widget.property('variant'), widget.iconSize().width())
        theme.repolish(widget)
        layout.addWidget(widget)
    return holder


def tool_button(icon, tooltip, clicked=None, *, checkable=False, parent=None, size=16):
    widget = QToolButton(parent)
    intent = button_intent(tooltip)
    if intent:  # icon-only add/delete buttons get a green/red icon
        widget.setProperty('intent', intent)
    set_icon(widget, icon, 'ghost' if intent else None, size=size)
    widget.setToolTip(tooltip)
    widget.setProperty('variant', 'ghost')
    widget.setAutoRaise(True)
    widget.setCheckable(checkable)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if clicked:
        widget.clicked.connect(clicked)
    return widget


def separator(vertical=False):
    line = QFrame()
    line.setProperty('separator', 'true')
    if vertical:
        line.setFixedWidth(1)
        line.setStyleSheet(f'background:{theme.tokens().border};')
    return line


def hbox(*items, spacing=8, margins=(0, 0, 0, 0)):
    layout = QHBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    for item in items:
        _add(layout, item)
    return layout


def vbox(*items, spacing=8, margins=(0, 0, 0, 0)):
    layout = QVBoxLayout()
    layout.setSpacing(spacing)
    layout.setContentsMargins(*margins)
    for item in items:
        _add(layout, item)
    return layout


def _add(layout, item):
    if item is None:
        return
    if item == 'stretch':
        layout.addStretch(1)
    elif isinstance(item, int):
        layout.addSpacing(item)
    elif isinstance(item, QWidget):
        layout.addWidget(item)
    else:
        layout.addLayout(item)


class Card(QFrame):
    """Rounded surface. ``hover=True`` gives a clickable card with a hover state."""
    clicked = pyqtSignal()

    def __init__(self, parent=None, *, hover=False, padding=16, spacing=10):
        super().__init__(parent)
        self.setProperty('card', 'hover' if hover else 'true')
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding, padding, padding)
        self.body.setSpacing(spacing)
        self._hover = hover
        if hover:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

    def add(self, item):
        _add(self.body, item)
        return item

    def mouseReleaseEvent(self, event):
        if self._hover and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class IconBadge(QWidget):
    """A tinted square with an icon, used on tiles and cards."""

    def __init__(self, icon, color=None, size=36, parent=None):
        super().__init__(parent)
        self._icon, self._color, self._size = icon, color, size
        self.setFixedSize(size, size)
        theme.follow(self, self.update)

    def set_icon(self, icon, color=None):
        self._icon, self._color = icon, color or self._color
        self.update()

    def paintEvent(self, event):
        t = theme.tokens()
        color = QColor(self._color or t.accent)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(color)
        fill.setAlphaF(0.16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(self.rect(), 9, 9)
        inner = int(self._size * 0.52)
        pix = icons.pixmap(self._icon, color.name(), inner, stroke=2.0)
        offset = (self._size - inner) // 2
        painter.drawPixmap(offset, offset, pix)
        painter.end()


class Alert(QFrame):
    """A message in a box of its kind's colour with its icon, as the notifications are: warning yellow with "!",
    error red, information blue, success green (the user, 2026-10-21: "Also have that message as a yellow alert
    message with "!" icon")."""
    ICONS = {'warning': ('alert', 'warning'), 'error': ('alert', 'danger'), 'info': ('info', 'info'),
             'success': ('check', 'success')}

    def __init__(self, kind='warning', text='', parent=None):
        super().__init__(parent)
        self.setObjectName('Alert')
        kind = kind if kind in self.ICONS else 'warning'
        self.setProperty('kind', kind)
        icon, token = self.ICONS[kind]
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 8, 12, 8)
        layout.setSpacing(10)
        self.badge = IconBadge(icon, getattr(theme.tokens(), token), 24)
        layout.addWidget(self.badge, 0, Qt.AlignmentFlag.AlignVCenter)
        self.text = label(text, wrap=True)
        self.text.setObjectName('AlertText')
        layout.addWidget(self.text, 1)

    def setText(self, text):
        self.text.setText(text)


class SearchField(QLineEdit):
    def __init__(self, placeholder='Search', parent=None):
        super().__init__(parent)
        self.setPlaceholderText(placeholder)
        self.setProperty('search', 'true')
        self.setClearButtonEnabled(True)
        theme.follow(self, self.update)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        pix = icons.pixmap('search', theme.tokens().text_faint, 15)
        painter.drawPixmap(9, (self.height() - 15) // 2, pix)
        painter.end()


class EmptyState(QWidget):
    def __init__(self, icon, title, body='', actions=(), parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        badge = IconBadge(icon, theme.tokens().text_muted, 52)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addSpacing(8)
        self.title = label(title, 'h2')
        self.title.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.title)
        self.body = label(body, 'muted', wrap=True)
        self.body.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.body.setMaximumWidth(460)
        layout.addWidget(self.body, 0, Qt.AlignmentFlag.AlignHCenter)
        if actions:
            row = QHBoxLayout()
            row.addStretch(1)
            for action in actions:
                row.addWidget(action)
            row.addStretch(1)
            layout.addSpacing(6)
            layout.addLayout(row)
        layout.addStretch(2)

    def set_text(self, title, body=''):
        self.title.setText(title)
        self.body.setText(breakable(body))


def breakable(text):
    """Let long paths, module names and hex runs wrap instead of being clipped."""
    import re
    return re.sub(r'\S{32,}', lambda m: re.sub(r'([./\\_:])', '\\1\u200b', m.group(0)), str(text))


class PageHeader(QWidget):
    """Title row used inside pages that need their own heading and action buttons."""

    def __init__(self, title, subtitle='', parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        text = QVBoxLayout()
        text.setSpacing(2)
        self.title = label(title, 'h2')
        self.subtitle = label(subtitle, 'muted')
        text.addWidget(self.title)
        if subtitle:
            text.addWidget(self.subtitle)
        layout.addLayout(text)
        layout.addStretch(1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        layout.addLayout(self.actions)

    def add_action(self, widget):
        self.actions.addWidget(widget)
        return widget


# --------------------------------------------------------------------- toasts
def two_lines(metrics, text, width):
    """(``text`` on at most two lines of ``width``, whether it was cut short): broken at the last space that fits
    (anywhere in Japanese), the second line ending with an ellipsis when it is longer still."""
    if metrics.horizontalAdvance(text) <= width:
        return text, False
    fit = len(text)
    while fit > 1 and metrics.horizontalAdvance(text[:fit]) > width:
        fit -= 1
    space = text.rfind(' ', 0, fit + 1)
    cut = space if space > fit // 2 else fit
    first, rest = text[:cut].rstrip(), text[cut:].lstrip()
    second = metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width)
    return first + '\n' + second, second != rest


class Toast(QFrame):
    """A notification: one size for every message, two lines (a longer one cut short, the whole on hover), its box
    tinted by its kind (the user, 2026-10-21: "Have them all a fixed size, and then color the box according to the
    type of message. Green, Yellow, Red etc"; "Make these all 1 line", then 2026-10-24: "Toast messages to be 2
    rows")."""
    KIND_ICONS = {'info': ('info', 'info'), 'success': ('check', 'success'),
                  'warning': ('alert', 'warning'), 'error': ('alert', 'danger')}
    WIDTH = 560                                         # (most messages whole on their two lines)
    TEXT_WIDTH = WIDTH - 12 - 26 - 10 - 10 - 14 - 8     # (less the margins, the badge, the gaps and the close button)
    LINES = 2

    def __init__(self, host, message, kind='info', timeout=4200):
        super().__init__(host)
        self.setObjectName('Toast')
        kind = kind if kind in self.KIND_ICONS else 'info'
        self.setProperty('kind', kind)
        icon_name, token = self.KIND_ICONS[kind]
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 8, 10)
        layout.setSpacing(10)
        badge = IconBadge(icon_name, getattr(theme.tokens(), token), 26)
        layout.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
        text = label('')
        text.setObjectName('ToastText')
        whole = ' '.join(message.split())               # (its own line breaks too: two lines whatever it holds)
        shown, cut = two_lines(text.fontMetrics(), whole, self.TEXT_WIDTH)
        text.setText(shown)
        if cut:                                         # (cut short: the whole on hover)
            text.setToolTip(message)
        text.setFixedSize(self.TEXT_WIDTH, text.fontMetrics().lineSpacing() * self.LINES)
        text.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(text, 1)
        close = tool_button('x', 'Dismiss', self.dismiss, size=14)
        close.setProperty('dismiss', 'true')    # (flat, as it was: theme)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignVCenter)
        self.effect = QGraphicsOpacityEffect(self)
        self.effect.setOpacity(1.0)             # (Qt's own default is 0.7: the page showed through every toast)
        self.setGraphicsEffect(self.effect)
        self.setFixedSize(self.WIDTH, max(26, text.height()) + 20)
        if timeout:
            QTimer.singleShot(timeout + 120 * max(0, len(message) // 40), self.dismiss)

    def dismiss(self):
        if getattr(self, '_closing', False):
            return
        self._closing = True
        fade = QPropertyAnimation(self.effect, b'opacity', self)
        fade.setDuration(180)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.finished.connect(self._finish)
        fade.start()

    def _finish(self):
        host = self.parentWidget()
        self.deleteLater()
        if host is not None:
            QTimer.singleShot(0, lambda h=host: layout_toasts(h))


def layout_toasts(host):
    """``host``'s notifications stacked in its bottom-right corner."""
    try:
        items = [c for c in host.findChildren(Toast, options=Qt.FindChildOption.FindDirectChildrenOnly)
                 if not getattr(c, '_closing', False)]
    except RuntimeError:                        # (the window gone meanwhile)
        return
    y = host.height() - 16
    for item in reversed(items):
        y -= item.height()
        item.move(host.width() - item.width() - 18, y)
        y -= 8


class ToastHost:
    """Mixin for the main window: stacked notifications in the bottom-right corner — of the dialog in front when one
    is open over the window (the user, 2026-10-24: "Have the bottom right corner pop up messages appear above the
    window": they were drawn on the main window, under Manage Part)."""

    def toast(self, message, kind='info', timeout=4200):
        host = self._toast_host()
        item = Toast(host, message, kind, timeout)
        item.show()
        item.raise_()
        layout_toasts(host)
        return item

    def _toast_host(self):
        from PyQt6.QtWidgets import QApplication, QDialog
        for window in (QApplication.activeModalWidget(), QApplication.activeWindow()):
            if isinstance(window, QDialog) and window.isVisible() and window is not self:
                return window
        return self.centralWidget() or self

    def _layout_toasts(self):
        layout_toasts(self.centralWidget() or self)


# -------------------------------------------------------------------- overlay
class BusyOverlay(QWidget):
    """Dims its parent and shows progress for an operation that must finish first."""
    cancel_requested = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('Overlay')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.card = QFrame(self)
        self.card.setObjectName('OverlayCard')
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        self.title = label('', 'h2')
        self.message = label('', 'muted', wrap=True)
        self.message.setMinimumHeight(36)
        self.message.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        self.bar.setFixedHeight(8)
        self.cancel = button('Cancel', clicked=self.cancel_requested.emit)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.cancel)
        layout.addWidget(self.title)
        layout.addWidget(self.message)
        layout.addWidget(self.bar)
        layout.addLayout(row)
        self.card.setFixedWidth(440)
        self.hide()
        parent.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() == QEvent.Type.Resize:
            self._fit()
        return False

    def _fit(self):
        self.setGeometry(self.parent().rect())
        self.card.adjustSize()
        self.card.move((self.width() - self.card.width()) // 2, max(40, (self.height() - self.card.height()) // 2 - 40))

    def start(self, title, message='', cancellable=False):
        self.title.setText(title)
        self.message.setText(message)
        self.bar.setRange(0, 0)
        self.cancel.setVisible(cancellable)
        self.cancel.setEnabled(True)
        self._fit()
        self.show()
        self.raise_()
        self.setFocus()

    def update_progress(self, message, percent):
        if message:
            self.message.setText(message)
        if percent is not None and percent >= 0:
            if self.bar.maximum() == 0:
                self.bar.setRange(0, 1000)
            self.bar.setValue(int(max(0.0, min(100.0, percent)) * 10))

    def stop(self):
        self.hide()

    def paintEvent(self, event):
        painter = QPainter(self)
        shade = QColor(0, 0, 0, 150 if theme.tokens().name == 'dark' else 90)
        painter.fillRect(self.rect(), shade)
        painter.end()

    def mousePressEvent(self, event):
        event.accept()

    def keyPressEvent(self, event):
        event.accept()


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()          # gone at once, not when the deferred delete runs
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def human_size(value):
    value = float(value)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            return f'{value:,.0f} {unit}' if unit == 'B' else f'{value:,.1f} {unit}'
        value /= 1024


# ------------------------------------------------------------------ table row hover
class HoverRowDelegate(QStyledItemDelegate):
    """Item delegate that highlights the whole row under the mouse (tables only hover one cell)."""

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        view = option.widget
        if getattr(view, '_hover_row', None) is not None:
            if index.row() == view._hover_row:
                option.state |= QStyle.StateFlag.State_MouseOver
            else:
                option.state &= ~QStyle.StateFlag.State_MouseOver

    def helpEvent(self, event, view, option, index):
        """Show the full text of a cell that is too narrow for it (unless the model supplies a tooltip)."""
        if (event.type() == QEvent.Type.ToolTip and index.isValid()
                and not index.data(Qt.ItemDataRole.ToolTipRole)):
            text = index.data(Qt.ItemDataRole.DisplayRole)
            if isinstance(text, str) and text and option.fontMetrics.horizontalAdvance(text) + 14 > option.rect.width():
                from PyQt6.QtWidgets import QToolTip
                QToolTip.showText(event.globalPos(), text, view)
                return True
        return super().helpEvent(event, view, option, index)


class _RowHoverTracker(QObject):
    def __init__(self, view):
        super().__init__(view)
        self.view = view
        view._hover_row = -1
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind in (QEvent.Type.MouseMove, QEvent.Type.HoverMove):
            self._set(self.view.indexAt(event.position().toPoint()).row())
        elif kind in (QEvent.Type.Leave, QEvent.Type.HoverLeave):
            self._set(-1)
        elif kind == QEvent.Type.Wheel:
            QTimer.singleShot(0, self._from_cursor)
        return False

    def _from_cursor(self):
        from PyQt6.QtGui import QCursor
        viewport = self.view.viewport()
        position = viewport.mapFromGlobal(QCursor.pos())
        self._set(self.view.indexAt(position).row() if viewport.rect().contains(position) else -1)

    def _set(self, row):
        if row != self.view._hover_row:
            self.view._hover_row = row
            self.view.viewport().update()


class _ColumnFitter(QObject):
    """Keeps a table's columns inside its visible width, so it never scrolls sideways.

    Each column's natural width is its widest content or header (or what ``natural()`` returns).
    Spare room goes to the column the view stretched before (else the last one); when the view is too
    narrow, columns give up width in proportion to how much they can spare (text is elided, never cut off
    by a scroll bar).
    """

    def __init__(self, view, natural=None, fixed=False):
        super().__init__(view)
        self.view, self.natural_fn = view, natural
        self.header = view.horizontalHeader() if hasattr(view, 'horizontalHeader') else view.header()
        self.fixed = fixed           # the columns are placed, never resized or moved by hand
        if fixed:
            self.header.setSectionsMovable(False)
        self.flex = None
        self.equal = ()              # columns that share their room equally (Edit Mode's Part / Editable Text)
        self.widths = {}
        self.model = None
        self._stale = True
        self._pending = False
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.viewport().installEventFilter(self)
        # Signals go to this object's methods, never to lambdas: Python's cycle collector, freeing a list and its model
        # together, cleared a lambda's captured variables first; the model's deletion then made the header and scroll
        # bar signal it, and calling it crashed the app (the user, 2026-10-24: "THE APP WILL CLOSE RANDOMLY WHEN THIS
        # WINDOW IS OPEN, CLOSED"; crash.log: "Garbage-collecting", widgets.py <lambda>). A method's signal is dropped
        # by PyQt once its object is gone.
        self.header.sectionCountChanged.connect(self._signalled)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self._schedule()
        elif event.type() == QEvent.Type.Show:
            self.refit_now()
        return False

    def refit(self):
        self._stale = True
        self._schedule()

    def refit_now(self):
        """Fit before the next paint (shown, refilled): no frame drawn with the old widths, which made a table
        jump as it appeared (the user, 2026-10-20: "a resizing effect"); fitted again once the layout settles."""
        self._stale = True
        try:
            if self.view.isVisible():
                self._fit()
        except RuntimeError:                    # (the view deleted under its model's last reset)
            return
        self._schedule()

    def _schedule(self):
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self._fit)

    def _watch(self):
        model = self.view.model()
        if model is self.model or model is None:
            return
        self.model = model
        model.modelReset.connect(self._reset_signalled)
        for signal in (model.layoutChanged, model.rowsInserted, model.rowsRemoved, model.columnsInserted,
                       model.columnsRemoved):
            signal.connect(self._signalled)

    def _signalled(self, *_):
        self.refit()

    def _reset_signalled(self, *_):
        self.refit_now()

    def _measure(self):
        from PyQt6.QtWidgets import QHeaderView
        header, view = self.header, self.view
        flex = None
        mode = QHeaderView.ResizeMode.Fixed if self.fixed else QHeaderView.ResizeMode.Interactive
        for column in range(header.count()):
            if header.sectionResizeMode(column) == QHeaderView.ResizeMode.Stretch and flex is None:
                flex = column
            if header.sectionResizeMode(column) != mode:
                header.setSectionResizeMode(column, mode)
        header.setStretchLastSection(False)
        if flex is not None:                 # a re-measure finds no Stretch column (all Interactive by then)
            self.flex = flex
        custom = self.natural_fn() if self.natural_fn else {}
        widths = {}
        for column in range(header.count()):
            if header.isSectionHidden(column):
                continue
            widths[column] = custom.get(column) or max(header.sectionSizeHint(column), view.sizeHintForColumn(column), 24)
        self.widths = widths
        self._stale = False

    def _fit(self):
        self._pending = False
        view, header = self.view, self.header
        if not view.isVisible():
            return
        self._watch()
        if self._stale:
            self._measure()
        columns = [c for c in range(header.count()) if not header.isSectionHidden(c)]
        available = view.viewport().width()
        if not columns or available <= 0:
            return
        natural = {c: self.widths.get(c) or header.sectionSizeHint(c) for c in columns}
        widths = dict(natural)
        flex = self.flex if self.flex in columns else columns[-1]
        total = sum(natural.values())
        if total <= available:
            widths[flex] += available - total
        else:
            # Too narrow: the widest columns are capped to a common width (long text elides, with a tooltip);
            # short columns such as sizes and IDs keep their full width.
            minimum = {c: min(natural[c], max(header.sectionSizeHint(c), 36)) for c in columns}

            def capped(level):
                return {c: max(minimum[c], min(natural[c], level)) for c in columns}
            low, high = 0, max(natural.values())
            while low < high:
                middle = (low + high + 1) // 2
                if sum(capped(middle).values()) <= available:
                    low = middle
                else:
                    high = middle - 1
            widths = capped(low)
            difference = available - sum(widths.values())
            if difference > 0:
                widths[flex] += difference
        twins = [c for c in self.equal if c in columns]
        if len(twins) > 1:
            room = sum(widths[c] for c in twins)
            for n, c in enumerate(twins):
                widths[c] = room // len(twins) + (1 if n < room % len(twins) else 0)
        for c in columns:
            if header.sectionSize(c) != widths[c]:
                header.resizeSection(c, widths[c])


def fit_columns(view, natural=None, fixed=False, equal=None):
    """No horizontal scrolling: keep ``view``'s columns within its width (idempotent). ``natural()`` may
    return ``{column: width}`` for columns whose widest value the view cannot see (e.g. large models).
    ``fixed``: the columns cannot be resized or dragged by hand (their places never change). ``equal``: columns
    that share their room equally."""
    fitter = getattr(view, '_fitter', None)
    if fitter is None:
        header = view.horizontalHeader() if hasattr(view, 'horizontalHeader') else view.header()
        if header.isHidden():
            return view
        view._fitter = fitter = _ColumnFitter(view, natural, fixed)
    elif natural is not None:
        fitter.natural_fn = natural
    if equal is not None:
        fitter.equal = tuple(equal)
    fitter.refit()
    return view


def polish_views(root):
    """Row hover and no sideways scrolling for every table / multi-column list under ``root``."""
    from PyQt6.QtWidgets import QTableView, QTreeView
    for table in root.findChildren(QTableView):
        enable_row_hover(table)
        fit_columns(table)
    for tree in root.findChildren(QTreeView):
        if tree.header().count() > 1:
            fit_columns(tree)
    return root


# ------------------------------------------------------------------ availability badges
# One look everywhere availability is shown: Available (green), Unlockable (gold), Hidden (grey).
AVAILABILITY_TEXT = {1: 'Available', -1: 'Unlockable', 0: 'Hidden'}
AVAILABILITY_ROLE = {1: 'avail-on', -1: 'avail-unlock', 0: 'avail-off'}


def availability_colour(state):
    t = theme.tokens()
    return QColor({1: t.success, -1: t.gold, 0: t.text_faint}.get(state, t.text_faint))


def availability_badge(state=None):
    """A QLabel badge for an availability state (1 available, -1 unlockable, 0 hidden); update with
    ``set_availability(badge, state)``."""
    badge = label('', 'avail-off')
    set_availability(badge, state)
    return badge


def set_availability(badge, state):
    badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
    badge.setVisible(state in AVAILABILITY_TEXT)
    if state in AVAILABILITY_TEXT:
        badge.setText(AVAILABILITY_TEXT[state])
        if badge.property('role') != AVAILABILITY_ROLE[state]:
            set_role(badge, AVAILABILITY_ROLE[state])


def availability_pill(rect, font, *, align_right=False):
    """The rectangle paint_availability draws its badge in, within ``rect``."""
    from PyQt6.QtCore import QRect
    from PyQt6.QtGui import QFontMetrics
    width = theme.badge_width(font)                                 # (every pill badge's: Unlockable's)
    height = min(rect.height() - 4, QFontMetrics(theme.badge_font(font)).height() + 4)
    x = rect.right() - width - 2 if align_right else rect.left() + 2
    return QRect(x, rect.top() + (rect.height() - height) // 2, width, height)


def paint_availability(painter, rect, state, *, align_right=False, hover=False):
    """Paint an availability badge into ``rect`` (item views): as the Edited badge — its text size, one height
    (theme.badge_font; text, 1 px of padding and a 1 px border above and below), its width every pill badge's.
    ``hover``: its fill stronger (a badge that is a button: the hover inside the badge only)."""
    from PyQt6.QtCore import QRectF
    if state not in AVAILABILITY_TEXT:
        return
    text = AVAILABILITY_TEXT[state]
    colour = availability_colour(state)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pill = availability_pill(rect, painter.font(), align_right=align_right)
    painter.setFont(theme.badge_font(painter.font()))
    x, top, width, height = pill.x(), pill.y(), pill.width(), pill.height()
    # (the edge drawn inside the box, as a label's border: the badge covers its rows and no more)
    box = QRectF(x + 0.5, top + 0.5, width - 1, height - 1)
    fill = QColor(colour)
    fill.setAlphaF(0.32 if hover else 0.16)
    painter.setPen(QColor(colour))                  # (the edge at full strength, as Edited's)
    painter.setBrush(fill)
    painter.drawRoundedRect(box, 8.5, 8.5)          # (the labels' 9 px corners)
    painter.setPen(colour)
    painter.drawText(QRectF(x, top, width, height), Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


def availability_badge_width(widget):
    """The room a painted availability badge takes (the badge and 2 px a side)."""
    return theme.badge_width(widget.font()) + 4


# ------------------------------------------------------------------ combo boxes
class _ComboBehaviour(QObject):
    """App-wide: a first click on a combo box only selects it (its blue outline); the second click opens the
    list (the user, 2026-10-18: "I don't want the list to open on the first click"); a click on its arrow opens
    it at once (the same day: "when clicking the actual arrow ... to open the list"). A box a
    page shows as selected (property ``selected``: the Arenas page's piece) is selected already: a click opens
    it. Lists show at most 20 rows instead of filling the screen.

    Qt gives a clicked box the focus before the click reaches any filter (so "has it the focus" is always yes by
    then: the first version of this filter never held a list back). The focus that comes with a click is
    noted as it comes (FocusIn, MouseFocusReason, with whether the box was selected then), and the click that
    brought it only selects.

    The wheel (the user, 2026-10-18: "scrolling doesn't work properly with the mouse wheel within the dropdown
    list", then "The mouse scroll doesn't work for dropdown boxes"): over a box that has been clicked (the focus a
    first click gives) the wheel steps through its values; over one only hovered it scrolls the page (the user,
    2026-10-20: "When you hover over a dropdown without clicking on the dropdown box and scroll with the mouse
    scroll, it scrolls through the options. I do not want that"); while the page is being scrolled (a wheel
    elsewhere a moment before) a box the pointer passes over leaves it to the page. An open
    list scrolls smoothly (by pixels, three rows a notch) and the row under the pointer stays the highlighted
    one as it scrolls (Qt left the highlight on the row the pointer was over before, scrolled away). A wheel
    reaches the window (a QWindow) before any widget: only widgets count as the page's scroll (the window
    counted, so every box left every wheel to the page: the user, 2026-10-18, "I am unable to scroll through the
    options with the mouse scroll on one click")."""
    MAX_ROWS = 20
    CLICK = 0.5         # seconds: the press that follows the focus it brought (a later one is a second click)
    SCROLLING = 0.6     # seconds: a wheel within this of the page's last is the page's scroll going on

    def __init__(self, parent=None):
        super().__init__(parent)
        self._page_wheel = self._box_wheel = 0.0

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.Wheel:
            import time
            from PyQt6.QtWidgets import QComboBox
            if not isinstance(obj, QWidget):
                return False                    # (the window, which every wheel reaches first: not the page's)
            now = time.monotonic()
            if isinstance(obj, QComboBox):
                if obj.view().isVisible():
                    return False
                if now - self._page_wheel < self.SCROLLING or not obj.isEnabled() or not obj.hasFocus():
                    self._page_wheel = now
                    event.ignore()
                    return True                 # (the page scrolls: hovering a box does not step it)
                self._box_wheel = now
                return False                    # (the box steps its value)
            view = self._list_of(obj)
            if view is not None:
                return self._smooth_wheel(view, event)
            if now - self._box_wheel > self.SCROLLING:
                self._page_wheel = now
        elif kind == QEvent.Type.FocusIn:
            from PyQt6.QtWidgets import QComboBox
            if isinstance(obj, QComboBox) and event.reason() == Qt.FocusReason.MouseFocusReason:
                import time
                obj.setProperty('koc_click_focus', time.monotonic())
                obj.setProperty('koc_click_selected', obj.property('selected') is True)
        elif kind == QEvent.Type.MouseButtonPress:
            from PyQt6.QtWidgets import QComboBox
            if isinstance(obj, QComboBox) and event.button() == Qt.MouseButton.LeftButton:
                import time
                came = obj.property('koc_click_focus')
                obj.setProperty('koc_click_focus', None)
                if (came is not None and time.monotonic() - came < self.CLICK and obj.isEnabled()
                        and not obj.isEditable() and obj.property('koc_click_selected') is not True
                        and not self._on_arrow(obj, event)):
                    return True                 # (the focus came with this click: selected, not opened)
        elif kind == QEvent.Type.Show and isinstance(obj, QWidget) and \
                obj.metaObject().className() == 'QComboBoxPrivateContainer':
            self._english_items(obj)            # (a list opening: its Japanese items' English on their hover)
        elif kind == QEvent.Type.ToolTip:
            from PyQt6.QtWidgets import QComboBox, QToolTip
            if isinstance(obj, QComboBox) and not obj.toolTip():
                english = _english(obj.currentText())
                if english:                     # (a closed box: its value's English)
                    QToolTip.showText(event.globalPos(), english, obj)
                    return True
        elif kind == QEvent.Type.Polish:
            from PyQt6.QtWidgets import QAbstractItemView, QComboBox, QSplitterHandle, QTableView
            if isinstance(obj, QTableView):
                enable_row_hover(obj)           # (every table, however late it is made: the whole row lit, 2026-10-21)
            if isinstance(obj, QSplitterHandle):
                # The gaps between frames are gaps: no bar lit under the pointer, no resize cursor, no dragging (the
                # user, 2026-10-21: "Disable the blue resize bars between frames"). The pointer passes through.
                obj.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                obj.setCursor(Qt.CursorShape.ArrowCursor)
            if isinstance(obj, QComboBox):
                if obj.maxVisibleItems() > self.MAX_ROWS:
                    obj.setMaxVisibleItems(self.MAX_ROWS)
                obj.view().setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
                # A box's own policy (WheelFocus) gives it the focus when a wheel turns over it, before any filter
                # sees the wheel: hovering would count as a click. Clicks and Tab give it the focus; the wheel not.
                if obj.focusPolicy() == Qt.FocusPolicy.WheelFocus:
                    obj.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        return False

    @staticmethod
    def _english_items(container):
        """Every Japanese item of an opening list with its English on hover, where the page gave it none (the
        user, 2026-10-21: "Allow for english translated hover tooltips in the dropdown boxes")."""
        from PyQt6.QtWidgets import QAbstractItemView, QComboBox
        view = container.findChild(QAbstractItemView)
        combo = container.parent()
        if view is None or view.model() is None:
            return
        model, column = view.model(), combo.modelColumn() if isinstance(combo, QComboBox) else 0
        for row in range(model.rowCount()):
            index = model.index(row, column)
            if index.data(Qt.ItemDataRole.ToolTipRole):
                continue
            english = _english(index.data(Qt.ItemDataRole.DisplayRole))
            if english:
                model.setData(index, english, Qt.ItemDataRole.ToolTipRole)

    @staticmethod
    def _list_of(obj):
        """The open list of a combo box that ``obj`` is the inside of (its view's viewport), or None."""
        from PyQt6.QtWidgets import QAbstractItemView
        view = obj.parent() if isinstance(obj, QWidget) else None
        if not isinstance(view, QAbstractItemView) or view.viewport() is not obj:
            return None
        container = view.parent()
        if container is None or container.metaObject().className() != 'QComboBoxPrivateContainer':
            return None
        return view

    WHEEL_MS = 160      # an open list's wheel scroll is eased over this long (it jumped three rows a notch)

    def _smooth_wheel(self, view, event):
        """An open list scrolled smoothly by the wheel: each notch eases it three rows on (notches in quick
        succession add up) and the row under the pointer is highlighted in the same frame, not one frame after
        (the user, 2026-10-20: "The drawing of the dropdown box values also can be quite stuttery and not smooth").
        A touchpad's own pixel steps are followed as they come."""
        from PyQt6.QtCore import QAbstractAnimation, QEasingCurve, QVariantAnimation
        from PyQt6.QtWidgets import QApplication
        bar = view.verticalScrollBar()
        if event.pixelDelta().y():
            bar.setValue(bar.value() - event.pixelDelta().y())
            self._follow(view)
            return True
        notches = event.angleDelta().y() / 120
        if not notches:
            return False
        # (the animation is the list's child, found by name: a Python attribute on a Qt-made view does not last;
        # each frame goes to this filter's own method, which finds the list as the animation's parent — a lambda
        # holding the list failed in the user's app, 2026-10-22: "() missing 1 required positional argument:
        # 'view'", every frame of a scroll)
        animation = view.findChild(QVariantAnimation, 'koc_wheel')
        if animation is None:
            animation = QVariantAnimation(view)
            animation.setObjectName('koc_wheel')
            animation.setDuration(self.WHEEL_MS)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.valueChanged.connect(self._eased)
        start = bar.value()
        going = animation.state() == QAbstractAnimation.State.Running
        aim = (animation.endValue() if going else start) - notches * QApplication.wheelScrollLines() * max(
            1, view.sizeHintForRow(0))
        aim = max(bar.minimum(), min(bar.maximum(), round(aim)))
        animation.stop()
        if aim != start:
            animation.setStartValue(start)
            animation.setEndValue(aim)
            animation.start()
        return True

    def _eased(self, value):
        """A frame of an open list's eased scroll: the list is the animation's parent."""
        from PyQt6.QtWidgets import QAbstractItemView
        animation = self.sender()
        try:
            view = animation.parent() if animation is not None else None
            if not isinstance(view, QAbstractItemView) or value is None:
                return
            view.verticalScrollBar().setValue(int(value))
        except RuntimeError:                    # (the list gone meanwhile)
            return
        self._follow(view)

    @staticmethod
    def _follow(view):
        """The row under the pointer highlighted, as moving the pointer would (the list scrolled under it)."""
        from PyQt6.QtGui import QCursor
        try:
            if not view.isVisible():
                return
            index = view.indexAt(view.viewport().mapFromGlobal(QCursor.pos()))
        except RuntimeError:                    # (the list gone meanwhile)
            return
        if index.isValid() and index != view.currentIndex() and index.flags() & Qt.ItemFlag.ItemIsEnabled:
            view.setCurrentIndex(index)

    @staticmethod
    def _on_arrow(combo, event):
        """Whether a click is on the box's arrow (which opens the list at once: the user, 2026-10-18)."""
        from PyQt6.QtWidgets import QStyleOptionComboBox
        option = QStyleOptionComboBox()
        option.initFrom(combo)
        option.editable = combo.isEditable()
        option.subControls = QStyle.SubControl.SC_All
        rect = combo.style().subControlRect(QStyle.ComplexControl.CC_ComboBox, option,
                                            QStyle.SubControl.SC_ComboBoxArrow, combo)
        if not rect.isValid() or rect.width() < 8:
            rect = combo.rect().adjusted(combo.width() - 28, 0, 0, 0)
        return rect.adjusted(-4, 0, 0, 0).contains(event.position().toPoint())


def _english(text):
    """The direct English of a Japanese item (model.caption_english), else None."""
    if not text or not isinstance(text, str) or text.isascii():
        return None
    from koctool.model.caption_english import describe
    return describe(text.strip()) or describe(' '.join(text.split()))


class _CopyMenu(QObject):
    """Copy on the right-click menu of every list, table and drop-down (the user, 2026-10-24: "Any table or any list
    that contains text, I would like to be able to copy names from via a right click menu", "Drop down list too"):
    a list with no menu of its own gets Copy (the clicked text) and Copy row; one with its own menu gets them added
    to it (_menu_exec), unless it has a Copy already; a drop-down copies its text."""
    target = None           # (texts for the menu a list's own handler is opening now)

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Type.ContextMenu:
            return False
        from PyQt6.QtWidgets import QAbstractItemView, QComboBox
        try:
            parent = obj.parentWidget() if isinstance(obj, QWidget) else None
            if isinstance(parent, QAbstractItemView) and obj is parent.viewport():
                view, pos = parent, event.pos()
            elif isinstance(obj, QAbstractItemView):
                view, pos = obj, obj.viewport().mapFrom(obj, event.pos())
            else:
                view = None
            if view is not None:
                texts = _view_texts(view, pos)
                policy = view.contextMenuPolicy()
                if policy == Qt.ContextMenuPolicy.CustomContextMenu:
                    _CopyMenu.target = texts            # (the list's own menu, opened right after this)
                    QTimer.singleShot(0, _CopyMenu._clear)
                    return False
                if policy == Qt.ContextMenuPolicy.DefaultContextMenu and texts:
                    _show_copy_menu(texts, event.globalPos())
                    return True
                return False
            if isinstance(obj, QComboBox) and obj.currentText().strip():
                _show_copy_menu({'cell': obj.currentText()}, event.globalPos())
                return True
        except RuntimeError:                    # (a widget gone meanwhile)
            pass
        return False

    @staticmethod
    def _clear():
        _CopyMenu.target = None


def _view_texts(view, pos):
    """{'cell': the clicked item's text, 'row': its row's texts joined by tabs} ({} off the items)."""
    index = view.indexAt(pos)
    if not index.isValid():
        return {}
    cell = str(index.data(Qt.ItemDataRole.DisplayRole) or '').strip()
    model = index.model()
    hidden = getattr(view, 'isColumnHidden', lambda c: False)
    row = [str(model.index(index.row(), c, index.parent()).data(Qt.ItemDataRole.DisplayRole) or '').strip()
           for c in range(model.columnCount(index.parent())) if not hidden(c)]
    row = [t for t in row if t]
    texts = {}
    if cell:
        texts['cell'] = cell
    if len(row) > 1:
        texts['row'] = '\t'.join(row)
    return texts


def _add_copy_actions(menu, texts):
    from PyQt6.QtWidgets import QApplication
    if any(a.text().lower().startswith('copy') for a in menu.actions()):
        return
    if menu.actions():
        menu.addSeparator()
    if texts.get('cell'):
        menu.addAction('Copy', lambda text=texts['cell']: QApplication.clipboard().setText(text))
    if texts.get('row'):
        menu.addAction('Copy row', lambda text=texts['row']: QApplication.clipboard().setText(text))


def _show_copy_menu(texts, position):
    from PyQt6.QtWidgets import QMenu
    menu = QMenu()
    _add_copy_actions(menu, texts)
    if menu.actions():
        _MENU_EXEC[0](menu, position)


_MENU_EXEC = [None]         # (QMenu.exec as Qt has it)


def _menu_exec(menu, *args, **kwargs):
    """QMenu.exec: a list's own right-click menu with Copy added (_CopyMenu)."""
    texts, _CopyMenu.target = _CopyMenu.target, None
    if texts:
        _add_copy_actions(menu, texts)
    return _MENU_EXEC[0](menu, *args, **kwargs)


def install_copy_menus(app):
    """Copy on every list's, table's and drop-down's right-click menu (_CopyMenu): once per application."""
    if getattr(app, '_copy_menus', None) is None:
        from PyQt6.QtWidgets import QMenu
        app._copy_menus = _CopyMenu(app)
        app.installEventFilter(app._copy_menus)
        if _MENU_EXEC[0] is None:
            _MENU_EXEC[0] = QMenu.exec
            QMenu.exec = _menu_exec


def install_combo_behaviour(app):
    if getattr(app, '_combo_behaviour', None) is None:
        app._combo_behaviour = _ComboBehaviour(app)
        app.installEventFilter(app._combo_behaviour)
        # Lists open at once: Qt's own roll-down drew them a strip at a time, stuttering (the user, 2026-10-20).
        app.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)


def install_dialog_polish():
    """Give tables in every dialog the same treatment as pages (applied when a dialog is opened)."""
    from PyQt6.QtWidgets import QDialog
    if getattr(QDialog, '_koc_polished', False):
        return
    original_exec, original_show = QDialog.exec, QDialog.show

    def exec_(self, *args):
        polish_views(self)
        return original_exec(self, *args)

    def show(self):
        polish_views(self)
        original_show(self)
    QDialog.exec, QDialog.show, QDialog._koc_polished = exec_, show, True


def refit_columns(view):
    fitter = getattr(view, '_fitter', None)
    if fitter is not None:
        fitter.refit()


OVERLAY_BAR = 12     # the strip a list keeps free at its right edge for its floating scroll bar


class _OverlayBar(QObject):
    """A list's vertical scroll bar floating over its right edge (the last column keeps OVERLAY_BAR free for
    it), so the columns stay in place whether or not the list scrolls."""

    def __init__(self, view):
        from PyQt6.QtWidgets import QScrollBar
        super().__init__(view)
        self.view = view
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.bar = QScrollBar(Qt.Orientation.Vertical, view)
        self.bar.hide()
        inner = view.verticalScrollBar()
        inner.rangeChanged.connect(self._range_changed)     # (a method, never a lambda: see _ColumnFitter)
        inner.valueChanged.connect(self.bar.setValue)
        self.bar.valueChanged.connect(inner.setValue)
        view.installEventFilter(self)
        view.viewport().installEventFilter(self)
        self._sync()

    def _range_changed(self, *_):
        self._sync()

    def _sync(self):
        inner = self.view.verticalScrollBar()
        self.bar.setRange(inner.minimum(), inner.maximum())
        self.bar.setPageStep(inner.pageStep())
        self.bar.setSingleStep(inner.singleStep())
        self.bar.setValue(inner.value())
        self.bar.setVisible(inner.maximum() > inner.minimum())
        self._place()

    def _place(self):
        area = self.view.viewport().geometry()          # below the header, inside the frame
        width = min(OVERLAY_BAR, self.bar.sizeHint().width())
        self.bar.setGeometry(area.right() - width + 1, area.top(), width, area.height())
        self.bar.raise_()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.LayoutRequest):
            self._sync()
        return False


def overlay_scrollbar(view):
    """Float ``view``'s vertical scroll bar over its right edge (see _OverlayBar); its last column should keep
    OVERLAY_BAR free (the availability badge columns do)."""
    if getattr(view, '_overlay_bar', None) is None:
        view._overlay_bar = _OverlayBar(view)
    return view


class _HideWhenDisabled(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.EnabledChange and obj.parentWidget() is not None:
            obj.setVisible(obj.isEnabled())
        return False


def hide_when_disabled(widget):
    """Revert / Undo / Restore buttons: shown only while there is something to undo (a disabled one is
    hidden instead of greyed out). Call once the widget has a parent."""
    if getattr(widget, '_koc_hide_disabled', None) is None:
        widget._koc_hide_disabled = _HideWhenDisabled(widget)
        widget.installEventFilter(widget._koc_hide_disabled)
    if widget.parentWidget() is not None:
        widget.setVisible(widget.isEnabled())
    return widget


def enable_row_hover(view):
    """Whole-row hover for a QTableView (idempotent). Custom delegates should derive from HoverRowDelegate."""
    if getattr(view, '_row_hover', None) is not None:
        return view
    delegate = view.itemDelegate()
    if type(delegate) is QStyledItemDelegate:   # the view's built-in delegate
        view.setItemDelegate(HoverRowDelegate(view))
    view._row_hover = _RowHoverTracker(view)
    return view
