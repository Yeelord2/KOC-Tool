"""KOC II: corner pieces of a ring drawn from the ring's second texture, with files of their own.

How the game picks a corner's file (2026-10-15, read from the executable; not tried in the game yet). The ring
draw routine (EE 00103650) puts each corner piece in place through a small routine that names the model slot
to draw (00103168 gives a slot's model):
    corner pads   00103408: corners 1-3 slots 2-4 (the ring's models base+1..3); corner 4 slot 4, corner 3's;
    turnbuckles   00103470: by the corner's parity, slot 5 (corners 1, 3) or 6 (corners 2, 4); for the two
                  rings with special turnbuckles 001034B0 (chosen at 001034FC) gives corners 3, 4 slot 7.
The loader (00103180) loads all ten models of a ring's block for every ring, the empty placeholders too, and
both of its texture files; a slot's texture is fixed (records at 003278A8): slots 1-7 the ring's texture,
8-10 the second one (the extra pads'). 25 rings leave slots 8-10 empty and their second texture a 32 x 32
placeholder; rings 6 and 15 draw their extra pads there.

So a corner piece can be drawn from the second texture, with a file of its own: the pads from slot 10, the
turnbuckles of corners 1 and 3 from slot 8, of corners 2 and 4 from slot 9 (one file a slot: the pieces sent
to one slot share its file). The second texture is made 128 x 128 (the size the game's own extra-pad rings
use). Which pieces of a ring are drawn so is byte 11 of its layout record (00327C58 + 20 x ring), a byte
nothing in the game reads (0 in every ring): bits 0-3 the pads of corners 1-4, bits 4-7 the turnbuckles of
corners 1-4. The two routines are rewritten to read it (``PATCH``; the pads' ends in the turnbuckles'); with
the byte 0 they pick exactly what the game's own do, and the tool puts the game's own code back when no ring
uses it. The special turnbuckles' routine is folded into the turnbuckles' one (001034FC then always picks it).

The first layout of the byte (2026-10-15, earlier: low half corner 4's pad slot, bits 4 and 5 corners 3 and
4's turnbuckles) is converted wherever its routines are found (``normalized``).
"""
import struct

from koctool.model.edit_text_catalogue import executable_offset

LAYOUT = 0x327C58
RINGS = 27
CORNERS = 11                    # the byte of a ring's layout record that says which pieces are drawn so
PAD4, TURNBUCKLE3, TURNBUCKLE4 = 'pad4', 'turnbuckle3', 'turnbuckle4'
PIECES = ('pad1', 'pad2', 'pad3', 'pad4', 'turnbuckle1', 'turnbuckle2', 'turnbuckle3', 'turnbuckle4')
BITS = {key: 1 << n for n, key in enumerate(PIECES)}
# the slot (base + slot - 1) each piece is drawn from when it is drawn from the second texture
SLOTS = {'pad1': 10, 'pad2': 10, 'pad3': 10, 'pad4': 10,
         'turnbuckle1': 8, 'turnbuckle2': 9, 'turnbuckle3': 8, 'turnbuckle4': 9}
# the pieces a link button gives a file of their own first (the game draws each with another: corner 3's pad,
# corner 1's and 2's turnbuckles; a ring with special turnbuckles draws corners 3 and 4 together)
SEPARATE = (PAD4, TURNBUCKLE3, TURNBUCKLE4)
SECOND = (128, 128)             # the second texture, made for the pieces drawn from it
PAD_CHOOSER, TURNBUCKLE_CHOOSER, CHOICE = 0x103408, 0x103470, 0x1034FC
GP_RING = -20336                # the ring shown: a word at gp - 20336
REGISTERS = {'zero': 0, 'at': 1, 'v0': 2, 'v1': 3, 'a0': 4, 'a1': 5, 't0': 8, 't1': 9, 'gp': 28}


# ------------------------------------------------------------------ the code
def _r(name):
    return REGISTERS[name]


def _special(rd, rs, rt, funct, sa=0):
    return (_r(rs) << 21) | (_r(rt) << 16) | (_r(rd) << 11) | (sa << 6) | funct


def _imm(op, rt, rs, value):
    return (op << 26) | (_r(rs) << 21) | (_r(rt) << 16) | (value & 0xFFFF)


def _branch(op, rs, rt, at, to):
    return (op << 26) | (_r(rs) << 21) | (_r(rt) << 16) | (((to - at - 4) >> 2) & 0xFFFF)


def _jump(to):
    return (2 << 26) | ((to >> 2) & 0x3FFFFFF)


def _code(words, size=0):
    code = b''.join(struct.pack('<I', w) for w in words)
    return code + bytes(max(0, size - len(code)))


RECORD_HIGH = 0x32                                  # lui at, 0x32: 00320000 (the record bytes 7C61, 7C63 on)
SPECIAL_BYTE = LAYOUT + 9 - (RECORD_HIGH << 16)     # (as offsets from it)
CORNER_BYTE = LAYOUT + CORNERS - (RECORD_HIGH << 16)
RECORD = [_imm(0x23, 'v0', 'gp', GP_RING),          # lw v0, ring(gp)
          _imm(0x09, 'at', 'zero', 20),             # li at, 20
          _special('v0', 'v0', 'at', 0x18),         # mult v0, v0, at
          _imm(0x0F, 'at', 'zero', RECORD_HIGH),    # lui at, 0x32
          _special('at', 'at', 'v0', 0x21)]         # addu at, at, v0      (at + 7C58: the ring's layout record)
TAIL = TURNBUCKLE_CHOOSER + 21 * 4                  # j 00103168 / move a0, v1 (the two routines' end)


def _pad_chooser():
    """Corner pads: corner c (0-3) slot c + 2 (corner 4: 4, corner 3's), or slot 10 when bit c of the byte."""
    words = [
        _imm(0x0A, 'v0', 'a0', 3),                      # slti v0, a0, 3
        _special('v1', 'a0', 'v0', 0x21),               # addu v1, a0, v0
        _imm(0x09, 'v1', 'v1', 1),                      # addiu v1, v1, 1      (as the game: c + 2; corner 4: 4)
        *RECORD,
        _imm(0x24, 'v0', 'at', CORNER_BYTE),            # lbu v0, corners(at)
        _special('v0', 'a0', 'v0', 0x06),               # srlv v0, v0, a0
        _imm(0x0C, 'v0', 'v0', 1),                      # andi v0, v0, 1
        _imm(0x09, 'at', 'zero', 10),                   # li at, 10
        _jump(TAIL),                                    # j tail
        _special('v1', 'at', 'v0', 0x0B),               # movn v1, at, v0      (delay: slot 10)
    ]
    assert len(words) == 14
    return _code(words)


def _turnbuckle_chooser():
    """Turnbuckles: corner c (i / per corner) slot c % 2 + 5; corners 3, 4 of a ring with special turnbuckles
    slot 7; slot 8 + c % 2 when bit 4 + c of the byte."""
    words = [
        _special('zero', 'a0', 'a1', 0x1A),             # div a0, a1
        _special('a0', 'zero', 'zero', 0x12),           # mflo a0              (the corner)
        _imm(0x0C, 'v1', 'a0', 1),                      # andi v1, a0, 1
        _imm(0x09, 'v1', 'v1', 5),                      # addiu v1, v1, 5      (as the game: by parity)
        *RECORD,
        _imm(0x24, 't0', 'at', SPECIAL_BYTE),           # lbu t0, special(at)
        _imm(0x0A, 't1', 'a0', 2),                      # slti t1, a0, 2
        _special('t0', 'zero', 't1', 0x0B),             # movn t0, zero, t1    (corners 1, 2: never the special)
        _imm(0x09, 'v0', 'zero', 7),                    # li v0, 7
        _special('v1', 'v0', 't0', 0x0B),               # movn v1, v0, t0      (special: slot 7)
        _imm(0x24, 't0', 'at', CORNER_BYTE),            # lbu t0, corners(at)
        _imm(0x09, 't1', 'a0', 4),                      # addiu t1, a0, 4
        _special('t0', 't1', 't0', 0x06),               # srlv t0, t0, t1
        _imm(0x0C, 't0', 't0', 1),                      # andi t0, t0, 1
        _imm(0x0C, 'v0', 'a0', 1),                      # andi v0, a0, 1
        _imm(0x09, 'v0', 'v0', 8),                      # addiu v0, v0, 8      (slot 8: corners 1, 3; 9: 2, 4)
        _special('v1', 'v0', 't0', 0x0B),               # movn v1, v0, t0
        _jump(0x103168),                                # tail: j 00103168
        _special('a0', 'v1', 'zero', 0x21),             # move a0, v1
    ]
    assert TURNBUCKLE_CHOOSER + (len(words) - 2) * 4 == TAIL
    return _code(words, 28 * 4)                         # (to 001034E0: the special routine's room too)


def _pad_chooser_v1():
    """The first layout's pad routine (to recognise and convert it)."""
    base = PAD_CHOOSER
    go = base + 12 * 4
    return _code([_imm(0x0A, 'v0', 'a0', 3), _special('v1', 'a0', 'v0', 0x21), _imm(0x09, 'v1', 'v1', 1),
                  _branch(5, 'v0', 'zero', base + 3 * 4, go), _imm(0x23, 'v0', 'gp', GP_RING), _imm(0x09, 'at', 'zero', 20),
                  _special('v0', 'v0', 'at', 0x18), _imm(0x0F, 'at', 'zero', RECORD_HIGH), _special('at', 'at', 'v0', 0x21),
                  _imm(0x24, 'v0', 'at', CORNER_BYTE), _imm(0x0C, 'v0', 'v0', 15), _special('v1', 'v0', 'v0', 0x0B),
                  _jump(0x103168), _special('a0', 'v1', 'zero', 0x21)])


# What the tool puts there: {address: bytes} (the game's own is read from the disc's executable: ``stock``).
PATCH = {PAD_CHOOSER: _pad_chooser(), TURNBUCKLE_CHOOSER: _turnbuckle_chooser(), CHOICE: struct.pack('<I', 0x24483470)}


def _read(exe, address, size):
    p = executable_offset(exe, address, size)
    return bytes(exe[p:p + size])


def _put(exe, address, data):
    out = bytearray(exe)
    p = executable_offset(out, address, len(data))
    out[p:p + len(data)] = data
    return bytes(out)


def stock(original):
    """{address: bytes} of the game's own code where the tool's goes, read from the disc's executable."""
    return {address: _read(original, address, len(code)) for address, code in PATCH.items()}


def patched(exe):
    """Whether the executable has the tool's corner routines."""
    return all(_read(exe, address, len(code)) == code for address, code in PATCH.items())


def normalized(exe):
    """The executable with the first layout's routines and corner bytes (if it has them) made this layout's:
    corner 4's pad (low half 10) bit 3, corners 3 and 4's turnbuckles (bits 4, 5) bits 6 and 7."""
    if _read(exe, PAD_CHOOSER, 56) != _pad_chooser_v1():
        return exe
    out = bytearray(exe)
    for ring in range(RINGS):
        p = executable_offset(out, LAYOUT + ring * 20 + CORNERS, 1)
        old = out[p]
        out[p] = (BITS[PAD4] if old & 0x0F == 10 else 0) | (BITS[TURNBUCKLE3] if old & 0x10 else 0) | \
            (BITS[TURNBUCKLE4] if old & 0x20 else 0)
    for address, code in PATCH.items():
        p = executable_offset(out, address, len(code))
        out[p:p + len(code)] = code
    return bytes(out)


def corners(exe, ring):
    """Byte 11 of a ring's layout record (0: the game's own corners)."""
    from koctool.model.arena_additions import layout_id
    return _read(exe, LAYOUT + layout_id(exe, ring) * 20 + CORNERS, 1)[0]


def own(exe, ring):
    """The corner pieces of a ring drawn from its second texture: a set of ``PIECES``."""
    value_ = corners(exe, ring)
    return {key for key in PIECES if value_ & BITS[key]}


def value(pieces):
    """Byte 11 for a set of pieces drawn from the second texture."""
    return sum(BITS[piece] for piece in set(pieces))


def write(exe, original, values):
    """The executable with byte 11 of the rings in ``values`` ({ring: byte}) set, and the tool's routines in
    place while any ring's byte is set (the game's own back, from ``original``, when none is)."""
    exe = normalized(exe)
    for ring, byte in values.items():
        if not 0 <= ring < RINGS:
            raise ValueError("Imported rings inherit the selected template’s corner layout.")
        exe = _put(exe, LAYOUT + ring * 20 + CORNERS, bytes((byte,)))
    used = any(corners(exe, ring) for ring in range(RINGS))
    for address, code in (PATCH if used else stock(original)).items():
        exe = _put(exe, address, code)
    return exe


def separable(exe, ring):
    """Whether a ring's corner pieces can be drawn from its second texture: its slots 8-10 must be free (rings 6
    and 15 draw their extra pads there)."""
    from koctool.model.arena_additions import layout_id
    ring = layout_id(exe, ring)
    extra_pads = struct.unpack_from('<I', _read(exe, LAYOUT + ring * 20 + 16, 4))[0]
    return extra_pads == 0


def accessories(exe, ring):
    """Whether a ring has corner accessories (the game draws them from the turnbuckles' files, slots 5 and 6, by
    a routine of their own: 00103520)."""
    from koctool.model.arena_additions import layout_id
    return struct.unpack_from('<I', _read(exe, LAYOUT + layout_id(exe, ring) * 20 + 12, 4))[0] != 0


def game_slot(exe, ring, piece_key):
    """The model slot (1-10) the game's own routines draw a corner piece from."""
    from koctool.model.arena_additions import layout_id
    special = _read(exe, LAYOUT + layout_id(exe, ring) * 20 + 9, 1)[0]
    kind, corner = piece_key.rstrip('1234'), int(piece_key[-1]) - 1
    if kind == 'pad':
        return corner + 2 if corner < 3 else 4
    if corner >= 2 and special:
        return 7
    return corner % 2 + 5


def slot_of(exe, ring, piece_key):
    """The model slot (1-10) a corner piece is drawn from: 'pad1'..'pad4', 'turnbuckle1'..'turnbuckle4' (the
    ring's model base + slot - 1)."""
    if corners(exe, ring) & BITS[piece_key]:
        return SLOTS[piece_key]
    return game_slot(exe, ring, piece_key)


# ------------------------------------------------------------------ the files
def _blocks(raw):
    from koctool.viewers.ModelViewer import prepare_preview_scene
    return prepare_preview_scene(bytes(raw))['blocks']


def texture_coordinates(raw):
    """[(vertex record offset, u, v)] of every vertex of a KOC II model (bytes): its texture coordinates, in
    parts of the texture (stored in 4096ths)."""
    found = []
    for block in _blocks(raw):
        start, count = block['vertex_offset'], int(block.get('vertex_count', 0))
        for i in range(count):
            at = start + i * 24
            u, v = struct.unpack_from('<2h', raw, at + 16)
            found.append((at, u / 4096.0, v / 4096.0))
    return found


def shape(raw):
    """A model's bytes with its texture coordinates and its material's texture register cleared: what a piece's
    own copy (``lay_out``) has in common with the model it was copied from, to name that model."""
    data = bytearray(raw)
    try:
        for at, _, _ in texture_coordinates(raw):
            data[at + 16:at + 20] = bytes(4)
        for block in _blocks(raw):
            start = block['vertex_offset'] - 56
            if start >= 0 and struct.unpack_from('<I', data, start)[0] == 0x6C038000:
                data[start + 20:start + 28] = bytes(8)
    except Exception:
        return bytes(raw)
    return bytes(data)


def _islands(mask):
    """[(texels H x W bool, (left, top, right, bottom))] of the parts of ``mask`` that hang together (a texel
    apart counts as together)."""
    import numpy as np
    from koctool.model.arena_picture import _wider
    grown = _wider(mask)
    label = np.zeros(mask.shape, np.int32)
    count = 0
    for y, x in zip(*np.nonzero(grown)):
        if label[y, x]:
            continue
        count += 1
        stack = [(y, x)]
        label[y, x] = count
        while stack:
            cy, cx = stack.pop()
            for ny in range(max(cy - 1, 0), min(cy + 2, mask.shape[0])):
                for nx in range(max(cx - 1, 0), min(cx + 2, mask.shape[1])):
                    if grown[ny, nx] and not label[ny, nx]:
                        label[ny, nx] = count
                        stack.append((ny, nx))
    found = []
    for n in range(1, count + 1):
        part = (label == n) & mask
        if not part.any():
            continue
        rows, columns = np.flatnonzero(part.any(1)), np.flatnonzero(part.any(0))
        found.append((part, (int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1)))
    return found, label


GAP = 3                         # texels between the pieces' parts in the second texture (and around them)


def _packed(boxes, size, scale):
    """[(x, y)] of each box (w, h) made ``scale`` times its size, set in rows (or, when rows do not hold them,
    in columns: a tall pad beside turnbuckles) in a picture of ``size``; None when they do not all fit."""
    places = _rows(boxes, size, scale)
    if places is None:
        places = _rows([(h, w) for w, h in boxes], size[::-1], scale)
        if places is not None:
            places = [(x, y) for y, x in places]
    return places


def _rows(boxes, size, scale):
    wide, high = size
    order = sorted(range(len(boxes)), key=lambda n: -boxes[n][1])
    places = [None] * len(boxes)
    x, y, row = GAP, GAP, 0
    for n in order:
        w, h = (max(1, int(round(b * scale))) for b in boxes[n])
        if x + w + GAP > wide:
            x, y, row = GAP, y + row + GAP, 0
        if x + w + GAP > wide or y + h + GAP > high:
            return None
        places[n] = (x, y)
        x += w + GAP
        row = max(row, h)
    return places


def lay_out(pieces):
    """The second texture and the pieces' own models: ``pieces`` [(model bytes, the picture its texels are
    read from now: H x W x 4)] -> (128 x 128 x 4 uint8 picture, [model bytes], the scale used). Each piece's
    parts of its picture (the islands its faces take, with a texel round each) are copied into the second
    texture, all at one scale (the largest at which they fit, at most their own), and its texture
    coordinates moved there; its material says the second texture's size (``SECOND_TEX0``)."""
    import numpy as np
    from PIL import Image
    from koctool.model import arena_textures
    wide, high = SECOND
    found = []                                      # (piece, island texels, box)
    for n, (raw, picture) in enumerate(pieces):
        picture = np.asarray(picture)
        islands, _ = _islands(arena_textures.taken(raw, (picture.shape[1], picture.shape[0])))
        found += [(n, mask, box) for mask, box in islands]
    boxes = [(box[2] - box[0] + 2, box[3] - box[1] + 2) for _, _, box in found]
    scale, places = 1.0, None
    while scale > 0.2:
        places = _packed(boxes, SECOND, scale)
        if places is not None:
            break
        scale = round(scale - 0.05, 2)
    if places is None:
        raise ValueError('These pieces\' pictures do not fit the second texture.')
    out = np.zeros((high, wide, 4), np.float32)
    out[..., 3] = 255.0
    moved = []                                      # per island: (its crop's corner, where it went, its scale)
    for (n, mask, box), (x, y) in zip(found, places):
        picture = np.asarray(pieces[n][1], np.float32)
        left, top, right, bottom = box
        # (with a texel round it: the game reads a little past a face's edge)
        l, t = max(left - 1, 0), max(top - 1, 0)
        r, b = min(right + 1, picture.shape[1]), min(bottom + 1, picture.shape[0])
        crop = Image.fromarray(np.clip(np.rint(picture[t:b, l:r]), 0, 255).astype(np.uint8), 'RGBA')
        w, h = max(1, int(round((r - l) * scale))), max(1, int(round((b - t) * scale)))
        if (w, h) != crop.size:
            crop = crop.resize((w, h), Image.Resampling.LANCZOS)
        moved.append(((l, t), (x, y), (w / (r - l), h / (b - t))))
        w, h = min(w, wide - x), min(h, high - y)
        out[y:y + h, x:x + w] = np.asarray(crop, np.float32)[:h, :w]
    models = []
    for n, (raw, picture) in enumerate(pieces):
        picture = np.asarray(picture)
        size = (picture.shape[1], picture.shape[0])
        mine = [i for i, item in enumerate(found) if item[0] == n]
        coordinates = texture_coordinates(raw)
        if not coordinates:
            models.append(bytes(raw))
            continue
        floor_u = float(np.floor(min(u for _, u, _ in coordinates)))
        floor_v = float(np.floor(min(v for _, _, v in coordinates)))
        data = bytearray(raw)
        for at, u, v in coordinates:
            px, py = (u - floor_u) * size[0], (v - floor_v) * size[1]
            best = None
            for i in mine:
                _, mask, (left, top, right, bottom) = found[i]
                if left - 1 <= px <= right + 1 and top - 1 <= py <= bottom + 1:
                    cx, cy = min(max(int(px), left), right - 1), min(max(int(py), top), bottom - 1)
                    rank = 0 if mask[cy, cx] else 1
                    if best is None or rank < best[0]:
                        best = (rank, i)
            if best is None:
                continue
            (l, t), (x, y), (sx, sy) = moved[best[1]]
            nu, nv = (x + (px - l) * sx) / wide, (y + (py - t) * sy) / high
            struct.pack_into('<2h', data, at + 16, int(round(nu * 4096)), int(round(nv * 4096)))
        for block in _blocks(raw):
            start = block['vertex_offset'] - 56
            if start >= 0 and struct.unpack_from('<I', data, start)[0] == 0x6C038000:
                struct.pack_into('<Q', data, start + 20, SECOND_TEX0)
        models.append(bytes(data))
    return np.clip(np.rint(out), 0, 255).astype(np.uint8), models, scale


SECOND_TEX0 = 2306766624166812228       # the game's own extra pads' TEX0: their 128 x 128 second texture


def _free_spot(blocked, w, h, near):
    """(x, y) of the place nearest ``near`` where a w x h box finds nothing ``blocked``; None if none."""
    import numpy as np
    high, wide = blocked.shape
    if w > wide or h > high:
        return None
    total = np.zeros((high + 1, wide + 1), np.int32)
    total[1:, 1:] = blocked.astype(np.int32).cumsum(0).cumsum(1)
    sums = total[h:, w:] - total[:-h, w:] - total[h:, :-w] + total[:-h, :-w]       # (high - h + 1, wide - w + 1)
    ys, xs = np.nonzero(sums == 0)
    if not len(ys):
        return None
    n = int(np.argmin((xs - near[0]) ** 2 + (ys - near[1]) ** 2))
    return int(xs[n]), int(ys[n])


def brought(raw, source, target, others):
    """A model brought from another ring with its texels (the user: "When changing model parts such as the
    turnbuckles, pads, have the texture linked to the model", 2026-10-15): (model bytes, the texture with
    the model's texels in it (uint8), how many of its islands were moved, the scale of the moved ones).
    ``raw``: the model; ``source``: the picture of the texture it reads in its own ring; ``target``: this
    ring's (same size); ``others``: this ring's other models drawn from that texture, whose texels stay as
    they are. Each island of texels the model takes is copied from its ring's texture, with a texel round it:
    where it is, when nothing else of this ring reads there (the model unchanged); else to the nearest free
    place (its texture coordinates moved there), smaller only when it fits nowhere at its own size."""
    import numpy as np
    from PIL import Image
    from koctool.model import arena_textures
    from koctool.model.arena_picture import _wider
    source = np.asarray(source, np.float32)
    out = np.array(target, dtype=np.float32, copy=True)
    high, wide = out.shape[:2]
    theirs = np.zeros((high, wide), bool)
    for other in others:
        if bytes(other) != bytes(raw):
            theirs |= arena_textures.taken(other, (wide, high))
    theirs = _wider(theirs)                         # (their own padding stays theirs)
    islands, _ = _islands(arena_textures.taken(raw, (wide, high)))
    places = []                                     # per island: (crop corner (l, t), place (x, y), scale)
    used = theirs.copy()
    moved = 0
    for mask, (left, top, right, bottom) in sorted(islands, key=lambda item: -int(item[0].sum())):
        l, t, r, b = max(left - 1, 0), max(top - 1, 0), min(right + 1, wide), min(bottom + 1, high)
        if not used[t:b, l:r].any():                # where it is
            places.append(((l, t), (l, t), 1.0, (left, top, right, bottom), mask))
            used[t:b, l:r] = True
            continue
        spot, scale = None, 1.0
        while spot is None and scale > 0.3:
            w, h = max(1, int(round((r - l) * scale))), max(1, int(round((b - t) * scale)))
            spot = _free_spot(used, w, h, (l, t))
            if spot is None:
                scale = round(scale - 0.1, 2)
        if spot is None:
            raise ValueError('This model\'s texture finds no free room in this ring\'s texture.')
        x, y = spot
        places.append(((l, t), (x, y), scale, (left, top, right, bottom), mask))
        used[y:y + h, x:x + w] = True
        moved += 1
    smallest = 1.0
    for (l, t), (x, y), scale, (left, top, right, bottom), _ in places:
        r, b = min(right + 1, wide), min(bottom + 1, high)
        crop = Image.fromarray(np.clip(np.rint(source[t:b, l:r]), 0, 255).astype(np.uint8), 'RGBA')
        w, h = max(1, int(round((r - l) * scale))), max(1, int(round((b - t) * scale)))
        if (w, h) != crop.size:
            crop = crop.resize((w, h), Image.Resampling.LANCZOS)
        part = np.asarray(crop, np.float32)
        out[y:y + h, x:x + w, :3] = part[..., :3]
        smallest = min(smallest, scale)
    data = bytearray(raw)
    if moved:
        coordinates = texture_coordinates(raw)
        floor_u = float(np.floor(min(u for _, u, _ in coordinates)))
        floor_v = float(np.floor(min(v for _, _, v in coordinates)))
        for at, u, v in coordinates:
            px, py = (u - floor_u) * wide, (v - floor_v) * high
            best = None
            for n, (_, _, _, (left, top, right, bottom), mask) in enumerate(places):
                if left - 1 <= px <= right + 1 and top - 1 <= py <= bottom + 1:
                    cx, cy = min(max(int(px), left), right - 1), min(max(int(py), top), bottom - 1)
                    rank = 0 if mask[cy, cx] else 1
                    if best is None or rank < best[0]:
                        best = (rank, n)
            if best is None:
                continue
            (l, t), (x, y), scale, _, _ = places[best[1]]
            if (l, t) == (x, y) and scale == 1.0:
                continue
            nu = (x + (px - l) * scale) / wide + floor_u
            nv = (y + (py - t) * scale) / high + floor_v
            struct.pack_into('<2h', data, at + 16, int(round(nu * 4096)), int(round(nv * 4096)))
    return bytes(data), np.clip(np.rint(out), 0, 255).astype(np.uint8), moved, smallest
