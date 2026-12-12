"""Reconstructed KOC PSS packetization; inputs are elementary streams only.

Native arithmetic, byte-identity validation and scope: reports/PSS_MUXER.md.
"""
from bisect import bisect_left
from fractions import Fraction
import math
import re
import struct

from .pss_mux import PREFIX, END, _pack, _pack_bits, _padding, _timestamp

PACK_SIZE = 16384
PACKET_SIZE = 4096


def _native_pes(stream, payload, pts=None, dts=None, buffer_bound=None, stuffing=0):
    flags, timing = 0, b""
    if pts is not None:
        flags = 0x80 if dts is None or pts == dts else 0xc0
        timing = _timestamp(pts, 2 if flags == 0x80 else 3)
        if flags == 0xc0:
            timing += _timestamp(dts, 1)
    timing = timing.ljust(10, b"\xff")
    if buffer_bound is not None:
        flags |= 1
        timing += b"\x1e" + struct.pack(">H", 0x6000 | buffer_bound)
    timing += b"\xff" * stuffing
    header = bytes((0x83, flags, len(timing))) + timing
    return PREFIX + bytes((stream,)) + struct.pack(">H", len(header) + len(payload)) + header + payload


def native_system(rate, buffer_bound):
    return PREFIX + b"\xbb\x00\x09" + _pack_bits([
        (1, 1), (22, rate), (1, 1), (6, 0), (1, 0), (1, 0),
        (1, 0), (1, 0), (1, 1), (5, 1), (1, 0), (7, 127),
        (8, 0xe0), (2, 3), (1, 1), (13, buffer_bound)])


def _audio_byte_rate(audio):
    if audio is None:
        return Fraction(0)
    return Fraction(audio.sample_rate * audio.channels * (2 if audio.codec == 1 else 4),
                    1 if audio.codec == 1 else 7)


def native_mux_rate(video, audio):
    rate = math.ceil((video.bit_rate + _audio_byte_rate(audio) * 8) / 400)
    if not 0 < rate < 1 << 22:
        raise ValueError("Input bitrate exceeds the MPEG program-stream rate field.")
    return rate


def _extended(value):
    """Round a rational to an x87 extended significand (64 bits, ties to even).

    Python floats have 53 significand bits. Keep the rounded value as a
    Fraction so subsequent operations do not silently round it to binary64.
    Clock magnitudes are finite and well inside the extended exponent range.
    """
    if not value:
        return Fraction(0)
    sign = -1 if value < 0 else 1
    value = abs(value)
    numerator, denominator = value.numerator, value.denominator
    exponent = numerator.bit_length() - denominator.bit_length()
    below_power = (numerator < denominator << exponent) if exponent >= 0 else (numerator << -exponent < denominator)
    if below_power:
        exponent -= 1
    shift = 63 - exponent
    if shift >= 0:
        numerator <<= shift
    else:
        denominator <<= -shift
    mantissa, remainder = divmod(numerator, denominator)
    if 2 * remainder > denominator or (2 * remainder == denominator and mantissa & 1):
        mantissa += 1
    return sign * (Fraction(mantissa, 1 << shift) if shift >= 0 else Fraction(mantissa << -shift))


def _legacy_frame_rate(rate):
    # The original table forms NTSC rates by dividing the nominal integer
    # rate by the binary64 constant 1.001. 30000/1001 rounds differently.
    return (rate.numerator / 1000) / 1.001 if rate.denominator == 1001 else float(rate)


def _double(value):
    """An x87 intermediate rounded when stored into a binary64 field."""
    return float(_extended(value))


def _scr_fields(clock27):
    # Native Windows writer multiplies by this stored reciprocal; division by
    # 300 gives different base ticks next to integral frame-time boundaries.
    base = math.floor(_double(Fraction(clock27) * Fraction(1.0 / 300.0)))
    return base * 300 + math.floor(clock27) % 300


class _NativeClock:
    """Reproduce the writer's stores and extended arithmetic without its SDK."""

    def __init__(self, video, audio):
        self.period = _double(1 / Fraction(_legacy_frame_rate(video.frame_rate)))
        self.audio_rate = _audio_byte_rate(audio)
        rate = native_mux_rate(video, audio) * 50
        # Buffer one video access unit (at least a packet), plus an audio
        # packet when present. Calculate each contribution before adding.
        video_prefill = _extended(Fraction(max(video.units[0].size, PACKET_SIZE) * 27000000, rate))
        audio_prefill = _extended(Fraction(PACKET_SIZE * 27000000, rate)) if audio is not None else 0
        self.delay27 = _double(video_prefill + audio_prefill)
        self.audio_shift27 = _double(Fraction(self.period) * 27000000)
        self.audio_time27 = self.delay27
        self.scr27 = 0.0

    def _video_time(self, index):
        seconds = _double(index * Fraction(self.period))
        return _double(Fraction(seconds) * 27000000)

    @staticmethod
    def _ticks(time27):
        return math.floor(_double(time27 * Fraction(1.0 / 300.0)))

    def video(self, decode_index, display_index):
        self.scr27 = self._video_time(decode_index)
        pts = self._ticks(_extended(Fraction(self._video_time(display_index)) + Fraction(self.delay27)))
        dts = self._ticks(_extended(Fraction(self.scr27) + Fraction(self.delay27)))
        return pts, dts

    def audio(self, amount):
        # Audio time advances with each actual packet, rounding at its stored
        # double field. Replacing these updates with an absolute byte offset
        # loses the original rounding at exponent boundaries.
        presentation = _extended(Fraction(self.audio_time27) + Fraction(self.audio_shift27))
        pts = self._ticks(presentation)
        self.scr27 = _double(presentation - Fraction(self.delay27))
        increment = _extended(Fraction(amount * 27000000) / self.audio_rate)
        self.audio_time27 = _double(increment + Fraction(self.audio_time27))
        return pts

    def pack(self):
        return _scr_fields(self.scr27)


def native_packets(video_data, audio_data, video, audio):
    """Generate native packs without consulting any PSS file or saved layout."""
    picture_positions = [m.start() for m in re.finditer(b"\x00\x00\x01\x00", video_data)]
    if len(picture_positions) != len(video.units):
        raise ValueError("Video picture indexing is incomplete.")
    duration = 1 / video.frame_rate
    order = sorted(range(len(video.units)), key=lambda i: video.units[i].pts)
    display = [0] * len(order)
    for position, i in enumerate(order):
        display[i] = position + 1
    # The first reference picture is decoded one frame before display.
    # Validate fixed frame-picture timing, instead of silently retiming fields.
    for i, unit in enumerate(video.units):
        expected = math.floor(i * duration * 90000 + Fraction(1, 2))
        presentation = math.floor((display[i] - 1) * duration * 90000 + Fraction(1, 2))
        if abs((unit.dts - video.units[0].dts) - expected) > 1 or abs(unit.pts - presentation) > 1:
            raise ValueError("Native PSS currently requires constant-rate MPEG frame pictures.")
    audio_rate = _audio_byte_rate(audio)
    mux_rate = native_mux_rate(video, audio)
    timing = _NativeClock(video, audio)
    buffer_bound = video.vbv_size // 128 + 6
    if not 0 < buffer_bound < 8192:
        raise ValueError("Video VBV buffer exceeds the native PSS header limit.")
    vpos = apos = 0
    first = True
    selection_picture = 0

    def picture_for_packet(offset, size):
        a = bisect_left(picture_positions, offset)
        b = bisect_left(picture_positions, offset + size)
        return a if a < b else None

    while vpos < len(video_data) or apos < len(audio_data):
        rate = math.ceil(((video.bit_rate if vpos < len(video_data) else 0)
                          + (audio_rate * 8 if apos < len(audio_data) else 0)) / 400)
        pack = bytearray(_pack(timing.pack(), rate))
        if first:
            pack += native_system(mux_rate, buffer_bound)
        for slot in range(4):
            available = min(PACKET_SIZE, PACK_SIZE - len(pack))
            if vpos == len(video_data) and apos == len(audio_data):
                pack += _padding(PACK_SIZE - len(pack))
                break
            # Selection budgets the pack header in the FIRST slot. The writer
            # actually deducts it from the LAST slot. This distinction affects
            # interleaving when a picture starts in the final 14 preview bytes.
            preview_size = PACKET_SIZE - 19 - (14 if slot == 0 else 0) - (18 if first else 0)
            next_picture = picture_for_packet(vpos, preview_size)
            if next_picture is not None:
                selection_picture = next_picture
            vt = selection_picture * duration
            is_video = vpos < len(video_data) and (apos == len(audio_data) or
                        vt <= duration + Fraction(apos, 1) / audio_rate)
            if is_video:
                capacity = available - 19 - (3 if first else 0)
                amount = min(capacity, len(video_data) - vpos)
                stuffing = capacity - amount if 0 < capacity - amount < 6 else 0
                picture = picture_for_packet(vpos, amount)
                if picture is not None:
                    pts, dts = timing.video(picture, display[picture])
                else:
                    pts = dts = None
                packet = _native_pes(0xe0, video_data[vpos:vpos + amount], pts, dts,
                                     buffer_bound if first else None, stuffing)
                vpos += amount
            else:
                capacity = available - 23
                amount = min(capacity, len(audio_data) - apos)
                stuffing = capacity - amount if 0 < capacity - amount < 6 else 0
                pts = timing.audio(amount)
                prefix = bytes((0xff, 0xa0 if audio.codec == 1 else 0xa1, 0, 0))
                packet = _native_pes(0xbd, prefix + audio_data[apos:apos + amount], pts,
                                     stuffing=stuffing)
                apos += amount
            first = False
            pack += packet
            if len(packet) < available:
                pack += _padding(available - len(packet))
        if len(pack) != PACK_SIZE:
            raise ValueError("Native pack size calculation failed.")
        yield bytes(pack)
    yield END
