"""KOC II Survival Road: path availability, opponent lists and per-path rule sets."""
import copy
from collections import Counter

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCompleter, QGridLayout, QHBoxLayout, QSplitter, QTabWidget, QVBoxLayout, QWidget)

from koctool.model import restore_survival, survival_paths, survival_rules
from koctool.model.survival_opponents import FILES, MODES, PATHS, RANKS, SurvivalRecords, read
from koctool.qt.pages import KOC2_ONLY
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.modes_common import (AVAILABLE, HIDDEN, UNLOCK, BusyBodyMixin, ChoiceGroup, Column, NoWheelCombo,
                                           RecordTable, detail_header, info_card, note, on_theme, section, set_badge)
from koctool.qt.pages.modes_rules import RuleForm
from koctool.qt.widgets import Card, button, label

PATH_STATES = {0: AVAILABLE, 1: UNLOCK, 2: HIDDEN}
PATH_CHOICES = {
    0: ('Available', 'Selectable from the start in Survival Mode.'),
    1: ('Unlockable', 'Uses the game’s own unlock condition (0001).'),
    2: ('Hidden', 'Not offered in Survival Mode.'),
}
TAG_EXCLUDED = (6, 7)
RULE_PATHS = (*PATHS, 'Default (fallback)', 'Finals (all paths)')


def path_values(path):
    allowed = getattr(survival_paths, 'allowed', None)
    if allowed is not None:
        return tuple(allowed(path))
    return (0, 2) if path == 6 else (0, 1, 2)


def _split(left, right, sizes=(680, 440)):
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setChildrenCollapsible(False)
    splitter.setHandleWidth(10)
    splitter.addWidget(left)
    splitter.addWidget(right)
    splitter.setStretchFactor(0, 3)
    splitter.setStretchFactor(1, 2)
    splitter.setSizes(list(sizes))
    return splitter


class SurvivalPage(BusyBodyMixin, EditorPage):
    games = KOC2_ONLY
    unsupported_text = 'Survival Mode editing is available for King of Colosseum II projects.'

    def build(self, body):
        self._pending_path = None
        self.labels, self.identities = {}, {}
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last edit')
        self.toolbar_left.addWidget(self.undo_button)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._paths_tab(), 'Paths')
        self.tabs.addTab(self._opponents_tab(), 'Opponents')
        self.tabs.addTab(self._rules_tab(), 'Rules')
        self.tabs.currentChanged.connect(lambda *_: self.refresh_view())
        layout.addWidget(self.tabs)
        on_theme(body, lambda: self.model is not None and self.refresh_view(all_tabs=True))

    # ------------------------------------------------------------------ paths
    def _paths_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        left = Card(padding=12, spacing=8)
        left.add(section('Survival paths'))
        self.paths = RecordTable(
            [Column('name', 'Path', stretch=True), Column('single', 'Singles', 76, align='center'),
             Column('tag', 'Tag', 66, align='center'), Column('modes', 'Modes', 110),
             Column('availability', 'Availability', 200, check=True, status=True,
                    tip='Click the box to cycle availability.')],
            placeholder='Search paths', legend=('changed', 'applied', 'hidden'),
            filters=(('All', None), ('Available', lambda r: r['state'] == AVAILABLE),
                     ('Unlockable', lambda r: r['state'] == UNLOCK), ('Hidden', lambda r: r['state'] == HIDDEN)),
            count_text='{shown} of {total} paths')
        self.paths.view.setSortingEnabled(False)
        self.paths.selection_changed.connect(self.path_selected)
        self.paths.check_clicked.connect(self.cycle_path)
        self.paths.activated.connect(lambda key: self.edit_opponents(key))
        left.add(self.paths)
        left.add(note('Pancrase and Fighters are excluded from Tag by the game. Pancrase needs a complete opponent '
                      'list before it can be enabled.', 'faint'))
        right = Card(padding=16, spacing=10)
        head, self.path_title, self.path_sub, badges, _ = detail_header('Select a Path')
        self.path_badge = label('', 'badge')
        badges.addWidget(self.path_badge)
        right.add(head)
        right.add(section('Availability'))
        self.path_choice = ChoiceGroup()
        self.path_choice.chosen.connect(self.set_path_availability)
        right.add(self.path_choice)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.path_reset = button('Reset to disc default', 'undo', variant='ghost', clicked=self.reset_paths,
                                 tooltip='Restore the normal unlock requirements of the selected paths')
        self.path_open = button('Edit opponents', 'users', clicked=lambda: self.edit_opponents(),
                                tooltip='Show this path’s opponents')
        row.addWidget(self.path_open)
        row.addWidget(self.path_reset)
        row.addStretch(1)
        right.body.addLayout(row)
        self.path_info = info_card('', 'info', 'info')
        right.add(self.path_info)
        self.readiness = info_card('', 'alert', 'warning', title='Pancrase Singles')
        right.add(self.readiness)
        right.body.addStretch(1)
        layout.addWidget(_split(left, right), 1)
        return page

    # -------------------------------------------------------------- opponents
    def _opponents_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        left = Card(padding=12, spacing=8)
        left.add(section('Opponents'))
        self.mode = NoWheelCombo()
        self.mode.addItems(MODES)
        self.mode.setToolTip('Singles opponents (file 2013) or tag teams (file 2014)')
        self.mode.currentIndexChanged.connect(lambda *_: self.refresh_opponents(reset=True))
        self.path_filter = NoWheelCombo()
        self.path_filter.addItems(('All paths', *PATHS))
        self.path_filter.currentIndexChanged.connect(lambda *_: self.refresh_opponents())
        self.opponents = RecordTable(
            [Column('path', 'Path', 120), Column('first', 'Opponent 1', stretch=True),
             Column('second', 'Opponent 2', 220), Column('rank', 'Rank', 60, align='center')],
            placeholder='Search opponents', legend=('changed', 'applied'), extras=(self.mode, self.path_filter),
            count_text='{shown} shown',
            empty_text='No opponents on this path yet. Choose wrestlers on the right and add them.')
        self.opponents.selection_changed.connect(self.opponent_selected)
        left.add(self.opponents)
        right = Card(padding=16, spacing=10)
        right.add(label('Add or Edit an Opponent', 'h2'))
        right.add(note('Type to search the Survival Road roster (file 2020). Opponent 2 is the second wrestler — the '
                       'partner in Tag, or an accompanying wrestler in Singles.', 'faint'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.first = self._wrestler_combo()
        self.second = self._wrestler_combo()
        self.edit_path = NoWheelCombo()
        self.edit_path.addItems(PATHS)
        self.rank = NoWheelCombo()
        self.rank.addItems(RANKS)
        self.rank.setCurrentText('C')
        for row_index, (title, widget) in enumerate((('Opponent 1', self.first), ('Opponent 2', self.second),
                                                     ('Path', self.edit_path), ('Rank', self.rank))):
            grid.addWidget(label(title, 'muted'), row_index, 0)
            grid.addWidget(widget, row_index, 1)
        grid.setColumnStretch(1, 1)
        right.body.addLayout(grid)
        actions = QGridLayout()
        actions.setHorizontalSpacing(8)
        actions.setVerticalSpacing(8)
        self.add_button = button('Add opponent', 'plus', variant='primary', clicked=self.add)
        self.update_button = button('Apply to selected', 'check', clicked=self.update_selected,
                                    tooltip='Replace the selected entry with these values')
        self.rank_button = button('Set rank of selected', 'list', clicked=self.apply_rank,
                                  tooltip='Give every selected entry the chosen rank')
        self.remove_button = button('Remove selected', 'trash', clicked=self.remove)
        actions.addWidget(self.add_button, 0, 0)
        actions.addWidget(self.update_button, 0, 1)
        actions.addWidget(self.rank_button, 1, 0)
        actions.addWidget(self.remove_button, 1, 1)
        right.body.addLayout(actions)
        self.capacity = label('', 'faint')
        right.add(self.capacity)
        self.opponent_readiness = info_card('', 'alert', 'warning', title='Pancrase Singles')
        right.add(self.opponent_readiness)
        right.add(note('Enable Pancrase’s singles route in Paths or in Unlocks & Hidden → Hidden content.', 'faint'))
        right.body.addStretch(1)
        layout.addWidget(_split(left, right, (720, 420)), 1)
        return page

    def _wrestler_combo(self):
        combo = NoWheelCombo()
        combo.setEditable(True)
        combo.setInsertPolicy(NoWheelCombo.InsertPolicy.NoInsert)
        combo.setMinimumContentsLength(18)
        completer = QCompleter(combo.model(), combo)
        completer.setFilterMode(Qt.MatchFlag.MatchContains)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        combo.setCompleter(completer)
        combo.lineEdit().setPlaceholderText('Type a name…')
        return combo

    # ------------------------------------------------------------------ rules
    def _rules_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        card = Card(padding=14, spacing=8)
        bar = QHBoxLayout()
        bar.setSpacing(8)
        self.rule_mode = NoWheelCombo()
        self.rule_mode.addItems(MODES)
        self.rule_path = NoWheelCombo()
        self.rule_path.addItems(RULE_PATHS)
        self.rule_group = NoWheelCombo()
        self.rule_group.addItems([f'Ruleset {i}' for i in range(1, 6)])
        for title, box in (('Mode', self.rule_mode), ('Path', self.rule_path), ('Rule set', self.rule_group)):
            bar.addWidget(label(title, 'muted'))
            bar.addWidget(box)
            box.currentIndexChanged.connect(lambda *_: self.refresh_rules())
            bar.addSpacing(6)
        bar.addStretch(1)
        self.rules_reset = button('Restore disc rule set', 'undo', variant='ghost', clicked=self.original_rules,
                                  tooltip='Restore all 30 rules of this rule set to the original disc values')
        bar.addWidget(self.rules_reset)
        bar.addWidget(button('Open in Match Rules', 'scale', variant='ghost',
                             clicked=lambda: self.window.show_page('match_rules', mode='Survival Mode'),
                             tooltip='Edit every Survival rule set side by side in Match Rules'))
        card.body.addLayout(bar)
        self.rules_note = label('', 'faint')
        card.add(self.rules_note)
        card.add(note('Each path keeps five rule sets; the fallback applies to paths without their own file and the '
                      'finals sets apply to the last matches of every path. Locked rules are shown fixed in the game.',
                      'faint'))
        self.rule_form = RuleForm()
        self.rule_form.value_changed.connect(self.change_rule)
        self.rule_form.lock_changed.connect(self.change_rule_flag)
        self.rule_form.reset_requested.connect(self.reset_rule)
        card.add(self.rule_form)
        layout.addWidget(card, 1)
        return page

    # -------------------------------------------------------------- lifecycle
    def on_show(self, path=None, **kwargs):
        if path:
            self._pending_path = path
        super().on_show(**kwargs)
        self._select_pending()

    def _select_pending(self):
        if self._pending_path and self.model is not None:
            path, self._pending_path = self._pending_path, None
            self.select_path(path)

    def load(self, context):
        records = SurvivalRecords.open(context.iso, context.edits, context.files, progress=context.progress)
        from koctool.archive.file_types import decoded_entry
        records._koc_original = {n: {r.slot: r for r in read(decoded_entry(records.text.original_document, n - 1))}
                                 for n in FILES}
        return records

    def populate(self, model):
        counts = Counter(model.names.values())
        self.labels = {i: (name if counts[name] == 1 else f'{name} ({i})') for i, name in model.names.items()}
        self.identities = {text: i for i, text in self.labels.items()}
        names = sorted(self.labels.values(), key=str.casefold)
        for combo, items in ((self.first, names), (self.second, ['None', *names])):
            combo.blockSignals(True)
            combo.clear()
            combo.addItems(items)
            combo.setCurrentIndex(-1 if combo is self.first else 0)
            combo.blockSignals(False)
        self.refresh_view(all_tabs=True)
        self.paths.ensure_selection()
        self._select_pending()

    def refresh_view(self, all_tabs=False):
        if self.model is None:
            return
        index = self.tabs.currentIndex()
        if all_tabs or index == 0:
            self.refresh_paths()
        if all_tabs or index == 1:
            self.refresh_opponents()
        if all_tabs or index == 2:
            self.refresh_rules()
        r = self.model
        dirty = (r.paths != r.saved_paths, r.rows != r.saved, r.rules != r.saved_rules)
        for i, (name, flag) in enumerate(zip(('Paths', 'Opponents', 'Rules'), dirty)):
            self.tabs.setTabText(i, f'{name}  •' if flag else name)
        self.refresh_buttons()

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(bool(self.model is not None and self.model.history) and not self.busy)

    def action(self, fn):
        if self.busy or self.model is None:
            return False
        try:
            fn()
        except (ValueError, IndexError, KeyError) as exc:
            self.window.toast(str(exc), 'warning')
            return False
        finally:
            self.refresh_view()
            self.changed()
        return True

    def undo(self):
        if self.model is not None and self.model.history:
            self.model.undo()
            self.refresh_view()
            self.changed()

    def readiness_note(self):
        r = self.model
        try:
            issue = restore_survival.readiness(r.rows[FILES[0]], r.text.read(restore_survival.DIFFICULTY))
        except ValueError as exc:
            issue = str(exc)
        if issue:
            return issue + ' You can apply a partial list while its route is hidden.', 'warning'
        return ('The list covers every retained difficulty. Its route can be enabled in Paths or in '
                'Unlocks & Hidden.'), 'success'

    # ------------------------------------------------------------------ paths
    def refresh_paths(self):
        r = self.model
        rows = []
        for i, name in enumerate(PATHS, 1):
            flag = r.paths[i]
            state = PATH_STATES.get(flag, HIDDEN)
            counts = [sum(row.path == i for row in r.rows[n]) for n in FILES]
            changed = flag != r.saved_paths[i]
            applied = r.saved_paths[i] != survival_paths.DEFAULTS[i - 1]
            rows.append({'id': i, 'state': state,
                         'cells': {'name': name, 'single': counts[0], 'tag': '—' if i in TAG_EXCLUDED else counts[1],
                                   'modes': 'Singles' if i in TAG_EXCLUDED else 'Singles / Tag',
                                   'availability': f'{PATH_CHOICES.get(flag, ("Hidden",))[0]} · {flag:04X}'},
                         'sort': {'name': i},
                         'check': state, 'status': {AVAILABLE: 'success', UNLOCK: 'warning', HIDDEN: 'text_faint'}[state],
                         'tone': 'changed' if changed else 'hidden' if state == HIDDEN else 'applied' if applied else None})
        self.paths.set_rows(rows)
        self.path_selected()

    def path_selected(self):
        r = self.model
        ids = self.paths.selected_ids()
        ready = r is not None and bool(ids)
        self.path_choice.set_enabled(ready)
        self.path_open.setEnabled(ready and len(ids) == 1)
        if not ids or r is None:
            self.path_title.setText('Select a path')
            self.path_sub.setText('')
            self.path_badge.hide()
            self.path_info.hide()
            self.readiness.hide()
            return
        i = ids[0]
        values = path_values(i)
        for j in ids[1:]:
            values = tuple(v for v in values if v in path_values(j))
        self.path_choice.set_options([(v, *PATH_CHOICES[v]) for v in values])
        current = {r.paths[j] for j in ids}
        self.path_choice.set_value(current.pop() if len(current) == 1 else None,
                                   survival_paths.DEFAULTS[i - 1] if len(ids) == 1 else None)
        self.path_reset.setEnabled(ready and any(r.paths[j] != survival_paths.DEFAULTS[j - 1] for j in ids))
        counts = [sum(row.path == i for row in r.rows[n]) for n in FILES]
        self.path_title.setText(PATHS[i - 1] if len(ids) == 1 else f'{len(ids)} paths selected')
        self.path_sub.setText(f'{counts[0]} singles entries · ' + ('not used in Tag' if i in TAG_EXCLUDED else
                                                                   f'{counts[1]} tag entries')
                              if len(ids) == 1 else ', '.join(PATHS[j - 1] for j in ids))
        set_badge(self.path_badge, f'Course {i}' if len(ids) == 1 else '', 'text_muted')
        info = {6: 'Pancrase’s route exists in the game but its opponent list is empty and the game hides it '
                   'unconditionally, so it offers no “Unlockable”. Populate its singles list, then make it available '
                   'here or with Unlocks & Hidden → Restore → Enable Pancrase in Survival Mode.',
                7: 'Fighters is a singles-only route; the game excludes it from Tag.',
                8: 'Superstars is unlocked by the game; “Available” opens it from the start.'}.get(i)
        self.path_info.text.setText(info or 'Path availability applies to Singles and Tag. Keep at least one populated '
                                            'path Available in each mode.')
        self.path_info.setVisible(len(ids) == 1)
        if 6 in ids:
            text, tone = self.readiness_note()
            self.readiness.text.setText(text)
            self.readiness.show()
        else:
            self.readiness.hide()

    def set_path_availability(self, value):
        ids = self.paths.selected_ids()
        if ids:
            self.action(lambda: self.model.path_availability(ids, value))

    def cycle_path(self, key):
        r = self.model
        self.paths.select_ids([key])
        values = path_values(key)
        flag = r.paths[key]
        order = [v for v in (0, 1, 2) if v in values]
        value = order[(order.index(flag) + 1) % len(order)] if flag in order else order[0]
        self.action(lambda: r.path_availability([key], value))

    def reset_paths(self):
        ids = self.paths.selected_ids()
        if ids:
            self.action(lambda: self.model.path_availability(ids, None))

    def edit_opponents(self, path=None):
        ids = self.paths.selected_ids()
        path = path or (ids[0] if ids else None)
        if path:
            self.select_path(path)

    def select_path(self, path):
        if path not in range(1, 9):
            return
        self.mode.set_index(0)
        self.path_filter.set_index(path)
        self.edit_path.setCurrentIndex(path - 1)
        self.tabs.setCurrentIndex(1)
        self.refresh_opponents(reset=True)

    # -------------------------------------------------------------- opponents
    @property
    def number(self):
        return FILES[max(0, self.mode.currentIndex())]

    def refresh_opponents(self, reset=False):
        r = self.model
        if r is None:
            return
        number = self.number
        path = self.path_filter.currentIndex()
        saved = {row.slot: row for row in r.saved[number]}
        original = getattr(r, '_koc_original', {}).get(number, {})
        rows = []
        for i, row in enumerate(r.rows[number]):
            if path > 0 and row.path != path:
                continue
            first = self.labels.get(row.first, f'Unnamed wrestler {row.first}')
            second = self.labels.get(row.second, f'Unnamed wrestler {row.second}') if row.second >= 0 else 'None'
            changed = row.slot is None or saved.get(row.slot) != row
            applied = not changed and original.get(row.slot) != row
            rows.append({'id': i, 'cells': {'path': PATHS[row.path - 1], 'first': first, 'second': second,
                                            'rank': RANKS[row.rank - 1]},
                         'sort': {'path': (row.path, i), 'rank': (row.rank, i)},
                         'tip': f'Slot {row.slot}' if row.slot is not None else 'New entry (slot assigned when applied)',
                         'tone': 'changed' if changed else 'applied' if applied else None})
        self.opponents.set_rows(rows, keep_selection=not reset)
        self.opponents.count_text = (f'{{shown}} shown · {len(r.rows[number])} / {r.maximum(number)} entries')
        self.opponents._update_count()
        self.capacity.setText(f'{MODES[self.mode.currentIndex()]} table: {len(r.rows[number])} of '
                              f'{r.maximum(number)} entries used.')
        text, tone = self.readiness_note()
        self.opponent_readiness.text.setText(text)
        self.opponent_readiness.setVisible(self.mode.currentIndex() == 0 and path in (0, 6))
        if path > 0:
            self.edit_path.setCurrentIndex(path - 1)
        self.opponent_selected()

    def opponent_selected(self):
        r = self.model
        ids = self.opponents.selected_ids()
        ready = r is not None
        self.add_button.setEnabled(ready)
        self.update_button.setEnabled(ready and len(ids) == 1)
        self.rank_button.setEnabled(ready and bool(ids))
        self.remove_button.setEnabled(ready and bool(ids))
        if r is not None and len(ids) == 1:
            row = r.rows[self.number][ids[0]]
            self.first.setCurrentText(self.labels.get(row.first, ''))
            self.second.setCurrentText(self.labels.get(row.second, 'None'))
            self.edit_path.setCurrentIndex(row.path - 1)
            self.rank.setCurrentText(RANKS[row.rank - 1])

    def fields(self):
        first, second = self.first.currentText().strip(), self.second.currentText().strip() or 'None'
        if first not in self.identities:
            raise ValueError('Choose the first wrestler from the Survival roster.')
        if second != 'None' and second not in self.identities:
            raise ValueError('Choose the second wrestler or None.')
        return dict(first=self.identities[first], second=self.identities.get(second, -1),
                    path=self.edit_path.currentIndex() + 1, rank=self.rank.currentIndex() + 1)

    def add(self):
        number = self.number

        def work():
            self.model.add(number, **self.fields())
        if self.action(work):
            rows = self.opponents.visible_ids()
            if rows:
                self.opponents.select_ids([max(rows)])

    def update_selected(self):
        ids = self.opponents.selected_ids()
        if len(ids) == 1:
            number = self.number
            self.action(lambda: self.model.update(number, ids[0], **self.fields()))

    def apply_rank(self):
        ids = self.opponents.selected_ids()
        if ids:
            number, rank = self.number, self.rank.currentIndex() + 1
            self.action(lambda: self.model.rank(number, ids, rank))

    def remove(self):
        ids = self.opponents.selected_ids()
        if ids:
            number = self.number
            self.opponents.view.clearSelection()
            self.action(lambda: self.model.remove(number, ids))

    # ------------------------------------------------------------------ rules
    @property
    def rule_number(self):
        i = self.rule_path.currentIndex()
        tag = self.rule_mode.currentIndex() == 1
        return (2423 if tag else 2422) if i == 9 else (2413 if tag else 2404) + (i + 1 if i < 8 else 0)

    def refresh_rules(self):
        r = self.model
        if r is None:
            return
        n = self.rule_number
        group = max(0, self.rule_group.currentIndex())
        try:
            rows = survival_rules.table(r.rules[n])
            saved = survival_rules.table(r.saved_rules[n])
        except ValueError as exc:
            self.rules_note.setText(str(exc))
            self.rule_form.setEnabled(False)
            return
        self.rule_form.setEnabled(True)
        base = group * 30
        for f in range(30):
            value, flag = rows[base + f]
            self.rule_form.fill(f, r.rule_choices[f], value, flag == '○', rows[base + f] != saved[base + f])
        self.rules_note.setText(f'KC2FIRE.000 · file{n - 1:04X} (entry {n}) · set {group + 1}')
        from koctool.archive.file_types import decoded_entry
        try:
            original = survival_rules.table(decoded_entry(r.text.original_document, n - 1))
            self.rules_reset.setEnabled(rows[base:base + 30] != original[base:base + 30])
        except Exception:
            self.rules_reset.setEnabled(True)

    def change_rule(self, f, value):
        n, index = self.rule_number, self.rule_group.currentIndex() * 30 + f
        if value and value != survival_rules.table(self.model.rules[n])[index][0]:
            self.action(lambda: self.model.rule(n, index, value))

    def change_rule_flag(self, f, on):
        n, index = self.rule_number, self.rule_group.currentIndex() * 30 + f
        self.action(lambda: self.model.rule_flag(n, index, on))

    def reset_rule(self, f):
        r = self.model
        n, index = self.rule_number, self.rule_group.currentIndex() * 30 + f
        value, flag = survival_rules.table(r.saved_rules[n])[index]

        def work():
            data = survival_rules.change(r.rules[n], index, value=value, flag=flag)
            if data != r.rules[n]:
                r._remember()
                r.rules = {**r.rules, n: data}
        self.action(work)

    def original_rules(self):
        n, group = self.rule_number, self.rule_group.currentIndex()
        self.action(lambda: self.model.original_rules(n, group))

    # ----------------------------------------------------------------- drafts
    def changed_in_project(self):
        """A path changed from the disc in this project (as its row is tinted); else what this page applied."""
        r = self.model
        try:
            if any(value != survival_paths.DEFAULTS[i - 1] for i, value in r.saved_paths.items()):
                return True
        except (AttributeError, IndexError, KeyError, TypeError):
            pass
        return super().changed_in_project()

    def pending(self):
        r = self.model
        if r is None or not r.dirty:
            return {}
        drafts = {}
        for n in FILES:
            saved = {row.slot: row for row in r.saved[n]}
            now = {row.slot: row for row in r.rows[n] if row.slot is not None}
            for slot, old in saved.items():
                new = now.get(slot)
                if new != old:
                    drafts['slot', n, slot] = (old, new)
            added = tuple(row for row in r.rows[n] if row.slot is None)
            if added:
                drafts['new', n] = added
        for i, value in r.paths.items():
            if value != r.saved_paths[i]:
                drafts['path', i] = (r.saved_paths[i], value)
        for n, data in r.rules.items():
            if data != r.saved_rules[n]:
                before, after = survival_rules.table(r.saved_rules[n]), survival_rules.table(data)
                for index, (a, b) in enumerate(zip(before, after)):
                    for column in (0, 1):
                        if a[column] != b[column]:
                            drafts['rule', n, index, column] = (a[column], b[column])
        for identity, value in r.flags.items():
            if value != r.saved_flags[identity]:
                drafts['flag', identity] = (r.saved_flags[identity], value)
        return drafts

    def stage(self, model, drafts):
        draft = copy.copy(model)
        draft.rows, draft.paths = dict(model.rows), dict(model.paths)
        draft.rules, draft.flags, draft.history = dict(model.rules), dict(model.flags), []
        conflict = 'An opponent changed in another editor. Reload Survival before editing it again.'
        for n in FILES:
            rows = list(draft.rows[n])
            index = {row.slot: i for i, row in enumerate(rows)}
            removed = set()
            for key, change in drafts.items():
                if key[0] != 'slot' or key[1] != n:
                    continue
                old, new = change
                i = index.get(key[2])
                live = rows[i] if i is not None else None
                if live not in (old, new):
                    raise ValueError(conflict)
                if new is None:
                    removed.add(key[2])
                elif i is not None:
                    rows[i] = new
            rows = [row for row in rows if row.slot not in removed]
            rows.extend(drafts.get(('new', n), ()))
            draft.rows[n] = tuple(rows)
        for key, change in drafts.items():
            if key[0] == 'path':
                old, new = change
                if draft.paths[key[1]] not in (old, new):
                    raise ValueError('A path flag changed in another editor. Reload Survival.')
                draft.paths[key[1]] = new
            elif key[0] == 'rule':
                _, n, index, column = key
                old, new = change
                live = survival_rules.table(draft.rules[n])[index][column]
                if live not in (old, new):
                    raise ValueError('A Survival rule changed in another editor. Reload Survival.')
                draft.rules[n] = survival_rules.change(draft.rules[n], index, **{'value' if column == 0 else 'flag': new})
            elif key[0] == 'flag':
                old, new = change
                if draft.flags.get(key[1]) not in (old, new):
                    raise ValueError('A wrestler’s availability changed in another editor. Reload Survival.')
                draft.flags[key[1]] = new
        return draft.stage(model)

    def discard(self):
        r = self.model
        if r is not None:
            r.rows, r.flags = dict(r.saved), dict(r.saved_flags)
            r.paths, r.rules, r.history = dict(r.saved_paths), dict(r.saved_rules), []
