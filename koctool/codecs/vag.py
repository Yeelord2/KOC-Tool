# modules/vag.py

import struct
import wave
import os

import numpy as np

from koctool.codecs.psx_adpcm import decode_psx_adpcm_mono, decode_headerless_psx_adpcm_mono, encode_psx_adpcm_mono

VAG_HEADER_SIZE = 0x30  # 48 bytes


class VAGHeader:
    def __init__(self):
        self.Magic = b""
        self.Version = 0
        self.DataSize = 0
        self.SampleRate = 0
        self.Channels = 1
        self.Name = ""
        self.DataOffset = VAG_HEADER_SIZE


def parse_vag_header(data: bytes) -> VAGHeader:
    """
    Basic VAGp header parser:

      0x00: 'VAGp'
      0x04: u32 version (BE)
      0x08: u32 reserved
      0x0C: u32 data size (BE)   [ADPCM size + 0x10 dummy header]
      0x10: u32 sample rate (BE)
      0x14: reserved
      0x18: reserved
      0x1C: reserved
      0x1E: u8  channels (often 1, or 0 meaning 'mono by default')
      0x20: name (0x10 bytes)
      0x30: start of payload (0x10 dummy + ADPCM)
    """
    if len(data) < VAG_HEADER_SIZE:
        raise ValueError("Data too small for VAG header")

    hdr = VAGHeader()

    hdr.Magic = data[0:4]
    if hdr.Magic != b"VAGp":
        raise ValueError(f"Not a VAGp file (magic={hdr.Magic!r})")

    hdr.Version    = struct.unpack(">I", data[0x04:0x08])[0]
    hdr.DataSize   = struct.unpack(">I", data[0x0C:0x10])[0]
    hdr.SampleRate = struct.unpack(">I", data[0x10:0x14])[0]
    hdr.Channels   = data[0x1E] or 1  # default to mono if 0

    name_bytes = data[0x20:0x30]
    zero = name_bytes.find(b"\x00")
    if zero != -1:
        name_bytes = name_bytes[:zero]
    hdr.Name = name_bytes.decode("ascii", errors="ignore")

    hdr.DataOffset = VAG_HEADER_SIZE
    return hdr


def decode_vag_from_bytes(file_bytes: bytes):
    """
    Decode a VAG file by:
      - parsing its header,
      - treating DataSize at 0x0C as (0x10 dummy + ADPCM),
      - decoding ADPCM via the PSX ADPCM decoder (which skips 0x10 dummy).

    Expected file layout:
      [0x00..0x2F] VAG header (0x30 bytes)
      [0x30..0x3F] 0x10 zero bytes (dummy header)
      [0x40..]     PSX ADPCM frames (16-byte blocks)
    """
    hdr = parse_vag_header(file_bytes)

    if hdr.Channels < 1:
        hdr.Channels = 1

    payload = file_bytes[hdr.DataOffset:]

    # hdr.DataSize includes 0x10 dummy + ADPCM
    if hdr.DataSize > 0 and hdr.DataSize <= len(payload):
        payload = payload[:hdr.DataSize]

    # Skip the 0x10 dummy header; stop at the sample's end flag (no end-marker click).
    from koctool.codecs.psx_adpcm import audible_length, decode_psx_adpcm_mono
    adpcm = payload[0x10:]
    pcm = decode_psx_adpcm_mono(adpcm[:audible_length(adpcm)])

    if pcm is None or len(pcm) == 0:
        raise ValueError("Decoded PCM is empty from PSX ADPCM decoder")

    return pcm.astype(np.int16), hdr.SampleRate or 44100, hdr.Channels, hdr


def build_vag_header(
    data_size: int,
    sample_rate: int,
    channels: int = 1,
    name: str = "",
    version: int = 0x00000020,
) -> bytes:
    """
    Build a minimal VAGp header.

    DataSize at 0x0C is:
        ADPCM_size + 0x10  (the 0x10 dummy header between VAG header and ADPCM)
    """
    if channels <= 0:
        channels = 1

    # DataSize = dummy(0x10) + ADPCM bytes
    data_size_with_dummy = data_size + 0x10

    name_bytes = name.encode("ascii", errors="ignore")[:0x10]
    name_bytes = name_bytes.ljust(0x10, b"\x00")

    hdr = bytearray(VAG_HEADER_SIZE)
    hdr[0:4] = b"VAGp"
    struct.pack_into(">I", hdr, 0x04, version)
    struct.pack_into(">I", hdr, 0x08, 0)                       # reserved
    struct.pack_into(">I", hdr, 0x0C, data_size_with_dummy)    # ADPCM + 0x10 dummy
    struct.pack_into(">I", hdr, 0x10, sample_rate)
    struct.pack_into(">I", hdr, 0x14, 0)                       # reserved
    struct.pack_into(">I", hdr, 0x18, 0)                       # reserved
    struct.pack_into(">I", hdr, 0x1C, 0)                       # reserved

    # Channels: 0 = mono, >0 = actual count
    if channels == 1:
        hdr[0x1E] = 0
    else:
        hdr[0x1E] = channels & 0xFF
    hdr[0x1F] = 0

    hdr[0x20:0x30] = name_bytes

    return bytes(hdr)


def pcm_to_vag_bytes(
    pcm: np.ndarray,
    sample_rate: int,
    channels: int = 1,
    name: str = "",
    pad_to_frames: int | None = None,
) -> bytes:
    """
    Convert PCM (16-bit) to a full VAG file (header + dummy 0x10 + ADPCM) in memory.

    - channels: only 1 supported.
    - pad_to_frames: if not None, pad ADPCM with extra *silent* frames (all 0x00)
                     so total frame count equals pad_to_frames.
    """
    if channels != 1:
        raise ValueError("pcm_to_vag_bytes: only mono is supported for now")

    if pcm.dtype != np.int16:
        pcm = pcm.astype(np.int16)

    # Use shared PSX ADPCM encoder
    adpcm_data = bytearray(encode_psx_adpcm_mono(pcm))

    frame_size = 16
    frames = len(adpcm_data) // frame_size

    if pad_to_frames is not None and pad_to_frames > frames:
        # Build a silent frame: header 0x0F (shift=0x0F, filter=0)
        # Flag 0x00, rest 0x00. Last frame's flag will be fixed later.
        silent = bytearray([0x0F, 0x00] + [0x00] * 14)
        extra = pad_to_frames - frames
        for _ in range(extra):
            adpcm_data += silent

        frames = len(adpcm_data) // frame_size

    # Ensure last frame end-flag = 0x03
    if len(adpcm_data) >= frame_size:
        # Set flag byte of last frame to 0x03
        adpcm_data[-(frame_size - 1)] = 0x03

        # OPTIONAL: Zero out the last frame's data bytes (2..15)
        last_frame_start = (frames - 1) * frame_size
        for i in range(2, frame_size):
            adpcm_data[last_frame_start + i] = 0x00

    header = build_vag_header(
        data_size=len(adpcm_data),
        sample_rate=sample_rate,
        channels=1,
        name=name,
    )

    dummy = b"\x00" * 0x10  # 16 zero bytes

    return header + dummy + bytes(adpcm_data)


def wav_to_vag(
    in_wav_path: str,
    out_vag_path: str,
    name: str = "",
    pad_to_frames: int | None = None,
):
    """
    Convert a 16-bit PCM WAV file to a mono VAG file on disk.

    Layout:
      [0x00..0x2F] VAG header
      [0x30..0x3F] 0x10 zero bytes
      [0x40..]     PSX ADPCM frames (0-padded if pad_to_frames is not None)
    """
    with wave.open(in_wav_path, "rb") as wf:
        nch = wf.getnchannels()
        sr = wf.getframerate()
        sw = wf.getsampwidth()
        nframes = wf.getnframes()

        if sw != 2:
            raise ValueError("Only 16-bit WAV supported for VAG encoding")
        if nch != 1:
            raise ValueError("This VAG encoder currently supports mono WAV only")

        pcm_bytes = wf.readframes(nframes)

    pcm = np.frombuffer(pcm_bytes, dtype="<i2").astype(np.int16)

    if not name:
        base = os.path.basename(out_vag_path)
        name, _ = os.path.splitext(base)

    vag_bytes = pcm_to_vag_bytes(
        pcm,
        sample_rate=sr,
        channels=1,
        name=name,
        pad_to_frames=pad_to_frames,
    )

    with open(out_vag_path, "wb") as f:
        f.write(vag_bytes)
