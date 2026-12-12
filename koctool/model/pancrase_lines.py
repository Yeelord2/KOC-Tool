"""KOC II: the names of the Pancrase fan type and rule style on the Configuration screen (the user, 2026-10-18:
"Ensure the enable Pancrase fan type and rule type texts are created within the texture file when enabled",
with a PCSX2 picture of the fan list showing an empty line between ＷＪファン and Ｕ－ＦＩＬＥファン).

The screen draws each choice's name from a line of a settings texture, 256 x 28, eighteen to a column (as the
ring names, ``arena_art``): the fan types are the second column of 0B5E, lines 9-17 (新日本ファン ... プロレス
ファン), the rule styles the second column of 0B5D, lines 0-7 (プロレスルール ... フリー). The disc leaves the
Pancrase ones empty (fan type 5: line 14; rule style 2: line 2, where the screen's help still says
パンクラス公式のハイブリッドなバーリトゥードルール). ``restore_pancrase`` makes them choices; with this, their
lines say パンクラスファン and パンクラスルール: the rule style's the game's own drawing of it, from the other
screen's list that has it (``COPIED``); the fan type's written as the game writes the lines round it (its own
drawings of the characters, ``referee_art.name_glyphs``, set as on those lines: ``arena_art.name_style``), in both
copies of the texture (the main menu's Configuration reads 05EC / 05ED, ``stored_copies``). Turned off, the line is the
disc's again (the whole texture its bytes when nothing else of it was changed).
"""
from types import SimpleNamespace

PROFILE = 'SLPM_656.02'
LINE = (256, 28)
ROWS = 18
LINES = {
    'pancrase_fans': (0x0B5E, 14, 'パンクラスファン',
                      ((9, '新日本ファン'), (10, 'ノアファン'), (11, '全日本ファン'), (12, 'ゼロワンファン'),
                       (13, 'ＷＪファン'), (15, 'Ｕ－ＦＩＬＥファン'), (16, '総合格闘技ファン'), (17, 'プロレスファン'))),
    'pancrase_rules': (0x0B5D, 2, 'パンクラスルール',
                       ((0, 'プロレスルール'), (1, 'バーリトゥードルール'), (4, 'Ｕルール'), (5, 'アメリカンルール'),
                        (6, '無我ルール'), (7, 'フリー'))),
}


OWN_GLYPHS = ('pancrase_fans',)    # the lines lettered as the names (``referee_art.name_glyphs``): the fans'


def box(row, column=1):
    """A line of a settings texture (left, top, right, bottom)."""
    return (LINE[0] * column, LINE[1] * row, LINE[0] * (column + 1), LINE[1] * (row + 1))


CELLS = tuple(box(row, column) for column in (0, 1) for row in range(ROWS))


def lettered(read, key):
    """The line of option ``key`` with its name written (PIL RGBA, 256 x 28). ``read``: entry (0-based) ->
    the disc's texture as a picture."""
    from koctool.model import arena_art, referee_art
    entry, _, text, samples = LINES[key]
    sheet = read(entry)
    seen = [(words, sheet.crop(box(row))) for row, words in samples]
    if key in COPIED:
        found = copied(read, key)
        if found is not None:
            return found
    if key not in OWN_GLYPHS:
        # The rule lines are a narrower lettering than the names' (the same height and weight, each character
        # a few columns narrower): the game's drawings of the names' characters are not theirs. The face writes
        # the line, measured on the rule lines round it (re-writing them so differs from the game's by a
        # column at most).
        return referee_art.render_name(text, LINE, referee_art.name_style(LINE, seen))
    glyphs = referee_art.name_glyphs(PROFILE, LINE, read)
    style = referee_art.name_style(LINE, seen, glyphs)
    lines = SimpleNamespace(picture=lambda kind, n, original=True: seen[n][1] if 0 <= n < len(seen) else None)
    # (set as on the lines round it: the rows and columns the game's drawings of their characters are found at)
    style = arena_art.name_style(style, lines, [words for words, _ in seen], (0, 1, 2))
    return referee_art.render_name(text, LINE, style)


# The game draws the line itself in another texture (the user, 2026-10-18: "If the Pancrase text appears elsewhere
# in other tm2 files, why is that not being copied over?"): 0BD6, another screen's list of the rule styles in the
# same lettering, with パンクラスルール (the textures searched for the lists' drawings of ルール and ファン; no other
# has パンクラスファン). Its lines are 24 rows apart from row 216, centred; the Configuration's 28 apart, set from
# column 6 of theirs; a line's drawing sits the same rows down in both, and パ begins on the column バ does on the
# line above (260). Each line of 0BD6 is the Configuration's own drawing (but for a few levels of grey: its
# palette): the lines round it are checked to be, else the line is written as the others.
COPIED = {'pancrase_rules': (0x0BD6, 216, 24, 2, 260, (0, 1, 3))}


def copied(read, key):
    """The game's own drawing of the option's line, from the texture that has it (``COPIED``), placed as on the
    Configuration's lines (PIL RGBA, 256 x 28); None when that texture is not as this disc's is."""
    import numpy as np
    from PIL import Image
    from koctool.model.referee_art import _white
    source_entry, first, pitch, line_no, left, checks = COPIED[key]
    entry, row, _, _ = LINES[key]
    source, own = read(source_entry), read(entry)
    if source.size[0] < LINE[0] or source.size[1] < first + pitch * (max(checks + (line_no,)) + 1):
        return None
    theirs, mine = _white(source), _white(own)
    for n in checks:                                # (the lines round it: the Configuration's drawings)
        band = theirs[first + pitch * n:first + pitch * (n + 1), :LINE[0]]
        target = mine[LINE[1] * n:LINE[1] * n + pitch, LINE[0]:2 * LINE[0]]
        ink_band, ink_target = np.flatnonzero(band.max(0) > 0.3), np.flatnonzero(target.max(0) > 0.3)
        if not len(ink_band) or not len(ink_target):
            return None
        shift = int(ink_target[0]) + LINE[0] - int(ink_band[0])
        width = min(LINE[0] - int(ink_band[0]), 2 * LINE[0] - int(ink_target[0]) - LINE[0])
        a = band[:, ink_band[0]:ink_band[0] + width]
        b = mine[LINE[1] * n:LINE[1] * n + pitch, ink_target[0] + LINE[0]:ink_target[0] + LINE[0] + width]
        if a.shape != b.shape or float(np.abs(a - b).mean()) > 0.08:
            return None
    top = first + pitch * line_no
    band = source.crop((0, top, LINE[0], top + pitch)).convert('RGBA')
    ink = np.flatnonzero(_white(band).max(0) > 0.3)
    if not len(ink):
        return None
    picture = own.crop(box(row)).convert('RGBA')
    picture.alpha_composite(band, (left - LINE[0] - int(ink[0]), 0))
    return picture


def blank_on_disc(read, key):
    """Whether the disc leaves the option's line empty (a disc that has a name there keeps it)."""
    from koctool.model.referee_art import drawn
    entry, row, _, _ = LINES[key]
    return drawn(read(entry).crop(box(row))) is None


def written(text, key):
    """Whether the project's texture has the option's line written (not the disc's empty one)."""
    from koctool.archive.file_types import decoded_entry
    from koctool.model.referee_art import drawn, sheet_image
    entry, row, _, _ = LINES[key]
    try:
        current = sheet_image(bytes(text.read(entry + 1)))
        disc = sheet_image(bytes(decoded_entry(text.original_document, entry)))
    except Exception:
        return False
    return drawn(current.crop(box(row))) is not None and current.crop(box(row)).tobytes() != disc.crop(box(row)).tobytes()


def staged(text, key, enabled):
    """{file number (1-based): bytes} of the option's texture and its copies with the line written
    (``enabled``) or the disc's again; {} when the disc's line is not empty (nothing to write)."""
    from koctool.archive.file_types import decoded_entry
    from koctool.model.referee_art import rebuild, sheet_image
    from koctool.model.stored_copies import copies
    entry, row, _, _ = LINES[key]
    document = text.original_document
    read = lambda n: sheet_image(bytes(decoded_entry(document, n)))
    if not blank_on_disc(read, key):
        return {}
    original = bytes(decoded_entry(document, entry))
    template = bytes(text.read(entry + 1))
    line = lettered(read, key) if enabled else read(entry).crop(box(row))
    data = rebuild(template, original, CELLS, {box(row): line})
    return {number + 1: data for number in (entry, *copies(document, entry))}
