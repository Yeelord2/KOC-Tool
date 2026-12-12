"""Changes & Build: everything the build will write, browsed like the Files page.

The page is the Files page over what the project changed: the changed files of the disc in the tree, the
changed entries of the archive chosen in the table, and the same preview beside them (so a changed texture,
model or sound is seen as the build will write it). Over them, the output ISO with Save and Build.
Everything the Files page does with a file or an entry (replace, reset, hex, extract, open in a viewer) works
here too.
"""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QAbstractItemView

from koctool.qt.pages.files import FilesPage
from koctool.qt.widgets import Card, EmptyState, button, hbox, label


class ChangesPage(FilesPage):
    title = 'Changes & Build'

    def __init__(self, window):
        super().__init__(window)
        outer = self.layout()
        outer.setSpacing(12)
        build = Card(padding=16, spacing=8)
        self.output = label('', selectable=True)
        self.summary = label('', 'muted')
        build.body.addLayout(hbox(label('OUTPUT ISO', 'section'), 'stretch',
                                  button('Project health check', 'check', clicked=self.window.check_project_health)))
        build.body.addWidget(self.output)
        build.body.addWidget(self.summary)
        build.body.addLayout(hbox(
            button('Change output…', 'settings', clicked=self.settings),
            button('Open folder', 'external', variant='ghost', clicked=self.open_folder),
            'stretch',
            button('Save project', 'save', clicked=lambda: self.window.save_project()),
            button('Build ISO', 'hammer', variant='primary', clicked=self.window.build_iso)))
        outer.insertWidget(0, build)
        self.empty = EmptyState('check', 'Nothing to Build Yet',
                                'Changes you apply in any editor or in Files appear here. Building writes them into a '
                                'new ISO; the source disc is left untouched.')
        outer.addWidget(self.empty, 1)
        self.empty.hide()
        # The Files page's parts, for the changed files only.
        self.tree_title.setText('PENDING FILES')
        self.tree.setHeaderLabels(['Name', 'Change'])
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.revert_button = button('Revert selected', 'undo', variant='ghost', clicked=self.revert,
                                    tooltip='Restore the disc\'s own contents of the files selected in this list '
                                            '(a single entry of an archive: right-click it in the table)')
        self.tree_head.addWidget(self.revert_button)
        self.tree_search.setPlaceholderText('Filter changed files')
        self.proxy.changed_only = True
        self.entry_search.setPlaceholderText('Search the changed entries by ID, name, type or comment')
        self.placeholder.set_text('Choose a Changed File', 'Select a file on the left: an archive lists the entries '
                                                           'the project changed in it, with a preview of each.')

    # --------------------------------------------------------------- the tree
    def _changed_keys(self):
        s = self.session
        return {key.strip('/').casefold() for key in set(s.replaced_files) | set(s.archive_edits)}

    def _listed(self, directory, path):
        """Only the changed files, and the folders that hold one."""
        changed = self._changed_keys()
        kept = []
        for child in directory.children:
            key = f'{path}/{child.name}'.strip('/').casefold()
            if child.is_directory:
                if any(other.startswith(key + '/') for other in changed):
                    kept.append(child)
            elif key in changed:
                kept.append(child)
        return kept

    def populate_tree(self):
        super().populate_tree()
        self.tree.expandAll()
        notes = {path.strip('/').casefold(): (kind, detail) for path, kind, detail in self.session.pending_changes()}
        for key, item in getattr(self, '_items', {}).items():
            found = notes.get(key.strip('/'))
            if found is None:
                continue
            kind, detail = found
            item.setText(1, detail.replace(' replaced', '').replace(' (in memory)', '') if kind != 'Replaced file'
                         else 'Replaced')
            item.setToolTip(0, f'{kind}: {detail}')
            item.setToolTip(1, f'{kind}: {detail}')
        if getattr(self, '_items', None):
            self._fit_tree()

    def _files(self):
        """The tree's file items, in its order."""
        return [item for item in getattr(self, '_items', {}).values()
                if not item.data(0, Qt.ItemDataRole.UserRole)[1].is_directory]

    def _rebuild(self):
        """List the changed files anew, keeping the file shown where it is still changed."""
        selected = [item.data(0, Qt.ItemDataRole.UserRole)[0] for item in self.tree.selectedItems()]
        self.tree.blockSignals(True)
        try:
            self.populate_tree()
            kept = [self._items[path.casefold()] for path in selected if path.casefold() in getattr(self, '_items', {})]
            for item in kept:
                item.setSelected(True)
            if kept:
                self.tree.setCurrentItem(kept[0])
        finally:
            self.tree.blockSignals(False)
        self.stale = False
        shown = self.selected_iso
        if shown is not None and shown.strip('/').casefold() not in self._changed_keys():
            self._show_nothing()                # the file shown is no longer changed
        if not self.tree.selectedItems():
            files = self._files()
            if files:
                self.tree.setCurrentItem(files[0])          # (shows it)

    def _show_nothing(self):
        """No file is shown (the one that was is the disc's own again)."""
        if self._load_task is not None:
            self._load_task.cancel()
        self.state, self.selected_iso = None, None
        self.model.reset([], {})
        self.preview.clear()
        self.middle.setCurrentWidget(self.placeholder)

    def _summary(self):
        s = self.session
        rows = s.pending_changes()
        self.output.setText(s.output_iso_path or '—')
        dirty = ' Project has unsaved changes.' if s.has_unsaved_changes else ''
        self.summary.setText(f'{len(rows)} file(s) will be written.{dirty}')
        self.splitter.setVisible(bool(rows))
        self.empty.setVisible(not rows)
        self.revert_button.setEnabled(bool(rows))
        return rows

    def _archive_opened(self, state):
        if state.key.strip('/').casefold() not in self._changed_keys():
            self._show_nothing()                # its last changed entry was reset, or the file reverted meanwhile
            self._rebuild()
        elif not self.selected_entries() and self.proxy.rowCount():
            self.table.selectRow(0)             # the first changed entry, previewed

    # --------------------------------------------------------------- lifecycle
    def on_show(self, **kwargs):
        if not self.session.is_open:
            return
        self._summary()
        if self.stale or not getattr(self, '_items', None):
            self._rebuild()
        if kwargs.get('path'):
            self.select_path(kwargs['path'], entry=kwargs.get('entry'))

    def on_project_closed(self):
        super().on_project_closed()
        self._items = {}

    def on_assets_changed(self, source):
        self._motion_source = None
        self.stale = True
        if not self.isVisible():
            return
        self._summary()
        self._rebuild()
        if source is not self and self.state is not None:
            from koctool.qt.pages.files import _token
            if _token(self.session, self.state.key) != self.state.token:
                self.open_archive(self.state.key, keep_selection=True)

    # ----------------------------------------------------------------- actions
    def revert(self):
        keys = [item.data(0, Qt.ItemDataRole.UserRole)[0] for item in self.tree.selectedItems()
                if not item.data(0, Qt.ItemDataRole.UserRole)[1].is_directory]
        keys = [key for key in keys if self._changed(key)]
        if not keys:
            self.window.toast('Select the files to revert in the list. To reset a single entry of an archive, '
                              'right-click it in the table.', 'info')
            return
        names = '\n'.join(keys[:8]) + ('\n…' if len(keys) > 8 else '')
        if self.window.ask('Revert Changes', f'Restore the original disc contents for:\n{names}\n\n'
                           'Edits staged by editors in these files are discarded.', ('Revert', 'Cancel'), 1) != 0:
            return
        s = self.session
        for key in keys:
            s.replaced_files.pop(key, None)
            s.archive_edits.pop(key, None)
        s._mark_unsaved()
        s.notify_assets_changed(None)
        self.window.toast(f'Reverted {len(keys)} file(s).', 'success')
        if self.isVisible():
            self.on_show()

    def settings(self):
        from koctool.qt.dialogs import ProjectSettingsDialog
        if ProjectSettingsDialog(self.window).exec():
            self.on_show()

    def open_folder(self):
        path = self.session.output_iso_path
        if path:
            folder = Path(path).parent
            if folder.exists():
                self.window.reveal(folder)
