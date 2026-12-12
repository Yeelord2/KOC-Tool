"""Animations: paired native previews, conversion between games, file exchange and new animation IDs."""
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QSizePolicy, QSlider, QVBoxLayout, QWidget

from koctool.qt.pages.porter import PorterTab
from koctool.qt.pages.porter_common import (GAME_SHORT, KEEP, MODERN, Browser, ElidedLabel, PortResult, Row,
                                             add_executable, column, framed, refreshed_assets, side_by_side,
                                             staged_triplet, three_columns)
from koctool.qt.pages.porter_views import build_display
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
from koctool.qt.widgets import Card, button, label, set_icon, tool_button

# (on the buttons' hover, not paragraphs in the frame: the user, 2026-10-23, "Remove text")
NOTE = ('Replace keeps the destination’s move instructions and actor assignments; only the animation stream changes. '
        'External files must use the exported KOC skeleton.')


def add_supported():
    """The model gains ``AnimationLibrary.prepare_add`` in a parallel change; offer it only when present."""
    try:
        from koctool.model.animation_library import AnimationLibrary
    except Exception:
        return False
    return callable(getattr(AnimationLibrary, 'prepare_add', None))


class AnimationPane(QWidget):
    """One side: a ModelView driven by MoveSequence/PropSequence frames."""

    def __init__(self, tab, side):
        super().__init__()
        from koctool.qt.modelview import ModelView
        self.tab, self.side = tab, side
        self.library = self.row = self.clip = self.sequence = self.result = None
        self.actor = None
        self.actor_for = None
        self.prop_shape = 13
        self.playing = False
        self.frame = 0.0
        self.started = self.start_frame = 0.0
        self.job = None
        self.serial = 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        head = QHBoxLayout()
        self.caption = label('SOURCE' if side == 'source' else 'TARGET', 'section')
        head.addWidget(self.caption)
        head.addStretch(1)
        self.mirror = QCheckBox('Mirror')
        self.mirror.setToolTip('Mirror the preview (display only; the animation is not changed)')
        self.mirror.toggled.connect(tab.page.guard(lambda *_: self.show_frame()))
        head.addWidget(self.mirror)
        self.prop = QComboBox()
        self.prop.setToolTip('Entrance clothing model used to preview a shared prop stream')
        self.prop.activated.connect(tab.page.guard(self._prop_changed))
        policy = self.prop.sizePolicy()
        policy.setRetainSizeWhenHidden(True)       # (the row keeps its height and buttons in place without it)
        self.prop.setSizePolicy(policy)
        head.addWidget(self.prop)
        self.export_button = tool_button('download', 'Export this animation (FBX, glTF/GLB, BVH or native MVS)',
                                         lambda: tab.export(side))
        head.addWidget(self.export_button)
        head.addWidget(tool_button('focus', 'Reset camera', lambda: self.view.reset_camera()))
        layout.addLayout(head)
        self.name = label('', 'h2')
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)   # (never widens the frame)
        layout.addWidget(self.name)
        self.view = ModelView()
        self.view.set_option('horizontal', True)
        self.view.set_option('grid', True)
        layout.addWidget(self.view, 1)
        transport = QHBoxLayout()
        transport.setSpacing(6)
        self.play_button = tool_button('play', 'Play / pause', lambda: tab.toggle(side))
        self.stop_button = tool_button('stop', 'Stop', lambda: tab.stop(side))
        transport.addWidget(self.play_button)
        transport.addWidget(self.stop_button)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.valueChanged.connect(tab.page.guard(self._scrub))
        transport.addWidget(self.slider, 1)
        self.clock = label('0 / 0', 'mono')
        self.clock.setToolTip('Frame (60 frames per second)')
        self.clock.setMinimumWidth(92)
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        transport.addWidget(self.clock)
        layout.addLayout(transport)
        # One line (the whole text on hover): the frame keeps one size whatever the clip says.
        self.message = ElidedLabel()
        layout.addWidget(self.message)
        self._updating = False
        self.set_controls()

    # ------------------------------------------------------------- loading
    def clear(self, message=''):
        self.cancel()
        self.row = self.clip = self.sequence = self.result = None
        self.view.clear()
        self.name.setText('')
        self.message.setText(message)
        self.set_controls()

    def cancel(self):
        self.pause()
        self.serial += 1
        if self.job is not None:
            self.job.cancel()
            self.job = None

    def load(self, library, row, *, force=False):
        if not force and library is self.library and row == self.row and (self.sequence or self.clip):
            return
        self.cancel()
        self.library, self.row = library, row
        self.clip = self.sequence = self.result = None
        self.set_controls()
        if library is None or row is None:
            self.view.clear()
            self.name.setText('')
            self.message.setText('No matching animations.' if library is not None else '')
            return
        self.name.setText(row.label.replace(' - Animation', ''))
        self.message.setText('Loading animation…')
        serial = self.serial
        shape = self.prop_shape
        assets = library.source.assets
        actor = self.actor if self.actor_for is assets else None

        def work(context):
            from koctool.codecs.motion import rotation_tracks
            clip = library.clip(row)
            motion = clip.motion()
            count = len(rotation_tracks(motion, legacy=clip.legacy))
            if count == 10 or clip.legacy and count == 17:
                from koctool.model.prop_animation import prepare
                sequence = prepare(assets, motion, clip.legacy, shape, context.cancelled)
                if sequence is None:
                    return None
                display = build_display(sequence.result, whole=True, center=sequence.center, radius=sequence.radius,
                                        thumbnails=False)
                return clip, sequence, actor, display, count
            if count not in (52, 53):
                return clip, None, actor, None, count
            current = actor
            if current is None:
                from koctool.model.edit_assembly import prepare_complete
                from koctool.model.move_preview_actors import actor_selection
                from koctool.model.wrestler_records import WrestlerRecords
                current = prepare_complete(assets, actor_selection(WrestlerRecords(assets), 0), context.cancelled)
                if current is None:
                    return None
            from koctool.model.move_sequence import MoveSequence
            sequence = MoveSequence((clip,), (motion,), {0: current}, cancelled=context.cancelled, mirror_bounds=True)
            first = dict(sequence.result, scene=dict(sequence.result['scene'], geometry_cache=sequence.at(0)))
            display = build_display(first, whole=True, center=sequence.center, radius=sequence.radius,
                                    thumbnails=False)
            return clip, sequence, current, display, count

        def done(value):
            if serial != self.serial or value is None:
                return
            self.job = None
            clip, sequence, actor, display, count = value
            self.clip, self.sequence = clip, sequence
            if actor is not None:
                self.actor, self.actor_for = actor, assets
            prop = bool(sequence is not None and getattr(sequence, 'result', {}).get('prop_preview'))
            if sequence is not None and display is not None:
                self.result = sequence.result
                self.view.set_scene(display.scene, display.binding, hidden=display.hidden)
                self.frame = 0.0
                self._updating = True
                self.slider.setRange(0, int(round(sequence.last_frame * 10)))
                self.slider.setValue(0)
                self._updating = False
                self.show_frame()
                end = sequence.last_frame
                detail = 'Shared clothing stream. ' if prop else \
                    'Missing final head track uses the model’s rest pose. ' if count == 52 else ''
                self.message.setText(f'{detail}Frames 0–{end:g} · {end / 60:.2f} s at 60 fps · {count} tracks.')
                if prop:
                    self.prop.blockSignals(True)
                    self.prop.clear()
                    for shape_id, text in zip(sequence.shapes, sequence.labels):
                        self.prop.addItem(text, shape_id)
                    self.prop.setCurrentIndex(max(0, self.prop.findData(sequence.shape)))
                    self.prop.blockSignals(False)
            else:
                self.view.clear()
                self.message.setText(f'This {count}-track stream has no verified preview skeleton. '
                                     'Native port, import and export are available.')
            self.set_controls()
            self.tab.update_buttons()
            if self.tab.autoplay and sequence is not None:
                self.tab.toggle(self.side, start_only=True)

        def failed(exc):
            if serial == self.serial:
                self.job = None
                self.view.clear()
                self.message.setText(str(exc))
                self.set_controls()
                self.tab.update_buttons()
        self.job = self.tab.page.run(work, done, failed, owners=(assets,))

    def _prop_changed(self, index):
        shape = self.prop.itemData(index)
        if shape is not None and shape != self.prop_shape:
            self.prop_shape = shape
            self.load(self.library, self.row, force=True)

    def set_controls(self):
        animated = self.sequence is not None
        prop = animated and bool(getattr(self.sequence, 'result', {}).get('prop_preview'))
        for widget in (self.play_button, self.stop_button, self.slider):
            widget.setEnabled(animated)
        self.mirror.setEnabled(animated and not prop)
        self.prop.setVisible(prop)
        set_icon(self.play_button, 'pause' if self.playing else 'play')
        self.export_button.setEnabled(self.clip is not None)
        if not animated:
            self.clock.setText('0 / 0')

    # ------------------------------------------------------------ playback
    def geometry_at(self, frame):
        if getattr(self.sequence, 'result', {}).get('prop_preview'):
            return self.sequence.at(frame)
        return self.sequence.at(frame, mirror=self.mirror.isChecked())

    def show_frame(self):
        if self.sequence is None:
            return
        frame = min(self.sequence.last_frame, max(0.0, self.frame))
        try:
            self.view.set_frame_geometry(self.geometry_at(frame))
        except Exception as exc:
            self.pause()
            self.message.setText(f'Playback stopped: {exc}')
            return
        self.clock.setText(f'{frame:.1f} / {self.sequence.last_frame:g}')
        self._updating = True
        self.slider.setValue(int(round(frame * 10)))
        self._updating = False

    def _scrub(self, value):
        if self._updating or self.sequence is None:
            return
        self.tab.seek(self.side, value / 10)

    def start(self, now):
        if self.sequence is None:
            return
        if self.frame >= self.sequence.last_frame:
            self.frame = 0.0
        self.started, self.start_frame, self.playing = now, self.frame, True
        self.set_controls()

    def tick(self, now):
        if not self.playing or self.sequence is None:
            return
        end = max(1.0, float(self.sequence.last_frame))
        self.frame = (self.start_frame + (now - self.started) * 60) % end
        self.show_frame()

    def pause(self):
        if self.playing:
            self.playing = False
            self.set_controls()

    def stop(self):
        self.pause()
        self.frame = 0.0
        self.show_frame()

    def dispose(self):
        self.cancel()
        try:
            self.view.dispose()
        except Exception:
            pass


class AnimationsTab(PorterTab):
    def __init__(self, page):
        super().__init__(page)
        self.libraries = {'source': None, 'target': None}
        self.changes = None
        self.capacity = None
        self.target_for = self.source_for = None
        self.token_for = None
        self.autoplay = False
        self._jobs = {}
        self._timers = {}
        for side in ('source', 'target'):
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(120)
            timer.timeout.connect(page.guard(lambda s=side: self._load(s)))
            self._timers[side] = timer
        self.clock = QTimer(self)
        self.clock.setInterval(16)
        self.clock.timeout.connect(page.guard(self._tick))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # (no bar over the columns: the frames start where the other tabs' do, the Wrestlers page's distance under the
        # tab bar — the playback boxes are in the right frame, the 64 KB buffers in the page bar's More…)
        self.linked = QCheckBox('Play both together')
        self.linked.setToolTip('Play, pause and scrub the source and target previews in step')
        self.linked.toggled.connect(page.guard(lambda *_: self.stop()))
        self.autoplay_box = QCheckBox('Autoplay')
        self.autoplay_box.setToolTip('Start playback as soon as an animation loads')
        self.autoplay_box.toggled.connect(page.guard(lambda on: setattr(self, 'autoplay', on)))

        self.source_list = Browser('SOURCE ANIMATIONS', 'Search animation ID / bank')
        self.source_list.current_changed.connect(page.guard(lambda _: self._queue('source')))
        self.panes = {'source': AnimationPane(self, 'source'), 'target': AnimationPane(self, 'target')}
        centre = side_by_side(framed(self.panes['source']), framed(self.panes['target']))

        self.target_list = Browser('TARGET ANIMATIONS', 'Search animation ID / bank')
        self.target_list.current_changed.connect(page.guard(lambda _: self._queue('target')))
        actions = Card(padding=FRAME_PADDING, spacing=6)
        actions.add(label('PORT', 'section'))
        self.replace_button = button('Replace Selected', 'arrow-right', variant='primary', clicked=page.guard(self.replace),
                                     tooltip='Convert the source animation for this game and replace the selected '
                                             f'target animation.\n{NOTE}')
        actions.add(self.replace_button)
        self.add_button = button('Add As New Animation', 'plus', clicked=page.guard(self.add_new),
                                 tooltip='Append the converted source animation as a new animation ID, using the '
                                         'selected target animation as its template. New IDs keep every existing '
                                         'animation; the selected target animation supplies the playback metadata.')
        actions.add(self.add_button)
        self.import_button = button('Replace From File…', 'upload', clicked=page.guard(self.import_file),
                                    tooltip='Replace the selected target animation from FBX, glTF/GLB, BVH or MVS '
                                            f'(Blender converts external formats).\n{NOTE}')
        actions.add(self.import_button)
        actions.add(label('PLAYBACK', 'section'))
        actions.add(self.linked)
        actions.add(self.autoplay_box)
        right = column(self.target_list, actions, spacing=FRAME_GAP)
        layout.addWidget(three_columns(self.source_list, centre, right), 1)
        self.update_buttons()

    # ----------------------------------------------------------------- sync
    def sync(self):
        page = self.page
        target = page.target.assets if page.target else None
        source = page.source.assets if page.source else None
        token = page.target.token if page.target else None
        if target is not None and (target is not self.target_for or token != self.token_for):
            self.target_for, self.token_for = target, token
            self._build_library('target')
        elif target is None:
            self.target_for = None
        if source is not self.source_for:
            self.source_for = source
            if source is not None:
                self._build_library('source')
            else:
                self.libraries['source'] = None
                self.source_list.clear()            # (the load shows in the window's task indicator)
                self.panes['source'].clear()
        source_name = GAME_SHORT.get(page.source.serial, '') if page.source else ''
        target_name = GAME_SHORT.get(page.target.serial, '') if page.target else ''
        self.panes['source'].caption.setText(f'SOURCE · {source_name}'.upper() if source_name else 'SOURCE')
        self.panes['target'].caption.setText(f'TARGET · {target_name}'.upper() if target_name else 'TARGET')
        self.source_list.title.setText(f'SOURCE ANIMATIONS · {source_name}'.upper() if source_name else 'SOURCE ANIMATIONS')
        self.target_list.title.setText(f'TARGET ANIMATIONS · {target_name}'.upper() if target_name else 'TARGET ANIMATIONS')
        self.update_buttons()

    def on_saved(self):
        if self.changes is not None:
            self.changes.accept()
            self._statuses()

    def on_hidden(self):
        self.stop()

    def shutdown(self):
        self.clock.stop()
        for job in self._jobs.values():
            if job is not None:
                job.cancel()
        for pane in self.panes.values():
            pane.dispose()

    def _build_library(self, side):
        page = self.page
        job = self._jobs.get(f'library-{side}')
        if job is not None:
            job.cancel()
        if side == 'source':
            state = page.source
            assets, path, edits, files = state.assets, state.path, dict(state.edits), dict(state.files)
        else:   # (the project as the drafts make it)
            assets, path = page.target.assets, self.session.current_iso_path
            edits, files = page.working_edits(), page.working_files()
        previous = self.changes
        drafts = page.has_drafts()
        browser = self.source_list if side == 'source' else self.target_list

        def work(context):
            from koctool.model.animation_library import AnimationLibrary
            from koctool.model.wrestler_import import Source, snapshot
            library = AnimationLibrary(Source(snapshot(assets), path, edits, files))
            changes = capacity = None
            if side == 'target':
                from koctool.model.animation_changes import AnimationChanges
                from koctool.model.legacy_motion_buffer import capacity as buffer_capacity
                changes = AnimationChanges(library)
                if previous is not None and drafts:     # (the baseline: the project without the drafts)
                    changes.saved = dict(previous.saved)
                try:
                    capacity = buffer_capacity(assets.executable, assets.profile)
                except ValueError:
                    capacity = 0
            return library, changes, capacity

        def done(value):
            current = self.source_for if side == 'source' else self.target_for
            if current is not assets:
                return
            library, changes, capacity = value
            self.libraries[side] = library
            if side == 'target':
                self.changes, self.capacity = changes, capacity
            select = KEEP if side == 'target' else None
            if side == 'target' and getattr(self, 'pending_select', None) is not None:
                select = next((i for i, row in enumerate(library.rows)
                               if (row.bank, row.identity) == self.pending_select), KEEP)
                self.pending_select = None
            # (the label is the bank / animation ID: no ID line on the hover)
            browser.set_rows([Row(i, row.label.replace(' - Animation', '')) for i, row in enumerate(library.rows)],
                             select=select, emit=False)
            if side == 'target':
                self._statuses()
            self._queue(side, force=True)
            self.update_buttons()
        self._jobs[f'library-{side}'] = page.run(work, done, owners=(assets,))

    def _statuses(self):
        library, changes = self.libraries['target'], self.changes
        if library is None or changes is None:
            return
        self.target_list.set_status({i: changes.status(row) for i, row in enumerate(library.rows)
                                     if (row.bank, row.identity) in changes.current or
                                     (row.bank, row.identity) in changes.saved})

    def _queue(self, side, force=False):
        if force:
            self.panes[side].row = None
        self._timers[side].start()

    def _load(self, side):
        library = self.libraries[side]
        browser = self.source_list if side == 'source' else self.target_list
        index = browser.current_key()
        row = library.rows[index] if library is not None and index is not None and index < len(library.rows) else None
        self.panes[side].load(library, row)
        self.update_buttons()

    # ------------------------------------------------------------ playback
    def _panes(self, side=None):
        if side is None or self.linked.isChecked():
            return list(self.panes.values())
        return [self.panes[side]]

    def toggle(self, side, start_only=False):
        panes = [p for p in self._panes(side) if p.sequence is not None]
        if not panes:
            return
        if any(p.playing for p in panes):
            if start_only:
                return
            for pane in panes:
                pane.pause()
        else:
            now = time.perf_counter()
            if self.linked.isChecked():
                frame = self.panes[side].frame
                for pane in panes:
                    pane.frame = min(frame, pane.sequence.last_frame)
            for pane in panes:
                pane.start(now)
            self.clock.start()

    def seek(self, side, frame):
        for pane in self._panes(side):
            pane.pause()
            if pane.sequence is not None:
                pane.frame = min(frame, pane.sequence.last_frame)
                pane.show_frame()

    def stop(self, side=None):
        for pane in self._panes(side):
            pane.stop()

    def _tick(self):
        now = time.perf_counter()
        playing = False
        for pane in self.panes.values():
            if pane.playing:
                pane.tick(now)
                playing = True
        if not playing:
            self.clock.stop()

    # -------------------------------------------------------------- actions
    def update_buttons(self):
        page = self.page
        source, target = self.panes['source'], self.panes['target']
        idle = not page.porting and page.target_ready()
        # A pane can keep its last clip after a list refresh clears its row; both are required.
        both = (source.clip is not None and target.clip is not None
                and source.row is not None and target.row is not None)
        self.replace_button.setEnabled(idle and both)
        supported = add_supported()
        self.add_button.setVisible(supported)
        self.add_button.setEnabled(idle and both and supported)
        self.import_button.setEnabled(idle and target.clip is not None)
        self.replace_button.setText('Porting…' if page.porting else 'Replace Selected')

    def buffer_state(self):
        """More… › the Red/Green animation buffers: (shown, enabled, text) — offered while they are the retail 16 KB,
        else what they are (disabled)."""
        page = self.page
        if page.target is None or page.target.serial == MODERN or self.capacity is None:
            return False, False, ''
        if self.capacity == 0x4000:
            return True, not page.porting and page.target_ready(), 'Use 64 KB animation buffers (retail 16 KB)'
        return True, False, ('64 KB animation buffers enabled' if self.capacity == 0x10000 else
                             'Animation buffers patched by another tool')

    def _converted(self):
        clip = self.panes['source'].clip
        legacy = self.libraries['target'].legacy

        def convert():
            from koctool.codecs.motion import convert_motion
            return convert_motion(clip.raw, source_legacy=clip.legacy, target_legacy=legacy, target_capacity=0x10000)[0]
        return convert

    def replace(self):
        if not self.replace_button.isEnabled():
            return
        pane = self.panes['target']
        row, source_label = pane.row, self.panes['source'].row.label
        self.stop()
        self._commit(f'Replace {row.label}', row, self._converted(),
                     f'Replaced {row.label} with {source_label}.')

    def import_file(self):
        pane = self.panes['target']
        if pane.clip is None or self.page.porting:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Import Animation into the Selected Target',
                                              '', 'Animations (*.fbx *.glb *.gltf *.bvh *.mvs)')
        if not path:
            return
        prop = bool(pane.result and pane.result.get('prop_preview'))
        if Path(path).suffix.lower() != '.mvs' and (pane.sequence is None or pane.actor is None or prop):
            pane.message.setText('Select a wrestler animation before importing an external animation.')
            return
        clip = pane.clip
        scene = pane.actor['scene'] if pane.sequence is not None and pane.actor is not None and not prop else None

        def payload():
            from koctool.model.animation_exchange import import_animation
            return import_animation(path, clip, scene, target_capacity=0x10000)
        self.stop()
        self._commit(f'Import {Path(path).name}', pane.row, payload, f'Imported {Path(path).name} into {pane.row.label}.')

    @staticmethod
    def _fresh_library(context, target):
        """A library on exactly the project snapshot this port is staged against (rebase-safe)."""
        from koctool.model.animation_library import AnimationLibrary
        from koctool.model.wrestler_import import Source, snapshot
        return AnimationLibrary(Source(snapshot(target), context.iso, context.edits, context.files))

    def _commit(self, text, row, producer, notice):
        def job(context, target):
            context.progress('Converting and validating the animation…')
            payload = producer()
            current = self._fresh_library(context, target)
            key, edit, plan, exe = current.prepare_replace(row, payload)
            edits = {key: edit}
            expanded = exe != target.executable
            result = PortResult(text, edits, {key: plan}, refreshed_assets(target, edits, exe),
                                notice + (' 64 KB animation buffers enabled.' if expanded else ''))
            return add_executable(result, target, exe)
        self.page.port(text, job)

    def add_new(self):
        if not self.add_button.isEnabled():
            return
        template = self.panes['target'].row
        if template is None or self.panes['source'].row is None:
            self.update_buttons()
            return
        source_label = self.panes['source'].row.label
        convert = self._converted()
        self.stop()

        def job(context, target):
            context.progress('Converting the animation and appending a new ID…')
            payload = convert()
            library = self._fresh_library(context, target)
            try:
                staged = library.prepare_add(payload, template)
            except NotImplementedError as exc:
                raise ValueError(str(exc) or 'Adding animations is not available for this game yet.') from exc
            edits, files, exe = staged_triplet(staged, target)
            row = staged[2] if isinstance(staged, tuple) and len(staged) == 3 and hasattr(staged[2], 'identity') \
                else None
            label_text = row.label.split(' - ')[0] if row is not None else 'a new ID'
            result = PortResult(f'Add {source_label}', edits, files, refreshed_assets(target, edits, exe),
                                f'Added {source_label} as animation {label_text} (template {template.label}).')
            if row is not None:
                result.after_commit = lambda: setattr(self, 'pending_select', (row.bank, row.identity))
            return add_executable(result, target, exe)
        self.page.port(f'Adding {source_label}', job)

    def expand_buffers(self):
        if self.page.porting:
            return

        def job(context, target):
            from koctool.model.legacy_motion_buffer import install
            exe = install(target.executable, target.profile)
            result = PortResult('Enable 64 KB animation buffers', {}, {}, refreshed_assets(target, {}, exe),
                                '64 KB animation buffers enabled. Start the rebuilt game fresh.')
            return add_executable(result, target, exe)
        self.page.port('Expanding the animation buffers', job)

    def export(self, side):
        pane = self.panes[side]
        if pane.clip is None:
            return
        from koctool.model.animation_exchange import FORMATS, export_animation
        prop = bool(pane.result and pane.result.get('prop_preview'))
        external = pane.sequence is not None and not prop
        extension = '.fbx' if external else '.mvs'
        filters = ';;'.join(f'{name} ({pattern})' for name, pattern in (FORMATS if external else FORMATS[-1:]))
        name = pane.row.label.split(' - ')[0].replace(':', '-') + extension
        path, _ = QFileDialog.getSaveFileName(self, 'Export Animation', name, filters)
        if not path:
            return
        clip = pane.clip
        scene = pane.actor['scene'] if external and pane.actor is not None else None
        pane.message.setText('Exporting…')

        def done(_):
            pane.message.setText(f'Exported {Path(path).name}')

        def failed(exc):
            pane.message.setText(str(exc))
        self.page.run(lambda context: export_animation(path, clip, scene), done, failed)
