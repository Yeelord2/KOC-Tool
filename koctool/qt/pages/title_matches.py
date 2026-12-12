"""KOC II Title Match: promotions, championships, belt designs, title rules and preset links."""
import copy

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QSplitter, QTabWidget, QVBoxLayout, QWidget

from koctool.model import title_match_settings as settings
from koctool.model.title_match_records import TitleMatchRecords
from koctool.qt.pages import KOC2_ONLY
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.modes_common import (AVAILABLE, HIDDEN, BusyBodyMixin, ChoiceGroup, Column, NoWheelCombo,
                                           RecordTable, detail_header, info_card, mark_changed, note, on_theme,
                                           section, set_badge)
from koctool.qt.pages.modes_rules import RulesetPanel, TitleLinksPanel, rules_drafts, rules_rebase
from koctool.qt.widgets import Card, button, label

PANCRASE = 5
PROMOTION_CHOICES = (
    (0, 'Available', 'Its championships can be chosen in Title Match.'),
    (2, 'Hidden', 'Disables every championship selection of this promotion. Its carousel label remains visible.'),
)
TITLE_CHOICES = (
    (0, 'Available', 'Offered whenever its promotion is available.'),
    (2, 'Hidden', 'Removed from the championship selection (selection mask 00).'),
)


def _split(left, right, sizes=(640, 460)):
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setChildrenCollapsible(False)
    splitter.setHandleWidth(10)
    splitter.addWidget(left)
    splitter.addWidget(right)
    splitter.setStretchFactor(0, 3)
    splitter.setStretchFactor(1, 2)
    splitter.setSizes(list(sizes))
    return splitter


class TitleMatchesPage(BusyBodyMixin, EditorPage):
    games = KOC2_ONLY
    unsupported_text = 'Title Match editing is available for King of Colosseum II projects.'

    def build(self, body):
        self._undo = []
        self._belt_choices = []
        self.belt_labels = {}
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last edit')
        self.toolbar_left.addWidget(self.undo_button)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._promotions_tab(), 'Promotions')
        self.tabs.addTab(self._titles_tab(), 'Championships')
        self.rules_panel = RulesetPanel(self, 'Title Match')
        self.rules_panel.layout().insertWidget(0, note(
            'Title Match presets (archive file 1448) and the company-wide final overrides applied when a title match '
            'starts. Duplicate a preset to give one championship its own rules, then assign it in Title Links.', 'faint'))
        self.tabs.addTab(self.rules_panel, 'Match Rules')
        self.links_panel = TitleLinksPanel(self)
        self.tabs.addTab(self.links_panel, 'Title Links')
        self.tabs.currentChanged.connect(lambda *_: self.refresh_view())
        layout.addWidget(self.tabs)
        on_theme(body, lambda: self.model is not None and self.refresh_view(all_tabs=True))

    # ----------------------------------------------------------------- tabs
    def _promotions_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        left = Card(padding=12, spacing=8)
        left.add(section('Title Match promotions'))
        self.promotions = RecordTable(
            [Column('id', 'ID', 58, mono=True), Column('name', 'Promotion', stretch=True),
             Column('count', 'Championships', 116, align='center'),
             Column('availability', 'Availability', 190, check=True, status=True,
                    tip='Click the box to switch between Available and Hidden.')],
            placeholder='Search promotions', legend=('changed', 'applied', 'hidden'),
            filters=(('All', None), ('Available', lambda r: r['flag'] == 0), ('Hidden', lambda r: r['flag'] == 2)),
            count_text='{shown} of {total} promotions')
        self.promotions.selection_changed.connect(self.promotion_selected)
        self.promotions.check_clicked.connect(lambda key: self.toggle('promotions', key))
        self.promotions.activated.connect(self.show_links)
        self.promotions.view.setToolTip('Double-click a promotion to see its championships’ rule links')
        left.add(self.promotions)
        right = Card(padding=16, spacing=10)
        head, self.p_title, self.p_sub, badges, _ = detail_header('Select a Promotion')
        self.p_badge = label('', 'badge')
        badges.addWidget(self.p_badge)
        right.add(head)
        right.add(section('Availability'))
        self.p_choice = ChoiceGroup()
        self.p_choice.set_options(PROMOTION_CHOICES)
        self.p_choice.chosen.connect(lambda value: self.set_availability('promotions', value))
        right.add(self.p_choice)
        self.p_reset = button('Reset to disc default', 'undo', variant='ghost',
                              clicked=lambda: self.reset_rows('promotions'),
                              tooltip='Restore the disc’s availability for the selected promotions')
        reset_row = QHBoxLayout()
        reset_row.addWidget(self.p_reset)
        reset_row.addStretch(1)
        right.body.addLayout(reset_row)
        self.p_pancrase = info_card('Pancrase (0005) needs the Pancrase Title Match restoration. Making it available '
                                    'here restores it when you apply — the same switch as Unlocks & Hidden → '
                                    'Hidden content → Restore Pancrase in Title Match.', 'sparkles', 'info')
        right.add(self.p_pancrase)
        self.p_titles = note('', 'muted')
        right.add(section('Championships'))
        right.add(self.p_titles)
        right.body.addStretch(1)
        layout.addWidget(_split(left, right), 1)
        return page

    def _titles_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        left = Card(padding=12, spacing=8)
        left.add(section('Championships'))
        self.titles = RecordTable(
            [Column('id', 'ID', 54, mono=True), Column('promotion', 'Promotion', 100),
             Column('name', 'Championship', stretch=True), Column('mode', 'Match', 66),
             Column('belt', 'Belt Design', 180),
             Column('availability', 'Availability', 150, check=True, status=True,
                    tip='Click the box to switch between Available and Hidden.')],
            placeholder='Search championships or belts', legend=('changed', 'applied', 'hidden'),
            filters=(('All', None), ('Available', lambda r: r['flag'] == 0), ('Hidden', lambda r: r['flag'] == 2)),
            count_text='{shown} of {total} championships')
        self.titles.selection_changed.connect(self.title_selected)
        self.titles.check_clicked.connect(lambda key: self.toggle('championships', key))
        left.add(self.titles)
        right = Card(padding=16, spacing=10)
        head, self.t_title, self.t_sub, badges, _ = detail_header('Select a Championship')
        self.t_company = label('', 'badge')
        self.t_mode = label('', 'badge')
        badges.addWidget(self.t_company)
        badges.addWidget(self.t_mode)
        right.add(head)
        right.add(section('Availability'))
        self.t_choice = ChoiceGroup()
        self.t_choice.set_options(TITLE_CHOICES)
        self.t_choice.chosen.connect(lambda value: self.set_availability('championships', value))
        right.add(self.t_choice)
        right.add(section('Belt design'))
        row = QHBoxLayout()
        row.setSpacing(8)
        self.belt = NoWheelCombo()
        self.belt.setMinimumContentsLength(22)
        row.addWidget(self.belt, 1)
        self.belt_button = button('Apply to selected', 'check', clicked=self.change_belt)
        row.addWidget(self.belt_button)
        right.body.addLayout(row)
        right.add(note('3D belts come from the Edit Mode belt catalogue (category 19). Championships with several '
                       'variants, such as the Triple Crown, only offer designs followed by enough variants.', 'faint'))
        reset = QHBoxLayout()
        self.t_reset = button('Reset to disc default', 'undo', variant='ghost',
                              clicked=lambda: self.reset_rows('championships'),
                              tooltip='Restore the disc’s availability and belt for the selected championships')
        reset.addWidget(self.t_reset)
        reset.addStretch(1)
        right.body.addLayout(reset)
        right.body.addStretch(1)
        layout.addWidget(_split(left, right, (700, 420)), 1)
        return page

    # ------------------------------------------------------------- host API
    def rules(self):
        return self.model.rule_records if self.model is not None else None

    def rules_action(self, fn):
        r = self.rules()
        if self.busy or r is None:
            return
        before = len(r.history)
        try:
            fn()
        except (ValueError, IndexError, KeyError, StopIteration) as exc:
            self.window.toast(str(exc) or 'This rule cannot be changed.', 'warning')
        if len(r.history) > before or (before == 30 and r.history):
            self._undo.append('rules')
        self.refresh_view()
        self.changed()

    def values_action(self, fn):
        r = self.model
        if self.busy or r is None:
            return
        before = len(r.history)
        try:
            fn()
        except (ValueError, IndexError, KeyError) as exc:
            self.window.toast(str(exc), 'warning')
        if len(r.history) > before or (before == 30 and r.history):
            self._undo.append('values')
        self.refresh_view()
        self.changed()

    # ------------------------------------------------------------ lifecycle
    def load(self, context):
        records = TitleMatchRecords.open(context.iso, context.edits, context.files, progress=context.progress)
        records._koc_edits = dict(context.edits)
        return records

    def populate(self, model):
        self.belt_labels = {i: f'{i:04X} · {name}' for i, name in model.belt_names.items()}
        self.refresh_view(all_tabs=True)
        self.promotions.ensure_selection()
        self.titles.ensure_selection()

    def refresh_view(self, all_tabs=False):
        if self.model is None:
            return
        index = self.tabs.currentIndex()
        if all_tabs or index == 0:
            self.refresh_promotions()
        if all_tabs or index == 1:
            self.refresh_titles()
        if all_tabs or index == 2:
            self.rules_panel.refresh()
        if all_tabs or index == 3:
            self.links_panel.refresh()
        self._tab_titles()
        self.undo_button.setEnabled(bool(self._undo) and not self.busy)

    def changed_in_project(self):
        """A promotion's title, a championship's belt or mask changed from the disc in this project (as their rows
        are tinted); else what this page applied."""
        r = self.model
        try:
            if any(r.saved[k][i] != r.defaults[k][i] for k in ('promotions', 'belts', 'masks')
                   for i in range(len(r.defaults[k]))):
                return True
        except (KeyError, IndexError, TypeError, AttributeError):
            pass
        return super().changed_in_project()

    def _tab_titles(self):
        r = self.model
        v, s = r.values, r.saved
        dirty = (any(a != b for a, b in zip(v['promotions'], s['promotions'])),
                 any(v[k][i] != s[k][i] for k in ('belts', 'masks') for i in range(24)),
                 any(val != r.rule_records.saved.get(k) for k, val in r.rule_records.cells.items() if k[0] != 'links')
                 or v['rules'] != list(s['rules']),
                 any(val != r.rule_records.saved.get(k) for k, val in r.rule_records.cells.items() if k[0] == 'links'))
        for i, (name, flag) in enumerate(zip(('Promotions', 'Championships', 'Match Rules', 'Title Links'), dirty)):
            self.tabs.setTabText(i, f'{name}  •' if flag else name)

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(bool(getattr(self, '_undo', None)) and not self.busy)

    # --------------------------------------------------------------- tables
    def flag(self, kind, i):
        r = self.model
        return r.values['promotions'][i] if kind == 'promotions' else (0 if r.values['masks'][i] else 2)

    def default_flag(self, kind, i):
        r = self.model
        return r.defaults['promotions'][i] if kind == 'promotions' else (0 if r.defaults['masks'][i] else 2)

    def saved_flag(self, kind, i):
        r = self.model
        return r.saved['promotions'][i] if kind == 'promotions' else (0 if r.saved['masks'][i] else 2)

    def refresh_promotions(self):
        r = self.model
        rows = []
        for i, name in enumerate(settings.COMPANIES):
            flag = self.flag('promotions', i)
            changed = r.values['promotions'][i] != r.saved['promotions'][i]
            applied = r.saved['promotions'][i] != r.defaults['promotions'][i]
            rows.append({'id': i, 'flag': flag,
                         'cells': {'id': f'{i:04X}', 'name': name, 'count': settings.COUNTS[i],
                                   'availability': ('Available' if flag == 0 else 'Hidden') + f' · {flag:04X}'},
                         'check': AVAILABLE if flag == 0 else HIDDEN,
                         'status': 'success' if flag == 0 else 'text_faint',
                         'tone': 'changed' if changed else 'hidden' if flag else 'applied' if applied else None})
        self.promotions.set_rows(rows)
        self.promotion_selected()

    def refresh_titles(self):
        r = self.model
        v = r.values
        rows = []
        self.titles.view.setUpdatesEnabled(False)
        for i, (p, t) in enumerate(settings.IDENTITIES):
            flag = self.flag('championships', i)
            belt = v['belts'][i]
            changed = any(v[k][i] != r.saved[k][i] for k in ('belts', 'masks'))
            applied = any(r.saved[k][i] != r.defaults[k][i] for k in ('belts', 'masks'))
            company_hidden = v['promotions'][p] != 0
            rows.append({'id': i, 'flag': flag,
                         'cells': {'id': f'{i:04X}', 'promotion': settings.COMPANIES[p], 'name': r.title_names[i],
                                   'mode': 'Tag' if r.tags[i] else 'Singles',
                                   'belt': r.belt_names.get(belt, str(belt)),
                                   'availability': 'Available' if flag == 0 else 'Hidden'},
                         'sort': {'promotion': (p, t)},
                         'check': AVAILABLE if flag == 0 else HIDDEN,
                         'status': 'success' if flag == 0 else 'text_faint',
                         'muted': company_hidden,
                         'tip': (f'{settings.COMPANIES[p]} is hidden, so this title cannot be selected.'
                                 if company_hidden else ''),
                         'tone': 'changed' if changed else 'hidden' if flag else 'applied' if applied else None})
        self.titles.set_rows(rows)
        self.titles.view.setUpdatesEnabled(True)
        self.title_selected()

    def promotion_selected(self):
        r = self.model
        ids = self.promotions.selected_ids()
        ready = r is not None and bool(ids)
        self.p_choice.set_enabled(ready)
        self.p_reset.setEnabled(ready and any(r.values['promotions'][i] != r.defaults['promotions'][i] for i in ids))
        if not ids or r is None:
            self.p_title.setText('Select a promotion')
            self.p_sub.setText('')
            self.p_badge.hide()
            self.p_pancrase.hide()
            self.p_titles.setText('')
            return
        i = ids[0]
        self.p_title.setText(settings.COMPANIES[i] if len(ids) == 1 else f'{len(ids)} promotions selected')
        self.p_sub.setText('Title Match carousel company' if len(ids) == 1 else
                           ', '.join(settings.COMPANIES[j] for j in ids))
        set_badge(self.p_badge, f'{i:04X}' if len(ids) == 1 else '', 'text_muted')
        values = {self.flag('promotions', j) for j in ids}
        self.p_choice.set_value(values.pop() if len(values) == 1 else None,
                                self.default_flag('promotions', i) if len(ids) == 1 else None)
        self.p_pancrase.setVisible(PANCRASE in ids)
        titles = [f'{r.title_names[n]} — {"available" if r.values["masks"][n] else "hidden"}'
                  for n, (p, t) in enumerate(settings.IDENTITIES) if p == i]
        self.p_titles.setText('\n'.join(titles) if len(ids) == 1 else '')

    def title_selected(self):
        r = self.model
        ids = self.titles.selected_ids()
        ready = r is not None and bool(ids)
        self.t_choice.set_enabled(ready)
        self.belt.setEnabled(ready)
        self.belt_button.setEnabled(ready)
        if not ids or r is None:
            self.t_title.setText('Select a championship')
            self.t_sub.setText('')
            for badge in (self.t_company, self.t_mode):
                badge.hide()
            return
        i = ids[0]
        p, t = settings.IDENTITIES[i]
        v = r.values
        self.t_reset.setEnabled(ready and any(v[k][j] != r.defaults[k][j] for k in ('belts', 'masks') for j in ids))
        self.t_title.setText(r.title_names[i] if len(ids) == 1 else f'{len(ids)} championships selected')
        self.t_sub.setText(f'Variants available for this title: {r.variants[i]}' if len(ids) == 1 else
                           ', '.join(r.title_names[j] for j in ids[:6]) + ('…' if len(ids) > 6 else ''))
        set_badge(self.t_company, settings.COMPANIES[p] if len(ids) == 1 else '', 'text_muted')
        set_badge(self.t_mode, ('Tag' if r.tags[i] else 'Singles') if len(ids) == 1 else '', 'text_muted')
        values = {self.flag('championships', j) for j in ids}
        self.t_choice.set_value(values.pop() if len(values) == 1 else None,
                                self.default_flag('championships', i) if len(ids) == 1 else None)
        choices = r.belt_choices(ids)
        current = v['belts'][i]
        self.belt.set_items([self.belt_labels.get(b, f'{b:04X}') for b in choices],
                            self.belt_labels.get(current, f'{current:04X}'))
        self._belt_choices = list(choices)
        mark_changed(self.belt, any(v['belts'][j] != r.saved['belts'][j] for j in ids))

    # -------------------------------------------------------------- actions
    def _selected(self, kind):
        return (self.promotions if kind == 'promotions' else self.titles).selected_ids()

    def set_availability(self, kind, value):
        rows = self._selected(kind)
        if not rows:
            return
        r = self.model
        if kind == 'promotions':
            self.values_action(lambda: r.promotion(rows, value))
        else:
            self.values_action(lambda: r.championship(rows, value))

    def toggle(self, kind, key):
        table = self.promotions if kind == 'promotions' else self.titles
        rows = table.selected_ids()
        if key not in rows:
            rows = [key]
            table.select_ids(rows)
        value = 2 if self.flag(kind, key) == 0 else 0
        r = self.model
        self.values_action(lambda: (r.promotion if kind == 'promotions' else r.championship)(rows, value))

    def reset_rows(self, kind):
        rows = self._selected(kind)
        if rows:
            self.values_action(lambda: self.model.reset_rows(kind, rows))

    def change_belt(self):
        rows = self.titles.selected_ids()
        index = self.belt.currentIndex()
        if rows and 0 <= index < len(self._belt_choices):
            belt = self._belt_choices[index]
            self.values_action(lambda: self.model.belt(rows, belt))

    def show_links(self, promotion):
        self.tabs.setCurrentIndex(3)
        if self.links_panel.table.search is not None:
            self.links_panel.table.search.setText(settings.COMPANIES[promotion])

    def undo(self):
        r = self.model
        if r is None or not self._undo:
            return
        kind = self._undo.pop()
        if kind == 'rules':
            r.rule_records.undo()
        else:
            r.undo()
        self.refresh_view()
        self.changed()

    # --------------------------------------------------------------- drafts
    def pending(self):
        r = self.model
        if r is None:
            return {}
        drafts = {}
        for key, old in r.saved.items():
            for i, (a, b) in enumerate(zip(old, r.values[key])):
                if a != b:
                    drafts['value', key, i] = (a, b)
        rules = rules_drafts(r.rule_records)
        if rules:
            drafts['rules'] = rules
        return drafts

    def stage(self, model, drafts):
        draft = copy.copy(model)
        draft.values = {k: list(v) for k, v in model.values.items()}
        draft.history = []
        for key, change in drafts.items():
            if key == 'rules':
                continue
            _, field, i = key
            old, new = change
            if draft.values[field][i] not in (old, new):
                raise ValueError('This Title Match setting changed in another editor. Reload Title Matches.')
            draft.values[field][i] = new
        draft.rule_records = rules_rebase(model.rule_records, drafts.get('rules'))
        return draft.stage(model, getattr(model, '_koc_edits', {}))

    def discard(self):
        self._undo = []
        r = self.model
        if r is not None:
            r.values = {k: list(v) for k, v in r.saved.items()}
            r.history = []
            r.rule_records.reset()
