"""Full wrestler exchange for the Wrestlers page."""
from concurrent.futures import CancelledError
from pathlib import Path
import re

from PyQt6.QtCore import QIODevice, QSaveFile, Qt
from PyQt6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QFormLayout
from koctool.model import wrestler_file as wf
from koctool.qt.pages.wrestler_data import roster_warning
from koctool.qt.pages.wrestler_dialogs import DialogBase, warning_card
from koctool.qt.tasks import run_task
from koctool.qt.widgets import label


def export_edit(page):
    def choose():
        model,identity = page.model,page.current
        if model is None or identity is None:
            return
        name = model.attires(identity[:2])[0].appearance.name
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', name).strip(' .') or 'Wrestler'
        picker = QFileDialog(page.window,'Export full wrestler',str(Path(model.iso).parent),wf.FILTER)
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setDefaultSuffix('kocedit')
        picker.selectFile(name+'.kocedit')
        if not picker.exec():
            return
        path = Path(picker.selectedFiles()[0])
        if path.suffix.lower() != '.kocedit':
            page.window.error('Export wrestler','Choose a filename ending in .kocedit.')
            return
        page.busy = True
        page.refresh_buttons()
        page.window.show_task('Exporting wrestler and all attires…')

        def work(context):
            payload = wf.export_bytes(model,identity,context)
            context.check()
            output = QSaveFile(str(path))
            if (not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(payload)!=len(payload)
                    or not output.commit()):
                raise OSError(output.errorString())

        def failed(exc):
            if not isinstance(exc,CancelledError):
                page.window.error('Export wrestler',str(exc))

        def finished():
            page.window.show_task(None)
            page.busy = False
            page.refresh_buttons()
        run_task(work,done=lambda _: page.window.toast(f'Exported {path.name}.','success'),
                 failed=failed,finished=finished,progress=page.window.show_task)
    page.ensure_clean(choose,'exporting all attires')


def import_edit(page):
    def choose():
        path,_ = QFileDialog.getOpenFileName(page.window,'Import full wrestler',
                                              str(Path(page.model.iso).parent),wf.FILTER)
        if not path:
            return
        try:
            edit = wf.read_file(path,page.model.profile)
            ImportDialog(page,edit).exec()
        except Exception as exc:
            page.window.error('Import wrestler',str(exc))
    page.ensure_clean(choose,'importing a full wrestler')


class ImportDialog(DialogBase):
    def __init__(self,page,edit):
        super().__init__(page,'Import full wrestler')
        self.edit = edit
        self.setMinimumWidth(540)
        self.resize(590,self.sizeHint().height())
        title = label('', 'subtitle', wrap=True)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setText(f'{edit.name}  ·  {edit.count} attire(s)  ·  {edit.promotion}')
        self.layout_.addWidget(title)
        self.layout_.addWidget(label(f'{len(edit.parts)} part sets  ·  {len(edit.sounds)} sound selections',
                                     'muted'))
        self.layout_.addWidget(label('Includes names, profile, skills, parameters, appearance, entrance, '
            'moves, signature and finisher tags, and COM logic. Matching parts and sounds are reused.',
            'muted',wrap=True))
        self.mode = QComboBox()
        self.mode.addItem('Add as a new wrestler')
        self.target = page.current
        self.existing = 0
        row = page.row
        if (row and row.section=='Default appearances' and row.appearance.file==wf.SPECS[edit.game][0]
                and self.target[3]==0):
            self.existing = len(page.model.attires(row.wrestler_key))
            self.mode.addItem(f'Replace {row.appearance.roster:04X} · {page._roster_name()}')
        self.promotion = QComboBox()
        choices = wf.destination_promotions(page.model.assets)
        for p in choices:
            self.promotion.addItem(f'{p.id:04X} · {p.name}',p.id)
        current = next((i for i,p in enumerate(choices) if p.name==edit.promotion),
                       next((i for i,p in enumerate(choices) if row and p.id==row.stable),0))
        self.promotion.setCurrentIndex(current)
        form = QFormLayout()
        form.addRow('Destination',self.mode)
        form.addRow('Promotion',self.promotion)
        self.layout_.addLayout(form)
        self.existing_only = QCheckBox('Only use existing parts and sounds')
        self.existing_only.setToolTip('Stop the entire import if a part or sound would need a new slot.')
        self.layout_.addWidget(self.existing_only)
        self.note = label('',wrap=True)
        self.layout_.addWidget(self.note)
        self.warning = warning_card('')
        self.layout_.addWidget(self.warning)
        self.actions('Import wrestler',self.run)
        self.add_index = self.promotion.currentIndex()
        self.mode.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        replace = self.mode.currentIndex()==1
        self.promotion.setEnabled(not replace)
        self.primary.setEnabled(replace or self.promotion.currentIndex()>=0)
        self.primary.setText('Replace wrestler' if replace else 'Add wrestler')
        if replace:
            self.add_index = self.promotion.currentIndex()
            self.promotion.setCurrentIndex(self.promotion.findData(self.page.row.stable))
            note = 'Keeps the selected roster ID, promotion, order and availability. '
            if self.existing > self.edit.count:
                note += f'Keeps {self.existing-self.edit.count} extra attire slot(s).'
            elif self.existing < self.edit.count:
                note += f'Adds {self.edit.count-self.existing} missing attire slot(s).'
            warning = 'This replaces the selected wrestler’s profile and matching attire slots.'
            if self.existing < self.edit.count:
                warning += '\n'+(roster_warning(self.edit.game,'attire') or '')
        else:
            self.promotion.setCurrentIndex(self.add_index)
            note = 'Creates a separate normal-roster entry. Existing wrestlers stay in their slots.'
            warning = roster_warning(self.edit.game,'add')
        if self.edit.count > 4:
            from koctool.qt.pages.extended_attires_dialog import EXTRA_ATTIRE_NOTE
            note += ' ' + EXTRA_ATTIRE_NOTE
        self.note.setText(note)
        self.warning.text.setText(warning or '')
        self.warning.setVisible(bool(warning))

    def run(self):
        page,edit = self.page,self.edit
        target = self.target if self.mode.currentIndex()==1 else None
        promotion = self.promotion.currentData()
        assets = wf.ImportAssets(existing_only=self.existing_only.isChecked())
        self.accept()
        page.run_structural('Importing wrestler and all attires…',
            lambda model,context: wf.import_edit(model,edit,context,promotion=promotion,target=target,assets=assets),
            lambda dest: f'Imported {edit.name} into slot {dest[1]:04X}. {assets.summary()} Save the project to keep it.',
            progress=page.window.show_task)
