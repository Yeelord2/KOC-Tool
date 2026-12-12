"""Read wrapped model geometry by chunk and packet boundaries."""
import struct
from koctool.codecs.koc_assets import parse_model


def wrapped_viewer_data(data):
    parsed = parse_model(data)
    blocks, chunks = [], []
    for index, chunk in enumerate(parsed.chunks):
        size = struct.unpack_from('<I', data, chunk.offset)[0]
        end = chunk.offset + size
        chunks.append(dict(index=index, offset=chunk.offset, size=size, end=end))
        for packet in chunk.packets:
            # Retain the original viewer's preceding NOP when present. Its
            # render-key slice is +0x18 from that NOP, +0x14 from UNPACK.
            prefix = 4 if packet.leading.endswith(bytes(4)) else 0
            start = packet.offset - prefix
            vertex = packet.offset + len(packet.header)
            key = packet.header[0x14:0x1c]
            header = dict(header_offset=start, header_size=vertex-start,
                header_bytes=data[start:vertex], render_key=key, render_key_hex=key.hex(' ').upper(),
                vertex_count_field=packet.vertex_count, payload_units=packet.header[-2], format_marker=packet.header[-1])
            blocks.append(dict(index=len(blocks), sig_offset=packet.offset+0x29, header_offset=start,
                header_size=vertex-start, vertex_offset=vertex, vertex_count=packet.vertex_count,
                end_offset=vertex+len(packet.vertices), chunk_limit=end, header=header,
                render_key=key, render_key_hex=header['render_key_hex'],
                payload_units=header['payload_units'], format_marker=header['format_marker']))
    return ('kocred' if parsed.format == 'koc1' else 'koc2'), blocks, chunks
