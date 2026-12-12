"""Bounded directory parsing for the IOP images present on the three local discs.

Each observed image starts with RESET, ROMDIR and EXTINFO records. File data
is stored consecutively at 16-byte boundaries; names and metadata are retained.
"""
from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class RomFile:
    name: str
    offset: int
    size: int
    metadata_size: int


def parse_romdir(data):
    if len(data) < 64 or bytes(data[:10]) != b'RESET\0\0\0\0\0' or bytes(data[16:26]) != b'ROMDIR\0\0\0\0':
        raise ValueError('Not an observed IOP ROM directory.')
    directory_size = struct.unpack_from('<I', data, 28)[0]
    if not 64 <= directory_size <= min(len(data), 65536) or directory_size % 16:
        raise ValueError('Invalid ROM directory size.')
    if any(data[directory_size-16:directory_size]):
        raise ValueError('ROM directory terminator is missing.')
    files, offset, metadata = [], 0, 0
    names = set()
    for pos in range(0, directory_size-16, 16):
        name_bytes, extra, size = struct.unpack_from('<10sHI', data, pos)
        name = name_bytes.split(b'\0', 1)[0]
        if not name or any(c < 33 or c > 126 or chr(c) in '/\\' for c in name):
            raise ValueError('Invalid ROM filename.')
        if name in names or any(name_bytes[len(name):]):
            raise ValueError('Duplicate ROM filename or invalid name padding.')
        if offset + size > len(data):
            raise ValueError('ROM file extends beyond its image.')
        names.add(name)
        files.append(RomFile(name.decode('ascii'), offset, size, extra))
        offset += (size + 15) // 16 * 16
        metadata += extra
    if ([f.name for f in files[:3]] != ['RESET', 'ROMDIR', 'EXTINFO']
            or files[0].size != 0 or files[1].size != directory_size
            or files[2].size != metadata):
        raise ValueError('ROM directory and EXTINFO extents disagree.')
    end = files[-1].offset + files[-1].size
    if len(data) > offset or any(data[end:]):
        raise ValueError('Unaccounted data after the final ROM file.')
    return files
