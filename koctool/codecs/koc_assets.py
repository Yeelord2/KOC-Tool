#!/usr/bin/env python3
"""King of Colosseum model/texture converters and KOC2 .comp compressor.

The format is Spike's small PS2 LZSS variant:

* 4096-byte ring buffer, initially zero-filled.
* Decoder write position starts at ring index 1.
* The compressor uses ONE binary search tree with a 17-byte lookahead.
* Equal-length matches select the last candidate visited in that tree.
* Deleting a two-child node promotes its in-order predecessor.
* Control bytes are read least-significant bit first.
* Control bit 1 = one literal byte follows.
* Control bit 0 = two-byte match token follows.
* Match token: low 12 bits are the ring source position, high nibble is
  length - 2, giving match lengths from 2 through 17 bytes.
* Ring index 0 is the search sentinel and the end-of-stream source index.
  When the current write position is 0 the encoder emits a literal.

The compressor in LZSS.py never uses a reference .comp file. It builds matches from
the same ring-buffer state that the game decompressor sees, then pads the
result to the PS2-friendly 0x800-byte boundary used by the sample file.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import math
import os
from pathlib import Path
import struct
import sys
import threading
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


if __package__:
    from koctool.codecs.LZSS import CompressionError, CompressionResult, DEFAULT_PADDING, MDL_CHUNK_HEADER_SIZE, MDL_CHUNK_ALIGNMENT, MDL_PACKET_TAG_OFFSET, compress_bytes, compress_mdl, ARCHIVE_ALLOCATION_ALIGNMENT, decompress_comp, compress_file, default_output_path, mdl_payload_size, pad_bytes
else:
    from koctool.codecs.LZSS import CompressionError, CompressionResult, DEFAULT_PADDING, MDL_CHUNK_HEADER_SIZE, MDL_CHUNK_ALIGNMENT, MDL_PACKET_TAG_OFFSET, compress_bytes, compress_mdl, ARCHIVE_ALLOCATION_ALIGNMENT, decompress_comp, compress_file, default_output_path, mdl_payload_size, pad_bytes


MODEL_FORMAT_NAMES = {"koc1": "KOC Red/Green", "koc2": "KOC2"}
MODEL_VERTEX_STRIDES = {"koc1": 64, "koc2": 24}
MODEL_VERTEX_UNITS = {"koc1": 4, "koc2": 3}
MODEL_UNPACK_COMMANDS = {"koc1": 0x6C, "koc2": 0x6D}
MODEL_FIXED_SCALE = 4096
MODEL_STREAM_OFFSET = 0x58
MODEL_PACKET_HEADER_SIZE = 0x38
MODEL_VERTEX_ADDRESS = 3
VIF_VECTOR_LIMIT = 256
VIF_MSCNT = 0x17000000
DMA_END = 0x70000000
KOC1_IMPLICIT_COLOR = (255.0, 255.0, 255.0, 127.0)
# Some native Red/Green meshes have almost-white exporter tints (e.g. Don Frye's
# 255/253/254). Packed KOC2 vertices have no RGB lane; permit at most 2/255
# of RGB normalization, keeping alpha and the unsupported UV lane strict.
KOC1_WHITE_TOLERANCE = 2.0


class ModelConversionError(ValueError):
    """The input cannot be represented in the requested model format."""


@dataclass(frozen=True)
class ModelPacket:
    offset: int
    leading: bytes
    header: bytes
    vertices: bytes
    vertex_count: int


@dataclass(frozen=True)
class ModelChunk:
    offset: int
    header: bytes
    packets: tuple[ModelPacket, ...]


@dataclass(frozen=True)
class ParsedModel:
    format: str
    chunks: tuple[ModelChunk, ...]
    payload_size: int
    input_size: int

    @property
    def vertex_count(self) -> int:
        return sum(p.vertex_count for c in self.chunks for p in c.packets)

    @property
    def packet_count(self) -> int:
        return sum(len(c.packets) for c in self.chunks)


@dataclass(frozen=True)
class ModelConversionResult:
    source_format: str
    target_format: str
    chunks: int
    packets: int
    vertices: int
    input_size: int
    output_size: int
    removed_padding: int
    max_quantization_error: float
    normalized_vertex_colours: int = 0


def parse_model(data: bytes) -> ParsedModel:
    """Parse sized chunks and VIF packets, never search for byte signatures."""
    payload_size = mdl_payload_size(data)
    chunks = []
    formats = set()
    pos = 0
    while pos < payload_size:
        if pos + MDL_CHUNK_HEADER_SIZE > payload_size:
            raise ModelConversionError(f"Truncated model chunk at 0x{pos:X}.")
        size = struct.unpack_from("<I", data, pos)[0]
        tag = struct.unpack_from("<I", data, pos + MDL_PACKET_TAG_OFFSET)[0]
        if (
            size < MDL_CHUNK_HEADER_SIZE
            or size % MDL_CHUNK_ALIGNMENT
            or pos + size > payload_size
            or tag >> 24 != 0x60
            or (tag & 0xFFFFFF) * 16 + MDL_CHUNK_HEADER_SIZE != size
        ):
            raise ModelConversionError(f"Invalid chunk size or packet count at 0x{pos:X}.")

        end = pos + size
        cursor = pos + MODEL_STREAM_OFFSET
        packets = []
        chunk_format = None
        while cursor + 4 <= end:
            leading_start = cursor
            while cursor + 4 <= end and struct.unpack_from("<I", data, cursor)[0] == 0:
                cursor += 4
            if cursor == end or struct.unpack_from("<I", data, cursor)[0] == DMA_END:
                cursor = leading_start
                break
            # Metadata is V4_32 UNPACK, three vectors at VU address zero.
            command = struct.unpack_from("<I", data, cursor)[0]
            if command != 0x6C038000 or cursor + MODEL_PACKET_HEADER_SIZE > end:
                raise ModelConversionError(f"Unsupported VIF packet at 0x{cursor:X}.")
            vertex_command = struct.unpack_from("<I", data, cursor + 0x34)[0]
            opcode = vertex_command >> 24
            fmt = next((key for key, value in MODEL_UNPACK_COMMANDS.items() if value == opcode), None)
            if fmt is None or vertex_command & 0xFFFF != 0x8000 | MODEL_VERTEX_ADDRESS:
                raise ModelConversionError(f"Unsupported vertex UNPACK at 0x{cursor + 0x34:X}.")
            if chunk_format is not None and chunk_format != fmt:
                raise ModelConversionError("Mixed vertex encodings within a chunk are not supported.")
            chunk_format = fmt
            formats.add(fmt)
            count = struct.unpack_from("<I", data, cursor + 0x24)[0] & 0x7FFF
            units = MODEL_VERTEX_UNITS[fmt]
            vector_count = ((vertex_command >> 16) & 0xFF) or VIF_VECTOR_LIMIT
            if not count or count * units != vector_count:
                raise ModelConversionError(f"Inconsistent vertex count at 0x{cursor:X}.")
            if MODEL_VERTEX_ADDRESS + vector_count > VIF_VECTOR_LIMIT:
                raise ModelConversionError(f"Vertex packet exceeds the VU buffer at 0x{cursor:X}.")
            vertex_start = cursor + MODEL_PACKET_HEADER_SIZE
            vertex_end = vertex_start + count * MODEL_VERTEX_STRIDES[fmt]
            if vertex_end + 4 > end or struct.unpack_from("<I", data, vertex_end)[0] != VIF_MSCNT:
                raise ModelConversionError(f"Truncated vertex data or missing MSCNT at 0x{cursor:X}.")
            packets.append(ModelPacket(
                cursor, data[leading_start:cursor], data[cursor:vertex_start],
                data[vertex_start:vertex_end], count,
            ))
            cursor = vertex_end + 4

        footer = data[cursor:end]
        if not packets:
            if size != 0x70 or (any(footer) and footer != bytes(8) + struct.pack('<4I', DMA_END, 0, 0, 0)):
                raise ModelConversionError(f"Invalid empty model chunk at 0x{pos:X}.")
        elif chunk_format == "koc1":
            if len(footer) < 16 or any(footer[:-16]) or footer[-16:] != struct.pack("<4I", DMA_END, 0, 0, 0):
                raise ModelConversionError(f"Invalid Red/Green DMA end tag in chunk at 0x{pos:X}.")
        elif len(footer) < 16 or any(footer):
            raise ModelConversionError(f"Unsupported KOC2 chunk footer at 0x{pos:X}.")
        chunks.append(ModelChunk(pos, data[pos:pos + MODEL_STREAM_OFFSET], tuple(packets)))
        pos = end

    if not chunks or len(formats) != 1:
        raise ModelConversionError("Expected one consistent KOC Red/Green or KOC2 model format.")
    return ParsedModel(formats.pop(), tuple(chunks), payload_size, len(data))


def _convert_vertices(packet: ModelPacket, source_format: str, position_scale=MODEL_FIXED_SCALE) -> tuple[bytes, float, int]:
    output = bytearray()
    error = 0.0
    normalized = 0
    if source_format == "koc1":
        for index, vertex in enumerate(struct.iter_unpack("<16f", packet.vertices)):
            context = f"Packet 0x{packet.offset:X}, vertex {index + 1}"
            if not all(math.isfinite(value) for value in vertex):
                raise ModelConversionError(f"{context}: non-finite floating-point value.")
            if vertex[15] != 0.0:
                raise ModelConversionError(f"{context}: KOC2 cannot store the final UV component {vertex[15]:g}.")
            if vertex[11] != KOC1_IMPLICIT_COLOR[3] or any(
                    not 255.0-KOC1_WHITE_TOLERANCE <= value <= 255.0 for value in vertex[8:11]):
                raise ModelConversionError(f"{context}: KOC2 cannot store this vertex color {vertex[8:12]}.")
            normalized += vertex[8:12] != KOC1_IMPLICIT_COLOR
            # XYZ/W use the selected model bank's scale. The last lane keeps
            # the skin weight at 4096 even when body XYZ/W use scale 16.
            values = vertex[:8] + vertex[12:15] + (vertex[3],)
            scales = (position_scale,) * 4 + (MODEL_FIXED_SCALE,) * 8
            fixed = tuple(math.trunc(value * scale) for value, scale in zip(values, scales))
            if any(value < -32768 or value > 32767 for value in fixed):
                raise ModelConversionError(f"{context}: value exceeds the KOC2 signed 16-bit range.")
            error = max(error, *(abs(a - b / scale) for a, b, scale in zip(values, fixed, scales)))
            output.extend(struct.pack("<12h", *fixed))
    else:
        for index, vertex in enumerate(struct.iter_unpack("<12h", packet.vertices)):
            if math.trunc(vertex[11] * position_scale / MODEL_FIXED_SCALE) != vertex[3]:
                raise ModelConversionError(
                    f"Packet 0x{packet.offset:X}, vertex {index + 1}: inconsistent duplicate skin weights."
                )
            values = tuple(value / (position_scale if i < 3 else MODEL_FIXED_SCALE)
                           for i, value in enumerate(vertex))
            # Use the full-precision copy, not the quantized position W lane.
            values = values[:3] + (values[11],) + values[4:]
            output.extend(struct.pack("<16f", *(values[:8] + KOC1_IMPLICIT_COLOR + values[8:11] + (0.0,))))
    return bytes(output), error, normalized


def convert_model_bytes(data: bytes, target_format: str, *, position_scale=MODEL_FIXED_SCALE) -> tuple[bytes, ModelConversionResult]:
    """Convert complete model packets and rebuild their chunk lengths."""
    if target_format not in MODEL_FORMAT_NAMES:
        raise ModelConversionError("Target format must be koc1 or koc2.")
    if position_scale not in (16, 4096):
        raise ModelConversionError('KOC2 model position scale must be 16 or 4096.')
    model = parse_model(data)
    if model.format == target_format:
        raise ModelConversionError(f"The input is already {MODEL_FORMAT_NAMES[target_format]}.")
    output = bytearray()
    max_error = 0.0
    normalized_colours = 0
    for chunk in model.chunks:
        encoded = bytearray(chunk.header)
        float_body_size = MODEL_STREAM_OFFSET
        vertex_count = 0
        for packet in chunk.packets:
            if MODEL_VERTEX_ADDRESS + packet.vertex_count * MODEL_VERTEX_UNITS[target_format] > VIF_VECTOR_LIMIT:
                raise ModelConversionError(
                    f"Packet 0x{packet.offset:X} has too many vertices for {MODEL_FORMAT_NAMES[target_format]}."
                )
            header = bytearray(packet.header)
            command = struct.unpack_from("<I", header, 0x34)[0]
            command = (
                (command & 0xFFFF)
                | ((packet.vertex_count * MODEL_VERTEX_UNITS[target_format]) << 16)
                | (MODEL_UNPACK_COMMANDS[target_format] << 24)
            )
            struct.pack_into("<I", header, 0x34, command)
            vertices, error, normalized = _convert_vertices(packet, model.format, position_scale)
            normalized_colours += normalized
            max_error = max(max_error, error)
            encoded.extend(packet.leading)
            encoded.extend(header)
            encoded.extend(vertices)
            encoded.extend(struct.pack("<I", VIF_MSCNT))
            float_body_size += len(packet.leading) + len(header) + packet.vertex_count * 64 + 4
            vertex_count += packet.vertex_count

        float_size = ((float_body_size + 15) // 16) * 16 + 16
        target_size = float_size
        if target_format == "koc2":
            # The packed chunk retains the float layout's footer allowance,
            # then rounds the reduced allocation up to a quadword.
            target_size = ((float_size - vertex_count * (64 - 24) + 15) // 16) * 16
        encoded.extend(bytes(target_size - len(encoded)))
        if target_format == "koc1":
            struct.pack_into("<I", encoded, target_size - 16, DMA_END)
        struct.pack_into("<I", encoded, 0, target_size)
        struct.pack_into("<I", encoded, 0x0C, float_size - 0x50)
        struct.pack_into("<I", encoded, MDL_PACKET_TAG_OFFSET, 0x60000000 | ((target_size - 0x70) // 16))
        output.extend(encoded)

    converted = bytes(output)
    checked = parse_model(converted)
    if checked.format != target_format or checked.vertex_count != model.vertex_count or checked.packet_count != model.packet_count:
        raise ModelConversionError("Internal verification failed: converted model structure changed.")
    result = ModelConversionResult(
        model.format, target_format, len(model.chunks), model.packet_count, model.vertex_count,
        len(data), len(converted), len(data) - model.payload_size, max_error, normalized_colours,
    )
    return converted, result


def convert_model_file(input_path: Path, output_path: Path, target_format: str) -> ModelConversionResult:
    if input_path.resolve() == output_path.resolve() or (
        output_path.exists() and os.path.samefile(input_path, output_path)
    ):
        raise ModelConversionError("Input and output must be different files.")
    converted, result = convert_model_bytes(input_path.read_bytes(), target_format)
    _write_converted_file(output_path, converted)
    return result


def _write_converted_file(output_path: Path, data: bytes) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{output_path.name}.", dir=output_path.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def model_output_path(input_path: str, target_format: str) -> str:
    path = Path(input_path)
    suffix = "koc2" if target_format == "koc2" else "red-green"
    return str(path.with_name(f"{path.stem}.{suffix}.mdl"))


class TextureConversionError(ValueError):
    """Invalid texture or a layout that cannot yet be translated losslessly."""


TIM2_HEADER_SIZE = 128
TIM2_PICTURE_HEADER = struct.Struct("<IIIHHBBBBHHQQII")
RED_GREEN_TEXTURE_HEADER = struct.Struct("<4B6H")
TEXTURE_PALETTE_COLORS = 256
TEXTURE_PALETTE_SIZE = TEXTURE_PALETTE_COLORS * 4
GS_BASE_MASK = (1 << 14) - 1
GS_CLUT_BASE_SHIFT = 37
# The supported KOC profile uses linear filtering and automatic mipmap bases.
KOC_TEXTURE_TEX1 = (1 << 5) | (1 << 6) | (1 << 9)


@dataclass(frozen=True)
class TexturePicture:
    width: int
    height: int
    picture_format: int
    palette_base: int
    image_base: int
    palette: bytes
    image: bytes
    bits_per_pixel: int = 8
    tex0_extra: int = 0


@dataclass(frozen=True)
class ParsedTexture:
    format: str
    pictures: tuple[TexturePicture, ...]
    payload_size: int


@dataclass(frozen=True)
class TextureConversionResult:
    source_format: str
    target_format: str
    pictures: int
    input_size: int
    output_size: int
    removed_padding: int


def _texture_dimensions(width: int, height: int, bits_per_pixel: int = 8) -> None:
    if any(n < 2 or n > (1 << 15) or n & (n - 1) for n in (width, height)):
        raise TextureConversionError("Texture dimensions must be powers of two from 2 to 32768.")
    if (width * height * bits_per_pixel // 8) % TIM2_HEADER_SIZE:
        raise TextureConversionError("Unsupported image size: the KOC2 picture layout requires a multiple of 128 pixel bytes.")


def _texture_trailer(data: bytes, end: int) -> None:
    allocation_ends = {(end + alignment - 1) // alignment * alignment for alignment in (64, 128)}
    if end != len(data) and (len(data) not in allocation_ends or any(data[end:])):
        raise TextureConversionError(f"Unexpected data after the final texture at 0x{end:X}.")


def index4_palette_to_gs(palette: bytes) -> bytes:
    if len(palette) != 64:
        raise TextureConversionError("PSMT4 requires 16 RGBA palette entries.")
    return palette[:32] + bytes(32) + palette[32:] + bytes(32)


def index4_palette_from_gs(palette: bytes) -> bytes:
    if len(palette) != 128 or any(palette[32:64]) or any(palette[96:]):
        raise TextureConversionError("The unused PSMT4 palette slots contain data that Red/Green cannot preserve.")
    return palette[:32] + palette[64:96]


def _parse_red_green_texture(data: bytes) -> ParsedTexture:
    pictures = []
    offset = 0
    while True:
        if offset + RED_GREEN_TEXTURE_HEADER.size > len(data):
            raise TextureConversionError("Truncated Red/Green texture or missing final-image flag.")
        (
            size_x, size_y, reserved, flags, cbp, clut_x, clut_y,
            tbp, half_w, half_h,
        ) = RED_GREEN_TEXTURE_HEADER.unpack_from(data, offset)
        bits = {0: 4, 1: 8}.get(size_x & 15)
        if bits is None or (clut_x, clut_y) != ((8, 2) if bits == 4 else (16, 16)):
            raise TextureConversionError("Unsupported Red/Green indexed texture or inconsistent palette dimensions.")
        if reserved or flags & ~0x80 or cbp > GS_BASE_MASK or tbp > GS_BASE_MASK:
            raise TextureConversionError(f"Unsupported Red/Green texture header at 0x{offset:X}.")
        width, height = 1 << (size_x >> 4), 1 << (size_y & 15)
        _texture_dimensions(width, height, bits)
        # PSMT4 is uploaded through a transfer rectangle half as wide and
        # one quarter as high. These are not the texture's pixel dimensions.
        if (half_w * 2, half_h * (4 if bits == 4 else 2)) != (width, height):
            raise TextureConversionError(f"Conflicting texture dimensions at 0x{offset:X}.")
        palette_start = offset + RED_GREEN_TEXTURE_HEADER.size
        image_start = palette_start + clut_x * clut_y * 4
        end = image_start + width * height * bits // 8
        if end > len(data):
            raise TextureConversionError(f"Truncated texture palette or image at 0x{offset:X}.")
        pictures.append(TexturePicture(
            width, height, size_y >> 4, cbp, tbp,
            data[palette_start:image_start], data[image_start:end], bits,
        ))
        if len(pictures) > 0xFFFF:
            raise TextureConversionError("Too many pictures for a TIM2 container.")
        offset = end
        if flags & 0x80:
            break
    _texture_trailer(data, offset)
    return ParsedTexture("koc1", tuple(pictures), offset)


def _parse_koc2_texture(data: bytes) -> ParsedTexture:
    if len(data) < TIM2_HEADER_SIZE:
        raise TextureConversionError("Truncated TIM2 file header.")
    if data[4:6] != bytes((4, 1)) or any(data[8:TIM2_HEADER_SIZE]):
        raise TextureConversionError("Unsupported TIM2 file header; expected the KOC2 version-4, 128-byte-aligned layout.")
    count = struct.unpack_from("<H", data, 6)[0]
    if not count:
        raise TextureConversionError("TIM2 contains no pictures.")
    pictures = []
    offset = TIM2_HEADER_SIZE
    for index in range(count):
        if offset + TIM2_HEADER_SIZE > len(data):
            raise TextureConversionError(f"Truncated TIM2 picture header {index + 1}.")
        (
            total, clut_size, image_size, header_size, colors, picture_format,
            levels, clut_type, image_type, width, height, tex0, tex1,
            gs_regs, gs_clut,
        ) = TIM2_PICTURE_HEADER.unpack_from(data, offset)
        bits = {(256, 3, 10): 8, (32, 0x43, 9): 4}.get((colors, clut_type, image_type))
        if header_size != TIM2_HEADER_SIZE or levels != 1 or bits is None:
            raise TextureConversionError("Unsupported TIM2 picture: expected the KOC2 single-level PSMT4 or PSMT8 layout.")
        _texture_dimensions(width, height, bits)
        if clut_size != colors * 4 or image_size != width * height * bits // 8 or total != header_size + clut_size + image_size:
            raise TextureConversionError(f"Inconsistent TIM2 picture sizes at 0x{offset:X}.")
        base_fields = GS_BASE_MASK | (GS_BASE_MASK << GS_CLUT_BASE_SHIFT)
        if (
            picture_format > 15
            or tex1 != KOC_TEXTURE_TEX1 or gs_regs or gs_clut
            or (any(data[offset + TIM2_PICTURE_HEADER.size:offset + header_size]) and
                not _painted_hair_header(data, offset, bits, picture_format))
        ):
            raise TextureConversionError(f"TIM2 picture metadata at 0x{offset:X} cannot be represented by the supported Red/Green layout.")
        end = offset + total
        if end > len(data):
            raise TextureConversionError(f"Truncated TIM2 image or palette at 0x{offset:X}.")
        image_start = offset + header_size
        palette_start = image_start + image_size
        pictures.append(TexturePicture(
            width, height, picture_format,
            (tex0 >> GS_CLUT_BASE_SHIFT) & GS_BASE_MASK, tex0 & GS_BASE_MASK,
            index4_palette_from_gs(data[palette_start:end]) if bits == 4 else data[palette_start:end],
            data[image_start:palette_start], bits, tex0 & ~base_fields,
        ))
        offset = end
    _texture_trailer(data, offset)
    return ParsedTexture("koc2", tuple(pictures), offset)


def _painted_hair_header(data, offset, bits, picture_format):
    """Recognize the tool's bounded hair map in otherwise unused KOC2 header padding."""
    if bits != 8 or picture_format in (2, 5) or data[offset+48:offset+52] != b'KPH1':
        return False
    packed = int.from_bytes(data[offset+52:offset+124], 'little')
    return (all(((packed >> shift) & 63) <= 32 for shift in range(0, 576, 6)) and
            data[offset+124] < 9 and data[offset+125] < 10 and not any(data[offset+126:offset+128]))


def parse_texture(data: bytes) -> ParsedTexture:
    """Parse the supported indexed KOC texture containers without decoding pixels."""
    if data.startswith(b"TIM2"):
        return _parse_koc2_texture(data)
    return _parse_red_green_texture(data)


def convert_texture_bytes(data: bytes, target_format: str) -> tuple[bytes, TextureConversionResult]:
    if target_format not in MODEL_FORMAT_NAMES:
        raise TextureConversionError(f"Unknown target format: {target_format}")
    source = parse_texture(data)
    if source.format == target_format:
        raise TextureConversionError("The texture is already in the selected target format.")
    output = bytearray()
    if target_format == "koc2":
        output.extend(struct.pack("<4sBBH", b"TIM2", 4, 1, len(source.pictures)))
        output.extend(bytes(TIM2_HEADER_SIZE - len(output)))
    for index, picture in enumerate(source.pictures):
        four_bit = picture.bits_per_pixel == 4
        if target_format == "koc1":
            if picture.tex0_extra:
                raise TextureConversionError(f"Picture {index + 1} contains TEX0 graphics settings that Red/Green cannot preserve. Native KOC2 image editing is supported.")
            output.extend(RED_GREEN_TEXTURE_HEADER.pack(
                ((picture.width.bit_length() - 1) << 4) | (0 if four_bit else 1),
                (picture.picture_format << 4) | (picture.height.bit_length() - 1),
                0, 0x80 if index == len(source.pictures) - 1 else 0,
                picture.palette_base, 8 if four_bit else 16, 2 if four_bit else 16, picture.image_base,
                picture.width // 2, picture.height // (4 if four_bit else 2),
            ))
            output.extend(picture.palette)
            output.extend(picture.image)
        else:
            # TEX0's image and CLUT addresses are independent input fields.
            tex0 = picture.image_base | (picture.palette_base << GS_CLUT_BASE_SHIFT)
            palette = index4_palette_to_gs(picture.palette) if four_bit else picture.palette
            output.extend(TIM2_PICTURE_HEADER.pack(
                TIM2_HEADER_SIZE + len(palette) + len(picture.image),
                len(palette), len(picture.image), TIM2_HEADER_SIZE,
                32 if four_bit else TEXTURE_PALETTE_COLORS, picture.picture_format, 1,
                0x43 if four_bit else 3, 9 if four_bit else 10,
                picture.width, picture.height, tex0, KOC_TEXTURE_TEX1, 0, 0,
            ))
            output.extend(bytes(TIM2_HEADER_SIZE - TIM2_PICTURE_HEADER.size))
            output.extend(picture.image)
            output.extend(palette)
    converted = bytes(output)
    if parse_texture(converted).pictures != source.pictures:
        raise TextureConversionError("Internal verification failed: converted texture data changed.")
    result = TextureConversionResult(
        source.format, target_format, len(source.pictures), len(data),
        len(converted), len(data) - source.payload_size,
    )
    return converted, result


def convert_texture_file(input_path: Path, output_path: Path, target_format: str) -> TextureConversionResult:
    if input_path.resolve() == output_path.resolve() or (
        output_path.exists() and os.path.samefile(input_path, output_path)
    ):
        raise TextureConversionError("Input and output must be different files.")
    converted, result = convert_texture_bytes(input_path.read_bytes(), target_format)
    _write_converted_file(output_path, converted)
    return result


def texture_output_path(input_path: str, target_format: str) -> str:
    path = Path(input_path)
    suffix = "koc2" if target_format == "koc2" else "red-green"
    return str(path.with_name(f"{path.stem}.{suffix}.tm2"))


class CompressorApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        from koctool.ui.theme import install_theme
        install_theme(self)
        self.title("King of Colosseum Tool: Compressor")
        self.minsize(660, 370)

        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Select a .mdl file to compress.")
        self.pad_var = tk.BooleanVar(value=True)
        self.normalize_var = tk.BooleanVar(value=True)

        self._build()

    def _build(self) -> None:
        from koctool.ui.window_layout import window_header
        window_header(self,"Asset Conversion")
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both",expand=True,padx=12,pady=(0,12))
        root = ttk.Frame(self.notebook, padding=12)
        self.compressor_tab = root
        self.notebook.add(root, text="Compressor")
        root.columnconfigure(1, weight=1)

        ttk.Label(root, text="Input .mdl").grid(row=0, column=0, sticky="w", pady=(0, 6))
        input_entry = ttk.Entry(root, textvariable=self.input_var)
        input_entry.grid(row=0, column=1, sticky="ew", padx=(10, 8), pady=(0, 6))
        ttk.Button(root, text="Browse", command=self._browse_input).grid(row=0, column=2, pady=(0, 6))

        ttk.Label(root, text="Output .comp").grid(row=1, column=0, sticky="w", pady=(0, 6))
        output_entry = ttk.Entry(root, textvariable=self.output_var)
        output_entry.grid(row=1, column=1, sticky="ew", padx=(10, 8), pady=(0, 6))
        ttk.Button(root, text="Save As", command=self._browse_output).grid(row=1, column=2, pady=(0, 6))

        ttk.Checkbutton(
            root,
            text="Pad output to 0x800-byte boundary",
            variable=self.pad_var,
        ).grid(row=2, column=1, sticky="w", padx=(10, 0), pady=(4, 10))

        ttk.Checkbutton(
            root,
            text="Normalize MDL archive padding",
            variable=self.normalize_var,
        ).grid(row=3, column=1, sticky="w", padx=(10, 0), pady=(0, 8))

        self.compress_button = ttk.Button(root, text="Compress", command=self._compress_clicked)
        self.compress_button.grid(row=4, column=1, sticky="e", padx=(10, 8), pady=(8, 12))

        separator = ttk.Separator(root)
        separator.grid(row=5, column=0, columnspan=3, sticky="ew", pady=(4, 10))

        from koctool.ui.status_bar import StatusBar
        status = StatusBar(root, textvariable=self.status_var)
        status.grid(row=6, column=0, columnspan=3, sticky="ew")
        self.converter_tab = ModelConverterTab(self.notebook, self._use_converted_model)
        self.notebook.add(self.converter_tab, text="Model Converter")
        self.texture_tab = TextureConverterTab(self.notebook)
        self.notebook.add(self.texture_tab, text="TM2 Converter")

    def _use_converted_model(self, path: Path) -> None:
        self.input_var.set(str(path))
        self.output_var.set(default_output_path(str(path)))
        self.notebook.select(self.compressor_tab)

    def _browse_input(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose King of Colosseum 2 .mdl file",
            filetypes=(("MDL files", "*.mdl"), ("All files", "*.*")),
        )
        if not path:
            return
        self.input_var.set(path)
        self.output_var.set(default_output_path(path))

    def _browse_output(self) -> None:
        initial = self.output_var.get().strip()
        initial_dir = os.path.dirname(initial) if initial else ""
        initial_file = os.path.basename(initial) if initial else "model.comp"
        path = filedialog.asksaveasfilename(
            title="Save compressed .comp file",
            initialdir=initial_dir or None,
            initialfile=initial_file,
            defaultextension=".comp",
            filetypes=(("COMP files", "*.comp"), ("All files", "*.*")),
        )
        if path:
            self.output_var.set(path)

    def _compress_clicked(self) -> None:
        input_text = self.input_var.get().strip()
        output_text = self.output_var.get().strip()

        if not input_text:
            messagebox.showwarning("Missing input", "Choose a .mdl file first.")
            return
        if not output_text:
            output_text = default_output_path(input_text)
            self.output_var.set(output_text)

        input_path = Path(input_text)
        output_path = Path(output_text)
        if not input_path.is_file():
            messagebox.showerror("Input not found", f"File does not exist:\n{input_path}")
            return

        if output_path.exists() and not messagebox.askyesno(
            "Replace output", f"Replace the existing file?\n{output_path}"
        ):
            return

        self.compress_button.state(["disabled"])
        self.status_var.set("Compressing...")
        boundary = DEFAULT_PADDING if self.pad_var.get() else 0

        thread = threading.Thread(
            target=self._compress_worker,
            args=(input_path, output_path, boundary, not self.normalize_var.get()),
            daemon=True,
        )
        thread.start()

    def _compress_worker(
        self, input_path: Path, output_path: Path, boundary: int, preserve_padding: bool
    ) -> None:
        try:
            result = compress_file(
                input_path, output_path, boundary, preserve_padding=preserve_padding
            )
        except Exception as exc:  # noqa: BLE001 - show GUI-friendly errors.
            self.after(0, self._compression_failed, str(exc))
            return

        self.after(0, self._compression_done, output_path, result)

    def _compression_done(self, output_path: Path, result: CompressionResult) -> None:
        self.compress_button.state(["!disabled"])
        details = f"{result.payload_size:,} bytes compressed to {result.output_size:,} bytes."
        if result.payload_size != result.input_size:
            details += f" Omitted {result.input_size - result.payload_size:,} bytes of verified archive padding."
        self.status_var.set(f"Done. {details}")
        messagebox.showinfo("Compression complete", f"{details}\n\nSaved:\n{output_path}")

    def _compression_failed(self, error: str) -> None:
        self.compress_button.state(["!disabled"])
        self.status_var.set("Compression failed.")
        messagebox.showerror("Compression failed", error)


class ModelConverterTab(ttk.Frame):
    extension = ".mdl"
    noun = "model"
    file_label = "MDL files"
    parse_input = staticmethod(parse_model)
    convert_file = staticmethod(convert_model_file)
    output_path = staticmethod(model_output_path)

    def __init__(self, parent, use_in_compressor=None) -> None:
        super().__init__(parent, padding=12)
        self.use_in_compressor = use_in_compressor
        self.input_var = tk.StringVar()
        self.output_var = tk.StringVar()
        self.source_var = tk.StringVar(value=f"No {self.noun} selected")
        self.target_var = tk.StringVar(value=MODEL_FORMAT_NAMES["koc2"])
        self.status_var = tk.StringVar(value="")
        self.last_output = None
        self.columnconfigure(1, weight=1)

        ttk.Label(self, text=f"Input {self.extension}").grid(row=0, column=0, sticky="w", pady=(0, 8))
        self.input_entry = ttk.Entry(self, textvariable=self.input_var)
        self.input_entry.grid(row=0, column=1, sticky="ew", padx=(10, 8), pady=(0, 8))
        self.input_entry.bind("<FocusOut>", self._input_changed)
        self.input_button = ttk.Button(self, text="Browse", command=self._browse_input)
        self.input_button.grid(row=0, column=2, pady=(0, 8))
        ttk.Label(self, text="Source format").grid(row=1, column=0, sticky="w", pady=(0, 8))
        ttk.Label(self, textvariable=self.source_var).grid(row=1, column=1, sticky="w", padx=10, pady=(0, 8))
        ttk.Label(self, text="Target format").grid(row=2, column=0, sticky="w", pady=(0, 8))
        self.target_box = ttk.Combobox(self, textvariable=self.target_var, state="readonly", values=tuple(MODEL_FORMAT_NAMES.values()))
        self.target_box.grid(row=2, column=1, sticky="w", padx=10, pady=(0, 8))
        self.target_box.bind("<<ComboboxSelected>>", self._target_changed)
        ttk.Label(self, text=f"Output {self.extension}").grid(row=3, column=0, sticky="w", pady=(0, 8))
        self.output_entry = ttk.Entry(self, textvariable=self.output_var)
        self.output_entry.grid(row=3, column=1, sticky="ew", padx=(10, 8), pady=(0, 8))
        self.output_button = ttk.Button(self, text="Save As", command=self._browse_output)
        self.output_button.grid(row=3, column=2, pady=(0, 8))
        self.convert_button = ttk.Button(self, text="Convert", command=self._convert_clicked)
        self.convert_button.grid(row=4, column=1, sticky="e", padx=8, pady=8)
        self.use_button = ttk.Button(self, text="Use in Compressor", state="disabled", command=self._use_output)
        if use_in_compressor is not None:
            self.use_button.grid(row=4, column=0, sticky="w", pady=8)
        self.progress = ttk.Progressbar(self, mode="indeterminate")
        self.progress.grid(row=5, column=0, columnspan=3, sticky="ew", pady=8)
        from koctool.ui.status_bar import StatusBar
        StatusBar(self, textvariable=self.status_var).grid(row=6, column=0, columnspan=3, sticky="ew")
        self.loaded_path = ""

    def _target_format(self) -> str:
        return next(key for key, name in MODEL_FORMAT_NAMES.items() if name == self.target_var.get())

    def _target_changed(self, event=None) -> None:
        if self.input_var.get().strip():
            self.output_var.set(self.output_path(self.input_var.get().strip(), self._target_format()))

    def _input_changed(self, event=None) -> None:
        path = self.input_var.get().strip()
        if path == self.loaded_path:
            return
        self.last_output = None
        self.use_button.state(["disabled"])
        try:
            parsed = self.parse_input(Path(path).read_bytes())
        except (OSError, ModelConversionError, TextureConversionError) as exc:
            self.source_var.set(f"Unrecognized {self.noun}")
            self.status_var.set(str(exc) if path else "")
            self.loaded_path = ""
            return
        self.loaded_path = path
        self.source_var.set(MODEL_FORMAT_NAMES[parsed.format])
        self.target_var.set(MODEL_FORMAT_NAMES["koc2" if parsed.format == "koc1" else "koc1"])
        self._target_changed()
        self.status_var.set(self._input_summary(parsed))

    def _input_summary(self, model: ParsedModel) -> str:
        return f"{len(model.chunks)} chunks, {model.packet_count} packets, {model.vertex_count:,} vertices."

    def _browse_input(self) -> None:
        path = filedialog.askopenfilename(parent=self.winfo_toplevel(), title=f"Choose a King of Colosseum {self.noun}", filetypes=((self.file_label, f"*{self.extension}"), ("All files", "*.*")))
        if path:
            self.input_var.set(path)
            self.loaded_path = ""
            self._input_changed()

    def _browse_output(self) -> None:
        initial = Path(self.output_var.get().strip() or f"converted{self.extension}")
        path = filedialog.asksaveasfilename(parent=self.winfo_toplevel(), title=f"Save converted {self.noun}", initialdir=str(initial.parent), initialfile=initial.name, defaultextension=self.extension, filetypes=((self.file_label, f"*{self.extension}"), ("All files", "*.*")))
        if path:
            self.output_var.set(path)

    def _set_busy(self, busy: bool) -> None:
        for widget in (self.input_entry, self.input_button, self.output_entry, self.output_button, self.convert_button):
            widget.state(["disabled" if busy else "!disabled"])
        self.target_box.configure(state="disabled" if busy else "readonly")
        if busy:
            self.progress.start()
        else:
            self.progress.stop()

    def _convert_clicked(self) -> None:
        text = self.input_var.get().strip()
        if not text:
            messagebox.showwarning("Missing input", f"Choose a {self.extension} file first.", parent=self.winfo_toplevel())
            return
        source = Path(text)
        target = self._target_format()
        output = Path(self.output_var.get().strip() or self.output_path(text, target))
        if output.exists() and not messagebox.askyesno("Replace output", f"Replace the existing file?\n{output}", parent=self.winfo_toplevel()):
            return
        self.output_var.set(str(output))
        self.last_output = None
        self.use_button.state(["disabled"])
        self._set_busy(True)
        self.status_var.set("Converting...")
        threading.Thread(target=self._worker, args=(source, output, target), daemon=True).start()

    def _worker(self, source: Path, output: Path, target: str) -> None:
        try:
            result = self.convert_file(source, output, target)
        except Exception as exc:
            self.after(0, self._failed, str(exc))
        else:
            self.after(0, self._done, output, result)

    def _result_summary(self, result: ModelConversionResult) -> str:
        details = f"Converted to {MODEL_FORMAT_NAMES[result.target_format]}: {result.vertices:,} vertices, {result.chunks} chunks, {result.output_size:,} bytes."
        if result.normalized_vertex_colours:
            details += f" Normalized {result.normalized_vertex_colours} near-white vertex tints (at most 2/255 RGB)."
        if result.max_quantization_error:
            details += f" Maximum quantization error: {result.max_quantization_error:.8f}."
        return details

    def _done(self, output: Path, result: ModelConversionResult | TextureConversionResult) -> None:
        self._set_busy(False)
        self.source_var.set(MODEL_FORMAT_NAMES[result.source_format])
        details = self._result_summary(result)
        if result.removed_padding:
            details += f" Omitted {result.removed_padding} bytes of archive padding."
        self.status_var.set(details)
        self.last_output = output if self.use_in_compressor is not None and result.target_format == "koc2" else None
        if self.last_output is not None:
            self.use_button.state(["!disabled"])
        messagebox.showinfo("Conversion complete", f"{details}\n\nSaved:\n{output}", parent=self.winfo_toplevel())

    def _failed(self, error: str) -> None:
        self._set_busy(False)
        self.status_var.set("Conversion failed.")
        messagebox.showerror("Conversion failed", error, parent=self.winfo_toplevel())

    def _use_output(self) -> None:
        if self.last_output is not None:
            self.use_in_compressor(self.last_output)


class TextureConverterTab(ModelConverterTab):
    extension = ".tm2"
    noun = "texture"
    file_label = "TM2 files"
    parse_input = staticmethod(parse_texture)
    convert_file = staticmethod(convert_texture_file)
    output_path = staticmethod(texture_output_path)

    def _input_summary(self, texture: ParsedTexture) -> str:
        sizes = sorted({(picture.width, picture.height) for picture in texture.pictures})
        dimensions = ", ".join(f"{w} x {h}" for w, h in sizes[:6])
        if len(sizes) > 6:
            dimensions += f", +{len(sizes) - 6} sizes"
        depths = "/".join(str(n) for n in sorted({p.bits_per_pixel for p in texture.pictures}))
        return f"{len(texture.pictures)} images, {depths}-bit indexed RGBA palettes. {dimensions}."

    def _result_summary(self, result: TextureConversionResult) -> str:
        return f"Converted to {MODEL_FORMAT_NAMES[result.target_format]}: {result.pictures} images, {result.output_size:,} bytes. Pixel and palette bytes preserved."


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compress KOC2 models or convert models/textures between KOC Red/Green and KOC2.")
    parser.add_argument("input", nargs="?", help="Input .mdl or .tm2 file. Omit to open the GUI.")
    parser.add_argument("output", nargs="?", help="Output file; defaults to a new name beside the input.")
    parser.add_argument("--no-pad", action="store_true", help="Do not pad to a 0x800-byte boundary.")
    parser.add_argument("--raw", action="store_true", help="Preserve every input byte, including MDL archive padding.")
    conversions = parser.add_mutually_exclusive_group()
    conversions.add_argument("--convert-to", choices=tuple(MODEL_FORMAT_NAMES), help="Convert model format instead of compressing: koc1 = Red/Green, koc2 = KOC2.")
    conversions.add_argument("--convert-texture-to", choices=tuple(MODEL_FORMAT_NAMES), help="Convert TM2 texture format: koc1 = Red/Green, koc2 = KOC2.")
    args = parser.parse_args()
    if (args.convert_to or args.convert_texture_to) and not args.input:
        parser.error("A conversion requires an input file.")
    return args


def main() -> int:
    args = parse_args()
    if not args.input:
        app = CompressorApp()
        app.mainloop()
        return 0

    input_path = Path(args.input)
    if args.convert_texture_to:
        output_path = Path(args.output or texture_output_path(args.input, args.convert_texture_to))
        try:
            result = convert_texture_file(input_path, output_path, args.convert_texture_to)
        except (OSError, TextureConversionError) as exc:
            print(f"Texture conversion failed: {exc}", file=sys.stderr)
            return 1
        print(f"Converted {MODEL_FORMAT_NAMES[result.source_format]} to {MODEL_FORMAT_NAMES[result.target_format]}: {result.pictures} images, {result.output_size} bytes: {output_path}")
        if result.removed_padding:
            print(f"Omitted {result.removed_padding} bytes of verified texture archive padding.")
        return 0
    if args.convert_to:
        output_path = Path(args.output or model_output_path(args.input, args.convert_to))
        try:
            result = convert_model_file(input_path, output_path, args.convert_to)
        except (OSError, ModelConversionError) as exc:
            print(f"Conversion failed: {exc}", file=sys.stderr)
            return 1
        print(f"Converted {MODEL_FORMAT_NAMES[result.source_format]} to {MODEL_FORMAT_NAMES[result.target_format]}: {result.vertices} vertices, {result.output_size} bytes: {output_path}")
        if result.removed_padding:
            print(f"Omitted {result.removed_padding} bytes of verified MDL archive padding.")
        if result.normalized_vertex_colours:
            print(f"Normalized {result.normalized_vertex_colours} near-white vertex tints (at most 2/255 RGB).")
        if result.max_quantization_error:
            print(f"Maximum quantization error: {result.max_quantization_error:.8f}.")
        return 0
    output_path = Path(args.output) if args.output else Path(default_output_path(args.input))
    boundary = 0 if args.no_pad else DEFAULT_PADDING
    try:
        result = compress_file(input_path, output_path, boundary, preserve_padding=args.raw)
    except (OSError, CompressionError) as exc:
        print(f"Compression failed: {exc}", file=sys.stderr)
        return 1
    print(f"Compressed {result.payload_size} bytes to {result.output_size} bytes: {output_path}")
    if result.payload_size != result.input_size:
        print(f"Omitted {result.input_size - result.payload_size} bytes of verified MDL archive padding.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
