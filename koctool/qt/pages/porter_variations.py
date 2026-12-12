"""Manage Part: one target slot in one window, laid out as the Wrestlers editor — its models and texture pictures
replaced from files, and Edit Mode's own Part frame, body-shape compatibility and (chest, lower body) attire chain
(the user, 2026-10-23: "Rename Models/Textures... to "Manage Part" ... Everything in 1 window"). Every change is a
draft of the Porter, written into the project with Apply changes."""
import copy
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QMenu,
                             QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.qt.pages.porter_common import GAME_SHORT, ElidedLabel, PortResult, framed
from koctool.qt.pages.porter_views import ModelPane, build_display
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
from koctool.qt import theme
from koctool.qt.widgets import Card, IconBadge, button, edited_badge, label, set_edited

CHAIN_CATEGORIES = (6, 11)      # (chest and lower body: their attire chain shown too — the user's choice)


# Export Texture's formats (the user, 2026-10-24: "Export PNG to be Export Texture. With ability to export to tm2, png,
# jpeg, bmp etc"): TM2 is the game's file as it is stored (all its pictures); the others the picture shown.
TEXTURE_FORMATS = (('PNG', ('.png',)), ('PS2 texture', ('.tm2',)), ('JPEG', ('.jpg', '.jpeg')), ('Bitmap', ('.bmp',)),
                   ('Targa', ('.tga',)), ('TIFF', ('.tif', '.tiff')), ('WebP', ('.webp',)))


def export_texture(assets, card, path):
    """Write texture ``card`` to ``path`` in the format its extension names."""
    path = Path(path)
    if path.suffix.lower() == '.tm2':
        path.write_bytes(assets.read_file(card['file_id']))
        return
    # (the picture as it is seen, not with the PS2's alpha — 0x80 opaque, saved as it was every picture came out half
    # see-through: the user, 2026-10-24, "png export is not correct. Do not export with the PS2 transparency"; Import
    # halves it back, image_conversion)
    from koctool.ui.texture_display import display_rgba
    image = display_rgba(card['image'], ignore_ps2=True)
    if path.suffix.lower() in ('.jpg', '.jpeg'):
        image = image.convert('RGB')            # (no transparency in JPEG)
    try:
        image.save(path)
    except (OSError, ValueError):               # (a format that will not take this picture's mode)
        image.convert('RGB').save(path)


class ChainRules:
    """Which parts can join a garment's chain (the user, 2026-10-24: "Check these parts to see if they can be part of a
    link. If not, remove them as options"): a named part whose joining leaves every other garment's chain whole —
    part_details.chain_values' own check (no garment's chain may come back to a body part it already passed), made
    once per frame: each part's chain, and for each part the chains that pass through it. Body shapes are no test:
    the hidden parts a garment is made with have none on the disc (アマレスDシルバー's アマレスシルバ, 115 of KOC II's
    406 lower bodies left out by one — "Not every option appears"); ATTIRE CHAIN says when the chain shares none."""

    def __init__(self, rows):
        from koctool.model import part_details as details
        self.rows = rows
        self.upstream = {}                      # part -> the chains (valid on the disc) passing through it
        for cat in details.LINK_CATEGORIES:
            for index in range(len(rows[str(cat)])):
                try:
                    path = details.link_chain(rows, cat, index)
                except ValueError:
                    continue                    # (a chain already broken: chain_values leaves it be)
                for node in path:
                    self.upstream.setdefault(node, []).append(path)

    def whole(self, chain):
        """Whether ``chain`` (in its order) leaves every other garment's chain whole."""
        position = {node: n for n, node in enumerate(chain)}
        for member in chain:
            for path in self.upstream.get(member, ()):
                hit = next(n for n, node in enumerate(path) if node in position)
                before = {cat for cat, _ in path[:hit]}
                if before & {cat for cat, _ in chain[position[path[hit]]:]}:
                    return False
        return True

    def options(self, cat, others, root, keep=None):
        """The parts of body part ``cat`` that can join ``others`` (the chain's other parts, the garment ``root``
        first): their indices; ``keep`` (the part chosen now) always among them."""
        from koctool.model import part_details as details
        found = []
        for index, row in enumerate(self.rows[str(cat)]):
            if index == keep:
                found.append(index)
                continue
            if not row['name'].strip():
                continue
            chain = details.recommended_chain_order([root] + [key for key in others if key != root] + [(cat, index)])
            if self.whole(chain):
                found.append(index)
        return found


def _centred(widget):
    """``widget`` centred in a table cell."""
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.addWidget(widget, 0, Qt.AlignmentFlag.AlignCenter)
    return holder


def _variation_hover(text, number=None, state=None, assets=None):
    from koctool.model.part_variations import variation_hover
    return variation_hover(text, number, state, assets)


class ToastLine(QLabel):
    """A message label never shown: each new message it is given pops up as a toast of ``kind`` over the window in
    front ('error': red) — Manage Part's PART problems (the user, 2026-10-24: "Messages in this corner to appear as
    toasts. Red for messages that are issues"). The same message again is not shown twice in a row."""

    def __init__(self, window, kind='info'):
        super().__init__()
        self.window, self.kind = window, kind
        self.hide()

    def setText(self, text):
        previous = self.text()
        super().setText(text)
        if text and text != previous:
            self.window.toast(text, self.kind)


class PartHost(QObject):
    """What Edit Mode's part frames (edit_mode_details.PartDetailsPanel) ask of their page, for Manage Part: the
    slot's catalogue (the project as the Porter's drafts make it) and this window's own drafts (a DraftBook)."""

    def __init__(self, dialog, assets):
        super().__init__(dialog)
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.qt.pages.catalogue_text import DraftBook, WidthState
        self.dialog = dialog
        self.window = dialog.page.window
        self.catalogue = EditTextCatalogue(assets)
        self.book = DraftBook(self)
        self.book.attach(self.catalogue)
        self.widths = WidthState(self)
        self.busy = False
        self.details_problem = ''

    @property
    def selection(self):
        """The outfit the window's preview wears (ATTIRE CHAIN's Use Current Outfit)."""
        return self.dialog.result['state']

    def preview_trial(self, values):
        """ATTIRE CHAIN's line under its table: the chain it would make, previewed, not drafted (None: as drafted)."""
        self.dialog.preview_trial(values)

    def changed(self):
        self.dialog.drafts_changed()

    def details_changed(self, cat, index):
        self.dialog.drafts_changed()

    def refresh_preview(self):
        self.dialog.drafts_changed()

    def preview_palette(self, cat, index, channel, kind, value):
        self.dialog.preview_colour(cat, channel, value)

    def rename_part(self, cat, index, value, *, quiet=True):
        from koctool.model import text_width
        ref = self.catalogue.part(cat, index)
        message = text_width.validate(self.catalogue, ref, value)
        if message:
            self.window.toast(message, 'warning')
            return False
        self.book.set(ref, value)
        self.changed()
        return True

    def import_from_game(self, cat, index):
        """PART's Import: the part from another KOC game (the window closed first)."""
        self.dialog.import_from_game(cat, index)

    def open_part(self, cat, index):
        # (one window: the chain's other parts are managed from the Porter's target slots)
        name = self.catalogue.assets.category(cat)[index]['name']
        self.window.toast(f'{name}: choose it in the target slots to manage it.', 'info')


def part_frames(host, chains=CHAIN_CATEGORIES):
    """Edit Mode's Part frame, body-shape compatibility and (chest, lower body) attire chain — its own code
    (PartDetailsPanel) — for Manage Part, each in a holder the window places: ``part_holder`` (PART, its default
    colours under Category), ``shapes_holder`` (BODY-SHAPE COMPATIBILITY), ``chain_holder`` (ATTIRE CHAIN)."""
    from koctool.model import part_availability as availability
    from koctool.qt.pages.edit_mode_details import PartDetailsPanel, clear_layout

    def holder():
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(FRAME_GAP)
        return widget, layout

    class PartFrames(PartDetailsPanel):
        # (the default colours as Edit Mode's Details tab laid them out — Channel · Color ID · Shade ID · Swatch ·
        # Locked — in the PART frame under Category: the user, 2026-10-24, "Have the PART frame move into that space
        # with the default colors parts moved into that frame, under Category")
        PART_COLOURS = False
        HELPER_NOTES = False    # (no explanation lines: the user, 2026-10-24, "Remove the helper texts")
        UNSET_CAPTION = 'Locked'    # (the user, 2026-10-24: "Change "Unset" to "Locked"")
        GO_BUTTONS = False          # (no go-to arrows in the chain's table: the user, 2026-10-24, "Remove these
        #                             buttons")
        SHAPE_COLUMNS = 3           # (six rows of boxes, not nine: room for ATTIRE CHAIN above them in the middle)
        EVEN_TITLES = True          # (PART's title in line with ATTIRE CHAIN's beside it: the user, 2026-10-24, "Line
        #                             the PART title up with Attire Chain")
        # (the source row as Edit Mode's: its caption capitalised, Import beside it opening the KOC Porter — the user,
        # 2026-10-24: "I also asked for an Import button which will open up the KOC Porter window")

        def __init__(self, page):
            super().__init__(page)
            self.shapes_holder, self.shapes_layout = holder()
            self.chain_holder, self.chain_layout = holder()
            self.body = self.shapes_layout      # (where a frame goes unless told: _card)
            self.error = ElidedLabel(role='error')

        def _build(self, cat, index):
            for layout in (self.part_layout, self.shapes_layout, self.chain_layout):
                clear_layout(layout)
            self.fields, self.resets = [], []
            self.cat, self.index = cat, index
            c = self.c
            self.row = c.assets.category(cat)[index]
            self.protected = availability.protected(cat, self.row, c.modern)
            self._part_card()
            part = self.part_layout.itemAt(0).widget()
            self._availability_row(part)        # (under Category)
            self._colours_card(part)            # (its rows under Availability)
            part.body.addStretch(1)
            self.body = self.shapes_layout
            self._flags_card()
            # (a chained part's: as tall as its boxes and Suggested Compatibility, ATTIRE CHAIN above taking the rest —
            # the user, 2026-10-24, "Body Shape Compatibility has too much of a gap underneath. Shrink that gap and
            # increase the height of the attire chain"; alone in its column, reaching the window's foot, Suggested
            # Compatibility at its foot)
            card = self.shapes_layout.itemAt(0).widget()
            if not self.chained(cat):
                card.body.insertStretch(card.body.indexOf(self.mask_button), 1)
            if cat in self.chains:
                self.body = self.chain_layout
                self._links_card()
                self.body = self.shapes_layout
            self.chain_holder.setVisible(cat in self.chains)
            self.refresh_states()

        def _availability_row(self, card):
            """Availability under Category (the user, 2026-10-24: "Underneath Category in PART, have the Availability
            option there as Dropdown lists and then the unlock value"): Available / Unlockable / Hidden, then the
            stored value, its reset arrow — Edit Mode's popup's controls; the header's badge says it too."""
            from koctool.qt.pages.promotion_widgets import AvailabilityEditor
            from koctool.qt.pages.wrestler_widgets import FieldRow
            dialog = self.page.dialog
            self.availability_editor = AvailabilityEditor()
            self.availability_row = FieldRow('Availability', self.availability_editor, extras_width=0,
                                             tooltip='Whether this part is in the game’s Edit Mode lists, unlocked by '
                                                     'the game, or hidden; the second list is the stored value. Its '
                                                     'body-shape compatibility is kept either way.')
            # (a user's choice only signals: the window's guard round each, as every Manage Part slot)
            self.availability_editor.edited.connect(dialog.page.guard(dialog.availability_edited))
            self.availability_editor.invalid.connect(dialog.page.guard(dialog.availability_invalid))
            self.availability_row.reset_requested.connect(dialog.page.guard(dialog.reset_availability))
            card.body.addWidget(self.availability_row)
            dialog.fill_availability(self)

        def chained(self, cat):
            """Whether ``cat``'s parts show an ATTIRE CHAIN here."""
            from koctool.model import part_details as details
            return cat in self.chains and cat in details.LINK_CATEGORIES

        # --------------------------------------------------------- the chain
        def _links_card(self):
            """ATTIRE CHAIN with the Edit Attire Chain window's whole editor in it (the user, 2026-10-24: "I want a full
            attire chain function on that page too" — "without the recommended order, as I want that to be a given. No
            helper text too"): the chain's parts in a table (Body Part · Part · Dependent; no lists in it: "No drop down
            list selections in the table"), Add across its foot; a part clicked is shown in the line under it — its body
            part, its part chosen among those that can stand there, Update and the trash can ("When you click on the
            part, the row ... to update with that part and there to be an Update and trash icon button. The table above
            it to have an Add button going across"); the part chosen there previewed at once ("I want this to be able
            to update the model preview"). Find Matching Parts and Use Current Outfit. The chain always in the
            recommended order (the part first, then top to bottom); Update, the trash can, Dependent, Find and the
            outfit draft at once — the chain's links only, the body shapes are their own frame's —; the frame's reset
            arrow puts the disc's chain back."""
            from PyQt6.QtWidgets import QAbstractItemView, QCheckBox, QHeaderView, QSizePolicy, QTableWidget
            from PyQt6.QtWidgets import QTableWidgetItem
            from koctool.model import part_details as details
            from koctool.qt.pages.catalogue_text import display, status_brush
            from koctool.qt.pages.edit_mode_tables import part_caption
            from koctool.qt.widgets import enable_row_hover, tool_button
            cat, index, c = self.cat, self.index, self.c
            if cat not in details.LINK_CATEGORIES:
                return
            rows = {str(k): self.link_rows(k) for k in details.LINK_CATEGORIES}
            root = (cat, index)
            problem = ''
            try:
                chain = details.link_chain(rows, *root)
            except ValueError as exc:
                chain, problem = [root], str(exc)
            self.chain, self.chain_root, self.chain_problem = list(chain), root, problem
            self.chain_dependents = {key: rows[str(key[0])][key[1]]['link_category'] < -1 for key in chain}
            self._refresh_rules(rows)
            adding = getattr(self, 'chain_new', None)
            if adding is not None and adding[1] not in self.chain_addable.get(adding[0], ()):
                adding = next(((k, options[0]) for k, options in self.chain_addable.items()), None)
            self.chain_new = adding
            # (its reset arrow: the disc's links and, KOC II, the chained parts' colour links: chain_values)
            fields = ('link_category', 'link_index') + (('palette_mode',) if c.modern else ())
            card = self._card('ATTIRE CHAIN', refs=tuple(details.ref(c, k, i, f) for k, i in chain for f in fields))
            # (the chain's lines, the part being added, then Add across the last line: the user, 2026-10-24, "Add
            # button to be in the table. It shifts down when a new entry is added")
            table = QTableWidget(len(chain) + (adding is not None) + 1, 3)
            table.setHorizontalHeaderLabels(['Body Part', 'Part', 'Dependent'])
            table.horizontalHeaderItem(2).setToolTip('Worn only with its garment')
            table.verticalHeader().hide()
            table.verticalHeader().setDefaultSectionSize(32)
            table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
            table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
            table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
            table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            table.setShowGrid(False)
            enable_row_hover(table)
            header = table.horizontalHeader()
            header.setHighlightSections(False)
            Mode = QHeaderView.ResizeMode
            for column, (mode, width) in enumerate(((Mode.Fixed, 110), (Mode.Stretch, 0), (Mode.Fixed, 84))):
                header.setSectionResizeMode(column, mode)
                if width:
                    header.resizeSection(column, width)
            # (as tall as the frame leaves it — the frame takes the middle column's room over BODY-SHAPE COMPATIBILITY —,
            # three lines at least)
            table.setMinimumHeight(header.sizeHint().height() + 3 * 32 + 2 * table.frameWidth())
            table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            book, applied = self.book, self.book.catalogue.read
            profile = c.assets.profile
            lines = list(chain) + ([adding] if adding is not None else [])
            for n, key in enumerate(lines):
                k, i = key
                row = rows[str(k)][i]
                new = n >= len(chain)               # (the part being added: not in the chain until Update)
                refs = (details.ref(c, k, i, 'link_category'), details.ref(c, k, i, 'link_index'))
                changed = new or any(ref in book.drafts and book.drafts[ref] != applied(ref) for ref in refs)
                differs = any(book.value(ref) != book.original(ref) for ref in refs)
                brush = status_brush('draft' if changed else 'modified' if differs else '')
                body, body_english = part_caption(profile, k, details.LINK_CATEGORIES[k])  # (the game's words: 胸 …)
                for column, text in enumerate((body, display(row['name']) or '(unnamed)', '')):
                    item = QTableWidgetItem(text)
                    if column == 0 and body_english != body:
                        item.setToolTip(body_english)
                    elif column == 1:
                        item.setToolTip(self._part_tip(row, i))
                    if brush is not None:
                        item.setBackground(brush)
                    table.setItem(n, column, item)
                box = QCheckBox()
                box.setChecked(True if new else self.chain_dependents[key])
                box.setEnabled(not new)
                box.setToolTip('Worn only with its garment')
                if not new:
                    box.toggled.connect(lambda on, key=key: self._chain_dependent(key, on))
                table.setCellWidget(n, 2, _centred(box))
            # Add across the table's last line: a new line in it, shown in the line under the table
            self.chain_add = button('Add', 'plus', clicked=self._chain_start_add,
                                    tooltip='Add a part to the chain: choose it below, then Update')
            self.chain_add.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            # (never greyed: the user, 2026-10-24, "Add button should not be disabled" — with nothing that can join,
            # a click says why)
            cell = QWidget()
            inset = QHBoxLayout(cell)
            inset.setContentsMargins(4, 0, 4, 0)
            inset.addWidget(self.chain_add)
            table.setSpan(len(lines), 0, 1, 3)
            table.setCellWidget(len(lines), 0, cell)
            # (its line as tall as the button and the 6 pixels the table's cells keep round what they hold: not clipped
            # — the user, 2026-10-24, "Avoid clipping on buttons (Add button)")
            table.setRowHeight(len(lines), max(32, self.chain_add.sizeHint().height() + 6))
            table.cellClicked.connect(self._chain_clicked)
            self.chain_table = table
            card.body.addWidget(table, 1)
            # the line for the part clicked: its body part, its part, Update, the trash can
            line = QHBoxLayout()
            line.setSpacing(6)
            self.chain_category = QComboBox()
            self.chain_category.setFixedWidth(110)
            self.chain_category.activated.connect(self._chain_category_chosen)
            self.chain_part = QComboBox()
            self.chain_part.activated.connect(self._chain_part_chosen)
            self.chain_update = button('Update', 'check', clicked=self._chain_update,
                                       tooltip='Put the part chosen here in the chain')
            # (the icon alone, sized so the icon has room: the user, 2026-10-24, "Trash icon to be here, and no
            # background")
            self.chain_trash = tool_button('trash', 'Remove this part from the chain', self._chain_trash)
            self.chain_trash.setProperty('bare', 'true')
            self.chain_trash.setProperty('compact', True)
            self.chain_trash.setFixedSize(26, 26)
            line.addWidget(self.chain_category)
            line.addWidget(self.chain_part, 1)
            line.addWidget(self.chain_update)
            line.addWidget(self.chain_trash)
            card.body.addLayout(line)
            # (a chain the game cannot follow, or parts that share no body shape — named, as the boxes are now, with a
            # link giving them this part's body shapes: _update_chain_warning, _share_shapes)
            self.link_summary = label('', 'error', wrap=True)
            self.link_summary.setTextFormat(Qt.TextFormat.RichText)
            self.link_summary.linkActivated.connect(self._share_link)
            card.body.addWidget(self.link_summary)
            self._update_chain_warning()
            actions = QHBoxLayout()
            actions.setSpacing(6)
            actions.addWidget(button('Find matching parts', 'search', clicked=self.find_matching,
                                     tooltip='The parts made for this garment (by their names), as its chain'), 1)
            actions.addWidget(button('Use current outfit', 'shirt', clicked=self._chain_outfit,
                                     tooltip='The parts the preview wears, added to the chain'), 1)
            card.body.addLayout(actions)
            # (the part clicked before shown again; the part being added, else the garment itself)
            picked = getattr(self, 'chain_picked', None)
            n = len(chain) if adding is not None else chain.index(picked) if picked in chain else 0
            self._chain_show(n)

        def refresh_states(self):
            super().refresh_states()
            self._update_chain_warning()

        def _update_chain_warning(self):
            """ATTIRE CHAIN's warning as the drafts are now — a box ticked since the frame was made included (the user,
            2026-10-24: "make the warning update live and name the parts"): the chain the game cannot follow, or the
            chained parts that share no body shape, by name, and what to tick."""
            summary = getattr(self, 'link_summary', None)
            if summary is None:
                return
            try:
                from html import escape
                problem = getattr(self, 'chain_problem', '')
                text = escape(problem) if problem else self._shape_warning()
                summary.setText(text)
                summary.setVisible(bool(text))
            except RuntimeError:                    # (a frame gone with a rebuild)
                pass

        def _shape_warning(self):
            """'' while the chained parts share a body shape, else which ones do not — each named with its body part
            (a garment's parts often share one name) — and the way out: this part's body shapes given to them (a link:
            _share_shapes, as an edit here does on its own), or what to tick here. Rich text."""
            from html import escape
            from koctool.model import part_details as details
            from koctool.qt.pages.catalogue_text import display
            from koctool.qt.pages.edit_mode_tables import part_caption
            chain = getattr(self, 'chain', [])
            if len(chain) < 2:
                return ''
            masks = {key: self.value(availability.refs(self.c, *key)[0]) for key in chain}
            common = 0xFFFF
            for mask in masks.values():
                common &= mask
            if common:
                return ''
            profile = self.c.assets.profile

            def name(key):
                part = display(self.value(self.c.part(*key))).strip() or '(unnamed)'
                body = part_caption(profile, key[0], details.LINK_CATEGORIES.get(key[0], 'Part'))[0]
                return escape(f'{part} ({body})')

            def joined(items):
                return items[0] if len(items) == 1 else ', '.join(items[:-1]) + ' and ' + items[-1]

            def shape_names(mask):
                bits = getattr(self, 'bits', {}) or {}
                return [bits[b].text() for b in sorted(bits) if mask >> b & 1][:3]
            own_key = (self.cat, self.index)
            own = masks.get(own_key, 0)
            others = [k for k in chain if k != own_key]
            if own:
                apart = [k for k in others if not masks[k] & own] or [k for k in others if masks[k] & own != own]
                one = len(apart) == 1
                if all(not masks[k] for k in apart):
                    what = f'{"has" if one else "have"} no body shape, so {"it" if one else "they"} cannot be worn with'
                else:
                    what = f'{"shares" if one else "share"} no body shape with'
                shapes = escape(joined(shape_names(own) or ['Its Body Shapes']))
                return (f'{joined([name(k) for k in apart])} {what} {name(own_key)}. '
                        f'<a href="share">Give {"It" if one else "Them"} {shapes}</a>')
            shaped = [k for k in others if masks[k]]
            if shaped:
                shared = 0xFFFF
                for key in shaped:
                    shared &= masks[key]
                shapes = shape_names(shared) or shape_names(masks[shaped[0]]) or ['a body shape']
                return (f'{name(own_key)} has no body shape: tick {escape(joined(shapes))} here, as '
                        f'{joined([name(k) for k in shaped])} {"has" if len(shaped) == 1 else "have"} — the chained '
                        f'parts take the body shapes ticked here.')
            return (f'{joined([name(k) for k in chain])} have no body shape: tick one here — the chained parts take '
                    f'it too.')

        def _share_shapes(self, chain=None):
            """The chained parts given this part's body shapes they lack, drafted (the user, 2026-10-25: "To avoid this
            message, can the other linked parts have their compatibility updated accordingly"): after an edit here —
            a body shape ticked, the chain changed — or the warning's link, never on opening the window. No shape a
            part has is taken away, and a part hidden by its empty compatibility alone stays hidden: its availability
            set to Hidden, as part_availability.compatibility_repairs keeps it. True when something was drafted."""
            own_key = (self.cat, self.index)
            own = self.value(availability.refs(self.c, *own_key)[0])
            if not own:
                return False
            drafted = False
            for key in (self.chain if chain is None else chain):
                if key == own_key:
                    continue
                maskref, flagref = availability.refs(self.c, *key)
                mask, flag = self.value(maskref), self.value(flagref)
                if mask & own == own:
                    continue
                if availability.state(mask, flag, self.c.modern) == 0 and \
                        availability.state(mask | own, flag, self.c.modern) != 0:
                    self.book.set(flagref, availability.hidden_flag(self.c.modern), restore=False, emit=False)
                self.book.set(maskref, mask | own, restore=False, emit=False)
                drafted = True
            return drafted

        def _share_link(self, _href):
            """The warning's Give Them …: this part's body shapes to the chained parts."""
            if self._share_shapes():
                self.book.changed.emit()
                self._after_change()
                self.reload()

        def _mask_changed(self):
            """A body shape ticked or unticked here: drafted, and the chained parts given the shapes they lack."""
            super()._mask_changed()
            if not self._loading and len(getattr(self, 'chain', [])) > 1 and self._share_shapes():
                self.book.changed.emit()
                self._after_change()

        def _refresh_rules(self, rows=None):
            """The chain's rules and the body parts with a part that can join it, only those parts (ChainRules), from
            the drafts as they are now: a body shape ticked since the frame was made counts (the user, 2026-10-24,
            "Why do I get the message in image 1???" — Add went by the shapes the frame was made with)."""
            from koctool.model import part_details as details
            if rows is None:
                rows = {str(k): self.link_rows(k) for k in details.LINK_CATEGORIES}
            self.chain_rows, self.chain_rules = rows, ChainRules(rows)
            chained = {key[0] for key in self.chain}
            self.chain_addable = {}
            for k in details.LINK_CATEGORIES:
                if k not in chained:
                    options = self.chain_rules.options(k, self.chain, self.chain_root)
                    if options:
                        self.chain_addable[k] = options

        def _part_tip(self, row, index):
            from koctool.model.caption_english import describe
            from koctool.qt.pages.catalogue_text import display
            english = describe(display(row['name']).strip())
            return '\n'.join(bit for bit in (english, f'Row {index:04X} · texture set {row["source"]:04X}') if bit)

        def _fill_parts(self, combo, rows, options):
            """``combo`` listing the parts ``options`` of ``rows`` by name (their row in the item data)."""
            from koctool.qt.pages.catalogue_text import display
            combo.clear()
            for i in options:
                combo.addItem(display(rows[i]['name']) or '(unnamed)', i)
                combo.setItemData(combo.count() - 1, self._part_tip(rows[i], i), Qt.ItemDataRole.ToolTipRole)

        def _chain_line(self):
            """The table's line shown under it: (its position, (body part, part) as in the chain or being added, whether
            it is being added)."""
            n = self.chain_shown
            if n >= len(self.chain):
                return n, self.chain_new, True
            return n, self.chain[n], False

        def _chain_show(self, n):
            """The table's line ``n`` in the line under it: a chained part (its body part fixed, its part among those
            that can stand there; the garment itself fixed, no trash can) or the part being added (its body part too
            among those that can join)."""
            from koctool.model import part_details as details
            from koctool.qt.pages.edit_mode_tables import part_caption
            self.chain_shown = n
            n, (k, i), adding = self._chain_line()
            if adding:
                self._refresh_rules()               # (the body shapes as drafted now: the parts that can join)
            if not adding:
                self.chain_picked = (k, i)
            self.chain_table.selectRow(n)
            profile = self.c.assets.profile
            self.chain_category.clear()
            bodies = [b for b in details.LINK_CATEGORIES if b in self.chain_addable or b == k] if adding else (k,)
            for body_part in bodies:
                body, body_english = part_caption(profile, body_part, details.LINK_CATEGORIES[body_part])
                self.chain_category.addItem(body, body_part)
                self.chain_category.setItemData(self.chain_category.count() - 1, body_english,
                                                Qt.ItemDataRole.ToolTipRole)
            self.chain_category.setCurrentIndex(max(0, self.chain_category.findData(k)))
            self.chain_category.setEnabled(adding)
            self._chain_parts(k, i)
            garment = not adding and n == 0
            self.chain_part.setEnabled(not garment)
            self.chain_trash.setEnabled(not garment)
            self._chain_choice_changed()

        def _chain_parts(self, k, i):
            n, _, adding = self._chain_line()
            others = [key for key in self.chain if key != (None if adding else self.chain[n])]
            # (the part shown kept among them: a body shape changed since it was chosen)
            options = self.chain_rules.options(k, others, self.chain_root, keep=i)
            if n == 0 and not adding:
                options = [i]                       # (the garment itself)
            self._fill_parts(self.chain_part, self.chain_rows[str(k)], options)
            self.chain_part.setCurrentIndex(max(0, self.chain_part.findData(i)))

        def _chain_clicked(self, row, column):
            if row >= len(self.chain) + (self.chain_new is not None):
                return                              # (Add's line)
            if row != self.chain_shown:
                if self.chain_new is not None and row < len(self.chain):
                    self.chain_new = None           # (the part being added left: it goes)
                    self.chain_picked = self.chain[row]
                    self.page.preview_trial(None)
                    self.reload()
                    return
                self._chain_show(row)

        def _chain_category_chosen(self, *_):
            """The part being added: another body part, its first part that can join."""
            k = self.chain_category.currentData()
            self._refresh_rules()
            options = self.chain_addable.get(k, [])
            if k is None or not options:
                return
            self._chain_parts(k, options[0])
            self._chain_part_chosen()

        def _chain_part_chosen(self, *_):
            n, _, adding = self._chain_line()
            if adding:
                self.chain_new = (self.chain_category.currentData(), self.chain_part.currentData())
                item = self.chain_table.item(n, 1)
                if item is not None:
                    item.setText(self.chain_part.currentText())
                    item.setToolTip(self.chain_part.currentData(Qt.ItemDataRole.ToolTipRole) or '')
                body = self.chain_table.item(n, 0)
                if body is not None:
                    body.setText(self.chain_category.currentText())
            self._chain_choice_changed()

        def _chain_proposed(self):
            """(the chain as the line under the table would make it, its Dependent) — None when it would be as it is."""
            n, key, adding = self._chain_line()
            choice = (self.chain_category.currentData(), self.chain_part.currentData())
            if None in choice or (not adding and choice == key):
                return None
            chain, dependents = list(self.chain), dict(self.chain_dependents)
            if adding:
                chain.append(choice)
                dependents[choice] = True
            else:
                chain[n] = choice
                dependents[choice] = dependents.get(key, True)
            return chain, dependents

        def _chain_choice_changed(self):
            """Update on when the line under the table would change the chain; the preview showing what it would make
            ("I want this to be able to update the model preview")."""
            proposed = self._chain_proposed()
            self.chain_update.setEnabled(proposed is not None)
            self.page.preview_trial(self._chain_values(*proposed) if proposed else None)

        def _chain_update(self):
            proposed = self._chain_proposed()
            if proposed is None:
                return
            choice = (self.chain_category.currentData(), self.chain_part.currentData())
            adding, self.chain_new = self.chain_new, None       # (added: no longer being added, as it is rebuilt)
            if not self._set_chain(*proposed, picked=choice):
                self.chain_new = adding

        def _chain_trash(self):
            n, key, adding = self._chain_line()
            if adding:                              # (the part being added: not added)
                self.chain_new = None
                self.page.preview_trial(None)
                self.reload()
            elif 0 < n < len(self.chain):
                chain = list(self.chain)
                chain.pop(n)
                self._set_chain(chain, self.chain_dependents, picked=chain[n - 1])

        def _chain_start_add(self):
            if self.chain_new is not None:          # (a part being added already: its line shown again)
                self._chain_show(len(self.chain))
                return
            self._refresh_rules()                   # (the body shapes as drafted now)
            k, options = next(iter(self.chain_addable.items()), (None, []))
            if k is None:
                self.page.window.toast(self._nothing_to_add(), 'info')
                return
            self.chain_new = (k, options[0])
            self.reload()

        def _nothing_to_add(self):
            """Why no part can join the chain (Add clicked with nothing to offer: every body part chained, or each
            part left would share no body shape with the chain or break another garment's chain)."""
            from koctool.model import part_details as details
            chained = {key[0] for key in self.chain}
            if all(k in chained for k in details.LINK_CATEGORIES):
                return 'Every body part that can be chained is in the chain already.'
            return 'No other part can join this chain: each is in a garment\'s chain that joining would break.'

        def _chain_dependent(self, key, on):
            dependents = dict(self.chain_dependents)
            dependents[key] = on
            self._set_chain(self.chain, dependents, picked=key)

        def _chain_outfit(self):
            """The parts the preview wears (body parts not in the chain yet), added, dependent on the garment."""
            from koctool.model import part_details as details
            selection = getattr(self.page, 'selection', None)
            choices = getattr(selection, 'choices', {}) or {}
            self._refresh_rules()                   # (the body shapes as drafted now)
            chain, dependents = list(self.chain), dict(self.chain_dependents)
            root = (self.cat, self.index)
            for k in details.LINK_CATEGORIES:
                i = choices.get(k)
                # (only parts that can join it: ChainRules, as the line under the table offers)
                if k not in {key[0] for key in chain} and i is not None and \
                        i in self.chain_rules.options(k, chain, root):
                    chain.append((k, i))
                    dependents[(k, i)] = True
            if len(chain) == len(self.chain):
                self.page.window.toast('The preview wears no other chained body part.', 'info')
                return
            self.chain_new = None
            self._set_chain(chain, dependents)

        def find_matching(self):
            """The garment's own parts (by their names) as its chain, drafted."""
            from koctool.model import part_details as details
            from koctool.model.part_named_chains import matching
            rows = {str(k): self.link_rows(k) for k in details.LINK_CATEGORIES}
            root = (self.cat, self.index)
            chain = list(matching(rows, root))
            if len(chain) < 2:
                self.page.window.toast('No unambiguous matching garment parts were found.', 'warning')
                return
            self.chain_new = None
            # (this part's body shapes given to the parts found as well, as every chain edit gives them — the user,
            # 2026-10-25: "Yes, make Find Matching Parts share them too"; this part's own compatibility unchanged:
            # "Find Matching Parts button should not change the Body Shape Compatibility", 2026-10-24)
            if self._set_chain(chain, self.chain_dependents):
                self.page.window.toast(f'Attire chain found: {len(chain)} parts. Apply to keep it.', 'success')

        def _chain_values(self, chain, dependents):
            """The links ``chain`` (the part first) takes in the recommended order, or None where it cannot be made
            (its reason in ``chain_error``)."""
            from koctool.model import part_details as details
            rows = {str(k): self.link_rows(k) for k in details.LINK_CATEGORIES}
            root = (self.cat, self.index)
            chain = details.recommended_chain_order([root] + [key for key in chain if key != root])
            self.chain_error = ''
            try:
                values = details.chain_values(self.c, rows, chain, [dependents.get(key, key != root) for key in chain])
            except (ValueError, IndexError) as exc:
                self.chain_error = str(exc)
                return None
            # (the links and, KOC II, the chained parts' colours the garment's — "Parts in the attire chain should be
            # linked to the color" —; a part taken out its own colours again; body shapes: _set_chain, _share_shapes)
            links = {details.ref(self.c, k, i, field) for k, i in chain
                     for field in ('link_category', 'link_index', 'palette_mode')}
            values = {ref: value for ref, value in values.items() if ref in links}
            values.update(details.chain_colour_restore(self.c, self.chain, chain, self.book.original))
            return values

        def _set_chain(self, chain, dependents, picked=None, share=True):
            """``chain`` drafted in the recommended order: its links and, with ``share``, this part's body shapes for
            the parts that lack them (``picked``: the part shown under the table after)."""
            values = self._chain_values(chain, dependents)
            if values is None:
                self.page.window.toast(f'The attire chain cannot be made: {self.chain_error}', 'error')
                return False
            for ref, value in values.items():
                self.book.set(ref, value, emit=False)
            if share:
                self._share_shapes(chain)           # (the parts chained now given this part's body shapes)
            if picked is not None:
                self.chain_picked = picked
            self.page.preview_trial(None)
            self.book.changed.emit()
            self._after_change()
            self.reload()
            return True
    frames = PartFrames(host)
    frames.chains = chains
    return frames


class VariationsDialog(QDialog):
    """Manage Part (the PORT frame's Manage Part button)."""

    def __init__(self, tab, assets, result, page=None):
        """``page``: what runs its jobs, reads the disc's part and takes its Apply — the KOC Porter (``tab.page``), or
        Edit Mode Parts' host (edit_mode_manage.ManageHost: its own Manage Part button)."""
        super().__init__(tab)
        from koctool.model.part_variations import variations
        from koctool.model.wrestler_import import snapshot
        self.tab, self.page, self.assets, self.result = tab, page or tab.page, assets, result
        # (the parts whose attire chain is shown: chest and lower body from the Porter, every chained part from Edit
        # Mode, whose Details tab showed them all)
        self.chains = getattr(self.page, 'chain_categories', CHAIN_CATEGORIES)
        state = result['state']
        self.cat, self.index = state.active, state.choices.get(state.active)
        self.candidate = snapshot(assets)
        self.pending = {}                   # file number -> the file chosen
        self.file_changes = {}              # archive index -> its replacement (the files chosen, converted)
        self.texture_changes = {}           # (texture file, picture) -> the file chosen for that picture
        self.cards = []
        self.busy = False
        self.job = None
        self.replacement = None             # (assets, state) the Replacement was last drawn from
        self._trial = None                  # (ATTIRE CHAIN's links tried in the line under its table: previewed only)
        self.rows = variations(assets, result, named=True)
        self.host = PartHost(self, assets)
        self._set_shown = self._set_value()
        self._drafts_timer = QTimer(self)
        self._drafts_timer.setSingleShot(True)
        self._drafts_timer.setInterval(150)
        self._drafts_timer.timeout.connect(self.page.guard(self._drafts_now))
        self.setWindowTitle('Manage Part')
        # As large as the screen allows, up to 1840 × 1000 (it was 1600 × 960): room for larger previews and a wider
        # variations list (the user, 2026-10-24: "Increase the model preview frame size, model variation frame size")
        screen = (self.page.window.screen() or QApplication.primaryScreen()).availableGeometry()
        self.resize(max(1200, min(1840, screen.width() - 60)), max(800, min(1000, screen.height() - 40)))
        # The Wrestlers editor's insets (EditorPage's margins, its detail column's spacing, frames FRAME_PADDING and
        # FRAME_GAP apart); the window's title as the page's ("Same size as KOC Porter text"), no paragraph under it.
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 16)
        layout.setSpacing(8)
        self.title = QLabel('Manage Part')
        self.title.setObjectName('PageTitle')
        # Apply Changes above the frames, at the title's right, where the editors have it (the user, 2026-10-24:
        # "Apply Changes to be above the frame"); it leaves the window open
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.title)
        top.addStretch(1)
        self.apply_button = button('Apply Changes', 'check', variant='primary', clicked=self.page.guard(self.apply),
                                   tooltip='Apply this part\'s changes to the project (saved with Save Project); the '
                                           'window stays open')
        self.apply_button.setEnabled(False)
        # (Edited just left of it: yellow with changes not applied, green once applied — "All "Edited" pill badges to be
        # to the left of the Apply Changes buttons. Also when saved, anything edited the Edited pill badge to turn
        # green")
        self.edited_badge = edited_badge()
        top.addWidget(self.edited_badge)
        top.addWidget(self.apply_button)
        layout.addLayout(top)
        layout.addWidget(self._build_header())

        # Three columns one width (the user, 2026-10-24: "Move PART frame above the Model Variation frame. Try to make the
        # left, middle, and right frames all the same width", "Make preview frame smaller"): PART over MODEL VARIATIONS
        # (down to the foot); (a chained part) ATTIRE CHAIN over BODY-SHAPE COMPATIBILITY; the preview and the files.
        middle = QHBoxLayout()
        middle.setSpacing(FRAME_GAP)
        variations_card = Card(padding=FRAME_PADDING, spacing=8)
        variations_card.add(label('MODEL VARIATIONS', 'section'))
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(('Model Variation', 'Replacement'))
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        # (the game's names are longer than "Shape 00 / Body 00 / S": the Replacement column only as wide as it needs)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setToolTip('Choose a variation to preview and replace it. OBJ / FBX: edit an exported KOC template, '
                             'keeping its model parts, vertices and materials.' +
                             (' Body models are shared by parts using the same body shape.'
                              if self.cat in range(6, 15) else ''))
        self._fill_tree()
        # (signals to methods, never lambdas: widgets._ColumnFitter says why)
        self.tree.currentItemChanged.connect(self._variation_changed)
        variations_card.add(self.tree)
        variations_card.body.setStretchFactor(self.tree, 1)
        self.details = part_frames(self.host, self.chains)
        self.details.setParent(self)
        self.details.hide()

        def column():
            widget = QWidget()
            # (the three one width whatever they hold, never under what their frames need: Ignored, a minimum)
            widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            widget.setMinimumWidth(480)
            lines = QVBoxLayout(widget)
            lines.setContentsMargins(0, 0, 0, 0)
            lines.setSpacing(FRAME_GAP)
            middle.addWidget(widget, 1)
            return widget, lines
        # PART (its default colours under Category) over MODEL VARIATIONS, down to the foot
        self.part_column, lines = column()
        lines.addWidget(self.details.part_holder)
        lines.addWidget(variations_card, 1)
        # (a chained part's) ATTIRE CHAIN over BODY-SHAPE COMPATIBILITY (the user, 2026-10-24, "Move the attire chain to
        # the middle above part compatibility")
        self.frames_column, lines = column()
        chained = self.details.chained(self.cat)
        lines.addWidget(self.details.chain_holder, 1 if chained else 0)
        lines.addWidget(self.details.shapes_holder, 0 if chained else 1)
        # (no REPLACEMENT label — the user, 2026-10-24, "Remove the REPLACEMENT label" —, the texture picture under the
        # model instead of a switch: "have the texture preview there underneath instead of a button switcher")
        self.panes = {'Replacement': ModelPane('REPLACEMENT', colours=False, files=True, textures_below=True)}
        self.preview_frames = {side: framed(pane) for side, pane in self.panes.items()}
        self.preview_column, lines = column()
        lines.addWidget(self.preview_frames['Replacement'], 1)
        # A replaced picture's reset arrow in the texture preview's top-right corner (the user, 2026-10-24: "have a
        # reset button in the top right corner of the texture preview for a changed texture")
        from koctool.qt.pages.wrestler_widgets import reset_button
        image = self.panes['Replacement'].image
        self.texture_reset = reset_button(self.page.guard(self.reset_texture),
                                          'Put this texture picture back as it was (the disc\'s, or the project\'s)')
        self.texture_reset.setParent(image)
        self.texture_reset.hide()
        image.installEventFilter(self)
        # The files under the preview in two lines of even halves (a third of the window is too narrow for one line;
        # Qt's grid shares spanned columns unevenly): Replace Model… and Export Model… a half each; the picture list
        # under Replace Model…, as wide; Import
        # Texture… and Export Texture… a quarter each (the user, 2026-10-24: "Replace Model and Export Model buttons to
        # be same size, Drop Down under the Replace Model to be same size as Replace Model button. Texture buttons to the
        # right to be the same size too. Clean look"); Reset Variation is in More….
        files = Card(padding=FRAME_PADDING, spacing=6)
        self.buttons = []
        self.picture = QComboBox()
        self.picture.setToolTip('The texture picture Import Texture… replaces and Export Texture… saves')
        self.picture.activated.connect(self._picture_chosen)
        self.panes['Replacement'].strip.currentRowChanged.connect(self._strip_row)
        made = {}
        for text, icon, slot in (('Replace Model…', 'upload', self.replace_model),
                                 ('Export Model…', 'download', self.export_model),
                                 ('Import Texture…', 'upload', self.replace_texture),
                                 ('Export Texture…', 'download', self.export_texture)):
            widget = button(text, icon, clicked=self.page.guard(slot))
            widget.setProperty('tight', 'true')     # (a quarter holds the label whole: theme)
            theme.repolish(widget)
            made[text] = widget
            self.buttons.append(widget)

        def halves(left, right):
            """Two halves of one width (whatever their contents ask: Ignored)."""
            line = QHBoxLayout()
            line.setSpacing(6)
            for part in (left, right):
                if isinstance(part, QWidget):
                    part.setSizePolicy(QSizePolicy.Policy.Ignored, part.sizePolicy().verticalPolicy())
                    line.addWidget(part, 1)
                else:
                    line.addLayout(part, 1)
            return line
        files.add(halves(made['Replace Model…'], made['Export Model…']))
        files.add(halves(self.picture, halves(made['Import Texture…'], made['Export Texture…'])))
        if self.assets.profile == 'SLPM_656.02' and (self.cat == 0 or 6 <= self.cat <= 17):
            title = 'Generate head palette…' if self.cat in (0, 15) else 'Generate clothing palette…'
            generate = button(title, 'image', clicked=self.page.guard(self.generate_palette))
            files.add(generate)
            self.buttons.append(generate)
        self.files_card = files
        lines.addWidget(files)
        layout.addLayout(middle, 1)
        self.details.load(self.cat, self.index)

        # (no Apply / Cancel row: Apply Changes is in the header, closing asks about what is not applied — the user,
        # 2026-10-24, "Apply Changes button to be at the top and ensure it doesn't close the window. Remove the Cancel
        # button. When a window is closed with unsaved changes, have the unsaved changes prompt apear"; and no message
        # line under the frames: every message a toast over the window, red for a problem — "Messages in this corner to
        # appear as toasts. Red for messages that are issues")
        self.details.error.hide()
        self.details.error = ToastLine(self.page.window, 'error')     # (PART's problems: Edit Mode keeps its line)
        self._applied = self._opened = self._state()       # (what Apply Changes last applied: nothing yet)
        self._applied_files = {}
        self._built = True
        self.set_busy(False)
        if self.rows:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    # ------------------------------------------------------------- applying
    def _state(self):
        """What this window would apply now (its fields' drafts, the files chosen)."""
        values = self.host.book.pending()
        return (frozenset(values.items()), frozenset(getattr(values, 'restore', ())),
                frozenset((n, str(p)) for n, p in self.pending.items()))

    def unapplied(self):
        """Whether there is something here Apply Changes has not applied."""
        return self._state() != getattr(self, '_applied', None)

    def keyPressEvent(self, event):
        """Enter in a box finishes it and nothing else — no button pressed, the window stays (the user, 2026-10-24:
        "Pressing enter after entering a name causes the More button to expand"); on a button it presses it."""
        from PyQt6.QtWidgets import QAbstractButton
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and \
                not isinstance(QApplication.focusWidget(), QAbstractButton):
            event.accept()
            return
        super().keyPressEvent(event)

    def import_from_game(self, cat, index):
        """PART's Import: Import from Another Game over this window, which stays open (the user, 2026-10-24: "I
        don't want the Manage Part window to close. This should open on top of it"), this part at its right. What it
        imports comes here, not applied — the files (named in MODEL VARIATIONS and tinted), the name and default
        colours (drafted in PART) — and Apply Changes applies them with the rest."""
        result = getattr(self, 'replacement_result', None)
        if self.busy or result is None:
            self.say('Wait for the preview, then Import.', 'error')
            return
        from types import SimpleNamespace
        from koctool.model.wrestler_import import snapshot
        from koctool.qt.pages.edit_mode_dialogs import ImportGameDialog
        target = snapshot(self.candidate)
        from koctool.model import part_availability
        from koctool.qt.pages.edit_mode_dialogs import part_match
        # (the source parts listed: those of this part's body-shape compatibility and attire chain as drafted here —
        # the preview's assets carry the drafts — not as the project had them when the window opened: "The correct
        # parts don't load up when you press Import", 2026-10-25)
        match = None
        if self.replacement is not None:
            try:
                match = part_match(self.replacement[0], self.cat, self.index)
            except (IndexError, KeyError, TypeError, ValueError):
                match = None
        try:
            mask = self.host.book.value(part_availability.refs(self.host.catalogue, self.cat, self.index)[0])
        except (IndexError, KeyError, TypeError, ValueError):
            mask = None
        dialog = ImportGameDialog(SimpleNamespace(window=self, session=self.page.session, toast=self.page.window.toast),
                                  target, result, mask=mask, match=match)
        try:
            accepted = bool(dialog.exec()) and dialog.result is not None
            source, source_result, options = dialog.assets, dialog.result, dialog.proposal_options
        finally:
            dialog.deleteLater()
        if not accepted:
            return
        self.set_busy(True)

        def work(context):
            from koctool.model.edit_transfer import prepare_import
            return prepare_import(target, result, source, source_result, models=options['models'],
                                  textures=options['textures'], name=options['names'], colours=options['colours'])

        def done(proposal):
            self.set_busy(False)
            self._take_import(proposal, source)

        def failed(exc):
            self.set_busy(False, str(exc), 'error')
        self.page.run(work, done, failed, owners=(self.assets, target))

    def _take_import(self, proposal, source):
        """An import's files and fields as this window's own drafts (as Import Texture… and PART's boxes make them)."""
        from koctool.qt.pages.porter_common import GAME_SHORT
        label_text = f'{GAME_SHORT.get(source.profile, "")} · {source.archive}'.strip(' ·')
        for number in proposal.numbers:
            self.file_changes[number - 1] = proposal.changes[number - 1]
            self.pending[number] = label_text
            for card in self.cards:
                if card.get('file_id') == number:
                    self.texture_changes[(number, card['picture'])] = label_text
        book = self.host.book
        for ref, value in {**proposal.colours, **proposal.names, **proposal.head_flags}.items():
            book.set(ref, value, emit=False)
        book.changed.emit()
        self.candidate = self._candidate()
        self._fill_tree(keep=True)
        self.details.reload()
        self._refresh_marks()
        parts = [f'{len(proposal.numbers)} file(s)' if proposal.numbers else '',
                 'the name' if proposal.names else '', 'the default colors' if proposal.colours else '']
        self.say('Imported ' + ', '.join(p for p in parts if p) + ' — not applied yet (Apply Changes).', 'success')
        self.select()

    def reject(self):
        """Closing (the window's ×, Esc) with changes not applied asks first: Apply Changes, Don't Apply or Cancel,
        as closing a project asks."""
        if self.unapplied() and not getattr(self, '_closing', False):
            name = self.host.book.value(self.host.catalogue.part(self.cat, self.index))
            choice = self.page.window.ask('Unsaved Changes', f'Apply the changes to “{name}” before closing?',
                                          ('Apply Changes', "Don't Apply", 'Cancel'), parent=self)
            if choice == 2:
                return
            if choice == 0 and not self.apply():
                return                          # (not applied — why, on the status line: the window stays)
        self._closing = True
        super().reject()

    def _variation_changed(self, *_):
        self.page.guard(self.select)()

    def _picture_chosen(self, index):
        self.page.guard(self.panes['Replacement'].strip.setCurrentRow)(index)

    def _strip_row(self, row):
        if row >= 0:
            self.picture.setCurrentIndex(row)
        self._show_texture_reset()

    def eventFilter(self, obj, event):
        if obj is self.panes['Replacement'].image and event.type() == QEvent.Type.Resize:
            self._place_texture_reset()
        return super().eventFilter(obj, event)

    def _place_texture_reset(self):
        image, button_ = self.panes['Replacement'].image, self.texture_reset
        button_.move(image.width() - button_.width() - 8, 8)
        button_.raise_()

    def _card_changed(self, card):
        return card is not None and (card.get('file_id'), card.get('picture')) in self.texture_changes

    def _show_texture_reset(self):
        """The arrow on the texture shown when that picture was replaced here."""
        row = self.panes['Replacement'].strip.currentRow()
        card = self.cards[row] if 0 <= row < len(self.cards) else None
        self.texture_reset.setVisible(self._card_changed(card) and not self.busy)
        self._place_texture_reset()

    def _mark_files(self):
        """What was replaced here, tinted as a changed row (the user, 2026-10-24: "Ensure changed textures etc are
        highlighted"): the pictures' thumbnails and their entries in the picture list, the variations whose model was
        replaced."""
        from PyQt6.QtGui import QBrush, QColor
        t = theme.tokens()
        tints = {'changed': QBrush(QColor(t.changed)), 'applied': QBrush(QColor(t.applied))}
        # (yellow: replaced here, not applied yet; green: a file the project has replaced — applied here or before)
        replaced = self.assets.replacements
        states = {}
        for row, card in enumerate(self.cards):
            if self._card_changed(card):
                states[row] = 'changed'
            elif card.get('file_id') is not None and card['file_id'] - 1 in replaced:
                states[row] = 'applied'
        self.panes['Replacement'].strip.mark(states)
        for row in range(self.picture.count()):
            self.picture.setItemData(row, tints.get(states.get(row)), Qt.ItemDataRole.BackgroundRole)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            number = self.rows[item.data(0, Qt.ItemDataRole.UserRole)][0]
            state = 'changed' if number in self.pending else 'applied' if number - 1 in replaced else ''
            for column in range(self.tree.columnCount()):
                item.setBackground(column, tints.get(state, QBrush()))
        self._show_texture_reset()

    # ---------------------------------------------------------------- header
    def _build_header(self):
        """The Wrestlers page's header bar: icon · the part's name over what it is · Edited · More…."""
        from koctool.qt.pages.porter import PorterPage
        from koctool.qt.pages.porter_parts import LEGACY_CATEGORIES, MODERN_CATEGORIES
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(IconBadge('shirt', None, 42))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.name_label = label('', 'h2')
        self.subtitle = label('', 'muted')
        titles.addWidget(self.name_label)
        titles.addWidget(self.subtitle)
        row.addLayout(titles, 1)
        # The part's availability, as Edit Mode's badge (the user, 2026-10-24, "Manage Part to also manage the
        # availability status"; "Keep the Availability badges"): its state only, not a button ("The availability
        # badge on Manage Parts to be non clickable") — PART's Availability row changes it
        from koctool.qt.widgets import availability_badge
        self.availability_button = availability_badge()
        row.addWidget(self.availability_button)
        # (the Edited badge is in the title row, left of Apply Changes)
        self.more = button('More…', tooltip='More actions')
        self.more_menu = QMenu(self.more)
        self.action_reset_variation = self.more_menu.addAction('Reset variation', self.page.guard(self.reset_model))
        self.action_reset_files = self.more_menu.addAction('Reset all model and texture files',
                                                           self.page.guard(self.reset_files))
        # (no Default compatibility here: the user, 2026-10-24, "I don't want this in the More menu")
        # (no Edit attire chain… here: the ATTIRE CHAIN frame's button opens it; the user, 2026-10-24, "Remove Edit
        # chain from here")
        self.more_menu.addSeparator()
        self.action_reset_part = self.more_menu.addAction('Reset this part to game defaults',
                                                          self.page.guard(self.reset_part))
        self.more.setMenu(self.more_menu)
        self.more_menu.aboutToShow.connect(self.page.guard(self._update_actions))
        row.addWidget(self.more)
        card.body.addLayout(row)
        card.setFixedHeight(PorterPage.header_height())
        names = {**dict(MODERN_CATEGORIES), **dict(LEGACY_CATEGORIES)}
        part = self.assets.category(self.cat)[self.index]
        from koctool.qt.pages.edit_mode_tables import part_caption
        kind, english = part_caption(self.assets.profile, self.cat, names.get(self.cat, 'Part'))   # (the game's: 胸 …)
        self.subtitle.setText(f'{kind} · Part ID {part["source"] & 0xFFFF:04X} · '
                              f'{GAME_SHORT.get(self.assets.profile, "")}')
        self.subtitle.setToolTip(english if english != kind else '')
        self.header_card = card
        self._refresh_name()
        return card

    def _refresh_name(self):
        from koctool.qt.pages.porter_common import hover
        name = self.host.book.value(self.host.catalogue.part(self.cat, self.index))
        self.name_label.setText(name)
        self.name_label.setToolTip(hover(name))

    def _update_actions(self):
        """Only what applies is enabled (as the editors' More…)."""
        from koctool.model import part_details as details
        row = self.selected()
        self.action_reset_variation.setEnabled(not self.busy and row is not None and row[0] in self.pending)
        self.action_reset_files.setEnabled(not self.busy and bool(self.pending))
        protected = getattr(self.details, 'protected', True)
        book = self.host.book
        refs = details.detail_refs(self.host.catalogue, self.cat, self.index)
        self.action_reset_part.setEnabled(not self.busy and not protected and
                                          any(book.value(ref) != book.original(ref) for ref in refs))

    def _fill_tree(self, keep=False):
        """MODEL VARIATIONS' rows; ``keep``: the variation shown stays chosen (quietly — the caller draws the preview
        again: an import's colours had not shown, the list left with nothing chosen, "Color doesn't update after
        import", 2026-10-24)."""
        current = self.tree.currentItem()
        chosen = current.data(0, Qt.ItemDataRole.UserRole) if keep and current is not None else None
        scrolled = self.tree.verticalScrollBar().value()
        self.tree.blockSignals(keep)
        try:
            self.tree.clear()
            replaced = self.assets.replacements
            for i, (number, text, state) in enumerate(self.rows):
                # (the file chosen here; else the one the project has in, by its source; else the disc's)
                shown = (Path(self.pending[number]).name if number in self.pending else
                         Path(getattr(replaced[number - 1], 'path', '') or 'Replaced').name if number - 1 in replaced
                         else 'Original')
                item = QTreeWidgetItem([text, shown])
                item.setData(0, Qt.ItemDataRole.UserRole, i)
                item.setToolTip(0, _variation_hover(text, number, state, self.assets))
                self.tree.addTopLevelItem(item)
            if chosen is not None and chosen < self.tree.topLevelItemCount():
                self.tree.setCurrentItem(self.tree.topLevelItem(chosen))
                self.tree.verticalScrollBar().setValue(scrolled)
        finally:
            self.tree.blockSignals(False)

    # ---------------------------------------------------------------- drafts
    def _set_value(self):
        """The slot's texture set as drafted here (Edit Mode's Part frame's chooser)."""
        from koctool.model import part_details as details
        return self.host.book.value(details.ref(self.host.catalogue, self.cat, self.index, 'source'))

    def drafts_changed(self):
        """Edit Mode's frames drafted something: the preview follows (debounced)."""
        self._refresh_marks()
        self._drafts_timer.start()

    def preview_trial(self, values):
        """The chain's links as ATTIRE CHAIN's line under its table would make them, on the preview only (None: the
        drafts alone): the user, 2026-10-24, "I want this to be able to update the model preview"."""
        if values != self._trial:
            self._trial = values
            if getattr(self, '_built', False):  # (not while the window is being made: its first preview follows)
                self._drafts_timer.start()

    def _refresh_marks(self):
        # (Edited yellow and Apply Changes while something here is not applied yet: Apply Changes leaves the window
        # open; Edited green once applied, or when the part was changed in the project before)
        changed = self.unapplied()
        set_edited(self.edited_badge, 'changed' if changed else 'applied' if self._changed_before() else '',
                   'This part')
        self._refresh_name()
        self._update_availability_badge()
        if hasattr(self, 'apply_button'):
            self.apply_button.setEnabled(changed and not self.busy and not self.page.porting)

    def _changed_before(self):
        """Applied here since the window opened, or the part already changed from the disc where it was opened from (a
        field, or a file the project replaced for it)."""
        if getattr(self, '_applied_any', False) or getattr(self, '_applied', None) != getattr(self, '_opened', None):
            return True
        from koctool.model.part_details import detail_refs
        book = self.host.book
        try:
            if any(book.status(ref) == 'modified' for ref in detail_refs(self.host.catalogue, self.cat, self.index)):
                return True
        except (IndexError, KeyError, TypeError):
            pass
        key = ('part', self.cat, self.index)
        return any(key in getattr(value, 'row_keys', ()) for value in self.assets.replacements.values())

    def _candidate(self):
        """The slot with the files chosen here (its catalogue fields' drafts go on with _drafted, as Edit Mode's
        preview puts them on)."""
        from koctool.model.wrestler_import import snapshot
        candidate = snapshot(self.assets)
        if self.file_changes:
            candidate.install({**candidate.replacements, **self.file_changes})
        return candidate

    @staticmethod
    def _drafted(files, drafts, restore):
        """``files`` with this window's catalogue drafts on: Edit Mode's preview assets (part_details.preview_assets)
        — a separate catalogue and caches, the project never touched. (assets, its catalogue)"""
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model.part_details import preview_assets
        catalogue = EditTextCatalogue(files)
        return (preview_assets(catalogue, drafts, restore=restore) if drafts else files), catalogue

    def _drafts_now(self):
        value = self._set_value()
        self.candidate = self._candidate()
        if value == self._set_shown:
            self.select()               # (the Replacement preview as drafted)
            return
        # Another texture set: its own files — the replacements chosen for the previous set do not apply.
        self._set_shown = value
        dropped = len(self.pending)
        self.pending, self.file_changes, self.texture_changes = {}, {}, {}
        self.candidate = candidate = self._candidate()
        self.set_busy(True)
        state, cat, index = self.result['state'], self.cat, self.index
        drafts, restore = dict(self.host.book.drafts), set(self.host.book.restore)

        def work(context):
            from koctool.model.part_preview import import_preview
            from koctool.model.part_variations import variations
            assets, _ = self._drafted(candidate, drafts, restore)
            return variations(assets, import_preview(assets, state, cat, index, context.cancelled), named=True)

        def done(rows):
            if candidate is not self.candidate:
                return
            self.rows = rows
            self._fill_tree()
            self.set_busy(False, f'{dropped} file replacement(s) for the previous texture set dropped.' if dropped
                          else '', 'warning')
            self._refresh_marks()
            if rows:
                self.tree.setCurrentItem(self.tree.topLevelItem(0))

        def failed(exc):
            self.set_busy(False, str(exc), 'error')
        self.page.run(work, done, failed, owners=(self.assets, candidate))

    def reset_files(self):
        """Every model / texture file chosen here dropped (More…)."""
        if self.busy or not self.pending:
            return
        self.pending, self.file_changes, self.texture_changes = {}, {}, {}
        self.candidate = self._candidate()
        self._fill_tree(keep=True)
        self._refresh_marks()
        self.select()

    def reset_part(self):
        """Edit Mode's Reset this part to game defaults, for this part's catalogue fields (More…)."""
        from koctool.model import part_details as details
        book = self.host.book
        for ref in details.detail_refs(self.host.catalogue, self.cat, self.index):
            book.reset(ref, emit=False)
        book.changed.emit()
        self.details.reload()
        self.drafts_changed()

    def selected(self):
        item = self.tree.currentItem()
        return self.rows[item.data(0, Qt.ItemDataRole.UserRole)] if item is not None else None

    def set_busy(self, busy, message=None, kind='info'):
        self.busy = busy
        self.host.busy = busy
        for widget in self.buttons:
            widget.setEnabled(not busy)
        self._refresh_marks()
        self.say(message, kind)

    def say(self, message, kind='info'):
        """A message as a toast over this window (``kind`` 'error': red, a problem); none under the frames."""
        if message:
            self.page.window.toast(message, kind)

    @staticmethod
    def _prepared(assets, state, cancelled):
        """('ok', result, display) for ``state`` on ``assets``, else ('error', why)."""
        try:
            result = assets.prepare(state, cancelled)
        except (ValueError, IndexError, KeyError, StopIteration) as exc:
            return 'error', str(exc)
        if result is None:
            return 'error', 'No preview'
        slots = result.get('part_slots')
        if slots is not None and not result.get('prop_preview'):
            result = dict(result, cards=[c for c in result['cards'] if c.get('slot') in slots])
        return 'ok', result, build_display(result)

    def _show(self, side, entry, name):
        pane = self.panes[side]
        if entry[0] == 'ok':
            pane.show_display(entry[2], name=name)
        else:       # (why on hover, as the editors' viewers: no line under the message)
            pane.show_empty('No Preview', name=name)
            pane.empty.setToolTip(entry[1])
        pane.name.setToolTip(_variation_hover(name))       # (the game's names, their English on hover)

    def select(self):
        """REPLACEMENT: the part as this window makes it, live — its drafted catalogue fields put on as Edit Mode's
        preview puts them (preview_assets, preview_selection, Red / Green colour drafts) and the files chosen
        ("Changes are not updating"). (No ORIGINAL beside it since 2026-10-24: "Only keep the Replacement Part frame,
        Remove the Original one".)"""
        row = self.selected()
        if row is None:
            return
        if self.job is not None:
            self.job.cancel()
        # (a preview made again greys nothing: the buttons stay as they are while a checkbox's change is drawn — the
        # user, 2026-10-24, "Buttons redraw when you click on a checkbox. That shouldn't happen")
        for pane in self.panes.values():
            pane.set_note('Loading…')
        files, previous, cat, index = self.candidate, row[2], self.cat, self.index
        drafts, restore = dict(self.host.book.drafts), set(self.host.book.restore)
        drafts.update(self._trial or {})    # (ATTIRE CHAIN's line under its table, tried: preview_trial)
        modern = self.host.catalogue.modern
        hair = drafts.get(self.host.catalogue.part_palette(cat, index, 1)) if modern and cat in (0, 15) else None

        def work(context):
            from types import SimpleNamespace
            from koctool.model.part_preview import preview_selection
            output = {}
            try:
                assets, catalogue = self._drafted(files, drafts, restore)
                if hair is not None:
                    from koctool.model.painted_hair import preview_assets
                    assets = preview_assets(assets, cat, index, hair)
                state = preview_selection(assets, previous, cat, index)
                # (the whole chain worn, whatever the part: the chain edited here shows — Edit Mode's chained elbows,
                # wrists, knees and boots too, not only the chest and lower body)
                state.preview_chain = True
                if drafts and not modern:
                    from koctool.qt.pages.edit_mode import EditModePage
                    EditModePage._apply_colour_drafts(SimpleNamespace(catalogue=catalogue), assets, state, drafts)
            except (ValueError, IndexError, KeyError, StopIteration, UnicodeError) as exc:
                output['Replacement'] = ('error', str(exc))
                return output, None
            output['Replacement'] = self._prepared(assets, state, context.cancelled)
            return output, (assets, state)

        def done(value):
            output, replacement = value
            if row is not self.selected():
                return
            strip = self.panes['Replacement'].strip
            shown = strip.currentRow(), [self.picture.itemText(i) for i in range(self.picture.count())]
            for side, entry in output.items():
                self._show(side, entry, row[1])
            # (each side's model file at its heading's right end: the user, 2026-10-24, "Display the model file name";
            # the Replacement the file chosen for it, when one is)
            from koctool.model.part_variations import model_file_name
            model = model_file_name(self.assets, row[0])
            chosen = self.pending.get(row[0])
            self.panes['Replacement'].set_file(Path(chosen).name if chosen else model,
                                               f'{Path(chosen).name} — replaces {model}' if chosen else model)
            self.replacement = replacement
            entry = output['Replacement']
            self.cards = entry[1]['cards'] if entry[0] == 'ok' else []
            self.replacement_result = entry[1] if entry[0] == 'ok' else None     # (what PART's Import imports into)
            from koctool.qt.pages.porter_views import file_captions
            captions = file_captions(self.cards)                    # (as the strip's captions)
            if captions != shown[1]:
                self.picture.clear()                                # (the same pictures: the list left as it is)
                self.picture.addItems(captions)
            elif 0 < shown[0] < strip.count():
                strip.setCurrentRow(shown[0])                       # (and the picture shown kept)
            self._mark_files()

        def failed(exc):
            self.say(str(exc), 'error')
        # (the slot's assets too: the snapshots share their caches — model caches are not thread-safe)
        self.job = self.page.run(work, done, failed, owners=(self.assets, files))

    def preview_colour(self, cat, channel, value):
        """The palette picker's live choice on the Replacement only, as Edit Mode's preview_palette shows it: the
        prepared selection with that colour."""
        if self.replacement is None or cat != self.cat:
            return
        assets, state = self.replacement
        state = copy.deepcopy(state)
        try:
            with assets.catalogue():
                from koctool.model.part_colour_transfer import preview_palette_key
                key = preview_palette_key(self.host.catalogue.modern, cat, channel)
                state.select_palette(assets.profile, key, value)
        except Exception:
            return
        if self.job is not None:
            self.job.cancel()
        name = self.selected()[1] if self.selected() else ''

        selected_picture = self.panes['Replacement'].strip.currentRow()
        def done(entry):
            self._show('Replacement', entry, name)
            strip = self.panes['Replacement'].strip
            if 0 < selected_picture < strip.count():
                strip.setCurrentRow(selected_picture)

        def work(context):
            preview = assets
            if key == 'hair' and self.host.catalogue.modern:
                from koctool.model.painted_hair import preview_assets
                preview = preview_assets(assets, cat, self.index, value)
            return self._prepared(preview, state, context.cancelled)
        self.job = self.page.run(work, done,
                                 owners=(self.assets, self.candidate, assets))


    def generate_palette(self):
        index = self.picture.currentIndex()
        if self.busy or not 0 <= index < len(self.cards):
            return
        from koctool.qt.pages.texture_generator_dialog import choose_texture
        card = self.cards[index]
        assets, state = self.replacement
        if self.cat not in (0, 15):
            value = choose_texture(self, assets, state, card)
            if value:
                raw, name = value
                self.stage(card['file_id'], name, card['picture'], generated=raw)
            return

        # Keep the picker preview separate from the draft that Apply Changes saves.
        pane = self.panes['Replacement']
        display = pane.display
        if display is None:
            return
        defaults, paint = {}, {}
        from dataclasses import replace
        from koctool.codecs.tm2 import read_tim2_bytes
        pictures = [item for item in self.cards if item['file_id'] == card['file_id']]

        def preview(raw, colours):
            with assets.catalogue():
                for item in pictures:
                    raw = assets.palette_engine.recolour(raw, item['picture'], colours, item.get('slot'),
                                                         preview_glasses=True)
            decoded = read_tim2_bytes(raw)
            updated = {id(item['image']): decoded[item['picture']]['pil_image'] for item in pictures}
            images = {label: (updated.get(id(image), image), ps2)
                      for label, (image, ps2) in display.binding.images.items()}
            pane.view.set_binding(replace(display.binding, images=images))
            pane._picked(dict(card, image=updated[id(card['image'])]))

        try:
            value = choose_texture(self, assets, state, card, preview_head=preview, head_defaults=defaults, head_paint=paint)
        finally:
            pane.view.set_binding(display.binding)
            pane._picked(card)
        if value:
            raw, name = value
            previous = assets.replacements.get(card['file_id']-1)
            old_mapping = getattr(previous, 'painted_hair', ())
            mapping = paint.get('mapping', tuple(r for r in old_mapping if r[0] != card['picture']))
            if raw != assets.read_file(card['file_id']) or mapping != old_mapping:
                self.stage(card['file_id'], name, card['picture'], generated=raw,
                           painted_hair=mapping,
                           then=(lambda: self._use_head_defaults(defaults)) if defaults else None)
            elif defaults:
                self._use_head_defaults(defaults)

    def _use_head_defaults(self, defaults):
        for ref, value in defaults.items():
            self.host.book.set(ref, value, emit=False)
        self.host.book.changed.emit()
        self.details.reload()
        self._refresh_marks()
        self.select()

    def stage(self, number, path, picture=None, then=None, *, generated=None, painted_hair=()):
        """File ``number`` (or its texture ``picture``) replaced by ``path``; ``then()`` after (else the preview
        drawn again)."""
        from koctool.model.wrestler_import import snapshot
        candidate = snapshot(self.candidate)
        self.set_busy(True)
        # (the picture's entries the game recolours with the part's colours, as the preview shows them: an image put
        # in keeps them — "Review the import as it seems to be wrong", 2026-10-24: its first colours had landed in
        # the skin and fabric ramps)
        keep = next((card.get('recoloured') for card in self.cards if picture is not None
                     and (card.get('file_id'), card.get('picture')) == (number, picture)), None)

        def work(context):
            if generated is not None:
                changes, plan = candidate.stage_bytes(number, generated, path=str(path))
                if painted_hair:
                    from dataclasses import replace
                    changes[number-1] = replace(changes[number-1], painted_hair=painted_hair)
                return changes, plan
            return candidate.stage(number, path, picture=picture, keep=keep)

        def done(value):
            changes, _plan = value
            candidate.install(changes)
            self.candidate = candidate
            self.pending[number] = str(path)
            if picture is not None:
                self.texture_changes[(number, picture)] = str(path)
            if number - 1 in changes:
                self.file_changes[number - 1] = changes[number - 1]
            for i in range(self.tree.topLevelItemCount()):
                item = self.tree.topLevelItem(i)
                if self.rows[item.data(0, Qt.ItemDataRole.UserRole)][0] == number:
                    item.setText(1, Path(path).name)
            self.set_busy(False)
            (then or self.select)()

        def failed(exc):
            self.set_busy(False, str(exc), 'error')
        self.page.run(work, done, failed, owners=(self.assets, candidate))

    def replace_model(self):
        row = self.selected()
        if row is None or self.busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Replace This Model Variation', '',
                                              'Model (*.mdl *.obj *.fbx);;All files (*.*)')
        if path:
            self.stage(row[0], path)

    def replace_texture(self):
        index = self.picture.currentIndex()
        if self.busy or index < 0 or index >= len(self.cards):
            return
        card = self.cards[index]
        path, _ = QFileDialog.getOpenFileName(self, 'Replace Selected Texture Picture', '',
                                              'Texture / image (*.tm2 *.png *.bmp *.tga *.jpg *.jpeg)')
        if path:
            self.stage(card['file_id'], path, card['picture'])

    def export_model(self):
        row = self.selected()
        if row is None or self.busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export Selected Variation', f'file{row[0]}.obj',
                                              'OBJ (*.obj);;FBX (*.fbx);;Native model (*.mdl)')
        if not path:
            return
        candidate = self.candidate
        self.set_busy(True)

        def work(context):
            from koctool.model.model_exchange import convert_mesh_bytes
            raw = candidate.read_file(row[0])
            ext = Path(path).suffix.lower()
            Path(path).write_bytes(raw if ext == '.mdl' else convert_mesh_bytes(raw, 'mdl', ext.lstrip('.')))

        self.page.run(work, lambda _: self.set_busy(False, f'Exported {Path(path).name}', 'success'),
                      lambda exc: self.set_busy(False, str(exc), 'error'), owners=(self.assets, candidate))

    def export_texture(self):
        index = self.picture.currentIndex()
        if self.busy or index < 0 or index >= len(self.cards):
            return
        card = self.cards[index]
        from koctool.qt.pages.edit_mode_preview import card_file_name
        stem = Path(card_file_name(card)).stem
        if sum(c.get('file_id') == card.get('file_id') for c in self.cards) > 1:
            stem += f'_{card["picture"] + 1}'
        path, chosen = QFileDialog.getSaveFileName(self, 'Export Texture', stem + '.png', ';;'.join(
            f'{name} (*{" *".join(exts)})' for name, exts in TEXTURE_FORMATS), 'PNG (*.png)')
        if not path:
            return
        path = Path(path)
        if path.suffix.lower() not in {e for _, exts in TEXTURE_FORMATS for e in exts}:
            path = path.with_suffix(next(exts[0] for name, exts in TEXTURE_FORMATS if chosen.startswith(name)))
        export_texture(self.candidate, card, path)
        self.say(f'Exported {path.name}', 'success')

    # ---------------------------------------------------------- availability
    # (edited in PART's Availability row, under Category: the user, 2026-10-24, "Keep the Availability badges on the
    # Manage Part window. Underneath Category in PART, have the Availability option there as Dropdown lists and then
    # the unlock value"; the header's badge says it, not clickable)
    def _update_availability_badge(self):
        """The header's badge: the part's availability as drafted here (greyed for a protected one)."""
        from koctool.model import part_availability as availability
        from koctool.qt.pages.edit_mode_tables import LABELS
        if not hasattr(self, 'availability_button'):
            return
        c, cat, index = self.host.catalogue, self.cat, self.index
        book = self.host.book
        maskref, flagref = availability.refs(c, cat, index)
        mask, flag = book.value(maskref), book.value(flagref)
        state = availability.state(mask, flag, c.modern)
        protected = availability.protected(cat, c.assets.category(cat)[index], c.modern)
        from koctool.qt.widgets import set_availability
        set_availability(self.availability_button, state)
        self.availability_button.setEnabled(not protected)
        self.availability_button.setToolTip(
            'Entrance calls 0136–014F keep their original availability' if protected else
            f'Availability: {LABELS[state]} (PART › Availability changes it)'
            + (' · hidden by its empty body-shape compatibility' if not mask and state == 0 else ''))

    def fill_availability(self, frames):
        """PART's Availability row (``frames``: the part frames being made) as drafted here: its list, its stored
        value, its tint and reset arrow; greyed for a protected part."""
        from koctool.model import part_availability as availability
        from koctool.model.availability_values import policy
        c, cat, index = self.host.catalogue, self.cat, self.index
        book = self.host.book
        maskref, flagref = availability.refs(c, cat, index)
        mask, flag = book.value(maskref), book.value(flagref)
        hidden = availability.hidden_flag(c.modern)

        def classify(value):
            return availability.state(1, value, c.modern)
        shown = flag if mask or classify(flag) == 0 else hidden     # (an empty compatibility hides it whatever the flag)
        original = (book.original(flagref), book.original(maskref))
        protected = availability.protected(cat, c.assets.category(cat)[index], c.modern)
        frames.availability_editor.configure(shown, original[0], policy(c, flagref), hidden, classify,
                                             enabled=not protected)
        changed = flagref in book.drafts or maskref in book.drafts
        differs = (flag, mask) != original
        frames.availability_row.set_state('changed' if changed else 'applied' if differs else '',
                                          resettable=differs and not protected)

    def availability_invalid(self, text):
        self.say(text, 'error')

    def availability_edited(self, value):
        """A new availability drafted; a part shown is given a body shape if it has none (as Edit Mode's)."""
        from koctool.model import part_availability as availability
        c, cat, index = self.host.catalogue, self.cat, self.index
        book = self.host.book
        maskref, flagref = availability.refs(c, cat, index)
        mask = book.value(maskref)
        if availability.state(1, value, c.modern) != 0:
            mask = availability.enabled_mask(c, cat, index, mask)
        book.set(maskref, mask, restore=False, emit=False)
        book.set(flagref, value, restore=False, emit=False)
        book.changed.emit()
        self.details.reload()                   # (BODY-SHAPE COMPATIBILITY: a body shape it was given)
        self.drafts_changed()

    def reset_availability(self):
        """The disc's own availability back: its flag and body-shape compatibility both."""
        from koctool.model import part_availability as availability
        book = self.host.book
        for ref in availability.refs(self.host.catalogue, self.cat, self.index):
            book.set(ref, book.original(ref), restore=True, emit=False)
        book.changed.emit()
        self.details.reload()
        self.drafts_changed()

    def reset_texture(self):
        """The texture picture shown back as it was (its arrow in the texture preview's corner); the file's other
        pictures replaced here stay replaced (put in again on the file as it was)."""
        row = self.panes['Replacement'].strip.currentRow()
        card = self.cards[row] if 0 <= row < len(self.cards) else None
        if self.busy or not self._card_changed(card):
            return
        number = card['file_id']
        self.texture_changes.pop((number, card['picture']))
        others = [(picture, path) for (file, picture), path in self.texture_changes.items() if file == number]
        for picture, _ in others:
            self.texture_changes.pop((number, picture))
        self.pending.pop(number, None)
        self.file_changes.pop(number - 1, None)
        self.candidate = self._candidate()
        self._restage(number, others)

    def _restage(self, number, pictures):
        """``pictures`` ((picture, file chosen)) put in file ``number`` again, one after another; then the preview."""
        if not pictures:
            self._refresh_marks()
            self.select()
            return
        (picture, path), rest = pictures[0], pictures[1:]
        self.stage(number, path, picture, then=lambda: self._restage(number, rest))

    def reset_model(self):
        row = self.selected()
        if self.busy or row is None or row[0] not in self.pending:
            return
        number = row[0]
        self.pending.pop(number)
        self.file_changes.pop(number - 1, None)
        self.candidate = self._candidate()
        self.tree.currentItem().setText(1, 'Original')
        self._refresh_marks()
        self.select()

    def apply(self):
        """The part's catalogue fields drafted here (one draft of the Porter), then the files chosen (another, on top
        of it): Apply changes on the Porter writes them into the project. Opened from Edit Mode Parts: its drafts,
        the files into the project. The window stays open (the user, 2026-10-24); True when applied."""
        self.details.validate()
        if self.details.error.text():
            self.say(self.details.error.text(), 'error')
            return False
        values = self.host.book.pending()
        if self.busy or not self.unapplied():
            return False
        if self.host.catalogue.modern and self.cat in (0, 15):
            from dataclasses import replace
            from koctool.model.painted_hair import changed_texture
            ref = self.host.catalogue.part_palette(self.cat, self.index, 1)
            if ref in values:
                # Resolve the current head source even if Apply is clicked before
                # the delayed catalogue preview has finished switching sources.
                assets, _ = self._drafted(self._candidate(), values, values.restore)
                change = changed_texture(assets, self.cat, self.index, values[ref])
                if change is not None:
                    number, raw, mapping = change
                    path = self.pending.get(number, f'file{number}-head-palette.tm2')
                    changes, _ = assets.stage_bytes(number, raw, path=path)
                    self.file_changes[number-1] = replace(changes[number-1], painted_hair=mapping)
                    self.pending[number] = path
        name = self.host.book.value(self.host.catalogue.part(self.cat, self.index))
        # (the files not applied before only: a second Apply Changes does not put the same files in again)
        file_changes = {k: v for k, v in self.file_changes.items() if self._applied_files.get(k) is not v}
        count = sum(1 for n in self.pending if n - 1 in file_changes)
        if hasattr(self.page, 'manage_apply'):
            # (opened from Edit Mode Parts: the fields and the files into the project at once — the user, 2026-10-25:
            # "Issue with Apply Changes, not saving the changes on that window")
            self.page.manage_apply(self, values, file_changes, name, count)
            self._applied_now(name)
            return True
        tracker = self.tab.tracker
        key = ('part', self.cat, self.index)

        def fields_job(context, target):
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            from koctool.qt.pages.porter_common import add_executable, archive_change, refreshed_assets
            c = EditTextCatalogue(target)
            changes, plan, exe = c.stage_many(dict(values), restore=set(values.restore))
            edits, files = archive_change(target.text, changes, plan)
            result = PortResult(f'Part details of {name}', edits, files, refreshed_assets(target, edits, exe),
                                f'{name}: part details changed.')
            return add_executable(result, target, exe)

        def job(context, target):
            from koctool.archive.archive_injection import build_archive
            from koctool.projects.project_replacements import ArchiveEdit
            from koctool.qt.pages.porter_common import refreshed_assets
            # (only these files change: on this project state or another one — Apply after another page's)
            current = dict(target.replacements)
            current.update(file_changes)
            if tracker is not None:
                from dataclasses import replace
                for index, value in current.items():
                    if value is not target.replacements.get(index) and key not in value.row_keys:
                        current[index] = replace(value, row_keys=(*value.row_keys, key))
            edits = {target.iso_key: ArchiveEdit(target.document, current, target.game, None, target.baseline)}
            files = {target.iso_key: build_archive(target.document, current, target.game)}
            return PortResult(f'Models / textures of {name}', edits, files, refreshed_assets(target, edits),
                              f'{count} model/texture file(s) replaced in {name}.')
        page = self.page
        # (ported, then the KOC Porter's Apply Changes: into the project at once, not left as its drafts — the user,
        # 2026-10-25: "Issue with Apply Changes, not saving the changes on that window"; each step only after the one
        # before went through)
        into_project = (lambda _=None: page.apply())
        files_port = (lambda _=None: page.port('Applying model and texture files', job, done=into_project)) \
            if file_changes else None
        if values:
            page.port(f'Part details of {name}', fields_job, done=files_port or into_project)
        elif files_port is not None:
            files_port()
        self._applied_now(name)
        return True

    def _applied_now(self, name):
        """After Apply Changes: what was applied is this window's baseline — its rows and files painted as the
        project's, green where they differ from the disc, not yellow as changes still to apply (the user, 2026-10-25:
        "Why aren't the rows turning green after changes have been applied???"); nothing asked on closing."""
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        book = self.host.book
        drafts, restore = dict(book.drafts), set(book.restore)
        applied, _ = self._drafted(self._candidate(), drafts, restore)
        self.assets = applied                   # (the part as applied: the files chosen in, the fields as drafted)
        self.pending, self.file_changes, self.texture_changes = {}, {}, {}
        self.candidate = self._candidate()
        self.host.catalogue = EditTextCatalogue(applied)
        book.drafts.clear()
        book.restore.clear()
        book.attach(self.host.catalogue)
        self._applied_any = True
        self._applied = self._state()
        self._applied_files = {}
        self.details.reload()
        self._fill_tree(keep=True)
        self._mark_files()
        self._refresh_marks()
        self.say(f'{name}: changes applied.', 'success')
