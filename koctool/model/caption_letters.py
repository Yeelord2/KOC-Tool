"""KOC II's gold heading lettering (the Parameter screen's OFFENSE / DEFENSE, model.caption_art's 'gold' style)
drawn for any capital letter or digit, as the game draws its own six (O F E N S D).

No font of the computer is that lettering (scratch font_match.py, 2026-10-21; the user: "Yellow font is still not
a match"). It is a thin, wide, square lettering of the Eurostile Extended kind drawn small: strokes about one and a
half pixels wide, capitals twelve rows tall and about as wide, their corners cut on the slant, the whole leaning a
pixel in six. So a letter the game never drew is drawn the same way: its strokes (``SKELETONS``, the square forms
of that lettering) laid down with the pen and corners measured on the game's own letters (``PEN``, ``CUT``), as
wide as theirs, leaning as they do, and smoothed as they are.

    cover, top = letter('C', slant=0.16)    # how much of each pixel it covers; the row its capitals' tops are on
"""
FINE = 8                # drawn this many times larger, then reduced (smooth edges, as the game's)
# Fitted to the game's own O F E N S D, each letter alone, pixel for pixel (scratch gold_calibrate.py, 2026-10-21:
# pen, corner cut, where the pen falls in a pixel, the capitals' height and each letter's width searched together).
PEN = 1.8               # the strokes' width (pixels)
CUT = 3.0               # how far a corner is cut on the slant (pixels)
SHIFT = (0.0, 0.5)      # where the pen falls within a pixel
TALL = 12.5             # the capitals' height for the headings' 13 rows of ink
BAR = 0.5               # the middle bars stand at this height of the letter
# Widths as a share of the capitals' height: the game's own six as measured (O 0.92, F 0.85, E 0.88, N 1.01,
# S 1.05, D 0.92), the rest in their proportions in this kind of lettering.
WIDTH = {'O': 0.92, 'F': 0.85, 'E': 0.88, 'N': 1.01, 'S': 1.05, 'D': 0.92, 'C': 0.92, 'G': 0.92, 'Q': 0.92,
         'U': 0.92, 'B': 0.9, 'P': 0.88, 'R': 0.9, 'H': 0.92, 'K': 0.9, 'T': 0.9, 'Z': 0.9, 'L': 0.8, 'J': 0.85,
         'A': 1.0, 'V': 1.0, 'X': 0.95, 'Y': 0.95, 'M': 1.2, 'W': 1.35, 'I': 0.0, '1': 0.45, '-': 0.6, '.': 0.0,
         '/': 0.7}
DEFAULT_WIDTH = 0.88    # (digits and the rest)


def _skeletons(w, h, c):
    """Each character's strokes: polylines from (x, y) to (x, y) in a box ``w`` wide and ``h`` tall (y down), its
    corners cut ``c`` on the slant."""
    m = h * BAR

    def box(x0, y0, x1, y1):            # a rectangle with its corners cut, closed
        return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c),
                (x0, y0 + c), (x0 + c, y0)]
    return {
        'A': [[(0, h), (w / 2, 0), (w, h)], [(w * 0.22, h * 0.62), (w * 0.78, h * 0.62)]],
        'B': [[(0, m), (w - c, m), (w, m - c * 0.8), (w, c * 0.8), (w - c, 0), (0, 0), (0, h), (w - c, h),
               (w, h - c), (w, m + c), (w - c, m)]],
        'C': [[(w, h * 0.3), (w, c), (w - c, 0), (c, 0), (0, c), (0, h - c), (c, h), (w - c, h), (w, h - c),
               (w, h * 0.7)]],
        'D': [[(0, 0), (w - c, 0), (w, c), (w, h - c), (w - c, h), (0, h), (0, 0)]],
        'E': [[(w, 0), (0, 0), (0, h), (w, h)], [(0, m), (w * 0.86, m)]],
        'F': [[(w, 0), (0, 0), (0, h)], [(0, m), (w * 0.86, m)]],
        'G': [[(w, c), (w - c, 0), (c, 0), (0, c), (0, h - c), (c, h), (w - c, h), (w, h - c), (w, m),
               (w * 0.55, m)]],
        'H': [[(0, 0), (0, h)], [(w, 0), (w, h)], [(0, m), (w, m)]],
        'I': [[(0, 0), (0, h)]],
        'J': [[(w, 0), (w, h - c), (w - c, h), (c, h), (0, h - c), (0, h * 0.68)]],
        'K': [[(0, 0), (0, h)], [(w, 0), (w * 0.12, m), (w, h)]],
        'L': [[(0, 0), (0, h), (w, h)]],
        'M': [[(0, h), (0, 0), (w / 2, h * 0.62), (w, 0), (w, h)]],
        'N': [[(0, h), (0, 0), (w, h), (w, 0)]],
        'O': [box(0, 0, w, h)],
        'P': [[(0, h), (0, 0), (w - c, 0), (w, c), (w, m - c), (w - c, m), (0, m)]],
        'Q': [box(0, 0, w, h), [(w * 0.62, h * 0.7), (w, h)]],
        'R': [[(0, h), (0, 0), (w - c, 0), (w, c), (w, m - c), (w - c, m), (0, m)], [(w * 0.5, m), (w, h)]],
        'S': [[(w, c), (w - c, 0), (c, 0), (0, c), (0, m - c), (c, m), (w - c, m), (w, m + c), (w, h - c),
               (w - c, h), (c, h), (0, h - c)]],
        'T': [[(0, 0), (w, 0)], [(w / 2, 0), (w / 2, h)]],
        'U': [[(0, 0), (0, h - c), (c, h), (w - c, h), (w, h - c), (w, 0)]],
        'V': [[(0, 0), (w / 2, h), (w, 0)]],
        'W': [[(0, 0), (w * 0.25, h), (w / 2, h * 0.3), (w * 0.75, h), (w, 0)]],
        'X': [[(0, 0), (w, h)], [(w, 0), (0, h)]],
        'Y': [[(0, 0), (w / 2, m), (w, 0)], [(w / 2, m), (w / 2, h)]],
        'Z': [[(0, 0), (w, 0), (0, h), (w, h)]],
        '0': [box(0, 0, w, h)],
        '1': [[(0, h * 0.2), (w, 0), (w, h)]],
        '2': [[(0, c), (c, 0), (w - c, 0), (w, c), (w, m - c), (w - c, m), (c, m), (0, m + c), (0, h), (w, h)]],
        '3': [[(0, 0), (w - c, 0), (w, c), (w, m - c), (w - c, m), (w * 0.25, m)],
              [(w - c, m), (w, m + c), (w, h - c), (w - c, h), (0, h)]],
        '4': [[(w * 0.75, h), (w * 0.75, 0), (0, h * 0.66), (w, h * 0.66)]],
        '5': [[(w, 0), (0, 0), (0, m), (w - c, m), (w, m + c), (w, h - c), (w - c, h), (0, h)]],
        '6': [[(w, 0), (c, 0), (0, c), (0, h - c), (c, h), (w - c, h), (w, h - c), (w, m + c), (w - c, m), (0, m)]],
        '7': [[(0, 0), (w, 0), (w, c), (w * 0.35, h)]],
        '8': [box(0, 0, w, m), box(0, m, w, h)],
        '9': [[(0, h), (w - c, h), (w, h - c), (w, c), (w - c, 0), (c, 0), (0, c), (0, m - c), (c, m), (w, m)]],
        '-': [[(0, m), (w, m)]],
        '.': [[(0, h - 0.6), (0, h)]],
        '/': [[(0, h), (w, 0)]],
    }


def letter(char, tall=TALL, slant=0.16, pen=PEN, cut=CUT, shift=SHIFT, width=None):
    """(How much of each pixel ``char`` covers, a float array of rows × columns; the row its capitals' tops are
    on, ``tall`` rows above their foot), drawn in the headings' lettering; (None, 0) for a character it has no
    form for."""
    import numpy as np
    from PIL import Image, ImageDraw
    char = char.upper()
    w = (WIDTH.get(char, DEFAULT_WIDTH) if width is None else width) * tall
    lines = _skeletons(w, tall, min(cut, w / 2 if w else cut, tall / 3)).get(char)
    if lines is None:
        return None, 0
    inset = pen / 2                     # (the strokes' outer edges on the box)
    lean = abs(slant) * tall
    size = (int((w + 2 * pen + lean + 4) * FINE), int((tall + 2 * pen + 2) * FINE))
    image = Image.new('L', size, 0)
    draw = ImageDraw.Draw(image)
    ox, oy = (pen + 1 + shift[0]) * FINE, (1 + shift[1]) * FINE

    def at(point):
        x, y = point
        x = inset + x * (w - 2 * inset) / w if w else inset
        y = inset + y * (tall - 2 * inset) / tall
        return ox + x * FINE, oy + y * FINE
    for line in lines:
        points = [at(p) for p in line]
        draw.line(points, fill=255, width=max(1, round(pen * FINE)), joint='curve')
        r = pen * FINE / 2              # (round ends: a stroke's end as the game's, not cut square)
        for x, y in (points[0], points[-1]):
            draw.ellipse((x - r, y - r, x + r, y + r), fill=255)
    if slant:                           # (leaning: tops to the right, about the foot)
        foot = oy + tall * FINE
        image = image.transform(image.size, Image.Transform.AFFINE, (1, slant, -slant * foot, 0, 1, 0),
                                resample=Image.Resampling.BICUBIC)
    small = image.resize((size[0] // FINE, size[1] // FINE), Image.Resampling.BOX)
    cover = np.asarray(small, np.float32) / 255.0
    cols = np.flatnonzero(cover.max(0) > 0.02)
    if not len(cols):
        return None, 0
    return cover[:, cols[0]:cols[-1] + 1], int(1 + shift[1])     # (and the row the capitals' tops are on)
