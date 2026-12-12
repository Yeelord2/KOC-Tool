"""Verified audio conversion using KOCTool's game codecs and PyAV for MP3."""

from dataclasses import dataclass
from fractions import Fraction
import io
import os
from pathlib import Path
import tempfile
import wave

import av
import numpy as np

from koctool.codecs.adx import AdxDecoder, pcm_to_adx, validate_adx_termination
from koctool.codecs.vag import build_vag_header, decode_vag_from_bytes, parse_vag_header
from koctool.codecs.psx_adpcm import encode_psx_adpcm_mono, decode_headerless_psx_adpcm_mono

AUDIO_FORMATS = {"wav": "WAV", "mp3": "MP3", "adx": "ADX", "vag": "VAG",
                 "adpcm": "Headerless ADPCM"}
AUDIO_EXTENSIONS = {key: "." + key for key in AUDIO_FORMATS}
MP3_RATES = (8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000)


@dataclass(frozen=True)
class AudioInfo:
    format: str
    sample_rate: int
    channels: int
    samples: int


def audio_format(path, selected="auto"):
    result = Path(path).suffix.lower().lstrip(".") if selected == "auto" else selected
    if result == "bin":
        result = "adpcm"
    if result not in (*AUDIO_FORMATS, "flac", "ogg"):
        raise ValueError("Choose WAV, MP3, FLAC, Ogg, ADX, VAG, or headerless ADPCM audio.")
    return result


def probe_audio(path, selected="auto", raw_rate=44100):
    fmt = audio_format(path, selected)
    with open(path, 'rb') as source:
        return _probe_audio(source, fmt, os.fstat(source.fileno()).st_size, raw_rate)


def probe_audio_bytes(data, selected, raw_rate=44100):
    return _probe_audio(io.BytesIO(data), audio_format('', selected), len(data), raw_rate)


def _probe_audio(source, fmt, size, raw_rate):
    if fmt == "adx":
        header = AdxDecoder.read_header(source)
        return AudioInfo(fmt, header.SampleRate, header.ChannelCount, header.SampleCount)
    if fmt == "vag":
        header = parse_vag_header(source.read(48))
        if header.Channels != 1 or header.DataSize < 32 or header.DataSize + 48 > size:
            raise ValueError("Expected a complete mono KOC VAG file.")
        return AudioInfo(fmt, header.SampleRate, 1, (header.DataSize - 16) // 16 * 28)
    if fmt == "adpcm":
        if size < 32 or size % 16 or not 1000 <= raw_rate <= 192000:
            raise ValueError("Headerless ADPCM needs complete 16-byte blocks and a valid sample rate.")
        return AudioInfo(fmt, raw_rate, 1, (size - 16) // 16 * 28)
    with av.open(source) as container:
        if len(container.streams.audio) != 1:
            raise ValueError("Expected exactly one audio stream.")
        stream = container.streams.audio[0]
        rate = stream.codec_context.sample_rate
        channels = len(stream.codec_context.layout.channels)
        samples = int(stream.duration * stream.time_base * rate) if stream.duration else 0
        return AudioInfo(fmt, rate, channels, samples)


def decode_audio(path, selected="auto", raw_rate=44100):
    with open(path, 'rb') as source:
        info = _probe_audio(source, audio_format(path, selected), os.fstat(source.fileno()).st_size, raw_rate)
        source.seek(0)
        return _decode_audio(source, info)


def decode_audio_bytes(data, selected, raw_rate=44100):
    info = probe_audio_bytes(data, selected, raw_rate)
    return _decode_audio(io.BytesIO(data), info)


def _decode_audio(source, info):
    if info.channels not in (1, 2) or info.sample_rate <= 0:
        raise ValueError("Only mono or stereo audio with a valid sample rate is supported.")
    if info.format == "adx":
        from koctool.codecs.audio_preview import decode_adx
        # Use the same independently maintained decoder as previews, including
        # ADX version-4 histories, clipping and final-frame sample trimming.
        pcm, rate = decode_adx(source.read(),
            max_bytes=max(256*1024*1024, info.samples*info.channels*2))
    elif info.format == "vag":
        pcm, _, _, _ = decode_vag_from_bytes(source.read())
    elif info.format == "adpcm":
        pcm = decode_headerless_psx_adpcm_mono(source.read(), skip_bytes=16)
    else:
        chunks = []
        resampler = av.AudioResampler(format="s16", layout="mono" if info.channels == 1 else "stereo",
                                     rate=info.sample_rate)
        with av.open(source) as container:
            for frame in container.decode(audio=0):
                for converted in resampler.resample(frame):
                    chunks.append(converted.to_ndarray().reshape(-1, info.channels))
            for converted in resampler.resample(None):
                chunks.append(converted.to_ndarray().reshape(-1, info.channels))
        pcm = np.concatenate(chunks) if chunks else np.empty((0, info.channels), dtype=np.int16)
    pcm = np.asarray(pcm, dtype=np.int16).reshape(-1, info.channels)
    if not len(pcm):
        raise ValueError("The input contains no audio samples.")
    return pcm, AudioInfo(info.format, info.sample_rate, info.channels, len(pcm))


def _resample(pcm, source_rate, rate, channels):
    if source_rate == rate and pcm.shape[1] == channels:
        return pcm
    source_layout = "mono" if pcm.shape[1] == 1 else "stereo"
    resampler = av.AudioResampler(format="s16", layout="mono" if channels == 1 else "stereo", rate=rate)
    chunks = []
    for start in range(0, len(pcm), 4096):
        frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm[start:start + 4096].T),
                                          format="s16p", layout=source_layout)
        frame.sample_rate, frame.pts, frame.time_base = source_rate, start, Fraction(1, source_rate)
        chunks.extend(f.to_ndarray().reshape(-1, channels) for f in resampler.resample(frame))
    chunks.extend(f.to_ndarray().reshape(-1, channels) for f in resampler.resample(None))
    return np.concatenate(chunks)


def _wav(path, pcm, rate):
    with wave.open(path if hasattr(path, 'write') else str(path), "wb") as output:
        output.setnchannels(pcm.shape[1])
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(pcm.astype("<i2", copy=False).tobytes())


def encode_audio(pcm, source_rate, target_format, *, sample_rate=None, channels=None,
                 bitrate=192, loop=False, name=''):
    """Convert and verify PCM entirely in memory; return payload and metadata."""
    if target_format not in AUDIO_FORMATS:
        raise ValueError("Unsupported target audio format.")
    pcm = np.asarray(pcm, dtype=np.int16)
    if pcm.ndim != 2 or pcm.shape[1] not in (1, 2) or not len(pcm):
        raise ValueError("Expected nonempty mono or stereo PCM.")
    rate = sample_rate or source_rate
    channels = channels or pcm.shape[1]
    if not 1000 <= rate <= 192000 or channels not in (1, 2):
        raise ValueError("Choose a supported sample rate and mono or stereo output.")
    if target_format in ("vag", "adpcm") and channels != 1:
        raise ValueError("KOC VAG and headerless ADPCM output must be mono. Select Mono explicitly.")
    if target_format == "mp3" and (rate not in MP3_RATES or bitrate not in (32, 48, 64, 96, 128, 160, 192, 224, 256, 320)):
        raise ValueError("Unsupported MP3 sample rate or bitrate.")
    pcm = _resample(pcm, source_rate, rate, channels)
    output = io.BytesIO()
    if target_format == "wav":
        _wav(output, pcm, rate)
        payload = output.getvalue()
    elif target_format == "mp3":
        with av.open(output, "w", format="mp3") as container:
            stream = container.add_stream("libmp3lame", rate=rate)
            stream.layout = "mono" if channels == 1 else "stereo"
            stream.bit_rate = bitrate * 1000
            stream.codec_context.format = "s16p"
            for start in range(0, len(pcm), 4096):
                frame = av.AudioFrame.from_ndarray(np.ascontiguousarray(pcm[start:start + 4096].T),
                                                  format="s16p", layout=stream.layout.name)
                frame.sample_rate, frame.pts, frame.time_base = rate, start, Fraction(1, rate)
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode(None):
                container.mux(packet)
        payload = output.getvalue()
    elif target_format == "adx":
        payload = pcm_to_adx(pcm, rate)
        validate_adx_termination(payload)
    else:
        encoded = bytearray(encode_psx_adpcm_mono(pcm[:, 0]))
        for offset in range(1, len(encoded), 16):
            encoded[offset] = 2 if loop else 0
        if loop:
            encoded[1] |= 4
            encoded[-15] |= 1
        else:
            encoded[-15] = 1
        payload = bytes(16) + encoded
        if target_format == "vag":
            payload = build_vag_header(len(encoded), rate, 1, name) + payload
    verified, result = decode_audio_bytes(payload, target_format, rate)
    if result.sample_rate != rate or result.channels != channels:
        raise ValueError("Output verification failed: audio parameters changed.")
    allowance = 28 if target_format in ("vag", "adpcm") else 32 if target_format == "adx" else 1152 if target_format == "mp3" else 0
    if abs(len(verified) - len(pcm)) > allowance:
        raise ValueError("Output verification failed: audio duration changed.")
    if target_format == "wav" and not np.array_equal(verified, pcm):
        raise ValueError("Output verification failed: WAV samples changed.")
    return payload, result


def convert_audio_bytes(data, target_format, *, source_format, raw_rate=44100, **options):
    pcm, info = decode_audio_bytes(data, source_format, raw_rate)
    return encode_audio(pcm, info.sample_rate, target_format, **options)


def convert_audio_file(source, output, target_format, *, source_format="auto", sample_rate=None,
                       channels=None, raw_rate=44100, bitrate=192, loop=False):
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve() or output.exists() and os.path.samefile(source, output):
        raise ValueError("Input and output must be different files.")
    pcm, info = decode_audio(source, source_format, raw_rate)
    payload, result = encode_audio(pcm, info.sample_rate, target_format, sample_rate=sample_rate,
        channels=channels, bitrate=bitrate, loop=loop, name=output.stem)
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{output.stem}.", suffix=AUDIO_EXTENSIONS[target_format], dir=output.parent)
    try:
        # Only the verified final output touches disk, beside its destination.
        with os.fdopen(descriptor, 'wb') as handle:
            handle.write(payload)
        os.replace(temporary, output)
        return result
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
