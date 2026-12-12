"""The edit screens' captions written anew into the games' caption textures (model.game_captions: KOC II's GROUPS,
Red / Green's LEGACY_GROUPS), as the referees' and rings' names are (model.referee_art): in the game's own
lettering, where and as the game sets the caption they replace (centred on the middle of its column's captions,
or from their start; a boxed caption in its own box), in the colours of the game's own captions.

KOC II sets its captions proportionally (each character its own width, a column or two apart) on a soft dark
outline; Red / Green's are plain white, each in a box of its own; KOC II's parameter headings (OFFENSE, DEFENSE)
are gold letters. So the lettering is the captions' own: every caption of the disc is cut into its characters
where the ink of one ends and the next begins, and each character is kept as the game drew it, outline and all
(a stamp). A caption is written by setting the stamps of its characters one after the other, a pixel of the
outline going to the nearest character's (as the game's own captions show where two meet), each from captions of
its own style and size. A character that is in no caption is drawn by a font and coloured as the game colours its
style's ink and outline (by how much a pixel is ink, and how far it is from the ink).

    captions = Captions.read(disc)               # disc: entry -> the disc's own texture as a picture
    crop = captions.crop('profile', 3)           # 階級
    picture = captions.render(crop, '体重区分')   # the caption's band, as the game will show it
"""
from dataclasses import dataclass

SERIAL = 'SLPM_656.02'
ARCHIVES = {'KC2FIRE.000': 'SLPM_656.02', 'KOC2DATA.BIN': 'SLPM_652.06', 'KOC1DATA.BIN': 'SLPM_651.76'}
REACH = 3           # the outline stands this far from the ink (a stamp keeps this many columns either side)
WHITE = 0.02        # a pixel this much ink is part of a character
# The lettering of each group's captions: white (KOC II's and Red / Green's), or KOC II's gold parameter headings.
STYLES = {'offence_heading': 'gold', 'defence_heading': 'gold'}
# KOC II's name-entry screen is lettered apart from the edit screens (the user, 2026-10-25: "match the name screen's
# bold weight too. Match the exact style of the fonts!"): its kana, kanji and ON / OFF larger and bolder ('bold'; ON
# / OFF that gothic's full-width Latin), its SHORT NAME, LONG NAME a condensed bold Latin ('condensed'), its L1, R1
# the same smaller ('small': 12 rows, KOC II's other captions all of one size).
# (serial, group) -> (the group's style, {slot: another style}).
SLOT_STYLES = {('SLPM_656.02', 'name_screen'): ('bold', {0: 'condensed', 1: 'condensed', 11: 'small', 12: 'small'})}
# KOC II's boxed captions that are written anew (its other boxes are screen titles: not the option lists' names).
BOXED = frozenset(('offence_heading', 'defence_heading'))


def _reversal_style(sheet):
    from koctool.model import reversal_style
    return reversal_style.composite(sheet)


# Red / Green's captions the disc has no picture of (their box empty): what the game draws there instead, from a
# picture of the sheet (model.reversal_style: 返しスタイル, 返し then ファイトスタイル's スタイル). Their crop is
# placed as that picture's ink is; nothing is cut from them.
MADE = {'reversal_style': _reversal_style}


@dataclass(frozen=True)
class CaptionCrop:
    """One caption of a group, where the game draws it."""
    group: str
    slot: int
    entry: int          # the caption texture (0-based archive entry)
    box: tuple          # its band (left, top, right, bottom): the group's column, midway to the captions round it;
    #                     a boxed caption's own box
    fill: tuple         # the disc's caption: the box of its ink
    text: str           # the disc's caption
    style: str = 'white'

    @property
    def size(self):
        return self.box[2] - self.box[0], self.box[3] - self.box[1]

    @property
    def tall(self):
        """How tall the disc's caption's ink is (its lettering's size)."""
        return self.fill[3] - self.fill[1]


@dataclass
class Stamp:
    """A character as a caption of the game draws it: ``pixels`` (RGBA, the band's rows) with the outline round
    it, ``near`` (how far each pixel is from the character's ink; inf where the stamp has nothing), ``lead``:
    columns of the stamp before its ink begins, ``width``: its ink's width, ``tall``: how tall its caption's ink
    is, ``rise``: its caption's ink's top row in the stamp, ``base``: its group's (``_Group.rise``: where a
    full-height character's top stands in that list's bands; None for a font's drawing)."""
    pixels: object
    near: object
    lead: int
    width: int
    entry: int
    tall: int = 0
    rise: int = 0
    base: int = None


@dataclass
class _Group:
    region: tuple
    start: int = None       # a list set from one column: every caption's ink begins there (else each caption is
    #                         centred where the one it replaces is: KOC II centres most of them, one texture's
    #                         lists on more than one middle)
    rise: int = 0           # a caption's ink: its band's top + this
    boxed: bool = False     # each caption in its own box (the game shows that box: nothing may stand outside it)


def _ink(picture, style):
    """How much of each pixel the style's glyphs cover (0-1): white glyphs by their whiteness, gold ones by their
    brightness."""
    import numpy as np
    from koctool.model import referee_art
    if style == 'gold' or style.startswith('bright'):     # (gold; a screen's coloured lettering: model.game_screens)
        pixels = np.asarray(picture.convert('RGBA')).astype(np.float32)
        return np.minimum(pixels[..., :3].max(-1), pixels[..., 3]) / 255.0
    return referee_art._white(picture)


def _screen(group):
    """Whether ``group`` is lettering of the screens' own (model.game_screens: 'screen_<entry>'), not an edit screen's
    caption."""
    return str(group).startswith('screen_')


def _floored(band):
    """A screen piece's ink less the faint light of its ground: a plate a little lighter than black reads as a little
    ink everywhere — its characters one run, its ink's box the whole piece (KOC II's 決定 / 終了) —; the band's
    lowest fifth taken off."""
    import numpy as np
    floor = float(np.percentile(band, 20))      # (a faint ground only: a piece its ink fills — a dash — kept whole)
    return np.clip(band - floor, 0.0, None) if WHITE / 2 < floor < 0.2 else band


def _touch(band):
    """Where two characters of a screen piece may be cut apart though their ink touches: a column holding under a
    third of the piece's usual column of ink (a title's glow joins its letters — SELECT ORDER — far over the edit
    captions' two pixels' worth)."""
    import numpy as np
    column = band.sum(0)
    lit = column[column > WHITE]
    return max(TOUCH, 0.3 * float(np.median(lit))) if len(lit) else TOUCH


def _words(text):
    """(the text's characters without spaces, the positions among them where a word begins after a space)."""
    chars, starts = [], set()
    for word in (text or '').split():
        if chars:
            starts.add(len(chars))
        chars.extend(word)
    return ''.join(chars), starts


def _full_width(char):
    """A character drawn one full cell wide — kana, kanji, full-width digits and signs —, not a Latin letter's own."""
    import unicodedata
    return unicodedata.east_asian_width(char) in 'WF'


def _twin(char):
    """The character at its other width (Ａ for A, A for Ａ; None for one with no other): the games draw some Latin
    letters and digits full-width, some half."""
    code = ord(char)
    if 0x21 <= code <= 0x7E:
        return chr(code + 0xFEE0)
    if 0xFF01 <= code <= 0xFF5E:
        return chr(code - 0xFEE0)
    return None


def _plain(char):
    """The character at half width (A for Ａ; itself for the rest)."""
    return _twin(char) if '！' <= char <= '～' else char


def _capital(char):
    """Whether the character is a Latin capital or digit, at either width."""
    plain = _plain(char)
    return plain.isascii() and (plain.isupper() or plain.isdigit())


def _letter(char):
    """Whether the character is a Latin letter or digit, at either width."""
    plain = _plain(char)
    return plain.isascii() and plain.isalnum()


class Captions:
    """A game's edit-screen captions: where each is, and how to write another in its place."""

    def __init__(self, disc, serial=SERIAL):
        self.disc, self.serial = disc, serial
        self.crops, self.groups, self.gaps = {}, {}, {}
        self.stamps = {}            # (style, character) -> [its drawings], in the captions' order
        self.own = {}               # (entry, style, character) -> that texture's own first drawing of it (a
        #                             screen's lettering: its texture's, white or bright — _measured)
        self.cut = {}               # (group, slot) -> ([(character, Stamp)], gaps between them): the caption's own
        self.ink = {}               # (group, slot) -> the columns of the disc's caption's ink (start, end)
        self.colours = {}           # entry -> the colours of its captions (RGBA)
        self.gap = {}               # style -> the usual gap between two characters
        self.space = {}             # style -> the usual gap a space makes between two words
        self.spaced = {}            # style -> the size of the lettering those spaces were measured in
        self.shades = {}            # style -> (ink levels -> colour, distance -> colour) for the face's characters
        self.copies = {}            # entry -> the other entries holding the same sheet (Red / Green: CMP1 copies)

    @classmethod
    def read(cls, disc, serial=SERIAL):
        """Measured from the disc's own caption textures (``disc``: entry -> picture)."""
        import numpy as np
        from koctool.codecs import label_ocr
        from koctool.model import game_captions
        from koctool.model import game_screens
        captions = cls(disc, serial)
        s = game_captions._set(serial)
        legacy = serial in game_captions.LEGACY_SHEETS
        captions.sized = legacy                 # (Red / Green letter at several sizes; KOC II's are all one)
        # (every other lettering the screens draw from textures: a texture's its own style — game_screens)
        lettering = game_screens.caption_styles(serial or SERIAL)
        pieces = game_screens.caption_slot_styles(serial or SERIAL)     # (each piece its look's, across textures)
        pictures = {}
        for group, (texture, region, slots, originals) in s.groups.items():
            boxed = bool(region) and isinstance(region[0], tuple)
            if boxed and not legacy and group not in BOXED and group not in lettering:
                continue                        # (one box per caption: screen titles, not the lists' captions)
            entries = s.copies[texture]
            entry = entries[0]
            captions.copies.setdefault(entry, tuple(entries[1:]))
            if entry not in pictures:
                pictures[entry] = disc(entry)
            image = pictures[entry]
            style, slot_styles = SLOT_STYLES.get((serial, group), (lettering.get(group) or STYLES.get(group, 'white'),
                                                                   pieces.get(group, {})))
            if image is None:
                continue
            if boxed:
                fills = []
                for slot, (box, text) in enumerate(zip(region, originals)):
                    box = (max(0, box[0]), max(0, box[1]), min(image.width, box[2]), min(image.height, box[3]))
                    ink = _ink(image.crop(box), slot_styles.get(slot, style))
                    if _screen(group):
                        ink = _floored(ink)
                    rows, columns = np.flatnonzero(ink.max(1) > WHITE), np.flatnonzero(ink.max(0) > WHITE)
                    if not len(rows) and group in MADE:
                        ink = _ink(MADE[group](image), style)
                        rows, columns = np.flatnonzero(ink.max(1) > WHITE), np.flatnonzero(ink.max(0) > WHITE)
                    if not len(rows):
                        continue                # (an empty box: nothing to cut or to write over)
                    fill = (box[0] + int(columns[0]), box[1] + int(rows[0]), box[0] + int(columns[-1]) + 1,
                            box[1] + int(rows[-1]) + 1)
                    captions.crops[(group, slot)] = CaptionCrop(group, slot, entry, box, fill, text,
                                                                slot_styles.get(slot, style))
                    fills.append(fill)
                # (KOC II's headings stand from their box's left, under their dials; Red / Green's captions are
                # centred where theirs are)
                start = min(f[0] for f in fills) if fills and group in BOXED else None
                captions.groups[group] = _Group(None, start=start, boxed=True)
                continue
            if image.width < region[2] or image.height < region[3]:
                continue
            labels = label_ocr.read_labels(image, region, latin=False)
            if len(labels) != len(slots):
                continue                        # (the captions cannot be told apart: not editable)
            fills = [tuple(label.box) for label in labels]
            for slot, (fill, text) in enumerate(zip(fills, originals)):
                top = region[1] if slot == 0 else (fills[slot - 1][3] + fill[1]) // 2
                bottom = region[3] if slot == len(fills) - 1 else (fill[3] + fills[slot + 1][1]) // 2
                captions.crops[(group, slot)] = CaptionCrop(group, slot, entry, (region[0], top, region[2], bottom),
                                                            fill, text, slot_styles.get(slot, style))
            info = _Group(tuple(region))
            starts = [f[0] for f in fills]
            if max(starts) - min(starts) <= 1:
                info.start = min(starts)        # (a list set from one column: Parameters, the Moves screen's)
            captions.groups[group] = info
        # The characters: each caption cut where its characters' ink parts. First the captions whose runs of ink
        # are one a character (how wide each character is, at each size), then every caption, its runs put
        # together to those widths (a character with a gap inside, kana that touch).
        inks = {}

        def ink_of(crop):
            key = (crop.entry, crop.style)
            if key not in inks:
                inks[key] = _ink(pictures[crop.entry], crop.style)
            return inks[key][crop.box[1]:crop.box[3], crop.box[0]:crop.box[2]]
        bands = {key: _floored(ink_of(crop)) if _screen(crop.group) else ink_of(crop)
                 for key, crop in captions.crops.items()}
        tall = captions.size_of
        touches = {key: _touch(bands[key]) if _screen(crop.group) else TOUCH for key, crop in captions.crops.items()}
        measured = {}
        for key, crop in captions.crops.items():
            text, _ = _words(crop.text)
            runs = _runs(bands[key])
            if len(runs) == len(text):          # (Red / Green: the runs are the characters, however narrow, 1)
                spans = _spans(bands[key], text, tall=tall(crop), touch=touches[key],
                               loose=_screen(crop.group)) or (runs if legacy else ())
                for char, (start, end) in zip(text, spans):
                    measured.setdefault((_measured(crop), char, _size(tall(crop))), []).append(end - start)
        widths = {key: _middle(found) for key, found in measured.items()}
        gaps, spaces, spaced = {}, {}, {}
        seen = set()
        for key, crop in sorted(captions.crops.items()):
            if (crop.entry, crop.box) in seen:
                continue                        # (a box two slots share: cut once)
            seen.add((crop.entry, crop.box))
            text, starts = _words(crop.text)
            band = bands[key]
            lit = np.flatnonzero(band.max(0) > WHITE)
            if len(lit):                        # (its ink's columns, as the stamps measure them)
                captions.ink[key] = (crop.box[0] + int(lit[0]), crop.box[0] + int(lit[-1]) + 1)
            pixels = np.asarray(pictures[crop.entry].crop(crop.box).convert('RGBA'))
            captions.colours.setdefault(crop.entry, set()).update(    # (each colour once: the set the same)
                map(tuple, np.unique(pixels.reshape(-1, 4), axis=0)))
            sized = _sized(widths, crop, tall(crop))
            if crop.style in ('condensed', 'small'):    # (its letters touch: none measured alone)
                sized = {**_even(band, text), **sized}
            spans = _spans(band, text, sized, tall=tall(crop), touch=touches[key], loose=_screen(crop.group))
            # (KOC II's captions whose characters' ink touches — 体型, 特殊衣装: 210 of its 811 —: cut where the ink
            # between two is thinnest, each as wide as it is; their drawings the game's own, not a font's — the user,
            # 2026-10-29: "converts to the correct font or closest font")
            forced = spans is None and not legacy and bool(text) and all(_full_width(c) for c in text)
            if forced:
                spans = _spans(band, text, sized, tall=tall(crop), touch=float('inf'), loose=_screen(crop.group))
            if spans is None:
                continue
            owner = _owners(band, spans)
            own, between = [], []
            for n, (char, (start, end)) in enumerate(zip(text, spans)):
                if n:
                    between.append(start - spans[n - 1][1])
                left, right = max(0, start - REACH), min(band.shape[1], end + REACH)
                mine = owner[:, left:right] == n
                near = np.where(mine, _distance(band[:, left:right] > WHITE)[0], np.inf)
                stamp = Stamp(np.where(mine[..., None], pixels[:, left:right], 0).astype(np.uint8), near,
                              start - left, end - start, crop.entry, tall(crop), crop.fill[1] - crop.box[1])
                own.append((char, stamp))
                captions.own.setdefault((crop.entry, _measured(crop), char), stamp)  # (each texture's first)
                captions.stamps.setdefault((crop.style, char), []).append(stamp)
            captions.cut[key] = (own, between, starts)
            if forced:
                continue                        # (their gaps not measured: cut through touching ink, none is one)
            for n in range(1, len(text)):
                if n in starts:
                    spaces.setdefault(crop.style, []).append(between[n - 1])
                    spaced.setdefault(crop.style, []).append(tall(crop))
                else:
                    gaps.setdefault(crop.style, []).append(between[n - 1])
                    captions.gaps.setdefault((crop.style, text[n - 1], text[n]), between[n - 1])
        for key, crop in captions.crops.items():  # (a box two slots share: the one cut serves both)
            if key not in captions.cut:
                twin = next((k for k, c in captions.crops.items() if (c.entry, c.box) == (crop.entry, crop.box)
                             and k in captions.cut), None)
                if twin is not None:
                    captions.cut[key], captions.ink[key] = captions.cut[twin], captions.ink.get(twin)
        # (KOC II's by their average: the middle of its edit screens' 980 gaps falls between 1 and 2 — 495 are 0 or 1
        # — and moved to 1 when its name screen's wider ones were set apart; their average 1.82, as they were set)
        captions.gap = {style: _middle(found) if legacy else round(sum(found) / len(found))
                        for style, found in gaps.items()}
        captions.space = {style: _middle(found) for style, found in spaces.items()}
        captions.spaced = {style: _middle(found) for style, found in spaced.items()}
        for group, info in captions.groups.items():   # (a list set from one column: that column of ink)
            starts = [ink[0] for key, ink in captions.ink.items() if key[0] == group and ink]
            if info.start is not None and starts and not info.boxed:
                info.start = min(starts)
        for group, info in captions.groups.items():
            rows = [crop.fill[1] - crop.box[1] for key, crop in captions.crops.items() if key[0] == group]
            info.rise = _middle(rows) if rows else 0
        for key, (own, _, _) in captions.cut.items():
            for _, stamp in own:
                stamp.base = captions.groups[key[0]].rise
        for style in {crop.style for crop in captions.crops.values()}:
            captions.shades[style] = _shades(captions, pictures, inks, style)
        return captions

    sized = False

    def size_of(self, crop):
        """The size a caption's lettering counts as (its ink's height in Red / Green and on every game's screens; one
        size in KOC II's edit captions)."""
        return crop.tall if self.sized or _screen(crop.group) else 17

    def crop(self, group, slot):
        return self.crops.get((group, slot))

    def unwritten(self, text, crop=None):
        """The characters of ``text`` that no caption of the game has (a font draws them), each once; of
        ``crop``'s style and size when given (as the caption letters them: ``lettered``)."""
        def drawn(c):
            if crop is None:
                return any(key[1] in (c, _twin(c)) for key in self.stamps)
            return self._drawing(c, crop) is not None
        text = self.lettered(text, crop) if crop is not None else text or ''
        return ''.join(dict.fromkeys(c for c in text if not c.isspace() and not drawn(c)))

    def capitals_only(self, crop):
        """Whether the lettering of ``crop`` is capitals alone: every Latin caption of Red / Green, KOC II's gold
        headings and its name screen's SHORT NAME / LONG NAME (KOC II's white captions have none of their own to
        say)."""
        return self.sized or crop.style in ('gold', 'condensed', 'small')

    def lettered(self, text, crop):
        """``text`` as ``crop``'s lettering writes it: in a lettering of capitals alone a small letter is written as
        its capital (the game's own drawing of it where there is one), as the game letters every such caption."""
        text = text or ''
        if not self.capitals_only(crop):
            return text
        return ''.join(c.upper() if 'a' <= c <= 'z' or 'ａ' <= c <= 'ｚ' else c for c in text)

    def japanese(self, crop):
        """Whether ``crop`` is lettered in the games' Japanese face (every KOC II caption but the gold, its name
        screen's SHORT NAME in that face's half-width Latin; a Red / Green caption with kana or kanji), not in Red /
        Green's Latin capitals (NICK NAME, OFFENSE, ORGANIZATION) or the gold."""
        return crop.style != 'gold' and (not self.sized or any(not c.isascii() for c in crop.text))

    def _fits(self, stamp, crop):
        """Whether the game's drawing ``stamp`` is of ``crop``'s size: KOC II's are one size; Red / Green's within a
        pixel (their 14-pixel COM of COMロジック is not their 17-pixel captions' size)."""
        if self.sized:
            return abs(stamp.tall - crop.tall) <= 1
        return abs(_size(stamp.tall) - _size(self.size_of(crop))) <= 2

    def _drawing(self, char, crop):
        """The game's drawing of ``char`` for ``crop``: this texture's own of its style and size, else any caption's
        of them; else the same of its full- or half-width twin (KOC II draws Ｃ and Ｍ full-width, O and N half)
        (None: a font draws it)."""
        # (KOC II's Latin capitals and digits only as tall as this lettering's, else the face's on its rows: its name
        # screen's ON / OFF are a row taller than the edit screens' Ｃ Ｍ Ｏ, its match parts' ２ a row lower than
        # the others — the user, 2026-10-25, "Another example of font height issues": AWAY FROM OPPONENT's borrowed
        # F O N against its Ｍ)
        def level(stamp, c):
            return self._fits(stamp, crop) and (self._capital_fit(stamp, c, crop) or (0, True))[1]
        for c in (char, _twin(char)):
            if c is None:
                continue
            stamp = self.own.get((crop.entry, _measured(crop), c))     # (its texture's, whatever their looks)
            if stamp is not None and level(stamp, c):
                return stamp
            stamp = next((s for s in self.stamps.get((crop.style, c), ()) if level(s, c)), None)
            if stamp is not None:
                return stamp
        return None

    def render(self, crop, text, area=None):
        """``text`` as the caption ``crop`` (its band, RGBA, the size of ``crop.box``): the game's lettering, set
        where the game sets this caption, the rest of the band empty. Too long a caption is narrowed to its
        column (its box). ``area``: (left, top, right, bottom) of the band its letters must stand inside
        (model.caption_mapping.area: inside its bar on the screen — the user, 2026-10-25: "Is there a way to make the
        font fit within the space"): a caption that fits is set where it would be, kept inside; a longer or taller
        one narrowed to it (``_fitted``)."""
        import numpy as np
        from PIL import Image
        height, width = crop.size[1], crop.size[0]
        empty = np.asarray(self.empty(crop), dtype=np.uint8)
        chars, starts = _words(self.lettered(text, crop))
        # The caption's own drawings and spacing first (a word kept stands exactly as it stood), then this
        # texture's, then any caption's, then the face's
        own, between, own_starts = self.cut.get((crop.group, crop.slot), ([], [], set()))
        # (the new text lined up with the old: a character kept is the old one's own drawing, in its own place)
        from difflib import SequenceMatcher
        kept = {}
        for block in SequenceMatcher(None, ''.join(c for c, _ in own), chars, autojunk=False).get_matching_blocks():
            for n in range(block.size):
                kept[block.b + n] = block.a + n
        mine = {}
        for char, stamp in own:
            mine.setdefault(char, stamp)
        stamps = [own[kept[n]][1] if n in kept else mine.get(char) or self._stamp(char, crop, height)
                  for n, char in enumerate(chars)]
        gap = self.gap.get(crop.style, 1)
        lefts, x = [], 0
        for n, stamp in enumerate(stamps):
            if n:
                if n in kept and n - 1 in kept and kept[n] == kept[n - 1] + 1 and \
                        (n in starts) == (kept[n] in own_starts):
                    step = between[kept[n] - 1]
                elif n in starts:               # (a space between two words)
                    step = self.space.get(crop.style, gap + max(3, round(crop.tall * 0.4)))
                    if self.sized and self.spaced.get(crop.style):     # (as wide for the lettering's size: Red /
                        step = max(1, round(step * crop.tall / self.spaced[crop.style]))  # Green's from 9 pixels)
                else:
                    step = self._pair_gap(crop, chars[n - 1], chars[n], gap)
                x += stamps[n - 1].width + step
            lefts.append(x)
        ink = (lefts[-1] + stamps[-1].width) if stamps else 0
        info = self.groups[crop.group]
        margin = 0 if info.boxed else REACH     # (a boxed caption: the box is all the game shows)
        if info.start is not None:
            first = info.start - crop.box[0]
        else:                                   # (centred where the caption it replaces was centred)
            was = self.ink.get((crop.group, crop.slot)) or (crop.fill[0], crop.fill[2])
            first = round((was[0] + was[1]) / 2 - ink / 2) - crop.box[0]
        anchor = ('left', first) if info.start is not None else ('centre', first + ink / 2)
        if area is not None:
            first = max(area[0], min(first, area[2] - ink))
        else:
            first = max(margin, min(first, width - margin - ink)) if ink <= width - 2 * margin else margin
        canvas_width = max(width, first + ink + (2 * REACH + 2 if not info.boxed else 0))
        out = np.tile(empty, (height, canvas_width, 1))
        nearest = np.full((height, canvas_width), np.inf)
        for stamp, left in zip(stamps, lefts):
            x0 = first + left - stamp.lead
            h, w = stamp.near.shape
            region = (slice(0, min(h, height)), slice(max(0, x0), min(canvas_width, x0 + w)))
            sx = slice(max(0, -x0), max(0, -x0) + (region[1].stop - region[1].start))
            near = stamp.near[:region[0].stop, sx]
            take = near < nearest[region]
            nearest[region] = np.where(take, near, nearest[region])
            out[region] = np.where(take[..., None], stamp.pixels[:region[0].stop, sx], out[region])
        picture = Image.fromarray(np.ascontiguousarray(out), 'RGBA')
        if area is not None and stamps:
            rows = np.flatnonzero((nearest == 0).any(1))
            if ink > area[2] - area[0] or len(rows) and (rows[0] < area[1] or rows[-1] >= area[3]):
                return self._fitted(crop, picture, nearest, area, anchor)
            return picture.crop((0, 0, width, height))
        if canvas_width > width:                # too long for its column: narrowed to it
            picture = picture.resize((width, height), Image.Resampling.LANCZOS)
            picture = _snapped(picture, self.colours.get(crop.entry))
        return picture

    def _fitted(self, crop, picture, nearest, area, anchor):
        """The caption composed in ``picture`` (its stamps' distances ``nearest``) narrowed into ``area`` (and moved
        into it): how much of each pixel its letters cover, made no wider or taller than the area, set from the area's
        left as far as the caption's start or centre allows (``anchor``), and coloured again as the style colours its
        letters — the outline round the narrowed letters as thick as the game's, not narrowed with them."""
        import numpy as np
        from PIL import Image
        left, top, right, bottom = area
        width, height = crop.size
        out = np.tile(np.asarray(self.empty(crop), dtype=np.uint8), (height, width, 1))
        cover = np.where(np.isfinite(nearest), _ink(picture, crop.style), 0).astype(np.float32)
        rows, columns = np.flatnonzero(cover.max(1) > WHITE), np.flatnonzero(cover.max(0) > WHITE)
        if not len(rows) or right <= left or bottom <= top:
            return Image.fromarray(out, 'RGBA')
        cover = cover[rows[0]:rows[-1] + 1, columns[0]:columns[-1] + 1]
        tall, wide = cover.shape
        size = (min(wide, right - left), min(tall, bottom - top))
        if size != (wide, tall):
            cover = np.clip(np.asarray(Image.fromarray(cover, 'F').resize(size, Image.Resampling.BOX)), 0, 1)
        kind, at = anchor
        x = round(at) if kind == 'left' else round(at - size[0] / 2)
        x = max(left, min(x, right - size[0]))
        y = max(top, min(int(rows[0]), bottom - size[1]))
        band = np.zeros((height, width), np.float32)
        band[y:y + size[1], x:x + size[0]] = cover
        near, _ = _distance(band > WHITE)
        if crop.style == 'gold':
            pixels = self._gold(band)
        else:
            pixels = _coloured(band, near, self.shades.get(crop.style) or next(iter(self.shades.values())))
        drawn = pixels[..., 3] > 0
        out[drawn] = pixels[drawn]
        return _snapped(Image.fromarray(out, 'RGBA'), self.colours.get(crop.entry))

    def _gold(self, cover):
        """The gold headings' letters of coverage ``cover``: gold as their edges are, by how much of the pixel the
        letter covers."""
        import numpy as np
        fills = (self.shades.get('gold') or ({},))[0]
        gold = np.asarray(fills[max(fills)] if fills else (247, 190, 18, 255), np.float32)[:3]
        level = np.clip(cover, 0, 1)[..., None]
        pixels = np.concatenate([np.rint(gold * level), np.rint(level * 255)], -1).astype(np.uint8)
        pixels[cover <= WHITE] = 0
        return pixels

    def _pair_gap(self, crop, first, second, gap):
        """The game's gap between ``first`` and ``second`` where a caption of its sets them side by side, else
        ``gap``; between two KOC II Latin letters or digits the one gap its lettering sets between its own (the lower
        middle: the edit screens' ＣＯＭ 3, 2 → 2; the name screen's ON / OFF 7, 4, 4 → 4), a word evenly spaced (the
        user, 2026-10-25: OPPONENT's O N set 7 apart, as the name screen's ON)."""
        if self.sized or not (_letter(first) and _letter(second)):
            return self.gaps.get((crop.style, first, second), gap)
        if not hasattr(self, '_latin_gaps'):
            found = {}
            for key, (own, between, starts) in self.cut.items():
                for n in range(1, len(own)):
                    if n not in starts and key in self.crops and _letter(own[n - 1][0]) and _letter(own[n][0]):
                        found.setdefault(self.crops[key].style, []).append(between[n - 1])
            self._latin_gaps = {style: sorted(steps)[(len(steps) - 1) // 2] for style, steps in found.items()}
        return self._latin_gaps.get(crop.style, gap)

    def _capital_row(self, crop):
        """The band row ``crop``'s capitals and digits start on: its own caption's where it has some (KOC II's name
        screen's ON stands a row under its OFF), else its lettering's (``_capitals``) under the list's line."""
        import numpy as np
        own, _, _ = self.cut.get((crop.group, crop.slot), ([], [], set()))
        tops = [int(np.flatnonzero((stamp.near == 0).any(1))[0]) for char, stamp in own
                if _capital(char) and (stamp.near == 0).any()]
        if tops:
            return _middle(tops)
        info = self.groups[crop.group]
        return (crop.fill[1] - crop.box[1] if info.boxed else info.rise) + self._capitals(crop)[0]

    def _stamp(self, char, crop, height):
        """The character's stamp on the band's rows (a font's drawing of a character no caption has)."""
        import numpy as np
        stamp = self._drawing(char, crop)
        fit = stamp is not None and self._capital_fit(stamp, char, crop)
        if stamp is None:
            stamp = self._written(char, crop, height)
        behind = _background(stamp)
        if behind is not None and behind != tuple(int(v) for v in self.empty(crop)):
            # (a drawing from a band of another colour: its band left behind, this one's shows round it)
            stamp = Stamp(stamp.pixels, np.where((stamp.pixels == behind).all(-1), np.inf, stamp.near), stamp.lead,
                          stamp.width, stamp.entry, stamp.tall, stamp.rise, stamp.base)
        # (a boxed caption's box stands round its own ink, at its own height: a stamp from another box set on this
        # caption's ink rows; a list's bands: a stamp from another list set as far under its band's top as this
        # list's characters stand — KOC II's colour captions stand 5 rows lower than its categories')
        info = self.groups[crop.group]
        if info.boxed:
            shift = stamp.rise - (crop.fill[1] - crop.box[1])
        else:
            shift = stamp.base - info.rise if stamp.base is not None else 0
        if fit and fit[1]:
            # (the game's capital or digit on this caption's capitals' rows, as the face's are: KOC II's name screen
            # draws its OFF a row above its ON)
            shift = fit[0] - self._capital_row(crop)
        if stamp.near.shape[0] != height or shift:
            source = np.arange(height) + shift
            valid = (source >= 0) & (source < stamp.near.shape[0])
            pixels = np.zeros((height, stamp.pixels.shape[1], 4), np.uint8)
            near = np.full((height, stamp.near.shape[1]), np.inf)
            pixels[valid], near[valid] = stamp.pixels[source[valid]], stamp.near[source[valid]]
            stamp = Stamp(pixels, near, stamp.lead, stamp.width, stamp.entry, stamp.tall, stamp.rise - shift,
                          None if stamp.base is None else stamp.base - shift)
        if stamp.entry != crop.entry and self.colours.get(crop.entry):
            snapped = np.asarray(_snapped(_image(stamp.pixels), self.colours[crop.entry]))
            stamp = Stamp(snapped, stamp.near, stamp.lead, stamp.width, crop.entry, stamp.tall, stamp.rise,
                          stamp.base)
        return stamp

    def _written(self, char, crop, height):
        """A character no caption has, drawn by a font as tall as the caption's lettering and coloured as its
        style is. Every character stands on the face's one line (a small kana low, a long-vowel mark midway), the
        line set where the face's kanji stand centred on the caption's ink rows (the user, 2026-10-24: a caption's
        font letters each hung from the top, "Strikes" at two heights). A Latin letter, digit or sign is the face's
        own Latin, full width, as tall as the game's own capitals of that lettering and on their rows where it has some
        (``_face_capitals``), else at the kanji's size (the user, 2026-10-24: "Use the original Japanese font's latin
        variant": the games' own Latin in these captions is full width — KOC II's Ｃ Ｍ Ｏ １-４ — and MS PGothic's
        full-width letters are the nearest of 423 faces to them, 0.70 against its half-width 0.62: scratch
        font_match_fullwidth.py); KOC II's name screen's in the faces nearest its own lettering (``LATIN``). The gold
        headings and Red / Green's Latin captions: ``_latin``."""
        import numpy as np
        from PIL import Image, ImageDraw
        from koctool.model import referee_art
        info = self.groups[crop.group]
        if _plain(char).isascii() and _plain(char).isalnum() and not self.japanese(crop):
            return self._latin(_plain(char), crop, height)
        if self.sized:                          # (Red / Green: this caption's own size, a list mixing sizes)
            tall = crop.tall
        else:
            rows = info.boxed and [c.tall for c in self.crops.values() if c.group == crop.group] or \
                [c.fill[3] - c.fill[1] for c in self.crops.values() if c.style == crop.style]
            tall = _middle(rows) if rows else 17
        rise = crop.fill[1] - crop.box[1] if info.boxed else info.rise
        fine = referee_art.FINE
        kind, wide = LATIN.get(crop.style, ('japanese', True))
        form = (_twin(char) if '!' <= char <= '~' else char) if wide else _plain(char)
        latin = _letter(char)
        capitals = self._face_capitals(crop) if latin else None
        broad = 1.0
        if capitals is not None:
            # (a Latin letter or digit exactly as tall as the game's own in this lettering, from the same row, as
            # broad — KOC II's Ｃ Ｍ Ｏ １-４ — the user, 2026-10-25: "Font still looks off! Look at the heights": drawn
            # by a size, they stood a row taller than the game's Ｍ and Ｃ)
            size, line, broad, rows = capitals
            broad = broad['digits' if _plain(char).isdigit() else 'letters']
            font = _face(kind, size)
        else:
            font = _face('japanese', round(tall * fine * 1.05))
            # (the face's kanji centred on the caption's ink rows, as the game's are: their tops and feet on average)
            boxes = [font.getbbox(c, anchor='ls') for c in '国体型胸顔腰足技']
            line = round((rise + tall / 2) * fine - sum(b[1] + b[3] for b in boxes) / (2 * len(boxes)))
        x0, y0, x1, y1 = font.getbbox(form, anchor='ls')
        drawn = Image.new('L', (max(1, x1 - x0) + 2 * fine, height * fine), 0)
        ImageDraw.Draw(drawn).text((fine - x0, line), form, font=font, fill=255, anchor='ls')
        if broad != 1:                          # (as broad as the game's own)
            drawn = drawn.resize((max(1, round(drawn.width * broad)), drawn.height), Image.Resampling.LANCZOS)
        cover = np.asarray(drawn.resize((max(1, drawn.width // fine), height), Image.Resampling.BOX)) / 255.0
        if capitals is not None:
            # (none above the capitals' top row, a capital or digit none under their foot: the face's round and
            # pointed letters rise a quarter of a row above its Ｈ — a faint row more — the game's Ｃ Ｏ none)
            cover = cover.copy()
            cover[:rows[0]] = 0
            if _plain(char).isupper() and _plain(char) != 'Q' or _plain(char).isdigit():
                cover[rows[1]:] = 0
        lit = np.flatnonzero(cover.max(0) > WHITE)
        if not len(lit):                        # (a character the face has no drawing of: a gap)
            return Stamp(np.zeros((height, 6, 4), np.uint8), np.full((height, 6), np.inf), 0, 6, crop.entry, tall,
                         rise)
        cover = np.pad(cover[:, lit[0]:lit[-1] + 1], ((0, 0), (REACH, REACH)))
        near, _ = _distance(cover > WHITE)
        pixels = _coloured(cover, near, self.shades.get(crop.style) or next(iter(self.shades.values())))
        return Stamp(pixels, np.where(pixels[..., 3] > 0, near, np.inf), REACH, int(lit[-1] - lit[0] + 1),
                     crop.entry, tall, rise)

    def _latin(self, char, crop, height):
        """A Latin letter or digit no caption has, in a Latin lettering (KOC II's gold headings, Red / Green's Latin
        captions: capitals alone, ``lettered``): as tall and broad as the game's own capitals and standing where they
        stand (``_capitals``), slanted as the style's own letters are; gold as the headings' edges are (the gold by
        how much of the pixel the letter covers), white as the style's shades say. The headings' gold: their own pen
        (caption_letters); Red / Green's: the face nearest them (Franklin Gothic Demi, 0.81 of 423 faces; the
        Japanese face's Latin 0.75: scratch font_match_weight.py / font_match_fullwidth.py)."""
        import numpy as np
        from PIL import Image, ImageDraw
        from koctool.model import referee_art
        fine = referee_art.FINE
        info = self.groups[crop.group]
        rows = [c.tall for c in self.crops.values() if c.group == crop.group] or [crop.tall]
        tall = _middle(rows)
        rise = crop.fill[1] - crop.box[1] if info.boxed else info.rise
        slant = self._slant(crop.style)
        cover = None
        if crop.style == 'gold':                # (the headings' own lettering, its pen fitted to their letters)
            from koctool.model import caption_letters
            drawn, top = caption_letters.letter(char, tall=caption_letters.TALL * tall / 13, slant=slant)
            if drawn is not None:
                cover = np.zeros((height, drawn.shape[1]), np.float32)
                for row in range(drawn.shape[0]):
                    target = rise + row - top
                    if rise <= target < min(height, rise + tall):    # (the pen's spill under the foot cut, as
                        cover[target] = drawn[row]                  # the game's letters end square)
        if cover is None:
            top, cap, broad = self._capitals(crop)
            kind = 'gold' if crop.style == 'gold' else 'latin'
            font = _face(kind, _cap_size(kind, cap * fine))               # (H as tall as the game's capitals)
            x0, y0, x1, y1 = font.getbbox(char, anchor='ls')
            foot = (rise + top + cap) * fine
            lean = round(abs(slant) * height * fine)
            drawn = Image.new('L', (max(1, x1 - x0) + 2 * fine + lean, height * fine), 0)
            ImageDraw.Draw(drawn).text((fine - x0, foot), char, font=font, fill=255, anchor='ls')
            if slant:                           # (the letters lean as the game's do: their tops to the right)
                drawn = drawn.transform(drawn.size, Image.Transform.AFFINE, (1, slant, -slant * foot, 0, 1, 0),
                                        resample=Image.Resampling.BICUBIC)
            if broad != 1:                      # (as broad as the game's own)
                drawn = drawn.resize((max(1, round(drawn.width * broad)), drawn.height), Image.Resampling.LANCZOS)
            cover = np.asarray(drawn.resize((max(1, drawn.width // fine), height), Image.Resampling.BOX)) / 255.0
        lit = np.flatnonzero(cover.max(0) > WHITE)
        if not len(lit):
            return Stamp(np.zeros((height, 6, 4), np.uint8), np.full((height, 6), np.inf), 0, 6, crop.entry, tall,
                         rise)
        cover = np.pad(cover[:, lit[0]:lit[-1] + 1], ((0, 0), (REACH, REACH)))
        near, _ = _distance(cover > WHITE)
        if crop.style == 'gold':
            pixels = self._gold(cover)
        else:
            pixels = _coloured(cover, near, self.shades.get(crop.style) or next(iter(self.shades.values())))
        return Stamp(pixels, np.where(pixels[..., 3] > 0, near, np.inf), REACH, int(lit[-1] - lit[0] + 1),
                     crop.entry, tall, rise)

    def _slant(self, style):
        """How far the style's letters lean (columns to the right per row up): measured on the stems of its own
        drawings of E, F, D, N, B, P, R, L, K, H, I (their left edge from foot to top); 0 for upright lettering."""
        import numpy as np
        if not hasattr(self, '_slants'):
            self._slants = {}
        if style not in self._slants:
            slopes = []
            for (s, char), stamps in self.stamps.items():
                if s != style or char not in 'EFDNBPRLKHI':
                    continue
                ink = stamps[0].near == 0
                rows = np.flatnonzero(ink.any(1))
                if len(rows) < 6:
                    continue
                left = np.array([np.flatnonzero(ink[y])[0] for y in rows], np.float32)
                slopes.append(-np.polyfit(rows.astype(np.float32), left, 1)[0])
            slope = float(np.median(slopes)) if slopes else 0.0
            self._slants[style] = slope if abs(slope) > 0.08 else 0.0
        return self._slants[style]

    def _capitals(self, crop):
        """Where the game's own capitals and digits of a Latin lettering of ``crop``'s style and size stand: (rows
        from a caption's ink top to their tops, their height, how much broader they are than the face's at that
        height) — Red / Green's 9-pixel ones their captions' whole ink. Where the game has none: a caption's whole
        ink, the face's breadth."""
        from koctool.model import referee_art
        if not hasattr(self, '_capital_rows'):
            self._capital_rows = {}
        key = self._capital_key(crop)
        if key not in self._capital_rows:
            tops, heights, samples = self._capital_samples(crop)
            if not heights:
                rows = [crop.tall] if self.sized else \
                    [c.tall for c in self.crops.values() if c.group == crop.group] or [crop.tall]
                self._capital_rows[key] = (0, _middle(rows), 1.0)
            else:
                top, cap = _middle(tops), _middle(heights)
                kind, fine = 'gold' if crop.style == 'gold' else 'latin', referee_art.FINE
                font, lean = _face(kind, _cap_size(kind, cap * fine)), abs(self._slant(crop.style)) * cap
                ratios = []
                for plain, width in samples:
                    x0, _, x1, _ = font.getbbox(plain, anchor='ls')
                    if x1 > x0:
                        ratios.append(width / ((x1 - x0) / fine + lean))
                broad = min(1.5, max(0.8, _middle(ratios))) if ratios else 1.0
                self._capital_rows[key] = (top, cap, 1.0 if abs(broad - 1) < 0.05 else broad)
        return self._capital_rows[key]

    def _capital_key(self, crop):
        """Whose capitals and digits ``crop``'s Latin stands as: (style, size) — the lettering's."""
        return crop.style, crop.tall if self.sized else _size(self.size_of(crop))

    def _capital_samples(self, crop):
        """The game's own capitals and digits of ``crop``'s lettering (``_capital_key``): their tops (rows under a
        caption's ink top), heights and (letter, ink width) — empty lists where it has none."""
        import numpy as np
        tops, heights, samples = [], [], []
        for (style, char), stamps in self.stamps.items():
            if style != crop.style or not _capital(char):
                continue
            for stamp in stamps:
                ink = np.flatnonzero((stamp.near == 0).any(1))
                if self._fits(stamp, crop) and len(ink):
                    tops.append(int(ink[0]) - (stamp.rise if stamp.base is None else stamp.base))
                    heights.append(int(ink[-1] - ink[0] + 1))
                    samples.append((_plain(char), stamp.width))
        return tops, heights, samples

    def _capital_fit(self, stamp, char, crop):
        """For a KOC II Latin capital or digit: (the row ``stamp``'s ink starts on, whether it is as tall as the
        lettering's capitals, ``_capitals``); None for any other character, Red / Green's or a stamp with no ink."""
        import numpy as np
        if self.sized or not _capital(char):
            return None
        ink = np.flatnonzero((stamp.near == 0).any(1))
        if not len(ink):
            return None
        return int(ink[0]), int(ink[-1] - ink[0] + 1) == self._capitals(crop)[1]

    def _face_capitals(self, crop):
        """How the face's Latin (``LATIN``: the Japanese face's full-width letters, KOC II's name screen's own faces)
        stands as the game's own capitals and digits of ``crop``'s lettering do (KOC II's Ｃ Ｍ Ｏ １-４): (the face's
        size, the line it stands on, how much broader the game's letters and digits are than it ({'letters',
        'digits'}), their rows (first, past the last)) — its Ｈ no taller than theirs and its top on this caption's
        capitals' row (``_capital_row``); Red / Green's kana captions as their own １ ２ ３ (声１, 設定３). None where
        the game has none (the face's kanji size then)."""
        import numpy as np
        from PIL import Image, ImageDraw
        from koctool.model import referee_art
        if not hasattr(self, '_face_rows'):
            self._face_rows = {}
        key = self._capital_key(crop)
        kind, wide = LATIN.get(crop.style, ('japanese', True))
        H = 'Ｈ' if wide else 'H'
        if key not in self._face_rows:
            tops, heights, samples = self._capital_samples(crop)
            if not heights:
                self._face_rows[key] = None
            else:
                fine = referee_art.FINE
                cap = _middle(heights) * fine

                def tall(size):
                    box = _face(kind, size).getbbox(H, anchor='ls')
                    return box[3] - box[1]
                size = max(4, round(64 * cap / max(1, tall(64))))
                while size > 4 and tall(size) > cap:     # (the largest whose Ｈ fits the game's rows: a fraction of
                    size -= 1                            # a row more shows as a row more, the feet one row low)
                while tall(size + 1) <= cap:
                    size += 1
                font = _face(kind, size)

                def lit(form):                  # (its ink's width as _written draws it: the columns lit; the box
                    x0, y0, x1, y1 = font.getbbox(form, anchor='ls')    # of a full-width letter is its advance)
                    drawn = Image.new('L', (max(1, x1 - x0) + 2 * fine, max(1, y1 - y0) + 2 * fine), 0)
                    ImageDraw.Draw(drawn).text((fine - x0, fine - y0), form, font=font, fill=255, anchor='ls')
                    cover = np.asarray(drawn.resize((max(1, drawn.width // fine), max(1, drawn.height // fine)),
                                                    Image.Resampling.BOX)) / 255.0
                    columns = np.flatnonzero(cover.max(0) > WHITE)
                    return int(columns[-1] - columns[0] + 1) if len(columns) else 0

                def form(plain):
                    return (_twin(plain) or plain) if wide else plain
                # (letters as broad as the game's own letters of the lettering's height, digits as its digits —
                # the face's full-width digits all one width, the game's １ narrow; the face's own where it has none)
                def broad(which):
                    ratios = [width / lit(form(plain)) for (plain, width), rows in zip(samples, heights)
                              if rows * fine == cap and which(plain) and lit(form(plain))]
                    ratio = min(1.5, max(0.8, _middle(ratios))) if ratios else 1.0
                    return 1.0 if abs(ratio - 1) < 0.05 else ratio
                self._face_rows[key] = (size, cap // fine, font.getbbox(H, anchor='ls')[1], broad(str.isalpha),
                                        broad(str.isdigit))
        if self._face_rows[key] is None:
            return None
        size, cap, above, letters, digits = self._face_rows[key]
        top = self._capital_row(crop)
        return (size, round(top * referee_art.FINE - above), {'letters': letters, 'digits': digits},
                (top, top + cap))

    def empty(self, crop):
        """The colour of the band where nothing is drawn (the texture's own, outside the caption)."""
        sheet = self.disc(crop.entry)
        if sheet is None:
            return (0, 0, 0, 0)
        band = sheet.crop(crop.box).convert('RGBA')
        return max(band.getcolors(band.width * band.height))[1]


# The faces a character no caption has is drawn with: of every face of this computer (423 in all, Windows' and
# Office's), the nearest the games' own lettering by their drawings laid over the captions' (scratch font_match.py,
# 2026-10-21; none is the games' own). KOC II's and Red / Green's kana and kanji: MS PGothic (0.63 / 0.70 alike);
# Red / Green's small capitals: Franklin Gothic Demi (0.79); KOC II's gold headings: Copperplate Gothic Bold (0.73
# on the two words; its letters wide and square as the headings', which are of the Eurostile kind).
FACES = {'japanese': (('msgothic.ttc', 2), ('msgothic.ttc', 0), ('YuGothB.ttc', 0)),
         'latin': (('FRADM.TTF', 0), ('arialbd.ttf', 0)),
         'gold': (('COPRGTB.TTF', 0), ('verdanab.ttf', 0), ('arialbd.ttf', 0)),
         'bold': (('YuGothB.ttc', 0), ('msgothic.ttc', 2)),
         'condensed': (('msgothic.ttc', 0), ('ARIALNB.TTF', 0))}
# A style's Latin where the game has no drawing of a letter, and whether full width (else the face's own,
# ``('japanese', True)``): KOC II's name screen's ON / OFF are Yu Gothic Bold's full-width (0.77 of the Japanese faces,
# MS PGothic's 0.62), its SHORT NAME / LONG NAME MS Gothic's half-width (0.78 of 423 faces, MS PGothic's 0.57; Agency
# FB 0.78) — scratch font_match_name_screen.py, 2026-10-25; its kana and kanji MS PGothic's still (0.75, the nearest).
LATIN = {'bold': ('bold', True), 'condensed': ('condensed', False), 'small': ('condensed', False)}
_FACES = {}


def _face(kind, size):
    """The nearest face to the lettering ``kind`` ('japanese', 'latin', 'gold') at ``size``: the first of
    ``FACES[kind]`` this computer has (else the names' gothic)."""
    import os
    from pathlib import Path
    from PIL import ImageFont
    from koctool.model import referee_art
    key = (kind, size)
    if key not in _FACES:
        folders = (Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Fonts',
                   Path(os.environ.get('LOCALAPPDATA', '')) / 'Microsoft' / 'Windows' / 'Fonts')
        font = None
        for name, index in FACES[kind]:
            path = next((folder / name for folder in folders if (folder / name).is_file()), None)
            if path is not None:
                try:
                    font = ImageFont.truetype(str(path), size, index=index)
                    break
                except OSError:
                    continue
        _FACES[key] = font or referee_art._font(size)
    return _FACES[key]


def _cap_size(kind, cap):
    """The size of the face ``kind`` whose capital H is ``cap`` pixels tall."""
    h = _face(kind, 64).getbbox('H', anchor='ls')
    return max(4, round(64 * cap / max(1, h[3] - h[1])))


VERSION = 14                # (14: KOC II's captions whose characters touch cut where their ink is thinnest; 12-13: the screens' own lettering cut on its own ground, glow and size; 3: Red / Green's 返しスタイル cell, MADE; 4: Stamp.base; 5: outlines by exact distance;
#                             6: KOC II's name screen's own styles, SLOT_STYLES; 7: the screens' lettering, game_screens;
#                             8: its pieces' styles by look, shared across textures; boxes as the sprites map them;
#                             9-11: their ink, widths and own drawings still texture by texture)


def load(text, iso):
    """The game's captions for an open text archive (``EditText`` of KOC II's KC2FIRE.000, Red's KOC1DATA.BIN or
    Green's KOC2DATA.BIN), measured from the disc's own textures: read once, then kept in the label cache by the
    disc file (it never changes). None for another archive."""
    import os
    import pickle
    import tempfile
    from pathlib import Path
    from koctool.archive.file_types import decoded_entry
    from koctool.model import referee_art
    serial = ARCHIVES.get(getattr(text, 'archive', None))
    if serial is None:
        return None
    try:
        import hashlib
        from koctool.model import game_captions
        stat = os.stat(iso)
        # (the groups read too: the screens' lettering groups grow as screens are captured — a cache read before a
        # group was added has no crops for it, and its lettering showed as not read)
        groups = hashlib.sha1(repr(sorted((k, repr(v)) for k, v in game_captions._set(serial).groups.items()))
                              .encode('utf-8')).hexdigest()[:10]
        key = f'{Path(iso).name}-{stat.st_size}-{int(stat.st_mtime)}-{groups}'
    except OSError:
        key = None
    base = Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()) / 'KOCTool' / 'label-cache'
    cache = base / f'caption-art-v{VERSION}-{key}.pickle' if key else None
    sheets = {}

    def disc(entry):
        if entry not in sheets:
            try:                                # (a CMP1-compressed sheet too)
                sheets[entry] = referee_art.sheet_image(_unpacked(decoded_entry(text.original_document, entry)))
            except Exception:
                sheets[entry] = None
        return sheets[entry]
    if cache is not None and cache.exists():
        try:
            captions = pickle.loads(cache.read_bytes())
            captions.disc = disc
            return captions
        except Exception:
            pass
    captions = Captions.read(disc, serial)
    if cache is not None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            reader, captions.disc = captions.disc, None
            cache.write_bytes(pickle.dumps(captions))
            captions.disc = reader
        except OSError:
            pass
    return captions


def read_art(text, captions):
    """The caption textures of an open text archive as ``referee_art.Art`` (every caption a 'name' box), for
    ``referee_art.stage``."""
    from koctool.archive.file_types import decoded_entry
    from koctool.model import referee_art
    crops = tuple(referee_art.Crop(crop.entry, crop.box) for crop in captions.crops.values())
    sheets, originals, images, original_images = {}, {}, {}, {}
    for entry in sorted({crop.entry for crop in crops}):
        sheets[entry] = _unpacked(text.read(entry + 1))     # (a CMP1-compressed sheet as its picture: stage packs it)
        try:
            originals[entry] = _unpacked(decoded_entry(text.original_document, entry))
        except Exception:
            originals[entry] = sheets[entry]
        for payloads, pictures in ((sheets, images), (originals, original_images)):
            try:
                pictures[entry] = referee_art.sheet_image(payloads[entry])
            except Exception:
                pictures[entry] = None
    art = referee_art.Art(text.archive, (), crops, sheets, originals, images, original_images)
    art.disc = captions.disc
    return art


def _unpacked(payload):
    """A texture's payload with its CMP1 wrapping undone (Red / Green keep some compressed)."""
    payload = bytes(payload)
    if payload[:4] == b'CMP1':
        from koctool.codecs import cmp1
        return b''.join(member.data for member in cmp1.decode_members(payload))
    return payload


def stage(text, captions, drafts, edits, files):
    """Add the caption pictures ``drafts`` ({(entry, box): picture}) to a staging result (``referee_art.stage``):
    the caption textures rebuilt (the disc's own bytes where every caption is the game's again). A sheet the disc
    holds twice (Red / Green: the second copy CMP1-compressed) gets the same picture in both, so every screen
    shows it."""
    from koctool.archive.file_types import decoded_entry
    from koctool.model import referee_art
    edits, files = referee_art.stage(text, read_art(text, captions), drafts, edits, files, editor='Edit Mode Parts')
    twins = {entry: getattr(captions, 'copies', {}).get(entry, ()) for entry, _ in drafts}
    # (a sheet the disc keeps CMP1-compressed: rebuilt as its picture, packed again)
    packed = {entry for entry in twins if bytes(decoded_entry(text.original_document, entry))[:4] == b'CMP1'}
    if not (any(twins.values()) or packed) or text.iso_key not in edits:
        return edits, files
    from dataclasses import replace as updated
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.codecs import cmp1
    from koctool.projects.project_replacements import ArchiveEdit
    changes = dict(edits[text.iso_key].replacements)
    for entry, others in twins.items():
        if not others and entry not in packed:
            continue
        plain = _unpacked(changes[entry].data if entry in changes else text.read(entry + 1))
        disc_plain = _unpacked(decoded_entry(text.original_document, entry))
        for other in (entry, *others) if entry in packed else others:
            disc_copy = bytes(decoded_entry(text.original_document, other))
            if plain == disc_plain:
                data = disc_copy                # (the game's own picture again: the disc's own bytes)
            elif disc_copy[:4] == b'CMP1':
                data = cmp1.encode(plain)
            else:
                data = plain
            item = prepare_replacement(text.document, other, data, 'Match original', 'Edit Mode Parts', text.game)
            if other in changes:
                item = updated(changes[other], data=item.data, uncomp_size=item.uncomp_size,
                               comp_flag=item.comp_flag, asset_data=item.asset_data, path=item.path)
            changes[other] = item
    edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
    files[text.iso_key] = build_archive(text.document, changes, text.game)
    return edits, files


def _middle(values):
    values = sorted(values)
    return values[len(values) // 2]


def _background(stamp):
    """The colour of the band a stamp was cut from (its commonest beyond the outline; None: none there)."""
    import numpy as np
    far = np.isfinite(stamp.near) & (stamp.near >= REACH)
    if not far.any():
        return None
    colours, counts = np.unique(stamp.pixels[far].reshape(-1, 4), axis=0, return_counts=True)
    return tuple(int(v) for v in colours[counts.argmax()])


def _image(pixels):
    import numpy as np
    from PIL import Image
    return Image.fromarray(np.ascontiguousarray(pixels), 'RGBA')


def _snapped(picture, colours):
    """``picture`` in the nearest of ``colours`` (a texture's captions' own), so its palette gets nothing new."""
    if not colours:
        return picture
    import numpy as np
    from koctool.model import referee_art
    palette = np.asarray(sorted(colours), dtype=np.uint8)
    return _image(referee_art._nearest(np.asarray(picture.convert('RGBA')), palette))


SMALL = 'ぁぃぅぇぉっゃゅょゎァィゥェォッャュョヮヵヶ'


def expected_width(char, tall=17):
    """About how wide the game's ink of a character is (before any caption has shown it), in lettering ``tall``
    pixels high (KOC II's captions: 17)."""
    import unicodedata
    scale = tall / 17 if tall and not 13 <= tall <= 21 else 1      # (KOC II's own sizes: as they were measured)
    if char in SMALL:
        return round(11 * scale)
    if char in '・、。，．':
        return round(6 * scale)
    if char in '（）「」『』［］':
        return round(7 * scale)
    if char in 'ー－―':
        return round(15 * scale)
    name = unicodedata.name(char, '')
    if 'FULLWIDTH DIGIT' in name or 'FULLWIDTH LATIN' in name:
        return round(13 * scale)
    if char.isascii() and char.isalnum():       # (Latin letters: Red / Green's small captions, the gold headings)
        return round((4 if char in 'Il1i' else 11 if tall and tall < 13 else 16) * scale)
    if 'HIRAGANA' in name or 'KATAKANA' in name:
        return round(14 * scale)
    return round(16 * scale)


def _size(tall):
    """A lettering's size class: KOC II's captions are all one (13 to 21 pixels tall, its characters' shapes
    apart), other sizes their own (Red / Green's small Latin captions, the large ones)."""
    return 17 if 13 <= tall <= 21 else tall


def _measured(crop):
    """What a caption's character widths are measured among: its style's captions; a screen's lettering, its whole
    texture's, white or bright (its face's letters lent across textures, its cuts as its own texture measures
    them)."""
    if crop.style.startswith(('look:', 'bright:')):
        return f'{"bright" if crop.style.startswith("bright") else "tex"}{crop.entry}'
    return crop.style


def _sized(widths, crop, tall):
    """The measured widths of the characters at ``crop``'s size (``tall``) and style ({char: width})."""
    found = {}
    for (style, char, size), width in widths.items():
        apart = abs(size - _size(tall))
        if style == _measured(crop) and apart <= 2 and (char not in found or apart < found[char][0]):
            found[char] = (apart, width)
    return {char: width for char, (_, width) in found.items()}


def _even(white, text):
    """About how wide each character of a caption is when none was measured alone: its ink shared out evenly, M and W
    a third broader (KOC II's name screen's condensed SHORT NAME, LONG NAME: their letters' ink touches)."""
    import numpy as np
    chars, _ = _words(text)
    lit = np.flatnonzero(white.max(0) > WHITE)
    if not len(lit) or not chars:
        return {}
    share = (lit[-1] - lit[0] + 1 - 2 * (len(chars) - 1)) / sum(1.3 if c in 'MW' else 1 for c in chars)
    return {c: max(1, round(share * (1.3 if c in 'MW' else 1))) for c in chars}


def _runs(white):
    """The runs of columns with ink in a caption's band: [(start, end)]."""
    lit = white.max(0) > WHITE
    runs, start = [], None
    for x, on in enumerate(lit):
        if on and start is None:
            start = x
        elif not on and start is not None:
            runs.append((start, x))
            start = None
    if start is not None:
        runs.append((start, len(lit)))
    return runs


VALLEY = 4.0        # a cut where two characters' ink touch costs this much more than one at a column without ink
TOUCH = 2.0         # ... and is only made at a column this little ink (in whole pixels' worth)


def _spans(white, text, widths=None, tall=17, touch=TOUCH, loose=False):
    """The columns of each character's ink in a caption's band (start, end): the caption cut into ``len(text)``
    characters as near as can be to how wide each is (``widths``: {char: width} measured already, else
    ``expected_width`` at the lettering's size ``tall``), at the columns without ink, or where the ink of two that
    touch is thinnest. None when it cannot be cut so, or a character would be far wider or narrower than it is."""
    count = len(text)
    runs = _runs(white)
    if not runs or count == 0:
        return None
    if loose and len(runs) == count:    # (a screen's own lettering, its characters apart: they are its runs, however
        return [(int(a), int(b)) for a, b in runs]      # wide its face draws them — outlined, glowing, serif)
    column = white.sum(0)
    # where one character may end and the next begin: (end of the one, start of the next, cost of cutting there)
    cuts = [(a[1], b[0], 0.0) for a, b in zip(runs, runs[1:])]
    for start, end in runs:
        for x in range(start + 3, end - 3):
            if column[x] < touch and column[x] <= column[x - 1] and column[x] <= column[x + 1]:
                cuts.append((x, x, VALLEY))
    cuts.sort()
    widths = widths or {}
    wanted = [widths.get(char, expected_width(char, tall)) for char in text]
    first, last = runs[0][0], runs[-1][1]
    points = [(None, first, 0.0)] + cuts + [(last, None, 0.0)]     # (end, start, cost)
    inf = float('inf')
    # best[n][k]: the least cost of the first n characters, the n-th ending at points[k]
    best = [[inf] * len(points) for _ in range(count + 1)]
    back = [[0] * len(points) for _ in range(count + 1)]
    best[0][0] = 0.0
    for n in range(1, count + 1):
        for k in range(1, len(points)):
            end = points[k][0]
            if end is None:
                continue
            for j in range(k):
                if best[n - 1][j] == inf or points[j][1] is None or points[j][1] >= end:
                    continue
                cost = best[n - 1][j] + (end - points[j][1] - wanted[n - 1]) ** 2 + points[k][2]
                if cost < best[n][k]:
                    best[n][k], back[n][k] = cost, j
    k = len(points) - 1
    if best[count][k] == inf:
        return None
    spans = []
    for n in range(count, 0, -1):
        j = back[n][k]
        spans.append((points[j][1], points[k][0]))
        k = j
    spans.reverse()
    slack = 6 if not tall or _size(tall) == 17 else max(4, round(6 * tall / 17))
    if any(abs((end - start) - want) > (max(slack, 0.6 * want) if loose else slack)
           for (start, end), want in zip(spans, wanted)):
        return None                     # (a screen's own face is measured by the font's widths only roughly)
    return [(int(start), int(end)) for start, end in spans]


def _distance(mask):
    """(distance of every pixel to the nearest pixel of ``mask``, -1s: no caller wants which pixel), exact Euclidean:
    each column's nearest ink first, then along each row the least (x - x')² + dy(x')² over the columns x' — the two
    passes of an exact distance transform, the columns taken outward until no pixel can be bettered. The same
    distances as every pixel measured against every pixel of ink, which took 80% of KOC II's 29-minute lettering read
    (2026-10-30, the user: "that takes too long to read")."""
    import numpy as np
    height, width = mask.shape
    if not mask.any():
        return np.full(mask.shape, np.inf), np.full(mask.shape, -1)
    far = height + width                # (a column without ink: past any real distance)
    rows = np.arange(height)[:, None]
    above = np.maximum.accumulate(np.where(mask, rows, -far), axis=0)
    below = np.minimum.accumulate(np.where(mask, rows, 2 * far)[::-1], axis=0)[::-1]
    dy = np.minimum(np.minimum(rows - above, below - rows), far).astype(np.float32)
    column = dy ** 2
    inked = np.flatnonzero(dy.min(0) < far)
    if len(inked) <= 48:                # (ink in a few columns — one character's, _owners —: the least over just
        across = (np.arange(width, dtype=np.float32)[:, None] - inked[None, :].astype(np.float32)) ** 2    # those)
        return np.sqrt((column[:, None, inked] + across[None]).min(2)), np.full(mask.shape, -1)
    best = column.copy()                # (else the columns x' = x + k and x - k, k from 0 up, until k² can better
    for k in range(1, width):           # none)
        reach = np.float32(k * k)
        if reach >= best.max():
            break
        np.minimum(best[:, :-k], column[:, k:] + reach, out=best[:, :-k])
        np.minimum(best[:, k:], column[:, :-k] + reach, out=best[:, k:])
    return np.sqrt(best), np.full(mask.shape, -1)


def _owners(white, spans):
    """Which character (its number) each pixel of a caption's band belongs to: the one whose ink is nearest."""
    import numpy as np
    owner = np.full(white.shape, -1)
    best = np.full(white.shape, np.inf)
    for n, (start, end) in enumerate(spans):
        mask = np.zeros(white.shape, bool)
        mask[:, start:end] = white[:, start:end] > WHITE
        near, _ = _distance(mask)
        closer = near < best
        best[closer] = near[closer]
        owner[closer] = n
    return owner


def _shades(captions, pictures, inks, style='white'):
    """How the game colours a style's captions: {ink level (tenths): colour} for its ink — the commonest of each —
    and {exact distance from the ink (1, √2, 2, √5 … pixels): colour} for its outline — the median of each, alpha
    too. The outline by EXACT distance (the user, 2026-10-25: "Try and match the font closely, including matching the
    outline thickness"): the game's is opaque to 2 pixels straight out and gone at √5 (2.24) on the diagonal, and
    half-pixel steps had given 2.24 the opaque 2's colour — a ring too many round every curve, an outline too thick."""
    import numpy as np
    fills, rings = {}, {}
    crops = [crop for crop in captions.crops.values() if crop.style == style]
    for crop in crops[::3] if len(crops) > 6 else crops:
        key = (crop.entry, crop.style)
        if key not in inks:
            inks[key] = _ink(pictures[crop.entry], crop.style)
        white = inks[key][crop.box[1]:crop.box[3], crop.box[0]:crop.box[2]]
        pixels = np.asarray(pictures[crop.entry].crop(crop.box).convert('RGBA'))
        lit = white > WHITE
        near, _ = _distance(lit)                    # (the ink as the stamps and the font's drawings take it)
        ys, xs = np.nonzero(lit)                    # (its pixels in reading order, counted by level and colour:
        if len(ys):                                 # each first met in that order, as the commonest's ties go)
            found = np.column_stack([np.round(white[ys, xs] * 10).astype(np.int64), pixels[ys, xs].astype(np.int64)])
            kinds, first, counts = np.unique(found, axis=0, return_index=True, return_counts=True)
            for at in np.argsort(first, kind='stable'):
                table = fills.setdefault(int(kinds[at][0]), {})
                colour = tuple(int(v) for v in kinds[at][1:])
                table[colour] = table.get(colour, 0) + int(counts[at])
        ys, xs = np.nonzero(~lit & (near <= REACH + 0.5))   # (the outline round it, by exact distance)
        if len(ys):
            distances, colours = near[ys, xs], pixels[ys, xs].astype(np.int64)
            for value in np.unique(distances):
                rings.setdefault(round(float(value), 2), []).extend(
                    tuple(colour) for colour in colours[distances == value].tolist())

    def commonest(table):
        return {k: max(v.items(), key=lambda kv: kv[1])[0] for k, v in table.items()}

    def median(table):                              # (a distance seen often enough to say)
        return {k: tuple(int(v) for v in np.median(np.asarray(found), 0)) for k, found in table.items()
                if len(found) >= 10}
    return commonest(fills), median(rings)


def _coloured(cover, near, shades):
    """A font's drawing (``cover``: how much ink each pixel is) in the game's caption colours: its ink by how much
    ink each pixel is, its outline by the pixel's exact distance from the ink (none where the game has none)."""
    import numpy as np
    fills, rings = shades
    pixels = np.zeros(cover.shape + (4,), np.uint8)
    for (y, x), level in np.ndenumerate(cover):
        if level > WHITE:
            key = min(fills, key=lambda k: abs(k - round(level * 10)))
            pixels[y, x] = fills[key]
        else:
            key = round(float(near[y, x]), 2) if np.isfinite(near[y, x]) else None
            if key in rings:
                pixels[y, x] = rings[key]
    return pixels
