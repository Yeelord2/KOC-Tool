"""Read the text of the game's pre-rendered caption textures (white glyphs with a dark edge).

The captions in KC2FIRE.000's menu textures are pictures, drawn in a monospaced typeface the game does
not ship as a font. A caption is cut into fixed-pitch cells and every cell is compared with templates
rendered from installed Japanese gothic typefaces (Yu Gothic Bold, MS Gothic), shrunk to the caption's
own glyph height first so both sides lose the same detail. Look-alike pairs (カ / 力, ロ / 口, ー / 一 …)
are settled by the neighbouring characters, and ``read_labels(..., lexicon=)`` prefers a known caption
when the glyphs support it about as well as the best free reading.

    labels = read_labels(image, region)      # [Label(text, box, score)], top to bottom, left to right
"""
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

CELL = 24                       # glyphs are compared as CELL × CELL pictures
RENDER = 64                     # template rendering size before shrinking to the caption's size
VERSION = 4
FONTS = (('YuGothB.ttc', 0), ('msgothic.ttc', 0))


@dataclass
class Label:
    text: str
    box: tuple                  # x0, y0, x1, y1 in the texture (exclusive end)
    score: float                # mean glyph similarity, 0..1
    similarity: object = field(default=None, repr=False)     # cells × characters, for lexicon checks
    scorer: object = field(default=None, repr=False)         # text -> how well the glyphs support it
    script: str = ''            # 'latin' when read as Latin letters, 'narrow' when it could be, else ''
    native: tuple = ('', 0.0)   # the Japanese reading (text, score); ``text`` / ``score`` may be the Latin one

    def support(self, text):
        """(how well the glyphs match ``text``, how well they match the best text of that length): mean glyph
        similarities, with the caption cut into len(text) cells."""
        return self.scorer(text) if self.scorer is not None else (0.0, 0.0)


# --------------------------------------------------------------- templates
# Punctuation a caption may use (the rest of Shift-JIS row 1 is symbols that only cause false matches).
PUNCTUATION = '、。・：？！ー～（）「」『』＋＝→←↑↓々'


def _charset():
    """Kana, JIS level 1 and 2 kanji, common Japanese punctuation and ASCII letters and digits."""
    chars = [chr(c) for c in range(0x21, 0x7F) if chr(c).isalnum() or chr(c) in "-./:+"] + list(PUNCTUATION)
    for lead in (*range(0x82, 0x84), *range(0x88, 0xA0), *range(0xE0, 0xEB)):
        for trail in range(0x40, 0xFD):
            if trail == 0x7F:
                continue
            if lead == 0x82 and 0x60 <= trail < 0x9F:    # full-width letters: ASCII covers them
                continue
            if lead == 0x83 and trail >= 0x9F:           # Greek
                continue
            try:
                char = bytes((lead, trail)).decode('cp932')
            except UnicodeDecodeError:
                continue
            if char.isspace() or not char.isprintable():
                continue
            chars.append(char)
    return list(dict.fromkeys(chars))


def _font_files():
    folder = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    found = [(folder / name, index) for name, index in FONTS if (folder / name).exists()]
    if not found:
        raise OSError('No Japanese font (Yu Gothic or MS Gothic) is installed.')
    return found


def _cache_folder():
    base = os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()
    return Path(base) / 'KOCTool' / 'label-cache'


def _normalise(cell):
    vector = cell.astype(np.float32).reshape(-1)
    vector -= vector.mean()
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm > 1e-6 else vector


_RESAMPLE = {}


def _resampler(size):
    """CELL × size matrix: a triangle-filter resample to CELL samples followed by a slight Gaussian blur."""
    matrix = _RESAMPLE.get(size)
    if matrix is None:
        support = max(1.0, size / CELL)
        centres = (np.arange(CELL) + 0.5) * size / CELL - 0.5
        weights = np.maximum(0.0, 1 - np.abs(np.arange(size)[None, :] - centres[:, None]) / support)
        weights /= np.maximum(weights.sum(axis=1, keepdims=True), 1e-9)
        offsets = np.arange(CELL)
        blur = np.exp(-((offsets[None, :] - offsets[:, None]) ** 2) / (2 * 0.8 ** 2))
        blur /= blur.sum(axis=1, keepdims=True)
        matrix = _RESAMPLE[size] = (blur @ weights).astype(np.float32)
    return matrix


def _feature(gray, x0, x1, y0, y1):
    """Rows y0..y1 and the inked columns of x0..x1, centred in a square of the row height → CELL × CELL."""
    block = gray[y0:y1, x0:x1]
    columns = np.flatnonzero(block.max(axis=0) > 0.25) if block.size else ()
    if len(columns):
        block = block[:, columns[0]:columns[-1] + 1]
    side, width = block.shape
    square = max(side, width, 1)
    canvas = np.zeros((square, square), dtype=np.float32)
    top, left = (square - side) // 2, (square - width) // 2
    canvas[top:top + side, left:left + width] = block
    resample = _resampler(square)
    return _normalise(resample @ canvas @ resample.T)


_GLYPHS = None          # (chars, [per font: list of (crop array) in the reference line box])
_TEMPLATES = {}         # line height -> (chars, matrix)


def _glyphs():
    """Every template character rendered once at RENDER px, cropped to the line box of a full-height kanji."""
    global _GLYPHS
    if _GLYPHS is not None:
        return _GLYPHS
    from PIL import Image, ImageDraw, ImageFont
    chars = _charset()
    fonts = []
    for path, index in _font_files():
        font = ImageFont.truetype(str(path), RENDER, index=index)
        canvas = Image.new('L', (RENDER * 2, RENDER * 2))
        draw = ImageDraw.Draw(canvas)

        def render(char):
            draw.rectangle((0, 0, RENDER * 2, RENDER * 2), fill=0)
            draw.text((RENDER // 2, RENDER // 2), char, font=font, fill=255)
            return np.asarray(canvas, dtype=np.uint8)
        tops, bottoms = [], []
        for char in '国漢語日門図':
            rows = np.flatnonzero(render(char).max(axis=1) > 76)
            tops.append(rows[0])
            bottoms.append(rows[-1] + 1)
        y0, y1 = int(np.median(tops)), int(np.median(bottoms))
        crops = []
        for char in chars:
            band = render(char)[y0:y1]
            columns = np.flatnonzero(band.max(axis=0) > 76)
            crops.append(band[:, columns[0]:columns[-1] + 1].copy() if len(columns) else None)
        fonts.append(crops)
    _GLYPHS = (chars, fonts)
    return _GLYPHS


def templates(height):
    """(chars, matrix) for captions whose full-height glyphs are ``height`` px tall. ``matrix`` has one
    normalised row per template font and character (font-major: row f × len(chars) + c; a character a
    font lacks is a zero row). Cached in memory and on disk."""
    height = int(height)
    if height in _TEMPLATES:
        return _TEMPLATES[height]
    import zlib
    stamp = '-'.join(f'{p.name}{i}{p.stat().st_size}' for p, i in _font_files()) + ''.join(_charset())
    cache = _cache_folder() / f'templates-v{VERSION}-h{height}-{zlib.crc32(stamp.encode()):08x}.npz'
    try:
        stored = np.load(cache, allow_pickle=False)
        matrix = stored['matrix'].astype(np.float32) * (stored['scale'][:, None] / 127)
        _TEMPLATES[height] = (list(str(stored['chars'])), matrix)
        return _TEMPLATES[height]
    except (OSError, KeyError, ValueError):
        pass
    from PIL import Image
    chars, fonts = _glyphs()
    rows = []
    for crops in fonts:
        for crop in crops:
            if crop is None:
                rows.append(np.zeros(CELL * CELL, dtype=np.float32))
                continue
            # Shrink to the caption's glyph height (losing the same detail the texture lost), then compare.
            scale = height / crop.shape[0]
            small = Image.fromarray(crop).resize((max(1, round(crop.shape[1] * scale)), height),
                                                 Image.Resampling.LANCZOS)
            gray = np.asarray(small, dtype=np.float32) / 255
            rows.append(_feature(gray, 0, gray.shape[1], 0, height))
    matrix = np.stack(rows).astype(np.float32)
    _TEMPLATES[height] = (chars, matrix)
    try:
        # Stored as int8 with a per-row scale (a quarter of the float size, ample precision for matching).
        scale = np.maximum(np.abs(matrix).max(axis=1), 1e-6).astype(np.float32)
        quantised = np.round(matrix / scale[:, None] * 127).astype(np.int8)
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, chars=np.array(''.join(chars)), matrix=quantised, scale=scale)
    except OSError:
        pass
    return _TEMPLATES[height]


def similarities(features, height):
    """(chars, cells × chars similarity): each character's best template font."""
    chars, matrix = templates(height)
    raw = features @ matrix.T
    return chars, raw.reshape(len(features), -1, len(chars)).max(axis=1)


# --------------------------------------------------------------- reading
def ink(image):
    """Brightness of the white glyph fill, 0..1 (the dark edge and coloured plates count as background)."""
    rgba = np.asarray(image.convert('RGBA'), dtype=np.float32)
    alpha = rgba[..., 3]
    if alpha.max() <= 128:                       # PS2 alpha: 0x80 is opaque
        alpha = np.minimum(alpha * 2, 255)
    rgb = rgba[..., :3]
    luma = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    high = rgb.max(axis=-1)
    saturation = (high - rgb.min(axis=-1)) / np.maximum(high, 1)
    return (luma / 255) * (alpha / 255) * (saturation < 0.45)


def _runs(flags):
    runs, start = [], None
    for i, flag in enumerate(flags):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(flags)))
    return runs


KATAKANA = set(chr(c) for c in range(0x30A1, 0x30FB)) | {'ー'}
HIRAGANA = set(chr(c) for c in range(0x3041, 0x3097))
# Glyphs that look alike in a gothic typeface: kana form → kanji (or other kana) form.
LOOKALIKES = {'カ': '力', 'ロ': '口', 'ー': '一', 'ニ': '二', 'ハ': '八', 'エ': '工', 'タ': '夕', 'ト': '卜',
              'オ': '才', 'ヒ': '匕', 'へ': 'ヘ', 'べ': 'ベ', 'ぺ': 'ペ', 'り': 'リ', 'っ': 'ッ', '＝': '二'}
TWINS = {**LOOKALIKES, **{v: k for k, v in LOOKALIKES.items()}}


def _script(char):
    if char in 'へべぺり':
        return 'hiragana'
    if char in KATAKANA:
        return 'katakana'
    if char in HIRAGANA:
        return 'hiragana'
    if '\u4e00' <= char <= '\u9fff' or char == '々':
        return 'kanji'
    if char.isascii() and char.isalnum():
        return 'latin'
    return None


def settle(text):
    """Choose between look-alikes from the script of the nearest unambiguous neighbours."""
    chars = list(text)
    for i, char in enumerate(chars):
        twin = TWINS.get(char)
        if twin is None:
            continue
        near = [_script(c) for j, c in sorted(enumerate(chars), key=lambda jc: abs(jc[0] - i))
                if j != i and c not in TWINS and _script(c)][:2]
        if not near:
            continue
        chars[i] = max((char, twin), key=lambda o: (sum(n == _script(o) for n in near), o == char))
    # A long-vowel mark follows kana; after a kanji (or first) the same stroke is the kanji 一.
    for i, char in enumerate(chars):
        if char in 'ー一':
            before = _script(chars[i - 1]) if i else None
            chars[i] = 'ー' if before in ('katakana', 'hiragana') else '一' if before in ('kanji', None) else char
    return ''.join(chars)


BEARING = 0.12          # a caption's ink is about this many pitches narrower than its cells
LEVEL2_PENALTY = 0.03   # JIS level 2 kanji are rare in captions: they must match clearly better


def _groups(profile, gap):
    """Column runs of ink joined into captions (a gap wider than ``gap`` separates captions)."""
    groups = []
    for start, end in _runs(profile > 0):
        if groups and start - groups[-1][1] <= gap:
            groups[-1][1] = end
        else:
            groups.append([start, end])
    return groups


def _cells(profile, start, end, count):
    """``count`` equal cells over start..end, each inner border moved to the emptiest column near it."""
    pitch = (end - start) / max(count - BEARING, 0.5)
    origin = (start + end) / 2 - count * pitch / 2
    borders = [origin + k * pitch for k in range(count + 1)]
    for k in range(1, count):
        guess = borders[k]
        window = range(int(round(guess - pitch * 0.3)), int(round(guess + pitch * 0.3)) + 1)
        window = [x for x in window if start <= x < end]
        if window:
            borders[k] = min(window, key=lambda x: (int(profile[x]), abs(x - guess)))
    edges = [int(round(b)) for b in borders]
    edges[0], edges[-1] = min(edges[0], start), max(edges[-1], end)
    return [(max(0, edges[k]), min(len(profile), edges[k + 1])) for k in range(count)]


_FAMILIES = None


def _families():
    """Kana that differ only by a voicing mark: base → (base, ゛ form, ゜ form), for every member."""
    global _FAMILIES
    if _FAMILIES is None:
        import unicodedata
        _FAMILIES = {}
        for code in (*range(0x3041, 0x3097), *range(0x30A1, 0x30FB)):
            base = chr(code)
            if unicodedata.normalize('NFD', base) != base:
                continue
            family = [base] + [c for c in (unicodedata.normalize('NFC', base + mark) for mark in '゙゚')
                               if len(c) == 1]
            if len(family) > 1:
                for member in family:
                    _FAMILIES[member] = tuple(family)
    return _FAMILIES


def _dilate(mask, steps):
    for _ in range(steps):
        grown = mask.copy()
        grown[1:] |= mask[:-1]
        grown[:-1] |= mask[1:]
        grown[:, 1:] |= mask[:, :-1]
        grown[:, :-1] |= mask[:, 1:]
        mask = grown
    return mask


def _level2(chars):
    """1 for JIS level 2 kanji (Shift-JIS 989F and above), else 0."""
    flags = np.zeros(len(chars), dtype=np.float32)
    for i, char in enumerate(chars):
        try:
            code = int.from_bytes(char.encode('cp932'), 'big')
        except UnicodeEncodeError:
            continue
        if code >= 0x989F:
            flags[i] = 1
    return flags


def _voicing(feature, choice, chars, height):
    """Settle a kana's voicing mark by comparing only where the family's templates differ."""
    family = _families().get(chars[choice])
    if not family:
        return choice
    names, matrix = templates(height)
    index = {c: i for i, c in enumerate(names)}
    members = [c for c in family if c in index]
    if len(members) < 2:
        return choice
    fonts = len(matrix) // len(names)
    best, best_score = choice, None
    for font in range(fonts):
        rows = np.stack([matrix[font * len(names) + index[c]] for c in members]).reshape(len(members), CELL, CELL)
        spread = rows.max(axis=0) - rows.min(axis=0)
        region = spread > spread.max() * 0.35
        if not region.any():
            continue
        region = _dilate(region, 2).reshape(-1)
        probe = feature[region] - feature[region].mean()
        probe /= np.linalg.norm(probe) + 1e-6
        for member, row in zip(members, rows.reshape(len(members), -1)):
            sample = row[region] - row[region].mean()
            score = float(probe @ (sample / (np.linalg.norm(sample) + 1e-6)))
            if best_score is None or score > best_score:
                best, best_score = index[member], score
    return best


def read_labels(image, region=None, *, threshold=0.45, lexicon=(), skip=None, latin=True):
    """Every caption in ``region`` (x0, y0, x1, y1) of a picture, top to bottom then left to right.

    ``lexicon``: known captions; one replaces the free reading when its glyphs score within a small margin
    of it (same length only). ``skip(box)``: True for a caption that needs no reading (it is returned with
    ``text`` None). ``latin=False``: Japanese readings only (the caller reads Latin with latin_ocr)."""
    gray = ink(image)
    x_offset = y_offset = 0
    if region is not None:
        x0, y0, x1, y1 = region
        x_offset, y_offset = x0, y0
        gray = gray[y0:y1, x0:x1]
    mask = gray > threshold
    rows = _runs(mask.any(axis=1))
    tall = [b - t for t, b in rows if b - t >= 5]
    if not tall:
        return []
    # One typeface size per texture: the height of a full-height glyph (lines of kana are shorter).
    height = int(round(np.percentile(tall, 75)))
    # Row runs close together belong to one line while it stays within a glyph's height (the two bars of
    # ＝, the dot of an i); a short line on its own is a caption too (・), unless it is the cut-off edge of
    # a caption outside the region.
    lines = []
    for top, bottom in rows:
        if lines and top - lines[-1][1] < height * 0.25 and bottom - lines[-1][0] <= height * 1.1:
            lines[-1] = (lines[-1][0], bottom)
        else:
            lines.append((top, bottom))
    lines = [(t, b) for t, b in lines if b - t >= 5 or b - t >= 2 and t > 0 and b < len(mask)]
    names = penalty = None                     # templates are built only if something needs reading
    labels = []
    for top, bottom in lines:
        profile = mask[top:bottom].sum(axis=0)
        middle = (top + bottom) / 2
        box_top = max(0, int(round(middle - height / 2)))
        box_bottom = min(gray.shape[0], box_top + height)
        for start, end in _groups(profile, height * 0.75):
            box = (start + x_offset, top + y_offset, end + x_offset, bottom + y_offset)
            if skip is not None and skip(box):
                labels.append(Label(None, box, 1.0))
                continue
            if names is None:
                names = templates(height)[0]
                penalty = _level2(names) * LEVEL2_PENALTY
            # The glyph count whose cells read best (captions are set at slightly different pitches).
            guess = (end - start) / (height * 0.94) + BEARING
            counts = sorted({max(1, int(guess) + d) for d in (-1, 0, 1, 2)
                             if 0.7 * height <= (end - start) / max(int(guess) + d - BEARING, 0.5) <= 1.3 * height}
                            or {max(1, round(guess))})
            best_reading = None
            for count in counts:
                cells = _cells(profile, start, end, count)
                features = np.stack([_feature(gray, c0, c1, box_top, box_bottom) for c0, c1 in cells])
                _, merged = similarities(features, box_bottom - box_top)
                merged = merged - penalty
                choice = merged.argmax(axis=1)
                score = float(merged[np.arange(len(choice)), choice].mean())
                if best_reading is None or score > best_reading[0]:
                    best_reading = (score, features, merged, choice)
            score, features, merged, choice = best_reading
            choice = [_voicing(f, c, names, box_bottom - box_top) for f, c in zip(features, choice)]
            text = settle(''.join(names[i] for i in choice))
            # Narrow separate glyphs read as Latin when that is competitive (a Japanese reading of Latin text
            # scores deceptively well: some kanji always looks a little like any shape).
            reading = _read_latin(gray, profile, start, end, box_top, box_bottom, names) if latin else None
            script, native = ('' if reading is None else 'narrow'), (text, score)
            if reading is not None and reading[1] >= score - 0.03:
                text, score, script = reading[0], reading[1], 'latin'
            label = Label(text, (start + x_offset, top + y_offset, end + x_offset, bottom + y_offset), score,
                          (names, merged),
                          _scorer(gray, profile, start, end, box_top, box_bottom, names, penalty), script, native)
            if lexicon:
                label = _prefer_lexicon(label, lexicon)
            labels.append(label)
    return labels


def equivalents(char):
    """Characters a caption check accepts for ``char``: look-alikes, voicing variants, half / full width."""
    found = {char, *_families().get(char, ())}
    if char in TWINS:
        found.add(TWINS[char])
    if '０' <= char <= 'ｚ' and char.isalnum():         # full-width digits and letters
        found.add(chr(ord(char) - 0xFEE0))
    elif char.isascii() and char.isalnum():
        found.add(chr(ord(char) + 0xFEE0))
    return found


LATIN = [chr(c) for c in range(0x21, 0x7F) if chr(c).isalnum()]
LATIN_FONTS = ('arialbd.ttf', 'ARIALNB.TTF', 'YuGothB.ttc')     # bold, narrow bold (SHORT NAME …), gothic
_LATIN = None


def _tight(gray):
    """(shape feature, top row, height) of the ink's tight box, or None."""
    rows = np.flatnonzero(gray.max(axis=1) > 0.25)
    columns = np.flatnonzero(gray.max(axis=0) > 0.25)
    if not len(rows) or not len(columns):
        return None
    block = gray[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
    side = max(block.shape)
    canvas = np.zeros((side, side), dtype=np.float32)
    top, left = (side - block.shape[0]) // 2, (side - block.shape[1]) // 2
    canvas[top:top + block.shape[0], left:left + block.shape[1]] = block
    resample = _resampler(side)
    return _normalise(resample @ canvas @ resample.T), int(rows[0]), int(len(rows) and rows[-1] - rows[0] + 1)


def _latin_templates():
    """[(char, shape, top, height)] with top / height relative to the font's capital height."""
    global _LATIN
    if _LATIN is not None:
        return _LATIN
    from PIL import Image, ImageDraw, ImageFont
    folder = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    _LATIN = []
    for name in LATIN_FONTS:
        if not (folder / name).exists():
            continue
        font = ImageFont.truetype(str(folder / name), RENDER)
        canvas = Image.new('L', (RENDER * 2, RENDER * 2))
        draw = ImageDraw.Draw(canvas)

        def render(char):
            draw.rectangle((0, 0, RENDER * 2, RENDER * 2), fill=0)
            draw.text((RENDER // 2, RENDER // 2), char, font=font, fill=255)
            return np.asarray(canvas, dtype=np.float32) / 255
        _, cap_top, cap_height = _tight(render('H'))
        for char in LATIN:
            tight = _tight(render(char))
            if tight is not None:
                shape, top, height = tight
                _LATIN.append((char, shape, (top - cap_top) / cap_height, height / cap_height))
    return _LATIN


LATIN_SETTLE = 0.1      # a look-alike from the word's own kind (letter / capital) may read this much lower


def _settle_latin(word):
    """``word``: [(char, {char: similarity})]. Digits in a word of letters, and small letters in a word of
    capitals (or the reverse after its first letter), become the closest glyph of the word's kind when that
    reads nearly as well (0 / O, 8 / B, h / H in a narrow bold typeface)."""
    chars = [c for c, _ in word]

    def swap(i, kind):
        char, scores = word[i]
        options = {c: v for c, v in scores.items() if kind(c)}
        if options:
            other = max(options, key=options.get)
            if options[other] >= scores[char] - LATIN_SETTLE:
                chars[i] = other
    letters = sum(c.isalpha() for c in chars)
    if letters > sum(c.isdigit() for c in chars):
        for i, c in enumerate(chars):
            if c.isdigit():
                swap(i, str.isalpha)
    upper, lower = sum(c.isupper() for c in chars), sum(c.islower() for c in chars)
    for i, c in enumerate(chars):
        if upper > lower and c.islower():
            swap(i, str.isupper)
        elif lower > upper and c.isupper() and i:
            swap(i, str.islower)
    return chars


def _read_latin(gray, profile, start, end, top, bottom, names):
    """A proportional (Latin) reading: one glyph per run of ink, matched by shape and by its height and
    position against the caption's capitals; a space for a wide gap. (text, mean similarity) or None when
    the caption is not made of narrow glyphs."""
    height = bottom - top
    pieces = _runs(profile[start:end] > 0)
    if len(pieces) < 2 or np.median([b - a for a, b in pieces]) > height * 0.75:
        return None
    glyphs = [_tight(gray[top:bottom, start + a:start + b]) for a, b in pieces]
    if any(g is None for g in glyphs):
        return None
    cap_top = min(g[1] for g in glyphs)
    cap_height = max(1, max(g[1] + g[2] for g in glyphs) - cap_top)
    # Descenders (g, p, y …) extend the caption below the capitals' baseline: measure capitals by the
    # tallest glyph that starts at the top.
    tall = [g[2] for g in glyphs if g[1] - cap_top <= 1]
    cap_height = max(tall) if tall else cap_height
    templates_ = _latin_templates()
    if not templates_:
        return None
    shapes = np.stack([t[1] for t in templates_])
    positions = np.array([[t[2], t[3]] for t in templates_], dtype=np.float32)

    def classify(a, b):
        """(best char, its similarity, {char: best similarity over the template fonts})."""
        glyph = _tight(gray[top:bottom, start + a:start + b])
        if glyph is None:
            return '', 0.0, {'': 0.0}
        shape, glyph_top, glyph_height = glyph
        place = np.array([(glyph_top - cap_top) / cap_height, glyph_height / cap_height], dtype=np.float32)
        similarity = shapes @ shape - 0.6 * np.abs(positions - place).sum(axis=1)
        scores = {}
        for template, value in zip(templates_, similarity.tolist()):
            if value > scores.get(template[0], -9.0):
                scores[template[0]] = value
        best = max(scores, key=scores.get)
        return best, scores[best], scores

    def split(a, b):
        """Touching letters: the cut(s) at the thinnest columns that read best."""
        options = [[classify(a, b)]]
        if b - a > cap_height * 0.8:
            local = profile[start + a:start + b]
            cuts = [x for x in range(2, b - a - 2) if local[x] <= local[x - 1] and local[x] <= local[x + 1]]
            for cut in sorted(cuts, key=lambda x: local[x])[:4]:
                options.append([classify(a, a + cut), classify(a + cut, b)])
        # A cut must clearly read better (wide letters such as M and W are one glyph).
        return max(options, key=lambda o: np.mean([g[1] for g in o]) - 0.045 * (len(o) - 1))
    words, scores = [[]], []
    for k, (a, b) in enumerate(pieces):
        if k and a - pieces[k - 1][1] > height * 0.3:
            words.append([])
        for char, value, candidates in split(a, b):
            words[-1].append((char, candidates))
            scores.append(value)
    text = ' '.join(''.join(_settle_latin(word)) for word in words if word)
    return text, float(np.mean(scores))


def _scorer(gray, profile, start, end, top, bottom, names, penalty):
    """Align ``text`` to the caption (dynamic programming over likely cut columns, so narrow glyphs such as
    brackets keep their own width) and score it against the best glyph in each of the same cells."""
    index = {n: i for i, n in enumerate(names)}
    height = bottom - top
    chars, matrix = templates(height)
    fonts = len(matrix) // len(chars)
    features = {}

    def feature(a, b):
        if (a, b) not in features:
            features[(a, b)] = _feature(gray, a, b, top, bottom)
        return features[(a, b)]

    def score(text):
        text = ''.join(text.split())             # spaces are gaps, not glyphs
        columns = [[index[e] for e in equivalents(c) if e in index] for c in text]
        if not text or not all(columns):
            return 0.0, 1.0
        count = len(text)
        cuts = {start, end}
        # One cut per empty run (any cut inside it gives the same cells), clear dips, and the even split.
        cuts.update((a + b) // 2 for a, b in _runs(profile[start:end] == 0) for a, b in [(a + start, b + start)])
        peak = max(1, int(profile[start:end].max()))
        cuts.update(x for x in range(start + 1, end - 1) if profile[x] <= peak * 0.25 and
                    profile[x] < profile[x - 1] and profile[x] <= profile[x + 1])
        cuts.update(int(round(start + k * (end - start) / count)) + d for k in range(1, count) for d in (-2, 0, 2))
        cuts = sorted(x for x in cuts if start <= x <= end)
        low, high = min(height * 0.2, end - start), height * 1.45      # a lone ・ is narrower than a cell
        rows = [np.concatenate([matrix[f * len(chars) + np.array(c)] for f in range(fonts)]) for c in columns]
        best = {(0, start): (0.0, None)}
        for k in range(count):
            reached = [(x, v) for (step, x), v in best.items() if step == k]
            for a, (value, _) in reached:
                for b in cuts:
                    if b <= a or b - a < low:
                        continue
                    if b - a > high:
                        break
                    if k == count - 1 and b != end:
                        continue
                    gain = float((rows[k] @ feature(a, b)).max())
                    current = best.get((k + 1, b))
                    if current is None or value + gain > current[0]:
                        best[(k + 1, b)] = (value + gain, a)
        final = best.get((count, end))
        if final is None:
            return 0.0, 1.0
        cells, x = [], end
        for k in range(count, 0, -1):
            a = best[(k, x)][1]
            cells.append((a, x))
            x = a
        cells.reverse()
        _, merged = similarities(np.stack([feature(a, b) for a, b in cells]), height)
        merged = merged - penalty
        return final[0] / count, float(merged.max(axis=1).mean())
    return score


def _prefer_lexicon(label, lexicon, margin=0.06):
    names, merged = label.similarity
    index = {n: i for i, n in enumerate(names)}
    best_text, best_score = label.text, label.score
    for word in lexicon:
        if len(word) != merged.shape[0] or any(c not in index for c in word):
            continue
        score = float(np.mean([merged[k, index[c]] for k, c in enumerate(word)]))
        if score >= label.score - margin and (best_text == label.text or score > best_score):
            best_text, best_score = word, score
    return Label(best_text, label.box, best_score, label.similarity)
