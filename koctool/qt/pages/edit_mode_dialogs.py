"""Focused Edit Mode tasks: add records and sounds, created-wrestler slots, imports and variations."""
import copy
from pathlib import Path
from threading import Event

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QSpinBox, QSplitter, QToolButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)

from koctool.model import text_width
from koctool.qt.pages.catalogue_text import ByteCounter, WidthLineEdit, WidthToggle
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, button, label


def _dialog_frame(dialog, title, subtitle=''):
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(22, 18, 22, 16)
    layout.setSpacing(10)
    layout.addWidget(label(title, 'h2'))
    if subtitle:
        layout.addWidget(label(subtitle, 'muted', wrap=True))
    return layout


def _actions(layout, primary, on_primary, on_cancel, *, extra=()):
    row = QHBoxLayout()
    for widget in extra:
        row.addWidget(widget)
    row.addStretch(1)
    ok = button(primary, 'check', variant='primary', clicked=on_primary)
    ok.setDefault(True)
    row.addWidget(ok)
    row.addWidget(button('Cancel', clicked=on_cancel))
    layout.addLayout(row)
    return ok


class NameField(QWidget):
    """Name input with the page's Full ／ Half toggle and a byte counter."""

    def __init__(self, page, value, capacity):
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.edit = WidthLineEdit(page.widths)
        self.edit.setText(text_width.convert(value, page.widths.width))
        self.counter = ByteCounter()
        self.counter.update_value(self.edit.text(), text_width.Limit(capacity))
        self.edit.textChanged.connect(lambda text: self.counter.update_value(text))
        row.addWidget(self.edit, 1)
        row.addWidget(WidthToggle(page.widths))
        row.addWidget(self.counter)

    def text(self):
        return self.edit.text()


# ================================================================== add part
class AddPartDialog(QDialog):
    def __init__(self, page, cat, index):
        super().__init__(page.window)
        self.page = page
        c = page.catalogue
        row = c.assets.category(cat)[index]
        self.setWindowTitle('Add Part Record')
        layout = _dialog_frame(self, 'Add Part Record', f"Based on {row['source'] & 0xFFFF:04X} · {row['name']}")
        modern = c.modern
        self.name = NameField(page, 'New ' + row['name'], 255 if modern else 31)
        layout.addWidget(label('New name'))
        layout.addWidget(self.name)
        shape = (row['link_index'] if modern else row['model']) if cat == 17 else None
        belt = modern and cat == 19        # Red/Green category 19 is an entrance sound, not a belt.
        capable = cat in (0, 15, *range(6, 15), 17) or belt
        fixed_shape = cat == 17 and shape in (0, 2)
        no_design = belt and row['source'] == 0
        self.private = QCheckBox('Create a separate texture set')
        self.private.setChecked(capable and not fixed_shape and not no_design)
        if cat in (0, 15):
            self.private.setText('Create separate head models and textures')
            self.private.setChecked(True)
            self.private.setEnabled(False)
        elif not capable or fixed_shape or no_design:
            self.private.setEnabled(False)
        layout.addWidget(self.private)
        self.open_import = QCheckBox('Open the KOC importer after adding')
        self.open_import.setChecked(cat in (0, 15))
        layout.addWidget(self.open_import)
        if cat in (0, 15):
            text = 'Adds matching Match and Entrance records, with all twelve fitted models. Import replaces only the new head.'
        elif belt:
            text = ('Select a belt design rather than None to create a separate texture set.' if no_design else
                    'Reuses the selected belt’s fitted models. A separate texture set gives the new belt its own editable '
                    'design; leave it unchecked to share the existing textures. New belt sets use IDs 0020–0040.')
        elif not self.private.isEnabled():
            text = ('This category currently supports new records using an existing texture set. Separate texture '
                    'allocation is not available for this selection.')
        else:
            text = ('Uses the existing body models. A separate texture set gives this part its own editable textures. '
                    'Without a separate set, it shares the selected part’s assets.')
        layout.addWidget(label(text, 'muted', wrap=True))
        layout.addWidget(label('The record is added to the project immediately (any unapplied edits are applied first). '
                               'Delete record removes an added record again.', 'faint', wrap=True))
        self.error = label('', 'error', wrap=True)
        layout.addWidget(self.error)
        _actions(layout, 'Add record', self.commit, self.reject)
        self.resize(560, self.sizeHint().height())
        self.values = None

    def commit(self):
        name = self.name.text()
        if not name.strip() or any(c in name for c in '\0\r\n'):
            self.error.setText('Enter a non-empty, single-line name.')
            return
        size, bad = text_width.byte_length(name)
        limit = 255 if self.page.catalogue.modern else 31
        if bad or size > limit:
            self.error.setText(f'Shift-JIS has no character for {" ".join(bad)}.' if bad else
                               f'Names allow {limit} Shift-JIS bytes; this one needs {size}.')
            return
        self.values = dict(name=name, private=self.private.isChecked(), open_import=self.open_import.isChecked())
        self.accept()


def add_part_work(assets, catalogue, cat, index, name, private):
    """Worker: append a catalogue record (and optional private assets). → (edits, files, new_index)."""
    import struct
    from koctool.model.expanded_assets import allocate_set, annotate_heads
    from koctool.model.part_additions import clone_record
    from koctool.projects.file_replacement import FileReplacement
    from koctool.projects.project_replacements import ArchiveEdit
    a, c = assets, catalogue
    if private:
        candidate, source, changes, plan, exe = allocate_set(a, cat, index)
    else:
        candidate, source, changes, plan, exe = copy.copy(a), a.category(cat)[index]['source'], None, None, a.executable
    records = [(cat, clone_record(c, cat, index, source), name)]
    if cat in (0, 15):
        other = 15 if cat == 0 else 0
        match = next((i for i, r in enumerate(a.category(other)) if r['source'] == a.category(cat)[index]['source']), None)
        records.append((other, clone_record(c, other, match, source) if match is not None else records[0][1], name))
    if not c.modern and cat in (0, 15):
        linked = []
        for kind, raw, text in records:
            raw = bytearray(raw)
            struct.pack_into('<I', raw, 32, len(a.category(0)) if kind == 15 else 0xFFFFFFFF)
            linked.append((kind, bytes(raw), text))
        records = linked
    stager = c
    if exe != a.executable:
        # Stage the text against the executable allocate_set produced, so any
        # executable change from stage_many builds on (not replaces) it.
        stager = copy.copy(c)
        stager.assets = copy.copy(a)
        stager.assets.executable = exe
    text_changes, text_plan, text_exe = stager.stage_many({}, add_records=records)
    if text_exe is not None:
        exe = text_exe
    new_index = len(a.category(cat))
    # Validate that the new record previews before anything reaches the project.
    candidate.text = copy.copy(a.text)
    candidate.text.install(text_changes)
    annotate_heads(candidate)
    try:
        from koctool.model.part_preview import preview_selection
        from koctool.model.edit_mode import EditSelection
        if cat not in (1, 5, 16, 18) and cat < (21 if c.modern else 19):
            state = preview_selection(candidate, EditSelection(), cat, new_index)
            candidate.prepare(state)
    except (ValueError, IndexError, StopIteration):
        pass
    edits, files = {}, {}
    text = a.text
    edits[text.iso_key] = ArchiveEdit(text.document, text_changes, text.game, None, text.baseline)
    files[text.iso_key] = text_plan
    if changes is not None:
        edits[a.iso_key] = ArchiveEdit(a.document, changes, a.game, None, a.baseline)
        files[a.iso_key] = plan
    if exe != a.executable:
        files[a.executable_key] = FileReplacement(exe)
    return edits, files, new_index


# ================================================================= add sound
class AddSoundDialog(QDialog):
    def __init__(self, page, key, code, name):
        super().__init__(page.window)
        voice = key.startswith('profile.')
        self.setWindowTitle('Add Voice' if voice else 'Add Sound')
        layout = _dialog_frame(self, 'Add Voice' if voice else 'Add Sound', f'Based on {code:04X} · {name}')
        layout.addWidget(label('New name'))
        self.name = NameField(page, 'New ' + name, 43 if voice else 255)
        layout.addWidget(self.name)
        note = ('Adds a separate voice bank and a new choice shared by Voice 1 and Voice 2.' if voice else
                'Adds a separate audio file and a new catalogue entry.')
        layout.addWidget(label(note + ' Then use Import to replace the new sound with an audio file or a sound from '
                                      'another KOC disc.', 'muted', wrap=True))
        self.error = label('', 'error', wrap=True)
        layout.addWidget(self.error)
        _actions(layout, 'Add voice' if voice else 'Add sound', self.commit, self.reject)
        self.resize(540, self.sizeHint().height())
        self.value = None

    def commit(self):
        name = self.name.text()
        if not name.strip():
            self.error.setText('Enter a name.')
            return
        self.value = name
        self.accept()


# ====================================================== created-slot capacity
def _describe(value):
    """Render save_compatibility results of any shape as readable lines."""
    if value is None:
        return ''
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        lines = []
        for key, item in value.items():
            title = str(key).replace('_', ' ').capitalize()
            if isinstance(item, (int, float)) and ('byte' in str(key) or 'size' in str(key) or 'ram' in str(key).lower()):
                from koctool.qt.widgets import human_size
                item = human_size(item)
            lines.append(f'{title}: {item}')
        return '\n'.join(lines)
    if isinstance(value, (tuple, list)):
        return '\n'.join(_describe(v) for v in value)
    fields = getattr(value, '__dataclass_fields__', None)
    if fields:
        return _describe({name: getattr(value, name) for name in fields})
    return str(value)


def _fallback_estimate(profile, current, wanted):
    """Rough figures when save_compatibility is unavailable (per extra slot)."""
    extra = max(0, wanted - current)
    if profile == 'SLPM_656.02':
        per_slot = 64 + 0x8ED + 2       # descriptor + packed record + order entry
        save = extra * per_slot
        return (f'Save file (EditData.sav): about +{save / 1024:,.0f} KB for {extra} extra slot(s).\n'
                f'Game memory: about +{save * 3 / 1024:,.0f} KB (regular, Survival Road and working copies).')
    per_slot = 5880
    return (f'Save file (EditWrestler.sav) and runtime banks: about +{extra * per_slot / 1024:,.0f} KB for {extra} extra '
            'slot(s).')


class CapacityDialog(QDialog):
    def __init__(self, page):
        super().__init__(page.window)
        from koctool.model import created_wrestler_capacity as capacity
        self.page = page
        self.capacity = capacity
        assets = page.assets
        self.profile = assets.profile
        try:
            self.current = capacity.capacity(assets.executable)
        except ValueError as exc:
            self.current = None
            self.read_error = str(exc)
        self.save_name = 'EditData' if assets.profile == capacity.PROFILE else 'EditWrestler'
        self.setWindowTitle('Created-Wrestler Slots')
        layout = _dialog_frame(self, 'Created-Wrestler Slots')
        self.status = label('', 'muted', wrap=True)
        layout.addWidget(self.status)
        row = QHBoxLayout()
        row.addWidget(label('New capacity'))
        self.spin = QSpinBox()
        self.spin.setMinimumWidth(110)
        row.addWidget(self.spin)
        row.addStretch(1)
        layout.addLayout(row)
        estimate_card = Card(padding=12, spacing=6)
        estimate_card.body.addWidget(label('SAVE SIZE AND MEMORY', 'section'))
        self.estimate = label('', None, wrap=True)
        estimate_card.body.addWidget(self.estimate)
        layout.addWidget(estimate_card)
        self.warning = label('', 'warning', wrap=True)
        layout.addWidget(self.warning)
        layout.addWidget(label('Existing normal-roster wrestlers and created wrestlers keep their IDs and data. Slots can be '
                               f'increased up to {capacity.MAXIMUM}. Reducing the capacity is not supported, and an '
                               'expansion cannot be undone once applied.', 'faint', wrap=True))
        layout.addWidget(label(f'Convert an existing {self.save_name}.sav for use with the increased capacity. The '
                               'converter works with an extracted save file and writes a separate copy; it does not edit '
                               'a memory-card image.', 'faint', wrap=True))
        self.error = label('', 'error', wrap=True)
        layout.addWidget(self.error)
        self.convert_button = button(f'Convert {self.save_name}.sav…', 'repeat', variant='ghost', clicked=self.convert_save)
        self.apply_button = _actions(layout, 'Increase slots', self.commit, self.reject, extra=(self.convert_button,))
        self.spin.valueChanged.connect(lambda *_: self.update_estimate())
        self.result_value = None
        self.sync()
        self.resize(600, self.sizeHint().height())

    def sync(self):
        capacity = self.capacity
        if self.current is None:
            self.status.setText(f'The created-wrestler capacity could not be read: {self.read_error}')
            self.spin.setEnabled(False)
            self.apply_button.setEnabled(False)
            self.convert_button.setEnabled(False)
            return
        self.status.setText(f'Current capacity: {self.current} slots.')
        self.spin.setRange(min(self.current + 1, capacity.MAXIMUM), capacity.MAXIMUM)
        self.spin.setValue(min(capacity.MAXIMUM, max(self.current + 1, 128)))
        self.apply_button.setEnabled(self.current < capacity.MAXIMUM)
        self.convert_button.setEnabled(self.current > capacity.MINIMUM)
        self.update_estimate()

    def update_estimate(self):
        wanted = self.spin.value()
        text = warning = ''
        try:
            from koctool.model import save_compatibility
            try:
                estimate = save_compatibility.capacity_estimate(self.profile, wanted, self.page.assets)
                before = save_compatibility.capacity_estimate(self.profile, max(100, self.current or 100),
                                                              self.page.assets)
            except TypeError:
                estimate = save_compatibility.capacity_estimate(self.profile, wanted)
                before = None
            text = self._format_estimate(estimate, before, wanted)
            warning = _describe(save_compatibility.roster_change_warning(self.profile, 'expand'))
        except ImportError:
            text = _fallback_estimate(self.profile, self.current or 100, wanted)
            warning = (f'Existing {self.save_name}.sav files written by the unexpanded game no longer load directly: '
                       f'convert them with “Convert {self.save_name}.sav…” after building. Larger capacities use more '
                       'save space and memory; choose the smallest capacity you need.')
        except Exception as exc:
            text = f'Estimate unavailable: {exc}'
        self.estimate.setText(text or 'No estimate available.')
        self.warning.setText(warning)
        self.warning.setVisible(bool(warning))

    def _format_estimate(self, estimate, before, wanted):
        """Readable lines from save_compatibility.capacity_estimate (dict of byte counts)."""
        if not isinstance(estimate, dict):
            return _describe(estimate)
        from koctool.qt.widgets import human_size
        lines = []
        save = estimate.get('save_bytes')
        if save is not None:
            kb = estimate.get('save_kb', (save + 1023) // 1024)
            line = f'Memory-card save ({self.save_name}.sav): {kb:,} KB'
            if isinstance(before, dict) and before.get('save_kb') is not None and before['save_kb'] != kb:
                line += f'  (currently {before["save_kb"]:,} KB)'
            lines.append(line)
        if estimate.get('ram_bytes') is not None:
            lines.append(f'Game memory: +{human_size(estimate["ram_bytes"])} resident'
                         + (f', +{human_size(estimate["transient_bytes"])} while saving'
                            if estimate.get('transient_bytes') else ''))
        if estimate.get('elf_bytes'):
            lines.append(f'Executable: +{human_size(estimate["elf_bytes"])}')
        maximum = estimate.get('recommended_max')
        if maximum:
            lines.append(f'Recommended maximum: {maximum} slots' +
                         (f' — {wanted} exceeds it; test a full save/load and a four-wrestler match in an emulator.'
                          if wanted > maximum else '.'))
        extra = {k: v for k, v in estimate.items() if k not in ('save_bytes', 'save_kb', 'ram_bytes', 'transient_bytes',
                                                                'elf_bytes', 'recommended_max')}
        if extra:
            lines.append(_describe(extra))
        return '\n'.join(lines)

    def commit(self):
        n = self.spin.value()
        if not (self.current or 0) < n <= self.capacity.MAXIMUM:
            self.error.setText(f'Choose {self.current + 1} to {self.capacity.MAXIMUM} slots.')
            return
        if self.page.window.ask('Increase Created-Wrestler Slots',
                                f'Expand from {self.current} to {n} slots?\n\n{self.warning.text()}\n\n'
                                'This is staged in the project immediately and cannot be reduced later.',
                                ('Increase', 'Cancel'), 1) != 0:
            return
        self.result_value = n
        self.accept()

    def convert_save(self):
        name, _ = QFileDialog.getOpenFileName(self, f'Select Extracted {self.save_name}.sav', '',
                                              'KOC save (*.sav);;All files (*.*)')
        if not name:
            return
        try:
            original = Path(name).read_bytes()
            converted, previous = self.capacity.migrate_save(original, self.page.assets)
            if previous == self.current:
                self.error.setText('This save already matches the current capacity. No file was written.')
                return
            output, _ = QFileDialog.getSaveFileName(self, 'Save Converted Copy',
                                                    str(Path(name).with_name(f'{self.save_name}-{self.current}-slots.sav')),
                                                    'KOC save (*.sav)')
            if not output:
                return
            if Path(output).resolve() == Path(name).resolve():
                raise ValueError('Choose a separate output file so the original save is preserved.')
            Path(output).write_bytes(converted)
            self.error.setText('')
            self.page.window.toast(f'Converted {previous} to {self.current} slots: {Path(output).name}. '
                                   'Use the copy with the rebuilt game.', 'success')
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc))


# ============================================================== sound source
def _porter_frame(dialog, page, title):
    """An import window in the KOC Porter's frame: its insets, its page title, as large as the screen allows (up to
    Manage Part's 1840 × 1000). The layout is returned."""
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 14, 20, 16)
    layout.setSpacing(8)
    heading = QLabel(title)
    heading.setObjectName('PageTitle')
    layout.addWidget(heading)
    screen = (page.window.screen() or QApplication.primaryScreen()).availableGeometry()
    dialog.resize(max(1200, min(1840, screen.width() - 60)), max(800, min(1000, screen.height() - 40)))
    return layout


def _messenger(page):
    """``say(message, kind='error')`` for an import window: its messages pop up as toasts over it, problems red — no
    message line under its frames (the user, 2026-10-25: "make the import windows' messages toasts too", as Manage
    Part's: "Messages in this corner to appear as toasts. Red for messages that are issues")."""
    toast = getattr(page, 'toast', None) or getattr(page.window, 'toast', None)
    if toast is None:               # (opened over another window: the main window's toasts, shown over this one)
        from koctool.qt.widgets import ToastHost
        toast = next(w.toast for w in QApplication.topLevelWidgets() if isinstance(w, ToastHost))

    def say(message, kind='error'):
        if message:
            toast(message, kind)
    return say


def _route_bar(dialog, target_profile, target_name, target_tip, source_tip):
    """The Porter's source → target bar: SOURCE, the game (another disc of it on the folder button) → TARGET, what is
    imported into. ``dialog`` gives ``serials`` and ``paths`` and ``load(browse)``; it gets ``game`` and
    ``source_badge``."""
    from koctool.iso.inventory_reader import GAMES
    from koctool.projects import app_settings
    from koctool.qt.dialogs import game_colour
    from koctool.qt.pages.porter import PorterPage
    from koctool.qt.pages.wrestler_widgets import FRAME_PADDING
    from koctool.qt.widgets import IconBadge, set_icon
    bar = Card(padding=FRAME_PADDING, spacing=6)
    row = QHBoxLayout()
    row.setSpacing(12)
    dialog.source_badge = IconBadge('disc', None, 42)
    row.addWidget(dialog.source_badge)
    pick = QHBoxLayout()
    pick.setSpacing(6)
    pick.addWidget(label('SOURCE', 'section'))
    pick.addSpacing(2)
    dialog.game = QComboBox()
    dialog.game.setMinimumWidth(290)
    dialog.game.addItems([GAMES[s][1] for s in dialog.serials])
    dialog.game.setCurrentIndex(dialog.serials.index(app_settings.initial_import_source(target_profile, dialog.paths)))
    dialog.game.setToolTip(source_tip)
    dialog.game.activated.connect(lambda *_: dialog.load())
    pick.addWidget(dialog.game)
    browse = QToolButton()
    set_icon(browse, 'folder-open')
    browse.setToolTip('Choose another disc image of this game')
    browse.clicked.connect(lambda *_: dialog.load(True))
    pick.addWidget(browse)
    row.addLayout(pick)
    row.addWidget(IconBadge('arrow-right', None, 30), 0, Qt.AlignmentFlag.AlignVCenter)
    row.addWidget(IconBadge('disc', game_colour(target_profile), 42))
    target_box = QHBoxLayout()
    target_box.setSpacing(8)
    caption = label('TARGET', 'section')
    caption.setToolTip('What is imported into')
    target_box.addWidget(caption)
    name = label(target_name or '(unnamed)', 'h2')
    name.setToolTip(target_tip)
    target_box.addWidget(name)
    row.addLayout(target_box)
    row.addStretch(1)
    bar.body.addLayout(row)
    bar.setFixedHeight(PorterPage.header_height())
    return bar


class SoundSourceDialog(QDialog):
    """Copy a sound (optionally with its name) from any of the three discs — laid out as the KOC Porter's Sounds &
    Voices (the user, 2026-10-24: "Match the Sounds import window to the Porter layout too"): the source → target
    bar, the categories in the game's words, the source sounds (ID, name, search), the SOURCE and TARGET players one
    over the other, the sound imported into alone at the right over PORT (what to import and Import). ``ref``: the
    sound's name in the catalogue (None: it has none)."""

    def __init__(self, page, key, code, ref):
        super().__init__(page.window)
        from collections import OrderedDict
        from koctool.iso.inventory_reader import GAMES
        from koctool.projects import app_settings
        from koctool.qt.pages.porter_common import (GAME_SHORT, Browser, CategoryList, Row, column, game_category,
                                                     hover, stacked, three_columns)
        from koctool.qt.pages.porter_sounds import CATEGORIES, SoundPane
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
        self.page = page
        self.key, self.code = key, code
        self.GAMES, self.short = GAMES, GAME_SHORT
        self.setWindowTitle('Import Sound')
        profile = page.assets.profile
        self.paths = app_settings.load_default_isos()
        self.paths[profile] = self.paths.get(profile) or page.session.current_iso_path
        self.serials = tuple(GAMES)
        # The categories as the Porter's, in this game's words: the profile's voices, the entrance sounds (Edit Mode's
        # lists 21-24, Red / Green 19-22) — the sound's own chosen.
        first = 21 if page.catalogue.modern else 19
        order = ('speech', 'theme', 'call', 'announcement')
        if key.startswith('profile'):
            self.category = 'voices'
        else:
            offset = int(key.split('.')[1]) - first
            self.category = order[offset] if 0 <= offset < len(order) else 'theme'
        english = dict(CATEGORIES)
        target_name = page.catalogue.read(ref) if ref is not None else ''
        short = GAME_SHORT.get(profile, '')
        self.target_name = target_name
        layout = _porter_frame(self, page, 'Import Sound from a Disc')
        layout.addWidget(_route_bar(self, profile, target_name or f'Sound {code:04X}',
                                    hover(target_name, f'{english[self.category]} · Sound ID {code:04X}'),
                                    'The game to import from (its default disc: Settings)'))
        self.categories = CategoryList('CATEGORIES')
        self.categories.set_items([(k, *game_category(profile, 'voices' if k == 'voices' else
                                                      f'entrance.{first + order.index(k)}', text))
                                   for k, text in CATEGORIES], current=self.category)
        self.categories.chosen.connect(self.choose)
        self.list = Browser('SOURCE SOUNDS', 'Search source sounds', ids=True)
        self.list.current_changed.connect(lambda _: self._queue())
        self.source_pane = SoundPane('SOURCE')
        self.target_pane = SoundPane(f'TARGET · {short}'.upper() if short else 'TARGET')
        self.target_pane.caption.setToolTip('The sound imported into, as it is now')
        centre = stacked(self.source_pane, self.target_pane)
        # … the sound imported into alone at the right (as the parts' import window), over PORT
        self.targets = Browser(f'TARGET · {short}'.upper() if short else 'TARGET', ids=True)
        self.targets.search.hide()
        self.targets.set_rows([Row(0, target_name or '(unnamed)', ident=f'{code:04X}', tooltip=hover(target_name))],
                              select=0, emit=False)
        options = Card(padding=FRAME_PADDING, spacing=6)
        options.add(label('PORT', 'section'))
        self.audio_box = QCheckBox('Audio')
        self.audio_box.setChecked(True)
        self.audio_box.setEnabled(False)            # (always: Import replaces this sound's audio)
        self.audio_box.setToolTip('Convert the source sound for this sound’s container (VAG, ADX or sound bank) and '
                                  'replace its audio (always imported here)')
        self.name_box = QCheckBox('Name')
        self.name_box.setChecked(ref is not None)
        self.name_box.setEnabled(ref is not None)
        self.name_box.setToolTip('Copy the source sound’s name too' if ref is not None else
                                 'This sound has no name of its own')
        self.ref = ref
        self._name_wanted = ref is not None     # (the user's tick, kept while a name too long greys the box)
        self.name_box.toggled.connect(self._name_toggled)
        for box in (self.audio_box, self.name_box):
            options.add(box)
        self.import_button = button('Import Into This Sound', 'arrow-right', variant='primary',
                                    clicked=lambda _=False: self.commit(),
                                    tooltip='Replace this sound with the source sound (and its name, if ticked)')
        options.add(self.import_button)
        right = column(self.targets, options, spacing=FRAME_GAP)
        layout.addWidget(three_columns(self.list, centre, right, lead=self.categories), 1)
        self.say = _messenger(page)             # (no message line: problems pop up red over the window)
        self.hover = hover
        self.assets = self.source_catalogue = None
        self.rows = []
        self.result = None
        self.generation = 0
        self.cancelled = Event()
        self.target_cancelled = Event()
        self.cache = OrderedDict()
        self.result_value = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self.preview)
        self.import_button.setEnabled(False)
        self._show_target()
        QTimer.singleShot(0, self.load)

    def _show_target(self):
        """The TARGET player: the sound as the project has it now."""
        page, key, code = self.page, self.key, self.code
        details, iso = page.catalogue.details, page.session.current_iso_path
        edits, files = dict(page.session.archive_edits), dict(page.session.replaced_files)
        pane, cancelled = self.target_pane, self.target_cancelled
        pane.name.setText(self.target_name or f'Sound {code:04X}', self.hover(self.target_name))
        if code == 65535:
            pane.note.setText('No sound assigned to this entry.')
            return

        def work(context):
            from koctool.model.wrestler_audio import prepare_audio
            return prepare_audio(details, key, code, iso, edits, files, cancelled)

        def done(result):
            if cancelled.is_set():
                return
            if result is None:
                pane.note.setText('No audio for this entry.')
            else:
                pane.transport.load(result[0], result[1])

        def failed(exc):
            if not cancelled.is_set():
                pane.note.setText(str(exc))
        run_task(work, done=done, failed=failed)

    # ------------------------------------------------------------- source
    def load(self, browse=False):
        from koctool.projects import app_settings
        serial = self.serials[self.game.currentIndex()]
        path = self.paths.get(serial)
        if browse or not path:
            path, _ = QFileDialog.getOpenFileName(self, self.GAMES[serial][1], '', 'ISO images (*.iso)')
        if not path:
            return
        self.generation += 1
        generation = self.generation
        self.assets = self.source_catalogue = None
        self.rows = []
        self.list.clear('Loading…')             # (in the list's own heading while the disc is read)
        self._queue()
        from koctool.qt.dialogs import game_colour
        self.source_badge.set_icon('disc', game_colour(serial))
        short = self.short.get(serial, '')
        self.list.title.setText(f'SOURCE SOUNDS · {short}'.upper() if short else 'SOURCE SOUNDS')
        self.source_pane.caption.setText(f'SOURCE · {short}'.upper() if short else 'SOURCE')

        def work(context):
            from koctool.model.edit_mode_assets import EditModeAssets
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            checked = app_settings.validate_iso(path, serial)
            source = EditModeAssets.open(checked, include_presets=False, progress=context.progress)
            return checked, source, EditTextCatalogue(source)

        def done(value):
            if generation != self.generation:
                return
            from koctool.model.porter_sounds import sound_rows
            from koctool.qt.pages.porter_sounds import CATEGORIES
            self.path, self.assets, self.source_catalogue = value
            self.paths[serial] = self.path
            counts = {}
            for key, _ in CATEGORIES:
                try:
                    counts[key] = len(sound_rows(self.source_catalogue, key))
                except (ValueError, KeyError):
                    counts[key] = 0
            self.categories.set_counts(counts)
            self.populate(first=True)
            if not self.rows:
                self.say('This game has no sounds in this category.')

        def failed(exc):
            if generation == self.generation:
                self.list.clear()
                self.say(str(exc))
        run_task(work, done=done, failed=failed)

    def choose(self, category):
        if category is None or category == self.category:
            return
        self.category = category
        self.populate(first=True)

    def populate(self, first=False):
        """The category's source sounds as the Porter lists them: Sound ID, name, the search filtering both."""
        if self.source_catalogue is None:
            return
        from koctool.model.porter_sounds import sound_rows
        from koctool.qt.pages.porter_common import KEEP
        from koctool.qt.pages.porter_sounds import rows_for
        try:
            self.rows = sound_rows(self.source_catalogue, self.category)
        except (ValueError, KeyError) as exc:
            self.rows = []
            self.list.clear()
            self.say(str(exc))
            self._queue()
            return
        self.list.set_rows(rows_for(self.rows), select=None if first else KEEP, emit=False)
        self._queue()

    def _current(self):
        index = self.list.current_key()
        return self.rows[index] if index is not None and index < len(self.rows) else None

    def _queue(self):
        self.result = None
        self.source_pane.transport.unload()
        self.update_buttons()
        self._timer.start()

    def preview(self):
        """The SOURCE player: the chosen sound decoded (the last few kept)."""
        row, pane = self._current(), self.source_pane
        pane.name.setText(row['name'] if row else '', self.hover(row['name']) if row else '')
        pane.note.setText('')
        self._fit_name(row)
        if row is None or row['code'] == 65535:
            pane.note.setText('No sound assigned to this entry.' if row else '')
            return
        self.cancelled.set()
        self.cancelled = cancelled = Event()
        self.generation += 1
        generation = self.generation
        details, path = self.source_catalogue.details, self.path
        key = (path, row['key'], row['code'])
        if key in self.cache:
            self.cache.move_to_end(key)
            self._loaded(self.cache[key])
            return

        def work(context):
            from koctool.model.wrestler_audio import prepare_audio
            return prepare_audio(details, row['key'], row['code'], path, {}, {}, cancelled)

        def done(result):
            if generation != self.generation:
                return
            if result is not None:
                self.cache[key] = result
                while len(self.cache) > 8:
                    self.cache.popitem(last=False)
            self._loaded(result)

        def failed(exc):
            if generation == self.generation:
                pane.note.setText(str(exc))
        run_task(work, done=done, failed=failed)

    def _loaded(self, result):
        if result is None:
            self.source_pane.note.setText('No audio for this entry.')
        else:
            self.result = result
            self.source_pane.transport.load(result[0], result[1])
        self.update_buttons()

    def _name_toggled(self, checked):
        if self.name_box.isEnabled():
            self._name_wanted = checked

    def _fit_name(self, row):
        """Name offered only when the source sound's name fits this sound's name field (Red / Green entrance names
        hold 31 Shift-JIS bytes: KOC II's longer ones would refuse the whole import); else greyed, why on its hover —
        the audio still imports."""
        if self.ref is None:
            return
        problem = ''
        if row is not None and row['code'] != 65535:
            from koctool.model import text_width
            name = text_width.convert(row['name'], self.page.widths.width)
            problem = text_width.validate(self.page.catalogue, self.ref, name)
        box = self.name_box
        if problem:
            box.setEnabled(False)
            box.setChecked(False)
            box.setToolTip(f'This name does not fit here: {problem} The audio still imports; rename the sound after.')
        else:
            box.setEnabled(True)
            box.setChecked(self._name_wanted)
            box.setToolTip('Copy the source sound’s name too')

    def update_buttons(self):
        row = self._current()
        self.import_button.setEnabled(self.result is not None and row is not None and row['code'] != 65535)

    # ------------------------------------------------------------- import
    def commit(self):
        row = self._current()
        if self.result is None or row is None:
            return
        pcm, rate = self.result[0], self.result[1]
        name = row['name'] if self.name_box.isEnabled() and self.name_box.isChecked() else None
        self.result_value = (lambda: (pcm, rate), self.path, name)
        self.accept()

    def done(self, code):
        self.cancelled.set()
        self.target_cancelled.set()
        self.generation += 1                    # (a decode still running is dropped)
        for pane in (self.source_pane, self.target_pane):
            pane.transport.unload()
        super().done(code)


# ================================================================ variations
class VariationsDialog(QDialog):
    """Review every fitted model of a part and stage replacement models/textures together."""

    def __init__(self, page, assets, result):
        super().__init__(page.window)
        from koctool.model.part_variations import variations
        from koctool.model.wrestler_import import snapshot
        from koctool.qt.pages.edit_mode_preview import PartPreview
        self.page, self.assets, self.result = page, assets, result
        self.candidate = snapshot(assets)
        self.pending = {}
        # (the game's Body Shape / Body Type / Body Size names, as Manage Part's: the user, 2026-10-24, "Yes, do the
        # same in Edit Mode and Porter tab")
        self.rows = variations(assets, result, named=True)
        self.setWindowTitle('Import Models and Textures')
        layout = _dialog_frame(self, 'Model Variations', 'Choose a variation to preview and replace it. Changes are kept '
                                                         'together when you press Apply.')
        split = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 8, 0)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Model Variation', 'Replacement'])
        self.tree.setRootIsDecorated(False)
        from koctool.model.part_variations import variation_hover
        for number, text, state in self.rows:
            QTreeWidgetItem(self.tree, [text, 'Original']).setToolTip(0, variation_hover(text, number, state, assets))
        from PyQt6.QtWidgets import QHeaderView
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setStretchLastSection(False)
        self.tree.currentItemChanged.connect(lambda *_: self.select())
        column.addWidget(self.tree, 1)
        self.buttons = []
        for text, icon, command in (('Replace model…', 'upload', self.replace_model),
                                    ('Export model…', 'download', self.export_model),
                                    ('Reset variation', 'undo', self.reset_model)):
            widget = button(text, icon, clicked=command)
            column.addWidget(widget)
            self.buttons.append(widget)
        column.addWidget(label('OBJ / FBX: edit an exported KOC template, preserving its model parts, vertices and '
                               'materials.', 'faint', wrap=True))
        split.addWidget(left)
        self.previews = {}
        for side in ('Original', 'Replacement'):
            holder = QWidget()
            box = QVBoxLayout(holder)
            box.setContentsMargins(4, 0, 4, 0)
            box.addWidget(label(side.upper(), 'section'))
            preview = PartPreview(layers=False, textures=True, compact=True)
            box.addWidget(preview, 1)
            self.previews[side] = preview
            if side == 'Replacement':
                row = QHBoxLayout()
                self.picture = QComboBox()
                row.addWidget(self.picture, 1)
                for text, icon, command in (('Import texture…', 'upload', self.replace_texture),
                                            ('Export PNG…', 'download', self.export_texture)):
                    widget = button(text, icon, clicked=command)
                    row.addWidget(widget)
                    self.buttons.append(widget)
                box.addLayout(row)
                cat = result['state'].active
                if self.assets.profile == 'SLPM_656.02' and (cat == 0 or 6 <= cat <= 17):
                    title = 'Generate head palette…' if cat in (0, 15) else 'Generate clothing palette…'
                    generate = button(title, 'image', clicked=self.generate_palette)
                    box.addWidget(generate)
                    self.buttons.append(generate)
            split.addWidget(holder)
        split.setSizes([380, 450, 450])
        layout.addWidget(split, 1)
        self.status = label('', 'faint', wrap=True)
        layout.addWidget(self.status)
        self.apply_button = _actions(layout, 'Apply', self.apply, self.reject)
        self.apply_button.setEnabled(False)
        self.cancelled = Event()
        self.serial = 0
        self.busy = False
        self.cards = []
        self.resize(1320, 820)
        if self.rows:
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def current(self):
        item = self.tree.currentItem()
        return self.rows[self.tree.indexOfTopLevelItem(item)] if item else None

    def set_busy(self, busy, message=''):
        self.busy = busy
        for widget in self.buttons:
            widget.setEnabled(not busy)
        self.apply_button.setEnabled(bool(self.pending) and not busy)
        if message:
            self.status.setText(message)

    def select(self):
        row = self.current()
        if row is None:
            return
        self.cancelled.set()
        self.cancelled = cancelled = Event()
        self.serial += 1
        serial = self.serial
        self.set_busy(True, 'Preparing previews…')
        candidate = self.candidate

        def work(context):
            return self.assets.prepare(row[2], cancelled), candidate.prepare(row[2], cancelled)

        def done(results):
            if serial != self.serial:
                return
            self.set_busy(False)
            for side, result in zip(('Original', 'Replacement'), results):
                if result is not None:
                    slots = result.get('part_slots')
                    if slots is not None and not result.get('prop_preview'):
                        result = dict(result, cards=[c for c in result['cards'] if c.get('slot') in slots])
                    self.previews[side].show_result(result, False)
                    if side == 'Replacement':
                        self.cards = result['cards']
            self.picture.clear()
            from koctool.qt.pages.edit_mode_preview import file_captions
            self.picture.addItems(file_captions(self.cards))       # (as the previews' TEXTURES strips name them)
            body = ' Body models are shared by parts using the same body shape.' if self.result['state'].active in range(6, 15) else ''
            self.status.setText(f'{len(self.rows)} model variations. {len(self.pending)} replacement files staged.{body}')

        def failed(exc):
            if serial == self.serial:
                self.set_busy(False, str(exc))
        run_task(work, done=done, failed=failed)


    def generate_palette(self):
        index = self.picture.currentIndex()
        if self.busy or not 0 <= index < len(self.cards):
            return
        from koctool.qt.pages.texture_generator_dialog import choose_texture
        card = self.cards[index]
        assets, state = self.candidate, self.current()[2]
        value = choose_texture(self, assets, state, card)
        if value:
            raw, name = value
            self.stage(card['file_id'], name, card['picture'], generated=raw)

    def stage(self, number, path, picture=None, *, generated=None):
        from koctool.model.wrestler_import import snapshot
        candidate = snapshot(self.candidate)
        self.set_busy(True, 'Converting and checking the replacement…')

        def done(value):
            changes, _ = value
            candidate.install(changes)
            self.candidate = candidate
            self.pending[number] = str(path)
            for i, (n, _, _) in enumerate(self.rows):
                if n == number:
                    self.tree.topLevelItem(i).setText(1, Path(path).name)
            self.set_busy(False)
            self.select()
        # (the picture's entries the game recolours kept for their colours, as Manage Part's: VariationsDialog.stage)
        keep = next((card.get('recoloured') for card in self.cards if picture is not None
                     and (card.get('file_id'), card.get('picture')) == (number, picture)), None)
        def work(context):
            if generated is not None:
                return candidate.stage_bytes(number, generated, path=str(path))
            return candidate.stage(number, path, picture=picture, keep=keep)
        run_task(work, done=done,
                 failed=lambda exc: self.set_busy(False, str(exc)))

    def replace_model(self):
        row = self.current()
        if not row or self.busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Replace This Model Variation', '', 'Model (*.mdl *.obj *.fbx);;All files (*.*)')
        if path:
            self.stage(row[0], path)

    def replace_texture(self):
        i = self.picture.currentIndex()
        if self.busy or i < 0:
            return
        card = self.cards[i]
        path, _ = QFileDialog.getOpenFileName(self, 'Replace Selected Texture Picture', '',
                                              'Texture / image (*.tm2 *.png *.bmp *.tga *.jpg *.jpeg)')
        if path:
            self.stage(card['file_id'], path, card['picture'])

    def export_model(self):
        row = self.current()
        if not row or self.busy:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export Selected Variation', f'file{row[0]}.obj',
                                              'OBJ (*.obj);;FBX (*.fbx);;Native model (*.mdl)')
        if not path:
            return
        candidate = self.candidate

        def work(context):
            from koctool.model.model_exchange import convert_mesh_bytes
            raw = candidate.read_file(row[0])
            ext = Path(path).suffix.lower()
            Path(path).write_bytes(raw if ext == '.mdl' else convert_mesh_bytes(raw, 'mdl', ext.lstrip('.')))
        self.set_busy(True)
        run_task(work, done=lambda _: self.set_busy(False, 'Exported ' + Path(path).name),
                 failed=lambda exc: self.set_busy(False, str(exc)))

    def export_texture(self):
        i = self.picture.currentIndex()
        if self.busy or i < 0:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export Texture Picture', 'picture.png', 'PNG (*.png)')
        if path:
            # (as it is seen, not with the PS2's alpha — 0x80 opaque: "Do not export with the PS2 transparency")
            from koctool.ui.texture_display import display_rgba
            display_rgba(self.cards[i]['image'], ignore_ps2=True).save(path)

    def reset_model(self):
        row = self.current()
        if self.busy or not row or row[0] not in self.pending:
            return
        number = row[0]
        changes = dict(self.candidate.replacements)
        if number - 1 in self.assets.replacements:
            changes[number - 1] = self.assets.replacements[number - 1]
        else:
            changes.pop(number - 1, None)
        self.candidate.install(changes)
        self.pending.pop(number)
        self.tree.currentItem().setText(1, 'Original')
        self.select()

    def apply(self):
        if self.busy or not self.pending:
            return
        self.accept()

    def closeEvent(self, event):
        for preview in self.previews.values():
            preview.dispose()
        super().closeEvent(event)

    def done(self, code):
        self.cancelled.set()
        for preview in self.previews.values():
            preview.dispose()
        super().done(code)


# ============================================================ import from ISO
# The body parts (chest to boots, entrance shapes and attire): imported into for their name, textures and default
# colours only — never their model — from a part of the same body-shape compatibility and attire chain (the user,
# 2026-10-24: "only allow for those parts with the same compatibility and part links to be visible in the source game
# list excluding heads/belts/accessories. Remove the import model option for non heads/belts/accessories").
BODY_PARTS = (*range(6, 15), 16, 17)


def part_match(assets, cat, index, mask=None):
    """(body-shape compatibility mask, the other categories its attire chain links) of part ``index`` of ``cat`` —
    what a source part must share to be listed; ``mask``: the compatibility as drafted. Chest and entrance attire
    (and its shape) do not count among the links: they import into each other."""
    from koctool.model.edit_catalog import linked_records
    rows = assets.category(cat)
    if not 0 <= index < len(rows):
        return None
    with assets.catalogue():
        links = set(linked_records(assets.profile, cat, index)) - {cat}
    if cat in (6, 17):
        links -= {6, 16, 17}
    return rows[index].get('mask', 0) if mask is None else mask, frozenset(links)


class ImportGameDialog(QDialog):
    """Import a part's models, textures, name and default colours from any KOC disc or project — laid out as the KOC
    Porter's Parts & Models (the user, 2026-10-24: "Match the KOC Porter layout"): the source → target bar, the
    source parts (ID, name, search) at the left, the SOURCE and TARGET previews side by side, the part imported into
    alone at the right over PORT (what to import and Import)."""

    OPTIONS = (('names', 'Name'), ('models', 'Model'), ('textures', 'Texture'), ('colours', 'Default Colors'))

    def __init__(self, page, target_assets, target_result, *, destination_file=None, mask=None, match=None):
        super().__init__(page.window)
        from koctool.iso.inventory_reader import GAMES
        from koctool.model.edit_mode import category_title
        from koctool.projects import app_settings
        from koctool.qt.pages.porter_common import (GAME_SHORT, Browser, Row, column, framed, hover,
                                                     side_by_side, three_columns)
        from koctool.qt.pages.porter_views import ModelPane
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
        self.page = page
        self.target, self.target_result = target_assets, target_result
        self.destination_file = destination_file
        self.GAMES = GAMES
        self.setWindowTitle('Import from Another Game')
        state = target_result['state']
        self.target_cat = state.active
        self.target_index = state.choices[self.target_cat]
        target_row = target_assets.category(self.target_cat)[self.target_index]
        self.paths = app_settings.load_default_isos()
        self.paths[target_assets.profile] = self.paths.get(target_assets.profile) or page.session.current_iso_path
        self.serials = tuple(GAMES)
        self.short = GAME_SHORT
        # (the Porter's insets and its page title; the source → target bar: SOURCE, the game, its disc → TARGET, the
        # part imported into)
        layout = _porter_frame(self, page, 'Import from Another Game')
        layout.addWidget(_route_bar(self, target_assets.profile, target_row['name'],
                                    hover(target_row['name'], f'{category_title(self.target_cat)} · Part ID '
                                                              f'{target_row["source"] & 0xFFFF:04X}'),
                                    'The game to import from (its default disc: Settings)'))
        # The source parts (ID, name; chest and entrance attire: which kind) …
        self.list = Browser('SOURCE PARTS', 'Search source parts', ids=True)
        self.list.current_changed.connect(lambda _: self._queue())
        # (chest and entrance attire: which of the source game's two lists, in its own words — filled once it loads)
        self.source_kind = QComboBox()
        self.source_kind.activated.connect(lambda *_: self.change_source_kind())
        self.list.extra.addWidget(self.source_kind)
        self.source_kind.setVisible(self.target_cat in (6, 17) and destination_file is None)
        # … the previews side by side …
        self.source_preview = ModelPane('SOURCE', files=True)
        self.destination_preview = ModelPane(f'TARGET · {GAME_SHORT.get(target_assets.profile, "")}'.upper(), files=True)
        self.destination_preview.caption.setToolTip('The part imported into, as it is now')
        previews = side_by_side(framed(self.source_preview), framed(self.destination_preview))
        # … this part alone at the right (the Porter's target slots: "just that part on the right"), over PORT
        self.targets = Browser(f'TARGET · {GAME_SHORT.get(target_assets.profile, "")}'.upper(), ids=True)
        self.targets.search.hide()
        self.targets.set_rows([Row(self.target_index, target_row['name'] or '(unnamed)',
                                   ident=f'{target_row["source"] & 0xFFFF:04X}', tooltip=hover(target_row['name']))],
                              select=self.target_index, emit=False)
        options = Card(padding=FRAME_PADDING, spacing=6)
        options.add(label('PORT', 'section'))
        self.checks = {}
        for key, text in self.OPTIONS:
            box = QCheckBox(text)
            box.setChecked(True)
            box.toggled.connect(lambda *_: self.update_buttons())
            options.add(box)
            box.setVisible(destination_file is None)
            self.checks[key] = box
        self.import_button = button('Import Selected File' if destination_file else 'Import Into This Part',
                                    'arrow-right', variant='primary', clicked=lambda _=False: self.commit(),
                                    tooltip='Import what is ticked from the source part into this part')
        options.add(self.import_button)
        # (a body part: no Model — its fitted models stay — and only the source parts that share its body-shape
        # compatibility and attire chain listed; heads, belts and accessories: every part, their models too)
        self.body_part = self.target_cat in BODY_PARTS
        if self.body_part:
            self.checks['models'].setChecked(False)
            self.checks['models'].hide()
        # (``match``: the compatibility and chain as the caller has them drafted, else the target's with ``mask``)
        self.match = (match if match is not None else part_match(target_assets, self.target_cat, self.target_index,
                                                                 mask)) if self.body_part else None
        right = column(self.targets, options, spacing=FRAME_GAP)
        layout.addWidget(three_columns(self.list, previews, right), 1)
        self.say = _messenger(page)             # (no message line: problems pop up red over the window)
        from koctool.model.expanded_assets import is_added
        self.private_body = (self.target_cat in (*range(6, 15), 17, 19) and
                             is_added(target_assets, self.target_cat, state.choices.get(self.target_cat, -1)))
        if self.private_body:
            self.checks['models'].setChecked(False)
            self.checks['models'].setEnabled(False)
        self.assets = None
        self.result = None
        self.rows = []
        self.cat = None
        self.source_part_cat = None
        self.generation = 0
        self.cancelled = Event()
        self.proposal_options = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(120)
        self._timer.timeout.connect(self.preview)
        self.import_button.setEnabled(False)
        self._show_target()
        QTimer.singleShot(0, self.load)

    def _show_target(self):
        """The TARGET preview: the part as it is now, its default colours under it."""
        target, result = self.target, self.target_result
        name = target.category(self.target_cat)[self.target_index]['name']
        self.destination_preview.set_note('Loading…')

        def work(context):
            from koctool.qt.pages.porter_views import build_display
            return build_display(result), self._colour_fields(target, result)

        def done(value):
            display, fields = value
            self.destination_preview.show_display(display, name=name, note=display.binding.status if display else '')
            self._show_fields(self.destination_preview, target, result, fields)

        def failed(exc):
            self.destination_preview.show_empty('Preview Unavailable', str(exc), name=name)
        run_task(work, done=done, failed=failed)

    @staticmethod
    def _colour_fields(assets, result):
        from koctool.model.part_colour_transfer import import_colour_fields
        try:
            return import_colour_fields(assets, result['state']) if not result.get('unavailable') else ()
        except (ValueError, IndexError, KeyError):
            return ()

    @staticmethod
    def _show_fields(pane, assets, result, fields):
        """A preview's DEFAULT COLOR PRESET chips, as the Porter shows them (shown, not edited here)."""
        if pane.chips is None:
            return
        state = result['state']
        shown = []
        for key, kind, text, value, ref in fields:
            palette_key = f'{state.active}.{key}' if isinstance(key, int) else key
            shown.append((key, kind, text, state.palettes.get(palette_key, value), ref))
        pane.chips.show_fields(assets, shown, editable=False, tooltip='The part\'s Default Color Preset')

    # ------------------------------------------------------------- source
    def load(self, browse=False):
        from koctool.projects import app_settings
        serial = self.serials[self.game.currentIndex()]
        path = self.paths.get(serial)
        if browse or not path:
            path, _ = QFileDialog.getOpenFileName(self, self.GAMES[serial][1], '', 'ISO images (*.iso)')
        if not path:
            return
        self.generation += 1
        generation = self.generation
        self.assets = self.result = None
        self.list.clear('Loading…')             # (in the list's own heading while the disc is read)
        self.source_preview.show_empty('Loading Source…')
        from koctool.qt.dialogs import game_colour
        self.source_badge.set_icon('disc', game_colour(serial))
        short = self.short.get(serial, '')
        self.list.title.setText(f'SOURCE PARTS · {short}'.upper() if short else 'SOURCE PARTS')
        self.source_preview.caption.setText(f'SOURCE · {short}'.upper() if short else 'SOURCE')
        self.update_buttons()

        def work(context):
            from koctool.model.edit_mode_assets import EditModeAssets
            checked = app_settings.validate_iso(path, serial)
            return EditModeAssets.open(checked, include_presets=False, progress=context.progress)

        def done(assets):
            if generation != self.generation:
                return
            self.paths[serial] = path
            self.assets = assets
            self.loaded()

        def failed(exc):
            if generation == self.generation:
                self.list.clear()
                self.source_preview.show_empty('No Source')
                self.say(str(exc))
        run_task(work, done=done, failed=failed)

    def source_category(self):
        from koctool.model.edit_transfer import entries
        if self.target_cat in (6, 17) and self.source_part_cat in (6, 17):
            return self.source_part_cat
        cat = self.target_cat
        target, source = self.target, self.assets
        if target.profile != source.profile and self.target_result.get('prop_preview'):
            if source.profile == 'SLPM_656.02':
                return 19 if 'Championship Belt' in entries(self.target_result) else 20
            return 18
        if target.profile == 'SLPM_656.02' and source.profile != 'SLPM_656.02':
            return 5 if cat == 18 else 18 if cat in (19, 20) else cat
        if target.profile != 'SLPM_656.02' and source.profile == 'SLPM_656.02' and cat == 18:
            return 19
        return cat

    def loaded(self):
        from koctool.model.part_preview import import_parts
        self.cat = self.source_category()
        self._fill_kind()
        self.rows = import_parts(self.assets, self.cat)
        self.populate()
        if not self.rows:
            self.say('This game has no matching part category.')

    def _fill_kind(self):
        """The source game's two lists for a chest or an entrance attire, in its own words — its wrestler editor's
        captions (胸; 衣装タイプ, Red / Green 入場タイプ) — the English on the hover, the list shown chosen (the user,
        2026-10-24: "This is not the Chest list. Do not put the Judogi label. Pull the text from the text file")."""
        from koctool.qt.pages.porter_common import kind_items
        combo = self.source_kind
        combo.blockSignals(True)
        try:
            combo.clear()
            for cat, text, tip in kind_items(self.assets.profile):
                combo.addItem(text, cat)
                combo.setItemData(combo.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
            combo.setCurrentIndex(max(0, combo.findData(self.cat)))
            combo.setToolTip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or '')
        finally:
            combo.blockSignals(False)

    def change_source_kind(self):
        """Chest ↔ entrance attire: the name, the textures and the default colours, not the model (the two are fitted
        differently) — the user, 2026-10-24: "Allow for Name, Texture import" (it was the colours alone)."""
        if self.source_kind.currentData() is None:
            return
        self.source_part_cat = self.source_kind.currentData()
        self.source_kind.setToolTip(self.source_kind.currentData(Qt.ItemDataRole.ToolTipRole) or '')
        for key in ('names', 'textures', 'colours'):    # (no Model: a body part's models stay)
            self.checks[key].setChecked(True)
            self.checks[key].setEnabled(True)
        if self.assets is not None:
            self.loaded()

    def populate(self):
        """The source parts as the Porter lists them: Part ID, name (hidden ones greyed), the search filtering both;
        the one chosen kept. Match entrance designs by shape and other garments by compatibility and chain."""
        from koctool.qt.pages.porter_parts import outfit_shape, part_rows
        current = self.list.current_key()
        rows = part_rows(self.assets, self.cat)
        if self.cat == self.target_cat == 17 and self.destination_file is None:
            shape = self.target_result['state'].outfit_shape
            rows = [row for row in rows if outfit_shape(self.assets, row.key) == shape]
            if not rows:
                self.say('No entrance attire in this game matches the selected shape.')
        elif self.match is not None:
            rows = [row for row in rows if part_match(self.assets, self.cat, row.key) == self.match]
            if not rows and part_rows(self.assets, self.cat):
                self.say('No part of this game has the same body-shape compatibility and attire chain.')
        if not rows:
            self.source_preview.show_empty('No Source Part')
        self.list.set_rows(rows, select=current, emit=False)
        self._queue()

    def _queue(self):
        self.result = None
        self.update_buttons()
        self._timer.start()

    def preview(self):
        index = self.list.current_key()
        if index is None or self.assets is None:
            return
        from koctool.model.part_preview import import_preview, preview_selection
        self.cancelled.set()
        self.cancelled = cancelled = Event()
        self.generation += 1
        generation = self.generation
        assets, cat = self.assets, self.cat
        try:
            selection = preview_selection(assets, self.target_result['state'], cat, index)
        except (ValueError, IndexError, StopIteration):
            selection = copy.deepcopy(self.target_result['state'])
            selection.active = cat
            selection.choices[cat] = index
        self.source_preview.set_note('Loading…')
        rows = assets.category(cat)
        name = rows[index]['name'] if index < len(rows) else ''

        def work(context):
            from koctool.qt.pages.porter_views import build_display
            result = import_preview(assets, selection, cat, index, cancelled)
            if result is None:
                return None
            return result, build_display(result), self._colour_fields(assets, result)

        def done(value):
            if generation != self.generation or value is None:
                return
            result, display, fields = value
            self.result = result
            note = result.get('unavailable', '') or (display.binding.status if display else '')
            self.source_preview.show_display(display, name=name, note=note)
            self._show_fields(self.source_preview, assets, result, fields)
            self.update_buttons()

        def failed(exc):
            if generation == self.generation:
                self.say(str(exc))
                self.source_preview.show_empty('Preview Unavailable', str(exc), name=name)
        run_task(work, done=done, failed=failed)

    def update_buttons(self):
        chosen = self.destination_file is not None or any(box.isChecked() for box in self.checks.values())
        self.import_button.setEnabled(self.result is not None and chosen)

    # ------------------------------------------------------------- import
    def commit(self):
        if self.result is None:
            return
        options = {key: box.isChecked() for key, box in self.checks.items()}
        if self.destination_file is None and not any(options.values()):
            return
        self.proposal_options = options
        self.accept()

    def done(self, code):
        self.cancelled.set()
        self.generation += 1                    # (a preview still being made is dropped)
        self.source_preview.dispose()
        self.destination_preview.dispose()
        super().done(code)
