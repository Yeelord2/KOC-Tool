"""Compile custom hair assignments into KOC II's native hair palette pass."""
import hashlib
import struct
from functools import lru_cache

from koctool.codecs.koc_assets import parse_texture
from koctool.model.ascii_font import Code

START, END = 0x109258, 0x109420
ORIGINAL = '2bfaa7bd279f38e7417d96a9810ee798e32e13aa71a543e67fcb6822e822fb12'
MAGIC = b'KPH1'
# Native 32-entry hair ramp in dark-to-light order, including the GS permutation.
SHADE_SLOTS = (31, 30, 29, 28, 27, 26, 25, 24, 15, 14, 13, 12, 11, 10, 9, 8,
               23, 22, 21, 20, 19, 18, 17, 16, 7, 6, 5, 4, 3, 2, 1, 0)


def texture(raw, mapping):
    """The 80 unused picture-header bytes fit 96 six-bit CLUT selectors and a preset."""
    pictures = parse_texture(raw).pictures
    by_picture = {n: (value, pairs) for n, value, pairs in mapping}
    if by_picture.keys() - set(range(len(pictures))):
        raise ValueError('A painted hair picture is missing from the head texture.')
    out = bytearray(raw)
    pos = 128
    for n, pic in enumerate(pictures):
        if n in by_picture:
            value, pairs = by_picture[n]
            if pic.bits_per_pixel != 8 or pic.picture_format in (2, 5):
                raise ValueError('Painted hair requires an indexed head picture.')
            packed = 0
            for slot, level in pairs:
                if not 160 <= slot < 256 or not 0 <= level < 32:
                    raise ValueError('A painted hair entry is outside the dedicated head palette.')
                packed |= (SHADE_SLOTS[level] + 1) << ((slot - 160) * 6)
            out[pos+48:pos+128] = MAGIC + packed.to_bytes(72, 'little') + struct.pack('<HH', value, 0)
        pos += struct.unpack_from('<I', raw, pos)[0]
    return bytes(out)


@lru_cache(maxsize=1)
def runtime():
    # Both the match loader and Edit Mode call this function with the character
    # handle and its selected hair transform. Reuse the game's HSV builder and
    # ordinary hair writer. Add the per-picture pass even on skin-linked heads.
    c = Code(START)
    saved = ('s0', 's1', 's2', 's3', 's4', 's5', 'ra')
    c.i(9, 'sp', 'sp', -64)
    for i, reg in enumerate(saved):
        c.i(63, reg, 'sp', i*8)
    c.jump(0x1066D8, True); c.move('s1', 'a1')
    c.i(35, 's0', 'v0', 0x2c)  # texture handle
    c.i(35, 's2', 'v0', 0x4c)  # original head flags
    c.i(11, 'v0', 's0', 256)  # texture manager has 256 handles
    c.branch('done', 'v0'); c.move('a0', 's0')
    c.jump(0x290898, True); c.nop()
    c.i(35, 's5', 'v0', 0)
    c.branch('done', 's5'); c.i(15, 'v0', 'zero', 0x3a)
    # An unset attire preset leaves the baked texture colours in place.
    c.i(13, 'v0', 'v0', 0x7e08)
    c.r(35, 'v1', 's1', 'v0'); c.i(11, 'v1', 'v1', 90 * 16)
    c.branch('done', 'v1'); c.i(15, 'a0', 'zero', 0x33)
    c.i(35, 'v0', 's1', 0); c.i(35, 'v1', 's1', 4)
    c.r(37, 't0', 'v0', 'v1')
    c.branch('base', 't0'); c.i(9, 'a0', 'a0', -0x6468)
    c.i(14, 'v0', 'v0', 30); c.i(14, 'v1', 'v1', 130); c.r(37, 't0', 'v0', 'v1')
    c.branch('base', 't0'); c.nop()
    c.i(9, 'a0', 'a0', 128)
    c.label('base')
    c.i(15, 'a1', 'zero', 0x7000); c.li('a2', 128); c.li('a3', 32)
    c.jump(0x108DC8, True); c.move('t0', 's1')
    c.move('s3', 'zero')
    c.label('next')
    c.i(37, 'v0', 's5', 6)
    c.branch('done', 's3', 'v0'); c.move('a0', 's5')
    c.jump(0x290038, True); c.move('a1', 's3')
    c.move('s4', 'v0')
    c.i(36, 'v0', 's4', 16); c.li('v1', 2)
    c.branch('advance', 'v0', 'v1'); c.li('a3', 128)
    c.i(12, 'v0', 's2', 4)
    c.branch('check_paint', 'v0', ne=True); c.i(12, 'v0', 's2', 2)
    c.branch('native', 'v0'); c.i(36, 'v0', 's4', 16)
    c.li('v1', 5); c.branch('native', 'v0', 'v1'); c.nop()
    c.li('a3', 192)
    c.label('native')
    c.move('a0', 's0'); c.move('a1', 's3')
    c.i(15, 'a2', 'zero', 0x7000); c.i(13, 'a2', 'a2', 0x200)
    c.jump(0x108F20, True); c.li('t0', 32)
    c.label('check_paint')
    c.i(37, 'v0', 's4', 12); c.li('v1', 128)
    c.branch('advance', 'v0', 'v1', ne=True); c.nop()
    magic = int.from_bytes(MAGIC, 'little')
    c.i(15, 'v1', 'zero', magic >> 16); c.i(13, 'v1', 'v1', magic)
    c.i(35, 'v0', 's4', 48)
    c.branch('advance', 'v0', 'v1', ne=True); c.nop()
    c.jump(0x290718, True); c.move('a0', 's4')  # native CLUT pointer
    c.i(9, 'a0', 'v0', 160*4)
    c.i(9, 'a1', 's4', 52); c.i(9, 'a2', 's4', 124)
    c.i(15, 'a3', 'zero', 0x7000); c.i(13, 'a3', 'a3', 0x1fc)
    c.label('group')
    c.i(34, 't0', 'a1', 3); c.i(38, 't0', 'a1', 0)  # unaligned little-endian load
    c.li('t1', 4)
    c.label('slot')
    c.i(12, 'v0', 't0', 63); c.branch('skip', 'v0'); c.shift('v0', 'v0', 2)
    c.r(33, 'v0', 'v0', 'a3')
    for component in range(3):
        c.i(36, 'v1', 'v0', component); c.i(40, 'v1', 'a0', component)
    c.label('skip')
    c.shift('t0', 't0', 6, right=True); c.i(9, 't1', 't1', -1)
    c.branch('slot', 't1', ne=True); c.i(9, 'a0', 'a0', 4)
    c.i(9, 'a1', 'a1', 3); c.branch('group', 'a1', 'a2', ne=True); c.nop()
    c.label('advance')
    c.branch('next'); c.i(9, 's3', 's3', 1)
    c.label('done')
    for i, reg in enumerate(saved):
        c.i(55, reg, 'sp', i*8)
    c.ret(); c.i(9, 'sp', 'sp', 64)
    result = c.finish()
    if len(result) > END-START:
        raise ValueError(f'Hair palette routine exceeds its original function by {len(result)-(END-START)} bytes.')
    return result.ljust(END-START, b'\0')


def embedded_mapping(raw):
    if not raw.startswith(b'TIM2') or len(raw) < 128:
        return ()
    mapping = []
    pos = 128
    for n in range(struct.unpack_from('<H', raw, 6)[0]):
        if pos + 128 > len(raw):
            return ()
        if raw[pos+48:pos+52] == MAGIC:
            value = struct.unpack_from('<H', raw, pos+124)[0]
            packed = int.from_bytes(raw[pos+52:pos+124], 'little')
            pairs = []
            for slot in range(160, 256):
                encoded = packed & 63
                if encoded:
                    pairs.append((slot, SHADE_SLOTS.index(encoded-1)))
                packed >>= 6
            mapping.append((n, value, tuple(pairs)))
        pos += struct.unpack_from('<I', raw, pos)[0]
    return tuple(mapping)


def prepare_build(app, replacements):
    serial = 'SLPM_656.02'
    key = '/DATA/KC2FIRE.001'
    edit = app.archive_edits.get(key)
    if app.iso_reader.get_game_name() != serial or edit is None:
        return replacements
    painted = [(i, r) for i, r in edit.replacements.items() if r.painted_hair]
    if not painted:
        return replacements
    from dataclasses import replace
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import project_executable
    from koctool.projects.file_replacement import FileReplacement
    from koctool.viewers.ArchivePreview import preview_payload

    with IsoImage(app.current_iso_path) as iso:
        exe = project_executable(iso, replacements)
    if exe is None:
        raise ValueError('Could not read the KOC II executable for painted hair.')
    offset = START - 0xff000
    code = runtime()
    original = exe[offset:offset+len(code)]
    if original != code and hashlib.sha256(original).hexdigest() != ORIGINAL:
        raise ValueError('The KOC II hair palette routine has already been modified by another patch.')
    changes = dict(edit.replacements)
    for index, change in painted:
        raw = change.asset_data
        if raw is None:
            raw = preview_payload(change.data, len(change.data), change.uncomp_size, bool(change.comp_flag))
        compiled = texture(raw, change.painted_hair)
        if compiled != raw:
            replacement = prepare_replacement(edit.base, index, compiled,
                                              'Compress' if change.comp_flag else 'Store uncompressed',
                                              game_format=edit.game)
            changes[index] = replace(change, data=replacement.data, uncomp_size=replacement.uncomp_size,
                                     comp_flag=replacement.comp_flag, copy_from=None, asset_data=compiled)
    result = dict(replacements)
    if any(changes[i] is not r for i, r in painted):
        result[key] = build_archive(edit.base, changes, edit.game)
    if original != code:
        result['/' + serial] = FileReplacement(exe[:offset] + code + exe[offset+len(code):])
    return result
