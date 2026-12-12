"""Choose any existing KOC2 wrestler, including samples, as an attire source."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout,
                             QHeaderView, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from koctool.model.wrestler_borrow import CATEGORIES, prepare
from koctool.qt.pages import wrestler_data as data
from koctool.qt.pages.editor_base import project_token
from koctool.qt.pages.porter_common import hover, normal
from koctool.qt.widgets import SearchField, button, label


class FromWrestlerDialog(QDialog):
    def __init__(self, page):
        super().__init__(page.window)
        self.page = page
        self.setWindowTitle('From other wrestler')
        self.resize(880, 660)
        self.setMinimumSize(660, 550)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 18, 18, 18)
        outer.setSpacing(10)
        outer.addWidget(label(f'Copy into {page.display_name()} · attire {page.row.appearance.costume}', 'h2'))
        outer.addWidget(label('Choose a source wrestler and attire, then select the data to use. '
                              'Only your current destination attire is replaced.', wrap=True))
        filters = QHBoxLayout()
        self.search = SearchField('Search wrestlers, sample names, IDs or English tooltips')
        self.bank = QComboBox()
        self.bank.addItem('All wrestlers', None)
        self.bank.addItem('Samples', 'samples')
        self.bank.addItem('Default appearances', 'regular')
        self.bank.addItem('Match Maker', 'matchmaker')
        self.bank.addItem('Survival Road', 'survival')
        self.bank.addItem('Other stored copies', 'stored')
        filters.addWidget(self.search, 1)
        filters.addWidget(self.bank)
        outer.addLayout(filters)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Source wrestler / sample', 'Database', 'ID', 'Attires'])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, 210), (2, 64), (3, 65)):
            self.tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.tree.setColumnWidth(column, width)
        outer.addWidget(self.tree, 1)
        row = QHBoxLayout()
        row.addWidget(label('Source attire'))
        self.attire = QComboBox()
        self.attire.setMinimumContentsLength(18)
        self.attire.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row.addWidget(self.attire, 1)
        self.all_button = button('Select all', clicked=lambda: self.set_all(True))
        self.none_button = button('Clear', clicked=lambda: self.set_all(False))
        row.addWidget(self.all_button)
        row.addWidget(self.none_button)
        outer.addLayout(row)
        options = QGridLayout()
        self.categories = {}
        current = page.current_tab()
        default = {'Profile': 'profile', 'Appearance': 'appearance', 'Skills': 'skills',
                   'Parameters': 'parameters', 'Moves': 'moves', 'COM Logic': 'logic'}.get(
                       getattr(current, 'title', ''), 'profile')
        for i, (key, title) in enumerate(CATEGORIES):
            control = QCheckBox(title)
            control.setChecked(key == default)
            options.addWidget(control, i // 4, i % 4)
            self.categories[key] = control
            control.toggled.connect(self.refresh)
        self.categories['profile'].setToolTip('Biography, nationality, build and fighting/reversal styles. Promotion and weight class stay with the destination wrestler.')
        self.categories['moves'].setToolTip('Complete moveset, voice modifiers, finishing/signature assignments and finisher name.')
        self.categories['sounds'].setToolTip('Voice 1 / 2 and the four entrance audio selections. Reuses sounds already in this project.')
        self.categories['appearance'].setToolTip('Match and entrance appearance, stance, colours and accessories. Audio is a separate option.')
        outer.addLayout(options)
        self.summary = label('', 'muted', wrap=True)
        outer.addWidget(self.summary)
        outer.addWidget(label('Other attires, roster position, availability, promotion and weight class are kept. '
                              'This copies data already in your project; no new parts or sounds are added.', 'muted', wrap=True))
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(button('Cancel', clicked=self.reject))
        self.copy_button = button('Copy to this attire', 'copy', variant='primary', clicked=self.accept)
        actions.addWidget(self.copy_button)
        outer.addLayout(actions)

        self.groups = {}
        for r in page.model.records.rows:
            self.groups.setdefault(r.wrestler_key, []).append(r)
        for key, rows in self.groups.items():
            rows.sort(key=lambda r: (r.appearance.costume, r.name_offset))
            first = rows[0]
            name = data.display_name(page.model.records, first)
            sample = first.appearance.sample_name
            if sample and normal(sample) != normal(name):
                name = f'{sample} · {name}'
            item = QTreeWidgetItem([name, first.section, f'{key[1]:04X}', str(len(rows))])
            item.setData(0, Qt.ItemDataRole.UserRole, key)
            for c in range(4):
                item.setToolTip(c, hover(item.text(c)))
            item.setToolTip(0, hover(name) + '\n' + '\n'.join(hover(data.display_name(page.model.records, r)) for r in rows))
            self.tree.addTopLevelItem(item)
        self.tree.currentItemChanged.connect(self.source_changed)
        self.search.textChanged.connect(self.filter)
        self.bank.currentIndexChanged.connect(self.filter)
        self.attire.currentIndexChanged.connect(self.refresh)
        self.filter()

    def set_all(self, on):
        for control in self.categories.values():
            control.setChecked(on)

    def filter(self, *_):
        needle = normal(self.search.text())
        bank = self.bank.currentData()
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            number, _ = item.data(0, Qt.ItemDataRole.UserRole)
            group = ('samples' if number == 2006 else 'regular' if number == 2000 else
                     'matchmaker' if number == 2019 else 'survival' if number == 2020 else 'stored')
            haystack = ' '.join(item.text(c) + ' ' + item.toolTip(c) for c in range(4))
            item.setHidden(bool(bank and bank != group) or bool(needle and needle not in normal(haystack)))
        current = self.tree.currentItem()
        if current is None or current.isHidden():
            self.tree.setCurrentItem(next((self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())
                                           if not self.tree.topLevelItem(i).isHidden()), None))
        self.refresh()

    def source_changed(self, item, previous=None):
        self.attire.blockSignals(True)
        self.attire.clear()
        if item is not None:
            for row in self.groups[item.data(0, Qt.ItemDataRole.UserRole)]:
                self.attire.addItem(f'Attire {row.appearance.costume} · {data.display_name(self.page.model.records, row)}',
                                    self.page.model.identity(row))
        self.attire.blockSignals(False)
        self.refresh()

    def selected_categories(self):
        return frozenset(key for key, control in self.categories.items() if control.isChecked())

    def refresh(self, *_):
        if not hasattr(self, 'copy_button'):
            return
        item = self.tree.currentItem()
        identity = self.attire.currentData()
        same = identity is not None and tuple(identity) == tuple(self.page.current)
        self.copy_button.setEnabled(item is not None and not item.isHidden() and identity is not None
                                    and bool(self.selected_categories()) and not same)
        if same:
            text = 'Choose a different wrestler or source attire.'
        elif identity is None or item is None or item.isHidden():
            text = 'Choose a source wrestler.'
        else:
            text = (f'{item.text(0)} · attire {identity[2]} → destination attire {self.page.row.appearance.costume}. '
                    f'{len(self.selected_categories())} data section(s) selected.')
        self.summary.setText(text)


def open_from_wrestler(page):
    def go():
        if page.model is None or not page.model.modern or page.row.appearance.file != 2000:
            return
        token = project_token(page.session)
        target = tuple(page.current)
        dialog = FromWrestlerDialog(page)
        accepted = dialog.exec()
        source, categories = dialog.attire.currentData(), dialog.selected_categories()
        dialog.deleteLater()
        if not accepted:
            return
        if project_token(page.session) != token or tuple(page.current) != target:
            page.window.error('Copy wrestler data', 'The destination changed. Please reopen From other wrestler.'); return
        def operation(fresh, context):
            context.check()
            old, destination = fresh.row(source), fresh.row(target)
            if old is None or destination is None:
                raise ValueError('A selected wrestler no longer exists. Please reopen the picker.')
            changes, plan = prepare(fresh.records, old, destination, categories)
            edits, files = data.commit_text(fresh, changes, plan)
            return edits, files, target[:3]
        page.run_structural('Copying wrestler data…', operation,
                            f'Copied selected data into attire {target[2]}. Save the project and rebuild the ISO.')
    page.ensure_clean(go, 'copying data from another wrestler')
