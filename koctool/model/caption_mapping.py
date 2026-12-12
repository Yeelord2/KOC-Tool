"""Where KOC II's edit screens show their captions (model.caption_art's bands), read from the game's own code
(2026-10-25/26, scratch caption_mapping/): each list's caption sprite — the strip of its caption texture it shows,
where and how wide on the screen — and the bar each caption sits on, so that a caption is fitted to what shows of it
(the user: "Is there a way to make the font fit within the space. Also I'd like to allow the user to edit the mapping
area of the text from the texture"; "Make the other screens' mappings editable too").

The screens draw their captions 1:1: Appearance's parts lists 256 texels from x -58 (the band's left 58 columns off the
screen) over a purple bar whose face is screen x 12.2-126.7 (texture 066F's texels 4-209, its 216 drawn 120 wide from
x 10), band columns 70-185; Profile from x 59 over the same bars drawn 200 wide from x 83; and so on for every list
(model.caption_sites: each screen's instructions, its bar, the captions it draws). A screen's numbers are immediates
or data words of its code, mostly one setting for every caption it draws (``unit``: the captions that share theirs —
the attire tabs, the name screen's headings, the Moves screen's labels each have an x of their own); ``patched``
rewrites them. The edit screens sample textures without smoothing (TEX1's MMAG / MMIN come from the flag 00198D18 sets,
which they leave 0), so a strip drawn narrower or wider than itself drops or doubles texel columns: ``shown`` draws
what the game will.

    mapping = caption_mapping.read(exe, 'profile')      # (None: not the game's code there)
    caption_mapping.area(crop, mapping)                 # where crop's letters fit inside its bar
"""
import math
import struct

from koctool.model.caption_sites import SCREENS, Mapping

SCREEN_WIDTH = 640
OUTLINE = 2             # the letters' outline stands this far round them (solid): kept inside the bar's face too
APPEARANCE = 'appearance'
BAR_TEXTURE = SCREENS[APPEARANCE].bar[0]    # the Appearance screen's purple bars: 28 rows each, 216 texels wide
FIELDS = ('x', 'width', 'start', 'span')


def screen_of(group, slot=None):
    """The screen key whose caption sprite shows ``group``'s caption ``slot`` (any of the group's, None), or None —
    the first that draws it (Moves' category list before its header of the chosen one)."""
    return next((key for key, screen in SCREENS.items() if group in screen.groups and
                 (screen.slots is None or slot is None or slot in screen.slots)), None)


def units(screen):
    """The captions of ``screen`` that share all their numbers (tuples of slots), or (None,): one setting for all."""
    found = sorted({site.slots for site in SCREENS[screen].sites if site.slots is not None})
    return tuple(found) or (None,)


def unit(screen, slot):
    """The captions sharing ``slot``'s numbers on ``screen`` (``units``'), or None (one setting for all)."""
    found = units(screen)
    if found == (None,):
        return None
    return next((u for u in found if slot in u), found[0])


def _sites(screen, slot):
    """The instructions that draw ``slot``'s caption (its unit's, and those every caption goes through)."""
    own = unit(screen, slot)
    return [site for site in SCREENS[screen].sites if site.slots is None or site.slots == own]


def shared(screen, slot=None):
    """The numbers ``slot``'s caption shares with the screen's other captions where they have numbers of their own
    (the Moves labels' width and strip; their x their own): a set of fields, empty when every one is shared alike."""
    if units(screen) == (None,):
        return set()
    return {site.field for site in _sites(screen, slot) if site.slots is None and site.encoding not in ('kept',)}


def editable(screen, slot=None):
    """The numbers of ``slot``'s caption the code lets be changed: fields ('x', 'width', 'start', 'span')."""
    fields = set()
    for site in _sites(screen, slot):
        if site.encoding not in ('fixed', 'kept'):
            fields.update(('start', 'span') if site.field == 'end' else (site.field,))
    for site in _sites(screen, slot):
        if site.encoding == 'fixed':
            fields.discard(site.field)
    return fields


def _word(exe, address):
    from koctool.model.edit_text_catalogue import executable_offset
    p = executable_offset(exe, address, 4)
    return struct.unpack_from('<I', exe, p)[0], p


def _addiu(rt, rs, value):
    return (9 << 26) | (rs << 21) | (rt << 16) | (value & 0xFFFF)


def _top(x):
    """The top half of the float ``x`` (the code loads it with one lui): ValueError if it needs the lower half (a
    float's top half holds every whole number up to 255, of larger ones only every second, fourth …)."""
    bits = struct.unpack('<I', struct.pack('<f', float(x)))[0]
    if bits & 0xFFFF:
        step = 2 ** max(0, math.floor(math.log2(abs(x))) - 7)
        raise ValueError(f'The game\'s code holds this number as half a float: {x} cannot be held there exactly '
                         f'({math.floor(x / step) * step} or {math.floor(x / step) * step + step} can).')
    return bits >> 16


def _held(site, mapping):
    """The number ``site``'s instruction holds for ``mapping``."""
    value = mapping.start + mapping.span if site.field == 'end' else getattr(mapping, site.field)
    return (-value if site.negate else value) + site.offset


def _encoded(site, mapping):
    """The word ``site`` holds for ``mapping``."""
    number = _held(site, mapping)
    if site.encoding == 'lui_float':
        return 0x3C000000 | (site.rt << 16) | _top(number)
    if site.encoding == 'data_word':
        return number & 0xFFFFFFFF
    if site.encoding == 'move_zero' and number == 0:
        return 0x0000002D | (site.rt << 11)                     # (move rt, zero: daddu rt, zero, zero)
    if not -0x8000 <= number < 0x8000:
        raise ValueError(f'{number} does not fit the game\'s instruction there.')
    return _addiu(site.rt, site.rs if site.encoding == 'addiu' else 0, number)


def _number(site, word):
    """The number ``word`` holds at ``site`` (as ``_held``), or None when it is no such instruction."""
    if site.encoding == 'lui_float':
        if word >> 16 != 0x3C00 | site.rt:
            return None
        value = struct.unpack('<f', struct.pack('<I', (word & 0xFFFF) << 16))[0]
        return int(value) if value == int(value) else None
    if site.encoding == 'data_word':
        return struct.unpack('<i', struct.pack('<I', word))[0]
    if site.encoding == 'move_zero' and word == 0x0000002D | (site.rt << 11):
        return 0
    rs = site.rs if site.encoding == 'addiu' else 0
    if word >> 16 != _addiu(site.rt, rs, 0) >> 16:
        return None
    return struct.unpack('<h', struct.pack('<H', word & 0xFFFF))[0]


def read(exe, screen=APPEARANCE, slot=None):
    """The caption sprite of ``screen``'s caption ``slot`` (its unit's; None: the first) as ``exe`` draws it, or None
    when its code there is not the game's (an executable laid out otherwise) or the screen's mapping is not known to
    be set by code."""
    info = SCREENS.get(screen)
    if exe is None or info is None or not info.editable:
        return None
    found, ends = {}, []
    try:
        for site in _sites(screen, slot):
            word = _word(exe, site.address)[0]
            if site.encoding in ('fixed', 'kept'):
                if word != site.word:
                    return None
                if site.encoding == 'fixed' and found.setdefault(site.field, 0) != 0:
                    return None
                continue
            number = _number(site, word)
            if number is None:
                return None
            value = (site.offset - number) if site.negate else (number - site.offset)
            if site.field == 'end':
                ends.append(value)
            elif found.setdefault(site.field, value) != value:
                return None
    except (ValueError, struct.error):
        return None
    stock = info.stock
    values = {field: found.get(field, getattr(stock, field)) for field in FIELDS}
    if ends:
        if len(set(ends)) != 1:
            return None
        if 'span' not in found:
            values['span'] = ends[0] - values['start']
        elif values['start'] + values['span'] != ends[0]:
            return None
    return Mapping(**values)


def check(mapping, screen=APPEARANCE, slot=None, now=None):
    """ValueError when the game's code cannot draw ``mapping`` for ``screen``'s caption ``slot`` (``now``: the mapping
    it draws: a number the code cannot change must stay as it is)."""
    column = SCREENS[screen].column
    if mapping.x != int(mapping.x) or not -SCREEN_WIDTH <= mapping.x <= 2 * SCREEN_WIDTH:
        raise ValueError(f'The captions can be placed at whole numbers from x -{SCREEN_WIDTH} to {2 * SCREEN_WIDTH}.')
    for site in _sites(screen, slot):
        if site.field == 'x' and site.encoding == 'lui_float':
            try:                                # (a float's top half: whole numbers up to 255, larger ones not all)
                _top(_held(site, mapping))
            except ValueError:
                from dataclasses import replace

                def held(x):
                    try:
                        _top(_held(site, replace(mapping, x=x)))
                        return True
                    except ValueError:
                        return False
                below = next(x for x in range(mapping.x - 1, mapping.x - 64, -1) if held(x))
                above = next(x for x in range(mapping.x + 1, mapping.x + 64) if held(x))
                raise ValueError(f'The game\'s code holds this x as half a float: {mapping.x} cannot be held there '
                                 f'exactly ({below} or {above} can).') from None
    if not 1 <= mapping.width <= SCREEN_WIDTH:
        raise ValueError(f'The width on the screen must be 1 to {SCREEN_WIDTH} pixels.')
    if not (0 <= mapping.start and 1 <= mapping.span and mapping.start + mapping.span <= column):
        raise ValueError(f'The strip must lie in its list\'s column: start 0 or more, start + width {column} at most.')
    if now is not None:
        fixed = [field for field in FIELDS if field not in editable(screen, slot) and
                 getattr(mapping, field) != getattr(now, field)]
        if fixed:
            raise ValueError(f'The game\'s code there cannot change the captions\' {", ".join(fixed)}.')


def patched(exe, mapping, screen=APPEARANCE, slot=None):
    """``exe`` with ``screen``'s caption ``slot`` (its unit) drawing ``mapping`` — the numbers it shares with the
    screen's other captions for them too; the disc's own words where they are the disc's. ValueError when the code
    there is not the game's, or the mapping cannot be drawn."""
    now = read(exe, screen, slot)
    if now is None:
        raise ValueError('This executable is not laid out as the game\'s own: the captions\' mapping cannot be set.')
    check(mapping, screen, slot, now)
    out = bytearray(exe)
    for site in _sites(screen, slot):
        if site.encoding in ('fixed', 'kept'):
            continue
        _, p = _word(out, site.address)
        struct.pack_into('<I', out, p, _encoded(site, mapping))
    return bytes(out)


def _origin(crop, mapping, screen):
    """The band column the strip's first texel is (from crop's band's left)."""
    return screen.groups[crop.group] + mapping.start - crop.box[0]


def _info(crop, mapping):
    key = screen_of(crop.group, crop.slot)
    if key is None:
        return None, None
    screen = SCREENS[key]
    return screen, mapping if mapping is not None and screen.editable else screen.stock


def area(crop, mapping=None):
    """Where ``crop``'s letters fit inside its bar on the screen (left, top, right, bottom of its band; right and
    bottom past the last): the bar's face less the letters' outline, within the strip and the rows the game shows
    (``mapping``: as the project draws them; None, as the disc does), or None where it is not known."""
    screen, m = _info(crop, mapping)
    if screen is None:
        return None
    origin = _origin(crop, m, screen)

    def column(x):
        return origin + (x - m.x) * m.span / m.width
    left, right = column(max(m.x, 0)), column(min(m.x + m.width, SCREEN_WIDTH))
    left, right = max(left, origin), min(right, origin + m.span)
    face = screen.face_rows.get(crop.slot, screen.face)
    if face is not None:
        reach = OUTLINE * m.span / m.width
        if screen.face_on_strip:
            left, right = max(left, origin + face[0] + reach), min(right, origin + face[1] - reach)
        else:
            left, right = max(left, column(face[0]) + reach), min(right, column(face[1]) - reach)
    top, bottom = 0, crop.size[1]
    if screen.rows is not None:
        top, bottom = max(0, screen.rows[0] - crop.box[1]), min(bottom, screen.rows[1] - crop.box[1])
    left, right = max(0, math.ceil(left - 1e-6)), min(crop.size[0], math.floor(right + 1e-6))
    return (left, top, right, bottom) if right > left and bottom > top else None


def shown(band, crop, mapping=None):
    """The band ``band`` (crop's picture) as the screen shows it with ``mapping`` (None: the disc's): its strip, each
    of ``width`` pixels the texel under its centre (the edit screens sample without smoothing); the strip's columns
    outside the band left empty. A picture ``width`` pixels wide, to be drawn from screen x ``mapping.x``."""
    import numpy as np
    from PIL import Image
    screen, m = _info(crop, mapping)
    pixels = np.asarray(band.convert('RGBA'))
    columns = _origin(crop, m, screen) + np.floor((np.arange(m.width) + 0.5) * m.span / m.width).astype(int)
    out = np.zeros((pixels.shape[0], m.width, 4), np.uint8)
    inside = (columns >= 0) & (columns < pixels.shape[1])
    out[:, inside] = pixels[:, columns[inside]]
    return Image.fromarray(out, 'RGBA')


def on_screen(crop, band, sheet, mapping=None, width=None):
    """The screen's row as the game draws ``crop``'s caption ``band`` with ``mapping`` (None: the disc's): from screen
    x 0, ``width`` pixels (None: as far as the caption and its bar reach, to the screen's edge), the caption's rows; its
    bar under it from the bars' texture ``sheet`` (none where not known), both sampled as the screen samples them, the
    caption's columns off the screen's edges not drawn."""
    import numpy as np
    from PIL import Image
    screen, m = _info(crop, mapping)
    if width is None:
        reach = m.x + m.width
        if screen.bar is not None:
            reach = max(reach, screen.bar[1] + screen.bar[2])
        width = max(1, min(SCREEN_WIDTH, reach + 8))
    height = crop.size[1]
    row = np.zeros((height, width, 4), np.uint8)
    row[..., 3] = 255
    picture = Image.fromarray(row, 'RGBA')
    if screen.bar is not None and sheet is not None:
        _, bar_x, bar_width, texels = screen.bar
        bars = np.asarray(sheet.convert('RGBA'))
        texel = np.floor((np.arange(width) + 0.5 - bar_x) * texels / bar_width).astype(int)
        under = np.zeros((height, width, 4), np.uint8)
        inside = (np.arange(width) >= bar_x) & (np.arange(width) < bar_x + bar_width) & (texel < bars.shape[1])
        rows = min(height, bars.shape[0])
        under[:rows, inside] = bars[:rows, texel[inside]]
        picture.alpha_composite(Image.fromarray(under, 'RGBA'))
    caption = shown(band, crop, m)
    if m.x < 0:
        caption = caption.crop((-m.x, 0, caption.width, caption.height))
    if caption.width and max(m.x, 0) < width:
        picture.alpha_composite(caption.crop((0, 0, min(caption.width, width - max(m.x, 0)), caption.height)),
                                (max(m.x, 0), 0))
    return picture


def backdrop(crop, sheet, mapping=None):
    """What the screen shows under ``crop``'s band (its picture's size, band columns as ``mapping`` lays them on the
    screen): the bar the caption sits on, from the bars' texture ``sheet`` (the screen's ``bar`` texture as a picture),
    or None where the screen's bar is not known."""
    import numpy as np
    from PIL import Image
    screen, m = _info(crop, mapping)
    if screen is None or screen.bar is None or sheet is None:
        return None
    _, bar_x, bar_width, texels = screen.bar
    bars = np.asarray(sheet.convert('RGBA'))
    width, height = crop.size
    columns = np.arange(width) + 0.5
    x = m.x + (columns - _origin(crop, m, screen)) * m.width / m.span      # (the screen x each band column lands on)
    texel = np.floor((x - bar_x) * texels / bar_width).astype(int)
    out = np.zeros((height, width, 4), np.uint8)
    inside = (texel >= 0) & (texel < min(texels, bars.shape[1]))
    rows = min(height, bars.shape[0])
    out[:rows, inside] = bars[:rows, texel[inside]]
    return Image.fromarray(out, 'RGBA')
