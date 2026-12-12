"""Red / Green: 返しスタイル as a caption picture of its own (the user, 2026-10-22: "Make the 返しスタイル caption
editable too").

The game has no picture of it: EDIT SKILL's screen layout (Green KOC2DATA entry 212, Red KOC1DATA 217, the same
bytes) draws its row as node 15, the one 4-sprite row: 返し's cell (112,400)-(144,424) of the Skill Edit sheet, then
the スタイル of ファイトスタイル's cell (124,376)-(180,400), each a shadow sprite (+0.1, +0.1) and the main one. Rows
are drawn from coarse 24-texel cells, 10 texels a screen unit (176-byte sprites from 32 + 160 × nodes; each vertex
32 bytes, x y at +0, u v at +16, corners TL TR BL BR). Nothing in the executable addresses these sprites.

Given a picture of its own, the row draws one cell instead: 返し's two sprites point at CELL, a 104 × 16 cell of the
same sheet that no edit-sheet layout samples and that is empty in both its copies (Green 88 / 135, Red 120 / 154),
placed on the pieces' rows (y -11.6..-10.0, centred on the row); スタイル's two get no area. With the game's own
composite in CELL the row draws pixel for pixel as before. The layout is patched only while CELL holds a picture
(written in Edit Mode); CELL the disc's (empty) again, the layout is the disc's.
"""
import struct

LAYOUTS = {'SLPM_652.06': 212, 'SLPM_651.76': 217}  # (0-based archive entries)
CELL = (408, 448, 512, 464)
SPRITES = (34, 35, 36, 37)          # node 15: 返し shadow, 返し main, スタイル shadow, スタイル main
SHADOW = (-25.1, -11.5, -14.7, -9.9)
MAIN = (-25.2, -11.6, -14.8, -10.0)
SHEET = 512
# The pieces as the row draws them (their cells' rows +4..+20): 返し, then the スタイル of ファイトスタイル
PIECES = ((112, 404, 144, 420), (124, 380, 180, 396))
INSET = 8                           # the composite's left in CELL (centred: 8 + 88 + 8)


def _offsets(layout):
    _, _, nodes = struct.unpack_from('<3I', layout, 0)
    base = 32 + 160 * nodes
    offsets = [base + 176 * n for n in SPRITES]
    if offsets[-1] + 176 > len(layout):
        raise ValueError('The EDIT SKILL layout is not the game\'s own.')
    return offsets


def is_patched(layout):
    """Whether the layout draws 返しスタイル from CELL."""
    try:
        at = _offsets(layout)[1]
    except (ValueError, struct.error):
        return False
    u, v = struct.unpack_from('<2f', layout, at + 16)
    return abs(u * SHEET - CELL[0]) < 0.5 and abs(v * SHEET - CELL[1]) < 0.5


def patched(layout):
    """``layout`` drawing 返しスタイル as one picture from CELL."""
    out = bytearray(layout)
    offsets = _offsets(layout)
    u0, v0, u1, v1 = (c / SHEET for c in CELL)
    for at, (left, top, right, bottom) in ((offsets[0], SHADOW), (offsets[1], MAIN)):
        for k, (x, y, u, v) in enumerate(((left, top, u0, v0), (right, top, u1, v0), (left, bottom, u0, v1),
                                          (right, bottom, u1, v1))):
            struct.pack_into('<2f', out, at + 32 * k, x, y)
            struct.pack_into('<2f', out, at + 32 * k + 16, u, v)
    for at in offsets[2:]:              # (スタイル's pair: no area, nothing drawn)
        x, y = struct.unpack_from('<2f', out, at)
        for k in range(4):
            struct.pack_into('<2f', out, at + 32 * k, x, y)
    return bytes(out)


def stage_layout(text, serial, written, edits, files, editor='Edit Mode Parts'):
    """Add the EDIT SKILL layout to a staging result (``edits`` / ``files``, as referee_art.stage's): drawing
    返しスタイル from CELL when ``written`` (CELL holds a picture of its own), else the layout as it was before it
    did (the disc's)."""
    from dataclasses import replace as updated
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.archive.file_types import decoded_entry
    from koctool.projects.project_replacements import ArchiveEdit
    entry = LAYOUTS[serial]
    disc = bytes(decoded_entry(text.original_document, entry))
    current = bytes(text.read(entry + 1))
    if written:
        wanted = current if is_patched(current) else patched(current)
    else:
        wanted = disc if current == patched(disc) else current
    if wanted == current:
        return edits, files
    changes = dict(edits[text.iso_key].replacements) if text.iso_key in edits else dict(text.replacements)
    if wanted == disc:
        changes.pop(entry, None)            # (the disc's own entry again)
    else:
        item = prepare_replacement(text.document, entry, wanted, 'Match original', editor, text.game)
        if entry in changes:
            item = updated(changes[entry], data=item.data, uncomp_size=item.uncomp_size, comp_flag=item.comp_flag,
                           asset_data=item.asset_data, path=item.path)
        changes[entry] = item
    edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
    files[text.iso_key] = build_archive(text.document, changes, text.game)
    return edits, files


def composite(sheet):
    """CELL's band (RGBA, 104 × 16) holding what the row draws from the pieces of ``sheet`` (a PIL picture of the
    Skill Edit sheet): 返し, then ファイトスタイル's スタイル, as the game puts them side by side."""
    sheet = sheet.convert('RGBA')
    band = sheet.crop(CELL)             # (the cell's own empty texels round it)
    x = INSET
    for box in PIECES:
        piece = sheet.crop(box)
        band.paste(piece, (x, 0))
        x += piece.width
    return band
