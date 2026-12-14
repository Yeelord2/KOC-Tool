"""Extra TYPE cells for the two KOC II menus. Added only when building with extra attires."""
from pathlib import Path

# File numbers, then original left/top, cell width, number centre and spare left/top.
# The edit screen crops 40 pixels out of each 48-pixel row. Its fifth row is SECRET.
SELECT = (1505, 160, 280, 160, 281, 340, 16)
EDIT = (1659, 0, 80, 128, 107, 144, 312)
STEP = 48

# Small antialiased numerals, 12 x 18, with five coverage levels. Both
# native typefaces have a two-to-three pixel stem and a white core.
DIGITS = """
..233333333. ..123344432. .23333333332 ..13344331..
..444444444. .14444444442 .44444444444 .2444444442.
..443333333. .34443212342 .33333333444 14442112441.
..442....... .4441....... ........1443 2441....1442
..442....... 2442........ ........2441 244......442
.1441....... 344......... ........443. 1442....2441
.14423321... 442.12332... .......1441. .3443223443.
.244444442.. 4433444443.. .......344.. ..34444443..
.1221234441. 44443113442. .......442.. ..34444443..
.......3443. 4441....344. ......2441.. 14432222441.
........444. 443......442 ......344... 3441....1443
........244. 443......442 ......441... 442......244
........344. 344......442 .....244.... 442......244
.......1443. 2441....1441 .....343.... 344......443
.31...14441. 14442112443. .....442.... 244211112442
.444444443.. .2444444441. ....1441.... .3444444443.
.13444432... ..13444431.. ....244..... ..24444442..
...111...... ....111..... ............ ....111.....
"""


def sheet(raw, layout):
    import numpy as np
    from koctool.codecs.koc_assets import parse_texture
    from koctool.codecs.tm2 import _psmt8_offsets
    file, left, top, width, centre, x, y = layout
    pictures = parse_texture(raw).pictures
    if len(pictures) != 1 or (pictures[0].width, pictures[0].height, pictures[0].bits_per_pixel) != (512, 512, 8):
        raise ValueError(f'Unexpected TYPE texture layout in file{file}.')
    offsets = _psmt8_offsets(512, 512).reshape(512, 512)
    data = bytearray(raw)
    indices = np.frombuffer(data, dtype=np.uint8, count=512*512, offset=256)
    pixels = indices[offsets]
    # The PS2 palette swaps index bits 3 and 4. Keep the original palette
    # intact even when the user has already translated the menu artwork.
    order = np.arange(256)
    palette = np.frombuffer(pictures[0].palette, dtype=np.uint8).reshape(256, 4)[
        (order & 0xe7) | ((order & 8) << 1) | ((order & 16) >> 1)].astype(np.int32)
    source = pixels[top:top+4*STEP, left:left+width].copy()
    used = np.unique(source)
    ink = palette[used]
    if not np.any((ink[:, :3].min(axis=1) >= 240) & (ink[:, 3] >= 120)):
        raise ValueError(f'Cannot locate white TYPE lettering in file{file}.')
    masks = np.array([[int(c) for c in row.replace(".", "0") if c != " "] for row in DIGITS.strip().splitlines()], dtype=np.int32)
    # SELECT's lettering ends on row 33, EDIT's on row 32. Erase the
    # original digit from row 16 in both, then place the new ink one row
    # lower only on SELECT. Moving the erase window would leave old ink.
    dest = offsets[y:y+4*STEP, x:x+width]
    occupied = np.any(palette[indices[dest], 3])
    previous = source.copy() if occupied and layout == SELECT else None
    cx = centre - left
    height = 19 if layout == SELECT else 18
    for i in range(4):
        # Retain each row's own glow. Interpolate the background under
        # the number from the untouched pixels just to either side.
        row = i*STEP + 16
        patch = source[row:row+height, cx-8:cx+8]
        bg = (palette[patch[:, :1]] * np.arange(15, -1, -1)[None, :, None] +
              palette[patch[:, -1:]] * np.arange(16)[None, :, None]) // 15
        coverage = masks[:, i*12:(i+1)*12, None]
        def quantize(mask):
            colours = bg[:len(mask)].copy()
            middle = colours[:, 2:14]
            middle[:] = (middle * (4-mask) + np.array([255,255,255,128]) * mask) // 4
            distance = ((colours[:, :, None, :] - ink) ** 2).sum(axis=3)
            return used[distance.argmin(axis=2)]

        if previous is not None:
            previous[row:row+18, cx-8:cx+8] = quantize(coverage)
        if layout == SELECT:
            coverage = np.pad(coverage, ((1, 0), (0, 0), (0, 0)))
        patch[:] = quantize(coverage)
    if np.array_equal(indices[dest], source):
        return raw
    # Upgrade only a byte-exact copy of our earlier badge bank.
    if occupied and (previous is None or not np.array_equal(indices[dest], previous)):
        raise ValueError(f'The extra TYPE badge area in file{file} contains custom artwork.')
    indices[dest] = source
    return bytes(data)


def build_sheets(session, replacements, iso, native):
    """Stage only for this build, preserving all other project replacements."""
    from koctool.archive.archive_injection import build_archive, parse_archive, prepare_replacement
    from koctool.archive.source_mapping import region
    from koctool.model.wrestler_audio import read_archive_entries
    key = '/DATA/KC2FIRE.000'
    edit = session.archive_edits.get(key)
    if edit:
        base, changes = edit.base, dict(edit.replacements)
    else:
        entry = next(e for e in iso.entries if e.path == key)
        file = replacements.get(key)
        if file is None:
            data = region(iso.path, entry.location * 2048, entry.size)
        else:
            data = file.to_bytes() if hasattr(file, 'to_bytes') else Path(file).read_bytes()
        base, changes = parse_archive(data, iso.game), {}
    # Keep the game's save registration and the mirrored roster native.
    changes[1999] = prepare_replacement(base, 1999, native, game_format=iso.game)
    layouts = SELECT, EDIT
    ids = [layout[0]-1 for layout in layouts]
    raws = read_archive_entries(session.current_iso_path, 'KC2FIRE.000', ids, session.archive_edits, replacements)
    for index, raw, layout in zip(ids, raws, layouts):
        updated = sheet(raw, layout)
        if updated != raw:
            changes[index] = prepare_replacement(base, index, updated, game_format=iso.game)
    return build_archive(base, changes, iso.game)
