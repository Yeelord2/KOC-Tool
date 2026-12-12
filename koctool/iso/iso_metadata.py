"""ISO9660 and read-only UDF bridge metadata updates for rebuilt file extents.

Layouts follow ECMA-119 and ECMA-167. Unsupported allocation maps fail before
writing; no game file names, executable offsets, or original assets are required.
"""

import binascii
from dataclasses import dataclass
import struct

SECTOR = 2048


def u16(data, offset):
    return struct.unpack_from("<H", data, offset)[0]


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def u64(data, offset):
    return struct.unpack_from("<Q", data, offset)[0]


def both32(value):
    return struct.pack("<I", value) + struct.pack(">I", value)


def read_at(handle, offset, size, limit):
    if offset < 0 or size < 0 or offset + size > limit:
        raise ValueError("Filesystem metadata points outside the ISO.")
    handle.seek(offset)
    data = handle.read(size)
    if len(data) != size:
        raise ValueError("Truncated ISO filesystem metadata.")
    return data


def tagged(data, location, identifier=None):
    if len(data) < 16 or (identifier is not None and u16(data, 0) != identifier):
        raise ValueError("Unsupported UDF descriptor.")
    length = u16(data, 10)
    if (u16(data, 2) not in (2, 3) or u32(data, 12) != location
            or (sum(data[:4]) + sum(data[5:16])) & 255 != data[4]
            or 16 + length > len(data)
            or binascii.crc_hqx(data[16:16 + length], 0) != u16(data, 8)):
        raise ValueError("Invalid UDF descriptor location, checksum, or CRC.")
    return bytearray(data)


def retag(data, location=None, length=None):
    data = bytearray(data)
    if location is not None:
        struct.pack_into("<I", data, 12, location)
    if length is not None:
        struct.pack_into("<H", data, 10, length - 16)
    struct.pack_into("<H", data, 8, binascii.crc_hqx(data[16:16 + u16(data, 10)], 0))
    data[4] = (sum(data[:4]) + sum(data[5:16])) & 255
    return bytes(data)


def short_allocations(location, size):
    # UDF reserves the high two bits of each allocation length for extent type.
    result = bytearray()
    if not size:
        return struct.pack("<II", 0, location)
    while size:
        length = min(size, (1 << 30) - SECTOR)
        result.extend(struct.pack("<II", length, location))
        location += (length + SECTOR - 1) // SECTOR
        size -= length
    return bytes(result)


@dataclass(frozen=True)
class MetadataPlan:
    patches: tuple
    size: int


class IsoMetadata:
    def __init__(self, handle, size):
        if size % SECTOR:
            raise ValueError("Only 2048-byte-sector ISO images are supported.")
        self.handle, self.size = handle, size
        self.descriptors = []
        self.files = {}
        self.records = {}
        self.metadata_regions = [(0, 16 * SECTOR)]
        roots = []
        position = 16 * SECTOR
        while position < size:
            data = self.read(position, SECTOR)
            if data[1:7] != b"CD001\x01":
                raise ValueError("Invalid ISO9660 volume descriptor sequence.")
            self.metadata_regions.append((position, position + SECTOR))
            if data[0] == 255:
                break
            if data[0] not in (1, 2):
                raise ValueError("Unsupported boot or partitioned ISO layout.")
            if (u16(data, 128) != SECTOR or struct.unpack_from(">H", data, 130)[0] != SECTOR
                    or data[80:88] != both32(u32(data, 80)) or u32(data, 80) * SECTOR > size
                    or data[120:128] != b"\x01\0\0\x01" * 2):
                raise ValueError("Unsupported ISO block size, volume size, or volume set.")
            root = data[156:190]
            self._iso_record(root)
            if not root[25] & 2:
                raise ValueError("Invalid ISO root directory.")
            roots.append((u32(root, 2), u32(root, 10)))
            self.descriptors.append((position, data))
            path_size = u32(data, 132)
            for field, endian in ((140, "<I"), (144, "<I"), (148, ">I"), (152, ">I")):
                path_location = struct.unpack_from(endian, data, field)[0]
                if path_location and path_size:
                    start = path_location * SECTOR
                    if start + path_size > size:
                        raise ValueError("ISO path table exceeds the source image.")
                    self.metadata_regions.append((start, start + path_size))
            position += SECTOR
        else:
            raise ValueError("ISO volume descriptor terminator is missing.")
        if not self.descriptors or self.descriptors[0][1][0] != 1:
            raise ValueError("ISO primary volume descriptor is missing.")
        visited = set()
        while roots:
            location, length = roots.pop()
            if (location, length) in visited:
                continue
            visited.add((location, length))
            start = location * SECTOR
            if start < position + SECTOR or not length:
                raise ValueError("Invalid ISO directory extent.")
            self.metadata_regions.append((start, start + length))
            for sector in range(0, length, SECTOR):
                data = self.read(start + sector, min(SECTOR, length - sector))
                offset = 0
                while offset < len(data) and data[offset]:
                    record = data[offset:offset + data[offset]]
                    self._iso_record(record)
                    key = (u32(record, 2), u32(record, 10))
                    absolute = start + sector + offset
                    if record[25] & 2:
                        if record[33:34] not in (b"\0", b"\1"):
                            roots.append(key)
                    else:
                        self.records[absolute] = key
                        self.files.setdefault(key, []).append((absolute, record))
                    offset += len(record)
        self.udf = None
        # The volume recognition sequence immediately follows the ISO descriptors.
        position += SECTOR
        if position + SECTOR <= size and self.read(position + 1, 5) == b"BEA01":
            self.udf = UdfMetadata(self, position)

    def read(self, offset, size):
        return read_at(self.handle, offset, size, self.size)

    def _iso_record(self, record):
        if (len(record) < 34 or len(record) != record[0] or 33 + record[32] > len(record)
                or record[1] or record[25] & 0x80 or record[26:28] != bytes(2)
                or record[2:10] != both32(u32(record, 2))
                or record[10:18] != both32(u32(record, 10))
                or record[28:32] != b"\1\0\0\1"
                or u32(record, 2) * SECTOR + u32(record, 10) > self.size):
            raise ValueError("Unsupported or inconsistent ISO directory record.")

    def plan(self, moves, data_end):
        patches = {}
        for row, location, size in moves:
            key = (row.location, row.capacity)
            if self.records.get(row.record_offset) != key:
                raise ValueError(f"ISO directory record changed: {row.name}")
            start, end = row.location * SECTOR, row.location * SECTOR + row.capacity
            for low, high in self.metadata_regions:
                if start < high and low < end:
                    raise ValueError("ISO file overlaps filesystem metadata.")
            for (other_location, other_size) in self.files:
                low = other_location * SECTOR
                if (other_location, other_size) != key and start < low + other_size and low < end:
                    raise ValueError("Overlapping ISO file extents are not supported.")
            for offset, record in self.files[key]:
                updated = bytearray(record)
                updated[2:10] = both32(location)
                updated[10:18] = both32(size)
                if not getattr(row, "preserve_timestamp", False):
                    updated[18:25] = row.timestamp
                patches[offset] = bytes(updated)
        final_size = data_end
        if self.udf:
            udf_patches, final_size = self.udf.plan(moves, data_end)
            patches.update(udf_patches)
        if final_size > self.size:
            for offset, data in self.descriptors:
                updated = bytearray(data)
                updated[80:88] = both32(final_size // SECTOR)
                patches[offset] = bytes(updated)
        regions = sorted((offset, offset + len(data)) for offset, data in patches.items())
        if any(a[1] > b[0] for a, b in zip(regions, regions[1:])):
            raise ValueError("Overlapping filesystem metadata patches.")
        return MetadataPlan(tuple(sorted(patches.items())), final_size)


class UdfMetadata:
    def __init__(self, iso, recognition):
        self.iso = iso
        if (iso.read(recognition + SECTOR + 1, 5) not in (b"NSR02", b"NSR03")
                or iso.read(recognition + 2 * SECTOR + 1, 5) != b"TEA01"):
            raise ValueError("Unsupported UDF recognition sequence.")
        self.anchor = self.descriptor(256, 2)
        if u16(self.anchor, 10) < 16:
            raise ValueError("The UDF primary anchor does not verify its descriptor sequence pointers.")
        physical_blocks = iso.size // SECTOR
        self.backup_sectors = self.find_backups(physical_blocks)
        self.needs_end_backup = not self.backup_sectors
        declared_blocks = u32(iso.descriptors[0][1], 80)
        if self.needs_end_backup and declared_blocks < physical_blocks:
            self.backup_sectors = self.find_backups(declared_blocks)
        sequences = (struct.unpack_from("<II", self.anchor, 16),
                     struct.unpack_from("<II", self.anchor, 24))
        if not self.backup_sectors:
            # With only the primary anchor, require two separate descriptor
            # sequences before using it to restore a backup in the output.
            (length, start), (_, other) = sorted(sequences, key=lambda extent: extent[1])
            if start == other or start + length // SECTOR > other:
                raise ValueError("The UDF backup anchor is missing and the main and reserve tables overlap.")
        self.partitions, volumes = [], []
        self.integrities = {}
        for length, location in sequences:
            if not length or length % SECTOR:
                raise ValueError("Invalid UDF volume descriptor sequence.")
            parts, logicals = [], []
            for sector in range(location, location + length // SECTOR):
                data = self.descriptor(sector)
                ident = u16(data, 0)
                if ident == 8:
                    break
                if ident == 5:
                    parts.append((sector, data))
                elif ident == 6:
                    logicals.append(data)
                elif ident == 7 and u32(data, 20):
                    raise ValueError("UDF unallocated extents are not supported.")
                elif ident not in (1, 4, 7):
                    raise ValueError("Unsupported UDF volume descriptor.")
            else:
                raise ValueError("UDF volume sequence has no terminator.")
            if len(parts) != 1 or len(logicals) != 1:
                raise ValueError("Only single-partition UDF bridges are supported.")
            self.partitions.extend(parts)
            volumes.extend(logicals)
        partition = self.partitions[0][1]
        self.start, self.length = u32(partition, 188), u32(partition, 192)
        if (u32(partition, 184) != 1 or any(partition[56:184])
                or (self.start + self.length) * SECTOR > iso.size):
            raise ValueError("Only read-only UDF partitions without allocation bitmaps are supported.")
        for _, other in self.partitions[1:]:
            if other[22:196] != partition[22:196]:
                raise ValueError("UDF main and reserve partition descriptors disagree.")
        for volume in volumes:
            if (u32(volume, 212) != SECTOR or u32(volume, 264) != 6 or u32(volume, 268) != 1
                    or volume[440:446] != struct.pack("<BBHH", 1, 6, 1, u16(partition, 22))):
                raise ValueError("Unsupported UDF logical block size or partition map.")
            length, location = struct.unpack_from("<II", volume, 432)
            if not length or length % SECTOR:
                raise ValueError("Invalid UDF integrity sequence.")
            for sector in range(location, location + length // SECTOR):
                data = self.descriptor(sector)
                if u16(data, 0) == 8:
                    break
                if (u16(data, 0) != 9 or u32(data, 28) != 1 or any(data[32:40])
                        or u32(data, 72) != 1 or u32(data, 80) not in (0, 0xFFFFFFFF)
                        or u32(data, 84) != self.length):
                    raise ValueError("Unsupported or inconsistent UDF integrity descriptor.")
                self.integrities[sector] = data
            else:
                raise ValueError("UDF integrity sequence has no terminator.")
        if not self.integrities or volumes[0][248:264] != volumes[1][248:264]:
            raise ValueError("UDF file set or integrity descriptors disagree.")
        fsd_location = self.long_location(volumes[0], 248)
        fsd = self.descriptor(self.start + fsd_location, 256, fsd_location)
        if any(fsd[448:480]):
            raise ValueError("Chained UDF file sets and system streams are unsupported.")
        root = self.long_location(fsd, 400)
        self.entries, self.references, self.files = {}, {}, {}
        pending = [root]
        while pending:
            location = pending.pop()
            if location in self.entries:
                continue
            data = self.descriptor(self.start + location, 261, location)
            if u16(data, 20) != 4 or data[27] not in (4, 5) or u16(data, 34) & 7 not in (0, 1):
                raise ValueError("Unsupported UDF file entry or ICB strategy.")
            self.entries[location] = data
            allocations = self.allocations(data)
            if data[27] == 5:
                if allocations:
                    self.files.setdefault((self.start + allocations[0][0], u64(data, 56)), []).append(location)
                continue
            remaining = u64(data, 56)
            for block, length in allocations:
                iso.metadata_regions.append(((self.start + block) * SECTOR,
                                             (self.start + block) * SECTOR + length))
                contents = iso.read((self.start + block) * SECTOR, min(remaining, length))
                remaining -= len(contents)
                offset = 0
                while offset < len(contents):
                    if offset + 38 > len(contents):
                        raise ValueError("Truncated UDF file identifier.")
                    size = (38 + contents[offset + 19] + u16(contents, offset + 36) + 3) & ~3
                    fid = tagged(contents[offset:offset + size], block + offset // SECTOR, 257)
                    absolute = (self.start + block) * SECTOR + offset
                    child = self.long_location(fid, 20)
                    if not fid[18] & 0x0C:
                        self.references.setdefault(child, []).append((absolute, fid))
                        pending.append(child)
                    offset += size
            if remaining:
                raise ValueError("Truncated UDF directory allocation.")

    def find_backups(self, blocks):
        backups = []
        for sector in (blocks - 1, blocks - 257):
            if sector <= 256:
                continue
            start = sector * SECTOR
            data = self.iso.read(start, SECTOR)
            try:
                anchor = tagged(data, sector, 2)
            except ValueError:
                continue
            if u16(anchor, 10) < 16:
                continue
            if anchor[16:32] != self.anchor[16:32]:
                raise ValueError("UDF backup anchors disagree with the primary anchor.")
            self.iso.metadata_regions.append((start, start + SECTOR))
            backups.append(sector)
        return backups

    def descriptor(self, sector, ident=None, relative=None):
        self.iso.metadata_regions.append((sector * SECTOR, (sector + 1) * SECTOR))
        return tagged(self.iso.read(sector * SECTOR, SECTOR),
                      sector if relative is None else relative, ident)

    def long_location(self, data, offset):
        if u16(data, offset + 8) != 0 or u32(data, offset) >> 30:
            raise ValueError("Unsupported UDF partition reference or extent type.")
        return u32(data, offset + 4)

    def allocations(self, data):
        mode = u16(data, 34) & 7
        start, length = 176 + u32(data, 168), u32(data, 172)
        width = 8 if mode == 0 else 16
        if start + length > SECTOR or length % width:
            raise ValueError("Unsupported UDF allocation descriptor length.")
        result = []
        for offset in range(start, start + length, width):
            size, location = u32(data, offset), u32(data, offset + 4)
            if mode == 1 and u16(data, offset + 8):
                raise ValueError("Unsupported UDF allocation partition.")
            # Some PS2 masters store one contiguous full 32-bit length here.
            # Accept only when it agrees with the complete ISO file extent.
            legacy = (length == width and size == u64(data, 56)
                      and (self.start + location, size) in self.iso.files)
            if size >> 30 and not legacy:
                raise ValueError("Sparse or chained UDF allocations are unsupported.")
            if (self.start + location) * SECTOR + size > self.iso.size:
                raise ValueError("UDF allocation exceeds the source ISO.")
            if result and location != result[-1][0] + (result[-1][1] + SECTOR - 1) // SECTOR:
                raise ValueError("Fragmented UDF file allocation is unsupported.")
            result.append((location, size))
        if sum(length for _, length in result) != u64(data, 56):
            raise ValueError("UDF file length and allocation descriptors disagree.")
        return result

    def plan(self, moves, data_end):
        patches = {}
        for row, location, size in moves:
            entries = self.files.get((row.location, row.capacity))
            if not entries:
                raise ValueError(f"ISO9660 and UDF disagree for {row.name}.")
            for block in entries:
                data = bytearray(self.entries[block])
                ad_start, old_length = 176 + u32(data, 168), u32(data, 172)
                allocations = short_allocations(location - self.start, size)
                end = ad_start + len(allocations)
                old_end = ad_start + old_length
                if end > SECTOR or (end > old_end and any(data[old_end:end])):
                    raise ValueError("Not enough UDF file-entry space for new allocation descriptors.")
                flags = u16(data, 34) & ~7
                if location != row.location or size < row.capacity:
                    flags &= ~0x10
                struct.pack_into("<H", data, 34, flags)
                struct.pack_into("<QQ", data, 56, size, (size + SECTOR - 1) // SECTOR)
                zone = struct.unpack("b", row.timestamp[6:7])[0] * 15
                stamp = struct.pack("<HH8B", 0x1000 | (zone & 0xFFF), row.timestamp[0] + 1900,
                                    *row.timestamp[1:6], 0, 0, 0)
                if not getattr(row, "preserve_timestamp", False):
                    data[84:96] = data[96:108] = stamp
                struct.pack_into("<I", data, 172, len(allocations))
                data[ad_start:max(end, old_end)] = allocations + bytes(max(0, old_end - end))
                patches[(self.start + block) * SECTOR] = retag(data, length=end)
                if end != old_end:
                    for offset, fid in self.references[block]:
                        updated = bytearray(fid)
                        struct.pack_into("<I", updated, 20, end)
                        patches[offset] = retag(updated)
        final_size = data_end
        new_extents = [(location * SECTOR, location * SECTOR + (size + SECTOR - 1) // SECTOR * SECTOR)
                       for row, location, size in moves if size]
        partition_end = (self.start + self.length) * SECTOR
        touches_backup = any(low < (sector + 1) * SECTOR and sector * SECTOR < high
                             for low, high in new_extents for sector in self.backup_sectors)
        move_tail = data_end > self.iso.size or touches_backup or any(high > partition_end for _, high in new_extents)
        if move_tail or self.needs_end_backup:
            blocks = data_end // SECTOR
            # Preserve the source's backup-anchor layout. PS2 images with only
            # a final-sector anchor need one sector, not a new 257-sector tail.
            anchors = (blocks, blocks + 256) if len(self.backup_sectors) > 1 else (blocks,)
            final_size = (anchors[-1] + 1) * SECTOR
            if move_tail:
                for sector, original in self.partitions:
                    data = bytearray(original)
                    struct.pack_into("<I", data, 192, blocks - self.start)
                    patches[sector * SECTOR] = retag(data)
                for sector, original in self.integrities.items():
                    data = bytearray(original)
                    struct.pack_into("<I", data, 84, blocks - self.start)
                    patches[sector * SECTOR] = retag(data)
            for sector in anchors:
                patches[sector * SECTOR] = retag(self.anchor, location=sector)
        return patches, final_size
