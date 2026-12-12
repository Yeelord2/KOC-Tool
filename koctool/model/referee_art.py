"""Referee portraits and name pictures: cut out of the games' Configuration-screen textures exactly as the
games draw them, and replaced there.

KOC II (KC2FIRE.000; the Configuration screen is EE 001B9760):
    portrait  entry 0B59, 128 x 128 cells, four per row; the first row holds the ring announcers, so referee
              ``n`` is cell (n % 4, 1 + n // 4). The game draws the cell inset by one texel: (u + 1, v + 1) to
              (u + 127, v + 127), at 128 x 128 (001BAA88, 001BAC44).
    name      entry 0B5F, text line 18 + ``n`` (001B94B8 → 001B8C70): lines are 256 x 28, 18 to a column, so
              the referees are the right-hand column from the top.
Red / Green (KOC1DATA.BIN / KOC2DATA.BIN): the screen is a layout of sprite quads (entry 205 / 199). As the
game's loader reads it (Green 00125E98): a 32-byte header (sprite count, node count at +8), 160-byte nodes
(sprite count at +36), 176-byte sprites (four x, y, z, w, u, v, q, colour vertices, then a 48-byte trailer
with TEX0), a table of node slots, and the nodes' lists of sprite indices. Each referee value is a node of
name shadow, name and portrait (Green: slots 145-155); their texture rectangles are below. Portraits are
84 x 84 cells of the portrait sheet (117 / 85); names are 24 high on the text sheet (113 / 81; Green's own
four are on 82). The screen draws every referee's portrait from that one sheet (Green 001438E0: the last
sprite of each of the eleven referee nodes gets the sheet's TEX0).

Green has no pictures of its own four referees: its layout gives them the first four portrait cells, so they
show the faces of referees 0-3. The sheet's last row has four cells that no screen shows; each is kept for one
of the four (``Spare``). A portrait of their own goes there and the layout's sprite is pointed at it
(``settle``), so each referee's portrait is their own.

Entries are the archives' 0-based indices. Pictures are display images (PIL RGBA).

The sheets are palette pictures shared with other names and faces (16 or 256 colours for the whole sheet), so
``rebuild`` keeps the rest of the sheet: a new picture uses the sheet's colours, plus new ones while the palette
has room.
"""
from dataclasses import dataclass, field

KOC2, RED, GREEN = 'SLPM_656.02', 'SLPM_651.76', 'SLPM_652.06'
CELL = 84                       # a Red / Green portrait cell
# Gothic faces of Windows to write names with, the nearest to the games' lettering first: Yu Gothic Medium,
# made a quarter pixel heavier, on a 2.25 px outline is what KOC II's names look like (chosen with the user
# from every Japanese face of the computer written over the game's own names, 2026-10-11).
FONTS = ('YuGothM.ttc', 'YuGothB.ttc', 'YuGothR.ttc', 'meiryo.ttc', 'meiryob.ttc', 'msgothic.ttc')
EDGE = (10, 9, 2, 255)          # the dark outline around KOC II's white glyphs
ROOM = 48                      # colours a new portrait gets of its own in a full 256-colour palette
DRIFT = 6                      # joining palette colours moves a pixel by at most this many levels


@dataclass(frozen=True)
class Crop:
    entry: int          # archive entry of the texture
    box: tuple          # (left, top, right, bottom) in the texture

    @property
    def size(self):
        return self.box[2] - self.box[0], self.box[3] - self.box[1]


@dataclass(frozen=True)
class Spare:
    """A portrait cell that no screen shows, kept for a referee the game has no portrait of. The layout's
    portrait sprite of that referee shows another referee's cell (``shared``); a portrait of their own is in
    ``own``, with the sprite on it."""
    layout: int         # archive entry of the screen layout
    offset: int         # the sprite's four vertices there (32 bytes each: x, y, z, w, u, v, q, colour)
    shared: Crop
    own: Crop


def _koc2():
    from koctool.model.referees import EXTRA_NAME_ROW
    # The twelfth name has its own row on both menu sheets.
    portraits = tuple(Crop(0x0B59, (128 * (n % 4) + 1, 128 * (1 + n // 4) + 1,
                                    128 * (n % 4) + 127, 128 * (1 + n // 4) + 127)) for n in range(12))
    names = tuple(Crop(0x0B5F, (256, 28 * n, 512, 28 * n + 28)) for n in (*range(11), EXTRA_NAME_ROW))
    return 'KC2FIRE.000', portraits, names, {}


def _legacy(archive, text, portrait, extra=None, layout=None):
    cells = [(CELL * n, 0) for n in range(6)] + [(0, CELL)]
    names = [(352, 248 + 24 * n, 512, 272 + 24 * n) for n in range(6)] + [(424, 464, 496, 488)]
    portraits = [Crop(portrait, (x, y, x + CELL, y + CELL)) for x, y in cells]
    names = [Crop(text, box) for box in names]
    spares = {}
    if extra is not None:                       # Green's own referees: names on its second text sheet
        first = len(portraits)
        portraits += [Crop(portrait, (CELL * n, 0, CELL * n + CELL, CELL)) for n in range(4)]
        names += [Crop(extra, (256, 72 + 24 * n, 384, 96 + 24 * n)) for n in range(4)]
        # A referee is three 176-byte sprites in the layout (name shadow, name, portrait; referee 0's
        # portrait is at 18A10). The spare cells are the third row's last four.
        for n in range(4):
            spares[first + n] = Spare(layout, 0x18A10 + 3 * 176 * (first + n), portraits[first + n],
                                      Crop(portrait, (CELL * (n + 2), 2 * CELL, CELL * (n + 3), 3 * CELL)))
    return archive, tuple(portraits), tuple(names), spares


ART = {KOC2: _koc2(), RED: _legacy('KOC1DATA.BIN', 113, 117), GREEN: _legacy('KOC2DATA.BIN', 81, 85, 82, 199)}


def crops(profile):
    """(archive, portrait crops, name crops) per referee, as the disc of the game ``profile`` has them; None
    if unknown."""
    spec = ART.get(profile)
    return spec[:3] if spec is not None else None


def spares(profile):
    """{referee: Spare} of the game ``profile``."""
    spec = ART.get(profile)
    return dict(spec[3]) if spec is not None else {}


# ------------------------------------------------------------- layout sprites
def sprite_box(layout, offset, size):
    """The rectangle of a texture of ``size`` that the layout sprite with its vertices at ``offset`` shows
    (left, top, right, bottom in texels); None when it is no upright rectangle of whole texels."""
    import struct
    if size is None or offset < 0 or offset + 128 > len(layout):
        return None
    points = []
    for n in range(4):
        u, v = struct.unpack_from('<2f', layout, offset + 32 * n + 16)
        x, y = u * size[0], v * size[1]
        if not (abs(x) < 1e5 and abs(y) < 1e5 and abs(x - round(x)) < 0.01 and abs(y - round(y)) < 0.01):
            return None
        points.append((round(x), round(y)))
    (left, top), (right, bottom) = points[0], points[3]
    if points[1] != (right, top) or points[2] != (left, bottom) or not (
            0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
        return None
    return left, top, right, bottom


def point_sprite(layout, offset, box, size, original=None):
    """``layout`` with that sprite showing ``box``. Where the disc's layout ``original`` shows that box with
    the sprite, its own numbers are used: pointing a sprite back gives the disc's bytes."""
    import struct
    data = bytearray(layout)
    if original is not None and len(original) == len(layout) and sprite_box(original, offset, size) == tuple(box):
        for n in range(4):
            at = offset + 32 * n + 16
            data[at:at + 8] = original[at:at + 8]
        return bytes(data)
    left, top, right, bottom = box
    for n, (x, y) in enumerate(((left, top), (right, top), (left, bottom), (right, bottom))):
        struct.pack_into('<2f', data, offset + 32 * n + 16, x / size[0], y / size[1])
    return bytes(data)


# ------------------------------------------------------------------ reading
def _usual(payload):
    """(the texture as the tool's indexed codec reads it, the picture header it has on the disc), or
    (``payload``, None) for the textures the codec reads as they are.

    One of KOC II's settings-screen textures, the venue pictures (0B5B and its copy 05E6), is an 8-bit TIM2
    as the format's own tools write it: image type 5, the pixels in reading order, TEX1 left empty. The
    game's other textures say type 10 and hold their pixels in the GS's block order (``codecs.tm2``), which
    is all the codec reads and writes. Such a texture is handed to it in that form (``_own`` gives the disc's
    form back): the palette is laid out the same in both."""
    import numpy as np
    from koctool.codecs.koc_assets import KOC_TEXTURE_TEX1, TIM2_HEADER_SIZE, TIM2_PICTURE_HEADER
    payload = bytes(payload)
    start = 2 * TIM2_HEADER_SIZE
    if payload[:4] != b'TIM2' or len(payload) < start or int.from_bytes(payload[6:8], 'little') != 1:
        return payload, None
    fields = list(TIM2_PICTURE_HEADER.unpack_from(payload, TIM2_HEADER_SIZE))
    size, header, colours, clut_type, image_type, width, height = (fields[n] for n in (2, 3, 4, 7, 8, 9, 10))
    if ((colours, clut_type, image_type) != (256, 3, 5) or header != TIM2_HEADER_SIZE or size != width * height
            or len(payload) < start + size):
        return payload, None
    from koctool.codecs.tm2 import _psmt8_offsets
    own = payload[TIM2_HEADER_SIZE:TIM2_HEADER_SIZE + TIM2_PICTURE_HEADER.size]
    fields[8], fields[11], fields[12] = 10, fields[11] & 0xFFFFFFFF, KOC_TEXTURE_TEX1
    usual = bytearray(payload)
    TIM2_PICTURE_HEADER.pack_into(usual, TIM2_HEADER_SIZE, *fields)
    tiled = np.empty(size, dtype=np.uint8)
    tiled[_psmt8_offsets(width, height)] = np.frombuffer(payload, dtype=np.uint8, count=size, offset=start)
    usual[start:start + size] = tiled.tobytes()
    return bytes(usual), own


def _own(usual, header):
    """A texture ``_usual`` handed to the codec, as the disc holds it: its pixels in reading order again,
    under its own picture header."""
    import numpy as np
    from koctool.codecs.koc_assets import TIM2_HEADER_SIZE, TIM2_PICTURE_HEADER
    from koctool.codecs.tm2 import _psmt8_offsets
    fields = TIM2_PICTURE_HEADER.unpack_from(usual, TIM2_HEADER_SIZE)
    size, width, height = fields[2], fields[9], fields[10]
    start = 2 * TIM2_HEADER_SIZE
    result = bytearray(usual)
    tiled = np.frombuffer(usual, dtype=np.uint8, count=size, offset=start)
    result[start:start + size] = tiled[_psmt8_offsets(width, height)].tobytes()
    result[TIM2_HEADER_SIZE:TIM2_HEADER_SIZE + len(header)] = header
    return bytes(result)


def sheet_image(payload):
    """A sheet texture's picture as it shows (RGBA; the PS2's alpha scaled to 0-255)."""
    payload = bytes(payload)
    if payload[:4] == b'TIM2':
        from koctool.conversion.image_conversion import texture_image
        return texture_image(_usual(payload)[0])
    from koctool.model.promotion_logos import decode_logo
    return decode_logo(payload, crop=False)


def cut(sheet, box):
    """The crop, or None when the texture has nothing there (a referee the game shows no picture for)."""
    if sheet is None:
        return None
    left, top, right, bottom = box
    if right > sheet.width or bottom > sheet.height:
        return None
    return drawn(sheet.crop(box))


def drawn(image):
    """``image``, or None when nothing is drawn in it (transparent, or one flat colour): an empty cell of the
    atlas."""
    if image is None or image.getchannel('A').getextrema()[1] < 16 or len(image.getcolors(2) or ()) == 1:
        return None
    return image


def empty_picture(raw, size):
    """An empty box of ``size`` like the empty box ``raw`` of the game's texture: that box itself where it
    is as large, else its colour."""
    from PIL import Image
    size = tuple(size)
    if raw is None:
        return Image.new('RGBA', size, (0, 0, 0, 0))
    raw = raw.convert('RGBA')
    if raw.size == size:
        return raw
    return Image.new('RGBA', size, max(raw.getcolors(raw.width * raw.height))[1])


@dataclass
class Art:
    """A game's referee pictures, read from a project."""
    archive: str
    portraits: tuple            # Crop per referee, where the project's game shows the portrait from
    names: tuple
    sheets: dict                # entry -> the project's texture (bytes)
    originals: dict             # entry -> the disc's own texture
    images: dict                # entry -> the project's sheet picture (None if it is no longer a picture)
    original_images: dict
    disc_portraits: tuple = ()  # Crop per referee as the disc's layout has them
    spares: dict = field(default_factory=dict)              # referee -> Spare (where the layout is the game's)
    layouts: dict = field(default_factory=dict)             # entry -> the project's screen layout (bytes)
    original_layouts: dict = field(default_factory=dict)
    disc: object = None         # entry -> the disc's own texture as a picture (any entry of the archive)

    def crop(self, kind, referee, *, original=False):
        """Where the game shows the referee's portrait / name picture from, in the project (or on the disc)."""
        if kind != 'portrait':
            items = self.names
        else:
            items = self.disc_portraits if original and self.disc_portraits else self.portraits
        return items[referee] if 0 <= referee < len(items) else None

    def target(self, kind, referee):
        """Where a new portrait / name picture of the referee goes: the picture's own place, or the spare
        cell of a referee whose portrait the game's layout takes from another referee's cell."""
        spare = self.spares.get(referee) if kind == 'portrait' else None
        return spare.own if spare is not None else self.crop(kind, referee)

    def picture(self, kind, referee, *, original=False):
        """The referee's portrait / name picture in the project (or on the disc), or None."""
        crop = self.crop(kind, referee, original=original)
        if crop is None:
            return None
        return cut((self.original_images if original else self.images).get(crop.entry), crop.box)

    def raw(self, kind, referee, *, original=False):
        """The box as it is in the project's (or the disc's) sheet, drawn in or not; None if unreadable."""
        crop = self.crop(kind, referee, original=original)
        sheet = (self.original_images if original else self.images).get(crop.entry) if crop else None
        if sheet is None or crop.box[2] > sheet.width or crop.box[3] > sheet.height:
            return None
        return sheet.crop(crop.box)

    def cells(self, entry):
        """Every box of sheet ``entry`` that holds, or can hold, a referee picture."""
        crops = (*self.portraits, *self.disc_portraits, *self.names, *(spare.own for spare in self.spares.values()))
        return sorted({crop.box for crop in crops if crop.entry == entry})

    def sharing(self, kind, referee):
        """Other referees whose picture is this one, so that changing it changes theirs (a referee with a
        spare cell keeps their own)."""
        if kind == 'portrait' and referee in self.spares:
            return []
        crop = self.crop(kind, referee)
        items = self.portraits if kind == 'portrait' else self.names
        return [n for n, other in enumerate(items) if other == crop and n != referee
                and not (kind == 'portrait' and n in self.spares)]

    def lent(self, kind, referee):
        """Whether a referee with a spare cell shows this referee's portrait cell: a new picture here moves
        the one there now to that spare cell (``settle``)."""
        crop = self.crop(kind, referee)
        return kind == 'portrait' and referee not in self.spares and any(
            spare.shared == crop and self.portraits[other] != spare.own for other, spare in self.spares.items())


def read_art(text, profile):
    """The referee pictures of an open text archive (``EditText``: the project's entries and the disc's), or
    None for a game without them."""
    spec = ART.get(profile)
    if spec is None or text.archive != spec[0]:
        return None
    from koctool.archive.file_types import decoded_entry
    archive, portraits, names, spare_cells = spec
    sheets, originals, images, original_images = {}, {}, {}, {}
    for entry in sorted({crop.entry for crop in (*portraits, *names)}):
        sheets[entry] = bytes(text.read(entry + 1))
        try:
            originals[entry] = bytes(decoded_entry(text.original_document, entry))
        except Exception:
            originals[entry] = sheets[entry]
        for payloads, pictures in ((sheets, images), (originals, original_images)):
            if payloads is originals and originals[entry] == sheets[entry]:
                pictures[entry] = images[entry]
                continue
            try:
                pictures[entry] = sheet_image(payloads[entry])
            except Exception:                   # a replaced entry that is no longer a picture
                pictures[entry] = None
    if profile == KOC2:
        from koctool.model import referee_sheet, referees
        from koctool.conversion.image_conversion import image_to_texture
        from PIL import Image
        key = referee_sheet.ART_PAGE
        blank = Image.new('RGBA', (512, 512))
        entry = referees.portrait_sheet(text.executable)
        originals[key] = image_to_texture(blank, 'koc2')
        original_images[key] = blank
        sheets[key] = originals[key] if entry is None else bytes(text.read(entry + 1))
        images[key] = blank if entry is None else sheet_image(sheets[key])
        if images[key].size != blank.size:
            raise ValueError('The additional referee artwork must be a 512 x 512 sheet.')
        portraits += tuple(Crop(key, referee_sheet.portrait_box(i)) for i in range(12, referees.LIMIT))
        names += tuple(Crop(key, referee_sheet.name_box(i)) for i in range(12, referees.LIMIT))
    art = Art(archive, portraits, names, sheets, originals, images, original_images, portraits)
    art.disc = lambda entry: sheet_image(bytes(decoded_entry(text.original_document, entry)))
    _read_spares(text, art, spare_cells)
    return art


def _read_spares(text, art, spare_cells):
    """Note the spare cells this project can use, and where its layout takes those referees' portraits from.
    A layout that is not the game's at a referee's sprite is left alone: that referee has no spare cell."""
    from koctool.archive.file_types import decoded_entry
    shown = list(art.portraits)
    for referee, spare in spare_cells.items():
        sheet = art.images.get(spare.own.entry)
        if sheet is None or art.original_images.get(spare.own.entry) is None:
            continue
        if spare.layout not in art.layouts:
            try:
                project = bytes(text.read(spare.layout + 1))
                disc = bytes(decoded_entry(text.original_document, spare.layout))
            except Exception:
                continue
            art.layouts[spare.layout], art.original_layouts[spare.layout] = project, disc
        layout, disc = art.layouts[spare.layout], art.original_layouts[spare.layout]
        box = sprite_box(layout, spare.offset, sheet.size)
        if (len(layout) != len(disc) or sprite_box(disc, spare.offset, sheet.size) != spare.shared.box
                or box not in (spare.shared.box, spare.own.box)):
            continue
        art.spares[referee] = spare
        if box == spare.own.box:
            shown[referee] = spare.own
    art.portraits = tuple(shown)


# ---------------------------------------------------------------- replacing
def colour_limit(template):
    """How many colours the sheet's palette holds."""
    if bytes(template[:4]) == b'TIM2':
        from koctool.codecs.koc_assets import parse_texture
        return 1 << parse_texture(_usual(template)[0]).pictures[0].bits_per_pixel
    return 256


def _representable(pixels):
    """Alpha as the PS2 stores it (0-128, shown doubled): even values, or 255."""
    import numpy as np
    pixels = pixels.copy()
    alpha = pixels[..., 3].astype(np.int32)
    pixels[..., 3] = np.minimum(255, ((alpha + 1) // 2) * 2).astype(np.uint8)
    return pixels


def _premultiplied(colours):
    import numpy as np
    colours = colours.astype(np.float32)
    alpha = colours[..., 3:4] / 255.0
    return np.concatenate([colours[..., :3] * alpha, colours[..., 3:4] * 1.5], axis=-1)


def _nearest(pixels, palette):
    """Every pixel as its nearest palette colour (compared with the colour weighted by its opacity)."""
    import numpy as np
    height, width = pixels.shape[:2]
    table = _premultiplied(palette)
    flat = _premultiplied(pixels).reshape(-1, 4)
    chosen = np.empty(len(flat), dtype=np.int64)
    for start in range(0, len(flat), 4096):
        block = flat[start:start + 4096]
        chosen[start:start + 4096] = ((block[:, None, :] - table[None, :, :]) ** 2).sum(-1).argmin(1)
    return palette[chosen].reshape(height, width, 4)


def _make_room(colours, counts, wanted, tolerance=DRIFT):
    """Free palette entries by joining colours that are all but the same (at most ``tolerance`` apart; the rarer
    one takes the commoner one's place, and a colour that took one in stays). Returns (colours left,
    {old colour: new colour})."""
    import numpy as np
    values = colours.astype(np.float32)
    distance = np.sqrt(((values[:, None, :] - values[None, :, :]) ** 2).sum(-1))
    np.fill_diagonal(distance, np.inf)
    counts = counts.astype(np.int64).copy()
    alive = np.ones(len(colours), dtype=bool)
    settled = np.zeros(len(colours), dtype=bool)
    moved = {}
    while len(moved) < wanted:
        first, second = divmod(int(distance.argmin()), len(colours))
        if distance[first, second] > tolerance:
            break
        if settled[first] and settled[second]:
            distance[first, second] = distance[second, first] = np.inf
            continue
        if settled[first] or (not settled[second] and counts[first] > counts[second]):
            gone, stays = second, first
        else:
            gone, stays = first, second
        moved[gone] = stays
        settled[stays] = True
        counts[stays] += counts[gone]
        alive[gone] = False
        distance[gone, :] = np.inf
        distance[:, gone] = np.inf
    mapping = {tuple(colours[gone].tolist()): tuple(colours[stays].tolist()) for gone, stays in moved.items()}
    return colours[alive], mapping


def _fit_items(kept, counts, limit, items):
    """({old colour: new colour} for the rest of the sheet, [(box, pixels)]): the pictures ``items`` in at most
    ``limit`` colours together with ``kept`` (the colours the rest of the sheet uses, ``counts`` pixels
    each). The pictures use the kept colours and new ones while the palette has room; a full 256-colour
    palette makes room once for all of them (see ``_make_room``)."""
    import numpy as np
    from PIL import Image
    items = [(box, _representable(np.asarray(pixels))) for box, pixels in items]
    drawn = np.vstack([pixels.reshape(-1, 4) for _, pixels in items])
    own = np.unique(drawn, axis=0).tolist()
    known = {tuple(colour) for colour in kept.tolist()}
    extra = [c for c in own if tuple(c) not in known]
    mapping = {}
    if len(extra) > limit - len(kept):
        every, room = kept, min(len(extra), ROOM * len(items)) - (limit - len(kept))
        while room > 0 and limit > 16:
            # Joining colours can take away one the pictures use, which then needs a place of its own: ask
            # for that much more (the joins are the same ones, further along, so nothing moves twice).
            kept, mapping = _make_room(every, counts, room)
            known = {tuple(colour) for colour in kept.tolist()}
            extra = [c for c in own if tuple(c) not in known]
            short = min(len(extra), ROOM * len(items)) - (limit - len(kept))
            if short <= 0 or len(mapping) < room:
                break
            room += short
        free = limit - len(kept)
        if len(extra) > free and free > 0:          # the new pictures' main colours
            strip = Image.fromarray(np.ascontiguousarray(drawn.reshape(1, -1, 4)), 'RGBA')
            reduced = strip.quantize(colors=min(free, 256), method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
            colours = _representable(np.asarray(reduced.convert('RGBA')).reshape(-1, 4))
            extra = [c for c in np.unique(colours, axis=0).tolist() if tuple(c) not in known]
        extra = extra[:max(0, free)]
        palette = np.vstack([kept, np.asarray(extra, dtype=np.uint8)]) if extra else kept
        items = [(box, _nearest(pixels, palette)) for box, pixels in items]
    return mapping, items


def _compose(sheet, limit, items):
    """``sheet`` (H x W x 4 array, changed in place) with the pictures ``items`` ([(box, pixels)]) in their
    boxes, in at most ``limit`` colours (see ``_fit_items``). A picture made of the sheet's own colours
    (another cell's picture, copied or moved) goes in as it is, and counts as the rest of the sheet for the
    others."""
    import numpy as np
    if not items:
        return sheet
    present = np.unique(sheet.reshape(-1, 4).view(np.uint32))
    new = []
    for box, pixels in items:
        pixels = np.ascontiguousarray(_representable(np.asarray(pixels)))
        if np.isin(np.unique(pixels.reshape(-1, 4).view(np.uint32)), present).all():
            sheet[box[1]:box[3], box[0]:box[2]] = pixels
        else:
            new.append((box, pixels))
    items = new
    if not items:
        return sheet
    rest = np.ones(sheet.shape[:2], dtype=bool)
    for box, _ in items:
        rest[box[1]:box[3], box[0]:box[2]] = False
    kept, counts = np.unique(sheet[rest].reshape(-1, 4), axis=0, return_counts=True)
    mapping, items = _fit_items(kept, counts, limit, items)
    packed = sheet.reshape(-1, 4).view(np.uint32).reshape(-1)
    for old, new in mapping.items():
        packed[packed == np.asarray(old, dtype=np.uint8).view(np.uint32)[0]] = \
            np.asarray(new, dtype=np.uint8).view(np.uint32)[0]
    for box, pixels in items:
        sheet[box[1]:box[3], box[0]:box[2]] = pixels
    return sheet


class Fitter:
    """Shows pictures as a sheet texture can hold them in one box (what the game will show), quickly: the
    sheet is read once."""

    def __init__(self, template, box, image=None, keep=False):
        """``image``: the sheet's picture, when it has been read already. ``keep``: the picture now in the
        box stays on the sheet (it moves to another cell), so its colours stay in use."""
        import numpy as np
        self.box = tuple(box)
        self.limit = colour_limit(template)
        sheet = np.asarray(image if image is not None else sheet_image(template))
        rest = np.ones(sheet.shape[:2], dtype=bool)
        if not keep:
            rest[box[1]:box[3], box[0]:box[2]] = False
        self.kept, self.counts = np.unique(sheet[rest].reshape(-1, 4), axis=0, return_counts=True)

    def fit(self, image):
        import numpy as np
        from PIL import Image
        _, items = _fit_items(self.kept, self.counts, self.limit, [(self.box, _array(image, self.box))])
        return Image.fromarray(np.ascontiguousarray(items[0][1]), 'RGBA')


def _array(image, box):
    import numpy as np
    width, height = box[2] - box[0], box[3] - box[1]
    image = image.convert('RGBA')
    if image.size != (width, height):
        raise ValueError(f'The picture must be {width} x {height}.')
    return np.asarray(image)


def _close(first, second, tolerance=DRIFT):
    import numpy as np
    return first.shape == second.shape and (
        first.size == 0 or int(np.abs(first.astype(np.int32) - second.astype(np.int32)).max()) <= tolerance)


def same_picture(first, second):
    """Whether two pictures (or None: nothing drawn) show the same thing: equal, or apart by no more than the
    few levels that joining palette colours moves."""
    import numpy as np
    if first is None or second is None:
        return first is second
    return first.size == second.size and _close(np.asarray(first.convert('RGBA')), np.asarray(second.convert('RGBA')))


def fitted(template, box, image, sheet=None):
    """``image`` as the sheet ``template`` can hold it in ``box`` (what the game will show). ``sheet``: the
    sheet's picture, when it has been read already."""
    return Fitter(template, box, sheet).fit(image)


def fitter(art, kind, referee):
    """The Fitter for a new portrait / name picture of the referee, where the project puts it."""
    crop = art.target(kind, referee)
    return Fitter(art.sheets[crop.entry], crop.box, art.images.get(crop.entry), art.lent(kind, referee))


def _encode(sheet, template):
    from PIL import Image
    image = Image.fromarray(sheet, 'RGBA')
    if bytes(template[:4]) == b'TIM2':
        from koctool.conversion.image_conversion import image_to_texture
        usual, header = _usual(template)
        result = image_to_texture(image, 'koc2', template=usual)
        if header is not None:
            result = _own(result, header)
    else:
        from koctool.model.promotion_logos import write_piw
        result = write_piw(image, bytes(template))
    if sheet_image(result).tobytes() != image.tobytes():
        raise ValueError('The picture could not be stored exactly in this texture.')
    return result


def rebuild(template, original, cells, drafts):
    """The sheet texture ``template`` (the project's) with ``drafts`` ({box: picture}) in their boxes: same
    container, size and colour depth. ``cells``: every box of the sheet that holds a referee picture.

    While the rest of the sheet shows what the disc's texture ``original`` shows, the result is built from
    the disc's texture and the cells that differ from it. So putting the game's pictures back gives the
    disc's own bytes, and repeated edits never wear the other pictures (a full 256-colour palette joins
    colours that are all but identical to give a new picture some of its own: a move of a few levels)."""
    import numpy as np
    limit = colour_limit(template)
    current = np.asarray(sheet_image(template))
    wanted = {tuple(box): _array(image, box) for box, image in drafts.items()}
    disc = None
    if original is not None:
        try:
            disc = np.asarray(sheet_image(original))
        except Exception:
            disc = None
    if disc is not None and disc.shape == current.shape:
        outside = np.ones(current.shape[:2], dtype=bool)
        for box in cells:
            outside[box[1]:box[3], box[0]:box[2]] = False
        if _close(current[outside], disc[outside]):
            changed = []
            for box in sorted({tuple(box) for box in cells} | set(wanted)):
                target = wanted.get(box)
                if target is None:
                    target = current[box[1]:box[3], box[0]:box[2]]
                if not _close(_representable(target), disc[box[1]:box[3], box[0]:box[2]]):
                    changed.append((box, target))           # else the game's own picture: the disc's pixels
            if not changed:
                return bytes(original)
            return _encode(_compose(disc.copy(), limit, changed), template)
    # The sheet was edited elsewhere too: only place the new pictures.
    return _encode(_compose(current.copy(), limit, list(wanted.items())), template)


def settle(art, drafts):
    """Where the referees with a spare cell get their portraits from, once the pictures ``drafts``
    ({(entry, box): picture}; a new portrait of such a referee is under the spare cell) are in. Returns
    (the pictures for the sheets, {layout entry: its new bytes}).

    A referee whose portrait is the picture in the cell the game's layout shows keeps that sprite, and an
    empty spare cell: the disc's bytes. Any other portrait is in the spare cell, with the sprite on it. So a
    new portrait for the referee that cell belongs to leaves this referee's as it was."""
    pictures, layouts = dict(drafts), {}
    for referee, spare in art.spares.items():
        own, shared = (spare.own.entry, spare.own.box), (spare.shared.entry, spare.shared.box)
        if own not in drafts and shared not in drafts:
            continue
        sheet, disc = art.images.get(spare.own.entry), art.original_images.get(spare.own.entry)
        if sheet is None or disc is None:
            continue
        moved = art.portraits[referee] == spare.own
        there, lent = sheet.crop(spare.own.box), sheet.crop(spare.shared.box)
        wanted = drafts.get(own)
        if wanted is None:                      # the portrait the referee has now
            wanted = there if moved else lent
        if same_picture(wanted, drafts.get(shared, lent)):
            place, wanted = spare.shared, disc.crop(spare.own.box)
        else:
            place = spare.own
        if same_picture(wanted, there):
            pictures.pop(own, None)
        else:
            pictures[own] = wanted
        if (place == spare.own) != moved:
            layout = layouts.get(spare.layout, art.layouts[spare.layout])
            layouts[spare.layout] = point_sprite(layout, spare.offset, place.box, sheet.size,
                                                 art.original_layouts.get(spare.layout))
    return pictures, layouts


def stage(text, art, drafts, edits, files, editor='Referee Editor'):
    """Add the pictures ``drafts`` ({(entry, box): picture}) to a staging result: ``edits`` / ``files`` (archive
    edits and replaced files by ISO path) gain the text archive with the rebuilt sheet textures, and the
    screen layout where a referee's portrait moves to or from a spare cell (``settle``). ``text`` and ``art``
    are the freshly opened project's (``EditText``, ``read_art``); ``editor`` names who changed the entries."""
    from dataclasses import replace as updated
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.projects.project_replacements import ArchiveEdit
    drafts, layouts = settle(art, drafts)
    sheets = {}
    for (entry, box), picture in drafts.items():
        sheets.setdefault(entry, {})[tuple(box)] = picture
    changes = dict(edits[text.iso_key].replacements) if text.iso_key in edits else dict(text.replacements)
    touched = False

    def put(entry, data):
        item = prepare_replacement(text.document, entry, data, 'Match original', editor, text.game)
        if entry in changes:
            item = updated(changes[entry], data=item.data, uncomp_size=item.uncomp_size, comp_flag=item.comp_flag,
                           asset_data=item.asset_data, path=item.path)
        changes[entry] = item
    from koctool.model.stored_copies import copies
    for entry, pictures in sorted(sheets.items()):
        template = art.sheets[entry]
        data = rebuild(template, art.originals.get(entry), art.cells(entry), pictures)
        if data == template:
            continue
        put(entry, data)
        for other in copies(text.document, entry):      # KOC II holds these textures twice; both screens read them
            put(other, data)
        touched = True
    for entry, data in sorted(layouts.items()):
        if data != art.layouts[entry]:
            put(entry, data)
            touched = True
    if touched:
        edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
        files[text.iso_key] = build_archive(text.document, changes, text.game)
    return edits, files


# ------------------------------------------------------- from another game
# KOC II's portraits are cut out (transparent around the face, 126 x 126); Red's and Green's fill their 84 x 84
# cells, every face on the same slate backdrop. A portrait brought from one kind to the other is given what
# the game it goes to has: the backdrop or the cut-out, the size of its heads, and its colours.
#
# Five referees have the same photograph in Red and in KOC II (Hattori, Wada, Honaga, Tayama, Unno), so both
# were measured on the discs (2026-10-12):
#   Size. A head is 1.6 times as large in a KOC II cell as in a Red one, where the cell is 1.5 times: the
#   heads' outlines (KOC II's nine against Red's seven: width 1.58, neck 1.60, top of the head to the neck
#   1.60), and the five photographs laid over each other (1.52 to 1.67, the middle one 1.58). So a KOC II cell
#   shows the middle fifteen sixteenths of a Red cell, standing on its bottom edge (of 84 px: 78.75). Placed
#   so, Red's heads are where KOC II's are (top row 3 / 2, middle column 62.4 / 62.5, neck row 86 / 85).
#   Colours. Red's are cooler and darker: its skin is mauve (165, 114, 116) where KOC II's is tan (180, 130,
#   107), its white shirt bluish (216, 214, 235 for 232, 232, 232). Per channel, levels (gain, offset, gamma
#   of the 0..1 value) fitted on the pixels of the three photographs that are the same picture carry one onto
#   the other as well as a full matrix or a free curve does on a photograph left out of the fit.
#   Detail. Red's 84 px picture enlarged has seven tenths of the fine detail of KOC II's own picture of the
#   same photograph (what a 1.5 px blur takes away; Wada and Unno, each pair laid over to a quarter pixel:
#   0.72). No disc has a larger picture of these faces (every texture of the three was searched). Sharpened
#   within the subject (``CRISP``) it has 0.94, the detail still the photograph's own (its correlation with
#   the game's stays 0.86) and the colours as near the game's (14.5 levels for 14.2).
KEY = 24                        # how far from the backdrop's colour a pixel still is backdrop
SHOWN = 15 / 16                 # how much of a Red / Green cell a KOC II cell shows (its middle, from the bottom)
CRISP = (0.8, 1.0)              # sharpening of a Red / Green portrait enlarged for KOC II: radius (px), amount
LEVELS = ((1.10, -0.043, 0.88), (1.08, -0.013, 0.87), (0.99, 0.030, 1.12))     # Red / Green -> KOC II: R, G, B


def read_disc(path):
    """(serial, referee names, Art) of the KOC disc at ``path``: its Configuration-screen pictures as the
    disc has them."""
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model import referees
    from koctool.model.edit_text import EditText
    with IsoImage(path) as iso:
        serial = iso.serial
        art = read_art(EditText.open(iso, {}, {}), serial)
        if art is None:
            raise ValueError('This disc has no referee pictures.')
        executable = iso.read_entry(next(e for e in iso.entries if e.name == serial)) if serial == KOC2 else None
        names = tuple(referees.for_profile(serial).names(executable))
    return serial, names, art


def backdrop(art, size=None):
    """What is behind the faces of a game whose portraits fill their cells (Red / Green): a picture of
    ``size`` (default: the cell). None for a game whose portraits are cut out (KOC II).

    The backdrop is the same in every cell, a slate blue a few levels lighter towards the bottom left: its
    colour is taken where the cells show it (the top rows and the upper sides; per pixel the middle value of
    all cells, so hair does not count) and continued as an even gradient under the faces."""
    import numpy as np
    from PIL import Image
    crops = art.disc_portraits or art.portraits
    cells = [art.raw('portrait', n, original=True) for n in range(len(crops))]
    cells = [np.asarray(cell.convert('RGBA')).astype(np.float32) for cell in cells if cell is not None]
    cells = [cell for cell in cells if cell.shape == cells[0].shape]
    if not cells:
        return None
    stack = np.stack(cells)
    height, width = stack.shape[1:3]
    if float(np.median(stack[:, :3, :3, 3])) < 128:
        return None
    middle = np.median(stack, axis=0)
    points = [(x, y) for y in range(6) for x in range(width)]
    points += [(x, y) for y in range(6, int(height * 0.55)) for x in (0, 1, 2, width - 3, width - 2, width - 1)]
    xs, ys = np.asarray(points).T
    design = np.stack([np.ones(len(points)), xs / (width - 1), ys / (height - 1)], axis=1)
    slopes = np.linalg.lstsq(design, middle[ys, xs, :3], rcond=None)[0]
    wide, high = size or (width, height)
    gx, gy = np.meshgrid(np.arange(wide) / max(1, wide - 1), np.arange(high) / max(1, high - 1))
    colours = slopes[0] + gx[..., None] * slopes[1] + gy[..., None] * slopes[2]
    pixels = np.dstack([np.clip(np.rint(colours), 0, 255), np.full((high, wide), 255.0)]).astype(np.uint8)
    return Image.fromarray(pixels, 'RGBA')


def cut_out(picture, back, tolerance=KEY):
    """``picture`` (a portrait filling its cell) with the backdrop ``back`` around the subject made
    transparent: what is the backdrop's colour and reaches the picture's top or sides (the bottom edge is the
    subject's: started from there too, dark folds of a shirt on the bottom row were cut away as backdrop).
    The subject's rim fades over the pixels that are part backdrop."""
    from collections import deque
    import numpy as np
    from PIL import Image
    pixels = np.asarray(picture.convert('RGBA')).copy()
    behind = np.asarray(back.convert('RGBA').resize(picture.size) if back.size != picture.size else back.convert('RGBA'))
    distance = np.sqrt(((pixels[..., :3].astype(np.float32) - behind[..., :3].astype(np.float32)) ** 2).sum(-1))
    height, width = distance.shape
    like = distance <= tolerance
    gone = np.zeros_like(like)
    queue = deque()
    queue.extend((x, 0) for x in range(width))
    for y in range(height):
        queue.extend(((0, y), (width - 1, y)))
    while queue:
        x, y = queue.popleft()
        if not (0 <= x < width and 0 <= y < height) or gone[y, x] or not like[y, x]:
            continue
        gone[y, x] = True
        queue.extend(((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)))
    # The rim: kept pixels next to the removed backdrop, the more see-through the nearer its colour.
    beside = np.zeros_like(gone)
    beside[1:, :] |= gone[:-1, :]
    beside[:-1, :] |= gone[1:, :]
    beside[:, 1:] |= gone[:, :-1]
    beside[:, :-1] |= gone[:, 1:]
    rim = beside & ~gone
    alpha = pixels[..., 3].astype(np.float32)
    alpha[rim] *= np.clip((distance[rim] - tolerance * 0.5) / (tolerance * 2.5), 0.2, 1.0)
    pixels[..., 3] = np.rint(alpha).astype(np.uint8)
    pixels[gone] = 0
    return Image.fromarray(pixels, 'RGBA')


def _scaled(picture, size):
    """An RGBA picture at ``size`` (the colours weighted by their opacity, so a cut-out's edge keeps its
    colour)."""
    from PIL import Image
    if picture.size == tuple(size):
        return picture
    return picture.convert('RGBa').resize(tuple(size), Image.Resampling.LANCZOS).convert('RGBA')


def _toned(picture, back=False):
    """``picture`` (of Red / Green) in the colours KOC II's portraits have (``LEVELS``); ``back``: one of
    KOC II in Red's and Green's."""
    from PIL import Image
    tables = []
    for gain, offset, gamma in LEVELS:
        for level in range(256):
            if back:
                value = min(1.0, max(0.0, (level / 255 - offset) / gain)) ** (1 / gamma)
            else:
                value = offset + gain * (level / 255) ** gamma
            tables.append(min(255, max(0, round(255 * value))))
    red, green, blue, alpha = picture.convert('RGBA').split()
    return Image.merge('RGBA', (*Image.merge('RGB', (red, green, blue)).point(tables).split(), alpha))


def _closer(picture, size):
    """A portrait that fills its cell (Red / Green) as near as KOC II shows its heads: the part of the cell a
    KOC II cell shows (``SHOWN``: its middle, standing on the bottom edge), at ``size``."""
    from PIL import Image
    wide, high = picture.size
    side = wide * (1 - SHOWN) / 2
    return picture.convert('RGBa').resize(tuple(size), Image.Resampling.LANCZOS,
                                          box=(side, high * (1 - SHOWN), wide - side, high)).convert('RGBA')


def _further(picture, size):
    """A cut-out portrait (KOC II) as far as Red and Green show their heads: at ``size`` it takes the part of
    the cell a KOC II cell shows, the rest left clear. Where the shoulders reach the picture's sides they
    are continued to the cell's sides (a Red cell shows a little more of them)."""
    from PIL import Image
    wide, high = picture.size
    side, over = wide * (1 / SHOWN - 1) / 2, high * (1 / SHOWN - 1)
    left, top = -int(-side // 1), -int(-over // 1)
    room = Image.new('RGBA', (wide + 2 * left, high + top), (0, 0, 0, 0))
    room.paste(picture, (left, top))
    for x in range(left):
        room.paste(picture.crop((0, 0, 1, high)), (x, top))
        room.paste(picture.crop((wide - 1, 0, wide, high)), (left + wide + x, top))
    return room.convert('RGBa').resize(tuple(size), Image.Resampling.LANCZOS,
                                       box=(left - side, top - over, left + wide + side, top + high)).convert('RGBA')


def _crisp(picture, radius, amount):
    """A cut-out sharpened within its subject: every pixel is moved away from the blurred picture by
    ``amount`` of what they differ. The blur counts the subject's pixels only, by their opacity, so nothing
    of the clear surround comes into the rim."""
    import numpy as np
    from PIL import Image, ImageFilter
    soft = picture.convert('RGBa').filter(ImageFilter.GaussianBlur(radius)).convert('RGBA')
    sharp = np.asarray(picture).astype(np.float32)
    sharp[..., :3] += amount * (sharp[..., :3] - np.asarray(soft)[..., :3])
    sharp[sharp[..., 3] == 0] = 0
    return Image.fromarray(np.clip(np.rint(sharp), 0, 255).astype(np.uint8), 'RGBA')


def portrait_between(picture, size, source, target):
    """A portrait of another game (``source``: that game's Art) as the game of ``target`` shows portraits:
    the cell's size; from a game whose portraits fill their cells to one whose are cut out, cut out of the
    other game's backdrop, its head as large and its colours as this game has them, and sharpened to the
    detail this game's larger pictures have; the other way, the reverse, on this game's backdrop."""
    picture = picture.convert('RGBA')
    theirs, ours = backdrop(source), backdrop(target, size)
    if theirs is not None and ours is None:
        return _crisp(_closer(_toned(cut_out(picture, theirs)), size), *CRISP)
    if ours is not None and theirs is None:
        ours.alpha_composite(_further(_toned(picture, back=True), size))
        return ours
    return _scaled(picture, size)


# -------------------------------------------------------------- new pictures
def portrait_from(image, size):
    """A picture cut to fill a portrait cell: scaled to cover it, centred."""
    from PIL import Image, ImageOps
    image = ImageOps.exif_transpose(image).convert('RGBA')
    return ImageOps.fit(image, size, Image.Resampling.LANCZOS, centering=(0.5, 0.35))


def picture_from(image, size):
    """A picture placed whole in a name box: reduced to fit (never enlarged), left and vertically centred."""
    from PIL import Image, ImageOps
    image = ImageOps.exif_transpose(image).convert('RGBA')
    bounds = image.getchannel('A').getbbox()
    canvas = Image.new('RGBA', size, (0, 0, 0, 0))
    if bounds is None:
        return canvas
    image = image.crop(bounds)
    scale = min(1.0, size[0] / image.width, size[1] / image.height)
    if scale < 1.0:
        image = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))),
                             Image.Resampling.LANCZOS)
    canvas.paste(image, (0, (size[1] - image.height) // 2))
    return canvas


_FONTS = {}


def left_align_referee_name(picture):
    """Place the complete KOC II name, including its outline, at the usual one-pixel inset."""
    from PIL import Image
    bounds = picture.getchannel('A').getbbox()
    if bounds is None:
        return picture
    left, top, right, bottom = bounds
    inset = min(1, picture.width - (right - left))
    if left == inset:
        return picture
    result = Image.new('RGBA', picture.size)
    result.paste(picture.crop(bounds), (inset, top))
    return result


def name_into(picture, size, start=None, edge=None, solid=255):
    """Another name picture in a name box of ``size``: as it is where the box is as large, else with its
    glyphs where they were (narrowed only when they are wider than the box). For a name of another game:
    ``start``, the column this game's glyphs begin at, ``edge``, the width of this game's dark outline
    (KOC II draws one, Red and Green do not): the glyphs are given that outline, or lose their own; and
    ``solid``, how opaque this game's opaque pixels are."""
    from PIL import Image
    picture = picture.convert('RGBA')
    if edge is not None:
        picture = _whites(picture)
    elif picture.size == tuple(size):
        return picture
    width, height = size
    canvas = Image.new('RGBA', size, (0, 0, 0, 0))
    bounds = picture.getchannel('A').getbbox()
    if bounds is None:
        return canvas
    left, right = bounds[0], bounds[2]
    glyphs = picture.crop((left, 0, right, picture.height))
    if glyphs.height != height:                 # a line of another height: scaled to this one
        glyphs = _scaled(glyphs, (max(1, round(glyphs.width * height / glyphs.height)), height))
    if start is not None:
        left = start
    left = min(left, max(0, width - glyphs.width))
    if glyphs.width > width - left:
        glyphs = _scaled(glyphs, (max(1, width - left), height))
    canvas.alpha_composite(glyphs, (left, 0))
    if edge is not None:
        import numpy as np
        fill = np.asarray(canvas.getchannel('A')).astype(np.float32) / 255.0
        fill = np.where(fill < 24 / 255.0, 0.0, fill)       # (the faint fringe that scaling leaves: no glyph)
        canvas = _lettering(fill, _outlined(fill, edge) if edge else fill, edge, solid)
    return canvas


def _whites(picture):
    """The white glyphs of a name picture alone (their coverage as opacity): without a dark outline."""
    import numpy as np
    from PIL import Image
    pixels = np.asarray(picture.convert('RGBA'))
    cover = np.minimum(pixels[..., :3].min(-1), pixels[..., 3])
    cover = np.where(cover < 24, 0, cover).astype(np.uint8)
    white = np.full(pixels.shape[:2] + (3,), 255, dtype=np.uint8)
    return Image.fromarray(np.dstack([white, cover]), 'RGBA')


def _grown(cover, radius):
    """A coverage (0-1) spread ``radius`` pixels every way: the glyphs with their outline."""
    import numpy as np
    from PIL import Image, ImageFilter
    image = Image.fromarray(np.rint(np.clip(cover, 0, 1) * 255).astype(np.uint8), 'L')
    image = image.filter(ImageFilter.MaxFilter(2 * radius + 1))
    return np.asarray(image).astype(np.float32) / 255.0


SPREAD = 0.15           # the outline reaches this much further than its whole pixels (KOC II: 2.15)
ROUND = 1.5             # how round the outline is: 2 a circle, 1 a diamond (the game's is between)


def _outlined(fill, edge):
    """White glyphs (their coverage, 0-1) with the dark outline the game draws round them: opaque up to
    ``edge`` pixels from the glyphs, fading out over the next. The distance is taken from the coverage: a
    part-covered pixel is an edge set back by what it lacks; aslant it counts for a little more than on a
    circle (``ROUND``). Fitted to KOC II's names through the whole making of a name: of the pixels of
    their outlines' rims 9 in 10 come out at the game's own opacity, the rest one step of its three away,
    as many heavier as lighter."""
    import numpy as np
    height, width = fill.shape
    reach = int(edge) + 2
    wide = np.zeros((height + 2 * reach, width + 2 * reach), np.float32)
    wide[reach:reach + height, reach:reach + width] = fill
    lit = wide > 0.02
    body = np.zeros_like(fill)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            far = (abs(dx) ** ROUND + abs(dy) ** ROUND) ** (1.0 / ROUND)
            if far > edge + SPREAD + 1.0:
                continue
            part = wide[reach + dy:reach + dy + height, reach + dx:reach + dx + width]
            near = np.clip(edge + SPREAD + part - far, 0.0, 1.0)
            np.maximum(body, np.where(lit[reach + dy:reach + dy + height, reach + dx:reach + dx + width], near, 0.0),
                       out=body)
    return np.maximum(body, fill)


def _lettering(fill, body, edge, solid=255):
    """White glyphs (``fill``: their coverage, 0-1) as the game draws them: on their dark outline (``body``:
    glyphs and outline) when the game has one (``edge`` > 0), else on nothing. ``solid``: the opacity of
    the game's opaque pixels (KOC II's textures stop at 246), so that the picture is made of the game's own
    colours."""
    import numpy as np
    from PIL import Image
    fill = np.clip(fill, 0.0, 1.0)
    if edge > 0:
        body = np.clip(np.maximum(body, fill), 0.0, 1.0)
        share = np.divide(fill, body, out=np.zeros_like(fill), where=body > 0)[..., None]
        colour = share * 255.0 + (1.0 - share) * np.asarray(EDGE[:3], dtype=np.float32)
        alpha = body
    else:
        colour = np.full(fill.shape + (3,), 255.0, dtype=np.float32)
        alpha = fill
    pixels = np.dstack([np.rint(colour), np.rint(alpha * float(solid))]).astype(np.uint8)
    pixels[pixels[..., 3] == 0] = 0
    return Image.fromarray(pixels, 'RGBA')


def _font(size, face=None):
    """A gothic font at ``size``: the file ``face`` of the Windows font folder, else the first of ``FONTS``
    there is."""
    key = (face, size)
    font = _FONTS.get(key)
    if font is None:
        import os
        from pathlib import Path
        from PIL import ImageFont
        folder = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
        for name in ((face,) if face else ()) + FONTS:
            try:
                font = ImageFont.truetype(str(folder / name), size)
                break
            except OSError:
                continue
        else:
            font = ImageFont.load_default(size=size)
        _FONTS[key] = font
    return font


def faces():
    """The files of ``FONTS`` this computer has."""
    import os
    from pathlib import Path
    folder = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    return tuple(name for name in FONTS if (folder / name).is_file())


def _ink(picture):
    """(rows, columns) holding the white glyph fill of a name picture."""
    import numpy as np
    pixels = np.asarray(picture.convert('RGBA')).astype(np.int32)
    ink = (pixels[..., :3].min(-1) > 150) & (pixels[..., 3] > 128)
    return np.flatnonzero(ink.any(1)), np.flatnonzero(ink.any(0))


@dataclass(frozen=True)
class NameStyle:
    """How the game writes names in a box of one size: where, how tall, how wide, with what face and weight,
    and on what dark outline."""
    left: int               # first column of the glyphs
    top: int                # first row of a full-height glyph
    font_size: int
    stretch: float          # the game's glyph width against the font's
    edge: int = 0           # how far the game's dark outline reaches from its glyphs, in pixels (0: none)
    weight: float = 0.0     # how much heavier than the face the game's strokes are, in pixels
    face: str = ''          # the font file (of the Windows font folder) nearest the game's lettering
    origin: float = None    # where the pen starts (the glyphs begin a side bearing later); None: at ``left``
    rise: float = None      # the row of the font's ascender line; None: from ``top`` and the kanji's height
    outline: float = None   # the outline as drawn, in pixels (the amount of dark that matches the game's)
    glyphs: object = None   # the game's own drawings of characters (Glyphs), where the disc has them
    solid: int = 255        # the opacity of the game's opaque pixels
    colours: tuple = ()     # the colours the game's own names are made of (r, g, b, a); () when not measured
    bottom: int = 0         # the row after the last of a full-height glyph (0: not measured)
    lift: int = 0           # rows higher than these lines the name is set (KOC II's ring names: one)
    narrow: bool = False    # half-width characters keep their own width, written by the face (KOC II's venue
    #                         names: their brackets); else they are set as the game's full-width drawings


WEIGHTS = (0.0, 0.25, 0.5)
RIM = 0.25              # the outline is drawn this much wider than it reaches from the game's glyphs
FINE = 4                # names are drawn this many times larger, then reduced (smooth edges)


def _reach(picture):
    """How far the opaque dark outline of a name picture reaches from its glyphs, in pixels (0: none)."""
    import numpy as np
    pixels = np.asarray(picture.convert('RGBA')).astype(np.int32)
    solid = pixels[..., 3] > 128
    glyph = (pixels[..., :3].min(-1) > 40) & solid
    dark = (pixels[..., :3].max(-1) < 60) & solid
    if dark.sum() * 4 < glyph.sum():
        return 0
    cover = glyph.astype(np.float32)
    for radius in range(1, 5):
        if not (dark & (_grown(cover, radius) < 0.5)).any():
            return radius
    return 4


def _amounts(picture):
    """(full white, part white, dark outline) pixels of a name picture. White is counted by how much of the
    pixel the glyph covers, whether the texture shows that as grey (KOC II) or as opacity (Red / Green)."""
    import numpy as np
    pixels = np.asarray(picture.convert('RGBA')).astype(np.int32)
    cover = np.minimum(pixels[..., :3].min(-1), pixels[..., 3])
    return (int((cover > 240).sum()), int(((cover > 100) & (cover <= 240)).sum()),
            int(((pixels[..., :3].max(-1) < 60) & (pixels[..., 3] > 128)).sum()))


def name_style(size, samples=(), glyphs=None):
    """The style of the game's own name pictures of ``size``, measured from ``samples``: (text, picture) of
    names the game draws there. ``glyphs``: the game's own drawings of characters (``name_glyphs``), which a
    name is set from where the game has drawn its characters; the face writes the others.

    Their glyphs' usual left edge, top and height place the writing, and the reach of their dark outline
    says whether the game draws one. The face (the first of ``FONTS`` this computer has) is lined up with
    them: the em whose writing of those names is as tall as the game's, the stretch that makes it as wide,
    the pen origin and ascender row that put it where the game's is. Its weight is the one that leaves the
    game's own amounts of full and part white, as the texture's colours will show the name."""
    from dataclasses import replace as changed
    import numpy as np
    from PIL import Image
    width, height = size
    measured = []
    for text, picture in samples:
        if picture is None or picture.size != size or not (text or '').strip():
            continue
        rows, columns = _ink(picture)
        if len(rows) and len(columns):
            measured.append((''.join(text.split()), int(columns[0]), int(rows[0]), int(rows[-1]) + 1,
                             int(columns[-1]) + 1, picture))
    if not measured:
        return NameStyle(4, round(height * 0.16), max(6, round(height * 0.75)), 1.0, glyphs=glyphs)

    def middle(values):
        values = sorted(values)
        return values[len(values) // 2]
    left, top = middle(m[1] for m in measured), middle(m[2] for m in measured)
    glyph = max(6, middle(m[3] for m in measured) - top)
    edge = middle(_reach(m[5]) for m in measured)
    face = (faces() or ('',))[0]

    def box(text, em):
        return [value / FINE for value in _font(em * FINE, face).getbbox(text, anchor='la')]
    em = min(range(max(6, glyph - 3), glyph + 6), key=lambda e: middle(
        abs((m[3] - m[2]) - (box(m[0], e)[3] - box(m[0], e)[1])) for m in measured))
    boxes = [box(m[0], em) for m in measured]
    ratios = [(m[4] - m[1]) / (b[2] - b[0]) for m, b in zip(measured, boxes) if m[4] < width - 1 and b[2] > b[0]]
    stretch = min(1.2, max(0.7, middle(ratios))) if ratios else 1.0
    origin = float(np.median([m[1] - b[0] * stretch for m, b in zip(measured, boxes)]))
    rise = float(np.median([m[2] - b[1] for m, b in zip(measured, boxes)]))
    solid = max(int(m[5].convert('RGBA').getchannel('A').getextrema()[1]) for m in measured)
    style = NameStyle(left, top, em, stretch, edge, 0.0, face, origin, rise, edge + RIM if edge else 0.0,
                      solid=solid, bottom=middle(m[3] for m in measured))
    # A handful of the names, spread over the list, is enough to weigh the strokes by. A written name is
    # judged as the texture will show it: in the colours the game's names are made of.
    few = [measured[round(n * (len(measured) - 1) / 4)] for n in range(5)] if len(measured) > 5 else measured
    wanted = np.asarray([_amounts(m[5])[:2] for m in few], dtype=np.float64).sum(0)
    colours = np.unique(np.vstack([np.asarray(m[5].convert('RGBA')).reshape(-1, 4) for m in measured]), axis=0)

    def off(candidate):
        got = np.zeros(2)
        for m in few:
            fill, body = _coverage(m[0], size, candidate)
            shown = _nearest(_representable(np.asarray(_lettering(fill, body, edge, solid))), colours)
            got += _amounts(Image.fromarray(np.ascontiguousarray(shown), 'RGBA'))[:2]
        return float((np.abs(got - wanted) / np.maximum(1.0, wanted)).sum())
    style = min((changed(style, weight=value) for value in WEIGHTS), key=off)
    style = changed(style, colours=tuple(tuple(int(v) for v in colour) for colour in colours))
    # Written so, the names begin where the font's outlines do; the game's begin where its pixels are lit.
    # The usual difference is taken out, so a written name starts on the game's column and row.
    def lit(m):
        return _coverage(m[0], size, style, False)[0] > 150 / 255
    wider = []
    for m in few:
        columns = np.flatnonzero(lit(m).any(0))
        if len(columns) > 1 and m[4] < width - 1:
            wider.append((m[4] - m[1]) / (int(columns[-1]) + 1 - int(columns[0])))
    if wider:
        style = changed(style, stretch=min(1.2, max(0.7, style.stretch * middle(wider))))
    across, down = [], []
    for m in few:
        shown = lit(m)
        if shown.any():
            across.append(m[1] - int(np.flatnonzero(shown.any(0))[0]))
            down.append(m[2] - int(np.flatnonzero(shown.any(1))[0]))
    if across:
        style = changed(style, origin=style.origin + middle(across), rise=style.rise + middle(down))
    return changed(style, glyphs=glyphs)


def _snug(mask, top, bottom):
    """A character's fine mask fitted to the rows of the game's glyphs (``top`` to ``bottom``, fine rows).

    The face's characters are a little taller than the game's: a kanji written by it starts a part of a
    row above the game's kanji, with a faint row where the game's start with a whole row of white. A
    character that reaches, within three quarters of a row, both the first and the last row of the game's
    full-height glyphs is drawn from exactly the one to exactly the other; one that reaches only one of
    them is moved onto it; others (kana, 一) are left where the face puts them. Its first level stroke is
    then put on a whole row (``_levelled``) and a short tick over that made as tall as the game's
    (``_ticked``)."""
    from PIL import Image
    box = mask.getbbox()
    if box is None:
        return mask
    first, last = box[1], box[3]
    reach = round(0.75 * FINE)
    at_top, at_bottom = abs(first - top) <= reach, abs(last - bottom) <= reach
    if not (at_top or at_bottom):
        return mask
    ink = mask.crop((0, first, mask.width, last))
    if at_top and at_bottom:
        if (first, last) != (top, bottom):
            ink = ink.resize((mask.width, bottom - top), Image.Resampling.LANCZOS)
        first = top
    else:
        first = top if at_top else bottom - (last - first)
    out = Image.new('L', mask.size, 0)
    out.paste(ink, (0, first))
    return _ticked(_levelled(out, top)) if at_top else out


def _stroke(mask):
    """(first row, the row the first level stroke starts on, the row after it, the row after the last,
    left, right, ink) of a fine mask whose first wide rows (six tenths of the character's width) are within
    five rows of its top; else None."""
    import numpy as np
    box = mask.getbbox()
    if box is None:
        return None
    left, first, right, last = box
    ink = np.asarray(mask.crop(box)) >= 128
    wide = ink.sum(1) >= 0.6 * (right - left)
    rows = np.flatnonzero(wide)
    if not len(rows) or rows[0] > 5 * FINE:
        return None
    start = end = int(rows[0])
    while end < len(wide) and wide[end]:
        end += 1
    return first, first + start, first + end, last, left, right, ink


def _levelled(mask, top):
    """A character's fine mask with its first level stroke on a whole row.

    The game draws the white line near the top of a kanji on one row. The face's falls between rows
    (廣's from three quarters down row 6: a faint row and a white one, which stood a row below the white
    line of 戸 beside it). Where the character starts with the stroke itself, the stroke goes on the row
    after the top row, where the game's such kanji have theirs (戸 国 西 回 ...: a faint pixel row, then
    the white line). Where a tick or the top of another part stands over it, its upper edge goes up to the
    row boundary, and what stands over it with it.

    The rows under the stroke are not drawn again longer (the strokes inside the character would fall
    between rows and go grey): they stay, and the upright strokes that hang from the stroke are made that
    much longer or shorter. Tried on the kanji the game draws itself: written so, the stroke is on the row
    of the game's own drawing for 68 of 105 (50 before; a row low for 2, 20 before).

    One case apart: a close-set character (廣: its level strokes a row apart) whose stroke goes up more
    than half a row. Its rows left, two dark rows stood under 廣's line where the face has one and the
    character's other rooms are one. There the rows under the stroke go up one whole row with it, down to
    the character's feet: what is under its last level stroke stays where it is, and its strokes are made
    a row longer. It is the user's wish for 廣, not the game's way (two rows stand under the line of its
    own 戸 原 京), so it is kept to that case: the room under the stroke and the middle one of the others
    a row and a quarter at the most in the face, three rooms or more, and feet to take the row up. None of
    the 212 kanji the game draws would be touched if it were written (tried wider, on every character
    whose stroke goes up half a row: 26 of 34 came out less like the game's own drawing, 6 more)."""
    import numpy as np
    from PIL import ImageChops
    found = _stroke(mask)
    if found is None:
        return mask
    first, start, end, last, left, right, ink = found
    to = top + FINE if start - first < FINE // 2 else (start // FINE) * FINE
    shift = to - start
    end += 1                                        # (the stroke's soft lower edge goes with it)
    if shift == 0 or last - end < 4 * FINE:
        return mask
    above = max(0, first - 2 * FINE)
    width = mask.width
    out = mask.copy()
    out.paste(0, (0, above, width, max(end, end + shift)))
    out.paste(mask.crop((0, above, width, end)), (0, above + shift))
    if shift > 0:
        return out
    feet = None
    if -shift > FINE // 2:                          # the level strokes, the rooms between them, and the feet
        wide = [bool(on) for on in ink.sum(1) >= 0.6 * (right - left)] + [False]
        edges = [row for row in range(len(wide)) if wide[row] != (row > 0 and wide[row - 1])]
        strokes = list(zip(edges[::2], edges[1::2]))
        rooms = [b[0] - a[1] for a, b in zip(strokes, strokes[1:])]
        thick = [stroke for stroke in strokes if stroke[1] - stroke[0] >= 3]    # (one wide row of slanting feet is none)
        under = first + thick[-1][1] + 1 if thick else 0                        # (past its soft lower edge)
        close = len(rooms) > 2 and rooms[0] <= FINE + 1 and float(np.median(rooms[1:])) <= FINE + 1
        if close and under > end + 2 * FINE and last - under >= 2 * FINE:
            feet = under
    if feet is None:                                # the room left under the stroke: the row under it, again
        row = mask.crop((0, end, width, end + 1))
        for at in range(end + shift, end):
            out.paste(row, (0, at))
        return out
    # The rows from the stroke to the feet, a whole row higher; the stroke's soft edge and their first row
    # share a fine row. The room that leaves over the feet: the feet's first row, again.
    out.paste(0, (0, end + shift, width, feet))
    out.paste(mask.crop((0, end, width, feet)), (0, end - FINE))
    meet = end - 1 + shift
    out.paste(ImageChops.lighter(out.crop((0, meet, width, meet + 1)), mask.crop((0, end - 1, width, end))), (0, meet))
    row = mask.crop((0, feet, width, feet + 1))
    for at in range(feet - FINE, feet):
        out.paste(row, (0, at))
    return out


SHORT = 2               # rows a tick stands above its stroke at the least


def _ticked(mask):
    """A character's fine mask with the short tick it starts with made ``SHORT`` rows tall.

    Some kanji start with a tick in the middle over their first level stroke (亠 宀 广). The game's 亠
    stands two rows or more over the stroke (京 交: two white pixels; 文 方: three); the face draws most
    two and a half rows tall (京 交 完), but 广 short: 廣's is one and three quarters, of which one pixel
    showed over the stroke, and the outline over it made a bump one pixel high where the game's is two. A
    tick is the narrow part in the middle of the character above its first level stroke; a shorter one is
    drawn again as much higher as it lacks, over itself. (Of the 212 kanji the game draws itself, only 高
    would be touched by this if it were written.)"""
    import numpy as np
    from PIL import ImageChops
    found = _stroke(mask)
    if found is None:
        return mask
    first, start, end, last, left, right, ink = found
    stands = start - first                          # fine rows from the top to the stroke
    lift = SHORT * FINE - stands
    if stands < FINE // 2 or lift <= 0 or first < lift:
        return mask                                 # no tick, or a tall one
    columns = np.flatnonzero(ink[:stands].any(0))
    width = right - left
    if columns[-1] + 1 - columns[0] > 0.25 * width or columns[0] < 0.3 * width or columns[-1] >= 0.7 * width:
        return mask                                 # not narrow, or not in the middle (the top of a radical)
    a, b = left + int(columns[0]) - 1, left + int(columns[-1]) + 2
    tick = mask.crop((a, first, b, start))
    out = mask.copy()
    out.paste(ImageChops.lighter(out.crop((a, first - lift, b, start - lift)), tick), (a, first - lift))
    return out


def _coverage(text, size, style, outline=True, snug=False):
    """(fill, body): how much of each pixel of the box the white glyphs of ``text`` cover, and the glyphs
    with their outline (0-1 arrays), written as ``style`` says. Too long a name is narrowed to fit.
    ``outline`` False: the glyphs alone (body is fill). ``snug``: one character, fitted to the rows of the
    game's glyphs (``_snug``)."""
    import numpy as np
    from PIL import Image, ImageDraw
    width, height = size
    fill, body = np.zeros((height, width), np.float32), np.zeros((height, width), np.float32)
    text = (text or '').strip()
    if not text:
        return fill, body
    font = _font(style.font_size * FINE, style.face or None)
    around = style.edge if style.outline is None else style.outline
    heavy = round(style.weight * FINE)
    outer = round((style.weight + around) * FINE)
    pad = outer + FINE
    extent = font.getbbox(text, anchor='la')
    if style.rise is None:                          # the kanji's top on the glyphs' top row
        rise = style.top - font.getbbox('国', anchor='la')[1] / FINE
    else:
        rise = style.rise
    stretch = style.stretch
    origin = style.left - extent[0] / FINE * stretch if style.origin is None else style.origin
    wide = max(1, extent[2] + 2 * pad)
    start = max(0, round(origin - pad * stretch / FINE))
    target = max(1, min(width - start, round(wide * stretch / FINE)))       # (too long: narrowed to the box)
    for layer, spread in ((fill, heavy), (body, outer)) if outline else ((fill, heavy),):
        mask = Image.new('L', (wide, height * FINE), 0)
        ImageDraw.Draw(mask).text((pad, round(rise * FINE)), text, font=font, fill=255, anchor='la',
                                  stroke_width=spread, stroke_fill=255)
        if snug and style.bottom > style.top:
            mask = _snug(mask, style.top * FINE, style.bottom * FINE)
        small = np.asarray(mask.resize((target, height), Image.Resampling.BOX)).astype(np.float32) / 255.0
        layer[:, start:start + target] = small
    return fill, np.maximum(body, fill)


def render_name(text, size, style, *, compact_gap=None, latin_glyphs=None):
    """``text`` written like the game's name pictures of ``size``: white gothic glyphs of the face, place,
    proportions and weight ``style`` says, on the game's dark outline where it draws one. Where the disc
    has the game's own drawings of characters (``style.glyphs``), the name is set from those, on the game's
    pitch, and the face writes only the characters the game never drew. A name too long for the box is
    narrowed to fit. The picture is made of the colours of the game's own names (``style.colours``)."""
    if style.glyphs is not None:
        fill = _set(text, size, style, lent=latin_glyphs, compact_gap=compact_gap)
        if style.lift:
            fill = _lifted(fill, style.lift)
        body = _outlined(fill, style.edge) if style.edge else fill
    else:
        fill, body = _coverage(text, size, style)
        if style.lift:
            fill, body = _lifted(fill, style.lift), _lifted(body, style.lift)
    return _shown(fill, body, style)


def _lifted(cover, rows):
    """A coverage picture set ``rows`` higher (what leaves the top is lost; the bottom is clear)."""
    import numpy as np
    out = np.zeros_like(cover)
    if rows < cover.shape[0]:
        out[:cover.shape[0] - rows] = cover[rows:]
    return out


def _shown(fill, body, style):
    """Glyphs (and their outline) as the game's name pictures show them: in the colours the game's own
    names are made of, so that the sheet's palette gets nothing new."""
    picture = _lettering(fill, body, style.edge, style.solid)
    if style.colours:
        import numpy as np
        from PIL import Image
        colours = np.asarray(style.colours, dtype=np.uint8)
        shown = _nearest(_representable(np.asarray(picture)), colours)
        picture = Image.fromarray(np.ascontiguousarray(shown), 'RGBA')
    return picture


# ------------------------------------------------------- the game's own glyphs
GLYPHS = 'name_glyphs.json'
_TABLES = None


def _white(picture):
    """How much of each pixel the white glyphs of a texture cover (0-1)."""
    import numpy as np
    pixels = np.asarray(picture.convert('RGBA')).astype(np.float32)
    return np.minimum(pixels[..., :3].min(-1), pixels[..., 3]) / 255.0


def glyph_mark(cell):
    """A check number of a glyph's drawing (its solid pixels): the disc's texture must still hold it."""
    import zlib
    import numpy as np
    return zlib.crc32(np.packbits(np.asarray(cell) > 0.5).tobytes())


def _forms(char):
    """The character and the other forms it may be drawn under: full-width for a half-width one."""
    import unicodedata
    forms = [char]
    if '!' <= char <= '~':
        forms.append(chr(ord(char) + 0xFEE0))
    whole = unicodedata.normalize('NFKC', char)
    if len(whole) == 1 and whole != char:
        forms.append(whole)
        if '!' <= whole <= '~':
            forms.append(chr(ord(whole) + 0xFEE0))
    return forms


class Glyphs:
    """The game's own drawings of characters, in the lettering of its name pictures.

    The game sets a name from drawings of one size (``wide`` x ``height``), ``pitch`` apart from column
    ``left`` of the name's box, and a character is drawn the same pixel for pixel wherever it stands. The
    same drawings stand in other textures of the disc: ``where`` says where each character's is
    (name_glyphs.json: texture, column, row, the rows it fills, a check number of that cut, how many
    columns right of its cell the cut stands, and the columns of the cut that are the character's own: a
    neighbour's edge may reach into it; for a drawing wider than the cell (W), how many columns the cut
    takes). A drawing is cut from the disc's own texture when it is first needed; a texture that no longer
    holds it (a translated disc) has no drawing of that character.

    A character this game never drew is written with the face (``_set``)."""

    MARGIN = 2                          # a drawing may stand this many columns aside of its cell

    def __init__(self, table, read):
        self.left, self.pitch = int(table['left']), int(table['pitch'])
        self.wide, self.height = int(table['wide']), int(table['height'])
        self.where = table['glyphs']
        self.read = read
        self._sheets, self._cells = {}, {}
        self._capitals = None

    def _sheet(self, entry):
        """(white, floor) of a texture of the disc: how much white each pixel holds, and how much of that
        its dark outline holds (most textures' outline is black: nothing; a few are dark grey, which
        would stand round a drawing cut from them as a faint white, and widen the outline made for it)."""
        import numpy as np
        if entry not in self._sheets:
            try:
                pixels = np.asarray(self.read(entry).convert('RGBA'))
                low = pixels[..., :3].min(-1)
                dark = low[(pixels[..., 3] > 200) & (low < 90)]
                floor = float(np.bincount(dark, minlength=90).argmax()) / 255.0 if len(dark) else 0.0
                self._sheets[entry] = (_white(self.read(entry)), floor)
            except Exception:                   # not on this disc, or no longer a picture
                self._sheets[entry] = None
        return self._sheets[entry]

    def cell(self, char):
        """How much of each pixel of its cell the character's white covers (0-1; height x the cell with
        ``MARGIN`` columns either side), or None for a character the game never drew in this lettering."""
        import numpy as np
        for form in _forms(char):
            if form not in self.where:
                continue
            if form not in self._cells:
                entry, x, y, top, bottom, mark, aside, first, last, *more = self.where[form]
                span = int(more[0]) if more else self.wide
                found, cell = self._sheet(entry), None
                sheet, floor = found if found is not None else (None, 0.0)
                if sheet is not None and x >= 0 and y + top >= 0 and x + span <= sheet.shape[1] \
                        and y + bottom <= sheet.shape[0]:
                    cut = np.zeros((self.height, span), np.float32)
                    cut[top:bottom] = sheet[y + top:y + bottom, x:x + span]
                    if glyph_mark(cut) == mark:
                        cut = np.clip((cut - floor) / (1.0 - floor), 0.0, 1.0)
                        cut[cut < 0.02] = 0.0
                        cell = np.zeros((self.height, max(span, self.wide) + 2 * self.MARGIN), np.float32)
                        cell[:, self.MARGIN + aside + first:self.MARGIN + aside + last] = cut[:, first:last]
                self._cells[form] = cell
            if self._cells[form] is not None:
                return self._cells[form]
        return None

    def __contains__(self, char):
        return self.cell(char) is not None

    def capitals(self):
        """(top, base): where the game's capital letters begin and end, in rows and parts of a row (their
        top and bottom rows are soft: a row half white over them, three quarters of one at their feet), from
        its own drawings of them; KOC II's: 7.5 and 20.7."""
        import numpy as np
        if self._capitals is None:
            tops, bases = [], []
            for char in 'ＢＤＥＦＨＩＫＬＭＮＰＲＴＵＷＺ':          # (flat on top and bottom)
                cell = self.cell(char)
                if cell is not None:
                    level = cell.max(1)
                    rows = np.flatnonzero(level > 0.02)
                    tops.append(float(rows[0]) + 1.0 - float(level[rows[0]]))
                    bases.append(float(rows[-1]) + float(level[rows[-1]]))
            self._capitals = (float(np.median(tops)), float(np.median(bases))) if tops else \
                (self.height * 0.25, self.height * 0.75)
        return self._capitals


def name_glyphs(profile, size, read):
    """The game's own drawings of characters for its name pictures of ``size`` (``Glyphs``), or None for a
    game or a size without a table of them. ``read``: entry -> the disc's own texture as a picture."""
    global _TABLES
    if _TABLES is None:
        import json
        from pathlib import Path
        try:
            _TABLES = json.loads((Path(__file__).with_name(GLYPHS)).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _TABLES = {}
    table = _TABLES.get(profile)
    if table is None or read is None or tuple(table['size']) != tuple(size):
        return None
    return Glyphs(table, read)


def _wide_char(char):
    """Whether a character takes a whole cell (kana, kanji, full-width forms) or is a narrow Latin one."""
    import unicodedata
    return unicodedata.east_asian_width(char) in 'WFA'


def _latin(char):
    """Whether a character is a Latin letter, digit or sign, half- or full-width: the game's names set these
    as full-width characters, each in a cell of its own (its ring names ＺＥＲＯ－ＯＮＥ, ＢＬＡＤＥ, Ｕ－ＦＩＬＥ)."""
    import unicodedata
    plain = unicodedata.normalize('NFKC', char)
    return len(plain) == 1 and '!' <= plain <= '~'


LETTER_GAP = 4          # a letter too wide for its cell (the game's W) stands this many columns from the next


def _letter(char, style, glyphs):
    """A Latin character the game never drew in this lettering (Q, T, V, X, Y, small letters, 0, 7 ...),
    written by the face as the game's own capitals stand: on their baseline, a capital as tall as theirs
    (a small letter, a digit, a sign: of the same size), its ink centred in a cell of the game's width (a
    wider one for a wide letter), as heavy as the face writes the game's names. A cell like ``Glyphs.cell``'s."""
    import unicodedata
    import numpy as np
    from PIL import Image, ImageDraw
    plain = unicodedata.normalize('NFKC', char)
    font, base, heavy, stretch = _letter_face(style, glyphs)
    x0, _, x1, _ = font.getbbox(plain, anchor='ls', stroke_width=heavy)
    drawn = Image.new('L', (max(1, x1 - x0) + 2 * FINE, glyphs.height * FINE), 0)
    ImageDraw.Draw(drawn).text((FINE - x0, base), plain, font=font, fill=255, anchor='ls', stroke_width=heavy,
                               stroke_fill=255)
    if abs(stretch - 1.0) > 0.01:               # (as wide as the game's letters)
        drawn = drawn.resize((max(1, round(drawn.width * stretch)), drawn.height), Image.Resampling.LANCZOS)
    ink = (drawn.width - 2 * FINE * stretch) / FINE
    span = max(glyphs.wide, int(np.ceil(ink)) + LETTER_GAP) if ink > glyphs.wide - 2 else glyphs.wide   # (W: wider)
    wide = span + 2 * glyphs.MARGIN
    canvas = Image.new('L', (wide * FINE, glyphs.height * FINE), 0)
    canvas.paste(drawn, (round((wide * FINE - drawn.width) / 2), 0))
    return np.asarray(canvas.resize((wide, glyphs.height), Image.Resampling.BOX)).astype(np.float32) / 255.0


_LETTER_FACES = {}


def _across(cell):
    """How wide a drawing is, in columns and parts of a column (its first and last columns count as much as
    they are white)."""
    import numpy as np
    levels = np.asarray(cell).max(0)
    lit = np.flatnonzero(levels > 0.02)
    if not len(lit):
        return 0.0
    return float(lit[-1] + levels[lit[-1]]) - float(lit[0] + 1.0 - levels[lit[0]])


def _letter_face(style, glyphs):
    """(font, the baseline's fine row, stroke, stretch) that write a capital H from the game's capitals' top
    to their feet (``Glyphs.capitals``) and as wide as the game's H, found by drawing the H and measuring it:
    the font's own numbers leave it a quarter of a row off (hinting), and its H is narrower than the game's."""
    import numpy as np
    from PIL import Image, ImageDraw
    top, base = glyphs.capitals()
    key = (style.face, style.weight, round(top * FINE), round(base * FINE))
    if key not in _LETTER_FACES:
        heavy = round(style.weight * FINE)
        probe = _font(100 * FINE, style.face or None)
        cap = -probe.getbbox('H', anchor='ls')[1] / (100 * FINE)   # a capital's height for each pixel of size
        size = max(FINE, round((base - top) / max(cap, 0.1) * FINE))
        line = round(base * FINE)
        for _ in range(3):                      # draw, measure, put right
            font = _font(size, style.face or None)
            canvas = Image.new('L', (40 * FINE, glyphs.height * FINE), 0)
            ImageDraw.Draw(canvas).text((4 * FINE, line), 'H', font=font, fill=255, anchor='ls',
                                        stroke_width=heavy, stroke_fill=255)
            rows = np.flatnonzero(np.asarray(canvas).max(1) > 127)
            if not len(rows):
                break
            drawn_top, drawn_bottom = int(rows[0]), int(rows[-1]) + 1
            wanted_top, wanted_bottom = top * FINE, base * FINE
            size = max(FINE, round(size * (wanted_bottom - wanted_top) / max(drawn_bottom - drawn_top, 1)))
            line += round(wanted_bottom - drawn_bottom)
        font = _font(size, style.face or None)
        stretch = 1.0
        game = glyphs.cell('Ｈ')
        if game is not None:                    # the game's H, white column by column, against the face's
            canvas = Image.new('L', (40 * FINE, glyphs.height * FINE), 0)
            ImageDraw.Draw(canvas).text((4 * FINE, line), 'H', font=font, fill=255, anchor='ls',
                                        stroke_width=heavy, stroke_fill=255)
            small = np.asarray(canvas.resize((40, glyphs.height), Image.Resampling.BOX)).astype(np.float32) / 255.0
            mine, theirs = _across(small), _across(game)
            if mine > 0:
                stretch = min(1.5, max(0.75, theirs / mine))
        _LETTER_FACES[key] = (font, line, heavy, stretch)
    return _LETTER_FACES[key]


def unwritten(text, style):
    """The characters of ``text`` the game has no drawing of in this lettering (the face writes them), in
    their order, each once. Empty where the game's drawings are not used at all."""
    glyphs = style.glyphs
    if glyphs is None:
        return ''
    return ''.join(dict.fromkeys(char for char in (text or '') if not char.isspace() and char not in glyphs))


def latin_name_glyphs(samples, glyphs):
    """Reuse letters from English name pictures with unambiguous column runs."""
    import numpy as np
    result={}
    if glyphs is None:return result
    for text,picture in samples:
        chars=''.join(text.split())
        if picture is None or not chars or any(not ('!'<=c<='~') for c in chars):continue
        fill=_white(picture);lit=fill.max(0)>0.12
        edges=np.diff(np.r_[False,lit,False].astype(int))
        runs=list(zip(np.flatnonzero(edges==1),np.flatnonzero(edges==-1)))
        if len(runs)!=len(chars):continue
        for char,(left,right) in zip(chars,runs):
            if char in result:continue
            cell=np.zeros((glyphs.height,max(glyphs.wide,right-left)+2*glyphs.MARGIN),np.float32)
            rows=min(glyphs.height,fill.shape[0])
            cell[:rows,glyphs.MARGIN:glyphs.MARGIN+right-left]=fill[:rows,left:right]
            result[char]=cell
    return result


def _set(text, size, style, lent=None, *, compact_gap=None):
    """How much of each pixel of the box the white glyphs of ``text`` cover (0-1), set as the game sets its
    names: its own drawing of each character on the game's pitch; a character the game never drew is
    written by the face in that character's cell, fitted to the rows of the game's glyphs (``_snug``); a
    Latin one as the game's capitals stand (``_letter``), so that every letter of an English name stands
    in a cell of its own like the game's (a drawing wider than the cell steps on as much further).
    ``lent``: {character: cell} of another game's drawings to use before the face (a name brought from
    that game). Too long a name is narrowed to fit."""
    from dataclasses import replace as changed
    import numpy as np
    from PIL import Image
    glyphs = style.glyphs
    if compact_gap is not None and (type(compact_gap) is not int or not 0<=compact_gap<=8):
        raise ValueError('Letter spacing must be between 0 and 8 pixels.')
    width, height = size
    text = (text or '').strip()
    pad = glyphs.wide
    room = glyphs.left + (len(text) + 2) * (glyphs.pitch + pad) + 2 * pad
    fill = np.zeros((height, max(width, room) + 2 * pad), np.float32)
    rows = min(height, glyphs.height)
    x = glyphs.left
    for char in text:
        if char.isspace():
            x += glyphs.pitch if _wide_char(char) else (max(4,glyphs.pitch//3)+compact_gap if compact_gap is not None else glyphs.pitch//2)
            continue
        own_width = style.narrow and not _wide_char(char)
        cell = lent.get(char) if lent and compact_gap is not None and char in lent else (None if own_width else glyphs.cell(char))
        if cell is None and lent and not own_width:
            cell = lent.get(char)
        if cell is None and not own_width and _latin(char):
            cell = _letter(char, style, glyphs)
        if cell is not None:
            # English menu names are pictures too. Keep the same glyph pixels
            # and baseline, removing only the empty sides of Latin cells.
            if compact_gap is not None and not _wide_char(char) and _latin(char):
                columns=np.flatnonzero(cell[:rows].max(0)>0.02)
                if len(columns):
                    cut=cell[:rows,int(columns[0]):int(columns[-1])+1]
                    part=fill[:rows,pad+x:pad+x+cut.shape[1]]
                    np.maximum(part,cut[:,:part.shape[1]],out=part)
                    x+=cut.shape[1]+2*style.edge+compact_gap
                    continue
            span = cell.shape[1]
            part = fill[:rows, pad + x - glyphs.MARGIN:pad + x - glyphs.MARGIN + span]
            np.maximum(part, cell[:rows, :part.shape[1]], out=part)
            x += glyphs.pitch + span - glyphs.wide - 2 * glyphs.MARGIN
            continue
        # Written in its own cell: the pen where the face's writing of the game's names puts it.
        frame = (glyphs.pitch + 3 * pad, height)
        if style.origin is None:
            placed = changed(style, left=pad + style.left - glyphs.left)
        else:
            placed = changed(style, origin=pad + style.origin - glyphs.left)
        written, _ = _coverage(char, frame, placed, False, snug=True)
        part = fill[:, x:x + frame[0]]
        np.maximum(part, written[:, :part.shape[1]], out=part)
        if _wide_char(char):
            x += glyphs.pitch
        else:
            font = _font(style.font_size * FINE, style.face or None)
            x += max(1, round(font.getlength(char) / FINE * style.stretch))
    fill = fill[:, pad:]
    lit = np.flatnonzero(fill.max(0) > 0.0)
    end = int(lit[-1]) + 1 if len(lit) else 0
    if end > width:                                 # too long: the glyphs narrowed to the box
        start = min(glyphs.left, width - 1)
        long_ = Image.fromarray(fill[:, start:end], 'F')
        short = np.asarray(long_.resize((width - start, height), Image.Resampling.LANCZOS))
        fill = np.concatenate([fill[:, :start], np.clip(short, 0.0, 1.0)], axis=1)
    return np.ascontiguousarray(fill[:, :width])


# ------------------------------------------- a name of another game, set again
@dataclass(frozen=True)
class Measure:
    """How a game's name pictures are set, measured from them (``name_measure``)."""
    left: float             # the usual first column of the glyphs
    middle: float           # the middle row of names with kanji
    tall: float             # how many rows names with kanji take
    wide: float             # how many columns a character takes in names of kanji only
    gap: float = 1.0        # the empty columns after a kana (Red and Green set kana close; KOC II in cells)
    cells: tuple = ()       # (first column, pitch) where the game sets every character in a cell (KOC II)


def _kanji(char):
    return '\u4e00' <= char <= '\u9fff' or char == '々'


def name_measure(samples, glyphs=None):
    """``Measure`` of a game's own name pictures: ``samples`` are (text, picture) of names it draws;
    ``glyphs``: the game's ``Glyphs`` where it sets its names in cells. None when there is nothing to
    measure."""
    import numpy as np
    lefts, spans, kanji_spans, wides = [], [], [], []
    for text, picture in samples:
        text = ''.join((text or '').split())
        if picture is None or not text:
            continue
        lit = _white(picture) > 0.3
        rows, columns = np.flatnonzero(lit.any(1)), np.flatnonzero(lit.any(0))
        if not len(rows):
            continue
        lefts.append(int(columns[0]))
        span = (int(rows[0]), int(rows[-1]) + 1)
        spans.append(span)
        if any(_kanji(char) for char in text):
            kanji_spans.append(span)
        if len(text) > 1 and all(_kanji(char) for char in text):
            wides.append((int(columns[-1]) + 1 - int(columns[0])) / len(text))
    if not spans:
        return None
    spans = kanji_spans or spans
    tall = float(np.mean([bottom - top for top, bottom in spans]))
    wide = float(np.mean(wides)) if wides else tall
    cells = (glyphs.left, glyphs.pitch) if glyphs is not None else ()
    gaps = []
    for text, picture in samples:               # the empty columns after each kana of the names
        text = ''.join((text or '').split())
        if picture is None or not text or all(_kanji(char) for char in text):
            continue
        fill = _white(picture)
        boxes = _split(np.where(fill < 24 / 255.0, 0.0, fill), text, wide, cells)
        for n, char in enumerate(text[:-1]):
            if boxes is not None and not _kanji(char):
                gaps.append(boxes[n + 1][0] - boxes[n][1])
    return Measure(float(np.median(lefts)), float(np.mean([(top + bottom) / 2 for top, bottom in spans])), tall, wide,
                   float(np.median(gaps)) if gaps else 1.0, cells)


def _split(fill, text, wide, cells=()):
    """[(first column, last column + 1)] of each glyph of a line whose ``text`` is known, or None. A game
    that sets its names in ``cells`` (first column, pitch): the white of each cell. Else the line is cut
    where the least white crosses, into glyphs about as wide as their kind usually is (a kanji ``wide``,
    kana narrower: Red and Green set them close)."""
    import numpy as np
    lit = np.flatnonzero(fill.max(0) > 0.1)
    count = len(text)
    if not len(lit) or not count:
        return None
    if cells:
        left, pitch = cells
        boxes = []
        for n in range(count):
            columns = np.flatnonzero(fill[:, left + pitch * n:left + pitch * (n + 1)].max(0) > 0.02)
            if not len(columns):
                return None
            boxes.append((left + pitch * n + int(columns[0]), left + pitch * n + int(columns[-1]) + 1))
        return boxes if int(lit[-1]) < left + pitch * count + 2 else None
    first, last = int(lit[0]), int(lit[-1]) + 1
    width = last - first
    profile = fill.sum(0)
    usual = [wide - 1.0 if _kanji(char) else wide * 0.63 if char in 'ぁぃぅぇぉっゃゅょァィゥェォッャュョー・' else wide * 0.78
             for char in text]
    usual = [value * width / sum(usual) for value in usual]            # (the line's own width shared out)
    most = int(wide) + 5
    endless = float('inf')
    cost = np.full((count + 1, width + 1), endless)
    back = np.zeros((count + 1, width + 1), np.int32)
    cost[0, 0] = 0.0
    cross = [0.0] + [float(min(profile[first + c - 1], profile[first + c])) for c in range(1, width)] + [0.0]
    for k in range(1, count + 1):
        for end in ((width,) if k == count else range(1, width)):
            for start in range(max(0, end - most), end - 2):
                if cost[k - 1, start] == endless:
                    continue
                value = cost[k - 1, start] + 0.05 * (end - start - usual[k - 1]) ** 2 + 3.0 * cross[end]
                if value < cost[k, end]:
                    cost[k, end], back[k, end] = value, start
    if cost[count, width] == endless:
        return None
    boxes, end = [], width
    for k in range(count, 0, -1):
        start = int(back[k, end])
        columns = np.flatnonzero(fill[:, first + start:first + end].max(0) > 0.02)
        if not len(columns):
            return None
        boxes.append((first + start + int(columns[0]), first + start + int(columns[-1]) + 1))
        end = start
    return boxes[::-1]


STEEP = 2.0             # resized so, a Red kanji has as many full-white pixels as KOC II's drawing of it


def _resized(cover, width, height):
    """A glyph's coverage (0-1) at another size, as crisp as the games draw their glyphs: enlarged finely,
    its edges steepened (``STEEP``: plain resizing leaves a kanji with a third of the full-white pixels
    the game's own drawing has, the rest grey), then reduced by area."""
    import numpy as np
    from PIL import Image
    if cover.shape == (height, width):
        return cover
    fine = 6
    source = Image.fromarray(np.ascontiguousarray(cover, dtype=np.float32), 'F')
    large = np.asarray(source.resize((width * fine, height * fine), Image.Resampling.BICUBIC))
    large = np.clip(0.5 + (large - 0.5) * STEEP, 0.0, 1.0).astype(np.float32)
    return np.asarray(Image.fromarray(large, 'F').resize((width, height), Image.Resampling.BOX))


CLEAN = (0.15, 0.75)    # white of an enlarged glyph: this little is none, this much is full white


def _cleaned(cover):
    """A glyph's coverage with its faint white taken off and its strong white made full (``CLEAN``): Red's
    and Green's glyphs are greyer than KOC II's; so their strokes come out white and the gaps between them
    dark, as KOC II's own drawings are."""
    import numpy as np
    low, high = CLEAN
    out = np.clip((cover - low) / (high - low), 0.0, 1.0).astype(np.float32)
    out[out < 0.1] = 0.0                # (a speck of white too faint to see would still get an outline)
    return out


def _doubled(cover, count):
    """``cover`` with ``count`` more rows: copies of rows of its own, one in each of ``count`` even bands,
    the row of the band whose doubling changes the strokes least. A row holding a level stroke (white with
    nothing white above or below it) would thicken that stroke; a row between two strokes, or one crossed
    only by upright strokes, changes nothing but the room between them."""
    import numpy as np
    while count > 0:
        height = cover.shape[0]
        bands = min(count, height)
        above = np.vstack([np.zeros((1, cover.shape[1]), cover.dtype), cover[:-1]])
        below = np.vstack([cover[1:], np.zeros((1, cover.shape[1]), cover.dtype)])
        cost = (cover * (1.0 - np.minimum(above, below))).sum(1)
        picks = []
        for band in range(bands):
            first = round(band * height / bands)
            last = min(height, max(first + 1, round((band + 1) * height / bands)))
            middle = (first + last - 1) / 2
            picks.append(min(range(first, last), key=lambda row: (round(float(cost[row]), 2), abs(row - middle))))
        cover = cover[sorted(list(range(height)) + picks)]
        count -= bands
    return cover


def _stretched(cover, width, height):
    """A glyph's coverage (0-1) enlarged to ``width`` x ``height`` by whole rows and columns of its own
    (``_doubled``). Every pixel stays one of the glyph's own: a stroke one pixel thick stays one pixel
    thick and the gap beside it stays dark. Resizing instead spreads a stroke over two rows and greys the
    gaps (a kanji keeps a third of its full-white pixels). A side that is to be smaller is resized."""
    import numpy as np
    out = cover
    if height > out.shape[0]:
        out = _doubled(out, height - out.shape[0])
    if width > out.shape[1]:
        out = _doubled(out.T, width - out.shape[1]).T
    if out.shape != (height, width):
        out = _resized(np.ascontiguousarray(out), width, height)
    return np.ascontiguousarray(out, dtype=np.float32)


def lent_glyphs(style, picture, text, source, target):
    """{character: cell} for the characters of a name this game never drew, from another game's picture of
    that name; None when the picture's glyphs cannot be told apart.

    Red, Green and KOC II letter their names in one typeface; Red's and Green's glyphs are a ninth shorter
    and hardly narrower than KOC II's. Each glyph of the picture that this game has no drawing of is made
    this game's size by whole rows and columns of its own (``_stretched``: strokes stay one pixel crisp,
    the gaps inside the character dark; resized, it went soft and grey), its white cleaned (``_cleaned``),
    and stood in this game's cell, level with its kanji. The characters this game does draw check the
    telling apart (their glyphs must look like this game's drawings) and say whether the lent ones stand a
    row off."""
    import numpy as np
    glyphs = style.glyphs
    text = ''.join((text or '').split())
    if glyphs is None or not text or picture is None or source is None or target is None:
        return None
    fill = _white(picture)
    fill = np.where(fill < 24 / 255.0, 0.0, fill)
    boxes = _split(fill, text, source.wide, source.cells)
    if boxes is None:
        return None
    across, down = target.wide / source.wide, target.tall / source.tall
    made, likeness = {}, []
    for char, (first, last) in zip(text, boxes):
        rows = np.flatnonzero(fill[:, first:last].max(1) > 0.02)
        if not len(rows):
            return None
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        width = min(glyphs.wide, max(1, round((last - first) * across)))
        height = min(glyphs.height, max(1, round((bottom - top) * down)))
        y = round(target.middle + ((top + bottom) / 2 - source.middle) * down - height / 2)
        y = max(0, min(glyphs.height - height, y))
        x = glyphs.MARGIN + (glyphs.wide - width) // 2
        cell = np.zeros((glyphs.height, glyphs.wide + 2 * glyphs.MARGIN), np.float32)
        cell[y:y + height, x:x + width] = _cleaned(_stretched(fill[top:bottom, first:last], width, height))
        mine = glyphs.cell(char)
        if mine is None:
            made.setdefault(char, cell)
        elif _kanji(char):
            white = max(float(mine.sum()), 1.0)     # (kana stand elsewhere in their cells from game to game)
            likeness.append(min((float(np.abs(np.roll(np.roll(cell, dy, 0), dx, 1) - mine).sum()) / white, abs(dy), dy)
                                for dy in (-1, 0, 1) for dx in (-1, 0, 1)))
    if likeness and float(np.median([unlike for unlike, _, _ in likeness])) > 0.9:
        return None
    shift = int(np.median([dy for _, _, dy in likeness])) if len(likeness) >= 2 else 0
    return {char: np.roll(cell, shift, 0) if shift else cell for char, cell in made.items()}


def _enlarged(fill, text, size, source, target):
    """A line of another game's name (its white) enlarged for a taller name box, where its glyphs cannot
    be told apart (else the name is set again in this game's cells, ``lend_glyphs``): the whole picture by
    the boxes' heights (Red's and Green's 24 rows to KOC II's 28), crisply: by whole rows and columns
    (``_stretched``), its white cleaned (``_cleaned``), from this game's first column."""
    import numpy as np
    width, height = size
    scale = height / fill.shape[0]
    rows, columns = np.flatnonzero(fill.max(1) > 0.02), np.flatnonzero(fill.max(0) > 0.02)
    if not len(rows):
        return np.zeros((height, width), np.float32)
    boxes = _split(fill, text, source.wide, source.cells) if text and source is not None else None
    if boxes is None:                               # the glyphs cannot be told apart: the line as one
        boxes = [(int(columns[0]), int(columns[-1]) + 1)]
    measured = source is not None and target is not None
    left_from, left_to = (source.left, target.left) if measured else (float(columns[0]), round(columns[0] * scale))
    middle_from, middle_to = (source.middle, target.middle) if measured else (fill.shape[0] / 2, height / 2)
    line = np.zeros((height, max(width, round(fill.shape[1] * scale) + int(left_to) + 8)), np.float32)
    for first, last in boxes:
        lit = np.flatnonzero(fill[:, first:last].max(1) > 0.02)
        if not len(lit):
            continue
        top, bottom = int(lit[0]), int(lit[-1]) + 1
        x = max(0, round(left_to + (first - left_from) * scale))
        wide = max(1, round(left_to + (last - left_from) * scale) - x)
        tall = min(height, max(1, round((bottom - top) * scale)))
        y = max(0, min(height - tall, round(middle_to + ((top + bottom) / 2 - middle_from) * scale - tall / 2)))
        part = line[y:y + tall, x:x + wide]
        np.maximum(part, _cleaned(_stretched(fill[top:bottom, first:last], wide, tall))[:, :part.shape[1]], out=part)
    lit = np.flatnonzero(line.max(0) > 0.0)
    if len(lit) and int(lit[-1]) + 1 > width:       # too long: narrowed to the box
        start, end = int(lit[0]), int(lit[-1]) + 1
        line = np.concatenate([line[:, :start], _resized(line[:, start:end], width - start, height)], axis=1)
    return np.ascontiguousarray(line[:, :width])


def _line_between(fill, text, size, source, target):
    """A line of another game's name (its white) at this game's place and size, for a game without drawings
    of its own to set a name from: each glyph made as tall and wide as this game's and set as this game
    sets its names, a kanji on the game's pitch, a kana close to the next glyph (``Measure.gap``). Where
    the glyphs cannot be told apart, the whole line is made this game's size as it stands."""
    import numpy as np
    width, height = size
    out = np.zeros((height, width), np.float32)
    rows, columns = np.flatnonzero(fill.max(1) > 0.02), np.flatnonzero(fill.max(0) > 0.02)
    if not len(rows):
        return out
    boxes = None
    if text and source is not None and target is not None:
        across, down = target.wide / source.wide, target.tall / source.tall
        if abs(across - 1.0) > 0.02 or abs(down - 1.0) > 0.02:      # (Red and Green letter alike: as it stands)
            boxes = _split(fill, text, source.wide, source.cells)
    if boxes is not None:
        line = np.zeros((height, width + (len(text) + 2) * (int(target.wide) + 8)), np.float32)
        pen = None
        for char, (first, last) in zip(text, boxes):
            lit = np.flatnonzero(fill[:, first:last].max(1) > 0.02)
            top, bottom = int(lit[0]), int(lit[-1]) + 1
            most = int(target.wide) if _kanji(char) else int(target.wide - target.gap)  # (a cell-wide ー: narrower)
            wide = min(most, max(1, round((last - first) * across)))
            tall = min(height, max(1, round((bottom - top) * down)))
            room = max(float(wide), target.wide) if _kanji(char) else wide + target.gap
            if pen is None:                         # the first glyph's white starts on the game's first column
                pen = target.left - (room - wide) / 2 if _kanji(char) else target.left
            x = max(0, round(pen + (room - wide) / 2 if _kanji(char) else pen))
            y = max(0, min(height - tall, round(target.middle + ((top + bottom) / 2 - source.middle) * down - tall / 2)))
            part = line[y:y + tall, x:x + wide]
            np.maximum(part, _resized(fill[top:bottom, first:last], wide, tall), out=part)
            pen += room
        lit = np.flatnonzero(line.max(0) > 0.0)
        start, end = int(lit[0]), int(lit[-1]) + 1
        if end > width:                             # too long: narrowed to the box
            squeezed = _resized(line[:, start:end], width - start, height)
            line = np.concatenate([line[:, :start], squeezed], axis=1)
        return np.ascontiguousarray(line[:, :width])
    top, bottom, first, last = int(rows[0]), int(rows[-1]) + 1, int(columns[0]), int(columns[-1]) + 1
    if source is None or target is None:
        across = down = height / fill.shape[0]
        x, middle = round(first * across), (top + bottom) / 2 * down
    else:
        across, down = target.wide / source.wide, target.tall / source.tall
        x = round(target.left + (first - source.left) * across)
        middle = target.middle + ((top + bottom) / 2 - source.middle) * down
    wide, tall = max(1, round((last - first) * across)), min(height, max(1, round((bottom - top) * down)))
    x = max(0, min(x, width - 1))
    wide = min(wide, width - x)                     # (too long: narrowed to the box)
    y = max(0, min(height - tall, round(middle - tall / 2)))
    out[y:y + tall, x:x + wide] = _resized(fill[top:bottom, first:last], wide, tall)
    return out


def name_between(picture, text, size, source, target, style):
    """Another game's picture of a name for this game, in a name box of ``size``.

    ``text``: the name the picture shows; ``source`` / ``target``: ``Measure`` of the other game's names
    and of this game's; ``style``: this game's ``NameStyle``.
    A game with drawings of its own (KOC II, from Red / Green): the name is set again as a written name
    is: this game's own drawing of every character it draws, on its pitch; the characters it never drew
    are the picture's glyphs, lent to this name (``lent_glyphs``: made this game's size crisply). Only
    where the picture's glyphs cannot be told apart is the whole picture enlarged (``_enlarged``).
    A game without (Red / Green, from KOC II): each glyph made their size and set as they set their
    names, kanji on their pitch, kana close (``_line_between``). Red to Green and back: as it is.
    The outline is this game's (KOC II draws one, Red and Green none), the colours those of its own
    names."""
    import numpy as np
    text = ''.join((text or '').split())
    lent = lent_glyphs(style, picture, text, source, target) if style.glyphs is not None else None
    if lent is not None:
        cover = _set(text, size, style, lent)
        return _shown(cover, _outlined(cover, style.edge) if style.edge else cover, style)
    fill = _white(picture)
    fill = np.where(fill < 24 / 255.0, 0.0, fill)
    if size[1] > fill.shape[0]:
        cover = _enlarged(fill, text, size, source, target)
    else:
        cover = _line_between(fill, text, size, source, target)
    return _shown(cover, _outlined(cover, style.edge) if style.edge else cover, style)
