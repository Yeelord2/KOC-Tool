#!/usr/bin/env python3
"""
SFD (Sofdec) utilities for King of Colosseum: Media Player

- Parse SofdecStream header to get original video/audio filenames.
- Export raw video (.m2v) via PyAV.
- Export raw SFA/ADX audio bitstream (.sfa) via PyAV.
"""

import os
import io
import av


def _read_c_string(data: bytes, offset: int, max_len: int = 0x40) -> str:
    """
    Read a null-terminated ASCII string from data starting at offset,
    up to max_len bytes. Returns stripped string (no trailing spaces).
    """
    end = min(len(data), offset + max_len)
    chunk = data[offset:end]
    # Stop at first 0x00
    if b'\x00' in chunk:
        chunk = chunk.split(b'\x00', 1)[0]
    try:
        txt = chunk.decode('ascii', errors='ignore')
    except Exception:
        txt = ''
    return txt.strip()


SOFDEC_NAME_SIZE = 12  # DOS 8.3 name ("KC2OPE~1.M2V", "WBGM000 .SFA"), then a YYYYMMDDhhmm stamp


def _read_sofdec_name(data: bytes, offset: int) -> str:
    """Read the fixed 12-byte 8.3 field; drop the space padding before the dot."""
    raw = bytes(data[offset:offset + SOFDEC_NAME_SIZE]).split(b'\x00', 1)[0]
    text = raw.decode('ascii', errors='ignore')
    stem, dot, extension = text.partition('.')
    stem, extension = stem.strip(), extension.strip()
    return f'{stem}.{extension}' if dot and stem and extension else stem or extension


def parse_sofdec_filenames(sfd_bytes):
    """
    Exact Sofdec logic:

    - Find "SofdecStream" signature.
    - Video filename is at offset (signature_pos + 0x1A0).
    - Audio filename is at offset (signature_pos + 0x1E0).
    Each is a 12-byte 8.3 name followed by a creation timestamp (not part of it).

    Returns dict like:
      { "video_name": "KC2OPE~1.M2V", "audio_name": "WBGM000.SFA" }
    """
    result = {}

    sig = b"SofdecStream"
    idx = sfd_bytes.find(sig)
    if idx == -1:
        return result

    # Video filename at idx + 0x1A0
    vid_off = idx + 0x1A0
    if vid_off < len(sfd_bytes):
        vname = _read_sofdec_name(sfd_bytes, vid_off)
        if vname:
            result["video_name"] = vname

    # Audio filename at idx + 0x1E0
    aud_off = idx + 0x1E0
    if aud_off < len(sfd_bytes):
        aname = _read_sofdec_name(sfd_bytes, aud_off)
        if aname:
            result["audio_name"] = aname

    return result


def export_sfd_video_m2v(sfd_bytes: bytes, out_path: str):
    """
    Demux the first video stream from an SFD and write raw MPEG-2 video.
    """
    try:
        container = av.open(io.BytesIO(sfd_bytes), format='mpeg')
        video_streams = [s for s in container.streams if s.type == 'video']
        if not video_streams:
            container.close()
            raise RuntimeError("No video stream found in this SFD.")
        v_stream = video_streams[0]

        with open(out_path, "wb") as f_out:
            for packet in container.demux(v_stream):
                if packet.stream.index == v_stream.index and packet.size > 0:
                    f_out.write(bytes(packet))

        container.close()
    except Exception as e:
        raise RuntimeError(f"Failed to export SFD video: {e}")


def export_sfd_sfa_bitstream(sfd_bytes: bytes, out_path: str):
    """
    Export the original SFA/ADX bitstream as a .sfa file
    by demuxing the first audio stream and dumping its packets.
    """
    try:
        container = av.open(io.BytesIO(sfd_bytes), format='mpeg')
    except Exception as e:
        raise RuntimeError(f"Failed to open SFD for audio: {e}")

    audio_streams = [s for s in container.streams if s.type == 'audio']
    if not audio_streams:
        container.close()
        raise RuntimeError("No audio stream found in this SFD.")

    a_stream = audio_streams[0]

    try:
        with open(out_path, "wb") as f_out:
            for packet in container.demux(a_stream):
                if packet.stream.index == a_stream.index and packet.size > 0:
                    f_out.write(bytes(packet))
    except Exception as e:
        container.close()
        raise RuntimeError(f"Failed to export SFA: {e}")

    container.close()
