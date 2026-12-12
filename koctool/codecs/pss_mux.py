"""Reference-free MPEG-2 / Sony SShd multiplexer.

MPEG picture timing comes from libavformat's MPEG video parser (via PyAV).
The PS2 private-stream framing and the program-stream scheduler are implemented
here. No PSS template, external executable, transcoding, or guessed frame rate.
See reports/PSS_MUXER.md for the algorithm, sources and validation limits.
"""
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import math
import os
from pathlib import Path
import struct
import tempfile

PACK_SIZE = 16384
CLOCK = 90_000
PREFIX = b"\x00\x00\x01"
END = PREFIX + b"\xb9"
FRAME_RATES = {1: Fraction(24000, 1001), 2: Fraction(24), 3: Fraction(25),
               4: Fraction(30000, 1001), 5: Fraction(30), 6: Fraction(50),
               7: Fraction(60000, 1001), 8: Fraction(60)}


@dataclass(frozen=True)
class AudioInfo:
    codec: int
    sample_rate: int
    channels: int
    interleave: int
    body_size: int
    samples: int
    header: bytes

    @property
    def group_size(self):
        return self.channels * self.interleave

    @property
    def group_samples(self):
        return self.interleave // 2 if self.codec == 1 else self.interleave // 16 * 28

    @property
    def duration(self):
        return Fraction(self.samples, self.sample_rate)


@dataclass(frozen=True)
class AccessUnit:
    offset: int
    size: int
    pts: int
    dts: int
    duration: int


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    frame_rate: Fraction
    bit_rate: int
    vbv_size: int
    units: tuple
    sha256: str

    @property
    def duration(self):
        return Fraction(max(u.pts + u.duration for u in self.units), CLOCK)


@dataclass(frozen=True)
class MuxResult:
    path: Path
    size: int
    pictures: int
    video_duration: float
    audio_duration: float | None
    mux_rate: int
    video_sha256: str
    ss2_sha256: str | None
    pss_sha256: str


def read_ss2(path):
    path = Path(path)
    with path.open("rb") as f:
        h = f.read(40)
    if len(h) != 40 or h[:4] != b"SShd" or h[32:36] != b"SSbd":
        raise ValueError("Audio must be an SS2/ADS file with SShd and SSbd headers.")
    length, codec, rate, channels, interleave = struct.unpack_from("<5I", h, 4)
    body = struct.unpack_from("<I", h, 36)[0]
    if length != 24 or codec not in (1, 0x10):
        raise ValueError("Supported SS2: standard 24-byte SShd, PCM16LE (1) or PS2 ADPCM (16).")
    if not 8000 <= rate <= 48000 or channels not in (1, 2):
        raise ValueError("SS2 must have 1 or 2 channels and a sample rate from 8000 to 48000 Hz.")
    block = 2 if codec == 1 else 16
    if not interleave or interleave % block or interleave * channels > 65536:
        raise ValueError("Invalid SS2 channel interleave.")
    if not body or body != path.stat().st_size - 40 or body % (interleave * channels):
        raise ValueError("SSbd size must match the complete body and contain whole channel groups.")
    samples = body // channels // block * (1 if codec == 1 else 28)
    return AudioInfo(codec, rate, channels, interleave, body, samples, h)


def _bits(data, offset, count):
    value = int.from_bytes(data, "big")
    return (value >> (len(data) * 8 - offset - count)) & ((1 << count) - 1)


def _sequence_info(head):
    if not head.startswith(PREFIX + b"\xb3") or len(head) < 12:
        raise ValueError("Video must start with an MPEG-2 elementary sequence header.")
    h = head[4:12]
    width, height = _bits(h, 0, 12), _bits(h, 12, 12)
    rate = FRAME_RATES.get(_bits(h, 28, 4))
    bitrate, vbv = _bits(h, 32, 18), _bits(h, 51, 10)
    ext = head.find(PREFIX + b"\xb5")
    if ext < 0 or len(head) < ext + 10 or head[ext + 4] >> 4 != 1:
        raise ValueError("An MPEG-2 sequence extension is required; MPEG-1 is not supported.")
    e = head[ext + 4:ext + 10]
    width |= _bits(e, 15, 2) << 12
    height |= _bits(e, 17, 2) << 12
    bitrate |= _bits(e, 19, 12) << 18
    vbv |= _bits(e, 32, 8) << 10
    if not rate or not width or not height or not vbv:
        raise ValueError("Invalid MPEG-2 dimensions, frame rate or VBV buffer size.")
    rate *= Fraction(_bits(e, 41, 2) + 1, _bits(e, 43, 5) + 1)
    return width, height, rate, bitrate * 400, vbv * 2048


def _ticks(value):
    """Round once on the common 90 kHz clock, without accumulated drift."""
    return math.floor(value * CLOCK + Fraction(1, 2))


def index_video(path):
    import av
    path = Path(path)
    with path.open("rb") as source:
        info = _sequence_info(source.read(4096))
        source.seek(0)
        units, digest, offset = [], hashlib.sha256(), 0
        # Raw MPEG demuxers otherwise advertise a default 25 fps in metadata.
        with av.open(str(path), format="mpegvideo", options={"framerate": str(info[2])}) as container:
            for packet in container.demux(video=0):
                if not packet.size:
                    continue
                data = bytes(packet)
                if source.read(len(data)) != data:
                    raise ValueError("MPEG parser skipped or changed source bytes; cannot mux losslessly.")
                digest.update(data)
                if packet.pts is None or packet.dts is None or packet.duration <= 0:
                    raise ValueError("MPEG picture timing is incomplete; supply a complete MPEG-2 elementary stream.")
                tb = packet.time_base
                unit = AccessUnit(offset, len(data), packet.pts * tb,
                                  packet.dts * tb, packet.duration * tb)
                if unit.pts < unit.dts or (units and unit.dts <= units[-1].dts):
                    raise ValueError("MPEG picture decode/presentation timestamps are inconsistent.")
                units.append(unit)
                offset += len(data)
        if not units or source.read(1):
            raise ValueError("Empty, truncated or unparsed MPEG video input.")
    origin = min(u.pts for u in units)
    units = tuple(AccessUnit(u.offset, u.size, _ticks(u.pts - origin), _ticks(u.dts - origin),
                             _ticks(u.pts - origin + u.duration) - _ticks(u.pts - origin)) for u in units)
    return VideoInfo(*info, units, digest.hexdigest())


def _pack_bits(fields):
    value, size = 0, 0
    for bits, field in fields:
        if not 0 <= field < 1 << bits:
            raise ValueError("MPEG header value is out of range.")
        value = (value << bits) | field
        size += bits
    if size % 8:
        raise ValueError("MPEG header is not byte aligned.")
    return value.to_bytes(size // 8, "big")


def _timestamp(ticks, tag):
    ticks &= (1 << 33) - 1
    return _pack_bits([(4, tag), (3, ticks >> 30), (1, 1),
                       (15, (ticks >> 15) & 32767), (1, 1), (15, ticks & 32767), (1, 1)])


def _pack(clock27, rate):
    base, ext = divmod(clock27, 300)
    base &= (1 << 33) - 1
    return PREFIX + b"\xba" + _pack_bits([
        (2, 1), (3, base >> 30), (1, 1), (15, (base >> 15) & 32767), (1, 1),
        (15, base & 32767), (1, 1), (9, ext), (1, 1), (22, rate), (2, 3), (5, 31), (3, 0)])


def _padding(size):
    if size < 6:
        raise ValueError("Padding packet is too small.")
    return PREFIX + b"\xbe" + struct.pack(">H", size - 6) + b"\xff" * (size - 6)


def _hash_file(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _same_file(a, b):
    return a.resolve() == b.resolve() or (a.exists() and b.exists() and os.path.samefile(a, b))


def mux_pss(video_path, audio_path, output_path, *, overwrite=False, progress=None):
    """Create and verify a PSS; pass audio_path=None for video only.

    Inputs are never modified. Output is published atomically after verification.
    """
    video_path, output_path = Path(video_path), Path(output_path)
    audio_path = Path(audio_path) if audio_path is not None else None
    if any(_same_file(output_path, p) for p in (video_path, audio_path) if p is not None):
        raise ValueError("Output must differ from the source files.")
    if output_path.exists() and not overwrite:
        raise FileExistsError(f"Output already exists: {output_path}")
    report = progress or (lambda text: None)
    report("Reading MPEG picture timing" + (" and SS2 audio..." if audio_path is not None else "..."))
    audio = read_ss2(audio_path) if audio_path is not None else None
    video = index_video(video_path)
    audio_hash = _hash_file(audio_path) if audio_path is not None else None
    from .pss_native import native_packets, native_mux_rate
    report("Scheduling native KOC packets...")
    # Work from immutable snapshots. Recheck source hashes before publication.
    video_data = video_path.read_bytes()
    audio_data = audio_path.read_bytes() if audio_path is not None else b""
    if (hashlib.sha256(video_data).hexdigest() != video.sha256 or
            (audio is not None and hashlib.sha256(audio_data).hexdigest() != audio_hash)):
        raise ValueError("A source file changed while being read.")
    if ((audio is not None and audio_data[:40] != audio.header) or
            _sequence_info(video_data[:4096]) != (video.width, video.height, video.frame_rate, video.bit_rate, video.vbv_size)):
        raise ValueError("A source header changed while being read.")
    rate = native_mux_rate(video, audio)
    report("Writing PSS...")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=output_path.stem + ".", suffix=".tmp", dir=output_path.parent, delete=False) as out:
            temporary = Path(out.name)
            for block in native_packets(video_data, audio_data, video, audio):
                out.write(block)
            out.flush()
            os.fsync(out.fileno())
        report("Verifying packet structure and source SHA-256 hashes...")
        verification = verify_pss(temporary)
        if verification["video_sha256"] != video.sha256 or verification["ss2_sha256"] != audio_hash:
            raise ValueError("Mux verification failed: elementary stream bytes differ from the sources.")
        if (_hash_file(video_path) != video.sha256 or
                (audio_path is not None and _hash_file(audio_path) != audio_hash)):
            raise ValueError("A source file changed during muxing.")
        result = MuxResult(output_path, temporary.stat().st_size, len(video.units), float(video.duration),
                           float(audio.duration) if audio is not None else None,
                           rate * 400, video.sha256, audio_hash,
                           verification["pss_sha256"])
        if overwrite:
            os.replace(temporary, output_path)
        else:
            # rename refuses an existing destination on Windows; hard-link
            # publication also provides that guarantee on POSIX.
            if os.name == "nt":
                os.rename(temporary, output_path)
            else:
                os.link(temporary, output_path)
                temporary.unlink()
        temporary = None
        return result
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def verify_pss(path):
    """Walk native pack/PES lengths independently and hash extracted streams.

    Native SCR follows picture/audio time, not a CBR byte-position clock.
    Continuation packs may repeat SCR; the final audio-only packs change rate.
    """
    hashes = {0xe0: hashlib.sha256(), 0xbd: hashlib.sha256()}
    counts = {0xe0: 0, 0xbd: 0}
    digest, packs, system_count, first_video = hashlib.sha256(), 0, 0, True
    audio_prefix = None
    with open(path, "rb") as f:
        while True:
            block = f.read(PACK_SIZE)
            digest.update(block)
            if block == END:
                if f.read(1):
                    raise ValueError("Bytes follow the program end code.")
                break
            if len(block) != PACK_SIZE or block[:4] != PREFIX + b"\xba":
                raise ValueError("Missing or truncated MPEG pack/end code.")
            h = block[4:14]
            if _bits(h, 0, 2) != 1 or any(_bits(h, p, 1) != 1 for p in (5, 21, 37, 47, 70, 71)) or h[-1] != 0xf8:
                raise ValueError("Invalid pack marker bits or stuffing.")
            scr = ((_bits(h, 2, 3) << 30) | (_bits(h, 6, 15) << 15) | _bits(h, 22, 15)) * 300 + _bits(h, 38, 9)
            rate = _bits(h, 48, 22)
            if not rate or _bits(h, 38, 9) >= 300 or (packs == 0 and scr != 0):
                raise ValueError("Invalid SCR or program mux rate.")
            position = 14
            while position < PACK_SIZE:
                if block[position:position + 3] != PREFIX or position + 6 > PACK_SIZE:
                    raise ValueError("Bad packet boundary.")
                stream = block[position + 3]
                end = position + 6 + int.from_bytes(block[position + 4:position + 6], "big")
                if end > PACK_SIZE:
                    raise ValueError("Packet overruns its pack.")
                if stream in hashes:
                    if end < position + 19 or block[position + 6] != 0x83:
                        raise ValueError("Invalid native PES header.")
                    flags, size = block[position + 7:position + 9]
                    extension = stream == 0xe0 and first_video
                    minimum = 13 if extension else 10
                    if flags & 0x3f != int(extension) or flags >> 6 not in (0, 2, 3) or not minimum <= size <= minimum + 5:
                        raise ValueError("Invalid PES flags or optional header size.")
                    payload_start = position + 9 + size
                    if payload_start >= end:
                        raise ValueError("Empty or truncated PES payload.")
                    timing_size = 10 if flags & 0xc0 == 0xc0 else (5 if flags & 0x80 else 0)
                    for off, tag in ((0, 3 if timing_size == 10 else 2), (5, 1))[:timing_size // 5]:
                        t = block[position + 9 + off:position + 14 + off]
                        if t[0] >> 4 != tag or not t[0] & t[2] & t[4] & 1:
                            raise ValueError("Invalid PES timestamp marker bits.")
                    if block[position + 9 + timing_size:position + 19] != b"\xff" * (10 - timing_size):
                        raise ValueError("Invalid PES timestamp stuffing.")
                    if extension:
                        if block[position + 19] != 0x1e or block[position + 20] & 0xe0 != 0x60:
                            raise ValueError("Invalid video P-STD extension.")
                    if block[position + 9 + minimum:payload_start] != b"\xff" * (size - minimum):
                        raise ValueError("Invalid PES header stuffing.")
                    payload = block[payload_start:end]
                    if stream == 0xbd:
                        if payload[:4] not in (b"\xff\xa0\0\0", b"\xff\xa1\0\0"):
                            raise ValueError("Invalid PS2 audio substream header.")
                        audio_prefix = audio_prefix or payload[:4]
                        if audio_prefix != payload[:4]:
                            raise ValueError("Audio substream changes codec.")
                        payload = payload[4:]
                        if not counts[stream] and (payload[:4] != b"SShd" or payload[32:36] != b"SSbd"):
                            raise ValueError("Missing SS2 audio headers.")
                    else:
                        first_video = False
                    hashes[stream].update(payload)
                    counts[stream] += len(payload)
                elif stream == 0xbe:
                    if block[position + 6:end] != b"\xff" * (end - position - 6):
                        raise ValueError("Invalid padding bytes.")
                elif stream == 0xbb:
                    if packs or position != 14 or end - position != 15:
                        raise ValueError("Invalid native system header position or size.")
                    h = block[position + 6:end]
                    if _bits(h, 0, 1) != 1 or _bits(h, 23, 1) != 1 or _bits(h, 34, 1) != 1 or h[6] != 0xe0 or h[7] & 0xe0 != 0xe0:
                        raise ValueError("Invalid native system header markers.")
                    system_count += 1
                else:
                    raise ValueError("Unexpected stream ID.")
                position = end
            packs += 1
    if not counts[0xe0] or system_count != 1:
        raise ValueError("Output is missing video or the system header.")
    return {"video_sha256": hashes[0xe0].hexdigest(),
            "ss2_sha256": hashes[0xbd].hexdigest() if counts[0xbd] else None,
            "video_bytes": counts[0xe0], "ss2_bytes": counts[0xbd], "packs": packs,
            "pss_sha256": digest.hexdigest()}
