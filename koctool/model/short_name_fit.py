"""Keep KOC II's Select Wrestler short names inside their roster rows."""

import struct

from koctool.model import ascii_font

SERIAL = 'SLPM_656.02'
MAX_CHARACTERS = 14
ROW_WIDTH = 128
ATLAS_WIDTH = 256


def validate_short_name(value, exe, *, fullwidth):
    if len(value) > MAX_CHARACTERS:
        raise ValueError(f'Short Name allows up to {MAX_CHARACTERS} characters.')
    if fullwidth:
        from koctool.model.edit_text import game_name
        value = game_name(value)
    # The game stores 14 Shift-JIS bytes plus a terminator.
    try:
        stored_size = len(value.encode('cp932'))
    except UnicodeEncodeError as exc:
        raise ValueError('Short Name contains a character unavailable in Shift-JIS.') from exc
    if stored_size > MAX_CHARACTERS:
        raise ValueError('Short Name allows 14 bytes. A full-width character takes two bytes.')
    if ascii_font.installed(exe, SERIAL):
        width, spacing, native_space = ascii_font.font_settings(exe, SERIAL)
        advance = max(width, width + spacing, 16)
        required = sum(8 if char == ' ' and native_space else
                       advance if char.isascii() else 32 for char in value)
        if required >= ATLAS_WIDTH:
            raise ValueError('Short Name is too wide at the current letter spacing. Use fewer characters.')


def word(value):
    return struct.pack('<I', value)


def jump(address, *, link=False):
    return word((0x0C000000 if link else 0x08000000) | (address >> 2))


def patches():
    # The ASCII prefix and whole-width helpers leave unreachable padding
    # here. It is used only in the output executable and checked against the
    # exact ASCII patch before installing.
    setup, measure, draw = 0x10D0C0, 0x10D190, 0x10D1C0
    code = ascii_font.Code(setup)
    code.i(9, 'sp', 'sp', -16)
    code.i(63, 'ra', 'sp', 8)
    code.i(63, 'a0', 'sp', 0)
    code.i(15, 'a1', 'zero', 0x10)
    code.i(13, 'a1', 'a1', 0xD128)  # "%s", without the original trailing newline.
    code.jump(0x1982B8, link=True)
    code.i(40, 'zero', 'a0', 0x2E)  # Disable wrapping for this atlas.
    code.i(55, 'a0', 'sp', 0)
    # Read the actual pen position, which includes the current letter spacing.
    code.i(37, 'v0', 'a0', 0x28)
    code.i(37, 'v1', 'a0', 0x2A)
    code.i(9, 'v1', 'v1', 32)
    code.i(41, 'zero', 'a0', 0x28)
    code.i(41, 'v1', 'a0', 0x2A)
    code.i(55, 'ra', 'sp', 8)
    code.ret()
    code.i(9, 'sp', 'sp', 16)
    setup_bytes = code.finish().ljust(0x10D128 - setup, b'\0') + b'%s\0\0'

    measured = ascii_font.Code(measure)
    measured.i(35, 'v1', 'gp', -0x5EA0)
    measured.shift('t0', 's0', 1)
    measured.r(0x21, 't0', 't0', 'v1')
    # Leave room for the last glyph's ink with negative tracking.
    measured.i(9, 'v1', 'v0', 2)
    measured.i(41, 'v1', 't0', 0xB0)
    measured.i(11, 'v1', 'v0', ROW_WIDTH)
    measured.li('t0', ROW_WIDTH)
    measured.r(0x0A, 'v0', 't0', 'v1')
    measured.emit(0x44820000)  # mtc1 v0, f0
    measured.jump(0x12709C)
    measured.emit(0x46800020)  # cvt.s.w f0, f0

    sprite = ascii_font.Code(draw)
    sprite.i(35, 't4', 'gp', -0x5EA0)
    # s4 is the one-based row index at this call.
    sprite.shift('t5', 's4', 1)
    sprite.r(0x21, 't4', 't4', 't5')
    sprite.i(37, 't4', 't4', 0xAE)
    sprite.i(11, 't5', 't4', ROW_WIDTH + 1)
    sprite.branch('render', 't5', ne=True)
    sprite.li('t3', ROW_WIDTH)
    sprite.i(11, 't5', 't4', ATLAS_WIDTH)
    sprite.li('t3', ATLAS_WIDTH)
    sprite.r(0x0B, 't3', 't4', 't5')
    sprite.label('render')
    sprite.jump(0x199170)
    sprite.nop()

    return {
        # Reserve seven additional halfwords for original row widths.
        0x12764C: (word(0x240400B0), word(0x240400C0)),
        0x12767C: (word(0x240600B0), word(0x240600C0)),
        0x127868: (word(0x24050080), word(0x24050000 | ATLAS_WIDTH)),
        0x127078: (jump(0x1982B8, link=True), jump(setup, link=True)),
        0x127094: (struct.pack('<2I', 0x44820000, 0x46800020),
                   jump(measure) + word(0)),
        0x127FB0: (word(0x84520036), word(0x24120080)),
        0x12801C: (jump(0x199170, link=True), jump(draw, link=True)),
        setup: (bytes(len(setup_bytes)), setup_bytes),
        measure: (bytes(len(measured.finish())), measured.finish()),
        draw: (bytes(len(sprite.finish())), sprite.finish()),
    }


def without_fit(exe):
    """Restore the original bytes while the font editor regenerates its helpers."""
    replacements = patches()
    if all(exe[a - 0xFF000:a - 0xFF000 + len(new)] == new for a, (_, new) in replacements.items()):
        out = bytearray(exe)
        for address, (old, _) in replacements.items():
            offset = address - 0xFF000
            out[offset:offset + len(old)] = old
        return bytes(out)
    return exe


def patch_executable(exe):
    if not ascii_font.installed(exe, SERIAL) or without_fit(exe) != exe:
        return exe
    replacements = patches()
    settings = ascii_font.font_settings(exe, SERIAL)
    for address, payload in ascii_font._blocks(exe, SERIAL, *settings).items():
        offset = address - 0xFF000
        if exe[offset:offset + len(payload)] != payload:
            raise ValueError('Unrecognized ASCII font routine. Short Name fit could not be installed.')
    out = bytearray(exe)
    for address, (old, new) in replacements.items():
        offset = address - 0xFF000
        if exe[offset:offset + len(old)] != old:
            raise ValueError(f'Unrecognized roster name routine at {address:08X}. Short Name fit could not be installed.')
        out[offset:offset + len(new)] = new
    return bytes(out)


def prepare_build(app, replacements):
    if app.iso_reader.get_game_name() != SERIAL:
        return replacements
    from pathlib import Path
    from koctool.iso.inventory_reader import IsoImage
    from koctool.projects.file_replacement import FileReplacement
    key = '/' + SERIAL
    previous = replacements.get(key)
    if isinstance(previous, FileReplacement):
        executable = previous.to_bytes()
    elif previous is not None:
        executable = Path(previous).read_bytes()
    else:
        with IsoImage(app.current_iso_path) as iso:
            executable = iso.read_entry(next(entry for entry in iso.entries if entry.path == key))
    patched = patch_executable(executable)
    if patched != executable:
        replacements[key] = FileReplacement(patched)
    return replacements
