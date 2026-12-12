"""Review exact audio duplicates and choose a shared wrestler sound slot."""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QPlainTextEdit,
                             QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from koctool.model.roster_audio import ROLES, duplicate_groups, relink_many
from koctool.model.wrestler_records import II_BANKS
from koctool.qt.pages import wrestler_data
from koctool.qt.project_health import snapshot_token
from koctool.qt.widgets import SearchField, button, label


class DuplicateAudioDialog(QDialog):
    def __init__(self, window, groups):
        super().__init__(window)
        self.groups = groups
        self.keepers = [group.slots[0][0] for group in groups]
        self.setWindowTitle('Duplicate wrestler audio')
        outer = QVBoxLayout(self)
        outer.addWidget(label('Duplicate wrestler audio', 'h2'))
        outer.addWidget(label('Choose the recording slot to keep using. Relinking updates wrestler assignments '
                              'and keeps the source audio slots in the catalogue. Check multiple groups to apply them together.', 'muted', wrap=True))
        self.search = SearchField('Search sound names, slot IDs or wrestlers')
        outer.addWidget(self.search)
        self.tree = QTreeWidget()
        self.tree.setRootIsDecorated(False)
        self.tree.setHeaderLabels(['Type', 'Recording', 'Slots', 'Assignments', 'To relink'])
        header = self.tree.header()
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for i in (0, 2, 3, 4):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
        for group in groups:
            name = group.slots[0][1] or f'{group.slots[0][0]:04X}'
            count = sum(a.code != group.slots[0][0] for a in group.assignments)
            item = QTreeWidgetItem([ROLES[group.role], name, str(len(group.slots)), str(len(group.assignments)), str(count)])
            if group.assignments:
                item.setCheckState(0, Qt.CheckState.Unchecked)
            self.tree.addTopLevelItem(item)
        if not groups:
            self.tree.addTopLevelItem(QTreeWidgetItem(['', 'No identical recordings found']))
        self.detail = QPlainTextEdit(readOnly=True)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setSizes([460, 440])
        outer.addWidget(split, 1)
        footer = QHBoxLayout()
        footer.addWidget(label('Use slot'))
        self.keep = QComboBox()
        self.keep.setMinimumContentsLength(14)
        self.keep.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        footer.addWidget(self.keep, 1)
        footer.addWidget(button('Close', clicked=self.reject))
        self.apply = button('Relink assignments', variant='primary', clicked=self.accept)
        footer.addWidget(self.apply)
        outer.addLayout(footer)
        self.tree.currentItemChanged.connect(self.group_changed)
        self.keep.currentIndexChanged.connect(self.show_assignments)
        self.tree.itemChanged.connect(self.update_action)
        self.search.textChanged.connect(self.filter_groups)
        area = window.screen().availableGeometry()
        self.resize(min(1000, area.width() - 50), min(620, area.height() - 70))
        self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def group(self):
        index = self.tree.indexOfTopLevelItem(self.tree.currentItem())
        return self.groups[index] if 0 <= index < len(self.groups) else None

    def group_changed(self, *_):
        group = self.group()
        self.keep.blockSignals(True)
        self.keep.clear()
        if group:
            for code, name in group.slots:
                self.keep.addItem(f'{code:04X} · {name}', code)
            index = self.tree.indexOfTopLevelItem(self.tree.currentItem())
            self.keep.setCurrentIndex(self.keep.findData(self.keepers[index]))
        self.keep.blockSignals(False)
        self.show_assignments()

    def choices(self):
        selected = [i for i in range(len(self.groups))
                    if self.tree.topLevelItem(i).checkState(0) == Qt.CheckState.Checked]
        if not selected and self.group():
            selected = [self.tree.indexOfTopLevelItem(self.tree.currentItem())]
        return [(self.groups[i], self.keepers[i]) for i in selected
                if any(a.code != self.keepers[i] for a in self.groups[i].assignments)]

    def update_action(self, *_):
        choices = self.choices()
        count = sum(a.code != keep for group, keep in choices for a in group.assignments)
        noun = 'assignment' if count == 1 else 'assignments'
        self.apply.setText(f'Relink {count} {noun}' if count else 'Relink assignments')
        self.apply.setEnabled(bool(choices))

    def show_assignments(self, *_):
        group = self.group()
        keep = self.keep.currentData()
        affected = [assignment for assignment in group.assignments if assignment.code != keep] if group else []
        if group and keep is not None:
            item = self.tree.currentItem()
            self.keepers[self.tree.indexOfTopLevelItem(item)] = keep
            item.setText(4, str(len(affected)))
        self.update_action()
        self.keep.setEnabled(group is not None)
        if group is None:
            self.detail.clear()
            return
        if affected:
            heading = f'{len(affected)} of {len(group.assignments)} assignments will move to {keep:04X}.'
        elif group.assignments:
            heading = f'All {len(group.assignments)} assignments already use {keep:04X}.'
        else:
            heading = 'These slots have no wrestler assignments.'
        lines = [heading, '']
        lines.extend(f'{a.name} · {a.roster:04X} · attire {a.attire} · {II_BANKS[a.file][0]} · {a.field.label} · '
                     f'{a.code:04X}' + (' → ' + f'{keep:04X}' if a.code != keep else '')
                     for a in group.assignments)
        self.detail.setPlainText('\n'.join(lines))

    def filter_groups(self, query):
        from unicodedata import normalize
        needle = normalize('NFKC', query).casefold().strip()
        for i, group in enumerate(self.groups):
            words = [ROLES[group.role], *(f'{code:04X} {name}' for code, name in group.slots),
                     *(a.name for a in group.assignments)]
            self.tree.topLevelItem(i).setHidden(needle not in normalize('NFKC', ' '.join(words)).casefold())
        item = self.tree.currentItem()
        if item is None or item.isHidden():
            self.tree.setCurrentItem(next((self.tree.topLevelItem(i) for i in range(len(self.groups))
                                           if not self.tree.topLevelItem(i).isHidden()), None))


def open_duplicates(page):
    def scan():
        if page.model is None or not page.model.modern:
            return
        window, session = page.window, page.session
        token = snapshot_token(session)
        path, edits, files = session.current_iso_path, dict(session.archive_edits), dict(session.replaced_files)

        def current():
            if token == snapshot_token(session):
                return True
            window.toast('The project changed. Scan for duplicates again.', 'warning')
            return False

        def work(context):
            from koctool.iso.inventory_reader import IsoImage
            from koctool.model.edit_text import EditText
            with IsoImage(path) as iso:
                text = EditText.open(iso, edits, files)
            return duplicate_groups(text, path, edits, files, context=context)

        def review(groups):
            if not current():
                return
            dialog = DuplicateAudioDialog(window, groups)
            if not dialog.exec() or not current():
                return
            choices = dialog.choices()
            if not choices:
                return

            snapshot = page.snapshot_session()
            identity = page.current

            def apply(context):
                model = page.load(snapshot.bind(context))
                payloads = relink_many(model.assets.text, choices)
                context.check()
                if not payloads:
                    raise ValueError('No wrestler assignments need relinking.')
                changes = model.records.stage(payloads, repair_edit_base=False)
                return wrestler_data.commit_text(model, *changes)

            def staged(result):
                if current():
                    page.pending_select = identity
                    page._commit(*result)
                    count = sum(a.code != keep for group, keep in choices for a in group.assignments)
                    window.toast(f'Relinked {count} wrestler assignment(s). Save the project to keep them.', 'success')

            window.run_busy('Relinking Wrestler Audio', apply, staged)

        window.run_busy('Finding Duplicate Wrestler Audio', work,
                        lambda groups: QTimer.singleShot(0, lambda: review(groups)),
                        message='Comparing recordings in the current project…', cancellable=True)

    page.window.flush_async(scan)
