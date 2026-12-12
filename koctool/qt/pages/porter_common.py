"""Shared pieces of the KOC Porter: browser lists, asset locks and staged port results."""
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
import threading
import unicodedata
import weakref

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QSizePolicy, QSplitter, QVBoxLayout,
                             QWidget)

from koctool.qt import theme
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
from koctool.qt.widgets import Card, SearchField, label, overlay_scrollbar

GAME_SHORT = {'SLPM_656.02': 'KOC II', 'SLPM_652.06': 'Green', 'SLPM_651.76': 'Red'}
MODERN = 'SLPM_656.02'


def normal(text):
    return unicodedata.normalize('NFKC', str(text or '')).casefold()


def porter_slot(profile, cat):
    """(tab, category) where the Porter ports Edit Mode's list ``cat`` of a ``profile`` game — Parts & Models'
    categories (porter_parts.categories), Sounds & Voices' entrance sounds (21-24, Red / Green 19-22) — or None for
    the lists it does not port (stance, body type / size / shape …): where Edit Mode's Part frame Import opens it."""
    modern = profile == MODERN
    if cat in ((0, *range(6, 15), 16, 17, 19, 20) if modern else (0, *range(6, 15), 16, 17, 18)):
        return 'parts', cat
    sound = {0: 'speech', 1: 'theme', 2: 'call', 3: 'announcement'}.get(cat - (21 if modern else 19))
    return ('sounds', sound) if sound else None


def game_category(profile, key, english):
    """(text, English) for a Porter category in the words of ``profile``'s game: its wrestler editor's caption for the
    slot (``key``: an Edit Mode category number up to 17, 'entrance.N' for the entrance options and sounds, 'voices'
    for the profile's 声１ · 声２) — the user, 2026-10-24: "Ensure these labels in the KOC porter are pulled direct
    from the game". The English is the category's; ``english`` alone where the game has no caption."""
    from koctool.qt.pages.game_labels import originals_of
    try:
        captions = originals_of(None if profile == MODERN else profile)
    except Exception:
        return english, english
    if key == 'voices':
        profile_captions = captions.get('profile', {})
        parts = [profile_captions.get(k) for k in ('Voice 1', 'Voice 2')]
        text = '・'.join(p for p in parts if p)
    else:
        text = next((captions.get(group, {}).get(key) for group in ('match_parts', 'entrance_parts')
                     if captions.get(group, {}).get(key)), None)
    return (text, english) if text else (english, english)


def category_tip(text, english):
    """A category's hover: the game's word, then its English (when they differ)."""
    return '\n'.join(dict.fromkeys(part for part in (text, english) if part))


def kind_items(profile):
    """The two lists a chest or an entrance attire is imported from, in ``profile``'s own words (its wrestler editor's
    captions — 胸; 衣装タイプ, Red / Green 入場タイプ — never the tool's English: the user, 2026-10-24, "Do not put
    the Judogi label. Pull the text from the text file"): (category, text, hover)."""
    items = []
    for cat, english in ((6, 'Chest'), (17, 'Entrance Attire')):
        text, english = game_category(profile, cat, english)
        items.append((cat, text, category_tip(text, english)))
    return items


def hover(text, *lines):
    """A game text's hover: the text, its English under it, then ``lines`` (the user, 2026-10-23: "Hover tooltips to
    have english translation")."""
    from koctool.model.caption_english import describe
    try:
        english = describe(text)
    except Exception:           # (a hover never fails)
        english = None
    return '\n'.join(str(part) for part in (text, english, *lines) if part)


# --------------------------------------------------------------------- locks
_LOCKS = weakref.WeakKeyDictionary()
_GUARD = threading.Lock()


def lock_for(owner):
    """One re-entrant lock per assets snapshot: model caches are not thread-safe."""
    with _GUARD:
        lock = _LOCKS.get(owner)
        if lock is None:
            lock = _LOCKS[owner] = threading.RLock()
        return lock


@contextmanager
def locked(*owners):
    owners = sorted({id(o): o for o in owners if o is not None}.values(), key=id)
    with ExitStack() as stack:
        for owner in owners:
            stack.enter_context(lock_for(owner))
        yield


# ------------------------------------------------------------- port results
@dataclass
class PortResult:
    """What one port stages: archive edits / replaced files (``None`` removes a key)."""
    label: str
    edits: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    assets: object = None          # refreshed destination assets, when the job built them
    notice: str = ''
    before_commit: object = None   # UI-thread callable, runs only when the result is committed
    after_commit: object = None

    @property
    def keys(self):
        return set(self.edits) | set(self.files)


def archive_change(source, changes, plan):
    """Edits/files for one archive: removing every replacement restores its baseline."""
    from koctool.projects.project_replacements import ArchiveEdit
    key = source.iso_key
    if changes:
        return {key: ArchiveEdit(source.document, changes, source.game, None, source.baseline)}, {key: plan}
    return {key: None}, {key: source.baseline}


def staged_triplet(value, assets):
    """Normalise a model's staged result to ``(edits, files, executable)``.

    Accepts ``(edits, files, exe)``, ``(updates, exe[, row])``, ``(key, edit, plan, exe)`` or an object with
    ``archive_edits``/``replaced_files``/``executable`` (or ``edits``/``files``).
    """
    if isinstance(value, tuple) and len(value) == 3 and isinstance(value[0], dict):
        return dict(value[0]), dict(value[1]), value[2]
    if isinstance(value, tuple) and len(value) in (2, 3) and isinstance(value[0], (list, tuple)):
        # (updates, executable[, row]) with updates = [(iso_path, ArchiveEdit, plan), ...]
        edits = {path: edit for path, edit, _ in value[0]}
        files = {path: plan for path, _, plan in value[0]}
        return edits, files, value[1]
    if isinstance(value, tuple) and len(value) == 4 and isinstance(value[0], str):
        key, edit, plan, exe = value
        return {key: edit}, {key: plan}, exe
    edits = getattr(value, 'archive_edits', None)
    if edits is None:
        edits = getattr(value, 'edits', None)
    files = getattr(value, 'replaced_files', None)
    if files is None:
        files = getattr(value, 'files', None)
    if edits is None or files is None:
        raise ValueError('The model returned an unrecognised staging result.')
    return dict(edits), dict(files), getattr(value, 'executable', None)


def add_executable(result, assets, exe):
    """Stage a patched executable alongside archive edits when it changed."""
    if exe is not None and exe != assets.executable:
        from koctool.projects.file_replacement import FileReplacement
        result.files[assets.executable_key] = FileReplacement(exe)
    return result


def refreshed_assets(assets, edits, exe=None):
    """A private destination snapshot with the staged archive/text edits installed."""
    from koctool.model.wrestler_import import snapshot
    a = snapshot(assets)
    for key, edit in edits.items():
        if key == a.iso_key:
            a.install(edit.replacements if edit is not None else {})
        elif a.text is not None and key == a.text.iso_key:
            a.text.install(edit.replacements if edit is not None else {})
    if exe is not None and exe != a.executable:
        a.executable = exe
        a.palette_engine.exe = exe
    return a


# ---------------------------------------------------------------- list model
@dataclass
class Row:
    key: object
    text: str
    status: str = ''        # '' | 'changed' (ported, not applied yet) | 'saved' (changed in this project)
    hidden: bool = False    # unavailable in game menus
    tooltip: str = ''       # (default: the text and its English)
    search: str = ''
    muted: bool = False     # listed for reference only (e.g. a full move group)
    name: str = ''          # copied by "Copy name" (defaults to the text)
    ident: str = ''         # the ID column's (a Browser with ``ids``), e.g. a part's 4-digit Part ID


class RowModel(QAbstractTableModel):
    """The rows; with ``ids`` an ID column first (as the Wrestlers roster's, which has it after the name), then the
    name (the user, 2026-10-23: "Include Part ID as the first column, then the part name")."""

    def __init__(self, parent=None, *, ids=False):
        super().__init__(parent)
        self.rows = []
        self.index_of = {}
        self.ids = ids
        self.name_column = 1 if ids else 0
        theme.follow(self, lambda: self.refresh())

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        for row in self.rows:
            # Search the same English translation shown on hover, including the default tooltip.
            row.search = normal(f'{row.text} {row.ident} {row.tooltip or hover(row.text)}')
        self.index_of = {row.key: i for i, row in enumerate(self.rows)}
        self.endResetModel()

    def refresh(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, self.columnCount() - 1))

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 2 if self.ids else 1

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return ('ID', 'Name')[section] if self.ids else 'Name'
        return None

    def set_status(self, statuses):
        changed = False
        for row in self.rows:
            value = statuses.get(row.key, '')
            if value != row.status:
                row.status, changed = value, True
        if changed:
            self.refresh()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        ident = self.ids and index.column() == 0
        if role == Qt.ItemDataRole.DisplayRole:
            return row.ident if ident else row.text
        if role == Qt.ItemDataRole.ToolTipRole:
            return row.tooltip or hover(row.text)
        if role == Qt.ItemDataRole.UserRole:
            return row.key
        t = theme.tokens()
        if role == Qt.ItemDataRole.BackgroundRole:
            colour = {'changed': t.changed, 'saved': t.applied}.get(row.status)
            return QColor(colour) if colour else None
        if role == Qt.ItemDataRole.ForegroundRole and (row.hidden or row.muted):
            return QColor(t.text_faint)
        if role == Qt.ItemDataRole.ForegroundRole and ident:
            return QColor(t.text_muted)             # (muted, as the roster's IDs)
        # (hidden rows greyed only, never italic: the app's rule, the user, 2026-10-23 "Hidden parts not to be italic")
        return None


KEEP = object()   # Browser.set_rows: keep the current selection


class _Filter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.needle = ''

    def set_needle(self, text):
        self.needle = normal(text)
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        return not self.needle or self.needle in self.sourceModel().rows[row].search


class Browser(QWidget):
    """Heading, search field and a fast model-backed list in the Wrestlers roster's view (RosterTree, a floating
    scroll bar); ``ids``: an ID column first, as wide as the roster's."""
    current_changed = pyqtSignal(object)
    status_changed = pyqtSignal()           # (the rows' changed / saved states given again: set_status)

    def __init__(self, title, placeholder='Search', parent=None, *, ids=False):
        super().__init__(parent)
        from koctool.qt.pages.wrestler_roster import RosterTree
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)                    # (the Wrestlers page's roster's)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.title = label(title, 'section')
        self.count = label('', 'faint')
        head.addWidget(self.title)
        head.addStretch(1)
        head.addWidget(self.count)
        layout.addLayout(head)
        self.extra = QVBoxLayout()
        self.extra.setSpacing(6)
        layout.addLayout(self.extra)
        self.search = SearchField(placeholder)
        layout.addWidget(self.search)
        self.model = RowModel(self, ids=ids)
        self.proxy = _Filter(self)
        self.proxy.setSourceModel(self.model)
        self.view = RosterTree()
        self.view.flat = True
        overlay_scrollbar(self.view)
        self.view.setModel(self.proxy)
        self.view.setRootIsDecorated(False)
        self.view.setIndentation(0)
        self.view.setUniformRowHeights(True)
        self.view.setHeaderHidden(True)
        header = self.view.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(self.model.name_column, QHeaderView.ResizeMode.Stretch)
        if ids:     # (the roster's ID column: its width, the IDs muted)
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(0, self.view.fontMetrics().horizontalAdvance('DDDD') + 18)
        self.view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view.selectionModel().currentChanged.connect(self._current)
        self.view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.view, 1)
        self.search.textChanged.connect(self._filter)
        self._quiet = False
        self._key = None

    # ------------------------------------------------------------------ rows
    def set_rows(self, rows, select=KEEP, *, emit=True):
        """Replace the rows and select ``select`` (default: keep the current key; None: the first row)."""
        previous = self._key if select is KEEP else select
        self._quiet = True
        try:
            self.model.set_rows(rows)
            self._update_count()
        finally:
            self._quiet = False
        self._key = None
        target = previous if previous in self.model.index_of else self._first_visible()
        self.select(target, emit=emit)

    def set_status(self, statuses):
        self.model.set_status(statuses)
        self.status_changed.emit()

    def clear(self, message=''):
        self.set_rows([], emit=False)
        self.count.setText(message)

    def rows(self):
        return self.model.rows

    def current_key(self):
        return self._key

    def current_row(self):
        index = self.model.index_of.get(self._key)
        return self.model.rows[index] if index is not None else None

    def select(self, key, *, emit=True):
        row = self.model.index_of.get(key)
        self._quiet = True
        try:
            if row is None:
                self.view.selectionModel().clearSelection()
                self.view.setCurrentIndex(QModelIndex())
            else:
                index = self.proxy.mapFromSource(self.model.index(row, self.model.name_column))
                if index.isValid():
                    self.view.setCurrentIndex(index)
                    self.view.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
                else:
                    key = None
        finally:
            self._quiet = False
        changed = key != self._key
        self._key = key
        if emit and changed:
            self.current_changed.emit(key)

    def set_enabled(self, enabled):
        self.view.setEnabled(enabled)
        self.search.setEnabled(enabled)

    # -------------------------------------------------------------- internals
    def _first_visible(self):
        if self.proxy.rowCount() == 0:
            return None
        return self.proxy.index(0, 0).data(Qt.ItemDataRole.UserRole)

    def _update_count(self):
        total, shown = self.model.rowCount(), self.proxy.rowCount()
        self.count.setText(f'{shown:,}' if shown == total else f'{shown:,} of {total:,}')

    def _filter(self, text):
        self.proxy.set_needle(text)
        self._update_count()
        if self._key is not None and self._key in self.model.index_of:
            index = self.proxy.mapFromSource(self.model.index(self.model.index_of[self._key], 0))
            if index.isValid():
                self.view.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
                return
        self.select(self._first_visible())

    def _menu(self, position):
        index = self.view.indexAt(position)
        if not index.isValid():
            return
        from PyQt6.QtWidgets import QApplication, QMenu
        menu = QMenu(self.view)
        row = self.model.rows[self.proxy.mapToSource(index).row()]
        text = row.name or row.text
        menu.addAction('Copy name', lambda: QApplication.clipboard().setText(text))
        menu.exec(self.view.viewport().mapToGlobal(position))

    def _current(self, current, _previous):
        if self._quiet:
            return
        key = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        if key != self._key:
            self._key = key
            self.current_changed.emit(key)


# --------------------------------------------------------------- categories
class CategoryList(QWidget):
    """A tab's categories as a list, as the Wrestlers page's roster (the user, 2026-10-23: "Put the categories in a
    list like the Wrestler list"): its heading and count over the same list view (RosterTree, a floating scroll bar).
    A category's number of entries is on its hover (no counts in the list)."""
    chosen = pyqtSignal(object)

    def __init__(self, title='CATEGORIES', parent=None):
        super().__init__(parent)
        from koctool.qt.pages.wrestler_roster import RosterTree
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self.title = label(title, 'section')
        head.addWidget(self.title)
        head.addStretch(1)
        self.count = label('', 'faint')
        head.addWidget(self.count)
        layout.addLayout(head)
        self.model = QStandardItemModel(self)
        self.tree = RosterTree()
        self.tree.flat = True
        overlay_scrollbar(self.tree)
        self.tree.setModel(self.model)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(0)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.tree.selectionModel().currentChanged.connect(self._current)
        layout.addWidget(self.tree, 1)
        self._quiet = False
        self._key = None

    ENGLISH = Qt.ItemDataRole.UserRole + 1

    def set_items(self, items, current=None):
        """``items``: (key, text[, English]) — the game's words with their English on the hover; ``current`` is
        selected (else the first row), without ``chosen``."""
        self._quiet = True
        try:
            self.model.clear()
            for key, text, *english in items:
                item = QStandardItem(text)
                item.setData(key, Qt.ItemDataRole.UserRole)
                item.setData(english[0] if english else None, self.ENGLISH)
                item.setToolTip(self._tip(item))
                self.model.appendRow(item)
            self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            self.count.setText(f'{len(items):,}')
        finally:
            self._quiet = False
        self._key = None
        self.select(current if current is not None else (items[0][0] if items else None), emit=False)

    def _tip(self, item, extra=''):
        english = item.data(self.ENGLISH)
        if english is None:
            return hover(item.text(), extra)
        return '\n'.join(part for part in (item.text(), english if english != item.text() else '', extra) if part)

    def set_counts(self, counts, noun='entries'):
        """{key: number of entries}, shown on the rows' hover."""
        for row in range(self.model.rowCount()):
            item = self.model.item(row, 0)
            value = counts.get(item.data(Qt.ItemDataRole.UserRole))
            item.setToolTip(self._tip(item, f'{value:,} {noun}' if value is not None else ''))

    def keys(self):
        return [self.model.item(row, 0).data(Qt.ItemDataRole.UserRole) for row in range(self.model.rowCount())]

    def current_key(self):
        return self._key

    def select(self, key, *, emit=True):
        row = next((r for r in range(self.model.rowCount())
                    if self.model.item(r, 0).data(Qt.ItemDataRole.UserRole) == key), None)
        self._quiet = True
        try:
            if row is None:
                self.tree.setCurrentIndex(QModelIndex())
                key = None
            else:
                index = self.model.index(row, 0)
                self.tree.setCurrentIndex(index)
                self.tree.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
        finally:
            self._quiet = False
        changed = key != self._key
        self._key = key
        if emit and changed:
            self.chosen.emit(key)

    def _current(self, current, _previous):
        if self._quiet or not current.isValid():
            return
        key = current.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if key != self._key:
            self._key = key
            self.chosen.emit(key)


# ------------------------------------------------------------------- layout
class ElidedLabel(QLabel):
    """A one-line label (faint unless ``role`` says otherwise): elided to its width, the whole text on hover; it never
    sizes its frame (the user, 2026-10-23: "I need all frames to be a fixed size")."""

    def __init__(self, text='', role='faint'):
        super().__init__()
        self.setProperty('role', role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.full = ''
        self.setText(text)

    def setText(self, text, tip=None):
        self.full = text or ''
        self.setToolTip(tip if tip is not None else self.full)
        self._elide()

    def text(self):
        return self.full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, max(20, self.width())))


def framed(widget, spacing=8):
    """``widget`` in a frame with the Wrestlers page's padding (its preview frame's)."""
    card = Card(padding=FRAME_PADDING, spacing=spacing)
    card.add(widget)
    return card


def three_columns(left, centre, right, sizes=(270, 760, 320), *, lead=None):
    """Lists | previews | target list and options; ``lead``: a categories list before them. The gaps between the
    columns are the Wrestlers page's (FRAME_GAP)."""
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setHandleWidth(FRAME_GAP)
    splitter.setChildrenCollapsible(False)
    columns = ([(lead, 180, 0)] if lead is not None else []) + [(left, 210, 0), (centre, 360, 1), (right, 250, 0)]
    for position, (widget, minimum, stretch) in enumerate(columns):
        widget.setMinimumWidth(minimum)
        splitter.addWidget(widget)
        splitter.setStretchFactor(position, stretch)
    splitter.setSizes(([200] if lead is not None else []) + list(sizes))
    return splitter


def side_by_side(*widgets):
    """Previews next to each other, FRAME_GAP apart, each the same size whatever it shows."""
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(FRAME_GAP)
    for widget in widgets:
        widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        layout.addWidget(widget, 1)
    return holder


def stacked(*widgets):
    """Frames over each other, FRAME_GAP apart, sharing the height equally (the bottom one ends with the column)."""
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(FRAME_GAP)
    for widget in widgets:
        layout.addWidget(widget, 1)
    return holder


def column(*items, spacing=FRAME_GAP, margins=(0, 0, 0, 0)):
    widget = QWidget()
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    for item in items:
        if item == 'stretch':
            layout.addStretch(1)
        elif isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
    return widget


def icon_size(px):
    return QSize(px, px)
