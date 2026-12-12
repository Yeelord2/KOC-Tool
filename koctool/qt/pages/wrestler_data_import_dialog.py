"""Full KOC1 data review, sharing the moveset importer's paired players."""
from types import SimpleNamespace

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QCheckBox,QComboBox,QHBoxLayout,QHeaderView,QSplitter,QTabWidget,
                             QTreeWidget,QTreeWidgetItem,QVBoxLayout,QWidget)

from koctool.model.wrestler_import import Source
from koctool.model.wrestler_records import WrestlerRecords
from koctool.qt import theme
from koctool.qt.pages import wrestler_data as data
from koctool.qt.pages.editor_base import project_token
from koctool.qt.pages.moveset_import_dialog import MovesetImportDialog,_Lane
from koctool.qt.pages.porter_common import hover,normal
from koctool.qt.pages.wrestler_preview import PreviewPanel
from koctool.qt.widgets import button,label,SearchField


class WrestlerDataImportDialog(MovesetImportDialog):
    def __init__(self,page):
        self.plan=None;self.prepared_key=None;self.full_loading=False;self.overview_previews=[]
        super().__init__(page)
        self.initial_target_model=self.target_model
        self.setWindowTitle('Import KOC1 wrestler data')
        outer=self.layout()
        outer.itemAt(0).widget().setText(f'Import KOC1 data into {page.display_name()}')
        outer.itemAt(1).widget().setText('Review profile, skills, parameters, COM logic, sounds and existing KOC2 parts. '
                                        'Missing parts are highlighted. Use the Moves tab to compare and correct animations.')
        self.check_button=button('Check full import',clicked=self.check_full)
        outer.itemAt(2).layout().insertWidget(3,self.check_button)
        settings=QHBoxLayout()
        self.all_attires=QCheckBox('All source attires');self.all_attires.setChecked(True)
        self.all_attires.setToolTip('Update KOC2 attires with the same numbers; add missing attire slots. Other existing attires are kept.')
        self.new_wrestler=QCheckBox('Add as new wrestler')
        self.new_wrestler.setToolTip('Add a normal-roster wrestler using the selected destination as a starter.')
        source_bar = outer.itemAt(2).layout()
        source_bar.setStretchFactor(self.source_caption, 0)
        source_bar.addWidget(self.new_wrestler)
        source_bar.addStretch(1)
        self.names=QCheckBox('Import names / nicknames / finisher text')
        self.names.setToolTip('Leave unchecked to preserve translations you have already entered. New wrestlers import source text automatically.')
        self.sounds=QCheckBox('Sounds');self.sounds.setChecked(True)
        self.add_sounds=QCheckBox('Add unmatched sounds')
        self.add_sounds.setToolTip('Reuse matching recordings. Enable this to add a sound when there is no match. Otherwise keep the destination attire’s sound.')
        self.sounds.toggled.connect(self.add_sounds.setEnabled)
        self.import_moves=QCheckBox('Moves')
        self.import_moves.setToolTip('Leave off to keep movesets you already imported. Turn on to apply the reviewed move matches too.')
        for control in (self.all_attires,self.names,self.sounds,self.add_sounds,self.import_moves):settings.addWidget(control)
        settings.addStretch(1);outer.insertLayout(4,settings)
        self.import_settings_layout=settings
        memory_row=QHBoxLayout()
        self.remember_appearance=QCheckBox('Use / remember appearance corrections');self.remember_appearance.setChecked(True)
        self.remember_appearance.setToolTip('After importing, edit Appearance and click Apply Changes. Replacement parts, colours and appearance adjustments are remembered for compatible future imports.')
        memory_row.addWidget(self.remember_appearance)
        memory_row.addWidget(label('Appearance → Apply Changes learns your fixes.','muted'))
        memory_row.addStretch(1)
        def manage_memory():
            try:
                from koctool.qt.pages.koc1_corrections_dialog import show_corrections
                show_corrections(self)
            except (OSError,ValueError) as exc:page.window.error('Saved corrections',str(exc))
        self.memory_button=button('Saved corrections…',clicked=manage_memory)
        memory_row.addWidget(self.memory_button);outer.insertLayout(5,memory_row)
        self.appearance_memory_layout=memory_row
        position=outer.indexOf(self.body);outer.removeWidget(self.body)
        self.tabs=QTabWidget()
        overview=QWidget();ov=QVBoxLayout(overview);ov.setContentsMargins(0,6,0,0)
        controls=QHBoxLayout()
        self.overview_search=SearchField('Search all imported data or English tooltips')
        self.area=QComboBox();self.area.addItems(['All data','Missing KOC2 parts','Needs review','Profile','Skills','Parameters','COM logic','Sounds'])
        self.appearance_mode=QComboBox();self.appearance_mode.addItems(['Match appearance','Entrance appearance'])
        self.appearance_mode.currentIndexChanged.connect(self.preview_appearance)
        controls.addWidget(self.overview_search,1);controls.addWidget(self.area)
        controls.addWidget(self.appearance_mode);ov.addLayout(controls)
        split=QSplitter(Qt.Orientation.Horizontal);split.setChildrenCollapsible(False)
        left=QWidget();ll=QVBoxLayout(left);ll.setContentsMargins(0,0,0,0)
        self.overview=QTreeWidget();self.overview.setRootIsDecorated(False)
        self.overview.setUniformRowHeights(True)
        self.overview.setHeaderLabels(['Area','Field / source part','Decision','KOC2 value / ID'])
        self.overview.header().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.overview.header().setStretchLastSection(False)
        for column,width in ((0,105),(2,70),(3,65)):
            self.overview.header().setSectionResizeMode(column,QHeaderView.ResizeMode.Fixed)
            self.overview.setColumnWidth(column,width)
        ll.addWidget(self.overview,1)
        self.overview_detail=label('Choose a source and click Check full import.','muted',wrap=True,selectable=True)
        ll.addWidget(self.overview_detail);split.addWidget(left)
        right=QSplitter(Qt.Orientation.Horizontal);right.setChildrenCollapsible(False)
        for text in ('KOC1 appearance','KOC2 matched parts'):
            frame=QWidget();layout=QVBoxLayout(frame);layout.setContentsMargins(0,0,0,0)
            layout.addWidget(label(text,'section'))
            host=SimpleNamespace(window=page.window,current=None,session=SimpleNamespace(is_koc2=text.startswith('KOC2')),
                                 request_preview=lambda **kwargs:self.preview_appearance())
            player=PreviewPanel(host,jobs=_Lane(self.jobs,text),models=False)
            player.stack.setMinimumHeight(210);player.setMinimumHeight(350)
            player.show_message('Check full import','The appearance uses KOC2’s existing parts.')
            layout.addWidget(player,1);right.addWidget(frame);self.overview_previews.append(player)
        split.addWidget(right);split.setSizes([530,840]);ov.addWidget(split,1)
        self.tabs.addTab(overview,'Full data / missing parts')
        self.tabs.addTab(self.body,'Moves / live previews')
        outer.insertWidget(position,self.tabs,1)
        self.acknowledge.setText('I reviewed missing parts, approximations and retained settings')
        self.import_button.setText('Use full wrestler data')
        self.status.setMaximumHeight(52)
        self.keep_button.setText('Keep existing moves for this attire')
        move_actions=QHBoxLayout()
        self.move_copy=button('Copy moveset','copy',clicked=self.copy_review_moves)
        self.move_paste=button('Paste moveset','paste',clicked=self.paste_review_moves)
        self.move_clipboard=None
        self.move_attire_label=label('','muted')
        move_actions.addWidget(self.move_copy);move_actions.addWidget(self.move_paste)
        move_actions.addWidget(self.move_attire_label,1)
        listing=self.body.widget(0).layout();listing.addLayout(move_actions)
        self.move_copy.setEnabled(False);self.move_paste.setEnabled(False)
        for control in (self.all_attires,self.new_wrestler,self.names,self.sounds,self.add_sounds):control.toggled.connect(self.invalidate_full)
        self.remember_appearance.toggled.connect(self.invalidate_full)
        self.new_wrestler.toggled.connect(self.new_scope_changed)
        self.import_moves.toggled.connect(self.move_scope_changed)
        self.overview.currentItemChanged.connect(self.overview_selected)
        self.overview_search.textChanged.connect(self.filter_overview)
        self.area.currentIndexChanged.connect(self.filter_overview)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.check_button.setEnabled(False)
        self.finishers.setEnabled(False)
        self.compact_layout()

    def new_scope_changed(self,on):
        if on:
            self.names.setChecked(True);self.import_moves.setChecked(True)
        self.names.setEnabled(not on)

    def clear_review(self):
        super().clear_review()
        self.plan=None;self.prepared_key=None;self.full_loading=False
        self.jobs.cancel('full');self.jobs.cancel('finish-full')
        if hasattr(self,'overview'):self.overview.clear()
        if hasattr(self,'move_copy'):
            self.move_copy.setEnabled(False);self.move_paste.setEnabled(False);self.move_attire_label.setText('')
        for player in self.overview_previews:player.cancel();player.reset_caches();player.show_message('Check full import')

    def key(self):
        identity=self.attire.currentData()
        if self.source_model is None or identity is None:return None
        return (id(self.source_model.assets),tuple(identity[:2]),self.bank.currentIndex(),
                self.all_attires.isChecked(),self.new_wrestler.isChecked(),self.names.isChecked(),self.sounds.isChecked(),self.add_sounds.isChecked(),
                None if self.all_attires.isChecked() else identity[2],self.remember_appearance.isChecked(),self.remember_moves.isChecked())

    def invalidate_full(self,*_):
        self.clear_review();self.build_review()

    def build_review(self,*_):
        if not hasattr(self,'check_button'):return
        key=self.key()
        if self.plan is not None and key==self.prepared_key:
            self.show_attire();return
        self.clear_review()
        self.check_button.setEnabled(key is not None)
        self.status.setPlainText('Choose the source and options, then click Check full import. '
                                 'Names are kept unless their import is selected; new wrestlers use source names.')

    def check_full(self):
        key=self.key()
        if key is None:return
        self.clear_review();generation=self.generation;self.full_loading=True
        self.check_button.setEnabled(False)
        source_model=self.source_model;target_model=self.initial_target_model
        identity=self.attire.currentData()
        options=dict(bank=self.bank.currentData(),all_attires=self.all_attires.isChecked(),
                     new=self.new_wrestler.isChecked(),names=self.names.isChecked(),sounds=self.sounds.isChecked(),
                     add_unmatched_sounds=self.add_sounds.isChecked())
        remember=self.remember_appearance.isChecked()
        remember_moves=self.remember_moves.isChecked()
        self.status.setPlainText('Preparing the full data review. Sound conversion may take longer. No edit-part assets will be copied.')
        def work(context):
            from koctool.model.wrestler_data_import import prepare
            if remember:
                from koctool.model.koc1_appearance_memory import load
                options['corrections']=load()
            if remember_moves:
                from koctool.model.koc1_move_memory import load as load_moves
                options['move_corrections']=load_moves()
            return prepare(Source(source_model.assets,source_model.iso,source_model.edits,source_model.files),
                           Source(target_model.assets,target_model.iso,target_model.edits,target_model.files),
                           self.target_identity[:3],identity[:3],cancelled=context.cancelled,progress=context.progress,**options)
        def done(plan):
            if self.closed or generation!=self.generation:return
            self.full_loading=False;self.plan=plan;self.prepared_key=key
            self.preview_source=data.WrestlerModel(plan.source.assets,WrestlerRecords(plan.source.assets),
                                                  iso=plan.source.path,edits=plan.source.edits,files=plan.source.files)
            a=plan._initial.assets
            self.target_model=data.WrestlerModel(a,WrestlerRecords(a),iso=target_model.iso,
                                                 edits=plan._initial.edits,files=plan._initial.files)
            self.fill_overview();self.show_attire();self.check_button.setEnabled(True)
        def failed(exc):
            if self.closed or generation!=self.generation:return
            self.full_loading=False;self.check_button.setEnabled(True)
            self.status.setPlainText(f'The full import could not be prepared: {exc}')
        self.jobs.submit('full',work,done,failed)

    def show_attire(self):
        if self.plan is None:return
        identity=self.attire.currentData()
        pair=next((pair for pair in self.plan.pairs if pair[0][2]==identity[2]),self.plan.pairs[0])
        old,new=pair
        from koctool.model.wrestler_data_import import row_at
        self.source_identity=self.preview_source.identity(row_at(self.preview_source.records,old))
        self.target_row=row_at(self.target_model.records,new)
        self.review=self.plan.moves[new[2]]
        self.move_copy.setEnabled(True);self.move_paste.setEnabled(self.move_clipboard is not None)
        self.move_attire_label.setText(f'Source bank {row_at(self.preview_source.records,old).gameplay_bank + 1} · Destination attire {new[2]}')
        self.fill_table()
        if self.tabs.currentIndex()==0:self.preview_appearance()

    def preview_entry(self,entry):
        if hasattr(self,'tabs') and self.tabs.currentIndex()==1:
            super().preview_entry(entry)

    def copy_review_moves(self):
        if self.review is None:return
        try:self.move_clipboard=self.review.copy_moveset(finishers=self.finishers.isChecked())
        except ValueError as exc:self.page.window.error('Copy moveset',str(exc));return
        self.move_paste.setEnabled(True)
        self.move_attire_label.setText(f'Copied attire {self.target_row.appearance.costume}. Select another attire, then Paste moveset.')

    def paste_review_moves(self):
        if self.review is None or self.move_clipboard is None:return
        try:self.review.paste_moveset(self.move_clipboard)
        except ValueError as exc:self.page.window.error('Paste moveset',str(exc));return
        self.import_moves.setChecked(True);self.finishers.setChecked(True)
        self.fill_table();self.move_attire_label.setText(f'Pasted into destination attire {self.target_row.appearance.costume}.')

    def keep_all(self):
        if self.review is not None:self.review.pasted=None
        super().keep_all()

    def replace_selected(self,*args):
        item=self.table.currentItem()
        if item is None or self.review is None:return
        before=self.review.entries[item.data(0,Qt.ItemDataRole.UserRole)].choice
        super().replace_selected(*args)
        if before!=self.review.entries[item.data(0,Qt.ItemDataRole.UserRole)].choice:
            self.import_moves.setChecked(True)

    def preview_appearance(self,*_):
        if self.plan is None or self.review is None:return
        for player,model,row in ((self.overview_previews[0],self.preview_source,self.preview_source.row(self.source_identity)),
                                  (self.overview_previews[1],self.target_model,self.target_row)):
            state=model.records.selection(row)
            player.show_appearance(model,state,row.appearance.name,entrance=self.appearance_mode.currentIndex()==1)

    def tab_changed(self,index):
        for player in self.previews+self.overview_previews:player.pause()
        if self.plan is None:return
        if index==0:self.preview_appearance()
        else:self.selected(self.table.currentItem())

    def fill_overview(self):
        self.overview.clear()
        # Put missing edit parts first so they cannot disappear among COM rows.
        dependencies=sorted(enumerate(self.plan.dependencies),key=lambda pair:(pair[1].category!='Missing KOC2 part',pair[0]))
        for index,d in dependencies:
            item=QTreeWidgetItem([d.category,d.name,d.action,'' if d.destination is None else str(d.destination)])
            item.setData(0,Qt.ItemDataRole.UserRole,index)
            for column in range(4):item.setToolTip(column,hover(item.text(column),d.detail))
            if d.action in ('Fallback','Adapt','Skipped'):
                item.setForeground(2,QColor(theme.tokens().warning))
            if d.category=='Missing KOC2 part':
                item.setForeground(1,QColor(theme.tokens().danger))
                font=item.font(1);font.setBold(True);item.setFont(1,font)
            self.overview.addTopLevelItem(item)
        self.filter_overview()
        if self.overview.topLevelItemCount():self.overview.setCurrentItem(self.overview.topLevelItem(0))

    def overview_selected(self,item,previous=None):
        if item is None or self.plan is None:return
        d=self.plan.dependencies[item.data(0,Qt.ItemDataRole.UserRole)]
        self.overview_detail.setText(d.detail)

    def filter_overview(self,*_):
        if self.plan is None:return
        needle=normal(self.overview_search.text());area=self.area.currentText()
        for i in range(self.overview.topLevelItemCount()):
            item=self.overview.topLevelItem(i);d=self.plan.dependencies[item.data(0,Qt.ItemDataRole.UserRole)]
            show=(area=='All data' or area=='Missing KOC2 parts' and d.category=='Missing KOC2 part' or
                  area=='Needs review' and d.action in ('Fallback','Adapt','Skipped') or
                  area=='Skills' and d.category in ('Skills','Special skills') or area==d.category)
            haystack=' '.join(item.text(c)+' '+item.toolTip(c) for c in range(4))
            item.setHidden(not show or bool(needle and needle not in normal(haystack)))

    def move_scope_changed(self,*_):
        self.finishers.setEnabled(self.import_moves.isChecked())
        self.acknowledge.setChecked(False);self.refresh_summary()

    def refresh_summary(self,*_):
        if self.plan is None or not hasattr(self,'import_moves'):
            if hasattr(self,'import_button'):self.import_button.setEnabled(False)
            return
        errors=[];notes=[];matched=0;unmatched=0
        if self.import_moves.isChecked():
            for slot,review in self.plan.moves.items():
                errors.extend(f'Attire {slot}: {text}' for text in review.errors())
                if not review.errors():
                    _,extra=review.result(finishers=self.finishers.isChecked());notes.extend(extra)
                matched+=sum(e.choice is not None for e in review.entries)
                unmatched+=sum(bool(e.source is not None or e.origin) and e.choice is None and not review.source_inactive(e) for e in review.entries)
        missing=sum(d.category=='Missing KOC2 part' for d in self.plan.dependencies)
        warnings=sum(d.action in ('Fallback','Adapt','Skipped','Blocked') for d in self.plan.dependencies+notes)+unmatched
        if self.import_moves.isChecked():warnings+=sum(len(r.memory_notes) for r in self.plan.moves.values())
        self.acknowledge.setVisible(bool(warnings))
        text=f'{len(self.plan.pairs)} attire(s) · {missing} missing parts · {warnings} review notes / unmatched moves · {matched} selected move matches.'
        if errors:text+='\n'+errors[0]+f' ({len(errors)} to resolve in Moves / live previews.)'
        else:
            marker_notes=[d for d in notes if d.category=='Move skills' and d.action in ('Adapt','Blocked')]
            if marker_notes:
                text+='\nFinisher/signature review: '+'; '.join(f'{d.name}: {d.detail}' for d in marker_notes)
            else:text+='\nMissing parts and unsupported settings keep their KOC2 values. Review the highlighted rows before importing.'
        saved=sum(r.memory_applied for r in self.plan.moves.values())
        if saved:text+=f' Reused {saved} saved move correction(s).'
        memory_notes=[note for r in self.plan.moves.values() for note in r.memory_notes]
        if memory_notes:text+=' '+memory_notes[0]
        self.status.setPlainText(text)
        self.import_button.setEnabled(not self.full_loading and not errors and (not warnings or self.acknowledge.isChecked()))

    def accept_review(self):
        self.refresh_summary()
        if not self.import_button.isEnabled():return
        self.full_loading=True;self.import_button.setEnabled(False)
        generation=self.generation;plan=self.plan;moves=self.import_moves.isChecked();finishers=self.finishers.isChecked()
        self.status.setPlainText('Packing the reviewed import…')
        def work(context):
            from koctool.model.wrestler_data_import import finish
            context.check();return finish(plan,moves=moves,finishers=finishers)
        def done(result):
            if self.closed or generation!=self.generation:return
            self.full_loading=False;self.final_result=result;self.accept()
        def failed(exc):
            if self.closed or generation!=self.generation:return
            self.full_loading=False;self.status.setPlainText(str(exc));self.refresh_summary()
        self.jobs.submit('finish-full',work,done,failed)

    def done(self,result):
        for player in self.overview_previews:
            player.page.request_preview=lambda **kwargs:None
            player.shutdown()
        super().done(result)


def open_import(page):
    def go():
        if page.model is None or not page.model.modern or page.row.appearance.file!=2000:return
        token=project_token(page.session);page.preview.cancel()
        dialog=WrestlerDataImportDialog(page)
        if not dialog.exec():return
        if project_token(page.session)!=token or page.current!=dialog.target_identity:
            page.window.error('Wrestler import','The project changed during review. Please check the import again.');return
        _,edits,files,_=dialog.final_result
        candidate=dialog.final_result[0];plan=dialog.plan;remember=dialog.remember_appearance.isChecked()
        from koctool.model.koc1_move_memory import capture,commit,tracked_review,track,untrack as untrack_moves
        move_proposal=capture(plan.moves.values(),finishers=dialog.finishers.isChecked()) if dialog.import_moves.isChecked() and dialog.remember_moves.isChecked() else None
        move_origins=[tracked_review(review,(plan.target[0],plan.target[1],slot),finishers=dialog.finishers.isChecked())
                      for slot,review in plan.moves.items()] if move_proposal is not None else []
        page.pending_select=dialog.plan.target[:3]
        page._commit(edits,files)
        if move_proposal:
            try:
                commit(move_proposal);track(page.session,move_origins)
            except (OSError,ValueError) as exc:page.window.toast(f'Import applied, but move corrections could not be saved: {exc}','warning')
        elif dialog.import_moves.isChecked():
            try:untrack_moves(page.session,[key for _,key in plan.pairs])
            except (OSError,ValueError) as exc:page.window.toast(f'Import applied, but move correction tracking could not be updated: {exc}','warning')
        try:
            from koctool.model.koc1_appearance_memory import register,untrack
            if remember:register(page.session,plan,candidate)
            else:untrack(page.session,plan)
        except (OSError,ValueError) as exc:
            page.window.toast(f'Import applied, but appearance correction memory could not be updated: {exc}','warning')
        page.window.toast('Imported the reviewed KOC1 wrestler data. Save the project and rebuild the ISO.','success')
    page.ensure_clean(go,'importing KOC1 wrestler data')
