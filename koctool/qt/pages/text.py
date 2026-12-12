"""Game Text: shared menus, mode scripts, every identified text file and the edit screens' option text (Profile /
Name entry, Skill, Parameter, Moves, COM logic: option_text), in all three games.

Laid out as Edit Mode's pages are (the user, 2026-10-22: "I need everything in the main text section to be laid out
like the "Profile" page"): the sections listed on the left (TEXT, OPTION TEXT), a bar naming what is shown, then the
section's lists (Text files: the file list) beside its table, and a side panel of the list's Caption frame over the
row's Row frame. Text is edited in place with a per-editor Full ／ Half switch (F8). Typed and pasted characters are
converted immediately and stored exactly as shown; the field's Shift-JIS byte use is on its hover. One catalogue
(GameTextCatalogue, an EditTextCatalogue) holds every list, so one Apply stages them all together.
"""
from dataclasses import dataclass
import struct
import threading

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PyQt6.QtWidgets import (QAbstractItemView, QHBoxLayout, QHeaderView, QListWidget, QListWidgetItem, QMenu,
                             QSizePolicy, QSplitter, QStackedWidget, QTableView, QVBoxLayout, QWidget)

from koctool.model import text_width
from koctool.model.game_text_catalogue import DIALOGUE_KINDS
from koctool.qt import theme
from koctool.qt.pages.catalogue_text import (CatalogueGroup, CatalogueHost, CatalogueRow, DraftBook, is_text,
                                             TextRowsView, WidthState, commit_views, display, offer_ascii_install,
                                             views_uncommitted, width_shortcut)
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.option_text import (RAIL_WIDTH, CaptionKey, GroupPanel, ListPanel, MappingKey, OptionTextHost,
                                          OptionTextPanel, sections as option_sections)
from koctool.qt.pages.screen_text import SCREEN_SECTION, PictureKey, ScreensPanel, ScreenTextHost, SpriteKey
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, EmptyState, SearchField, enable_row_hover, label

# Text-file indexes depend only on the source disc; keep them for the session.
_INDEXES = {}
_INDEX_LOCK = threading.Lock()


@dataclass
class TextModel:
    assets: object
    catalogue: object
    indexed: bool
    iso: str = ''


def _open_assets(context, index=None):
    """TextEditorAssets without the slow text-file identification unless supplied."""
    from pathlib import Path
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import EditText
    from koctool.model.text_editor_assets import TextEditorAssets
    from koctool.projects.file_replacement import FileReplacement
    context.progress('Reading game text…', 5)
    with IsoImage(context.iso) as iso:
        text = EditText.open(iso, context.edits, context.files)
        entry = next(e for e in iso.entries if e.name == iso.serial)
        replacement = context.files.get(entry.path)
        executable = (replacement.data if isinstance(replacement, FileReplacement) else
                      Path(replacement).read_bytes() if replacement else iso.read_entry(entry))
        original = iso.read_entry(entry) if replacement else executable
        serial = iso.serial
    return TextEditorAssets(serial, text, executable, entry.path, original, tuple(index or ()))



def text_index(assets, progress=None):
    """Identified text files of the source archive (cached per disc for the session)."""
    key = (assets.profile, assets.text.archive)
    with _INDEX_LOCK:
        cached = _INDEXES.get(key)
    if cached is not None:
        return cached
    from koctool.archive.catalog_cache import index_cached
    rows = index_cached(assets.text.original_document, assets.text.archive, progress=progress)
    result = tuple(r for r in rows if r.info.text)
    with _INDEX_LOCK:
        _INDEXES[key] = result
    return result


class FileListModel(QAbstractTableModel):
    HEADERS = ('File', 'Contents')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.files = []
        self.summary = lambda number: ''        # (the page's: a file's breakdown, when its format knows one)

    def set_files(self, files):
        self.beginResetModel()
        self.files = list(files)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.files)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 2

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return self.HEADERS[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        item = self.files[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.name if index.column() == 0 else item.description
        if role == Qt.ItemDataRole.UserRole:
            return item.number
        if role == Qt.ItemDataRole.ToolTipRole:
            # (its layout too: the rail has room for the name and the contents only; and where else the tool uses
            # it, 2026-10-23: "which files in this list have been reference in other parts of the tool")
            layout = LAYOUTS.get(item.info.get('structure'), item.info.get('structure', ''))
            return '\n'.join(bit for bit in (' · '.join(bit for bit in (item.name, item.description, layout) if bit),
                                             self.summary(item.number), getattr(item, 'uses', '')) if bit)
        return None


LAYOUTS = {'A': 'Pointer table', 'B': 'Pointer table', 'C': 'Pointer table', 'fixed': 'Fixed slots',
           'records': 'Name records', 'embedded': 'Fields in binary', 'plain': 'Script lines', 'nul': 'String pool',
           'headered': 'Character list'}


class FilesPanel(ListPanel):
    """Text files: the searchable list of the archive's text files in the rail's place (as wide as every section's
    rail), the file chosen in the table beside it."""

    def __init__(self, page, waiting):
        left = QWidget()
        left.setMinimumWidth(170)               # (GroupRail's bounds)
        left.setMaximumWidth(260)
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)                    # (the table's own search to its table: the lists in line)
        self.search = SearchField('Search files or contents')
        column.addWidget(self.search)
        self.model = FileListModel(page)
        self.proxy = QSortFilterProxyModel(page)
        self.proxy.setSourceModel(self.model)
        self.proxy.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.proxy.setFilterKeyColumn(-1)
        self.table = enable_row_hover(QTableView())
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.horizontalHeader().hide()    # (a rail: no column titles, as no other section's has)
        self.table.setSortingEnabled(False)
        self.table.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # (each file's whole name, its contents in the rest: cut short, whole on hover)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        column.addWidget(self.table, 1)
        # (every row of every file: six files have more than the 4,000 it once showed, the rest reached only by a
        # search; 2026-10-23, every .koctext file checked as the editors show it)
        self.view = TextRowsView(page)
        super().__init__(page, left, self.view, waiting)
        page.adopt_view(self.view)

    def views(self):
        return (self.view,)

    def current_view(self):
        return self.view


class TextPage(ScreenTextHost, OptionTextHost, CatalogueHost, EditorPage):
    title = 'Game Text'
    subtitle = 'Menus, modes, text files and option text with half/full width entry'

    # (each word's first letter a capital, as the side bar's: the user, 2026-10-24, "Ensure each word has the first
    # letter capitalised. This needs to happen for all list buttons similar to this")
    SECTIONS = (('menu', 'Menu Text', 'list'), ('mode', 'Mode Text', 'route'), ('files', 'Text Files', 'file-text'))

    # ---------------------------------------------------------------- build
    def build(self, body):
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP
        self.book = DraftBook(self)
        self.widths = WidthState(self, install=lambda then: offer_ascii_install(self, then))
        self.widths.changed.connect(lambda *_: self._width_note())
        self._index_task = None
        self.section = None
        self.sections = {}                  # section key -> its ListPanel (an option page's made when first shown)
        self.views, self.rails = {}, {}     # (TEXT's: menu, mode, files)
        self._text_editors = []             # every table's Row frame, in the side panel
        self._show_after = None
        self.rail_width = RAIL_WIDTH
        self._build_option_text()
        self._build_screen_text()
        self.width_note = label('', 'faint')
        self.toolbar_left.addWidget(self.width_note)
        from koctool.qt.widgets import button
        from koctool.qt.pages.ascii_font_editor import open_font_editor
        self.font_button = button('Half-width lettering…', clicked=lambda: open_font_editor(self))
        self.toolbar_left.addWidget(self.font_button)
        from koctool.qt.pages.caption_fit_editor import fit_caption_boxes
        self.fit_boxes_button = button('Fit captions to boxes', clicked=lambda: fit_caption_boxes(self),
                                       tooltip='Fit modified image captions to their known screen bars')
        self.toolbar_left.addWidget(self.fit_boxes_button)
        from koctool.qt.pages.translation_editor import use_english
        self.translate_button = button('Use English…', clicked=lambda: use_english(self),
                                       tooltip='Review and use the English translations shown in tooltips')
        self.toolbar_left.addWidget(self.translate_button)

        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(FRAME_GAP)
        split.setChildrenCollapsible(False)
        self.nav = QListWidget()
        self.nav.setObjectName('SectionNav')
        self.nav.setMinimumWidth(205)
        self.nav.setMaximumWidth(260)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.currentItemChanged.connect(self._nav_changed)
        split.addWidget(self.nav)
        # The section's lists and the side panel under a bar naming what is shown, as Edit Mode has them.
        detail = QWidget()
        column = QVBoxLayout(detail)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(FRAME_GAP)
        column.addWidget(self._build_header())
        inner = QSplitter(Qt.Orientation.Horizontal)
        inner.setHandleWidth(FRAME_GAP)
        inner.setChildrenCollapsible(False)
        self.section_stack = QStackedWidget()
        inner.addWidget(self.section_stack)
        self.right = self._build_side()
        inner.addWidget(self.right)
        # (the lists and the side panel share the room 3 : 2, as Edit Mode's and the Wrestlers page's do)
        inner.setStretchFactor(0, 3)
        inner.setStretchFactor(1, 2)
        column.addWidget(inner, 1)
        split.addWidget(detail)
        split.setStretchFactor(0, 0)                # (the section list keeps its width)
        split.setStretchFactor(1, 1)
        self.split, self.inner = split, inner
        self._sized = False
        layout.addWidget(split)
        self.mode_waiting = EmptyState('refresh', 'Identifying Text Files…',
                                       'Mode scripts are located by scanning the text archive once per session.')
        self.files_waiting = EmptyState('refresh', 'Identifying Text Files…',
                                        'The text archive is scanned once per session to find text tables, scripts '
                                        'and labels stored inside binary files.')
        for key in ('menu', 'mode'):
            panel = GroupPanel(self, self.mode_waiting if key == 'mode' else None)
            self._add_section(key, panel)
            self.views[key], self.rails[key] = panel.rows, panel.rail
        self.mode_holder = self.sections['mode'].holder
        files = FilesPanel(self, self.files_waiting)
        self._add_section('files', files)
        self.files_holder = files.holder
        self.file_search, self.file_model, self.file_proxy = files.search, files.model, files.proxy
        self.file_model.summary = self.file_summary
        self.file_table, self.file_view = files.table, files.view
        self.views['files'] = self.file_view
        self.file_table.customContextMenuRequested.connect(self._file_menu)
        self.file_table.selectionModel().currentRowChanged.connect(self._file_chosen)
        self.file_search.textChanged.connect(self.file_proxy.setFilterFixedString)
        self.file_search.textChanged.connect(lambda *_: self._file_count())
        self._build_nav(None)
        self._style_nav()
        theme.follow(self, lambda: self._style_nav())
        width_shortcut(self, self.widths)
        self.book.changed.connect(self._drafts_changed)
        self.show_section('menu')

    def _build_header(self):
        """The bar over the lists and the side panel, as Edit Mode's: the section's icon, the list's name (a voice's,
        a move's) and what it is."""
        from koctool.qt.pages.wrestler_widgets import FRAME_PADDING
        from koctool.qt.widgets import IconBadge
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.badge = IconBadge('list', None, 42)
        row.addWidget(self.badge)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.name_label = label('', 'h2')
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.name_label.setMinimumWidth(1)          # (a long name is cut short rather than widen the page)
        self.subtitle_label = label('', 'muted')
        self.subtitle_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.subtitle_label.setMinimumWidth(1)
        titles.addWidget(self.name_label)
        titles.addWidget(self.subtitle_label)
        row.addLayout(titles, 1)
        card.body.addLayout(row)
        self.header_card = card
        return card

    def _build_side(self):
        """The side panel of every section: the list's Caption frame on top (one size everywhere: "No caption
        picture" for a list without one), a voice's player or a move name's move under it when there is one, then the
        row's Row frame (each table's, moved here from under it: 2026-10-21, "For text only windows. Move the Row
        frame from the bottom to the right")."""
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP
        side = QWidget()
        side.setMinimumWidth(320)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(FRAME_GAP)
        column.addWidget(self.caption_card)
        self.caption_card.show()
        column.addWidget(self.preview_card, 1)
        column.addWidget(self.part_frame, 1)        # (a screen's part chosen on its render: screen_text)
        self.text_slot = QVBoxLayout()
        self.text_slot.setContentsMargins(0, 0, 0, 0)
        self.text_slot.setSpacing(FRAME_GAP)
        self.text_slot.addWidget(self.row_caption)
        column.addLayout(self.text_slot)
        # A row of several values (a Secret Shop item, a rule …): its fields in the Row frame's place, each its own
        # control (the user, 2026-10-23: "Secret Shop for example is just more than text. This should be reflected
        # when editing that text file"; "If Caption and Rows aren't needed on the right, remove them")
        from koctool.qt.pages.text_fields import FieldsFrame
        self.fields_frame = FieldsFrame(self)
        column.addWidget(self.fields_frame, 1)
        # (the room under the Row frame while there is no player: the player takes it when there is one, so the Row
        # frame then ends in line with the list's table; 2026-10-21, "Move preview frame to be larger so the bottom
        # frame is inline with the middle frame")
        self.side_filler = QWidget()
        self.side_filler.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        column.addWidget(self.side_filler, 1)
        return side

    def _add_section(self, key, panel):
        self.sections[key] = panel
        self.section_stack.addWidget(panel)

    def adopt_view(self, view):
        """A section's table as every Game Text table is: no heading or count line over its search (the count on the
        search's hover, a list's note on its Row frame's text box's hover: the user, 2026-10-21, "I don't need this
        label here"), the third column kept on every list (one width everywhere: "All these columns need to be the
        same size in every page"), its Row frame in the side panel."""
        view.heading.hide()
        view.count.hide()
        view.notes = False
        view.keep_context = True
        view.row_selected.connect(lambda group, row, v=view: self._row_selected(v, group, row))
        if view.editor is not None:
            view.layout().removeWidget(view.editor)
            self.text_slot.addWidget(view.editor)
            view.editor.hide()
            self._text_editors.append(view.editor)
            self.text_slot.removeWidget(self.row_caption)       # (a row's picture under its Row frame)
            self.text_slot.addWidget(self.row_caption)

    def _all_views(self):
        return [view for widget in self.sections.values() for view in widget.views()]

    def header_subtitle(self):
        return self.subtitle

    def set_header(self, title, subtitle=''):
        """The bar's name and what it is (the list, voice or move shown)."""
        self.name_label.setText(title)
        self.name_label.setToolTip(title)
        self.subtitle_label.setText(subtitle)

    def section_title(self):
        return getattr(self, '_nav_info', {}).get(self.section, ('',))[0]

    def list_header(self, group):
        """The bar for a list: its name and its section (a text file: its name and contents)."""
        if self.section == 'files' and self.catalogue is not None and str(group.key).startswith('file.'):
            item = getattr(self.catalogue, 'by_file', {}).get(int(str(group.key)[5:]))
            if item is not None:
                return item.name, f'{self.section_title()}  ·  {item.description}'
        return self.group_title(group), self.section_title()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._size_split)

    def _size_split(self):
        total = self.split.width()
        if self._sized or total < 700 or self.model is None:      # (the section list sized first: _build_nav)
            return
        self._sized = True
        # The side panel as wide as Edit Mode's (the Wrestlers page's preview frame at this width), so the resize bar
        # stands where theirs does.
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP
        nav = self.nav.minimumWidth()
        detail = total - nav - FRAME_GAP
        right = max(320, round((total - 340 - 2 * FRAME_GAP) * 380 / (700 + 380)))
        self.split.setSizes([nav, detail])
        self.inner.setSizes([max(380, detail - right - FRAME_GAP), right])

    def rail_moved(self, width):
        """A section's divider dragged: every section's rail that width (one layout on every section)."""
        self.rail_width = width
        for panel in self.sections.values():
            panel.set_rail_width(width)

    # ----------------------------------------------------------- sections
    def _build_nav(self, model):
        """The section list: TEXT, then OPTION TEXT in the game's order (Red / Green's first page is Name entry)."""
        modern = model.catalogue.modern if model is not None else True
        profile = model.assets.profile if model is not None else None
        wanted = [('TEXT', None, None), *self.SECTIONS, ('OPTION TEXT', None, None),
                  *((key, title, 'type') for key, title in option_sections(modern))]
        # (every text the game draws from textures, by mode: screen_text — the screens as the game draws them)
        modes = self.screen_modes() if model is not None else ()
        if modes:
            wanted += [('SCREENS', None, None), *((SCREEN_SECTION + mode, mode, 'image') for mode in modes)]
        self._nav_info = {key: (title, icon) for key, title, icon in wanted if title}
        if getattr(self, '_nav_profile', False) == profile:
            return
        self._nav_profile = profile
        for key in [k for k in self.sections if k.startswith(SCREEN_SECTION)]:
            panel = self.sections.pop(key)          # (another game: its screens again)
            self.section_stack.removeWidget(panel)
            panel.deleteLater()
        # (another game: its option pages made again when shown)
        for key in [k for k in self.sections if k.startswith('text:')]:
            panel = self.sections.pop(key)
            for view in panel.views():
                if view.editor in self._text_editors:
                    self._text_editors.remove(view.editor)
                    self.text_slot.removeWidget(view.editor)
                    view.editor.deleteLater()
            self.section_stack.removeWidget(panel)
            panel.deleteLater()
        from PyQt6.QtGui import QFont
        from koctool.qt import icons
        t = theme.tokens()
        self.nav.blockSignals(True)
        self.nav.clear()
        for key, title, icon in wanted:
            if title is None:
                item = QListWidgetItem(key)
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                font = QFont(theme.UI_FONT)
                font.setPointSizeF(7.5)
                font.setBold(True)
                item.setFont(font)
                item.setForeground(t.color('text_faint'))
            else:
                item = QListWidgetItem(icons.icon(icon, t.text_muted), title)
                item.setData(Qt.ItemDataRole.UserRole, key)
            self.nav.addItem(item)
            if key == self.section:
                self.nav.setCurrentItem(item)
        self.nav.blockSignals(False)
        # As wide as its widest name (with its scroll bar), so no sideways scroll bar appears; Edit Mode's width.
        widest = max((self.nav.sizeHintForIndex(self.nav.model().index(r, 0)).width() for r in range(self.nav.count())),
                     default=0)
        width = widest + self.nav.verticalScrollBar().sizeHint().width() + 2 * self.nav.frameWidth() + 6
        if self.nav.minimumWidth() != max(205, min(340, width)):
            self._sized = False
        self.nav.setMinimumWidth(max(205, min(340, width)))
        self.nav.setMaximumWidth(max(260, self.nav.minimumWidth()))

    def _style_nav(self):
        t = theme.tokens()
        from koctool.qt import icons
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            key = item.data(Qt.ItemDataRole.UserRole)
            if key is None:
                item.setForeground(t.color('text_faint'))
            else:
                item.setIcon(icons.icon(self._nav_info.get(key, ('', 'type'))[1], t.text_muted))
        self.nav.setStyleSheet(
            f'#SectionNav {{ background: transparent; border: none; }}'
            f'#SectionNav::item {{ padding: 5px 10px; border-radius: 6px; margin: 1px 4px; color: {t.text_muted}; }}'
            f'#SectionNav::item:selected {{ background: {t.accent_soft}; color: {t.text}; font-weight: 600; }}'
            f'#SectionNav::item:hover {{ background: {t.hover}; color: {t.text}; }}')

    def _nav_changed(self, current, previous):
        key = current.data(Qt.ItemDataRole.UserRole) if current else None
        if key:
            self.show_section(key)

    def show_section(self, key):
        if key not in self._nav_info:
            return
        commit_views(self, self._all_views())
        self.stop_audio()
        widget = self.sections.get(key)
        if widget is None:
            if self.catalogue is None:
                return                          # (an option page is made from the catalogue: once it is read)
            if key.startswith(SCREEN_SECTION):
                widget = ScreensPanel(self, key[len(SCREEN_SECTION):])
                self._add_section(key, widget)
            else:
                widget = OptionTextPanel(self, key[5:])
                self._add_section(key, widget)
                if widget.names is not None:
                    widget.tabs.currentChanged.connect(lambda *_: self._view_shown())
        self.part_frame.setVisible(isinstance(widget, ScreensPanel))
        self.section = key
        self.section_stack.setCurrentWidget(widget)
        widget.set_rail_width(self.rail_width)
        title, icon = self._nav_info[key]
        self.badge.set_icon(icon)
        self.set_header(title)
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == key and self.nav.currentRow() != row:
                self.nav.blockSignals(True)
                self.nav.setCurrentRow(row)
                self.nav.blockSignals(False)
        if isinstance(widget, OptionTextPanel):
            widget.activate()                   # (its lists read from the catalogue as it is: the first one chosen)
        elif isinstance(widget, ScreensPanel):
            widget.activate()                   # (its screens: the first one drawn)
            self.screen_chosen(widget, widget.current_screen())
        else:
            self._view_shown()

    def _view_shown(self):
        """The table shown changed (a section, a Moves tab): the bar and the side panel for its row."""
        view = self._text_view()
        self.text_row_selected(view.group if view is not None else None,
                               view.current_row() if view is not None else None)

    def _row_selected(self, view, group, row):
        if view is self._text_view():           # (a table filled while another section is shown waits its turn)
            self.text_row_selected(group, row)

    def _drafts_changed(self):
        for widget in self.sections.values():
            widget.refresh_titles()             # (a move category's name is its text)
        self.fields_frame.refresh()             # (a field's value and state: the row's text drafted)
        if self.model is not None and self._screen_panel() is not None:  # (a run-time line's row drafted: its
            self.screen_side()                  # frame — the words, their rule; not while the project is closing)
        self.changed()

    def text_row_selected(self, group, row):
        """A row of several values: its Fields frame in its Row frame's place (2026-10-23, "If Caption and Rows
        aren't needed on the right, remove them, because Field will have the information")."""
        self.fields_frame.show_row(self._text_view(), row)
        super().text_row_selected(group, row)
        if self.fields_frame.isVisible():
            self.side_filler.hide()

    TEXT_SECTIONS = ('menu', 'mode', 'files')

    def refresh_caption(self):
        """No Caption frame on the TEXT sections: none of their lists has a caption picture (2026-10-23); a screen's
        side panel is its part's (screen_text)."""
        if self._screen_panel() is not None:
            self.screen_side()
            return
        super().refresh_caption()
        if self.section in self.TEXT_SECTIONS:
            self.caption_card.hide()

    def _captions_changed(self):
        super()._captions_changed()
        for widget in self.sections.values():
            if isinstance(widget, ScreensPanel):
                widget.refresh_titles()         # (a caption written, applied or read: the screens drawn with it)

    def _row_caption_slot(self):
        """A screen's lettering part chosen: its caption (Change caption… writes it)."""
        if self._screen_panel() is not None:
            return self.screen_caption_slot()
        return super()._row_caption_slot()

    def _show_text_editor(self):
        super()._show_text_editor()
        if self.fields_frame.isVisible():           # (the Fields frame shows the row: no Row frame)
            for editor in self._text_editors:
                editor.hide()

    def _width_note(self):
        if self.widths.ascii_installed:
            self.width_note.setText('F8 switches Full ／ Half width')
        else:
            self.width_note.setText('F8 switches Full ／ Half width · Half needs ASCII font support')

    def on_show(self, section=None, group=None, **kwargs):
        """``section`` (and ``group``, a list's key in it): shown once the page has them (another page's link, as
        Unlockables' Dojo dialogue…)."""
        super().on_show(**kwargs)
        if section is not None:
            self._show_after = (section, group)
            self._show_wanted()

    def _show_wanted(self):
        wanted = self._show_after
        if wanted is None or self.model is None:
            return
        section, key = wanted
        if section in ('mode', 'files') and not self.model.indexed:
            return                              # (once the text files are identified)
        self._show_after = None
        self.show_section(section)
        panel = self.sections.get(section)
        if key is not None and isinstance(panel, GroupPanel):
            row = next((n for n, g in enumerate(panel.rail.groups) if g.key == key), None)
            if row is not None:
                panel.rail.setCurrentRow(row)

    # ------------------------------------------------------------ loading
    def load(self, context):
        assets = _open_assets(context)
        key = (assets.profile, assets.text.archive)
        with _INDEX_LOCK:
            cached = _INDEXES.get(key)
        if cached is not None:
            assets.text_files = cached
        from koctool.model.game_text_catalogue import GameTextCatalogue
        context.progress('Preparing text catalogue…', 80)
        return TextModel(assets, GameTextCatalogue(assets), cached is not None, context.iso)

    def populate(self, model):
        from koctool.model import ascii_font
        self.book.attach(model.catalogue)
        # (each Row frame read again from this catalogue: a text the project held before never drafted back)
        for view in self._all_views():
            if view.editor is not None:
                try:
                    view.editor.load(view.current_row())
                except Exception:
                    view.editor.load(None)
        self.load_captions()
        try:
            installed = ascii_font.installed(model.assets.executable, model.assets.profile)
        except Exception:
            installed = False
        self.widths.ascii_installed = installed
        if not hasattr(self, '_width_initialised') or self._width_initialised != self.session.current_iso_path:
            self._width_initialised = self.session.current_iso_path
            self.widths.width = 'half' if installed and self.session.text_width == 'half' else 'full'
        elif self.widths.width == 'half' and not installed:
            self.widths.width = 'full'
        self.widths.changed.emit(self.widths.width)
        self._build_nav(model)
        self._fill_menu(model)
        if model.indexed:
            self._fill_indexed(model)
        else:
            self.mode_holder.setCurrentIndex(1)
            self.files_holder.setCurrentIndex(1)
            self._start_index(model)
        self.show_section(self.section or 'menu')
        self._show_wanted()
        QTimer.singleShot(0, self._size_split)

    def _fill_menu(self, model):
        c = model.catalogue
        groups = [CatalogueGroup('menu', 'Shared Menu Text', tuple(CatalogueRow(r) for r in c.menu_text),
                                 note=f'{c.source.archive} · file{c.pool_file}. Names and menu strings shared by '
                                      'every mode.')]
        if c.modern:
            for number, title in ((1444, 'Action and Control Help'), (1446, 'Game Menus and Modes')):
                groups.append(CatalogueGroup(f'pool.{number}', title,
                                             lambda n=number: tuple(CatalogueRow(r) for r in self.catalogue.file_refs(n)),
                                             note=f'{c.source.archive} · file{number}.'))
            groups.append(CatalogueGroup('labels', 'Menu Labels', tuple(CatalogueRow(r) for r in c.menu_labels),
                                         note=f'{c.source.archive} · file1449. Edit-menu headings; 27 bytes each.'))
        self.rails['menu'].set_groups(groups)

    def _fill_indexed(self, model):
        from koctool.model.game_text_catalogue import SUPERSEDED
        from koctool.model import text_file_uses
        c = model.catalogue
        dialogue = c.dialogue_groups()
        # (not the files another page edits or reads — the Secret Shop's, Match Maker's shows —: theirs; Text files
        # still lists every file)
        groups = [CatalogueGroup(f'file.{n}', title,
                                 lambda n=n: tuple(CatalogueRow(r) for r in self.catalogue.file_refs(n)),
                                 note=f'{c.source.archive} · file{n}. Keep script punctuation and numeric fields '
                                      'unchanged.')
                  for n, title in c.mode_sources() if not (dialogue and n in SUPERSEDED)
                  and not text_file_uses.elsewhere(model.assets.profile, n)]
        # KOC II's Match Maker and Dojo dialogue, page by page and line by line (the user, 2026-10-22: "Dialogue,
        # maybe include in the text page"): in place of the advice / tips files' and the Dojo's inferred fields
        groups += [CatalogueGroup(key, title, lambda refs=refs: tuple(CatalogueRow(r) for r in refs()), note=note)
                   for key, title, refs, note in dialogue]
        self.rails['mode'].set_groups(groups)
        self.mode_holder.setCurrentIndex(0)
        current = self.file_table.currentIndex()
        number = current.data(Qt.ItemDataRole.UserRole) if current.isValid() else None
        self.file_model.set_files(c.files)
        self._file_count()
        self.files_holder.setCurrentIndex(0)
        target = 0
        if number is not None:
            target = next((i for i, f in enumerate(c.files) if f.number == number), 0)
        if c.files:
            source = self.file_proxy.mapFromSource(self.file_model.index(target, 0))
            self.file_table.setCurrentIndex(source)
            self._file_chosen(source, QModelIndex())
        self._show_wanted()

    def _start_index(self, model):
        if self._index_task is not None and not self._index_task.finished:
            return
        assets = model.assets

        def work(context):
            files = text_index(assets, progress=context.progress)
            from koctool.model.game_text_catalogue import GameTextCatalogue
            assets.text_files = files
            return GameTextCatalogue(assets)

        def progress(message, percent):
            text = f'{message}' + (f' ({percent:.0f}%)' if percent is not None and percent >= 0 else '')
            self.files_waiting.set_text('Identifying Text Files…', text)
            self.mode_waiting.set_text('Identifying Text Files…', text)
            self.window.show_task('Identifying text files…', percent if percent and percent >= 0 else None)

        def done(catalogue):
            if self.model is not model:
                return
            model.catalogue, model.indexed = catalogue, True
            self.book.catalogue = catalogue
            self._fill_indexed(model)

        def failed(exc):
            from concurrent.futures import CancelledError
            if not isinstance(exc, CancelledError):
                self.files_waiting.set_text('Text Files Unavailable', str(exc))

        self._index_task = run_task(work, done=done, failed=failed, progress=progress,
                                    finished=lambda: self.window.show_task(None))

    def shutdown(self):
        if self._index_task is not None:
            self._index_task.cancel()
        self.stop_audio()
        super().shutdown()

    # -------------------------------------------------------------- files
    def _file_count(self):
        # (on the search's hover, as every table's count: no line of its own under the list)
        self.file_search.setToolTip(f'{self.file_proxy.rowCount():,} of {self.file_model.rowCount():,} text files')

    def _file_chosen(self, current, previous):
        if not current.isValid():
            return
        number = current.data(Qt.ItemDataRole.UserRole)
        c = self.catalogue
        item = c.by_file.get(number)
        if item is None:
            return
        structure = item.info.get('structure')
        note = f'{c.source.archive} · {item.name} · {item.description}.'
        pools = (1442, 1444, 1446) if c.modern else (c.pool_file,)
        if number in pools:
            note += ' Indexed string pool: edits are stored in the selected width; other files keep their offsets.'
        elif structure in text_width.SCRIPT_STRUCTURES:
            note += ' Script punctuation, separators and numeric fields are preserved; text is stored as typed.'
        elif structure == 'embedded' and not self._embedded_editable(number):
            note += (' Text detected inside a binary file. It is read-only here because its layout is not verified; '
                     'use View Hex to inspect or patch it.')
        else:
            note += ' Edits are stored in the selected width within the field’s byte limit.'
        group = CatalogueGroup(f'file.{number}', item.name,
                               lambda n=number: tuple(CatalogueRow(r) for r in self.catalogue.file_refs(n)), note=note)
        self.file_view.set_group(group)

    def _file_menu(self, point):
        index = self.file_table.indexAt(point)
        if not index.isValid():
            return
        number = index.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction('View hex', lambda: self.view_hex(number=number))
        menu.exec(self.file_table.viewport().mapToGlobal(point))

    # ------------------------------------------------------- host protocol
    def known_files(self):
        c = self.catalogue
        from koctool.model.game_text_catalogue import II_DESCRIPTIONS
        known = {n for n, _ in c.mode_sources()} if getattr(c, 'by_file', None) else set()
        if c.modern:
            known |= set(II_DESCRIPTIONS)
        return known | set(getattr(c, 'promotion_files', ()))     # (Red / Green's promotion tables: name records)

    def _embedded_editable(self, number):
        item = self.catalogue.by_file.get(number)
        if item is None or item.info.get('structure') != 'embedded':
            return True
        return bool(item.info.get('record_size')) or number in self.known_files()

    def editable(self, ref):
        if not super().editable(ref):
            return False
        if ref.kind == 'archive_text':
            # (and not a row its file's format keeps as it is: a name the code compares, a slot's placeholder …)
            return self._embedded_editable(ref.file) and not self._fixed_reason(ref)
        return True

    def _fixed_reason(self, ref):
        c = self.catalogue
        return c.fixed_reason(ref) if c is not None and hasattr(c, 'fixed_reason') else ''

    def readonly_reason(self, ref):
        if ref is not None and ref.kind == 'archive_text' and not self._embedded_editable(ref.file):
            return ('Read-only: text found inside a binary file whose layout has not been verified. '
                    'Use View Hex to inspect or patch it.')
        reason = self._fixed_reason(ref) if ref is not None else ''
        if reason:
            return f'Read-only: {reason[0].lower()}{reason[1:]}' if reason[:1].isupper() else f'Read-only: {reason}'
        return super().readonly_reason(ref)

    def row_title(self, row, number, group=None):
        """A dialogue row's Row frame title: where it is (speech and page, the Dojo's section / page / line) and its
        tags or speaker as the game has them."""
        ref = row.ref if row is not None else None
        if ref is not None and ref.kind in DIALOGUE_KINDS and self.catalogue is not None:
            try:
                return self.catalogue.dialogue_title(ref)[0]
            except (ValueError, IndexError, KeyError):
                pass
        title = super().row_title(row, number, group)
        what = self._row_kind(ref)
        return f'{title} · {what}' if what else title

    def _row_kind(self, ref):
        """What a text file's row is, as its format says ("Item 60 · 藤波 辰爾", "Venue"), else ''."""
        c = self.catalogue
        if ref is None or ref.kind != 'archive_text' or c is None or not hasattr(c, 'text_format'):
            return ''
        try:
            fmt = c.text_format(ref.file)
            if fmt is None:
                return ''
            rows = c.row_texts(ref.file)
            rows[ref.index] = self.book.value(ref)
            return fmt.describe(rows, ref.index) if fmt.handles(rows, ref.index) else ''
        except (ValueError, IndexError, KeyError):
            return ''

    def row_tip(self, row):
        """What a text file's row is and its rule, as its format says (a show's Venue: its 31 bytes …), else ''."""
        ref = row.ref if row is not None else None
        c = self.catalogue
        if ref is None or ref.kind != 'archive_text' or c is None or not hasattr(c, 'text_format'):
            return ''
        try:
            fmt = c.text_format(ref.file)
            if fmt is None or not hasattr(fmt, 'tip'):
                return ''
            rows = c.row_texts(ref.file)
            rows[ref.index] = self.book.value(ref)
            return fmt.tip(rows, ref.index) if fmt.handles(rows, ref.index) else ''
        except (ValueError, IndexError, KeyError):
            return ''

    def file_summary(self, number):
        """A text file's breakdown (its format's), for its hover in the file list."""
        c = self.catalogue
        try:
            fmt = c.text_format(number) if c is not None and hasattr(c, 'text_format') else None
            return fmt.summary(c.row_texts(number)) if fmt is not None else ''
        except (ValueError, IndexError, KeyError):
            return ''

    def english(self, group, row, text, original):
        """A dialogue row's hover: its words' English (model.dialogue_english: Match Maker pages, Dojo lines), and its
        page's expression / speaker (its tags' English)."""
        english = super().english(group, row, text, original)
        ref = row.ref if row is not None else None
        if ref is not None and ref.kind in ('mm_page', 'dojo_line'):
            from koctool.model.dialogue_english import english as dialogue
            english = dialogue(text) or english
        if ref is not None and ref.kind == 'mm_page' and self.catalogue is not None:
            try:
                note = self.catalogue.dialogue_title(ref)[1]
            except (ValueError, IndexError, KeyError):
                note = ''
            return '\n'.join(bit for bit in (english, note) if bit) or None
        return english

    def row_actions(self, group, row):
        if group is not None and group.section:     # (an option: a voice's Import… / Add voice…)
            return super().row_actions(group, row)
        if row is None or row.ref is None:
            return ()
        return (('View hex', 'binary', lambda: self.view_hex(ref=row.ref), True,
                 'Open the file at this entry in the Hex Editor (includes your unapplied edits)'),)

    def context_actions(self, group, row):
        if row is None or row.ref is None or (group is not None and group.section):
            return ()
        return (('View hex', lambda: self.view_hex(ref=row.ref), True),)

    def ascii_installed_changed(self, installed):
        self.widths.set_installed(installed)
        if not self.has_pending():
            self.reload(force=True)

    # ------------------------------------------------------------- drafts
    def pending(self):
        if self.book.catalogue is None:
            return {}
        return self.screen_pending(self.caption_pending(self.book.pending()))

    def has_pending(self):
        return super().has_pending() or (self.model is not None and views_uncommitted(self._all_views()))

    def commit_editors(self):
        return commit_views(self, self._all_views())

    def discard(self):
        if hasattr(self, 'book'):
            self.book.clear()
        if hasattr(self, 'caption_drafts'):
            self.discard_captions()

    def stage(self, model, drafts):
        """Every list's drafts in one transaction (menus, modes, files and the option text share the catalogue, so
        edits to one archive file or the executable combine), then the captions written into their textures and the
        game's mapping of them into the executable."""
        c = model.catalogue
        pictures = {(key.entry, key.box): value for key, value in drafts.items() if isinstance(key, CaptionKey)}
        mappings = {(key.screen, key.unit): value for key, value in drafts.items() if isinstance(key, MappingKey)}
        screen_pictures = {(key.entry, key.box): value for key, value in drafts.items() if isinstance(key, PictureKey)}
        sprites = {value[0]: (value[1], value[2]) for key, value in drafts.items() if isinstance(key, SpriteKey)}
        values = {ref: value for ref, value in drafts.items()
                  if not isinstance(ref, (CaptionKey, MappingKey, PictureKey, SpriteKey))}
        if any(ref.kind == 'archive_text' for ref in values) and not model.indexed:
            from koctool.model.game_text_catalogue import GameTextCatalogue
            model.assets.text_files = text_index(model.assets)
            c = GameTextCatalogue(model.assets)
        for ref, value in values.items():
            if is_text(ref):
                message = text_width.validate(c, ref, value)
                if message:
                    raise ValueError(f'{_describe(c, ref)}: {message}')
        if values:
            changes, plan, executable = c.stage_many(values, restore=set(drafts.restore) & set(values))
            edits, files = _staged(model.assets, changes, plan, executable)
        else:
            edits, files = {}, {}
        edits, files = self.stage_captions(model, pictures, edits, files, mappings)
        return self.stage_screens(model, screen_pictures, sprites, edits, files)

    # ---------------------------------------------------------------- hex
    def view_hex(self, number=None, *, ref=None):
        c = self.catalogue
        if c is None:
            return
        for view in self._all_views():
            if view.editor:
                view.editor.commit()
        offset = 0
        files, executable = {}, None
        if ref is not None:
            number = ref.file
        drafts = self.book.drafts
        values = {r: v for r, v in drafts.items()
                  if (r.kind == 'exe' if ref is not None and ref.kind == 'exe' else r.kind != 'exe' and r.file == number)}
        if values:
            try:
                files, executable = c.edited_many(values, restore=set(values))
            except (ValueError, UnicodeError) as exc:
                self.window.toast(f'Hex shows the current file; pending text could not be encoded: {exc}', 'warning')
        try:
            if ref is not None and ref.kind == 'exe':
                data = executable if executable is not None else c.assets.executable
                name = c.assets.executable_key.rsplit('/', 1)[-1]
                offset = ref.index
            else:
                data = files.get(number)
                if data is None:
                    data = c.source.read(number)
                item = getattr(c, 'by_file', {}).get(number)
                name = f'{c.source.archive} / ' + (item.name if item else f'file{number}')
                if ref is not None:
                    if ref.kind == 'indexed':
                        table = files.get(number + 1)
                        if table is None:
                            table = c.source.read(number + 1)
                        offset = ref.size + struct.unpack_from('<I', table, ref.size + ref.index * 4)[0]
                    elif ref.kind == 'archive_text':
                        offset = c.offset_in(ref, data)     # (as the table lists them: a quoted record is one row)
                    elif ref.kind in ('fixed',):
                        offset = ref.index
        except Exception as exc:
            self.window.error('View Hex', str(exc))
            return
        self.window.show_page('hex', data=bytes(data), name=name, readonly=True, offset=offset)


def _describe(catalogue, ref):
    try:
        text = display(catalogue.default(ref))[:30]
    except Exception:
        text = ''
    where = {'indexed': f'file{ref.file} string {ref.index + 1}', 'archive_text': f'file{ref.file} entry {ref.index + 1}',
             'fixed': f'file{ref.file} at 0x{ref.index:X}', 'part': f'part {ref.index:04X}',
             'move': f'move name {ref.index + 1}', 'exe': f'executable label 0x{ref.index:X}',
             'mm_page': f'file{ref.file} page {ref.index + 1}', 'dojo_line': f'file{ref.file} record {ref.index + 1}',
             }.get(ref.kind, ref.kind)
    return f'{where} “{text}”' if text else where


def _staged(assets, changes, plan, executable):
    from koctool.projects.file_replacement import FileReplacement
    from koctool.projects.project_replacements import ArchiveEdit
    edits, files = {}, {}
    text = assets.text
    if plan is not None:
        edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
        files[text.iso_key] = plan
    if executable is not None and executable != assets.executable:
        files[assets.executable_key] = FileReplacement(executable)
    return edits, files
