"""Read Latin (English) captions in the game's caption textures, as a translated disc has them.

The captions of one disc share one typeface, which is usually not installed here, so reading adapts to it:

1. Every caption is cut into glyphs (runs of ink; a wide run may be two touching letters, two close runs
   may be one broken letter) and each glyph is compared with letters rendered from several installed sans
   typefaces (shape, height and position against the caption's capitals, width).
2. Every word is checked against a vocabulary (the disc's own text, the app's English): a word whose letters
   the glyphs support about as well as the free reading is taken from the vocabulary.
3. The glyphs of those words become templates of the disc's own typeface, and everything is read again
   with them; then once more.

    texts = read(captions, vocabulary)    # captions: {key: (ink, box)} → {key: (text, score)}
"""
import os
from pathlib import Path

import numpy as np

from koctool.codecs.label_ocr import RENDER, _normalise, _resampler, _tight as _square_glyph

VERSION = 2                     # of the cached generic templates
THRESHOLD = 0.45                # glyph ink (label_ocr.ink) above this is a glyph's fill
PUNCTUATION = "/()-.,&'!?:+%=#<>→"
CHARS = [chr(c) for c in range(0x30, 0x3A)] + [chr(c) for c in range(0x41, 0x5B)] + \
    [chr(c) for c in range(0x61, 0x7B)] + list(PUNCTUATION)
INDEX = {c: i for i, c in enumerate(CHARS)}
FONTS = ('arialbd.ttf', 'seguisb.ttf', 'segoeuib.ttf', 'LSANS.TTF', 'LSANSD.TTF', 'trebucbd.ttf', 'calibrib.ttf',
         'tahomabd.ttf', 'verdanab.ttf', 'Candarab.ttf', 'ARIALNB.TTF', 'YuGothB.ttc')
SPACE = 0.38                    # a gap this many capital heights wide separates words
SOFT_SPACE = 0.28               # ... and this wide may, when the vocabulary has the words on both sides
SPLIT_PENALTY = 0.045           # a cut through a run of ink must read clearly better than the whole run
BAND = 2                        # vocabulary words within this many letters of the free reading (length, place)
SCREEN = 96                     # words of one length fully aligned per word (the rest screened out roughly)
FIRST_PASS_WEIGHT = 2.5         # the first pass takes about this much longer than a later one (progress)
TOLERANCE = 0.05                # a vocabulary word may read this much (mean) below the free reading
HARVEST = 0.70                  # a word's glyphs become templates when it reads at least this well
POSITION, WIDTH = 0.6, 0.3      # weights of the height / position and width differences
STACK = 0.2                     # ... and of a different number of stacked shapes (i, j, : have two; l, I one)
_GENERIC = None


def _tight(gray):
    """Compare letter shapes independently of the horizontal fit of a caption.

    Width and height are already scored separately in _similarities. Padding a
    wide letter into a square can make cutting its stem off score better than
    keeping it intact. Keep the padding for punctuation and narrow strokes,
    where stretching a dot or bar to a full cell would erase its shape.
    """
    rows = np.flatnonzero(gray.max(axis=1) > 0.25)
    cols = np.flatnonzero(gray.max(axis=0) > 0.25)
    if not len(rows) or not len(cols):
        return None
    block = gray[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]
    height, width = block.shape
    if height < gray.shape[0] * 0.2 or width < height * 0.4:
        return _square_glyph(gray)
    shape = _normalise(_resampler(height) @ block @ _resampler(width).T)
    return shape, int(rows[0]), height


def _generic():
    """(shapes T×CELL², features T×4 (top, height, width relative to the capitals, stacked shapes), char
    index T). Cached in memory and on disk."""
    global _GENERIC
    if _GENERIC is not None:
        return _GENERIC
    import zlib
    from koctool.codecs.label_ocr import _cache_folder
    folder = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts'
    present = [name for name in FONTS if (folder / name).exists()]
    stamp = '-'.join(f'{n}{(folder / n).stat().st_size}' for n in present) + ''.join(CHARS)
    cache = _cache_folder() / f'latin-v{VERSION}-{zlib.crc32(stamp.encode()):08x}.npz'
    try:
        stored = np.load(cache, allow_pickle=False)
        _GENERIC = (stored['shapes'], stored['features'], stored['chars'])
        return _GENERIC
    except (OSError, KeyError, ValueError):
        pass
    _GENERIC = _render_generic(folder, present)
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(cache, shapes=_GENERIC[0], features=_GENERIC[1], chars=_GENERIC[2])
    except OSError:
        pass
    return _GENERIC


def _render_generic(folder, fonts):
    from PIL import Image, ImageDraw, ImageFont
    shapes, features, chars = [], [], []
    for name in fonts:
        font = ImageFont.truetype(str(folder / name), RENDER)
        canvas = Image.new('L', (RENDER * 2, RENDER * 2))
        draw = ImageDraw.Draw(canvas)

        def render(char):
            draw.rectangle((0, 0, RENDER * 2, RENDER * 2), fill=0)
            draw.text((RENDER // 2, RENDER // 2), char, font=font, fill=255)
            return np.asarray(canvas, dtype=np.float32) / 255
        capital = _tight(render('H'))
        if capital is None:
            continue
        _, cap_top, cap_height = capital
        for char in CHARS:
            picture = render(char)
            tight = _tight(picture)
            if tight is None:
                continue
            shape, top, height = tight
            columns = np.flatnonzero(picture.max(axis=0) > 0.25)
            shapes.append(shape)
            features.append(((top - cap_top) / cap_height, height / cap_height,
                             (columns[-1] - columns[0] + 1) / cap_height, _components(picture > THRESHOLD)[1]))
            chars.append(INDEX[char])
    return np.stack(shapes).astype(np.float32), np.array(features, dtype=np.float32), np.array(chars)


def _similarities(glyphs, templates):
    """(glyphs × CHARS): each glyph's similarity to the best template of every char."""
    shapes, features, chars = templates
    g_shapes = np.stack([g[0] for g in glyphs])
    g_features = np.stack([g[1] for g in glyphs])
    values = g_shapes @ shapes.T - POSITION * np.abs(g_features[:, None, :2] - features[None, :, :2]).sum(axis=2) - \
        WIDTH * np.abs(g_features[:, None, 2] - features[None, :, 2]) - \
        STACK * np.minimum(1.0, np.abs(g_features[:, None, 3] - features[None, :, 3]))
    order = np.argsort(chars, kind='stable')
    present, starts = np.unique(chars[order], return_index=True)
    out = np.full((len(glyphs), len(CHARS)), -1.0, dtype=np.float32)
    out[:, present] = np.maximum.reduceat(values[:, order], starts, axis=1)
    return out


class Glyphs:
    """The templates a reading compares with: the generic typefaces, plus those learned from the disc."""

    def __init__(self):
        self.shapes, self.features, self.chars = _generic()
        self.learned = {}               # char -> [(shape, features)]

    def learn(self, char, shape, features):
        self.learned.setdefault(char, []).append((shape, features))

    def matrix(self):
        shapes, features, chars = [self.shapes], [self.features], [self.chars]
        for char, samples in self.learned.items():
            mean = np.mean([s for s, _ in samples], axis=0)
            mean -= mean.mean()
            mean /= np.linalg.norm(mean) + 1e-6
            shapes.append(mean[None])
            features.append(np.mean([f for _, f in samples], axis=0, dtype=np.float32)[None])
            chars.append(np.array([INDEX[char]]))
        return np.concatenate(shapes), np.concatenate(features), np.concatenate(chars)


def _components(mask):
    """8-connected components of a boolean mask: a label array (1..count) and the number of components.
    Works on runs of pixels in each row (joined when they touch, diagonals included)."""
    runs, parent = [], []

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    previous = []
    for y, row in enumerate(mask):
        edges = np.flatnonzero(np.diff(np.concatenate(([0], row.astype(np.int8), [0]))))
        current = []
        for a, b in zip(edges[::2], edges[1::2]):
            index = len(runs)
            runs.append((y, int(a), int(b)))
            parent.append(index)
            for other in previous:
                _, pa, pb = runs[other]
                if pa <= b and a <= pb:                 # overlapping or touching diagonally
                    ra, rb = root(index), root(other)
                    if ra != rb:
                        parent[ra] = rb
            current.append(index)
        previous = current
    labels = np.zeros(mask.shape, dtype=np.int32)
    numbers = {}
    for i, (y, a, b) in enumerate(runs):
        labels[y, a:b] = numbers.setdefault(root(i), len(numbers) + 1)
    return labels, len(numbers)


class Caption:
    """One caption's glyphs and their readings under the current templates.

    Glyphs are connected shapes of ink, not column runs, so a letter overhanging the next (the bar of T, the
    arm of f) does not lend it a stroke; shapes stacked in one column (the dot of i, a colon) are one glyph."""

    def __init__(self, ink, box):
        x0, y0, x1, y1 = box
        self.block = ink[y0:y1, x0:x1]
        mask = self.block > THRESHOLD
        labels, count = _components(mask)
        # Each component's columns; components sharing most of their columns are one glyph.
        parts = []
        for n in range(1, count + 1):
            columns = np.flatnonzero((labels == n).any(axis=0))
            parts.append([int(columns[0]), int(columns[-1]) + 1, {n}])
        parts.sort()
        pieces = []
        for part in parts:
            for other in pieces:
                overlap = min(part[1], other[1]) - max(part[0], other[0])
                if overlap >= 0.6 * min(part[1] - part[0], other[1] - other[0]):
                    other[0], other[1] = min(part[0], other[0]), max(part[1], other[1])
                    other[2] |= part[2]
                    break
            else:
                pieces.append(part)
        pieces.sort()
        self.pieces = [(a, b) for a, b, _ in pieces]
        self.stacks = [len(members) for _, _, members in pieces]
        # A piece's picture: its own shapes plus their anti-aliased edge (pixels next to them).
        fringe = self.block > 0.05
        self.masks = []
        for _, _, members in pieces:
            own = np.isin(labels, list(members))
            grown = own.copy()
            grown[1:] |= own[:-1]
            grown[:-1] |= own[1:]
            grown[:, 1:] |= own[:, :-1]
            grown[:, :-1] |= own[:, 1:]
            self.masks.append(own | (grown & fringe & (labels == 0)))
        self.ok = bool(self.pieces)
        if not self.ok:
            return
        # Capitals: glyphs sitting on the baseline (the commonest bottom) and reaching near the top.
        boxes = []
        for m in self.masks:
            rows = np.flatnonzero(m.any(axis=1))
            boxes.append((int(rows[0]), int(rows[-1]) + 1))
        bottoms = [b for _, b in boxes]
        baseline = max(set(bottoms), key=lambda b: (bottoms.count(b), b))
        sitting = [t for t, b in boxes if abs(b - baseline) <= 1]
        highest = min(sitting) if sitting else min(t for t, _ in boxes)
        # Within about a pixel of the tallest: in a small typeface the small letters are only two pixels lower.
        tall = [t for t in sitting if t - highest <= max(1, (baseline - highest) * 0.1)]
        self.cap_top = int(np.median(tall)) if tall else highest
        self.cap_height = max(3, baseline - self.cap_top)
        # Words: pieces split at wide gaps; narrower gaps may still be spaces (soft) if the vocabulary agrees.
        self.words, self.soft, word = [], set(), [0]
        for k in range(1, len(self.pieces)):
            gap = self.pieces[k][0] - self.pieces[k - 1][1]
            if gap >= SPACE * self.cap_height:
                self.words.append(word)
                word = []
            elif gap >= SOFT_SPACE * self.cap_height:
                self.soft.add(k)
            word.append(k)
        self.words.append(word)

    def picture(self, piece, a=None, b=None):
        """Ink of a piece (or of its columns a..b)."""
        image = self.block * self.masks[piece]
        if a is not None:
            image = image.copy()
            image[:, :a] = 0
            image[:, b:] = 0
        return image

    def glyph(self, image, stack=1):
        """(shape, features) of a glyph picture made of ``stack`` shapes, or None."""
        tight = _tight(image)
        if tight is None:
            return None
        shape, top, height = tight
        columns = np.flatnonzero(image.max(axis=0) > 0.25)
        h = self.cap_height
        return shape, np.array(((top - self.cap_top) / h, height / h, (columns[-1] - columns[0] + 1) / h, stack),
                               dtype=np.float32)

    def _measure(self):
        """The glyph pictures every reading of the caption may use (once; templates change between passes, the
        glyphs do not)."""
        h = self.cap_height
        requests = []                     # (piece, a, b) → one glyph picture to score

        def request(piece, a, b):
            requests.append((piece, a, b))
            return len(requests) - 1
        plans, merges = [], []
        for k, (a, b) in enumerate(self.pieces):
            options = [([(a, b)], [request(k, None, None)])]
            width = b - a
            if width > h * 0.55:
                local = self.masks[k].sum(axis=0)
                minima = [x for x in range(a + 2, b - 2) if local[x] <= local[x - 1] and local[x] <= local[x + 1]]
                minima = sorted(minima, key=lambda x: local[x])[:4]
                for x in minima:
                    options.append(([(a, x), (x, b)], [request(k, a, x), request(k, x, b)]))
                if width > h * 1.1:
                    for x1 in minima:
                        for x2 in minima:
                            if x1 + h * 0.2 < x2:
                                options.append(([(a, x1), (x1, x2), (x2, b)],
                                                [request(k, a, x1), request(k, x1, x2), request(k, x2, b)]))
            plans.append(options)
            merge = None
            if k + 1 < len(self.pieces) and self.pieces[k + 1][0] - b <= 1:
                merge = request((k, k + 1), None, None)
            merges.append(merge)
        glyphs = []
        for piece, a, b in requests:
            if isinstance(piece, tuple):
                image = self.picture(piece[0]) + self.picture(piece[1])
                stack = self.stacks[piece[0]] + self.stacks[piece[1]]
            else:
                image = self.picture(piece, a, b)
                stack = self.stacks[piece] if a is None else 1
            glyphs.append(self.glyph(image, stack))
        self._plans, self._merges, self._glyphs = plans, merges, glyphs

    def prepare(self, templates):
        """Each piece's readings as 1, 2 or 3 letters (cuts at its thinnest columns): ``options[k]`` =
        [(spans, [score vector per letter])]; ``merged[k]``: piece k and the next read as one letter."""
        if not hasattr(self, '_plans'):
            self._measure()
        plans, merges, glyphs = self._plans, self._merges, self._glyphs
        valid = [g for g in glyphs if g is not None]
        table = np.full((len(glyphs), len(CHARS)), -1.0, dtype=np.float32)
        if valid:
            table[[i for i, g in enumerate(glyphs) if g is not None]] = _similarities(valid, templates)
        self.options = [[(spans, [table[i] for i in ids]) for spans, ids in options] for options in plans]
        self._free = {}
        self.merged = [table[i] if i is not None and glyphs[i] is not None else None for i in merges]
        # The same options stacked by letter count, for scoring many vocabulary words at once.
        self.stacked = []
        for options in self.options:
            by_count = {}
            for _, vectors in options:
                by_count.setdefault(len(vectors), []).append(np.stack(vectors))
            self.stacked.append({t: np.stack(v) for t, v in by_count.items()})

    def free_vectors(self, k):
        """Score vectors of the letters in piece k's best reading."""
        found = self._free.get(k)
        if found is None:
            best, best_value = None, None
            for _, vectors in self.options[k]:
                value = np.mean([v.max() for v in vectors]) - SPLIT_PENALTY * (len(vectors) - 1)
                if best_value is None or value > best_value:
                    best, best_value = vectors, value
            found = self._free[k] = best
        return found

    def free(self, k):
        """The best reading of piece k: [(char, score)] (one entry per letter it holds)."""
        return [(CHARS[int(v.argmax())], float(v.max())) for v in self.free_vectors(k)]

    def _gains(self, piece, letters, j, n):
        """{letters used: gain array over the vocabulary words} for piece ``piece`` at letter ``j``."""
        gains = {}
        for t, options in self.stacked[piece].items():        # options: (count, t, CHARS)
            if j + t <= n:
                total = sum(options[:, q][:, letters[:, j + q]] for q in range(t))
                gains[t] = total.max(axis=0) - SPLIT_PENALTY * (t - 1)
        return gains

    def vocabulary_match(self, word, vocabulary, first=False, keep=0):
        """((text, mean score) of the vocabulary word the glyphs support best, or None; the ``keep`` best
        words of each length). Between the same letters in another case that read alike (I / l / i, O / o …),
        the caption's first word starts with a capital, any other with a small letter."""
        m = len(word)
        merges = sum(self.merged[k] is not None for k in word[:-1])
        most = sum(max(len(v) for _, v in self.options[k]) for k in word)
        # Only words about as long as the free reading, aligned about where its letters fall.
        free = [v for k in word for v in self.free_vectors(k)]
        counts = [len(self.free_vectors(k)) for k in word]
        before = np.concatenate(([0], np.cumsum(counts)))
        length = int(before[-1])
        best, candidates = None, []
        for n in range(max(1, m - merges, length - BAND), min(most, length + BAND) + 1):
            group = vocabulary.get(n)
            if group is None:
                continue
            words, letters = group
            if len(words) > SCREEN:
                # Screen the words by their letters against the free reading's near the same place (one letter
                # either side, for a letter too many or too few); only the best go through the full alignment.
                rough = 0
                for j in range(n):
                    centre = j * length / n
                    near = [p for p in range(length) if abs(p - centre) <= 1.5]
                    rough = rough + np.max([free[p][letters[:, j]] for p in near], axis=0)
                keep_ = np.argpartition(-rough, SCREEN)[:SCREEN]
                words, letters = [words[i] for i in keep_], letters[keep_]
            dp = np.full((m + 1, n + 1, len(words)), -np.inf, dtype=np.float32)
            dp[0, 0] = 0
            reached = {(0, 0)}
            for i in range(m):
                piece = word[i]
                centre = before[i] * n / max(1, length)
                for j in range(n):
                    if (i, j) not in reached or abs(j - centre) > BAND:
                        continue
                    current = dp[i, j]
                    for t, gain in self._gains(piece, letters, j, n).items():
                        np.maximum(dp[i + 1, j + t], current + gain, out=dp[i + 1, j + t])
                        reached.add((i + 1, j + t))
                    if i + 2 <= m and self.merged[piece] is not None:
                        np.maximum(dp[i + 2, j + 1], current + self.merged[piece][letters[:, j]],
                                   out=dp[i + 2, j + 1])
                        reached.add((i + 2, j + 1))
            final = dp[m, n] / n
            order = np.argsort(-final)
            index = int(order[0])
            if not np.isfinite(final[index]):
                continue
            candidates += [words[i] for i in order[:keep] if np.isfinite(final[i])]
            for other in order[1:4]:
                if words[other].lower() == words[index].lower() and final[other] >= final[index] - 0.01 and \
                        words[other][:1].isupper() == first and words[index][:1].isupper() != first:
                    index = int(other)
            if best is None or final[index] > best[1]:
                best = (words[index], float(final[index]))
        return best, candidates

    def align(self, word, text):
        """[(char, picture, stacked shapes)] for ``text`` on the word's pieces (the cuts the vocabulary match
        chose)."""
        m, n = len(word), len(text)
        letters = [INDEX[c] for c in text]
        dp = {(0, 0): (0.0, None)}
        for i in range(m):
            piece = word[i]
            for j in range(n):
                if (i, j) not in dp:
                    continue
                value = dp[(i, j)][0]
                options = []
                for spans, vectors in self.options[piece]:
                    t = len(vectors)
                    if j + t <= n:
                        gain = sum(v[letters[j + q]] for q, v in enumerate(vectors)) - SPLIT_PENALTY * (t - 1)
                        options.append(((i + 1, j + t), gain, [(piece, a, b) for a, b in spans]))
                if i + 2 <= m and self.merged[piece] is not None:
                    options.append(((i + 2, j + 1), self.merged[piece][letters[j]], [((piece, word[i + 1]),)]))
                for state, gain, parts in options:
                    if state not in dp or value + gain > dp[state][0]:
                        dp[state] = (value + gain, ((i, j), parts))
        if (m, n) not in dp:
            return []
        parts, state = [], (m, n)
        while dp[state][1] is not None:
            state, part = dp[state][1]
            parts = part + parts
        pictures = []
        for part in parts:
            if len(part) == 1:
                first, second = part[0]
                pictures.append((self.picture(first) + self.picture(second), self.stacks[first] + self.stacks[second]))
            else:
                piece, a, b = part
                whole = (a, b) == self.pieces[piece]
                pictures.append((self.picture(piece), self.stacks[piece]) if whole else
                                (self.picture(piece, a, b), 1))
        return [(char, picture, stack) for char, (picture, stack) in zip(text, pictures)]


def _vocabulary_index(words, upper=False):
    """{length: (words, letters array)} with each word also in lower and capitalised form (``upper``: in
    capitals only, for words set in capitals)."""
    forms = set()
    for word in words:
        if word and all(c in INDEX for c in word):
            forms.update((word.upper(),) if upper else (word, word.lower(), word.capitalize()))
    groups = {}
    for word in sorted(forms):
        groups.setdefault(len(word), []).append(word)
    return {n: (ws, np.array([[INDEX[c] for c in w] for w in ws])) for n, ws in groups.items()}


def _settle_case(text):
    """In sans typefaces a capital I and a small l are the same bar: next to small letters it is the l."""
    chars = list(text)
    for i, c in enumerate(chars):
        if c == 'I' and any(0 <= j < len(chars) and chars[j].islower() for j in (i - 1, i + 1)):
            chars[i] = 'l'
    return ''.join(chars)


class _Reader:
    """One pass of reading words with the vocabulary; learns the glyphs of well-read vocabulary words."""

    SHORTLIST = 6               # words per length a later pass re-checks (the first pass checks them all)

    def __init__(self, words):
        self.index = _vocabulary_index(words)
        self.upper = _vocabulary_index(words, upper=True)
        self.shortlists = {}    # (caption, pieces) -> vocabulary index of the first pass's best words

    def word(self, caption, word, harvest, first):
        """(text, letters, total score, known) of a run of pieces: its punctuation pieces as read, the letters
        between them from the vocabulary where the glyphs agree."""
        readings = [caption.free(k) for k in word]
        segments, current = [], []
        for k, reading in zip(word, readings):
            if len(reading) == 1 and reading[0][0] in PUNCTUATION:
                if current:
                    segments.append(('text', current))
                    current = []
                segments.append(('mark', [k]))
            else:
                current.append(k)
        if current:
            segments.append(('text', current))
        by_piece = dict(zip(word, readings))
        text, total, letters, known, matched = '', 0.0, 0, True, 0
        for kind, pieces in segments:
            free = [r for k in pieces for r in by_piece[k]]
            free_text = ''.join(c for c, _ in free)
            free_score = sum(s for _, s in free)
            if kind == 'mark':
                text, total, letters = text + free_text, total + free_score, letters + len(free)
                continue
            match = None
            if self.index:
                key = (id(caption), tuple(pieces))
                shortlist = self.shortlists.get(key)
                if shortlist is None:
                    capitals = sum(c.isupper() for c in free_text) * 2 > len(free_text)
                    match, candidates = caption.vocabulary_match(pieces, self.upper if capitals else self.index,
                                                                 first and not text, self.SHORTLIST)
                    self.shortlists[key] = _vocabulary_index(candidates)
                else:
                    match, _ = caption.vocabulary_match(pieces, shortlist, first and not text)
            if match is None or match[1] < free_score / len(free) - TOLERANCE:
                text += _settle_case(free_text)
                total, letters, known = total + free_score, letters + len(free), False
                continue
            core_text, core_score = match
            if harvest is not None and core_score >= HARVEST and len(core_text) >= 3:
                for char, picture, stack in caption.align(pieces, core_text):
                    glyph = caption.glyph(picture, stack)
                    if glyph is not None:
                        harvest.learn(char, *glyph)
            text += core_text
            total, letters = total + core_score * len(core_text), letters + len(core_text)
            matched += len(core_text)
        return text, letters, total, known, matched

    def caption(self, caption, harvest):
        """(text, mean score, share of its letters in vocabulary words)."""
        words, letters, total, matched = [], 0, 0.0, 0
        for number, word in enumerate(caption.words):
            text, count, score, known, found = self.word(caption, word, harvest, number == 0)
            soft = [i for i, k in enumerate(word) if k in caption.soft]
            if not known and soft:
                # A narrow gap that is a space after all: both sides are vocabulary words.
                for i in soft:
                    left = self.word(caption, word[:i], None, number == 0)
                    right = self.word(caption, word[i:], None, False)
                    if left[3] and right[3]:
                        text, count, score, found = (left[0] + ' ' + right[0], left[1] + right[1],
                                                     left[2] + right[2], left[4] + right[4])
                        break
            words.append(text)
            letters += count
            total += score
            matched += found
        return ' '.join(words), total / letters if letters else 0.0, matched / letters if letters else 0.0


def read(captions, vocabulary=(), passes=3, cancelled=None, progress=None):
    """{key: (text, mean score, share of letters in vocabulary words)} for ``captions`` = {key: (ink array,
    (x0, y0, x1, y1))}; None if ``cancelled`` (an Event) is set meanwhile. ``progress(fraction done)`` is
    called as captions are read (the first pass, which checks the whole vocabulary, counts the most)."""
    reader = _Reader(vocabulary)
    items = {key: Caption(ink, box) for key, (ink, box) in captions.items()}
    items = {key: c for key, c in items.items() if c.ok}
    glyphs = Glyphs()
    result = {}
    weights = [FIRST_PASS_WEIGHT] + [1.0] * (passes - 1)
    total, done = sum(weights) * max(1, len(items)), 0.0
    for step in range(passes):
        templates = glyphs.matrix()
        harvest = Glyphs()
        for key, caption in items.items():
            if cancelled is not None and cancelled.is_set():
                return None
            caption.prepare(templates)
            result[key] = reader.caption(caption, harvest)
            done += weights[step]
            if progress is not None:
                progress(done / total)
        glyphs.learned = harvest.learned
    return result

