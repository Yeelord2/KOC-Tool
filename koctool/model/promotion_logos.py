"""Native promotion-logo selectors and their archive pictures.

Red/Green's eight-byte resource tables are at EE 0x27B9B4 / 0x28F5FC.
II loads texture 0x701 + selector (zero-based archive index) at 0x173EC8.
The final picture in each range is the special Retired marker, outside the
normal logo chooser. It is decoded for displaying existing retired records.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class LogoSpec:
    first_file: int
    count: int
    stride: int
    offset: int
    size: int


SPECS = {
    'SLPM_651.76': LogoSpec(165, 33, 48, 40, 2),
    'SLPM_652.06': LogoSpec(147, 45, 48, 40, 2),
    'SLPM_656.02': LogoSpec(1794, 61, 40, 37, 1),
}
KOC2 = 'SLPM_656.02'


@dataclass(frozen=True)
class LogoBank:
    """A project's promotion logos (2026-10-18: KOC II can have more than the disc's, ``logo_picker``).
    ``numbers``: the archive file (1-based) each logo is read from; ``copies``: per logo, the other files written
    with it (the disc's other sets; with added logos the new group and the disc's own three, kept as the logos
    are so that the game's own code can be put back); ``retired``: the Retired marker's logo (no choice);
    ``runs``: (singles, group) 0-based entries of the added logos' runs, None for the disc's sets."""
    numbers: tuple
    copies: tuple
    retired: int
    runs: tuple = None

    @property
    def count(self):
        return len(self.numbers)

    @property
    def added(self):
        """How many logos past the game's own (the Retired marker and those before it)."""
        return max(0, self.count - self.retired - 1)

    def choices(self):
        """The logos a promotion can choose, in the game's picker's order (all but the Retired marker)."""
        return [logo for logo in range(self.count) if logo != self.retired]

    def files(self, logo):
        """Every archive file (1-based) that holds the logo: the one read first."""
        return (self.numbers[logo], *self.copies[logo])


def most_logos(profile):
    """The most logos (the Retired marker counted) a project of the game can have: KOC II's picker
    (``logo_picker``), Red's and Green's select screens (``legacy_logos``)."""
    if profile == KOC2:
        from koctool.model.logo_picker import MOST
        return MOST
    from koctool.model import legacy_logos
    return legacy_logos.most(profile) if profile in legacy_logos.SPECS else SPECS[profile].count + 1


def logo_bank(source):
    """The ``LogoBank`` of a project state (``source``: EditText or the like; ``executable`` read for KOC II)."""
    spec = SPECS[source.profile]
    stock = tuple(spec.first_file + i for i in range(spec.count + 1))
    if source.profile != KOC2:
        # Red / Green (``legacy_logos``): the added logos are one run of files, read one by one
        from koctool.model import legacy_logos
        found = legacy_logos.logos_of(getattr(source, 'executable', None), source.profile)
        if found is None or found[1] is None:
            return LogoBank(stock, tuple(() for _ in stock), spec.count)
        count, singles = found
        numbers = stock + tuple(singles + 1 + i for i in range(count - len(stock)))
        return LogoBank(numbers, tuple(() for _ in numbers), spec.count, (singles, None))
    from koctool.model import logo_picker
    from koctool.model.stored_copies import copies
    document = getattr(source, 'original_document', None)
    stock_copies = tuple(tuple(n + 1 for n in copies(document, number - 1)) if document is not None else ()
                         for number in stock)
    found = logo_picker.logos_of(getattr(source, 'executable', None))
    if found is None or found[0] <= spec.count:
        return LogoBank(stock, stock_copies, spec.count)
    places, singles, group = found
    count = places + 1
    numbers = tuple(singles + 1 + i for i in range(count))
    extra = tuple((group + 1 + i, *((stock[i], *stock_copies[i]) if i < len(stock) else ())) for i in range(count))
    return LogoBank(numbers, extra, spec.count, (singles, group))


def load_logos(source,progress=None):
    """Decode project-aware images off the Tk thread; retain native ordering."""
    bank = logo_bank(source)
    logos=[]
    for identity, number in enumerate(bank.numbers):
        logos.append(decode_logo(source.read(number)))
        if progress:progress(f'Loading logos {identity+1} / {bank.count}',10+85*(identity+1)/bank.count)
    return logos


def logo_labels(records, bank=None):
    """Use native promotion names where a logo has a name-table reference (``bank``: the logos as a working state
    has them, logos added or deleted there; else the project's)."""
    bank = bank or logo_bank(records.source)
    names = [[] for _ in range(bank.count)]
    seen = set()
    for stables_bank in records.banks:
        if stables_bank.names_file in seen:continue
        seen.add(stables_bank.names_file)
        for stable in records.stables(stables_bank):
            if 0 <= stable.logo < len(names) and stable.name.strip() and stable.name not in names[stable.logo]:
                names[stable.logo].append(stable.name)
    return [' / '.join(labels) if labels else ('Retired' if i==bank.retired else f'Logo {i+1}')
            for i, labels in enumerate(names)]


# KOC II's logo picker shows the logos over a collage of small copies of them: entry 0x671 (512 x 512, 8-bit;
# its top-left 292 x 284 a dark panel of 8 x 8 cells), loaded with the logos by the edit screens (EE 00173EAC,
# 00178B0C). It is a picture, not a table: no code says which cell is which logo; they were read off it
# (2026-10-18: each cell's shape and detail matched to the logos' and checked by eye, ``COLLAGE_CELLS``). Two
# logos show twice (34 NO FEAR in cells 23 and 57, 12 in 7 and 59) and 56 in 15 and 28; cells 8 and 26 match
# 33 and 1 by shape but not colour (older art of theirs); 11 and 13 show logos the game no longer has (13 and
# 37 are in no cell), and are left alone. The copies are 32 x 32 (the 128 canvas a quarter), a third as bright
# and more see-through than the logos (``COLLAGE_TONE``, ``COLLAGE_OPACITY``) on the panel (0, 0, 0, 114).
# Red and Green have none: their picker loads every logo itself (Green 0014A5A0, a loop over the 46 entries
# of the logo table).
COLLAGE = {'SLPM_656.02': 0x671}        # (0-based)
COLLAGE_COLUMNS = (11, 46, 81, 116, 149, 183, 218, 253, 289)        # the cells' edges in the collage
COLLAGE_ROWS = (10, 44, 78, 112, 146, 180, 213, 246, 280)
COLLAGE_CELLS = {0: 0, 1: 3, 2: 18, 3: 25, 4: 4, 5: 5, 6: 6, 7: 12, 8: 33, 9: 8, 10: 10, 12: 11, 14: 59, 15: 56,
                 16: 30, 17: 49, 18: 15, 19: 36, 20: 9, 21: 58, 22: 24, 23: 34, 24: 19, 25: 39, 26: 1, 27: 22, 28: 56,
                 29: 51, 30: 21, 31: 57, 32: 60, 33: 38, 34: 52, 35: 43, 36: 44, 37: 40, 38: 23, 39: 48, 40: 42,
                 41: 20, 42: 2, 43: 28, 44: 7, 45: 29, 46: 50, 47: 27, 48: 41, 49: 45, 50: 35, 51: 46, 52: 47, 53: 53,
                 54: 26, 55: 17, 56: 31, 57: 34, 58: 32, 59: 12, 60: 14, 61: 55, 62: 54, 63: 16}
# where each cell's 32 x 32 copy stands (its top-left in the collage: measured, they are not on an exact grid)
COLLAGE_PLACES = {0: (13, 10), 1: (47, 10), 2: (84, 11), 3: (119, 11), 4: (150, 11), 5: (184, 11), 6: (220, 10),
                  7: (254, 15), 8: (13, 44), 9: (48, 44), 10: (82, 45), 12: (151, 45), 14: (219, 45), 15: (254, 47),
                  16: (12, 76), 17: (48, 78), 18: (82, 78), 19: (117, 78), 20: (150, 80), 21: (185, 79),
                  22: (219, 79), 23: (255, 81), 24: (12, 114), 25: (47, 114), 26: (79, 113), 27: (117, 113),
                  28: (151, 112), 29: (185, 112), 30: (219, 111), 31: (255, 114), 32: (13, 145), 33: (47, 146),
                  34: (81, 148), 35: (117, 147), 36: (150, 148), 37: (184, 146), 38: (219, 146), 39: (255, 146),
                  40: (12, 183), 41: (45, 179), 42: (82, 181), 43: (117, 180), 44: (151, 180), 45: (184, 181),
                  46: (219, 179), 47: (253, 180), 48: (11, 215), 49: (47, 213), 50: (82, 214), 51: (116, 214),
                  52: (151, 215), 53: (184, 212), 54: (218, 213), 55: (254, 215), 56: (13, 246), 57: (47, 246),
                  58: (80, 247), 59: (116, 248), 60: (149, 251), 61: (184, 247), 62: (218, 247), 63: (256, 247)}
COLLAGE_SIDE = 32
COLLAGE_TONE = (0.33, 0.34, 0.31)       # a copy's colour against the logo's (median of the cells)
COLLAGE_OPACITY = 220                   # an opaque pixel of a copy (the panel: 114)
PANEL = (0, 0, 0, 114)


def collage_box(cell):
    """(left, top, right, bottom) of a cell of the collage."""
    return (COLLAGE_COLUMNS[cell % 8], COLLAGE_ROWS[cell // 8], COLLAGE_COLUMNS[cell % 8 + 1], COLLAGE_ROWS[cell // 8 + 1])


def collage_cell(cell_picture, cell, logo):
    """A cell of the collage (PIL RGBA, as the sheet shows it: the disc's) with ``logo`` (its 128 x 128 canvas)
    in place of the copy there: the old copy's pixels (more opaque than the panel) the panel's again, the new
    one shrunk to 32 x 32 where the old one stood, toned and laid over the panel as the collage's own are."""
    import numpy as np
    from PIL import Image
    box = collage_box(cell)
    out = np.asarray(cell_picture.convert('RGBA')).astype(np.float32).copy()
    out[out[..., 3] > PANEL[3]] = PANEL
    side = COLLAGE_SIDE
    small = np.asarray(logo.convert('RGBA').resize((side, side), Image.Resampling.LANCZOS)).astype(np.float32) / 255
    x, y = (a - b for a, b in zip(COLLAGE_PLACES[cell], box[:2]))
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + side, out.shape[1]), min(y + side, out.shape[0])
    under = out[y0:y1, x0:x1] / 255
    src = small[y0 - y:y1 - y, x0 - x:x1 - x]
    # the copy's colour and opacity over the panel: an opaque logo pixel ends as COLLAGE_OPACITY, its colour
    # COLLAGE_TONE of the logo's
    top = (COLLAGE_OPACITY - PANEL[3]) / (255 - PANEL[3])
    a_s = src[..., 3:4] * top
    a_o = a_s + under[..., 3:4] * (1 - a_s)
    final = COLLAGE_OPACITY / 255
    rgb_s = src[..., :3] * np.array(COLLAGE_TONE, np.float32) * final / top
    rgb = (rgb_s * a_s + under[..., :3] * under[..., 3:4] * (1 - a_s)) / np.maximum(a_o, 1e-6)
    out[y0:y1, x0:x1, :3] = rgb * 255
    out[y0:y1, x0:x1, 3:4] = a_o * 255
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8), 'RGBA')


def updated_collage(template, original, logos):
    """The collage texture ``template`` (the project's) with the cells of the logos ``logos`` ({logo: its
    128 x 128 canvas, PIL; None: the disc's own}) drawn anew from the disc's ``original``, every other cell as
    the disc has it: a logo put back gives its cells back."""
    from koctool.model.referee_art import rebuild, sheet_image
    disc = sheet_image(original)
    boxes = [collage_box(cell) for cell in COLLAGE_CELLS]
    drafts = {}
    for cell, logo in COLLAGE_CELLS.items():
        box = collage_box(cell)
        picture = disc.crop(box)
        image = logos.get(logo)
        drafts[box] = collage_cell(picture, cell, image) if image is not None else picture
    return rebuild(template, original, boxes, drafts)


def decode_logo(data, *, crop=True):
    from koctool.codecs.tm2 import read_tim2_bytes
    from koctool.codecs.piw import read_piw_bytes
    from koctool.ui.texture_display import display_rgba
    if data[:4] == b'TIM2':
        pictures = read_tim2_bytes(data)
    elif data[:4] == b'PiW\0':
        from koctool.codecs.piw import parse_piw_header
        header = parse_piw_header(data)
        if header.header_size + header.palette_size + header.image_size > len(data):
            raise ValueError('The PIW image is truncated.')
        pictures = read_piw_bytes(data)
    else:
        raise ValueError('Expected a promotion logo texture (PIW or TIM2).')
    if len(pictures) != 1:
        raise ValueError('A promotion logo must contain one picture.')
    # Both decoders preserve stored alpha. Native 0x80 is opaque, while
    # the cut-out background remains transparent.
    image = display_rgba(pictures[0]['pil_image'], ignore_ps2=True)
    bounds = image.getchannel('A').getbbox() if crop else None
    return image.crop(bounds) if bounds else image


def logo_template(source, identity):
    """Use the original slot's canvas and texture metadata, even after an import."""
    from koctool.archive.file_types import decoded_entry
    spec = SPECS[source.profile]
    if not 0 <= identity <= max(logo_bank(source).count, spec.count + 1):       # (the count itself: a new one)
        raise ValueError('Choose an existing promotion logo.')
    if identity > spec.count:                   # an added (or a new) logo: the canvas of the game's first (alike)
        identity = 0
    return decoded_entry(source.original_document, spec.first_file + identity - 1)


def fit_logo_canvas(image, size):
    """Fit visible artwork, reducing proportionally only when it exceeds the slot."""
    from PIL import Image
    canvas = Image.new('RGBA', size, (0, 0, 0, 0))
    image = image.convert('RGBA')
    bounds = image.getchannel('A').getbbox()
    if bounds is None:return canvas
    image = image.crop(bounds)
    scale = min(1.0, size[0] / image.width, size[1] / image.height)
    if scale < 1.0:
        image = image.resize((max(1, round(image.width * scale)),
                              max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
    canvas.paste(image, ((size[0] - image.width) // 2,
                         (size[1] - image.height) // 2))
    return canvas


def import_logo(data, template):
    """Fit the complete visible logo to the native canvas, without enlarging it.

    Red/Green logos are PIW with linear indices; II logos are swizzled TIM2.
    Preserve the template's native dimensions, size fields and texture settings.
    """
    from io import BytesIO
    from PIL import Image, ImageOps, UnidentifiedImageError
    from koctool.conversion.image_conversion import image_to_texture
    size = decode_logo(template, crop=False).size
    if data[:4] in (b'TIM2', b'PiW\0'):
        image = decode_logo(data, crop=False)
    else:
        try:
            with Image.open(BytesIO(data)) as original:
                if getattr(original, 'n_frames', 1) != 1:
                    raise ValueError('Choose a single image, not an animation or multi-page file.')
                image = ImageOps.exif_transpose(original).convert('RGBA')
        except UnidentifiedImageError as exc:
            raise ValueError('Choose an image file or a PIW/TIM2 logo texture.') from exc
    image = fit_logo_canvas(image, size)
    if template[:4] == b'TIM2':
        return image_to_texture(image, 'koc2', template=template)
    return write_piw(image, template)


def write_piw(image, template):
    """``template`` (a Red / Green PIW picture: 256 colours, linear indices) holding ``image`` instead: the same
    size, header and texture settings. More than 256 colours are reduced; the result is verified."""
    from PIL import Image
    from koctool.codecs.piw import parse_piw_header
    from koctool.conversion.image_conversion import _indexed
    header = parse_piw_header(template)
    if (header.bpp, header.color_count, header.palette_size, header.image_size) != (
            8, 256, 1024, header.width * header.height):
        raise ValueError('Unsupported PIW picture layout.')
    if image.size != (header.width, header.height):
        raise ValueError(f'The picture must be {header.width} x {header.height}.')
    indices, palette = _indexed(image)
    output = bytearray(template)
    for i, (r, g, b, a) in enumerate(palette):
        stored = (i & ~0x18) | ((i & 8) << 1) | ((i & 16) >> 1)
        start = header.header_size + stored * 4
        output[start:start+4] = bytes((r, g, b, min(128, (a+1)//2)))
    start = header.header_size + header.palette_size
    output[start:start+len(indices)] = indices
    result = bytes(output)
    expected = Image.new('RGBA', image.size)
    expected.putdata([(*palette[i][:3], min(255, ((palette[i][3]+1)//2)*2)) for i in indices])
    if decode_logo(result, crop=False).tobytes() != expected.tobytes():
        raise ValueError('Picture verification failed.')
    return result

