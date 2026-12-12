"""Atomic ISO replacement, growing files in place and shifting later extents."""

from dataclasses import dataclass
import os
from pathlib import Path
import struct
import tempfile

from koctool.iso.iso_metadata import IsoMetadata, SECTOR
from koctool.archive.archive_injection import ArchivePlan
from koctool.projects.file_replacement import FileReplacement

@dataclass(frozen=True)
class IsoReplacement:
    name: str
    location: int
    capacity: int
    record_offset: int
    path: str
    timestamp: bytes
    plan: ArchivePlan | FileReplacement | None = None
    preserve_timestamp: bool = False


def _plan_extents(layout, replacements, source_path):
    """Keep file order and consume following gaps before extending the image.

    An enlarged file keeps its start unless an earlier file also grew. Only
    following files that it actually reaches move; no duplicate archive is
    appended. Directory/UDF structures stay fixed, except backup UDF anchors
    which the metadata writer can regenerate at the new end of the volume.
    """
    edited = {(row.location, row.capacity): (row, size)
              for row, stat, size in replacements}
    if len(edited) != len(replacements):
        raise ValueError("Multiple replacements refer to the same ISO file.")
    backups = set(layout.udf.backup_sectors) if layout.udf else set()
    fixed = [(low, high) for low, high in layout.metadata_regions
             if (low // SECTOR not in backups or high - low != SECTOR)]
    cursor = 0
    original_end = 0
    moves, shifted = [], []
    locations = {}
    data_end = layout.size
    for key, records in sorted(layout.files.items()):
        location, capacity = key
        start = location * SECTOR
        if capacity and start < original_end:
            raise ValueError("Overlapping ISO file extents are not supported.")
        original_end = max(original_end, start + capacity)
        row, size = edited.get(key, (None, capacity))
        destination = max(location, (cursor + SECTOR - 1) // SECTOR) if size else location
        end = destination * SECTOR + ((size + SECTOR - 1) // SECTOR) * SECTOR
        if size and any(destination * SECTOR < high and low < end for low, high in fixed):
            raise ValueError(
                "Growing ISO files would overlap fixed filesystem metadata. "
                "This layout cannot be rebuilt without moving filesystem structures."
            )
        cursor = max(cursor, end)
        data_end = max(data_end, end)
        locations[key] = destination
        if row is None and destination != location:
            offset, record = records[0]
            name = record[33:33 + record[32]].decode("ascii", errors="replace")
            row = IsoReplacement(name, location, capacity, offset, str(source_path),
                                 bytes(record[18:25]), preserve_timestamp=True)
            shifted.append((row, destination))
        if row is not None:
            moves.append((row, destination, size))
    return locations, moves, shifted, data_end


def _consume_tail_padding(layout, replacements, source_path):
    """Use verified KOC LAST.DAY padding before growing the disc image.

    Keep its original end and all filesystem structures in place. An explicit
    replacement wins, and a nonzero or nontrailing file is never padding.
    Retain one sector when the reserve runs out; larger edits can still grow.
    """
    def name(record):
        return record[33:33 + record[32]].decode("ascii", errors="replace").split(";")[0].upper()
    names = {name(record) for records in layout.files.values() for _, record in records}
    if not names.intersection(("SLPM_651.76", "SLPM_652.06", "SLPM_656.02")):
        return replacements
    key = max(layout.files, default=None)
    if key is None:
        return replacements
    location, capacity = key
    records = layout.files[key]
    if (capacity <= SECTOR or capacity % SECTOR
            or any(name(record) != "LAST.DAY" for _, record in records)
            or any((row.location, row.capacity) == key for row, _, _ in replacements)):
        return replacements
    locations, _, _, _ = _plan_extents(layout, replacements, source_path)
    consumed = min((locations[key] - location) * SECTOR, capacity - SECTOR)
    if consumed <= 0:
        return replacements
    for offset in range(0, capacity, 1024 * 1024):
        if any(layout.read(location * SECTOR + offset, min(1024 * 1024, capacity - offset))):
            return replacements
    offset, record = records[0]
    size = capacity - consumed
    row = IsoReplacement("LAST.DAY", location, capacity, offset, str(source_path),
                         bytes(record[18:25]), FileReplacement(bytes(size)), preserve_timestamp=True)
    return [*replacements, (row, None, size)]


def _replacement_chunks(row, expected_stat):
    if row.plan is not None:
        for part in row.plan.chunks:
            view = memoryview(part)
            if not view.readonly:
                raise ValueError("In-memory archive chunks must be read-only.")
            for start in range(0, len(view), 1024 * 1024):
                yield view[start:start + 1024 * 1024]
        return
    with open(row.path, "rb") as handle:
        current = os.fstat(handle.fileno())
        expected = (expected_stat.st_size, expected_stat.st_mtime_ns)
        if (current.st_size, current.st_mtime_ns) != expected:
            raise ValueError(f"Replacement changed while rebuilding: {row.name}")
        while chunk := handle.read(1024 * 1024):
            yield chunk
        after = os.fstat(handle.fileno())
        if (after.st_size, after.st_mtime_ns) != expected:
            raise ValueError(f"Replacement changed during verification: {row.name}")


def rebuild_iso(source_path, output_path, replacements, progress=None, before_replace=None):
    source, output = Path(source_path), Path(output_path)
    rows = tuple(replacements)
    if not rows:
        raise ValueError("No ISO replacements were supplied.")
    original_stat = source.stat()
    source_size = original_stat.st_size
    prepared = []
    regions = []
    with source.open("rb") as handle:
        layout = IsoMetadata(handle, source_size)
        for row in rows:
            stat = None
            if row.plan is None:
                replacement = Path(row.path)
                stat = replacement.stat()
                if not replacement.is_file() or os.path.samefile(source, replacement):
                    raise ValueError(f"Invalid replacement: {row.name}")
                if output.exists() and os.path.samefile(output, replacement):
                    raise ValueError("ISO output cannot overwrite a replacement asset.")
                size = stat.st_size
            else:
                size = row.plan.size
                if sum(len(chunk) for chunk in row.plan.chunks) != size:
                    raise ValueError(f"Invalid in-memory archive size: {row.name}")
            if size > 0xFFFFFFFF:
                raise ValueError(f"{row.name}: ISO9660 single-file sizes must be below 4 GiB.")
            start = row.location * 2048
            if start < 0 or start + row.capacity > source_size or row.record_offset is None or row.record_offset < 0:
                raise ValueError(f"Invalid ISO location for {row.name}.")
            handle.seek(row.record_offset)
            record = handle.read(34)
            if (len(record) != 34 or record[0] < 34 or record[25] & 0x82
                or struct.unpack_from("<I", record, 2)[0] != row.location
                or struct.unpack_from(">I", record, 6)[0] != row.location
                or struct.unpack_from("<I", record, 10)[0] != row.capacity
                or struct.unpack_from(">I", record, 14)[0] != row.capacity):
                raise ValueError(f"ISO directory record changed or is unsupported: {row.name}")
            if len(row.timestamp) != 7:
                raise ValueError("Invalid ISO replacement timestamp.")
            regions.extend(((start, start + row.capacity), (row.record_offset, row.record_offset + record[0])))
            prepared.append((row, stat, size))
        prepared = _consume_tail_padding(layout, prepared, source)
        locations, moves, shifted, data_end = _plan_extents(layout, prepared, source)
        prepared = [(row, stat, size, locations[(row.location, row.capacity)])
                    for row, stat, size in prepared]
        metadata = layout.plan(moves, data_end)
    for previous, current in zip(sorted(regions), sorted(regions)[1:]):
        if previous[1] > current[0]:
            raise ValueError("Overlapping ISO replacement regions.")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
    try:
        with os.fdopen(descriptor, "w+b") as target, source.open("rb") as original:
            copied = 0
            while True:
                chunk = original.read(4 * 1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
                copied += len(chunk)
                if progress:
                    progress("Copying ISO", copied / max(source_size, 1) * 60)
            target.truncate(metadata.size)
            for index, (row, location) in enumerate(shifted):
                original.seek(row.location * SECTOR)
                target.seek(location * SECTOR)
                remaining = ((row.capacity + SECTOR - 1) // SECTOR) * SECTOR
                while remaining:
                    chunk = original.read(min(remaining, 1024 * 1024))
                    if not chunk:
                        raise ValueError(f"Truncated source file: {row.name}")
                    target.write(chunk)
                    remaining -= len(chunk)
                if progress:
                    progress(f"Shifting {row.name}", 60 + (index + 1) / len(shifted) * 10)
            for index, (row, expected_stat, size, location) in enumerate(prepared):
                target.seek(location * SECTOR)
                written = 0
                for chunk in _replacement_chunks(row, expected_stat):
                    if written + len(chunk) > size:
                        raise ValueError(f"Replacement grew while rebuilding: {row.name}")
                    target.write(chunk)
                    written += len(chunk)
                if written != size:
                    raise ValueError(f"Replacement became truncated: {row.name}")
                # Zero the whole final sector: the next extent always starts at or
                # after this boundary, so no stale bytes remain behind the file.
                allocated = ((max(row.capacity, size) if location == row.location else size)
                             + SECTOR - 1) // SECTOR * SECTOR
                remaining = allocated - size
                while remaining:
                    count = min(remaining, 1024 * 1024)
                    target.write(bytes(count))
                    remaining -= count
                target.flush()
                target.seek(location * SECTOR)
                verified_size = 0
                for chunk in _replacement_chunks(row, expected_stat):
                    if target.read(len(chunk)) != chunk:
                        raise ValueError(f"ISO payload verification failed: {row.name}")
                    verified_size += len(chunk)
                if verified_size != size:
                    raise ValueError(f"ISO payload size verification failed: {row.name}")
                if progress:
                    progress(f"Verified {row.name}", 70 + (index + 1) / len(prepared) * 25)
            target.flush()
            for row, location in shifted:
                original.seek(row.location * SECTOR)
                target.seek(location * SECTOR)
                remaining = row.capacity
                while remaining:
                    chunk = original.read(min(remaining, 1024 * 1024))
                    if not chunk or target.read(len(chunk)) != chunk:
                        raise ValueError(f"Shifted ISO file verification failed: {row.name}")
                    remaining -= len(chunk)
            for offset, data in metadata.patches:
                target.seek(offset)
                target.write(data)
            target.flush()
            for offset, data in metadata.patches:
                target.seek(offset)
                if target.read(len(data)) != data:
                    raise ValueError("ISO filesystem metadata verification failed.")
            verified = IsoMetadata(target, metadata.size)
            if verified.udf and verified.udf.needs_end_backup:
                raise ValueError("Rebuilt ISO is missing its end-of-volume UDF backup anchor.")
            for row, location, size in moves:
                key = (location, size)
                if (verified.records.get(row.record_offset) != key
                        or (verified.udf and key not in verified.udf.files)):
                    raise ValueError(f"Rebuilt ISO filesystem verification failed: {row.name}")
            if target.seek(0, os.SEEK_END) != metadata.size:
                raise ValueError("ISO size changed unexpectedly.")
            current = os.fstat(original.fileno())
            if (current.st_size, current.st_mtime_ns) != (original_stat.st_size, original_stat.st_mtime_ns):
                raise ValueError("Source ISO changed during rebuild.")
            target.flush()
            os.fsync(target.fileno())
            if progress:
                progress("Verified ISO filesystems", 100)
        if before_replace:
            before_replace()
        os.replace(temporary, output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
