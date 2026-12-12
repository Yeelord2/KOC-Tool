"""Media Player: ADX / VAG / ADPCM / WAV / MP3 audio and PSS / SFD video, decoded as it plays."""
from dataclasses import dataclass, field
import io
import os
from pathlib import Path
import queue
import threading
import time

import numpy as np
from PyQt6.QtCore import QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QImage, QPainter
from PyQt6.QtWidgets import (QCheckBox, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QSlider, QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from koctool.qt import icons
from koctool.qt.audio import PCMPlayer, Waveform, waveform_peaks
from koctool.qt.pages import Page
from koctool.qt.tasks import run_task
from koctool.qt.widgets import EmptyState, button, label, set_icon, tool_button

MEDIA_FILTER = 'Media (*.pss *.sfd *.adx *.vag *.adpcm *.wav *.mp3 *.ogg *.flac *.bin);;All files (*.*)'


@dataclass
class Media:
    name: str
    data: bytes
    kind: str = 'audio'          # 'audio' | 'video'
    container: str = ''          # 'pss' | 'sfd' | audio format
    pcm: object = None
    rate: int = 48000
    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration: float = 0.0
    detail: str = ''
    peaks: object = None
    extra: dict = field(default_factory=dict)


def _pss_audio(data):
    from koctool.codecs.pss import PCM_DTYPE, build_full_audio_buffer_from_bytes, parse_sshd_header
    header = parse_sshd_header(data) or {}
    channels = header.get('channels') or 2
    interleave = header.get('interleave') or 0
    rate = header.get('sample_rate') or 48000
    raw = np.frombuffer(build_full_audio_buffer_from_bytes(data), dtype=PCM_DTYPE)
    if not len(raw):
        return None, rate
    if channels > 1 and interleave:
        block = interleave // 2
        usable = len(raw) - len(raw) % (block * channels)
        blocks = raw[:usable].reshape(-1, channels, block)        # [group, channel, samples]
        pcm = blocks.transpose(0, 2, 1).reshape(-1, channels)
    else:
        usable = len(raw) - len(raw) % channels
        pcm = raw[:usable].reshape(-1, channels)
    return pcm.astype(np.float32) / 32768.0, rate


def _av_audio(data):
    import av
    with av.open(io.BytesIO(data), format='mpeg') as container:
        stream = next((s for s in container.streams if s.type == 'audio'), None)
        if stream is None:
            return None, 48000
        rate = int(stream.rate or 48000)
        chunks = []
        for frame in container.decode(stream):
            array = frame.to_ndarray()
            array = array.T if array.ndim == 2 and array.shape[0] <= 8 else array.reshape(-1, 1)
            if np.issubdtype(array.dtype, np.integer):
                array = array.astype(np.float32) / 32768.0
            chunks.append(array.astype(np.float32))
        return (np.concatenate(chunks) if chunks else None), rate


def probe(name, data, fmt=None):
    """Worker: decode audio fully (small) and read video stream properties (frames stream later)."""
    from koctool.archive.file_types import detect_asset
    info = detect_asset(data)
    suffix = Path(name).suffix.lower().lstrip('.')
    family, fmt = (info.family, info.format) if info.family in ('audio', 'video') else ('audio' if suffix in (
        'adx', 'vag', 'adpcm', 'wav', 'mp3', 'ogg', 'flac', 'bin') else 'video' if suffix in ('pss', 'sfd') else '', fmt or suffix)
    media = Media(name, data)
    if family == 'video' or info.extension in ('.pss', '.sfd'):
        import av
        media.kind = 'video'
        media.container = 'sfd' if info.extension == '.sfd' or suffix == 'sfd' else 'pss'
        media.pcm, media.rate = _av_audio(data) if media.container == 'sfd' else _pss_audio(data)
        with av.open(io.BytesIO(data), format='mpeg') as container:
            stream = next((s for s in container.streams if s.type == 'video'), None)
            if stream is None:
                raise ValueError('No video stream found.')
            media.width, media.height = stream.codec_context.width, stream.codec_context.height
            media.fps = float(stream.average_rate or 29.97)
            if container.duration:
                media.duration = container.duration / 1_000_000
            else:
                # Raw program streams carry no duration: scan packet timestamps (no decoding).
                base = float(stream.time_base or 0) or 1 / 90000
                first = last = None
                for packet in container.demux(stream):
                    if packet.pts is not None:
                        first = packet.pts if first is None else min(first, packet.pts)
                        last = packet.pts if last is None else max(last, packet.pts)
                if first is not None:
                    media.duration = (last - first) * base + 1 / max(1.0, media.fps)
        if media.pcm is not None:
            media.duration = max(media.duration, len(media.pcm) / media.rate)
        media.detail = (f'{media.container.upper()} · {media.width}×{media.height} · {media.fps:.2f} fps · '
                        + (f'{media.rate:,} Hz {media.pcm.shape[1]} ch audio' if media.pcm is not None else 'no audio'))
    else:
        from koctool.codecs.audio_preview import decode_audio_bytes
        fmt = info.format if info.family == 'audio' else (fmt or suffix or 'wav')
        if fmt == 'bin':
            fmt = 'adpcm'
        pcm, rate = decode_audio_bytes(data, fmt)
        media.kind, media.container, media.pcm, media.rate = 'audio', fmt, pcm, rate
        media.duration = len(pcm) / rate
        media.detail = f'{fmt.upper()} · {rate:,} Hz · {pcm.shape[1] if pcm.ndim > 1 else 1} ch · {media.duration:.2f} s'
    if media.pcm is not None:
        media.peaks = waveform_peaks(media.pcm)
    return media


class VideoDecoder(threading.Thread):
    """Decodes frames from ``start`` seconds into a bounded queue of (seconds, QImage)."""

    def __init__(self, data, start=0.0):
        super().__init__(daemon=True)
        self.data, self.start_time = data, start
        self.frames = queue.Queue(maxsize=36)
        self.stopped = threading.Event()
        self.finished = threading.Event()
        self.error = None

    def run(self):
        import av
        try:
            with av.open(io.BytesIO(self.data), format='mpeg') as container:
                stream = next(s for s in container.streams if s.type == 'video')
                stream.thread_type = 'AUTO'
                base = float(stream.time_base) if stream.time_base else 1 / 90000
                origin = float(stream.start_time * base) if stream.start_time is not None else None
                if self.start_time > 0.05:
                    container.seek(int(self.start_time / base), stream=stream, backward=True, any_frame=False)
                for frame in container.decode(stream):
                    if self.stopped.is_set():
                        return
                    if frame.pts is None:
                        continue
                    if origin is None:
                        origin = float(frame.pts * base)
                    seconds = float(frame.pts * base) - origin
                    if seconds + 0.05 < self.start_time:
                        continue
                    array = frame.to_ndarray(format='rgb24')
                    image = QImage(array.data, array.shape[1], array.shape[0], array.strides[0],
                                   QImage.Format.Format_RGB888).copy()
                    while not self.stopped.is_set():
                        try:
                            self.frames.put((seconds, image), timeout=0.1)
                            break
                        except queue.Full:
                            continue
        except Exception as exc:
            self.error = exc
        finally:
            self.finished.set()

    def stop(self):
        self.stopped.set()


class VideoSurface(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.setMinimumSize(320, 200)

    def set_image(self, image):
        self.image = image
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0))
        if self.image is not None:
            w, h = self.image.width(), self.image.height()
            scale = min(self.width() / max(1, w), self.height() / max(1, h))
            target = QRectF((self.width() - w * scale) / 2, (self.height() - h * scale) / 2, w * scale, h * scale)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(target, self.image)
        painter.end()


class MediaPage(Page):
    title = 'Media Player'

    def __init__(self, window):
        super().__init__(window)
        self.items = []
        self.media = None
        self.player = None
        self.decoder = None
        self.pending_frame = None
        self.playing = False
        self.clock_start = 0.0
        self.clock_base = 0.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(button('Open files…', 'folder-open', clicked=self.open_files))
        top.addStretch(1)
        self.export_audio_button = button('Export audio (WAV)…', 'download', variant='ghost', clicked=self.export_audio)
        self.export_video_button = button('Export video stream…', 'film', variant='ghost', clicked=self.export_video)
        self.convert_button = button('Convert…', 'repeat', variant='ghost', clicked=self.convert)
        for widget in (self.export_audio_button, self.export_video_button, self.convert_button):
            top.addWidget(widget)
        layout.addLayout(top)
        split = QSplitter()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.select)
        self.list.setMinimumWidth(220)
        split.addWidget(self.list)
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(8, 0, 0, 0)
        self.heading = label('', 'h2')
        self.detail = label('', 'muted', wrap=True)
        cv.addWidget(self.heading)
        cv.addWidget(self.detail)
        self.stage = QStackedWidget()
        self.video = VideoSurface()
        self.wave = Waveform()
        self.wave.seek_requested.connect(lambda f: self.seek(f * (self.media.duration if self.media else 0)))
        self.message = EmptyState('info', '', '')
        for widget in (self.video, self.wave, self.message):
            self.stage.addWidget(widget)
        cv.addWidget(self.stage, 1)
        row = QHBoxLayout()
        self.play_button = tool_button('play', 'Play / pause (Space)', self.toggle)
        row.addWidget(self.play_button)
        row.addWidget(tool_button('stop', 'Stop', self.stop))
        row.addWidget(tool_button('skip-back', 'Back 5 s', lambda: self.seek(self.position() - 5)))
        row.addWidget(tool_button('skip-forward', 'Forward 5 s', lambda: self.seek(self.position() + 5)))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.sliderReleased.connect(lambda: self.seek(self.slider.value() / 1000 * (self.media.duration if self.media else 0)))
        row.addWidget(self.slider, 1)
        self.time = label('0:00.0 / 0:00.0', 'mono')
        row.addWidget(self.time)
        self.loop = QCheckBox('Loop')
        row.addWidget(self.loop)
        volume = QSlider(Qt.Orientation.Horizontal)
        volume.setRange(0, 100)
        volume.setValue(80)
        volume.setFixedWidth(90)
        volume.valueChanged.connect(self._volume)
        self.volume = volume
        row.addWidget(volume)
        cv.addLayout(row)
        split.addWidget(center)
        split.setStretchFactor(1, 4)
        self.empty = EmptyState('music', 'Nothing to Play', 'Open ADX, VAG, ADPCM, WAV or MP3 audio and PSS or SFD '
                                'movies, or play entries straight from Files.',
                                actions=[button('Open files…', 'folder-open', clicked=self.open_files)])
        layout.addWidget(split, 1)
        layout.addWidget(self.empty, 1)
        self.split = split
        self.timer = QTimer(self)
        self.timer.setInterval(15)
        self.timer.timeout.connect(self.tick)
        self._sync()

    def _sync(self):
        has = bool(self.items)
        self.split.setVisible(has)
        self.empty.setVisible(not has)
        media = self.media
        self.export_audio_button.setEnabled(bool(media and media.pcm is not None))
        self.export_video_button.setEnabled(bool(media and media.kind == 'video'))
        self.convert_button.setEnabled(bool(media and media.kind == 'audio'))

    def header_subtitle(self):
        return self.media.name if self.media else 'ADX, VAG, ADPCM and PSS playback'

    # ---------------------------------------------------------------- opening
    def on_show(self, data=None, name='', format=None, **kwargs):
        if data is not None:
            self.add_item(name, bytes(data), format, select=True)
        self._sync()

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Open Media', '', MEDIA_FILTER)
        for path in paths:
            self.add_item(Path(path).name, None, None, path=path, select=path == paths[-1])

    def add_item(self, name, data, fmt, *, path=None, select=False):
        self.items.append(dict(name=name, data=data, format=fmt, path=path, media=None))
        item = QListWidgetItem(icons.icon('film' if name.lower().endswith(('.pss', '.sfd')) else 'music'), name)
        item.setToolTip(path or name)
        self.list.addItem(item)
        if select:
            self.list.setCurrentRow(self.list.count() - 1)
        self._sync()

    def select(self, row):
        self.stop(reset=True)
        if not 0 <= row < len(self.items):
            return
        record = self.items[row]
        self.heading.setText(record['name'])
        self.window.refresh_header()
        if record['media'] is not None:
            self._load(record['media'])
            return
        self.detail.setText('Decoding…')

        def work(context):
            data = record['data'] if record['data'] is not None else Path(record['path']).read_bytes()
            return probe(record['name'], data, record['format'])

        def done(media):
            record['media'] = media
            if self.list.currentRow() == row:
                self._load(media)

        def failed(exc):
            if self.list.currentRow() == row:
                self.detail.setText('Unavailable')
                self.message.set_text('Cannot Play This File', str(exc))
                self.stage.setCurrentWidget(self.message)
        run_task(work, done=done, failed=failed)

    def _load(self, media):
        self.media = media
        self.detail.setText(media.detail)
        self.player = PCMPlayer(media.pcm, media.rate) if media.pcm is not None else None
        if self.player:
            self.player.volume = self.volume.value() / 100
        if media.kind == 'video':
            self.stage.setCurrentWidget(self.video)
            self.video.set_image(None)
            self._start_decoder(0.0)
            self.pending_frame = None
            self._first_frame()
        else:
            self.stage.setCurrentWidget(self.wave)
            self.wave.set_peaks(media.peaks if media.peaks is not None else np.zeros(1))
            self.wave.set_position(0)
        self._update_time()
        self._sync()
        self.toggle()

    def _first_frame(self):
        try:
            seconds, image = self.decoder.frames.get(timeout=2.0)
            self.video.set_image(image)
        except queue.Empty:
            pass

    # --------------------------------------------------------------- playback
    def _start_decoder(self, start):
        if self.decoder is not None:
            self.decoder.stop()
        self.decoder = VideoDecoder(self.media.data, start)
        self.decoder.start()
        self.pending_frame = None

    def position(self):
        if self.player is not None:
            return self.player.position
        if self.playing:
            return self.clock_base + (time.perf_counter() - self.clock_start)
        return self.clock_base

    def toggle(self):
        if not self.media:
            return
        if self.playing:
            self.pause()
            return
        if self.position() >= self.media.duration - 0.05:
            self.seek(0)
        self.playing = True
        self.clock_start = time.perf_counter()
        if self.player is not None:
            try:
                self.player.play()
            except Exception as exc:
                self.window.toast(f'Audio device error: {exc}', 'warning')
                self.player = None
        set_icon(self.play_button, 'pause')
        self.timer.start()

    def pause(self):
        if not self.playing:
            return
        self.clock_base = self.position()
        self.playing = False
        if self.player is not None:
            self.player.pause()
        self.timer.stop()
        set_icon(self.play_button, 'play')

    def stop(self, reset=False):
        self.pause()
        if self.decoder is not None and reset:
            self.decoder.stop()
            self.decoder = None
        if self.media and not reset:
            self.seek(0)
        elif reset:
            self.media = None
            self.player = None
            self.clock_base = 0.0

    def seek(self, seconds):
        if not self.media:
            return
        seconds = max(0.0, min(self.media.duration, seconds))
        if self.player is not None:
            self.player.seek(seconds)
        self.clock_base = seconds
        self.clock_start = time.perf_counter()
        if self.media.kind == 'video':
            self._start_decoder(seconds)
            if not self.playing:
                self._first_frame()
        self._update_time()

    def _volume(self, value):
        if self.player is not None:
            self.player.volume = value / 100

    def tick(self):
        media = self.media
        if not media:
            return
        now = self.position()
        if media.kind == 'video' and self.decoder is not None:
            shown = None
            while True:
                if self.pending_frame is None:
                    try:
                        self.pending_frame = self.decoder.frames.get_nowait()
                    except queue.Empty:
                        break
                if self.pending_frame[0] <= now + 0.008:
                    shown, self.pending_frame = self.pending_frame, None
                else:
                    break
            if shown is not None:
                self.video.set_image(shown[1])
            if self.decoder.finished.is_set() and self.decoder.frames.empty() and self.pending_frame is None \
                    and (self.player is None or not self.player.playing):
                self._ended()
                return
        elif self.player is not None and not self.player.playing and self.playing:
            self._ended()
            return
        if self.player is None and media.kind == 'audio':
            pass
        if now >= media.duration and self.player is None and media.kind == 'video' and self.decoder.finished.is_set():
            self._ended()
            return
        self._update_time()

    def _ended(self):
        self.pause()
        if self.loop.isChecked():
            self.seek(0)
            self.toggle()
        else:
            self.clock_base = self.media.duration
            self._update_time()

    def _update_time(self):
        media = self.media
        if not media:
            return
        now = min(self.position(), media.duration)

        def clock(t):
            return f'{int(t // 60)}:{t % 60:04.1f}'
        self.time.setText(f'{clock(now)} / {clock(media.duration)}')
        if not self.slider.isSliderDown():
            self.slider.setValue(int(now / max(0.001, media.duration) * 1000))
        if media.kind == 'audio':
            self.wave.set_position(now / max(0.001, media.duration))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.toggle()
        else:
            super().keyPressEvent(event)

    # ---------------------------------------------------------------- exports
    def export_audio(self):
        media = self.media
        if not media or media.pcm is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export Audio', Path(media.name).stem + '.wav', 'WAV audio (*.wav)')
        if not path:
            return
        import wave
        pcm = np.asarray(media.pcm)
        if pcm.dtype != np.int16:
            pcm = np.clip(pcm * 32767.0, -32768, 32767).astype(np.int16)
        if pcm.ndim == 1:
            pcm = pcm[:, None]
        with wave.open(path, 'wb') as output:
            output.setnchannels(pcm.shape[1])
            output.setsampwidth(2)
            output.setframerate(media.rate)
            output.writeframes(pcm.tobytes())
        self.window.toast(f'Saved {path}', 'success')

    def export_video(self):
        media = self.media
        if not media or media.kind != 'video':
            return
        suggestion = Path(media.name).stem + '.m2v' if media.container == 'pss' else Path(media.name).stem + '.m1v'
        path, _ = QFileDialog.getSaveFileName(self, 'Export Video Stream', suggestion, 'MPEG video (*.m2v *.m1v)')
        if not path:
            return
        try:
            if media.container == 'pss':
                from koctool.codecs.pss import export_pss_video_m2v
                size = export_pss_video_m2v(media.data, path)
            else:
                from koctool.codecs.sfd import export_sfd_video_m2v
                export_sfd_video_m2v(media.data, path)
                size = os.path.getsize(path)
        except (OSError, ValueError) as exc:
            self.window.error('Export Video', str(exc))
            return
        self.window.toast(f'Saved {size:,} bytes of video to {path}', 'success')

    def convert(self):
        media = self.media
        if not media:
            return
        record = self.items[self.list.currentRow()]
        if record.get('path'):
            self.window.show_page('converters', kind='audio', path=record['path'])
            return
        import tempfile
        folder = Path(tempfile.gettempdir()) / 'koctool_convert'
        folder.mkdir(exist_ok=True)
        target = folder / (Path(media.name.replace(' · ', '_')).stem + '.' + (media.container or 'bin'))
        target.write_bytes(media.data)
        self.window.show_page('converters', kind='audio', path=str(target))

    def on_hide(self):
        self.pause()

    def shutdown(self):
        self.pause()
        if self.decoder is not None:
            self.decoder.stop()
