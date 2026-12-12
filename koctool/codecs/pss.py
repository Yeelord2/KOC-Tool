#!/usr/bin/env python3
"""
PSS utilities for King of Colosseum: Media Player

- Audio:
    - SShd header parsing
    - PSS PES scanning to build raw SShd/SSbd buffer
    - PCM de-interleave for 0x200-byte stereo blocks
- Video:
    - Raw .m2v export by scanning PES packets
"""

import io
import struct
import numpy as np

# ---------- PSS audio PES parsing ----------

audio_segment = b'\x00\x00\x01\xBD'
pack_start    = b'\x00\x00\x01\xBA'
end_file      = b'\x00\x00\x01\xB9'

first_header_size = 0x3F
header_size       = 0x17

# ---------- Video demux constants (PSS) ----------

MAGIC_VIDEO = b'\x00\x00\x01\xE0'  # MPEG video start (PSS)
MAGIC_AUDIO = b'\x00\x00\x01\xBD'  # SShd/SSbd audio stream (PSS)

PCM_DTYPE = np.int16  # 16-bit signed PCM (LE)


def seek_next_audio(f):
    """Advance file pointer to next audio PES start or end-of-file mark (PSS)."""
    while True:
        block_id = f.read(4)
        if not block_id:
            return True  # EOF

        if block_id == pack_start:
            f.seek(0xA, 1)  # skip pack header
        elif block_id == audio_segment:
            return False
        elif block_id == end_file:
            return True
        else:
            block_size = f.read(2)
            if not block_size:
                return True
            size = int.from_bytes(block_size, 'big')
            f.seek(size, 1)


def initial_audio_block(f):
    """First audio block with extended header containing total audio size (PSS)."""
    b_size = int.from_bytes(f.read(2), 'big')
    # skip to total size field (game-specific layout)
    f.seek(0x3B - 0x6, 1)
    audio_total_size = int.from_bytes(f.read(4), 'little')
    data_size = b_size - first_header_size + 0x6
    return audio_total_size, data_size


def audio_block(f):
    """Subsequent audio block with shorter header (PSS)."""
    b_size = int.from_bytes(f.read(2), 'big')
    f.seek(-0x6, 1)
    f.seek(header_size, 1)
    data_size = b_size - header_size + 0x6
    return data_size


def build_full_audio_buffer_from_bytes(pss_bytes: bytes) -> bytes:
    """
    Collect all SShd audio payload from the PSS into a single bytes buffer.
    This is the raw SShd/SSbd audio stream for PSS files.
    """
    f = io.BytesIO(pss_bytes)
    return build_full_audio_buffer(f)


def build_full_audio_buffer(f):
    """
    Same as build_full_audio_buffer_from_bytes, but takes a file-like object.
    """
    f.seek(0)
    done = seek_next_audio(f)
    if done:
        f.seek(0)
        return b''

    total_size, first_block_size = initial_audio_block(f)
    chunks = [f.read(first_block_size)]

    while True:
        done = seek_next_audio(f)
        if done:
            break
        block_size = audio_block(f)
        chunks.append(f.read(block_size))

    f.seek(0)
    full = b''.join(chunks)
    if total_size > 0 and total_size <= len(full):
        full = full[:total_size]
    return full


# ---------- SShd parsing (PSS only) ----------

def parse_sshd_header(pss_bytes):
    """
    Search for 'SShd' in PSS data and parse 0x28-byte header.

      0x00: 'SShd'
      0x0C-0x0F: sample rate (LE)
      0x10-0x13: channels   (LE)
      0x14-0x17: interleave size in bytes (LE), often 0x200
    """
    sig = b'SShd'
    idx = pss_bytes.find(sig)
    if idx == -1 or idx + 0x28 > len(pss_bytes):
        return None

    hdr = pss_bytes[idx:idx+0x28]
    sample_rate      = int.from_bytes(hdr[0x0C:0x10], 'little')
    channels         = int.from_bytes(hdr[0x10:0x14], 'little')
    interleave_bytes = int.from_bytes(hdr[0x14:0x18], 'little')

    return {
        "offset": idx,
        "sample_rate": sample_rate,
        "channels": channels,
        "interleave": interleave_bytes,
        "raw_header": hdr,
    }


# ---------- PCM block de-interleave (for PSS playback / WAV export) ----------

def deinterleave_blocks_int16_stereo(raw_int16, interleave_bytes):
    """
    raw_int16: 1D np.int16 array containing L/R interleaved blocks:
      [L0, R0, L1, R1, ...] where each L/R block is interleave_bytes.

    Returns float32 array of shape (N, 2) with [L,R].
    """
    block_samples = interleave_bytes // 2  # 2 bytes per sample
    total_samples = len(raw_int16)
    block_pair_samples = block_samples * 2  # L+R

    if total_samples % block_pair_samples != 0:
        total_samples -= total_samples % block_pair_samples
        raw_int16 = raw_int16[:total_samples]

    num_pairs = total_samples // block_pair_samples
    tmp = raw_int16.reshape(num_pairs, 2, block_samples)  # [pair, LR, samples]

    left = tmp[:, 0, :].reshape(-1)
    right = tmp[:, 1, :].reshape(-1)
    stereo = np.stack([left, right], axis=1).astype(np.float32) / 32768.0
    return stereo


# ---------- PSS video export ----------

def export_pss_video_m2v(pss_bytes: bytes, out_path: str):
    """
    Export raw MPEG-2 elementary video stream (.m2v)
    Strips ALL PES (01E0) headers correctly.

    IMPORTANT:
    - Do NOT byte-scan for 00 00 01 E0 everywhere (false positives can occur inside video payload).
    - Only accept PES starts at known PSS in-sector offsets and with sane PES header fields.
    """
    data = pss_bytes
    size = len(data)

    SECTOR_SIZE = 0x800
    # Your known-good in-sector PES start offsets:
    # - ...00E is extremely common in your captures
    # - ...01D is the other case you mentioned
    VALID_INSECTOR_OFFSETS = {0x00E, 0x01D}

    def is_plausible_pes_at(i: int) -> bool:
        # Must be within bounds for minimal PES header parsing
        if i < 0 or i + 9 > size:
            return False

        # Must be aligned to expected PSS location within a 0x800 sector
        if (i % SECTOR_SIZE) not in VALID_INSECTOR_OFFSETS:
            return False

        if data[i:i+4] != MAGIC_VIDEO:
            return False

        pes_len = int.from_bytes(data[i+4:i+6], "big")
        # PSS uses PES_packet_length; it should at least cover 3 bytes (flags+hdr_len) plus hdr_len
        if pes_len < 3:
            return False

        flags1 = data[i+6]
        flags2 = data[i+7]
        hdr_len = data[i+8]

        # MPEG PES: flags1 high bits should be '10' (0x80..0xBF typically)
        if (flags1 & 0xC0) != 0x80:
            return False

        # hdr_len must fit inside pes_len minus the 3 bytes (flags1, flags2, hdr_len)
        if hdr_len > (pes_len - 3):
            return False

        # sanity cap: KOC2-like PES headers are small; stop wild values from false matches
        if hdr_len > 0x30:
            return False

        payload_start = i + 9 + hdr_len
        if payload_start > size:
            return False

        # payload_end based on PES length, but clamp to file size
        payload_end = payload_start + (pes_len - (3 + hdr_len))
        if payload_end <= payload_start:
            return False

        return True

    written = 0
    with open(out_path, "wb") as out:
        # Walk sector-by-sector and only check the two legal offsets.
        # This prevents "E0" patterns inside payload from being mistaken as PES.
        for sector_base in range(0, size - 9, SECTOR_SIZE):
            for off in VALID_INSECTOR_OFFSETS:
                i = sector_base + off
                if i + 9 > size:
                    continue
                if not is_plausible_pes_at(i):
                    continue

                pes_len = int.from_bytes(data[i+4:i+6], "big")
                hdr_len = data[i+8]

                payload_start = i + 9 + hdr_len
                payload_end = payload_start + (pes_len - (3 + hdr_len))
                if payload_end > size:
                    payload_end = size

                out.write(data[payload_start:payload_end])
                written += payload_end - payload_start
    if not written:
        import os
        os.remove(out_path)
        raise ValueError("No PSS video packets were found. Sofdec (.sfd) movies are MPEG-1 and must be "
                         "exported with the SFD tools.")
    return written
