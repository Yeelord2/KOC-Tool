"""Two-slot attire swap under Wrestlers > More."""
from PyQt6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QVBoxLayout

from koctool.model import wrestler_attire_swap as swap
from koctool.qt.pages import wrestler_data as data
from koctool.qt.widgets import button, label


class SwapAttiresDialog(QDialog):
    def __init__(self, page):
        super().__init__(page.window)
        self.page = page
        self.setWindowTitle('Swap attires')
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(label(page.display_name(), 'h2'))
        layout.addWidget(label('Exchange the complete attires: appearance, name, nickname, finisher, moves, '
                               'skills, parameters and COM logic.', wrap=True))
        self.first = QComboBox()
        self.second = QComboBox()
        self.first.setMinimumContentsLength(22)
        self.second.setMinimumContentsLength(22)
        for combo in (self.first, self.second):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        rows = page.model.attires(page.current[:2])
        for row in rows:
            slot = row.appearance.costume
            text = f'Attire {slot} · {data.display_name(page.records, row)}'
            self.first.addItem(text, slot); self.second.addItem(text, slot)
        selected = self.first.findData(page.row.appearance.costume)
        self.first.setCurrentIndex(max(0, selected))
        self.second.setCurrentIndex(next((i for i in range(self.second.count()) if i != self.first.currentIndex()), 0))
        form = QFormLayout()
        form.addRow('Swap', self.first); form.addRow('With', self.second)
        layout.addLayout(form)
        self.follow = QCheckBox('Keep matching Match Maker / Survival Road attires in the same order')
        self.follow.setChecked(True)
        layout.addWidget(self.follow)
        self.note = label('', 'muted', wrap=True)
        layout.addWidget(self.note)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(button('Cancel', clicked=self.reject))
        self.swap_button = button('Swap attires', 'repeat', variant='primary', clicked=self.accept)
        actions.addWidget(self.swap_button)
        layout.addLayout(actions)
        self.first.currentIndexChanged.connect(self.refresh)
        self.second.currentIndexChanged.connect(self.refresh)
        self.follow.toggled.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        first, second = self.first.currentData(), self.second.currentData()
        self.swap_button.setEnabled(first is not None and second is not None and first != second)
        if first is None or second is None: return
        available, missing = swap.mode_pairs(self.page.model.assets, self.page.row.appearance.roster, first, second)
        if not self.follow.isChecked():
            message = 'Swap the normal-roster entries. Mode-specific profile text keeps its current order.'
        else:
            titles = ', '.join(title for _, title in available)
            message = (f'Matching slots will also be swapped in: {titles}.' if titles else
                       'No matching mode attires have both selected slots.' if missing else
                       'This wrestler has no matching mode attires.')
            if missing:
                message += ' Modes with fewer attires keep their own profile text: ' + ', '.join(missing) + '.'
        self.note.setText(message)


def open_swap(page):
    def go():
        dialog = SwapAttiresDialog(page)
        if not dialog.exec(): return
        first, second, follow = dialog.first.currentData(), dialog.second.currentData(), dialog.follow.isChecked()
        number, identity = page.current[:2]
        def operation(fresh, context):
            changes, plan, target = swap.prepare(fresh.assets, number, identity, first, second, follow_modes=follow)
            edits, files = data.commit_text(fresh, changes, plan)
            return edits, files, target
        page.run_structural('Swapping attires…', operation,
                            f'Swapped attires {first} and {second}. Save the project and rebuild the ISO.')
    page.ensure_clean(go, 'swapping attires')
