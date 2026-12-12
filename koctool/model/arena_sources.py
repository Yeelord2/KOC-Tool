"""What a King of Colosseum disc offers the Arenas page to bring from: the settings screens' names and menu
pictures of its rings and venues, and its rings themselves (their mat and apron, ``arena_picture``). Read
from another game's disc, or from the disc of the project itself.
"""
from types import SimpleNamespace

from koctool.model import arena_art, arena_picture
from koctool.model.arena_records import RINGS, VENUES

KOC2 = 'SLPM_656.02'
THUMB = (126, 126)              # a ring's picture in the ring chooser (a menu picture made of its look)
SMALL = 128                     # the mat's side drawn for it


class ArenaSource:
    """A disc's arenas. ``art``: {bank: ``referee_art.Art`` of its names ('name') and menu pictures
    ('portrait')}; ``words``: {bank: the names as text, per name entry}; ``rings``: [(ring, title)] of the
    rings it has a mat for."""

    def __init__(self, profile, assets, art, words, rings, ring_names=(), english=()):
        self.profile, self.assets, self.art, self.words, self.rings = profile, assets, art, words, rings
        self.ring_names = tuple(ring_names)     # Red / Green: every ring's name, the ones the disc cannot show too
        self.english = tuple(english)           # every ring's English name (for the hover text)
        self._looks, self.thumbs = {}, {}

    def english_of(self, kind, bank, entry):
        """The English of what an entry of ``entries`` (or a ring of ``rings``: ``kind`` 'texture') is the
        name or picture of: the ring (or the rings) the disc's screen shows it for; None when unknown."""
        if bank != RINGS or not self.english:
            return None
        rings = [entry]
        spec = arena_art.LEGACY_RINGS.get(self.profile) if self.legacy else None
        art = self.art.get(bank)
        if spec is not None and kind in ('portrait', 'name') and art is not None:
            crops = art.portraits if kind == 'portrait' else art.names
            if not 0 <= entry < len(crops):
                return None
            box = (crops[entry].entry, tuple(crops[entry].box))
            shown = ([(spec[1], tuple(cell)) for cell in spec[3]] if kind == 'portrait'
                     else [(sheet, tuple(line)) for sheet, line in spec[4]])
            rings = [ring for ring, place in enumerate(shown) if place == box]
        names = [self.english[ring] for ring in rings if 0 <= ring < len(self.english)]
        return ', '.join(names) or None

    @property
    def legacy(self):
        return self.profile != KOC2

    def entries(self, kind, bank):
        """[(entry, label, picture or None)] of the disc's names ('name') or menu pictures ('portrait') of a
        bank, as the disc has them. A Red / Green menu picture is labelled with the ring its settings screen
        shows it for (``arena_art.LEGACY_RINGS``; the user, 2026-10-18: the names "instead of ID's or Picture
        1"), a cell no ring shows as unused."""
        art = self.art.get(bank)
        if art is None:
            return []
        crops = art.names if kind == 'name' else art.portraits
        words = self.words.get(bank) or ()
        shown = {}
        spec = arena_art.LEGACY_RINGS.get(self.profile) if self.legacy and bank == RINGS else None
        if spec is not None:
            for ring, box in enumerate(spec[3]):
                if ring < len(self.ring_names):
                    shown.setdefault(tuple(box), self.ring_names[ring])
        found, unused = [], 0
        for n in range(len(crops)):
            if kind == 'name' or not self.legacy:
                label = words[n] if n < len(words) else f'{n:04X}'
            else:
                label = shown.get(tuple(crops[n].box))
                if label is None:
                    unused += 1
                    label = f'Unused {unused}'
            found.append((n, label, art.picture(kind, n, original=True)))
        return found

    def _parts(self, ring):
        cache = self.__dict__.setdefault('_ring_parts', {})
        if ring not in cache:
            from koctool.model.arena_parts import ring_parts
            try:
                cache[ring] = ring_parts(self.assets, ring)
            except Exception:
                cache[ring] = ([], [])
        return cache[ring]

    def piece(self, ring, key):
        """(the ring's piece ``key`` (arena_parts.Part) or None, [(texture entry, picture: PIL RGBA)] it is
        drawn from: Red / Green its own files, KOC II the ring's texture it reads (the ring's or its second))."""
        from koctool.model.arena_parts import ring_files
        from koctool.model.arena_picture import texture_array
        from PIL import Image
        parts, _ = self._parts(ring)
        part = next((p for p in parts if p.key == key), None)
        if part is None:
            return None, []
        text = self.assets.text
        if self.legacy:
            numbers = list(part.textures)
        else:
            base, texture = ring_files(self.assets, ring)
            numbers = [texture + 1 if part.number - base >= 7 else texture]
        import numpy as np
        pictures = self.__dict__.setdefault('_texture_pictures', {})     # (a texture read once: every corner's)
        found = []
        for number in numbers:
            if number not in pictures:
                try:
                    # (texture_array gives float levels: made bytes first, or the picture is their raw bytes as
                    # colours, a purple noise: the user, 2026-10-18, "Why don't these textures appear?")
                    pixels = np.clip(np.rint(texture_array(bytes(text.read(number)))), 0, 255).astype(np.uint8)
                    pictures[number] = Image.fromarray(pixels, 'RGBA')
                except Exception:
                    pictures[number] = None
            if pictures[number] is not None:
                found.append((number, pictures[number]))
        return part, found

    def piece_picture(self, ring, key):
        """A ring's piece ``key`` as a picture (PIL RGBA) to bring into another ring's: Red / Green its own files
        side by side; KOC II the box of the texture its faces take. None where the ring has no such piece."""
        cache = self.__dict__.setdefault('_piece_pictures', {})
        if (ring, key) not in cache:
            import numpy as np
            from koctool.model import arena_textures
            part, textures = self.piece(ring, key)
            picture = None
            if part is not None and textures:
                try:
                    if self.legacy:
                        picture = arena_textures.pictures_side_by_side([image for _, image in textures])
                    else:
                        picture = arena_textures.piece_picture(np.asarray(textures[0][1]),
                                                               bytes(self.assets.text.read(part.number)))
                except Exception:
                    picture = None
            cache[ring, key] = picture
        return cache[ring, key]

    def pieces_read(self, key):
        """Whether every ring's picture of the piece ``key`` has been read (``piece_picture``)."""
        cache = self.__dict__.get('_piece_pictures', {})
        return all((ring, key) in cache for ring, _ in self.rings)

    def read_pieces(self, key):
        """Every ring's picture of the piece ``key`` read (off the UI thread: KOC II's take a while)."""
        for ring, _ in self.rings:
            self.piece_picture(ring, key)

    def files(self, ring):
        """(the ring's mat model, its texture) as the disc has them (bytes)."""
        from koctool.model.arena_parts import ring_files
        base, texture = ring_files(self.assets, ring)
        return bytes(self.assets.text.read(base)), bytes(self.assets.text.read(texture))

    def look(self, ring, size=arena_picture.SIZE):
        """The ring's mat from above and its apron from the front (``arena_picture.Look``)."""
        key = (ring, size)
        if key not in self._looks:
            self._looks[key] = arena_picture.look(*self.files(ring), size)
        return self._looks[key]

    def thumb(self, ring):
        """A small picture of the ring (PIL), or None for one that cannot be drawn."""
        if ring not in self.thumbs:
            try:
                self.thumbs[ring] = arena_picture.menu_picture(self.look(ring, SMALL), THUMB)
            except Exception:
                self.thumbs[ring] = None
        return self.thumbs[ring]


def source(assets, ring_titles=None):
    """The ``ArenaSource`` of opened assets (``text``, ``executable``, ``profile``). Names and menu pictures
    are the disc's own; a ring's mat is read as the assets have it (a project's applied edits show)."""
    profile, text = assets.profile, assets.text
    art, words = {}, {}
    for bank in (RINGS, VENUES):
        try:
            found = arena_art.read_source_art(text, profile, bank == VENUES)
        except Exception:
            found = None
        if found is not None:
            art[bank], words[bank] = found
    from koctool.model import arena_availability
    if profile == KOC2:
        names = arena_art.shown_ring_names(assets.executable)
        venues = arena_art.venue_names(assets.executable)
        words[RINGS] = names
        words[VENUES] = tuple(n.replace('（', '(').replace('）', ')') for n in venues) if venues else None
        titles = ring_titles or names or tuple(f'Ring {n:04X}' for n in range(arena_art.RINGS))
        rings = list(enumerate(titles))
        english = arena_availability.RINGS + tuple(titles[len(arena_availability.RINGS):])
        return ArenaSource(profile, assets, art, words, rings, english=english)
    shim = SimpleNamespace(modern=False, green=profile == arena_art.GREEN, assets=assets)
    rows = arena_availability.rows(shim, RINGS)
    # (the rings as the game's name pictures name them; one the screen shows no name for keeps the English)
    spec = arena_art.LEGACY_RINGS.get(profile)
    said = arena_art.LEGACY_RING_WORDS[:len(spec[3])] if spec is not None else ()
    shown = tuple(said[row.id] if row.id < len(said) else row.name for row in rows)
    rings = [(row.id, shown[n]) for n, row in enumerate(rows) if not row.reserved]
    return ArenaSource(profile, assets, art, words, rings, shown, tuple(row.name for row in rows))


def read_disc(path):
    """(serial, ``ArenaSource``) of the KOC disc at ``path``, with the small pictures of its rings drawn."""
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import EditText
    with IsoImage(path) as iso:
        serial = iso.serial
        text = EditText.open(iso, {}, {})
        executable = iso.read_entry(next(e for e in iso.entries if e.name == serial))
        found = source(SimpleNamespace(text=text, executable=executable, profile=serial))
        for ring, _ in found.rings:             # (while the disc is open)
            found.thumb(ring)
        found.rings = [(ring, title) for ring, title in found.rings if found.thumbs.get(ring) is not None]
    return serial, found
