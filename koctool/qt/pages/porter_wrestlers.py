"""Wrestlers: review a whole wrestler's dependencies, then install it as one transaction."""
from dataclasses import asdict
import json
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QSplitter,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.pages.porter import PorterTab
from koctool.qt.pages.porter_common import GAME_SHORT, MODERN, Browser, PortResult, Row, add_executable, column, normal
from koctool.qt.pages.porter_views import ModelPane, build_display
from koctool.qt.widgets import Card, button, label

INTRO = ('Cross-game imports use the closest available behavior where engines differ. Review each adaptation and '
         'required asset before importing. Existing roster and created-wrestler slots are preserved.')
ACTION_TOKENS = {'Blocked': 'danger', 'Add': 'info', 'Skipped': 'warning', 'Fallback': 'warning', 'Adapt': 'warning'}


class _Item(QTreeWidgetItem):
    def __lt__(self, other):
        column = self.treeWidget().sortColumn() if self.treeWidget() else 0
        a, b = self.data(column, Qt.ItemDataRole.UserRole), other.data(column, Qt.ItemDataRole.UserRole)
        if a is not None and b is not None and type(a) is type(b):
            return a < b
        return super().__lt__(other)


class WrestlersTab(PorterTab):
    def __init__(self, page):
        super().__init__(page)
        self.records = self.preview_assets = self.preview_records = None
        self.rows = []
        self.costumes = []
        self.promotions = []
        self.starters = []
        self.proposal = None
        self.proposal_key = None
        self.target_for = self.source_for = None
        self._jobs = {}
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(120)
        self.preview_timer.timeout.connect(page.guard(self._preview))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(label(INTRO, 'muted', wrap=True))

        self.source_list = Browser('SOURCE WRESTLERS', 'Search wrestlers')
        self.source_list.current_changed.connect(page.guard(self._wrestler_changed))

        self.preview = ModelPane('SOURCE WRESTLER', colours=False)
        self.attire = QComboBox()
        self.attire.setToolTip('Stored attire to preview')
        self.attire.activated.connect(page.guard(lambda _: self.preview_timer.start()))
        self.mode = QComboBox()
        self.mode.addItems(('Match', 'Entrance'))
        self.mode.activated.connect(page.guard(lambda _: self.preview_timer.start()))
        head = self.preview.layout().itemAt(0).layout()
        head.insertWidget(1, self.attire)
        head.insertWidget(2, self.mode)
        review = QWidget()
        review_layout = QVBoxLayout(review)
        review_layout.setContentsMargins(0, 0, 0, 0)
        review_layout.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(label('IMPORT REVIEW', 'section'))
        top.addStretch(1)
        self.summary = label('', 'faint')
        top.addWidget(self.summary)
        review_layout.addLayout(top)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True)
        self.table.setHeaderLabels(('Content', 'Source ID', 'Name', 'Action', 'Destination ID'))
        self.table.setSortingEnabled(True)
        header = self.table.header()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for column_index, width in ((0, 150), (1, 76), (3, 82), (4, 104)):
            self.table.setColumnWidth(column_index, width)
        self.table.currentItemChanged.connect(page.guard(self._dependency_selected))
        review_layout.addWidget(self.table, 1)
        self.detail = label('Check Import lists every mapping, adaptation and required asset before anything is '
                            'staged.', 'faint', wrap=True, selectable=True)
        self.detail.setMinimumHeight(40)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        review_layout.addWidget(self.detail)
        centre = QSplitter(Qt.Orientation.Vertical)
        centre.setChildrenCollapsible(False)
        centre.addWidget(self.preview)
        centre.addWidget(review)
        centre.setSizes([520, 300])

        options = Card(padding=12, spacing=8)
        options.add(label('DESTINATION', 'section'))
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.promotion = QComboBox()
        self.promotion.setToolTip('Promotion the imported wrestler joins in the target game')
        self.promotion.activated.connect(page.guard(lambda _: self.invalidate()))
        form.addRow('Promotion', self.promotion)
        options.add(form)
        self.partial = QCheckBox('Import supported content')
        self.partial.setToolTip('Import everything that converts; settings without an equivalent keep the starter’s '
                                'values (listed as Skipped / Fallback in the review).')
        self.partial.toggled.connect(page.guard(lambda *_: self.invalidate()))
        options.add(self.partial)
        self.starter = QComboBox()
        self.starter.setToolTip('Default wrestler whose values fill fields the source cannot supply')
        self.starter.activated.connect(page.guard(lambda _: self.invalidate()))
        options.add(label('Starter for unsupported fields', 'muted'))
        options.add(self.starter)
        self.gameplay_label = label('Source gameplay', 'muted')
        self.gameplay = QComboBox()
        self.gameplay.addItem('Auto · use attire’s bank', None)
        self.gameplay.addItem('Stored bank 1', 0); self.gameplay.addItem('Stored bank 2', 1)
        self.gameplay.setToolTip('For KOC2, Auto follows each source attire. Choose a stored bank to override all attires.')
        self.gameplay.activated.connect(page.guard(lambda _: self.invalidate()))
        options.add(self.gameplay_label)
        options.add(self.gameplay)
        self.add_sounds = QCheckBox('Add unmatched sounds')
        self.add_sounds.setToolTip('Reuse matching recordings and keep the starter’s sound if no match is found. Enable to add missing sounds.')
        self.add_sounds.toggled.connect(page.guard(lambda *_: self.invalidate()))
        options.add(self.add_sounds)
        options.add(label('Writes the roster, appearance, model/texture and sound archives (and the executable when '
                          'sounds are appended).', 'faint', wrap=True))
        self.check_button = button('Check import', 'search', clicked=page.guard(self.check),
                                   tooltip='Prepare a full review without changing the project')
        self.import_button = button('Import wrestler', 'user-plus', variant='primary', clicked=page.guard(self.install),
                                    tooltip='Install the reviewed wrestler into the project as one transaction')
        self.save_button = button('Save review…', 'save', variant='ghost', clicked=page.guard(self.save_review))
        options.add(self.check_button)
        options.add(self.import_button)
        options.add(self.save_button)
        self.status = label('Choose a source wrestler.', 'muted', wrap=True)
        options.add(self.status)
        options.body.addStretch(1)
        right = column(options)
        layout.addWidget(self._columns(centre, right), 1)
        self.update_buttons()

    def _columns(self, centre, right):
        from koctool.qt.pages.porter_common import three_columns
        return three_columns(self.source_list, centre, right, sizes=(270, 760, 300))

    # ----------------------------------------------------------------- sync
    def sync(self):
        page = self.page
        target = page.target.assets if page.target else None
        source = page.source.assets if page.source else None
        if target is not None and target is not self.target_for:
            self.target_for = target
            self._load_target(target)
        if source is not self.source_for:
            self.source_for = source
            self.invalidate()
            if source is None:
                self.records = None
                self.rows = []
                self.source_list.clear('Loading…' if page._loading_source else '')
                self.preview.show_empty('Loading Source…' if page._loading_source else 'No Source')
            else:
                self._load_source(source)
        name = GAME_SHORT.get(page.source.serial, '') if page.source else ''
        self.source_list.title.setText(f'SOURCE WRESTLERS · {name}'.upper() if name else 'SOURCE WRESTLERS')
        legacy_source = page.source is not None and page.source.serial != MODERN
        self.add_sounds.setVisible(bool(legacy_source and target and target.profile == MODERN))
        self.gameplay.setVisible(legacy_source)
        self.gameplay_label.setVisible(legacy_source)
        self.update_buttons()

    def shutdown(self):
        for job in self._jobs.values():
            if job is not None:
                job.cancel()
        self.preview.dispose()

    def _load_source(self, source):
        from koctool.model.wrestler_import import snapshot
        from koctool.model.wrestler_records import WrestlerRecords
        self.records = WrestlerRecords(source)
        self.rows = [r for r in self.records.visible_rows if r.appearance.costume == 1]
        # Rendering uses its own caches while Check Import inspects the source.
        self.preview_assets = snapshot(source)
        self.preview_records = WrestlerRecords(self.preview_assets)
        self.source_list.set_rows([Row(i, f'{r.appearance.roster:04X}  {r.appearance.name}', name=r.appearance.name,
                                       tooltip=f'{r.appearance.name}\n{r.section} · roster {r.appearance.roster:04X}')
                                   for i, r in enumerate(self.rows)], select=None, emit=True)
        same = (self.page.source.serial == MODERN) == (self.page.session.serial == MODERN)
        self.status.setText('Source loaded. Check Import prepares a review without changing the project.' if same else
                            'Source loaded. Check Import maps shared parameters, skills and named moves, and lists '
                            'any remaining conversion requirements.')

    def _load_target(self, target):
        from koctool.model.wrestler_import import destination_promotions
        from koctool.model.wrestler_records import WrestlerRecords
        current = self.promotion.currentData()
        try:
            self.promotions = destination_promotions(target)
        except Exception as exc:
            self.promotions = []
            self.status.setText(f'Promotions unavailable: {exc}')
        self.promotion.clear()
        for item in self.promotions:
            self.promotion.addItem(f'{item.id:04X} · {item.name}', item.id)
        if current is not None and self.promotion.findData(current) >= 0:
            self.promotion.setCurrentIndex(self.promotion.findData(current))
        starter = self.starter.currentData()
        self.starters = [r for r in WrestlerRecords(target).visible_rows
                         if r.section == 'Default appearances' and r.appearance.costume == 1]
        self.starter.clear()
        for i, r in enumerate(self.starters):
            self.starter.addItem(f'{r.appearance.roster:04X} · {r.appearance.name}', i)
        if starter is not None and starter < len(self.starters):
            self.starter.setCurrentIndex(starter)
        self.invalidate()

    # -------------------------------------------------------------- preview
    def _wrestler_changed(self, index):
        self.invalidate()
        if index is None or index >= len(self.rows):
            self.preview.show_empty('No Wrestler Selected')
            return
        row = self.rows[index]
        if self.starters:
            match = next((i for i, r in enumerate(self.starters)
                          if normal(r.appearance.name) == normal(row.appearance.name)), None)
            if match is not None:
                self.starter.setCurrentIndex(match)
        records = self.preview_records
        costumes = {}
        for candidate in records.rows:
            if candidate.wrestler_key == row.wrestler_key:
                costumes.setdefault(candidate.appearance.costume, candidate)
        previous = self.attire.currentIndex()
        self.costumes = [costumes[k] for k in sorted(costumes)]
        self.attire.clear()
        self.attire.addItems([f'Attire {r.appearance.costume}' for r in self.costumes])
        if self.costumes:
            self.attire.setCurrentIndex(previous if 0 <= previous < len(self.costumes) else 0)
        self.preview.set_name(row.appearance.name)
        self.preview_timer.start()

    def _preview(self):
        job = self._jobs.get('preview')
        if job is not None:
            job.cancel()
        index = self.attire.currentIndex()
        if not self.costumes or index < 0:
            self.preview.show_empty('No Stored Attire', 'No stored attire for this wrestler.')
            return
        row = self.costumes[index]
        assets, records = self.preview_assets, self.preview_records
        entrance = self.mode.currentIndex() == 1
        self.preview.set_note(f'Loading {row.appearance.roster:04X} · {row.appearance.name}…')

        def work(context):
            state = records.selection(row)
            state.active = 15 if entrance else 4
            result = assets.prepare(state, context.cancelled, complete=True)
            if result is None:
                raise ValueError('No model data for this attire.')
            return build_display(result, whole=True)

        def done(display):
            self.preview.show_display(display, name=row.appearance.name,
                                      note=f'{row.appearance.roster:04X} · {row.section} · '
                                           f'{"Entrance" if entrance else "Match"} appearance')

        def failed(exc):
            self.preview.show_empty('Preview unavailable for this selection.', str(exc), name=row.appearance.name)
        self._jobs['preview'] = self.page.run(work, done, failed, owners=(assets,))

    # ---------------------------------------------------------------- review
    def invalidate(self):
        self.proposal = None
        self.proposal_key = None
        self.table.clear()
        self.summary.setText('')
        self.detail.setText('Check Import lists every mapping, adaptation and required asset before anything is staged.')
        if self.source_list.current_key() is not None:
            self.status.setText('Check Import to review this wrestler.')
        self.update_buttons()

    def _options(self):
        index = self.source_list.current_key()
        if index is None or self.promotion.currentIndex() < 0:
            return None
        row = self.rows[index].appearance
        starter = self.starters[self.starter.currentIndex()].appearance if self.starter.currentIndex() >= 0 else None
        legacy = self.page.source is not None and self.page.source.serial != MODERN
        return dict(file=row.file, roster=row.roster, name=row.name, promotion=self.promotion.currentData(),
                    add_sounds=self.add_sounds.isChecked() or not (legacy and self.target_for and self.target_for.profile == MODERN),
                    partial=self.partial.isChecked(), template=(starter.file, starter.roster) if starter else None,
                    bank=self.gameplay.currentData() if legacy else None)

    def _prepare(self, context, target, options):
        from koctool.model.wrestler_import import Source, prepare
        state = self.page.source
        source = Source(state.assets, state.path, dict(state.edits), dict(state.files))
        destination = Source(target, context.iso, context.edits, context.files)
        return prepare(source, destination, options['file'], options['roster'], promotion=options['promotion'],
                       cancelled=context.cancelled, progress=context.progress, allow_partial=options['partial'],
                       template=options['template'], source_bank=options['bank'], add_unmatched_sounds=options['add_sounds'])

    def check(self):
        options = self._options()
        page = self.page
        if options is None or page.source is None or page.porting:
            return
        self.invalidate()
        self.check_button.setEnabled(False)
        self.status.setText('Checking…')

        def start():
            target = page.target
            iso = self.session.current_iso_path
            edits, files = dict(self.session.archive_edits), dict(self.session.replaced_files)

            def work(context):
                context.iso, context.edits, context.files = iso, edits, files
                return self._prepare(context, target.assets, options)

            def progress(message, percent):
                self.status.setText(message)

            def done(proposal):
                if self._options() != options:
                    return
                self.proposal, self.proposal_key = proposal, (target.assets, tuple(sorted(options.items())))
                self._show(proposal)

            def failed(exc):
                self.status.setText(str(exc))
                self.update_buttons()
            self._jobs['check'] = page.run(work, done, failed, owners=(target.assets, page.source.assets),
                                           progress=progress, finished=self.update_buttons)
        page.ensure_target(start)

    def _show(self, proposal):
        t = theme.tokens()
        self.table.setSortingEnabled(False)
        self.table.clear()
        for i, d in enumerate(proposal.dependencies):
            item = _Item(self.table, [d.category, '' if d.source is None else f'{d.source:04X}', d.name, d.action,
                                      '' if d.destination is None else f'{d.destination:04X}'])
            item.setData(0, Qt.ItemDataRole.UserRole + 1, i)
            for column_index, value in ((1, d.source), (4, d.destination)):
                item.setData(column_index, Qt.ItemDataRole.UserRole, -1 if value is None else value)
            token = ACTION_TOKENS.get(d.action)
            if token:
                item.setForeground(3, QColor(getattr(t, token)))
            item.setToolTip(2, d.detail)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        blocked = sum(d.action == 'Blocked' for d in proposal.dependencies)
        skipped = sum(d.action in ('Skipped', 'Fallback') for d in proposal.dependencies)
        adapted = sum(d.action == 'Adapt' for d in proposal.dependencies)
        self.summary.setText(f'{len(proposal.dependencies)} items · {blocked} blocked · {adapted} adapted · '
                             f'{skipped} skipped')
        self.status.setText(f'{blocked} unresolved dependencies. Nothing has been changed.' if blocked else
                            f'Ready to import. {skipped} skipped settings or starter fallbacks; review the orange rows.'
                            if skipped else f'Ready to import with {adapted} listed adaptations.')
        self.update_buttons()

    def _dependency_selected(self, item, _previous=None):
        if item is None or self.proposal is None:
            return
        index = item.data(0, Qt.ItemDataRole.UserRole + 1)
        if index is not None and index < len(self.proposal.dependencies):
            self.detail.setText(self.proposal.dependencies[index].detail)

    def update_buttons(self):
        page = self.page
        idle = not page.porting and page.source is not None and page.target is not None
        running = self._jobs.get('check') is not None and not self._jobs['check'].finished
        has = self.source_list.current_key() is not None and self.promotion.count() > 0
        self.check_button.setEnabled(idle and has and not running)
        self.import_button.setEnabled(idle and has and not running and self.proposal is not None
                                      and self.proposal.ready)
        self.save_button.setEnabled(self.proposal is not None)
        short = GAME_SHORT.get(page.target.serial, '') if page.target else ''
        self.import_button.setText('Importing…' if page.porting else f'Import into {short}' if short else
                                   'Import wrestler')

    def install(self):
        options = self._options()
        proposal, key = self.proposal, self.proposal_key
        if proposal is None or not proposal.ready or options is None:
            return
        name = proposal.name

        def job(context, target):
            current = proposal
            # A review prepared on another project snapshot is recomputed on the current one (rebase).
            if key != (target, tuple(sorted(options.items()))) or current.assets is None:
                context.progress('The project changed since the review; checking again…')
                current = self._prepare(context, target, options)
                if not current.ready:
                    raise ValueError('After the project changed, this wrestler has unresolved dependencies. '
                                     'Run Check import again to review them.')
            edits = {path: edit for path, edit, plan in current.updates}
            files = {path: plan for path, edit, plan in current.updates}
            result = PortResult(f'Import {name}', edits, files, current.assets,
                                f'Imported {name} as {current.target[1]:04X}.')
            return add_executable(result, target, current.executable)

        def done(_result):
            self.invalidate()
            self.status.setText(f'Imported {name}. It now appears in the Wrestlers editor.')
        self.page.port(f'Importing {name}', job, owners=(self.page.source.assets,), done=done)

    def save_review(self):
        if self.proposal is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Save Wrestler Import Review', f'{self.proposal.name}.json',
                                              'JSON review (*.json)')
        if not path:
            return
        p = self.proposal
        Path(path).write_text(json.dumps({'wrestler': p.name, 'ready': p.ready,
                                          'dependencies': [asdict(d) for d in p.dependencies]},
                                         ensure_ascii=False, indent=2), encoding='utf-8')
        self.window.toast(f'Review saved to {path}', 'success')
