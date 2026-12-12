"""A ring's mat seen from above and its apron seen from the front, drawn from the ring's own mat model and
texture; the settings screens' menu picture made of the two; and a mat and apron painted into another ring's
texture (a ring's look brought from another ring, or from another King of Colosseum game).

What is measured here, on the discs (2026-10-13):

The mat model is a ring's first model (``arena_parts.ring_files``). In all three games its mat is the flat
faces at height 10, a square about the middle (KOC II 36.94 to each side, Red / Green 32), and its apron the
upright faces under the square's edges. Drawn straight down with x to the right and z down the picture, a
mat reads as the game's menu picture shows it; the apron's banner reads from outside on every side.

KOC II's menu pictures (``arena_art``: 126 x 126) are that view: the mat in rows 0-105, the apron's front in
rows 106-125. Made so from the model and texture of each of the 25 rings the game shows, the pictures are the
game's own in layout (the mat's markings fall in the same places: correlation 0.69-0.99, and the rings whose
mats are not symmetric choose this way round; but one, 全日本レトロ2, whose two-coloured mat the game's
picture shows turned half round) and in colour (a line fitted over every pixel of every ring has gain
0.96-1.01: nothing to convert). Red's and Green's (96 x 96 cells) have the mat in rows 0-77, a dark line, and
the apron in rows 79-95.

Between the games the same mat is drawn the same way round and as large, but Red and Green store it much
darker: New Japan's B.V.G. mat, drawn from each game's model, is 1.72 times brighter in KOC II and 1.09 times
more colourful (mean error 18 of 255 after, 72 before; greys stay grey). The aprons differ far less (1.13).
``LEVELS`` holds these; a look brought from Red or Green is converted with them, and back the other way.
"""
import functools
from dataclasses import dataclass

KOC2 = 'SLPM_656.02'
HEIGHT = 10.0                   # the mat's top
SIZE = 512                      # the side of a mat drawn from above (no smaller than a mat is in its texture)
FRONT = 96                      # the rows of an apron drawn from the front (SIZE wide)
FINE = 1024                     # the side of a mat drawn to be painted into another texture: finer than any
#                                 game keeps a mat (Red and Green: 415 texels across), so that drawing it loses
#                                 nothing and the patches are cut from it in one step
MAT_ROWS = 106 / 126            # how much of KOC II's menu picture is the mat (the rest: the apron)
LEGACY_CELL = (78, 79)          # Red / Green's 96-row cell: the mat's rows, the apron's first row
LEVELS = {'mat': (1.72, 1.09), 'apron': (1.13, 1.0)}        # Red / Green -> KOC II: brightness, colourfulness
APRON_DOWN = 0.016              # ... and how much lower on the apron the same banner stands (of its height)


@dataclass
class Look:
    """A ring's mat from above and its apron from the front (RGBA uint8 arrays, SIZE x SIZE and FRONT x SIZE)."""
    top: object
    front: object


@functools.lru_cache(maxsize=24)
def geometry(raw):
    """{block: {'vertices', 'faces', 'uvs', ...}} of a ring model (bytes), in ring units (KOC II's are stored
    in sixteenths, which the general model reader mistakes for another precision: ``arena_preview``). Kept
    for the models read last: a game's rings share a few mat models."""
    from koctool.viewers.ModelViewer import prepare_preview_scene
    scene = prepare_preview_scene(raw)
    if scene['vertex_format'] == 'koc2':
        from koctool.model.model_render import build_geometry
        return build_geometry(raw, scene['blocks'], 'koc2', 16., drawing_flags=True)[0]
    return scene['geometry_cache']


def texture_array(payload, index=0):
    """A ring texture's picture as it shows (H x W x 4 float array; the PS2's alpha scaled to 0-255)."""
    import numpy as np
    from koctool.model.textures import load_texture_data
    image = load_texture_data(bytes(payload), 'Ring texture')[index][1].convert('RGBA')
    image.putalpha(image.getchannel('A').point(lambda a: min(255, a * 2)))
    return np.asarray(image).astype(np.float32)


# --------------------------------------------------------------------- faces
def _faces(geo, keep):
    """[(corner positions 3 x 3, corner texture coordinates 3 x 2)] of the faces ``keep`` accepts."""
    import numpy as np
    found = []
    for block in geo.values():
        places, coords = np.asarray(block['vertices'], np.float64), np.asarray(block['uvs'], np.float64)
        for face in np.asarray(block['faces']):
            corners = places[face]
            if keep(corners):
                found.append((corners, coords[face]))
    return found


def mat_faces(geo):
    """(the mat's faces, how far the mat reaches from the middle)."""
    import numpy as np
    flat = _faces(geo, lambda p: np.abs(p[:, 1] - HEIGHT).max() < 0.2)
    if not flat:
        raise ValueError('This model has no mat (no flat faces at the height of a ring\'s mat).')
    return flat, float(np.abs(np.vstack([p for p, _ in flat])[:, [0, 2]]).max())


def apron_faces(geo, half):
    """[(faces, along)] of the four sides' aprons: ``along(corners)`` gives each corner's place along the
    banner, -1 (its left end, read from outside) to 1."""
    import numpy as np
    sides = []
    for axis, sign, turn in ((2, 1, 1), (2, -1, -1), (0, 1, -1), (0, -1, 1)):
        walls = _faces(geo, lambda p, axis=axis, sign=sign: (
            np.abs(p[:, axis] - sign * half).max() < 0.3 and p[:, 1].max() < HEIGHT + 0.3 and p[:, 1].min() > -0.5
            and np.ptp(p[:, 1]) > 1.0))
        other = 0 if axis == 2 else 2
        sides.append((walls, lambda p, other=other, turn=turn: p[:, other] / half * turn))
    return sides


def _sample(picture, u, v):
    """The picture's colours at (u, v) in 0-1, between its pixels (it repeats, like a texture)."""
    import numpy as np
    high, wide = picture.shape[:2]
    x, y = u * wide - 0.5, v * high - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = (x - x0)[..., None], (y - y0)[..., None]
    x0, x1, y0, y1 = x0 % wide, (x0 + 1) % wide, y0 % high, (y0 + 1) % high
    return (picture[y0, x0] * (1 - fx) * (1 - fy) + picture[y0, x1] * fx * (1 - fy)
            + picture[y1, x0] * (1 - fx) * fy + picture[y1, x1] * fx * fy)


def _sample_curved(picture, u, v):
    """As ``_sample``, on a cubic curve through four pixels each way (Catmull-Rom): a picture read finer than
    it is keeps its edges, where a straight line between two pixels softens them."""
    import numpy as np
    high, wide = picture.shape[:2]
    x, y = u * wide - 0.5, v * high - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)

    def weights(t):
        t = t[..., None]
        return ((-t ** 3 + 2 * t ** 2 - t) / 2, (3 * t ** 3 - 5 * t ** 2 + 2) / 2,
                (-3 * t ** 3 + 4 * t ** 2 + t) / 2, (t ** 3 - t ** 2) / 2)
    across, down = weights(x - x0), weights(y - y0)
    total = 0.0
    for row in range(4):
        line = 0.0
        yy = (y0 + row - 1) % high
        for column in range(4):
            line = line + picture[yy, (x0 + column - 1) % wide] * across[column]
        total = total + line * down[row]
    return total


def _draw(faces, picture, size, fine=2, curved=False):
    """Flat triangles filled from a picture. ``faces``: [(corners' places in the result, in pixels, 3 x 2;
    corners' places in ``picture``, 0-1, 3 x 2)]; ``size``: (width, height) of the result. Drawn ``fine``
    times larger and averaged; ``curved``: read on a cubic curve (a result finer than the picture). Returns
    (RGBA float array, how much of each pixel was drawn 0-1). Without a picture (None), the result holds
    where in it each pixel would be read: the second places, between the corners, in its first two channels."""
    import numpy as np
    wide, high = size[0] * fine, size[1] * fine
    out = np.zeros((high, wide, 4), np.float32)
    cover = np.zeros((high, wide), np.float32)
    for places, coords in faces:
        q = np.asarray(places, np.float64) * fine
        x0, x1 = max(int(np.floor(q[:, 0].min())), 0), min(int(np.ceil(q[:, 0].max())), wide)
        y0, y1 = max(int(np.floor(q[:, 1].min())), 0), min(int(np.ceil(q[:, 1].max())), high)
        if x0 >= x1 or y0 >= y1:
            continue
        (ax, ay), (bx, by), (cx, cy) = q
        area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
        if abs(area) < 1e-9:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1) + 0.5, np.arange(y0, y1) + 0.5)
        w0 = ((bx - xs) * (cy - ys) - (cx - xs) * (by - ys)) / area
        w1 = ((cx - xs) * (ay - ys) - (ax - xs) * (cy - ys)) / area
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
        if not inside.any():
            continue
        u = (w0 * coords[0, 0] + w1 * coords[1, 0] + w2 * coords[2, 0])[inside]
        v = (w0 * coords[0, 1] + w1 * coords[1, 1] + w2 * coords[2, 1])[inside]
        if picture is None:
            out[y0:y1, x0:x1][inside] = np.stack([u, v, np.zeros_like(u), np.zeros_like(u)], axis=-1)
        else:
            out[y0:y1, x0:x1][inside] = (_sample_curved if curved else _sample)(picture, u, v)
        cover[y0:y1, x0:x1][inside] = 1.0
    out = out.reshape(size[1], fine, size[0], fine, 4).sum((1, 3))
    cover = cover.reshape(size[1], fine, size[0], fine).sum((1, 3))
    drawn = cover > 0
    out[drawn] /= cover[drawn][:, None]
    return out, cover / (fine * fine)


# ---------------------------------------------------------------------- look
def look(model, texture, size=SIZE):
    """The ``Look`` of a ring: ``model`` its mat model (bytes), ``texture`` the texture the model is drawn
    with (bytes, or its picture as ``texture_array`` gives it). ``size``: the mat's side (smaller is
    quicker: a small picture of the ring needs no more than its own size; ``FINE`` for a look that is
    painted into another texture)."""
    import numpy as np
    picture = texture if hasattr(texture, 'shape') else texture_array(texture)
    geo = geometry(bytes(model))
    flat, half = mat_faces(geo)
    rows = max(1, size * FRONT // SIZE)
    # A look finer than its texture is not the average of several samples, and is read on a curve.
    fine, curved = (1, True) if size > SIZE else (2, False)
    top, _ = _draw([(np.column_stack([(p[:, 0] / half + 1) * size / 2, (p[:, 2] / half + 1) * size / 2]), uv)
                    for p, uv in flat], picture, (size, size), fine, curved)
    walls, along = apron_faces(geo, half)[0]
    front, cover = _draw([(np.column_stack([(along(p) + 1) * size / 2, (HEIGHT - p[:, 1]) / HEIGHT * rows]), uv)
                          for p, uv in walls], picture, (size, rows), fine, curved)
    if cover.mean() < 0.5:                      # a ring without an apron of this kind: the mat's own edge
        front = np.repeat(top[-1:], rows, axis=0)
    return Look(_bytes(top), _bytes(front))


def _bytes(array):
    import numpy as np
    return np.clip(np.rint(array), 0, 255).astype(np.uint8)


def _resized(array, size):
    import numpy as np
    from PIL import Image
    image = Image.fromarray(np.ascontiguousarray(array), 'RGBA')
    return np.asarray(image.resize(size, Image.Resampling.LANCZOS))


def menu_picture(seen, size, legacy=False, line=None):
    """The settings screens' picture of a ring (PIL RGBA, ``size``), as the game's own are laid out: the mat from
    above over the apron's front (KOC II); Red / Green (``legacy``): the mat, a line, then the apron
    (``LEGACY_CELL``), the line of the colour ``line`` (RGBA: the game's own picture's; else near black)."""
    import numpy as np
    from PIL import Image
    wide, high = size
    if legacy:
        mat, apron = (max(1, round(high * n / 96)) for n in LEGACY_CELL)
        apron = min(max(apron, mat + 1), high - 1)
        rule = np.zeros((apron - mat, wide, 4), np.uint8)
        rule[...] = tuple(line) if line is not None else (8, 8, 16, 255)
        picture = np.concatenate([_resized(seen.top, (wide, mat)), rule, _resized(seen.front, (wide, high - apron))],
                                 axis=0)
    else:
        rows = max(1, min(high - 1, round(high * MAT_ROWS)))
        picture = np.concatenate([_resized(seen.top, (wide, rows)), _resized(seen.front, (wide, high - rows))], axis=0)
    picture[..., 3] = 255
    return Image.fromarray(np.ascontiguousarray(picture), 'RGBA')


def menu_line(picture):
    """The colour (RGBA) of the line between the mat and the apron in a Red / Green menu picture (PIL image of
    the game's 96-row layout), or None."""
    import numpy as np
    if picture is None:
        return None
    pixels = np.asarray(picture.convert('RGBA'))
    row = round(pixels.shape[0] * LEGACY_CELL[0] / 96)
    if not 0 <= row < pixels.shape[0]:
        return None
    return tuple(int(v) for v in np.median(pixels[row], axis=0))


def cell_look(cell, legacy):
    """The ``Look`` a settings-screen ring picture shows (PIL image: KOC II's 126 x 126 cut, or a Red / Green
    cell), for a picture brought from one game's screen to another's."""
    import numpy as np
    pixels = np.asarray(cell.convert('RGBA'))
    high = pixels.shape[0]
    if legacy:
        mat, apron = round(high * LEGACY_CELL[0] / 96), round(high * LEGACY_CELL[1] / 96)
    else:
        mat = apron = round(high * MAT_ROWS)
    return Look(_resized(pixels[:mat], (SIZE, SIZE)), _resized(pixels[apron:], (SIZE, FRONT)))


# -------------------------------------------------------------------- colours
def _toned(pixels, brightness, colourful):
    import numpy as np
    colours = pixels[..., :3].astype(np.float32) * brightness
    middle = colours.mean(-1, keepdims=True)
    out = pixels.copy()
    out[..., :3] = _bytes(middle + (colours - middle) * colourful)
    return out


def converted(seen, source, target):
    """``seen`` (a ``Look`` of a ring of the game ``source``) as the game ``target`` keeps its rings: in its
    colours (``LEVELS``) and with the banner where it has it on the apron (``APRON_DOWN``: measured on the
    banners both have, New Japan's three and BLADE's: 1.6 to 2.1 hundredths of the apron lower in KOC II);
    the same look between Red and Green, or within a game."""
    if (source == KOC2) == (target == KOC2):
        return seen
    parts = {}
    for name, pixels in (('mat', seen.top), ('apron', seen.front)):
        brightness, colourful = LEVELS[name]
        if target != KOC2:
            brightness, colourful = 1.0 / brightness, 1.0 / colourful
        parts[name] = _toned(pixels, brightness, colourful)
    down = round(APRON_DOWN * parts['apron'].shape[0]) * (1 if target == KOC2 else -1)
    return Look(parts['mat'], _moved(parts['apron'], 0, down) if down else parts['apron'])


# -------------------------------------------------------------------- painting
# A mat model does not take its mat from one picture of it. KOC II's usual mat is laid out of pieces that hang
# together (read off a lettered grid painted through the model, and off the model's own faces):
#     the middle of the mat, upright, an octagon in a square of the texture;
#     the top right corner with the top side's strip under it, turned a quarter ("an arm");
#     the bottom right corner with the right side's strip over it, upright (the other arm);
# and the other two corners and sides are drawn from the same texels again, turned half round: the bottom left
# corner and the bottom side from the first arm, the top left corner and the left side from the second. The
# four aprons share the banner the same way. A look painted face by face would have every piece write its own
# part of the mat over the texels it shares: the last one wins texel by texel, and where the pieces' outlines
# differ the patch is left a patchwork (and the texels no face takes keep the old ring's art).
# So a patch (the pieces that share texels) is painted once, from one of its pieces: the one that covers it;
# between pieces as large (the two that share the second arm), the one whose part of the mat gives the ring's
# own texture back, which is the piece the game's artists drew the patch for. The others show the patch
# turned, as they do in the game's own rings: a mat that is the same turned half round (its lettering along
# the top and, upside down, along the bottom) comes out whole.
# The chosen piece is painted face by face, each face exactly as the model maps it. A piece is NOT one evenly
# scaled picture: in an arm the corner is laid out at 3.75 texels to the unit and the side's strip squeezed to
# 3.05 along its length. (Taken for one flat mapping, the arm was painted up to five texels off and with the
# strip at the corner's scale: the side's lettering came out shifted, its first word cut off. The user:
# "Conversion causes the mapping to be off. Text like NEW JAPAN PRO WRESTLING on the side of the ring mat also
# gets cut off", 2026-10-13.)
# The texels no face takes, between and around the patches, are filled from the patches' edges: each patch's
# edge colours carried outward (the first few texels exactly: the game smooths its textures, and reads a
# little past a patch's edge), then evened out, so that the fill runs on without an edge of its own. Continued
# from the mat instead, these texels showed cut pieces of its markings; given one ground colour, they stood as
# blocks beside a mat that is not one flat colour.
# A patch shown twice has to suit both places. Two things spoil that in a mat brought from another game, and
# both showed as seams (the user: "Seams still off. Corners still need to be blending smoothly into the centre
# mat", 2026-10-13):
#     The mat's art is not quite centred (Green's New Japan mat: its border 37 pixels of 512 wide on two sides
#     and 40 on the other two). A corner shown from the opposite corner's texels then has its border three
#     pixels off the side strip next to it. So the look is first moved to where the pieces that share texels
#     agree best about them (``_settled``): a pixel or two, which nobody sees; the steps, everybody.
#     The mat's ground is not even (clouded, lit from one side). The piece shown turned then meets its
#     neighbours a shade lighter or darker, and the piece's outline shows. So the painted pieces are evened
#     where they meet (``_evened``): a correction that is smooth within each patch and takes the step away
#     along every line where two pieces meet on the mat. Lines and lettering are not touched by it.
# The mat and the apron are painted one after the other, and each leaves the other's texels alone: the mat's
# fill stops at the banner's first row, and the apron fills nothing the mat has painted or filled. (The banner
# starts two texels under the second arm: its padding ran over the arm's last rows, a dark line along the
# mat's edge at two corners; and its colour stood four rows above the banner all along, where the game's own
# textures have the mat's filler down to the banner. The user: "I think the apron might be in the wrong place
# within the texture now? Maybe it's higher than it should be?", 2026-10-13.)
SHARED = 0.3            # pieces that share this much of the smaller one's texels are one patch
RIVAL = 0.9             # a piece this large against the patch's largest could be the one the patch was drawn for
CUT = 4                 # a patch is drawn this many times its size, then brought down in one step
PADDING = 3             # texels of a patch's own edge colours around it, kept exactly
MARGIN = 4              # texels around the patches' box that the fill takes too, where nothing else is drawn from
EVEN = 160              # how often the fill between the patches is evened out
SETTLE = 512            # the side at which a look is tried against itself to settle it
REACH = 8               # how far a look may be moved to settle it, in pixels of that side
SURE = 0.9              # ... and only where that takes this much of the disagreement away
SEAMS = 512             # the side at which a mat is drawn to find where its pieces meet
APART = 1.5             # pieces that meet, read this many texels apart there, are not one continued picture
ROUGH = 48.0            # a step this large where pieces meet is a line that does not meet, not a shade
TIES = 1.0              # how stiff the correction is within a patch (against the steps where pieces meet)
EASE = 1e-3             # ... and how much it is held to nothing
ROUNDS = 600            # the most rounds the correction is worked out in


def _pieces(faces, size):
    """The faces in groups that hang together: [(faces, places N x 2, texels N x 2)] with each corner's place
    in the look (0-1) and in the texture (texels). ``faces``: [(texture coordinates 3 x 2, places 3 x 2)]."""
    import numpy as np
    parent = list(range(len(faces)))

    def find(n):
        while parent[n] != n:
            parent[n] = parent[parent[n]]
            n = parent[n]
        return n
    seen = {}
    for n, (coords, places) in enumerate(faces):
        for corner in range(3):                 # faces that share a corner (same place, same texture coordinate)
            key = (*np.round(places[corner], 4), *np.round(coords[corner], 4))
            if key in seen:
                parent[find(n)] = find(seen[key])
            else:
                seen[key] = n
    groups = {}
    for n in range(len(faces)):
        groups.setdefault(find(n), []).append(n)
    pieces = []
    for members in groups.values():
        coords = np.vstack([faces[n][0] for n in members])
        base = np.floor(coords.min(0))          # (the model may count a texture from -1)
        pieces.append(([((faces[n][0] - base) * size, faces[n][1]) for n in members],
                       np.vstack([faces[n][1] for n in members]), (coords - base) * size))
    return pieces


def _footprint(piece, size):
    """The texels a piece's faces take (H x W bool)."""
    import numpy as np
    _, cover = _draw(piece[0], np.zeros((2, 2, 4), np.float32), size)
    return cover > 0.02


def _cut(faces, picture, rect, fine=CUT):
    """The faces of a piece drawn into the rectangle ``rect`` (top, bottom, left, right) of the texture, each
    face as the model maps it: (colours h x w x 4 float, how much of each texel the faces take 0-1).
    ``faces``: [(texture coordinates in texels 3 x 2, places in ``picture`` 0-1, 3 x 2)]. Drawn ``fine`` times
    the size and brought down in one step with the filter picture editors use (Lanczos), so that a picture
    finer than the texture loses no more than the texture's own size takes."""
    import numpy as np
    from PIL import Image
    top, bottom, left, right = rect
    high, wide = bottom - top, right - left
    moved = [((np.asarray(coords, np.float64) - (left, top)) * fine, places) for coords, places in faces]
    drawn, cover = _draw(moved, picture, (wide * fine, high * fine), 1)
    if fine == 1:
        return drawn, cover

    def down(channel):
        return np.asarray(Image.fromarray(np.ascontiguousarray(channel, dtype=np.float32), 'F').resize(
            (wide, high), Image.Resampling.LANCZOS))
    share = down(cover)
    colours = np.stack([down(drawn[..., channel] * cover) for channel in range(drawn.shape[2])], axis=-1)
    there = share > 1e-3
    colours[there] /= share[there][:, None]
    return np.clip(colours, 0.0, 255.0), np.clip(share, 0.0, 1.0)


def _paint(out, faces, picture, own=None, kept=None, spare=None, joined=False):
    """Paint the patches of the texture ``out`` (H x W x 4 float, changed in place) that ``faces`` take, from
    ``picture`` (the look's mat or apron). ``own``: the same part of the ring's own look, as ``out`` shows it
    now (it says which piece each patch was drawn for). ``kept``: the texels other things are drawn from
    (H x W bool): the fill around the patches stays clear of them. ``spare``: texels painted by themselves
    (the mat's for the apron, the apron's for the mat), left alone altogether. ``joined``: the faces lie side
    by side in the picture (a mat; not the four aprons, which all show one banner): the picture is settled
    for the pieces that share texels and the pieces are evened where they meet. Returns the texels painted
    or filled (H x W bool)."""
    import numpy as np
    high, wide = out.shape[:2]
    picture = np.asarray(picture, np.float32)
    own = np.asarray(own, np.float32) if own is not None else None
    pieces = _pieces(faces, (wide, high))
    if not pieces:
        return np.zeros((high, wide), bool)
    prints = [_footprint(piece, (wide, high)) for piece in pieces]
    areas = [int(p.sum()) for p in prints]
    # pieces that share texels are one patch
    patch = list(range(len(pieces)))

    def find(n):
        while patch[n] != n:
            patch[n] = patch[patch[n]]
            n = patch[n]
        return n
    for a in range(len(pieces)):
        for b in range(a + 1, len(pieces)):
            if areas[a] and areas[b] and (prints[a] & prints[b]).sum() >= SHARED * min(areas[a], areas[b]):
                patch[find(a)] = find(b)
    patches = {}
    for n in range(len(pieces)):
        if areas[n]:
            patches.setdefault(find(n), []).append(n)
    # the largest patches first, so that a small one inside a large one keeps its own texels
    order = sorted(patches, key=lambda key: -sum(areas[n] for n in patches[key]))
    before = out.copy()
    owner = np.full((high, wide), -1, np.int32)
    reach = []                                  # each patch's rectangle: (top, bottom, left, right)
    plans = []                                  # each patch's (rectangle, the piece it is painted from, its pieces)
    for key in order:
        members = sorted(patches[key], key=lambda n: -areas[n])
        whole = np.zeros((high, wide), bool)
        for n in members:
            whole |= prints[n]
        ys, xs = np.nonzero(whole)
        rect = (int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1)
        reach.append(rect)
        part = (slice(rect[0], rect[1]), slice(rect[2], rect[3]))
        rivals = [n for n in members if areas[n] >= RIVAL * areas[members[0]]]
        chosen = rivals[0]
        if own is not None and len(rivals) > 1:  # the piece the ring's own art was drawn for
            gaps = []
            for n in rivals:
                colours, cover = _cut(pieces[n][0], own, rect, 1)
                there = cover > 0.5
                gaps.append(float(np.abs(colours[there][:, :3] - before[part][there][:, :3]).mean()) if there.any() else np.inf)
            chosen = rivals[int(np.argmin(gaps))]
        plans.append((rect, chosen, members))
    if joined:
        picture = _settled(picture, pieces, plans)
    for number, (rect, chosen, _) in enumerate(plans):
        part = (slice(rect[0], rect[1]), slice(rect[2], rect[3]))
        colours, cover = _cut(pieces[chosen][0], picture, rect)
        there = cover > 0.25                     # (less of a texel than that: the padding's, below)
        out[part][there] = colours[there]
        owner[part][there] = number
    used = owner >= 0
    if not used.any():
        return used
    rows, columns = np.flatnonzero(used.any(1)), np.flatnonzero(used.any(0))
    box = np.zeros_like(used)
    box[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1] = True
    if kept is not None:                        # a little past the box too, where nothing else is drawn from
        around = np.zeros_like(used)
        around[max(rows[0] - MARGIN, 0):rows[-1] + 1 + MARGIN, max(columns[0] - MARGIN, 0):columns[-1] + 1 + MARGIN] = True
        box |= around & ~kept
        box &= ~kept | used
    if spare is not None:
        box &= ~spare | used
    # The texels of the patches' box that no face of the chosen pieces takes. Right beside a patch (its
    # padding) they are that patch's, wherever they lie: the game reads them along the patch's edge. (The two
    # arms lie in each other's rectangles. The column beside the second arm's corner was kept for the first
    # arm's fill: a thin blue line across the corner's white border; the user: "Still a little stray line",
    # 2026-10-13.) Further off, inside a patch's own rectangle they are that patch's (the corners of the mat's
    # middle, an octagon in a square, are filled from the octagon alone, whatever stands beside the square);
    # between the rectangles, the nearest patch's.
    claim = np.full((high, wide), -1, np.int32)
    for number, (top, bottom, left, right) in enumerate(reach):
        inside = np.zeros_like(used)
        inside[top:bottom, left:right] = True
        inside &= ~used
        claim[inside & (claim == -1)] = number
        claim[inside & (claim >= 0) & (claim != number)] = -2          # two rectangles: the nearer patch
    free = box & ~used & (claim == -1)
    if free.any():                              # between the rectangles: the nearest rectangle's patch
        ys, xs = np.nonzero(free)
        best = np.full(len(ys), np.inf)
        for number, (top, bottom, left, right) in enumerate(reach):
            dx = np.maximum(np.maximum(left - xs, xs - (right - 1)), 0)
            dy = np.maximum(np.maximum(top - ys, ys - (bottom - 1)), 0)
            away = np.hypot(dx, dy)
            nearer = away < best
            best[nearer] = away[nearer]
            claim[ys[nearer], xs[nearer]] = number
    source, done = owner.copy(), used.copy()
    fixed = used.copy()
    for ring in range(2 * max(high, wide)):
        todo = box & ~done
        if not todo.any():
            break
        total = np.zeros_like(out)
        count = np.zeros((high, wide), np.float32)
        winner = np.full((high, wide), -1, np.int32)
        near = ring < PADDING                   # (a patch's padding: before any rectangle's claim)
        for shift, axis in ((1, 0), (-1, 0), (1, 1), (-1, 1)):
            moved, there, whose = np.roll(out, shift, axis), np.roll(done, shift, axis), np.roll(source, shift, axis)
            if axis == 0:
                there[0 if shift == 1 else -1, :] = False
            else:
                there[:, 0 if shift == 1 else -1] = False
            take = todo & there & (near | (claim < 0) | (claim == whose)) & ((winner < 0) | (winner == whose))
            total[take] += moved[take]
            count[take] += 1
            winner[take] = whose[take]
        new = count > 0
        if not new.any():                       # (a rectangle its patch cannot reach: any neighbour will do)
            claim[todo] = -1
            continue
        out[new] = total[new] / count[new][:, None]
        source[new] = winner[new]
        done |= new
        if ring < PADDING:
            fixed = done.copy()
    # ... evened out beyond the padding, each patch's fill by itself
    soft = box & ~fixed
    if soft.any():
        rows, columns = np.flatnonzero(soft.any(1)), np.flatnonzero(soft.any(0))
        top, bottom = max(rows[0] - 1, 0), min(rows[-1] + 2, high)
        left, right = max(columns[0] - 1, 0), min(columns[-1] + 2, wide)
        area, mask, whose = out[top:bottom, left:right], soft[top:bottom, left:right], source[top:bottom, left:right]
        ids = np.pad(whose, 1, mode='edge')
        same = [(ids[1 + dy:ids.shape[0] - 1 + dy, 1 + dx:ids.shape[1] - 1 + dx] == whose).astype(np.float32)[..., None]
                for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1))]
        weight = sum(same)
        for _ in range(EVEN):
            padded = np.pad(area, ((1, 1), (1, 1), (0, 0)), mode='edge')
            near = (padded[:-2, 1:-1], padded[2:, 1:-1], padded[1:-1, :-2], padded[1:-1, 2:])
            mean = sum(colour * share for colour, share in zip(near, same)) / np.maximum(weight, 1.0)
            area[mask] = mean[mask]
    if joined:
        _evened(out, pieces, plans, picture, box & (source >= 0), source)
    return done


def _moved(picture, across, down):
    """The picture moved ``across`` pixels to the right and ``down`` pixels down, its edges drawn out to fill."""
    import numpy as np
    lower = np.roll(picture, down, axis=0)
    if down > 0:
        lower[:down] = picture[:1]
    elif down < 0:
        lower[down:] = picture[-1:]
    moved = np.roll(lower, across, axis=1)
    if across > 0:
        moved[:, :across] = lower[:, :1]
    elif across < 0:
        moved[:, across:] = lower[:, -1:]
    return moved


def _settled(picture, pieces, plans):
    """``picture`` (a mat's look, H x W x 4 float) moved to where the pieces that share texels agree best about
    them: for every texel two pieces take, what the one would paint there against what the other would.
    ``plans``: each patch's (rectangle, the piece it is painted from, its pieces). Moved by whole pixels (it
    loses nothing by that), no further than ``REACH``, and only where that takes a good part of the
    disagreement away (a mat that is not the same turned round at all has no such place)."""
    import numpy as np
    from PIL import Image
    first, second = [], []
    for rect, chosen, members in plans:
        if len(members) < 2:
            continue
        places, cover = _cut(pieces[chosen][0], None, rect, 1)
        for n in members:
            if n != chosen:
                others, also = _cut(pieces[n][0], None, rect, 1)
                both = (cover > 0.5) & (also > 0.5)
                first.append(places[both][:, :2])
                second.append(others[both][:, :2])
    if not first:
        return picture
    first, second = np.vstack(first).astype(np.float64), np.vstack(second).astype(np.float64)
    if len(first) < 64:
        return picture
    step = max(1, len(first) // 24000)
    first, second = first[::step], second[::step]
    small = np.asarray(Image.fromarray(_bytes(picture)[..., :3], 'RGB').resize(
        (SETTLE, SETTLE), Image.Resampling.LANCZOS), np.float32)

    def read(places, across, down):
        x = np.clip(places[:, 0] * SETTLE - 0.5 - across, 0.0, SETTLE - 1.001)
        y = np.clip(places[:, 1] * SETTLE - 0.5 - down, 0.0, SETTLE - 1.001)
        x0, y0 = x.astype(int), y.astype(int)
        fx, fy = (x - x0)[:, None], (y - y0)[:, None]
        return (small[y0, x0] * (1 - fx) * (1 - fy) + small[y0, x0 + 1] * fx * (1 - fy)
                + small[y0 + 1, x0] * (1 - fx) * fy + small[y0 + 1, x0 + 1] * fx * fy)

    def apart(across, down):
        return float(np.abs(read(first, across, down) - read(second, across, down)).mean())
    still = apart(0, 0)
    if still < 0.5:
        return picture
    best = (still, 0.0, 0.0)
    for down in range(-REACH, REACH + 1):
        for across in range(-REACH, REACH + 1):
            best = min(best, (apart(across, down), float(across), float(down)))
    for down in np.arange(best[2] - 0.75, best[2] + 0.76, 0.25):
        for across in np.arange(best[1] - 0.75, best[1] + 0.76, 0.25):
            best = min(best, (apart(across, down), float(across), float(down)))
    if best[0] > SURE * still:
        return picture
    across = int(round(best[1] * picture.shape[1] / SETTLE))
    down = int(round(best[2] * picture.shape[0] / SETTLE))
    return _moved(picture, across, down) if across or down else picture


def _evened(out, pieces, plans, picture, live, source):
    """Even the painted pieces of a mat where they meet. ``out``: the texture, painted and filled (changed in
    place); ``live``: its texels painted or filled (H x W bool), ``source``: the patch each belongs to;
    ``picture``: the look painted; ``plans``: each patch's (rectangle, the piece painted, its pieces).
    Along every line where two pieces meet that are not one continued picture, each side is asked how far
    it is off the look there: not at all where the piece is the one its patch was painted from; for a piece
    shown from texels painted for another place, by what the look has at that other place against what it
    has here (its ground a shade off). The correction takes the step between the two sides away and is
    otherwise as smooth as can be within each patch: what a careful hand does with a soft brush. A step too
    large to be a shade (a border line that does not quite meet) is given little weight: it is not smeared
    over the patch. (Read off the look alone, not off the texture: a mat no piece of which is shown twice is
    left exactly as painted.)"""
    import numpy as np
    from PIL import Image
    if not live.any():
        return
    patch_of = {n: number for number, (_, _, members) in enumerate(plans) for n in members}
    side = SEAMS
    piece_at = np.full((side, side), -1, np.int32)
    patch_at = np.full((side, side), -1, np.int32)
    where = np.zeros((side, side, 2), np.float64)                 # the texel each pixel of the mat is read at
    for n, piece in enumerate(pieces):
        if n not in patch_of:
            continue
        drawn, cover = _draw([(np.asarray(places, np.float64) * side, coords) for coords, places in piece[0]],
                             None, (side, side), 1)
        there = cover > 0.5
        piece_at[there], patch_at[there] = n, patch_of[n]
        where[there] = drawn[there][:, :2]
    rows, columns = np.flatnonzero(live.any(1)), np.flatnonzero(live.any(0))
    top, left = int(rows[0]), int(columns[0])
    high, wide = int(rows[-1]) + 1 - top, int(columns[-1]) + 1 - left
    live, source = live[top:top + high, left:left + wide], source[top:top + high, left:left + wide]
    colours = out[top:top + high, left:left + wide, :3].astype(np.float64)
    # each pixel as the game reads it: between four texels (those of its own patch)
    tx, ty = where[..., 0] - left - 0.5, where[..., 1] - top - 0.5
    x0, y0 = np.floor(tx).astype(int), np.floor(ty).astype(int)
    fx, fy = tx - x0, ty - y0
    index = np.zeros((side, side, 4), np.int64)
    share = np.zeros((side, side, 4), np.float64)
    for k, (dy, dx, part) in enumerate(((0, 0, (1 - fx) * (1 - fy)), (0, 1, fx * (1 - fy)),
                                        (1, 0, (1 - fx) * fy), (1, 1, fx * fy))):
        xx, yy = x0 + dx, y0 + dy
        fine = (patch_at >= 0) & (xx >= 0) & (xx < wide) & (yy >= 0) & (yy < high)
        xx, yy = np.clip(xx, 0, wide - 1), np.clip(yy, 0, high - 1)
        fine &= live[yy, xx] & (source[yy, xx] == patch_at)
        index[..., k] = np.where(fine, yy * wide + xx, 0)
        share[..., k] = np.where(fine, part, 0.0)
    total = share.sum(-1)
    seen = total > 0.5
    share[seen] /= total[seen][:, None]
    # where two pieces meet that are not one continued picture
    one, other = [], []
    for axis in (0, 1):
        a = (slice(None, -1), slice(None)) if axis == 0 else (slice(None), slice(None, -1))
        b = (slice(1, None), slice(None)) if axis == 0 else (slice(None), slice(1, None))
        meet = seen[a] & seen[b] & (piece_at[a] != piece_at[b]) & (
            (patch_at[a] != patch_at[b]) | (np.abs(where[a] - where[b]).max(-1) > APART))
        ys, xs = np.nonzero(meet)
        one.append(ys * side + xs)
        other.append(ys * side + xs + (side if axis == 0 else 1))
    one, other = np.concatenate(one), np.concatenate(other)
    if not len(one):
        return
    # how far each of those pixels is off the look
    wanted = np.asarray(Image.fromarray(_bytes(picture)[..., :3], 'RGB').resize(
        (side, side), Image.Resampling.LANCZOS), np.float64)
    flat = wanted.reshape(-1, 3)
    spots = where.reshape(-1, 2)
    pixels = np.unique(np.concatenate([one, other]))
    whose = piece_at.ravel()[pixels]
    off = np.zeros((side * side, 3))
    known = np.zeros(side * side, bool)
    for n in np.unique(whose):
        mine = pixels[whose == n]
        chosen = plans[patch_of[n]][1]
        if n == chosen:
            known[mine] = True
            continue
        at = spots[mine]                        # the texels read: where does the painted piece have them?
        place = np.zeros((len(mine), 2))
        best = np.full(len(mine), -np.inf)
        for coords, places in pieces[chosen][0]:
            (ax, ay), (bx, by), (cx, cy) = np.asarray(coords, np.float64)
            area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
            if abs(area) < 1e-9:
                continue
            w0 = ((bx - at[:, 0]) * (cy - at[:, 1]) - (cx - at[:, 0]) * (by - at[:, 1])) / area
            w1 = ((cx - at[:, 0]) * (ay - at[:, 1]) - (ax - at[:, 0]) * (cy - at[:, 1])) / area
            w2 = 1.0 - w0 - w1
            inside = np.minimum(np.minimum(w0, w1), w2)
            nearer = inside > best
            best[nearer] = inside[nearer]
            place[nearer] = (w0[nearer, None] * places[0] + w1[nearer, None] * places[1]
                             + w2[nearer, None] * places[2])
        found = best > -0.05                    # (a little outside its faces: the pieces do not fit to a hair)
        x = np.clip(place[found, 0] * side - 0.5, 0.0, side - 1.001)
        y = np.clip(place[found, 1] * side - 0.5, 0.0, side - 1.001)
        x0, y0 = x.astype(int), y.astype(int)
        fx, fy = (x - x0)[:, None], (y - y0)[:, None]
        there = (wanted[y0, x0] * (1 - fx) * (1 - fy) + wanted[y0, x0 + 1] * fx * (1 - fy)
                 + wanted[y0 + 1, x0] * (1 - fx) * fy + wanted[y0 + 1, x0 + 1] * fx * fy)
        off[mine[found]] = there - flat[mine[found]]
        known[mine[found]] = True
    both = known[one] & known[other]
    one, other = one[both], other[both]
    if not len(one):
        return
    step = off[one] - off[other]                                  # (the step to take away, each colour)
    if float(np.abs(step).max()) < 0.5:
        return
    weight = 1.0 / (1.0 + (np.abs(step).max(1) / ROUGH) ** 2)
    index, share = index.reshape(-1, 4), share.reshape(-1, 4)
    texels = np.concatenate([index[one], index[other]], axis=1)   # M x 8
    parts = np.concatenate([share[one], -share[other]], axis=1)
    count = high * wide
    across = live[:, :-1] & live[:, 1:] & (source[:, :-1] == source[:, 1:])
    down = live[:-1] & live[1:] & (source[:-1] == source[1:])

    def gathered(values):                                         # (M x 3 at the meetings -> texels x 3)
        return np.stack([np.bincount(texels.ravel(), (parts * values[:, None, c]).ravel(), count)
                         for c in range(3)], axis=1)

    def worked(c):
        flat = c.reshape(high, wide, 3)
        stiff = np.zeros_like(flat)
        d = (flat[:, :-1] - flat[:, 1:]) * across[..., None]
        stiff[:, :-1] += d
        stiff[:, 1:] -= d
        d = (flat[:-1] - flat[1:]) * down[..., None]
        stiff[:-1] += d
        stiff[1:] -= d
        met = (parts[..., None] * c[texels]).sum(1) * weight[:, None]
        return gathered(met) + TIES * stiff.reshape(-1, 3) + EASE * c
    links = np.zeros((high, wide))
    links[:, :-1] += across
    links[:, 1:] += across
    links[:-1] += down
    links[1:] += down
    scale = (TIES * links.ravel() + EASE + np.bincount(texels.ravel(), (parts ** 2 * weight[:, None]).ravel(), count))[:, None]
    aim = -gathered(step * weight[:, None])
    change = np.zeros((count, 3))
    left_over = aim.copy()
    ahead = left_over / scale
    way = ahead.copy()
    power = float((left_over * ahead).sum())
    enough = 1e-8 * float((aim * aim).sum())
    for _ in range(ROUNDS):
        if power <= 0.0:
            break
        pushed = worked(way)
        length = power / float((way * pushed).sum())
        change += length * way
        left_over -= length * pushed
        if float((left_over * left_over).sum()) < enough:
            break
        ahead = left_over / scale
        next_power = float((left_over * ahead).sum())
        way = ahead + (next_power / power) * way
        power = next_power
    change = change.reshape(high, wide, 3) * live[..., None]
    out[top:top + high, left:left + wide, :3] = np.clip(colours + change, 0.0, 255.0)


def _wider(mask):
    """A mask (H x W bool) one texel wider all round."""
    grown = mask.copy()
    grown[1:] |= mask[:-1]
    grown[:-1] |= mask[1:]
    grown[:, 1:] |= mask[:, :-1]
    grown[:, :-1] |= mask[:, 1:]
    return grown


def _taken(models, size, but=()):
    """The texels the faces of ``models`` (their geometries) are drawn from (H x W bool), one texel wider all
    round; ``but``: faces left out, as (texture coordinates, places) pairs like ``_paint``'s."""
    import numpy as np
    wide, high = size
    skip = {np.round(np.asarray(coords, np.float64), 5).tobytes() for coords, _ in but}
    faces = []
    for geo in models:
        for corners, coords in _faces(geo, lambda p: True):
            if np.round(coords, 5).tobytes() in skip:
                continue
            coords = coords - np.floor(coords.min(0))
            faces.append((coords * (wide, high), np.zeros((3, 2))))
    taken = np.zeros((high, wide), bool)
    if faces:
        _, cover = _draw(faces, np.zeros((2, 2, 4), np.float32), (wide, high))
        taken = cover > 0.02
    return _wider(taken)


def repainted(texture, model, seen, others=(), parts=('mat', 'apron')):
    """A ring's texture picture (``texture_array``) with the mat and the apron of the look ``seen`` painted
    where the ring's mat model ``model`` (bytes) takes its mat and its aprons from; everything else of the
    texture (corner pads, turnbuckles, posts) as it is. ``others``: the ring's other models (bytes: corner
    pads, turnbuckles), so that what they are drawn from is known and left alone. ``parts``: the mat, the
    apron or both (the other as it is: the apron alone keeps to its own texels and the row over them).
    Returns an RGBA uint8 array."""
    import numpy as np
    geo = geometry(bytes(model))
    flat, half = mat_faces(geo)
    out = np.asarray(texture, np.float32).copy()
    high, wide = out.shape[:2]
    own = look(model, out, SIZE // 2)           # (the ring as it is: it says how its texture is laid out)
    mat = [(uv, np.column_stack([(p[:, 0] / half + 1) / 2, (p[:, 2] / half + 1) / 2])) for p, uv in flat]
    walls = []
    for faces, along in apron_faces(geo, half):
        walls += [(uv, np.column_stack([(along(p) + 1) / 2, (HEIGHT - p[:, 1]) / HEIGHT])) for p, uv in faces]
    kept = None
    if others:                                  # what the rest of the ring is drawn from (else: the box only)
        try:
            kept = _taken([geo, *(geometry(bytes(other)) for other in others)], (wide, high), but=mat + walls)
        except Exception:
            kept = None
    banner = np.zeros((high, wide), bool)       # the aprons' own texels: not the mat's to fill
    for piece in _pieces(walls, (wide, high)):
        banner |= _footprint(piece, (wide, high))
    near = _wider(banner)                       # (with the texels its edges are read from: they start within one)
    painted = None
    if 'mat' in parts:
        painted = _paint(out, mat, seen.top, own.top, kept, near, joined=True)
    if 'apron' in parts:
        if painted is None:                     # the mat as it is: the apron no further than its own row round it
            spare = ~near
            if banner.any():
                rows, columns = np.flatnonzero(banner.any(1)), np.flatnonzero(banner.any(0))
                spare[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1] = False
            painted = spare
        _paint(out, walls, seen.front, own.front, kept, painted)
    out[..., 3] = np.asarray(texture)[..., 3]
    return _bytes(out)


# --------------------------------------------------------------------- colours of a texture
def in_colours(pixels, limit=256, rounds=10):
    """``pixels`` (H x W x 4 uint8) in at most ``limit`` colours chosen for this picture: a median cut of its
    colours for a start, then each colour moved to the middle of the pixels it stands for and the pixels
    shared out again, a few times over. A picture that has no more colours is returned as it is.

    A ring's texture is one picture of 256 colours for its mat, its apron and its corner pieces together. The
    general texture writer picks them quickly (``image_conversion``: an octree), which kept 102 of the 256
    for Red's Pancrase mat in KOC II's ring and left it in blotches (the user: "looks very low resolution",
    2026-10-13). Chosen this way the same texture uses all 256 and is a tenth as far from the painted one
    (0.4 of 255 on average for 3.5; the corner pieces' part 0.7 for 3.4)."""
    import numpy as np
    from PIL import Image
    pixels = np.ascontiguousarray(pixels, dtype=np.uint8)
    colours, where, counts = np.unique(pixels.reshape(-1, 4), axis=0, return_inverse=True, return_counts=True)
    if len(colours) <= limit:
        return pixels
    where = where.reshape(-1)
    start = Image.fromarray(pixels[..., :3], 'RGB').quantize(colors=limit, method=Image.Quantize.MEDIANCUT,
                                                           dither=Image.Dither.NONE)
    used = len(start.getcolors(limit) or ()) or limit
    palette = np.asarray(start.getpalette()[:used * 3], np.float32).reshape(-1, 3)
    opaque = float(np.bincount(colours[:, 3], weights=counts, minlength=256).argmax())
    palette = np.column_stack([palette, np.full(len(palette), opaque, np.float32)])
    if len(palette) < limit:                    # (room left: the commonest colours it has not got)
        spare = colours[np.argsort(-counts)[:limit - len(palette)]].astype(np.float32)
        palette = np.vstack([palette, spare])
    points, weights = colours.astype(np.float32), counts.astype(np.float64)

    def nearest():
        chosen = np.empty(len(points), np.int64)
        away = np.empty(len(points), np.float32)
        for first in range(0, len(points), 8192):
            block = points[first:first + 8192]
            gaps = ((block[:, None, :] - palette[None, :, :]) ** 2).sum(-1)
            chosen[first:first + 8192] = gaps.argmin(1)
            away[first:first + 8192] = gaps.min(1)
        return chosen, away
    for _ in range(rounds):
        chosen, away = nearest()
        share = np.bincount(chosen, weights=weights, minlength=len(palette))
        for channel in range(4):
            total = np.bincount(chosen, weights=weights * points[:, channel], minlength=len(palette))
            palette[share > 0, channel] = (total[share > 0] / share[share > 0]).astype(np.float32)
        idle = np.flatnonzero(share == 0)
        if len(idle):                           # a colour nothing took: where the picture is worst served
            worst = np.argsort(-(away * weights))[:len(idle)]
            palette[idle[:len(worst)]] = points[worst]
    palette = np.clip(np.rint(palette), 0, 255)
    chosen, _ = nearest()
    return palette.astype(np.uint8)[chosen][where].reshape(pixels.shape)
