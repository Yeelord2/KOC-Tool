"""Shared building blocks for catalogue text editors (Game Text, with its option text, and Edit Mode Parts).

* ``CatalogueRow`` / ``CatalogueGroup`` describe rows by stable native ``TextRef``s.
* ``DraftBook`` keeps field-level drafts, the reset (``restore``) set and ISO defaults.
* ``WidthState`` / ``WidthToggle`` implement the per-editor Full ／ Half choice (F8).
  Typed and pasted characters are converted immediately, so drafts store exactly what
  is shown; staging passes text refs as ``restore`` so nothing is re-normalised.
* ``TextRowsView`` is the searchable model/view table with an entry editor below it,
  a live byte counter and per-row actions.
"""
from dataclasses import dataclass
import re
import unicodedata

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QObject, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QKeySequence, QTextCursor
from PyQt6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QPlainTextEdit, QPushButton, QSizePolicy, QTableView, QVBoxLayout, QWidget)

from koctool.model import text_width
from koctool.qt import theme
from koctool.qt.widgets import (HoverRowDelegate, SearchField, button, enable_row_hover, fit_columns, label,
                                overlay_scrollbar, set_role)

TEXT_KINDS = ('part', 'indexed', 'move', 'exe', 'fixed', 'archive_text')


def is_text(ref):
    return ref is not None and ref.kind in TEXT_KINDS


def _disconnect(signal, slot):
    try:
        signal.disconnect(slot)
    except (TypeError, RuntimeError):           # (already gone)
        pass


def display(value):
    # (a script's tab-separated fields with a separator to see: tab stops spread them past the cell's edge, its
    # words cut off; 2026-10-23, every .koctext file checked as the editors show it)
    return str(value).replace('\r', '').replace('\n', ' ↵ ').replace('\t', ' │ ')


def fold(value):
    return unicodedata.normalize('NFKC', str(value)).casefold()


@dataclass(frozen=True)
class CatalogueRow:
    ref: object = None
    label: str = ''
    code: int | None = None
    detail: bool = False
    context: str = ''
    context_ref: object = None
    buttons: tuple = ()
    caption: tuple = None       # a label the game draws as a picture: (caption group, slot) of its caption texture
    availability: object = None  # whether the game offers it (a ref: KOC II's Move Edit rows, move_availability)


@dataclass(frozen=True)
class CatalogueGroup:
    key: str
    title: str
    rows: object
    ref: object = None
    part: int | None = None
    sound: str | None = None
    note: str = ''
    buttons: tuple = ()
    move_names: tuple | None = None
    section: str | None = None  # the option page a list belongs to (Game Text's 'profile' … 'logic'), else None

    def items(self):
        rows = self.rows() if callable(self.rows) else self.rows
        if self.ref is not None:
            rows = (CatalogueRow(self.ref, detail=True,
                                 context='Category name' if self.move_names is not None else ''),) + tuple(rows)
        return tuple(rows)


# --------------------------------------------------------------------- drafts
class Drafts(dict):
    """``pending()`` result: field drafts plus the refs staged without normalising."""

    def __init__(self, values=(), restore=(), extra=None):
        super().__init__(values)
        self.restore = frozenset(restore)
        self.extra = dict(extra or {})


class DraftBook(QObject):
    """Field-level drafts against a catalogue; never touches the project itself."""
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.catalogue = None
        self.drafts = {}
        self.restore = set()
        self._defaults = {}

    def attach(self, catalogue):
        self.catalogue = catalogue
        self._defaults = {}

    def clear(self):
        self.drafts.clear()
        self.restore.clear()
        self.changed.emit()

    def read(self, ref):
        return self.catalogue.read(ref)

    def value(self, ref):
        if ref in self.drafts:
            return self.drafts[ref]
        return self.catalogue.read(ref)

    def original(self, ref):
        if ref not in self._defaults:
            try:
                self._defaults[ref] = self.catalogue.default(ref)
            except (ValueError, KeyError, IndexError, AttributeError):
                self._defaults[ref] = self.catalogue.read(ref)
        return self._defaults[ref]

    def set(self, ref, value, *, restore=None, emit=True):
        """Draft ``value`` exactly. ``restore`` marks an ISO-default reset."""
        if restore is True or is_text(ref):
            self.restore.add(ref)
        elif restore is False:
            self.restore.discard(ref)
        elif ref in self.restore and value != self.original(ref):
            # (set again after a reset: no longer the disc's value — kept marked, Apply put the disc's back over it:
            # Manage Part's chain reset, then found again)
            self.restore.discard(ref)
        if self.catalogue.read(ref) == value:
            self.drafts.pop(ref, None)
            if not is_text(ref) and restore is not True:
                self.restore.discard(ref)
        else:
            self.drafts[ref] = value
        if emit:
            self.changed.emit()

    def reset(self, ref, *, emit=True):
        self.set(ref, self.original(ref), restore=True, emit=emit)

    def status(self, ref):
        """'draft' (not applied), 'modified' (differs from the ISO) or ''."""
        if ref is None:
            return ''
        if ref in self.drafts:
            return 'draft'
        try:
            return 'modified' if self.catalogue.read(ref) != self.original(ref) else ''
        except Exception:
            return ''

    def can_reset(self, ref):
        return ref is not None and not self.added(ref) and self.value(ref) != self.original(ref)

    def added(self, ref):
        """A row the project added (a promotion added on the Promotions page): no disc text to show or go back to."""
        added = getattr(self.catalogue, 'added', None)
        return ref is not None and added is not None and added(ref)

    def pending(self, extra=None):
        values = dict(self.drafts)
        return Drafts(values, {r for r in self.restore if r in values}, extra)


def status_brush(status):
    t = theme.tokens()
    if status == 'draft':
        return QColor(t.changed)
    if status == 'modified':
        return QColor(t.applied)
    if status == 'hidden':
        return QColor(t.hidden)
    return None


# ---------------------------------------------------------------------- width
class WidthState(QObject):
    """Per-editor Full / Half choice. Half needs the project's ASCII font patch."""
    changed = pyqtSignal(str)

    def __init__(self, parent=None, *, install=None):
        super().__init__(parent)
        self.width = 'full'
        self.ascii_installed = False
        self.install = install          # callable(on_done) offering the font installation

    def set_installed(self, installed):
        self.ascii_installed = bool(installed)
        if not installed and self.width == 'half':
            self.width = 'full'
        self.changed.emit(self.width)

    def request(self, width):
        if width == self.width:
            self.changed.emit(self.width)
            return
        if width == 'half' and not self.ascii_installed:
            if self.install:
                self.install(lambda: self.request('half'))
            self.changed.emit(self.width)
            return
        self.width = width
        self.changed.emit(width)

    def toggle(self):
        self.request('half' if self.width == 'full' else 'full')


WIDTH_HELP = ('Full width stores double-byte Latin (Ｅｎｇｌｉｓｈ　１２３), which every font in the game can draw. '
              'Half width stores single-byte ASCII (English 123); it needs the ASCII font support installed in this '
              'project. Typed and pasted characters are converted as you type, so what you see is what is stored. '
              'Japanese text and formatting placeholders such as %d are kept. Toggle with F8.')


class WidthToggle(QFrame):
    """Segmented 'Full ／ Half' control bound to a WidthState."""

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setObjectName('WidthToggle')
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.full = QPushButton('Full')
        self.half = QPushButton('Half')
        for widget, width in ((self.full, 'full'), (self.half, 'half')):
            widget.setCheckable(True)
            widget.setCursor(Qt.CursorShape.PointingHandCursor)
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            widget.clicked.connect(lambda _=False, w=width: self.state.request(w))
            layout.addWidget(widget)
        self.full.setProperty('segment', 'first')             # (the app's segment look: theme.py)
        self.half.setProperty('segment', 'last')
        self.setToolTip(WIDTH_HELP)
        self.script = False
        state.changed.connect(self.sync)
        self.sync()

    def set_script(self, script):
        self.script = bool(script)
        self.sync()

    def sync(self, *_):
        width = self.state.width
        self.full.setChecked(width == 'full' and not self.script)
        self.half.setChecked(width == 'half' and not self.script)
        self.full.setEnabled(not self.script)
        self.half.setEnabled(not self.script)
        if self.script:
            self.setToolTip('Script text is stored exactly as typed: commands, separators and ASCII stay unchanged.')
        elif not self.state.ascii_installed:
            self.setToolTip(WIDTH_HELP + '\n\nHalf width is not installed in this project yet; choosing it offers to '
                                         'install the ASCII font support.')
        else:
            self.setToolTip(WIDTH_HELP)


_PARTIAL_TOKEN = re.compile(r'%(?:\d+\$?)?[-+ #0]*(?:\d+|\*)?(?:\.(?:\d+|\*)?)?[hlLjzt]*$')


def convert_typed(text, start, end, width, *, protect=False):
    """Convert only text[start:end] (what was just typed or pasted)."""
    if start >= end:
        return text
    tokens = [(m.start(), m.end()) for m in text_width.FORMAT_TOKEN.finditer(text)] if width else []
    out = list(text)
    table = text_width.FULL if width == 'full' else text_width.HALF if width == 'half' else None
    for i in range(start, min(end, len(text))):
        char = text_width.canonical(text[i])
        if table is not None:
            in_token = any(a <= i < b for a, b in tokens)
            partial = protect and width == 'full' and _PARTIAL_TOKEN.search(text[:i + 1]) is not None
            if in_token or partial:
                char = char.translate(text_width.HALF)
            else:
                char = char.translate(table)
        out[i] = char
    return ''.join(out)


def typed_range(old, new):
    """(start, end) of the inserted text in ``new`` relative to ``old``."""
    prefix = 0
    limit = min(len(old), len(new))
    while prefix < limit and old[prefix] == new[prefix]:
        prefix += 1
    suffix = 0
    while suffix < limit - prefix and old[len(old) - 1 - suffix] == new[len(new) - 1 - suffix]:
        suffix += 1
    return prefix, len(new) - suffix


class WidthLineEdit(QLineEdit):
    """Single-line field converting typed/pasted characters to the editor's width."""

    def __init__(self, state, parent=None, *, script=False, protect=False):
        super().__init__(parent)
        self.state, self.script, self.protect = state, script, protect
        self._last = ''
        self.textEdited.connect(self._edited)

    def setText(self, text):
        self._last = text
        super().setText(text)

    def _edited(self, text):
        start, end = typed_range(self._last, text)
        width = None if self.script else self.state.width
        converted = convert_typed(text, start, end, width, protect=self.protect)
        self._last = converted
        if converted != text:
            position = self.cursorPosition()
            super().setText(converted)
            self.setCursorPosition(position)

    def convert_all(self, width):
        self.setText(text_width.convert(self.text(), width))


class WidthTextEdit(QPlainTextEdit):
    """Multi-line entry field; Enter commits, Shift+Enter inserts a line break."""
    submitted = pyqtSignal()
    cancelled = pyqtSignal()

    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.script = False
        self.protect = False
        self.single_line = False
        self._converting = False
        self.setTabChangesFocus(True)
        self.document().contentsChange.connect(self._contents)

    def setPlainText(self, text):
        """Programmatic loads show stored text unchanged; only typing converts."""
        # (a script line's tab-separated fields a few spaces apart, not on the default 80 px stops that wrapped one
        # line of numbers into a grid)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(' ') * 4)
        self._converting = True
        try:
            super().setPlainText(text)
        finally:
            self._converting = False

    def _contents(self, position, removed, added):
        if self._converting or not added:
            return
        text = self.toPlainText()
        width = None if self.script else self.state.width
        converted = convert_typed(text, position, position + added, width, protect=self.protect)
        if converted == text:
            return
        self._converting = True
        try:
            cursor = QTextCursor(self.document())
            cursor.joinPreviousEditBlock()
            for i in range(position, min(position + added, len(text))):
                if converted[i] != text[i]:
                    cursor.setPosition(i)
                    cursor.setPosition(i + 1, QTextCursor.MoveMode.KeepAnchor)
                    cursor.insertText(converted[i])
            cursor.endEditBlock()
        finally:
            self._converting = False

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier and not self.single_line:
                self.textCursor().insertText('\n')
            else:
                self.submitted.emit()
            return
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            return
        super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        text = source.text()
        if self.single_line:
            text = text.replace('\r', '').replace('\n', ' ')
        self.textCursor().insertText(text)


class ByteCounter(QWidget):
    """'used / limit bytes', red when the text does not fit."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.text = label('', 'faint')
        layout.addWidget(self.text)
        self.limit = text_width.Limit(None)

    def update_value(self, value, limit=None):
        if limit is not None:
            self.limit = limit
        used, bad = text_width.byte_length(value)
        over = self.limit.over(used, len(value)) or bool(bad)
        self.text.setText(self.limit.describe(used))
        set_role(self.text, 'error' if over else 'faint')
        tip = 'Shift-JIS bytes used by this text'
        if self.limit.note:
            tip += f'. {self.limit.note}.'
        self.text.setToolTip(tip)
        return not over


# --------------------------------------------------------------------- table
AVAIL_STATE_ROLE = Qt.ItemDataRole.UserRole + 4     # an availability badge's state: 1 available, -1 unlockable, 0 hidden
ADDED_TIP = 'Not on the disc: a row the project added (a promotion added on the Promotions page)'


class AvailabilityBadgeDelegate(HoverRowDelegate):
    """The third column's availability badge (as the part lists draw theirs), the whole row lit under the pointer."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        state = index.data(AVAIL_STATE_ROLE)
        if state is not None:
            from koctool.qt.widgets import paint_availability
            paint_availability(painter, option.rect, state)


class TextRowsModel(QAbstractTableModel):
    DEFAULT, EDIT, CONTEXT = range(3)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        self.group = None
        self.rows = []
        self.context_title = ''

    def set_rows(self, group, rows, context_title=''):
        self.beginResetModel()
        self.group, self.rows, self.context_title = group, list(rows), context_title
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return ('Default text', 'Editable text', self.context_title)[section]
        if orientation == Qt.Orientation.Vertical and role == Qt.ItemDataRole.DisplayRole:
            return f'{section + 1}'
        return None

    def row(self, index):
        return self.rows[index.row()] if index.isValid() and index.row() < len(self.rows) else None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        row = self.row(index)
        if row is None:
            return None
        book = self.host.book
        column = index.column()
        if column == self.CONTEXT and row.availability is not None:
            # (whether the game offers it: its badge, clicked to change; KOC II's Move Edit rows, the user,
            # 2026-10-22, "Show all the hidden moves in the move lists and have the availability flag")
            if role == AVAIL_STATE_ROLE:
                return self.host.availability_state(row)
            if role == Qt.ItemDataRole.ToolTipRole:
                return self.host.availability_tip(row)
            if role == Qt.ItemDataRole.BackgroundRole:
                return status_brush(book.status(row.availability))
            return None
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole, Qt.ItemDataRole.EditRole):
            try:
                if column == self.DEFAULT:
                    value = book.original(row.ref) if row.ref is not None else self.host.label_text(row, True)
                elif column == self.EDIT:
                    value = book.value(row.ref) if row.ref is not None else self.host.label_text(row, False)
                elif not self.context_title:
                    # (the third column kept on every list for one width everywhere, blank where it has no title:
                    # a row's English context is its hover, never a column; the user, 2026-10-21)
                    return None
                else:
                    value = self.host.context_value(self.group, row)
            except Exception as exc:
                value = f'⚠ {exc}'
            if role == Qt.ItemDataRole.EditRole:
                return value
            if column == self.DEFAULT and book.added(row.ref):
                return ADDED_TIP if role == Qt.ItemDataRole.ToolTipRole else ''
            if role == Qt.ItemDataRole.ToolTipRole:
                # (the whole of a long text, and the English of the game's text: every text column has it on hover,
                # none has an English column; the user, 2026-10-21, "There should be NO english columns!", "ALL
                # DEFAULT TEXT COLUMNS ... TO HAVE ENGLISH HOVER TOOLTIPS")
                lines = [value] if len(value) > 40 or '\n' in value else []
                if column in (self.DEFAULT, self.EDIT):
                    english = self.host.english(self.group, row, value, column == self.DEFAULT)
                    if english and english != display(value):
                        lines.append(english)
                return '\n'.join(lines) or None
            return display(value)
        if role == Qt.ItemDataRole.BackgroundRole and (row.ref is not None or row.caption is not None):
            brush = status_brush(book.status(row.ref) if row.ref is not None else self.host.label_status(row))
            if brush is not None:
                return brush
        # (a skill's description lines, 【条件】/【効能】/【備考】, in the rows' own plain text like every other row: no
        # grey, no italic; the user, 2026-10-21, "What's with the text here? Appearing grey and also editable text
        # italic?". Only a row that cannot be edited is faint.)
        if role == Qt.ItemDataRole.ForegroundRole and row.caption is None:
            if row.ref is None or not self.host.editable(row.ref):
                return QColor(theme.tokens().text_faint)
        return None

    def flags(self, index):
        flags = super().flags(index)
        row = self.row(index)
        if row is not None and index.column() == self.EDIT and row.ref is not None and self.host.editable(row.ref):
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def refresh_rows(self, first=0, last=None):
        if not self.rows:
            return
        last = len(self.rows) - 1 if last is None else last
        self.dataChanged.emit(self.index(first, 0), self.index(last, 2))


class TextDelegate(HoverRowDelegate):
    """Inline cell editor with width conversion and edit-time validation."""

    def __init__(self, view):
        super().__init__(view.table)
        self.view = view

    def createEditor(self, parent, option, index):
        row = self.view.model.row(index)
        host = self.view.host
        editor = WidthLineEdit(host.widths, parent, script=host.is_script(row.ref), protect=host.protect(row.ref))
        editor.setFrame(False)
        return editor

    def setEditorData(self, editor, index):
        value = index.data(Qt.ItemDataRole.EditRole) or ''
        editor.setText(value)
        editor.selectAll()

    def setModelData(self, editor, model, index):
        row = self.view.model.row(index)
        if row is not None:
            self.view.commit(row, editor.text())


class TextTable(QTableView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setAlternatingRowColors(True)
        self.setWordWrap(False)
        self.setShowGrid(False)
        self.verticalHeader().setDefaultSectionSize(28)
        # (the row numbers one width however many there are, and the scroll bar floating over the right edge: a long
        # list's columns as wide as a short one's; the user, 2026-10-21, "All these columns need to be the same size
        # in every page")
        self.verticalHeader().setFixedWidth(52)
        overlay_scrollbar(self)
        self.verticalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setStretchLastSection(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        enable_row_hover(self)
        fit_columns(self)


class OneLineLabel(QLabel):
    """A label on one line, cut short with … rather than wrapping, so the Row frame is one height whatever the row (the
    whole text is on its hover)."""

    def __init__(self, role):
        super().__init__()
        self.setProperty('role', role)
        self.full = ''
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    def setText(self, text):
        self.full = text or ''
        self._elide()

    def text(self):
        return self.full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, max(10, self.width())))


class ClampedLabel(QLabel):
    """A wrapped label always ``lines`` lines tall, a longer text cut short with … (the whole on its hover): the Row
    frame's message line, so no message makes the frame taller or moves its buttons (the user, 2026-10-21: "Why have
    all the buttons etc all changed positions")."""

    def __init__(self, role, lines=2):
        super().__init__()
        self.setProperty('role', role)
        self.lines = lines
        self.full = ''
        self.setWordWrap(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.fontMetrics().lineSpacing() * lines)

    def setText(self, text):
        self.full = text or ''
        self.setToolTip(self.full)
        self._fit()

    def text(self):
        return self.full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (event.Type.FontChange, event.Type.StyleChange):
            self._fit()

    def _fit(self):
        metrics = self.fontMetrics()
        limit = metrics.lineSpacing() * self.lines
        if self.height() != limit:
            self.setFixedHeight(limit)
        width = max(10, self.width())

        def fits(text):
            return metrics.boundingRect(QRect(0, 0, width, 1 << 20), int(Qt.TextFlag.TextWordWrap), text).height() <= limit
        shown = self.full
        if shown and not fits(shown):
            low, high = 0, len(shown)
            while low < high:
                middle = (low + high + 1) // 2
                if fits(shown[:middle].rstrip() + '…'):
                    low = middle
                else:
                    high = middle - 1
            shown = shown[:low].rstrip() + '…'
        super().setText(shown)


class EntryEditor(QFrame):
    """The selected row's text field, width toggle, live byte counter and actions."""

    def __init__(self, view, parent=None):
        super().__init__(parent)
        self.view = view
        host = view.host
        self.setProperty('card', 'true')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = label('', 'h2')
        self.title.setStyleSheet('font-size: 11pt;')
        self.kind = label('', 'badge')
        top.addWidget(self.title)
        top.addWidget(self.kind)
        top.addStretch(1)
        # (the bytes used on the text box's hover, not beside it: the user, 2026-10-21, "Remove the byte counter
        # from the Row frame too")
        self.counter = ByteCounter(self)
        self.counter.hide()
        self.toggle = WidthToggle(host.widths)
        top.addWidget(self.toggle)
        layout.addLayout(top)
        # (the original on one line: a long one wrapped and made the frame taller on some rows than on others; the
        # user, 2026-10-22, "I need everything in the main text section to be laid out like the "Profile" page")
        self.default = OneLineLabel('muted')
        layout.addWidget(self.default)
        self.field = WidthTextEdit(host.widths)
        self.field.setFixedHeight(64)
        self.field.setPlaceholderText('Select a row to edit its text')
        layout.addWidget(self.field)
        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.error = ClampedLabel('error')
        bottom.addWidget(self.error, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        bottom.addLayout(self.actions)
        self.convert_button = button('Convert', 'repeat', variant='ghost',
                                     tooltip='Convert this entry’s Latin characters to the selected width')
        self.convert_button.clicked.connect(self.convert_row)
        self.reset_button = button('Reset', 'undo', variant='ghost', tooltip='Restore the original ISO text')
        self.reset_button.clicked.connect(lambda: self.view.reset_current())
        bottom.addWidget(self.convert_button)
        bottom.addWidget(self.reset_button)
        layout.addLayout(bottom)
        self.row = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self.commit)
        self.field.textChanged.connect(self._changed)
        self.field.submitted.connect(self.commit)
        self.field.cancelled.connect(lambda: self.load(self.row))
        # (let go of the width setting when this Row frame goes: a list rebuilt left it updating a deleted button —
        # "wrapped C/C++ object of type QPushButton has been deleted", the user's log)
        sync = lambda *_: self._sync_convert()      # noqa: E731
        host.widths.changed.connect(sync)
        self.destroyed.connect(lambda *_, signal=host.widths.changed: _disconnect(signal, sync))
        self._extra = []
        self.load(None)

    def _sync_convert(self):
        try:
            width = self.view.host.widths.width
            self.convert_button.setText('To full width' if width == 'full' else 'To half width')
        except RuntimeError:                        # (the frame gone meanwhile)
            pass

    def load(self, row):
        self._timer.stop()
        self.row = row
        host = self.view.host
        for widget in self._extra:
            widget.hide()
            self.actions.removeWidget(widget)
            widget.deleteLater()
        self._extra = []
        self._sync_convert()
        if row is None:
            self.title.setText('No row selected')
            self.kind.hide()
            self.default.setText('')
            self._set_field('', False)
            self.counter.hide()
            self.reset_button.setEnabled(False)
            self.convert_button.setEnabled(False)
            self.error.setText('')
            return
        ref = row.ref
        group = self.view.group
        title = host.row_title(row, self.view.position_of(row), group)
        self.title.setText(title)
        # (and what the row is, its rule, where its file has a layout: model.text_formats' tip)
        tip = getattr(host, 'row_tip', lambda r: '')(row)
        self.title.setToolTip('\n'.join(bit for bit in (host.english(group, row, title, False) or '', tip) if bit))
        # (a badge only for script text: none for a label, as no other Row frame has one; the user, 2026-10-21, "This
        # should be like the other pages. No Row label")
        kind = host.describe_ref(ref) if ref is not None else ''
        self.kind.setText(kind)
        self.kind.setVisible(bool(kind))
        editable = ref is not None and host.editable(ref)
        script = ref is not None and host.is_script(ref)
        self.toggle.set_script(script or not editable)
        self.field.script = script
        self.field.protect = ref is not None and host.protect(ref)
        self.field.single_line = ref is not None and ref.kind == 'part'
        original = host.book.original(ref) if ref is not None else host.label_text(row, True)
        added = host.book.added(ref)
        self.default.setText('Original: none (added by the project)' if added else
                             f'Original: {display(original) or "(empty)"}')
        whole = str(original or '')
        self.default.setToolTip(ADDED_TIP if added else
                                '\n'.join(bit for bit in (whole if len(whole) > 40 or '\n' in whole else '',
                                                          host.english(group, row, original, True) or '') if bit))
        value = host.book.value(ref) if ref is not None else host.label_text(row, False)
        self._set_field(value, editable)
        if ref is not None:
            try:
                self.counter.update_value(value, host.limit(ref))
            except Exception:
                self.counter.update_value(value, text_width.Limit(None))
        self._counted(ref is not None)
        self.reset_button.setEnabled(ref is not None and editable and host.book.can_reset(ref))
        self.convert_button.setEnabled(editable and not script)
        if ref is not None and not editable:
            self.error.setText(host.readonly_reason(ref))
            set_role(self.error, 'faint')
        else:
            self._idle()
        for text, icon, callback, enabled, tip in host.row_actions(self.view.group, row):
            widget = button(text, icon, clicked=callback, tooltip=tip)
            widget.setEnabled(enabled)
            self.actions.addWidget(widget)
            self._extra.append(widget)

    def _idle(self):
        """The message line with nothing wrong: empty (a list's note is on the text box's hover, never in the line:
        a long one squeezed the Row frame's buttons out of place; the user, 2026-10-21, "Why have all the buttons
        etc all changed positions")."""
        self.error.setText('')
        set_role(self.error, 'error')

    def _note(self):
        """The list's note, on a page that shows no notes over its lists (they moved the search and the table)."""
        group = self.view.group
        return group.note if group is not None and not self.view.notes else ''

    def _counted(self, shown):
        """The text box's hover: the bytes the text uses of its room, and the list's note."""
        lines = [f'{self.counter.text.text()} (Shift-JIS)' if shown else '', self._note()]
        self.field.setToolTip('\n'.join(line for line in lines if line))

    # A script line's tabs as the table shows them (a tab stop hid the gap where a field ended near one: "12何もしない");
    # typed back into tabs. No text of the three games holds "│" (checked 2026-10-23).
    TAB_SHOWN = ' │ '

    def _set_field(self, value, editable):
        self.field.blockSignals(True)
        self.field.setPlainText(value.replace('\t', self.TAB_SHOWN) if self.field.script else value)
        self.field.blockSignals(False)
        self.field.setReadOnly(not editable)
        self.field.setEnabled(self.row is not None)

    def text(self):
        """The field's text as it is stored (a script line's separators its tabs again)."""
        value = self.field.toPlainText()
        return value.replace(self.TAB_SHOWN, '\t') if self.field.script else value

    def _changed(self):
        if self.row is None or self.row.ref is None or self.field.isReadOnly():
            return
        value = self.text()
        host = self.view.host
        self.counter.update_value(value)
        self._counted(True)
        message = host.check(self.row.ref, value)
        if message:
            self.error.setText(self.view.row_message(self.row, message))
            set_role(self.error, 'error')
        else:
            self._idle()
        if not message:
            self._timer.start()
        else:
            self._timer.stop()

    def commit(self):
        self._timer.stop()
        if self.row is None or self.row.ref is None or self.field.isReadOnly():
            return True
        value = self.text()
        if value == self.view.host.book.value(self.row.ref):
            return True
        return self.view.commit(self.row, value, quiet=True)

    def uncommitted(self):
        """True while the field holds typed text that is not yet a draft."""
        if self.row is None or self.row.ref is None or self.field.isReadOnly():
            return False
        try:
            return self.text() != self.view.host.book.value(self.row.ref)
        except Exception:
            return False

    def pending_problem(self):
        """Message naming the row when the field holds text that cannot be stored."""
        if self.row is None or self.row.ref is None or self.field.isReadOnly():
            return ''
        value = self.text()
        if value == self.view.host.book.value(self.row.ref):
            return ''
        message = self.view.host.check(self.row.ref, value)
        return self.view.row_message(self.row, message) if message else ''

    def convert_row(self):
        if self.row is None or self.row.ref is None:
            return
        width = self.view.host.widths.width
        value = text_width.convert(self.field.toPlainText(), width)
        self.field.setPlainText(value)
        self.commit()


class TextRowsView(QWidget):
    """Search + table + entry editor for one CatalogueGroup at a time."""
    row_selected = pyqtSignal(object, object)      # group, row
    CONTEXT_WIDTH = 140     # the third column's (Input, Text type …): every list's the same

    def __init__(self, host, parent=None, *, editor=True, limit=None):
        super().__init__(parent)
        self.host = host
        self.group = None
        self.all_rows = ()
        self.limit = limit
        self.notes = True           # (a list's note over its search; False: on its Row frame's text box's hover)
        self.keep_context = False   # (True: the third column on every list, blank where it has none: one layout)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.heading = label('', 'h2')
        head.addWidget(self.heading)
        head.addStretch(1)
        self.count = label('', 'faint')
        head.addWidget(self.count)
        layout.addLayout(head)
        self.note = label('', 'muted', wrap=True)
        self.note.hide()
        layout.addWidget(self.note)
        self.search = SearchField('Search default or edited text')
        layout.addWidget(self.search)
        self.model = TextRowsModel(host, self)
        self.table = TextTable()
        self.table.setModel(self.model)
        self.table.setItemDelegateForColumn(TextRowsModel.EDIT, TextDelegate(self))
        self.table.setItemDelegateForColumn(TextRowsModel.CONTEXT, AvailabilityBadgeDelegate(self.table))
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        # One width for each column whatever a list holds: the third (Input, Text type …) fixed, Default text and
        # Editable text sharing the rest equally (the user, 2026-10-21: "Default Text and Editable Text columns both
        # to be the same size too", then "All these columns need to be the same size in every page": the third
        # sized itself to each list's text and moved the other two).
        fit_columns(self.table, natural=lambda: {TextRowsModel.DEFAULT: 80, TextRowsModel.EDIT: 80,
                                                 TextRowsModel.CONTEXT: self.CONTEXT_WIDTH},
                    equal=(TextRowsModel.DEFAULT, TextRowsModel.EDIT))
        self.table.selectionModel().currentRowChanged.connect(self._current)
        self.table.customContextMenuRequested.connect(self._menu)
        self.table.doubleClicked.connect(self._double_clicked)
        self.table.clicked.connect(self._clicked)
        layout.addWidget(self.table, 1)
        self.editor = EntryEditor(self) if editor else None
        if self.editor:
            layout.addWidget(self.editor)
        self._filter = QTimer(self)
        self._filter.setSingleShot(True)
        self._filter.setInterval(160)
        self._filter.timeout.connect(self.apply_filter)
        self.search.textChanged.connect(lambda *_: self._filter.start())
        host.book.changed.connect(self.refresh_values)

    # ------------------------------------------------------------- content
    def set_group(self, group, *, keep_search=False):
        if self.editor:
            self.editor.commit()
        self.group = group
        if not keep_search:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        if group is None:
            self.heading.setText('')
            self.note.hide()
            self.all_rows = ()
            self.model.set_rows(None, ())
            self._after_rows(None)
            return
        self.heading.setText(self.host.group_title(group))
        self.note.setText(group.note)
        self.note.setVisible(bool(group.note) and self.notes)
        try:
            self.all_rows = group.items()
        except Exception as exc:
            self.all_rows = ()
            self.note.setText(f'This text could not be read: {exc}')
            self.note.show()
        self._haystack = None
        self.apply_filter(select_first=True)

    def _searched(self):
        """[(row, its texts folded for the search)], made once per list and again after an edit (a list of 198,909
        rows — KOC II's name entry dictionary, shown whole — searched in a blink, not two seconds a search)."""
        if getattr(self, '_haystack', None) is None:
            book, found = self.host.book, []
            for row in self.all_rows:
                try:
                    texts = ((book.original(row.ref), book.value(row.ref)) if row.ref is not None else
                             (self.host.label_text(row, True), self.host.label_text(row, False), row.label))
                except Exception:
                    texts = ()
                found.append((row, '\n'.join(fold(t) for t in (*texts, row.context))))
            self._haystack = found
        return self._haystack

    def context_title(self):
        group = self.group
        if group is None:
            return ''
        if any(r.buttons for r in self.all_rows[:400]):
            return 'Input'
        if any(r.availability is not None for r in self.all_rows[:400]):
            return 'Availability'
        if group.move_names is not None:
            return 'Text type'
        if group.part and any(r.context or r.context_ref for r in self.all_rows[:400]):
            return 'Attire' if group.part in (6, 11, 17) else 'Context'
        return ''                   # (a list's rows' English is their hover, never a column)

    def apply_filter(self, select_first=False):
        current = self.current_row()
        needle = fold(self.search.text().strip())
        rows = []
        truncated = False
        for row, haystack in (self._searched() if needle else ((row, '') for row in self.all_rows)):
            if needle and needle not in haystack:
                continue
            if self.limit is not None and len(rows) >= self.limit:
                truncated = True
                break
            rows.append(row)
        title = self.context_title()
        self.model.set_rows(self.group, rows, title)
        self.table.setColumnHidden(2, not title and not self.keep_context)
        total = len(self.all_rows)
        self.count.setText(f'{len(rows):,} of {total:,} entries' + (' · refine the search to see more' if truncated else ''))
        self.search.setToolTip(self.count.text() if self.count.isHidden() else '')    # (a page without the line)
        target = current if (current in rows and not select_first) else None
        if target is None and rows:
            target = next((r for r in rows if self.host.prefer_row(self.group, r)), rows[0])
        self._after_rows(target)

    def _after_rows(self, target):
        if target is not None:
            row = self.model.rows.index(target)
            self.table.selectRow(row)
            self.table.scrollTo(self.model.index(row, 0))
            self._current(self.model.index(row, 0), QModelIndex())
        else:
            if self.editor:
                self.editor.load(None)
            self.row_selected.emit(self.group, None)

    def refresh_values(self):
        self._haystack = None                   # (an edit: the search reads the texts again)
        self.model.refresh_rows()

    def current_row(self):
        return self.model.row(self.table.currentIndex())

    def position_of(self, row):
        try:
            return self.all_rows.index(row) + (0 if self.group and self.group.ref is not None else 1)
        except ValueError:
            return None

    def _current(self, current, previous):
        row = self.model.row(current)
        if self.editor:
            problem = self.editor.pending_problem()
            if problem:
                self.host.toast(f'Not stored — {problem}', 'warning')
            else:
                self.editor.commit()
            self.editor.load(row)
        self.row_selected.emit(self.group, row)

    def _clicked(self, index):
        """A click on an availability badge changes it (Available → Hidden → the game's unlock, as the part lists)."""
        row = self.model.row(index)
        if row is not None and row.availability is not None and index.column() == TextRowsModel.CONTEXT:
            self.host.cycle_availability(row)

    def _double_clicked(self, index):
        """A picture label's Editable text: written anew by the host (a text record's is edited in its cell)."""
        row = self.model.row(index)
        if row is not None and row.ref is None and row.caption is not None and index.column() == TextRowsModel.EDIT:
            self.host.change_label(row)

    def select_ref(self, ref):
        for i, row in enumerate(self.model.rows):
            if row.ref == ref:
                self.table.selectRow(i)
                self.table.scrollTo(self.model.index(i, 0))
                return True
        return False

    # -------------------------------------------------------------- editing
    def row_message(self, row, message):
        number = self.position_of(row)
        name = display(self.host.book.original(row.ref))[:32] if row.ref is not None else ''
        where = f'Row {number}' if number else 'This entry'
        return f'{where} “{name}”: {message}' if name else f'{where}: {message}'

    def commit(self, row, value, *, quiet=False):
        """Draft ``value`` for ``row`` after validating it; True when stored."""
        if row is None or row.ref is None:
            return False
        message = self.host.check(row.ref, value)
        if message:
            text = self.row_message(row, message)
            if self.editor and self.editor.row == row:
                self.editor.error.setText(text)
                set_role(self.editor.error, 'error')
            if not quiet:
                self.host.toast(text, 'warning')
            return False
        self.host.draft_text(row.ref, value)
        if self.editor and self.editor.row == row:
            self.editor.reset_button.setEnabled(self.host.book.can_reset(row.ref))
            self.editor.error.setText('')
            self.editor.title.setText(self.host.row_title(row, self.position_of(row), self.group))  # (its text)
            if self.editor.text() != value:
                self.editor.load(row)
        return True

    def reset_current(self):
        row = self.current_row()
        if row is not None and row.ref is not None:
            self.host.reset_row(self.group, row)
            if self.editor:
                self.editor.load(row)

    def convert_current(self, width):
        row = self.current_row()
        if row is None or row.ref is None or not self.host.editable(row.ref) or self.host.is_script(row.ref):
            return
        value = text_width.convert(self.host.book.value(row.ref), width)
        if self.commit(row, value) and self.editor:
            self.editor.load(row)

    def _menu(self, point):
        index = self.table.indexAt(point)
        row = self.model.row(index)
        if row is None:
            return
        self.table.selectRow(index.row())
        menu = QMenu(self)
        editable = row.ref is not None and self.host.editable(row.ref)
        edit = menu.addAction('Edit text')
        edit.setEnabled(editable)
        edit.triggered.connect(lambda: self.table.edit(self.model.index(index.row(), TextRowsModel.EDIT)))
        script = row.ref is not None and self.host.is_script(row.ref)
        for width, title in (('full', 'Convert to full width'), ('half', 'Convert to half width')):
            action = menu.addAction(title)
            action.setEnabled(editable and not script and (width == 'full' or self.host.widths.ascii_installed))
            action.triggered.connect(lambda _=False, w=width: self.convert_current(w))
        reset = menu.addAction('Reset to original')
        reset.setEnabled(editable and self.host.book.can_reset(row.ref))
        reset.triggered.connect(self.reset_current)
        menu.addSeparator()
        copy = menu.addAction('Copy text')
        copy.triggered.connect(lambda: self._copy(row))
        paste = menu.addAction('Paste text')
        paste.setEnabled(editable)
        paste.triggered.connect(lambda: self._paste(row))
        extra = self.host.context_actions(self.group, row)
        if extra:
            menu.addSeparator()
            for text, callback, enabled in extra:
                action = menu.addAction(text)
                action.setEnabled(enabled)
                action.triggered.connect(callback)
        menu.exec(self.table.viewport().mapToGlobal(point))

    def _copy(self, row):
        from PyQt6.QtWidgets import QApplication
        value = self.host.book.value(row.ref) if row.ref is not None else row.label
        QApplication.clipboard().setText(value)

    def _paste(self, row):
        from PyQt6.QtWidgets import QApplication
        text = QApplication.clipboard().text()
        if text and not self.host.is_script(row.ref):
            current = self.host.book.value(row.ref)
            text = convert_typed(text, 0, len(text), self.host.widths.width, protect=self.host.protect(row.ref))
            if current == text:
                return
        self.commit(row, text)
        if self.editor and self.editor.row == row:
            self.editor.load(row)


class GroupRail(QListWidget):
    """Category list beside a text table."""
    group_chosen = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('GroupRail')
        self.groups = []
        self.setMinimumWidth(170)
        self.setMaximumWidth(260)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.currentRowChanged.connect(self._chosen)

    def set_groups(self, groups, titles=None, *, keep=True, tips=None):
        """``tips``: each group's hover text (else its title)."""
        previous = self.currentRow()
        self.blockSignals(True)
        self.clear()
        self.groups = list(groups)
        for i, group in enumerate(self.groups):
            item = QListWidgetItem(titles[i] if titles else group.title)
            item.setToolTip(tips[i] if tips and tips[i] else item.text())
            self.addItem(item)
        self.blockSignals(False)
        if self.groups:
            self.setCurrentRow(previous if keep and 0 <= previous < len(self.groups) else 0)

    def update_titles(self, titles, tips=None):
        for i, title in enumerate(titles):
            item = self.item(i)
            if item is not None and item.text() != title:
                item.setText(title)
            if item is not None and tips and tips[i] and item.toolTip() != tips[i]:
                item.setToolTip(tips[i])

    def _chosen(self, row):
        if 0 <= row < len(self.groups):
            self.group_chosen.emit(self.groups[row])


class CatalogueHost:
    """Default host protocol for TextRowsView; mixed into catalogue editor pages.

    Requires ``self.book`` (DraftBook), ``self.width`` (WidthState) and ``self.window``.
    """

    @property
    def catalogue(self):
        return self.book.catalogue

    def editable(self, ref):
        if ref is None or self.catalogue is None:
            return False
        checker = getattr(self.catalogue, 'editable', None)
        try:
            return bool(checker(ref)) if checker else True
        except Exception:
            return False

    def readonly_reason(self, ref):
        return 'This entry contains bytes that are not valid Shift-JIS. Use View Hex to inspect the file.'

    def is_script(self, ref):
        return ref is not None and text_width.is_script(self.catalogue, ref)

    def protect(self, ref):
        """Keep '%' while typing when the stored text has formatting placeholders."""
        try:
            return ref is not None and bool(text_width.FORMAT_TOKEN.search(self.book.original(ref) or ''))
        except Exception:
            return False

    def limit(self, ref):
        return text_width.limit(self.catalogue, ref)

    def describe_ref(self, ref):
        """The Row frame's badge: script text only (the byte counter beside it already says how long a text may be:
        the 'Up to … bytes' badge said it twice; the user, 2026-10-21: "Remove the upto 255 bytes")."""
        try:
            field = self.limit(ref)
        except Exception:
            return ''
        return 'Script text' if field.script else ''

    def label_text(self, row, original):
        """The text a row without a text record shows (``original``: the game's own)."""
        return row.label

    def label_status(self, row):
        """'draft' / 'modified' / '' for a row whose label is a picture the page can write (``row.caption``)."""
        return ''

    def change_label(self, row):
        """Write a picture label (``row.caption``) anew: pages that can write the game's pictures."""

    # (a row the game may hide: ``row.availability``, its gate as a draftable ref — KOC II's Move Edit rows)
    AVAILABILITY_TIPS = {1: 'Available: the game\'s Move Edit offers it', 0: 'Hidden: the game\'s Move Edit never '
                         'offers it', -1: 'Unlockable: the game\'s Move Edit offers it once its unlock is earned'}

    def availability_state(self, row):
        """1 available, 0 hidden, -1 unlockable (the badge), or None."""
        from koctool.model.move_availability import state
        try:
            return state(self.book.value(row.availability))
        except Exception:
            return None

    def availability_tip(self, row):
        state = self.availability_state(row)
        lines = [self.AVAILABILITY_TIPS.get(state, '')]
        try:
            value, original = self.book.value(row.availability), self.book.original(row.availability)
            lines.append(f'Unlock ID {value:04X}' + ('' if value == original else f' (the disc\'s {original:04X})'))
        except Exception:
            pass
        lines.append('Click to change it.')
        return '\n'.join(line for line in lines if line)

    def cycle_availability(self, row):
        """The badge clicked: Available → Hidden → the game's unlock (as the part lists' badges)."""
        from koctool.model.availability_values import cycle, policy
        from koctool.model.move_availability import HIDDEN
        ref = row.availability
        try:
            value, original = self.book.value(ref), self.book.original(ref)
            state = self.availability_state(row)
            unlocks = tuple(policy(self.catalogue, ref))
        except Exception:
            return
        self.book.set(ref, cycle(self, ref, value, original, state, unlocks, HIDDEN), restore=False)
        self.changed()

    def english(self, group, row, text, original):
        """The English of a row's text (``original``: the game's own text, else the text as it is now), for its
        hover: the row's own English where the list gives one (an option the game names in Japanese), else the
        direct translation of the text; None for English text or text not known."""
        from koctool.model.caption_english import describe
        own = row.context if (row.context and not row.detail and not row.buttons and group is not None
                              and not group.part and group.move_names is None) else ''
        if own:
            game = self.label_text(row, True) if row.ref is None else self.book.original(row.ref)
            if original or text == game:        # (the game's text: the list's English of it)
                return own
        return describe((text or '').strip()) or describe(display(text).strip())

    def row_title(self, row, number, group=None):
        """The Row frame's title for a row (``number``: its place in the list, or None; ``group``: its list)."""
        if row.detail and row.ref is not None:
            return row.context or 'Heading'
        return f'Row {number}' if number is not None else 'Entry'

    def check(self, ref, value):
        return text_width.validate(self.catalogue, ref, value)

    def draft_text(self, ref, value):
        self.book.set(ref, value)
        self.changed()

    def reset_row(self, group, row):
        if row.ref is not None:
            self.book.reset(row.ref)
            self.changed()

    def context_value(self, group, row):
        if row.context_ref is not None:
            return self.book.value(row.context_ref)
        if group is not None and group.move_names is not None:
            return row.context or 'Situation'
        return row.context

    def group_title(self, group):
        if group.ref is not None:
            try:
                return display(self.book.value(group.ref)) or group.title
            except Exception:
                return group.title
        return group.title

    def prefer_row(self, group, row):
        return not row.detail

    def row_actions(self, group, row):
        return ()

    def context_actions(self, group, row):
        return ()

    def toast(self, message, kind='info'):
        self.window.toast(message, kind)


ASCII_EXPLANATION = (
    'Half-width text is stored as single-byte ASCII. The game’s text routine normally skips those bytes, so the '
    'project needs ASCII font support first:\n\n'
    '• 94 narrow Latin glyphs are added after each existing game font (the original glyphs are unchanged).\n'
    '• The executable’s glyph lookup, drawing and measuring routines learn to draw single-byte characters.\n\n'
    'Existing full-width and Japanese text keeps displaying exactly as before. The change is staged in this project '
    'like any other edit; switching back to Full keeps the support so ASCII text still displays.')


def commit_views(page, views):
    """``commit_editors`` for pages with TextRowsViews: draft typed text, or stop with the row named."""
    for view in views:
        editor = getattr(view, 'editor', None)
        if editor is None:
            continue
        problem = editor.pending_problem()
        if problem:
            page.window.error(page.title, f'Text being edited cannot be stored:\n{problem}')
            return False
        if not editor.commit():
            return False
    return True


def views_uncommitted(views):
    return any(getattr(view, 'editor', None) is not None and view.editor.uncommitted() for view in views)


def offer_ascii_install(page, on_done=None):
    """Ask, then install ascii_font support into the session (whole project waits)."""
    window, session = page.window, page.session
    if window.ask('Install Half-Width Text Support', ASCII_EXPLANATION, ('Install', 'Cancel'), 0) != 0:
        return
    from koctool.qt.pages.editor_base import project_token
    token = project_token(session)
    iso, edits, files = session.current_iso_path, dict(session.archive_edits), dict(session.replaced_files)

    def work(context):
        from koctool.model.ascii_font import prepare_project
        context.progress('Adding ASCII glyphs to the game fonts…', None)
        return prepare_project(iso, edits, files)

    def done(result):
        new_edits, new_files = result
        if project_token(session) != token:
            window.error('Half Width', 'The project changed while preparing the font. Choose Half again.')
            return
        keys = set(new_edits) | set(new_files)
        memory = page.memory
        for key in keys:
            memory.begin(key)
        session.archive_edits.update(new_edits)
        session.replaced_files.update(new_files)
        for key in keys:
            memory.changed(key)
        memory.accept()
        session.notify_assets_changed(page)
        window.toast('Half-width ASCII text support installed in this project.', 'success')
        page.ascii_installed_changed(True)
        if on_done:
            on_done()

    window.run_busy('Installing Half-Width Text Support', work, done,
                    message='Extending the game fonts and text routine…')


def width_shortcut(widget, state):
    """F8 toggles the editor's width while the page is visible."""
    action = QAction(widget)
    action.setShortcut(QKeySequence('F8'))
    action.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
    action.triggered.connect(state.toggle)
    widget.addAction(action)
    return action
