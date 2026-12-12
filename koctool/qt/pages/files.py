"""Files: the disc tree, archive entries, previews, replacement, extraction and hex patching."""
from collections import OrderedDict
from dataclasses import dataclass, field, replace as dc_replace
import os
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                             QHeaderView, QLineEdit, QMenu, QSplitter, QStackedWidget, QTableView, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.archive.archive_injection import (ArchiveError, ArchivePlan, GAME_IDS, build_archive, creation_replacement, parse_archive, prepare_replacement)
from koctool.archive.file_ids import format_file_id
from koctool.codecs.LZSS import inspect_comp, lzss_decompress
from koctool.projects import app_settings
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.project_replacements import ArchiveEdit
from koctool.qt import icons, theme
from koctool.qt.pages import Page
from koctool.qt.preview import PreviewPanel
from koctool.qt.tasks import run_task
from koctool.qt.widgets import (Card, EmptyState, IconBadge, SearchField, Segmented, button, enable_row_hover,
                                fit_columns, hbox, human_size, label, refit_columns)

ARCHIVE_EXTENSIONS = ('.000', '.001', '.afs', '.mvs', '.bin', '.img')
# The type filter: one choice per kind of entry the catalogue finds (its families, and the game-data formats), each
# listed only when the open archive holds some (the user, 2026-10-20: "Review and update the file type filter
# options"; there were Archives, which no entry is, and Textures & images together).
TYPE_FILTERS = (
    ('All types', None),
    ('Textures', lambda t: t is not None and t.family == 'texture'),
    ('Images', lambda t: t is not None and t.family == 'image'),
    ('Models', lambda t: t is not None and t.family == 'model'),
    ('Animations', lambda t: t is not None and t.family == 'animation'),
    ('Audio', lambda t: t is not None and t.family == 'audio'),
    ('Sound banks', lambda t: t is not None and t.family == 'soundbank'),
    ('Video', lambda t: t is not None and t.family == 'video'),
    ('Text', lambda t: t is not None and t.family == 'text'),
    ('Part maps', lambda t: t is not None and t.family == 'binary' and t.format == 'part-map'),
    ('Game data', lambda t: t is not None and t.family in ('binary', 'executable') and bool(t.format)
     and t.format != 'part-map'),
    ('Unknown data', lambda t: t is None or t.family in ('binary', 'executable', 'archive') and not t.format),
)
TYPE_TEST = dict(TYPE_FILTERS)
CHANGES = (('All entries', None), ('Modified', True), ('Unmodified', False))   # (the Changes filter)
COLUMNS = ('ID', 'Name', 'Type', 'Address', 'Size', 'Stored', 'LZSS', 'Group', 'Comment')
COL = {name: number for number, name in enumerate(COLUMNS)}
COMMENT = COL['Comment']
GROUP = COL['Group']                                # shows the group number or the raw flag (toggle)
NUMERIC = (COL['ID'], COL['Address'], COL['Size'], COL['Stored'], GROUP)
SIZE_COLUMNS = (COL['Size'], COL['Stored'])         # decimal or hexadecimal (toggle)
GROUP_TIP = ('KOC archives store entries in sector-aligned groups that are read together (for example a model and '
             'its textures).\nFlag: the first entry of a group holds the number of entries in the group; the others '
             'hold 1.\nGroup: the groups numbered in order, worked out from the flags.')
FAMILY_ICONS = {'texture': 'image', 'image': 'image', 'model': 'cube', 'animation': 'activity', 'audio': 'music',
                'soundbank': 'music', 'video': 'film', 'text': 'file-text', 'archive': 'archive'}


def comment_key(name):
    return ''.join(c for c in os.path.basename(name) if c.isalnum()).upper() or 'ARCHIVE'


@dataclass
class Entry:
    """Archive entry in the shape the shared preview/texture helpers expect."""
    index: int                 # 1-based ID, like the legacy ArchiveFile
    offset: int
    block_size: int
    uncomp_size: int
    comp_flag: int
    ext: str
    data: object
    flag1: int = 1
    filename: str | None = None
    asset_type: object = None
    group: int = 0
    classification_error: str = ''
    modified: bool = False
    original_ext: str = ''

    @property
    def name(self):
        return self.filename or f'file{format_file_id(self.index)}{self.ext}'


@dataclass
class ArchiveState:
    key: str
    name: str
    document: object
    game: str | None
    replacements: dict
    plan: object
    items: list
    baseline: object = None
    texture_index: object = None
    token: tuple = ()
    comments: dict = field(default_factory=dict)


def _token(session, key):
    return id(session.archive_edits.get(key)), id(session.replaced_files.get(key))


def _payload_bytes(item):
    raw = bytes(item.data[:item.block_size])
    if item.comp_flag:
        size, _ = inspect_comp(raw)
        if size > item.uncomp_size:
            raise ArchiveError(f'Entry {format_file_id(item.index)} decodes beyond its allocation.')
        return lzss_decompress(raw)
    return raw[:item.uncomp_size]


def load_archive(context, key, game):
    """Worker: the archive as the project currently sees it (edits applied)."""
    from koctool.archive.catalog import classify
    from koctool.archive.catalog_cache import index_cached
    from koctool.archive.file_types import detect_asset
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.source_associations import associate_sources
    from koctool.model.texture_catalog import TextureSourceIndex
    name = os.path.basename(key)
    edit = context.edits.get(key)
    baseline = None
    if edit is not None:
        document, replacements, game = edit.base, dict(edit.replacements), edit.game
        plan = build_archive(document, replacements, game)
        baseline = edit.baseline_replacement
    else:
        value = context.files.get(key)
        context.progress(f'Reading {name}…', 1)
        if isinstance(value, ArchivePlan):
            data = value.to_bytes()
        elif isinstance(value, FileReplacement):
            data = value.data
        elif isinstance(value, str) and value:
            data = Path(value).read_bytes()
            baseline = value
        else:
            with IsoImage(context.iso) as iso:
                entry = next(e for e in iso.entries if e.path.strip('/').casefold() == key.strip('/').casefold())
                data = bytes(iso.read_entry(entry))
        document = parse_archive(data, game if not data[:4] == b'AFS\0' else None)
        replacements, plan = {}, None
    context.check()
    rows = index_cached(document, archive_name=name, progress=context.progress)
    view = memoryview(document.data)
    alignment = 64 if game == 'koc1' else 128
    items = []
    entries = plan.entries if plan is not None else document.entries
    for i, record in enumerate(entries):
        row = rows[i] if i < len(rows) else None
        info = row.info if row else detect_asset(b'')
        changed = i in replacements
        if plan is not None and (changed or i >= len(document.entries) or record.block_size != document.entries[i].block_size):
            payload = bytes(plan.payloads[i])
            data = payload + bytes(max(0, record.block_size - len(payload)))
            if changed or i >= len(document.entries):
                decoded = lzss_decompress(payload) if record.comp_flag else payload[:record.uncomp_size]
                try:
                    info = classify(decoded, name=replacements[i].filename if changed else '', alignment=alignment)
                except (ValueError, EOFError):
                    info = detect_asset(payload, compressed=bool(record.comp_flag), allocated_size=record.uncomp_size)
        else:
            source = document.entries[i]
            data = view[source.offset:source.offset + source.block_size]
        if info.family in ('texture', 'image'):
            data = bytes(data)  # the texture index decodes these from worker threads
        default_ext = os.path.splitext(record.filename or '')[1].lower() or '.bin'
        ext = info.extension if info.format or info.family != 'binary' else default_ext
        items.append(Entry(i + 1, record.offset, record.block_size, record.uncomp_size, record.comp_flag, ext, data,
                           record.flag1, record.filename, info, row.group if row else 0, row.error if row else '',
                           changed, ext))
    associate_sources(items)
    textures = [item for item in items if item.asset_type.family in ('texture', 'image')]
    return ArchiveState(key, name, document, game or document.game_format, replacements, plan, items, baseline,
                        TextureSourceIndex(textures))


def size_text(value, hexadecimal):
    return f'0x{value:08X}' if hexadecimal else f'{value:,}'


class EntryModel(QAbstractTableModel):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.items = []
        self.comments = {}
        self.hex = False
        self.group_mode = 'group'    # or 'flag'
        self._mono = theme.mono_font()

    def reset(self, items, comments):
        self.beginResetModel()
        self.items, self.comments = items, comments
        self.endResetModel()

    def set_hex(self, on):
        self.hex = bool(on)
        if self.items:
            for column in SIZE_COLUMNS:
                self.dataChanged.emit(self.index(0, column), self.index(len(self.items) - 1, column))

    def set_group_mode(self, mode):
        self.group_mode = mode
        self.headerDataChanged.emit(Qt.Orientation.Horizontal, GROUP, GROUP)
        if self.items:
            self.dataChanged.emit(self.index(0, GROUP), self.index(len(self.items) - 1, GROUP))

    def hex_column(self, column):
        return column == COL['Address'] or (column in SIZE_COLUMNS and self.hex) or (
            column == GROUP and self.group_mode == 'flag')

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return 'Flag' if section == GROUP and self.group_mode == 'flag' else COLUMNS[section]
        if role == Qt.ItemDataRole.ToolTipRole:
            return {COL['Address']: 'Offset of the entry inside the archive file',
                    COL['Size']: 'Decoded size in bytes', COL['Stored']: 'Bytes allocated in the archive',
                    COL['LZSS']: 'Stored with Spike LZSS compression', GROUP: GROUP_TIP}.get(section)
        return None

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        return base | Qt.ItemFlag.ItemIsEditable if index.column() == COMMENT else base

    def comment(self, item):
        return self.comments.get(item.index, {}).get('comment', '')

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        item = self.items[index.row()]
        column = index.column()
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            info = item.asset_type
            group = f'0x{item.flag1:04X}' if self.group_mode == 'flag' else str(item.group)
            return (format_file_id(item.index), item.name, (info.description or info.extension) if info else '',
                    f'0x{item.offset:08X}', size_text(item.uncomp_size, self.hex), size_text(item.block_size, self.hex),
                    '✓' if item.comp_flag else '', group, self.comment(item))[column]
        if role == Qt.ItemDataRole.UserRole:
            return (item.index, item.name.lower(), (item.asset_type.description or '').lower(), item.offset,
                    item.uncomp_size, item.block_size, item.comp_flag,
                    item.flag1 if self.group_mode == 'flag' else item.group, self.comment(item).lower())[column]
        if role == Qt.ItemDataRole.FontRole and self.hex_column(column):
            return self._mono
        if role == Qt.ItemDataRole.BackgroundRole and item.modified:
            return QColor(theme.tokens().applied)
        if role == Qt.ItemDataRole.ForegroundRole:
            if item.classification_error:
                return QColor(theme.tokens().danger)
            if column in NUMERIC:
                return QColor(theme.tokens().text_muted)
        if role == Qt.ItemDataRole.TextAlignmentRole:
            if column in NUMERIC[1:]:
                return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            if column == COL['LZSS']:
                return int(Qt.AlignmentFlag.AlignCenter)
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = f'{item.name}\nAddress 0x{item.offset:08X} · {item.uncomp_size:,} bytes'
            if item.modified:
                tip += '\nReplaced in this project'
            if item.classification_error:
                tip += f'\n{item.classification_error}'
            return tip
        return None

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if index.column() != COMMENT or role != Qt.ItemDataRole.EditRole:
            return False
        item = self.items[index.row()]
        self.page.set_comment(item, str(value).strip())
        self.dataChanged.emit(index, index)
        return True


class EntryFilter(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.text = ''
        self.kind = None                # a TYPE_FILTERS test, or None (all types)
        self.modified = None            # the Changes filter: True (modified), False (unmodified) or None (all)
        self.changed_only = False       # only the entries the project changed (the Changes & Build page)
        self.setSortRole(Qt.ItemDataRole.UserRole)

    def set_filter(self, text=None, kind=..., modified=...):
        if text is not None:
            self.text = text.casefold().strip()
        if kind is not ...:
            self.kind = kind
        if modified is not ...:
            self.modified = modified
        self.invalidateFilter()

    def filterAcceptsRow(self, row, parent):
        model = self.sourceModel()
        item = model.items[row]
        if self.changed_only and not item.modified:
            return False
        if self.modified is not None and bool(item.modified) != self.modified:
            return False
        if self.kind is not None and not self.kind(item.asset_type):
            return False
        if not self.text:
            return True
        haystack = f'{format_file_id(item.index)} {item.index} {item.name} {item.asset_type.description if item.asset_type else ""} {model.comment(item)}'
        return all(word in haystack.casefold() for word in self.text.split())


class ReplaceDialog(QDialog):
    MODES = ('Match original', 'Compress', 'Store uncompressed', 'Already compressed')

    def __init__(self, page, item, path, state, parent=None):
        super().__init__(parent or page)
        self.setWindowTitle('Replace Entry')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(label(f'Replace {item.name}', 'h2'))
        layout.addWidget(label(f'with {path}', 'muted', wrap=True))
        target = item.asset_type
        layout.addWidget(label(f'This entry is {target.description or target.extension}. Images, models (MDL/OBJ/FBX) and '
                               'audio are converted to the entry’s native format automatically.', 'faint', wrap=True))
        form = QFormLayout()
        self.mode = QComboBox()
        afs = state.document.kind == 'afs'
        self.mode.addItems(['Match original', 'Store uncompressed'] if afs else list(self.MODES))
        if Path(path).suffix.lower() == '.comp' and not afs:
            self.mode.setCurrentText('Already compressed')
        form.addRow('Storage', self.mode)
        self.picture = None
        if target.family == 'texture' and target.format in ('koc1', 'koc2'):
            try:
                from koctool.codecs.koc_assets import parse_texture
                count = len(parse_texture(_payload_bytes(item)).pictures)
            except Exception:
                count = 1
            if count > 1 and Path(path).suffix.lower() not in ('.tm2', '.bin', '.comp'):
                self.picture = QComboBox()
                self.picture.addItems([f'Picture {i + 1}' for i in range(count)])
                form.addRow('Replace picture', self.picture)
        layout.addLayout(form)
        layout.addLayout(hbox('stretch', button('Replace', 'upload', variant='primary', clicked=self.accept),
                              button('Cancel', clicked=self.reject)))


# File types offered by "Set file type" (description, extension); types found in the open archive are added.
FILE_TYPES = (
    ('TIM2 texture', '.tm2'), ('Red/Green texture', '.tm2'), ('PIW image', '.piw'),
    ('CMP1 compressed image or font', '.cmp1'), ('Palette upload', '.pal'), ('PNG image', '.png'),
    ('KOC II model', '.mdl'), ('KOC Red/Green model', '.mdl'), ('DMA/VIF geometry', '.mdl'),
    ('Model companion map (22 texture slots)', '.parts'), ('Motion (animation)', '.mot'),
    ('Sony sound-bank header', '.hd'), ('Sony sound-bank sample body', '.bd'), ('Sony sound-bank sequence', '.seq'),
    ('CRI ADX audio', '.adx'), ('PSX ADPCM / VAG audio', '.vag'), ('Headerless PSX ADPCM audio', '.adpcm'),
    ('WAVE audio', '.wav'), ('PlayStation stream video (PSS)', '.pss'), ('Sofdec video (SFD)', '.sfd'),
    ('KOC text table', '.koctext'), ('Plain text', '.txt'), ('AFS archive', '.afs'), ('KOC archive', '.bin'),
    ('IOP ROM image', '.img'), ('ELF executable / module', '.elf'), ('PS2 save icon', '.icn'),
    ('PS2 memory-card icon descriptor', '.sys'), ('Spike LZSS compressed data', '.comp'),
    ('Binary data', '.bin'),
)


class FileTypeDialog(QDialog):
    """Pick a file type by name; the extension (used when extracting) follows and can still be edited."""

    def __init__(self, page, items, current, archive_items):
        super().__init__(page)
        self.setWindowTitle('Set File Type')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        count = len(items)
        layout.addWidget(label('Set File Type', 'h2'))
        layout.addWidget(label(f'{items[0].name}' if count == 1 else f'{count} entries selected', 'muted'))
        types = list(FILE_TYPES)
        known = {description.casefold() for description, _ in types}
        for item in archive_items:
            info = item.asset_type
            if info and info.description and info.description.casefold() not in known:
                known.add(info.description.casefold())
                types.append((info.description, info.extension))
        types.sort(key=lambda pair: pair[0].casefold())
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        self.kind = QComboBox()
        for description, extension in types:
            self.kind.addItem(f'{description}  ({extension})', extension)
        self.ext = QLineEdit(current)
        self.ext.setPlaceholderText('.ext')
        form.addRow('File type', self.kind)
        form.addRow('Extension', self.ext)
        layout.addLayout(form)
        layout.addWidget(label('The extension is used when extracting. Detection and the preview are unchanged.',
                               'faint', wrap=True))
        detected = items[0].asset_type.description if items[0].asset_type else ''
        match = next((i for i, (d, e) in enumerate(types) if d == detected and e == current), None)
        if match is None:
            match = next((i for i, (_, e) in enumerate(types) if e == current), 0)
        self.kind.setCurrentIndex(match)
        self.kind.currentIndexChanged.connect(lambda *_: self.ext.setText(self.kind.currentData()))
        layout.addLayout(hbox('stretch', button('Apply', 'check', variant='primary', clicked=self._accept),
                              button('Cancel', clicked=self.reject)))
        self.resize(460, self.sizeHint().height())

    def extension(self):
        return '.' + self.ext.text().strip().lstrip('.')

    def _accept(self):
        if self.ext.text().strip().lstrip('.'):
            self.accept()


class FilesPage(Page):
    title = 'Files'

    def __init__(self, window):
        super().__init__(window)
        self.state = None
        self.selected_iso = None
        self._load_task = None
        self._preview_task = None
        self._preview_generation = 0
        self._preview_cache = OrderedDict()
        self._motion_source = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        splitter = QSplitter()
        outer.addWidget(splitter)

        # Disc tree --------------------------------------------------------
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(8)
        self.tree_title = label('DISC', 'section')
        self.tree_head = QHBoxLayout()
        self.tree_head.addWidget(self.tree_title)
        self.tree_head.addStretch(1)
        lv.addLayout(self.tree_head)
        self.tree_search = SearchField('Filter files')
        self.tree_search.textChanged.connect(self._filter_tree)
        lv.addWidget(self.tree_search)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Name', 'Size'])
        # Names are never cut off: the Name column follows its contents and the panel is widened to fit.
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        self.tree.itemSelectionChanged.connect(self._tree_selected)
        lv.addWidget(self.tree, 1)
        self.tree_note = label('', 'faint', wrap=True)
        lv.addWidget(self.tree_note)
        splitter.addWidget(left)
        self.tree_panel = left

        # Middle: entries or file details ------------------------------------
        middle = QWidget()
        mv = QVBoxLayout(middle)
        mv.setContentsMargins(6, 0, 6, 0)
        mv.setSpacing(8)
        self.middle = QStackedWidget()
        mv.addWidget(self.middle)
        self.placeholder = EmptyState('folder-open', 'Choose a File', 'Select an archive on the disc to browse its '
                                      'entries, or any other file to inspect, extract or replace it.')
        self.middle.addWidget(self.placeholder)
        self.loading = EmptyState('refresh', 'Reading Archive…', '')
        self.middle.addWidget(self.loading)
        self.archive_view = self._build_archive_view()
        self.middle.addWidget(self.archive_view)
        self.file_view = self._build_file_view()
        self.middle.addWidget(self.file_view)
        splitter.addWidget(middle)

        # Preview --------------------------------------------------------------
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(6, 0, 0, 0)
        rv.setSpacing(8)
        rv.addWidget(label('PREVIEW', 'section'))
        self.preview = PreviewPanel()
        self.preview.open_requested.connect(self.open_viewer)     # (its viewers' corner icon)
        rv.addWidget(self.preview, 1)
        splitter.addWidget(right)
        left.setMinimumWidth(220)
        middle.setMinimumWidth(420)
        right.setMinimumWidth(380)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 5)
        splitter.setStretchFactor(2, 4)
        self.splitter = splitter
        self._sized = False
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(90)
        self._preview_timer.timeout.connect(self._start_preview)

    # ------------------------------------------------------------------ views
    def _build_archive_view(self):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        self.archive_badge = IconBadge('archive', None, 34)
        head.addWidget(self.archive_badge)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.archive_title = label('', 'h2')
        self.archive_detail = label('', 'muted')
        titles.addWidget(self.archive_title)
        titles.addWidget(self.archive_detail)
        head.addLayout(titles, 1)
        self.extract_button = button('Extract', 'download', clicked=self._extract_menu)
        head.addWidget(self.extract_button)
        more = button('Database', 'list', variant='ghost', clicked=self._database_menu,
                      tooltip='Load or export this archive’s comment / file-type database')
        head.addWidget(more)
        layout.addLayout(head)
        row = QHBoxLayout()
        self.entry_search = SearchField('Search by ID, name, type or comment')
        self.entry_search.textChanged.connect(lambda text: self.proxy.set_filter(text=text))
        self.family = QComboBox()
        self.family.setToolTip('Show entries of one kind (the kinds this archive holds)')
        self._fill_kinds(())
        self.family.currentIndexChanged.connect(
            lambda _: self.proxy.set_filter(kind=TYPE_TEST.get(self.family.currentText())))
        # Modified / unmodified entries (the user, 2026-10-20: "have another sort filter options for modified files").
        self.changes = QComboBox()
        for title, value in CHANGES:
            self.changes.addItem(title, value)
        self.changes.setToolTip('Show the entries this project changed (Modified) or left as the disc has them')
        self.changes.currentIndexChanged.connect(lambda _: self.proxy.set_filter(modified=self.changes.currentData()))
        # The two filters one width, wide enough for their longest choice in the list and in the box (the user,
        # 2026-10-20: "Some dropdown options are being cut off ... the other 2 filters bigger (and the same size)");
        # the search takes what is left.
        width = self._filter_width()
        for combo in (self.family, self.changes):
            combo.setFixedWidth(width)
            combo.view().setMinimumWidth(width)
        # The search on its own row, the filters under it with their labels, as Edit Mode's (the user, 2026-10-20:
        # "Move the filters under the search bar and add labels just like the Edit Mode").
        layout.addWidget(self.entry_search)
        row.addLayout(hbox(label('Type', 'faint'), self.family, spacing=6))
        row.addSpacing(12)
        row.addLayout(hbox(label('Changes', 'faint'), self.changes, spacing=6))
        row.addStretch(1)
        self.hex_sizes = QCheckBox('Hex sizes')
        self.hex_sizes.setToolTip('Show Size and Stored as 8-digit hexadecimal (0x00000000) instead of decimal')
        self.hex_sizes.setChecked(app_settings.preference('files_hex_sizes', '0') == '1')
        self.hex_sizes.toggled.connect(self._set_hex_sizes)
        row.addWidget(self.hex_sizes)
        mode = app_settings.preference('files_group_mode', 'group')
        self.group_toggle = Segmented([('group', 'Group', 'Show each entry’s load group number\n\n' + GROUP_TIP),
                                       ('flag', 'Flag', 'Show each entry’s raw group flag (as in the classic '
                                                        'Archive Explorer)\n\n' + GROUP_TIP)], mode)
        self.group_toggle.changed.connect(self._set_group_mode)
        row.addWidget(self.group_toggle)
        layout.addLayout(row)
        self.model = EntryModel(self)
        self.model.hex = self.hex_sizes.isChecked()
        self.model.group_mode = self.group_toggle.value()
        self.proxy = EntryFilter()
        self.proxy.setSourceModel(self.model)
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        header = self.table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setHighlightSections(False)
        enable_row_hover(self.table)
        self._natural = {}
        fit_columns(self.table, natural=lambda: self._natural)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._entry_selected())
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._entry_menu)
        self.table.doubleClicked.connect(lambda index: self.open_viewer() if index.column() != COMMENT else None)
        layout.addWidget(self.table, 1)
        self.archive_status = label('', 'faint')
        layout.addWidget(self.archive_status)
        return box

    def _set_hex_sizes(self, on):
        app_settings.set_preference('files_hex_sizes', '1' if on else '0')
        self.model.set_hex(on)
        self._fit_columns()

    def _set_group_mode(self, mode):
        app_settings.set_preference('files_group_mode', mode)
        self.model.set_group_mode(mode)

    def _filter_width(self):
        """The type and Changes filters' one width: their longest choice in the styled font, its padding and the
        arrow."""
        self.family.ensurePolished()
        metrics = self.family.view().fontMetrics()
        texts = [title for title, _ in TYPE_FILTERS] + [title for title, _ in CHANGES]
        return max(metrics.horizontalAdvance(text) for text in texts) + 56

    def _fill_kinds(self, items):
        """The type filter's choices: All types and the kinds ``items`` hold (the current one kept when it still
        has entries)."""
        current = self.family.currentText()
        present = [title for title, test in TYPE_FILTERS[1:] if any(test(item.asset_type) for item in items)]
        self.family.blockSignals(True)
        self.family.clear()
        self.family.addItems(['All types', *present])
        self.family.setCurrentText(current if current in present else 'All types')
        self.family.blockSignals(False)
        self.proxy.set_filter(kind=TYPE_TEST.get(self.family.currentText())) if hasattr(self, 'proxy') else None

    def _fit_columns(self):
        """Columns follow their widest value; the table fits its pane (no sideways scrolling)."""
        self._natural = self._natural_columns()
        refit_columns(self.table)
        QTimer.singleShot(0, self._fit_middle)

    def _natural_columns(self):
        """Width of every column's widest value and header, over all entries (not just the visible rows)."""
        from PyQt6.QtGui import QFontMetrics
        items = self.model.items
        text = self.table.fontMetrics()
        mono = QFontMetrics(self.model._mono)
        header = self.table.horizontalHeader()
        bold = header.font()
        bold.setBold(True)
        heading = QFontMetrics(bold)
        biggest = max((max(item.uncomp_size, item.block_size) for item in items), default=0)
        types = {(item.asset_type.description or item.asset_type.extension) if item.asset_type else '' for item in items}
        content = {
            COL['ID']: max((text.horizontalAdvance(format_file_id(item.index)) for item in items), default=30),
            COL['Name']: max((text.horizontalAdvance(item.name) for item in items), default=60),
            COL['Type']: max((text.horizontalAdvance(value) for value in types), default=60),
            COL['Address']: mono.horizontalAdvance('0x00000000'),
            COL['LZSS']: text.horizontalAdvance('✓'),
            # Wide enough for either view, so switching Group / Flag never moves the columns.
            GROUP: max(text.horizontalAdvance(str(max((item.group for item in items), default=0))),
                       mono.horizontalAdvance('0x0000')),
        }
        for column in SIZE_COLUMNS:
            content[column] = (mono.horizontalAdvance('0x00000000') if self.model.hex else
                               text.horizontalAdvance(f'{biggest:,}'))
        # Cell padding is 6px each side (theme); the header also needs room for the sort arrow.
        widths = {column: max(width + 20, heading.horizontalAdvance(COLUMNS[column]) + 34)
                  for column, width in content.items()}
        # Comment takes whatever room is left (long comments show in full as a tooltip).
        widths[COMMENT] = max(heading.horizontalAdvance('Comment') + 34, 100)
        return widths

    def _fit_middle(self):
        """Give the entry table the width its columns need, taken from the preview (then the disc panel)."""
        natural = getattr(self, '_natural', {})
        needed = sum(natural.get(c, 0) for c in range(len(COLUMNS)) if not self.table.isColumnHidden(c))
        needed += self.table.verticalScrollBar().sizeHint().width() + 2 * self.table.frameWidth() + 14
        sizes = self.splitter.sizes()
        if len(sizes) != 3 or not all(sizes) or sizes[1] >= needed:
            return
        tree, middle, preview = sizes
        missing = needed - middle
        spare = max(0, preview - self.splitter.widget(2).minimumWidth())
        take = min(missing, spare)
        preview -= take
        middle += take
        missing -= take
        if missing > 0:
            spare = max(0, tree - self.tree_panel.minimumWidth())
            take = min(missing, spare)
            tree -= take
            middle += take
        self.splitter.setSizes([tree, middle, preview])

    def _build_file_view(self):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        card = Card(padding=18)
        head = QHBoxLayout()
        self.file_badge = IconBadge('file', None, 40)
        head.addWidget(self.file_badge)
        titles = QVBoxLayout()
        self.file_title = label('', 'h2')
        self.file_detail = label('', 'muted', wrap=True, selectable=True)
        titles.addWidget(self.file_title)
        titles.addWidget(self.file_detail)
        head.addLayout(titles, 1)
        card.body.addLayout(head)
        self.file_state = label('', 'faint', wrap=True)
        card.body.addWidget(self.file_state)
        self.file_buttons = hbox(
            button('Hex editor', 'binary', clicked=lambda: self.iso_hex(self.selected_iso)),
            button('Extract…', 'download', clicked=lambda: self.extract_iso([self.selected_iso])),
            button('Replace…', 'upload', clicked=lambda: self.replace_iso(self.selected_iso)),
            button('Revert', 'undo', variant='ghost', clicked=lambda: self.revert_iso(self.selected_iso)),
            'stretch')
        card.body.addLayout(self.file_buttons)
        layout.addWidget(card)
        layout.addStretch(1)
        return box

    def _align_preview(self):
        """Start the preview viewer where the entry table starts (the file name sits above it)."""
        if not self.isVisible() or self.middle.currentWidget() is not self.archive_view:
            return
        from PyQt6.QtCore import QPoint
        table_top = self.table.mapTo(self, QPoint(0, 0)).y()
        header_top = self.preview.header.mapTo(self, QPoint(0, 0)).y()
        self.preview.set_header_height(table_top - header_top - self.preview.layout().spacing())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self._align_preview)

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._align_preview)
        if not self._sized and self.width() > 900:
            self._sized = True
            total = self.splitter.width()
            tree = self.tree_panel.minimumWidth()
            preview = int(total * .3)
            self.splitter.setSizes([tree, total - tree - preview, preview])

    # --------------------------------------------------------------- lifecycle
    def on_show(self, **kwargs):
        if self.stale:
            self.populate_tree()
            self.stale = False
        if kwargs.get('path'):
            self.select_path(kwargs['path'], entry=kwargs.get('entry'))

    def on_project_opened(self):
        self.stale = True
        self.state = None
        self._preview_cache.clear()
        self._motion_source = None

    def on_project_closed(self):
        self.stale = True
        self.state = None
        self.tree.clear()
        self.model.reset([], {})
        self.preview.clear()
        self.middle.setCurrentWidget(self.placeholder)

    def on_assets_changed(self, source):
        self._motion_source = None
        if source is self:
            return
        self.refresh_markers()
        if self.state is not None and _token(self.session, self.state.key) != self.state.token:
            self.open_archive(self.state.key, keep_selection=True)

    def shutdown(self):
        for task in (self._load_task, self._preview_task):
            if task is not None:
                task.cancel()
        self.preview.stop()

    # ------------------------------------------------------------------- tree
    def populate_tree(self):
        self.tree.clear()
        reader = self.session.iso_reader
        if reader is None:
            return
        self._items = {}

        def add(parent_item, directory, path):
            for child in sorted(self._listed(directory, path), key=lambda c: (not c.is_directory, c.name.lower())):
                child_path = f'{path}/{child.name}'
                item = QTreeWidgetItem([child.name, '' if child.is_directory else human_size(child.size)])
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                item.setToolTip(0, child_path)
                item.setData(0, Qt.ItemDataRole.UserRole, (child_path, child))
                if child.is_directory:
                    item.setIcon(0, icons.icon('folder'))
                elif child.name.lower().endswith(ARCHIVE_EXTENSIONS):
                    item.setIcon(0, icons.icon('archive'))
                else:
                    item.setIcon(0, icons.icon('file'))
                (parent_item.addChild if parent_item else self.tree.addTopLevelItem)(item)
                self._items[child_path.casefold()] = item
                if child.is_directory:
                    add(item, child, child_path)
        add(None, reader.root_directory, '')
        self.tree.expandToDepth(0)
        self.refresh_markers()
        self._fit_tree()

    def _listed(self, directory, path):
        """The children of a disc directory the tree lists (all of them)."""
        return directory.children

    def _archive_opened(self, state):
        """An archive has been read and is shown."""

    def _fit_tree(self):
        """Widen the disc panel so every file name shows in full."""
        tree = self.tree
        tree.ensurePolished()
        bold = tree.font()
        bold.setBold(True)       # changed files are shown in bold
        from PyQt6.QtGui import QFontMetrics
        metrics = QFontMetrics(bold)
        widest = 0
        for key, item in getattr(self, '_items', {}).items():
            depth = key.count('/') - 1
            widest = max(widest, metrics.horizontalAdvance(item.text(0)) + depth * tree.indentation())
        size_width = max(metrics.horizontalAdvance(item.text(1)) for item in self._items.values()) \
            if getattr(self, '_items', None) else metrics.horizontalAdvance('1,023.9 MB')
        # name + branch indicator + icon + cell padding, size column + padding, scroll bar and frame (compact).
        needed = widest + tree.indentation() + 18 + 14 + max(size_width + 20, 48) + 12 + 8
        self.tree_panel.setMinimumWidth(needed)
        sizes = self.splitter.sizes()
        if sizes and sizes[0] != needed and all(sizes):
            self.splitter.setSizes([needed, max(1, sizes[1] + sizes[0] - needed), sizes[2]])

    def refresh_markers(self):
        changed = {key.strip('/').casefold() for key in set(self.session.replaced_files) | set(self.session.archive_edits)}
        t = theme.tokens()
        for key, item in getattr(self, '_items', {}).items():
            modified = key.strip('/') in changed
            font = item.font(0)
            font.setBold(modified)
            item.setFont(0, font)
            item.setForeground(0, QColor(t.success) if modified else QColor(t.text))
            item.setToolTip(0, 'Changed in this project' if modified else '')
        self.tree_note.setText(f'{len(changed)} changed file(s) in this project.' if changed else '')

    def _filter_tree(self, text):
        text = text.casefold().strip()

        def visit(item):
            match = not text or text in item.text(0).casefold()
            visible_child = False
            for i in range(item.childCount()):
                visible_child |= visit(item.child(i))
            item.setHidden(not (match or visible_child))
            if text and visible_child:
                item.setExpanded(True)
            return match or visible_child
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))

    def _tree_selected(self):
        items = self.tree.selectedItems()
        if len(items) != 1:
            return
        path, entry = items[0].data(0, Qt.ItemDataRole.UserRole)
        if entry.is_directory:
            return
        if self._is_archive(entry):
            self.open_archive(path)
        else:
            self.show_iso_file(path, entry)

    @staticmethod
    def _is_archive(entry):
        return entry.name.lower().endswith(ARCHIVE_EXTENSIONS) and entry.size >= 16

    def select_path(self, path, entry=None):
        item = getattr(self, '_items', {}).get(('/' + path.strip('/')).casefold())
        if item is not None:
            self.tree.setCurrentItem(item)
            if entry is not None:
                self._pending_entry = entry

    def _tree_menu(self, position):
        item = self.tree.itemAt(position)
        if item is None:
            return
        path, entry = item.data(0, Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        if not entry.is_directory:
            menu.addAction('Hex editor', lambda: self.iso_hex(path))
            menu.addAction('Replace with file…', lambda: self.replace_iso(path))
            revert = menu.addAction('Revert to original', lambda: self.revert_iso(path))
            revert.setEnabled(self._changed(path))
            menu.addSeparator()
        menu.addAction('Extract…', lambda: self.extract_iso([path]))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def _changed(self, path):
        return path in self.session.replaced_files or path in self.session.archive_edits

    # ------------------------------------------------------------- ISO files
    def show_iso_file(self, path, entry):
        self.state = None
        self.selected_iso = path
        self.middle.setCurrentWidget(self.file_view)
        self.file_title.setText(entry.name)
        self.file_detail.setText(f'{path}\nLBA {entry.location:,} · {entry.size:,} bytes ({human_size(entry.size)})')
        value = self.session.replaced_files.get(path)
        if isinstance(value, str):
            state = f'Replaced by {value}'
        elif isinstance(value, FileReplacement):
            state = f'Patched in this project ({value.size:,} bytes, held in memory)'
        elif value is not None:
            state = 'Rebuilt in this project'
        else:
            state = 'Original disc contents'
        self.file_state.setText(state)
        self.preview.clear(entry.name, '')
        if entry.size <= 8 * 1024 * 1024:
            self._preview_iso(path, entry)

    def _iso_bytes(self, path):
        value = self.session.replaced_files.get(path)
        if isinstance(value, FileReplacement):
            return value.data
        if isinstance(value, ArchivePlan):
            return value.to_bytes()
        if isinstance(value, str) and value:
            return Path(value).read_bytes()
        entry = self.session.find_entry(path)
        return self.session.iso_reader.extract_file_to_memory(entry)

    def _preview_iso(self, path, entry):
        from koctool.viewers.ArchivePreview import prepare_preview
        self._preview_generation += 1
        generation = self._preview_generation
        self.preview.busy(entry.name)

        def work(context):
            data = self._iso_bytes(path)
            return prepare_preview(data, len(data), len(data), False, 128)

        def done(result):
            if generation == self._preview_generation:
                self.preview.show_result(entry.name, result)

        def failed(exc):
            if generation == self._preview_generation:
                self.preview.failed(entry.name, exc)
        self._preview_task = run_task(work, done=done, failed=failed)

    def iso_hex(self, path):
        entry = self.session.find_entry(path)
        if entry is None or entry.size > 256 * 1024 * 1024:
            self.window.error('Hex Editor', 'Files over 256 MB cannot be opened as one buffer; open the archive and '
                              'edit its entries instead.')
            return
        data = self._iso_bytes(path)

        def apply(new):
            self.session.replaced_files[path] = FileReplacement(bytes(new))
            self.session.archive_edits.pop(path, None)
            self.session._mark_unsaved()
            self.session.notify_assets_changed(self)
            self.refresh_markers()
            return True
        self.window.show_page('hex', data=data, name=os.path.basename(path), on_apply=apply, size_locked=False)

    def replace_iso(self, path):
        source, _ = QFileDialog.getOpenFileName(self, f'Replacement for {os.path.basename(path)}', '', 'All files (*.*)')
        if not source:
            return
        entry = self.session.find_entry(path)
        if entry is not None and self._is_archive(entry):
            # Validate that an archive is replaced by a readable archive of the same game.
            try:
                with open(source, 'rb') as handle:
                    head = handle.read(8)
                if head[:4] != b'AFS\0' and path.lower().endswith(ARCHIVE_EXTENSIONS[:5]):
                    parse_archive(Path(source).read_bytes(), GAME_IDS.get(self.session.serial))
            except (OSError, ValueError) as exc:
                if self.window.ask('Not a Valid Archive', f'{os.path.basename(source)} is not a valid archive for this '
                                   f'game:\n{exc}\n\nReplace anyway?', ('Replace anyway', 'Cancel'), 1) != 0:
                    return
        if path in self.session.archive_edits and self.window.ask(
                'Replace Edited Archive', 'Discard the individual entries staged inside this archive?',
                ('Discard and replace', 'Cancel'), 1) != 0:
            return
        self.session.archive_edits.pop(path, None)
        self.session.replaced_files[path] = source
        self.session._mark_unsaved()
        self.session.notify_assets_changed(self)
        self.refresh_markers()
        self.window.toast(f'{os.path.basename(path)} will be replaced by {os.path.basename(source)}.', 'success')
        self._tree_selected()

    def revert_iso(self, path):
        if not path or not self._changed(path):
            return
        if self.window.ask('Revert File', f'Restore the original contents of {path}? Edits staged inside it are '
                           'discarded.', ('Revert', 'Cancel'), 1) != 0:
            return
        self.session.replaced_files.pop(path, None)
        self.session.archive_edits.pop(path, None)
        self.session._mark_unsaved()
        self.session.notify_assets_changed(self)
        self.refresh_markers()
        self._tree_selected()

    def extract_iso(self, paths):
        folder = QFileDialog.getExistingDirectory(self, 'Extract to Folder')
        if not folder:
            return
        reader = self.session.iso_reader
        entries = []
        for path in paths:
            item = getattr(self, '_items', {}).get(path.casefold())
            if item is None:
                continue
            _, node = item.data(0, Qt.ItemDataRole.UserRole)
            entries.append((path, node))

        def work(context):
            count = 0
            files = []

            def collect(path, node):
                if node.is_directory:
                    for child in node.children:
                        collect(f'{path}/{child.name}', child)
                else:
                    files.append((path, node))
            for path, node in entries:
                collect(path, node)
            for number, (path, node) in enumerate(files):
                context.progress(f'Extracting {node.name}', number * 100 / max(1, len(files)))
                target = Path(folder, *path.strip('/').split('/')) if len(entries) > 1 or entries[0][1].is_directory else Path(folder, node.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                reader.extract_file(node, str(target))
                count += 1
            return count
        self.window.run_busy('Extracting', work, lambda n: self.window.toast(f'Extracted {n} file(s) to {folder}', 'success'),
                             cancellable=True)

    # --------------------------------------------------------------- archives
    def open_archive(self, key, keep_selection=False):
        if self._load_task is not None:
            self._load_task.cancel()
        selected = self.selected_entries() if keep_selection and self.state and self.state.key == key else []
        self.selected_iso = key
        self.middle.setCurrentWidget(self.loading)
        self.loading.set_text(f'Reading {os.path.basename(key)}…', 'Identifying entries')
        self.preview.clear()
        game = GAME_IDS.get(self.session.serial)
        snapshot = SimpleNamespace(iso=self.session.current_iso_path, edits=dict(self.session.archive_edits),
                                   files=dict(self.session.replaced_files))
        token = _token(self.session, key)
        self.window.show_task(f'Reading {os.path.basename(key)}…')

        def work(context):
            context.iso, context.edits, context.files = snapshot.iso, snapshot.edits, snapshot.files
            return load_archive(context, key, game)

        def done(state):
            state.token = token
            ck = comment_key(state.name)
            if ck not in self.session.archive_comment_db:
                from koctool.archive.ArchiveTool import CommentsManager
                state.comments = dict(CommentsManager(self.session.serial).load_comments(ck))
            else:
                state.comments = dict(self.session.archive_comment_db[ck])
            self.state = state
            self._preview_cache.clear()
            self.model.reset(state.items, state.comments)
            self._fill_kinds(state.items)
            self._fit_columns()
            self.middle.setCurrentWidget(self.archive_view)
            QTimer.singleShot(0, self._align_preview)
            kind = {'afs': 'AFS archive', 'koc': 'KOC archive', 'romdir': 'IOP ROM image'}.get(state.document.kind, 'Archive')
            replaced = len(state.replacements)
            self.archive_title.setText(state.name)
            self.archive_detail.setText(f'{kind} · {len(state.items):,} entries · {human_size(len(state.document.data))}'
                                        + (f' · {replaced} replaced in this project' if replaced else ''))
            self._update_status()
            pending = getattr(self, '_pending_entry', None)
            targets = [pending] if pending else selected
            self._pending_entry = None
            if targets:
                self.select_entries(targets)
            self._archive_opened(state)

        def failed(exc):
            from concurrent.futures import CancelledError
            if isinstance(exc, CancelledError):
                return
            entry = self.session.find_entry(key)
            self.show_iso_file(key, SimpleNamespace(name=os.path.basename(key), location=entry.location if entry else 0,
                                                    size=entry.size if entry else 0))
            self.file_state.setText(f'Not browsable as an archive: {exc}')

        def finished():
            self.window.show_task(None)
        self._load_task = run_task(work, done=done, failed=failed, finished=finished,
                                   progress=lambda message, percent: (self.loading.set_text(
                                       f'Reading {os.path.basename(key)}…', message), self.window.show_task(message, percent)))

    def _update_status(self):
        if not self.state:
            return
        selection = self.selected_entries()
        total = sum(item.uncomp_size for item in selection)
        self.archive_status.setText(f'{len(selection)} selected · {total:,} bytes' if selection else
                                    'Double-click a comment to edit it. Right-click entries for replace, hex, extract and viewers.')

    def selected_entries(self):
        if not self.state:
            return []
        rows = sorted({self.proxy.mapToSource(index).row() for index in self.table.selectionModel().selectedRows()})
        return [self.model.items[row] for row in rows]

    def select_entries(self, items):
        wanted = {item.index if hasattr(item, 'index') else int(item) for item in items}
        selection = self.table.selectionModel()
        selection.clearSelection()
        first = None
        for row, item in enumerate(self.model.items):
            if item.index in wanted:
                proxy_index = self.proxy.mapFromSource(self.model.index(row, 0))
                if proxy_index.isValid():
                    selection.select(proxy_index, selection.SelectionFlag.Select | selection.SelectionFlag.Rows)
                    first = first or proxy_index
        if first is not None:
            self.table.scrollTo(first)

    def _entry_selected(self):
        self._update_status()
        items = self.selected_entries()
        if len(items) != 1:
            self.preview.clear(f'{len(items)} Entries Selected' if items else '', '')
            return
        self._preview_timer.start()

    def _motion_source_for(self):
        if self._motion_source is None and self.session.current_iso_path:
            from koctool.viewers.archive_motion_preview import MotionPreviewSource
            self._motion_source = MotionPreviewSource(self.session.current_iso_path, self.session.archive_edits,
                                                      self.session.replaced_files)
        return self._motion_source

    def _start_preview(self):
        items = self.selected_entries()
        if len(items) != 1 or not self.state:
            return
        item = items[0]
        state = self.state
        key = (state.key, item.index, item.modified, id(state.plan))
        title = item.name + (' (replaced)' if item.modified else '')
        if key in self._preview_cache:
            self._preview_cache.move_to_end(key)
            self.preview.show_result(title, self._preview_cache[key], entry=item)
            return
        from koctool.viewers.ArchivePreview import prepare_preview
        from koctool.archive.model_sources import related_texture_loader
        self._preview_generation += 1
        generation = self._preview_generation
        self.preview.busy(title)
        alignment = 64 if state.game == 'koc1' else 128
        raw_audio = state.name.upper() in ('KOC1ACTU.BIN', 'KOC2ACTU.BIN')
        archive_stub = SimpleNamespace(iso_file_path=state.key, archive_path=None, main_app=self.session)
        related = related_texture_loader(archive_stub) if state.name.upper() == 'KC2FIRE.001' else None
        preferred = (getattr(item, 'texture_source_index', None),) + tuple(getattr(item, 'texture_source_indices', ()))
        motion = self._motion_source_for()
        data = bytes(item.data)

        def work(context):
            result = prepare_preview(data, item.block_size, item.uncomp_size, bool(item.comp_flag), alignment, raw_audio,
                                     item.asset_type, state.texture_index, preferred, related, context.cancelled, item,
                                     motion)
            if 'part_map' in result:
                owner = state.items[item.index - 2] if item.index >= 2 else None
                if owner is not None and owner.asset_type and owner.asset_type.family == 'model':
                    result['owner'] = owner.name
                    result['part_textures'] = self._slot_textures(owner, state, alignment, related, context)
            return result

        def done(result):
            if generation != self._preview_generation:
                return
            if result.get('motion_preview') is None:
                self._preview_cache[key] = result
                while len(self._preview_cache) > 10:
                    self._preview_cache.popitem(last=False)
            self.preview.show_result(title, result, entry=item)

        def failed(exc):
            if generation == self._preview_generation:
                self.preview.failed(title, exc)
        if self._preview_task is not None:
            self._preview_task.cancel()
        self._preview_task = run_task(work, done=done, failed=failed)

    @staticmethod
    def _slot_textures(owner, state, alignment, related, context):
        """Worker: {slot: (texture name, PIL image, ps2, source entry index)} for the model a .parts map belongs to.

        These are the pictures the preview (like the game's default appearance) binds to each body slot.
        """
        from koctool.viewers.ArchivePreview import prepare_preview
        try:
            preferred = ((getattr(owner, 'texture_source_index', None),)
                         + tuple(getattr(owner, 'texture_source_indices', ())))
            result = prepare_preview(bytes(owner.data), owner.block_size, owner.uncomp_size, bool(owner.comp_flag),
                                     alignment, False, owner.asset_type, state.texture_index, preferred, related,
                                     context.cancelled, owner, None)
        except Exception:
            return {}
        automatic = result.get('scene', {}).get('automatic_result') or ()
        textures = {}
        for picture in (automatic[0] if automatic else ()) or ():
            metadata = picture[3] if len(picture) > 3 else {}
            slot = metadata.get('assembly_slot')
            if slot is not None and slot not in textures:
                source = metadata.get('source_entry')
                name = state.items[source - 1].name if isinstance(source, int) and 0 < source <= len(state.items) \
                    else str(picture[0])
                textures[slot] = (name, picture[1], picture[2], source)
        return textures

    def open_viewer(self):
        items = self.selected_entries()
        if len(items) != 1:
            return
        item = items[0]
        family = item.asset_type.family if item.asset_type else 'binary'
        try:
            data = _payload_bytes(item)
        except ValueError as exc:
            self.window.error('Open', str(exc))
            return
        name = f'{self.state.name} · {item.name}'
        if family in ('texture', 'image'):
            self.window.show_page('textures', data=data, name=name, entry=item, archive=self.state)
        elif family in ('model', 'animation'):
            self.window.show_page('models', data=data, name=name, entry=item, archive=self.state)
        elif family in ('audio', 'video'):
            self.window.show_page('media', data=data, name=name, format=item.asset_type.format)
        else:
            self.entry_hex(item)

    # ------------------------------------------------------------ entry menu
    def _entry_menu(self, position):
        items = self.selected_entries()
        if not items:
            return
        menu = QMenu(self)
        single = len(items) == 1
        open_action = menu.addAction('Open in viewer', self.open_viewer)
        open_action.setEnabled(single)
        hex_menu = menu.addMenu('Hex editor')
        hex_menu.setEnabled(single)
        hex_menu.addAction('Decoded data (editable)', lambda: self.entry_hex(items[0]))
        hex_menu.addAction('Stored bytes (read-only)', lambda: self.entry_hex(items[0], raw=True))
        if single and items[0].modified and items[0].index - 1 < len(self.state.document.entries):
            hex_menu.addAction('Original entry (read-only)', lambda: self.entry_hex(items[0], original=True))
        menu.addSeparator()
        replace = menu.addAction('Replace…', lambda: self.replace_entry(items[0]))
        replace.setEnabled(single)
        reset = menu.addAction('Reset to original', lambda: self.reset_entries(items))
        reset.setEnabled(any(item.modified for item in items))
        menu.addSeparator()
        menu.addAction('Extract decoded…', lambda: self.extract_entries(items, decompress=True))
        menu.addAction('Extract stored bytes…', lambda: self.extract_entries(items, decompress=False))
        menu.addSeparator()
        menu.addAction('Edit comment', lambda: self.table.edit(self.proxy.index(self.table.currentIndex().row(), 7)))
        file_type = menu.addAction('Set file type…', lambda: self.set_file_type(items))
        file_type.setEnabled(True)
        menu.exec(self.table.viewport().mapToGlobal(position))

    def _extract_menu(self):
        if not self.state:
            return
        menu = QMenu(self)
        selected = self.selected_entries()
        if selected:
            menu.addAction(f'Extract {len(selected)} selected (decoded)', lambda: self.extract_entries(selected, True))
            menu.addAction(f'Extract {len(selected)} selected (stored)', lambda: self.extract_entries(selected, False))
            menu.addSeparator()
        menu.addAction('Extract all (decoded)', lambda: self.extract_entries(self.model.items, True))
        menu.addAction('Extract all (stored / compressed)', lambda: self.extract_entries(self.model.items, False))
        menu.exec(self.extract_button.mapToGlobal(self.extract_button.rect().bottomLeft()))

    def _database_menu(self):
        if not self.state:
            return
        menu = QMenu(self)
        menu.addAction('Load database…', self.load_database)
        menu.addAction('Export database…', self.export_database)
        menu.exec(self.cursor().pos())

    # -------------------------------------------------------------- comments
    def _store_comments(self):
        ck = comment_key(self.state.name)
        self.session.archive_comment_db[ck] = dict(self.state.comments)
        self.session._mark_unsaved()

    def set_comment(self, item, text):
        record = self.state.comments.setdefault(item.index, {'file_type': item.ext, 'comment': '',
                                                             'table1_length': '', 'table2_length': ''})
        if record.get('comment', '') == text:
            return
        record['comment'] = text
        self._store_comments()

    def set_file_type(self, items):
        current = self.state.comments.get(items[0].index, {}).get('file_type', items[0].ext)
        dialog = FileTypeDialog(self, items, current, self.state.items)
        if not dialog.exec():
            return
        value = dialog.extension()
        for item in items:
            record = self.state.comments.setdefault(item.index, {'file_type': item.ext, 'comment': '',
                                                                 'table1_length': '', 'table2_length': ''})
            record['file_type'] = value
        self._store_comments()
        self.model.layoutChanged.emit()

    def load_database(self):
        from koctool.archive.ArchiveTool import CommentsManager
        from koctool.archive.file_ids import database_uses_hex_ids, parse_file_id
        start = CommentsManager(self.session.serial).comments_folder
        path, _ = QFileDialog.getOpenFileName(self, 'Load Database', start, 'Text files (*.txt);;All files (*.*)')
        if not path:
            return
        lines = Path(path).read_text(encoding='utf-8').splitlines()
        hex_ids = database_uses_hex_ids(lines)
        comments = {}
        for line in lines:
            line = line.strip()
            if not line or 'File ID' in line or '=' not in line:
                continue
            left, right = line.split('=', 1)
            try:
                file_id = parse_file_id(left.strip()) if hex_ids else int(left.strip())
            except ValueError:
                continue
            fields = right.split(';')
            if fields and fields[-1] == '':
                fields.pop()
            if len(fields) < 2:
                continue
            comments[file_id] = {'file_type': fields[0].strip(), 'comment': fields[1].strip(),
                                 'table1_length': fields[2].strip() if len(fields) > 2 else '',
                                 'table2_length': fields[3].strip() if len(fields) > 3 else ''}
        self.state.comments = comments
        self.model.reset(self.state.items, comments)
        self._store_comments()
        self.window.toast(f'Loaded {len(comments)} entries from {os.path.basename(path)}.', 'success')

    def export_database(self):
        from koctool.archive.ArchiveTool import CommentsManager
        from koctool.archive.file_ids import DATABASE_HEADER
        folder = CommentsManager(self.session.serial).comments_folder
        default = os.path.join(folder, self.state.name.replace('.', '') + '.txt')
        path, _ = QFileDialog.getSaveFileName(self, 'Export Database', default, 'Text files (*.txt)')
        if not path:
            return
        with open(path, 'w', encoding='utf-8') as handle:
            handle.write(DATABASE_HEADER)
            for file_id in sorted(self.state.comments):
                data = self.state.comments[file_id]
                handle.write(f"{format_file_id(file_id)}={data.get('file_type', '')};{data.get('comment', '')};"
                             f"{data.get('table1_length', '')};{data.get('table2_length', '')}\n")
        self.window.toast(f'Database exported to {path}', 'success')

    # ------------------------------------------------------------ replacing
    def _commit(self, replacements, plan):
        """Stage the archive in the project exactly like the legacy Archive Explorer."""
        state, s = self.state, self.session
        if _token(s, state.key) != state.token:
            raise ArchiveError('This archive was changed by another page. It has been reloaded; repeat the action.')
        if replacements:
            s.archive_edits[state.key] = ArchiveEdit(state.document, dict(replacements), state.game, None, state.baseline)
            s.replaced_files[state.key] = plan
        else:
            s.archive_edits.pop(state.key, None)
            if state.baseline:
                s.replaced_files[state.key] = state.baseline
            else:
                s.replaced_files.pop(state.key, None)
        s._mark_unsaved()
        s.notify_assets_changed(self)
        self.refresh_markers()
        self.open_archive(state.key, keep_selection=True)

    def _stage(self, title, prepare):
        """Run ``prepare(replacements) -> replacements`` off the UI thread, then commit."""
        state = self.state
        replacements = dict(state.replacements)

        def work(context):
            from koctool.model.stored_copies import follow
            # A file the disc holds twice (KOC II's Configuration textures) is changed in both places.
            updated = follow(state.document, replacements, prepare(dict(replacements)))
            return updated, build_archive(state.document, updated, state.game)

        def done(result):
            try:
                self._commit(*result)
            except ArchiveError as exc:
                self.window.error(title, str(exc))
                self.open_archive(state.key, keep_selection=True)
                return
            self.window.toast(f'{title}: staged in the project.', 'success')

        def finished():
            self.window.show_task(None)
        self.window.show_task(f'{title}…')
        run_task(work, done=done, failed=lambda exc: self.window.error(title, str(exc)), finished=finished)

    @staticmethod
    def _keep_metadata(previous, value):
        if previous is None:
            return value
        return dc_replace(value, append_group=previous.append_group, creation=previous.creation,
                          added_parts=previous.added_parts, head_row_order=previous.head_row_order)

    def replace_entry(self, item):
        path, _ = QFileDialog.getOpenFileName(self, f'Replacement for {item.name}', '', 'All files (*.*)')
        if not path:
            return
        dialog = ReplaceDialog(self, item, path, self.state)
        if not dialog.exec():
            return
        mode = dialog.mode.currentText()
        picture = dialog.picture.currentIndex() if dialog.picture is not None else None
        state = self.state
        index = item.index - 1

        def prepare(replacements):
            from koctool.archive.auto_replace import prepare_auto_replacement
            data = Path(path).read_bytes()
            document = state.document
            if index >= len(document.entries):
                document = parse_archive(build_archive(document, replacements, state.game).to_bytes(), state.game)
            value = prepare_auto_replacement(document, index, data, mode, path, state.game,
                                             picture_index=picture, target_type=item.asset_type)
            replacements[index] = self._keep_metadata(replacements.get(index), value)
            return replacements
        self._stage(f'Replace {item.name}', prepare)

    def reset_entries(self, items):
        indices = [item.index - 1 for item in items if item.modified]
        if not indices:
            return
        document = self.state.document

        def prepare(replacements):
            for index in indices:
                if index >= len(document.entries):
                    replacements[index] = creation_replacement(replacements[index])
                else:
                    replacements.pop(index, None)
            return replacements
        self._stage(f'Reset {len(indices)} Entr{"y" if len(indices) == 1 else "ies"}', prepare)

    def entry_hex(self, item, raw=False, original=False):
        state = self.state
        try:
            if original:
                record = state.document.entries[item.index - 1]
                stored = bytes(state.document.data[record.offset:record.offset + record.block_size])
                probe = Entry(item.index, record.offset, record.block_size, record.uncomp_size, record.comp_flag,
                              item.ext, stored)
                data = _payload_bytes(probe)
            else:
                data = bytes(item.data[:item.block_size]) if raw else _payload_bytes(item)
        except ValueError as exc:
            self.window.error('Hex Editor', str(exc))
            return
        name = f'{state.name} · {item.name}' + (' (stored)' if raw else ' (original)' if original else '')
        if raw or original:
            self.window.show_page('hex', data=data, name=name, readonly=True)
            return
        index = item.index - 1

        def apply(new):
            if _token(self.session, state.key) != state.token:
                self.window.error('Hex Editor', 'This archive changed in another page since the entry was opened. '
                                  'Reopen the entry before applying.')
                return False

            def prepare(replacements):
                value = prepare_replacement(state.document if index < len(state.document.entries) else
                                            parse_archive(build_archive(state.document, replacements, state.game).to_bytes(), state.game),
                                            index, bytes(new), mode='Match original', game_format=state.game)
                replacements[index] = self._keep_metadata(replacements.get(index), value)
                return replacements
            self._stage(f'Hex Edit {item.name}', prepare)
            return True
        self.window.show_page('hex', data=data, name=name, on_apply=apply,
                              size_locked=item.asset_type is not None and item.asset_type.family not in ('binary',))

    # ------------------------------------------------------------ extraction
    def _output_name(self, item, decompress):
        record = self.state.comments.get(item.index, {})
        ext = record.get('file_type') or item.ext or '.bin'
        if not ext.startswith('.'):
            ext = '.' + ext
        if not decompress and item.comp_flag:
            ext = '.comp'
        elif ext.lower() == '.bin' and item.asset_type and item.asset_type.extension != '.bin':
            ext = item.asset_type.extension
        if self.state.document.kind == 'afs' and item.filename:
            return os.path.splitext(item.filename)[0] + ext
        if ext.lower() == '.vag' and len(item.data) >= 0x30:
            name = bytes(item.data[0x20:0x30]).split(b'\0', 1)[0].decode('ascii', errors='ignore').strip()
            if name:
                return name + '.vag'
        return f'file{format_file_id(item.index)}{ext}'

    def extract_entries(self, items, decompress=True):
        if not items:
            return
        folder = QFileDialog.getExistingDirectory(self, 'Extract Entries to Folder')
        if not folder:
            return
        names = [self._output_name(item, decompress) for item in items]

        def work(context):
            written = 0
            for number, (item, name) in enumerate(zip(items, names)):
                context.progress(f'Extracting {name}', number * 100 / len(items))
                data = _payload_bytes(item) if decompress else bytes(item.data[:item.block_size])
                Path(folder, name).write_bytes(data)
                written += 1
            return written
        self.window.run_busy('Extracting Entries', work,
                             lambda n: self.window.toast(f'Extracted {n:,} entr{"y" if n == 1 else "ies"} to {folder}', 'success'),
                             cancellable=True)
