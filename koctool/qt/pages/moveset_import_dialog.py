"""Moveset review with native source/destination animation players."""
import json
import weakref
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QBrush, QColor
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                             QHeaderView, QPlainTextEdit, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
                             QScrollArea,QFrame,QLayout,QSizePolicy)

from koctool.model.moveset_import import Review
from koctool.model.wrestler_import import Source, attire_gameplay_source, snapshot
from koctool.model.wrestler_records import WrestlerRecords
from koctool.projects import app_settings
from koctool.qt import theme
from koctool.qt.pages import wrestler_data as data
from koctool.qt.pages.porter_common import hover, normal
from koctool.qt.pages.wrestler_preview import PreviewPanel, SerialJobs
from koctool.qt.widgets import SearchField, button, label


class _Lane:
    """Keep both players and record loads serial without cancelling each other."""
    def __init__(self, jobs, name):
        self.jobs, self.name = jobs, name

    def submit(self, lane, *args):
        self.jobs.submit(self.name, *args)

    def cancel(self, lane=None):
        self.jobs.cancel(self.name)


class MovesetImportDialog(QDialog):
    def __init__(self, page):
        super().__init__(page.window)
        self.page = page
        self.setWindowTitle('Import KOC1 moveset')
        self.closed = False
        self.review = None
        self.source_model = None
        self.source_rows = []
        self._source_started = False
        self._source_request = None
        self.generation = 0
        self.changes = {}
        self.target_identity = page.current
        self.jobs = SerialJobs(self, idle=lambda: page.window.show_task(None))
        a = snapshot(page.model.assets)
        self.target_model = data.WrestlerModel(a, WrestlerRecords(a), iso=page.model.iso,
                                               edits=dict(page.model.edits), files=dict(page.model.files))
        self.target_row = self.target_model.row(page.current)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        outer.setSpacing(8)
        outer.addWidget(label(f'Import moves into {page.display_name()} · attire {page.row.appearance.costume}', 'h2'))
        outer.addWidget(label('Match KOC1 moves to existing KOC2 moves. Select a row to compare animations. '
                              'Change a match or keep the current move; names, appearance, stats and COM logic stay as they are.', wrap=True))
        source_bar = QHBoxLayout()
        self.game = QComboBox()
        self.game.addItem('KOC1 Green', 'SLPM_652.06'); self.game.addItem('KOC1 Red', 'SLPM_651.76')
        source_bar.addWidget(self.game)
        self.disc_button = button('Load disc…', clicked=self.load_disc)
        self.project_button = button('Open KOC1 project…', clicked=self.load_project)
        source_bar.addWidget(self.disc_button); source_bar.addWidget(self.project_button)
        self.source_caption = label('Choose a KOC1 source.', 'muted')
        self.source_caption.setMinimumWidth(20)
        source_bar.addWidget(self.source_caption, 1)
        outer.addLayout(source_bar)
        selectors = QHBoxLayout()
        self.wrestler = QComboBox(); self.wrestler.setEditable(True)
        self.wrestler.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.wrestler.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.attire = QComboBox(); self.bank = QComboBox()
        self.bank.addItem('Auto · use attire’s bank', None)
        self.bank.addItem('Stored gameplay bank 1', 0); self.bank.addItem('Stored gameplay bank 2', 1)
        for combo in (self.wrestler, self.attire, self.bank):
            combo.setMinimumContentsLength(12)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        selectors.addWidget(label('Source wrestler'))
        selectors.addWidget(self.wrestler, 1); selectors.addWidget(self.attire)
        selectors.addWidget(self.bank)
        outer.addLayout(selectors)
        # Keep the list beside the players. Stacking both below the list leaves
        # only a thin slice of the GL widgets once their real toolbars appear.
        self.body = QSplitter(Qt.Orientation.Horizontal)
        self.body.setChildrenCollapsible(False)
        listing = QWidget(); listing_layout = QVBoxLayout(listing)
        listing_layout.setContentsMargins(0, 0, 0, 0)
        self.search = SearchField('Search situations, move names or English tooltips')
        listing_layout.addWidget(self.search)
        self.table = QTreeWidget()
        self.table.setColumnCount(4)
        self.table.setHeaderLabels(['KOC2 situation', 'KOC1 move', 'Proposed KOC2 move', 'Decision'])
        self.table.setRootIsDecorated(False); self.table.setUniformRowHeights(True)
        self.table.setMinimumHeight(150)
        for i in range(3):
            self.table.header().setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch)
        self.table.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        listing_layout.addWidget(self.table, 1)
        edit_bar = QHBoxLayout()
        edit_bar.addWidget(label('Selected move'))
        self.replacement = QComboBox()
        self.replacement.setMinimumContentsLength(16)
        self.replacement.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        edit_bar.addWidget(self.replacement, 1)
        self.keep_button = button('Keep all existing moves', clicked=self.keep_all)
        edit_bar.addWidget(self.keep_button)
        listing_layout.addLayout(edit_bar)
        self.detail = label('', 'muted', wrap=True)
        listing_layout.addWidget(self.detail)
        self.body.addWidget(listing)
        players = QSplitter(Qt.Orientation.Horizontal)
        self.previews = []
        for name in ('KOC1 source', 'KOC2 proposed'):
            container = QWidget(); layout = QVBoxLayout(container); layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(label(name, 'section'))
            host = SimpleNamespace(window=page.window, session=SimpleNamespace(is_koc2=name.startswith('KOC2')),
                                   current=None)
            preview = PreviewPanel(host, jobs=_Lane(self.jobs, name), models=False)
            preview.stack.setMinimumHeight(210)
            preview.setMinimumHeight(350)
            preview.show_message('Choose a move', 'Select a row above to compare the source and destination.')
            layout.addWidget(preview, 1); players.addWidget(container)
            self.previews.append(preview)
        self.body.addWidget(players)
        self.body.setStretchFactor(0, 1); self.body.setStretchFactor(1, 1)
        outer.addWidget(self.body, 1)
        self.finishers = QCheckBox('Import compatible finisher / signature assignments')
        self.finishers.setChecked(True)
        remember_row=QHBoxLayout();remember_row.addWidget(self.finishers);remember_row.addStretch(1)
        self.remember_moves=QCheckBox('Use / remember move corrections');self.remember_moves.setChecked(True)
        self.remember_moves.setToolTip('Reuse saved manual move matches. New corrections are remembered only after this import is applied. Cancel does not save them.')
        remember_row.addWidget(self.remember_moves)
        self.move_memory_button=button('Saved move corrections…',clicked=self.manage_move_memory)
        remember_row.addWidget(self.move_memory_button);outer.addLayout(remember_row)
        self.move_options_layout=remember_row
        self.acknowledge = QCheckBox('I reviewed the unmatched moves and finisher assignment notes')
        outer.addWidget(self.acknowledge)
        self.status = QPlainTextEdit('Load a Red or Green disc or project to begin.')
        self.status.setReadOnly(True)
        self.status.setMaximumHeight(76)
        self.status.setMinimumHeight(48)
        outer.addWidget(self.status)
        actions = QHBoxLayout(); actions.addStretch(1)
        actions.addWidget(button('Cancel', clicked=self.reject))
        self.import_button = button('Use this moveset', variant='primary', clicked=self.accept_review)
        self.import_button.setEnabled(False); actions.addWidget(self.import_button); outer.addLayout(actions)
        self.wrestler.currentIndexChanged.connect(self.wrestler_changed)
        self.attire.currentIndexChanged.connect(self.build_review)
        self.bank.currentIndexChanged.connect(self.build_review)
        self.table.currentItemChanged.connect(self.selected)
        self.replacement.currentIndexChanged.connect(self.replace_selected)
        self.search.textChanged.connect(self.filter_rows)
        self.finishers.toggled.connect(self.refresh_summary)
        self.remember_moves.toggled.connect(self.build_review)
        self.acknowledge.toggled.connect(self.refresh_summary)
        screen = page.window.screen().availableGeometry()
        self.resize(min(1400, screen.width() - 40), min(790, screen.height() - 60))
        self.body.setSizes([530, 840])
        if type(self) is MovesetImportDialog:self.compact_layout()
        self.game.currentIndexChanged.connect(self.configured_disc_changed)

    def showEvent(self, event):
        super().showEvent(event)
        if self._source_started:
            return
        self._source_started = True
        defaults = app_settings.load_default_isos()
        serial = self.game.currentData()
        if defaults.get(serial):
            self.load_source(defaults[serial], expected_serial=serial)
            return
        for index in range(self.game.count()):
            if defaults.get(self.game.itemData(index)):
                self.game.setCurrentIndex(index)
                break

    def configured_disc_changed(self, *_):
        serial = self.game.currentData()
        path = app_settings.load_default_isos().get(serial)
        if path:
            self.load_source(path, expected_serial=serial)
        else:
            self.clear_source()
            self.source_caption.setText('Choose a KOC1 source.')
            self.source_caption.setToolTip('')
            self.status.setPlainText('Set a default disc in Options or use Load disc… to choose one.')

    def compact_layout(self):
        """A scrollable workspace and fixed review/apply footer fit any work area.

        Preview error messages and real toolbars can have a larger minimum
        height than their empty/loading states. Scroll those requirements,
        rather than allowing them to push the dialog beyond the monitor.
        """
        outer=self.layout();items=[]
        while outer.count():items.append(outer.takeAt(0))
        option_layouts=[getattr(self,name,None) for name in
                        ('import_settings_layout','appearance_memory_layout','move_options_layout')]
        option_layouts=[layout for layout in option_layouts if layout is not None]
        content=QWidget();body=QVBoxLayout(content);body.setContentsMargins(0,0,0,0);body.setSpacing(6)
        body.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.options_body=QWidget();options=QVBoxLayout(self.options_body);options.setContentsMargins(8,4,8,8)
        for layout in option_layouts:options.addLayout(layout)
        self.options_body.hide()
        self.options_toggle=button('Import options','chevron-down',checkable=True)
        self.options_toggle.toggled.connect(self.options_body.setVisible)
        self.options_summary=label('','muted',wrap=True)
        option_bar=QHBoxLayout();option_bar.addWidget(self.options_toggle);option_bar.addWidget(self.options_summary,1)
        def summary(*_):
            text=[]
            if hasattr(self,'all_attires'):
                text.append('All source attires' if self.all_attires.isChecked() else 'Selected attire only')
                text.append('Import names' if self.names.isChecked() else 'Keep names')
                text.append('Import moves' if self.import_moves.isChecked() else 'Keep existing moves')
            text.append('Remember move corrections' if self.remember_moves.isChecked() else 'Move corrections off')
            self.options_summary.setText(' · '.join(text))
        for name in ('all_attires','names','import_moves','remember_moves'):
            control=getattr(self,name,None)
            if control is not None:control.toggled.connect(summary)
        summary()
        footer=[]
        def add(item):
            if item.widget() is not None:body.addWidget(item.widget())
            elif item.layout() is not None:body.addLayout(item.layout())
        for i,item in enumerate(items):
            if i==4:
                body.addLayout(option_bar);body.addWidget(self.options_body)
            if item.widget() in (self.status,self.acknowledge):footer.append(item);continue
            if item.layout() in option_layouts:continue
            if item.layout() is not None and item.layout().indexOf(self.import_button)>=0:
                footer.append(item);continue
            add(item)
        self.workspace_scroll=QScrollArea();self.workspace_scroll.setWidgetResizable(True)
        self.workspace_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.workspace_scroll.setWidget(content)
        self.workspace_scroll.setMinimumSize(300,180)
        self.workspace_scroll.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        outer.addWidget(self.workspace_scroll,1)
        for item in footer:
            if item.widget() is not None:outer.addWidget(item.widget())
            else:outer.addLayout(item.layout())
        self.status.setMinimumHeight(44);self.status.setMaximumHeight(52)
        screen=self.page.window.screen().availableGeometry()
        self.resize(min(1400,screen.width()-40),min(790,screen.height()-60))
        self.move(screen.x()+(screen.width()-self.width())//2,screen.y()+max(12,(screen.height()-self.height())//2))

    def clear_review(self):
        self.generation += 1; self.review = None; self.changes = {}
        self.table.clear(); self.replacement.clear(); self.import_button.setEnabled(False)
        self.acknowledge.setChecked(False)
        for preview in self.previews:
            preview.cancel(); preview.show_message('Choose a move')

    def load_disc(self):
        serial = self.game.currentData()
        start = app_settings.load_default_isos().get(serial, '')
        path, _ = QFileDialog.getOpenFileName(self, 'Choose KOC1 source disc', start, 'ISO images (*.iso)')
        if path: self.load_source(path)

    def load_project(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Choose KOC1 source project', '', 'KOC projects (*.kocproj)')
        if not path: return
        try:
            manifest = json.loads(Path(path).read_text(encoding='utf-8'))
            iso = Path(manifest['source_iso'])
            if not iso.is_absolute(): iso = Path(path).parent / iso
            if not iso.is_file():
                chosen, _ = QFileDialog.getOpenFileName(self, 'Locate the source project’s KOC1 disc', '', 'ISO images (*.iso)')
                if not chosen: return
                iso = Path(chosen)
            self.load_source(str(iso), project=(path, manifest))
        except (OSError, ValueError, KeyError) as exc:
            self.page.window.error('Source project', str(exc))

    def clear_source(self):
        self.source_model = None
        self.source_rows = []
        self.wrestler.clear()
        self.attire.clear()
        self.clear_review()

    def load_source(self, path, *, project=None, expected_serial=None):
        self._source_started = True
        request = self._source_request = object()
        self.clear_source()
        self.source_caption.setText(Path(project[0] if project else path).name)
        self.source_caption.setToolTip(str(project[0] if project else path))
        self.game.setEnabled(False)
        self.disc_button.setEnabled(False); self.project_button.setEnabled(False)
        self.status.setPlainText('Loading source wrestler data…')
        def work(context):
            from koctool.model.edit_mode_assets import EditModeAssets
            serial, _ = app_settings.identify_iso(path)
            if serial not in ('SLPM_652.06', 'SLPM_651.76'):
                raise ValueError('Select a KOC1 Red or Green source.')
            if expected_serial is not None and serial != expected_serial:
                raise ValueError('The default disc does not match this game. Check Options or choose a disc manually.')
            edits, files = {}, {}
            if project:
                from koctool.projects.project_replacements import load_project_assets
                files, edits, _ = load_project_assets(project[0], project[1], source_iso=path, cancelled=context.cancelled)
            assets = EditModeAssets.open(path, edits, files, include_presets=False)
            context.check()
            return data.WrestlerModel(assets, WrestlerRecords(assets), iso=path, edits=edits, files=files)
        def done(model):
            self.source_model = model
            self.game.blockSignals(True)
            self.game.setCurrentIndex(self.game.findData(model.profile))
            self.game.blockSignals(False)
            self.source_rows = [r for r in model.records.visible_rows if r.appearance.costume == 1]
            self.wrestler.blockSignals(True)
            for i, row in enumerate(self.source_rows):
                self.wrestler.addItem(f'{row.appearance.roster:04X} · {data.display_name(model.records, row)} · {row.section}', i)
            self.wrestler.blockSignals(False)
            self.wrestler_changed()
        def failed(exc):
            if not self.closed:
                self.status.setPlainText(f'Source could not be loaded: {exc}')
        def finished_load():
            if self.closed or request is not self._source_request:
                return False
            self.game.setEnabled(True)
            self.disc_button.setEnabled(True); self.project_button.setEnabled(True)
            return True
        # SerialJobs handles cancellation; button re-enabling is in each completion path.
        def loaded(model):
            if finished_load():
                done(model)
        def load_failed(exc):
            if finished_load():
                failed(exc)
        self.jobs.submit('load', work, loaded, load_failed)

    def wrestler_changed(self, *_):
        self.attire.blockSignals(True); self.attire.clear()
        index = self.wrestler.currentData()
        if self.source_model is not None and index is not None:
            for row in self.source_model.attires(self.source_rows[index].wrestler_key):
                self.attire.addItem(f'Attire {row.appearance.costume}', self.source_model.identity(row))
        self.attire.blockSignals(False)
        self.build_review()

    def build_review(self, *_):
        self.clear_review()
        identity = self.attire.currentData()
        if self.source_model is None or identity is None: return
        generation = self.generation; source_model = self.source_model; bank = self.bank.currentData()
        remember=self.remember_moves.isChecked()
        self.status.setPlainText('Matching native move situations…')
        def work(context):
            source = Source(source_model.assets, source_model.iso, source_model.edits, source_model.files)
            chosen = attire_gameplay_source(source, identity[0], identity[1], bank)
            records = WrestlerRecords(chosen.assets)
            model = data.WrestlerModel(chosen.assets, records, iso=chosen.path, edits=chosen.edits, files=chosen.files)
            context.check()
            review = Review(records, model.row(identity), self.target_model.records, self.target_row,
                            source_reference=data.original_records(chosen.assets),
                            target_reference=data.original_records(self.target_model.assets))
            if remember:
                from koctool.model.koc1_move_memory import load,apply_saved
                apply_saved(review,load())
            return model, review
        def done(payload):
            if self.closed or generation != self.generation: return
            self.preview_source, self.review = payload
            self.source_identity = identity
            used = self.preview_source.row(identity).gameplay_bank + 1
            self.bank.setToolTip(f'Selected source attire uses stored gameplay bank {used} for this review.')
            self.fill_table()
        def failed(exc):
            if not self.closed and generation == self.generation:
                self.status.setPlainText(f'Moveset review failed: {exc}')
        self.jobs.submit('review', work, done, failed)

    def fill_table(self):
        self.table.blockSignals(True); self.table.clear()
        for i, entry in enumerate(self.review.entries):
            situation = (self.review.fields[f'move.{entry.destination}'].label if entry.destination is not None
                         else self.review.source.details.move_rows[entry.source][0] + ' (KOC1 only)')
            item = QTreeWidgetItem([situation, entry.source_name, '', ''])
            item.setData(0, Qt.ItemDataRole.UserRole, i)
            self.table.addTopLevelItem(item)
        self.table.blockSignals(False)
        self.refresh_table()
        if self.table.topLevelItemCount(): self.table.setCurrentItem(self.table.topLevelItem(0))

    def refresh_table(self):
        if self.review is None: return
        values = self.review.final_values()
        from koctool.model.wrestler_import_conversion import parent
        from koctool.model.wrestler_moves import II_CATEGORIES, input_label
        for i, entry in enumerate(self.review.entries):
            item = self.table.topLevelItem(i)
            if entry.destination is not None:
                index = entry.destination
                category = self.review.target.details.move_rows[index][3]
                heading = II_CATEGORIES[category]
                if 5 <= category <= 16:
                    p = parent(self.review.target.details, index)
                    heading += f' {(category - 5) % 6 + 1} · ' + self.review.destination_label(self.review.by_destination[p])
                item.setText(0, heading + ' · ' + input_label(self.review.target.details, self.review.fields[f'move.{index}']))
            item.setText(2, self.review.destination_label(entry))
            p = parent(self.review.target.details, entry.destination) if entry.destination is not None else None
            inactive = p is not None and values[f'move.{p}'] == 0
            valid = inactive or entry.destination is None or not self.review.choices(entry) or values[f'move.{entry.destination}'] in dict(self.review.choices(entry))
            status = ('Resolve grapple' if not valid else 'Not available' if entry.destination is None else
                      'Inactive' if inactive else 'Kept existing' if entry.choice is None else
                      'Saved match' if entry.remembered and not entry.manual else
                      'Matched' if entry.choice == entry.automatic else 'Manual match')
            item.setText(3, status)
            help_text = ('This attack is not valid for the currently selected grapple setup. Choose the '
                         'grapple setup first, then select one of its available attacks.' if not valid else
                         'Keep the move currently stored in this KOC2 attire; no KOC1 replacement is selected.'
                         if status == 'Kept existing' else '')
            for col in range(4):
                item.setToolTip(col, hover(item.text(col), entry.reason, help_text))
                item.setForeground(col, QBrush(QColor(theme.tokens().warning)) if status == 'Kept existing' else QBrush())
        self.acknowledge.blockSignals(True); self.acknowledge.setChecked(False); self.acknowledge.blockSignals(False)
        self.filter_rows(); self.refresh_summary()

    def filter_rows(self, *_):
        needle = normal(self.search.text())
        for i in range(self.table.topLevelItemCount()):
            item = self.table.topLevelItem(i)
            haystack = ' '.join(item.text(c) + ' ' + item.toolTip(c) for c in range(4))
            item.setHidden(bool(needle and needle not in normal(haystack)))

    def selected(self, item, _previous=None):
        self.replacement.blockSignals(True); self.replacement.clear()
        if item is None or self.review is None:
            self.replacement.blockSignals(False); return
        entry = self.review.entries[item.data(0, Qt.ItemDataRole.UserRole)]
        self.detail.setText(entry.reason)
        from koctool.model.wrestler_import_conversion import parent
        p = parent(self.review.target.details, entry.destination) if entry.destination is not None else None
        inactive = p is not None and self.review.final_values()[f'move.{p}'] == 0
        self.replacement.setEnabled(entry.destination is not None and not inactive)
        if entry.destination is not None:
            self.replacement.addItem('Keep existing · ' + self.review.destination_label(entry, current=True), None)
            for code, name in self.review.choices(entry):
                self.replacement.addItem(f'{code:04X} · {name}', code)
                self.replacement.setItemData(self.replacement.count() - 1, hover(name), Qt.ItemDataRole.ToolTipRole)
            index = self.replacement.findData(entry.choice)
            self.replacement.setCurrentIndex(max(0, index))
        self.replacement.blockSignals(False)
        self.preview_entry(entry)

    def preview_entry(self, entry):
        for preview in self.previews: preview.cancel()
        if entry.source is not None and not self.review.source_inactive(entry):
            model = self.preview_source; row = model.row(self.source_identity)
            state = data.preview_state(model, model.records.selection(row), self.review.sv)
            self.previews[0].show_move(model, state, entry.source, self.review.sv[f'move.{entry.source}'],
                                       self.review.sv, entry.source_name, autoplay=True)
        else:
            self.previews[0].show_message('Grapple setup reference' if entry.origin else 'No active source move',
                                          'Preview its linked attacks to compare behavior.' if entry.origin else
                                          'This situation is absent or inactive in KOC1.')
        if entry.destination is not None:
            values = self.review.final_values(); index = entry.destination
            from koctool.model.wrestler_import_conversion import parent
            p = parent(self.review.target.details, index)
            if p is not None and values[f'move.{p}'] == 0:
                self.previews[1].show_message('Inactive grapple situation'); return
            if self.review.choices(entry) and values[f'move.{index}'] not in dict(self.review.choices(entry)):
                self.previews[1].show_message('Choose a valid KOC2 move', 'The selected grapple setup changed this move list.'); return
            model = self.target_model
            state = data.preview_state(model, model.records.selection(self.target_row), values)
            self.previews[1].show_move(model, state, index, values[f'move.{index}'], values,
                                       self.review.destination_label(entry), autoplay=True)
        else:
            self.previews[1].show_message('No corresponding KOC2 situation')

    def replace_selected(self, *_):
        item = self.table.currentItem()
        if item is None or self.review is None: return
        entry = self.review.entries[item.data(0, Qt.ItemDataRole.UserRole)]
        entry.choice = self.replacement.currentData()
        entry.manual=True;entry.remembered=False
        self.refresh_table(); self.selected(item)

    def keep_all(self):
        if self.review is None: return
        if self.review.memory_set_loaded:self.review.memory_set_cleared=True
        for entry in self.review.entries:
            if entry.destination is not None and entry.choice is not None:entry.manual=True
            entry.choice = None;entry.remembered=False
        self.review.pasted=None;self.review.clipboard_dirty=False;self.review.memory_set_loaded=False
        self.finishers.setChecked(False)
        self.refresh_table(); self.selected(self.table.currentItem())

    def refresh_summary(self, *_):
        if self.review is None: return
        errors = self.review.errors()
        self.changes = {}; notices = []
        if not errors:
            self.changes, notices = self.review.result(finishers=self.finishers.isChecked())
        retained = [d for d in notices if d.action in ('Blocked', 'Adapt')]
        warnings = self.review.needs_review() or bool(retained) or bool(self.review.memory_notes)
        self.acknowledge.setVisible(warnings)
        matched = sum(e.choice is not None for e in self.review.entries)
        unmatched = sum(bool(e.source is not None or e.origin) and e.choice is None and not self.review.source_inactive(e) for e in self.review.entries)
        message = f'{matched} selected matches · {unmatched} unmatched source moves · {len(self.changes)} changed fields.'
        if errors: message += '\n' + errors[0] + f' ({len(errors)} to resolve.)'
        if retained: message += '\nFinisher assignment notes: ' + '; '.join(f'{d.name}: {d.detail}' for d in retained)
        if self.review.memory_applied:message+=f'\nReused {self.review.memory_applied} saved move correction(s).'
        if self.review.memory_notes:message+='\n'+' '.join(self.review.memory_notes)
        self.status.setPlainText(message)
        self.import_button.setEnabled(bool(self.changes) and not errors and (not warnings or self.acknowledge.isChecked()))

    def accept_review(self):
        self.refresh_summary()
        if self.import_button.isEnabled(): self.accept()

    def manage_move_memory(self):
        try:
            from koctool.qt.pages.koc1_move_corrections_dialog import show_corrections
            show_corrections(self)
        except (OSError,ValueError) as exc:self.page.window.error('Saved move corrections',str(exc))

    def done(self, result):
        self.closed = True; self.generation += 1
        for preview in self.previews: preview.shutdown()
        self.jobs.cancel()
        super().done(result)
        # Closed modal dialogs otherwise remain children of the main window,
        # keeping whole source-game snapshots alive after every import.
        owner=weakref.ref(self);previous_idle=self.jobs.idle
        def dispose():
            try:
                if previous_idle:previous_idle()
                dialog=owner()
                if dialog is not None:dialog.deleteLater()
            except RuntimeError:
                pass  # the owning application window may already be destroyed
        self.jobs.idle=dispose
        if not self.jobs.busy:QTimer.singleShot(0,dispose)


def open_import(page):
    def go():
        if page.model is None or not page.model.modern or page.row is None: return
        # Isolate the existing page player from the review's native caches.
        page.preview.cancel()
        dialog = MovesetImportDialog(page)
        if not dialog.exec(): return
        if page.current != dialog.target_identity or page.work.details != dialog.review.base:
            page.window.error('Moveset import', 'The destination changed during review. Please reopen Import moveset.'); return
        expected, changes, identity = dict(dialog.review.base), dict(dialog.changes), page.current
        from koctool.model.koc1_move_memory import capture,commit,tracked_review,track,untrack
        proposal=capture([dialog.review],finishers=dialog.finishers.isChecked()) if dialog.remember_moves.isChecked() else None
        origin=tracked_review(dialog.review,identity,finishers=dialog.finishers.isChecked()) if proposal is not None else None
        def operation(fresh, context):
            from koctool.model.moveset_import import prepare
            changed, plan = prepare(fresh.records, fresh.row(identity), expected, changes)
            edits, files = data.commit_text(fresh, changed, plan)
            return edits, files, identity[:3]
        def message(target):
            if proposal:
                try:
                    commit(proposal);track(page.session,[origin])
                except (OSError,ValueError) as exc:page.window.toast(f'Moveset applied, but corrections could not be saved: {exc}','warning')
            else:
                try:untrack(page.session,[identity])
                except (OSError,ValueError) as exc:page.window.toast(f'Moveset applied, but correction tracking could not be updated: {exc}','warning')
            return 'Imported the reviewed moveset for this attire. Save the project and rebuild the ISO.'
        page.run_structural('Importing moveset…', operation,message)
    page.ensure_clean(go, 'importing a moveset')
