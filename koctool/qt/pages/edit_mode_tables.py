"""Edit Mode Parts tables: complete native part lists and roster/arena/referee availability."""
from collections import Counter

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QGridLayout, QHBoxLayout, QHeaderView, QMenu,
                             QTabBar, QTableView, QVBoxLayout, QWidget)

from koctool.model import part_availability as availability
from koctool.qt import theme
from koctool.qt.pages.catalogue_text import WidthLineEdit, display, fold, status_brush
from koctool.qt.widgets import (OVERLAY_BAR, HoverRowDelegate, SearchField, availability_badge_width, button,
                                enable_row_hover, fit_columns, hbox, label, overlay_scrollbar, paint_availability)

LABELS = {1: 'Available', 0: 'Hidden', -1: 'Unlockable'}       # (the badges' words, everywhere: the user, 2026-10-22)
SHORT = {1: 'Available', 0: 'Hidden', -1: 'Unlock'}
MARKS = {1: '☑', 0: '☐', -1: '▣'}
# The Availability filter's choices, in the badges' words (the user, 2026-10-19: "'Show' to be renamed 'Availability'
# and rename the options to Available, Unlockable, Hidden").
SHOWN = ('Available', 'Unlockable', 'Hidden')
SHOWN_STATE = {'Available': 1, 'Unlockable': -1, 'Hidden': 0}

PART_SECTIONS = (
    ('BODY', ((1, 'Stance'), (2, 'Body Type'), (3, 'Body Size'), (4, 'Body Shape'))),
    ('SUNGLASSES', ((5, 'Match'), (18, 'Entrance'))),
    ('CHEST', ((6, 'Chest'),)), ('RIGHT ELBOW', ((7, 'Right Elbow'),)),
    ('LEFT ELBOW', ((8, 'Left Elbow'),)), ('RIGHT WRIST', ((9, 'Right Wrist'),)),
    ('LEFT WRIST', ((10, 'Left Wrist'),)), ('LOWER BODY', ((11, 'Lower Body'),)),
    ('RIGHT KNEE', ((12, 'Right Knee'),)), ('LEFT KNEE', ((13, 'Left Knee'),)),
    ('BOOTS', ((14, 'Boots'),)), ('ENTRANCE SHAPES', ((16, 'Entrance Shapes'),)),
    ('ENTRANCE ATTIRE', ((17, 'Entrance Attire'),)), ('BELTS', ((19, 'Belts'),)),
    ('ACCESSORIES', ((20, 'Accessories'),)), ('AUDIO', ((21, 'Introductory Speech'),)),
    ('ENTRANCE THEMES', ((22, 'Entrance Themes'),)), ('ENTRANCE CALLS', ((23, 'Entrance Calls'),)),
    ('RING ANNOUNCEMENTS', ((24, 'Ring Announcements'),)),
)


def part_sections(modern):
    if modern:
        return PART_SECTIONS
    return (PART_SECTIONS[0], ('SUNGLASSES', ((5, 'Match'),))) + PART_SECTIONS[2:13] + (
        ('BELTS AND ACCESSORIES', ((18, 'Belts and Accessories'),)),
        ('AUDIO', ((19, 'Introductory Speech'),)), ('ENTRANCE THEMES', ((20, 'Entrance Themes'),)),
        ('ENTRANCE CALLS', ((21, 'Entrance Calls'),)), ('RING ANNOUNCEMENTS', ((22, 'Ring Announcements'),)))


PART_HELP = ('All entries, including disabled and duplicate parts, sorted by native part ID. Click a heading to sort. '
             'Double-click Editable text to rename; double-click other cells for Part details. Badges: Available, '
             'Unlockable (a game unlock) or Hidden (greyed out); the badge beside Preview and Details changes the '
             'selected part’s availability.')


def part_caption(profile, cat, english, *, tab=False):
    """(text, English) for an Edit Mode list or tab in its game's own words — the wrestler editor's caption for the
    slot (顔, 構え, 体型, 胸 … 入場衣装, ベルト, 前口上, コール; a head's or sunglasses' Match / Entrance tab its
    試合用 / 入場用, Red / Green 顔/他 / 入場), else ``english`` (the user, 2026-10-24: "Pull these labels from the in
    game text / texture. THIS NEEDS TO BE FOR EVERYTHING") — as the project's textures say, a caption written in Game
    Text › Edit Mode included (game_labels.captions_of)."""
    from koctool.qt.pages.game_labels import captions_of
    from koctool.qt.pages.porter_common import MODERN
    modern = profile == MODERN
    try:
        captions = captions_of(None if modern else profile)
    except Exception:
        return english, english
    if tab and cat in ((0, 15, 5, 18) if modern else (0, 15)):
        key = ('Match' if cat in (0, 5) else 'Entrance') if modern else ('Face / Other' if cat == 0 else 'Entrance')
        text = captions.get('attire', {}).get(key)
    else:
        key = ('glasses.MATCH' if cat == 5 else 'glasses.ENTRANCE' if cat == 18 and modern else
               cat if cat <= 17 else f'entrance.{cat}')
        text = next((captions[g][key] for g in ('match_parts', 'entrance_parts') if captions.get(g, {}).get(key)),
                    None)
    return (text, english) if text else (english, english)


def part_tab_labels():
    """Every tab label shown on a part page (lists with more than one tab, both games' layouts) and the side
    panel's Preview / Details: one fixed tab width for them all."""
    labels = ['Preview', 'Details']
    for modern in (True, False):
        for _, entries in part_sections(modern):
            if len(entries) > 1:
                labels.extend(text for _, text in entries)
    return tuple(dict.fromkeys(labels))


def part_tab_bar():
    """A tab bar whose tabs are all one fixed width on every part page (the user, 2026-10-20: "All tabs to be a fixed
    size on every part page"): the widest of every part page's labels, in the selected (bold) style."""
    from PyQt6.QtCore import QSize
    from PyQt6.QtGui import QFont, QFontMetrics
    from koctool.qt.pages.wrestler_widgets import EqualTabBar

    class PartTabBar(EqualTabBar):
        def fix_widths(self):
            font = QFont(self.font())
            font.setWeight(QFont.Weight.DemiBold)
            metrics = QFontMetrics(font)
            widest = max(metrics.horizontalAdvance(text) for text in part_tab_labels() +
                         tuple(self.tabText(i).replace('&&', '&') for i in range(self.count())))
            self.fixed = widest + 2 * 14 + 12          # (as EqualTabBar: the tab padding and some air)
            self.updateGeometry()
            self.update()

        def tabSizeHint(self, index):               # (a hidden tab, a stance's Details, takes no room)
            hint = super().tabSizeHint(index)
            return hint if self.isTabVisible(index) else QSize(0, hint.height())
    bar = PartTabBar()
    bar.setDrawBase(False)
    bar.setExpanding(False)
    bar.setUsesScrollButtons(False)
    return bar


def sound_category(cat, modern):
    return cat >= (21 if modern else 19)


def category_captions(assets, modern):
    """Every caption a part list's Category column can show, on every part list of the game (PartListPanel's
    category_name: the lists' captions, the entrance shapes, the lists' own titles): the column is as wide as the
    widest of them on every page, so none is cut short (the user, 2026-10-20: "ensure that all table columns are the
    same width on each page. I dont want category labels to be cut off")."""
    text = assets.text
    sections = ((None, ((0, 'Match'), (15, 'Entrance'))),) + tuple(part_sections(modern))
    captions = {title for _, entries in sections for _, title in entries}
    for _, entries in sections:
        for cat, _ in entries:
            captions.update((m['name'] or '').strip() for m in text.menus.get(9 if cat == 10 else cat, ()))
            if not modern:
                captions.update(group[1] for group in getattr(text, 'browse_groups', {}).get(cat, {}).values())
    if modern:
        captions.update(row['name'] for row in assets.category(16))
    return {str(c) for c in captions if c}


class StateDelegate(HoverRowDelegate):
    """Availability as the app-wide badge: Available (green), Unlockable (gold) or Hidden (grey)."""

    def paint(self, painter, option, index):
        from PyQt6.QtWidgets import QStyle
        self.initStyleOption(option, index)
        option.text = ''
        style = option.widget.style() if option.widget else None
        if style is not None:
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, option, painter, option.widget)
        state = index.data(Qt.ItemDataRole.UserRole + 1)
        if state is None or index.data(Qt.ItemDataRole.DisplayRole) == '-':
            return
        rect = option.rect
        if getattr(option.widget, '_overlay_bar', None) is not None:
            rect = rect.adjusted(0, 0, -OVERLAY_BAR, 0)     # (clear of the floating scroll bar)
        width = availability_badge_width(option.widget) if option.widget is not None else 80
        paint_availability(painter, rect.adjusted(max(0, (rect.width() - width) // 2), 0, 0, 0), state)

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        if option.widget is not None:
            size.setWidth(max(size.width(), availability_badge_width(option.widget) + 8))
        return size


class _Table(QTableView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setSortingEnabled(True)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(27)
        self.horizontalHeader().setHighlightSections(False)
        self.horizontalHeader().setSortIndicatorShown(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        enable_row_hover(self)
        fit_columns(self)


class _SortProxy(QSortFilterProxyModel):
    def lessThan(self, left, right):
        a, b = left.data(Qt.ItemDataRole.UserRole + 1), right.data(Qt.ItemDataRole.UserRole + 1)
        if a is not None and b is not None:
            try:
                return a < b
            except TypeError:
                pass
        return super().lessThan(left, right)


def _filter_bar(owner, *, with_button=True, layout=True):
    """Show / Unlock filters (and Unlock selected), shared by both table kinds; ``layout=False``: the widgets only
    (the caller places them)."""
    owner.show_filter = QComboBox()
    owner.show_filter.addItems(('All', *SHOWN))
    owner.show_filter.setToolTip('Show entries by availability')
    owner.unlock_filter = QComboBox()
    owner.unlock_filter.addItem('All')
    owner.unlock_filter.setMinimumWidth(76)
    owner.unlock_filter.setToolTip('Show only entries with this exact native unlock value')
    from koctool.qt.widgets import tool_button
    owner.unlock_button = tool_button('unlock', 'Unlock selected: make the selected entries Available '
                                                '(Ctrl+A selects every row)')
    for combo in (owner.show_filter, owner.unlock_filter):
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    owner.show_filter.setMinimumContentsLength(8)
    owner.unlock_filter.setMinimumContentsLength(4)
    if not layout:
        return None
    return hbox(label('Availability', 'faint'), owner.show_filter, label('Unlock', 'faint'), owner.unlock_filter,
                owner.unlock_button, spacing=6)


# ======================================================================= parts
class PartListModel(QAbstractTableModel):
    # (availability is the badge beside Preview / Details, the Flag Masks column gone: the user, 2026-10-19)
    HEADERS = ('Part ID', 'Part', 'Editable Text', 'Category', 'Availability')
    ID, NAME, EDIT, CATEGORY, ENABLED = range(5)

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.rows = []          # (index, row dict with drafts, category)

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.HEADERS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def index_of(self, part_index):
        return next((i for i, item in enumerate(self.rows) if item[0] == part_index), None)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        part, row, category = self.rows[index.row()]
        panel = self.panel
        column = index.column()
        if role == Qt.ItemDataRole.UserRole:
            return part
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole, Qt.ItemDataRole.UserRole + 1):
            if column == self.ID:
                value = row['source'] & 0xFFFF
                return value if role == Qt.ItemDataRole.UserRole + 1 else f'{value:04X}'
            if column == self.NAME:
                return panel.original_name(part) or '(unnamed)'
            if column == self.EDIT:
                value = panel.name(part)
                return value if role == Qt.ItemDataRole.EditRole else (display(value) or '(unnamed)')
            if column == self.CATEGORY:
                return category
            if column == self.ENABLED:          # (the badge; its delegate paints it)
                state = panel.state(part)
                return state if role == Qt.ItemDataRole.UserRole + 1 else SHORT[state]
            return None
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (self.ID, self.ENABLED):
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.BackgroundRole:
            return status_brush(panel.row_status(part))
        if role == Qt.ItemDataRole.ForegroundRole and panel.state(part) == 0:
            return QColor(theme.tokens().text_faint)       # (hidden: greyed, as the Wrestlers roster)
        if role == Qt.ItemDataRole.ToolTipRole:
            # (the English of the game's names on hover, as every text column has it: 2026-10-21)
            from koctool.model.caption_english import describe
            if column == self.NAME:
                return describe(display(panel.original_name(part)).strip())
            if column == self.EDIT:
                english = describe(display(panel.name(part)).strip())
                return f'{english}\nDouble-click to rename' if english else 'Double-click to rename'
            if column == self.CATEGORY and panel.category_tips.get(part):
                return panel.category_tips[part]
            if column == self.ENABLED:
                return f'{LABELS[panel.state(part)]} (change it with the badge beside Preview and Details)'
            if panel.state(part) == 0:
                return 'Hidden: not in the game’s Edit Mode lists (the badge beside Preview and Details changes it)'
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid() and index.column() == self.EDIT:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def refresh(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.HEADERS) - 1))


class NameDelegate(HoverRowDelegate):
    def __init__(self, panel, view):
        super().__init__(view)
        self.panel = panel

    def createEditor(self, parent, option, index):
        page = self.panel.page
        editor = WidthLineEdit(page.widths, parent)
        editor.setFrame(False)
        return editor

    def setEditorData(self, editor, index):
        editor.setText(index.data(Qt.ItemDataRole.EditRole) or '')
        editor.selectAll()

    def setModelData(self, editor, model, index):
        part = index.data(Qt.ItemDataRole.UserRole)
        self.panel.rename(part, editor.text())


class PartListPanel(QWidget):
    """Every native record of one or more categories (tabs), with filters and actions."""

    def __init__(self, page, title, entries):
        super().__init__()
        self.page = page
        self.title = title
        self.entries = tuple(entries)
        self.cat = self.entries[0][0]
        self.filters_state = page.part_filters
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.tabs = part_tab_bar()                 # (every part page's tabs one fixed width)
        profile = page.catalogue.assets.profile if getattr(page, 'catalogue', None) is not None else None
        for cat, text in self.entries:
            # (the game's caption for the tab, its English on hover)
            shown, english = part_caption(profile, cat, text, tab=True) if profile else (text, text)
            index = self.tabs.addTab(shown)
            if english != shown:
                self.tabs.setTabToolTip(index, english)
        self.tabs.currentChanged.connect(self._tab)
        # (shown with one tab too, as the Referees and Arenas pages show theirs: every part page's list then starts
        # in line with the side panel's frames — the user, 2026-10-21: "everything to be clean and inline")
        layout.addWidget(self.tabs)
        self.search = SearchField('Search names or hexadecimal part IDs')
        self.search.textChanged.connect(lambda *_: self._queue())
        self.category_filter = QComboBox()
        self.category_filter.addItem('All')
        self.category_filter.setMinimumWidth(170)
        self.category_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.category_filter.setMinimumContentsLength(8)
        self.category_filter.setMinimumWidth(0)
        self.duplicate_filter = QComboBox()
        self.duplicate_filter.addItems(('All', 'Duplicates only', 'Unique only'))
        self.duplicate_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.duplicate_filter.setMinimumContentsLength(6)
        self.duplicate_filter.setToolTip('Duplicate part IDs: entries sharing a native ID with another entry')
        _filter_bar(self, layout=False)
        # The search on its own row, every filter under it, the boxes one width (the user, 2026-10-20: "Make the Edit
        # Mode filter dropdowns the same width too and move the filters under the search bar"). The boxes share the
        # row equally up to that width, and give way together when the room is short (they held the table side at
        # over 1,000 px, squeezing the side panel on a smaller window).
        layout.addWidget(self.search)
        row = QHBoxLayout()
        row.setSpacing(12)
        from PyQt6.QtWidgets import QSizePolicy
        for number, (caption, combo) in enumerate((('Category', self.category_filter),
                                                   ('Duplicates', self.duplicate_filter),
                                                   ('Availability', self.show_filter), ('Unlock', self.unlock_filter))):
            if number:
                row.addSpacing(6)
            text = label(caption, 'faint')
            text.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)    # (its own width only)
            row.addWidget(text)
            row.addWidget(combo, 1)             # (the boxes share the room equally: one width)
        row.addWidget(self.unlock_button)
        row.addStretch(1)
        layout.addLayout(row)
        for combo in (self.category_filter, self.duplicate_filter, self.show_filter, self.unlock_filter):
            combo.activated.connect(lambda *_: self._filters_changed())
        self.unlock_button.clicked.connect(self.unlock_selected)
        self.model = PartListModel(self)
        self.proxy = _SortProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = _Table()
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(PartListModel.EDIT, NameDelegate(self, self.table))
        self.table.setItemDelegateForColumn(PartListModel.ENABLED, StateDelegate(self.table))
        header = self.table.horizontalHeader()
        for column, mode in ((0, QHeaderView.ResizeMode.ResizeToContents), (1, QHeaderView.ResizeMode.Stretch),
                             (2, QHeaderView.ResizeMode.Stretch), (3, QHeaderView.ResizeMode.Interactive),
                             (4, QHeaderView.ResizeMode.ResizeToContents)):
            header.setSectionResizeMode(column, mode)
        header.resizeSection(3, 120)
        # Part and Editable Text share their room equally; Part ID, Category and Availability as wide as on the
        # Heads list, on every part list (the user, 2026-10-19).
        overlay_scrollbar(self.table)               # (the columns stay put whether or not the list scrolls)
        fit_columns(self.table, natural=self._column_widths, equal=(PartListModel.NAME, PartListModel.EDIT))
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.doubleClicked.connect(self._double_clicked)
        self.table.selectionModel().currentRowChanged.connect(self._current)
        self.table.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        from koctool.qt.widgets import tool_button
        # (the list's Import state, never shown: the page's bottom row has none since 2026-10-24 — Manage Part
        # replaces files, the Part frame's Import opens the KOC Porter)
        self.import_button = button('Import', 'upload', tooltip='Replace this option’s models, textures or sound',
                                    parent=self)
        self.import_button.clicked.connect(self.import_menu)
        self.import_button.hide()
        # (no Play button: a sound plays from the player in the viewer's place, or a double-click on its name; the
        # user, 2026-10-21, "Remove the play button from here")
        self._playable = False
        self.add_button = button('Add…', 'plus', clicked=self.add_record,
                                 tooltip='Add a new record based on the selected one')
        self.delete_button = tool_button('trash', 'Delete record (only records added to this project)',
                                         self.delete_record)
        self.reorder_button = button('Reorder…', 'repeat', clicked=lambda: self.page.reorder_parts(self),
                                     tooltip='Drag entries into a new in-game order')
        # (renaming: F2, a double-click or the menu; resets: the page's More… menu; Details: its tab, or a double-click)
        # At the right, the row in line with the side panel's Export at the bottom; no lines of notes under them (the
        # user, 2026-10-21: "Remove this from all edit part pages from the bottom ... Align the Import, Add and bin
        # buttons to the right").
        actions.addStretch(1)
        for widget in (self.reorder_button, self.add_button, self.delete_button):
            actions.addWidget(widget)
        # (the bin as tall as the buttons beside it: the row one height with the side panel's, so the frames above
        # both end in line; both keep their room where a list adds nothing — Body › Stance — or the row, Import gone
        # from it, would fold away and the list run past the side panel's frames)
        self.delete_button.setFixedHeight(self.add_button.sizeHint().height())
        for widget in (self.add_button, self.delete_button):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        layout.addLayout(actions)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)
        self.categories, self.ids, self.counts = {}, {}, Counter()
        self.category_tips = {}

    # ------------------------------------------------------------ helpers
    FILTER_TEXTS = ('All', 'Duplicates only', 'Unique only', *SHOWN, 'FFFF')

    def _all_categories(self):
        """Every part list's category captions (category_captions; worked out once per catalogue): the columns and
        filters of every list are sized by them."""
        if self.catalogue is None:
            return []
        cached = getattr(self.page, '_category_captions', None)
        if cached is None or cached[0] is not self.catalogue:
            cached = self.page._category_captions = (self.catalogue, sorted(category_captions(self.assets, self.modern)))
        return cached[1]

    def _size_filters(self):
        """The four filter boxes one width on every list (their longest choice, the widest category of any list
        among them); each box's list as wide as its widest choice."""
        combos = (self.category_filter, self.duplicate_filter, self.show_filter, self.unlock_filter)
        self.category_filter.ensurePolished()
        metrics = self.category_filter.view().fontMetrics()
        texts = list(self.FILTER_TEXTS) + self._all_categories()
        width = max(metrics.horizontalAdvance(text) for text in texts) + 56
        from PyQt6.QtWidgets import QSizePolicy
        for combo in combos:
            # (one width when there is room; all four narrower together when there is not)
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            combo.setMinimumWidth(min(width, 84))
            combo.setMaximumWidth(width)
            view = combo.view()
            view.setMinimumWidth(max(width, view.sizeHintForColumn(0) + 32))

    def _column_widths(self):
        """Part ID, Category and Availability one width on every list (the user, 2026-10-19: "ALL TABLE COLUMN WIDTHS
        FOR OTHER BODY PARTS TO MATCH THE HEADS PAGE"): Category as wide as the widest caption of any list, so none is
        cut short (2026-10-20: the Heads list's widest cut "Ring Announcements"); Availability keeps room for the
        floating scroll bar, so no column moves when a list scrolls or not."""
        if self.catalogue is None:
            return {}
        header = self.table.horizontalHeader()
        metrics = self.table.fontMetrics()
        widest = max([metrics.horizontalAdvance(text) for text in self._all_categories()] + [0])
        badge = availability_badge_width(self.table) + 16 + OVERLAY_BAR
        return {PartListModel.ID: max(header.sectionSizeHint(PartListModel.ID), metrics.horizontalAdvance('0000') + 24),
                PartListModel.CATEGORY: max(header.sectionSizeHint(PartListModel.CATEGORY), widest + 24),
                PartListModel.ENABLED: max(header.sectionSizeHint(PartListModel.ENABLED), badge),
                # (Part and Editable Text share the rest equally: a fixed natural width, so no list's names change the
                # columns or make them jump as the list fills)
                PartListModel.NAME: 160, PartListModel.EDIT: 160}

    @property
    def catalogue(self):
        return self.page.catalogue

    @property
    def assets(self):
        return self.page.assets

    @property
    def modern(self):
        return self.catalogue.modern

    def values(self, part):
        maskref, flagref = availability.refs(self.catalogue, self.cat, part)
        return self.page.book.value(maskref), self.page.book.value(flagref)

    def state(self, part):
        mask, flag = self.values(part)
        return availability.state(mask, flag, self.modern)

    def name(self, part):
        return self.page.book.value(self.catalogue.part(self.cat, part))

    def original_name(self, part):
        return self.page.book.original(self.catalogue.part(self.cat, part))

    def row_status(self, part):
        from koctool.model.part_details import detail_refs
        book = self.page.book
        refs = detail_refs(self.catalogue, self.cat, part)
        if any(ref in book.drafts for ref in refs):
            return 'draft'
        if any(book.status(ref) == 'modified' for ref in refs):
            return 'modified'
        if self.page.asset_changed(self.cat, part):
            return 'modified'
        return ''

    def category_name(self, index, row):
        assets = self.assets
        if not self.modern:
            group = assets.text.browse_group(self.cat, index, row)
            if group and group[1]:
                return group[1]
        menus = assets.text.menus.get(9 if self.cat == 10 else self.cat, ())
        if self.cat == 17:
            shapes = assets.category(16)
            n = row['link_index'] if self.modern else row['model']
            return shapes[n]['name'] if 0 <= n < len(shapes) else f'Shape {n}'
        if self.cat in (0, 15) and self.modern:
            labels = assets.text.menus.get(0, ())
            group = row['subgroup']
            return labels[group]['name'] if group < len(labels) else f'{group:04X}'
        if len(menus) > 1 and row['subgroup'] < len(menus):
            return menus[row['subgroup']]['name']
        if len(menus) == 1 and (menus[0]['name'] or '').strip() not in ('', '未定'):
            return menus[0]['name'].strip()             # (the game's caption for the list, e.g. 右肘)
        return dict(self.entries)[self.cat]

    def category_english(self, index, row, text):
        """The English of a row's category (its hover; the column shows the game's caption)."""
        from koctool.model.caption_english import describe
        if not self.modern:
            from koctool.model.edit_groups import english
            return english(text) or describe(text) or ''
        if self.cat == 17:
            from koctool.model.part_details import ENTRANCE_SHAPES
            shapes = self.assets.category(16)
            index = row['link_index']
            n = shapes[index]['source'] if 0 <= index < len(shapes) else -1
            return ENTRANCE_SHAPES[n] if 0 <= n < len(ENTRANCE_SHAPES) else describe(text) or ''
        from koctool.model.part_details import subgroup_choices
        hover = {value: english for value, _, english in subgroup_choices(self.assets, self.cat)}.get(row['subgroup'])
        return hover or describe(text) or (self.assets.text.title(self.cat) if text != self.assets.text.title(self.cat)
                                           else '')

    def current(self):
        index = self.table.currentIndex()
        return index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None

    def selected(self):
        rows = self.table.selectionModel().selectedRows()
        return [r.data(Qt.ItemDataRole.UserRole) for r in rows]

    # ------------------------------------------------------------- refresh
    def _tab(self, index):
        self.page.stop_audio()
        self.cat = self.entries[index][0]
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh(select_first=True)

    def _queue(self):
        self._timer.start()

    def _filters_changed(self):
        self.filters_state['category'] = self.category_filter.currentText()
        self.filters_state['duplicates'] = self.duplicate_filter.currentText()
        self.filters_state['show'] = self.show_filter.currentText()
        self.filters_state['unlock'] = self.unlock_filter.currentText()
        self.page.stop_audio()
        self.refresh()

    def activate(self):
        """Shown again: the list as it was (no refill, which redrew and resized it: the user, 2026-10-20), its values
        brought up to date, its part the side panel's again; a new catalogue or list: filled anew."""
        token = (id(self.catalogue), self.cat)
        if getattr(self, '_filled', None) == token and self.model.rows:
            self.refresh_values()
            self.page.part_selected(self, self.cat, self.current())
            return
        self.refresh()

    def refresh(self, selected=None, *, select_first=False):
        if self.catalogue is None:
            return
        from koctool.model.part_details import ref as detail_ref
        book = self.page.book
        if selected is None and not select_first:
            selected = self.current()
        records = []
        for index, entry in enumerate(self.assets.category(self.cat)):
            row = dict(entry)
            for field in ('source', 'subgroup', 'link_index'):
                try:
                    row[field] = book.value(detail_ref(self.catalogue, self.cat, index, field))
                except Exception:
                    pass
            records.append((index, row, self.category_name(index, row)))
        self.categories = {i: c for i, _, c in records}
        english = {}                    # (one English per category: rows share them)
        self.category_tips = {}
        for i, r, c in records:
            key = (c, r.get('subgroup'), r.get('link_index'))
            if key not in english:
                english[key] = self.category_english(i, r, c)
            self.category_tips[i] = english[key]
        self.ids = {i: r['source'] & 0xFFFF for i, r, _ in records}
        self.counts = Counter(self.ids.values())
        categories = sorted(set(self.categories.values()), key=str.casefold)
        state = self.filters_state
        self._fill_combo(self.category_filter, ('All', *categories), state.get('category', 'All'))
        tips = {}                       # (each category's English on its hover in the list, as in the table)
        for i, _, c in records:
            tips.setdefault(c, self.category_tips.get(i))
        for n in range(self.category_filter.count()):
            tip = tips.get(self.category_filter.itemText(n))
            if tip and tip != self.category_filter.itemText(n):
                self.category_filter.setItemData(n, tip, Qt.ItemDataRole.ToolTipRole)
        self.duplicate_filter.setCurrentText(state.get('duplicates', 'All'))
        self.show_filter.setCurrentText(state.get('show', 'All'))
        flags = sorted({f'{self.values(i)[1]:04X}' for i, _, _ in records})
        self._fill_combo(self.unlock_filter, ('All', *flags), state.get('unlock', 'All'))
        self._size_filters()
        needle = fold(self.search.text().strip())
        expected = SHOWN_STATE.get(self.show_filter.currentText())
        unlock = self.unlock_filter.currentText()
        visible = []
        for index, row, category in records:
            if self.category_filter.currentText() != 'All' and category != self.category_filter.currentText():
                continue
            count = self.counts[self.ids[index]]
            duplicates = self.duplicate_filter.currentText()
            if duplicates == 'Duplicates only' and count < 2 or duplicates == 'Unique only' and count != 1:
                continue
            if needle and needle not in fold(self.name(index)) and needle not in f"{row['source'] & 0xFFFF:04x}" \
                    and needle not in fold(self.original_name(index)):
                continue
            mask, flag = self.values(index)
            if unlock != 'All' and f'{flag:04X}' != unlock:
                continue
            if expected is not None and availability.state(mask, flag, self.modern) != expected:
                continue
            visible.append((index, row, category))
        self.model.set_rows(visible)
        self._filled = (id(self.catalogue), self.cat)
        target = selected if selected in {v[0] for v in visible} else None
        if target is None and visible:
            target = self.proxy.index(0, 0).data(Qt.ItemDataRole.UserRole)
        self.select(target)
        self._update_buttons()

    @staticmethod
    def _fill_combo(combo, values, current):
        combo.blockSignals(True)
        combo.clear()
        combo.addItems(values)
        combo.setCurrentText(current if current in values else 'All')
        combo.blockSignals(False)

    def select(self, part):
        if part is None:
            self.table.clearSelection()
            self._current(QModelIndex(), QModelIndex())
            return
        row = self.model.index_of(part)
        if row is None:
            return
        index = self.proxy.mapFromSource(self.model.index(row, 0))
        self.table.setCurrentIndex(index)
        self.table.selectRow(index.row())
        self.table.scrollTo(index)

    def refresh_values(self):
        self.model.refresh()
        self._update_buttons()

    # ------------------------------------------------------------ actions
    def _current(self, current, previous):
        part = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        self._update_buttons()
        self.page.part_selected(self, self.cat, part)

    def _update_buttons(self):
        part = self.current()
        page = self.page
        busy = page.busy
        has = part is not None
        sound = sound_category(self.cat, self.modern)
        source = self.assets.category(self.cat)[part]['source'] & 0xFFFF if has else 0
        from koctool.model.expanded_assets import is_added
        from koctool.model.part_additions import ADDABLE, LEGACY_ADDABLE
        self._playable = has and sound and source != 0xFFFF and not busy
        self.import_button.setEnabled(has and not busy and source != 0xFFFF and
                                      self.cat not in ((1, 18) if self.modern else (1,)))
        addable = ADDABLE if self.modern else LEGACY_ADDABLE
        self.add_button.setVisible(self.cat in addable)
        self.add_button.setEnabled(has and not busy)
        self.delete_button.setVisible(self.cat in addable)
        self.delete_button.setEnabled(has and not busy and is_added(self.assets, self.cat, part))
        self.refresh_reorder_button()

    def refresh_reorder_button(self):
        from koctool.model.head_order import PART_ORDER_CATEGORIES
        reorderable = (self.catalogue is not None and self.modern and self.cat in PART_ORDER_CATEGORIES)
        self.reorder_button.setVisible(reorderable)
        self.reorder_button.setEnabled(reorderable and not self.page.busy and not self.page._op_running)

    def _double_clicked(self, index):
        if sound_category(self.cat, self.modern):
            # An audio entry plays on a double-click on its name in the Part column, and only there (the user,
            # 2026-10-21); choosing another entry stops it (EditModePage.show_sound_panel).
            if index.column() == PartListModel.NAME and self._playable:
                self.play()
            return
        if index.column() in (PartListModel.ID, PartListModel.NAME, PartListModel.CATEGORY):
            self.show_details()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            part = self.current()
            if part is not None:
                self.page.toggle_part(self.cat, part)
            return
        if event.key() == Qt.Key.Key_F2:
            self.start_rename()
            return
        super().keyPressEvent(event)

    def _menu(self, point):
        index = self.table.indexAt(point)
        if not index.isValid():
            return
        part = index.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction('Rename', self.start_rename)
        script = False
        ref = self.catalogue.part(self.cat, part)
        for width, text in (('full', 'Convert name to full width'), ('half', 'Convert name to half width')):
            action = menu.addAction(text, lambda w=width: self.page.convert_name(ref, w))
            action.setEnabled(not script and (width == 'full' or self.page.widths.ascii_installed))
        menu.addAction('Copy name', lambda: self.page.copy_text(self.name(part)))
        menu.addAction('Who uses this?', lambda: self.show_users(part))
        menu.addSeparator()
        # (no Part details or Cycle availability: the Details tab and the badge beside the tabs do those; the user,
        # 2026-10-21, "Remove Cycle Availability and Part Details from the right click menu")
        menu.addAction('Reset selected', self.reset_selected)
        menu.exec(self.table.viewport().mapToGlobal(point))

    def show_users(self, part):
        from copy import copy
        from PyQt6.QtWidgets import QDialogButtonBox, QTreeWidget, QTreeWidgetItem
        from koctool.iso.inventory_reader import IsoImage
        from koctool.model.edit_text import EditText
        from koctool.model.part_usage import find_users
        from koctool.model.wrestler_records import WrestlerRecords
        from koctool.qt.tasks import run_task

        cat = self.cat
        row = dict(self.assets.category(cat)[part], source=self.ids[part])
        snapshot = self.page.snapshot_session()
        assets = copy(self.assets)
        dialog = QDialog(self)
        dialog.setWindowTitle('Who uses this?')
        dialog.resize(700, 440)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(f'{display(self.name(part)) or "(unnamed)"} · {self.ids[part]:04X}'))
        status = label('Looking up wrestler attires…', 'muted')
        status.setWordWrap(True)
        layout.addWidget(status)
        table = QTreeWidget()
        table.setRootIsDecorated(False)
        table.setHeaderLabels(['Wrestler', 'ID', 'Attires', 'Roster'])
        table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2, 3):
            table.header().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(table, 1)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(dialog.reject)
        layout.addWidget(close)

        def work(context):
            with IsoImage(snapshot.iso) as iso:
                assets.text = EditText.open(iso, snapshot.edits, snapshot.files)
                assets.executable = assets.text.executable
                context.check()
                return find_users(WrestlerRecords(assets), cat, part, row)

        def done(groups):
            for section, roster, name, attires in groups:
                QTreeWidgetItem(table, [display(name), f'{roster:04X}', ', '.join(map(str, attires)), section])
            status.setText('Wrestler attires assigned to this entry.' if groups else
                           'No wrestler attires in this project use this entry.')
            if groups and self.counts[row['source']] > 1:
                status.setText('Entries that share the same stored assignment can show the same wrestlers.')

        def failed(error):
            if not task.cancelled:
                status.setText(f'Could not read wrestler assignments. {error}')

        task = run_task(work, done=done, failed=failed)
        try:
            dialog.exec()
        finally:
            task.cancel()
            dialog.deleteLater()

    def start_rename(self):
        index = self.table.currentIndex()
        if index.isValid():
            self.table.edit(index.sibling(index.row(), PartListModel.EDIT))

    def rename(self, part, value):
        self.page.rename_part(self.cat, part, value)

    def show_details(self):
        part = self.current()
        if part is not None:
            self.page.show_details(self.cat, part)

    def import_menu(self):
        part = self.current()
        if part is not None:
            self.page.import_menu(self.cat, part, getattr(self.page, 'import_button', self.import_button))

    def play(self):
        part = self.current()
        if part is not None:
            self.page.play_part(self.cat, part)

    def add_record(self):
        part = self.current()
        if part is not None:
            self.page.add_record(self.cat, part)

    def delete_record(self):
        part = self.current()
        if part is not None:
            self.page.delete_record(self.cat, part)

    def reset_selected(self):
        parts = self.selected() or ([self.current()] if self.current() is not None else [])
        self.page.reset_parts(self.cat, parts)

    def unlock_selected(self):
        self.page.unlock_parts(self.cat, self.selected())


# ================================================================ availability
class AvailabilityModel(QAbstractTableModel):
    ID, NAME, GROUP, ENABLED, FLAGS = range(5)

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.rows = []
        self.headers = ('ID', 'Name', 'Promotion / Group', 'Availability', 'Flags')

    def set_rows(self, rows, headers):
        self.beginResetModel()
        self.rows, self.headers = rows, headers
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 5

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.headers[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        panel = self.panel
        column = index.column()
        if role == Qt.ItemDataRole.UserRole:
            return row.id
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.UserRole + 1):
            sort = role == Qt.ItemDataRole.UserRole + 1
            if column == self.ID:
                return row.id if sort else f'{row.id:04X}'
            if column == self.NAME:
                return row.name
            if column == self.GROUP:
                return row.promotion
            flag = panel.value(row)
            state = panel.state(row)
            if column == self.ENABLED:
                return state if sort else ('-' if flag is not None and flag < 0 else MARKS[state])
            return panel.model_module.flag_text(flag, panel.catalogue.modern)
        if role == Qt.ItemDataRole.TextAlignmentRole and column in (self.ID, self.ENABLED):
            return Qt.AlignmentFlag.AlignCenter
        if role == Qt.ItemDataRole.BackgroundRole:
            return status_brush(panel.row_status(row))
        if role == Qt.ItemDataRole.ForegroundRole and row.reserved:
            return QColor(theme.tokens().text_faint)
        return None

    def refresh(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, 4))


class AvailabilityPanel(QWidget):
    """Roster, promotion, arena or referee availability with the shared filters."""

    def __init__(self, page, kind):
        super().__init__()
        from koctool.model import (arena_availability, promotion_availability, referee_availability,
                                   wrestler_availability)
        self.page = page
        self.kind = kind
        spec = {
            'wrestlers': (wrestler_availability, 'Wrestler', 'Roster', 'Promotion / Group',
                          'All wrestler IDs, including hidden entries and empty custom slots.',
                          'Choose availability and a hexadecimal unlock value. The table shows the stored flag; '
                          'project Unlock overrides apply separately.'),
            'promotions': (promotion_availability, 'Promotion', 'Roster', 'Promotion / Group',
                           'All native promotions, including hidden groups.',
                           'Choose availability and a hexadecimal unlock value. Edit names and membership in '
                           'Promotions.'),
            'arenas': (arena_availability, 'Arena', 'List', 'Type', 'Venues and ring designs, listed by native ID.',
                       'Choose Available, Hidden, or Unlockable (the original game condition).\nGreen unlock 0040 uses the '
                       'combined-disc state. An edited arena choice takes priority; unedited choices keep the native '
                       'rules.\nRopes use the game’s native mesh or procedural geometry and colours, shown at rest.'),
            'referees': (referee_availability, 'Referee', 'List', 'Type', 'Referees, including hidden designs.',
                         'Referee flags use 0001 for the game’s own unlock condition. Availability controls '
                         'Configuration. Match rules select referees separately.'),
        }[kind]
        (self.model_module, self.singular, bank_label, self.group_title, description, self.help_text) = spec
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label(bank_label, 'faint'))
        self.bank = QComboBox()
        self.bank.setMinimumWidth(260)
        self.bank.activated.connect(lambda *_: self.bank_changed())
        top.addWidget(self.bank)
        top.addStretch(1)
        self.capacity_button = None
        if kind == 'wrestlers':
            self.capacity_button = button('Created-wrestler slots…', 'users', clicked=page.capacity_dialog,
                                          tooltip='Increase the number of created-wrestler slots')
            top.addWidget(self.capacity_button)
        editor = {'wrestlers': ('Open in Wrestlers', 'users'), 'promotions': ('Open in Promotions', 'flag'),
                  'referees': ('Open in Referees', 'whistle')}.get(kind)
        self.open_button = None
        if editor:
            self.open_button = button(editor[0], editor[1], variant='ghost', clicked=self.open_record)
            top.addWidget(self.open_button)
        layout.addLayout(top)
        layout.addWidget(label(description + ' Click a heading to sort. Click Availability to cycle it; '
                                             'double-click a row for its availability. Badges: Available, Unlockable (a game unlock) or Hidden.',
                               'muted', wrap=True))
        self.search = SearchField('Search names, groups or hexadecimal IDs')
        self.search.textChanged.connect(lambda *_: self._timer.start())
        filters = _filter_bar(self)
        row = QHBoxLayout()
        row.addWidget(self.search, 1)
        row.addLayout(filters)
        layout.addLayout(row)
        for combo in (self.show_filter, self.unlock_filter):
            combo.activated.connect(lambda *_: self._filters_changed())
        self.unlock_button.clicked.connect(self.unlock_selected)
        self.model = AvailabilityModel(self)
        self.proxy = _SortProxy(self)
        self.proxy.setSourceModel(self.model)
        self.table = _Table()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(AvailabilityModel.ENABLED, StateDelegate(self.table))
        header = self.table.horizontalHeader()
        for column, mode in ((0, QHeaderView.ResizeMode.ResizeToContents), (1, QHeaderView.ResizeMode.Stretch),
                             (2, QHeaderView.ResizeMode.Interactive), (3, QHeaderView.ResizeMode.ResizeToContents),
                             (4, QHeaderView.ResizeMode.Interactive)):
            header.setSectionResizeMode(column, mode)
        header.resizeSection(2, 180)
        header.resizeSection(4, 200)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.clicked.connect(self._clicked)
        self.table.doubleClicked.connect(self._double_clicked)
        self.table.selectionModel().currentRowChanged.connect(self._current)
        self.table.customContextMenuRequested.connect(self._menu)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.details_button = button('Availability…', 'settings', clicked=self.edit_selected)
        self.reset_button = button('Reset selected', 'undo', variant='ghost', clicked=self.reset_selected)
        self.reset_all_button = button('Reset list to ISO', 'undo', variant='ghost', clicked=self.reset_defaults,
                                       tooltip='Restore every availability flag in this list to the original disc')
        actions.addWidget(self.reset_all_button)
        actions.addStretch(1)
        actions.addWidget(self.reset_button)
        actions.addWidget(self.details_button)
        layout.addLayout(actions)
        self.count = label('', 'faint', wrap=True)
        self.note = label('', 'muted', wrap=True)
        layout.addWidget(self.count)
        layout.addWidget(self.note)
        self.items = {}
        self.banks = ()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(150)
        self._timer.timeout.connect(self.refresh)

    @property
    def catalogue(self):
        return self.page.catalogue

    @property
    def bank_id(self):
        index = self.bank.currentIndex()
        return self.banks[index][0] if 0 <= index < len(self.banks) else None

    def value(self, row):
        return self.page.book.value(row.ref)

    def state(self, row):
        return self.model_module.state(self.value(row), self.catalogue.modern)

    def row_status(self, row):
        book = self.page.book
        if row.ref in book.drafts:
            return 'draft'
        if not row.reserved and self.state(row) == 0:
            return 'hidden'
        return book.status(row.ref)

    def load_banks(self):
        previous = self.bank_id
        self.banks = tuple(self.model_module.banks(self.catalogue))
        self.bank.blockSignals(True)
        self.bank.clear()
        self.bank.addItems([title for _, title in self.banks])
        keys = [key for key, _ in self.banks]
        default = 1 if self.kind == 'arenas' and len(keys) > 1 else 0
        self.bank.setCurrentIndex(keys.index(previous) if previous in keys else default)
        self.bank.blockSignals(False)

    def activate(self):
        if not self.banks or self.bank.count() == 0:
            self.load_banks()
        self.refresh()

    def bank_changed(self):
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.refresh(select_first=True)

    def _filters_changed(self):
        self.page.availability_filters['show'] = self.show_filter.currentText()
        self.page.availability_filters['unlock'] = self.unlock_filter.currentText()
        self.refresh()

    def refresh(self, selected=None, *, select_first=False):
        if self.catalogue is None or self.bank_id is None:
            return
        if selected is None and not select_first:
            index = self.table.currentIndex()
            selected = index.data(Qt.ItemDataRole.UserRole) if index.isValid() else None
        try:
            rows = tuple(self.model_module.rows(self.catalogue, self.bank_id))
        except Exception as exc:
            rows = ()
            self.note.setText(str(exc))
        self.items = {r.id: r for r in rows}
        state = self.page.availability_filters
        self.show_filter.setCurrentText(state.get('show', 'All'))
        flags = sorted({f'{self.value(r):04X}' for r in rows if self.value(r) is not None and 0 <= self.value(r) <= 0xFFFF})
        PartListPanel._fill_combo(self.unlock_filter, ('All', *flags), state.get('unlock', 'All'))
        needle = fold(self.search.text().strip())
        expected = SHOWN_STATE.get(self.show_filter.currentText())
        unlock = self.unlock_filter.currentText()
        visible = []
        for row in rows:
            flag = self.value(row)
            if unlock != 'All' and f'{flag:04X}' != unlock:
                continue
            if expected is not None and self.state(row) != expected:
                continue
            if needle and needle not in fold(f'{row.id:04x} {row.name} {row.promotion}'):
                continue
            visible.append(row)
        self.model.set_rows(visible, ('ID', self.singular, self.group_title, 'Availability', 'Flags'))
        self.count.setText(f'{len(visible):,} of {len(rows):,} entries. IDs are four-character hexadecimal values '
                           'within the selected list.')
        ids = {r.id for r in visible}
        target = selected if selected in ids else None
        if target is None and visible:
            target = self.proxy.index(0, 0).data(Qt.ItemDataRole.UserRole)
        self.select(target)

    def select(self, row_id):
        if row_id is None:
            self._current(QModelIndex(), QModelIndex())
            return
        row = next((i for i, r in enumerate(self.model.rows) if r.id == row_id), None)
        if row is None:
            return
        index = self.proxy.mapFromSource(self.model.index(row, 0))
        self.table.setCurrentIndex(index)
        self.table.selectRow(index.row())
        self.table.scrollTo(index)

    def refresh_values(self):
        self.model.refresh()
        self._buttons()

    def current_row(self):
        index = self.table.currentIndex()
        return self.items.get(index.data(Qt.ItemDataRole.UserRole)) if index.isValid() else None

    def ready(self, row):
        return row is not None and not row.reserved and not self.page.busy

    def _buttons(self):
        row = self.current_row()
        ready = self.ready(row)
        self.details_button.setEnabled(ready)
        self.reset_button.setEnabled(ready and self.page.book.can_reset(row.ref))
        if self.open_button:
            self.open_button.setEnabled(row is not None and not row.reserved)
        self.unlock_button.setEnabled(not self.page.busy)

    def _current(self, current, previous):
        row = self.items.get(current.data(Qt.ItemDataRole.UserRole)) if current.isValid() else None
        self._buttons()
        self.note.setText(self._note(row))
        self.page.availability_selected(self, row)

    def _note(self, row):
        c = self.catalogue
        if self.kind == 'wrestlers':
            if row and row.reserved:
                return 'Empty custom-wrestler slot: reserved for wrestlers created in the game.'
            return {2019: 'These are base-roster flags. Match Maker selects its booking roster from scenario membership, '
                          'show eligibility, group limits and current champions.',
                    2006: 'Edit Mode samples have separate menu flags. Changes here apply to this menu only.'}.get(
                self.bank_id, 'Flags control this roster only. Promotion availability and game-mode rules still apply.')
        if self.kind == 'promotions':
            return 'Availability controls this promotion in the selected roster. Edit names and membership in Promotions.'
        if self.kind == 'arenas':
            return ('Availability changes apply to this venue or ring design.' if c.modern else
                    'Green unlock 0040 uses combined-disc availability. Other unedited match-mode restrictions remain '
                    'in effect.' if c.green else 'Red rings 0007-0009 have no native texture set and remain unavailable.')
        return 'Referee appearance is edited in Referees. Match referee assignments are edited in Survival → Rules.'

    def _clicked(self, index):
        if index.column() == AvailabilityModel.ENABLED:
            row = self.items.get(index.data(Qt.ItemDataRole.UserRole))
            self.toggle(row)

    def _double_clicked(self, index):
        if index.column() != AvailabilityModel.ENABLED:
            self.edit_selected()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.toggle(self.current_row())
            return
        super().keyPressEvent(event)

    def _menu(self, point):
        index = self.table.indexAt(point)
        if not index.isValid():
            return
        menu = QMenu(self)
        menu.addAction('Availability…', self.edit_selected)
        menu.addAction('Reset selected', self.reset_selected)
        if self.open_button:
            menu.addAction(self.open_button.text(), self.open_record)
        menu.exec(self.table.viewport().mapToGlobal(point))

    def hidden_flag(self, row):
        return 2 if self.catalogue.modern or row.ref.kind == 'referee_availability' else 0xFFFF

    def toggle(self, row):
        if not self.ready(row):
            return
        from koctool.model.availability_values import cycle, policy
        c = self.catalogue
        value = cycle(self, row.ref, self.value(row), self.page.book.original(row.ref), self.state(row),
                      policy(c, row.ref), self.hidden_flag(row))
        self.apply(row, value)

    def apply(self, row, value, restore=False, refresh=True):
        if not self.ready(row):
            return
        try:
            self.catalogue.edited_many({row.ref: value}, restore={row.ref} if restore else ())
        except ValueError as exc:
            self.page.window.toast(str(exc), 'warning')
            return
        self.page.book.set(row.ref, value, restore=restore)
        self.page.changed()
        if refresh:
            self.refresh_values()

    def unlock_selected(self):
        ids = [i.data(Qt.ItemDataRole.UserRole) for i in self.table.selectionModel().selectedRows()]
        rows = [self.items[i] for i in ids if i in self.items]
        changed = 0
        for row in rows:
            if self.ready(row):
                self.apply(row, 0, refresh=False)
                changed += 1
        self.refresh_values()
        self.page.status(f'{changed} selected entries unlocked.')

    def reset_selected(self):
        ids = [i.data(Qt.ItemDataRole.UserRole) for i in self.table.selectionModel().selectedRows()]
        for row in (self.items[i] for i in ids if i in self.items):
            if self.ready(row):
                self.apply(row, self.page.book.original(row.ref), restore=True, refresh=False)
        self.refresh_values()

    def reset_defaults(self):
        if self.page.busy:
            return
        for row in self.model_module.rows(self.catalogue, self.bank_id):
            if row.reserved:
                continue
            self.page.book.set(row.ref, self.page.book.original(row.ref), restore=True, emit=False)
        self.page.book.changed.emit()
        self.page.changed()
        self.refresh_values()
        self.page.status(f'{self.singular} availability in this list reset to ISO defaults.')

    def edit_selected(self):
        row = self.current_row()
        if not self.ready(row):
            return
        from koctool.model.availability_values import policy
        c = self.catalogue
        dialog = AvailabilityDialog(self.page.window, title=f'{self.singular} Availability',
                                    name=f'{row.id:04X} · {row.name}', current=self.value(row),
                                    original=self.page.book.original(row.ref), unlocks=policy(c, row.ref),
                                    hidden=self.hidden_flag(row),
                                    state=lambda v: self.model_module.state(v, c.modern), help_text=self.help_text)
        if dialog.exec():
            self.apply(row, dialog.result_value, restore=dialog.used_default)

    def open_record(self):
        row = self.current_row()
        if row is None or row.reserved:
            return
        self.page.open_record(self.kind, self.bank_id, row)


# ===================================================================== dialogs
class AvailabilityChoice(QWidget):
    """Visibility kind plus an editable hexadecimal unlock value (legacy AvailabilityChoice)."""

    def __init__(self, *, current, original, unlocks, hidden=2, state=None, parent=None, on_change=None):
        super().__init__(parent)
        self.original, self.unlocks, self.hidden = original, tuple(unlocks), hidden
        self.classify = state or (lambda v: 1 if v in (0, 1) else 0 if v in (2, 3, 65535) else -1)
        self.on_change = on_change
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.addWidget(label('Availability'), 0, 0)
        self.kind = QComboBox()
        grid.addWidget(self.kind, 0, 1)
        grid.addWidget(label('Unlock value (hex)'), 1, 0)
        self.unlock = QComboBox()
        self.unlock.setEditable(True)
        grid.addWidget(self.unlock, 1, 1)
        grid.setColumnStretch(1, 1)
        values = tuple(dict.fromkeys((*self.unlocks, *(v for v in (current, original) if self.classify(v) == -1))))
        self.allowed = values
        self.kind.addItems(('Available', 'Unlockable', 'Hidden') if values else ('Available', 'Hidden'))
        self.unlock.addItems([f'{v:04X}' for v in values])
        self.kind.activated.connect(lambda *_: self.changed())
        self.unlock.activated.connect(lambda *_: self.changed())
        self.unlock.lineEdit().editingFinished.connect(self.changed)
        self.set(current)

    def set(self, value):
        self.initial = value
        self.initial_kind = {1: 'Available', -1: 'Unlockable', 0: 'Hidden'}[self.classify(value)]
        self.kind.setCurrentText(self.initial_kind)
        candidate = (value if self.classify(value) == -1 else self.original if self.classify(self.original) == -1
                     else self.unlocks[0] if self.unlocks else 0)
        self.unlock.setCurrentText(f'{candidate:04X}')
        self.enable()

    def enable(self):
        self.unlock.setEnabled(self.kind.currentText() == 'Unlockable' and self.isEnabled())

    def changed(self):
        self.enable()
        if self.on_change:
            self.on_change()

    def value(self):
        kind = self.kind.currentText()
        if kind == 'Unlockable':
            try:
                value = int(self.unlock.currentText().strip(), 16)
            except ValueError:
                raise ValueError('Enter a hexadecimal unlock value, for example 0004.') from None
            if value not in self.allowed:
                raise ValueError('Choose an unlock value supported by this field.')
            return value
        if kind == self.initial_kind:
            return self.initial
        return self.hidden if kind == 'Hidden' else 0


class AvailabilityDialog(QDialog):
    def __init__(self, window, *, title, name, current, original, unlocks, hidden, state, help_text):
        super().__init__(window)
        self.setWindowTitle(title)
        self.result_value = None
        self.used_default = False
        self.original = original
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 18, 22, 16)
        layout.setSpacing(12)
        layout.addWidget(label(title, 'h2'))
        layout.addWidget(label(name, 'muted'))
        self.choice = AvailabilityChoice(current=current, original=original, unlocks=unlocks, hidden=hidden,
                                         state=state, on_change=lambda: setattr(self, 'used_default', False))
        layout.addWidget(self.choice)
        layout.addWidget(label(help_text, 'faint', wrap=True))
        self.error = label('', 'error', wrap=True)
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addWidget(button('ISO default', 'undo', variant='ghost', clicked=self.defaults))
        actions.addStretch(1)
        ok = button('Apply', 'check', variant='primary', clicked=self.commit)
        ok.setDefault(True)
        actions.addWidget(ok)
        actions.addWidget(button('Cancel', clicked=self.reject))
        layout.addLayout(actions)
        self.resize(460, self.sizeHint().height())

    def defaults(self):
        self.choice.set(self.original)
        self.used_default = True

    def commit(self):
        try:
            self.result_value = self.original if self.used_default else self.choice.value()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()
