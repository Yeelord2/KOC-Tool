"""The Wrestlers page's 3D preview: appearance with the native stance, and the
inline move animation player (frame = start + elapsed × 60, like the legacy
archive motion preview), with the move's voice cues and animation export."""
import copy
import time
from concurrent.futures import CancelledError
from pathlib import Path

from PyQt6.QtCore import QObject, Qt, QTimer
from PyQt6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QMenu, QSlider, QStackedWidget, QToolButton,
                             QVBoxLayout, QWidget)

from koctool.qt.tasks import run_task
from koctool.qt.widgets import EmptyState, label, tool_button

MOVE_TURN = -45.0               # move previews (every game): a raised three-quarter view, the wrestler
MOVE_TILT = 12.0                # facing front-left; degrees turned and looking down


class SerialJobs(QObject):
    """One preview job at a time (they share mutable asset caches); newest request per lane wins."""

    def __init__(self, parent=None, *, idle=None):
        super().__init__(parent)
        self.queue = []
        self.running = None
        self.running_lane = None
        self.idle = idle              # called when nothing is queued or running

    def submit(self, lane, work, done=None, failed=None):
        self.queue = [job for job in self.queue if job[0] != lane]
        self.queue.append((lane, work, done, failed))
        if self.running is not None and self.running_lane == lane:
            self.running.cancel()
        self._next()

    def cancel(self, lane=None):
        self.queue = [job for job in self.queue if lane is not None and job[0] != lane]
        if self.running is not None and (lane is None or self.running_lane == lane):
            self.running.cancel()
        if self.running is None and not self.queue and self.idle:
            self.idle()

    @property
    def busy(self):
        return self.running is not None

    def _next(self):
        if self.running is not None:
            return
        if not self.queue:
            if self.idle:
                self.idle()
            return
        lane, work, done, failed = self.queue.pop(0)

        def on_failed(exc):
            if failed and not isinstance(exc, CancelledError):
                failed(exc)

        def finished():
            self.running = None
            self.running_lane = None
            QTimer.singleShot(0, self._next)
        self.running_lane = lane
        self.running = run_task(work, done=done, failed=on_failed, finished=finished)


class PreviewPanel(QWidget):
    """ModelView + standard toolbar + animation transport."""

    def __init__(self, page, parent=None, *, jobs=None, models=True):
        super().__init__(parent)
        self.page = page
        self.models = models          # the open-in-the-Model-viewer corner icon (not in a dialog)
        self.titles = True            # a move's name over its animation (not where the page's bar names the move)
        self.jobs = jobs or SerialJobs(self, idle=lambda: page.window.show_task(None))
        self.view = None
        self.mode = None            # 'appearance' | 'move'
        self.owner = None           # the wrestler (page.current) of the move shown
        self.sequence = None        # MoveSequence or stance pose
        self.stance = None          # (motion, pose)
        self.items = ()
        self.player = None          # PCMPlayer for voice cues
        self.audio_loop = 0
        self.playing = False
        self.started = 0.0
        self.start_frame = 0.0
        self.frame = 0.0
        self.last_frame = 1.0
        self.animate_stance = True
        self.generation = 0
        self.scene_key = None
        self._stance_cache = {}
        self._actor_cache = (None, {})
        self._sequence_cache = {}
        self.timer = QTimer(self)
        # Playback is paced by the display: each finished frame (frameSwapped) asks for the next one, so poses
        # land evenly on the screen's refresh. The timer only restarts playback if frames stop arriving.
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self._last_tick = 0.0
        # Posed geometry of the current clip (modelview.PoseCache): playback only has to draw.
        from koctool.qt.modelview import PoseCache
        self.poses = PoseCache()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(6)
        # The move's name for a move; no title for an appearance: the name is in the page's bar above (the user,
        # 2026-10-20: "remove the wrestler name above the model preview. That is already in the bar above it").
        self.title = label('', 'h2')
        self.title.setMinimumWidth(40)
        self.title.hide()
        head.addWidget(self.title, 1)
        head.addStretch(1)
        self.mode_badge = label('', 'badge')
        head.addWidget(self.mode_badge)
        self.stance_box = QCheckBox('Stance')
        self.stance_box.setToolTip('Play the wrestler\'s native neutral stance animation')
        self.stance_box.setChecked(True)
        self.stance_box.toggled.connect(self._toggle_stance)
        head.addWidget(self.stance_box)
        outer.addLayout(head)
        self.stack = QStackedWidget()
        self.empty = EmptyState('cube', 'No Preview', 'Select a wrestler to preview their appearance.')
        self.stack.addWidget(self.empty)
        self.view_host = QWidget()
        self.view_layout = QVBoxLayout(self.view_host)
        self.view_layout.setContentsMargins(0, 0, 0, 0)
        self.stack.addWidget(self.view_host)
        outer.addWidget(self.stack, 1)
        self.toolbar_host = QVBoxLayout()
        outer.addLayout(self.toolbar_host)
        # Animation transport ---------------------------------------------------
        self.transport = QWidget()
        transport = QVBoxLayout(self.transport)
        transport.setContentsMargins(0, 0, 0, 0)
        transport.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.play_button = tool_button('play', 'Play / pause (Space)', self.toggle)
        self.stop_button = tool_button('stop', 'Stop and rewind', self.stop)
        self.loop = QCheckBox('Loop')
        self.loop.setChecked(True)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderMoved.connect(self._scrub)
        self.slider.sliderPressed.connect(self.pause)
        self.frame_label = label('0 / 0', 'mono')
        self.frame_label.setMinimumWidth(92)
        self.frame_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        # Export: one button whose menu lists the clips and the target games.
        self.export_button = tool_button('download', 'Export an animation clip (MVS, FBX, glTF or BVH)')
        self.export_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.export_menu = QMenu(self.export_button)
        self.export_menu.aboutToShow.connect(self._fill_export_menu)
        self.export_button.setMenu(self.export_menu)
        for widget in (self.play_button, self.stop_button, self.loop):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(self.frame_label)
        row.addWidget(self.export_button)
        transport.addWidget(self.slider)
        transport.addLayout(row)
        outer.addWidget(self.transport)
        # A fixed two-line block: a longer or shorter note never moves the view or the controls.
        from koctool.qt.preview import fixed_lines
        self.status = fixed_lines(label('', 'faint', wrap=True), 2)
        self.status.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        outer.addWidget(self.status)
        self._set_transport(False)

    # ---------------------------------------------------------------- view
    def ensure_view(self):
        if self.view is not None:
            return self.view
        from koctool.qt.modelview import ModelPanel, ModelView
        from koctool.qt.parts_overlay import models_button
        self.view = ModelView()
        self.view.set_option('horizontal', True)
        self.view.frameSwapped.connect(self._swapped)
        self.view_layout.addWidget(self.view, 1)
        # The 3D views' one row of controls, and the open-in-the-Model-viewer corner icon (the user, 2026-10-20:
        # "Change all the buttons under the viewer ... Include the open in viewer button in the bottom right corner").
        self.toolbar_host.addWidget(ModelPanel.toolbar(self.view))
        if self.models:
            self.model_button = models_button(self.page.window, self.view, self.model_name)
        return self.view

    def model_name(self):
        """The Model viewer's title for what is shown: the name in the page's bar (and the move's)."""
        owner = getattr(self.page, 'name_label', None)
        name = owner.text() if owner is not None else ''
        if self.mode == 'move' and self.title.text():
            return f'{name} · {self.title.text()}' if name else self.title.text()
        return name

    def show_message(self, title, body=''):
        self.empty.set_text(title, body)
        self.stack.setCurrentWidget(self.empty)

    def set_status(self, text):
        self.status.setText(text or '')

    # ------------------------------------------------------------ requests
    def cancel(self):
        self.generation += 1
        self.jobs.cancel()
        self.poses.cancel()
        self.pause()

    def show_appearance(self, model, state, title, *, entrance=False):
        """Render ``state`` (complete assembly) and start the stance loop."""
        self.mode = 'appearance'
        self.pause()
        self._set_transport(False)
        self.title.setText('')
        self.title.hide()                           # (the name is in the page's bar)
        self.mode_badge.setText('Entrance' if entrance else 'Match')
        self.stance_box.setVisible(True)
        generation = self.generation = self.generation + 1
        animate = self.animate_stance
        assets = model.assets
        state = copy.deepcopy(state)
        # The head's glasses layer is shown only when this appearance wears sunglasses; blood never is.
        try:
            glasses = bool(state.mask_enabled[1 if entrance else 0])
        except (AttributeError, IndexError, TypeError):
            glasses = False
        source_args = (model.iso, model.edits, model.files)
        cache = self._stance_cache
        self.set_status('Preparing the model…')
        self.page.window.show_task('Preparing wrestler preview…')

        def work(context):
            result = assets.prepare(state, context.cancelled, complete=True)
            if result is None or context.cancelled.is_set():
                raise CancelledError()
            stance = None
            if animate:
                try:
                    stance = _prepare_stance(assets, result, state, source_args, cache, context.cancelled)
                except (ValueError, OSError, IndexError, KeyError) as exc:
                    stance = exc
            return result, stance

        def done(value):
            if generation != self.generation:
                return
            result, stance = value
            self._show_result(result, stance, glasses)

        def failed(exc):
            if generation != self.generation:
                return
            self.show_message('Preview Unavailable', str(exc))
            self.set_status(str(exc))
        self.jobs.submit('preview', work, done, failed)

    def _show_result(self, result, stance, glasses=False):
        from koctool.model.texture_binding import bind, default_hidden
        view = self.ensure_view()
        scene = result['scene']
        binding = bind(scene, scene['automatic_result'][0])
        self.stance = None
        geometry = scene['geometry_cache']
        if stance is not None and not isinstance(stance, Exception):
            motion, pose, first = stance
            self.stance = (motion, pose)
            geometry = first
        keep = self.scene_key == 'appearance' and view.scene is not None
        view.default_turn = 0.0            # appearances face the camera, level (move previews turn and raise it)
        view.default_tilt = None
        view.set_scene(dict(scene, geometry_cache=geometry), binding, keep_camera=keep,
                       hidden=default_hidden(scene, show_glasses=glasses))
        self.scene_key = 'appearance'
        self.stack.setCurrentWidget(self.view_host)
        note = view.summary()
        if isinstance(stance, Exception):
            note += f' · Stance unavailable: {stance}'
        self.set_status(note)
        if self.stance is not None:
            self.last_frame = max(1.0, float(self.stance[0].last_frame))
            self.frame = 0.0
            self.play()

    def show_move(self, model, state, index, value, values, name, *, autoplay=False, selector=None):
        """Load a move's animation clips for the selected wrestler (and the native opponents).

        ``selector`` previews a native move directly: KOC2 (family, move ID)."""
        self.mode = 'move'
        self.owner = getattr(self.page, 'current', None)      # whose move this is
        self.pause()
        self._close_audio()
        self.stance = None
        self.stance_box.setVisible(False)
        self.title.setText(name)
        self.title.setVisible(self.titles)
        self.mode_badge.setText('Move')
        generation = self.generation = self.generation + 1
        values = {key: int(v) for key, v in values.items()}
        state = copy.deepcopy(state)
        state.active = 4
        assets = model.assets
        records = model.records
        source_args = (model.iso, model.edits, model.files)
        cache_key = (id(assets), repr(state))
        actor_cache = dict(self._actor_cache[1]) if self._actor_cache[0] == cache_key else {}
        key = (cache_key, index, value, tuple(sorted(values.items())), selector)
        cached = self._sequence_cache.get(key)
        # The controls stay where they are while the next move loads (disabled), so nothing jumps.
        self._set_transport(True, enabled=False)
        if cached is not None:
            self._show_sequence(cached, autoplay)
            return
        self.set_status('Loading move animation…')
        self.page.window.show_task(f'Loading {name}…')

        def work(context):
            from koctool.model.edit_assembly import prepare_complete
            from koctool.model.move_preview import clips
            from koctool.model.move_preview_actors import actor_selection
            from koctool.model.move_sequence import MoveSequence
            from koctool.model.wrestler_import import Source
            source = Source(assets, *source_args)
            details = records.details
            items, warning = clips(source, details, index, value, values, selector=selector)
            context.check()
            if not items:
                raise ValueError('No direct animation clips were found for this move.')
            results = {}
            for actor in sorted({c.actor or 0 for c in items if not c.auxiliary}):
                context.check()
                actor_state = state if actor == 0 else actor_selection(records, actor)
                actor_state.active = 4
                results[actor] = actor_cache.get(actor) or prepare_complete(assets, actor_state, context.cancelled)
                if results[actor] is None:
                    raise CancelledError()
            motions = tuple(c.motion() for c in items)
            sequence = MoveSequence(items, motions, results, cancelled=context.cancelled)
            if any(c.auxiliary for c in items):
                warning += ' Separate prop animations are not displayed.'
            from koctool.model.move_preview_audio import prepare_voice_track
            try:
                audio = prepare_voice_track(source, details, sequence, index, values, context.cancelled)
            except (ValueError, OSError, IndexError) as exc:
                audio = None
                warning += ' Voice preview: ' + str(exc)
            from koctool.model.texture_binding import bind
            scene = sequence.result['scene']
            binding = bind(scene, scene['automatic_result'][0])
            try:
                glasses = bool(state.mask_enabled[0])
            except (AttributeError, IndexError, TypeError):
                glasses = False
            return dict(items=items, warning=warning.strip(), sequence=sequence, audio=audio,
                        actors=results, binding=binding, name=name, glasses=glasses)

        def done(payload):
            if generation != self.generation:
                return
            self._actor_cache = (cache_key, {**actor_cache, **payload['actors']})
            self._sequence_cache[key] = payload
            while len(self._sequence_cache) > 2:
                self._sequence_cache.pop(next(iter(self._sequence_cache)))
            self._show_sequence(payload, autoplay)

        def failed(exc):
            if generation != self.generation:
                return
            self.sequence = None
            self.show_message('Move Preview Unavailable', str(exc))
            self.set_status(str(exc))
        self.jobs.submit('preview', work, done, failed)

    def _show_sequence(self, payload, autoplay):
        view = self.ensure_view()
        sequence = payload['sequence']
        self.sequence = sequence
        self.items = payload['items']
        scene = sequence.result['scene']
        from koctool.model.texture_binding import default_hidden
        view.set_scene(dict(scene, geometry_cache=sequence.at(0)), payload['binding'],
                       hidden=default_hidden(scene, show_glasses=payload.get('glasses', False)))
        view.set_bounds(sequence.center, sequence.radius)
        # Every game shows its move previews from a raised three-quarter view.
        view.reset_camera(turn=MOVE_TURN, tilt=MOVE_TILT)
        self.scene_key = ('move', id(sequence))
        self.stack.setCurrentWidget(self.view_host)
        self.last_frame = max(1.0, float(sequence.last_frame))
        self.frame = 0.0
        audio = payload['audio']
        self._close_audio()
        if audio:
            from koctool.qt.audio import PCMPlayer
            self.player = PCMPlayer(audio[0], audio[1])
        self._set_transport(True)
        self.set_status(payload['warning'])
        self.poses.reset(sequence, self.last_frame)
        self._show_frame(0.0)
        if autoplay:
            self.play()

    # -------------------------------------------------------------- stance
    def _toggle_stance(self, on):
        self.animate_stance = on
        if self.mode == 'appearance':
            self.page.request_preview(force=True)

    # ------------------------------------------------------------ playback
    def _set_transport(self, visible, enabled=None):
        """Show the animation controls (move previews) or hide them (appearance); ``enabled`` defaults to
        ``visible``."""
        if self.transport.isHidden() == visible:
            self.transport.setVisible(visible)
        enabled = visible if enabled is None else enabled
        for widget in (self.play_button, self.stop_button, self.slider, self.export_button):
            if widget.isEnabled() != enabled:
                widget.setEnabled(enabled)

    def toggle(self):
        if self.playing:
            self.pause()
        else:
            self.play()

    def play(self):
        if self.mode == 'move' and self.sequence is None:
            return
        if self.mode == 'appearance' and self.stance is None:
            return
        if self.frame >= self.last_frame:
            self.frame = 0.0
        self.playing = True
        self.started = time.perf_counter()
        self.start_frame = self.frame
        self.audio_loop = 0
        self._sync_audio(self.frame)
        self.timer.start()
        from koctool.qt.widgets import set_icon
        set_icon(self.play_button, 'pause')

    def pause(self):
        self.playing = False
        self.timer.stop()
        if self.player is not None and self.player.playing:
            self.player.pause()
        from koctool.qt.widgets import set_icon
        set_icon(self.play_button, 'play')

    def stop(self):
        self.pause()
        self._show_frame(0.0)

    def _scrub(self, position):
        self.pause()
        self._show_frame(position / 1000 * self.last_frame)

    def _sync_audio(self, frame):
        if self.player is None:
            return
        try:
            self.player.seek(frame / 60)
            if not self.player.playing:
                self.player.play()
        except Exception as exc:
            self._close_audio()
            self.set_status('Voice playback unavailable: ' + str(exc))

    def _close_audio(self):
        if self.player is not None:
            try:
                self.player.stop()
            except Exception:
                pass
        self.player = None

    MIN_TICK = 0.006                            # at most ~165 poses a second, even without vsync

    def _swapped(self):
        if not self.playing:
            return
        wait = self.MIN_TICK - (time.perf_counter() - self._last_tick)
        if wait > 0:
            QTimer.singleShot(int(wait * 1000) + 1, self._tick)
        else:
            self._tick()

    def _tick(self):
        if not self.playing:
            return
        if not self.isVisible():
            return
        now = time.perf_counter()
        if now - self._last_tick < self.MIN_TICK * 0.9:     # a frame swap and the watchdog arrived together
            return
        self._last_tick = now
        frame = self.start_frame + (time.perf_counter() - self.started) * 60
        if frame >= self.last_frame:
            if self.mode == 'appearance' or self.loop.isChecked():
                cycle = int(frame / max(1.0, self.last_frame))
                frame %= max(1.0, self.last_frame)
                if cycle != self.audio_loop:
                    self.audio_loop = cycle
                    self._sync_audio(frame)
            else:
                frame = self.last_frame
                self.pause()
        self._show_frame(frame)

    def _show_frame(self, frame):
        self.frame = max(0.0, min(self.last_frame, frame))
        if self.view is None:
            return
        if self.mode == 'move' and self.sequence is not None:
            self.view.set_frame_geometry(self.poses.at(self.sequence, self.frame, self.last_frame))
            self.slider.blockSignals(True)
            self.slider.setValue(int(self.frame / max(1.0, self.last_frame) * 1000))
            self.slider.blockSignals(False)
            self.frame_label.setText(f'{self.frame:6.1f} / {self.last_frame:g}')
        elif self.mode == 'appearance' and self.stance is not None:
            self.view.set_frame_geometry(self.poses.at(self.stance[1], self.frame, self.last_frame))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and self.mode == 'move':
            self.toggle()
        else:
            super().keyPressEvent(event)

    # -------------------------------------------------------------- export
    TARGETS = ('KOC Red', 'KOC Green', 'KOC2')

    def _fill_export_menu(self):
        """One entry per clip (a submenu per clip when the move has several), each offering the target games."""
        menu = self.export_menu
        menu.clear()
        if self.sequence is None or not self.items:
            menu.addAction('No animation loaded').setEnabled(False)
            return
        own = 2 if self.page.session.is_koc2 else 0
        order = (own,) + tuple(i for i in range(len(self.TARGETS)) if i != own)
        for index, clip in enumerate(self.items):
            host = menu if len(self.items) == 1 else menu.addMenu(clip.label)
            if len(self.items) == 1:
                host.addSection(clip.label)
            for target in order:
                host.addAction(f'For {self.TARGETS[target]}…', lambda i=index, g=target: self.export(i, g))

    def export(self, index, target_index):
        if self.sequence is None or not 0 <= index < len(self.items):
            return
        from koctool.model.animation_exchange import FORMATS
        clip = self.items[index]
        target = self.TARGETS[target_index]
        legacy = target_index != 2
        filters = ';;'.join(f'{name} ({pattern})' for name, pattern in (FORMATS[-1], *FORMATS[:-1]))
        path, _ = QFileDialog.getSaveFileName(self, 'Export Animation', 'animation-' + target.replace(' ', '-') + '.mvs',
                                              filters)
        if not path:
            return
        scene = self.sequence.poses[index].scene if index in self.sequence.poses else None
        self.export_button.setEnabled(False)
        self.set_status('Converting and checking the animation…')

        def work(context):
            from koctool.codecs.motion import convert_motion
            from koctool.model.animation_exchange import export_animation
            if Path(path).suffix.lower() == '.mvs':
                raw, info = convert_motion(clip.raw, source_legacy=clip.legacy, target_legacy=legacy)
                Path(path).write_bytes(raw)
                return (f'Exported for {target}: {info.tracks} tracks, {info.frames} frames. Move instructions '
                        'and metadata are separate from the animation stream.')
            export_animation(path, clip, scene)
            return 'Exported ' + Path(path).name

        def done(message):
            self.set_status(message)
            self.page.window.toast(message, 'success')

        def failed(exc):
            if not isinstance(exc, CancelledError):
                self.set_status(str(exc))
                self.page.window.error('Export Animation', str(exc))

        def finished():
            self.export_button.setEnabled(self.sequence is not None)
        run_task(work, done=done, failed=failed, finished=finished)

    # ------------------------------------------------------------- cleanup
    def reset_caches(self):
        self._stance_cache.clear()
        self._sequence_cache.clear()
        self._actor_cache = (None, {})
        self.poses.clear()

    def shutdown(self):
        self.cancel()
        self._close_audio()
        self.timer.stop()
        if self.view is not None:
            try:
                self.view.dispose()
            except Exception:
                pass

    def hideEvent(self, event):
        self.pause()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.mode == 'appearance' and self.stance is not None and not self.playing:
            self.play()


def _prepare_stance(assets, result, state, source_args, cache, cancelled):
    from koctool.model.move_pose import MovePose
    from koctool.model.stance_preview import stance_clip
    from koctool.model.wrestler_import import Source
    key = (id(assets.text), state.choices.get(1, 0))
    clip = cache.get(key)
    if clip is None:
        clip = stance_clip(Source(assets, *source_args), state)
        cache.clear()
        cache[key] = clip
    if cancelled.is_set():
        raise CancelledError()
    motion = clip.motion()
    pose = MovePose(result['scene'], motion, clip.legacy)
    return motion, pose, pose.at(0)
