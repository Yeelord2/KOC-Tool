"""The games' run-time font: the text they write while they run (a menu's helper line, a dialog's words, the lists
their code fills), drawn with the game's own glyphs for Game Text's screens (the user, 2026-10-26: "HELPER TEXT AT
THE BOTTOM IS MISSING ... I NEED PROPER RECREATIONS. DYNAMIC PREVIEWS FOR EACH SCREEN").

A font is a character offset table (15,280 words from +0xC0: a Shift-JIS character's glyph, 0xFFFFFFFF none; its
16-colour table at +0x80) and its glyphs, each a CMP1 member of 32 x 32 pixels at four bits (how much of the pixel
the character covers, 0-15) — the text archive's pairs model.ascii_font names (KOC II's, Red's, Green's). The game
writes a line by copying each character's cell into a line buffer as it is, its advance from the cell's ink
(``GameFont.metric``, the tracing agent's reading of Green 0018E390 / Red 001890A8); a single-byte Latin letter it
does not draw at all (a space moves the pen 8 pixels). A project with the ASCII font in has 94 narrow Latin glyphs
after the table (ascii_font.extend_font), drawn by the patched code: not modelled here yet.

    font = GameFont.read(text)              # the open text archive (EditText) of the game
    indices = font.buffer('１対１で戦う', 512, 32, centre_width=512)   # the game's 4-bit line buffer
"""
import struct

from koctool.model import ascii_font

CELL = 32                   # a glyph's pixels a side
LEVELS = 15                 # its fullest coverage


class GameFont:
    """A game's run-time font (its first collection, then the others for a character it lacks)."""

    def __init__(self, collections, serial=None):
        """``collections``: [(offset table bytes, glyph bytes)], the first the game's own; ``serial``: the game's,
        for its glyph metrics (data/font_metrics_<serial>.json: {font: {char: [left column, advance]}}, as the
        game's code copies each glyph into a line — the tracing agent's glyphs_<game>.json)."""
        self.collections = [(bytes(table), bytes(glyphs)) for table, glyphs in collections]
        self._glyphs = {}
        self.metrics = {}
        if serial:
            import json
            from pathlib import Path
            path = Path(__file__).with_name('data') / f'font_metrics_{serial}.json'
            try:
                self.metrics = {font: {c: tuple(m) for c, m in chars.items()}
                                for font, chars in json.loads(path.read_text(encoding='utf-8')).items()}
            except (OSError, ValueError):
                self.metrics = {}

    @classmethod
    def read(cls, text):
        """The font of the open text archive ``text`` (its project's: an edited font draws as edited)."""
        serial = _serial(text)
        spec = ascii_font.SPECS.get(serial)             # (its pairs numbered as the archive reads them: entry + 1)
        if spec is None:
            return None
        return cls([(text.read(t), text.read(g)) for t, g in spec[1]], serial)

    @staticmethod
    def index(char):
        """The offset table's word for ``char`` (a Shift-JIS character), or None."""
        try:
            data = char.encode('cp932')
        except UnicodeEncodeError:
            return None
        if len(data) != 2:
            return None
        sjis = int.from_bytes(data, 'big')
        return sjis - (0x8140 if sjis < 0xA000 else 0xC180) + 0x30

    def glyph(self, char):
        """``char``'s coverage (32 x 32, 0-15), or None: a character the font has no glyph of. A single-byte Latin
        letter: the narrow glyph the ASCII font adds, else its full-width twin's."""
        if char in self._glyphs:
            return self._glyphs[char]
        import numpy as np
        from koctool.codecs.cmp1 import decode_member
        found = None
        if ' ' < char < '\x7f':
            table, glyphs = self.collections[0]
            at = ascii_font.ASCII_BASE + ord(char) - 33
            if len(table) >= (at + 1) * 4:
                found = (glyphs, struct.unpack_from('<I', table, at * 4)[0])
            else:
                char = chr(ord(char) + 0xFEE0)
        elif char == ' ':
            char = '　'
        if found is None:
            word = self.index(char)
            for table, glyphs in self.collections:
                if word is not None and 0 <= word * 4 < min(len(table), ascii_font.TABLE_BYTES):
                    position = struct.unpack_from('<I', table, word * 4)[0]
                    if position != 0xFFFFFFFF:
                        found = (glyphs, position)
                        break
        cover = None
        if found is not None:
            try:
                data = decode_member(found[0], found[1]).data
            except Exception:
                data = b''
            if len(data) == CELL * CELL // 2:
                pixels = np.frombuffer(data, np.uint8).reshape(CELL, CELL // 2)
                cover = np.zeros((CELL, CELL), np.uint8)
                cover[:, 0::2] = pixels & 15
                cover[:, 1::2] = pixels >> 4
        self._glyphs[char] = cover
        return cover

    @staticmethod
    def wide(char):
        """Whether the game copies ``char`` from a cell up to 24 pixels wide (kanji, hiragana, a few symbols) rather
        than 16 (katakana, full-width Latin and digits, the other symbols) — Green 0018E390 / Red 001890A8."""
        try:
            data = char.encode('cp932')
        except UnicodeEncodeError:
            return False
        if len(data) != 2:
            return False
        code = int.from_bytes(data, 'big')
        return (code > 0x875E or 0x829F <= code <= 0x82F1 or 0x81B0 <= code <= 0x81B7 or 0x81C0 <= code <= 0x81C7
                or 0x81D0 <= code <= 0x81D9)

    def metric(self, char, proportional=True):
        """(left column, advance) of ``char`` as the game copies its cell into a line (Green 0018E390, Red 001890A8,
        the tracing agent's reading): a space 8 pixels, a full-width space 16, another single byte nothing; else the
        cell's ink — a pixel of index 2 or more — by byte columns (two pixels each): from one column before its
        first to two after its last, no further than 24 pixels (``wide``) or 16, so the advance is even; a fixed
        line (``proportional`` False): the whole 24 or 16 from column 0."""
        if char == ' ':
            return (0, 8)
        if char == '　':
            return (0, 16)
        try:
            data = char.encode('cp932')
        except UnicodeEncodeError:
            return (0, 0)
        if len(data) != 2:
            return (0, 0)
        cap = 12 if self.wide(char) else 8
        if not proportional:
            return (0, cap * 2)
        glyph = self.glyph(char)
        if glyph is None:
            return (0, 0)
        import numpy as np
        inked = (glyph >= 2).reshape(CELL, CELL // 2, 2).any(2).any(0)   # (byte columns with ink in any row)
        columns = np.flatnonzero(inked)
        if not len(columns):
            return (0, 0)
        left = max(int(columns[0]) - 1, 0)
        right = min(int(columns[-1]) + 2, cap)
        return (left * 2, max(right - left, 0) * 2)

    def clut(self):
        """The 16 colours the font's pixel indices show (RGBA, alpha 0x80 = 1.0): the font table's at +0x80 (Green
        DATA entry 1, Red entry 0 — the tracing agent's); white at a ramp of alphas, 0 to 0x80."""
        table = self.collections[0][0] if self.collections else b''
        if len(table) >= 0x80 + 64:
            return [tuple(table[0x80 + 4 * n:0x80 + 4 * n + 4]) for n in range(16)]
        return [(255, 255, 255, a) for a in (0, 21, 25, 37, 41, 50, 58, 62, 70, 74, 83, 91, 103, 111, 120, 128)]

    def buffer(self, text, width, height, centre_width=0, proportional=True, start=(0, 0)):
        """``text`` written into a text line buffer as the game's code writes it (Green 0018DFD8…, the tracing agent's
        glyphs_<game>.json): each character's 32 x 32 cell copied as it is — its columns from the glyph's left
        column, its advance wide, 32 rows — the pen moving its advance on (even pixels: an odd pen truncated), the
        line centred in ``centre_width`` when given; a character past the right edge not copied, the pen moving on;
        a new line 32 rows down; the pen starting at ``start`` (x, y: where the game's print began in the part of
        the buffer a sprite shows). The buffer's pixel indices, 0-15: (height, width) uint8."""
        import numpy as np
        out = np.zeros((int(height), int(width)), np.uint8)
        lines = (text or '').split('\n')
        pen_y = max(0, int(start[1]))
        for line in lines:
            metrics = [self.metric(c, proportional) for c in line]
            total = sum(m[1] for m in metrics)
            pen = ((int(centre_width) - total) // 2) if centre_width else 0
            pen = max(0, pen) + max(0, int(start[0]))
            for char, (left, advance) in zip(line, metrics):
                x = pen & ~1
                glyph = self.glyph(char) if advance and not char.isspace() else None
                if glyph is not None and x + advance <= out.shape[1] and pen_y < out.shape[0]:
                    rows = min(CELL, out.shape[0] - pen_y)
                    cols = min(advance, CELL - left)
                    out[pen_y:pen_y + rows, x:x + cols] = glyph[:rows, left:left + cols]
                pen += advance
            pen_y += CELL
        return out

    def canvas(self, draws, width, height):
        """A text canvas as the game writes several strings into it (KOC II: 001982B8 draws the Profile values, the
        team names into a 512 x 512 canvas its sprites then sample): ``draws`` [(text, pen x, pen y, proportional,
        centre width)], each written as ``buffer`` writes a line at its pen. The canvas's pixel indices, 0-15."""
        import numpy as np
        out = np.zeros((int(height), int(width)), np.uint8)
        for text, x, y, proportional, centre in draws:
            x, y = int(x), int(y)
            if y >= out.shape[0] or x >= out.shape[1]:
                continue
            line = self.buffer(text, out.shape[1] - x, out.shape[0] - y, centre_width=centre,
                               proportional=proportional)
            region = out[y:y + line.shape[0], x:x + line.shape[1]]
            np.maximum(region, line[:region.shape[0], :region.shape[1]], out=region)
        return out

    def missing(self, text):
        """The characters of ``text`` the font has no glyph of, each once."""
        return ''.join(dict.fromkeys(c for c in text or '' if not c.isspace() and self.glyph(c) is None))

def _serial(text):
    """The game serial of an open text archive (KOC II, Red, Green) by its archive's name."""
    from koctool.model import caption_art
    return caption_art.ARCHIVES.get(getattr(text, 'archive', None))
