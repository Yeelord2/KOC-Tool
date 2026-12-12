# Bounded audit reader adapted from the local v2 reference.
"""Bounded ISO9660 reader with the original directory records for rebuilding."""
from dataclasses import dataclass, field
from pathlib import Path
import mmap
import re
import struct

SECTOR = 2048
GAMES = {'SLPM_651.76': ('koc1', 'King of Colosseum · Red'),
         'SLPM_652.06': ('koc1', 'King of Colosseum · Green'),
         'SLPM_656.02': ('koc2', 'King of Colosseum II')}

@dataclass
class IsoEntry:
    name: str
    path: str
    location: int
    size: int
    record_offset: int
    timestamp: bytes
    is_directory: bool = False
    children: list = field(default_factory=list)

class IsoImage:
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        self.handle = open(path, 'rb')
        self.mapped = mmap.mmap(self.handle.fileno(), 0, access=mmap.ACCESS_READ)
        self.entries = []
        try:
            pvd = self.read(16 * SECTOR, SECTOR)
            if pvd[:7] != b'\x01CD001\x01' or struct.unpack_from('<H', pvd, 128)[0] != SECTOR:
                raise ValueError('Expected a 2048-byte-sector ISO9660 image.')
            self.volume = pvd[40:72].decode('ascii', errors='replace').strip()
            r = pvd[156:190]
            self.root = IsoEntry('/', '/', struct.unpack_from('<I', r, 2)[0],
                                 struct.unpack_from('<I', r, 10)[0], 16 * SECTOR + 156, r[18:25], True)
            self._directory(self.root, set())
            self.serial = next((e.name for e in self.entries if e.name in GAMES), '')
            if not self.serial:
                cnf = next((e for e in self.entries if e.name.upper() == 'SYSTEM.CNF'), None)
                if cnf:
                    match = re.search(rb'SLPM_\d{3}\.\d{2}', self.read_entry(cnf))
                    self.serial = match[0].decode() if match else ''
            if self.serial not in GAMES:
                raise ValueError('This image is not a supported King of Colosseum disc.')
            self.game, self.title = GAMES[self.serial]
        except Exception:
            self.close()
            raise

    def read(self, offset, size):
        if offset < 0 or size < 0 or offset + size > len(self.mapped):
            raise ValueError(f'ISO extent outside image: 0x{offset:X} + {size}.')
        return self.mapped[offset:offset + size]

    def view(self, entry):
        self.read(entry.location * SECTOR, 0)
        end = entry.location * SECTOR + entry.size
        if end > len(self.mapped):
            raise ValueError('ISO file is truncated.')
        return memoryview(self.mapped)[entry.location * SECTOR:end]

    def read_entry(self, entry):
        return self.read(entry.location * SECTOR, entry.size)

    def _directory(self, parent, ancestors):
        if parent.location in ancestors or len(ancestors) > 32:
            raise ValueError('Cyclic or excessively nested ISO directory.')
        ancestors = ancestors | {parent.location}
        data = self.read_entry(parent)
        pos = 0
        while pos < len(data):
            length = data[pos]
            if length == 0:
                pos = (pos // SECTOR + 1) * SECTOR
                continue
            if length < 34 or pos + length > len(data):
                raise ValueError('Truncated ISO directory record.')
            r = data[pos:pos + length]
            if 33 + r[32] > length:
                raise ValueError('Truncated ISO filename.')
            name = r[33:33 + r[32]]
            if name not in (b'\0', b'\x01'):
                if r[25] & 0x80:
                    raise ValueError('Multi-extent ISO files are unsupported.')
                name = name.decode('ascii', errors='strict').split(';')[0]
                if not name or name in ('.', '..') or any(c in name for c in '/\\'):
                    raise ValueError('Invalid ISO filename.')
                entry = IsoEntry(name, parent.path.rstrip('/') + '/' + name,
                    struct.unpack_from('<I', r, 2)[0], struct.unpack_from('<I', r, 10)[0],
                    parent.location * SECTOR + pos, r[18:25], bool(r[25] & 2))
                if entry.location * SECTOR + entry.size > len(self.mapped):
                    raise ValueError('ISO entry exceeds image bounds.')
                parent.children.append(entry)
                self.entries.append(entry)
                if entry.is_directory:
                    self._directory(entry, ancestors)
            pos += length

    def close(self):
        if getattr(self, 'mapped', None) is not None:
            self.mapped.close()
            self.mapped = None
        if getattr(self, 'handle', None):
            self.handle.close()

    def __enter__(self): return self
    def __exit__(self, *args): self.close()
