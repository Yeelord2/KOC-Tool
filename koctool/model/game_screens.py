"""The games' screens as they draw them: each screen's parts (every sprite, in draw order: its texture, texture and
screen rectangles, colours) and the lettering among them, for Game Text's screens — every text the games draw from
textures, by screen and mode, each part clicked on the screen's render and edited beside it (the user, 2026-10-26:
"I WANT ALL TEXT WITHIN TEXTURES TO BE EDITABLE BY SCREEN/MODE ON THE GAME TEXT PAGE"; "Include in-match HUD text
too"; "The whole idea with the above is to be able to click on each part and then be able to edit it, with the
selected part detail on the right frame, screen render in the middle frame").

The screens come from data files (koctool/model/data/screens_<serial>.json), made from the screens' code and layouts
as traced (scratch texture_text_ii/, texture_text_legacy/). A part that is lettering names the caption it is
(model.game_captions' group and slot), so it is written as every caption is (caption_art, Change Caption).

    for screen in game_screens.screens(serial):
        picture = game_screens.render(screen, texture)  # texture(key) -> the project's picture of that texture
"""
import json
from dataclasses import dataclass, field, replace
from pathlib import Path

DATA = Path(__file__).with_name('data')


_NESTED = ('colours', 'points', 'point_colours', 'point_uvs')     # (a part's fields holding lists of lists)
_DEEP = ('pieces', 'numbers')           # (a part's fields of lists nested deeper: tuples all the way down)


def _deep(value):
    return tuple(_deep(v) for v in value) if isinstance(value, list) else value


@dataclass(frozen=True)
class Part:
    """One sprite of a screen: ``kind`` 'text' (lettering: ``group`` / ``slot``, the caption it is), 'picture',
    'fill' (untextured) or 'runtime' (a line of the game's font, written while it runs: not drawn here); its texture
    (archive entry, the picture's index in it), ``uv`` texture rectangle, ``screen`` rectangle, vertex ``colours``,
    ``blend``, ``clip`` the scissor it is drawn inside; ``animated``: the game moves it (drawn where it rests); ``text``
    what it says, ``english`` in English; ``already``: where else the tool edits it."""
    key: str
    kind: str
    screen: tuple
    texture: tuple = None
    uv: tuple = None
    colours: tuple = ((0x80, 0x80, 0x80, 0x80),) * 4
    blend: str = 'over'
    smooth: bool = False
    clip: tuple = None
    animated: bool = False
    text: str = ''
    english: str = ''
    group: str = None
    slot: int = None
    already: str = None
    note: str = ''
    layout: tuple = None    # Red / Green: (the layout entry, the sprite's byte offset, its UVs' width, height)
    node: tuple = None      # Red / Green: (the layout entry, its node the sprite belongs to)
    coded: bool = False     # the game's code sets its mapping while it runs (the layout's own is not what shows)
    line: tuple = None      # 'font' (a line the game writes with its run-time font into a text buffer a sprite
    #                         shows): (buffer width, height, the width it is centred in — 0: from the left —, the
    #                         font collection)
    source: tuple = None    # where its words come from: ('file', text file entry, offset) / ('exe', address)
    pieces: tuple = None    # 'font', a line the game composes from strings (a wrestler's name: first, separator,
    #                         second): ((text, source), …) in print order — source as ``source`` (None: as drawn)
    numbers: tuple = None   # 'font', a line the game prints numbers into (１８６ｃｍ　１０８ｋｇ): (its format, the
    #                         format's source, ((name, the record word's source, first bit, width, added), …))
    align: tuple = None     # 'font': how the game places it by its print's width ('left' | 'right' | 'centre', the
    #                         screen x that stays put, the captured prints it places, those it doesn't[, a fixed-
    #                         width estimate and how far the code moves a print that reaches it]) — an edited line
    #                         placed so too
    pen: tuple = None       # 'font': where the game's print began in the part of the buffer the sprite shows (x, y)
    cell: tuple = None      # 'font': the area of its buffer the sprite draws (None: all of it) — one letter of the
    #                         message window's cache of the letters it prints, each drawn by a sprite of its own
    prim: str = None        # drawn as primitives, not a sprite: 'triangles' / 'strip' / 'fan' / 'lines' / 'linestrip'
    points: tuple = None    # (screen_render.Prim) — the code's own (the parameter charts, the waving emblem …):
    point_colours: tuple = None     # ``points`` (x, y), ``point_colours`` (r, g, b, a) one a point (None: all the
    point_uvs: tuple = None         # first of ``colours``), ``point_uvs`` (u, v) one a point when textured; ``screen``
    #                                 their bounds

    @property
    def caption(self):
        return (self.group, self.slot) if self.group is not None else None

    def sprite(self):
        """How the game draws it (model.screen_render), or None: a line of run-time text, drawn by the game alone."""
        from koctool.model.screen_render import Prim, Sprite
        if self.kind == 'runtime':
            return None
        if self.prim:
            return Prim(self.prim, self.points, self.point_colours or (self.colours[0],) * len(self.points),
                        self.texture, self.point_uvs, self.blend, self.clip)
        return Sprite(self.texture, self.uv, self.screen, self.colours, self.blend, self.smooth, self.clip)


@dataclass(frozen=True)
class GameScreen:
    """A screen of a game: ``mode`` the heading it stands under on Game Text (Main Menu, Edit Mode, In Match …);
    ``page`` (its number, how many, its name) when it is one of the screen's page variations — the parts the game
    swaps into one place, each page drawn with its own alone (the user, 2026-10-26: "Ensure each page variation has a
    separate selection")."""
    key: str
    title: str
    mode: str
    parts: tuple
    game_title: str = ''
    size: tuple = (640, 448)
    background: tuple = (0, 0, 0)
    note: str = ''
    page: tuple = None
    page_key: str = ''          # the page as the game's code names it (runtime pages: 'page 1: MATCH STYLE')
    runtime: bool = False       # its pages and states as the game's own code sets them (else read from the layout)
    named: str = ''             # its own name in the rail (a runtime page's title, set apart from its namesakes)
    state: str = ''             # the state shown ('' the page at rest, 'cursor +2' …)
    states: tuple = field(default=(), compare=False)   # ((state, its parts), …), the rest first
    keys: dict = field(default=None, compare=False)    # {state: {button: the state or page it goes to}}

    def lettering(self):
        return tuple(part for part in self.parts if part.kind == 'text')

    def label(self):
        """Its name in the rail: the game's title for it, a page's own name after it ('Page n' when it has none)."""
        if self.named:
            return self.named
        base = self.game_title or self.title
        if not self.page:
            return base
        number, _count, name = self.page
        return f'{base} · {name if name and name != base else f"Page {number}"}'

    def tip(self):
        """Its English hover text."""
        return f'{self.title} — page {self.page[0]} of {self.page[1]}' if self.page else self.title

    def at(self, state):
        """The screen in ``state`` (a state of its own, else at rest), the parts as the game's code leaves them
        there."""
        parts = state_parts(self, state)
        if parts is None:
            state, parts = '', self.parts
        return self if state == self.state else replace(self, parts=parts, state=state)

    def press(self, button):
        """Where ``button`` ('up', 'down', 'left', 'right', 'confirm', 'back', 'l1', 'r1') goes from the state shown:
        a state of this page, '<screen>/<page>[/<state>]' another page, 'exit:…' something the tool cannot show, or
        None. Without the game's own keys, down and up step through the cursor's states in order."""
        keys = (self.keys or {}).get(self.state)
        if keys is not None and button in keys:
            return keys[button]
        order = state_names(self)
        if button in ('up', 'down') and len(order) > 1 and self.state in order:
            at = order.index(self.state) + (1 if button == 'down' else -1)
            return order[at] if 0 <= at < len(order) else None
        return None


class _States:
    """A page's states, ((name, its parts), …) as a tuple of them reads, each state's parts built the first time
    they are asked for (a page of KOC II's SELECT WRESTLER has 700 states: built all at load, the screens took most
    of a minute to open)."""

    def __init__(self, rest, names, make):
        self._names = [''] + list(names)
        self._made = {'': rest}
        self._make = make               # (name → its parts)

    def names(self):
        return list(self._names)

    def get(self, name, default=None):
        if name not in self._made:
            if name not in self._make_names():
                return default
            self._made[name] = self._make(name)
        return self._made[name]

    def _make_names(self):
        found = getattr(self, '_set', None)
        if found is None:
            found = self._set = set(self._names)
        return found

    def __contains__(self, name):
        return name in self._make_names()

    def __len__(self):
        return len(self._names)

    def __iter__(self):
        return ((name, self.get(name)) for name in self._names)

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [(name, self.get(name)) for name in self._names[index]]
        name = self._names[index]
        return name, self.get(name)


def state_names(screen):
    """The names of ``screen``'s states, the rest ('') first."""
    states = screen.states
    return states.names() if isinstance(states, _States) else [name for name, _ in states]


def state_parts(screen, name):
    """The parts of ``screen`` in its state ``name`` (built when first asked for), or None: no such state."""
    states = screen.states
    if isinstance(states, _States):
        return states.get(name)
    return dict(states).get(name)


_CACHE = {}


def _load(serial):
    if serial not in _CACHE:
        path = DATA / f'screens_{serial}.json'
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        screens = []
        for spec in data.get('screens', ()):
            parts = tuple(Part(**{k: (_deep(v) if k in _DEEP else tuple(map(tuple, v)) if k in _NESTED else
                                      tuple(v) if isinstance(v, list) else v) for k, v in part.items()})
                          for part in spec.get('parts', ()))
            shown = dict(key=spec['key'], title=spec['title'], mode=spec['mode'], parts=parts,
                         game_title=spec.get('game_title', ''), size=tuple(spec.get('size', (640, 448))),
                         background=tuple(spec.get('background', (0, 0, 0))), note=spec.get('note', ''))
            pages = spec.get('pages') or ()
            if not pages:
                screens.append(GameScreen(**shown))
            if spec.get('runtime'):
                screens.extend(_runtime_pages(spec, shown, parts, pages))
                continue
            for number, page in enumerate(pages, 1):    # (each page variation a screen of its own)
                hidden = {tuple(u) if isinstance(u, list) else u for u in page.get('hide', ())}  # (nodes, sprites)
                screens.append(GameScreen(**dict(shown, key=f"{spec['key']}.{number}",
                                                 parts=tuple(p for p in parts
                                                             if p.node not in hidden and p.key not in hidden),
                                                 page=(number, len(pages), page.get('title', '')))))
        copies = {int(k): tuple(v) for k, v in data.get('copies', {}).items()}
        _CACHE[serial] = (_apart(screens), data.get('groups', {}), data.get('archive'), copies,
                          tuple(data.get('stock', ())))
    return _CACHE[serial]


def _changed(part, override):
    """``part`` as a page or state of the game's code has it (None: not drawn there) — a copy with the override's
    fields (built directly: dataclasses.replace took most of the load's time)."""
    if not override.get('visible', True):
        return None
    new = object.__new__(Part)
    fields = new.__dict__
    fields.update(part.__dict__)
    for k, v in override.items():
        if k == 'colours':              # (four corners, or one for four alike)
            fields[k] = (tuple(v),) * 4 if v and not isinstance(v[0], list) else tuple(map(tuple, v))
        elif k in _NESTED and isinstance(v, list):
            fields[k] = tuple(map(tuple, v))
        elif k in _DEEP:
            fields[k] = _deep(v)
        elif k != 'visible':
            fields[k] = tuple(v) if isinstance(v, list) else v
    return new


def _runtime_pages(spec, shown, parts, pages):
    """A screen's pages as the game's own code sets them (each its sprites, its states and keys): a page draws the
    sprites it names, as it names them, and the parts the layout does not hold (the background) under them."""
    base = {part.key: part for part in parts}

    def whole(records):                 # (what the code draws under / over the layout: parts of their own)
        return tuple(Part(**{k: (_deep(v) if k in _DEEP else tuple(map(tuple, v)) if k in _NESTED else
                                 tuple(v) if isinstance(v, list) else v) for k, v in rec.items()})
                     for rec in records or ())

    def reading(drawn):
        return [p for p in sorted(drawn, key=lambda p: (p.screen[1], p.screen[0])) if p.kind == 'text' and p.text]

    def title(page):                    # (its title as drawn: the lettering of the title band's top row — not the
        drawn = [_changed(base[k], o) for k, o in page['sprites'].items() if k in base]   # tabs under it —, else
        band = [p for p in reading(p for p in drawn if p is not None)                      # the code's name)
                if p.screen[1] < 64 and p.screen[3] - p.screen[1] >= 20]
        top = [p.text for p in band if abs(p.screen[1] - band[0].screen[1]) <= 8] if band else []
        return ' '.join(dict.fromkeys(top)) or page['title']
    titles = [title(page) for page in pages]
    found = []
    for number, page in enumerate(pages, 1):
        drawn = {}
        for key, override in page['sprites'].items():
            if key in base:
                drawn[key] = _changed(base[key], override)
        under, over = whole(page.get('under')), whole(page.get('over'))
        named = set(page['sprites'])

        def shown_parts(now, order=None, page=page, named=named):
            # (a part the page names: as named — hidden when so; a layout sprite it
            if order:                       # does not name: not drawn; the rest: as is — in the game's draw order
                drawn_now = [now.get(key) for key in order]     # when the capture gives it; a page whose order
                if page.get('ordered'):                         # says all it draws (KOC II): that alone)
                    return tuple(p for p in drawn_now if p is not None)
                rest_keys = set(order)
                others = [part for part in parts if part.key not in rest_keys and not part.layout
                          and part.key not in named]
                return tuple(p for p in drawn_now + others if p is not None)
            return tuple(p for p in (now.get(part.key) if part.key in named else None if part.layout else part
                                     for part in parts) if p is not None)
        rest = under + shown_parts(drawn, page.get('order')) + over
        records = {state['name']: state for state in page.get('states', ())}

        def make(name, drawn=drawn, under=under, over=over, page=page, records=records, shown_parts=shown_parts,
                 named=named):
            state = records[name]       # (a state's parts: the page's with what the state changes — written as
            changed = state['changed'] if 'changed' in state else \
                dict(page['shared'][i] for i in state.get('set', ()))   # its places among the (sprite, override)
            now = dict(drawn)                                           # pairs the page's states share, each once)
            for key, override in changed.items():
                if key in base:
                    now[key] = _changed(now.get(key) or base[key], override)
            below = whole(state['under']) if 'under' in state else under   # (a state's own code-drawn parts: a
            above = whole(state['over']) if 'over' in state else over      # message window opened over the page)
            order = state.get('order')
            if isinstance(order, int):  # (its place among the draw orders the page's states share)
                order = page['orders'][order]
            order = order or page.get('order')
            if order and isinstance(order[0], int):     # (written as the parts' places: their keys)
                order = [parts[i].key for i in order if 0 <= i < len(parts)]
            # (the sprites the state names too: ones only it shows — Red / Green CONFIGURATION's open list of values
            # — are drawn as it names them, not left out for the page at rest not naming them)
            return below + shown_parts(now, order, named=named | set(changed)) + above
        states = _States(rest, [state['name'] for state in page.get('states', ())], make)
        found.append(GameScreen(**dict(shown, key=f"{spec['key']}.{number}", parts=rest,
                                       page=(number, len(pages), titles[number - 1]), page_key=page['key'],
                                       runtime=True, named=titles[number - 1], states=states,
                                       keys=page.get('keys') or {})))
    return found


_RAIL = {}


def rail_entries(serial, mode):
    """Game Text's rail for ``mode``'s screens, [(page, label, hover)]: one entry a screen — its first page, under the
    game's title for it (twin titles numbered) —, its other pages reached by walking it as the game is walked (the
    user, 2026-10-28: "Keep the number of screens clean. Make it like how the Main Menu screen works"). A page no key
    of the game leads to (unreached_pages: the capture holds no press that reaches it) is not listed: it shows once
    the capture records the press."""
    import collections
    _, by_screen, _ = _rail(serial)
    mine = [group for group in by_screen.values() if group[0].mode == mode]
    titles = collections.Counter(group[0].game_title or group[0].title for group in mine)
    numbered, entries = collections.Counter(), []
    for group in mine:
        first = group[0]
        title = first.game_title or first.title
        numbered[title] += 1
        entries.append((first, f'{title} · {numbered[title]}' if titles[title] > 1 else title, first.title))
    return entries


def unreached_pages(serial):
    """The pages of the game's screens no key leads to, from any screen's first page with every press followed."""
    pages, _, reached = _rail(serial)
    return [p for p in pages if p.key not in reached]


def _rail(serial):
    """(the game's pages, {screen: its pages}, the keys of the pages reached), read once."""
    import collections
    pages = screens(serial)
    cache = _RAIL.get(serial)
    if cache is None or cache[0] is not pages:
        by_screen = collections.OrderedDict()
        for p in pages:
            by_screen.setdefault(p.key.rsplit('.', 1)[0], []).append(p)
        firsts = [group[0] for group in by_screen.values()]
        reached, todo = {p.key for p in firsts}, list(firsts)
        while todo:
            here = todo.pop()
            for keys in (here.keys or {}).values():
                for target in keys.values():
                    if not isinstance(target, str) or '/' not in target:
                        continue            # (a state of the same page)
                    where = resolve(target, here, pages)
                    if where is not None and where[0].key not in reached:
                        reached.add(where[0].key)
                        todo.append(where[0])
        cache = _RAIL[serial] = (pages, by_screen, reached)
    return cache


def _reading(parts):
    """A screen's lettering in reading order."""
    return [p for p in sorted(parts, key=lambda p: (p.screen[1], p.screen[0])) if p.kind == 'text' and p.text]


def shown(part):
    """Whether any of ``part`` is inside the scissor it is drawn with (a row slid below it is not shown)."""
    if part.clip is None:
        return True
    x0, y0, x1, y1 = part.screen
    cx0, cy0, cx1, cy1 = part.clip
    return min(x0, x1) < cx1 and max(x0, x1) > cx0 and min(y0, y1) < cy1 and max(y0, y1) > cy0


def _rows(screen):
    """A page's rows of lettering below its title (each row's words joined: 赤 コーナー), top to bottom, then the
    lines the game writes with its font (its helper line) — what tells it from a page with the same title."""
    rows = {}
    for p in _reading(screen.parts):
        if p.kind == 'text' and 64 <= p.screen[1] < 400 and p.screen[3] - p.screen[1] >= 20 and shown(p):
            rows.setdefault(round(p.screen[1] / 4), []).append(p.text)
    found = [' '.join(dict.fromkeys(words)) for _, words in sorted(rows.items())]
    found += [p.text for p in screen.parts if p.kind == 'font' and p.text]
    return list(dict.fromkeys(found))


def _apart(screens):
    """Pages of one heading with one title told apart (the user, 2026-10-26: "TRY NOT TO DUPLICATE SCREENS"): each
    by its list's lines up to the first the others lack (MATCH STYLE · シングルマッチ / タッグマッチ / ハンディキャップ
    マッチ against MATCH STYLE · シングルマッチ / タッグマッチ), else its number."""
    found = list(screens)
    for mode in dict.fromkeys(s.mode for s in found):
        names = {}
        for n, screen in enumerate(found):
            if screen.mode == mode and screen.named:
                names.setdefault(screen.named, []).append(n)
        for name, those in names.items():
            if len(those) < 2:
                continue
            lines = {n: _rows(found[n]) for n in those}   # (its rows of lettering below the title, then the
            labels = {}                                     # lines the game writes: its helper line)
            for n in those:
                others = [set(lines[m]) for m in those if m != n]
                chosen, left = [], list(range(len(others)))
                while left:                 # (the fewest rows that tell it from every namesake: 赤 コーナー · １対１で戦う)
                    best = max(lines[n], key=lambda t: sum(1 for m in left if t not in others[m]), default=None)
                    if best is None or not any(best not in others[m] for m in left):
                        break
                    chosen.append(best)
                    left = [m for m in left if best in others[m]]
                labels[n] = ' · '.join(chosen)
            counts = {}
            for label in labels.values():
                counts[label] = counts.get(label, 0) + 1
            for n in those:                 # (namesakes still alike by their words — the same lettering, other
                shown = labels[n]           # states —: numbered)
                if not shown or counts[shown] > 1:
                    shown = f'{shown} · {found[n].page[0]}' if shown else str(found[n].page[0])
                found[n] = replace(found[n], named=f'{name} · {shown}')
    return tuple(found)


def copies(serial, entry):
    """The other entries holding texture ``entry``'s picture on game ``serial``'s disc (a CMP1 twin, a byte-identical
    duplicate): written with it, so every screen shows the same."""
    found = _load(serial)
    return found[3].get(entry, ()) if len(found) > 3 else ()


def screens(serial):
    """The screens of game ``serial`` (KOC II: 'SLPM_656.02'), in the game's order."""
    return _load(serial)[0]


def modes(serial):
    """The headings the screens stand under, in the order their first screens come."""
    return tuple(dict.fromkeys(screen.mode for screen in screens(serial)))


def caption_groups(serial):
    """The lettering's caption groups (model.game_captions' form, from the data file): {group: (texture, boxes,
    slot keys, originals)} — every piece of lettering of the screens that is not a caption the tool had already, a
    group a texture (its key 'tex' + its entry: ``texture_copies``)."""
    groups = _load(serial)[1]
    return {name: (spec['texture'], tuple(tuple(b) for b in spec['boxes']), tuple(spec['keys']),
                   tuple(spec['originals'])) for name, spec in groups.items()}


def caption_styles(serial):
    """{group: its lettering's style} (model.caption_art: a texture's lettering its own; 'bright…' measured by
    brightness — coloured lettering — the rest by whiteness)."""
    return {name: spec['style'] for name, spec in _load(serial)[1].items() if spec.get('style')}


def caption_slot_styles(serial):
    """{group: {slot: its piece's style}}: a texture's pieces each lettered in their look's style, shared by every
    texture drawn in that face (the user, 2026-10-26: "HDD INSTALL" IS THERE WITH THE LETTER "N" IN THE SAME FONT
    STYLE" — EDIT MODE's N not found on its own texture)."""
    return {name: dict(enumerate(spec['styles'])) for name, spec in _load(serial)[1].items() if spec.get('styles')}


def texture_copies(serial):
    """{texture key: (its entry, the entries holding the same picture)} of the lettering groups' textures."""
    return {spec['texture']: (spec['entry'], *spec.get('copies', ())) for spec in _load(serial)[1].values()}


def stock(serial):
    """The digests of the lettering groups' textures as the disc has them (a texture still the disc's is not read)."""
    found = _load(serial)
    return frozenset(found[4]) if len(found) > 4 else frozenset()


def picture_of(payload):
    """A screen texture's picture (RGBA, PS2 alpha scaled): a TIM2 / PIW, its CMP1 wrapping undone (Red / Green keep
    some pictures — the screens' backgrounds — compressed); None for what is no picture the tool reads."""
    from koctool.model import referee_art
    payload = bytes(payload)
    if payload[:4] == b'CMP1':
        from koctool.codecs.cmp1 import decode_members
        payload = b''.join(member.data for member in decode_members(payload))
    try:
        return referee_art.sheet_image(payload)
    except Exception:
        pass
    try:
        from koctool.archive.catalog import classify
        from koctool.viewers.ArchivePreview import decode_pictures
        decoded = decode_pictures(payload, classify(payload, alignment=128))
        if not decoded:
            return None
        picture = decoded[0]['pil_image'].convert('RGBA')
        if payload[:4] == b'TIM2':      # (a sheet the usual decoder refuses — KOC II's 256 x 24 highlight bar —
            import numpy as np          # keeps the PS2's alpha, 0x80 = opaque: scaled as sheet_image scales it)
            from PIL import Image
            pixels = np.asarray(picture).copy()
            pixels[..., 3] = np.minimum(255, pixels[..., 3].astype(np.int32) * 2).astype(np.uint8)
            picture = Image.fromarray(pixels, 'RGBA')
        return picture
    except Exception:
        return None


def render(screen, texture, font=None, words=None):
    """``screen`` as the game draws it (model.screen_render), its textures from ``texture(key)``; the lines it writes
    with its run-time font (kind 'font') written with ``font`` (model.game_font, the project's), their words
    ``words(part)`` (the project's text, drafts in: None, the words captured)."""
    from koctool.model import screen_render
    from koctool.model.screen_render import Sprite
    from PIL import Image
    lines, sprites = {}, []
    for part in screen.parts:
        if part.kind == 'font':
            if font is None or part.line is None:
                continue
            text = words(part) if words is not None else None
            if text is None:
                text = part.text
            width, height, centre, proportional = (tuple(part.line) + (0, 1))[:4]
            indices = font.buffer(text, width, height, centre_width=centre, proportional=bool(proportional),
                                  start=part.pen or (0, 0))
            import numpy as np                  # (the buffer's 4-bit indices through the font's CLUT — white at a
            clut = np.asarray(font.clut(), np.float32)  # ramp of alphas; the sprite's vertex colour shades it:
            clut[:, 3] = np.minimum(255.0, clut[:, 3] * 255.0 / 128.0)     # the shadow's black)
            pixels = np.rint(clut[indices]).astype(np.uint8)
            buffer = Image.fromarray(np.ascontiguousarray(pixels), 'RGBA')
            key = ('line', part.key, text)
            lines[key] = buffer
            sprites.append(Sprite(key, part.cell or (0, 0, buffer.width, buffer.height), part.screen, part.colours,
                                  part.blend, part.smooth, part.clip))
            continue
        sprite = part.sprite()
        if sprite is not None:
            sprites.append(sprite)
    return screen_render.render(sprites, lambda key: lines[key] if key in lines else texture(key), screen.size,
                                screen.background)


def parts_at(screen, x, y):
    """Every part of ``screen`` drawn under screen pixel (x, y), the topmost first (the text drawn last first, then
    what it is drawn on, down to the background) — not one the state shown leaves invisible (wholly transparent:
    CONFIGURATION's 道場 rows over its list) or outside its scissor."""
    def inside(part):
        x0, y0, x1, y1 = part.screen
        if not (min(x0, x1) <= x < max(x0, x1) and min(y0, y1) <= y < max(y0, y1)):
            return False
        if part.clip is not None:
            cx0, cy0, cx1, cy1 = part.clip
            if not (cx0 <= x < cx1 and cy0 <= y < cy1):
                return False
        return part.blend == 'opaque' or max(corner[3] for corner in part.colours) >= 8
    return [part for part in reversed(screen.parts) if inside(part)]


def part_at(screen, x, y):
    """The topmost part of ``screen`` under screen pixel (x, y) — lettering or a line the game writes before what it
    is drawn on — or None."""
    under = parts_at(screen, x, y)
    for part in reversed(screen.parts):     # (an arrow caught blinked out — still there for the player: pressed)
        x0, y0, x1, y1 = part.screen
        if (_small(part) and min(x0, x1) <= x < max(x0, x1) and min(y0, y1) <= y < max(y0, y1) and shown(part)
                and not any(p is part for p in under) and button_of(screen, part) is not None):
            return part
    if not under:
        return None
    texts = [part for part in under if part.kind in ('text', 'font')]

    def area(part):
        w, h = _size(part)
        return w * h
    if texts and area(texts[0]) <= area(under[0]):  # (a label under the bar drawn over it — not a small arrow
        return texts[0]                             # drawn over a large sheet of lettering)
    return under[0]


# ------------------------------------------------------------------ the entry a click chooses
_MOVE = r'(?:up|down|left|right|l1|r1)(?:x\d+)?'
_PRESS = r'(?:up|down|left|right|l1|r1|circle|cross|triangle|square|start|select)(?:x\d+)?'


_SYNONYMS = {'circle': 'confirm', 'cross': 'back', 'cursor': 'down'}


def _presses(name):
    """The presses a state's name says reach it from the page at rest, [(button, times)] — KOC II's explorer's
    'right x2, down x5' / 'right, down, confirm, left' —, or None for a name of another form."""
    import re
    if not name or ',' not in name and not re.fullmatch(r'(?:up|down|left|right|l1|r1|confirm|back|triangle|square|'
                                                         r'start|select)(?: x\d+)?', name):
        return [] if not name else None
    found = []
    for token in name.split(', '):
        match = re.fullmatch(r'(up|down|left|right|l1|r1|confirm|back|triangle|square|start|select)(?: x(\d+))?',
                             token.strip())
        if match is None:
            return None
        found.append((match.group(1), int(match.group(2) or 1)))
    return found


def _press_path(name):
    """(context, presses) of a state named by the presses that reach it from the page at rest (Red / Green 'downx2
    circle up'; KOC II 'cursor +3', 'confirm from cursor +3', 'right x2, down x5'): the context — the presses up to
    the last that is not a cursor move (a list opened over the page) — and how many presses. A state named otherwise
    (a page of the screen reached another way, folded into this one) is a context of its own, far."""
    import re
    if not name:
        return '', 0
    listed = _presses(name)
    if listed is not None:              # (KOC II's explorer: 'right x2, down x5')
        last = max((n for n, (button, _) in enumerate(listed) if button not in _CURSOR_KEYS), default=-1)
        return ', '.join(f'{b} x{t}' if t > 1 else b for b, t in listed[:last + 1]), sum(t for _, t in listed)
    found = re.fullmatch(r'(?:cursor|right|left) ([+-]?\d+)', name)
    if found:
        return '', abs(int(found.group(1)))
    found = re.fullmatch(r'(\w+) from (.+)', name)
    if found:
        inner = 0 if found.group(2) == 'rest' else _press_path(found.group(2))[1]
        return name, inner + 1
    tokens = name.split()
    first = next((n for n, token in enumerate(tokens) if re.fullmatch(_PRESS, token)), len(tokens))
    if first:                           # (a page of the screen reached another way, folded into this one — the same
        inner, count = _press_path(' '.join(tokens[first:]))     # list, its cursor elsewhere —, then presses)
        return (f"{' '.join(tokens[:first])} {inner}" if inner else ''), 50 + count
    if not all(re.fullmatch(_PRESS, token) for token in tokens):
        return name, 99
    context, count = [], 0
    for n, token in enumerate(tokens):
        times = re.search(r'x(\d+)$', token)
        count += int(times.group(1)) if times else 1
        if not re.fullmatch(_MOVE, token):
            context = tokens[:n + 1]
    return ' '.join(context), count


def _overlap(a, b):
    """(width, height) rectangles ``a`` and ``b`` share."""
    return (max(0.0, min(max(a[0], a[2]), max(b[0], b[2])) - max(min(a[0], a[2]), min(b[0], b[2]))),
            max(0.0, min(max(a[1], a[3]), max(b[1], b[3])) - max(min(a[1], a[3]), min(b[1], b[3]))))


def _size(part):
    return abs(part.screen[2] - part.screen[0]), abs(part.screen[3] - part.screen[1])


def _on_screen(part):
    """Whether ``part`` is drawn where it shows: inside its scissor and the screen (a row a list scrolled away is
    not, whether or not its sprite still has a scissor)."""
    y0, y1 = sorted((part.screen[1], part.screen[3]))
    x0, x1 = sorted((part.screen[0], part.screen[2]))
    faded = part.blend != 'opaque' and max(corner[3] for corner in part.colours) < 8     # (faded out)
    return shown(part) and not faded and y1 > 0 and y0 < 448 and x1 > 0 and x0 < 640


def _same_entry(entry, q):
    """Whether part ``q`` draws what ``entry`` draws, where it is (to 4 pixels): its words — lettering, a line the
    game writes (its shadow too) — or its picture."""
    if abs(q.screen[0] - entry.screen[0]) > 4 or abs(q.screen[1] - entry.screen[1]) > 4:
        return False
    if entry.kind in ('text', 'font'):
        return q.kind in ('text', 'font') and bool(entry.text) and q.text == entry.text
    return q.kind == entry.kind and q.texture == entry.texture and q.uv == entry.uv


def _look(parts):
    """How an entry is drawn: the colours of its sprites (a lit copy over the dim one, a line and its shadow), to
    steps of 16 (a frame caught one step into a fade draws it as before)."""
    return tuple(sorted({tuple(round(c / 16) for corner in p.colours for c in corner) for p in parts}))


def _bright(look):
    return sum(sum(colours[:3] if len(colours) >= 3 else colours) for colours in look)


def _entries(parts):
    """A state's list entries — its lettering and lines, the sprites drawing one word at one place grouped — as
    [(a part, its look)]."""
    groups = []
    for part in parts:
        if part.kind not in ('text', 'font') or not part.text or not _on_screen(part):
            continue
        for group in groups:
            if _same_entry(group[0], part):
                group.append(part)
                break
        else:
            groups.append([part])
    return [(group[0], _look(group)) for group in groups]


_PREPARED = {}


def _prepared(parts):
    """A state's entries and the pictures and colours it draws ((key, place, part) each), read once — a page's
    states are fixed once loaded."""
    found = _PREPARED.get(id(parts))
    if found is None or found[0] is not parts:
        entries = _entries(parts)
        found = _PREPARED[id(parts)] = (parts, entries, _drawn(parts), {p.text for p, _ in entries})
    return found[1], found[2]


_DRAWN = {}


def _drawn(parts):
    """The pictures and colours a state draws, ((key, place, part) each), read once (the lists' counts need only
    these: _list_counts)."""
    found = _DRAWN.get(id(parts))
    if found is None or found[0] is not parts:
        drawn = []
        for q in parts:
            if q.kind in ('picture', 'fill') and _on_screen(q):
                key = (q.kind, q.texture, q.uv and tuple(round(v) for v in q.uv), q.colours if q.kind == 'fill' else None)
                drawn.append((key, tuple(round(v / 2) for v in q.screen), q))
        found = _DRAWN[id(parts)] = (parts, drawn)
    return found[1]


_LISTS = {}


def _list_counts(page, context):
    """(how many of the states of ``page``'s list ``context`` — its states of that context, _press_path — draw each
    picture or colour at each place, how many states the list has), read once per page and list."""
    found = _LISTS.get(id(page))
    if found is None or found[0] is not page:
        groups = {}
        for name in state_names(page):
            groups.setdefault(_press_path(name)[0], []).append(name)
        found = _LISTS[id(page)] = (page, groups, {})
    _, groups, counted = found
    if context not in counted:
        counts, names = {}, groups.get(context, ())
        for name in names:
            for item in {(key, spot) for key, spot, _ in _drawn(state_parts(page, name))}:
                counts[item] = counts.get(item, 0) + 1
        counted[context] = counts, len(names)
    return counted[context]


def _words_in(parts):
    """The words a state draws (read once with its entries): a click on words looks only where they are drawn."""
    _prepared(parts)
    return _PREPARED[id(parts)][3]


def _lit_in(entry, parts, entries):
    """Whether ``entry`` is drawn apart from the others of its column in a state (``parts``, its ``entries``): no
    other drawn as it is (the game lights the chosen row, dims the rest) — with one other entry, brighter than it.
    None: not drawn there."""
    mine = [q for q in parts if _same_entry(entry, q) and _on_screen(q)]
    if not mine:
        return None
    look = _look(mine)
    x0, x1 = sorted((entry.screen[0], entry.screen[2]))
    centre, (_, height) = (x0 + x1) / 2, _size(entry)
    peers = []
    for part, other in entries:
        if _same_entry(entry, part):
            continue
        px0, px1 = sorted((part.screen[0], part.screen[2]))
        _, h = _size(part)
        if abs(part.screen[1] - entry.screen[1]) < height * 0.6 or not 0.5 * height <= h <= 2 * height:
            continue                    # (on its row, or not a row of its size)
        if abs(px0 - x0) <= 8 or abs((px0 + px1) / 2 - centre) <= 24:
            peers.append(other)
    if not peers:
        return False
    if len(peers) == 1:
        return look != peers[0] and _bright(look) > _bright(peers[0])
    return look not in peers


def _column(entry, entries):
    """The entries of ``entries`` in ``entry``'s column: left-aligned with it, or centred on its centre."""
    x0, x1 = sorted((entry.screen[0], entry.screen[2]))
    found = []
    for part, _ in entries:
        px0, px1 = sorted((part.screen[0], part.screen[2]))
        if abs(px0 - x0) <= 8 or abs((px0 + px1) / 2 - (x0 + x1) / 2) <= 24:
            found.append(part)
    return found


def _scroll(entry, reference, entries):
    """How far the list ``entry`` stands in has scrolled in a state (its ``entries``) from the state it was clicked
    in (``reference``, that state's entries): the vertical move most of the list's words drawn once in both make
    (KOC II's PROFILE scrolls once the cursor passes its fifth row)."""
    _, height = _size(entry)
    column = [p for p in _column(entry, reference) if 0.5 * height <= _size(p)[1] <= 2 * height]
    if len(column) < 2:
        return 0.0

    def once(found):
        places = {}
        for part in found:
            places.setdefault((part.text, round(part.screen[0] / 16)), []).append(part.screen[1])
        return {key: ys[0] for key, ys in places.items() if len(ys) == 1}
    before, now = once(column), once(part for part, _ in entries)   # (the column's words: where they went)
    moves = [round(now[key] - y) for key, y in before.items() if key in now]
    return float(max(set(moves), key=moves.count)) if moves else 0.0


_CURSOR_KEYS = ('up', 'down', 'left', 'right', 'l1', 'r1')


def cursor_pages(page, pages):
    """``page`` and the pages of its screen the game's cursor keys lead to from it — and on from those —, nearest
    first: one list the capture made a page of per place of its cursor (KOC II's SELECT WRESTLER, a page per
    wrestler: the profile beside the list changes whole)."""
    if page is None or not page.runtime:
        return [page] if page is not None else []
    base = page.key.rsplit('.', 1)[0]
    mine = {p.page_key: p for p in pages if p.runtime and p.page_key and p.key.rsplit('.', 1)[0] == base}
    names = sorted(mine, key=len, reverse=True)
    found, todo = [page], [page]
    while todo:
        here = todo.pop(0)
        for keys in (here.keys or {}).values():
            for button, target in keys.items():
                if button not in _CURSOR_KEYS or not isinstance(target, str) or '/' not in target:
                    continue
                screen_key, rest = target.split('/', 1)
                name = next((n for n in names if rest == n or rest.startswith(n + '/')), None)
                if screen_key == base and name is not None and mine[name] not in found:
                    found.append(mine[name])
                    todo.append(mine[name])
    return found


def cursor_place(page, entry, current='', pages=()):
    """Where the game's cursor is on ``entry`` — a part clicked on ``page``'s render (a runtime page: its states as
    the game's code reached them), in state ``current`` —: (the page, its state), or None (the user, 2026-10-26:
    "CLICKING ON THE 2ND OPTION WILL SELECT THAT OPTION, MAKE THE TEXT WHITE, LIKE HOW THE GAME SHOWS IS AND THE BOTTOM
    HELP TEXT UPDATES"; 2026-10-27: "I want screens to work exactly like the KOC2 Main Menu with the mouse clicks").
    The cursor shows as the game shows it: the entry set apart from the rest of its column and unlike itself
    elsewhere (lit, the others dimmed; Red / Green a lit copy over the dim one; a greyed-out entry lit its own way),
    or something drawn under it there that is elsewhere in most states (KOC II's highlight bar) — its list scrolled
    as the game scrolls it. The states searched: the page's, then those of the pages the cursor keys lead to
    (``pages``: the screens, cursor_pages). Of those that show it so, on the page itself, the one in the list
    ``current`` is in (the presses before its last cursor moves), then the page's own list, with the fewest presses;
    else the nearest page's. None when ``current`` already shows it (nothing to change), or nothing does."""
    if page is None or entry is None:
        return None
    width, height = _size(entry)
    if height < 4 or height > 64 or width > 560:
        return None                     # (not an entry: a panel, the background)
    near = cursor_pages(page, pages) if pages else [page]
    clicked_in = state_parts(page, current)
    if clicked_in is None:
        clicked_in = page.parts
    captured = next((q for q in clicked_in if q.key == entry.key and abs(q.screen[0] - entry.screen[0]) <= 4
                     and abs(q.screen[1] - entry.screen[1]) <= 4), None)
    if captured is not None and captured.kind == entry.kind:
        entry = captured                # (a line's words drafted: the words the game drew there)
    candidates = [(n, name, parts) for n, p in enumerate(near) for name, parts in p.states
                  if entry.kind not in ('text', 'font') or entry.text in _words_in(parts)]
    if len(candidates) < 2:             # (the states that draw its words: where its cursor can be)
        return None
    reference = _prepared(clicked_in)[0]
    covers, under, places, listed, fixtures = {}, {}, {}, {}, {}
    for n, name, parts in candidates:   # (where the entry stands in each state: its list scrolled or not)
        at = (n, name)
        listed[at], drawn = _prepared(parts)
        dy = _scroll(entry, reference, listed[at]) if entry.kind in ('text', 'font') else 0.0
        x0, y0, x1, y1 = entry.screen
        places[at] = replace(entry, screen=(x0, y0 + dy, x1, y1 + dy))
        found = []
        for key, spot, q in drawn:
            if _same_entry(places[at], q):
                continue
            w, h = _overlap(q.screen, places[at].screen)
            qw, qh = _size(q)
            if w >= 0.5 * min(width, qw) and h >= 0.6 * height and qh <= 3 * height:
                found.append((key, spot))
        for item in {(key, spot) for key, spot, _ in drawn}:
            fixtures[item] = fixtures.get(item, 0) + 1
        under[at] = set(found)
        for key in {key for key, _ in under[at]}:
            covers[key] = covers.get(key, 0) + 1
    for at in under:                    # (what is drawn there in nearly every state of its list — a list's row
        counts, total = _list_counts(near[at[0]], _press_path(at[1])[0])    # backgrounds, under an entry as its list
        if total < 4:                   # scrolls past — is not the cursor; counted over all the list's states: KOC II
            counts, total = fixtures, len(candidates)   # CONFIGURATION's bar stays on one row once the list scrolls,
        under[at] = {key for key, spot in under[at]     # where it is in every state that shows a lower row, in two of
                     if counts.get((key, spot), 0) < 0.95 * total}      # three of its rows' states)
    lit, looks = {}, {}
    for n, name, parts in candidates:
        at = (n, name)
        found = _lit_in(places[at], parts, listed[at])
        if found is not None:           # (drawn there)
            lit[at] = found
            looks[at] = _look([q for q in parts if _same_entry(places[at], q) and _on_screen(q)])
    if lit:                             # (lit: set apart AND not drawn as usual — as where it is not set apart; an
        plain = [looks[at] for at in lit if not lit[at]]         # entry always set apart, greyed out: as most)
        plain = plain or list(looks.values())
        usual = max(set(plain), key=plain.count)
        always = sum(lit.values()) > len(lit) / 2
        lit = {at: looks[at] != usual and (found or always) for at, found in lit.items()}
    barred = {at: any(covers[key] < 0.5 * len(candidates) for key in under[at]) for at in lit}
    context = _press_path(current)[0]

    def level(at):                      # (the list the click was made in, then any page's own list; a state behind
        here = _press_path(at[1])[0]    # a confirm or a back press is not a cursor move: a click never presses one)
        return 0 if at[0] == 0 and here == context else 1 if here == '' else 2
    strength = {at: 0 if lit[at] and barred[at] else 1 if barred[at] else 2
                for at in lit if (lit[at] or barred[at]) and level(at) < 2}
    if not strength:
        return None

    def tokens_of(name):
        return name.split(', ') if ',' in name else name.split()
    here_tokens = tokens_of(current)

    def shared(name):                   # (the presses it shares with the state shown: after → changed a value or
        tokens, count = tokens_of(name), 0  # the promotion, the state that keeps that change)
        for a, b in zip(tokens, here_tokens):
            if a != b:
                break
            count += 1
        return count

    def rank(at):                       # (a bar under it before a look alone — a list's edge rows drawn fading)
        return (level(at), strength[at], at[0], -shared(at[1]) if at[0] == 0 else 0, _press_path(at[1])[1],
                len(at[1]))
    best = min(strength, key=rank)
    if (0, current) in strength and rank((0, current))[:2] == rank(best)[:2]:
        return None                     # (shown so already: nothing to change)
    n, name = best
    return near[n], name


def cursor_state(page, entry, current=''):
    """The state of ``page`` in which the game's cursor is on ``entry`` (cursor_place on the page alone), or None."""
    found = cursor_place(page, entry, current)
    return found[1] if found else None


def value_path(name):
    """(the state of the cursor's place, the left / right presses after it) of a state named by the presses that
    reach it (Red / Green: 'downx3 rightx2' → ('downx3', 'rightx2')); a state named otherwise is its own place."""
    import re
    listed = _presses(name)
    if listed:                          # (KOC II's explorer: 'down x3, right x2' → ('down x3', 'right x2'))
        k = len(listed)
        while k and listed[k - 1][0] in ('left', 'right'):
            k -= 1
        text = [f'{b} x{t}' if t > 1 else b for b, t in listed]
        return ', '.join(text[:k]), ', '.join(text[k:])
    tokens = (name or '').split()
    k = len(tokens)
    while k and re.fullmatch(r'(?:left|right)(?:x\d+)?', tokens[k - 1]):
        k -= 1
    return ' '.join(tokens[:k]), ' '.join(tokens[k:])


def composed(page, state, kept):
    """``page`` in ``state`` with the values the arrows set on its other rows kept (``kept``: {the state of a row's
    place: the state with its value set}) — as the game keeps them while its cursor moves on (the user, 2026-10-27:
    "Arrows to work like arrows changing and updating what's on screen"). Each row's value is what its own state
    draws apart from its place at the default value; what moves with the cursor (the lit row, the arrows, the helper
    line: unlike between the two places) and what animates by itself stays as ``state`` draws it."""
    now = page.at(state)
    names = set(state_names(page))
    here = value_path(state)[0]
    if not kept or here not in names:
        return now
    parts = list(now.parts)
    where = {p.key: n for n, p in enumerate(parts)}
    cursor = {p.key: p for p in state_parts(page, here)}
    for place, valued in kept.items():
        if place == here or valued == state or place not in names or valued not in names:
            continue
        base = {p.key: p for p in state_parts(page, place)}
        value = {p.key: p for p in state_parts(page, valued)}
        for key, part in value.items():
            if base.get(key) == part or part.animated or cursor.get(key) != base.get(key):
                continue                # (as at its default, animating, or moving with the cursor)
            if key in where:
                parts[where[key]] = part
            else:
                where[key] = len(parts)
                parts.append(part)
        for key in set(base) - set(value):
            if key in where and cursor.get(key) == base.get(key):
                parts[where[key]] = None
    return replace(now, parts=tuple(p for p in parts if p is not None))


def _row_values(parts, label):
    """The words drawn on ``label``'s row to its right (its value: lettering or a line the game writes), as
    ``parts`` draw them."""
    lx0, lx1 = sorted((label.screen[0], label.screen[2]))
    middle, (_, height) = (label.screen[1] + label.screen[3]) / 2, _size(label)
    found = []
    for p in parts:
        if p.kind not in ('text', 'font') or not p.text or p is label or not _on_screen(p):
            continue
        px0 = min(p.screen[0], p.screen[2])
        if abs((p.screen[1] + p.screen[3]) / 2 - middle) <= height * 0.5 and lx1 - 4 <= px0 <= lx1 + 240 \
                and not _same_entry(label, p):
            found.append(p)
    return found


def _labels(parts):
    """A state's row labels: the lettering and lines with words, one each (a lit copy, a shadow left out)."""
    return [p for p, _ in _entries(parts) if 8 <= _size(p)[1] <= 40 and min(p.screen[0], p.screen[2]) < 400]


def changed_rows(before, after):
    """The rows whose value a press changed (``before`` / ``after``: the parts of the list before the press and as the
    game drew it after — the value chosen in a list, an arrow pressed —, its rows found by their labels, wherever the
    list has scrolled them): {label words: (the label as drawn after, the value's parts after)}."""
    found = {}
    previous = {(p.text, round(min(p.screen[0], p.screen[2]) / 8)): p for p in _labels(before)}
    for label in _labels(after):
        old = previous.get((label.text, round(min(label.screen[0], label.screen[2]) / 8)))
        if old is None:
            continue
        now_values = _row_values(after, label)
        old_values = _row_values(before, old)
        if not now_values:
            continue                    # (no words drawn there after: a line the capture has no words for yet)
        look = lambda values: sorted((p.kind, p.text, p.texture, p.uv) for p in values)  # noqa: E731
        if look(now_values) != look(old_values):
            found[label.text] = (label, now_values)
    return found


def with_rows(screen, rows):
    """``screen`` with the values set on its rows kept (``rows``: changed_rows' — the rules chosen, the values the
    arrows set — as the game keeps them while its cursor moves on): each row found by its label wherever the list
    has it, its value drawn there in the row's own look (lit, dimmed)."""
    if not rows:
        return screen
    parts = list(screen.parts)
    labels = _labels(parts)
    for words, (label, values) in rows.items():
        here = next((p for p in labels if p.text == words and abs(min(p.screen[0], p.screen[2])
                                                                   - min(label.screen[0], label.screen[2])) <= 8), None)
        if here is None:
            continue                    # (its row not drawn in this state)
        dy = here.screen[1] - label.screen[1]
        current = _row_values(parts, here)
        if [(p.kind, p.text, p.texture, p.uv) for p in current] == [(p.kind, p.text, p.texture, p.uv) for p in values]:
            continue
        def look(p):                    # (the row's own look: the current part of its kind and its role — a
            lit = sum(p.colours[0][:3]) > 0                         # line, its black shadow)
            same = [q for q in current if q.kind == p.kind and (sum(q.colours[0][:3]) > 0) == lit]
            return same[0].colours if same else p.colours
        at = min((n for n, p in enumerate(parts) if any(p is q for q in current)), default=len(parts))
        parts = [p for p in parts if not any(p is q for q in current)]
        moved = [replace(p, screen=(p.screen[0], p.screen[1] + dy, p.screen[2], p.screen[3] + dy),
                         colours=look(p)) for p in values]
        parts[at:at] = moved
    return replace(screen, parts=tuple(parts))


# ------------------------------------------------------------------ the button a click presses
LEGEND_WORDS = {'決定': 'confirm', 'OK': 'confirm', '戻る': 'back', 'BACK': 'back', 'MENU': 'back',
                'メニュー': 'triangle', 'CHANGE': 'triangle', 'ランダム': 'triangle',
                'カラー設定': 'square', 'COLOR': 'square', '技を見る': 'square'}
# (the button each legend word stands beside on the screens: KOC II's ○決定 ✕戻る △メニュー / ランダム □カラー設定 /
# 技を見る, Red / Green's OK, BACK, ⊗MENU — the league / tournament menu on ✕ —, △CHANGE, COLOR)
BUTTON_NAMES = {'up': '↑', 'down': '↓', 'left': '←', 'right': '→', 'l1': 'L1', 'r1': 'R1', 'confirm': '○',
                'back': '✕', 'triangle': '△', 'square': '□', 'start': 'START'}


def _small(part, most=32):
    w, h = _size(part)                  # (2 at least: a blinking arrow caught squeezed)
    return part.kind == 'picture' and 2 <= w <= most and 2 <= h <= most


def button_of(screen, part):
    """The button of the game's pad a click on ``part`` presses, as the screen draws it, or None (the user,
    2026-10-27: "Arrows to work like arrows changing and updating what's on screen"; "ALL to be functional on
    click"): an arrow — one of a pair of small pictures of one texture facing each other across a row (◀ ▶ around a
    promotion's name or a value: left / right) or a column (up / down), or one beside L1 / R1 (that button); a
    list's lone ▲ / ▼ (up above its entries, down below them; one fast against a heading's lettering is the
    heading's mark, no button); L1 / R1 lettering; the START plate; a button legend's word or the icon before it
    (○決定 …)."""
    if part is None:
        return None
    drawn = [p for p in screen.parts if _on_screen(p) and p is not part]
    words = [p for p in drawn if p.kind == 'text' and p.text]
    middle = (part.screen[1] + part.screen[3]) / 2
    if part.kind == 'text' and part.text:
        word = part.text.strip()
        if word in ('L1', 'R1', 'L2', 'R2'):
            return word.lower()
        if word.split(' / ')[0] == 'START':     # (KOC II's START ▶ SKIP plate: the Dojo master's words skipped)
            return 'start'
        if word in LEGEND_WORDS and _size(part)[1] <= 24:
            icon = any(_small(p, 24) and -2 <= part.screen[0] - p.screen[2] <= 8
                       and abs((p.screen[1] + p.screen[3]) / 2 - middle) <= 6 for p in drawn)
            return LEGEND_WORDS[word] if icon else None
        return None
    if not _small(part):
        return None
    for word in words:                  # (a legend's icon: the word after it; an arrow beside L1 / R1, the key's
        gap_after = word.screen[0] - part.screen[2]                     # plate under it)
        gap_before = part.screen[0] - word.screen[2]
        level = abs((word.screen[1] + word.screen[3]) / 2 - middle) <= 6
        text = word.text.strip()
        inside = _overlap(word.screen, part.screen)[0] >= 0.8 * _size(word)[0]
        if level and text in ('L1', 'R1') and (-2 <= gap_after <= 12 or -2 <= gap_before <= 12 or inside):
            return text.lower()
        if level and text in LEGEND_WORDS and -2 <= gap_after <= 8 and _small(part, 24):
            return LEGEND_WORDS[text]
    w, h = _size(part)
    for word in words:                  # (a heading's mark — INDEX▼ NAME▼, against a short heading —: no button; a
        if (abs((word.screen[1] + word.screen[3]) / 2 - middle) <= 6       # row's ◂ against its wide label is one)
                and -2 <= part.screen[0] - word.screen[2] <= 4 and _size(word)[0] <= 80):
            return None

    def legend_icon(p):                 # (an icon of the button legend — ○決定 —: no arrow's partner)
        pm = (p.screen[1] + p.screen[3]) / 2
        return any(q.text.strip() in LEGEND_WORDS and -2 <= q.screen[0] - p.screen[2] <= 8
                   and abs((q.screen[1] + q.screen[3]) / 2 - pm) <= 6 for q in words)

    def touching(a, b):                 # (a tile beside it: its size, sides within a pixel, overlapping along them)
        if any(abs(s - t) > 1.5 for s, t in zip(_size(a), _size(b))):
            return False
        ox, oy = _overlap(a.screen, b.screen)
        gx = max(min(a.screen[0], a.screen[2]) - max(b.screen[0], b.screen[2]),
                 min(b.screen[0], b.screen[2]) - max(a.screen[0], a.screen[2]))
        gy = max(min(a.screen[1], a.screen[3]) - max(b.screen[1], b.screen[3]),
                 min(b.screen[1], b.screen[3]) - max(a.screen[1], a.screen[3]))
        return (gx <= 1 and oy > 0) or (gy <= 1 and ox > 0)
    if any(p.texture == part.texture and p.kind == 'picture' and touching(part, p) for p in drawn):
        return None                     # (a tile of a strip or a grid — a frame's edge, glints —: no arrow)
    centre = ((part.screen[0] + part.screen[2]) / 2, middle)
    pairs = []
    blinking = [p for p in screen.parts if p is not part and shown(p) and not any(p is q for q in drawn)
                and _small(p)]          # (a partner caught blinked out is still its partner)
    for other in drawn + blinking:      # (its partner: the same texture, near its size, the other cell — facing it —,
        if not _small(other) or other.texture != part.texture or other.texture is None:      # across a row or a column)
            continue
        if other.uv == part.uv or legend_icon(other):   # (one cell twice — INDEX▼ SETTING▼, headings' marks —: no
            continue                                    # pair)
        ow, oh = _size(other)           # (one size of cell — a blinking arrow is caught squeezed on screen, its cell
        if part.uv and other.uv:        # the same —; without cells, up to three times its size)
            if any(abs(abs(a[2] - a[0]) - abs(b[2] - b[0])) > 1 or abs(abs(a[3] - a[1]) - abs(b[3] - b[1])) > 1
                   for a, b in ((part.uv, other.uv),)):
                continue
        elif max(ow, w) > 3 * min(ow, w) or max(oh, h) > 3 * min(oh, h):
            continue
        if any(p is not other and p.texture == other.texture and p.kind == 'picture' and touching(other, p)
               for p in drawn):
            continue
        cx, cy = (other.screen[0] + other.screen[2]) / 2, (other.screen[1] + other.screen[3]) / 2
        dx, dy = cx - centre[0], cy - centre[1]
        if abs(dy) <= 4 and abs(dx) > max(w, ow) + 8:
            pairs.append((abs(dx), 'right' if dx < 0 else 'left'))
        elif abs(dx) <= 4 and abs(dy) > max(h, oh) + 8:
            pairs.append((abs(dy), 'down' if dy < 0 else 'up'))
    if pairs:
        return min(pairs)[1]
    if any(-2 <= part.screen[0] - word.screen[2] <= 4 and abs((word.screen[1] + word.screen[3]) / 2 - middle) <= 6
           for word in words):
        return None                     # (a lone mark against a word: no button)
    x0, x1 = sorted((part.screen[0], part.screen[2]))
    column = [p for p in drawn if p.kind in ('text', 'font') and p.text and min(p.screen[1], p.screen[3]) < 368
              and min(max(p.screen[0], p.screen[2]), x1 + 120) > max(min(p.screen[0], p.screen[2]), x0 - 120)]
    # (the button legend's band at the foot — START 設定終了 ○決定 —: not a list's entries)
    above = any(p.screen[3] <= part.screen[1] + 2 and part.screen[1] - p.screen[3] < 64 for p in column)
    below = any(p.screen[1] >= part.screen[3] - 2 and p.screen[1] - part.screen[3] < 64 for p in column)
    if above and not below:
        return 'down'
    if below and not above:
        return 'up'
    return None


def resolve(target, here, pages):
    """Where a captured key's ``target`` leads from page ``here`` (pages: every screen of the game): (page, state) —
    a state of ``here`` ('' its rest), or '<screen>/<page>[/<state>]' another page —, or None (nothing captured
    there: a press not tried, a picture the capture could not place, the game leaving the menus)."""
    if not isinstance(target, str):
        return None
    if target == '' or target in state_names(here):
        return here, target
    if '/' not in target or target.startswith(('exit', 'error', 'not tried', '(')):
        return None
    screen_key, rest = target.split('/', 1)
    rest = rest.split(' (arrival', 1)[0]
    mine = [p for p in pages if p.runtime and p.key.rsplit('.', 1)[0] == screen_key]
    best = None
    for page in mine:                   # (the page whose name the target starts with, the longest)
        name = page.page_key
        if rest == name or rest.startswith(name + '/') or (name.startswith(rest.split('/', 1)[0] + ':')):
            if best is None or len(name) > len(best.page_key):
                best = page
    if best is None:
        return None
    head = best.page_key if rest.startswith(best.page_key) else rest.split('/', 1)[0]
    state = rest[len(head) + 1:] if len(rest) > len(head) else ''
    if state and state not in state_names(best):
        state = ''
    return best, state


def moved(part, uv=None, screen=None):
    """``part`` drawn from texture area ``uv`` to screen area ``screen`` (None: as it is)."""
    from dataclasses import replace
    return replace(part, uv=tuple(uv) if uv is not None else part.uv,
                   screen=tuple(screen) if screen is not None else part.screen)


def sprite_areas(data, part):
    """(texture area, screen area) a Red / Green layout (bytes) gives ``part``'s sprite: its vertices read back."""
    import struct
    _, offset, width, height = part.layout
    vertices = [struct.unpack_from('<7f', data, offset + 32 * k) for k in range(4)]
    xs, ys = [v[0] for v in vertices], [v[1] for v in vertices]
    uv = (round(vertices[0][4] * width, 2), round(vertices[0][5] * height, 2), round(vertices[3][4] * width, 2),
          round(vertices[3][5] * height, 2))
    screen = (round(320 + 10 * min(xs), 2), round(224 + 10 * min(ys), 2), round(320 + 10 * max(xs), 2),
              round(224 + 10 * max(ys), 2))
    return uv, screen


def patched_layout(data, part, uv, screen):
    """A Red / Green screen layout (bytes) with ``part``'s sprite drawing texture area ``uv`` (texels) to screen area
    ``screen`` (pixels: x = 320 + 10 × the vertex's x, y = 224 + 10 × its y): each vertex keeps its own corner — the
    one at the left stays at the left — its z, w, q and colour as they are."""
    import struct
    _, offset, width, height = part.layout
    out = bytearray(data)
    vertices = [struct.unpack_from('<7f', data, offset + 32 * k) for k in range(4)]
    xs, ys = [v[0] for v in vertices], [v[1] for v in vertices]
    u_first, v_first = vertices[0][4], vertices[0][5]
    u_last, v_last = vertices[3][4], vertices[3][5]
    x0, y0, x1, y1 = ((screen[0] - 320) / 10, (screen[1] - 224) / 10, (screen[2] - 320) / 10, (screen[3] - 224) / 10)
    for k, (x, y, z, w, u, v, q) in enumerate(vertices):
        nx = x0 if x <= min(xs) + 1e-6 else x1
        ny = y0 if y <= min(ys) + 1e-6 else y1
        nu = uv[0] / width if abs(u - u_first) <= abs(u - u_last) else uv[2] / width
        nv = uv[1] / height if abs(v - v_first) <= abs(v - v_last) else uv[3] / height
        struct.pack_into('<7f', out, offset + 32 * k, nx, ny, z, w, nu, nv, q)
    return bytes(out)


def stage(text, serial, pictures, sprites, edits, files, editor='Game Text'):
    """The screens' drafts staged over ``edits`` / ``files``: ``pictures`` ({(entry, box): picture}, a texture's area
    drawn anew: rebuilt into the texture's palette as the names' pictures are — referee_art.rebuild —, compressed
    again where the disc keeps it CMP1-compressed, every copy of it written alike) and ``sprites`` ({part: (uv,
    screen)}, a Red / Green layout sprite drawing another area: its layout's vertices). ``text``: the freshly opened
    project's archive (EditText)."""
    from dataclasses import replace as updated
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.archive.file_types import decoded_entry
    from koctool.model import referee_art
    from koctool.projects.project_replacements import ArchiveEdit
    if not pictures and not sprites:
        return edits, files
    changes = dict(edits[text.iso_key].replacements) if text.iso_key in edits else dict(text.replacements)

    def current(entry):
        return bytes(changes[entry].data) if entry in changes else bytes(text.read(entry + 1))

    def put(entry, data):
        item = prepare_replacement(text.document, entry, data, 'Match original', editor, text.game)
        if entry in changes:
            item = updated(changes[entry], data=item.data, uncomp_size=item.uncomp_size, comp_flag=item.comp_flag,
                           asset_data=item.asset_data, path=item.path)
        changes[entry] = item
    by_entry = {}
    for (entry, box), picture in pictures.items():
        by_entry.setdefault(entry, {})[tuple(box)] = picture
    from koctool.codecs import cmp1
    for entry, drawn in sorted(by_entry.items()):
        payload = current(entry)
        packed = payload[:4] == b'CMP1'
        plain = b''.join(m.data for m in cmp1.decode_members(payload)) if packed else payload
        try:
            original = bytes(decoded_entry(text.original_document, entry))
            if original[:4] == b'CMP1':
                original = b''.join(m.data for m in cmp1.decode_members(original))
        except Exception:
            original = None
        data = referee_art.rebuild(plain, original, sorted(drawn), drawn)
        if data == plain:
            continue
        for target in (entry, *copies(serial, entry)):
            disc = bytes(decoded_entry(text.original_document, target))
            if data == original:                # (the game's own picture again: the disc's own bytes)
                put(target, disc)
            else:
                put(target, cmp1.encode(data) if (packed and target == entry) or disc[:4] == b'CMP1' else data)
    for part, (uv, screen) in sprites.items():
        entry = part.layout[0]
        disc = bytes(decoded_entry(text.original_document, entry))
        data = patched_layout(current(entry), part, uv, screen)
        disc_uv, disc_screen = sprite_areas(disc, part)
        if all(abs(a - b) < 0.01 for a, b in zip((*uv, *screen), (*disc_uv, *disc_screen))):
            offset = part.layout[1]             # (where the disc has it: its own bytes, not the same numbers again)
            data = data[:offset] + disc[offset:offset + 128] + data[offset + 128:]
        put(entry, data)
    edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
    files[text.iso_key] = build_archive(text.document, changes, text.game)
    return edits, files
