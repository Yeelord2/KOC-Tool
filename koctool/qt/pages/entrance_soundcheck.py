"""Audition a KOC II attire's entrance assignments from the current project."""
from dataclasses import dataclass

import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                             QSlider, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from koctool.codecs.audio_preview import decode_stream
from koctool.model.afs_import import current_entries
from koctool.model import pre_entrance_calls as pre
from koctool.model.wrestler_audio import (ANNOUNCEMENT_BANKS, ENTRANCE_BASES, RING_ANNOUNCER_NAMES,
                                          announcement_index, read_archive_entries)
from koctool.qt.audio import PCMPlayer
from koctool.qt.tasks import run_task


@dataclass(frozen=True)
class Cue:
    title: str
    name: str
    index: int | None
    note: str


def entrance_cues(values, names, entries, companions, announcer):
    from koctool.model.announcement_variants import links, playback_index
    variants = links(entries)
    limit, _ = ANNOUNCEMENT_BANKS[pre.II]
    cues = []
    for title, category in (('Introductory speech', 21), ('Short name call', None),
                            ('Entrance theme', 22), ('Entrance commentary', 23), ('Ring announcement', 24)):
        key = f'entrance.{category or 24}'
        code = values.get(key, 65535)
        name = names.get(key, {}).get(code, f'Unknown ID {code:04X}')
        index = None
        note = ''
        if category is None:
            if announcer in (1, 2):
                note = 'No short call for this announcer'
            elif code == 65535:
                index = 0x16B5 if announcer == 0 else 0x1D83
                name = 'Default short call'
            elif 0 <= code < limit:
                index = (pre.BASES[pre.II][1] if announcer == 0 else 0x1D4A) + code
            elif announcer == 0:
                index = companions.get(code)
                if index is None:
                    note = 'Missing linked short call'
            else:
                note = 'No custom Okita short call'
        elif category == 21 and announcer != 0:
            # KOC II EE 229454 checks the announcer before looking up the speech.
            note = 'Tanaka-only speech'
        elif code == 65535:
            note = 'Unassigned'
        elif code not in names.get(key, {}):
            note = 'ID missing from project catalogue'
        elif category == 24:
            if code >= pre.FIRST_CUSTOM:
                takes = variants.get(code)
                index = playback_index(code, announcer, takes)
                if not takes:
                    note = 'Shared custom recording'
                elif announcer == 3 and announcer not in takes:
                    note = 'Original Wrestler (Okita fallback)'
                elif index is None:
                    note = 'No source take for this announcer'
            elif 0 <= code < limit:
                index = announcement_index(pre.II, code, announcer)
            else:
                note = 'Unknown ring call ID'
        else:
            index = ENTRANCE_BASES[category] + code
        if index is not None and not (0 <= index < len(entries) and entries[index].block_size):
            note = f'Missing archive entry {index:04X}'
            index = None
        cues.append(Cue(title, name if code != 65535 or index is not None else '—', index, note))
    return cues


class EntranceSoundcheck(QDialog):
    def __init__(self, page):
        super().__init__(page.window)
        self.setWindowTitle('Entrance soundcheck')
        self.resize(820, 350)
        self.path = page.model.iso
        self.edits = dict(page.model.edits)
        self.files = dict(page.model.files)
        self.values = dict(page.work.details)
        self.names = {f.key: dict(f.options) for f in page.work.fields if f.key in
                      ('entrance.21', 'entrance.22', 'entrance.23', 'entrance.24')}
        self.entries = None
        self.companions = {}
        self.cues = []
        self.task = self.player = None
        self.version = 0
        self.playing_row = None
        self.sequence = False
        self.closed = False
        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        layout.addLayout(header)
        header.addWidget(QLabel(f'{page.display_name()} · Attire {page.row.appearance.costume}'), 1)
        header.addWidget(QLabel('Ring announcer'))
        self.speaker = QComboBox()
        self.speaker.addItems(RING_ANNOUNCER_NAMES)
        header.addWidget(self.speaker)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setHeaderLabels(['Entrance cue', 'Assigned sound', 'AFS ID (hex)', 'Recording'])
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for col in (0, 2, 3):
            self.table.header().setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(self.table, 1)
        self.status = QLabel('Reading the project audio archive…')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.play_one = QPushButton('Play selected')
        self.play_one.clicked.connect(self.selected)
        self.play_all = QPushButton('Play entrance')
        self.play_all.setToolTip('Audition cues in sequence. In-game timing and overlaps depend on the match.')
        self.play_all.clicked.connect(lambda: self.advance(0))
        self.skip = QPushButton('Next cue')
        self.skip.clicked.connect(lambda: self.advance(self.playing_row + 1))
        self.stop_button = QPushButton('Stop')
        self.stop_button.clicked.connect(self.stop)
        for button in (self.play_one, self.play_all, self.skip, self.stop_button):
            button.setAutoDefault(False)
            bar.addWidget(button)
        bar.addStretch()
        bar.addWidget(QLabel('Volume'))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setMaximumWidth(95)
        self.volume.valueChanged.connect(self.set_volume)
        bar.addWidget(self.volume)
        close = QPushButton('Close')
        close.clicked.connect(self.reject)
        bar.addWidget(close)
        self.timer = QTimer(self)
        self.timer.setInterval(60)
        self.timer.timeout.connect(self.poll)
        self.table.currentItemChanged.connect(self.buttons)
        self.table.itemDoubleClicked.connect(lambda *_: self.selected())
        self.speaker.currentIndexChanged.connect(self.populate)
        self.buttons()
        self.metadata = run_task(self.read_entries, done=self.ready, failed=self.load_failed)

    def read_entries(self, context):
        entries = current_entries(self.path, pre.AFS, self.edits, self.files)
        return entries, pre.links(entries, self.edits.get(pre.AFS))

    def ready(self, result):
        if not self.closed:
            self.entries, self.companions = result
            self.populate()

    def load_failed(self, error):
        if not self.closed:
            self.status.setText(f'Cannot read the project audio archive: {error}')

    def populate(self):
        self.stop()
        if self.entries is None:
            return
        self.cues = entrance_cues(self.values, self.names, self.entries, self.companions, self.speaker.currentIndex())
        self.table.clear()
        for cue in self.cues:
            index = cue.index
            filename = self.entries[index].filename if index is not None else ''
            item = QTreeWidgetItem([cue.title, cue.name, f'{index:04X}' if index is not None else '—',
                                    cue.note or filename or 'Available'])
            if filename:
                item.setToolTip(3, filename)
            self.table.addTopLevelItem(item)
        self.table.setCurrentItem(self.table.topLevelItem(0))
        self.status.setText('Select a cue or play the entrance in sequence.')
        self.buttons()

    def buttons(self):
        row = self.table.indexOfTopLevelItem(self.table.currentItem())
        self.play_one.setEnabled(0 <= row < len(self.cues) and self.cues[row].index is not None)
        self.play_all.setEnabled(any(c.index is not None for c in self.cues))
        self.stop_button.setEnabled(self.playing_row is not None)
        self.skip.setEnabled(self.sequence and self.playing_row is not None)

    def selected(self):
        row = self.table.indexOfTopLevelItem(self.table.currentItem())
        if 0 <= row < len(self.cues) and self.cues[row].index is not None:
            self.play(row, sequence=False)

    def advance(self, start):
        row = next((i for i in range(start, len(self.cues)) if self.cues[i].index is not None), None)
        if row is None:
            self.stop()
            self.status.setText('Entrance soundcheck finished.')
        else:
            self.play(row, sequence=True)

    def play(self, row, *, sequence):
        self.stop()
        version = self.version
        self.sequence, self.playing_row = sequence, row
        item = self.table.topLevelItem(row)
        self.table.setCurrentItem(item)
        cue = self.cues[row]
        self.status.setText(f'Loading {cue.title.lower()}…')
        self.buttons()

        def decode(context):
            data, = read_archive_entries(self.path, 'KC2FIRE.AFS', (cue.index,), self.edits, self.files)
            result = decode_stream(data, context.cancelled)
            context.check()
            if result is None or not np.any(result[0]):
                raise ValueError('Silent recording')
            return result

        def start(result):
            if self.closed or version != self.version:
                return
            self.player = PCMPlayer(*result)
            self.set_volume(self.volume.value())
            try:
                self.player.play()
            except Exception as exc:
                self.stop()
                self.status.setText(f'Audio output error: {exc}')
                return
            self.status.setText(f'Playing {cue.title.lower()} · {cue.name}')
            self.timer.start()

        def failed(exc):
            if self.closed or version != self.version:
                return
            item.setText(3, str(exc))
            if sequence:
                self.advance(row + 1)
            else:
                self.stop()
                self.status.setText(f'{cue.title}: {exc}')

        self.task = run_task(decode, done=start, failed=failed)

    def set_volume(self, value):
        if self.player:
            self.player.volume = value / 100

    def poll(self):
        if self.player and not self.player.playing:
            if self.sequence:
                self.advance(self.playing_row + 1)
            else:
                self.stop()

    def stop(self):
        self.version += 1
        self.timer.stop()
        if self.task:
            self.task.cancel()
            self.task = None
        if self.player:
            self.player.stop()
            self.player = None
        self.playing_row = None
        self.sequence = False
        self.status.setText('Stopped.')
        self.buttons()

    def done(self, result):
        self.closed = True
        self.metadata.cancel()
        self.stop()
        super().done(result)


def open_soundcheck(page):
    if page.modern and page.work is not None:
        from koctool.qt.pages.wrestler_forms import sound_player
        sound_player(page).stop()
        EntranceSoundcheck(page).exec()
