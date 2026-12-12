"""Sounds & Voices: port entrance themes, voices, speeches, calls and announcements with their names."""
from collections import OrderedDict

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QCheckBox, QComboBox, QVBoxLayout

from koctool.qt.audio import AudioTransport
from koctool.qt.pages.porter import PorterTab
from koctool.qt.pages.porter_common import (GAME_SHORT, KEEP, Browser, CategoryList, ElidedLabel, PortResult, Row,
                                             column, hover, stacked, three_columns)
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
from koctool.qt.widgets import Card, button, label

CATEGORIES = (('theme', 'Entrance Theme'), ('voices', 'Voices'), ('speech', 'Introductory Speech'),
              ('call', 'Entrance Call Name'), ('announcement', 'Ring Announcement'),
              ('precall', 'Pre-entrance Name Call · Tanaka'))
NONE_CODE = 65535


def rows_for(rows):
    # (the sound's ID in the first column, as the part lists' Part ID; the hover the name and its English)
    return [Row(i, row['name'] or '(unnamed)', ident=f"{row['code']:04X}" if row['code'] != NONE_CODE else '',
                tooltip=hover(row['name']))
            for i, row in enumerate(rows)]


class SoundPane(Card):
    def __init__(self, caption):
        super().__init__(padding=FRAME_PADDING, spacing=8)
        self.caption = label(caption, 'section')
        self.add(self.caption)
        # (one line each, elided, the whole text on hover: the frame keeps one size whatever the entry)
        self.name = ElidedLabel(role='h2')
        self.add(self.name)
        self.announcer = QComboBox()
        self.announcer.setAccessibleName(f'{caption} ring announcer')
        self.announcer.setToolTip('Choose the ring announcer for this recording.')
        self.announcer.hide()
        self.add(self.announcer)
        self.transport = AudioTransport()
        self.transport.setMinimumHeight(130)
        self.add(self.transport)
        self.body.setStretchFactor(self.transport, 1)
        self.note = ElidedLabel()
        self.add(self.note)


class SoundsTab(PorterTab):
    def __init__(self, page):
        super().__init__(page)
        self.category = 'theme'
        self.select_after = None                # (a target slot to choose once the list shows it: show_slot)
        self.tracker = None
        self.source_catalogue = None
        self.target_for = self.source_for = None
        self.results = {'source': None, 'target': None}
        self.pending = {'source': False, 'target': False}
        self.preview_requests = {'source': None, 'target': None}
        self.cache = OrderedDict()
        self.cache_bytes = 0
        self._jobs = {}
        self._timers = {}
        for side in ('source', 'target'):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(90)
            timer.timeout.connect(page.guard(lambda s=side: self._load(s)))
            self._timers[side] = timer

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # The categories as a list at the left, as on Parts & Models (and the Wrestlers page's roster).
        self.categories = CategoryList('CATEGORIES')
        self.categories.set_items(CATEGORIES, current=self.category)
        self.categories.chosen.connect(page.guard(self.choose))

        self.source_list = Browser('SOURCE SOUNDS', 'Search source sounds', ids=True)
        self.source_list.current_changed.connect(page.guard(lambda _: self._queue('source')))
        self.source_pane = SoundPane('SOURCE')
        self.target_pane = SoundPane('TARGET · CURRENT')
        self.source_pane.announcer.currentIndexChanged.connect(
            page.guard(lambda _: self._queue('source')))
        self.target_pane.announcer.currentIndexChanged.connect(
            page.guard(lambda _: self._target_announcer_changed()))
        centre = stacked(self.source_pane, self.target_pane)    # (equal frames, the lower one ending with the lists)

        self.target_list = Browser('TARGET SLOTS', 'Search target slots', ids=True)
        self.target_list.current_changed.connect(page.guard(lambda _: self._queue('target')))
        options = Card(padding=FRAME_PADDING, spacing=6)
        options.add(label('PORT', 'section'))
        self.audio_box = QCheckBox('Audio')
        self.audio_box.setChecked(True)
        self.audio_box.setToolTip('Convert the source sound for the destination container (VAG, ADX or sound bank) '
                                  'and replace the slot’s audio.')
        self.name_box = QCheckBox('Name')
        self.name_box.setChecked(True)
        self.name_box.setToolTip('Copy the sound’s catalogue name. Red/Green entrance names hold 31 Shift-JIS bytes.')
        for box in (self.audio_box, self.name_box):
            box.toggled.connect(page.guard(lambda *_: self.update_buttons()))
            options.add(box)
        self.all_takes_box = QCheckBox('All matching announcer takes')
        self.all_takes_box.toggled.connect(page.guard(lambda *_: self.update_buttons()))
        options.add(self.all_takes_box)
        self.link_intro = QCheckBox('Include linked pre-entrance name call')
        self.link_intro.setChecked(True)
        self.link_intro.setToolTip('Copy the short Tanaka name cue assigned to the same ring call when the source has one.')
        options.add(self.link_intro)
        # (what a port writes is on the button's hover, not a paragraph under it: the user, 2026-10-23)
        self.port_button = button('Port Sound', 'arrow-right', variant='primary', clicked=page.guard(self.port),
                                  tooltip='Convert the selected source sound into the selected target slot.\nWrites the '
                                          'sound archive entry and the name catalogue in this project when you apply '
                                          'the changes. Nothing touches a disc until you build.')
        options.add(self.port_button)
        # (Reset slot is in the page bar's More… only, as on Parts & Models: the user, 2026-10-23)
        right = column(self.target_list, options, spacing=FRAME_GAP)
        layout.addWidget(three_columns(self.source_list, centre, right, lead=self.categories), 1)
        self.update_buttons()

    def _name_categories(self, profile):
        """The categories in the target game's own words — its wrestler editor's entrance captions (テーマ曲, 前口上,
        入場実況, コール) and its profile's 声１・声２ — the English on the hover (the user, 2026-10-24: "Ensure these
        labels in the KOC porter are pulled direct from the game"). The sounds are Edit Mode's categories 21-24 (Red /
        Green 19-22), as model.porter_sounds reads them."""
        from koctool.qt.pages.porter_common import MODERN, game_category
        first = 21 if profile == MODERN else 19
        offsets = {'speech': 0, 'theme': 1, 'call': 2, 'announcement': 3}
        items = [(key, *game_category(profile, 'voices' if key == 'voices' else f'entrance.{first + offsets[key]}',
                                      english)) if key != 'precall' else (key, english, english)
                 for key, english in CATEGORIES]
        self.categories.set_items(items, current=self.category)

    # ----------------------------------------------------------------- sync
    def sync(self):
        page = self.page
        target = page.target.assets if page.target else None
        source = page.source.assets if page.source else None
        token = page.target.token if page.target else None
        if target is not None and target is self.target_for and token != getattr(self, 'token_for', None):
            # Same Edit Mode snapshot, but sound archives changed (a port or another editor).
            self.tracker.refresh()
            self._refresh_status()
            self._queue('target')
        self.token_for = token
        if target is not self.target_for:
            self.target_for = target
            self._configure_announcer('target', target)
            if target is not None:
                from koctool.model.porter_sounds import PorterSounds
                previous = self.tracker
                # (the project as the drafts make it; the rows' baseline the project without them: kept while there
                # are drafts, the project as it is once there are none)
                self.tracker = PorterSounds(target, page.working)
                if previous is not None and page.has_drafts():
                    self.tracker.saved_names = previous.saved_names
                    self.tracker.saved_files = previous.saved_files
                    self.tracker.refresh()
                self._name_categories(target.profile)
                self.categories.set_counts({key: len(self.tracker.rows(key)) for key, _ in CATEGORIES})
                self._fill('target')
        if source is not self.source_for:
            self.source_for = source
            self._configure_announcer('source', source)
            if source is not None:
                from koctool.model.edit_text_catalogue import EditTextCatalogue
                self.source_catalogue = EditTextCatalogue(source)
                self._fill('source', first=True)
            else:
                self.source_catalogue = None
                self.source_list.clear()            # (the load shows in the window's task indicator)
        source_name = GAME_SHORT.get(page.source.serial, '') if page.source else ''
        target_name = GAME_SHORT.get(page.target.serial, '') if page.target else ''
        self.source_pane.caption.setText(f'SOURCE · {source_name}'.upper() if source_name else 'SOURCE')
        self.target_pane.caption.setText(f'TARGET · {target_name} · CURRENT SLOT'.upper() if target_name else 'TARGET')
        self.source_list.title.setText(f'SOURCE SOUNDS · {source_name}'.upper() if source_name else 'SOURCE SOUNDS')
        self.target_list.title.setText(f'TARGET SLOTS · {target_name}'.upper())
        self.update_buttons()

    def on_saved(self):
        if self.tracker is not None:
            self.tracker.accept()
            self._refresh_status()

    def on_hidden(self):
        for pane in (self.source_pane, self.target_pane):
            pane.transport.stop()

    def shutdown(self):
        for job in self._jobs.values():
            if job is not None:
                job.cancel()
        self.on_hidden()

    def show_slot(self, category, index):
        """Edit Mode's Import: ``category`` with slot ``index`` the target (chosen once the list shows it)."""
        self.select_after = index
        if category != self.category:
            self.choose(category)
        elif self.tracker is not None:
            self.select_after = None
            self.target_list.select(index)

    def choose(self, category):
        if category is None or category == self.category:
            return
        self.category = category
        if self.categories.current_key() != category:
            self.categories.select(category, emit=False)
        self._configure_announcer('source', self.source_for)
        self._configure_announcer('target', self.target_for)
        self._fill('source', first=True)
        self._fill('target', first=True)

    def _announcer(self, side):
        pane = self.source_pane if side == 'source' else self.target_pane
        return (pane.announcer.currentData() or 0) if self.category == 'announcement' else 0

    def _configure_announcer(self, side, assets):
        from koctool.model.wrestler_audio import announcement_options

        pane = self.source_pane if side == 'source' else self.target_pane
        combo = pane.announcer
        visible = self.category == 'announcement' and assets is not None
        if visible:
            previous = combo.currentData()
            combo.blockSignals(True)
            combo.clear()
            for code, name in announcement_options(assets.profile):
                combo.addItem(name, code)
            combo.setCurrentIndex(max(0, combo.findData(previous)))
            combo.blockSignals(False)
        combo.setVisible(visible)

    def _target_announcer_changed(self):
        self._queue('target')
        self._refresh_status()

    def _rows(self, side):
        from koctool.model.porter_sounds import sound_rows
        if side == 'target':
            return self.tracker.rows(self.category) if self.tracker else []
        return sound_rows(self.source_catalogue, self.category) if self.source_catalogue else []

    def _fill(self, side, first=False):
        browser = self.source_list if side == 'source' else self.target_list
        if (side == 'source' and self.source_catalogue is None) or (side == 'target' and self.tracker is None):
            return
        try:
            rows = self._rows(side)
        except (ValueError, KeyError) as exc:
            browser.clear(str(exc))
            return
        select = None if first else KEEP
        if side == 'target' and self.select_after is not None:     # (Edit Mode's Import: its slot)
            select, self.select_after = self.select_after, None
        browser.set_rows(rows_for(rows), select=select, emit=False)
        if side == 'target':
            self._refresh_status()
        self._queue(side)

    def _refresh_status(self):
        tracker, category = self.tracker, self.category
        if tracker is None:
            return
        announcer = self._announcer('target')
        keys = [row.key for row in self.target_list.rows()]
        job = self._jobs.get('status')
        if job is not None:
            job.cancel()

        def work(context):
            output = {}
            for index in keys:
                context.check()
                output[index] = tracker.status(category, index, announcer=announcer)[0]
            return output

        def done(statuses):
            if tracker is self.tracker and category == self.category and announcer == self._announcer('target'):
                self.target_list.set_status(statuses)
                self.update_buttons()
        self._jobs['status'] = self.page.run(work, done, owners=(tracker.assets,))

    # -------------------------------------------------------------- previews
    def _queue(self, side):
        self.preview_requests[side] = object()
        self.pending[side] = True
        self.results[side] = None
        pane = self.source_pane if side == 'source' else self.target_pane
        pane.transport.unload()
        self.update_buttons()
        self._timers[side].start()

    def _load(self, side):
        request = self.preview_requests[side]
        announcer = self._announcer(side)
        job = self._jobs.get(side)
        if job is not None:
            job.cancel()
        browser = self.source_list if side == 'source' else self.target_list
        pane = self.source_pane if side == 'source' else self.target_pane
        index = browser.current_key()
        try:
            rows = self._rows(side)
        except (ValueError, KeyError):
            rows = []
        row = rows[index] if index is not None and index < len(rows) else None
        pane.name.setText(row['name'] if row else '', hover(row['name']) if row else '')
        if row is None or row['code'] == NONE_CODE:
            self.pending[side] = False
            pane.note.setText('No sound assigned to this entry.' if row else '')
            self.update_buttons()
            return
        page = self.page
        if side == 'source':
            catalogue, path = self.source_catalogue, page.source.path
            edits, files = dict(page.source.edits), dict(page.source.files)
            owner = page.source.assets
        else:   # (the slot as the drafts make it)
            catalogue, path = self.tracker.catalogue, self.session.current_iso_path
            edits, files = page.working_edits(), page.working_files()
            owner = self.tracker.assets
        state = (tuple(sorted((k, id(v)) for k, v in edits.items())) if side == 'target' else page.source.project)
        key = (side, path, catalogue.assets.profile, row['key'], row['code'], announcer, state)
        pane.note.setText('')               # (no progress text on the page)
        if key in self.cache:
            self.cache.move_to_end(key)
            self._loaded(side, index, self.cache[key])
            return

        def work(context):
            from koctool.model.wrestler_audio import prepare_audio
            result = prepare_audio(catalogue.details, row['key'], row['code'], path, edits, files,
                                   context.cancelled, announcer=announcer)
            if result is None:
                return None
            from koctool.model.pre_entrance_calls import AFS, FIRST_CUSTOM, II
            fallback = False
            if (catalogue.assets.profile == II and row['key'] == 'entrance.24'
                    and row['code'] >= FIRST_CUSTOM and announcer == 3):
                from koctool.model.afs_import import current_entries
                from koctool.model.announcement_variants import take_indices
                takes = take_indices(current_entries(path, AFS, edits, files), row['code'])
                fallback = bool(takes) and announcer not in takes
            return (*result, fallback)

        def done(result):
            if self.preview_requests[side] is not request or browser.current_key() != index:
                return
            if result is not None:
                self.cache[key] = result
                self.cache_bytes += result[0].nbytes
                while self.cache and (self.cache_bytes > 96 * 1024 * 1024 or len(self.cache) > 12):
                    _, old = self.cache.popitem(last=False)
                    self.cache_bytes -= old[0].nbytes
            self._loaded(side, index, result)

        def failed(exc):
            if self.preview_requests[side] is request and browser.current_key() == index:
                self.pending[side] = False
                pane.note.setText(str(exc))
                self.update_buttons()
        self._jobs[side] = page.run(work, done, failed, owners=(owner,))

    def _loaded(self, side, index, result):
        pane = self.source_pane if side == 'source' else self.target_pane
        self.pending[side] = False
        self.results[side] = result
        if result is None:
            pane.note.setText('No pre-entrance call linked yet.' if self.category == 'precall' else 'No audio for this entry.')
        else:
            pcm, rate, fallback = result
            pane.transport.load(pcm, rate)
            pane.note.setText('Uses Okita’s shared Original Wrestler call.' if fallback else '')
        self.update_buttons()

    # ------------------------------------------------------------------ port
    def _batch_takes(self, source_row, target_row):
        if self.category != 'announcement' or not (source_row and target_row and self.source_for and self.target_for):
            return ()
        from koctool.model.porter_sounds import matching_announcement_takes

        return matching_announcement_takes(self.source_for.profile, source_row['code'],
                                          self.target_for.profile, target_row['code'])

    def update_buttons(self):
        from koctool.model.wrestler_audio import RING_ANNOUNCER_NAMES

        page = self.page
        audio, name = self.audio_box.isChecked(), self.name_box.isChecked()
        source_row = self._current('source')
        target_row = self._current('target')
        takes = self._batch_takes(source_row, target_row)
        can_batch = audio and len(takes) > 1
        batch = can_batch and self.all_takes_box.isChecked()
        self.all_takes_box.setVisible(self.category == 'announcement')
        self.all_takes_box.setEnabled(can_batch and not page.porting)
        self.all_takes_box.setToolTip(
            'Match by announcer: ' + ', '.join(RING_ANNOUNCER_NAMES[i] for i in takes) +
            '. Bulk ports keep Okkie Okita’s existing audio.'
            if can_batch else 'Select Audio and choose slots with at least two matching announcers.')
        ready = bool(source_row and target_row) and not page.porting and page.target_ready()
        if target_row is not None and target_row['code'] == NONE_CODE:
            ready = False   # the "None" entry is not a sound slot
        if audio and not batch:
            # Like the legacy porter: both sides must decode (the target defines the container to convert into).
            empty_link = (self.category == 'precall' and self.target_for is not None
                          and self.target_for.profile == 'SLPM_656.02' and target_row is not None
                          and target_row['code'] >= 9003 - 0x1325)
            target_preview = self.results['target']
            writable = target_preview is not None and not target_preview[2]
            ready = (ready and self.results['source'] is not None and not any(self.pending.values())
                     and (writable or empty_link))
        self.port_button.setEnabled(ready and (audio or (name and self.category != 'precall')))
        pair_available = (self.category == 'announcement' and self.target_for is not None
                          and self.target_for.profile == 'SLPM_656.02'
                          and (batch or self._announcer('source') == self._announcer('target') == 0))
        self.link_intro.setVisible(pair_available)
        self.link_intro.setEnabled(pair_available and audio and not page.porting)
        self.audio_box.setEnabled(not page.porting)
        self.name_box.setEnabled(not page.porting and self.category != 'precall')
        self.source_pane.announcer.setEnabled(not page.porting)
        self.target_pane.announcer.setEnabled(not page.porting)
        short = GAME_SHORT.get(page.target.serial, '') if page.target else ''
        caption = f'Port All {len(takes)} Takes' if batch else f'Port To {short} Slot' if short else 'Port Sound'
        self.port_button.setText('Porting…' if page.porting else caption)

    def _current(self, side):
        browser = self.source_list if side == 'source' else self.target_list
        index = browser.current_key()
        try:
            rows = self._rows(side)
        except (ValueError, KeyError):
            return None
        return rows[index] if index is not None and index < len(rows) else None

    def port(self):
        if not self.port_button.isEnabled():
            return
        category, index = self.category, self.target_list.current_key()
        source_announcer = self._announcer('source')
        link_intro = self.link_intro.isChecked()
        announcer = self._announcer('target')
        source_row = dict(self._current('source'))
        source = self.page.source
        target_row = self._current('target')
        target_code = target_row['code']
        audio, name = self.audio_box.isChecked(), self.name_box.isChecked()
        batch = audio and self.all_takes_box.isChecked() and len(self._batch_takes(source_row, target_row)) > 1
        result = self.results['source']
        pcm, rate = (result[0], result[1]) if result else (None, 0)
        target_name = target_row['name']
        if audio and category == 'announcement' and not batch:
            target_name += f' · {self.target_pane.announcer.currentText()}'
        for pane in (self.source_pane, self.target_pane):
            pane.transport.stop()

        def job(context, target):
            from koctool.model.porter_sounds import PorterSounds
            tracker = self.tracker if self.tracker is not None and self.tracker.assets is target else \
                PorterSounds(target, self.page.working)
            if batch:
                from koctool.model.wrestler_audio import RING_ANNOUNCER_NAMES

                if tracker.rows('announcement')[index]['code'] != target_code:
                    raise ValueError('The destination slot changed. Select it again before porting.')
                proposals, imported, silent = tracker.prepare_announcement_batch(
                    index, source_row, source, name, context.iso, context.edits, context.files, context.cancelled,
                    link_intro=link_intro)
                notice = f'Ported {len(imported)} announcer takes into {target_name}.'
                if silent:
                    names = ', '.join(RING_ANNOUNCER_NAMES[i] for i in silent)
                    notice += f' Silent source takes skipped: {names}.'
                return self._result(f'Port all takes for {source_row["name"]}', target, proposals, notice)
            proposals = tracker.prepare_import(category, index, source_row, audio, name, pcm, rate,
                                               context.iso, context.edits, context.files, announcer=announcer,
                                               paired=(source, context.cancelled) if link_intro and not source_announcer
                                               and target.profile == 'SLPM_656.02' else None)
            return self._result(f'Port {source_row["name"]} → {target_name}', target, proposals,
                                f'Ported {source_row["name"]} into {target_name}.')
        what = 'announcer takes' if batch else 'audio and name' if audio and name else 'audio' if audio else 'name'
        self.page.port(f'Porting {what}', job, owners=(source.assets,))

    def can_reset(self):
        """The selected slot differs from the disc (More… › Reset this slot)."""
        if self.category == 'precall' or self.tracker is None or self._current('target') is None or self.page.porting:
            return False
        try:
            announcer = self._announcer('target')
            self.tracker.addresses(self._current('target'), announcer=announcer)
            return bool(self.tracker.status(self.category, self.target_list.current_key(), announcer=announcer)[1])
        except Exception:
            return False

    def reset(self):
        category, index = self.category, self.target_list.current_key()
        announcer = self._announcer('target')
        row = self._current('target')
        if row is None or not self.can_reset():
            return
        recording = f'{self.target_pane.announcer.currentText()}’s recording and the shared slot name' if (
            category == 'announcement') else 'the original audio and name'
        if self.window.ask('Reset Slot', f'Restore {recording} for “{row["name"]}”?', ('Reset', 'Cancel'), 1) != 0:
            return

        def job(context, target):
            from koctool.model.porter_sounds import PorterSounds
            tracker = self.tracker if self.tracker is not None and self.tracker.assets is target else \
                PorterSounds(target, self.page.working)
            proposals = tracker.prepare_reset(category, index, context.edits, announcer=announcer)
            if not proposals:
                return None
            return self._result(f'Reset {row["name"]}', target, proposals, f'{row["name"]} restored.')
        self.page.port('Resetting sound', job)

    @staticmethod
    def _result(text, target, proposals, notice):
        from koctool.qt.pages.porter_common import refreshed_assets
        edits, files = {}, {}
        for path, edit, plan in proposals:
            if edit.replacements:
                edits[path], files[path] = edit, plan
            else:
                edits[path], files[path] = None, edit.baseline_replacement
        text_edits = {k: v for k, v in edits.items() if target.text is not None and k == target.text.iso_key}
        # Sound archives are not part of the Edit Mode assets; only a renamed entry needs a fresh snapshot.
        assets = refreshed_assets(target, text_edits) if text_edits else target
        return PortResult(text, edits, files, assets, notice)
