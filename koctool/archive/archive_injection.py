"""Validated KOC/AFS replacement planning and atomic archive writes.

Only the selected archive and replacement data are needed. KOC flag1 is a
forward group count, not a backwards search or a heuristic run of six flags.
"""

from dataclasses import dataclass, replace
import mmap
import os
from pathlib import Path
import struct
import tempfile

from koctool.codecs.LZSS import inspect_comp, compress_bytes, decompress_comp, mdl_payload_size


class ArchiveError(ValueError):
    pass


GAME_ALIGNMENTS = {"koc1": 64, "koc2": 128}
GAME_IDS = {"SLPM_651.76": "koc1", "SLPM_652.06": "koc1", "SLPM_656.02": "koc2"}
KOC_RECORD = struct.Struct("<IIIHH")
AFS_RECORD = struct.Struct("<II")


def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


@dataclass(frozen=True)
class ArchiveEntry:
    offset: int
    block_size: int
    uncomp_size: int
    flag1: int = 1
    comp_flag: int = 0
    filename: str | None = None


@dataclass(frozen=True)
class ArchiveDocument:
    data: object
    kind: str
    entries: tuple
    base_offset: int
    sector_size: int
    groups: tuple = ()
    game_format: str | None = None
    names_offset: int = 0
    names_size: int = 0
    names_pointer: int = 0
    names_mode: str = "none"


@dataclass(frozen=True)
class Replacement:
    data: bytes
    uncomp_size: int
    comp_flag: int
    path: str = ""
    asset_data: bytes | None = None
    filename: str = ""
    conversion: str = ""
    row_keys: tuple = ()
    row_colours: tuple = ()
    face_category_order: tuple = ()
    head_row_order: tuple = ()
    added_parts: tuple = ()
    append_group: int = 1
    creation: tuple = ()
    copy_from: int | None = None
    painted_hair: tuple = ()


@dataclass(frozen=True)
class ArchivePlan:
    chunks: tuple
    entries: tuple
    payloads: tuple
    size: int
    changed_count: int
    game_format: str | None

    def to_bytes(self):
        return b"".join(self.chunks)


def parse_archive(data, game_format=None):
    if game_format is not None and game_format not in GAME_ALIGNMENTS:
        raise ArchiveError("Choose KOC Red/Green or KOC2.")
    if len(data) < 8:
        raise ArchiveError("Truncated archive header.")
    if data[:4] == b"AFS\0":
        return _parse_afs(data)
    if data[:10] == b'RESET\0\0\0\0\0':
        from koctool.archive.romdir import parse_romdir
        entries = tuple(ArchiveEntry(f.offset, f.size, f.size, filename=f.name) for f in parse_romdir(data))
        return ArchiveDocument(data, 'romdir', entries, 0, 16, game_format=game_format)
    sector, count = struct.unpack_from("<II", data)
    if sector < 128 or sector > 65536 or sector & (sector - 1):
        raise ArchiveError("Unsupported archive header alignment.")
    table_end = 8 + count * KOC_RECORD.size
    base = align(table_end, sector)
    if not count or table_end > len(data) or base > len(data):
        raise ArchiveError("Invalid KOC archive file count or truncated table.")
    entries = []
    cursor = base
    for i in range(count):
        relative, block, unpacked, group_count, compressed = KOC_RECORD.unpack_from(data, 8 + i * 16)
        offset = base + relative
        if offset != cursor or offset + block > len(data):
            raise ArchiveError(f"KOC entry {i + 1}: overlapping, gapped, or out-of-bounds data.")
        if compressed not in (0, 1) or not group_count:
            raise ArchiveError(f"KOC entry {i + 1}: unsupported flags.")
        if not compressed and unpacked > block:
            raise ArchiveError(f"KOC entry {i + 1}: file size exceeds its storage block.")
        unit = GAME_ALIGNMENTS.get(game_format, 64)
        if relative % unit or block % unit or (compressed and unpacked % unit):
            raise ArchiveError(f"KOC entry {i + 1}: incompatible {unit}-byte allocation alignment.")
        entries.append(ArchiveEntry(offset, block, unpacked, group_count, compressed))
        cursor = offset + block
    groups = []
    i = 0
    while i < count:
        end = i + entries[i].flag1
        if end > count or any(e.flag1 != 1 for e in entries[i + 1:end]):
            raise ArchiveError(f"KOC entry {i + 1}: invalid forward group count.")
        if entries[i].offset % sector or (entries[end - 1].offset + entries[end - 1].block_size) % sector:
            raise ArchiveError(f"KOC group at entry {i + 1} is not aligned to the archive's sector size.")
        groups.append((i, end))
        i = end
    return ArchiveDocument(data, "koc", tuple(entries), base, sector, tuple(groups), game_format)


def _parse_afs(data):
    count = struct.unpack_from("<I", data, 4)[0]
    table_end = 8 + count * 8
    if not count or table_end > len(data):
        raise ArchiveError("Invalid AFS file count or truncated table.")
    pairs = [AFS_RECORD.unpack_from(data, 8 + i * 8) for i in range(count)]
    active = [(i, offset, size) for i, (offset, size) in enumerate(pairs) if offset or size]
    if not active:
        raise ArchiveError("AFS contains no allocated files.")
    first = active[0][1]
    if first < table_end or first % 2048:
        raise ArchiveError("Invalid AFS data start.")
    previous_end = first
    for i, offset, size in active:
        if offset < previous_end or offset % 2048 or offset + size > len(data):
            raise ArchiveError(f"AFS entry {i + 1}: overlapping, unaligned, or out-of-bounds data.")
        previous_end = offset + size
    candidates = []
    nonzero_candidate = False
    for pointer in dict.fromkeys((table_end, first - 8)):
        if pointer < table_end or pointer + 8 > first:
            continue
        offset, size = struct.unpack_from("<II", data, pointer)
        if offset == size == 0:
            continue
        nonzero_candidate = True
        if offset < previous_end or offset + size > len(data) or size < count * 48 or offset % 2048:
            continue
        candidates.append((pointer, offset, size))
        # A valid pointer immediately after the TOC is authoritative. Header
        # padding may contain arbitrary old bytes, including at first_file - 8.
        break
    if not candidates and nonzero_candidate:
        raise ArchiveError("Unsupported or damaged AFS filename-directory pointer.")
    pointer, names_offset, names_size = candidates[0] if candidates else (0, 0, 0)
    filenames = [None] * count
    mode = "none"
    if names_offset:
        last_words = []
        for i in range(count):
            start = names_offset + i * 48
            name = bytes(data[start:start + 32]).split(b"\0", 1)[0]
            filenames[i] = name.decode("ascii", errors="replace") or None
            last_words.append(struct.unpack_from("<I", data, start + 44)[0])
        if all(value == struct.unpack_from("<I", data, 4 + i * 4)[0] for i, value in enumerate(last_words)):
            mode = "toc-copy"
        elif all(value == pairs[i][1] for i, value in enumerate(last_words)):
            mode = "sizes"
        elif not any(last_words):
            mode = "zeros"
        else:
            mode = "unknown"
    entries = tuple(ArchiveEntry(o, s, s, filename=filenames[i]) for i, (o, s) in enumerate(pairs))
    return ArchiveDocument(data, "afs", entries, first, 2048, names_offset=names_offset,
                           names_size=names_size, names_pointer=pointer, names_mode=mode)


def prepare_replacement(document, index, data, mode="Match original", path="", game_format=None):
    if not isinstance(index,int) or index<0 or index>0xffff or index>=len(document.entries) and document.kind not in ('koc','afs'):
        raise ArchiveError("Invalid archive file index.")
    entry = document.entries[index] if index<len(document.entries) else ArchiveEntry(0,0,0)
    if document.kind == "afs":
        if mode not in ("Match original", "Store uncompressed"):
            raise ArchiveError("AFS entries are stored as raw files; they have no Spike compression flag.")
        return Replacement(bytes(data), len(data), 0, str(path))
    game = game_format or document.game_format
    if document.game_format and game != document.game_format:
        raise ArchiveError("The selected game does not match the loaded archive profile.")
    if game not in GAME_ALIGNMENTS:
        raise ArchiveError("Select the archive's game before replacing a KOC entry.")
    unit = GAME_ALIGNMENTS[game]
    if mode == "Already compressed":
        unpacked, end = inspect_comp(data)
        if any(data[end:]):
            raise ArchiveError("Nonzero data follows the replacement's compressed end marker.")
        return Replacement(bytes(data[:end]), align(unpacked, unit), 1, str(path))
    if mode not in ("Match original", "Compress", "Store uncompressed"):
        raise ArchiveError("Unknown replacement storage mode.")
    compressed = mode == "Compress" or (mode == "Match original" and entry.comp_flag == 1)
    payload = bytes(data)
    original = bytes(document.data[entry.offset:entry.offset + entry.block_size]) if compressed and entry.comp_flag else None
    original_size, original_end = inspect_comp(original) if original is not None else (None, None)
    if original_size is not None and original_size > entry.uncomp_size:
        raise ArchiveError("Original entry expands beyond its declared allocation.")
    if original_size == len(payload) and decompress_comp(original) == payload:
        return Replacement(original[:original_end], entry.uncomp_size, 1, str(path))
    if compressed:
        # Recognize declared MDL chunk boundaries; never strip arbitrary trailing zeros.
        payload = payload[:mdl_payload_size(payload)]
        if original_size == len(payload) and decompress_comp(original) == payload:
            return Replacement(original[:original_end], entry.uncomp_size, 1, str(path))
    if compressed:
        encoded = compress_bytes(payload, 0)
        if decompress_comp(encoded) != payload:
            raise ArchiveError("Replacement compression did not round-trip.")
        return Replacement(encoded, align(len(payload), unit), 1, str(path))
    return Replacement(payload, len(payload), 0, str(path))


def _original_payload(document, index, trim_padding=False):
    entry = document.entries[index]
    data = memoryview(document.data)[entry.offset:entry.offset + entry.block_size]
    if trim_padding:
        if entry.comp_flag:
            unpacked, end = inspect_comp(data)
            if unpacked > entry.uncomp_size:
                raise ArchiveError(f"Entry {index + 1} expands beyond its declared allocation.")
        else:
            end = entry.uncomp_size
        if not any(data[end:]):
            return data[:end]
    return data


def build_archive(document, replacements, game_format=None):
    # KOC II's stored copies (file2017, file2005, file2003, file2004) follow their regular files.
    from koctool.model.stored_copies import mirror
    mirror(document, replacements)
    if any(isinstance(i,int) and i>=len(document.entries) for i in replacements):
        return _build_appended(document,replacements,game_format)
    if any(not isinstance(i, int) or not 0 <= i < len(document.entries) for i in replacements):
        raise ArchiveError("Invalid replacement entry index.")
    game = game_format or document.game_format
    if document.game_format and game != document.game_format:
        raise ArchiveError("The selected game does not match the loaded archive profile.")
    if replacements and document.kind == "koc":
        if game not in GAME_ALIGNMENTS:
            raise ArchiveError("Select KOC Red/Green or KOC2 for this archive.")
        # Revalidate against the selected game's allocation unit.
        parse_archive(document.data, game)
    effective = {}
    for i, replacement in replacements.items():
        entry = document.entries[i]
        original = _original_payload(document, i)
        data = replacement.data
        same = (replacement.comp_flag == entry.comp_flag and replacement.uncomp_size == entry.uncomp_size
                and len(data) <= len(original) and original[:len(data)] == data)
        if replacement.comp_flag and document.kind == "koc":
            unpacked, end = inspect_comp(data)
            if end != len(data) or unpacked > replacement.uncomp_size or (
                    not same and replacement.uncomp_size != align(unpacked, GAME_ALIGNMENTS[game])):
                raise ArchiveError("Invalid compressed replacement allocation or padding.")
        elif replacement.comp_flag or replacement.uncomp_size != len(data):
            raise ArchiveError("Invalid uncompressed replacement size.")
        if not same:
            effective[i] = replacement
    if not effective:
        payloads = tuple(_original_payload(document, i) for i in range(len(document.entries)))
        return ArchivePlan((memoryview(document.data),), document.entries, payloads, len(document.data), 0, game)
    if document.kind == "afs":
        return _build_afs(document, effective)
    if document.kind == 'romdir':
        raise ArchiveError('IOP ROM images support browsing and extraction; rebuilding them is not implemented.')
    return _build_koc(document, effective, game)


def _build_koc(document, replacements, game):
    header = bytearray(document.data[:document.base_offset])
    chunks = []
    entries = list(document.entries)
    payloads = [None] * len(entries)
    cursor = document.base_offset
    unit = GAME_ALIGNMENTS[game]
    for start, end in document.groups:
        original_start = entries[start].offset
        original_end = entries[end - 1].offset + entries[end - 1].block_size
        old_size = original_end - original_start
        group_start = cursor
        if not any(i in replacements for i in range(start, end)):
            chunks.append(memoryview(document.data)[original_start:original_end])
            for i in range(start, end):
                payloads[i] = _original_payload(document, i)
                entries[i] = replace(entries[i], offset=cursor + entries[i].offset - original_start)
            cursor += old_size
            continue
        for i in range(start, end):
            old = document.entries[i]
            replacement = replacements.get(i)
            payload = replacement.data if replacement else _original_payload(document, i, trim_padding=(i == end - 1))
            if i == end - 1:
                group_end = max(group_start + old_size, align(cursor + len(payload), document.sector_size))
                block = group_end - cursor
            else:
                block = align(len(payload), unit)
                if replacement:
                    block = max(block, old.block_size)
            entries[i] = replace(old, offset=cursor, block_size=block,
                                 uncomp_size=replacement.uncomp_size if replacement else old.uncomp_size,
                                 comp_flag=replacement.comp_flag if replacement else old.comp_flag)
            payloads[i] = payload
            chunks.append(payload)
            if block > len(payload):
                chunks.append(bytes(block - len(payload)))
            cursor += block
    for i, entry in enumerate(entries):
        values = (entry.offset - document.base_offset, entry.block_size, entry.uncomp_size, entry.flag1, entry.comp_flag)
        if any(v > 0x7FFFFFFF for v in values[:3]):
            raise ArchiveError("Rebuilt KOC archive exceeds signed 32-bit table limits.")
        KOC_RECORD.pack_into(header, 8 + i * 16, *values)
    old_end = document.entries[-1].offset + document.entries[-1].block_size
    trailer = memoryview(document.data)[old_end:]
    chunks.append(trailer)
    return ArchivePlan((bytes(header), *chunks), tuple(entries), tuple(payloads), cursor + len(trailer), len(replacements), game)


def _build_afs(document, replacements):
    old_count=len(document.entries)
    added=sorted(i for i in replacements if i>=old_count)
    if added and (added[-1]>0xffff or added!=list(range(old_count,added[-1]+1))):
        raise ArchiveError('New AFS entries must be consecutive and fit four hexadecimal characters.')
    if any(not replacements[i].data for i in added):raise ArchiveError('New AFS entries must contain audio data.')
    count=added[-1]+1 if added else old_count
    base=max(document.base_offset,align(8+count*8+8,2048))
    header=bytearray(base);header[:document.base_offset]=document.data[:document.base_offset]
    if document.names_pointer:header[document.names_pointer:document.names_pointer+8]=bytes(8)
    struct.pack_into('<I',header,4,count)
    header[8+count*8:16+count*8]=bytes(8)
    entries=list(document.entries)+[ArchiveEntry(0,0,0,filename=(replacements[i].filename or f'file{i:04X}.adx') if document.names_offset else None) for i in added]
    payloads=[_original_payload(document,i) for i in range(old_count)]+[b'' for i in added]
    active=[i for i,e in enumerate(entries) if e.offset or e.block_size or i>=old_count]
    if any(i not in active for i in replacements):raise ArchiveError('Allocating an empty AFS table slot is not supported.')
    chunks=[];cursor=base
    for i in active:
        old=entries[i];replacement=replacements.get(i)
        if replacement:
            payload=replacement.data;size=len(payload);allocation=align(size,2048)
            chunks.extend((payload,bytes(allocation-size)));payloads[i]=payload
            entries[i]=replace(old,offset=cursor,block_size=size,uncomp_size=size)
        else:
            # The CRI reader sums sector-rounded sizes. Keep all files tightly
            # packed at sector boundaries, including after shorter imports.
            allocation=align(old.block_size,2048)
            payload=_original_payload(document,i)
            chunks.extend((payload,bytes(allocation-len(payload))))
            entries[i]=replace(old,offset=cursor)
        cursor+=allocation
    for i,entry in enumerate(entries):
        if entry.offset>0xffffffff or entry.block_size>0xffffffff:raise ArchiveError('Rebuilt AFS exceeds 32-bit table limits.')
        AFS_RECORD.pack_into(header,8+i*8,entry.offset,entry.block_size)
    if document.names_offset:
        if document.names_mode=='unknown':raise ArchiveError('Unsupported AFS filename metadata; its final fields cannot be safely updated.')
        previous=document.data[document.names_offset:document.names_offset+document.names_size]
        names=bytearray(previous[:old_count*48])+bytearray(len(added)*48)+bytearray(previous[old_count*48:])
        for i in added:
            label=(entries[i].filename or f'file{i:04X}.adx').encode('ascii',errors='replace')[:31]
            names[i*48:i*48+len(label)]=label
        # Place the directory pointer immediately after the enlarged TOC.
        struct.pack_into('<II',header,8+count*8,cursor,len(names))
        for i,entry in enumerate(entries):
            if document.names_mode=='toc-copy':value=struct.unpack_from('<I',header,4+i*4)[0]
            elif document.names_mode=='sizes':value=entry.block_size
            else:continue
            struct.pack_into('<I',names,i*48+44,value)
        trailer=memoryview(document.data)[document.names_offset+document.names_size:]
        chunks.extend((bytes(names),trailer));cursor+=len(names)+len(trailer)
    return ArchivePlan((bytes(header),*chunks),tuple(entries),tuple(payloads),cursor,len(replacements),None)


def write_archive(plan, output_path):
    """Write to a sibling temporary file, verify all bytes/table fields, then replace."""
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{output.name}.", suffix=".tmp", dir=output.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            for chunk in plan.chunks:
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        with open(temporary, "rb") as handle:
            if os.fstat(handle.fileno()).st_size != plan.size:
                raise ArchiveError("Rebuilt archive length verification failed.")
            for chunk in plan.chunks:
                for offset in range(0, len(chunk), 1024 * 1024):
                    part = chunk[offset:offset + 1024 * 1024]
                    if handle.read(len(part)) != part:
                        raise ArchiveError("Rebuilt archive byte verification failed.")
            with mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
                checked = parse_archive(mapped, plan.game_format)
                if checked.entries != plan.entries:
                    raise ArchiveError("Rebuilt archive table verification failed.")
                del checked
        os.replace(temporary, output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def appended_document(document, replacements):
    """Allocate only new TOC slots, retaining every pre-existing entry ID."""
    old_count=len(document.entries)
    added=sorted(i for i in replacements if isinstance(i,int) and i>=old_count)
    if not added:return document
    if document.kind!='koc' or document.game_format not in GAME_ALIGNMENTS:raise ArchiveError('Adding archive entries requires a known KOC game profile.')
    if added[-1]>0xffff or added!=list(range(old_count,added[-1]+1)):
        raise ArchiveError('New archive entries must be consecutive and fit four hexadecimal characters.')
    count=added[-1]+1;base=align(8+16*count,document.sector_size)
    header=bytearray(base);struct.pack_into('<II',header,0,document.sector_size,count)
    old_end=document.entries[-1].offset+document.entries[-1].block_size
    relative_end=old_end-document.base_offset
    for i,e in enumerate(document.entries):
        KOC_RECORD.pack_into(header,8+16*i,e.offset-document.base_offset,e.block_size,e.uncomp_size,e.flag1,e.comp_flag)
    cursor=old_count
    while cursor<count:
        group=replacements[cursor].append_group
        if type(group) is not int or not 1<=group<=65535 or cursor+group>count:
            raise ArchiveError('Invalid appended file group.')
        if any(replacements[i].append_group!=1 for i in range(cursor+1,cursor+group)):
            raise ArchiveError('Appended file groups overlap.')
        for i in range(cursor,cursor+group):KOC_RECORD.pack_into(header,8+16*i,relative_end,0,0,group if i==cursor else 1,0)
        cursor+=group
    data=bytes(header)+bytes(document.data[document.base_offset:])
    return parse_archive(data,document.game_format)


def _build_appended(document,replacements,game):
    if any(type(i) is not int or i<0 for i in replacements):raise ArchiveError('Invalid replacement entry index.')
    if document.kind=='afs':return _build_afs(document,replacements)
    extended=appended_document(document,replacements)
    result=build_archive(extended,replacements,game)
    return replace(result,changed_count=max(result.changed_count,len(replacements)))


def creation_replacement(value):
    """Reset an appended asset to its creation bytes without deleting its ID."""
    if not value.creation:return value
    data,size,flag=value.creation
    asset=decompress_comp(data) if flag else data
    return replace(value,data=data,uncomp_size=size,comp_flag=flag,asset_data=asset,copy_from=None)
