"""Roster navigation for the Wrestlers page: database filter, search and a grouped tree."""
from PyQt6.QtCore import QRect, QSortFilterProxyModel, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QStandardItem, QStandardItemModel
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QStyledItemDelegate, QTreeView,
                             QVBoxLayout, QWidget)

from koctool.model.caption_english import with_english
from koctool.qt import theme
from koctool.qt.widgets import (OVERLAY_BAR, SearchField, availability_badge_width, label, overlay_scrollbar,
                                paint_availability)

KEY_ROLE = Qt.ItemDataRole.UserRole + 1      # (file, roster) for wrestlers, None for groups
SECTION_ROLE = Qt.ItemDataRole.UserRole + 2
SEARCH_ROLE = Qt.ItemDataRole.UserRole + 3
AVAIL_ROLE = Qt.ItemDataRole.UserRole + 4     # availability state: 1 available, -1 unlockable, 0 hidden
ALL = '\x00all'


class RosterFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.section = None
        self.needle = ''
        self.setRecursiveFilteringEnabled(True)

    def set_filter(self, section, needle):
        self.section, self.needle = section, needle.casefold().strip()
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        index = self.sourceModel().index(row, 0, parent)
        section = index.data(SECTION_ROLE)
        if self.section not in (None, ALL) and section != self.section:
            return False
        if not self.needle:
            return True
        return self.needle in (index.data(SEARCH_ROLE) or '')


class AvailabilityDelegate(QStyledItemDelegate):
    """Draws the availability badge (Available / Unlockable / Hidden) in the roster's last column."""

    def paint(self, painter, option, index):
        super().paint(painter, option, index)
        state = index.data(AVAIL_ROLE)
        if state is not None:
            paint_availability(painter, option.rect, state)

    def sizeHint(self, option, index):
        # The badge is painted, not text: report its width so column fitting never clips it (plus the strip a
        # floating scroll bar uses, when the list has one).
        hint = super().sizeHint(option, index)
        if index.data(AVAIL_ROLE) is not None and option.widget is not None:
            hint.setWidth(max(hint.width(), badge_column_width(option.widget)))
        return hint


def badge_column_width(view):
    """An availability badge column: the badge, and the floating scroll bar's strip if the list has one."""
    return availability_badge_width(view) + (OVERLAY_BAR if getattr(view, '_overlay_bar', None) else 0)


STATUS = 2      # badge column


class RosterTree(QTreeView):
    """Promotion / group rows sit on a tinted band across the whole row (the branch arrow included); an edited
    wrestler's highlight spans the whole row too (its indent included)."""

    flat = False        # a list without groups (Referees): every row is a record

    def drawRow(self, painter, option, index):
        row = QRect(0, option.rect.top(), self.viewport().width(), option.rect.height())
        if not index.parent().isValid() and not self.flat:
            t = theme.tokens()
            band = QColor(t.accent)
            band.setAlphaF(0.14 if t.name == 'dark' else 0.09)
            painter.fillRect(row, band)
        else:
            brush = index.siblingAtColumn(0).data(Qt.ItemDataRole.BackgroundRole)
            if isinstance(brush, QBrush) and brush.style() != Qt.BrushStyle.NoBrush:
                painter.fillRect(row, brush)
        super().drawRow(painter, option, index)


class RosterPanel(QWidget):
    selected = pyqtSignal(object)     # wrestler key (file, roster)

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.items = {}               # wrestler key -> [QStandardItem]
        self.marked = set()
        self.sections = []
        self._loading = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self.title = label('ROSTER', 'section')
        head.addWidget(self.title)
        head.addStretch(1)
        self.count = label('', 'faint')
        head.addWidget(self.count)
        layout.addLayout(head)
        self.database = QComboBox()
        self.database.setToolTip('Wrestler database: the regular roster, Edit Mode samples, game-mode copies '
                                 'and stored copies are separate records.')
        self.database.currentIndexChanged.connect(self._filter_changed)
        layout.addWidget(self.database)
        self.search = SearchField('Search name or ID')
        self.search.textChanged.connect(self._filter_changed)
        layout.addWidget(self.search)
        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(['Wrestler', 'ID', ''])
        self.proxy = RosterFilter(self)
        self.proxy.setSourceModel(self.model)
        self.tree = RosterTree()
        overlay_scrollbar(self.tree)         # the ID and badge columns stay put whether or not the roster scrolls
        self.tree.setModel(self.proxy)
        self.tree.setItemDelegateForColumn(STATUS, AvailabilityDelegate(self.tree))
        self.status_items = {}        # wrestler key -> [badge-column items]
        self.id_items = {}            # wrestler key -> [ID-column items]
        self.group_items = []         # (name item, count item) per group row
        self.states = {}              # wrestler key -> availability state
        self.tree.setUniformRowHeights(True)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAnimated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(20)
        self._size_columns()
        self.tree.selectionModel().currentChanged.connect(self._current_changed)
        layout.addWidget(self.tree, 1)
        self.actions = QHBoxLayout()
        self.actions.setSpacing(6)
        layout.addLayout(self.actions)
        theme.signals.changed.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self._restyle()
        self._repaint_marks()

    def _restyle(self, keys=None):
        """Text colours: group rows bold in the text colour, IDs muted, hidden wrestlers (name and ID) in the
        same grey as their Hidden badge."""
        t = theme.tokens()
        faint, muted = QBrush(QColor(t.text_faint)), QBrush(QColor(t.text_muted))
        if keys is None:
            text = QBrush(QColor(t.text))
            for name, count in self.group_items:
                name.setForeground(text)
                count.setForeground(muted)
            keys = self.items
        for key in keys:
            hidden = self.states.get(key) == 0
            for item in self.items.get(key, ()):
                # No foreground (the view's text colour) unless hidden; an empty QBrush would paint black.
                item.setData(faint if hidden else None, Qt.ItemDataRole.ForegroundRole)
            for item in self.id_items.get(key, ()):
                item.setForeground(faint if hidden else muted)

    # ------------------------------------------------------------------ data
    def load(self, model, current=None):
        self._loading = True
        # A reload (after Apply / Save) keeps the roster as it was: the groups that were open, the scroll position.
        opened = {(index.data(SECTION_ROLE), index.data()) for index in
                  (self.proxy.index(row, 0) for row in range(self.proxy.rowCount())) if self.tree.isExpanded(index)}
        reloading, scroll = self.proxy.rowCount() > 0, self.tree.verticalScrollBar().value()
        selected = self.tree.currentIndex().siblingAtColumn(0).data(KEY_ROLE) if self.tree.currentIndex().isValid() else None
        try:
            section = self.database.currentData()
            self.model.clear()
            self.model.setHorizontalHeaderLabels(['Wrestler', 'ID', ''])
            self._size_columns()
            self.items = {}
            self.status_items = {}
            self.id_items = {}
            self.group_items = []
            self.states = {}              # the page sends the new roster's availability next
            sections = []
            root = self.model.invisibleRootItem()
            total = 0
            for group in model.groups:
                # KOC II's stored copies follow their regular databases (stored_copies), so they are not listed.
                if group.section.startswith('Stored copy'):
                    continue
                if group.section not in sections:
                    sections.append(group.section)
                parent = QStandardItem(group.label if group.section.startswith('Sample') or group.section == 'Default appearances'
                                       else f'{group.caption} · {group.label}')
                parent.setData(None, KEY_ROLE)
                parent.setToolTip(with_english(parent.text()))        # (a promotion's name: its English too)
                parent.setData(group.section, SECTION_ROLE)
                parent.setData((group.label + ' ' + group.caption).casefold(), SEARCH_ROLE)
                parent.setSelectable(False)
                font = parent.font()
                font.setBold(True)
                parent.setFont(font)
                count = QStandardItem(str(len(group.members)))
                count.setSelectable(False)
                count.setData(group.section, SECTION_ROLE)
                count.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.group_items.append((parent, count))
                for member in group.members:
                    item = QStandardItem(member.name)
                    item.setData(member.key, KEY_ROLE)
                    item.setData(group.section, SECTION_ROLE)
                    item.setData(f'{member.name} {member.key[1]:04x} {member.key[1]}'.casefold(), SEARCH_ROLE)
                    attires = len(member.rows)
                    # (its English under the name, the group's too: 2026-10-23, "Hover tooltips to have english
                    # translation")
                    item.setToolTip(f'{with_english(member.name)}\nID {member.key[1]:04X} · file{member.key[0]} · '
                                    f'{attires} attire{"s" if attires != 1 else ""}\n'
                                    f'{with_english(group.caption).replace(chr(10), " · ")}')
                    ident = QStandardItem(f'{member.key[1]:04X}')
                    ident.setData(member.key, KEY_ROLE)
                    ident.setData(group.section, SECTION_ROLE)
                    status = QStandardItem('')
                    status.setData(member.key, KEY_ROLE)
                    status.setData(group.section, SECTION_ROLE)
                    parent.appendRow([item, ident, status])
                    self.items.setdefault(member.key, []).append(item)
                    self.id_items.setdefault(member.key, []).append(ident)
                    self.status_items.setdefault(member.key, []).append(status)
                    total += 1
                blank = QStandardItem('')
                blank.setSelectable(False)
                blank.setData(group.section, SECTION_ROLE)
                root.appendRow([parent, count, blank])
            self.sections = sections
            self.database.blockSignals(True)
            self.database.clear()
            for name in sections:
                from koctool.qt.pages.wrestler_data import section_caption
                self.database.addItem(section_caption(name), name)
            index = self.database.findData(section if section is not None else 'Default appearances')
            if index < 0:
                index = self.database.findData('Default appearances')
            self.database.setCurrentIndex(max(0, index))
            self.database.blockSignals(False)
            self._apply_filter()
            if reloading and self.database.currentData() == section:
                for row in range(self.proxy.rowCount()):
                    index = self.proxy.index(row, 0)
                    self.tree.setExpanded(index, (index.data(SECTION_ROLE), index.data()) in opened)
            self.count.setText(f'{len(model.wrestlers):,} wrestlers')
            self._restyle()
            self._repaint_marks()
        finally:
            self._loading = False
        if current is not None:
            self.select(current, emit=False)
        elif reloading and selected is not None:
            self.select(selected, emit=False, switch=False)   # the same wrestler stays highlighted
        if reloading and self.database.currentData() == section:
            self.tree.doItemsLayout()                        # the scroll range is stale until the rows are laid out
            self.tree.verticalScrollBar().setValue(scroll)

    def _filter_changed(self, *_):
        if self._loading:
            return
        self._apply_filter()
        key = self.page.wrestler_key()
        if key is not None:
            # The user's own database choice or search stays: the open wrestler is highlighted if listed there.
            self.select(key, emit=False, switch=False)

    def _apply_filter(self):
        self.proxy.set_filter(self.database.currentData(), self.search.text())
        groups = self.proxy.rowCount()
        if self.search.text().strip() or groups <= 24:
            self.tree.expandAll()
        else:
            self.tree.collapseAll()

    def select(self, key, *, emit=True, switch=True):
        """Select a wrestler. ``switch``: if they are not in the database shown (or are filtered out), show the
        database that holds them — for navigation from elsewhere, never for the user's own choice of database."""
        items = self.items.get(tuple(key)) if key is not None else None
        if not items:
            return False
        for item in items:
            index = self.proxy.mapFromSource(item.index())
            if index.isValid():
                if self.tree.currentIndex() == index and self.tree.isExpanded(index.parent()):
                    return True              # already selected: the list stays where the user left it
                self._loading = not emit
                try:
                    self.tree.setExpanded(index.parent(), True)
                    self.tree.setCurrentIndex(index)
                    self.tree.scrollTo(index, QAbstractItemView.ScrollHint.EnsureVisible)
                finally:
                    self._loading = False
                return True
        if not switch:
            return False
        # Not visible under the current filter: show the database that holds the wrestler.
        section = items[0].data(SECTION_ROLE)
        index = self.database.findData(section)
        if index >= 0 and (index != self.database.currentIndex() or self.search.text()):
            self.database.blockSignals(True)
            self.database.setCurrentIndex(index)
            self.database.blockSignals(False)
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self._apply_filter()
            return self.select(key, emit=emit)
        return False

    def _current_changed(self, current, previous):
        if self._loading or not current.isValid():
            return
        key = current.siblingAtColumn(0).data(KEY_ROLE)
        if key is not None:
            self.selected.emit(tuple(key))

    def _size_columns(self):
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(20)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ident = self.tree.fontMetrics().horizontalAdvance('DDDD') + 18      # widest four-digit hex ID
        for column, width in ((1, ident), (STATUS, badge_column_width(self.tree))):
            if column < self.model.columnCount():
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
                header.resizeSection(column, width)

    # ------------------------------------------------------- availability
    def set_availability(self, states):
        """``states``: {wrestler key: 1 available / -1 unlockable / 0 hidden}; keys left out show no badge."""
        changed = []
        for key, items in self.status_items.items():
            state = states.get(key)
            if (self.states.get(key) == 0) != (state == 0):
                changed.append(key)
            for item in items:
                if item.data(AVAIL_ROLE) != state:
                    item.setData(state, AVAIL_ROLE)
                    item.setToolTip({1: 'Available', -1: 'Unlockable', 0: 'Hidden'}.get(state, ''))   # (the badges' words)
        self.states = dict(states)
        if changed:
            self._restyle(changed)

    # ------------------------------------------------------------- marks
    def set_marked(self, keys):
        keys = set(keys)
        if keys == self.marked:
            return
        changed = keys ^ self.marked
        self.marked = keys
        for key in changed:
            self._mark(key)

    def _mark(self, key):
        brush = QBrush(QColor(theme.tokens().changed)) if key in self.marked else QBrush()
        for item in self.items.get(key, ()):
            item.setBackground(brush)
            for column in (1, STATUS):
                sibling = (item.parent().child(item.row(), column) if item.parent()
                           else self.model.item(item.row(), column))
                if sibling is not None:
                    sibling.setBackground(brush)

    def _repaint_marks(self):
        for key in self.marked:
            self._mark(key)

    def rename(self, key, name):
        for item in self.items.get(tuple(key), ()):
            if item.text() != name:
                item.setText(name)
