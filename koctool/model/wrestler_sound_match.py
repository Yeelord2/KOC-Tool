"""Compare effective wrestler recordings across the native KOC sound containers."""
from contextlib import ExitStack
from functools import cached_property
from hashlib import sha256
import struct

import numpy as np

from koctool.archive.archive_injection import parse_archive
from koctool.archive.file_types import decoded_entry
from koctool.codecs.audio_preview import decode_audio_bytes
from koctool.iso.inventory_reader import IsoImage
from koctool.model.part_sound_import import sound_target
from koctool.model.wrestler_audio import decode_voice, read_archive_entries


class CatalogueReader(ExitStack):
    """Parse each stock archive once per search; project edits take precedence."""
    def __init__(self, owner, details):
        super().__init__()
        self.owner = owner
        self.details = details
        self.documents = {}
        self.iso = None

    def get(self, key, code, *, announcer=0):
        name, indices, kind = sound_target(self.details, key, code, announcer=announcer)
        return Recording(kind, self.read(name, indices))

    def read(self, name, indices, *, limit=None):
        path = '/DATA/' + name
        def payload(document, index):
            entry = document.entries[index]
            if limit is not None and not entry.comp_flag:
                end = entry.offset + min(entry.uncomp_size, limit)
                return bytes(document.data[entry.offset:end])
            return decoded_entry(document, index)
        owner = self.owner
        if path == owner.assets.text.iso_key:
            data = tuple(owner.assets.text.read(i + 1) for i in indices)
        elif path in owner.edits:
            edit = owner.edits[path]
            data = tuple(read_archive_entries(owner.path, name, (i,), owner.edits, owner.files)[0]
                         if i in edit.replacements else payload(edit.base, i) for i in indices)
        else:
            from koctool.archive.archive_injection import ArchivePlan
            from koctool.archive.file_types import decoded_plan_entry
            from koctool.projects.file_replacement import FileReplacement
            replacement = owner.files.get(path)
            if isinstance(replacement, ArchivePlan):
                data = tuple(bytes(replacement.payloads[i][:limit])
                             if limit is not None and not replacement.entries[i].comp_flag
                             else decoded_plan_entry(replacement, i) for i in indices)
                return data
            if self.iso is None:
                self.iso = self.enter_context(IsoImage(owner.path))
            if path not in self.documents:
                if isinstance(replacement, FileReplacement):
                    raw = replacement.data
                elif replacement:
                    import mmap
                    opened = self.enter_context(open(replacement, 'rb'))
                    raw = self.enter_context(mmap.mmap(opened.fileno(), 0, access=mmap.ACCESS_READ))
                else:
                    entry = next(e for e in self.iso.entries if e.path == path)
                    raw = self.enter_context(self.iso.view(entry))
                self.documents[path] = parse_archive(raw, self.iso.game)
            data = tuple(payload(self.documents[path], i) for i in indices)
        return tuple(part[:limit] for part in data) if limit is not None else data


def matches_imported_announcers(reader, code, installed, incoming):
    """Compare the three alternate takes that importing this KOC1 call would produce."""
    from koctool.model import announcement_variants as variants
    for speaker in (1, 2, 3):
        index = variants.playback_index(code, speaker, installed)
        if speaker in incoming:
            if index is None or not incoming[speaker].matches(
                    Recording('stream', reader.read('KC2FIRE.AFS', (index,)))):
                return False
        elif speaker == 3:
            default = variants.OKITA_ORIGINAL_WRESTLER
            if index != default and (index is None or
                    stream_digest(reader.read('KC2FIRE.AFS', (index,))[0]) !=
                    stream_digest(reader.read('KC2FIRE.AFS', (default,))[0])):
                return False
        elif index is not None and stream_digest(reader.read('KC2FIRE.AFS', (index,))[0]) != stream_digest(variants.silence()):
            return False
    return True


def same_voice(a, b):
    """Check changes in spectral energy and independently align each voiced quarter."""
    if a.shape != b.shape or len(a) < 512 or a.shape[1] != 1:
        return False
    def spectrum(x):
        blocks = np.lib.stride_tricks.sliding_window_view(x, 256)[::128]
        magnitudes = np.abs(np.fft.rfft(blocks * np.hanning(256), axis=1))
        bands = np.sqrt(np.add.reduceat(magnitudes, [1,3,5,8,12,18,26,38,55,80,105], axis=1))
        return bands - bands.mean(axis=0)
    a, b = a[:, 0].astype(float), b[:, 0].astype(float)
    left, right = spectrum(a), spectrum(b)
    scale = np.linalg.norm(left) * np.linalg.norm(right)
    if not scale or np.sum(left * right) < 0.62 * scale:
        return False
    floor = max(1., np.mean(a*a) * 0.01)
    checked = 0
    edges = np.linspace(48, len(a) - 48, 5, dtype=int)
    for start, stop in zip(edges[:-1], edges[1:]):
        x = a[start:stop]
        power = np.sum(x*x)
        if power <= floor * len(x):
            continue
        y = b[start-48:stop+48]
        sums = np.r_[0., np.cumsum(y*y)]
        norm = np.sqrt(np.maximum(1., power * (sums[len(x):] - sums[:-len(x)])))
        if np.max(np.correlate(y, x, 'valid') / norm) < 0.35:
            return False
        checked += 1
    return checked >= 2


def stream_digest(data):
    """Ignore external zero padding only, preserving ADX loop and codec headers."""
    if len(data) < 20 or data[:2] != b'\x80\x00':
        raise ValueError('Expected an ADX stream.')
    if data[4:7] == bytes((3, 18, 4)):
        start = int.from_bytes(data[2:4], 'big') + 4
        channels = data[7]
        samples = int.from_bytes(data[12:16], 'big')
        end = start + ((samples + 31) // 32) * 18 * channels
        if start < 20 or not channels or end > len(data):
            raise ValueError('ADX stream is truncated.')
        if data[end:end+2] == b'\x80\x01' and len(data) >= end + 4:
            end += 4 + int.from_bytes(data[end+2:end+4], 'big')
            if end > len(data):
                raise ValueError('ADX end block is truncated.')
            if not any(memoryview(data)[end:]):
                return sha256(memoryview(data)[:end]).digest()
    return sha256(data).digest()


class Recording:
    def __init__(self, kind, data):
        self.kind, self.data = kind, data
        self.conversions = {}

    @cached_property
    def pcm(self):
        if self.kind == 'bank':
            return decode_voice(*self.data)
        return decode_audio_bytes(self.data[0], self.kind)

    @cached_property
    def stream_key(self):
        return stream_digest(self.data[0])

    def matches(self, target, *, voice=False, approximate=True):
        if self.kind == target.kind and self.data == target.data:
            return True
        if voice:
            a, rate = self.pcm
            b, target_rate = target.pcm
            if rate == target_rate and np.array_equal(a, b):
                return True
            if target.kind == 'bank' and b.size and abs(len(a) * target_rate / rate - len(b)) <= 56:
                # Check the exact payload the importer would write at the
                # selected bank's rate. VAG decoding, resampling and ADPCM
                # frame padding can change both the sample count and waveform.
                from koctool.model.wrestler_audio import voice_sample
                from koctool.conversion.audio_conversion import encode_audio
                sample, _ = voice_sample(*target.data)
                conversion = ('voice', target_rate)
                if conversion not in self.conversions:
                    converted, _ = encode_audio(a, rate, 'adpcm', sample_rate=target_rate, channels=1)
                    self.conversions[conversion] = sha256(converted).digest()
                if self.conversions[conversion] == sha256(sample).digest():
                    return True
            return approximate and rate == target_rate and same_voice(a, b)
        # A previous import can have a different container. Compare the entire
        # destination ADX, including its loop information, with our encoder output.
        data = target.data[0]
        if target.kind != 'stream' or len(data) < 20 or data[:2] != b'\x80\x00':
            return False
        rate, samples = struct.unpack_from('>II', data, 8)
        channels = data[7]
        if self.kind == 'stream' and self.data[0][:2] == b'\x80\x00':
            if self.data[0][:20] == data[:20] and self.stream_key == target.stream_key:
                return True
            src_rate, src_samples = struct.unpack_from('>II', self.data[0], 8)
            if not src_rate or abs(src_samples * rate / src_rate - samples) > 64:
                return False
        pcm, source_rate = self.pcm
        if abs(len(pcm) * rate / source_rate - samples) > 64:
            return False
        key = (rate, channels)
        if key not in self.conversions:
            from koctool.conversion.audio_conversion import encode_audio
            converted, _ = encode_audio(pcm, source_rate, 'adx', sample_rate=rate, channels=channels)
            self.conversions[key] = stream_digest(converted)
        return target.stream_key == self.conversions[key]
