"""A ring piece's own part of the ring's texture, for the Arenas page: saved as a picture to paint over, and a
picture of the user's put back in its place.

KOC II draws every piece of a ring (corner pads, turnbuckles, posts, the mat and its apron) from one texture
picture (512 x 256; the extra pads from a second one). Which texels a piece takes is in its model: each face
carries the texture coordinates of its corners (``arena_picture``: the same faces the mat is painted through).
A piece's part of the texture is the box round the texels its faces take (``area``): saved, it is that box of
the texture as it stands; brought back, the picture (made the box's size) is written where the piece's faces
take their texels and a few texels round them (the game reads a little past a face's edge), and nowhere that
another piece of the ring is drawn from. The rest of the texture stays as it is.

Red and Green give every corner piece texture files of its own (a ring's 23: the mat 512 x 512, a pad two of
64 x 64, a turnbuckle one of 64 x 64, a post one of 32 x 32; ``arena_parts``): a piece's picture is those
files, side by side.
"""
PADDING = 3             # texels round a piece's own that its picture is written to as well, where no other piece reads


def _faces(raw, size):
    """[(texture coordinates in texels 3 x 2, None)] of every face of a model (bytes), for a texture of
    ``size`` (width, height). A face counts its texture from the whole number under its least coordinate (the
    models count some from -1), as the game repeats the picture."""
    import numpy as np
    from koctool.model import arena_picture
    geo = arena_picture.geometry(bytes(raw))
    found = []
    for _, coords in arena_picture._faces(geo, lambda p: True):
        coords = np.asarray(coords, np.float64)
        found.append(((coords - np.floor(coords.min(0))) * size, np.zeros((3, 2))))
    return found


_TAKEN = {}             # (the model's digest, size, which): its texels (the rings share most pieces' models)


def taken(raw, size, which=None):
    """The texels a model's faces take (H x W bool): every texel a face covers any part of. ``which``: of a
    mat model, its mat ('mat') or its aprons ('apron') alone. Worked out once per model file and texture size
    (the piece chooser reads every ring's pieces, every corner's); a copy is returned."""
    import hashlib
    import numpy as np
    from koctool.model import arena_picture
    key = (hashlib.sha1(bytes(raw)).digest(), tuple(size), which)
    found = _TAKEN.get(key)
    if found is None:
        wide, high = size
        faces = _faces(raw, size) if which is None else _mat_faces(raw, size, which)
        if not faces:
            found = np.zeros((high, wide), bool)
        else:
            _, cover = arena_picture._draw(faces, np.zeros((2, 2, 4), np.float32), (wide, high))
            found = cover > 0.02
        if len(_TAKEN) >= 128:
            _TAKEN.clear()
        _TAKEN[key] = found
    return found.copy()


def _mat_faces(raw, size, which):
    """As ``_faces``, the mat's faces or the aprons' of a mat model (``arena_picture``)."""
    import numpy as np
    from koctool.model import arena_picture
    geo = arena_picture.geometry(bytes(raw))
    flat, half = arena_picture.mat_faces(geo)
    if which == 'mat':
        chosen = [coords for _, coords in flat]
    else:
        chosen = [coords for faces, _ in arena_picture.apron_faces(geo, half) for _, coords in faces]
    found = []
    for coords in chosen:
        coords = np.asarray(coords, np.float64)
        found.append(((coords - np.floor(coords.min(0))) * size, np.zeros((3, 2))))
    return found


def area(raw, size, which=None):
    """(the texels a piece takes, its box (left, top, right, bottom)) in a texture of ``size``; the box is None
    for a model that takes none. ``which``: as ``taken``."""
    import numpy as np
    mine = taken(raw, size, which)
    if not mine.any():
        return mine, None
    rows, columns = np.flatnonzero(mine.any(1)), np.flatnonzero(mine.any(0))
    return mine, (int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1)


def piece_picture(pixels, raw, which=None):
    """A piece's part of the texture (``pixels``: H x W x 4 as ``arena_picture.texture_array`` shows it) as a
    PIL RGBA picture, its box's size; None for a piece that takes no texels. ``which``: as ``taken``."""
    import numpy as np
    from PIL import Image
    pixels = np.asarray(pixels)
    _, box = area(raw, (pixels.shape[1], pixels.shape[0]), which)
    if box is None:
        return None
    left, top, right, bottom = box
    return Image.fromarray(np.clip(np.rint(pixels[top:bottom, left:right]), 0, 255).astype(np.uint8), 'RGBA')


def piece_painted(pixels, raw, picture, others=(), which=None):
    """The texture ``pixels`` (H x W x 4) with ``picture`` (PIL, any size: made the size of the piece's box)
    written where the piece ``raw`` takes its texels, and ``PADDING`` texels round them where none of
    ``others`` (the ring's other models, bytes) is drawn from. The texture's opacity stays as it was (the
    pieces are drawn opaque). ``which``: a mat model's mat or aprons alone (the other's texels left alone).
    Returns an RGBA uint8 array; the texture as it was for a piece that takes none."""
    import numpy as np
    from PIL import Image
    from koctool.model.arena_picture import _wider
    out = np.array(pixels, dtype=np.float32, copy=True)
    high, wide = out.shape[:2]
    mine, box = area(raw, (wide, high), which)
    if box is None:
        return np.clip(np.rint(out), 0, 255).astype(np.uint8)
    left, top, right, bottom = box
    made = picture.convert('RGBA')
    if made.size != (right - left, bottom - top):
        made = made.resize((right - left, bottom - top), Image.Resampling.LANCZOS)
    theirs = np.zeros((high, wide), bool)
    for other in others:
        if bytes(other) != bytes(raw):
            theirs |= taken(other, (wide, high))
    if which is not None:
        theirs |= taken(raw, (wide, high), 'apron' if which == 'mat' else 'mat')
    reach = mine.copy()
    for _ in range(PADDING):
        reach = _wider(reach)
    write = np.zeros((high, wide), bool)
    write[top:bottom, left:right] = True
    write &= mine | (reach & ~theirs)
    colours = np.asarray(made, np.float32)
    part = out[top:bottom, left:right]
    inside = write[top:bottom, left:right]
    part[inside, :3] = colours[inside, :3]
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


def pictures_side_by_side(pictures):
    """Several texture pictures (PIL) as one picture, side by side, tops level (a Red / Green piece's files)."""
    from PIL import Image
    wide = sum(p.width for p in pictures)
    high = max(p.height for p in pictures)
    sheet = Image.new('RGBA', (wide, high), (0, 0, 0, 0))
    x = 0
    for picture in pictures:
        sheet.paste(picture.convert('RGBA'), (x, 0))
        x += picture.width
    return sheet


def pictures_apart(picture, sizes):
    """A picture laid out as ``pictures_side_by_side`` lays out pictures of ``sizes`` [(width, height)] cut
    back into them (made that layout's size first, when it is not)."""
    from PIL import Image
    wide, high = sum(w for w, _ in sizes), max(h for _, h in sizes)
    picture = picture.convert('RGBA')
    if picture.size != (wide, high):
        picture = picture.resize((wide, high), Image.Resampling.LANCZOS)
    parts, x = [], 0
    for w, h in sizes:
        parts.append(picture.crop((x, 0, x + w, h)))
        x += w
    return parts
