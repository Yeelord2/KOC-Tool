"""PCM playback (one audible stream at a time) and a waveform transport widget."""
import threading

import numpy as np
from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QCheckBox, QHBoxLayout, QSlider, QVBoxLayout, QWidget

from koctool.qt import theme
from koctool.qt.widgets import label, tool_button

_ACTIVE = None
_ACTIVE_LOCK = threading.Lock()


class PCMPlayer:
    """Plays an (n, channels) int16/float32 array through sounddevice."""

    def __init__(self, pcm, rate):
        pcm = np.asarray(pcm)
        if pcm.ndim == 1:
            pcm = pcm[:, None]
        if pcm.dtype != np.float32:
            pcm = pcm.astype(np.float32) / (32768.0 if np.issubdtype(pcm.dtype, np.integer) else 1.0)
        self.pcm, self.rate = np.ascontiguousarray(pcm), int(rate)
        self.cursor = 0
        self.playing = False
        self.loop = False
        self.volume = 0.8
        self.stream = None
        self.lock = threading.Lock()

    @property
    def duration(self):
        return len(self.pcm) / self.rate if self.rate else 0.0

    @property
    def position(self):
        return self.cursor / self.rate if self.rate else 0.0

    def _callback(self, output, frames, _time, _status):
        with self.lock:
            end = min(len(self.pcm), self.cursor + frames)
            chunk = self.pcm[self.cursor:end]
            count = len(chunk)
            channels = output.shape[1]
            if count:
                data = chunk if chunk.shape[1] == channels else np.repeat(chunk[:, :1], channels, axis=1)
                output[:count] = data * self.volume
            output[count:] = 0
            self.cursor = end
            if end >= len(self.pcm):
                if self.loop and len(self.pcm):
                    self.cursor = 0
                else:
                    self.playing = False
                    raise _Finished()

    def play(self):
        global _ACTIVE
        import sounddevice as sd
        with _ACTIVE_LOCK:
            if _ACTIVE is not None and _ACTIVE is not self:
                _ACTIVE.stop()
            _ACTIVE = self
        if self.cursor >= len(self.pcm):
            self.cursor = 0
        self._close_stream()
        self.playing = True
        self.stream = sd.OutputStream(samplerate=self.rate, channels=min(2, self.pcm.shape[1]) or 1,
                                      dtype='float32', callback=self._wrapped)
        self.stream.start()

    def _wrapped(self, output, frames, time_info, status):
        import sounddevice as sd
        try:
            self._callback(output, frames, time_info, status)
        except _Finished:
            raise sd.CallbackStop()

    def pause(self):
        self.playing = False
        self._close_stream()

    def stop(self):
        self.pause()
        self.cursor = 0

    def seek(self, seconds):
        with self.lock:
            self.cursor = max(0, min(len(self.pcm), int(seconds * self.rate)))

    def _close_stream(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            try:
                stream.abort()
                stream.close()
            except Exception:
                pass


class _Finished(Exception):
    pass


def stop_all():
    with _ACTIVE_LOCK:
        if _ACTIVE is not None:
            _ACTIVE.stop()


def waveform_peaks(pcm, buckets=1200, channels=False):
    """Peak levels, 0..1, in ``buckets`` steps: the channels together, or with ``channels`` a stereo sound's left and
    right apart (an (n, 2) array: the transport draws them one over the other)."""
    pcm = np.asarray(pcm)
    if channels and pcm.ndim > 1 and pcm.shape[1] >= 2:
        return np.stack([waveform_peaks(pcm[:, n], buckets) for n in range(2)], axis=1)
    if pcm.ndim > 1:
        pcm = np.abs(pcm).max(axis=1)
    else:
        pcm = np.abs(pcm)
    if not len(pcm):
        return np.zeros(1, dtype='float32')
    scale = 32768.0 if np.issubdtype(pcm.dtype, np.integer) else 1.0
    size = max(1, len(pcm) // buckets)
    usable = pcm[:size * (len(pcm) // size)].reshape(-1, size)
    return (usable.max(axis=1) / scale).astype('float32')


class Waveform(QWidget):
    seek_requested = pyqtSignal(float)   # fraction 0..1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.peaks = np.zeros(1, dtype='float32')
        self.position = 0.0
        self._bars = None               # (size, theme, played picture, rest picture): drawn once, not every tick
        self.setMinimumHeight(70)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_peaks(self, peaks):
        self.peaks = np.asarray(peaks, dtype='float32')
        self._bars = None
        self.update()

    def set_position(self, fraction):
        fraction = max(0.0, min(1.0, fraction))
        moved = int((self.width() - 8) * fraction) != int((self.width() - 8) * self.position)
        self.position = fraction
        if moved or fraction in (0.0, 1.0):     # (painted again only when the cursor moves a pixel)
            self.update()

    def _pictures(self):
        """The waveform's bars as two pictures, the played part's colour and the rest's: made once per size,
        sound and theme (a bar a column, drawn as one array: building ~1,000 rectangles each tick lagged)."""
        from PyQt6.QtGui import QImage
        t = theme.tokens()
        key = (self.width(), self.height(), t.name)
        if self._bars is not None and self._bars[0] == key:
            return self._bars[1], self._bars[2]
        width, height = max(1, self.width() - 8), max(1, self.height())
        peaks = self.peaks
        # (a stereo sound's left and right each in its own lane, left over right — the user, 2026-10-25: "Stereo
        # tracks to have left and right waveforms"; else the one wave across the middle)
        lanes = [peaks[:, n] for n in range(peaks.shape[1])] if peaks.ndim == 2 else [peaks]
        lane = height / len(lanes)
        rows = np.arange(height)[:, None] + 0.5
        cover = np.zeros((height, width))
        for n, values in enumerate(lanes):
            columns = np.interp(np.linspace(0, len(values) - 1, width), np.arange(len(values)), values) \
                if len(values) else np.zeros(width)
            middle = lane * n + lane / 2
            reach = np.maximum(1.0, columns * (lane / 2 - (6 if len(lanes) == 1 else 4)))
            cover = np.maximum(cover, np.clip(reach[None, :] - np.abs(rows - middle) + 0.5, 0, 1))  # (soft ends)
        pictures = []
        for colour in (t.accent, t.text_faint):
            c = QColor(colour)
            pixels = np.empty((height, width, 4), np.uint8)
            pixels[..., 0], pixels[..., 1], pixels[..., 2] = c.blue(), c.green(), c.red()
            pixels[..., 3] = np.rint(cover * 255).astype(np.uint8)
            image = QImage(np.ascontiguousarray(pixels).data, width, height, 4 * width,
                           QImage.Format.Format_ARGB32).copy()
            pictures.append(image)
        self._bars = (key, *pictures)
        return pictures

    def paintEvent(self, event):
        t = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QColor(t.border))
        painter.setBrush(QColor(t.surface_alt))
        painter.drawRoundedRect(rect, 8, 8)
        width = self.width()
        if len(self.peaks) and width > 4:
            played, rest = self._pictures()
            split = int((width - 8) * self.position)
            if split:
                painter.drawImage(4, 0, played, 0, 0, split, played.height())
            painter.drawImage(4 + split, 0, rest, split, 0, rest.width() - split, rest.height())
        if self.peaks.ndim == 2 and self.peaks.shape[1] == 2:
            # (the two lanes: a line between them, L and R at their left)
            middle = self.height() // 2
            painter.setPen(QColor(t.border))
            painter.drawLine(8, middle, width - 8, middle)
            painter.setPen(QColor(t.text_muted))
            font = painter.font()
            font.setPointSizeF(7.5)
            font.setBold(True)
            painter.setFont(font)
            for text, top in (('L', 0), ('R', middle)):
                painter.drawText(QRectF(10, top + 4, 20, 14), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                                 text)
        painter.setPen(QColor(t.text))
        x = 4 + (width - 8) * self.position
        painter.drawLine(int(x), 4, int(x), self.height() - 4)
        painter.end()

    def mousePressEvent(self, event):
        self.seek_requested.emit(max(0.0, min(1.0, (event.position().x() - 4) / max(1, self.width() - 8))))

    mouseMoveEvent = mousePressEvent


def _clock(seconds):
    minutes, seconds = divmod(max(0.0, seconds), 60)
    return f'{int(minutes)}:{seconds:05.2f}'


class AudioTransport(QWidget):
    """Waveform with play/pause/stop, loop, volume and a time readout."""

    def __init__(self, parent=None, *, compact=False):
        super().__init__(parent)
        self.player = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.wave = Waveform()
        if compact:
            self.wave.setMinimumHeight(48)
        self.wave.seek_requested.connect(self._seek)
        layout.addWidget(self.wave, 1)
        # Time readout above the controls, format details below them: nothing is squeezed in a narrow pane.
        self.time = label('0:00.00 / 0:00.00', 'mono')
        layout.addWidget(self.time)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.play_button = tool_button('play', 'Play / pause (Space)', self.toggle)
        self.stop_button = tool_button('stop', 'Stop', self.stop)
        self.loop = QCheckBox('Loop')
        self.loop.toggled.connect(lambda on: setattr(self.player, 'loop', on) if self.player else None)
        self.info = label('', 'faint', wrap=True)
        # (the volume icon alone, no frame round it — the user, 2026-10-25: "No frame around the volume icon")
        volume_icon = tool_button('volume', 'Volume')
        volume_icon.setProperty('bare', 'true')
        volume_icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        volume_icon.setCursor(Qt.CursorShape.ArrowCursor)
        self.volume_icon = volume_icon
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setValue(80)
        self.volume.setFixedWidth(90)
        self.volume.valueChanged.connect(lambda v: setattr(self.player, 'volume', v / 100) if self.player else None)
        for widget in (self.play_button, self.stop_button, self.loop):
            row.addWidget(widget)
        row.addStretch(1)
        row.addWidget(volume_icon)
        row.addWidget(self.volume)
        layout.addLayout(row)
        layout.addWidget(self.info)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.set_enabled(False)

    def set_enabled(self, enabled):
        for widget in (self.play_button, self.stop_button, self.loop, self.volume):
            widget.setEnabled(enabled)

    def load(self, pcm, rate, info=''):
        self.unload()
        self.player = PCMPlayer(pcm, rate)
        self.player.volume = self.volume.value() / 100
        self.player.loop = self.loop.isChecked()
        self.wave.set_peaks(waveform_peaks(pcm, channels=True))
        self.wave.set_position(0)
        channels = self.player.pcm.shape[1]
        # (every word capitalised: "Stereo" not "stereo", "Mono" not "mono" — the user, 2026-10-25)
        self.info.setText(info or f'{rate:,} Hz · {"Stereo" if channels > 1 else "Mono"}')
        self.set_enabled(True)
        self._tick()

    def unload(self):
        if self.player:
            self.player.stop()
        self.player = None
        self.timer.stop()
        self.wave.set_peaks(np.zeros(1))
        self.time.setText('0:00.00 / 0:00.00')
        self.info.setText('')
        self._icon('play')
        self.set_enabled(False)

    def toggle(self):
        if not self.player:
            return
        if self.player.playing:
            self.player.pause()
        else:
            try:
                self.player.play()
            except Exception as exc:
                self.info.setText(f'Audio device error: {exc}')
                return
            self.timer.start()
        self._tick()

    def stop(self):
        if self.player:
            self.player.stop()
        self._tick()

    def _seek(self, fraction):
        if self.player:
            self.player.seek(fraction * self.player.duration)
            self._tick()

    def _icon(self, name):
        if getattr(self, '_shown_icon', None) == name:
            return                      # (not tinted again every tick)
        self._shown_icon = name
        from koctool.qt.widgets import set_icon
        set_icon(self.play_button, name)

    def _tick(self):
        player = self.player
        if not player:
            return
        self.wave.set_position(player.position / player.duration if player.duration else 0)
        self.time.setText(f'{_clock(player.position)} / {_clock(player.duration)}')
        self._icon('pause' if player.playing else 'play')
        if not player.playing:
            self.timer.stop()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.toggle()
        else:
            super().keyPressEvent(event)

    def hideEvent(self, event):
        if self.player and self.player.playing:
            self.player.pause()
            self._tick()
        super().hideEvent(event)
