"""Appearance tab: native part menus (Match / Entrance, or Red/Green's four pages),
part groups, palette chips, sunglasses and entrance accessories."""
import copy

from PyQt6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from koctool.qt.pages import wrestler_data as data
from koctool.qt.pages.game_labels import appearance_caption, attire_page, colour_name
from koctool.qt.pages.wrestler_widgets import (EXTRAS_WIDTH, FRAME_GAP, FRAME_PADDING, LABEL_WIDTH, TAB_MARGINS,
                                               FieldRow, OptionCombo, OverlayScrollArea, PaletteChip, Segmented,
                                               chip_rgb)
from koctool.qt.widgets import Card, button, label

MODERN_PAGES = (('Match', (0, 1, 2, 3, 4, 'glasses.MATCH', 6, 7, 8, 9, 10, 11, 12, 13, 14)),
                ('Entrance', (15, 16, 17, 'glasses.ENTRANCE', 'entrance.19', 'entrance.20', 'sound:entrance.21',
                              'sound:entrance.22', 'sound:entrance.23', 'sound:entrance.24')))
LEGACY_PAGES = (('Face / Other', ((0, 'Face'), (1, 'Stance'), (2, 'Body'), (3, 'Height'), (4, 'Costume'),
                                  'glasses.MATCH', 'base')),
                ('Upper Body', ((6, 'Chest'), (7, 'Right Elbow'), (8, 'Left Elbow'), (9, 'Right Hand'),
                                (10, 'Left Hand'))),
                ('Lower Body', ((11, 'Waist'), (12, 'Right Knee'), (13, 'Left Knee'), (14, 'Feet'))),
                ('Entrance', ((15, 'Face'), (16, 'Entrance Type'), (17, 'Costume'), 'entrance.18', 'sound:entrance.19',
                              'sound:entrance.20', 'sound:entrance.21', 'sound:entrance.22')))
GROUPED = (0, 6, 9, 10, 11)
LABEL = LABEL_WIDTH          # same label column as Profile
STORED = -10_000          # option value for a stored selection outside the menu


class AppearanceTab(QWidget):
    title = 'Appearance'
    preview = True

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.profile = None
        self.captions = None    # game_labels.generation the rows were built with
        self.rows = {}          # cat -> dict(row, part, group, chips host, chips)
        self.detail_rows = {}   # detail key -> dict(row, control)
        self.page_index = 0
        self.original = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*TAB_MARGINS)
        outer.setSpacing(FRAME_GAP)
        top = self.top = QHBoxLayout()
        self.pages = Segmented()
        self.pages.changed.connect(self._page_changed)
        top.addWidget(self.pages)
        top.addStretch(1)
        self.reset_button = button('Reset appearance', 'undo', variant='ghost', clicked=self.reset_appearance,
                                   tooltip='Restore every part and colour of this attire to the game default')
        top.addWidget(self.reset_button)
        outer.addLayout(top)
        self.message = label('', 'warning', wrap=True)
        self.message.setVisible(False)
        outer.addWidget(self.message)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.note = label('Colour chips open the native palette (colour and shade). Locked parts belong to a '
                          'linked garment; change the parent garment instead.', 'faint', wrap=True)
        outer.addWidget(self.note)

    def page_specs(self):
        """(page name, entries) per page of the game's appearance menu."""
        return MODERN_PAGES if self.page.modern else LEGACY_PAGES

    @property
    def koc2_menu(self):
        """KOC II's menu: part groups (native submenus) beside the parts, and the face and body colours on
        their own rows' chips. Red / Green's has plain part lists and a base-colours row."""
        return self.page.modern

    def _new_page(self):
        """(the widget of one page for the page stack, the frame its rows are added to)."""
        scroll = OverlayScrollArea()
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(FRAME_GAP)
        card = Card(padding=FRAME_PADDING, spacing=2)
        column.addWidget(card)
        column.addStretch(1)
        scroll.setWidget(holder)
        return scroll, card

    def entrance_active(self):
        names = [name for name, _ in self.page_specs()]
        return 0 <= self.page_index < len(names) and names[self.page_index] == 'Entrance'

    def _page_changed(self, index):
        self.page_index = index
        self.stack.setCurrentIndex(index)
        self.page.request_preview()

    # --------------------------------------------------------------- build
    def load(self):
        from koctool.qt.pages import game_labels
        page = self.page
        if (self.profile, self.captions) != (page.model.profile, game_labels.generation):
            self._build()
        self.refresh()

    def _build(self):
        from koctool.qt.pages import game_labels
        page = self.page
        self.profile = page.model.profile
        self.captions = game_labels.generation
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.deleteLater()
        self.rows, self.detail_rows = {}, {}
        pages = self.page_specs()
        from koctool.model.wrestler_appearance import ENTRANCE_LABELS, MATCH_LABELS
        assets = page.model.assets
        for name, entries in pages:
            scroll, card = self._new_page()
            for entry in entries:
                if isinstance(entry, tuple):
                    cat, title = entry
                elif isinstance(entry, int):
                    cat, title = entry, (ENTRANCE_LABELS if entry >= 15 else MATCH_LABELS)[entry]
                elif entry == 'base':
                    self._base_colours(card)
                    continue
                elif entry.startswith('sound:'):
                    self._detail_row(card, entry[6:], sound=True)
                    continue
                else:
                    self._detail_row(card, entry)
                    continue
                if not assets.category(cat):
                    continue
                self._part_row(card, cat, title)
            self.stack.addWidget(scroll)
        self.page_index = min(self.page_index, len(pages) - 1)
        # KOC II's attire page names (試合用 / 入場用, read from the game) with the English on hover.
        shown = [attire_page(name, page.modern) for name, _ in pages]
        self.pages.set_labels([text for text, _ in shown], self.page_index)
        for widget, (_, tip) in zip(self.pages.buttons, shown):
            widget.setToolTip(tip or '')
        # Equal-size page buttons. KOC II colours its two attires like the game (試合用 red, 入場用 green); Red /
        # Green's four pages are plain buttons.
        self.pages.style_buttons(['green' if name == 'Entrance' else 'red' for name, _ in pages] if page.modern
                                 else ())
        self.pages.setVisible(len(pages) > 1)       # one page (a referee's attire): nothing to switch between
        self.stack.setCurrentIndex(self.page_index)

    def _part_row(self, card, cat, title):
        page = self.page
        controls = []
        group = None
        if self.koc2_menu and cat in GROUPED:
            group = OptionCombo((), None, minimum_width=80)
            group.setToolTip('Part group (native submenu)')
            group.value_changed.connect(lambda v, c=cat: self._group_selected(c, v))
            controls.append(group)
        part = OptionCombo((), None, minimum_width=120)
        part.value_changed.connect(lambda v, c=cat: self._part_selected(c, v))
        controls.append(part)
        shown, tip = appearance_caption(cat, title, page.modern)
        row = FieldRow(shown, *controls, label_width=LABEL, extras_width=EXTRAS_WIDTH, tooltip=tip)
        if group is not None:
            row.body.setStretch(0, 2)
            row.body.setStretch(1, 3)
        chips = QHBoxLayout()
        chips.setSpacing(4)
        holder = QWidget()
        holder.setLayout(chips)
        chips.setContentsMargins(0, 0, 0, 0)
        row.add_extra(holder)
        row.reset_requested.connect(lambda c=cat: self.reset_category(c))
        card.add(row)
        self.rows[cat] = dict(row=row, part=part, group=group, chips=chips, chip_host=holder, chip_map={}, signature=None)

    def _base_colours(self, card):
        """Red/Green edit the base colours (face palette) on their own row."""
        chips = QHBoxLayout()
        chips.setSpacing(4)
        holder = QWidget()
        holder.setLayout(chips)
        chips.setContentsMargins(0, 0, 0, 0)
        shown, tip = appearance_caption('base', 'Base Colours', self.page.modern,
                                        'Red/Green face base colours: skin, hair and eyes, then the face pattern '
                                        'colours.')
        row = FieldRow(shown, holder, label_width=LABEL, tooltip=tip)
        row.reset_requested.connect(lambda: self.reset_category(0, parts=False))
        card.add(row)
        self.rows['base'] = dict(row=row, part=None, group=None, chips=chips, chip_host=holder, chip_map={},
                                 signature=None)

    def _detail_row(self, card, key, *, sound=False):
        page = self.page
        field = page.field(key)
        if field is None:
            return
        control = OptionCombo(field.options, page.value('detail', key), minimum_width=120)
        control.value_changed.connect(lambda v, k=key: self._detail_selected(k, v))
        title = {'glasses.MATCH': 'Sunglasses', 'glasses.ENTRANCE': 'Sunglasses'}.get(key, field.label)
        shown, tip = appearance_caption(key, title, page.modern,
                                        'Sunglasses need a face that supports them.' if key.startswith('glasses.')
                                        else None)
        row = FieldRow(shown, control, label_width=LABEL, extras_width=EXTRAS_WIDTH, tooltip=tip)
        chips = QHBoxLayout()
        chips.setSpacing(4)
        holder = QWidget()
        holder.setLayout(chips)
        chips.setContentsMargins(0, 0, 0, 0)
        row.add_extra(holder)
        if sound:
            from koctool.qt.pages.wrestler_forms import sound_player
            chips.addWidget(sound_player(page).button(key))
        row.reset_requested.connect(lambda k=key: self.reset_detail(k))
        card.add(row)
        cat = 5 if key == 'glasses.MATCH' else 18 if key == 'glasses.ENTRANCE' else None
        entry = dict(row=row, control=control, chips=chips, chip_host=holder, chip_map={}, signature=None, cat=cat,
                     sound=sound)
        self.detail_rows[key] = entry

    # ------------------------------------------------------------- refresh
    def refresh(self):
        page = self.page
        state = page.selection()
        enabled = state is not None
        self.message.setVisible(not enabled)
        self.message.setText(page.selection_error)
        self.stack.setEnabled(enabled)
        self.reset_button.setEnabled(enabled and page.default_selection() is not None)
        if not enabled:
            return
        from koctool.model.wrestler_appearance import locked_parts, part_groups, part_label, part_rows
        assets = page.model.assets
        try:
            locked = locked_parts(assets, state)
        except (ValueError, IndexError, KeyError):
            locked = set()
        base, default = page.base_selection, page.default_selection()
        for cat, entry in self.rows.items():
            if cat == 'base':
                self._sync_chips(entry, 0, state, locked)
                self._paint(entry['row'], 0, state, base, default, parts=False)
                continue
            try:
                rows = part_rows(assets, state, cat)
            except (ValueError, IndexError, KeyError):
                rows = []
            index = state.choices.get(cat)
            group = entry['group']
            if group is not None:
                groups = part_groups(assets, cat, rows)
                selected = next((key for key, (_, items) in groups.items() if any(i == index for i, _ in items)),
                                next(iter(groups), None))
                keys = list(groups)
                group.set_options([(n, title) for n, (title, _) in enumerate(groups.values())],
                                  keys.index(selected) if selected in groups else None)
                group.setEnabled(cat not in locked and bool(rows))
                entry['groups'] = list(groups.values())
                if selected is not None:
                    rows = groups[selected][1]
            options = [(i, part_label(assets, state, cat, i, r)) for i, r in rows]
            if index is None or not any(i == index for i, _ in rows):
                text = (assets.category(16)[0]['name'] if cat == 17 and state.outfit_shape == 0 else 'Stored selection')
                options.append((STORED, text))
                value = STORED
            else:
                value = index
            entry['part'].set_options(options, value)
            entry['part'].setEnabled(cat not in locked and bool(rows))
            entry['part'].setToolTip('Locked by the linked garment.' if cat in locked else entry['part'].current_tip())
            if not (cat == 0 and not self.koc2_menu):
                self._sync_chips(entry, cat, state, locked)
            self._paint(entry['row'], cat, state, base, default)
        self._sync_details(state)

    def _paint(self, row, cat, state, base, default, *, parts=True):
        assets = self.page.model.assets
        keys = data.palette_keys((state, base, default), cat)

        def signature(s):
            if s is None:
                return None
            return ((data.part_value(s, cat) if parts else None), data.palette_value(assets, s, cat, keys))
        current = signature(state)
        before = signature(base)
        original = signature(default)
        changed = current != before
        applied = original is not None and before != original
        row.set_state('changed' if changed else 'applied' if applied else '', original is not None and current != original)

    # -------------------------------------------------------------- chips
    def _controls(self, cat, state):
        from koctool.model.edit_catalog import CATEGORY_SLOTS
        assets = self.page.model.assets
        if cat in (0, 15):
            from koctool.model.head_defaults import head_menu_colours
            return tuple(head_menu_colours(assets, state, cat))
        if cat == 2:
            return (('skin', 'skin', 'Skin'),) if self.koc2_menu else ()
        if cat in CATEGORY_SLOTS:
            from koctool.model.edit_palette_links import part_colour_channels
            with assets.catalogue():
                channels = part_colour_channels(assets.profile, state, cat)
            return tuple((f'{cat}.{i}', 'fabric', f'Colour {i + 1}') for i in range(2) if channels[i] >= 0)
        if cat in (5, 18) and self.page.modern and state.head_flags[int(cat == 18)] & 1:
            slot = int(cat == 18)
            return ((f'mask{slot}.0', 'fabric', 'Lenses'), (f'mask{slot}.1', 'fabric', 'Frame'),
                    (f'opacity{slot}', 'opacity', 'Opacity'))
        return ()

    def _sync_chips(self, entry, cat, state, locked):
        assets = self.page.model.assets
        try:
            controls = tuple(dict.fromkeys(self._controls(cat, state)))
        except (ValueError, IndexError, KeyError):
            controls = ()
        signature = (id(assets), controls)
        if entry['signature'] != signature:
            while entry['chips'].count():
                item = entry['chips'].takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            entry['chip_map'] = {}
            for key, kind, text in controls:
                text = colour_name(text, self.page.modern)
                chip = self._make_chip(cat, key, kind, text, state)
                entry['chips'].addWidget(chip)
                entry['chip_map'][key] = chip
            entry['chips'].addStretch(1)
            entry['signature'] = signature
        for key, chip in entry['chip_map'].items():
            if chip.kind == 'opacity':
                value = state.mask_alpha[int(cat == 18)]
                detail = 'glasses_alpha.' + ('ENTRANCE' if cat == 18 else 'MATCH')
                value = int(self.page.work.details.get(detail, value))
            else:
                value = state.palettes.get(key, 0)
            chip.set(value, assets)
            chip.setEnabled(cat not in locked)

    def _make_chip(self, cat, key, kind, text, state):
        page = self.page
        assets = page.model.assets
        opacity_slot = int(cat == 18) if kind == 'opacity' else None
        memo = {}

        def default():
            from koctool.model.wrestler_appearance import default_palette
            selection = page.selection()
            if opacity_slot is not None:
                return default_palette(assets, selection, cat, f'mask{opacity_slot}.2', 'fabric') >> 8
            return default_palette(assets, selection, cat, key, kind)

        def opacity_rgb():
            selection = page.selection()
            return chip_rgb(assets, 'fabric', selection.palettes.get(f'mask{opacity_slot}.0', 0))

        def command(value, action):
            if action == 'begin':
                memo['original'] = copy.deepcopy(page.selection())
                memo['alpha'] = page.work.details.get('glasses_alpha.' + ('ENTRANCE' if opacity_slot else 'MATCH'))
                return True
            original = memo.get('original')
            if original is None:
                return
            if action == 'cancel':
                page.set_selection(original)
                if opacity_slot is not None and memo.get('alpha') is not None:
                    page.set_values('detail', {'glasses_alpha.' + ('ENTRANCE' if opacity_slot else 'MATCH'): memo['alpha']},
                                    strict=False)
                return
            state = copy.deepcopy(original)
            if opacity_slot is not None:
                alpha = list(state.mask_alpha)
                alpha[opacity_slot] = value
                state.mask_alpha = tuple(alpha)
                page.set_values('detail', {'glasses_alpha.' + ('ENTRANCE' if opacity_slot else 'MATCH'): value},
                                strict=False)
            else:
                try:
                    with assets.catalogue():
                        state.select_palette(assets.profile, key, value)
                except (ValueError, IndexError, KeyError) as exc:
                    page.window.toast(str(exc), 'warning')
                    return
            page.set_selection(state)
        return PaletteChip(assets, kind, text, 0, command, default=default,
                           opacity_rgb=opacity_rgb if kind == 'opacity' else None)

    # ------------------------------------------------------------ details
    def _sync_details(self, state):
        page = self.page
        assets = page.model.assets
        from koctool.model.edit_mode import legacy_entrance_glasses, sunglasses_supported
        from koctool.model.expanded_assets import head_sources
        available = [False, False]
        try:
            heads = head_sources(assets)
            for slot, head in enumerate((state.head, state.entrance_head)):
                available[slot] = head in heads and sunglasses_supported(assets.profile, state.head_flags[slot])
        except (ValueError, IndexError, KeyError):
            pass
        defaults = page.defaults[1] if page.defaults else None
        for key, entry in self.detail_rows.items():
            field = page.field(key)
            if field is None:
                continue
            value = page.value('detail', key)
            options = list(field.options)
            if key == 'entrance.18' and not page.modern and not available[1]:
                options = [(n, text) for n, text in options if not legacy_entrance_glasses(assets.profile, n)
                           or n == value]
            entry['control'].set_options(options, value)
            if key.startswith('glasses.'):
                slot = int(key.endswith('ENTRANCE'))
                entry['control'].setEnabled(available[slot])
                entry['control'].setToolTip(entry['control'].current_tip() if available[slot] else
                                            'The selected face does not support sunglasses.')
            cat = entry['cat']
            if cat is not None:
                self._sync_chips(entry, cat, state, set())
            keys = [key] + ([key.replace('glasses.', 'glasses_alpha.')] if key.startswith('glasses.') else [])
            base = page.base_details
            current = page.work.details
            changed = any(str(current.get(k)) != str(base.get(k)) for k in keys)
            applied = defaults is not None and any(str(base.get(k)) != str(defaults.get(k)) for k in keys)
            resettable = defaults is not None and any(str(current.get(k)) != str(defaults.get(k)) for k in keys)
            if cat is not None:
                keys_palette = data.palette_keys((state, page.base_selection), cat)
                pal_now = data.palette_value(assets, state, cat, keys_palette)
                if page.base_selection is not None:
                    changed = changed or pal_now != data.palette_value(assets, page.base_selection, cat, keys_palette)
                default_state = page.default_selection()
                if default_state is not None:
                    pal_default = data.palette_value(assets, default_state, cat, keys_palette)
                    resettable = resettable or pal_now != pal_default
                    if page.base_selection is not None:
                        applied = applied or data.palette_value(assets, page.base_selection, cat, keys_palette) != pal_default
            entry['row'].set_state('changed' if changed else 'applied' if applied else '', resettable)
        if any(entry.get('sound') for entry in self.detail_rows.values()):
            from koctool.qt.pages.wrestler_forms import sound_player
            sound_player(page).refresh()

    def _detail_selected(self, key, value):
        page = self.page
        page.set_values('detail', {key: value})
        page.request_preview()

    # ------------------------------------------------------------ editing
    def _part_selected(self, cat, index):
        page = self.page
        if index == STORED:
            self.refresh()
            return
        state = page.selection()
        if state is None or state.choices.get(cat) == index:
            return
        try:
            new = data.select_part(page.model, state, cat, index)
        except (ValueError, IndexError) as exc:
            page.window.toast(str(exc), 'warning')
            self.refresh()
            return
        page.set_selection(new)

    def _group_selected(self, cat, number):
        groups = self.rows[cat].get('groups') or []
        if 0 <= number < len(groups):
            _, rows = groups[number]
            if rows:
                self._part_selected(cat, rows[0][0])

    def reset_category(self, cat, *, parts=True):
        page = self.page
        state, default = page.selection(), page.default_selection()
        if state is None or default is None:
            return
        try:
            if parts:
                new, alphas = data.reset_parts(page.model.assets, state, default, [cat])
            else:
                new = copy.deepcopy(state)
                for colour in data.palette_keys((state, default), cat):
                    if colour in default.palettes:
                        new.palettes[colour] = default.palettes[colour]
                    else:
                        new.palettes.pop(colour, None)
                alphas = {}
        except (ValueError, IndexError, KeyError) as exc:
            page.window.toast(str(exc), 'warning')
            return
        page.set_selection(new)
        if alphas:
            page.set_values('detail', alphas, strict=False)

    def reset_detail(self, key):
        page = self.page
        if page.defaults is None:
            return
        defaults = page.defaults[1]
        changes = {key: defaults.get(key)}
        if key.startswith('glasses.'):
            alpha = key.replace('glasses.', 'glasses_alpha.')
            if alpha in defaults:
                changes[alpha] = defaults[alpha]
        page.set_values('detail', {k: v for k, v in changes.items() if v is not None}, strict=False)
        cat = self.detail_rows.get(key, {}).get('cat')
        if cat is not None:
            self.reset_category(cat, parts=False)
        page.request_preview()

    def reset_appearance(self):
        page = self.page
        default = page.default_selection()
        if default is None or page.selection() is None:
            return
        state = copy.deepcopy(default)
        page.set_selection(state)
        details = page.defaults[1]
        restore = {k: details[k] for k in self.detail_rows if k in details}
        restore.update({k.replace('glasses.', 'glasses_alpha.'): details[k.replace('glasses.', 'glasses_alpha.')]
                        for k in self.detail_rows if k.startswith('glasses.')
                        and k.replace('glasses.', 'glasses_alpha.') in details})
        if restore:
            page.set_values('detail', restore, strict=False)
        page.request_preview()
