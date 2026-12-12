"""A game screen drawn as the game draws it, from its sprites in draw order and the project's textures — for Game
Text's screen previews (the user, 2026-10-26: "Can you make it so that there is an accurate render of the screens
that use the in-game textures, text etc").

The PS2 draws each sprite as a quad: its texture sampled at every pixel's centre (the nearest texel; the edit screens
never smooth: model.caption_mapping), modulated by the vertex colours (the GS's MODULATE: colour × vertex / 0x80, so
0x80 is 1.0 and 0xFF almost 2.0; alpha the same), then blended onto what is there — the usual (Cs - Cd) × As + Cd
with As 0x80 = 1.0, or added. Textures come as display pictures (referee_art.sheet_image: PS2 alpha 0x80 scaled to
255), so a texel's alpha is read back to the GS's 0-0x80.

    picture = screen_render.render(sprites, texture)    # texture(key) -> the picture of a sprite's texture, or None
"""
from dataclasses import dataclass

SIZE = (640, 448)


@dataclass(frozen=True)
class Sprite:
    """One quad of a screen: ``texture`` its key (None: untextured, colour alone), ``uv`` its texture rectangle
    (u0, v0, u1, v1 texels; u1 < u0 draws it mirrored), ``screen`` its rectangle (x0, y0, x1, y1 pixels), ``colours``
    its four vertex colours (top left, top right, bottom left, bottom right; (r, g, b, a), 0x80 = 1.0), ``blend`` 'over'
    or 'add', ``smooth`` whether the texture is sampled bilinearly, ``clip`` the scissor rectangle it is drawn inside
    (x0, y0, x1, y1; None: the screen)."""
    texture: object
    uv: tuple
    screen: tuple
    colours: tuple = ((0x80, 0x80, 0x80, 0x80),) * 4
    blend: str = 'over'
    smooth: bool = False
    clip: tuple = None


@dataclass(frozen=True)
class Prim:
    """Primitives a screen's code draws that are not sprites (the tracing agent's code_prims: the parameter charts'
    fans and line strips, a strip drawing an emblem …): ``kind`` 'triangles' (``points`` three a triangle), 'strip'
    (each point with the two before it), 'fan' (each point with the one before it and the first), 'lines' (two a
    segment) or 'linestrip' (each point joined to the one before it); ``colours`` one (r, g, b, a) a point,
    Gouraud-shaded between them; ``texture`` / ``uvs`` (one (u, v) a point) when textured; ``blend``, ``clip`` as a
    sprite's."""
    kind: str
    points: tuple
    colours: tuple
    texture: object = None
    uvs: tuple = None
    blend: str = 'over'
    clip: tuple = None


def _blend_pixels(canvas, ys, xs, source, blend):
    """``source`` (n, 4: r g b a, GS alpha 0x80 = 1.0) put at pixels (ys, xs) of ``canvas`` as a sprite's are."""
    import numpy as np
    under = canvas[ys, xs]
    alpha = np.clip(source[:, 3:4], 0, 255)
    if blend == 'opaque':
        canvas[ys, xs] = np.clip(source[:, :3], 0, 255)
    elif blend == 'add':
        canvas[ys, xs] = np.minimum(255, under + ((source[:, :3] * alpha) >> 7))
    else:
        canvas[ys, xs] = np.clip(under + (((source[:, :3] - under) * alpha) >> 7), 0, 255)


def _shaded(prim, weights, corners, picture):
    """The colours of the pixels with barycentric ``weights`` (n, k) over a primitive's ``corners`` (its point
    indices): Gouraud colour, times the texel sampled at the weighted UV when textured — the GS's MODULATE."""
    import numpy as np
    colours = np.asarray([prim.colours[i] for i in corners], np.float32)
    shade = np.rint(weights @ colours).astype(np.int32)
    if picture is None or prim.uvs is None:
        source = shade.copy()
        source[:, :3] = np.minimum(255, source[:, :3])
        return source
    uvs = np.asarray([prim.uvs[i] for i in corners], np.float32)
    uv = weights @ uvs
    texels = np.asarray(picture.convert('RGBA'), np.int32)
    h, w = texels.shape[:2]
    tex = texels[np.clip(np.floor(uv[:, 1]).astype(int), 0, h - 1), np.clip(np.floor(uv[:, 0]).astype(int), 0, w - 1)]
    tex = tex.copy()
    tex[:, 3] = np.rint(tex[:, 3] * 0x80 / 255).astype(np.int32)
    source = (tex * shade) >> 7
    source[:, :3] = np.minimum(255, source[:, :3])
    return source


def _draw_prim(canvas, prim, picture, size):
    """A Prim drawn onto ``canvas``: its triangles filled (each pixel whose centre is inside), its lines one pixel
    wide."""
    import numpy as np
    width, height = size
    cx0, cy0, cx1, cy1 = 0, 0, width, height
    if prim.clip is not None:
        cx0, cy0 = max(cx0, int(prim.clip[0])), max(cy0, int(prim.clip[1]))
        cx1, cy1 = min(cx1, int(prim.clip[2])), min(cy1, int(prim.clip[3]))
    points = np.asarray(prim.points, np.float32)
    count = len(points)
    if prim.kind in ('triangles', 'strip', 'fan'):
        corners = [(t, t + 1, t + 2) for t in range(0, count - 2, 3)] if prim.kind == 'triangles' else \
            [(t, t + 1, t + 2) for t in range(count - 2)] if prim.kind == 'strip' else \
            [(0, t + 1, t + 2) for t in range(count - 2)]
        drawn = np.zeros((height, width), bool) if prim.kind != 'triangles' else None   # (a strip's or fan's
        for corner in corners:          # triangles share their edges: each pixel drawn once, as the GS's fill rule)
            (ax, ay), (bx, by), (qx, qy) = points[list(corner)]
            area = (bx - ax) * (qy - ay) - (by - ay) * (qx - ax)
            if abs(area) < 1e-6:
                continue
            x0, x1 = max(cx0, int(np.floor(min(ax, bx, qx)))), min(cx1, int(np.ceil(max(ax, bx, qx))))
            y0, y1 = max(cy0, int(np.floor(min(ay, by, qy)))), min(cy1, int(np.ceil(max(ay, by, qy))))
            if x1 <= x0 or y1 <= y0:
                continue
            ys, xs = np.mgrid[y0:y1, x0:x1]
            px, py = xs + 0.5, ys + 0.5
            w0 = ((bx - px) * (qy - py) - (by - py) * (qx - px)) / area
            w1 = ((qx - px) * (ay - py) - (qy - py) * (ax - px)) / area
            w2 = 1 - w0 - w1
            inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
            if drawn is not None:
                inside &= ~drawn[y0:y1, x0:x1]
                drawn[y0:y1, x0:x1] |= inside
            if not inside.any():
                continue
            weights = np.stack([w0[inside], w1[inside], w2[inside]], axis=1)
            _blend_pixels(canvas, ys[inside], xs[inside], _shaded(prim, weights, corner, picture), prim.blend)
    else:
        segments = [(t, t + 1) for t in range(0, count - 1, 2)] if prim.kind == 'lines' else \
            [(t, t + 1) for t in range(count - 1)]
        for segment in segments:
            (ax, ay), (bx, by) = points[list(segment)]
            steps = max(1, int(np.ceil(max(abs(bx - ax), abs(by - ay)) * 2)))
            f = np.linspace(0, 1, steps + 1)
            xs, ys = np.floor(ax + (bx - ax) * f).astype(int), np.floor(ay + (by - ay) * f).astype(int)
            keep = (xs >= cx0) & (xs < cx1) & (ys >= cy0) & (ys < cy1)
            if not keep.any():
                continue
            pixels, first = np.unique(np.stack([ys[keep], xs[keep]], axis=1), axis=0, return_index=True)
            share = f[keep][first]
            weights = np.stack([1 - share, share], axis=1)
            _blend_pixels(canvas, pixels[:, 0], pixels[:, 1], _shaded(prim, weights, segment, picture), prim.blend)


def _corners(colours, width, height):
    """The vertex colours spread over a quad (bilinear between its corners), 0-0x80 = 0-1.0: (height, width, 4)."""
    import numpy as np
    c = np.asarray(colours, np.float32).reshape(2, 2, 4) / 0x80
    if (c == c[0, 0]).all():
        return np.broadcast_to(c[0, 0], (height, width, 4))
    fy = ((np.arange(height) + 0.5) / max(1, height))[:, None, None]
    fx = ((np.arange(width) + 0.5) / max(1, width))[None, :, None]
    top = c[0, 0] * (1 - fx) + c[0, 1] * fx
    bottom = c[1, 0] * (1 - fx) + c[1, 1] * fx
    return top * (1 - fy) + bottom * fy


def _sampled(picture, uv, width, height, smooth):
    """``picture``'s rectangle ``uv`` sampled onto ``width`` × ``height`` pixels (each pixel's centre; the edge texels
    repeated past the picture's edge): float RGBA, alpha 0-1.0 of the GS's 0x80."""
    import numpy as np
    texels = np.asarray(picture.convert('RGBA'), np.float32)
    u0, v0, u1, v1 = uv
    us = u0 + (np.arange(width) + 0.5) * (u1 - u0) / max(1, width)
    vs = v0 + (np.arange(height) + 0.5) * (v1 - v0) / max(1, height)
    h, w = texels.shape[:2]
    if not smooth:
        cols = np.clip(np.floor(us).astype(int), 0, w - 1)
        rows = np.clip(np.floor(vs).astype(int), 0, h - 1)
        out = texels[rows][:, cols]
    else:
        ux, vy = us - 0.5, vs - 0.5
        c0 = np.clip(np.floor(ux).astype(int), 0, w - 1)
        r0 = np.clip(np.floor(vy).astype(int), 0, h - 1)
        c1, r1 = np.clip(c0 + 1, 0, w - 1), np.clip(r0 + 1, 0, h - 1)
        fx = np.clip(ux - np.floor(ux), 0, 1)[None, :, None]
        fy = np.clip(vy - np.floor(vy), 0, 1)[:, None, None]
        top = texels[r0][:, c0] * (1 - fx) + texels[r0][:, c1] * fx
        bottom = texels[r1][:, c0] * (1 - fx) + texels[r1][:, c1] * fx
        out = top * (1 - fy) + bottom * fy
    out = out.copy()
    out[..., 3] /= 255.0                        # (the display picture's 255: the GS's 0x80, 1.0)
    return out


def render(sprites, texture, size=SIZE, background=(0, 0, 0)):
    """The screen ``size`` (width, height) with ``sprites`` drawn in their order onto ``background``: an RGB picture.
    ``texture(key)``: the picture of a sprite's texture (None: the sprite is skipped, its texture unknown)."""
    import numpy as np
    from PIL import Image
    width, height = size
    canvas = np.empty((height, width, 3), np.int32)
    canvas[:] = background
    pictures = {}
    for sprite in sprites:
        if isinstance(sprite, Prim):            # (triangles / lines the code draws: the charts, an emblem's strip)
            picture = None
            if sprite.texture is not None:
                if sprite.texture not in pictures:
                    pictures[sprite.texture] = texture(sprite.texture)
                picture = pictures[sprite.texture]
                if picture is None:
                    continue
            _draw_prim(canvas, sprite, picture, size)
            continue
        x0, y0, x1, y1 = (int(round(v)) for v in sprite.screen)
        if x1 < x0:
            x0, x1 = x1, x0
        if y1 < y0:
            y0, y1 = y1, y0
        cx0, cy0, cx1, cy1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
        if sprite.clip is not None:             # (the scissor the game sets round it)
            cx0, cy0 = max(cx0, int(sprite.clip[0])), max(cy0, int(sprite.clip[1]))
            cx1, cy1 = min(cx1, int(sprite.clip[2])), min(cy1, int(sprite.clip[3]))
        if cx1 <= cx0 or cy1 <= cy0:
            continue
        quad_w, quad_h = x1 - x0, y1 - y0
        # (the GS's own integer arithmetic — the tracing agent's reading: a texel modulated by the vertex colour is
        # (texel × colour) >> 7, alpha the same; a blend is Cd + (((Cs − Cd) × As) >> 7), the shift arithmetic, so
        # 16 under a black strip of alpha 26 comes to 16 + (−416 >> 7) = 12; then clamped to 0–255)
        shade = np.rint(_corners(sprite.colours, quad_w, quad_h) * 0x80).astype(np.int32)
        if sprite.texture is not None:
            if sprite.texture not in pictures:
                pictures[sprite.texture] = texture(sprite.texture)
            picture = pictures[sprite.texture]
            if picture is None:
                continue
            texels = _sampled(picture, sprite.uv, quad_w, quad_h, sprite.smooth)
            tex = np.rint(texels).astype(np.int32)
            tex[..., 3] = np.rint(texels[..., 3] * 0x80).astype(np.int32)   # (the picture's 255 is the GS's 0x80)
            source = (tex * shade) >> 7
            source[..., :3] = np.minimum(255, source[..., :3])
        else:                                   # (untextured: the vertex colour itself, 8 bits, as the GS takes it)
            source = np.empty((quad_h, quad_w, 4), np.int32)
            source[..., :3] = np.minimum(255, shade[..., :3])
            source[..., 3] = shade[..., 3]
        source = source[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
        alpha = np.clip(source[..., 3:4], 0, 255)
        under = canvas[cy0:cy1, cx0:cx1]
        if sprite.blend == 'opaque':            # (no blending: the texels as they are, whatever their alpha)
            canvas[cy0:cy1, cx0:cx1] = np.clip(source[..., :3], 0, 255)
        elif sprite.blend == 'add':
            canvas[cy0:cy1, cx0:cx1] = np.minimum(255, under + ((source[..., :3] * alpha) >> 7))
        else:
            canvas[cy0:cy1, cx0:cx1] = np.clip(under + (((source[..., :3] - under) * alpha) >> 7), 0, 255)
    return Image.fromarray(canvas.astype(np.uint8), 'RGB')
