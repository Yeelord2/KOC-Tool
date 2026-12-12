"""Standalone KOC DMA/VIF geometry, distinct from wrapped wrestler MDLs."""

from dataclasses import dataclass
import math
import struct


@dataclass(frozen=True)
class DrawPacket:
    command_offset: int
    vertex_offset: int
    vertex_count: int
    stride: int
    encoding: str


def is_draw_header(data):
    return (len(data) >= 8 and struct.unpack_from('<I', data)[0] & 0xFFFF0000 == 0x60000000
            and data[4:8] == bytes(4))


def parse_draw_stream(data):
    """Validate every DMA extent, VIF UNPACK count and continuation command.

    The DMA footer belongs to the payload. Archive allocation padding does not.
    Empty streams are valid containers but are not models.
    """
    if len(data) < 32 or not is_draw_header(data):
        raise ValueError('Not a standalone KOC geometry stream.')
    end = 16 + (struct.unpack_from('<I', data)[0] & 0xFFFF) * 16
    if end + 16 != len(data) or data[end:] not in (bytes(16), struct.pack('<4I', 0x70000000, 0, 0, 0)):
        raise ValueError('Geometry DMA length or footer mismatch.')
    cursor, packets = 8, []
    while cursor < end:
        command = struct.unpack_from('<I', data, cursor)[0]
        if command == 0:
            cursor += 4
            continue
        if command != 0x6C038000 or cursor + 56 > end:
            raise ValueError('Unsupported or truncated geometry VIF command.')
        unpack = struct.unpack_from('<I', data, cursor + 52)[0]
        count = struct.unpack_from('<I', data, cursor + 36)[0] & 0x7FFF
        fmt = {0x6C: (4, 64, 'float32'), 0x6D: (3, 24, 'int16')}.get(unpack >> 24)
        if not fmt or unpack & 0xFFFF != 0x8003 or not count or count * fmt[0] != (((unpack >> 16) & 255) or 256):
            raise ValueError('Geometry vertex count does not match its UNPACK command.')
        start = cursor + 56
        stop = start + count * fmt[1]
        if stop + 4 > end or struct.unpack_from('<I', data, stop)[0] != 0x17000000:
            raise ValueError('Geometry vertex extent or MSCNT mismatch.')
        if fmt[2] == 'float32':
            for record in struct.iter_unpack('<16f', data[start:stop]):
                if not all(math.isfinite(v) for v in record):
                    raise ValueError('Non-finite geometry coordinates.')
        packets.append(DrawPacket(cursor, start, count, fmt[1], fmt[2]))
        cursor = stop + 4
    if len({p.encoding for p in packets}) > 1:
        raise ValueError('Mixed geometry encodings are not supported.')
    return tuple(packets)


def viewer_blocks(data, packets):
    blocks = []
    for index, packet in enumerate(packets):
        # The viewer header includes the leading NOP before metadata UNPACK.
        start = packet.command_offset - 4
        header_bytes = data[start:packet.vertex_offset]
        key = data[packet.command_offset + 20:packet.command_offset + 28]
        header = dict(header_offset=start, header_size=len(header_bytes), header_bytes=header_bytes,
                      render_key=key, render_key_hex=key.hex(' ').upper(),
                      vertex_count_field=packet.vertex_count,
                      payload_units=packet.vertex_count * (3 if packet.encoding == 'int16' else 4),
                      format_marker=0x6D if packet.encoding == 'int16' else 0x6C)
        blocks.append(dict(index=index, sig_offset=start + 0x2D, header_offset=start,
                           header_size=len(header_bytes), vertex_offset=packet.vertex_offset,
                           vertex_count=packet.vertex_count, end_offset=packet.vertex_offset + packet.vertex_count * packet.stride,
                           chunk_limit=len(data), header=header, render_key=key,
                           render_key_hex=header['render_key_hex'], payload_units=header['payload_units'],
                           format_marker=header['format_marker']))
    return blocks
