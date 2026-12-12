"""Part Details side panel (native selectors, links, default colours, availability) and the chain editor.

Every control drafts its own field immediately; the preview and table follow the draft.
"""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                             QHeaderView, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.model import part_availability as availability
from koctool.model import part_details as details
from koctool.model import text_width
from koctool.qt.pages.catalogue_text import WidthLineEdit, WidthToggle
from koctool.qt.pages.wrestler_widgets import OverlayScrollArea
from koctool.qt.widgets import Card, button, label, set_role, tool_button


def clear_layout(layout):
    """Remove and hide children immediately (deleteLater alone leaves them painted until idle)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def _compact(combo, length=10):
    """Let long native lists shrink with the side panel instead of widening it."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(length)


def _explanation(cat, modern):
    if cat in (0, 15):
        return 'The set selects the head’s models and texture together.'
    if not modern and cat >= 19:
        return 'Sound ID FFFF means None. Audio entries have no model or texture.'
    if cat in (2, 3, 4):
        return 'Body type, size and shape select the fitted model.'
    if cat == 17:
        return 'Category chooses the entrance model shape. Texture Set chooses its design.'
    if cat in range(6, 15):
        return 'Texture Set chooses the design. Body shape, type and size select the fitted model.'
    if not modern and cat == 18:
        return ('The game combines belts, accessories and glasses using the catalogue row ID. Import changes the selected '
                'combination’s shared assets.')
    if cat in (19, 20):
        return 'The set selects a model and texture pair, fitted to the body type and size.'
    if cat >= 21:
        return 'Sound ID 0000 means None. Audio entries have no model or texture.'
    return 'This source ID is informational; the option is selected by its catalogue row.'


COLOUR_CATEGORIES = (0, 15, *range(6, 15), 17)     # (the part lists with default colours)
FRAME_TITLE_GAP = 4         # (with a frame's 8 between rows: the 12 a frame keeps above its title, over a heading row)


def _colour_name(modern, cat, ch):
    """Default colour channel ``ch``'s name (a head's Skin / Hair / Eyes, else Color n)."""
    names = ((('Skin', 'Hair', 'Eyes', 'Color 1', 'Color 2') if modern else
              ('Hair', 'Eyes', 'Color 1', 'Color 2') if cat == 0 else ('Color 1', 'Color 2'))
             if cat in (0, 15) else ())
    return names[ch] if ch < len(names) else f'Color {ch + 1}'


def _cell(widget, width):
    """``widget`` centred in a cell ``width`` wide (the Default Colors rows' Swatch / Unset columns)."""
    holder = QWidget()
    holder.setFixedWidth(width)
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addStretch(1)
    layout.addWidget(widget)
    layout.addStretch(1)
    return holder


class PartDetailsPanel(OverlayScrollArea):
    """Inline replacement for the legacy Part Details dialog. Its scroll bar floats over the frames' edge, as the
    Preview tab's: a bar taking a column of its own when a part's frames were taller than the room narrowed them
    and moved every check box (the user, 2026-10-21: "Why does the check box positioning change??")."""

    # Edit Mode (2026-10-24, "Add a Manage Part button here and remove the details tab. Underneath Category in the PART
    # frame have the color swatches there side by side. This is only to appear on this screen, not the Manage Part
    # window. Remove the text"): the Part frame only — the default colours as swatches under Category, no note — its
    # other frames (Default Colors table, compatibility, attire chain) Manage Part's.
    PART_COLOURS = True         # (the Default Colors swatches row under Category)
    HELPER_NOTES = False        # (the frames' explanation lines)
    DETAIL_CARDS = False        # (the Details tab's frames: none since Manage Part has them)
    COLOUR_LABEL_WIDTH = None   # (DEFAULT COLORS' Channel column; None: the editors' LABEL_WIDTH)
    UNSET_CAPTION = 'Unset'     # (DEFAULT COLORS' last column: Manage Part's says Locked)
    GO_BUTTONS = True           # (the attire chain's go-to arrows: none on Manage Part's)
    SHAPE_COLUMNS = 2           # (the body-shape boxes' columns: Manage Part's three, under its chain)
    EVEN_TITLES = False         # (a frame title without a reset arrow as tall as one with: Manage Part's side by side)
    GAME_IMPORT = True          # (Import beside the source row: Import from Another Game, this part at the right)
    TITLE_SOURCE = True         # (the source row's caption with every word capitalised: Manage Part's as it was)

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.cat = self.index = None
        holder = QWidget()
        self.body = QVBoxLayout(holder)
        self.body.setContentsMargins(0, 0, 0, 0)            # (as wide as the Preview tab's frames)
        self.body.setSpacing(10)
        self.setWidget(holder)
        # The Part frame (name, texture set, category) is built here but shown where the page places this holder:
        # the Preview tab, above the thumbnails (the user, 2026-10-19).
        self.part_holder = QWidget()
        self.part_layout = QVBoxLayout(self.part_holder)
        self.part_layout.setContentsMargins(0, 0, 0, 0)
        self._loading = False
        self._validate_timer = QTimer(self)
        self._validate_timer.setSingleShot(True)
        self._validate_timer.setInterval(120)
        self._validate_timer.timeout.connect(self.validate)
        self.placeholder()

    # ------------------------------------------------------------- helpers
    @property
    def c(self):
        return self.page.catalogue

    @property
    def book(self):
        return self.page.book

    def ref(self, field):
        return details.ref(self.c, self.cat, self.index, field)

    def value(self, ref):
        return self.book.value(ref)

    def placeholder(self, text='Select a part to see its native selectors, links, default colours and body-shape '
                               'compatibility.'):
        clear_layout(self.body)
        clear_layout(self.part_layout)
        self.cat = self.index = None
        self.body.addWidget(label('PART DETAILS', 'section'))
        self.body.addWidget(label(text, 'muted', wrap=True))
        self.body.addStretch(1)

    # ---------------------------------------------------------------- load
    def load(self, cat, index):
        self._loading = True
        try:
            # (before the frames are made: their own refresh_states at the end of _build checks it, and emptied them
            # on every first load while it still named the catalogue before)
            self._built_for = self._catalogue_key()
            self._build(cat, index)
        finally:
            self._loading = False
        self.validate()

    def _catalogue_key(self):
        """The game and part catalogue file the frames' refs were made for."""
        c = self.c
        return None if c is None else (c.assets.profile, c.source.number)

    def reload(self):
        if self.cat is not None:
            bar = self.verticalScrollBar().value()
            self.load(self.cat, self.index)
            QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(bar))

    def _build(self, cat, index):
        clear_layout(self.body)
        clear_layout(self.part_layout)
        self.fields, self.resets = [], []          # (rows and reset arrows with the fields they stand for)
        self.cat, self.index = cat, index
        c = self.c
        row = c.assets.category(cat)[index]
        self.row = row
        self.protected = availability.protected(cat, row, c.modern)
        # (its header is the one over the viewer, shared with the Preview tab)
        self._part_card()
        if self.DETAIL_CARDS:
            self._links_card()
            self._colours_card()
            self._flags_card()
        # (no Refresh preview button: the preview follows every change; the user, 2026-10-21, "I don't need a refresh
        # preview button". The part's reset is in the page's More… menu, as the editors')
        self.error = label('', 'error', wrap=True)
        self.body.addWidget(self.error)
        self.body.addStretch(1)
        self.refresh_states()

    def _card(self, title, layout=None, refs=None):
        """A frame titled ``title``; ``refs``: the fields its title row's reset arrow puts back."""
        card = Card(padding=12, spacing=8)
        if refs is None:
            heading = label(title, 'section')
            if self.EVEN_TITLES:                # (as tall as a title row with its reset arrow: titles side by side in line)
                heading.setFixedHeight(26)
                heading.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            card.body.addWidget(heading)
        else:
            from koctool.qt.pages.wrestler_widgets import reset_button
            head = QHBoxLayout()
            head.addWidget(label(title, 'section'))
            head.addStretch(1)
            # (clicked passes its checked flag first: a throwaway parameter takes it)
            reset = reset_button(lambda _=False, refs=tuple(refs): self._reset_refs(refs))
            head.addWidget(reset)
            card.body.addLayout(head)
            self.resets.append((reset, tuple(refs)))
        (layout if layout is not None else self.body).addWidget(card)
        return card

    # ---------------------------------------------------------------- resets
    def _field(self, row, refs, bit=None):
        """A FieldRow standing for ``refs`` (or for one ``bit`` of a flag word): painted changed / applied as the
        editors' rows are, its reset arrow putting the disc's value back."""
        refs = tuple(refs)
        if bit is None:
            row.reset_requested.connect(lambda refs=refs: self._reset_refs(refs))
        else:
            row.reset_requested.connect(lambda ref=refs[0], bit=bit: self._reset_bit(ref, bit))
        self.fields.append((row, refs, bit))
        return row

    def _reset_bit(self, ref, bit):
        """One flag bit back to the disc's (the word's other bits as they are)."""
        value, original = self.book.value(ref), self.book.original(ref)
        self.book.set(ref, (value & ~bit) | (original & bit), emit=False)
        self.book.changed.emit()
        self._after_change()
        self.reload()

    def _reset_refs(self, refs):
        """``refs`` back to the disc's values (as the editors' reset arrows)."""
        for ref in refs:
            self.book.reset(ref, emit=False)
        self.book.changed.emit()
        self._after_change()
        self.reload()

    def refresh_states(self):
        """Every row's edit state and reset arrow (after any change, here or elsewhere: a rename in the table)."""
        if self.cat is None:
            return
        if getattr(self, '_built_for', None) != self._catalogue_key():
            # (made for another project's catalogue — the frames kept while Promotion Logos was shown; its refs
            # read the new one's files: "unpack_from requires a buffer of at least 18366 bytes", the user's log)
            self.placeholder()
            return
        book = self.book
        applied = book.catalogue.read
        for row, refs, bit in getattr(self, 'fields', ()):
            try:
                if bit is None:
                    changed = any(ref in book.drafts and book.drafts[ref] != applied(ref) for ref in refs)
                    differs = any(book.value(ref) != book.original(ref) for ref in refs)
                else:
                    ref = refs[0]
                    changed = ref in book.drafts and bool((book.drafts[ref] ^ applied(ref)) & bit)
                    differs = bool((book.value(ref) ^ book.original(ref)) & bit)
            except RuntimeError:                    # (a row gone with a rebuild)
                continue
            row.set_state('changed' if changed else 'applied' if differs else '', resettable=differs or changed)
        for reset, refs in getattr(self, 'resets', ()):
            try:
                reset.setVisible(any(book.value(ref) != book.original(ref) for ref in refs))
            except RuntimeError:
                continue

    # ---------------------------------------------------------------- part
    def _part_card(self):
        c, cat, index = self.c, self.cat, self.index
        card = self._card('PART', self.part_layout)
        # The editors' rows (the Wrestlers / Referees pages'): label · control · reset arrow, painted when changed
        # (the user, 2026-10-20: "I want reset buttons like how it is on the wrestler, referee edit etc.").
        from koctool.qt.pages.wrestler_widgets import FieldRow
        name_ref = c.part(cat, index)
        self.name = WidthLineEdit(self.page.widths, protect=False)
        self.name.setText(self.value(name_ref))
        # The bytes used on the box's hover, not as a line under it (the user, 2026-10-20: "Remove this too").
        limit = text_width.limit(c, name_ref)
        self._name_bytes(self.name.text(), limit)
        self.name.textChanged.connect(lambda text: self._name_bytes(text, limit))
        self.name.editingFinished.connect(self._name_done)
        name_row = FieldRow('Name', self.name, extras_width=0)
        name_row.add(WidthToggle(self.page.widths), 0)
        self._field(name_row, (name_ref,))
        card.body.addWidget(name_row)
        self.source = QComboBox()
        self.source.setMaxVisibleItems(18)
        _compact(self.source)
        source_refs = (self.ref('source'),) + ((self.ref('model'),) if cat in (0, 15) and not c.modern else ())
        caption = details.source_label(cat, c.modern)
        if self.TITLE_SOURCE:       # (the user, 2026-10-24: "Make every word here start with upper case")
            caption = ' '.join(word[:1].upper() + word[1:] for word in caption.split(' '))
        source_row = FieldRow(caption, self.source, extras_width=0)
        if self.GAME_IMPORT:
            # (the row no wider for it: the box holds a four-digit set, so it can shrink to that — the frame stays as
            # wide as the viewer's above it)
            self.source.setMinimumContentsLength(4)
            source_row.add(self._game_import(cat), 0)
        self._field(source_row, source_refs)
        card.body.addWidget(source_row)
        self.category = QComboBox()
        _compact(self.category)
        category_row = FieldRow('Category', self.category, extras_width=0)
        card.body.addWidget(category_row)
        # The game's own names (its menus; for Entrance attire the Entrance shapes list), English on hover (the user,
        # 2026-10-19: "the categories and body shape compatibility labels all pulled from the text files/textures.
        # English hover").
        if cat == 17:
            self.category_choices = details.entrance_shape_choices(c.assets)
            self.category_ref = self.ref('link_index' if c.modern else 'model')
        else:
            self.category_choices = details.subgroup_choices(c.assets, cat)
            self.category_ref = self.ref('subgroup')
        self.category_options = tuple((value, text) for value, text, _ in self.category_choices)
        if self.category_options:
            for n, (_, text, english) in enumerate(self.category_choices):
                self.category.addItem(text)
                self.category.setItemData(n, english, Qt.ItemDataRole.ToolTipRole)
            current = self.value(self.category_ref)
            self.category.setCurrentIndex(next((i for i, (v, _) in enumerate(self.category_options) if v == current), 0))
            self.category.setToolTip(self.category_choices[self.category.currentIndex()][2])
        else:
            text, english = details.category_caption(c.assets, cat, index, self.row)
            self.category.addItem(text)
            self.category.setToolTip(english)
            self.category.setEnabled(False)
        self.category.activated.connect(self._category_changed)
        self.source.activated.connect(self._source_changed)
        self._source_choices()
        # (an entrance attire's shape and its texture set go back together: the set follows the shape)
        self._field(category_row, (self.category_ref,) + (source_refs if cat == 17 else ()))
        if self.GAME_IMPORT and c.modern and cat == 0:
            card.body.addWidget(button('Entrance head links…', clicked=self._entrance_head_links))
        if self.PART_COLOURS:
            card.body.addWidget(self._part_colours())
        # (one line whatever the note, cut short with the whole of it on its hover: the Part frame one height on every
        # part list, so the viewer above it is one height on every page too: the user, 2026-10-21, "All edit part
        # pages to be the same")
        if self.HELPER_NOTES:
            from koctool.qt.preview import ElidedLabel
            card.body.addWidget(ElidedLabel(_explanation(cat, c.modern), 'muted'))

    def _entrance_head_links(self):
        from koctool.model.entrance_head_links import EntranceHeadLinks, UNIVERSAL
        from koctool.model.expanded_assets import head_sources
        from PyQt6.QtWidgets import QDialogButtonBox, QListWidget, QListWidgetItem, QMessageBox
        try:
            links = EntranceHeadLinks(self.c, self.index, self.book.value)
        except ValueError as exc:
            QMessageBox.information(self, 'Entrance head links', str(exc))
            return
        dlg = QDialog(self)
        dlg.setWindowTitle('Entrance head links')
        dlg.resize(480, 480)
        layout = QVBoxLayout(dlg)
        layout.addWidget(label(f"Entrance options for {self.book.value(self.c.part(0, self.index))}"))
        layout.addWidget(label('Checked heads share an entrance list. Universal hoods are always available.', 'muted', wrap=True))
        search = QLineEdit()
        search.setPlaceholderText('Search head names or IDs')
        layout.addWidget(search)
        listing = QListWidget()
        layout.addWidget(listing, 1)
        valid = set(head_sources(self.c.assets))
        items = {}
        for source, name in links.names.items():
            if source not in valid and source not in links.members:
                continue
            item = QListWidgetItem(f'{name}  ·  {source:04X}', listing)
            checked = source in links.members or source == links.base or UNIVERSAL in links.groups[source]
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            if links.editable(source):
                items[source] = item
            else:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
        def filter_heads(query):
            from unicodedata import normalize
            query = normalize('NFKC', query).casefold()
            for i in range(listing.count()):
                item = listing.item(i)
                item.setHidden(query not in normalize('NFKC', item.text()).casefold())
        search.textChanged.connect(filter_heads)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        if not dlg.exec():
            return
        selected = {source for source, item in items.items() if item.checkState() == Qt.CheckState.Checked}
        try:
            edits = links.changes(selected)
        except ValueError as exc:
            QMessageBox.warning(self, 'Entrance head links', str(exc))
            return
        if edits:
            for field, group in edits.items():
                self.book.set(field, group, emit=False)
            self.book.changed.emit()
            self._after_change()

    def _game_import(self, cat):
        """Import beside the source row: this part imported from another KOC game in the window with the other game's
        parts at the left and this part alone at the right — Import from Another Game; a sound's Import Sound from a
        Disc (the user, 2026-10-24: "Add an Import button next to this ... so users can import from other KOC games",
        then "No, I mean open up another window with just that part on the right. There's another version of that
        window"); greyed where the part has nothing to import into, as the lists' Import was."""
        from koctool.qt import theme
        from koctool.qt.pages.edit_mode_tables import sound_category
        widget = button('Import', 'upload', clicked=lambda _=False: self.page.import_from_game(self.cat, self.index))
        widget.setProperty('tight', 'true')                         # (the theme's narrow padding: room for the box)
        theme.repolish(widget)
        widget.setFixedHeight(self.source.sizeHint().height())     # (the row as tall as without it)
        source = self.c.assets.category(cat)[self.index]['source'] & 0xFFFF
        usable = source != 0xFFFF and cat not in ((1, 18) if self.c.modern else (1,))
        widget.setEnabled(usable)
        widget.setToolTip(('Import this sound from another KOC disc' if sound_category(cat, self.c.modern) else
                           'Import this part\'s models, textures, name and default colors from another KOC game')
                          if usable else 'Nothing to import into for this entry')
        return widget

    def _part_colours(self):
        """The part's default colours under its Category, one swatch per channel named on its hover (the user,
        2026-10-23, of Manage Part: "Under the Category in the PARTS frame, include the default colors"): the
        Details tab's swatches' twins where there is one, either changing both. The row on every part (None where a
        part has no colours), so the frame stays one height. Edit Mode only (PART_COLOURS; 2026-10-24, "Underneath
        Category in the PART frame have the color swatches there side by side. This is only to appear on this screen,
        not the Manage Part window"): Manage Part has its DEFAULT COLORS frame instead."""
        from koctool.qt.pages.wrestler_widgets import FieldRow
        c, cat, index = self.c, self.cat, self.index
        self.part_chips, self.colour_rows = {}, {}  # (the Details tab's rows made after it, where it has them)
        row = FieldRow('Default Colors', extras_width=0)
        if cat not in COLOUR_CATEGORIES:
            none = label('None', 'muted')
            none.setToolTip('No default colors for this part.')
            row.add(none, 0)
            row.body.addStretch(1)
            return row
        from koctool.model.part_colour_transfer import menu_colour, palette_kind
        from koctool.qt.pages.edit_mode_palette import PaletteChip
        refs = []
        for ch in range(details.colour_count(c.modern, cat)):
            ref = c.part_palette(cat, index, ch)
            kind = palette_kind(c.modern, cat, ch)
            raw = self.value(ref)
            refs.append(ref)
            # (a Locked channel — no default colour, the game's own — not shown: the user, 2026-10-24, "if the colors
            # are locked, do not show them here"; Manage Part's DEFAULT COLORS rows unlock it)
            if ((raw & 255) == 255 or raw >> 8 == 255) if c.modern else raw == 255:
                continue
            chip = PaletteChip(c.assets, kind, f'Default {_colour_name(c.modern, cat, ch)}',
                               menu_colour(c.assets, self.value(ref), kind),
                               lambda v, action, ch=ch: self._chip(ch, v, action),
                               default=lambda ref=ref, kind=kind: menu_colour(c.assets, self.book.original(ref), kind))
            row.add(chip, 0)
            self.part_chips[ch] = chip
        if not self.part_chips:                 # (every channel locked: as a part without default colours)
            none = label('None', 'muted')
            none.setToolTip('Every default color of this part is locked: the game uses its own.')
            row.add(none, 0)
        row.body.addStretch(1)
        return self._field(row, refs)

    def _shape(self):
        if self.cat != 17 or not self.category_options:
            return None
        return self.category_options[self.category.currentIndex()][0]

    def _source_choices(self, choose_valid=False):
        c, cat = self.c, self.cat
        current = self.value(self.ref('source'))
        try:
            ids = details.source_ids(c.assets, cat, shape=self._shape())
        except Exception:
            ids = ()
        if choose_valid and current not in ids and ids:
            current = ids[0]
            self._draft(self.ref('source'), current)
        used = self._used_sources()
        self.source.blockSignals(True)
        self.source.clear()
        # Unused sets stand out (the user, 2026-10-20: "All unused texture sets in the dropdown boxes, highlight those
        # values", then "Unused ... Change it from green to orange"): orange, its light tint behind.
        from PyQt6.QtGui import QColor
        from koctool.qt import theme
        t = theme.tokens()
        tint = QColor(t.orange)
        tint.setAlphaF(0.18)
        for value in sorted(set(ids) | {current}):
            unused = used is not None and value not in used
            self.source.addItem(f'{value:04X}' + ('  · Unused' if unused else ''), value)
            if unused:
                n = self.source.count() - 1
                self.source.setItemData(n, QColor(t.orange), Qt.ItemDataRole.ForegroundRole)
                self.source.setItemData(n, tint, Qt.ItemDataRole.BackgroundRole)
                self.source.setItemData(n, 'Unused: no catalogue entry (hidden ones included) uses this set',
                                        Qt.ItemDataRole.ToolTipRole)
        self.source.setCurrentIndex(max(0, self.source.findData(current)))
        self.source.blockSignals(False)
        self.source.setEnabled(cat not in (1, 5, 16, 18) and not self.protected)
        self.source.setToolTip('Sets marked “Unused” have no catalogue entry using them, including hidden ones.')

    def _used_sources(self):
        """Bank allocations used by any catalogue row (legacy colour-coded choices)."""
        from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source
        c, cat = self.c, self.cat
        if cat not in CATEGORY_SLOTS and cat not in (0, 15):
            return None
        cats = (0, 15) if cat in (0, 15) else (cat,)
        try:
            if cat in CATEGORY_SLOTS:
                from koctool.model.body_textures import body_tables
                slot = CATEGORY_SLOTS[cat][0]
                if cat == 17 and self._shape() == 1:
                    slot = 0
                bank = next((b for b in body_tables()[c.assets.profile]['groups'] if slot in b['slots']), None)
                if bank:
                    cats = tuple(k for k, slots in CATEGORY_SLOTS.items() if set(slots) & set(bank['slots'])) + (17,)
            used = set()
            for other in cats:
                for i, original in enumerate(c.assets.category(other)):
                    row = dict(original)
                    row['source'] = self.value(details.ref(c, other, i, 'source'))
                    if other == 17:
                        shape = self.value(details.ref(c, other, i, 'link_index' if c.modern else 'model'))
                        if cat == 17 and shape != self._shape():
                            continue
                        if cat != 17 and (shape != 1 or cat != 6):
                            continue
                    value = row['source'] if cat == 17 else appearance_source(c.assets.profile, other, row)
                    if cat == 17 and other != 17:
                        if c.modern:
                            value -= 156
                        if value < 0:
                            continue
                    used.add(value)
                    if cat == 17 and c.modern:
                        used.add(value - 1000 if value >= 1000 else value + 1000)
            return used
        except Exception:
            return None

    def _name_bytes(self, text, limit):
        """The name box's hover: the Shift-JIS bytes it uses of its limit."""
        used, bad = text_width.byte_length(text)
        tip = f'{limit.describe(used)} (Shift-JIS)'
        if limit.over(used, len(text)) or bad:
            tip += ' · does not fit: the name is not taken until it does'
        if limit.note:
            tip += f'\n{limit.note}.'
        self.name.setToolTip(tip)

    def _name_done(self):
        if self._loading or self.cat is None:
            return
        self.page.rename_part(self.cat, self.index, self.name.text(), quiet=False)

    def _source_changed(self, *_):
        value = self.source.currentData()
        self._draft(self.ref('source'), value)
        if self.cat in (0, 15) and not self.c.modern:
            self._draft(self.ref('model'), value)

    def _category_changed(self, *_):
        if not self.category_options:
            return
        value = self.category_options[self.category.currentIndex()][0]
        self.category.setToolTip(self.category_choices[self.category.currentIndex()][2])
        self._draft(self.category_ref, value)
        self._source_choices(choose_valid=self.cat == 17)

    # --------------------------------------------------------------- links
    CHAIN_ROWS = 5          # the chain's table this many rows tall whatever the chain (it scrolls past them)

    def _links_card(self):
        """The part's attire chain, as the Edit Attire Chain dialog lists it, simply: each part it brings, by body part
        and by its name in that body part's list; Edit attire chain… changes it, Find matching parts finds the
        garment's own (the user, 2026-10-21: "For the Attire chains frame, I want a simplified version of image 2.
        With a table list with Body Part and List. Have a Find Matching Parts button to the right of Edit attire
        chain")."""
        cat = self.cat
        if cat not in details.LINK_CATEGORIES:
            return
        from PyQt6.QtWidgets import QTableWidget
        link_refs = (self.ref('link_category'), self.ref('link_index'))
        card = self._card('ATTIRE CHAIN', refs=link_refs)
        self.chain_table = QTableWidget(0, 3)
        self.chain_table.setHorizontalHeaderLabels(['Body Part', 'Part', ''])
        self.chain_table.verticalHeader().hide()
        self.chain_table.verticalHeader().setDefaultSectionSize(26)
        self.chain_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.chain_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.chain_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chain_table.setShowGrid(False)
        self.chain_table.setAlternatingRowColors(True)
        # (the whole row lit under the pointer, as every table of the app: the page's tables get it when the page is
        # made, this one is made with each part; the user, 2026-10-21, "Should highlight the whole row")
        from koctool.qt.widgets import enable_row_hover
        enable_row_hover(self.chain_table)
        header = self.chain_table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(0, 130)
        header.resizeSection(2, 34)             # (each part's go-to button, right of its name)
        self.chain_table.setColumnHidden(2, not self.GO_BUTTONS)
        self.chain_table.setFixedHeight(header.sizeHint().height() + self.CHAIN_ROWS * 26 + 2 * self.chain_table.frameWidth())
        self.chain_table.setToolTip('Selecting the first part in the game brings the rest with it, in this order. A '
                                    'dependent part is worn only with its garment. Availability is edited separately.')
        card.body.addWidget(self.chain_table)
        self.link_summary = label('', 'error', wrap=True)       # (only when the chain cannot be followed)
        self.link_summary.hide()
        card.body.addWidget(self.link_summary)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.chain_actions = actions
        self.chain_edit = button('Edit attire chain…', 'list', clicked=self.edit_chain,
                                 tooltip='Add, remove, order and choose the parts of this garment\'s chain')
        actions.addWidget(self.chain_edit, 1)
        actions.addWidget(button('Find matching parts', 'search', clicked=self.find_matching,
                                 tooltip='The parts made for this garment (by their names), as its chain: drafted, '
                                         'nothing applied'), 1)
        card.body.addLayout(actions)
        self._link_summary()

    def link_rows(self, cat):
        c = self.c
        rows = []
        for i, row in enumerate(c.assets.category(cat)):
            row = dict(row)
            for field in ('source', 'link_category', 'link_index'):
                row[field] = self.value(details.ref(c, cat, i, field))
            row['name'] = self.value(c.part(cat, i))
            mr, fr = availability.refs(c, cat, i)
            row['mask'] = self.value(mr)
            row['availability'] = self.value(fr)
            rows.append(row)
        return rows

    def link_values(self):
        """The part's link as it is now (its code, its index)."""
        return self.value(self.ref('link_category')), self.value(self.ref('link_index'))

    def _link_summary(self):
        """The chain's table: each part it brings (this one first), tinted where its link is changed or applied;
        row ID, texture set, dependency and the English of its name on hover."""
        from PyQt6.QtWidgets import QTableWidgetItem
        from koctool.model.caption_english import describe
        from koctool.qt.pages.catalogue_text import display, status_brush
        rows = {str(k): self.link_rows(k) for k in details.LINK_CATEGORIES}
        try:
            chain = details.link_chain(rows, self.cat, self.index)
            self.link_summary.hide()
        except ValueError as exc:
            chain = [(self.cat, self.index)]
            self.link_summary.setText(str(exc))
            self.link_summary.show()
        book, applied = self.book, self.book.catalogue.read
        self.chain_table.setRowCount(len(chain))
        for n, (cat, index) in enumerate(chain):
            row = rows[str(cat)][index]
            name = display(row['name']) or '(unnamed)'
            dependent = row['link_category'] < -1
            refs = (details.ref(self.c, cat, index, 'link_category'), details.ref(self.c, cat, index, 'link_index'))
            changed = any(ref in book.drafts and book.drafts[ref] != applied(ref) for ref in refs)
            differs = any(book.value(ref) != book.original(ref) for ref in refs)
            brush = status_brush('draft' if changed else 'modified' if differs else '')
            english = describe(name.strip())
            tip = '\n'.join(bit for bit in (english, f'Row {index:04X} · texture set {row["source"]:04X}' +
                                            (' · dependent on its garment' if dependent else '')) if bit)
            from koctool.qt.pages.edit_mode_tables import part_caption
            body_part, body_english = part_caption(self.c.assets.profile, cat, details.LINK_CATEGORIES[cat])
            for column, text in enumerate((body_part, name, '')):     # (the body part in the game's words: 胸 …)
                item = QTableWidgetItem(text)
                item.setToolTip(f'{body_english}\n{tip}' if column == 0 and body_english != body_part else tip)
                if brush is not None:
                    item.setBackground(brush)
                self.chain_table.setItem(n, column, item)
            # (to the right of the part: a button taking the user to it; the user, 2026-10-21. A moment later, as the
            # list it goes to rebuilds this frame)
            if not self.GO_BUTTONS:
                continue
            go = tool_button('arrow-right', 'This part' if n == 0 else f'Go to {name} ({details.LINK_CATEGORIES[cat]})',
                             lambda _=False, cat=cat, index=index: QTimer.singleShot(
                                 0, lambda: self.page.open_part(cat, index)))
            go.setProperty('compact', 'true')   # (icon-only: the buttons' side padding left its icon no room)
            go.setEnabled(n > 0)
            self.chain_table.setCellWidget(n, 2, go)

    def find_matching(self):
        """The garment's own parts (found by their names, as the chain dialog's Find matching parts finds them) as
        its chain: drafted, highlighted, nothing applied."""
        from koctool.model.part_named_chains import matching
        rows = {str(k): self.link_rows(k) for k in details.LINK_CATEGORIES}
        root = (self.cat, self.index)
        chain = list(matching(rows, root))
        if len(chain) < 2:
            self.page.window.toast('No unambiguous matching garment parts were found. Choose them with Edit attire '
                                   'chain….', 'warning')
            return
        try:
            current = details.link_chain(rows, *root)
        except ValueError:
            current = [root]
        known = {key: rows[str(key[0])][key[1]]['link_category'] < -1 for key in current}
        try:
            values = details.chain_values(self.c, rows, chain, [known.get(key, key != root) for key in chain])
        except (ValueError, IndexError) as exc:
            self.page.window.toast(f'The matching parts cannot be chained: {exc}', 'error')
            return
        # (the chain alone: the parts' body-shape compatibility stays as it is — chain_values would give a part with
        # none its model's shapes; the user, 2026-10-24, "Find Matching Parts button should not change the Body Shape
        # Compatibility")
        links = {details.ref(self.c, cat, index, field) for cat, index in chain
                 for field in ('link_category', 'link_index', 'palette_mode')}
        for ref, value in values.items():
            if ref in links:
                self.book.set(ref, value, emit=False)
        self.book.changed.emit()
        self._after_change()
        self.reload()
        self.page.window.toast(f'Attire chain found: {len(chain)} parts. Apply changes to keep it.', 'success')

    def edit_chain(self):
        dialog = ChainDialog(self)
        if dialog.exec() and dialog.values:
            for ref, value in dialog.values.items():
                self.book.set(ref, value, emit=False)
            self.book.changed.emit()
            self._after_change()
            self.reload()

    # ------------------------------------------------------------- colours
    def _colours_card(self, card=None):
        """DEFAULT COLORS: a frame of its own, or (``card``) its rows in that frame, under what it holds (Manage
        Part's PART frame, under Category)."""
        c, cat, index = self.c, self.cat, self.index
        inside = card is not None
        if card is None:
            card = self._card('DEFAULT COLORS')
        if cat not in COLOUR_CATEGORIES:
            if inside:
                from koctool.qt.pages.wrestler_widgets import FieldRow
                row = FieldRow('Default Colors', extras_width=0)
                row.add(label('None', 'muted'), 0)
                row.body.addStretch(1)
                row.setToolTip('No default colors for this part.')
                card.body.addWidget(row)
            else:
                card.body.addWidget(label('No default colors for this part.', 'muted'))
            return
        from koctool.model.part_colour_transfer import menu_colour, palette_kind
        from koctool.qt.pages.edit_mode_palette import PaletteChip
        if self.HELPER_NOTES:
            card.body.addWidget(label('Choose a swatch or edit its color and shade IDs. Unset uses the game’s default.',
                                      'faint', wrap=True))
        # One editors' row per channel (painted when changed, its reset arrow on the right), under one heading row
        # whose captions stand over the rows' fields.
        from koctool.qt.pages.wrestler_widgets import FieldRow, LABEL_WIDTH
        # Color ID, Shade ID, Swatch, Unset (Manage Part: Locked) — each column as wide as its caption at least. In a
        # frame they share (Manage Part's PART): headed as the frame is (its section captions), with the room the frame
        # keeps round its own title (the user, 2026-10-24: "Channel, Color ID etc, those headers make like the PART
        # header. Have the same padding around those headers too").
        role = 'section' if inside else 'faint'
        titles = ('Channel', 'Color ID', 'Shade ID', 'Swatch', self.UNSET_CAPTION)
        if inside:
            titles = tuple(t.upper() for t in titles)
            card.body.addSpacing(FRAME_TITLE_GAP)
        captions = [label(t, role) for t in titles]
        for caption in captions:
            caption.ensurePolished()
        widths = tuple(max(base, caption.fontMetrics().horizontalAdvance(caption.text()) + 6)
                       for base, caption in zip((64, 64, 44, 44), captions[1:]))
        head = QHBoxLayout()
        head.setContentsMargins(8, 0, 4, 0)
        head.setSpacing(8)
        captions[0].setFixedWidth(self.COLOUR_LABEL_WIDTH or LABEL_WIDTH)
        head.addWidget(captions[0])
        cells = QHBoxLayout()
        cells.setSpacing(6)
        for caption, width in zip(captions[1:], widths):
            caption.setFixedWidth(width)
            if caption is captions[-1] and not self.HELPER_NOTES:     # (the helper line's words, on its hover)
                caption.setToolTip('No default color set: the game uses its own.')
            cells.addWidget(caption)
        cells.addStretch(1)
        head.addLayout(cells, 1)
        head.addSpacing(8 + 26)                     # (the rows' extras and reset arrow)
        card.body.addLayout(head)
        self.colour_rows = {}
        for ch in range(details.colour_count(c.modern, cat)):
            ref = c.part_palette(cat, index, ch)
            kind = palette_kind(c.modern, cat, ch)
            raw = self.value(ref)
            value = menu_colour(c.assets, raw, kind)
            title = _colour_name(c.modern, cat, ch)
            colour = QLineEdit(f'{value & 255:02X}')
            shade = QLineEdit(f'{value >> 8:02X}')
            for field, width in ((colour, widths[0]), (shade, widths[1])):
                field.setFixedWidth(width)
                field.setInputMask('HH;_')
            unset = QCheckBox()
            unset.setChecked((raw & 255) == 255 or raw >> 8 == 255 if c.modern else raw == 255)
            chip = PaletteChip(c.assets, kind, f'Default {title}', value,
                               lambda v, action, ch=ch: self._chip(ch, v, action),
                               default=lambda ref=ref, kind=kind: menu_colour(c.assets, self.book.original(ref), kind))
            row = FieldRow(title, extras_width=0, label_width=self.COLOUR_LABEL_WIDTH or LABEL_WIDTH)
            for widget, width in zip((colour, shade, _cell(chip, widths[2]), _cell(unset, widths[3])), widths):
                row.add(widget, 0)
            row.body.addStretch(1)
            card.body.addWidget(self._field(row, (ref,)))
            self.colour_rows[ch] = (ref, kind, colour, shade, unset, chip)
            colour.editingFinished.connect(lambda ch=ch: self._colour_fields(ch))
            shade.editingFinished.connect(lambda ch=ch: self._colour_fields(ch))
            unset.toggled.connect(lambda _=False, ch=ch: self._colour_fields(ch))
        # (no head palette / mask / hair-texture check boxes and no note under them: the user, 2026-10-24, "This is not
        # needed"; the flags keep their values, and Reset this part still puts them back)

    def _colour_raw(self, ch, colour_value=None):
        from koctool.model.part_colour_transfer import raw_colour
        ref, kind, colour, shade, unset, chip = self.colour_rows[ch]
        if unset.isChecked():
            return 0xFFFF if self.c.modern else 0xFF
        if colour_value is None:
            try:
                colour_value = int(colour.text() or '0', 16) | (int(shade.text() or '0', 16) << 8)
            except ValueError:
                raise ValueError('Color and shade IDs must each fit one byte (00–FF).')
        return raw_colour(self.c.assets, colour_value)

    def _colour_fields(self, ch):
        if self._loading:
            return
        ref, kind, colour, shade, unset, chip = self.colour_rows[ch]
        try:
            raw = self._colour_raw(ch)
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        if not unset.isChecked():
            try:
                self._show_colour(ch, int(colour.text(), 16) | (int(shade.text(), 16) << 8))
            except ValueError:
                pass
        self._draft(ref, raw)

    def _show_colour(self, ch, value):
        """Channel ``ch``'s swatches (the Part frame's and the Details tab's) showing ``value``."""
        row = getattr(self, 'colour_rows', {}).get(ch)
        for chip in (row[5] if row else None, getattr(self, 'part_chips', {}).get(ch)):
            try:
                if chip is not None:
                    chip.set_value(value)
            except RuntimeError:                    # (a swatch gone with a rebuild)
                pass

    def _chip(self, ch, value, action):
        """A swatch's palette picker (the Part frame's or the Details tab's; Manage Part has only the first)."""
        from koctool.model.part_colour_transfer import palette_kind, raw_colour
        ref = self.c.part_palette(self.cat, self.index, ch)
        if action == 'begin':
            return not self.page.busy
        if action in ('accept', 'restore'):
            row = getattr(self, 'colour_rows', {}).get(ch)
            if row is not None:
                _, _, colour, shade, unset, _ = row
                self._loading = True
                colour.setText(f'{value & 255:02X}')
                shade.setText(f'{value >> 8:02X}')
                unset.setChecked(False)
                self._loading = False
            self._show_colour(ch, value)
            if action == 'restore':
                self.book.reset(ref)
                self._after_change()
            else:
                self._draft(ref, raw_colour(self.c.assets, value))
        elif action == 'preview':
            self.page.preview_palette(self.cat, self.index, ch, palette_kind(self.c.modern, self.cat, ch), value)
        elif action == 'cancel':
            self.page.refresh_preview()

    # ------------------------------------------------------ compatibility
    def _flags_card(self):
        """The part's body-shape compatibility: a box per body shape, named as the game's Body shape list names it
        (its catalogue's category 4), English on hover. Availability is the badge beside the Preview and Details
        tabs (the user, 2026-10-19: "remove the Availability section as this will be the button")."""
        c, cat, index = self.c, self.cat, self.index
        maskref, _ = availability.refs(c, cat, index)
        # (its reset arrow in the title row's right corner, as ATTIRE CHAIN's: the user, 2026-10-24, "Reset button to
        # be in the top right corner like the Attire Chain frame")
        card = self._card('BODY-SHAPE COMPATIBILITY', refs=None if self.protected else (maskref,))
        boxes = QWidget()                           # (one editors' row for the boxes: painted when changed)
        grid = QGridLayout(boxes)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(2)
        mask = self.value(maskref)
        self.bits = {}
        for i, (text, english) in enumerate(availability.shape_labels(c)):
            box = QCheckBox(text)
            box.setToolTip(english)
            box.setChecked(bool(mask & (1 << i)))
            box.setEnabled(not self.protected)
            box.toggled.connect(lambda *_: self._mask_changed())
            grid.addWidget(box, i // self.SHAPE_COLUMNS, i % self.SHAPE_COLUMNS)
            self.bits[i] = box
        from koctool.qt.pages.wrestler_widgets import FieldRow
        card.body.addWidget(self._field(FieldRow('', boxes, label_width=0, extras_width=0, reset=False), (maskref,)))
        if self.HELPER_NOTES:
            card.body.addWidget(label('Body shape selects the fitted geometry, not height or muscular build. Keep at '
                                      'least one shape selected, including for Hidden parts. Linked parts need a shared '
                                      'shape.', 'faint', wrap=True))
        suggested = availability.suggested_mask(c, cat, index)
        # A button as Find Matching Parts is, the frame's width (the user, 2026-10-24, "Buttons are inconsistent. I
        # [want] the left button to be like the right button"), on every part — greyed, the reason on its hover, where
        # there is nothing to suggest ("Where has the button gone ...?").
        # ("Suggested Compatibility", was Suggested Mask: the user, 2026-10-24)
        mask_button = button('Suggested compatibility', 'wand',
                             clicked=lambda _=False: self.set_mask(suggested, draft=True),
                             tooltip='The body shapes this part\'s model is made for, drafted')
        if self.protected:
            mask_button.setEnabled(False)
            mask_button.setToolTip('This part\'s original availability is protected.')
        elif not suggested:
            mask_button.setEnabled(False)
            mask_button.setToolTip('No suggested body shapes are known for this part.')
        card.body.addWidget(mask_button)
        self.mask_button = mask_button
        if self.protected:
            card.body.addWidget(label('Calls 0136–014F: original availability is protected.', 'warning', wrap=True))
        if cat in (0, 15) and self.HELPER_NOTES:
            card.body.addWidget(label('Original available heads allow all 12 known shapes (0FFF).' if c.modern else
                                      'Original available heads allow all 8 known shapes (00FF).', 'faint', wrap=True))

    def mask(self):
        return sum(1 << i for i, box in self.bits.items() if box.isChecked())

    def set_mask(self, value, *, draft=False):
        self._loading = True
        for i, box in self.bits.items():
            box.setChecked(bool(value & (1 << i)))
        self._loading = False
        if draft:
            self._mask_changed()

    def _mask_changed(self):
        if self._loading:
            return
        maskref, _ = availability.refs(self.c, self.cat, self.index)
        self._draft(maskref, self.mask())

    # ------------------------------------------------------------ common
    def _draft(self, ref, value):
        if self._loading:
            return
        self.book.set(ref, value)
        self._after_change()

    def _after_change(self):
        self.refresh_states()
        self.page.changed()
        self.page.details_changed(self.cat, self.index)
        self._validate_timer.start()

    def validate(self):
        if self.cat is None:
            return
        c = self.c
        message = ''
        try:
            mr, _ = availability.refs(c, self.cat, self.index)
            # (none at all is refused, except as the disc has it: a part reset to the game's own)
            if not self.protected and self.row['name'].strip() and not self.value(mr) and self.book.original(mr):
                message = 'Select at least one body shape. Use Hidden to hide the part without clearing compatibility.'
            else:
                pending = self.book.pending()
                if pending:
                    c.edited_many(dict(pending), restore=set(pending.restore))
        except (ValueError, UnicodeError, KeyError, IndexError) as exc:
            message = str(exc)
        if hasattr(self, 'error'):
            self.error.setText(message)
        self.page.details_problem = message

    def defaults(self):
        c, cat, index = self.c, self.cat, self.index
        values = availability.compatibility_defaults(c, cat, index)
        for ref in details.detail_refs(c, cat, index):
            if ref in values:
                self.book.set(ref, values[ref], restore=True, emit=False)
            else:
                self.book.set(ref, self.book.original(ref), restore=True, emit=False)
        self.book.changed.emit()
        self._after_change()
        self.reload()


class ChainDialog(QDialog):
    """Ordered, atomic editor for a garment's complete linked-part chain."""

    def __init__(self, panel):
        super().__init__(panel.page.window)
        self.panel = panel
        self.c = panel.c
        self.values = None
        self.setWindowTitle('Edit Attire Chain')
        self.root = (panel.cat, panel.index)
        self.rows = {str(k): panel.link_rows(k) for k in details.LINK_CATEGORIES}
        code, index = panel.link_values()
        self.rows[str(panel.cat)][panel.index].update(link_category=code, link_index=index)
        try:
            self.chain = details.link_chain(self.rows, *self.root)
        except ValueError:
            self.chain = [self.root]
        self.dependents = {key: self.rows[str(key[0])][key[1]]['link_category'] < -1 for key in self.chain}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 14)
        layout.setSpacing(10)
        layout.addWidget(label('Edit Attire Chain', 'h2'))
        layout.addWidget(label('The selected part stays first. Selecting it in-game follows the chain below.', 'muted',
                               wrap=True))
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Body Part', 'Row ID', 'Texture Set', 'Part', 'Shapes', 'Dependent'])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.currentItemChanged.connect(lambda *_: self.selected())
        layout.addWidget(self.tree, 1)
        bar = QHBoxLayout()
        self.up = button('Move up', 'chevron-up', clicked=lambda: self.move(-1))
        self.down = button('Move down', 'chevron-down', clicked=lambda: self.move(1))
        self.remove_button = button('Remove', 'trash', clicked=self.remove)
        for widget in (self.up, self.down, self.remove_button, button('Recommended order', 'list', clicked=self.recommend),
                       button('Use current outfit', 'shirt', clicked=self.current_outfit)):
            bar.addWidget(widget)
        bar.addStretch(1)
        layout.addLayout(bar)
        edit = QHBoxLayout()
        edit.addWidget(label('Selected link'))
        self.edit_part = QComboBox()
        self.edit_part.setMaxVisibleItems(16)
        edit.addWidget(self.edit_part, 1)
        self.edit_button = button('Update selected', 'check', clicked=self.replace_selected)
        edit.addWidget(self.edit_button)
        layout.addLayout(edit)
        self.dependent = QCheckBox('Selected part is dependent on its garment')
        self.dependent.toggled.connect(self.change_dependency)
        layout.addWidget(self.dependent)
        add = QHBoxLayout()
        add.addWidget(label('Add a linked part'))
        self.category = QComboBox()
        self.category.activated.connect(lambda *_: self.part_choices())
        self.part = QComboBox()
        self.part.setMaxVisibleItems(16)
        add.addWidget(self.category)
        add.addWidget(self.part, 1)
        self.add_button = button('Add', 'plus', clicked=self.add)
        add.addWidget(self.add_button)
        layout.addLayout(add)
        layout.addWidget(button('Find matching parts', 'search', variant='ghost', clicked=self.find_matching))
        layout.addWidget(label('Recommended order: starting part → Chest → Right Elbow → Left Elbow → Right Wrist → Left '
                               'Wrist → Lower Body → Right Knee → Left Knee → Boots. Only included categories are used.',
                               'faint', wrap=True))
        self.message = label('', 'muted', wrap=True)
        layout.addWidget(self.message)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.apply_button = button('Use chain', 'check', variant='primary', clicked=self.apply)
        actions.addWidget(self.apply_button)
        actions.addWidget(button('Cancel', clicked=self.reject))
        layout.addLayout(actions)
        self.resize(820, 640)
        self.refresh()

    def index(self):
        item = self.tree.currentItem()
        return self.tree.indexOfTopLevelItem(item) if item else None

    def refresh(self, selected=0):
        self.tree.clear()
        for cat, index in self.chain:
            row = self.rows[str(cat)][index]
            item = QTreeWidgetItem([details.LINK_CATEGORIES[cat], f'{index:04X}', f"{row['source']:04X}", row['name'],
                                    f"{row['mask']:04X}", 'Yes' if self.dependents[(cat, index)] else 'No'])
            self.tree.addTopLevelItem(item)
        selected = min(selected, len(self.chain) - 1)
        self.tree.setCurrentItem(self.tree.topLevelItem(selected))
        self.categories = [k for k in details.LINK_CATEGORIES if k not in {c for c, _ in self.chain}]
        self.category.clear()
        self.category.addItems([details.LINK_CATEGORIES[k] for k in self.categories])
        self.category.setEnabled(bool(self.categories))
        self.add_button.setEnabled(bool(self.categories))
        self.part_choices()
        self.validate()

    def selected(self):
        index = self.index()
        if index is None or index < 0:
            return
        key = self.chain[index]
        self.dependent.blockSignals(True)
        self.dependent.setChecked(self.dependents[key])
        self.dependent.blockSignals(False)
        self.up.setEnabled(index > 1)
        self.down.setEnabled(0 < index < len(self.chain) - 1)
        self.remove_button.setEnabled(index > 0)
        cat, row = key
        self.edit_part.clear()
        self.edit_part.addItems([f"{i:04X} · {r['source']:04X} · {r['name']}"
                                 for i, r in enumerate(self.rows[str(cat)])])
        self.edit_part.setCurrentIndex(row)
        self.edit_part.setEnabled(index > 0)
        self.edit_button.setEnabled(index > 0)

    def part_choices(self):
        self.part.clear()
        if not self.categories or self.category.currentIndex() < 0:
            self.part.setEnabled(False)
            return
        cat = self.categories[self.category.currentIndex()]
        self.part.setEnabled(True)
        self.part.addItems([f"{i:04X} · {r['source']:04X} · {r['name'] or '(unnamed)'}"
                            for i, r in enumerate(self.rows[str(cat)])])

    def replace_selected(self):
        pos, index = self.index(), self.edit_part.currentIndex()
        if not pos or index < 0:
            return
        old = self.chain[pos]
        key = (old[0], index)
        self.dependents[key] = self.dependents[old]
        self.chain[pos] = key
        self.refresh(pos)

    def add(self):
        if self.category.currentIndex() < 0 or self.part.currentIndex() < 0:
            return
        key = (self.categories[self.category.currentIndex()], self.part.currentIndex())
        self.chain.append(key)
        self.dependents[key] = True
        self.refresh(len(self.chain) - 1)

    def remove(self):
        pos = self.index()
        if pos:
            self.chain.pop(pos)
            self.refresh(pos - 1)

    def move(self, amount):
        pos = self.index()
        if pos is None or pos == 0 or not 1 <= pos + amount < len(self.chain):
            return
        self.chain[pos], self.chain[pos + amount] = self.chain[pos + amount], self.chain[pos]
        self.refresh(pos + amount)

    def recommend(self):
        self.chain = details.recommended_chain_order(self.chain)
        self.refresh()

    def find_matching(self):
        from koctool.model.part_named_chains import matching
        chain = matching(self.rows, self.root)
        if len(chain) < 2:
            self.message.setText('No unambiguous matching garment parts were found. Choose linked parts manually.')
            return
        self.chain = list(chain)
        for key in chain:
            self.dependents.setdefault(key, key != self.root)
        self.refresh()

    def current_outfit(self):
        existing = {c for c, _ in self.chain}
        selection = self.panel.page.selection
        for cat in details.LINK_CATEGORIES:
            index = selection.choices.get(cat) if selection else None
            if cat not in existing and index is not None and 0 <= index < len(self.rows[str(cat)]):
                key = (cat, index)
                self.chain.append(key)
                self.dependents[key] = True
        self.recommend()

    def change_dependency(self, on):
        pos = self.index()
        if pos is not None and pos >= 0:
            self.dependents[self.chain[pos]] = on
            self.refresh(pos)

    def validate(self):
        try:
            values = details.chain_values(self.c, self.rows, self.chain, [self.dependents[k] for k in self.chain])
            pending = dict(self.panel.book.pending())
            pending.update(values)
            self.c.edited_many(pending, restore=set(self.panel.book.restore) & set(pending))
            members = set(self.chain)
            incoming = []
            for cat in details.LINK_CATEGORIES:
                for index, row in enumerate(self.rows[str(cat)]):
                    if (cat, index) not in members and (details.link_target(row['link_category']), row['link_index']) in members:
                        incoming.append(f"{details.LINK_CATEGORIES[cat]} {row['source']:04X}")
            common = 0xFFFF
            for pos, (cat, index) in enumerate(self.chain):
                mr, _ = availability.refs(self.c, cat, index)
                mask = pending.get(mr, self.c.read(mr))
                common &= mask
                item = self.tree.topLevelItem(pos)
                if item:
                    item.setText(4, f'{mask:04X}')
            text = (f'Links are valid. Shared body shapes: {common:04X}. ' if common else
                    'The linked parts have no shared body shape. Review their compatibility or choose a different '
                    'linked part. ')
            text += 'Hidden and game-unlock settings still apply separately to each part.'
            if incoming:
                text += (' Other parts link into this chain: ' + ', '.join(incoming[:8]) +
                         ('…' if len(incoming) > 8 else '') + '. Changes to shared links also affect them.')
            self.message.setText(text)
            set_role(self.message, 'muted')
            self.apply_button.setEnabled(True)
            return values
        except (ValueError, IndexError) as exc:
            self.message.setText(str(exc))
            set_role(self.message, 'error')
            self.apply_button.setEnabled(False)
            return None

    def apply(self):
        values = self.validate()
        if values is None:
            return
        self.values = values
        self.accept()
