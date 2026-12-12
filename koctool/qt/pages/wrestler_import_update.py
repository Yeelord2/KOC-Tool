"""Select individual KOC1 changes for the currently open KOC2 attire."""
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QHeaderView, QTreeWidget, QTreeWidgetItem

from koctool.model.wrestler_import import Source
from koctool.model.wrestler_import_update import UpdateReview
from koctool.qt.pages import wrestler_data as data
from koctool.qt.pages.editor_base import project_token
from koctool.qt.pages.edit_mode_palette import chip_rgb
from koctool.qt.pages.moveset_import_dialog import MovesetImportDialog
from koctool.qt.pages.porter_common import normal
from koctool.qt.pages.porter_views import swatch_icon
from koctool.qt.widgets import SearchField, button


class UpdateDialog(MovesetImportDialog):
    def __init__(self, page):
        super().__init__(page)
        self.setWindowTitle('Update existing import')
        outer = self.layout()
        outer.itemAt(0).widget().setText(f'Update {page.display_name()} · attire {page.row.appearance.costume}')
        outer.itemAt(1).widget().setText('Choose the original KOC1 wrestler and attire. Compare the matches and check each change you want to apply.')
        self.compare = button('Compare attire', clicked=self.compare_attire)
        outer.itemAt(2).layout().addWidget(self.compare)
        self.compare.setEnabled(False)
        self.body.hide()
        for widget in (self.finishers, self.remember_moves, self.move_memory_button, self.acknowledge):
            widget.hide()
        self.filter = SearchField('Search changes')
        self.rows = QTreeWidget()
        self.rows.setRootIsDecorated(False)
        self.rows.setHeaderLabels(['Apply / situation or part', 'KOC1 source', 'Current KOC2', 'Proposed KOC2'])
        for column in range(4):
            self.rows.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        outer.insertWidget(4, self.filter)
        outer.insertWidget(5, self.rows, 1)
        self.rows.itemChanged.connect(self.count_selected)
        self.filter.textChanged.connect(self.filter_changed)
        self.import_button.setText('Apply selected changes')
        self.comparison = None

    def clear_review(self):
        super().clear_review()
        self.comparison = None
        self.jobs.cancel('compare')
        self.jobs.cancel('pack-update')
        self.rows.clear()
        self.compare.setEnabled(False)

    def build_review(self, *_):
        self.clear_review()
        self.compare.setEnabled(self.source_model is not None and self.attire.currentData() is not None)
        self.status.setPlainText('Choose a source attire and click Compare attire.')

    def compare_attire(self):
        self.clear_review()
        generation = self.generation
        model = self.source_model
        source = Source(model.assets, model.iso, model.edits, model.files)
        identity, bank = self.attire.currentData(), self.bank.currentData()
        self.status.setPlainText('Comparing moves, appearance parts and skin tone…')
        def work(context):
            from koctool.model import koc1_appearance_memory, koc1_move_memory
            return UpdateReview(source, self.target_model.assets, identity, self.target_identity,
                                bank, context.cancelled, koc1_appearance_memory.load(), koc1_move_memory.load())
        def done(review):
            if self.closed or generation != self.generation:
                return
            self.comparison = review
            self.rows.blockSignals(True)
            for change in review.differences.values():
                item = QTreeWidgetItem([change.label, change.source, change.current, change.proposed])
                item.setData(0, Qt.ItemDataRole.UserRole, change.key)
                item.setCheckState(0, Qt.CheckState.Unchecked)
                for column in range(4):
                    item.setToolTip(column, item.text(column))
                if change.key == ('skin', 0):
                    skins = ((model.assets, review.incoming.palettes.get('skin')),
                             (self.target_model.assets, review.current.palettes.get('skin')),
                             (self.target_model.assets, change.value))
                    for column, (assets, tone) in enumerate(skins, 1):
                        if tone is None:
                            continue
                        try:
                            rgb = chip_rgb(assets, 'skin', tone)
                        except (ValueError, IndexError):
                            continue
                        item.setIcon(column, swatch_icon(QColor(*rgb)))
                self.rows.addTopLevelItem(item)
            self.rows.blockSignals(False)
            self.compare.setEnabled(True)
            self.filter_changed()
            self.count_selected()
        def failed(error):
            if not self.closed and generation == self.generation:
                self.compare.setEnabled(True)
                self.status.setPlainText(str(error))
        self.jobs.submit('compare', work, done, failed)

    def filter_changed(self, *_):
        needle = normal(self.filter.text())
        for i in range(self.rows.topLevelItemCount()):
            item = self.rows.topLevelItem(i)
            item.setHidden(needle not in normal(' '.join(item.text(c) for c in range(4))))

    def checked(self):
        items = (self.rows.topLevelItem(i) for i in range(self.rows.topLevelItemCount()))
        return {tuple(item.data(0, Qt.ItemDataRole.UserRole)) for item in items
                if item.checkState(0) == Qt.CheckState.Checked}

    def count_selected(self, *_):
        count = len(self.checked())
        self.import_button.setEnabled(bool(count))
        total = self.rows.topLevelItemCount()
        self.status.setPlainText(f'{count} of {total} changes selected.' if total else
                                 'No matched moves, parts or skin tones differ for this attire.')

    def accept_review(self):
        chosen = self.checked()
        review = self.comparison
        if not chosen or review is None:
            return
        generation = self.generation
        self.setEnabled(False)
        self.status.setPlainText('Applying selected changes…')
        def work(context):
            payload = review.files(chosen, cancelled=context.cancelled)
            context.check()
            return data.commit_text(self.target_model, *review.records.stage(payload, repair_edit_base=False))
        def done(result):
            if not self.closed and generation == self.generation:
                self.final_result = result
                self.accept()
        def failed(error):
            if not self.closed and generation == self.generation:
                self.setEnabled(True)
                self.status.setPlainText(str(error))
        self.jobs.submit('pack-update', work, done, failed)


def open_update(page):
    def go():
        if page.model is None or not page.model.modern or page.row is None or page.row.appearance.file != 2000:
            return
        token = project_token(page.session)
        page.preview.cancel()
        dialog = UpdateDialog(page)
        if not dialog.exec():
            return
        if token != project_token(page.session) or page.current != dialog.target_identity:
            page.window.error('Update existing import', 'The destination changed. Compare the attire again.')
            return
        page.pending_select = page.current[:3]
        page._commit(*dialog.final_result)
        page.window.toast('Updated the selected fields for this attire.', 'success')
    page.ensure_clean(go, 'updating an existing import')
