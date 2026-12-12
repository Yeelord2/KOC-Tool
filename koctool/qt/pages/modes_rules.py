"""Rule-set editing shared by the Match Rules and Title Matches pages.

``RulesetPanel`` lists the rule sets of one mode (Exhibition styles, Survival
files, Match Maker shows/titles, Title Match presets and final overrides) with
the 30-rule form, lock mask, availability and Match Maker option flags inline.
``TitleLinksPanel`` assigns Title Match presets to championships.

Both work on a *working* ``MatchRulesRecords`` owned by the page (``host.rules()``)
and change it through ``host.rules_action(fn)``. ``rules_drafts`` turns that
working copy into field-level drafts and ``rules_rebase`` replays them on a
freshly loaded model, so applying after another editor never loses either edit.
"""
import copy

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QLineEdit, QScrollArea, QSplitter, QTabWidget, QVBoxLayout,
                             QWidget)

from koctool.model.match_rules_records import COUNTS, MODES
from koctool.model.survival_rules import LABELS
from koctool.qt.pages.modes_common import (AVAILABLE, HIDDEN, UNLOCK, Column, HighlightRow, NoWheelCombo, RecordTable,
                                           detail_header, mark_changed, mono, note, section, set_badge)
from koctool.qt.widgets import Card, button, hbox, label, tool_button

STYLE_AVAILABILITY = ((0, 'Available (0000)'), (1, 'Unlockable (0001)'), (2, 'Hidden (0002)'),
                      (3, 'Hidden (0003)'), (255, 'Original game flags'))
LOCK_TIP = ('Locked (○): this rule is fixed for the rule set; the game does not let the player change it '
            'before the match.')
KIND_ORDER = {'style': 0, 'preset': 1, 'override': 2, 'text': 3}


def rule_state(flag):
    if flag is None:
        return None
    return AVAILABLE if flag == 0 else UNLOCK if flag == 1 else HIDDEN


# ------------------------------------------------------------- draft helpers
def clone_rules(records):
    c = copy.copy(records)
    c.cells, c.saved = dict(records.cells), dict(records.saved)
    c.sets, c.copy_sources, c.history = list(records.sets), dict(records.copy_sources), []
    return c


def rules_drafts(records):
    """Field-level drafts: changed cells (old, new) plus presets created by Duplicate / link changes."""
    if records is None or not records.dirty:
        return {}
    base = records.saved['storage', 'count', 0]
    presets = tuple((i, records.copy_sources.get(i, 1)) for i in range(base, records.preset_count))
    created = {f'preset:{i}' for i, _ in presets}
    cells = {k: (records.saved.get(k), v) for k, v in records.cells.items()
             if k[0] in created or records.saved.get(k) != v}
    return {'base_count': base, 'presets': presets, 'cells': cells}


def rules_rebase(fresh, drafts):
    """Replay ``drafts`` on a clone of ``fresh``; ValueError when another editor changed the same cell."""
    r = clone_rules(fresh)
    if not drafts:
        return r
    base = drafts['base_count']
    if drafts['presets'] and fresh.preset_count != base:
        raise ValueError('Another editor added rule presets. Reload before changing these links.')
    for index, source in drafts['presets']:
        key = f'preset:{source}' if any(e.key == f'preset:{source}' for e in r.sets) else 'preset:1'
        r.duplicate(r.entry(key))
        r.copy_sources[index] = source
    for k, (old, new) in drafts['cells'].items():
        if k[0].startswith('preset:') and int(k[0].split(':')[1]) >= base:
            r.cells[k] = new
            continue
        if k not in r.cells:
            raise ValueError('A rule field no longer exists. Reload Match Rules.')
        if fresh.cells.get(k) not in (old, new):
            raise ValueError('This rule changed in another editor. Reload before changing it again.')
        r.cells[k] = new
    return r


# ----------------------------------------------------------------- rule form
class RuleForm(QWidget):
    """Thirty rule rows: label, value, Locked flag and per-row reset."""
    value_changed = pyqtSignal(int, str)
    lock_changed = pyqtSignal(int, bool)
    reset_requested = pyqtSignal(int)

    def __init__(self, *, resets=True, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        holder = QWidget()
        grid = QVBoxLayout(holder)
        grid.setContentsMargins(0, 0, 6, 0)
        grid.setSpacing(2)
        self.rows, self.combos, self.locks, self.resets = [], [], [], []
        for f, title in enumerate(LABELS):
            row = HighlightRow()
            name = label(title, 'muted')
            name.setFixedWidth(170)
            row.row.addWidget(name)
            combo = NoWheelCombo()
            combo.currentTextChanged.connect(lambda text, f=f: self.value_changed.emit(f, text))
            row.row.addWidget(combo, 1)
            lock = QCheckBox('Locked')
            lock.setToolTip(LOCK_TIP)
            lock.clicked.connect(lambda on, f=f: self.lock_changed.emit(f, on))
            row.row.addWidget(lock)
            reset = tool_button('undo', 'Reset this rule to its loaded value',
                                lambda _=False, f=f: self.reset_requested.emit(f))
            reset.setProperty('reset', 'true')      # (a row's reset arrow: flat, theme)
            row.row.addWidget(reset)
            reset.setVisible(resets)    # after parenting, or it would open as its own window
            grid.addWidget(row)
            self.rows.append(row)
            self.combos.append(combo)
            self.locks.append(lock)
            self.resets.append(reset)
        grid.addStretch(1)
        scroll.setWidget(holder)
        outer.addWidget(scroll)

    def fill(self, f, items, current, locked, changed, *, enabled=True, lock_enabled=True):
        combo = self.combos[f]
        combo.set_items(items, current)
        combo.setEnabled(enabled)
        lock = self.locks[f]
        lock.blockSignals(True)
        lock.setChecked(bool(locked))
        lock.blockSignals(False)
        lock.setEnabled(lock_enabled)
        self.rows[f].set_changed(changed)
        self.resets[f].setEnabled(bool(changed))

    def set_enabled(self, enabled):
        for widget in (*self.combos, *self.locks):
            widget.setEnabled(enabled)


# -------------------------------------------------------------- rule sets
class RulesetPanel(QWidget):
    def __init__(self, host, mode, parent=None):
        super().__init__(parent)
        self.host, self.mode, self.key = host, mode, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        layout.addWidget(splitter, 1)

        left = Card(padding=12, spacing=8)
        left.add(section(f'{mode} rule sets'))
        columns = [Column('id', 'ID', 54, mono=True), Column('name', 'Rule Set', stretch=True),
                   Column('mask', 'Lock Mask', 84, mono=True, align='center'),
                   Column('availability', 'Availability', 196, check=True, status=True,
                          tip='Configuration availability (rule styles). Click the box to cycle.')]
        self.table = RecordTable(columns, placeholder='Search rule sets', multi=False, legend=('changed', 'hidden'),
                                 filters=(('All', None),
                                          ('Available', lambda r: r['flag'] == 0),
                                          ('Unlockable', lambda r: r['flag'] == 1),
                                          ('Hidden', lambda r: r['flag'] in (2, 3))) if mode == MODES[0] else (),
                                 count_text='{shown} of {total} rule sets')
        self.table.selection_changed.connect(self.selected)
        self.table.check_clicked.connect(self.cycle)
        if mode != MODES[0]:
            self.table.view.setColumnHidden(3, True)
        left.add(self.table)
        self.rounds = None
        if mode == MODES[0]:
            self.rounds = NoWheelCombo()
            self.rounds.currentIndexChanged.connect(self.change_rounds)
            self.rounds.setToolTip('Rounds used by Pancrase-style title matches (stored with the rule styles).')
            left.add(hbox(label('Pancrase title rounds', 'muted'), self.rounds, 'stretch'))
        splitter.addWidget(left)

        right = Card(padding=14, spacing=8)
        head, self.title, self.subtitle, badges, _ = detail_header('Select a Rule Set')
        self.kind_badge = label('', 'badge')
        badges.addWidget(self.kind_badge)
        right.add(head)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addWidget(label('Lock mask', 'muted'))
        self.mask = QLineEdit()
        self.mask.setFont(mono())
        self.mask.setFixedWidth(100)
        self.mask.setMaxLength(10)
        self.mask.setToolTip('30-bit lock mask in hexadecimal (00000000–3FFFFFFF); bit n locks rule n.')
        self.mask.returnPressed.connect(self.apply_mask)
        controls.addWidget(self.mask)
        self.mask_button = button('Apply mask', 'check', clicked=self.apply_mask)
        controls.addWidget(self.mask_button)
        controls.addSpacing(12)
        self.availability_label = label('Availability', 'muted')
        controls.addWidget(self.availability_label)
        self.availability = NoWheelCombo()
        self.availability.setMinimumContentsLength(20)
        self.availability.addItems([text for _, text in STYLE_AVAILABILITY])
        self.availability.setToolTip('Whether this rule style can be chosen in Configuration.')
        self.availability.currentIndexChanged.connect(self.change_availability)
        controls.addWidget(self.availability)
        controls.addStretch(1)
        self.duplicate_button = button('Duplicate', 'copy', clicked=self.duplicate,
                                       tooltip='Copy this Title Match preset into a new custom preset (up to 256).')
        controls.addWidget(self.duplicate_button)
        self.reset_button = button('Reset rule set', 'undo', variant='ghost', clicked=self.reset_set,
                                   tooltip='Discard unapplied edits to this rule set')
        controls.addWidget(self.reset_button)
        right.body.addLayout(controls)
        self.tabs = QTabWidget()
        self.form = RuleForm()
        self.form.value_changed.connect(self.change_value)
        self.form.lock_changed.connect(self.change_lock)
        self.form.reset_requested.connect(self.reset_field)
        self.tabs.addTab(self.form, 'Rules')
        options = QWidget()
        column = QVBoxLayout(options)
        column.setContentsMargins(0, 8, 0, 0)
        self.options_note = note('', 'faint')
        column.addWidget(self.options_note)
        self.options = RecordTable([Column('rule', 'Rule', 170), Column('option', 'Option', stretch=True),
                                    Column('enabled', 'Offered', 110, check=True, status=True,
                                           tip='Whether Match Maker offers this option for the rule. Click to toggle.'),
                                    Column('flag', 'Stored', 70, mono=True, align='center')],
                                   placeholder='Search options', multi=False, count_text='{shown} of {total} options')
        self.options.check_clicked.connect(self.toggle_option)
        column.addWidget(self.options)
        self.tabs.addTab(options, 'Match Maker Options')
        right.add(self.tabs)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 5)
        splitter.setSizes([520, 680])
        self.splitter = splitter

    # ---------------------------------------------------------------- helpers
    @property
    def r(self):
        return self.host.rules()

    @property
    def entry(self):
        if not self.key or not self.r:
            return None
        try:
            return self.r.entry(self.key)
        except StopIteration:
            return None

    def act(self, fn):
        self.host.rules_action(fn)

    # ---------------------------------------------------------------- refresh
    def refresh(self):
        r = self.r
        if not r:
            return
        changed_keys = {k[0] for k, v in r.cells.items() if v != r.saved.get(k)}
        rows = []
        for e in r.active_sets():
            if e.mode != self.mode:
                continue
            flag = r.flag(e)
            state = rule_state(flag)
            if flag is None:
                text, status = ('Set by mode or link' if e.kind != 'override' else 'Applied on exit'), 'text_faint'
            else:
                text = {0: 'Available', 1: 'Unlockable'}.get(flag, 'Hidden') + f' · {flag:04X}'
                status = {AVAILABLE: 'success', UNLOCK: 'warning', HIDDEN: 'text_faint'}[state]
            changed = e.key in changed_keys
            rows.append({'id': e.key, 'flag': flag,
                         'cells': {'id': f'{e.index:04X}', 'name': e.name,
                                   'mask': f'{r.mask(e):08X}' if e.kind != 'override' else '—', 'availability': text},
                         'sort': {'id': (KIND_ORDER.get(e.kind, 9), e.number, e.index)},
                         'search': e.source, 'tip': e.source,
                         'check': state if e.kind == 'style' else None, 'status': status,
                         'tone': 'changed' if changed else 'hidden' if state == HIDDEN else None})
        self.table.set_rows(rows)
        if self.key and self.key in self.table.visible_ids():
            if self.key not in self.table.selected_ids():
                self.table.select_ids([self.key])
        else:
            self.table.select_first()
        if self.rounds is not None:
            self.rounds.blockSignals(True)
            if self.rounds.count() != len(r.choices[6]):
                self.rounds.clear()
                self.rounds.addItems(list(r.choices[6]))
            self.rounds.setCurrentIndex(r.get('special', 'rounds') or 0)
            self.rounds.blockSignals(False)
            mark_changed(self.rounds, r.cells['special', 'rounds', 0] != r.saved['special', 'rounds', 0])
        self.selected()

    def selected(self):
        ids = self.table.selected_ids()
        if ids:
            self.key = ids[0]
        e = self.entry
        r = self.r
        enabled = e is not None
        for widget in (self.mask, self.mask_button, self.availability, self.duplicate_button, self.reset_button):
            widget.setEnabled(enabled)
        self.form.setEnabled(e is not None)
        if e is None:
            self.title.setText('Select a rule set')
            self.subtitle.setText('')
            self.kind_badge.hide()
            return
        self.title.setText(e.name)
        self.subtitle.setText(e.source)
        set_badge(self.kind_badge, {'style': 'Rule style', 'preset': 'Title preset', 'override': 'Final overrides',
                                    'text': 'Rule file'}.get(e.kind, e.kind), 'text_muted')
        editable_mask = e.kind != 'override'
        self.mask.setText(f'{r.mask(e):08X}' if editable_mask else '')
        self.mask.setPlaceholderText('' if editable_mask else 'No lock mask')
        self.mask.setEnabled(enabled and editable_mask)
        self.mask_button.setEnabled(enabled and editable_mask)
        style = e.kind == 'style'
        self.availability_label.setVisible(style)
        self.availability.setVisible(style)
        if style:
            value = r.get(e, 'available')
            index = next((i for i, (v, _) in enumerate(STYLE_AVAILABILITY) if v == value), 4)
            self.availability.set_index(index)
            mark_changed(self.availability, value != r.saved[e.key, 'available', 0])
        self.duplicate_button.setVisible(e.kind == 'preset')
        changed_set = any(v != r.saved.get(k) for k, v in r.cells.items() if k[0] == e.key)
        self.reset_button.setEnabled(enabled and changed_set)
        for f in range(30):
            value_key, lock_key = (e.key, 'value', f), (e.key, 'lock', f)
            changed = r.cells.get(value_key) != r.saved.get(value_key) or r.cells.get(lock_key) != r.saved.get(lock_key)
            self.form.fill(f, r.values_for(e, f), r.display(e, f), r.get(e, 'lock', f), changed,
                           enabled=enabled and not (style and f == 0), lock_enabled=enabled and editable_mask)
        has_options = bool(e.mask_file)
        self.tabs.setTabVisible(1, has_options)
        if has_options:
            self.options_note.setText(f'{e.name} · KC2FIRE.000 · file{e.mask_file - 1:04X} (entry {e.mask_file}) · '
                                      f'set {e.index + 1}. Unticked options are not offered by Match Maker for this rule.')
            rows, j = [], 0
            for f, count in enumerate(COUNTS):
                for k in range(count):
                    v = r.get(e, 'option', j)
                    name = r.choices[f][k] if k < len(r.choices[f]) else f'Stored option {k}'
                    saved = r.saved.get((e.key, 'option', j))
                    rows.append({'id': j, 'cells': {'rule': LABELS[f], 'option': name,
                                                    'enabled': '—' if v is None else 'Offered' if v else 'Not offered',
                                                    'flag': 'Missing' if v is None else f'{v:04X}'},
                                 'sort': {'rule': (f, k), 'option': (f, k)},
                                 'check': None if v is None else (AVAILABLE if v else HIDDEN),
                                 'status': 'success' if v else 'text_faint',
                                 'tone': 'changed' if v != saved else None})
                    j += 1
            self.options.set_rows(rows)
        elif self.tabs.currentIndex() == 1:
            self.tabs.setCurrentIndex(0)

    # ---------------------------------------------------------------- actions
    def change_value(self, f, text):
        e = self.entry
        if e and text and text != self.r.display(e, f):
            self.act(lambda: self.r.set_value(e, f, text))

    def change_lock(self, f, on):
        e = self.entry
        if e:
            self.act(lambda: self.r.change({(e.key, 'lock', f): int(on)}))

    def reset_field(self, f):
        e = self.entry
        if e:
            r = self.r
            self.act(lambda: r.change({k: v for k, v in r.saved.items()
                                       if k[0] == e.key and k[2] == f and k[1] in ('value', 'lock')}))

    def reset_set(self):
        e = self.entry
        if e:
            self.act(lambda: self.r.reset_set(e))

    def duplicate(self):
        e = self.entry
        if e:
            def work():
                self.key = self.r.duplicate(e)
                if self.table.search is not None:
                    self.table.search.clear()
            self.act(work)

    def apply_mask(self):
        e = self.entry
        if not e:
            return
        text = self.mask.text().strip().removeprefix('0x').removeprefix('0X')

        def work():
            try:
                value = int(text, 16)
            except ValueError:
                raise ValueError('Enter the lock mask in hexadecimal, for example 0000000F.') from None
            self.r.set_mask(e, value)
        self.act(work)

    def change_availability(self, index):
        e = self.entry
        if e and e.kind == 'style' and 0 <= index < len(STYLE_AVAILABILITY):
            value = STYLE_AVAILABILITY[index][0]
            if value != self.r.get(e, 'available'):
                self.act(lambda: self.r.change({(e.key, 'available', 0): value}))

    def cycle(self, key):
        r = self.r
        if not r:
            return
        self.key = key
        self.table.select_ids([key])
        e = r.entry(key)
        if e.kind != 'style':
            return
        flag = r.flag(e)
        value = 1 if flag == 0 else 3 if flag == 1 else 0
        self.act(lambda: r.change({(e.key, 'available', 0): value}))

    def change_rounds(self, index):
        r = self.r
        if r and index >= 0 and index != r.get('special', 'rounds'):
            self.act(lambda: r.change({('special', 'rounds', 0): index}))

    def toggle_option(self, j):
        e = self.entry
        r = self.r
        if e and r.get(e, 'option', j) is not None:
            self.act(lambda: r.change({(e.key, 'option', j): int(not r.get(e, 'option', j))}))


# --------------------------------------------------------------- title links
class TitleLinksPanel(QWidget):
    def __init__(self, host, parent=None):
        super().__init__(parent)
        self.host = host
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)
        card = Card(padding=12, spacing=8)
        card.add(section('Championship rule links'))
        card.add(note('Each championship starts its title match with the assigned Title Match preset (dispatch table '
                      'EE 0012A318). Changing a link keeps the other titles of that company unchanged: company-wide '
                      'final overrides are copied into new custom presets first.', 'faint'))
        self.table = RecordTable([Column('promotion', 'Promotion', 120), Column('name', 'Championship', stretch=True),
                                  Column('value', 'Rule Preset', 280), Column('source', 'Link Location', 170, mono=True)],
                                 placeholder='Search championships', count_text='{shown} of {total} championships')
        self.table.selection_changed.connect(self.selected)
        card.add(self.table)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(label('Assigned preset', 'muted'))
        self.box = NoWheelCombo()
        self.box.setMinimumContentsLength(28)
        bar.addWidget(self.box, 1)
        self.apply_button = button('Apply to selected', 'check', clicked=self.apply)
        bar.addWidget(self.apply_button)
        card.body.addLayout(bar)
        layout.addWidget(card)

    @property
    def r(self):
        return self.host.rules()

    def refresh(self):
        r = self.r
        if not r:
            return
        from koctool.model import title_match_settings as titles
        presets = [e for e in r.active_sets() if e.kind == 'preset']
        self.presets = presets
        self.box.set_items([f'{e.index:04X} · {e.name}' for e in presets])
        rows = []
        for p, t, name in r.links:
            value = r.get('links', 'preset', p * 7 + t)
            preset = next((e for e in presets if e.index == value), None)
            rows.append({'id': (p, t), 'cells': {'promotion': titles.COMPANIES[p], 'name': name.split(' · ', 1)[-1],
                                                 'value': f'{value:04X} · {preset.name if preset else "Missing preset"}',
                                                 'source': f'EE 0012A318 · {p:02X}/{t:02X}'},
                         'sort': {'promotion': (p, t), 'name': (p, t)},
                         'tone': 'changed' if value != r.saved['links', 'preset', p * 7 + t] else None})
        self.table.set_rows(rows)
        self.table.ensure_selection()
        self.selected()

    def selected(self):
        r = self.r
        ids = self.table.selected_ids()
        self.apply_button.setEnabled(bool(ids))
        if ids and r:
            p, t = ids[0]
            value = r.get('links', 'preset', p * 7 + t)
            index = next((i for i, e in enumerate(self.presets) if e.index == value), -1)
            self.box.set_index(index)

    def apply(self):
        ids = self.table.selected_ids()
        index = self.box.currentIndex()
        if not ids or index < 0:
            return
        preset = self.presets[index].index
        self.host.rules_action(lambda: self.r.set_links(list(ids), preset))
