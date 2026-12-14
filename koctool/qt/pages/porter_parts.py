"""Parts & Models: port heads, attire, entrance shapes and props with their textures, names and colours, into a slot
or as a new part."""
import copy
import struct

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QCheckBox, QComboBox, QVBoxLayout

from koctool.model.edit_catalog import outfit_shape_source, selector_index
from koctool.qt.pages.porter import PorterTab
from koctool.qt.pages.porter_common import (GAME_SHORT, KEEP, MODERN, Browser, CategoryList, PortResult, Row, column,
                                             framed, hover, refreshed_assets, side_by_side, three_columns)
from koctool.qt.pages.porter_views import ModelPane, PaletteDialog, build_display
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
from koctool.qt.widgets import Card, button, label

# Stance, Body Type, Body Size and Body Shape (1-4) are not listed: catalogue text with no model or texture of their own
# (the user, 2026-10-23: "Stance, Body Type, Body Size, Body Shape to be removed").
MODERN_CATEGORIES = ((0, 'Heads'), (6, 'Chest'), (7, 'Right Elbow'), (8, 'Left Elbow'), (9, 'Right Wrist'),
                     (10, 'Left Wrist'), (11, 'Lower Body'), (12, 'Right Knee'), (13, 'Left Knee'), (14, 'Boots'),
                     (16, 'Entrance Shapes'), (17, 'Entrance Attire'), (19, 'Belts'), (20, 'Accessories'))
LEGACY_CATEGORIES = MODERN_CATEGORIES[:-2] + ((18, 'Belts and Accessories'),)


def categories(profile):
    return MODERN_CATEGORIES if profile == MODERN else LEGACY_CATEGORIES


# The categories the Porter lists (their slots' Edit Mode fields are tracked: Manage Part edits them).
PART_CATEGORIES = (0, *range(6, 15), 16, 17, 18, 19, 20)


def part_changes(assets):
    """ImportPartChanges with each slot's Edit Mode fields (texture set, category, compatibility, attire chain…:
    part_details.detail_refs) among its fields: what Manage Part drafts paints the row, and Reset slot puts it back
    (its baseline kept as the other fields')."""
    from koctool.model.import_part_changes import ImportPartChanges
    from koctool.model.part_details import detail_refs

    class PartChanges(ImportPartChanges):
        def _details(self, cat, index):
            try:
                return detail_refs(self.catalogue, cat, index) if cat in PART_CATEGORIES else ()
            except Exception:           # (a field this game's catalogue does not hold)
                return ()

        def accept(self):
            super().accept()
            c = self.catalogue
            for cat, rows in self.assets.text.categories.items():
                cat = int(cat)
                for index in range(len(rows)):
                    for field in self._details(cat, index):
                        try:
                            self.saved_values[field] = c.read(field)
                        except Exception:
                            pass

        def fields(self, cat, index):
            return tuple(dict.fromkeys(super().fields(cat, index) + tuple(self._details(cat, index))))
    return PartChanges(assets)


def addable(profile, cat):
    """Categories that take a new record (Edit Mode's Add…)."""
    from koctool.model.part_additions import ADDABLE, LEGACY_ADDABLE
    return cat in (ADDABLE if profile == MODERN else LEGACY_ADDABLE)


def separate_set(assets, cat, index):
    """Whether a part added from ``index`` gets assets of its own, as Edit Mode's Add Part Record offers by default:
    heads always; attire, entrance attire and KOC II belts a separate texture set where the game allows one."""
    if cat in (0, 15):
        return True
    modern = assets.profile == MODERN
    row = assets.category(cat)[index]
    belt = modern and cat == 19
    if not (cat in range(6, 15) or cat == 17 or belt):
        return False
    if cat == 17 and (row['link_index'] if modern else row['model']) in (0, 2):
        return False
    return not (belt and row['source'] == 0)


def new_part_name(name, fallback, modern):
    """The source part's name when the target's catalogue can hold it, else the template's (the port then copies the
    name, converted for this game, when Name is chosen)."""
    from koctool.model.edit_text import game_name
    for text in (name, fallback):
        try:
            value = game_name(text)
            if value.strip() and not any(c in value for c in '\0\r\n') and \
                    len(value.encode('cp932')) <= (255 if modern else 31):
                return text
        except (UnicodeEncodeError, ValueError, TypeError):
            continue
    return fallback


def row_flag(assets, row):
    return struct.unpack_from('<H', assets.text.data, row['offset'] + (26 if assets.game == 'koc2' else 50))[0]


def part_rows(assets, cat):
    from koctool.model.part_availability import state
    from koctool.model.part_preview import porter_parts
    rows = []
    modern = assets.profile == MODERN
    for index, row in porter_parts(assets, cat):
        try:
            hidden = state(row['mask'], row_flag(assets, row), modern) == 0
        except (struct.error, KeyError):
            hidden = False
        name = row['name'] or '(unnamed)'
        # (the Part ID in the first column; the hover the name and its English only: the user, 2026-10-23)
        rows.append(Row(index, name, hidden=hidden, ident=f'{row["source"] & 0xFFFF:04X}', tooltip=hover(name)))
    return rows


def outfit_shape(assets, index):
    """Shared by the Porter and the single-slot import dialog. Part IDs may repeat across shapes."""
    return outfit_shape_source(assets.profile, assets.category(17)[index])


class PartsTab(PorterTab):
    def __init__(self, page):
        super().__init__(page)
        self.cat = 0
        self.source_part_cat = None
        self.tracker = None
        self.target_for = self.source_for = self.profile = None
        self.rows_for = (None, None)
        self.source_rows_for = (None, None)
        self.target_selection = None
        self.target_result = self.source_result = None
        self.target_display = self.source_display = None
        self.target_pending = self.source_pending = False
        self.source_overrides = {}
        self.target_palette = None
        self._jobs = {'target': None, 'source': None, 'status': None, 'tracker': None}
        self._timers = {}
        for side in ('target', 'source'):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(110)
            timer.timeout.connect(page.guard(lambda s=side: self._preview(s)))
            self._timers[side] = timer

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # The categories as a list at the left, as the Wrestlers page's roster (no Category combo, no colour legend:
        # the user, 2026-10-23).
        self.categories = CategoryList('CATEGORIES')
        self.categories.chosen.connect(page.guard(self.choose_category))

        self.source_list = Browser('SOURCE PARTS', 'Search source parts', ids=True)
        self.source_list.current_changed.connect(page.guard(lambda _: self._queue('source')))
        # The source game's category listed, above the list it chooses for: always there (the list never moves), a
        # choice only for chest and entrance attire.
        self.kind = QComboBox()
        self.kind.activated.connect(page.guard(lambda _: self.change_kind(self.kind.currentData())))
        self.source_list.extra.addWidget(self.kind)
        self.show_all_outfits = QCheckBox('Show All')
        self.show_all_outfits.setToolTip('Browse every entrance attire. To port one, choose a target with the same shape.')
        self.show_all_outfits.toggled.connect(page.guard(lambda _: self._fill_source(refresh=False)))
        self.show_all_outfits.hide()
        self.source_list.extra.addWidget(self.show_all_outfits)
        self.outfit_hint = label('', 'muted', wrap=True)
        self.outfit_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.outfit_hint.hide()
        self.source_list.extra.addWidget(self.outfit_hint)
        # (texture thumbnails as Edit Mode's and Manage Part's: file names, the same gap round them — the user,
        # 2026-10-24, "Yes, do the same in Edit Mode and Porter tab")
        self.source_pane = ModelPane('SOURCE', files=True)
        self.target_pane = ModelPane('TARGET · CURRENT', files=True)
        self.source_pane.chips.edit_requested.connect(page.guard(lambda e: self.edit_colour('source', e)))
        self.target_pane.chips.edit_requested.connect(page.guard(lambda e: self.edit_colour('target', e)))
        previews = side_by_side(framed(self.source_pane), framed(self.target_pane))

        self.target_list = Browser('TARGET SLOTS', 'Search target slots', ids=True)
        self.target_list.current_changed.connect(page.guard(lambda _: self._target_chosen()))
        self.select_after = None            # (category, slot) to select once the target list shows it
        options = Card(padding=FRAME_PADDING, spacing=6)
        options.add(label('PORT', 'section'))
        self.options = {}
        # (Model last: hidden for a body part — update_buttons — it keeps its line, so the frames stand where they
        # stood whatever the category: "I need all frames to be a fixed size", 2026-10-23)
        for key, text, tip in (
                ('name', 'Name', 'Copy the part name (shared head rows are renamed together).'),
                ('textures', 'Texture', 'Copy indexed pixels and palettes into the destination pictures, keeping '
                                        'their sizes and addresses.'),
                ('colours', 'Default Colors', 'Copy the Default Color Preset (converted between the II and Red/Green '
                                              'palettes).'),
                ('models', 'Model', 'Convert and replace the model. Heads transfer all twelve fitted heads together.')):
            box = QCheckBox(text)
            box.setChecked(True)
            box.setToolTip(tip)
            box.toggled.connect(page.guard(lambda *_: self.update_buttons()))
            options.add(box)
            self.options[key] = box
        policy = self.options['models'].sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.options['models'].setSizePolicy(policy)
        # (what a port writes is on the buttons' hover, not a paragraph under them: the user, 2026-10-23, "Remove
        # text")
        self.port_button = button('Port To Slot', 'arrow-right', variant='primary', clicked=page.guard(self.port))
        options.add(self.port_button)
        # Add as new part: the source part ported into a new record of this category, made from the selected target
        # slot as Edit Mode's Add… makes one (the user: "Parts & Models to also have Add Part").
        self.add_button = button('Add As New Part', 'plus', clicked=page.guard(self.add_part))
        options.add(self.add_button)
        # (Reset slot is in the page bar's More… only: the user, 2026-10-23, "Remove the Reset Slot button from here")
        # (one window for the slot: its files, Part frame, compatibility and chain — the user, 2026-10-23: "Rename
        # Models/Textures... to "Manage Part"")
        self.files_button = button('Manage Part', 'layers', clicked=page.guard(self.variations),
                                   tooltip='This slot\'s model fittings and texture pictures (replaced from OBJ / FBX / '
                                           'MDL or PNG / TM2 files), texture set, category, body-shape compatibility '
                                           'and attire chain, in one window')
        options.add(self.files_button)
        self._can_reset = False
        right = column(self.target_list, options, spacing=FRAME_GAP)
        layout.addWidget(three_columns(self.source_list, previews, right, lead=self.categories), 1)
        self._update_writes()
        self.update_buttons()

    # ----------------------------------------------------------------- sync
    def sync(self):
        page = self.page
        target = page.target.assets if page.target else None
        source = page.source.assets if page.source else None
        profile = target.profile if target is not None else self.session.serial if self.session.is_open else None
        if profile is not None and profile != self.profile:
            self._fill_categories(profile)      # (listed while the project is still being read)
        if target is not self.target_for:
            self.target_for = target
            if target is not None:
                self.categories.set_counts({cat: len(target.category(cat)) for cat in self.categories.keys()},
                                           'parts')
                self._rebuild_tracker(target)
                self._fill_target(force=True)
        if source is not self.source_for:
            self.source_for = source
            self.source_result = self.source_display = None
            if source is None:
                # (nothing to show yet: the pane's placeholder; the load itself shows in the window's task indicator)
                self.source_list.clear()
                self.source_pane.show_empty('Loading Source…' if page._loading_source else 'No Source')
            elif self.target_result is not None:
                self._fill_source()
        heading = GAME_SHORT.get(page.source.serial, '') if page.source else ''
        self.source_pane.caption.setText(f'SOURCE · {heading}'.upper() if heading else 'SOURCE')
        self.source_list.title.setText(f'SOURCE PARTS · {heading}'.upper() if heading else 'SOURCE PARTS')
        if page.target is not None:
            short = GAME_SHORT.get(page.target.serial, '')
            self.target_pane.caption.setText(f'TARGET · {short}'.upper())
            self.target_pane.caption.setToolTip('The selected target slot as it is now in the project')
            self.target_list.title.setText(f'TARGET SLOTS · {short}'.upper())
        self.update_buttons()

    def on_saved(self):
        if self.tracker is not None:
            self.tracker.accept()
            self._refresh_status()

    def on_hidden(self):
        pass

    def shutdown(self):
        for job in self._jobs.values():
            if job is not None:
                job.cancel()
        self.source_pane.dispose()
        self.target_pane.dispose()

    # ----------------------------------------------------------- categories
    def _fill_categories(self, profile):
        """The categories in the target game's own words — its wrestler editor's captions (顔, 胸, 右肘 … 入場衣装,
        ベルト), the English on the hover (the user, 2026-10-24: "Ensure these labels in the KOC porter are pulled
        direct from the game")."""
        from koctool.qt.pages.porter_common import game_category
        self.profile = profile
        items = [(cat, *game_category(profile, cat if cat <= 17 else f'entrance.{cat}', english))
                 for cat, english in categories(profile)]
        if self.cat not in [key for key, *_ in items]:
            self.cat = items[0][0]
        self.categories.set_items(items, current=self.cat)

    def show_slot(self, cat, index):
        """Edit Mode's Import: category ``cat`` with slot ``index`` the target (chosen once the list shows it)."""
        self.select_after = (cat, index)
        if cat != self.cat:
            self.choose_category(cat)
        elif self.target_for is not None and self.rows_for == (id(self.target_for), cat):
            self.select_after = None
            self.target_list.select(index)

    def choose_category(self, cat):
        if cat is None or cat == self.cat:
            return
        self.cat = cat
        if self.categories.current_key() != cat:
            self.categories.select(cat, emit=False)
        self.source_part_cat = None
        self.target_result = self.source_result = None
        self.target_palette = None
        self._fill_target(force=True)

    def _fill_kind(self):
        """The source category box, in the source game's own words (its wrestler editor's captions, the English on the
        hover — the user, 2026-10-24: "Do not put the Judogi label. Pull the text from the text file"): its chest and
        entrance attire lists for those two, else the one category the source game lists for this one (disabled)."""
        from koctool.qt.pages.porter_common import category_tip, game_category, kind_items
        page = self.page
        profile = page.source.serial if page.source is not None else self.profile
        self.show_all_outfits.setVisible(self.cat == self.source_category() == 17)
        combo = self.kind
        combo.blockSignals(True)
        combo.clear()
        if self.cat in (6, 17):
            for cat, text, tip in kind_items(profile):
                combo.addItem(text, cat)
                combo.setItemData(combo.count() - 1, tip + '\nThe source game’s list. The other list than this '
                                  'slot’s ports only its Color 1 / Color 2 defaults.', Qt.ItemDataRole.ToolTipRole)
        else:
            cat = self.source_category()
            names = {**dict(MODERN_CATEGORIES), **dict(LEGACY_CATEGORIES), 5: 'Sunglasses'}
            text, english = game_category(profile, cat if cat <= 17 else f'entrance.{cat}',
                                          names.get(cat, f'Category {cat}'))
            combo.addItem(text, cat)
            combo.setItemData(0, category_tip(text, english) + '\nThe source game’s parts listed for this category',
                              Qt.ItemDataRole.ToolTipRole)
        combo.setCurrentIndex(max(0, combo.findData(self.source_category())))
        combo.setToolTip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or '')
        combo.setEnabled(self.cat in (6, 17))
        combo.blockSignals(False)

    def change_kind(self, cat):
        if self.cat not in (6, 17) or cat == self.source_category():
            return
        self.source_part_cat = cat
        if cat != self.cat:
            self.window.toast('Only the source part’s Color 1 / Color 2 defaults will be imported.', 'info')
        self._fill_source()

    def source_category(self):
        """Legacy source-category mapping between the II and Red/Green part catalogues."""
        cat = self.cat
        if cat in (6, 17) and self.source_part_cat in (6, 17):
            return self.source_part_cat
        page = self.page
        if page.source is None or page.target is None:
            return cat
        source, target = page.source.serial, page.target.serial
        result = self.target_result
        if target != source and result and result.get('prop_preview'):
            from koctool.model.edit_transfer import entries
            if source == MODERN:
                return 19 if 'Championship Belt' in entries(result) else 20
            return 18
        if target == MODERN and source != MODERN:
            return 5 if cat == 18 else 18 if cat in (19, 20) else cat
        if target != MODERN and source == MODERN and cat == 18:
            return 19
        return cat

    # --------------------------------------------------------------- lists
    def _fill_target(self, force=False):
        target = self.target_for
        if target is None:
            return
        self._fill_kind()
        key = (id(target), self.cat)
        if self.rows_for != key:
            same_category = self.rows_for[1] == self.cat
            self.rows_for = key
            # Keep the slot across project refreshes, never across categories (a part just added: its new slot).
            previous = self.target_list.current_key() if same_category else None
            if self.select_after is not None and self.select_after[0] == self.cat:
                previous, self.select_after = self.select_after[1], None
            self.target_list.set_rows(part_rows(target, self.cat), select=previous, emit=False)
        self._refresh_status()
        self._queue('target', force=force)
        self._update_writes()
        self._fill_source(refresh=False)        # (the source parts that fit the slot now chosen)

    def _target_chosen(self):
        self._queue('target')
        self._fill_source(refresh=False)        # (the source parts that fit this slot)

    def _outfit_warning(self):
        """Show All is for browsing. A new part also inherits its target's fitted shape."""
        if self.cat != 17 or self.source_category() != 17 or not self.source_for or not self.target_for:
            return ''
        src, dst = self.source_list.current_key(), self.target_list.current_key()
        if src is None or dst is None or self.source_rows_for[:2] != (id(self.source_for), 17):
            return ''
        shape = outfit_shape(self.source_for, src)
        if shape == outfit_shape(self.target_for, dst):
            return ''
        shapes = self.target_for.category(16)
        index = selector_index(self.target_for.profile, shapes, shape)
        name = shapes[index]['name'] if index is not None else ''
        example = next((r for r in self.target_list.rows() if outfit_shape(self.target_for, r.key) == shape), None)
        if example is None:
            return 'No target slot has this entrance shape.'
        return f'Choose a target with the same shape ({name or shape}). Try {example.ident} {example.text}.'

    def _source_match(self):
        """Entrance designs use their fitted shape. Other garments use body compatibility and attire links."""
        from koctool.qt.pages.edit_mode_dialogs import BODY_PARTS, part_match
        index = self.target_list.current_key()
        if self.cat not in BODY_PARTS or self.target_for is None or index is None:
            return None
        try:
            # KOC II gowns can have exactly the same body mask as KOC I T-shirts.
            if self.cat == self.source_category() == 17:
                return None if self.show_all_outfits.isChecked() else outfit_shape(self.target_for, index)
            return part_match(self.target_for, self.cat, index)
        except (IndexError, KeyError, TypeError):
            return None

    def _fill_source(self, refresh=True):
        """The source parts; ``refresh``: the source preview made again even when the list stays the same."""
        source = self.source_for
        if source is None:
            return
        from koctool.qt.pages.edit_mode_dialogs import part_match
        cat = self.source_category()
        self._fill_kind()
        match = self._source_match()
        key = (id(source), cat, match)
        changed = self.source_rows_for != key
        if changed:
            same_list = tuple(self.source_rows_for or ())[:2] == key[:2]
            self.source_rows_for = key
            every = part_rows(source, cat)
            if match is None:
                rows = every
            elif self.cat == cat == 17:
                rows = [row for row in every if outfit_shape(source, row.key) == match]
            else:
                rows = [row for row in every if part_match(source, cat, row.key) == match]
            # A different source game or category: row indices are unrelated, start at the top; another slot of the
            # same list: the source part kept when it fits it too.
            self.source_list.set_rows(rows, select=KEEP if same_list else None, emit=False)
            if not rows and self.cat == cat == 17:
                self.source_pane.show_empty('No Matching Attire', 'Use Show All to browse other outfits.')
            elif not rows:
                self.source_pane.show_empty('No Matching Part', 'No part of this game has the same body-shape '
                                            'compatibility and attire chain.' if every else
                                            'This game has no matching part in this category.')
        if changed or refresh:
            self._queue('source', force=True)

    def _refresh_status(self):
        tracker, cat, target = self.tracker, self.cat, self.target_for
        if tracker is None or target is None or tracker.assets is not target:
            return
        keys = [row.key for row in self.target_list.rows()]
        job = self._jobs.get('status')
        if job is not None:
            job.cancel()

        def work(context):
            result = {}
            for index in keys:
                context.check()
                result[index] = tracker.status(cat, index)
            return result

        def done(statuses):
            if self.tracker is tracker and self.cat == cat:
                self.target_list.set_status(statuses)
                self.update_buttons()
        self._jobs['status'] = self.page.run(work, done, owners=(target,))

    def _rebuild_tracker(self, target):
        previous = self.tracker
        # The rows' baseline is the project without the drafts: kept across target refreshes while there are drafts
        # (ported, not applied: yellow), the project as it is once there are none (applied: green).
        drafts = self.page.has_drafts()
        job = self._jobs.get('tracker')
        if job is not None:
            job.cancel()

        def work(context):
            tracker = part_changes(target)
            if previous is not None:
                if drafts:
                    tracker.saved_assets = previous.saved_assets
                    tracker.saved_values = previous.saved_values
                for key, values in previous.linked_colours.items():
                    tracker.linked_colours.setdefault(key, {}).update(values)
                tracker.refresh()
            return tracker

        def done(tracker):
            if self.target_for is target:
                # (the drafts it kept the baseline for applied while it was made — Manage Part's Apply Changes ports
                # and applies at once: the project as it is now its baseline, the slot green, not yellow for good —
                # the user, 2026-10-25, "Why aren't the rows turning green after changes have been applied???")
                if drafts and not self.page.has_drafts():
                    tracker.accept()
                self.tracker = tracker
                self._refresh_status()
        self._jobs['tracker'] = self.page.run(work, done, owners=(target,))

    # ------------------------------------------------------------- previews
    def _queue(self, side, force=False):
        if side == 'target':
            self.target_pending = True
            if force:
                self.target_result = None
        else:
            self.source_pending = True
            if force:
                self.source_result = None
        self.update_buttons()
        self._timers[side].start()

    def _preview(self, side):
        job = self._jobs.get(side)
        if job is not None:
            job.cancel()
        if side == 'target':
            self._preview_target()
        else:
            self._preview_source()

    def _preview_target(self):
        target, cat, index = self.target_for, self.cat, self.target_list.current_key()
        if target is None or index is None:
            self.target_pending = False
            self.target_result = None
            self.target_pane.show_empty('No Slot Selected', 'Choose a target slot on the right.')
            self.update_buttons()
            return
        from koctool.model.edit_mode import EditSelection
        previous = self.target_selection or EditSelection()
        palette = self.target_palette if self.target_palette and self.target_palette[0] == (cat, index) else None
        self.target_pane.set_note('Loading…')

        def work(context):
            from koctool.model.part_colour_transfer import import_colour_fields
            from koctool.model.part_preview import import_preview, preview_selection
            try:
                state = preview_selection(target, previous, cat, index)
                if palette is not None:
                    with target.catalogue():
                        state.select_palette(target.profile, *palette[1])
            except (ValueError, IndexError, StopIteration, KeyError):
                state = copy.deepcopy(previous)
                state.active = cat
                state.choices[cat] = index
            result = import_preview(target, state, cat, index, context.cancelled,
                                    palette_overrides={palette[1][0]: palette[1][1]} if palette else None)
            context.check()
            display = build_display(result)
            try:
                fields = import_colour_fields(target, result['state']) if not result.get('unavailable') else ()
            except (ValueError, IndexError, KeyError):
                fields = ()
            return state, result, display, fields

        def done(value):
            if (target, cat, index) != (self.target_for, self.cat, self.target_list.current_key()):
                return
            state, result, display, fields = value
            self.target_selection = state
            self.target_result, self.target_display = result, display
            self.target_pending = False
            name = target.category(cat)[index]['name'] if index < len(target.category(cat)) else ''
            note = result.get('unavailable', '') or (display.binding.status if display else '')
            self.target_pane.show_display(display, name=name, note=note, keep_camera=False)
            self._show_fields(self.target_pane, target, result, fields, editable=True)
            previous_source_cat = self.source_rows_for[1]
            if self.source_for is not None and (self.source_result is None or previous_source_cat != self.source_category()
                                                or self.source_list.current_key() is None):
                self._fill_source()
            else:
                self._queue('source', force=True)
            self.update_buttons()

        def failed(exc):
            if (target, cat, index) == (self.target_for, self.cat, self.target_list.current_key()):
                self.target_pending = False
                self.target_pane.show_empty('Preview Unavailable', str(exc))
                self.update_buttons()
        self._jobs['target'] = self.page.run(work, done, failed, owners=(target,))

    def _preview_source(self):
        source, target_result = self.source_for, self.target_result
        cat, index = self.source_category(), self.source_list.current_key()
        if source is None or target_result is None or index is None:
            self.source_pending = target_result is None and source is not None and index is not None
            if source is not None and index is None:
                self.source_result = None
                self.source_pane.show_empty('No Source Part', 'Choose a source part on the left.')
            self.update_buttons()
            return
        overrides = dict(self.source_overrides.get((id(source), cat, index), {}))
        self.source_pane.set_note('Loading…')

        def work(context):
            from koctool.model.part_colour_transfer import import_colour_fields
            from koctool.model.part_preview import import_preview
            result = import_preview(source, target_result['state'], cat, index, context.cancelled,
                                    palette_overrides=overrides or None)
            context.check()
            display = build_display(result)
            try:
                fields = import_colour_fields(source, result['state']) if not result.get('unavailable') else ()
            except (ValueError, IndexError, KeyError):
                fields = ()
            return result, display, fields

        def done(value):
            if (source, cat, index, target_result) != (self.source_for, self.source_category(),
                                                       self.source_list.current_key(), self.target_result):
                return
            result, display, fields = value
            self.source_result, self.source_display = result, display
            self.source_pending = False
            rows = source.category(cat)
            name = rows[index]['name'] if index < len(rows) else ''
            note = result.get('unavailable', '') or (display.binding.status if display else '')
            self.source_pane.show_display(display, name=name, note=note)
            self._show_fields(self.source_pane, source, result, fields, editable=True)
            self.update_buttons()

        def failed(exc):
            if source is self.source_for and index == self.source_list.current_key():
                self.source_pending = False
                self.source_result = None
                self.source_pane.show_empty('Preview Unavailable', str(exc))
                self.update_buttons()
        self._jobs['source'] = self.page.run(work, done, failed, owners=(source,))

    def _show_fields(self, pane, assets, result, fields, *, editable):
        if pane.chips is None:
            return
        state = result['state']
        shown = []
        for key, kind, text, value, ref in fields:
            palette_key = f'{state.active}.{key}' if isinstance(key, int) else key
            shown.append((key, kind, text, state.palettes.get(palette_key, value), ref))
        tip = ('Edit this slot’s Default Color Preset (staged immediately)' if pane is self.target_pane else
               'Preview the source part with another colour (not imported)')
        pane.chips.show_fields(assets, shown, editable=editable and bool(shown), tooltip=tip)
        pane.chips.set_enabled(not self.page.porting)

    # --------------------------------------------------------------- colours
    def edit_colour(self, side, entry):
        key, kind, text, value, ref = entry
        target = side == 'target'
        assets = self.target_for if target else self.source_for
        result = self.target_result if target else self.source_result
        if assets is None or result is None or self.page.porting:
            return
        state = result['state']
        cat, index = state.active, state.choices.get(state.active)
        palette_key = f'{cat}.{key}' if isinstance(key, int) else key
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model.part_colour_transfer import menu_colour, raw_colour
        catalogue = EditTextCatalogue(assets) if ref is not None else None
        default = (lambda: menu_colour(assets, catalogue.default(ref), kind)) if ref is not None else None

        def preview(value):
            if target:
                self.target_palette = ((self.cat, self.target_list.current_key()), (palette_key, value))
                self._queue('target')
            else:
                self.source_overrides.setdefault((id(assets), self.source_category(), self.source_list.current_key()),
                                                 {})[palette_key] = value
                self._queue('source')

        before = dict(self.source_overrides.get((id(assets), self.source_category(), self.source_list.current_key()), {}))
        dialog = PaletteDialog(self, assets, kind, f'Default {text}', value, preview=preview, default=default)
        accepted = dialog.exec()
        if not target:
            key_ = (id(assets), self.source_category(), self.source_list.current_key())
            if not accepted:
                self.source_overrides[key_] = before
            self._queue('source')
            return
        self.target_palette = None
        if not accepted:
            self._queue('target')
            return
        if ref is None:
            self.target_palette = ((self.cat, self.target_list.current_key()), (palette_key, dialog.value))
            self._queue('target')
            self.window.toast('Skin preview changed: this game stores skin on the body type, not on each head.', 'info')
            return
        restore = dialog.action == 'restore'
        raw = catalogue.default(ref) if restore else raw_colour(assets, dialog.value)
        if catalogue.read(ref) == raw:
            self._queue('target')
            return
        part_key = ('part', cat, index)
        tracker = self.tracker

        def job(context, current):
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            from koctool.qt.pages.porter_common import add_executable, archive_change
            c = EditTextCatalogue(current)
            changes, plan, exe = c.stage_many({ref: raw}, restore=(ref,) if restore else ())
            if tracker is not None:
                # Row ownership is metadata on the staged entries; record it before they are installed.
                tracker.record_colours(part_key, {ref: raw}, changes)
            edits, files = archive_change(current.text, changes, plan)
            result = PortResult(f'Default {text} of {current.category(cat)[index]["name"]}', edits, files,
                                refreshed_assets(current, edits, exe),
                                notice=f'Default {text} {"restored" if restore else "changed"}.')
            return add_executable(result, current, exe)
        self.page.port(f'Default {text}', job)

    # ------------------------------------------------------------------ port
    def _flags(self):
        source_cat = self.source_category()
        cross = self.cat in (6, 17) and source_cat in (6, 17) and source_cat != self.cat
        unavailable = bool(self.source_result and self.source_result.get('unavailable') or
                           self.target_result and self.target_result.get('unavailable'))
        private = False
        if self.target_result and self.target_for is not None:
            from koctool.model.expanded_assets import is_added
            state = self.target_result['state']
            try:
                private = state.active in (*range(6, 15), 17, 19) and is_added(
                    self.target_for, state.active, state.choices.get(state.active, -1))
            except (ValueError, IndexError, KeyError):
                private = False
        return cross, unavailable, private

    def update_buttons(self):
        page = self.page
        cross, unavailable, private = self._flags()
        enabled = {'name': not cross, 'models': not (cross or unavailable or private),
                   'textures': not (cross or unavailable), 'colours': not unavailable}
        tips = {'models': 'Added parts reuse their existing fitted models. Import textures and colors for this part.'
                if private else None}
        for key, box in self.options.items():
            box.setEnabled(enabled[key] and not page.porting)
            if tips.get(key):
                box.setToolTip(tips[key])
        # (no Model for a body part — chest to boots, entrance shapes and attire — as Import from Another Game: its
        # fitted models stay; heads, belts and accessories keep it — the user, 2026-10-25: "Ok, remove the Model
        # option from the Porter's Parts tab too")
        from koctool.qt.pages.edit_mode_dialogs import BODY_PARTS
        self.options['models'].setVisible(self.cat not in BODY_PARTS)
        chosen = self.chosen()
        warning = self._outfit_warning()
        hint = warning
        if (not hint and self.cat == self.source_category() == 17 and self.source_for is not None
                and not self.source_list.rows() and not self.show_all_outfits.isChecked()):
            hint = 'No designs match this shape. Use Show All to browse other outfits.'
        self.outfit_hint.setText(hint)
        self.outfit_hint.setVisible(bool(hint))
        self.show_all_outfits.setEnabled(not page.porting)
        ready = (not warning and self.source_result is not None and self.target_result is not None
                 and not self.target_pending and not self.source_pending and page.target_ready() and not page.porting)
        assets_ok = bool(self.source_display and self.source_display.visible) and bool(
            self.target_display and self.target_display.visible or self.target_result and
            self.target_result.get('unavailable'))
        name_only = (chosen['name'] or chosen['colours']) and not chosen['models'] and not chosen['textures']
        can_port = ready and any(chosen.values()) and (assets_ok or name_only)
        self.port_button.setEnabled(bool(can_port))
        index = self.target_list.current_key()
        takes_new = self.profile is not None and addable(self.profile, self.cat)
        can_add = (ready and takes_new and not cross and index is not None
                   and bool(self.source_display and self.source_display.visible or name_only))
        self.add_button.setEnabled(bool(can_add))         # (always shown: the buttons stay where they are)
        self.port_button.setToolTip(warning or self._port_tip)
        self.add_button.setToolTip(warning or (self._add_tip if takes_new or self.profile is None else
                                               'This category takes no new parts (as in Edit Mode).'))
        can_reset = (self.tracker is not None and self.tracker.assets is self.target_for and index is not None
                     and not page.porting and page.target_ready())
        if can_reset:
            try:
                can_reset = self.tracker.can_reset(self.cat, index)
            except Exception:
                can_reset = False
        self._can_reset = bool(can_reset)
        self.files_button.setEnabled(bool(self.target_result and not self.target_result.get('unavailable')
                                          and self.target_result.get('entry') is not None and not page.porting))
        for pane in (self.source_pane, self.target_pane):
            pane.chips.set_enabled(not page.porting)
        if page.porting:
            self.port_button.setText('Porting…')
        else:
            short = GAME_SHORT.get(page.target.serial, '') if page.target else ''
            self.port_button.setText(f'Port To {short} Slot' if short else 'Port To Slot')

    def chosen(self):
        from koctool.qt.pages.edit_mode_dialogs import BODY_PARTS
        cross, unavailable, private = self._flags()
        values = {key: box.isChecked() for key, box in self.options.items()}
        if self.cat in BODY_PARTS:              # (a body part: never its model — no Model option for it)
            values['models'] = False
        if cross:
            values.update(name=False, models=False, textures=False, colours=True)
        if unavailable:
            values.update(models=False, textures=False, colours=False)
        if private:
            values['models'] = False
        return values

    def _update_writes(self):
        """What the port buttons write, on their hover (the paragraph under them is gone: the user, 2026-10-23)."""
        target = self.target_for
        archive, text = 'the part archive', 'the part catalogue'
        if target is not None:
            from pathlib import Path
            archive = target.archive
            text = Path(target.text.iso_key).name if target.text is not None else text
        writes = (f'Writes {archive} (models, textures) and {text} (name, default colors) in this project when you '
                  'apply the changes. Nothing touches a disc until you build.')
        self._port_tip = 'Convert and validate the selected source part into the selected target slot.\n' + writes
        self.port_button.setToolTip(self._port_tip)
        self._add_tip = ('Add the selected source part as a new part of this category, made from the selected target '
                         'slot as Edit Mode’s Add… makes one (its own textures where the game allows them).\n' + writes)
        self.add_button.setToolTip(self._add_tip)

    @staticmethod
    def _proposal_files(target, proposal):
        """A prepared import's archive edits and replaced files (complete sets, on ``target``)."""
        from koctool.projects.project_replacements import ArchiveEdit
        edits, files = {}, {}
        if proposal.text_plan is not None:
            text = target.text
            edits[text.iso_key] = ArchiveEdit(text.document, proposal.text_changes, text.game, None, text.baseline)
            files[text.iso_key] = proposal.text_plan
        if proposal.numbers:
            edits[target.iso_key] = ArchiveEdit(target.document, proposal.changes, target.game, None, target.baseline)
            files[target.iso_key] = proposal.plan
        if proposal.executable is not None and proposal.executable != target.executable:
            # e.g. opening a head category for an imported name/colour preset
            from koctool.projects.file_replacement import FileReplacement
            files[target.executable_key] = FileReplacement(proposal.executable)
        return edits, files

    @staticmethod
    def _notice(target, proposal, text):
        models = sum(target.files[n - 1].asset_type.family == 'model' for n in proposal.numbers)
        textures = sum(target.files[n - 1].asset_type.family == 'texture' for n in proposal.numbers)
        parts = []
        if models or textures:
            parts.append(f'{models} model(s) and {textures} texture file(s)')
        if proposal.colours:
            parts.append('Default Color presets')
        if proposal.names:
            parts.append('the part name')
        notice = f'{text}: ' + (', '.join(parts) or 'no changes') + '.'
        if proposal.normalized_vertex_colours:
            notice += ' Near-white vertex tints normalized (at most 2/255 RGB).'
        return notice

    def port(self):
        if not self.port_button.isEnabled():
            return
        options = self.chosen()
        source, source_result = self.source_for, self.source_result
        target_result = self.target_result
        cat, index = self.cat, self.target_list.current_key()
        name = source_result['state']
        source_name = source.category(name.active)[name.choices[name.active]]['name']
        part_key = ('part', cat, index)
        prepared_with = self.target_for

        def job(context, target):
            from koctool.model.edit_transfer import prepare_import
            from koctool.model.part_preview import import_preview
            result_for = target_result
            if target is not prepared_with:
                result_for = import_preview(target, target_result['state'], cat, index, context.cancelled)
            before = dict(target.replacements)
            proposal = prepare_import(target, result_for, source, source_result, progress=context.progress,
                                      **options)
            tracker = self.tracker
            if tracker is not None:
                # Tags the staged entries with this slot (used by status and Reset) before they are installed.
                tracker.record(part_key, proposal, before)
            edits, files = self._proposal_files(target, proposal)
            context.progress('Refreshing the project view…')
            return PortResult(f'Port {source_name}', edits, files, refreshed_assets(target, edits),
                              self._notice(target, proposal, f'Ported {source_name}'))
        self.page.port(f'Porting {source_name}', job, owners=(source,))

    def add_part(self):
        """The source part ported into a new record of this category: Edit Mode's Add… on the selected target slot
        (heads: their own head models; attire, entrance attire and KOC II belts: their own texture set where the game
        allows one), then the port into the new slot — one draft."""
        if not self.add_button.isEnabled():
            return
        options = self.chosen()
        source, source_result = self.source_for, self.source_result
        target_result = self.target_result
        cat, index = self.cat, self.target_list.current_key()
        state = source_result['state']
        source_name = source.category(state.active)[state.choices[state.active]]['name']
        template = self.target_for.category(cat)[index]['name']
        identity = None
        if cat == 0:
            from koctool.model.head_order import identities
            identity = identities(self.target_for.category(cat))[index]

        def job(context, target):
            from koctool.model.edit_mode_assets import EditModeAssets
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            from koctool.model.edit_transfer import prepare_import
            from koctool.model.part_preview import import_preview
            from koctool.qt.pages.edit_mode_dialogs import add_part_work
            base = index
            if identity is not None and target is not self.target_for:     # (made again on another project state)
                from koctool.model.head_order import identities
                base = identities(target.category(cat)).index(identity)
            own = separate_set(target, cat, base)
            name = new_part_name(source_name, template, target.profile == MODERN)
            context.progress('Creating and checking the new part…')
            edits, files, new_index = add_part_work(target, EditTextCatalogue(target), cat, base, name, own)
            context.progress('Reading the new part…')
            added = EditModeAssets.open(context.iso, {**context.edits, **edits}, {**context.files, **files},
                                        include_presets=False)
            result_for = import_preview(added, target_result['state'], cat, new_index, context.cancelled)
            chosen = dict(options)
            if not own:     # (it shares the template's models and textures: those stay the template's)
                chosen.update(models=False, textures=False)
            elif cat != 0:  # (added attire reuses the fitted models)
                chosen['models'] = False
            before = dict(added.replacements)
            proposal = prepare_import(added, result_for, source, source_result, progress=context.progress, **chosen)
            tracker = self.tracker
            if tracker is not None:
                tracker.record(('part', cat, new_index), proposal, before)
            port_edits, port_files = self._proposal_files(added, proposal)
            edits.update(port_edits)
            files.update(port_files)
            context.progress('Refreshing the project view…')
            result = PortResult(f'Add {source_name}', edits, files, refreshed_assets(added, port_edits),
                                self._notice(added, proposal, f'Added {source_name} as a new part'))
            result.after_commit = lambda: setattr(self, 'select_after', (cat, new_index))
            return result
        self.page.port(f'Adding {source_name}', job, owners=(source,))

    def can_reset(self):
        """The selected slot differs from the disc (More… › Reset this slot)."""
        self.update_buttons()
        return self._can_reset

    def removable(self):
        """The selected target slot is a part this project added (More… › Remove this part)."""
        target, index = self.target_for, self.target_list.current_key()
        if target is None or index is None or self.page.porting:
            return False
        from koctool.model.expanded_assets import is_added
        try:
            return bool(is_added(target, self.cat, index))
        except (ValueError, IndexError, KeyError):
            return False

    def remove_part(self):
        """Remove a part the project added (Edit Mode's Delete record), as a draft; asked first."""
        if not self.removable():
            return
        cat, index = self.cat, self.target_list.current_key()
        name = self.target_for.category(cat)[index]['name']
        if self.window.ask('Remove Part', f'Remove “{name}”, a part added to this project?\n\nLinks are remapped; asset '
                           'files created for it stay in the archive. Apply changes to remove it from the project.',
                           ('Remove', 'Cancel'), 1) != 0:
            return

        def job(context, target):
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            from koctool.model.part_deletions import prepare
            from koctool.projects.project_replacements import ArchiveEdit
            changes, plan, _ = prepare(EditTextCatalogue(target), cat, index)
            text = target.text
            edits = {text.iso_key: ArchiveEdit(text.document, changes, text.game, None, text.baseline)}
            # (the project read again for the target: the removed record's links are remapped)
            result = PortResult(f'Remove {name}', edits, {text.iso_key: plan}, None, notice=f'{name} removed.')
            result.after_commit = lambda: setattr(self, 'select_after', (cat, max(0, index - 1)))
            return result
        self.page.port(f'Removing {name}', job)

    def reset(self):
        tracker, index, cat = self.tracker, self.target_list.current_key(), self.cat
        if tracker is None or index is None or not self.can_reset():
            return
        name = self.target_for.category(cat)[index]['name']
        if self.window.ask('Reset Slot', f'Restore “{name}” to its original models, textures, name and colours?',
                           ('Reset', 'Cancel'), 1) != 0:
            return

        def job(context, target):
            from koctool.qt.pages.porter_common import archive_change
            current = tracker
            if current.assets is not target:      # (made again on another project state: Apply after another page's)
                current = part_changes(target)
            edits, files = {}, {}
            for source, changes, plan in current.prepare_reset(cat, index):
                e, f = archive_change(source, changes, plan)
                edits.update(e)
                files.update(f)
            if not edits:
                return None
            return PortResult(f'Reset {name}', edits, files, refreshed_assets(target, edits),
                              notice=f'{name} restored to the original.')
        self.page.port(f'Resetting {name}', job)

    def variations(self):
        if self.target_result is None or self.target_for is None:
            return
        from koctool.qt.pages.porter_variations import VariationsDialog
        dialog = VariationsDialog(self, self.target_for, self.target_result)
        try:
            dialog.exec()
        finally:
            # (gone once closed — its 3D views with it, its job stopped first: every window opened stayed, hidden)
            if dialog.job is not None:
                dialog.job.cancel()
            dialog.deleteLater()
