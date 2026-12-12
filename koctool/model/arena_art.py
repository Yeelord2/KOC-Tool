"""The ring designs' and the venues' pictures on KOC II's settings screens: each one's name and its menu
picture, cut out of the screens' textures exactly as the game draws them, and replaced there. The pictures are
read, fitted and stored by the referees' machinery (model.referee_art: the same screens, the same kind of
sheets); a menu picture is what that module calls a portrait.

KOC II (KC2FIRE.000; the settings screen is EE 001B9760; entries are 0-based):
  ring designs (option 14, 27 choices)
    menu picture  entries 0B62 and 0B63, sixteen 128 x 128 cells each, four per row: ring ``n`` is cell
                  ``n % 16`` of sheet ``n // 16`` (001BAA08 picks the sheet and the cell), drawn inset by one
                  texel like a referee's portrait: (u + 1, v + 1) to (u + 127, v + 127) (001BAC44).
    name          entry 0B5E, text line ``n`` (001B93A0: sheet 8, line = the choice): lines are 256 x 28,
                  eighteen to a column, so rings 0-17 are the left column and 18-26 the top of the right one
                  (the nine lines under them are the fan types).
  venues (option 16, 12 choices: the game's nine halls, Spike Dome in two dressings and Nippon Butokan in
  three, ``match_rules_native.VENUE_OPTIONS``)
    menu picture  entry 0B5B, 128 x 80 cells, four per row: choice ``n`` is cell ``n``, inset by one texel:
                  (u + 1, v + 1) to (u + 127, v + 79) (001BA8D8: the screen shows the choice between its two
                  neighbours).
    name          entry 0B5F, text line ``n`` (001B93D0: sheet 9, line = the choice): the top twelve lines of
                  the left column (the four under them are the ring announcers; the right column is the
                  referees and the commentators).
The two rings the game hides (Pancrase 000D, WAR 0010) have an empty cell and an empty line. The main menu's
Configuration reads byte-identical copies of the textures (05E9, 05EA, 05ED; 05E6, 05EE):
``referee_art.stage`` writes both.

The names as text are in the executable: the rule-file parser compares an option's value with them one by one
(rings EE 001B4A3C-001B4CC0, venues 001B4DA4-001B4E80, in the game's order). ``ring_names`` and
``venue_names`` read them there.
"""
from koctool.model.referee_art import Art, Crop, sheet_image

KOC2 = 'SLPM_656.02'
RINGS, VENUES = 27, 12
PICTURES, NAMES = 0x0B62, 0x0B5E
VENUE_PICTURES, VENUE_NAMES = 0x0B5B, 0x0B5F
CELL, SHEET = 128, 16           # a ring's menu picture cell; cells per sheet (four per row)
VENUE_CELL = (128, 80)          # a venue's
LINE, COLUMN = (256, 28), 18    # a name line; lines per column
NAME_CODE = (0x1B4A30, 0x1B4CD0)        # where the parser names the rings (lui / addiu a1 before each strcmp)
VENUE_CODE = (0x1B4D98, 0x1B4E84)       # ... and the venues


def _line(entry, n):
    return Crop(entry, (LINE[0] * (n // COLUMN), LINE[1] * (n % COLUMN),
                        LINE[0] * (n // COLUMN + 1), LINE[1] * (n % COLUMN + 1)))


def crops(profile, venues=False, ring_count=RINGS):
    """(archive, menu-picture crops, name crops) per ring (or per venue choice) of the game ``profile``;
    None if unknown (Red's and Green's venues: not read yet)."""
    if profile in LEGACY_RINGS:
        if venues:
            return None
        archive, pictures, names, cells, lines = LEGACY_RINGS[profile]
        return archive, tuple(Crop(pictures, box) for box in cells), tuple(Crop(entry, box) for entry, box in lines)
    if profile != KOC2:
        return None
    pictures = []
    if venues:
        wide, high = VENUE_CELL
        for n in range(VENUES):
            x, y = wide * (n % 4), high * (n // 4)
            pictures.append(Crop(VENUE_PICTURES, (x + 1, y + 1, x + wide - 1, y + high - 1)))
        return 'KC2FIRE.000', tuple(pictures), tuple(_line(VENUE_NAMES, n) for n in range(VENUES))
    for n in range(ring_count):
        x, y = CELL * (n % SHEET % 4), CELL * (n % SHEET // 4)
        pictures.append(Crop(PICTURES + n // SHEET, (x + 1, y + 1, x + CELL - 1, y + CELL - 1)))
    return 'KC2FIRE.000', tuple(pictures), tuple(_line(NAMES, n) if n < RINGS else _line(PICTURES + 1, n + 5) for n in range(ring_count))


# Red and Green: what their settings screens' textures hold, for pictures brought from them (the Arenas page's
# pickers). Measured on the two discs, whose textures are alike here: the names are lines of 24 rows in
# columns of 128 (the venues' in the first column, the rings' in the second), the ring pictures cells of 96,
# five to a row (the mat from above over the apron, ``arena_picture``). Which ring or venue the game shows
# with which line or cell is not read from its code yet: they are offered as the texture has them, the names
# under their own words (read off the texture).
RED, GREEN = 'SLPM_651.76', 'SLPM_652.06'
LEGACY = {RED: ('KOC1DATA.BIN', 0x72, 0x74, 15), GREEN: ('KOC2DATA.BIN', 0x52, 0x54, 16)}
LEGACY_LINE, LEGACY_CELL = (128, 24), 96
LEGACY_RING_NAMES = ('新日本', '全日本', 'BLADE', 'ノア', 'ZERO-ONE', '真撃', 'パンクラス', 'グルーサム用', 'デスマッチ用')
LEGACY_VENUE_NAMES = ('スパイクドーム', '大江戸国技館', '遊楽園ホール', '日本武闘館', '臨海コロシアム', 'メイファ有明',
                      '千駄ヶ谷体育館', '海外', '川島球場', '地方会場')

# Which ring choice the settings screens show with which name and picture (2026-10-18, read from the screens'
# layouts, Green entry 199 and Red 205, as model.referee_art reads them): ring choice ``n`` is the layout's
# value 134 + n (Green) / 131 + n (Red), a node of three sprites: the name's shadow and the name (the same box
# of the name sheet, 82 / 114) and the menu picture (a 96 x 96 cell of 84 / 116). The three New Japan designs
# show one name line (新日本); the plain ring's name, 無地, is a 40 x 24 box in the corner of the screen's main
# text sheet (81 / 113). Red has no value for its eleventh ring (UFO - Legend, which the tool can make
# available): no name or picture of it is shown. (Checked: each box shows the name and the picture of its ring;
# no other entry of either archive holds a copy of these sheets.)
_LINES = ((None, (472, 489, 512, 513)), (1, (128, 0, 256, 24)), (1, (128, 0, 256, 24)), (1, (128, 0, 256, 24)),
          (1, (128, 24, 256, 48)), (1, (128, 144, 256, 168)), (1, (128, 48, 256, 72)), (1, (128, 72, 256, 96)),
          (1, (128, 96, 256, 120)), (1, (128, 120, 256, 144)), (1, (384, 24, 512, 48)))
_CELLS = ((0, 192, 96, 288), (0, 0, 96, 96), (96, 0, 192, 96), (192, 0, 288, 96), (288, 0, 384, 96),
          (288, 96, 384, 192), (384, 0, 480, 96), (0, 96, 96, 192), (96, 96, 192, 192), (192, 96, 288, 192),
          (0, 288, 96, 384))
LEGACY_RING_WORDS = ('無地', '新日本', '新日本', '新日本', '全日本', 'パンクラス', 'BLADE', 'ノア', 'ZERO-ONE', '真撃', 'UFO')


def _legacy_rings(archive, text, names, pictures, count):
    lines = tuple((text if sheet is None else names, box) for sheet, box in _LINES[:count])
    return archive, pictures, names, _CELLS[:count], lines


# profile -> (archive, picture sheet, name sheet, picture cells, (sheet, box) name lines), one per ring shown
LEGACY_RINGS = {GREEN: _legacy_rings('KOC2DATA.BIN', 81, 0x52, 0x54, 11),
                RED: _legacy_rings('KOC1DATA.BIN', 113, 0x72, 0x74, 10)}


def source_crops(profile, venues=False):
    """(archive, menu-picture crops, name crops, the names as text or None) a game offers as pictures to
    bring from: KOC II's as ``crops`` (one per ring or venue choice), Red's and Green's as their textures
    hold them. None for an unknown game."""
    if profile == KOC2:
        return (*crops(profile, venues), None)
    if profile not in LEGACY:
        return None
    archive, names, pictures, cells = LEGACY[profile]
    wide, high = LEGACY_LINE
    words = LEGACY_VENUE_NAMES if venues else LEGACY_RING_NAMES
    column = 0 if venues else 1
    lines = tuple(Crop(names, (wide * column, high * n, wide * column + wide, high * n + high)) for n in range(len(words)))
    side = LEGACY_CELL
    cut = () if venues else tuple(Crop(pictures, (side * (n % 5), side * (n // 5), side * (n % 5) + side, side * (n // 5) + side))
                                  for n in range(cells))
    return archive, cut, lines, words


def read_source_art(text, profile, venues=False):
    """(``referee_art.Art``, the names as text or None) of what a disc's text archive offers as pictures to
    bring from (``source_crops``); None for a game without them."""
    if profile == KOC2:
        art = read_art(text, profile, venues)
        return (art, None) if art is not None else None
    spec = source_crops(profile, venues)
    if spec is None or text.archive != spec[0]:
        return None
    return _art(text, spec[:3]), spec[3]


def read_art(text, profile, venues=False):
    """The ring pictures (or the venues') of an open text archive (``EditText``: the project's entries and
    the disc's) as a ``referee_art.Art`` ('portrait': the menu picture, 'name': the name), one per ring (per
    venue choice); None for a game without them."""
    from koctool.model.arena_additions import entries
    count = RINGS + len(entries(text.executable)) if profile == KOC2 and not venues else RINGS
    spec = crops(profile, venues, count)
    if spec is None or text.archive != spec[0]:
        return None
    return _art(text, spec)


def _art(text, spec):
    from koctool.archive.file_types import decoded_entry
    archive, pictures, names = spec
    sheets, originals, images, original_images = {}, {}, {}, {}
    for entry in sorted({crop.entry for crop in (*pictures, *names)}):
        sheets[entry] = bytes(text.read(entry + 1))
        try:
            originals[entry] = bytes(decoded_entry(text.original_document, entry))
        except Exception:
            originals[entry] = sheets[entry]
        for payloads, shown in ((sheets, images), (originals, original_images)):
            if payloads is originals and originals[entry] == sheets[entry]:
                shown[entry] = images[entry]
                continue
            try:
                shown[entry] = sheet_image(payloads[entry])
            except Exception:                   # a replaced entry that is no longer a picture
                shown[entry] = None
    art = Art(archive, pictures, names, sheets, originals, images, original_images, pictures)
    art.disc = lambda entry: sheet_image(bytes(decoded_entry(text.original_document, entry)))
    return art


def _spacing(glyphs, art, names, lift):
    """(steps between neighbouring characters, first columns) of the game's own drawings of the characters
    of ``names`` found on their name lines, the drawings set ``lift`` rows higher than the referees'."""
    import numpy as np
    from koctool.model.referee_art import _white
    steps, starts = [], []
    for n, name in enumerate(names):
        picture = art.picture('name', n, original=True)
        if picture is None:
            continue
        line = _white(picture)
        found = []
        for char in name:
            cell = glyphs.cell(char)
            if cell is None:
                found.append(None)
                continue
            lifted = np.zeros_like(cell)
            lifted[:cell.shape[0] - lift] = cell[lift:]
            width = cell.shape[1]
            errors = [float(np.abs(line[:, x:x + width] - lifted).sum()) for x in range(line.shape[1] - width)]
            x = int(np.argmin(errors))
            # the game's own drawing, all but exactly: else this line says something else
            found.append(x + glyphs.MARGIN if errors[x] < 0.08 * max(float(lifted.sum()), 1.0) else None)
        if found and found[0] is not None:
            starts.append(found[0])
        steps += [b - a for a, b in zip(found, found[1:]) if a is not None and b is not None and 0 < b - a < 2 * glyphs.pitch]
    return steps, starts


def name_style(style, art, names, lifts=(1,), narrow=False):
    """How the game writes its ring names (or its venues'), from how it writes its referees' (``style``:
    ``referee_art.name_style`` of the referee names, with the game's own drawings of characters): the same
    lettering on the same 256 x 28 lines; the ring names are set one row higher and wider apart. How far
    apart, and where a name starts, is measured on the names themselves: the game's drawing of each
    character is found on its line (``names``: the names as text; a name whose picture says something else
    finds nothing and does not count). ``lifts``: the rows higher to try; the one that finds most is the
    game's (the first when the lines cannot be measured). ``narrow``: half-width characters keep their own
    width (the venue names' brackets)."""
    import copy
    from dataclasses import replace
    import numpy as np
    glyphs = style.glyphs
    if glyphs is None or art is None:
        return replace(style, lift=lifts[0], narrow=narrow)
    lift, steps, starts = max(((lift, *_spacing(glyphs, art, names, lift)) for lift in lifts),
                              key=lambda found: len(found[1]))
    if len(steps) < 8 or len(starts) < 4:
        return replace(style, lift=lifts[0], narrow=narrow)
    spaced = copy.copy(glyphs)
    spaced.pitch, spaced.left = int(round(float(np.median(steps)))), int(round(float(np.median(starts))))
    return replace(style, lift=lift, glyphs=spaced, narrow=narrow)


def ring_names(executable):
    """The game's own names of KOC II's ring designs, in ring order, as its rule files write them; None where
    the parser is not the game's own (a patched executable)."""
    from koctool.model.arena_additions import entries, RING_WORDS, _at
    extra = entries(executable)
    if extra:
        names = tuple(_at(executable, p, 64).split(b"\0")[0].decode("cp932") for p in RING_WORDS)
        return names + tuple(r.name for r in extra)
    return _parser_names(executable, NAME_CODE, RINGS)


# The rule files' words are not always what the settings screens show: the name pictures (entry 0B5E) of four
# rings say something else (read off the texture; the user asked "EWE or EWF?" when the list said ＥＷＥ beside
# a picture saying EWF, 2026-10-13). The game shows the pictures, so the lists show their names.
SHOWN = {'新日本4': '新日本（ＶＴ）', 'Ｕ－ＳＴＹＬＥ': 'Ｕ－ＦＩＬＥ', 'ＥＷＥ': 'ＥＷＦ', '平成維新軍': '平成維震軍'}


def shown_ring_names(executable):
    """KOC II's ring designs as the settings screens name them (``ring_names`` with the four names whose
    pictures say something else, ``SHOWN``); None as ``ring_names``."""
    names = ring_names(executable)
    return tuple(SHOWN.get(name, name) for name in names) if names else None


def venue_names(executable):
    """The game's own names of KOC II's twelve venue choices, in the game's order; None as ``ring_names``."""
    return _parser_names(executable, VENUE_CODE, VENUES)


def _parser_names(executable, code, count):
    import struct
    from koctool.model.edit_text_catalogue import executable_offset
    names, high = [], None
    try:
        for address in range(*code, 4):
            word = struct.unpack_from('<I', executable, executable_offset(executable, address, 4))[0]
            if word >> 16 == 0x3C05:                                # lui a1
                high = (word & 0xFFFF) << 16
            elif word >> 16 == 0x24A5 and high is not None:         # addiu a1, a1
                target = high + (word & 0xFFFF) - (0x10000 if word & 0x8000 else 0)
                start = executable_offset(executable, target, 1)
                names.append(executable[start:executable.index(b'\0', start)].decode('cp932'))
                high = None
    except (ValueError, UnicodeDecodeError, struct.error):
        return None
    return tuple(names) if len(names) == count and all(names) else None
