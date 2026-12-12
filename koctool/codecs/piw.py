# -*- coding: utf-8 -*-
"""
modules/piw.py

PIW texture decoding utilities (Baki's Image File - "PiW\0").

This module is intentionally UI-free. It outputs the same "images list" structure
that tm2.read_tim2_* returns, so TextureViewer can display PIW textures alongside TM2.

Observed header (little-endian) for KOC-related PIW samples:

0x00 u32 magic          = 0x00576950 ('PiW\0')
0x04 u16 ver_major?     = 0x0001
0x06 u16 ver_minor?     = 0x0001
0x08 u32 reserved
0x0C u32 header_size    = 0x80
0x10 u32 palette_size   = 0x400  (256 * 4)
0x14 u32 image_size     = 0x40000 (width*height for 8bpp)
0x18 u32 bpp            = 8 (or 4 in some variants)
0x1C u32 reserved
0x20 u32 width          = 512
0x24 u32 height         = 512
0x28 u32 reserved
0x2C u32 reserved
0x30 u32 color_count    = 256
0x34 u32 flags?         = 1
0x38 u32 reserved
0x3C u32 reserved
0x40..0x7F strings / copyright text (optional)

Data layout:
- palette at offset header_size, length palette_size (entries are 4 bytes BGRA)
- pixel indices at offset header_size + palette_size, length image_size
- file may contain trailing padding beyond image_size

Alpha is stored in PS2-style range 0..0x80-ish. TextureViewer applies the same
"Ignore PS2 Transparency" expansion (a*2) as TIM2 preview logic, but for consistency
we store the palette alpha as the on-disk value (0..255) and let the viewer expand
when requested. This decoder preserves stored alpha; display code performs the expansion.
"""

from __future__ import annotations

import io
import struct
from dataclasses import dataclass
from typing import List, Tuple, Dict, Any

import numpy as np
from PIL import Image


@dataclass
class PIWHeader:
    header_size: int
    palette_size: int
    image_size: int
    bpp: int
    width: int
    height: int
    color_count: int
    ver_major: int = 1
    ver_minor: int = 1


def _u32le(b: bytes, off: int) -> int:
    return struct.unpack_from("<I", b, off)[0]


def _u16le(b: bytes, off: int) -> int:
    return struct.unpack_from("<H", b, off)[0]


def parse_piw_header(data: bytes) -> PIWHeader:
    if not data or len(data) < 0x40:
        raise ValueError("PIW: file too small")

    if data[:4] != b"PiW\x00":
        raise ValueError("PIW: bad magic (expected 'PiW\\0')")

    ver_major = _u16le(data, 0x04)
    ver_minor = _u16le(data, 0x06)

    header_size = _u32le(data, 0x0C)
    palette_size = _u32le(data, 0x10)
    image_size = _u32le(data, 0x14)
    bpp = _u32le(data, 0x18)
    width = _u32le(data, 0x20)
    height = _u32le(data, 0x24)
    color_count = _u32le(data, 0x30)

    # Basic sanity / fallbacks
    if header_size <= 0 or header_size > len(data):
        header_size = 0x80

    if width <= 0 or height <= 0:
        raise ValueError("PIW: invalid dimensions")

    # Some files may omit palette_size/color_count; infer from bpp.
    # For direct-color PIW (e.g., 32bpp / PSMCT32), there is no palette.
    if palette_size <= 0:
        if bpp in (24, 32):
            palette_size = 0
        elif bpp == 4:
            palette_size = 16 * 4
        else:
            # Default to 256-entry CLUT for 8bpp indexed
            palette_size = 256 * 4

    if color_count <= 0:
        color_count = (palette_size // 4) if palette_size else 0

    # Infer image_size if missing

    # Infer image_size if missing
    if image_size <= 0:
        if bpp == 32:
            image_size = (width * height) * 4
        elif bpp == 24:
            image_size = (width * height) * 3
        elif bpp == 4:
            image_size = (width * height) // 2
        else:
            image_size = (width * height)

    return PIWHeader(
        header_size=int(header_size),
        palette_size=int(palette_size),
        image_size=int(image_size),
        bpp=int(bpp),
        width=int(width),
        height=int(height),
        color_count=int(color_count),
        ver_major=int(ver_major),
        ver_minor=int(ver_minor),
    )


def _unswizzle_clut_256_entries(entries: List[bytes]) -> List[bytes]:
    """Unsizzle a 256-color PS2 CLUT (common 8bpp palette swizzle).

    Many PS2 formats store 256-entry CLUTs with index bits 3 and 4 swapped.
    This converts *swizzled on-disk* order -> *linear* order.
    """
    if len(entries) != 256:
        return entries

    out = [b"\x00\x00\x00\x00"] * 256
    for i in range(256):
        j = (i & ~0x18) | ((i & 0x08) << 1) | ((i & 0x10) >> 1)  # swap bit3/bit4
        out[i] = entries[j]
    return out


def _decode_palette_rgba(pal_bytes: bytes, *, deswizzle: bool = True) -> List[Tuple[int, int, int, int]]:
    """Decode RGBA palette bytes into RGBA tuples (alpha preserved as stored).

    PIW palettes for KOC appear to be RGBA on disk (not BGRA).
    """
    if not pal_bytes:
        return []

    count = len(pal_bytes) // 4
    # Split into 4-byte entries first so we can deswizzle safely.
    entries = [pal_bytes[i * 4:(i + 1) * 4] for i in range(count)]
    if deswizzle and count == 256:
        entries = _unswizzle_clut_256_entries(entries)

    out: List[Tuple[int, int, int, int]] = []
    for ent in entries:
        r, g, b, a = ent
        # Keep on-disk alpha as-is (0..255). TextureViewer's "Ignore PS2 Transparency" option
        # performs optional expansion for PS2-range TIM2/PIW when desired.
        out.append((r, g, b, int(a)))
    return out


def _unpack_4bpp_to_8bpp(packed: bytes, pixel_count: int) -> bytes:
    """Expand packed 4bpp indices to one byte per pixel (low nibble first)."""
    pixel_count = max(0, int(pixel_count))
    out = np.zeros(pixel_count, dtype=np.uint8)
    used = min(len(packed), (pixel_count + 1) // 2)
    if used:
        source = np.frombuffer(packed, dtype=np.uint8, count=used)
        pairs = np.empty(used * 2, dtype=np.uint8)
        pairs[0::2] = source & 0x0F
        pairs[1::2] = source >> 4
        count = min(pixel_count, pairs.size)
        out[:count] = pairs[:count]
    return out.tobytes()


def decode_piw_bytes(data: bytes, source_name: str = "<buffer>") -> Dict[str, Any]:
    """Decode PIW and return a dict suitable for TextureViewer.

    Supports:
      - Indexed PIW (4/8bpp) with CLUT
      - Direct-color PIW (PSMCT32 / PSMCT24) with per-pixel color (no CLUT)
    """
    hdr = parse_piw_header(data)

    w, h = hdr.width, hdr.height
    pixel_count = w * h

    # Data offsets
    pal_off = hdr.header_size
    img_off = hdr.header_size + hdr.palette_size

    # ---- Direct-color (no palette) ----
    if hdr.bpp in (32, 24) and hdr.palette_size == 0:
        bpp_bytes = 4 if hdr.bpp == 32 else 3
        need = pixel_count * bpp_bytes

        # Prefer header-reported image_size, but clamp/sanitize.
        img_size = hdr.image_size if hdr.image_size > 0 else need
        img_size = min(img_size, len(data) - hdr.header_size)
        img_bytes = data[hdr.header_size:hdr.header_size + img_size]

        # Ensure at least one full frame worth of bytes (pad if short).
        if len(img_bytes) < need:
            img_bytes = img_bytes + (b"\x00" * (need - len(img_bytes)))
        else:
            img_bytes = img_bytes[:need]

        if hdr.bpp == 32:
            # Match tm2.convert_psmct32(): interpret as R,G,B,A (no alpha scaling)
            arr = np.frombuffer(img_bytes, dtype=np.uint8).reshape((h, w, 4))
            pil_image = Image.fromarray(arr, "RGBA")
            palette = []
            idx_bytes = b""  # not used for direct-color
        else:
            # 24bpp direct color (rare): RGB, opaque alpha
            arr = np.frombuffer(img_bytes, dtype=np.uint8).reshape((h, w, 3))
            rgba = np.zeros((h, w, 4), dtype=np.uint8)
            rgba[:, :, :3] = arr
            rgba[:, :, 3] = 255
            pil_image = Image.fromarray(rgba, "RGBA")
            palette = []
            idx_bytes = b""

        return {
            "header": hdr,
            "palette": palette,
            "indices": idx_bytes,
            "pil_image": pil_image,
            "source_name": source_name,
        }

    # ---- Indexed (with palette) ----
    if pal_off + hdr.palette_size > len(data):
        raise ValueError("PIW: palette exceeds file length")

    pal_bytes = data[pal_off:pal_off + hdr.palette_size]
    palette = _decode_palette_rgba(pal_bytes)

    # Image bytes may be padded; clamp to available data.
    img_bytes = data[img_off:img_off + hdr.image_size]
    if len(img_bytes) < hdr.image_size:
        img_bytes = img_bytes + (b"\x00" * (hdr.image_size - len(img_bytes)))

    if hdr.bpp == 4:
        idx_bytes = _unpack_4bpp_to_8bpp(img_bytes, pixel_count)
        max_idx = 16
    else:
        idx_bytes = img_bytes[:pixel_count]
        if len(idx_bytes) < pixel_count:
            idx_bytes = idx_bytes + (b"\x00" * (pixel_count - len(idx_bytes)))
        max_idx = 256

    if not palette:
        palette = [(i, i, i, 255) for i in range(max_idx)]

    if len(palette) < max_idx:
        palette = palette + [(0, 0, 0, 255)] * (max_idx - len(palette))

    pal_arr = np.array(palette[:max_idx], dtype=np.uint8)
    idx = np.frombuffer(idx_bytes, dtype=np.uint8)
    if idx.size != pixel_count:
        idx = np.resize(idx, pixel_count)
    pix = pal_arr[idx].reshape((h, w, 4))
    pil_image = Image.fromarray(pix, "RGBA")

    return {
        "header": hdr,
        "palette": palette[:max_idx],
        "indices": idx_bytes,
        "pil_image": pil_image,
        "source_name": source_name,
    }


def read_piw_bytes(data: bytes, source_name: str = "<buffer>"):
    """Return the TextureViewer-compatible images list."""
    decoded = decode_piw_bytes(data, source_name=source_name)
    hdr: PIWHeader = decoded["header"]
    palette = decoded["palette"]
    pil_image = decoded["pil_image"]

    # Mirror tm2.py keys used by TextureViewer.
    # Keep names consistent with TIM2 terminology where possible.
    if hdr.bpp == 32 and hdr.palette_size == 0:
        format_name = "PSMCT32"
        storage_mode = "PSMCT32"
    elif hdr.bpp == 24 and hdr.palette_size == 0:
        format_name = "PSMCT24"
        storage_mode = "PSMCT24"
    elif hdr.bpp == 4:
        format_name = "PSMT4"
        storage_mode = "INDEX4"
    else:
        format_name = "PSMT8"
        storage_mode = "INDEX8"

    return [{
        "width": hdr.width,
        "height": hdr.height,
        "storage_mode": storage_mode,
        "format": storage_mode,        # keep same key as TM2
        "format_name": format_name,
        "raw_picture_format": None,
        "image_size": hdr.image_size,
        "clut_size": hdr.palette_size,
        "color_count": hdr.color_count,
        "image_type": None,
        "pil_image": pil_image,
        "palette": palette,
        "piw_header": hdr,
    }]


def read_piw_file(path: str):
    with open(path, "rb") as f:
        data = f.read()
    return read_piw_bytes(data, source_name=path)
