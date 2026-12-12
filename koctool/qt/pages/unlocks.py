"""Project-wide unlock switches and (KOC II) restorations of hidden content such as Pancrase."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QHBoxLayout, QScrollArea, QSplitter, QTabWidget, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.model.restoration import OPTIONS, PROFILE, Restoration
from koctool.model.unlock_records import UnlockRecords
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.modes_common import (AVAILABLE, HIDDEN, UNLOCK, BusyBodyMixin, Column, RecordTable, detail_header,
                                           info_card, note, on_theme, section, set_badge, tokens)
from koctool.qt.widgets import Card, IconBadge, button, label

GREEN, RED = 'SLPM_652.06', 'SLPM_651.76'
COMBINED = 64
PARTIAL_KEYS = ('pancrase_campaign', 'pancrase_referee', 'pancrase_title_match')
CONTENT_LIMIT = 400
AUDIT_NOTE = ('Survival Road: Pancrase rules and menu artwork survive, but its opponent list is missing. Populate it '
              'in Survival → Opponents, then enable its route above.\n\nWAR: the ring is restored above. Retained shirts '
              'can be enabled in Edit Mode Parts. No separate WAR campaign was found.')
LEGACY_NOTES = {
    RED: ('King of Colosseum (Red) has no restoration switches. Its hidden content is controlled by native unlock IDs: '
          'every part, wrestler, promotion, venue and ring stores an availability flag — 0000 is always available, '
          'FFFF is hidden and any other value waits for that game unlock.'),
    GREEN: ('King of Colosseum (Green) has no restoration switches. Its hidden content is controlled by native unlock '
            'IDs: every part, wrestler, promotion, venue and ring stores an availability flag — 0000 is always '
            'available, FFFF is hidden and any other value waits for that game unlock.\n\nUnlock 0040 “Combine Red and '
            'Green discs” turns on the native combined-disc checks: Red-disc venues and ring designs, Trial Road routes '
            'and the Red roster become available, and Disc Change is removed from Mode Select.'),
}
LEGACY_HOW = ('Force an unlock on in the Unlocks tab, or change individual flags in Edit Mode Parts, Wrestlers, '
              'Promotions and Referees.')


class UnlocksModel:
    """Working state for both sections; ``saved`` values are the loaded project state."""

    def __init__(self, unlocks, restoration, context, extras=None):
        self.unlocks, self.restoration = unlocks, restoration
        self.iso, self.edits, self.files = context.iso, dict(context.edits), dict(context.files)
        self.saved = frozenset(unlocks.selected)
        self.values = set(self.saved)
        self.restore_saved, self.restore_errors = restoration.states()
        self.restore_values = dict(self.restore_saved)
        # KOC II's extras (unlocks_extras.load): the Secret Shop's rows edited ({line: ShopRow}), the password
        self.extras = extras
        self.shop_values = {}
        self.password_value = extras.password if extras is not None else ''
        self.history = []

    @property
    def profile(self):
        return self.unlocks.profile

    def reset(self):
        self.values = set(self.saved)
        self.restore_values = dict(self.restore_saved)
        self.shop_values = {}
        self.password_value = self.extras.password if self.extras is not None else ''
        self.history = []

    def remember(self):
        self.history.append((set(self.values), dict(self.restore_values), dict(self.shop_values), self.password_value))
        self.history = self.history[-50:]

    def undo(self):
        if self.history:
            self.values, self.restore_values, self.shop_values, self.password_value = self.history.pop()

    def state(self, row):
        if row.id in self.values or row.id in (0, 1):
            return AVAILABLE
        return HIDDEN if row.name == 'Hidden' else UNLOCK


class UnlocksPage(BusyBodyMixin, EditorPage):
    def build(self, body):
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last change')
        self.toolbar_left.addWidget(self.undo_button)
        self.option_widgets = {}
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.addTab(self._unlocks_tab(), 'Unlocks')
        self.hidden_tab = QWidget()
        self.hidden_layout = QVBoxLayout(self.hidden_tab)
        self.hidden_layout.setContentsMargins(0, 8, 0, 0)
        self.tabs.addTab(self.hidden_tab, 'Hidden Content')
        # KOC II: the Secret Shop and the developers' files, each a tab (added when a KOC II project loads; the
        # user, 2026-10-22: "Implement the Unlocks and hidden extras in the unlockables page", "Developer stuff on a
        # the Unlockables page in tabs")
        self.shop_tab = self.moves_tab = self.sounds_tab = None
        self.extras_cards = None
        layout.addWidget(self.tabs)
        on_theme(body, lambda: self.model is not None and self.refresh_view())

    # ----------------------------------------------------------------- unlocks
    def _unlocks_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(note('Tick an unlock to force it on for the whole game; clear it to keep the normal game '
                              'behaviour. Hidden IDs can be forced on too. Options that are naturally available stay '
                              'ticked. Start the rebuilt game with a fresh save to apply startup changes.', 'faint'))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        left = Card(padding=12, spacing=8)
        left.add(section('Native unlock IDs'))
        self.force_button = button('Force on', 'unlock', clicked=lambda: self.set_selected(True),
                                   tooltip='Force the selected unlocks on')
        self.normal_button = button('Game behaviour', 'undo', variant='ghost', clicked=lambda: self.set_selected(False),
                                    tooltip='Restore the normal game unlock requirements for the selection')
        self.table = RecordTable(
            [Column('id', 'ID', 62, mono=True), Column('name', 'Unlock', 210),
             Column('groups', 'Known Content', stretch=True),
             Column('state', 'Status', 168, check=True, status=True,
                    tip='Ticked = available (forced on or naturally). Click the box to force an unlock on or off.')],
            placeholder='Search IDs, names or content', legend=('changed', 'applied', 'hidden'),
            filters=(('All', None), ('Available', lambda r: r['state'] == AVAILABLE),
                     ('Unlockable', lambda r: r['state'] == UNLOCK), ('Hidden', lambda r: r['state'] == HIDDEN),
                     ('Forced on', lambda r: r['forced']), ('Not yet identified', lambda r: not r['known'])),
            extras=(self.force_button, self.normal_button), count_text='{shown} of {total} unlock IDs')
        self.table.selection_changed.connect(self.selected)
        self.table.check_clicked.connect(self.toggle)
        left.add(self.table)
        splitter.addWidget(left)
        right = Card(padding=16, spacing=10)
        head, self.u_title, self.u_sub, badges, _ = detail_header('Select an Unlock')
        self.u_state = label('', 'badge')
        self.u_forced = label('', 'badge')
        badges.addWidget(self.u_state)
        badges.addWidget(self.u_forced)
        right.add(head)
        right.add(section('Known affected content'))
        self.content = QTreeWidget()
        self.content.setHeaderHidden(True)
        self.content.setRootIsDecorated(True)
        self.content.setUniformRowHeights(True)
        right.add(self.content)
        self.u_note = info_card('', 'info', 'info')
        right.add(self.u_note)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([720, 460])
        layout.addWidget(splitter, 1)
        return page

    # ------------------------------------------------------------------ hidden
    def _build_hidden(self, model):
        while self.hidden_layout.count():
            widget = self.hidden_layout.takeAt(0).widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.option_widgets = {}
        self.extras_cards = None
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        holder = QWidget()
        holder.setMaximumWidth(1100)
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 8, 8)
        column.setSpacing(10)
        scroll.setWidget(holder)
        self.hidden_layout.addWidget(scroll)
        if model.profile != PROFILE:
            card = Card(padding=18, spacing=10)
            top = QHBoxLayout()
            top.setSpacing(12)
            top.addWidget(IconBadge('eye-off', tokens().info, 40), 0, Qt.AlignmentFlag.AlignTop)
            text = QVBoxLayout()
            text.setSpacing(6)
            text.addWidget(label('How Hidden Content Works on This Disc', 'h2'))
            text.addWidget(label(LEGACY_NOTES.get(model.profile, ''), 'muted', wrap=True))
            text.addWidget(label(LEGACY_HOW, 'muted', wrap=True))
            top.addLayout(text, 1)
            card.body.addLayout(top)
            actions = QHBoxLayout()
            if model.profile == GREEN:
                actions.addWidget(button('Show unlock 0040', 'unlock', variant='primary',
                                         clicked=lambda: self.show_unlock(COMBINED)))
            actions.addWidget(button('Edit Mode Parts', 'shirt', variant='ghost',
                                     clicked=lambda: self.window.show_page('edit_mode')))
            actions.addWidget(button('Promotions', 'flag', variant='ghost',
                                     clicked=lambda: self.window.show_page('promotions')))
            actions.addWidget(button('Referees', 'whistle', variant='ghost',
                                     clicked=lambda: self.window.show_page('referees')))
            actions.addStretch(1)
            card.body.addLayout(actions)
            column.addWidget(card)
            column.addWidget(note('Pancrase restorations (Survival road, Title Match, Match Maker, referee, fans, rules, '
                                  'logo and rings) apply to King of Colosseum II projects.', 'faint'))
            column.addStretch(1)
            return
        column.addWidget(note('Restoration switches for content that exists on the King of Colosseum II disc but is '
                              'disabled. Individual parts are edited in Edit Mode Parts and groups in Promotions.',
                              'faint'))
        for key, title, text in OPTIONS:
            card = Card(padding=14, spacing=4)
            card.setObjectName('KocOption')
            row = QHBoxLayout()
            row.setSpacing(10)
            box = QCheckBox(title)
            box.setTristate(False)
            box.setCursor(Qt.CursorShape.PointingHandCursor)
            box.clicked.connect(lambda _=False, k=key: self.toggle_option(k))
            row.addWidget(box)
            row.addStretch(1)
            badge = label('', 'badge')
            row.addWidget(badge)
            card.body.addLayout(row)
            body = label('', 'muted', wrap=True)
            body.setContentsMargins(25, 0, 0, 0)
            card.body.addWidget(body)
            if key == 'pancrase_survival':
                links = QHBoxLayout()
                links.setContentsMargins(25, 4, 0, 0)
                links.addWidget(button('Survival opponents…', 'route',
                                       clicked=lambda: self.window.show_page('survival', path=6),
                                       tooltip='Populate the Pancrase singles list (Survival → Opponents)'))
                links.addStretch(1)
                card.body.addLayout(links)
            elif key == 'pancrase_rules':
                links = QHBoxLayout()
                links.setContentsMargins(25, 4, 0, 0)
                links.addWidget(button('Match Rules…', 'scale', variant='ghost',
                                       clicked=lambda: self.window.show_page('match_rules', mode='Exhibition'),
                                       tooltip='Rule style 0002 availability can also be set in Match Rules'))
                links.addStretch(1)
                card.body.addLayout(links)
            elif key == 'pancrase_title_match':
                links = QHBoxLayout()
                links.setContentsMargins(25, 4, 0, 0)
                links.addWidget(button('Title Matches…', 'trophy', variant='ghost',
                                       clicked=lambda: self.window.show_page('title_matches'),
                                       tooltip='Championship availability, belts and rules'))
                links.addStretch(1)
                card.body.addLayout(links)
            column.addWidget(card)
            self.option_widgets[key] = (card, box, body, badge, text)
        column.addWidget(info_card(AUDIT_NOTE, 'info', 'info', title='What Else Survives on the Disc'))
        self.extras_cards = None
        if model.extras is not None:
            from koctool.qt.pages.unlocks_extras import ExtrasCards
            self.extras_cards = ExtrasCards(self, column, model)
        column.addStretch(1)
        on_theme(holder, self.refresh_hidden)

    # --------------------------------------------------------------- lifecycle
    def on_show(self, unlock=None, **kwargs):
        if unlock is not None:
            self._pending_unlock = unlock
        super().on_show(**kwargs)
        if getattr(self, '_pending_unlock', None) is not None and self.model is not None:
            self.show_unlock(self._pending_unlock)
            self._pending_unlock = None

    def load(self, context):
        unlocks = UnlockRecords.open(context.iso, context.edits, context.files,
                                     progress=lambda m, p: context.progress(m, p * 0.7))
        context.progress('Checking restorations…', 75)
        restoration = Restoration.open(context.iso, context.edits, context.files)
        context.progress('Reading the Secret Shop and the developers\' files…', 88)
        from koctool.qt.pages.unlocks_extras import load as load_extras
        return UnlocksModel(unlocks, restoration, context, load_extras(unlocks, context.iso))

    def populate(self, model):
        self.rows = {row.id: row for row in model.unlocks.rows}
        self._build_hidden(model)
        self.tabs.setTabText(1, 'Hidden Content')
        self._extra_tabs(model)
        self.refresh_view()
        self.table.ensure_selection()
        if getattr(self, '_pending_unlock', None) is not None:
            self.show_unlock(self._pending_unlock)
            self._pending_unlock = None

    def _extra_tabs(self, model):
        """KOC II's Secret Shop and developer tabs: there (filled) for a KOC II project, gone for Red / Green."""
        from koctool.qt.pages import unlocks_extras as extras
        if model.extras is None:
            for tab in (self.shop_tab, self.moves_tab, self.sounds_tab):
                if tab is not None and self.tabs.indexOf(tab) >= 0:
                    self.tabs.removeTab(self.tabs.indexOf(tab))
            return
        if self.shop_tab is None:
            self.shop_tab = extras.ShopTab(self)
            self.moves_tab = extras.moves_tab()
            self.sounds_tab = extras.sounds_tab()
        for tab, title in ((self.shop_tab, 'Secret Shop'), (self.moves_tab, 'Move Spreadsheet'),
                           (self.sounds_tab, 'Voice Script')):
            if self.tabs.indexOf(tab) < 0:
                self.tabs.addTab(tab, title)
        extras.fill_moves(self.moves_tab, model.extras.moves)
        extras.fill_sounds(self.sounds_tab, model.extras.sounds)

    def refresh_view(self):
        if self.model is None:
            return
        self.refresh_unlocks()
        self.refresh_hidden()
        m = self.model
        self.tabs.setTabText(0, 'Unlocks  •' if m.values != set(m.saved) else 'Unlocks')
        hidden_pending = bool(self.restore_pending()) or (m.extras is not None and m.password_value != m.extras.password)
        self.tabs.setTabText(1, 'Hidden Content  •' if hidden_pending else 'Hidden Content')
        if m.extras is not None and self.shop_tab is not None:
            self.shop_tab.refresh()
            self.tabs.setTabText(self.tabs.indexOf(self.shop_tab), 'Secret Shop  •' if m.shop_values else 'Secret Shop')
        if self.extras_cards is not None:
            self.extras_cards.refresh()
        self.refresh_buttons()

    def force_ids(self, ids):
        """Force unlock IDs on (None: every one the game lets be forced), as the Unlocks tab's Force on."""
        if self.model is None:
            return
        if ids is None:
            ids = [r.id for r in self.model.unlocks.rows if r.editable and r.id not in (0, 1)]
        self.set_selected(True, list(ids))

    def revert_unlock_everything(self):
        """Return every forced unlock to its native game condition."""
        if self.model is None or self.busy or not self.model.values:
            return
        self.set_selected(False, list(self.model.values))
        self.window.toast('Unlock overrides cleared. Apply changes, save and rebuild the ISO.', 'success')

    def changed_in_project(self):
        """Unlocks the project sets (as their rows are tinted); else what this page applied."""
        m = self.model
        return bool(m is not None and m.saved) or super().changed_in_project()

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(bool(self.model is not None and self.model.history) and not self.busy)

    # ------------------------------------------------------------ unlock table
    def refresh_unlocks(self):
        m = self.model
        green = m.profile == GREEN
        rows = []
        for row in m.unlocks.rows:
            state = m.state(row)
            forced = row.id in m.values
            changed = forced != (row.id in m.saved)
            name = row.name
            # (the badges' words; the user, 2026-10-22: "Remember Available, Unlockable, Hidden badge flag names")
            text = {AVAILABLE: 'Available · forced on' if forced and row.id not in (0, 1) else 'Available',
                    UNLOCK: 'Unlockable', HIDDEN: 'Hidden'}[state]
            rows.append({'id': row.id, 'state': state, 'forced': forced, 'known': bool(row.content),
                         'cells': {'id': f'{row.id:04X}', 'name': name, 'groups': row.groups, 'state': text},
                         'search': ' '.join(n for _, n in row.content[:200]),
                         'check': state, 'locked': row.id in (0, 1) or not row.editable,
                         'status': {AVAILABLE: 'success', UNLOCK: 'warning', HIDDEN: 'text_faint'}[state],
                         'muted': not row.content,
                         'tip': ('Combine Red and Green discs — see the note on the right.' if green and row.id == COMBINED
                                 else ''),
                         'tone': 'changed' if changed else 'hidden' if state == HIDDEN else
                                 'applied' if row.id in m.saved else None})
        self.table.set_rows(rows)
        self.selected()

    def selected(self):
        m = self.model
        ids = self.table.selected_ids()
        ready = m is not None and bool(ids)
        editable = [i for i in ids if i not in (0, 1) and m is not None and self.rows[i].editable]
        self.force_button.setEnabled(ready and any(i not in m.values for i in editable))
        self.normal_button.setEnabled(ready and any(i in m.values for i in editable))
        self.content.clear()
        if not ids or m is None:
            self.u_title.setText('Select an unlock')
            self.u_sub.setText('')
            for badge in (self.u_state, self.u_forced):
                badge.hide()
            self.u_note.hide()
            return
        row = self.rows[ids[0]]
        state = m.state(row)
        self.u_title.setText(f'{row.id:04X} · {row.name}' if len(ids) == 1 else f'{len(ids)} unlocks selected')
        group_count = len({group for group, _ in row.content})
        self.u_sub.setText((f'{len(row.content):,} known reference{"s" if len(row.content) != 1 else ""} in '
                            f'{group_count} group{"s" if group_count != 1 else ""}' if row.content else
                            'No known content yet') if len(ids) == 1 else
                           ', '.join(f'{i:04X}' for i in ids[:12]) + ('…' if len(ids) > 12 else ''))
        set_badge(self.u_state, {AVAILABLE: 'Available', UNLOCK: 'Unlockable', HIDDEN: 'Hidden'}[state],
                  {AVAILABLE: 'success', UNLOCK: 'warning', HIDDEN: 'text_faint'}[state])
        forced = row.id in m.values
        pending = forced != (row.id in m.saved)
        set_badge(self.u_forced, ('Forced on' if forced else 'Normal behaviour') + (' · not applied' if pending else '')
                  if row.id not in (0, 1) else '', 'warning' if pending else 'text_muted')
        if row.content:
            groups = {}
            for group, name in row.content:
                groups.setdefault(group, []).append(name)
            for group, names in groups.items():
                top = QTreeWidgetItem([f'{group}  ({len(names)})'])
                font = top.font(0)
                font.setBold(True)
                top.setFont(0, font)
                for name in names[:CONTENT_LIMIT]:
                    QTreeWidgetItem(top, [name])
                if len(names) > CONTENT_LIMIT:
                    QTreeWidgetItem(top, [f'…and {len(names) - CONTENT_LIMIT} more'])
                self.content.addTopLevelItem(top)
            if len(groups) <= 3:
                self.content.expandAll()
        else:
            QTreeWidgetItem(self.content, ['No content references have been identified for this native flag yet.'])
        notes = []
        if m.profile == GREEN and row.id == COMBINED:
            notes.append('Enables the native combined-disc checks and hides Disc Change from Mode Select. Other '
                         'numbered unlocks remain controlled separately.')
        if row.name == 'Hidden':
            notes.append('Forces this native unlock ID on. Missing body-shape masks are restored independently of '
                         'availability when applying. Existing compatibility choices are kept; entrance calls '
                         '0136–014F are excluded.')
        if row.id in (0, 1):
            notes.append('Available: content using this ID is never locked.')
        self.u_note.text.setText('\n\n'.join(notes))
        self.u_note.setVisible(bool(notes) and len(ids) == 1)

    def toggle(self, key):
        ids = self.table.selected_ids()
        if key not in ids:
            ids = [key]
            self.table.select_ids(ids)
        self.set_selected(key not in self.model.values, ids)

    def set_selected(self, value, ids=None):
        m = self.model
        if m is None or self.busy:
            return
        ids = ids if ids is not None else self.table.selected_ids()
        targets = [i for i in ids if self.rows[i].editable and not (i in (0, 1) and value)]
        if not targets:
            return
        new = set(m.values)
        for i in targets:
            (new.add if value else new.discard)(i)
        if new != m.values:
            m.remember()
            m.values = new
        self.refresh_view()
        self.changed()

    def show_unlock(self, unlock):
        self.tabs.setCurrentIndex(0)
        self.table.set_filter('All')
        if self.table.search is not None:
            self.table.search.clear()
        self.table.select_ids([unlock])

    # ---------------------------------------------------------- restorations
    def restore_pending(self):
        m = self.model
        if m is None:
            return {}
        return {key: bool(m.restore_values[key]) for key, value in m.restore_saved.items()
                if m.restore_values.get(key) != value and key not in m.restore_errors}

    def refresh_hidden(self):
        m = self.model
        if m is None or not self.option_widgets:
            return
        t = tokens()
        for key, (card, box, body, badge, text) in self.option_widgets.items():
            error = m.restore_errors.get(key)
            value = m.restore_values.get(key, 0)
            saved = m.restore_saved.get(key, 0)
            box.blockSignals(True)
            box.setTristate(value == -1)
            box.setCheckState(Qt.CheckState.PartiallyChecked if value == -1 else
                              Qt.CheckState.Checked if value == 1 else Qt.CheckState.Unchecked)
            box.blockSignals(False)
            box.setEnabled(error is None)
            suffix = ''
            if saved == -1:
                suffix = (' An earlier or partial restoration is present. Select this option and apply to complete '
                          'all repairs.' if key in PARTIAL_KEYS else ' Some items are already enabled.')
                if key == 'pancrase_rules':
                    suffix = ' Rule style 0002 is already available through a Match Rules override.'
            body.setText(error or text + suffix)
            body.setProperty('role', 'error' if error else 'muted')
            body.style().unpolish(body)
            body.style().polish(body)
            changed = error is None and value != saved
            set_badge(badge, 'Not applied' if changed else 'Enabled' if saved == 1 else 'Partial' if saved == -1 else '',
                      'warning' if changed else 'success' if saved == 1 else 'info')
            card.setStyleSheet(f'#KocOption {{ background: {t.changed}; border-color: {t.warning}; }}' if changed else '')

    def toggle_option(self, key):
        m = self.model
        if m is None or self.busy or key in m.restore_errors:
            return
        m.remember()
        m.restore_values[key] = 0 if m.restore_values.get(key) == 1 else 1
        self.refresh_view()
        self.changed()

    def undo(self):
        if self.model is not None and self.model.history:
            self.model.undo()
            self.refresh_view()
            self.changed()

    # ----------------------------------------------------------------- drafts
    def pending(self):
        m = self.model
        if m is None:
            return {}
        drafts = {}
        unlocks = {i: i in m.values for i in m.values ^ set(m.saved)}
        if unlocks:
            drafts['unlocks'] = unlocks
        restore = self.restore_pending()
        if restore:
            drafts['restore'] = (restore, dict(m.restore_saved))
        if m.extras is not None:
            if m.shop_values:
                drafts['shop'] = {line: row.cells() for line, row in m.shop_values.items()}
            if m.password_value != m.extras.password:
                drafts['password'] = m.password_value
        return drafts

    def stage(self, model, drafts):
        edits, files = {}, {}
        if 'unlocks' in drafts:
            current = model.unlocks
            values = set(current.selected)
            for index, value in drafts['unlocks'].items():
                (values.add if value else values.discard)(index)
            if values:
                replacement, changes, plan = current.stage_all(values)
            else:
                # Removing overrides only restores the native unlock routine.
                # Do not run further part/compatibility repairs on a revert.
                replacement, changes, plan = current.stage(values), None, None
            if plan is not None:
                from koctool.projects.project_replacements import ArchiveEdit
                text = current.text
                edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
                files[text.iso_key] = plan
            files[current.key] = replacement
        if 'restore' in drafts:
            settings, saved = drafts['restore']
            restoration = model.restoration
            if edits or files:
                restoration = Restoration.open(model.iso, {**model.edits, **edits}, {**model.files, **files})
            states, errors = restoration.states()
            for key, value in settings.items():
                if key in errors:
                    raise ValueError(errors[key])
                if states.get(key) not in (saved.get(key), int(value)):
                    raise ValueError('This restoration changed in another editor. Revert Unlocks & Hidden before '
                                     'editing it again.')
            more_edits, more_files = restoration.stage(settings, {**model.edits, **edits})
            edits.update(more_edits)
            files.update(more_files)
        if ('shop' in drafts or 'password' in drafts) and model.extras is None:
            raise ValueError('The Secret Shop and the password are King of Colosseum II\'s.')
        if 'shop' in drafts:
            from koctool.qt.pages.unlocks_extras import stage_shop
            edits, files = stage_shop(model, drafts['shop'], edits, files)
        if 'password' in drafts:
            from koctool.qt.pages.unlocks_extras import stage_password
            files = stage_password(model, drafts['password'], files)
        return edits, files

    def discard(self):
        if self.model is not None:
            self.model.reset()
