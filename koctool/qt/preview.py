"""Preview panel for any decoded asset (``ArchivePreview.prepare_preview`` results).

Layout rule for every viewer: the viewport sits on top and keeps its size, controls follow it, and
descriptive text goes underneath in a fixed-height block — switching entries never moves or resizes
the viewport.
"""
import time

from PyQt6.QtCore import QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QListWidget,
                             QPlainTextEdit, QSizePolicy, QSlider, QSplitter, QStackedWidget, QTableWidget,
                             QTableWidgetItem, QToolTip, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.audio import AudioTransport
from koctool.qt.hexdoc import HexDocument
from koctool.qt.hexview import HexView
from koctool.qt.imageview import BackgroundButton, ImageView, display_image
from koctool.qt.modelview import ModelPanel, ModelView
from koctool.qt.widgets import EmptyState, enable_row_hover, label, set_icon, tool_button


def fixed_lines(widget, lines):
    """Fix a label's height to ``lines`` text lines (after its style sheet font is applied)."""
    widget.ensurePolished()
    widget.setFixedHeight(widget.fontMetrics().lineSpacing() * lines + 2)
    widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return widget


class ElidedLabel(QLabel):
    """Single-line label that elides instead of growing; the full text is the tooltip."""

    def __init__(self, text='', role=None, parent=None):
        super().__init__(parent)
        if role:
            self.setProperty('role', role)
        self.full = ''
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setText(text)

    def setText(self, text):
        self.full = text or ''
        self.setToolTip(self.full if self.full else '')
        self._elide()

    def text(self):
        return self.full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        metrics = self.fontMetrics()
        super().setText(metrics.elidedText(self.full, Qt.TextElideMode.ElideRight, max(10, self.width())))

    def sizeHint(self):
        hint = super().sizeHint()
        return QSize(60, hint.height())


class PaletteGrid(QWidget):
    """A fixed 16 × 16 palette grid: same size for 16- and 256-colour textures (and none)."""
    CELL = 11
    COLUMNS = 16

    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = []
        side = self.COLUMNS * (self.CELL + 1) + 1
        self.setFixedSize(side, side)
        self.setMouseTracking(True)

    def set_palette(self, colors):
        self.colors = list(colors or [])[:256]
        self.update()

    def _cell(self, index):
        step = self.CELL + 1
        return QRect(1 + (index % self.COLUMNS) * step, 1 + (index // self.COLUMNS) * step, self.CELL, self.CELL)

    def paintEvent(self, event):
        t = theme.tokens()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(t.surface_alt))
        empty = QColor(t.border)
        for index in range(self.COLUMNS * self.COLUMNS):
            rect = self._cell(index)
            if index < len(self.colors):
                color = self.colors[index]
                painter.fillRect(rect, QColor(color[0], color[1], color[2]))
            else:
                painter.setPen(QPen(empty, 1))
                painter.drawRect(rect.adjusted(0, 0, -1, -1))
        if not self.colors:
            painter.setPen(QColor(t.text_faint))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'No palette')
        painter.end()

    def mouseMoveEvent(self, event):
        step = self.CELL + 1
        x, y = int(event.position().x()) - 1, int(event.position().y()) - 1
        index = (y // step) * self.COLUMNS + x // step if x >= 0 and y >= 0 else -1
        if 0 <= index < len(self.colors) and x // step < self.COLUMNS:
            color = tuple(self.colors[index]) + (255,) * (4 - len(self.colors[index]))
            QToolTip.showText(event.globalPosition().toPoint(),
                              f'Index {index} (0x{index:02X}) · RGBA {color[0]} {color[1]} {color[2]} {color[3]}', self)
        else:
            QToolTip.hideText()


class PicturePanel(QWidget):
    """Texture viewport (fixed), palette grid (fixed) and the texture controls and details underneath."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.view = ImageView()
        layout.addWidget(self.view, 1)
        self.palette = PaletteGrid()
        layout.addWidget(self.palette, 0, Qt.AlignmentFlag.AlignHCenter)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.picker = QComboBox()
        self.picker.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.picker.currentIndexChanged.connect(self.show_picture)
        row.addWidget(self.picker, 1)
        row.addWidget(tool_button('maximize', 'Fit (double-click the picture toggles 1:1)', lambda: self.view.fit()))
        layout.addLayout(row)
        options = QHBoxLayout()
        self.ps2_alpha = QCheckBox('PS2 alpha')
        self.ps2_alpha.setToolTip('Show the raw PS2 alpha channel (0x80 = opaque); off doubles it for normal display')
        self.no_alpha = QCheckBox('Ignore alpha')
        for box in (self.ps2_alpha, self.no_alpha):
            box.toggled.connect(lambda _: self.show_picture(keep=True))
            options.addWidget(box)
        options.addStretch(1)
        # Behind transparent parts: the checkerboard or a colour (one choice for every picture view).
        self.background = BackgroundButton()
        options.addWidget(self.background)
        layout.addLayout(options)
        self.info = ElidedLabel('', 'faint')
        self.pixel = ElidedLabel('', 'faint')
        for widget in (self.info, self.pixel):
            layout.addWidget(fixed_lines(widget, 1))
        self.view.pixel_hovered.connect(self.pixel.setText)
        self.pictures, self.ps2 = [], True
        self.load([])

    def load(self, pictures, *, ps2=True):
        self.pictures, self.ps2 = list(pictures), ps2
        self.picker.blockSignals(True)
        self.picker.clear()
        for i, picture in enumerate(self.pictures):
            image = picture['pil_image']
            mode = picture.get('storage_mode') or image.mode
            self.picker.addItem(f'Picture {i + 1} of {len(self.pictures)} · {image.width}×{image.height} · {mode}')
        if not self.pictures:
            self.picker.addItem('No picture')
        self.picker.setEnabled(len(self.pictures) > 1)
        self.picker.blockSignals(False)
        self.show_picture()

    def show_picture(self, *_, keep=False):
        index = max(0, self.picker.currentIndex())
        self.pixel.setText('')
        if not self.pictures:
            self.view.clear()
            self.palette.set_palette([])
            self.info.setText('')
            return
        picture = self.pictures[min(index, len(self.pictures) - 1)]
        image = picture['pil_image']
        self.view.set_image(display_image(image, ps2_alpha=self.ps2_alpha.isChecked(),
                                          ignore_alpha=self.no_alpha.isChecked(), ps2=self.ps2),
                            image, keep_view=keep)
        palette = picture.get('palette') or []
        self.palette.set_palette(palette)
        mode = picture.get('storage_mode') or image.mode
        self.info.setText(f'{image.width} × {image.height} · {mode}'
                          + (f' · {len(palette)} palette colours' if palette else ''))


class ModelStage(QWidget):
    """One 3D viewport for models and animations.

    The viewport is on top; animations get a transport row (play, stop, loop, scrub, speed) under it,
    static models do not. View controls follow, and a parts overlay floats in the viewport's corner.
    """
    status_changed = pyqtSignal(str)

    def __init__(self, view=None, parent=None, *, compact=False):
        from koctool.qt.parts_overlay import PartsOverlay
        super().__init__(parent)
        self.view = view or ModelView()
        self.sequence = None
        self.playing = False
        self.parts = PartsOverlay(self.view)
        self.parts.hidden_changed.connect(self.view.set_hidden)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        layout.addWidget(self.view, 1)
        # Frame readout above the controls (like the audio player), so the scrub bar keeps its width.
        self.transport = QWidget()
        column = QVBoxLayout(self.transport)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(4)
        self.clock = label('', 'mono')
        column.addWidget(self.clock)
        row = QHBoxLayout()
        row.setSpacing(6)
        column.addLayout(row)
        self.play = tool_button('play', 'Play / pause', self.toggle)
        self.stop_button = tool_button('stop', 'Stop', self.stop)
        row.addWidget(self.play)
        row.addWidget(self.stop_button)
        self.loop = QCheckBox('Loop')
        self.loop.setChecked(True)
        row.addWidget(self.loop)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderMoved.connect(self.scrub)
        row.addWidget(self.slider, 1)
        self.speed = QComboBox()
        self.speed.addItems(['0.25×', '0.5×', '1×', '2×'])
        self.speed.setCurrentText('1×')
        self.speed.currentTextChanged.connect(lambda *_: self._restart_clock())
        row.addWidget(self.speed)
        layout.addWidget(self.transport)
        layout.addWidget(ModelPanel.toolbar(self.view, compact=compact))
        # Paced by the display (each finished frame asks for the next); the timer only restarts playback
        # if frames stop arriving. Poses come from a cache, so a frame costs only the draw.
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)
        self.view.frameSwapped.connect(self._swapped)
        self._last_tick = 0.0
        from koctool.qt.modelview import PoseCache
        self.poses = PoseCache()
        self.frame = 0.0
        self.view.status_changed.connect(self.status_changed)
        self._transport(False)

    def _transport(self, enabled):
        """Animations show the transport row; static models have none."""
        self.transport.setVisible(enabled)
        if not enabled:
            self.clock.setText('Frame — / —')
            self.slider.blockSignals(True)
            self.slider.setValue(0)
            self.slider.blockSignals(False)

    # --------------------------------------------------------------- content
    def show_model(self, scene, binding=None, *, hidden=None, keep_camera=False, entry=None):
        from koctool.model.texture_binding import default_hidden
        self.pause()
        self.sequence = None
        self.poses.clear()
        self._transport(False)
        moved = self.view.options.get('horizontal')
        self.view.options['horizontal'] = False
        hidden = default_hidden(scene) if hidden is None else set(hidden)
        self.view.set_scene(scene, binding, keep_camera=keep_camera and not moved, hidden=hidden)
        self.parts.load(scene, hidden, entry)

    def load(self, sequence, *, autoplay=True, keep_camera=False):
        from koctool.model.texture_binding import bind, default_hidden
        self.pause()
        keep = keep_camera and self.sequence is not None
        self.sequence = sequence
        self.poses.reset(sequence, sequence.last_frame)
        scene = dict(sequence.result['scene'], geometry_cache=self.poses.at(sequence, 0.0))
        automatic = scene.get('automatic_result')
        binding = bind(scene, automatic[0]) if automatic else None
        self.view.options['horizontal'] = True
        hidden = default_hidden(scene)
        self.view.set_scene(scene, binding, hidden=hidden, keep_camera=True)
        self.parts.load(scene, hidden)
        self.view.set_bounds(sequence.center, sequence.radius)
        if not keep:
            self.view.reset_camera()
        self._transport(True)
        self.set_frame(0)
        if autoplay:
            self.toggle()

    def unload(self):
        self.pause()
        self.sequence = None
        self.poses.clear()
        self._transport(False)
        self.view.clear()
        self.parts.load(None)

    clear = unload

    # -------------------------------------------------------------- playback
    def set_frame(self, frame):
        if not self.sequence:
            return
        self.frame = frame
        self.view.set_frame_geometry(self.poses.at(self.sequence, float(frame), self.sequence.last_frame))
        last = max(1.0, float(self.sequence.last_frame))
        self.slider.blockSignals(True)
        self.slider.setValue(int(frame / last * 1000))
        self.slider.blockSignals(False)
        self.clock.setText(f'Frame {frame:6.1f} / {self.sequence.last_frame:g}')

    def scrub(self, value):
        if self.sequence:
            self.pause()
            self.set_frame(value / 1000 * float(self.sequence.last_frame))

    def _rate(self):
        return float(self.speed.currentText().rstrip('×')) * 60

    def _restart_clock(self):
        self.started, self.start_frame = time.perf_counter(), self.frame

    def toggle(self):
        if not self.sequence:
            return
        if self.playing:
            self.pause()
            return
        if self.frame >= self.sequence.last_frame:
            self.set_frame(0)
        self._restart_clock()
        self.playing = True
        set_icon(self.play, 'pause')
        self.timer.start()

    def pause(self):
        self.playing = False
        self.timer.stop()
        set_icon(self.play, 'play')

    def stop(self):
        self.pause()
        self.set_frame(0)

    MIN_TICK = 0.006                            # at most ~165 poses a second, even without vsync

    def _swapped(self):
        if not self.playing:
            return
        wait = self.MIN_TICK - (time.perf_counter() - self._last_tick)
        if wait > 0:
            QTimer.singleShot(int(wait * 1000) + 1, self.tick)
        else:
            self.tick()

    def tick(self):
        if not self.playing or not self.sequence:
            return
        now = time.perf_counter()
        if now - self._last_tick < self.MIN_TICK * 0.9:     # a frame swap and the watchdog arrived together
            return
        self._last_tick = now
        frame = self.start_frame + (now - self.started) * self._rate()
        end = float(self.sequence.last_frame)
        if frame > end:
            if self.loop.isChecked():
                frame %= max(1.0, end)
                self._restart_clock()
                self.start_frame = frame
            else:
                self.set_frame(end)
                self.pause()
                return
        self.set_frame(frame)

    def hideEvent(self, event):
        self.pause()
        super().hideEvent(event)


MotionPlayer = ModelStage   # former name


class PartMapTable(QWidget):
    """A decoded .parts companion map, explained: which picture each body part of the model before it uses.

    In game the chosen skin and attire pictures are uploaded to video memory, one per body part; the map gives
    each part's position (offset) for this mesh. The Texture column shows the picture the default appearance
    (and the preview) puts there; Edit Mode choices swap in other pictures at the same place.
    """
    HEADERS = ('Slot', 'Body Part', 'Texture', 'Edit Mode Part')
    THUMB = 36

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.note = label('', 'muted', wrap=True)
        layout.addWidget(self.note)
        self.table = QTableWidget(0, len(self.HEADERS))
        self.table.setHorizontalHeaderLabels(self.HEADERS)
        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setIconSize(QSize(self.THUMB, self.THUMB))
        self.table.verticalHeader().setDefaultSectionSize(self.THUMB + 6)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)
        enable_row_hover(self.table)
        from koctool.qt.widgets import fit_columns
        fit_columns(self.table)

    def load(self, offsets, textures=None, owner=None):
        from PyQt6.QtGui import QIcon, QPixmap
        from koctool.model.edit_catalog import CATEGORY_NAMES, CATEGORY_SLOTS
        from koctool.model.part_names import OUTFIT_SLOT_NAMES, SLOT_NAMES
        textures = textures or {}
        categories = {slot: CATEGORY_NAMES[cat] for cat, slots in CATEGORY_SLOTS.items() for slot in slots}
        faint = QColor(theme.tokens().text_faint)
        used_count = sum(offset != 0xFFFF for offset in offsets)
        model = owner or 'the model before it'
        self.note.setText(
            f'Which picture each body part of {model} uses. In game, the wrestler’s chosen skin and attire pictures '
            f'are loaded one per body part; this map tells the game where each part’s picture goes for this model. '
            f'Texture is the picture the default appearance (and the preview) uses — Edit Mode choices replace it. '
            f'{used_count} of {len(offsets)} parts are used; “Not used” means the model has no such surface.')
        self.table.setRowCount(len(offsets))
        for slot, offset in enumerate(offsets):
            used = offset != 0xFFFF
            name = SLOT_NAMES[slot] if slot < 16 else OUTFIT_SLOT_NAMES[slot - 16]
            texture = textures.get(slot)
            if not used:
                texture_text = 'Not used'
            elif texture:
                texture_text = texture[0]
            else:
                texture_text = 'No default picture found'
            values = (str(slot), name, texture_text, categories.get(slot, ''))
            tip = (f'Slot {slot}: {name}\nEdit Mode part: {categories.get(slot, "—")}\n' +
                   (f'Offset 0x{offset:04X} · texture address 0x{0x1A44 + offset:04X} · '
                    f'palette 0x{0x1A40 + offset:04X}' if used else 'This model has no surface for this part'))
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setToolTip(tip)
                if not used:
                    item.setForeground(faint)
                if column == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if column == 2 and used and texture:
                    try:
                        image = display_image(texture[1], ps2=bool(texture[2]))
                        pixmap = QPixmap.fromImage(image).scaled(
                            self.THUMB, self.THUMB, Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
                        item.setIcon(QIcon(pixmap))
                    except Exception:
                        pass
                self.table.setItem(slot, column, item)
        from koctool.qt.widgets import refit_columns
        refit_columns(self.table)


class PreviewPanel(QWidget):
    """Shows any ``prepare_preview`` result in the right kind of viewer."""
    open_requested = pyqtSignal()
    INFO_LINES = 4

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        # File name above the viewer; the header's height can be set so the viewer lines up with a
        # neighbouring table (Files page).
        self.header = QWidget()
        header = QVBoxLayout(self.header)
        header.setContentsMargins(0, 0, 0, 0)
        self.title = ElidedLabel('', 'h2')
        header.addWidget(fixed_lines(self.title, 1))
        header.addStretch(1)
        self.header.setFixedHeight(self.title.maximumHeight())
        layout.addWidget(self.header)
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.empty = EmptyState('eye', 'No Preview', 'Select an entry to preview it.')
        self.pictures = PicturePanel()
        self.stage = ModelStage(compact=True)
        self.model = self.stage.view          # kept for callers that drive the 3D view directly
        self.audio = AudioTransport()
        audio_box = QWidget()
        audio_layout = QVBoxLayout(audio_box)
        audio_layout.setContentsMargins(0, 0, 0, 0)
        audio_layout.addWidget(self.audio)
        audio_layout.addStretch(1)
        self.audio_box = audio_box
        text_box = QSplitter(Qt.Orientation.Vertical)
        self.strings = QListWidget()
        self.string_view = QPlainTextEdit()
        self.string_view.setReadOnly(True)
        text_box.addWidget(self.strings)
        text_box.addWidget(self.string_view)
        self.strings.currentRowChanged.connect(self._string_selected)
        self.text_box = text_box
        self.part_map = PartMapTable()
        self.hex = HexView(HexDocument(b'', readonly=True), compact=True)
        self.message = EmptyState('info', '', '')
        for widget in (self.empty, self.pictures, self.stage, self.audio_box, self.text_box, self.part_map,
                       self.hex, self.message):
            self.stack.addWidget(widget)
        # "Open in viewer" as an icon in the bottom-right corner of whichever viewer shows (the user, 2026-10-19).
        from koctool.qt.parts_overlay import CornerButton
        self.open_buttons = [CornerButton(host, 'external', 'Open in its viewer (Texture Viewer, Model viewer, Media '
                                                            'Player or Hex Editor)', self.open_requested.emit)
                             for host in (self.stage.view, self.pictures.view, self.audio_box, self.strings,
                                          self.part_map, self.hex)]
        # Description underneath the viewer, fixed height so the viewer never moves.
        self.detail = label('', 'muted', wrap=True, selectable=True)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(fixed_lines(self.detail, self.INFO_LINES))
        self.stage.status_changed.connect(self._model_status)
        self._strings = []
        self._base_detail = ''

    def set_header_height(self, height):
        """Height of the file-name block above the viewer (never less than the name itself)."""
        self.header.setFixedHeight(max(self.title.maximumHeight(), int(height)))

    def _set_detail(self, text):
        self._base_detail = text
        self.detail.setText(text)

    def _model_status(self, text):
        if self.stack.currentWidget() is self.stage and text:
            self.detail.setText(self._base_detail + '\n' + text)

    def clear(self, title='', detail=''):
        self.stop()
        self.title.setText(title)
        self._set_detail(detail)
        self.stack.setCurrentWidget(self.empty)

    def busy(self, title):
        self.title.setText(title)
        self._set_detail('Decoding…')

    def stop(self):
        self.audio.unload()
        self.stage.pause()

    def failed(self, title, error):
        self.stop()
        self.title.setText(title)
        self._set_detail('Preview unavailable')
        self.message.set_text('Preview Unavailable', str(error))
        self.stack.setCurrentWidget(self.message)

    def show_result(self, title, result, *, entry=None):
        self.audio.unload()
        info = result['info']
        self.title.setText(title)
        description = info.description or info.extension
        if info.text and 'strings' in result:
            description = f'{description} · {len(result["strings"]):,} entries'
        detail = f'{description} · {result["size"]:,} bytes'
        if result.get('motion_preview') is not None:
            self.stack.setCurrentWidget(self.stage)
            self.stage.load(result['motion_preview'], keep_camera=True)
        elif 'scene' in result:
            from koctool.model.texture_binding import bind, bind_automatic
            scene = result['scene']
            binding = None
            if scene.get('embedded_textures'):
                binding = bind(scene, scene['embedded_textures'])
            elif 'automatic_result' in scene:
                binding = bind_automatic(scene, scene['automatic_result'], entry=entry)
            self.stack.setCurrentWidget(self.stage)
            self._set_detail(detail)
            self.stage.show_model(scene, binding, entry=entry)
        elif 'pictures' in result:
            self.stage.pause()
            self.stack.setCurrentWidget(self.pictures)
            self.pictures.load(result['pictures'], ps2=info.family == 'texture')
        elif 'part_map' in result:
            self.stage.pause()
            self.part_map.load(result['part_map'], result.get('part_textures'), result.get('owner'))
            self.stack.setCurrentWidget(self.part_map)
            used = sum(offset != 0xFFFF for offset in result['part_map'])
            detail += f' · {used} of {len(result["part_map"])} texture slots used'
        elif 'strings' in result:
            self.stage.pause()
            self._strings = result['strings']
            self.strings.clear()
            for i, item in enumerate(self._strings):
                self.strings.addItem(f'{i + 1:>4}  ' + item['text'][:80].replace('\n', ' ↵ ').replace('\r', ''))
            self.stack.setCurrentWidget(self.text_box)
            if self._strings:
                self.strings.setCurrentRow(0)
        elif 'pcm' in result:
            self.stage.pause()
            audio = result['audio']
            self.stack.setCurrentWidget(self.audio_box)
            self.audio.load(result['pcm'], audio.sample_rate, f'{audio.sample_rate:,} Hz · {audio.channels} ch · '
                            f'{audio.samples / max(1, audio.sample_rate):.2f} s')
        elif 'poster' in result:
            self.stage.pause()
            self.stack.setCurrentWidget(self.pictures)
            self.pictures.load([dict(pil_image=result['poster'])], ps2=False)
            detail += ' · ' + result.get('video_detail', '') + ' · Open in Media Player to play'
        else:
            self.stage.pause()
            data = result.get('data', b'')
            if info.family == 'soundbank':
                self.message.set_text('Sound Bank', 'Individual samples of Sony sound banks cannot be previewed.')
                self.stack.setCurrentWidget(self.message)
            else:
                self.hex.set_document(HexDocument(bytes(data[:4 * 1024 * 1024]), readonly=True))
                self.stack.setCurrentWidget(self.hex)
        if result.get('metadata'):
            detail += '\n' + result['metadata']
        self._set_detail(detail)
        if self.stack.currentWidget() is self.stage:
            self._model_status(self.stage.view.summary())

    def _string_selected(self, row):
        if 0 <= row < len(self._strings):
            self.string_view.setPlainText(self._strings[row]['text'])
