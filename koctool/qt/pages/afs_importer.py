"""Browse an external AFS and queue sound or whole-archive replacements."""
from collections import Counter
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QComboBox, QFileDialog, QHBoxLayout, QListWidget, QTabWidget, QVBoxLayout, QWidget

from koctool.model import afs_import
from koctool.model.porter_sounds import SOUND_CATEGORIES
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.porter_common import Browser, CategoryList, ElidedLabel, Row, hover, stacked, three_columns
from koctool.qt.pages.porter_sounds import SoundPane
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, button, label


class AfsImporterPage(EditorPage):
    unsupported_text = 'The AFS importer currently targets King of Colosseum II.'

    def __init__(self, window):
        self.operations = []
        self.pack = None
        self._jobs = {}
        self._file_request = None
        self._source_audio = self._target_audio = None
        super().__init__(window)

    def build(self, body):
        outer = QVBoxLayout(body)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(10)
        top = QHBoxLayout()
        self.open_button = button('Open AFS…', 'folder-open', clicked=self.open_source)
        top.addWidget(self.open_button)
        self.path_label = ElidedLabel('Choose an external AFS archive.')
        top.addWidget(self.path_label, 1)
        outer.addLayout(top)

        self.modes = QTabWidget()
        self.categories = CategoryList()
        self.categories.chosen.connect(self.choose_source_category)
        self.categories.set_items(afs_import.SOURCE_CATEGORIES, current='theme')

        self.source_list = Browser('SOURCE SOUNDS', 'Search source sounds', ids=True)
        self.source_list.current_changed.connect(self.schedule_source_preview)
        self.source_pane = SoundPane('SOURCE AFS')
        self.source_announcer = self.source_pane.announcer
        self.source_list.extra.addWidget(self.source_announcer)
        self.source_announcer.addItem('All announcers', None)
        for index, (name, _) in enumerate(afs_import.RING_ANNOUNCERS):
            self.source_announcer.addItem(name, index)
        self.source_announcer.currentIndexChanged.connect(self.fill_source)
        self.target_pane = SoundPane('TARGET · CURRENT SLOT')
        self.announcer = self.target_pane.announcer
        for index, (name, _) in enumerate(afs_import.RING_ANNOUNCERS):
            self.announcer.addItem(name, index)
        self.announcer.currentIndexChanged.connect(self.fill_slots)

        self.target_list = Browser('TARGET SLOTS', 'Search target slots', ids=True)
        self.target_list.current_changed.connect(self.schedule_target_preview)
        self.category = QComboBox()
        self.category.setAccessibleName('Target sound category')
        for key, title in SOUND_CATEGORIES:
            self.category.addItem(title, key)
        self.category.currentIndexChanged.connect(self.fill_slots)
        self.target_list.extra.addWidget(self.category)

        port = Card(padding=10, spacing=6)
        self.queue_button = button('Queue selected sound', 'arrow-right', variant='primary', clicked=self.queue_sound,
                                   tooltip='Replace the selected slot’s audio and keep its catalogue name.')
        port.add(self.queue_button)
        self.sound_queue = QListWidget()
        self.sound_queue.setMinimumHeight(54)
        self.sound_queue.setMaximumHeight(82)
        self.remove_sound = button('Remove selected', clicked=self.remove_operation)
        right = QWidget()
        target_layout = QVBoxLayout(right)
        target_layout.setContentsMargins(0, 0, 0, 0)
        target_layout.setSpacing(8)
        self.import_file_button = button('Import Audio File…', 'folder-open', clicked=self.import_audio_file,
            tooltip='Queue an MP3, WAV or ADX file for the selected target. MP3 and WAV are converted to ADX '
                    'for AFS slots. Short wrestler voices use their native sound-bank format.')
        target_layout.addWidget(self.import_file_button)
        target_layout.addWidget(self.target_list, 1)
        target_layout.addWidget(port)
        target_layout.addWidget(label('QUEUED IMPORTS', 'section'))
        target_layout.addWidget(self.sound_queue)
        target_layout.addWidget(self.remove_sound)
        split = three_columns(self.source_list, stacked(self.source_pane, self.target_pane), right,
                              sizes=(285, 570, 320), lead=self.categories)
        self.modes.addTab(split, 'Individual sounds')

        whole = QWidget()
        whole_layout = QVBoxLayout(whole)
        whole_layout.setSpacing(10)
        whole_layout.addWidget(label('Replace a game AFS with the opened archive.', wrap=True))
        self.archive = QComboBox()
        self.archive.currentIndexChanged.connect(self.check_whole)
        whole_layout.addWidget(self.archive)
        self.whole_note = label('Open an AFS to check compatibility.', wrap=True)
        whole_layout.addWidget(self.whole_note)
        self.whole_button = button('Queue whole archive replacement', clicked=self.queue_whole)
        whole_layout.addWidget(self.whole_button)
        whole_layout.addWidget(label('QUEUED IMPORTS', 'section'))
        self.whole_queue = QListWidget()
        self.whole_queue.setMaximumHeight(125)
        whole_layout.addWidget(self.whole_queue)
        self.remove_whole = button('Remove selected', clicked=self.remove_operation)
        whole_layout.addWidget(self.remove_whole)
        whole_layout.addStretch(1)
        self.modes.addTab(whole, 'Whole archive')
        for view in (self.sound_queue, self.whole_queue):
            view.currentRowChanged.connect(self.refresh_buttons)
        self.modes.currentChanged.connect(self.mode_changed)
        outer.addWidget(self.modes, 1)

        self.source_timer = QTimer(self, singleShot=True, interval=90)
        self.source_timer.timeout.connect(self.load_source_audio)
        self.target_timer = QTimer(self, singleShot=True, interval=90)
        self.target_timer.timeout.connect(self.load_target_audio)
        self.source_transport = self.source_pane.transport
        self.target_transport = self.target_pane.transport

    def load(self, context):
        return afs_import.open_target(context)

    def populate(self, model):
        if self.pack is not None:
            reference = model.native_archives.get(afs_import.KOC2_AFS, ())
            sounds = afs_import.match_source_sounds(self.pack.entries, reference, model.source_sounds)
            self.pack = replace(self.pack, sounds=sounds)
            self.configure_source_categories(self.categories.current_key())
        self.fill_slots()
        selected = self.archive.currentData()
        self.archive.blockSignals(True)
        self.archive.clear()
        for key, entries in model.archives.items():
            self.archive.addItem(f'{Path(key).name} · {len(entries):,} entries', key)
        if selected is not None:
            self.archive.setCurrentIndex(max(0, self.archive.findData(selected)))
        self.archive.blockSignals(False)
        self.check_whole()
        self.refresh_queue()

    def pending(self):
        return tuple(self.operations)

    def discard(self):
        self._file_request = None
        job = self._jobs.get('file')
        if job is not None:
            job.cancel()
        self.operations.clear()
        if hasattr(self, 'sound_queue'):
            self.refresh_queue()

    def stage(self, model, drafts):
        return afs_import.stage(model, drafts)

    def _commit(self, edits, files):
        # Use one memory transaction for updates and deletions. Beginning twice
        # around a deletion would mistake our own earlier Apply for a conflict.
        session = self.session
        keys = set(edits) | set(files)
        for key in keys: self.memory.begin(key)
        for key, value in edits.items():
            if value is None: session.archive_edits.pop(key, None)
            else: session.archive_edits[key] = value
        session.replaced_files.update(files)
        for key in keys: self.memory.changed(key)
        self.memory.accept()
        self._applied_here = self._applied_here or bool(keys)
        self.discard()
        self.stale = True
        session.notify_assets_changed(self)
        self.reload(force=True)

    def active_queue(self):
        return self.sound_queue if self.modes.currentIndex() == 0 else self.whole_queue

    def refresh_buttons(self, *_):
        super().refresh_buttons()
        if not hasattr(self, 'whole_queue'):
            return
        importing = self._file_request is not None
        ready = self.model is not None and not self.busy and not importing
        self.import_file_button.setText('Preparing audio…' if importing else 'Import Audio File…')
        self.import_file_button.setEnabled(ready and self.target_list.current_key() is not None)
        if importing:
            self.apply_button.setEnabled(False)
        self.open_button.setEnabled(not self.busy)
        self.queue_button.setEnabled(ready and self.source_index() is not None and
                                     self.target_list.current_key() is not None and
                                     self._source_audio is not None and (self._target_audio is not None or
                                     self.category.currentData() == 'precall'))
        self.remove_sound.setEnabled(ready and self.sound_queue.currentRow() >= 0)
        self.remove_whole.setEnabled(ready and self.whole_queue.currentRow() >= 0)
        self.whole_button.setEnabled(ready and self.pack is not None and
                                     bool(self.archive.currentData()) and not getattr(self, '_whole_problem', ''))

    def source_index(self):
        return self.source_list.current_key()

    def open_source(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open AFS archive', self.pack.path if self.pack else '',
                                             'AFS archives (*.afs);;All files (*.*)')
        if not path:
            return
        model = self.model
        reference = model.native_archives.get(afs_import.KOC2_AFS, ()) if model else ()
        sounds = model.source_sounds if model else {}
        self._run('open', lambda context: afs_import.open_pack(path, reference=reference, sounds=sounds),
                  self.source_opened)

    def source_opened(self, pack):
        self.pack = pack
        self.path_label.setText(f'{Path(pack.path).name} · {len(pack.entries):,} entries', str(pack.path))
        self.source_list.clear()
        self.source_list.search.clear()
        self.source_announcer.blockSignals(True)
        self.source_announcer.setCurrentIndex(0)
        self.source_announcer.blockSignals(False)
        self.configure_source_categories('theme')
        self.check_whole()

    def configure_source_categories(self, preferred):
        counts = Counter(sound.category for sound in self.pack.sounds.values())
        counts['other'] += len(self.pack.entries) - len(self.pack.sounds)
        counts['all'] = len(self.pack.entries)
        items = [(key, title) for key, title in afs_import.SOURCE_CATEGORIES
                 if counts[key] and (key != 'other' or self.pack.sounds)]
        items.append(('all', 'All entries'))
        keys = {key for key, _ in items}
        category = preferred if preferred in keys else items[0][0]
        self.categories.set_items(items, current=category)
        self.categories.set_counts(counts)
        self.choose_source_category(category)

    def choose_source_category(self, category):
        self.source_announcer.setVisible(category in ('announcement', 'promotion'))
        target_category = self.category.findData(category)
        if target_category >= 0:
            self.category.setCurrentIndex(target_category)
        self.fill_source()

    def fill_source(self, *_):
        if self.pack is None:
            return
        category = self.categories.current_key()
        announcer = self.source_announcer.currentData() if category in ('announcement', 'promotion') else None
        rows = []
        for index, entry in enumerate(self.pack.entries):
            sound = self.pack.sounds.get(index)
            if category != 'all' and category != (sound.category if sound else 'other'):
                continue
            if announcer is not None and (sound is None or sound.announcer != announcer):
                continue
            filename = self.pack.label(index)
            title = sound.title if sound else filename
            parts = [title]
            if sound and sound.original != title:
                parts.append(sound.original)
            if sound and sound.announcer is not None:
                parts.append(afs_import.RING_ANNOUNCERS[sound.announcer][0])
            parts.extend((filename, f'Entry {index:,} ({index})'))
            rows.append(Row(index, title, ident=f'{index:04X}', tooltip='\n'.join(dict.fromkeys(parts)),
                            muted=not entry.block_size))
        self.source_list.set_rows(rows, emit=False)
        self.schedule_source_preview()

    def fill_slots(self, *_):
        category = self.category.currentData()
        self.announcer.setVisible(category == 'announcement')
        slots = self.model.slots[category] if self.model is not None else ()
        if category == 'announcement' and self.announcer.currentData() != 0:
            limit = afs_import.ANNOUNCEMENT_BANKS['SLPM_656.02'][0]
        else:
            limit = 65535
        rows = [Row(i, row['name'] or '(unnamed)', ident=f'{row["code"]:04X}',
                    tooltip=hover(row['name'])) for i, row in enumerate(slots) if row['code'] < limit]
        self.target_list.set_rows(rows, emit=False)
        self.schedule_target_preview()

    def schedule_source_preview(self, *_):
        self.source_timer.stop()
        job = self._jobs.get('source')
        if job is not None:
            job.cancel()
        self._source_audio = None
        self.source_transport.unload()
        row = self.source_list.current_row()
        self.source_pane.name.setText(row.text if row else '', row.tooltip if row else '')
        self.source_pane.note.setText('')
        self.refresh_buttons()
        if row and not row.muted and self.modes.currentIndex() == 0:
            self.source_timer.start()

    def schedule_target_preview(self, *_):
        self.target_timer.stop()
        job = self._jobs.get('target')
        if job is not None:
            job.cancel()
        self._target_preview_request = None
        self._target_audio = None
        self.target_transport.unload()
        row = self.target_list.current_row()
        self.target_pane.name.setText(row.text if row else '', row.tooltip if row else '')
        self.target_pane.note.setText('')
        self.refresh_buttons()
        if row and self.model is not None and self.modes.currentIndex() == 0:
            self.target_timer.start()

    def mode_changed(self, _index):
        self.schedule_source_preview()
        self.schedule_target_preview()

    def _run(self, key, work, done, failed=None):
        old = self._jobs.get(key)
        if old is not None: old.cancel()
        from concurrent.futures import CancelledError
        def failure(exc):
            if not isinstance(exc, CancelledError):
                (failed or (lambda error: self.window.error('AFS importer', str(error))))(exc)
        self._jobs[key] = run_task(work, done=done, failed=failure)

    def load_source_audio(self):
        self._source_audio = None
        self.source_transport.unload()
        pack, index = self.pack, self.source_index()
        self.source_pane.note.setText('')
        self.refresh_buttons()
        if pack is None or index is None: return
        def done(result):
            if self.pack is not pack or self.source_index() != index or result is None: return
            self._source_audio = result
            self.source_transport.load(*result)
            self.refresh_buttons()
        def failed(exc):
            if self.pack is pack and self.source_index() == index:
                self.source_pane.note.setText(str(exc)); self.refresh_buttons()
        self._run('source', lambda context: afs_import.decode_entry(pack, index, context.cancelled), done, failed)

    def load_target_audio(self):
        request = object()
        self._target_preview_request = request
        self._target_audio = None
        self.target_transport.unload()
        self.target_pane.note.setText('')
        self.refresh_buttons()
        model, category, index = self.model, self.category.currentData(), self.target_list.current_key()
        if model is None or index is None: return
        row = model.slots[category][index]
        announcer = self.announcer.currentData() if category == 'announcement' else 0
        def done(result):
            if self.model is not model or self._target_preview_request is not request or result is None:
                return
            self._target_audio = result
            self.target_transport.load(*result)
            self.refresh_buttons()
        def failed(exc):
            if self.model is model and self._target_preview_request is request:
                self.target_pane.note.setText(str(exc)); self.refresh_buttons()
        self._run('target', lambda context: afs_import.preview_target(model, row, announcer, context.cancelled),
                  done, failed)

    def check_whole(self):
        self._whole_problem = 'Open an AFS to check compatibility.'
        key = self.archive.currentData()
        if self.model is not None and self.pack is not None and key in self.model.archives:
            try: self._whole_problem = afs_import.whole_problem(self.pack, self.model.required_entries(key))
            except (ValueError, OSError) as exc: self._whole_problem = str(exc)
            if not self._whole_problem:
                self.whole_note.setText(f'{len(self.pack.entries):,} source entries. All occupied destination slots '
                                         'are present. Confirm that this archive uses the correct sound order.')
            else: self.whole_note.setText(self._whole_problem)
        else: self.whole_note.setText(self._whole_problem)
        self.refresh_buttons()

    def queue_sound(self):
        if not self.queue_button.isEnabled(): return
        category = self.category.currentData()
        announcer = self.announcer.currentData() if category == 'announcement' else 0
        operation = afs_import.SoundImport(self.pack, self.source_index(), category, self.target_list.current_key(), announcer)
        self.add_sound_operation(operation)

    def add_sound_operation(self, operation):
        self.operations = [old for old in self.operations if not isinstance(old, afs_import.SoundImport) or
                           (old.category, old.destination, old.announcer) !=
                           (operation.category, operation.destination, operation.announcer)]
        self.operations.append(operation)
        self.refresh_queue()

    def import_audio_file(self):
        if not self.import_file_button.isEnabled():
            return
        model = self.model
        category, destination = self.category.currentData(), self.target_list.current_key()
        announcer = self.announcer.currentData() if category == 'announcement' else 0
        row = model.slots[category][destination]
        path, _ = QFileDialog.getOpenFileName(self, f'Import audio for {row["name"]}', '',
            'Audio files (*.mp3 *.wav *.adx);;MP3 audio (*.mp3);;WAV audio (*.wav);;ADX audio (*.adx)')
        if not path:
            return
        request = object()
        self._file_request = request
        self.refresh_buttons()

        def done(pack):
            if self._file_request is not request or self.model is not model:
                return
            self.add_sound_operation(afs_import.SoundImport(pack, 0, category, destination, announcer))
            self.window.toast(f'{Path(path).name} queued for {row["name"]}. {pack.conversion}.', 'success')

        def failed(exc):
            from concurrent.futures import CancelledError
            if self._file_request is request and not isinstance(exc, CancelledError):
                self.window.error('Import audio file', str(exc))

        def finished():
            if self._file_request is request:
                self._file_request = None
                self.refresh_buttons()

        self._jobs['file'] = run_task(
            lambda context: afs_import.open_audio_file(path, model, row, announcer, context.cancelled),
            done=done, failed=failed, finished=finished)

    def queue_whole(self):
        if not self.whole_button.isEnabled(): return
        key = self.archive.currentData()
        count = len(getattr(self.session.archive_edits.get(key), 'replacements', {}))
        detail = (f' This replaces {count:,} individual edits already staged inside it.' if count else '')
        if self.operations: detail += ' The current importer queue will be replaced too.'
        if self.window.ask('Replace whole AFS', f'Queue {Path(self.pack.path).name} as the complete replacement '
                           f'for {Path(key).name}?{detail}\n\nThe source archive must use this game’s sound-slot order.',
                           ('Queue replacement', 'Cancel'), 1) != 0: return
        self.operations = [afs_import.WholeImport(self.pack, key)]
        self.refresh_queue()

    def remove_operation(self):
        index = self.active_queue().currentRow()
        if 0 <= index < len(self.operations):
            self.operations.pop(index); self.refresh_queue()

    def refresh_queue(self):
        self.sound_queue.clear()
        self.whole_queue.clear()
        for operation in self.operations:
            if isinstance(operation, afs_import.WholeImport):
                text = f'Whole archive: {Path(operation.pack.path).name} → {Path(operation.destination).name}'
            else:
                target = (self.model.slots[operation.category][operation.destination]['name'] if self.model is not None
                          else f'slot {operation.destination}')
                if operation.category == 'precall':
                    target += ' · Pre-entrance name call'
                if operation.category == 'announcement':
                    target += f' · {afs_import.RING_ANNOUNCERS[operation.announcer][0]}'
                name = operation.pack.title(operation.index) or operation.pack.label(operation.index)
                if isinstance(operation.pack, afs_import.AudioFilePack):
                    text = f'{name} → {target} · {operation.pack.conversion}'
                else:
                    text = f'{Path(operation.pack.path).name} / {name} → {target}'
            self.sound_queue.addItem(text)
            self.whole_queue.addItem(text)
        if self.operations:
            self.sound_queue.setCurrentRow(len(self.operations) - 1)
            self.whole_queue.setCurrentRow(len(self.operations) - 1)
        self.changed()

    def on_hide(self):
        self.source_transport.stop(); self.target_transport.stop()

    def shutdown(self):
        self.source_timer.stop()
        self.target_timer.stop()
        for job in self._jobs.values():
            if job is not None: job.cancel()
        self.source_transport.unload(); self.target_transport.unload()
        super().shutdown()
