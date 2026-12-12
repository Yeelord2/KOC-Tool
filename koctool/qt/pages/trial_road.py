"""Trial Road (Red / Green): the weekly schedule of every route, normal and branch.

Twelve months × four weeks per route. Each week has a show name (up to four
lines) and label-list fields (match type, championship, time limit, venue,
ring, staff…). Columns the game reads but nobody has identified yet are shown
read-only and preserved byte for byte by ``koctool.model.trial_road``.

Drafts are cell-level ``{(route, branch, key, month, week): value}`` and are
re-applied with ``set`` / ``set_show_name`` to a model opened from the current
session when applying, so other editors applying first never block them.
"""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLineEdit, QScrollArea,
                             QSplitter, QVBoxLayout, QWidget)

from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.promotion_grid import GridColumn, GridModel, fit_columns, grid_view
from koctool.qt.widgets import Card, button, hbox, join_segments, label, set_role, tool_button

LEGACY = ('SLPM_651.76', 'SLPM_652.06')
MONTHS, WEEKS = 12, 4
SHOW_LINES, SHOW_BYTES = 4, 63
UNIDENTIFIED_NOTE = ('Unidentified columns are loaded by the game but their meaning is not known yet; they are '
                     'read-only and always preserved byte for byte.')


def _model_module():
    try:
        from koctool.model import trial_road
    except ImportError:
        return None
    return trial_road if hasattr(trial_road, 'TrialRoad') else None


def week_label(month, week):
    return f'Month {month} · Week {week}'


class TrialRoadPage(EditorPage):
    title = 'Trial Road'
    games = LEGACY
    unsupported_text = 'Trial Road exists on King of Colosseum Red and Green.'

    def __init__(self, window):
        self.drafts = {}
        self.history = []
        self.route = 0
        self.branch = False
        self.week = (1, 1)
        self._filling = False
        self._fields = ()
        self._original_cache = None
        super().__init__(window)
        undo = QShortcut(QKeySequence.StandardKey.Undo, self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo)

    # ================================================================= build
    def build(self, body):
        self.toolbar_left.addWidget(label('Route', 'muted'))
        self.route_box = QComboBox()
        self.route_box.setMinimumWidth(220)
        self.route_box.activated.connect(self._route_chosen)
        self.toolbar_left.addWidget(self.route_box)
        self.normal_button = button('Normal', checkable=True, tooltip='The route’s regular schedule')
        self.branch_button = button('Branch', checkable=True,
                                    tooltip='The route’s branch (分岐) schedule, a separate set of files')
        group = QButtonGroup(self)
        group.setExclusive(True)
        for widget in (self.normal_button, self.branch_button):
            group.addButton(widget)
        self.toolbar_left.addWidget(join_segments(self.normal_button, self.branch_button))
        self.normal_button.setChecked(True)
        group.buttonToggled.connect(lambda *_: self._schedule_chosen())
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last Trial Road edit (Ctrl+Z)')
        self.toolbar_left.addWidget(self.undo_button)
        self.unknown_toggle = QCheckBox('Unidentified columns')
        self.unknown_toggle.setToolTip(UNIDENTIFIED_NOTE)
        self.unknown_toggle.toggled.connect(lambda *_: self._apply_column_visibility())
        self.toolbar_left.addWidget(self.unknown_toggle)

        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split, 1)

        table_card = Card(padding=12, spacing=8)
        self.schedule_title = label('SCHEDULE', 'section')
        self.files_label = label('', 'faint')
        table_card.add(hbox(self.schedule_title, 'stretch', self.files_label))
        self.grid = GridModel(self)
        self.grid.setter = self._grid_set
        self.grid.on_error = self._show_error
        self.grid.band = lambda row: (row // WEEKS) % 2 == 1
        self.grid.cell_editable = self._cell_editable
        self.table = grid_view(self.grid)
        self.table.verticalHeader().hide()
        self.table.selectionModel().currentChanged.connect(lambda current, _: self._cell_chosen(current))
        table_card.body.addWidget(self.table, 1)
        self.error = label('', 'error', wrap=True)
        self.error.hide()
        table_card.add(self.error)
        table_card.add(label('Double-click a cell to edit it, or use the week panel. Shaded rows mark alternate months. '
                             + UNIDENTIFIED_NOTE, 'faint', wrap=True))
        self.split.addWidget(table_card)

        panel = QScrollArea()
        panel.setWidgetResizable(True)
        panel.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        panel.setMinimumWidth(360)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(10)
        week_card = Card(padding=14, spacing=8)
        self.week_title = label('', 'h2')
        # (the week's Edited badge is the page's, left of Apply Changes: edited_state)
        self.week_reset = button('Restore week', 'undo', variant='ghost', clicked=self.restore_week,
                                 tooltip='Return every editable field of this week to the original disc')
        week_card.add(hbox(self.week_title, 'stretch', self.week_reset))
        self.week_files = label('', 'faint', wrap=True)
        week_card.add(self.week_files)
        week_card.add(label('SHOW NAME', 'section'))
        self.show_lines = []
        self.show_counts = []
        for index in range(SHOW_LINES):
            edit = QLineEdit()
            edit.setPlaceholderText(f'Line {index + 1}' + (' (optional)' if index else ''))
            edit.textEdited.connect(lambda *_: self._show_feedback())
            edit.editingFinished.connect(self._commit_show)
            count = label('', 'faint')
            count.setMinimumWidth(56)
            week_card.add(hbox(edit, count))
            self.show_lines.append(edit)
            self.show_counts.append(count)
        self.show_error = label('', 'error', wrap=True)
        self.show_error.hide()
        week_card.add(self.show_error)
        week_card.add(label(f'Up to {SHOW_LINES} lines of at most {SHOW_BYTES} Shift-JIS bytes; the game copies each '
                            'line into a 64-byte slot without a bounds check. Empty lines end the week, so leave '
                            'unused lines blank at the end.', 'faint', wrap=True))
        column.addWidget(week_card)
        fields_card = Card(padding=14, spacing=8)
        fields_card.add(label('MATCH & PRESENTATION', 'section'))
        self.field_form = QFormLayout()
        self.field_form.setHorizontalSpacing(12)
        self.field_form.setVerticalSpacing(6)
        self.field_form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        fields_card.add(self.field_form)
        column.addWidget(fields_card)
        unknown_card = Card(padding=14, spacing=8)
        unknown_card.add(label('UNIDENTIFIED (READ-ONLY)', 'section'))
        self.unknown_form = QFormLayout()
        self.unknown_form.setHorizontalSpacing(12)
        self.unknown_form.setVerticalSpacing(4)
        unknown_card.add(self.unknown_form)
        column.addWidget(unknown_card)
        column.addStretch(1)
        panel.setWidget(holder)
        self.split.addWidget(panel)
        self.split.setStretchFactor(0, 1)
        self.split.setSizes([960, 420])
        self.field_combos = {}
        self.unknown_labels = {}

    # ========================================================= EditorPage API
    def load(self, context):
        module = _model_module()
        if module is None:
            raise ValueError('The Trial Road model (koctool.model.trial_road) is not available yet.')
        current = module.TrialRoad.open(context.iso, context.edits, context.files, progress=context.progress)
        current.base = module.TrialRoad(current.text)
        try:
            current.original = module.TrialRoad.open(context.iso, {}, {})
        except ValueError:
            current.original = None
        return current

    def populate(self, model):
        self.history.clear()
        self._fields = model.fields
        self._filling = True
        try:
            self.route_box.clear()
            for identity, name in model.routes:
                self.route_box.addItem(name, identity)
            if self.route >= len(model.routes):
                self.route = 0
            self.route_box.setCurrentIndex(self.route)
        finally:
            self._filling = False
        self._build_week_form()
        self._reset_grid()
        self.status('Trial Road: choose a route and schedule, then edit weeks in the table or the week panel.')

    def pending(self):
        return dict(self.drafts)

    def stage(self, model, drafts):
        for (route, branch, key, month, week), value in sorted(drafts.items(), key=lambda item: repr(item[0])):
            try:
                if key == 'show':
                    model.set_show_name(route, branch, month, week, value)
                else:
                    model.set(route, branch, key, month, week, value)
            except ValueError as exc:
                raise ValueError(f'{model.routes[route][1]} {"branch" if branch else "normal"} schedule, '
                                 f'{week_label(month, week)}, {model.by_key[key].label}: {exc}') from exc
        return model.stage()

    def discard(self):
        self.drafts.clear()
        self.history.clear()
        if self.model is not None:
            self.model.reset()

    def has_pending(self):
        return super().has_pending() or self._typed_show_pending()

    def commit_editors(self):
        return self._commit_show()

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            ready = self.model is not None and not self.busy
            self.undo_button.setEnabled(ready and bool(self.history))
            self.week_reset.setEnabled(ready)
            for edit in self.show_lines:
                edit.setReadOnly(not ready)

    def on_hide(self):
        self._commit_show()

    def _show_failure(self, exc):
        super()._show_failure(exc)
        if _model_module() is None:
            self.failed_state.set_text('Trial Road Model Not Available',
                                       'koctool.model.trial_road is not installed yet. Nothing can be edited until '
                                       'it is.')

    # ================================================================ editing
    def _value(self, model, key, month, week, route=None, branch=None):
        route = self.route if route is None else route
        branch = self.branch if branch is None else branch
        if model is None:
            return None
        field = model.by_key[key]
        if branch and field.branch is None:
            return None
        try:
            return model.value(route, branch, key, month, week)
        except (ValueError, IndexError):
            return None

    def set_cell(self, key, month, week, value, *, route=None, branch=None, refresh=True):
        """Draft one cell; raises ValueError for invalid values (nothing changes then)."""
        m = self.model
        if m is None or self.busy:
            return False
        route = self.route if route is None else route
        branch = self.branch if branch is None else branch
        if key == 'show':
            value = tuple(value)
            changed = m.set_show_name(route, branch, month, week, value)
        else:
            changed = m.set(route, branch, key, month, week, value)
        if not changed:
            return False
        before = dict(self.drafts)
        draft = (route, branch, key, month, week)
        current = self._value(m, key, month, week, route, branch)
        if current == self._value(m.base, key, month, week, route, branch):
            self.drafts.pop(draft, None)
        else:
            self.drafts[draft] = current
        self.history.append(before)
        del self.history[:-80]
        self._show_error('')
        self.changed()
        if refresh:
            self._refresh_grid()
            self._fill_week()
        return True

    def _replay(self, drafts):
        m = self.model
        m.reset()
        for (route, branch, key, month, week), value in drafts.items():
            if key == 'show':
                m.set_show_name(route, branch, month, week, value)
            else:
                m.set(route, branch, key, month, week, value)
        self.drafts = dict(drafts)

    def undo(self):
        if not self.history or self.model is None or self.busy:
            return
        try:
            self._replay(self.history.pop())
        except ValueError as exc:
            self._show_error(str(exc))
        self.changed()
        self._refresh_grid()
        self._fill_week()
        self.status('Last Trial Road edit undone.')

    def restore_week(self):
        m = self.model
        if m is None or m.original is None:
            return
        month, week = self.week
        errors = []
        for field in self._fields:
            if not field.editable or (self.branch and field.branch is None):
                continue
            original = self._value(m.original, field.key, month, week)
            if original is None or original == self._value(m, field.key, month, week):
                continue
            try:
                self.set_cell(field.key, month, week, original, refresh=False)
            except ValueError as exc:
                errors.append(f'{field.label}: {exc}')
        self._refresh_grid()
        self._fill_week()
        self._show_error('\n'.join(errors))
        if not errors:
            self.status(f'{week_label(month, week)} restored to the original disc.')

    def _grid_set(self, row, column, value):
        field = self.grid.columns[column]
        month, week = row // WEEKS + 1, row % WEEKS + 1
        if field.key == 'show':
            lines = [line.strip() for line in str(value).split(' / ')]
            while lines and not lines[-1]:
                lines.pop()
            self.set_cell('show', month, week, lines)
        else:
            self.set_cell(field.key, month, week, value)

    def _cell_editable(self, row, column):
        key = self.grid.columns[column].key
        field = self.model.by_key.get(key) if self.model is not None else None
        return field is not None and field.editable and not (self.branch and field.branch is None) and not self.busy

    def _show_error(self, text):
        self.error.setText(text)
        self.error.setVisible(bool(text))

    # show-name panel -------------------------------------------------------
    def _typed_lines(self):
        lines = [edit.text() for edit in self.show_lines]
        while lines and not lines[-1].strip():
            lines.pop()
        return tuple(lines)

    def _typed_show_pending(self):
        if self.model is None or not hasattr(self, 'show_lines'):
            return False
        month, week = self.week
        current = self._value(self.model, 'show', month, week)
        return current is not None and self._typed_lines() != tuple(current)

    def _show_feedback(self):
        errors = []
        for index, (edit, count) in enumerate(zip(self.show_lines, self.show_counts)):
            text = edit.text()
            try:
                size = len(text.encode('cp932'))
                count.setText(f'{size}/{SHOW_BYTES}' if text else '')
                bad = size > SHOW_BYTES
                if bad:
                    errors.append(f'Line {index + 1} needs {size} bytes; the limit is {SHOW_BYTES}.')
            except UnicodeEncodeError:
                count.setText('?')
                bad = True
                errors.append(f'Line {index + 1} contains characters the game font cannot store.')
            set_role(count, 'error' if bad else 'faint')
        lines = [edit.text() for edit in self.show_lines]
        last = max((i for i, text in enumerate(lines) if text.strip()), default=-1)
        if last < 0:
            errors.append('A week needs at least one show-name line.')
        elif any(not lines[i].strip() for i in range(last)):
            errors.append('Empty lines end the week; fill the lines in order.')
        self.show_error.setText('\n'.join(errors))
        self.show_error.setVisible(bool(errors))
        return not errors

    def _commit_show(self):
        if not self._typed_show_pending():
            return True
        if not self._show_feedback():
            return False
        month, week = self.week
        try:
            self.set_cell('show', month, week, self._typed_lines())
        except ValueError as exc:
            self.show_error.setText(str(exc))
            self.show_error.show()
            return False
        return True

    # ============================================================== selection
    def _route_chosen(self, index):
        if self._filling or index < 0:
            return
        if not self._commit_show():
            self.route_box.setCurrentIndex(self.route)
            return
        self.route = index
        self._reset_grid()

    def _schedule_chosen(self):
        if self._filling or self.model is None:
            return
        branch = self.branch_button.isChecked()
        if branch == self.branch:
            return
        if not self._commit_show():
            self._filling = True
            (self.branch_button if self.branch else self.normal_button).setChecked(True)
            self._filling = False
            return
        self.branch = branch
        self._reset_grid()

    def _cell_chosen(self, index):
        if not index.isValid() or self.model is None:
            return
        week = (index.row() // WEEKS + 1, index.row() % WEEKS + 1)
        if week != self.week:
            self._commit_show()
            self.week = week
            self._fill_week()

    # ================================================================ filling
    def _columns(self):
        columns = [GridColumn('month', 'Month', 'int'), GridColumn('week', 'Week', 'int')]
        for field in self._fields:
            if field.key == 'show':
                columns.append(GridColumn('show', field.label, 'text', field.editable, note=field.note or
                                          'Lines are separated by “ / ” when edited in the table.'))
            elif field.kind == 'label':
                columns.append(GridColumn(field.key, field.label, 'label', field.editable, field.choices,
                                          note=field.note))
            else:
                columns.append(GridColumn(field.key, field.label, 'text' if field.columns > 1 else 'int',
                                          field.editable, note=field.note or 'Unidentified; read-only.'))
        return columns

    def _original_values(self):
        """Original-disc values of the current schedule (cached; the disc never changes)."""
        m = self.model
        key = (id(m), self.route, self.branch)
        cache = getattr(self, '_original_cache', None)
        if cache is None or cache[0] != key:
            values = {}
            if m.original is not None:
                for month in range(1, MONTHS + 1):
                    for week in range(1, WEEKS + 1):
                        for field in self._fields:
                            values[(field.key, month, week)] = self._value(m.original, field.key, month, week)
            self._original_cache = cache = (key, values)
        return cache[1]

    def _matrix(self):
        m = self.model
        original = self._original_values()
        rows, states, tips = [], [], {}
        for month in range(1, MONTHS + 1):
            for week in range(1, WEEKS + 1):
                row = len(rows)
                values = [month if week == 1 else None, week]
                cells = ['', '']
                for column, field in enumerate(self._fields, 2):
                    value = self._value(m, field.key, month, week)
                    values.append(value)
                    state = ''
                    if (self.route, self.branch, field.key, month, week) in self.drafts:
                        state = 'changed'
                    elif m.original is not None and value != original.get((field.key, month, week)):
                        state = 'applied'
                    if field.kind == 'label' and value is not None and value not in dict(field.choices):
                        tips[(row, column)] = (f'Stored value {value} is outside the {len(field.choices)}-entry label '
                                               'list; choose a listed entry.')
                        state = state or 'error'
                    if field.key == 'show' and value:
                        tips[(row, column)] = '\n'.join(value)
                    cells.append(state)
                rows.append(values)
                states.append(cells)
        return rows, states, tips

    def _display(self, row, column, value):
        key = self.grid.columns[column].key
        if key == 'month':
            return f'{value}' if value else ''
        if value is None:
            return '—'
        field = self.model.by_key.get(key) if self.model is not None else None
        if field is not None and field.kind == 'label':
            text = dict(field.choices).get(value)
            return text if text is not None else f'{value} (not in list)'
        if isinstance(value, tuple):
            return ' / '.join(value) if key == 'show' else '  '.join(value)
        return None

    def _reset_grid(self):
        m = self.model
        if m is None:
            return
        self.grid.display = self._display
        values, states, tips = self._matrix()
        self.grid.reset(self._columns(), values, states, tooltips=tips)
        self._apply_column_visibility()
        fit_columns(self.table, maximum=260)
        self.table.setColumnWidth(0, 64)
        self.table.setColumnWidth(1, 56)
        self.table.horizontalHeader().resizeSection(2, 300)
        self._update_titles()
        month, week = self.week
        self.table.setCurrentIndex(self.grid.index((month - 1) * WEEKS + week - 1, 2))
        self._fill_week()

    def _refresh_grid(self):
        if self.model is None:
            return
        values, states, tips = self._matrix()
        self.grid.update(values, states, tips)
        self._update_titles()

    def _apply_column_visibility(self):
        show_unknown = self.unknown_toggle.isChecked()
        for column, col in enumerate(self.grid.columns):
            field = self.model.by_key.get(col.key) if self.model is not None else None
            hidden = field is not None and not field.editable and not show_unknown
            if field is not None and self.branch and field.branch is None:
                hidden = True
            self.table.setColumnHidden(column, hidden)

    def _update_titles(self):
        m = self.model
        route = m.routes[self.route][1]
        self.schedule_title.setText(f'{route.upper()} · {"BRANCH" if self.branch else "NORMAL"} SCHEDULE')
        drafts = sum(1 for key in self.drafts if key[0] == self.route and key[1] == self.branch)
        total = len(self.drafts)
        text = f'{drafts} edited week field{"s" if drafts != 1 else ""} here' if drafts else ''
        if total and total != drafts:
            text += (' · ' if text else '') + f'{total} across all schedules'
        self.files_label.setText(text)

    def _build_week_form(self):
        for form in (self.field_form, self.unknown_form):
            while form.rowCount():
                form.removeRow(0)
        self.field_combos, self.unknown_labels = {}, {}
        for field in self._fields:
            if field.key == 'show':
                continue
            if field.editable and field.kind == 'label':
                box = QComboBox()
                box.setMinimumWidth(120)
                box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
                box.setMinimumContentsLength(8)
                for value, text in field.choices:
                    box.addItem(text, value)
                box.activated.connect(lambda _, key=field.key, widget=box: self._week_combo(key, widget))
                if field.note:
                    box.setToolTip(field.note)
                reset = tool_button('undo', 'Restore this field to the original disc',
                                    lambda key=field.key: self._restore_field(key))
                reset.setProperty('reset', 'true')      # (a row's reset arrow: flat, theme)
                row = QHBoxLayout()
                row.setSpacing(4)
                row.addWidget(box, 1)
                row.addWidget(reset)
                self.field_form.addRow(label(field.label, 'muted'), row)
                self.field_combos[field.key] = (box, reset)
            else:
                value = label('', 'mono')
                value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                caption = label(field.label, 'faint')
                caption.setToolTip(field.note or 'Unidentified; read-only.')
                self.unknown_form.addRow(caption, value)
                self.unknown_labels[field.key] = value

    def _week_combo(self, key, box):
        month, week = self.week
        value = box.currentData()
        try:
            self.set_cell(key, month, week, value)
        except ValueError as exc:
            self._show_error(str(exc))
            self._fill_week()

    def _restore_field(self, key):
        m = self.model
        if m is None or m.original is None:
            return
        month, week = self.week
        original = self._value(m.original, key, month, week)
        if original is None:
            return
        try:
            self.set_cell(key, month, week, original)
        except ValueError as exc:
            self._show_error(str(exc))

    EDITED_ITEM = 'This week'

    def edited_state(self):
        """The week shown: yellow while it has edits not applied, green once the project has one of its cells changed
        from the disc (as the cells are tinted)."""
        m = self.model
        if m is None:
            return super().edited_state()
        month, week = self.week
        if any(k[:2] == (self.route, self.branch) and k[3:] == (month, week) for k in self.drafts):
            return 'changed'
        if m.original is None:
            return ''
        original = self._original_values()
        differs = any(self._value(m, field.key, month, week) != original.get((field.key, month, week))
                      for field in self._fields)
        return 'applied' if differs else ''

    def _fill_week(self):
        from koctool.qt import theme
        m = self.model
        if m is None:
            return
        month, week = self.week
        t = theme.tokens()
        self.week_title.setText(week_label(month, week))
        self.refresh_badge()
        route = m.routes[self.route][1]
        show_field = m.by_key['show']
        files = show_field.branch if self.branch else show_field.normal
        self.week_files.setText(f'{route} · {"branch" if self.branch else "normal"} schedule · show names in '
                                f'file{files[self.route]}' if files else route)
        self._filling = True
        try:
            lines = self._value(m, 'show', month, week) or ()
            draft = (self.route, self.branch, 'show', month, week) in self.drafts
            for index, edit in enumerate(self.show_lines):
                edit.setText(lines[index] if index < len(lines) else '')
                edit.setStyleSheet(f'QLineEdit {{ background: {t.changed}; }}' if draft else '')
            self._show_feedback()
            for key, (box, reset) in self.field_combos.items():
                field = m.by_key[key]
                available = not (self.branch and field.branch is None)
                value = self._value(m, key, month, week)
                box.setEnabled(available)
                index = box.findData(value)
                if index < 0 and value is not None:
                    box.setCurrentIndex(-1)
                    box.setPlaceholderText(f'{value} (not in list)')
                else:
                    box.setCurrentIndex(index)
                    box.setPlaceholderText('—')
                state = ('changed' if (self.route, self.branch, key, month, week) in self.drafts else
                         'applied' if m.original is not None and value != self._value(m.original, key, month, week)
                         else '')
                colour = {'changed': t.changed, 'applied': t.applied}.get(state)
                box.setStyleSheet(f'QComboBox {{ background: {colour}; }}' if colour else '')
                original = self._value(m.original, key, month, week) if m.original is not None else None
                reset.setEnabled(available and original is not None and original != value)
            for key, widget in self.unknown_labels.items():
                field = m.by_key[key]
                if self.branch and field.branch is None:
                    widget.setText('— (no branch table)')
                    continue
                value = self._value(m, key, month, week)
                widget.setText('—' if value is None else '  '.join(value) if isinstance(value, tuple) else str(value))
        finally:
            self._filling = False
