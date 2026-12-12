"""Match Maker (KOC II): scenario pools, group quotas, shows, titles and attendance.

Built on ``koctool.model.match_maker``. Every table the model exposes is shown;
columns whose native meaning has not been traced stay read-only (muted, italic
headers) and are preserved byte for byte. Pool membership, parents and
subgroups are edited on the Promotions page (Match Maker · Scenario N).

Drafts are cell-level ``{(section, scenario, row, key): value}``; pool rows are
keyed by wrestler ID so a reorder applied from Promotions never shifts them.
Apply re-opens the model from the current session and re-applies the drafts.
"""
import copy

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QComboBox, QTabWidget, QVBoxLayout, QWidget

from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.promotion_grid import GridColumn, GridModel, fit_columns, grid_view
from koctool.qt.pages.promotion_widgets import normalized
from koctool.qt.widgets import Card, SearchField, button, hbox, label

KOC2 = ('SLPM_656.02',)

SECTION_NOTES = {
    'pool': ('The full scenario pool (file2010). Each show selects from it using the show-eligibility mask, group '
             'quotas and current champions, so the available roster can vary between campaigns. Membership, parent '
             'and subgroup promotions are edited on the Promotions page.'),
    'quotas': ('Per-group limits for each show (how many wrestlers of a promotion a show may book). Groups are '
               'promotion names; rename them on the Promotions page and these rows follow.'),
    'shows': ('Show definitions. Venue choices select their native arena; any other name is shown as written and uses '
              'the generic venue (ID 11), and text from “(” on is not displayed. Rules and participant text are '
              'read-only.'),
    'titles': ('Starting champions are matched against this scenario’s pool by name (the game searches for the text '
               'inside each wrestler’s name). A name that matches nobody gives the title no starting champion. '
               '○/× flags are stored as on/off.'),
    'attendance': 'Attendance rows are parsed in groups of eight (u16 attendance, byte percentage).',
    'boss': 'The advice index: per category, the advice items each show offers (read with the briefing and advice '
            'files). Read-only; preserved byte for byte.',
}


def _model_module():
    try:
        from koctool.model import match_maker
    except ImportError:
        return None
    return match_maker if hasattr(match_maker, 'MatchMaker') else None


class SectionTab(QWidget):
    def __init__(self, page, section, title):
        super().__init__()
        self.page, self.section = page, section
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 0)
        card = Card(padding=12, spacing=8)
        self.heading = label(title.upper(), 'section')
        self.count = label('', 'badge')
        self.search = SearchField('Filter rows')
        self.search.setMaximumWidth(260)
        self.search.textChanged.connect(lambda *_: self.apply_filter())
        self.actions = hbox()
        card.add(hbox(self.heading, self.count, 'stretch', self.actions, self.search))
        self.grid = GridModel(self)
        self.grid.setter = lambda row, column, value: page.grid_set(section, row, column, value)
        self.grid.on_error = page.show_error
        self.grid.cell_editable = lambda row, column: not page.busy
        self.table = grid_view(self.grid)
        card.body.addWidget(self.table, 1)
        self.error = label('', 'error', wrap=True)
        self.error.hide()
        card.add(self.error)
        self.detail = None
        if section == 'shows':
            self.detail = label('', 'muted', wrap=True, selectable=True)
            self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            self.detail.setMinimumHeight(96)
            card.add(label('RULES & PARTICIPANTS (READ-ONLY)', 'section'))
            card.add(self.detail)
            self.table.selectionModel().currentChanged.connect(lambda *_: self.show_detail())
        self.note = label(SECTION_NOTES.get(section, ''), 'faint', wrap=True)
        card.add(self.note)
        layout.addWidget(card)
        self.loaded_key = None

    def show_detail(self):
        if self.detail is None:
            return
        index = self.table.currentIndex()
        row = index.row() if index.isValid() else 0
        if not 0 <= row < len(self.grid.values):
            self.detail.setText('')
            return
        keys = [c.key for c in self.grid.columns]
        values = dict(zip(keys, self.grid.values[row]))
        rules = (values.get('rules') or '').strip('"')
        people = values.get('column9') or ''
        name = values.get('name') or ''
        self.detail.setText(f'{name}\nParticipants: {people}\n{rules}' if name else rules)

    def apply_filter(self):
        needle = normalized(self.search.text())
        for row in range(self.grid.rowCount()):
            text = ' '.join(self.grid.text(row, column, value) for column, value in enumerate(self.grid.values[row]))
            self.table.setRowHidden(row, bool(needle) and needle not in normalized(text))


class MatchMakerPage(EditorPage):
    title = 'Match Maker'
    games = KOC2
    unsupported_text = 'Match Maker exists only in King of Colosseum II.'

    def __init__(self, window):
        self.drafts = {}
        self.history = []
        self.scenario = 1
        self._base_cache = {}
        self._original_cache = {}
        self._names = None
        super().__init__(window)
        undo = QShortcut(QKeySequence.StandardKey.Undo, self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo)

    # ================================================================= build
    def build(self, body):
        self.toolbar_left.addWidget(label('Scenario', 'muted'))
        self.scenario_box = QComboBox()
        self.scenario_box.setMinimumWidth(220)
        self.scenario_box.activated.connect(self._scenario_chosen)
        self.toolbar_left.addWidget(self.scenario_box)
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last Match Maker edit (Ctrl+Z)')
        self.toolbar_left.addWidget(self.undo_button)
        self.files_label = label('', 'faint')
        self.toolbar_left.addWidget(self.files_label)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.currentChanged.connect(lambda *_: self._fill_current())
        layout.addWidget(self.tabs)
        self.section_tabs = {}
        self.promotions_button = button('Edit membership in Promotions', 'external', variant='ghost',
                                        clicked=self.open_promotions,
                                        tooltip='Open this scenario’s pool on the Promotions page (membership, parent '
                                                'and subgroup promotions, slot order)')

    # ========================================================= EditorPage API
    def load(self, context):
        module = _model_module()
        if module is None:
            raise ValueError('The Match Maker model (koctool.model.match_maker) is not available yet.')
        current = module.MatchMaker.open(context.iso, context.edits, context.files, progress=context.progress)
        base = copy.copy(current)
        base.files = current.saved
        base.history = []
        current.base = base
        try:
            current.original = module.MatchMaker.open(context.iso, {}, {})
        except ValueError:
            current.original = None
        current.promotion_codes = {}
        try:
            from koctool.model.stable_records import StableRecords
            records = StableRecords(current.text)
            bank = next(b for b in records.banks if b.names_file == 2021)
            current.promotion_codes = {s.order: (s.id, s.name) for s in records.stables(bank)}
        except (ValueError, StopIteration, IndexError):
            pass
        return current

    def populate(self, model):
        self.history.clear()
        self._base_cache.clear()
        self._original_cache.clear()
        self._names = None
        scenarios = [p for p, _ in model.scenarios]
        if self.scenario not in scenarios:
            self.scenario = scenarios[0]
        self.scenario_box.blockSignals(True)
        self.scenario_box.clear()
        for p, name in model.scenarios:
            self.scenario_box.addItem(f'{p} · {name}', p)
        self.scenario_box.setCurrentIndex(scenarios.index(self.scenario))
        self.scenario_box.blockSignals(False)
        if [s for s, _ in model.sections] != list(self.section_tabs):
            current = self.tabs.currentIndex()
            self.tabs.blockSignals(True)
            self.tabs.clear()
            self.section_tabs = {}
            for section, title in model.sections:
                tab = SectionTab(self, section, title)
                self.section_tabs[section] = tab
                self.tabs.addTab(tab, title.split(' (')[0])
            if 'pool' in self.section_tabs:
                self.section_tabs['pool'].actions.addWidget(self.promotions_button)
            self.tabs.setCurrentIndex(max(0, current))
            self.tabs.blockSignals(False)
        for tab in self.section_tabs.values():
            tab.loaded_key = None
        self._fill_current()
        self.status('Match Maker: choose a scenario, then double-click a cell to edit it.')

    def pending(self):
        return dict(self.drafts)

    def stage(self, model, drafts):
        for key, value in sorted(drafts.items(), key=lambda item: repr(item[0])):
            section, p, row, column = key
            try:
                model.set(section, p, self._row(model, section, p, row), column, value)
            except ValueError as exc:
                raise ValueError(f'Scenario {p}, {dict(model.sections)[section]}: {exc}') from exc
        return model.stage()

    def discard(self):
        self.drafts.clear()
        self.history.clear()
        if self.model is not None:
            self.model.reset()
        for tab in self.section_tabs.values():
            tab.loaded_key = None

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(self.model is not None and not self.busy and bool(self.history))

    def _show_failure(self, exc):
        super()._show_failure(exc)
        if _model_module() is None:
            self.failed_state.set_text('Match Maker Model Not Available',
                                       'koctool.model.match_maker is not installed yet. Nothing can be edited until '
                                       'it is.')

    # ================================================================ helpers
    @staticmethod
    def _row(model, section, p, row):
        """Draft row → current row index (pool rows are stored as ('id', wrestler))."""
        if isinstance(row, tuple):
            wrestler = row[1]
            for index in range(model.rows('pool', p)):
                if model.value('pool', p, index, 'wrestler') == wrestler:
                    return index
            raise ValueError(f'Wrestler {wrestler:04X} is no longer in this scenario pool.')
        return row

    def _draft_row(self, section, p, row):
        if section == 'pool':
            return ('id', self.model.value('pool', p, row, 'wrestler'))
        return row

    def _pool_names(self):
        if self._names is None:
            names = getattr(self.model, '_names', None)
            try:
                self._names = {identity: forms[0] for identity, forms in names().items()} if names else {}
            except (ValueError, IndexError):
                self._names = {}
        return self._names

    def _cell_value(self, model, section, p, row, key):
        if section == 'pool' and key == 'name' and model is self.model and self._pool_names():
            return self._pool_names().get(model.value('pool', p, row, 'wrestler'), '')
        try:
            return model.value(section, p, row, key)
        except (ValueError, IndexError):
            return None

    def _reference(self, cache, model, section, p, columns):
        """{draft row: [editable values]} for the session baseline / the original disc (cached)."""
        key = (section, p)
        if key not in cache:
            cache[key] = None
            if model is not None:
                try:
                    cache[key] = {
                        (('id', model.value('pool', p, row, 'wrestler')) if section == 'pool' else row):
                            [self._cell_value(model, section, p, row, c.key) if c.editable else None for c in columns]
                        for row in range(model.rows(section, p))}
                except ValueError:
                    pass
        return cache[key]

    def show_error(self, text):
        tab = self.tabs.currentWidget()
        if isinstance(tab, SectionTab):
            tab.error.setText(text)
            tab.error.setVisible(bool(text))

    # ================================================================ editing
    def set_value(self, section, row, key, value, p=None):
        """Draft one cell (raises ValueError when the model rejects it)."""
        m = self.model
        if m is None or self.busy:
            return False
        p = self.scenario if p is None else p
        if not m.set(section, p, row, key, value):
            return False
        before = dict(self.drafts)
        draft = (section, p, self._draft_row(section, p, row), key)
        current = m.value(section, p, row, key)
        if current == m.base.value(section, p, row, key):
            self.drafts.pop(draft, None)
        else:
            self.drafts[draft] = current
        self.history.append(before)
        del self.history[:-80]
        self.show_error('')
        self.changed()
        self._fill_current(force=True)
        return True

    def grid_set(self, section, row, column, value):
        col = self.section_tabs[section].grid.columns[column]
        if col.kind == 'int' and isinstance(value, str):
            try:
                value = int(value)
            except ValueError:
                raise ValueError(f'{col.label} must be a whole number.') from None
        self.set_value(section, row, col.key, value)

    def undo(self):
        if not self.history or self.model is None or self.busy:
            return
        drafts = self.history.pop()
        m = self.model
        m.reset()
        try:
            for (section, p, row, key), value in drafts.items():
                m.set(section, p, self._row(m, section, p, row), key, value)
        except ValueError as exc:
            self.show_error(str(exc))
        self.drafts = dict(drafts)
        self.changed()
        self._fill_current(force=True)
        self.status('Last Match Maker edit undone.')

    def open_promotions(self):
        if self.model is None:
            return
        promotion = None
        tab = self.section_tabs.get('pool')
        index = tab.table.currentIndex() if tab is not None else None
        if index is not None and index.isValid():
            code = self.model.value('pool', self.scenario, index.row(), 'subgroup')
            promotion = self.model.promotion_codes.get(code, (None,))[0]
        self.window.show_page('promotions', roster=(2010, self.scenario - 1), promotion=promotion)

    # ============================================================== selection
    def _scenario_chosen(self, index):
        if index < 0 or self.model is None:
            return
        self.scenario = self.scenario_box.itemData(index)
        self.show_error('')
        self._fill_current()

    # ================================================================ filling
    def _columns(self, section, p):
        result = []
        for c in self.model.columns(section, p):
            kind = c.kind
            if section == 'pool' and c.key == 'mask':
                kind = 'mask'
            result.append(GridColumn(c.key, c.label, kind, c.editable, tuple(c.choices), c.minimum, c.maximum,
                                     c.note, free_text=bool(c.choices) and c.kind == 'text'))
        return result

    def _display(self, section, p):
        codes = self.model.promotion_codes

        def display(row, column, value):
            key = self.section_tabs[section].grid.columns[column].key
            if section == 'pool' and key in ('parent', 'subgroup') and value is not None:
                name = codes.get(value, (None, ''))[1]
                return f'{name}  ({value})' if name else str(value)
            if section == 'shows' and key == 'rules' and value:
                first = value.strip('"').split('\n')[0]
                return first + (' …' if '\n' in value else '')
            if section == 'pool' and key == 'wrestler' and value is not None:
                return f'{value:04X}'
            return None
        return display

    def _matrix(self, section, p, columns):
        m = self.model
        rows = m.rows(section, p)
        base = self._reference(self._base_cache, m.base, section, p, columns)
        original = self._reference(self._original_cache, m.original, section, p, columns)
        values, states, tips = [], [], {}
        for row in range(rows):
            draft_row = self._draft_row(section, p, row)
            line, cells = [], []
            for column, c in enumerate(columns):
                value = self._cell_value(m, section, p, row, c.key)
                line.append(value)
                state = ''
                if c.editable:
                    if (section, p, draft_row, c.key) in self.drafts:
                        state = 'changed'
                    elif original is not None and base is not None and draft_row in base \
                            and base[draft_row][column] != (original.get(draft_row) or [None] * len(columns))[column]:
                        state = 'applied'
                if section == 'titles' and c.key.startswith('set') and isinstance(value, str) and value:
                    matches = m.champion_matches(p, value)
                    names = [self._pool_names().get(identity, f'{identity:04X}') for identity in matches]
                    if matches:
                        tips[(row, column)] = 'Matches: ' + ', '.join(names)
                    else:
                        tips[(row, column)] = ('No wrestler in this scenario pool matches this text, so the title '
                                               'starts without this champion.')
                        state = state or 'error'
                if section == 'shows' and c.key == 'venue' and isinstance(value, str) and m.venues:
                    if value not in m.venues:
                        tips[(row, column)] = (f'“{value}” is not one of the game’s venue names; the show uses the '
                                               'generic venue (ID 11).')
                if section == 'shows' and c.key in ('rules', 'column9') and value:
                    tips[(row, column)] = value.strip('"')
                cells.append(state)
            values.append(line)
            states.append(cells)
        return values, states, tips

    def _fill_current(self, force=False):
        m = self.model
        tab = self.tabs.currentWidget()
        if m is None or not isinstance(tab, SectionTab):
            return
        p, section = self.scenario, tab.section
        key = (p, section)
        try:
            columns = self._columns(section, p)
            values, states, tips = self._matrix(section, p, columns)
        except ValueError as exc:
            tab.grid.reset((), [], [])
            self.show_error(str(exc))
            return
        tab.grid.display = self._display(section, p)
        if tab.loaded_key != key or force and len(values) != len(tab.grid.values):
            tab.grid.reset(columns, values, states, tooltips=tips)
            fit_columns(tab.table, maximum=300)
            tab.loaded_key = key
        else:
            tab.grid.update(values, states, tips)
        tab.apply_filter()
        tab.show_detail()
        rows = len(values)
        drafts_here = sum(1 for d in self.drafts if d[0] == section and d[1] == p)
        tab.count.setText(f'{rows} row{"s" if rows != 1 else ""}' + (f' · {drafts_here} edited' if drafts_here else ''))
        tab.search.setVisible(rows > 12)
        editable = any(c.editable for c in columns)
        if not editable:
            tab.note.setText(SECTION_NOTES.get(section, '') or 'Read-only.')
        number = 2010 if section == 'pool' else {'quotas': 2798, 'shows': 2806, 'titles': 2830, 'boss': 2886,
                                                  'attendance': 2894}.get(section, 0) + p
        self.files_label.setText(f'KC2FIRE.000 · file{number}' + (f' · {len(self.drafts)} edited cell'
                                                                  f'{"s" if len(self.drafts) != 1 else ""} in total'
                                                                  if self.drafts else ''))
        self.refresh_buttons()
