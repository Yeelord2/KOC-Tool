# Validated identification adapted from the local v2 reference.
"""Archive identification, contextual sound-bank pairing, and complete inventories."""
from koctool.archive.file_ids import format_file_id
from dataclasses import dataclass
from pathlib import Path
import struct
import hashlib
from koctool.archive.file_types import detect_asset, AssetType, UNKNOWN, decoded_entry, soundbank_body_size
from koctool.codecs.LZSS import decompress_comp
from koctool.archive.archive_injection import parse_archive

@dataclass(frozen=True)
class CatalogRow:
    index: int
    name: str
    info: AssetType
    size: int
    stored: int
    offset: int
    compressed: bool
    group: int
    signature: str
    error: str = ''

_ACTU_ARCHIVES = ('KOC1ACTU.BIN', 'KOC2ACTU.BIN')
# Red EE 1193B8/119400 register 67 consecutive entries from 044A (Green 05C6);
# banks 63..66 are model geometry, so 63 motion banks (files 1099/1479 + bank).
_MOTION_BUNDLE_ENTRIES = {'KOC1DATA.BIN': range(1098, 1161), 'KOC2DATA.BIN': range(1478, 1541)}


def classify(data, *, name='', size=None, alignment=128, embedded_text=True):
    """Identify one decoded entry. embedded_text=False skips the Shift-JIS
    scan, for archives whose structured checks have already decided."""
    if data[:10] == b'RESET\0\0\0\0\0':
        try:
            from koctool.archive.romdir import parse_romdir
            parse_romdir(data)
            return AssetType('.img', 'archive', 'romdir', 'IOP ROM image')
        except ValueError:
            pass
    info = detect_asset(data, allocated_size=size or len(data), alignment=alignment)
    if info.family == 'binary':
        if data[:4]==b'PS2D':
            try:
                from koctool.codecs.save_icon import parse_icon_sys
                parse_icon_sys(data)
                return AssetType('.sys','binary','icon-sys','PS2 memory-card icon descriptor')
            except (ValueError,UnicodeError):
                pass
        if data[:4]==b'\0\0\x01\0' or len(data)>20 and data[16:20]==b'\0\0\x01\0':
            try:
                from koctool.codecs.save_icon import parse_icon
                icon=parse_icon(data)
                return AssetType('.icn','model','save-icon',f'PS2 save icon · {len(icon.shapes)} morph shapes')
            except ValueError:
                pass
        try:
            from koctool.codecs.palette import parse_palette
            parse_palette(data)
            return AssetType('.pal','texture','palette','Red/Green palette-only upload')
        except ValueError:
            pass
        if name.lower().endswith(('.tga','.ico')):
            try:
                import io
                from PIL import Image
                with Image.open(io.BytesIO(data)) as im:
                    im.verify()
                    return AssetType('.'+im.format.lower(),'image',im.format.lower(),im.format+' image')
            except (OSError,ValueError):
                pass
        if data[:4] == b'CMP1':
            return AssetType('.cmp1','texture','cmp1','CMP1 byte-pair compressed font' if data[4:8] == b'\0\x02\0\0' else 'CMP1 byte-pair compressed PIW image')
        if len(data) == 44:
            try:
                from koctool.codecs.part_map import parse_part_map
                parse_part_map(data)
                return AssetType('.parts','binary','part-map','22-slot model companion map')
            except ValueError:
                pass
        if name.lower().endswith('.mot'):
            from koctool.codecs.motion import parse_motion
            parse_motion(data)
            return AssetType('.mot','animation','spike-motion','Motion · inner Spike LZSS')
    if info.family == 'binary' and len(data) >= 16:
        sector, count = struct.unpack_from('<II', data)
        if 128 <= sector <= 65536 and not sector & (sector - 1) and 0 < count < 100000:
            try:
                parse_archive(data)
                return AssetType('.bin', 'archive', 'koc', 'KOC archive')
            except ValueError:
                pass
    if info.family == 'binary' and name.lower().endswith(('.adpcm', '.sfa')):
        return AssetType(Path(name).suffix, 'audio', 'adpcm' if name.lower().endswith('.adpcm') else 'adx', 'Audio identified by filename')
    if info.family=='binary' and not info.format and embedded_text:
        from koctool.archive.mixed_text import mixed_text
        text=mixed_text(data)
        if text:
            return AssetType('.bin','text','embedded',f"Binary data · {len(text['fields']):,} Shift-JIS text entries",text)
    return info

def _archive_specific(document, index, archive_name, bank_size, alignment):
    """Structured checks that decide an entry before the generic classifier.

    Returns (info, head) or None to use the generic path. Motions in KC2FIRE.MVS
    are always motions, and valid headerless ADPCM in the ACTU archives is
    audio, so the expensive embedded-text scan is skipped for them.
    """
    if archive_name == 'KC2FIRE.MVS':
        from koctool.codecs.motion import parse_motion
        data = decoded_entry(document, index)
        try:
            motion = parse_motion(data)
        except (ValueError, EOFError, struct.error):
            return None
        return AssetType('.mot','animation','spike-motion',f'Motion · {motion.last_frame+1} frames'), data[:256]
    if bank_size is not None:
        return None
    if archive_name in _ACTU_ARCHIVES:
        from koctool.codecs.soundbank import valid_adpcm
        data = decoded_entry(document, index)
        info = classify(data, name=document.entries[index].filename or '', alignment=alignment, embedded_text=False)
        if info.family == 'binary' and valid_adpcm(data, skip=16):
            return AssetType('.adpcm','audio','adpcm','Headerless PSX ADPCM (rate unspecified)'), data[:256]
        return None
    if index in _MOTION_BUNDLE_ENTRIES.get(archive_name, ()):
        from koctool.codecs.motion import parse_motion
        from koctool.codecs.motion_bundle import split
        data = decoded_entry(document, index)
        try:
            clips = split(data)
            parse_motion(clips[0], legacy=True)
        except (ValueError, EOFError, struct.error):
            return None
        return AssetType('.mbd', 'animation', 'motion-bundle', f'Motion bundle · {len(clips):,} clips'), data[:256]
    return None


def index_archive(document, progress=None, cancelled=None, archive_name=''):
    rows, group, group_end = [], 0, 0
    bank_size = None
    detection_cache = {}
    alignment = 64 if document.game_format == 'koc1' else 128
    special_name = archive_name.upper()
    for i, entry in enumerate(document.entries):
        if cancelled and cancelled():
            raise InterruptedError('Indexing cancelled.')
        if i >= group_end:
            group += 1
            group_end = i + entry.flag1
        raw = bytes(document.data[entry.offset:entry.offset + min(entry.block_size, 512)])
        error = ''
        try:
            # Classification inspects a prefix, and reads full small text/texture candidates.
            head = decompress_comp(raw, 256) if entry.comp_flag else raw[:256]
            info = detect_asset(head, allocated_size=entry.uncomp_size, alignment=alignment)
            decided = None
            if info.family in ('binary', 'text') and entry.uncomp_size <= 16 * 1024 * 1024:
                decided = _archive_specific(document, i, special_name, bank_size, alignment)
            if decided is not None:
                info, head = decided
                bank_size = None
            elif info.family in ('binary', 'text') and entry.uncomp_size <= 16 * 1024 * 1024:
                sample = memoryview(document.data)[entry.offset:entry.offset + entry.block_size]
                cache_key = (entry.uncomp_size, entry.comp_flag, hashlib.sha256(sample).digest())
                sample.release()
                if cache_key in detection_cache:
                    info, head = detection_cache[cache_key]
                else:
                    data = decoded_entry(document, i)
                    info = classify(data, name=entry.filename or '', alignment=alignment)
                    head = data[:256]
                    detection_cache[cache_key] = (info, head)
            if decided is None:
                if bank_size is not None and info.family in ('binary','text') and entry.uncomp_size == bank_size:
                    info = AssetType('.bd', 'soundbank', 'body', 'Sony sound-bank sample body')
                if info.family == 'soundbank' and info.format != 'body':
                    bank_size = soundbank_body_size(decoded_entry(document, i))
                else:
                    bank_size = None
                if info.family == 'binary' and special_name in _ACTU_ARCHIVES:
                    from koctool.codecs.soundbank import valid_adpcm
                    if valid_adpcm(decoded_entry(document,i), skip=16):
                        info = AssetType('.adpcm','audio','adpcm','Headerless PSX ADPCM (rate unspecified)')
                if special_name == 'KC2FIRE.MVS':
                    from koctool.codecs.motion import parse_motion
                    motion = parse_motion(decoded_entry(document,i))
                    info = AssetType('.mot','animation','spike-motion',f'Motion · {motion.last_frame+1} frames')
        except (ValueError, EOFError, struct.error) as exc:
            head, info, bank_size, error = raw[:256], UNKNOWN, None, str(exc)
        if not entry.uncomp_size:
            info = AssetType('.bin', 'binary', 'empty', 'Empty entry')
        elif document.kind == 'romdir' and entry.filename in ('ROMDIR', 'EXTINFO'):
            info = AssetType('.bin', 'binary', 'romdir-table' if entry.filename == 'ROMDIR' else 'rom-extinfo',
                             'IOP file directory' if entry.filename == 'ROMDIR' else 'IOP module metadata')
        name = entry.filename or f'file{format_file_id(i + 1)}{info.extension}'
        rows.append(CatalogRow(i, name, info, entry.uncomp_size, entry.block_size,
                              entry.offset, bool(entry.comp_flag), group, head[:16].hex(' '), error))
        if progress and (i % 100 == 0 or i + 1 == len(document.entries)):
            progress(f'Identifying {i + 1:,} / {len(document.entries):,}', (i + 1) * 100 / len(document.entries))
    # Red/Green SNDA stores sequence, sample body, then bank header in one group.
    # KOC2 uses header/body order. Both are matched by the explicit body length.
    from dataclasses import replace
    for i,row in enumerate(rows):
        if not (row.info.family=='binary' and not row.info.format or row.info.format=='embedded') or i+1>=len(rows):
            continue
        following=rows[i+1]
        if following.info.family=='soundbank' and following.info.format!='sequence' and following.group==row.group:
            if soundbank_body_size(decoded_entry(document,i+1)) == row.size:
                info=AssetType('.bd','soundbank','body','Sony sound-bank sample body')
                rows[i]=replace(row,info=info,name=document.entries[i].filename or f'file{format_file_id(i + 1)}.bd')
    return rows

