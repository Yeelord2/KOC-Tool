"""The ring designs and venues of a project, for the Arenas page: their names, their availability (drafts
rebased on the live project before saving) and what the 3D preview needs.

A bank is 1 (ring designs) or 0 (venues), as in ``arena_availability``. An availability value is the game's
own flag: KOC II 0 always available, 1 the game's unlock, 2 hidden; Red / Green 0 available, FFFF hidden,
anything else the game's own condition.
"""
from types import SimpleNamespace
from dataclasses import replace
from koctool.model import arena_additions

from koctool.model import arena_availability, legacy_arena_availability
from koctool.model.edit_mode_assets import EditModeAssets

RINGS, VENUES = 1, 0
BANKS = (RINGS, VENUES)
TITLES = {RINGS: 'Ring Designs', VENUES: 'Venues'}


class ArenaRecords:
    @classmethod
    def open(cls, path, edits, files, *, progress=None):
        assets = EditModeAssets.open(path, edits, files, include_presets=False, progress=progress)
        records = cls(assets)
        # The project the records were read from (the 3D preview and the settings screens' art read it too).
        records.iso, records.edits, records.files = path, edits, files
        return records

    def __init__(self, assets):
        self.assets = self.source = assets
        self.text, self.profile = assets.text, assets.profile
        self.modern = assets.profile == 'SLPM_656.02'
        self.iso = self.edits = self.files = None
        self.bank = RINGS               # the bank the page shows (``names`` and ``art`` follow it)
        self.arts = {}                  # bank -> referee_art.Art of its pictures (set by the page's loader)
        shim = SimpleNamespace(modern=self.modern, green=assets.profile == 'SLPM_652.06', assets=assets)
        self.rows = {bank: arena_availability.rows(shim, bank) for bank in BANKS}
        if self.modern:
            last = self.rows[RINGS][-1]
            for i, ring in enumerate(arena_additions.entries(assets.executable), arena_additions.STOCK):
                self.rows[RINGS] += (replace(last, id=i, name=ring.name, ref=replace(last.ref, index=i)),)
        self.english = {bank: tuple(row.name for row in self.rows[bank]) for bank in BANKS}
        self.titles = dict(self.english)            # the names shown: the game's own where it has them as text
        # The pictures of an arena in its bank's art: a ring's own; KOC II's venues stand for one to three of
        # the game's twelve venue choices (Spike Dome and Nippon Butokan as the promotions dress them), each
        # with its own name line and menu picture.
        self.pictures = {bank: tuple((i,) for i in range(self.count(bank))) for bank in BANKS}
        self.picture_names = {}                     # bank -> the game's names of its art's entries, as text
        if not self.modern:                         # (Red / Green: the words their ring name pictures say)
            from koctool.model.arena_art import LEGACY_RING_WORDS, LEGACY_RINGS
            spec = LEGACY_RINGS.get(assets.profile)
            if spec is not None:
                words = LEGACY_RING_WORDS[:len(spec[3])]
                self.picture_names[RINGS] = words
                # The rings are named as the game's name pictures name them, the English on the hover (the user,
                # 2026-10-18: "Arena names for KOC GREEN and RED to be pulled from the arena name textures");
                # a ring the screen shows no name for (Red's UFO - Legend) keeps the English.
                self.titles[RINGS] = tuple(words[n] if n < len(words) else name
                                           for n, name in enumerate(self.english[RINGS]))
        if self.modern:
            from koctool.model.arena_art import shown_ring_names, venue_names
            from koctool.model.match_rules_native import VENUE_OPTIONS
            own = shown_ring_names(assets.executable)       # (as the screens name them: four differ from the words)
            if own is not None:
                self.titles[RINGS] = self.picture_names[RINGS] = own
            self.pictures[VENUES] = tuple(tuple(slots) for slots in VENUE_OPTIONS)
            own = venue_names(assets.executable)
            if own is not None:
                # (as the name pictures write them: their brackets are narrow, the rule files' words have
                # them wide)
                own = tuple(name.replace('（', '(').replace('）', ')') for name in own)
                self.picture_names[VENUES] = own
                # (a venue's plain name is its last choice's: the dressed ones come first)
                self.titles[VENUES] = tuple(own[slots[-1]] for slots in VENUE_OPTIONS)
        self.native = {bank: tuple(self._native(assets.executable, bank, i) for i in range(self.count(bank)))
                       for bank in BANKS}
        self.saved_flags = {bank: tuple(self._read(assets.executable, bank, i) for i in range(self.count(bank)))
                            for bank in BANKS}
        self.flags = {bank: list(values) for bank, values in self.saved_flags.items()}
        self.history = []
        # KOC II: each ring's corner byte (ring_corners: which corner pieces have files of their own)
        if self.modern:                         # (an executable with the first layout of the byte read as this one's)
            from koctool.model import ring_corners
            exe = ring_corners.normalized(assets.executable)
            self.saved_corners = tuple(ring_corners.corners(exe, ring) for ring in range(self.count(RINGS)))
        else:
            self.saved_corners = ()
        self.corners = list(self.saved_corners)

    # ------------------------------------------------------------- the bank shown
    @property
    def names(self):
        return self.titles[self.bank]

    @property
    def art(self):
        return self.arts.get(self.bank)

    def count(self, bank):
        return len(self.rows[bank])

    def reserved(self, bank, index):
        """A ring the disc has no textures for (three of Red's)."""
        return bool(self.rows[bank][index].reserved)

    # --------------------------------------------------------------- availability
    def _native(self, exe, bank, index):
        if self.modern and bank == RINGS and index >= arena_additions.STOCK:
            return 0
        if self.modern:
            return arena_availability.native_flags(exe)[index + (9 if bank else 0)]
        return legacy_arena_availability.native_flag(self.profile, bank, index)

    def _read(self, exe, bank, index):
        if self.modern and bank == RINGS and index >= arena_additions.STOCK:
            return arena_additions.entries(exe)[index - arena_additions.STOCK].flag
        if self.modern:
            value = arena_availability.overrides(exe)[index + (9 if bank else 0)]
            return self._native(exe, bank, index) if value == 255 else value
        return legacy_arena_availability.read(exe, self.profile, bank, index)

    def flag(self, bank, index):
        return self.flags[bank][index]

    def state(self, bank, index, flag=None):
        """1 available, -1 the game's own condition, 0 hidden."""
        return arena_availability.state(self.flag(bank, index) if flag is None else flag, self.modern)

    def codes(self, bank, index):
        """{state: flag value} this choice's availability can be set to."""
        if self.modern and bank == RINGS and index >= arena_additions.STOCK:
            return {1: 0, 0: 2}
        native = self.native[bank][index]
        codes = {1: 0}
        if self.modern:
            codes[-1], codes[0] = 1, (native if self.state(bank, index, native) == 0 else 2)
        else:
            codes[0] = 0xFFFF
            if native not in (0, 0xFFFF):
                codes[-1] = native
            if self.reserved(bank, index):
                del codes[1]                    # no textures: it cannot be made available
        return codes

    def availability(self, bank, index, value):
        if value not in self.codes(bank, index).values() and value != self.native[bank][index]:
            raise ValueError('Choose an availability setting.')
        if self.flags[bank][index] != value:
            self.remember()
            self.flags[bank][index] = value

    # --------------------------------------------------------------------- drafts
    @property
    def dirty(self):
        return any(tuple(self.flags[bank]) != self.saved_flags[bank] for bank in BANKS) or \
            tuple(self.corners) != self.saved_corners

    def executable(self):
        """The project's executable with the drafted corner bytes (and the tool's corner routines while a ring
        uses them): what the preview and the pieces' list read."""
        from koctool.model import ring_corners
        exe = self.assets.executable
        key = (id(exe), tuple(self.corners))
        cached = getattr(self, '_executable_cache', None)
        if cached is not None and cached[0] == key and cached[1] is exe:
            return cached[2]
        changed = {ring: value for ring, value in enumerate(self.corners) if value != self.saved_corners[ring]}
        out = ring_corners.write(exe, self.assets.original_executable, changed) if changed else ring_corners.normalized(exe)
        self._executable_cache = (key, exe, out)
        return out

    def remember(self):
        self.history.append({bank: list(values) for bank, values in self.flags.items()})
        self.history = self.history[-30:]

    def undo(self):
        if self.history:
            self.flags = self.history.pop()

    def reset(self):
        self.flags = {bank: list(values) for bank, values in self.saved_flags.items()}
        self.corners = list(self.saved_corners)
        self.history.clear()

    def stage(self, current):
        """(archive edits, replaced files) that store this draft's availability over ``current`` (the project
        as it is now, freshly read)."""
        from koctool.projects.file_replacement import FileReplacement
        exe = current.assets.executable
        for bank in BANKS:
            for index, (old, new) in enumerate(zip(self.saved_flags[bank], self.flags[bank])):
                if old == new:
                    continue
                now = current._read(exe, bank, index)
                if now not in (old, new):
                    raise ValueError(f'{self.english[bank][index]}’s availability changed in another editor. '
                                     'Reload Arenas.')
                exe = self._write(exe, bank, index, new)
        changed = {}
        from koctool.model import ring_corners
        exe = ring_corners.normalized(exe) if self.modern else exe
        for ring, (old, new) in enumerate(zip(self.saved_corners, self.corners)):
            if old == new:
                continue
            if ring_corners.corners(exe, ring) not in (old, new):
                raise ValueError(f'{self.english[RINGS][ring]}’s corner pieces changed in another editor. Reload Arenas.')
            changed[ring] = new
        if changed:
            exe = ring_corners.write(exe, current.assets.original_executable, changed)
        files = {}
        if exe != current.assets.executable:
            files[current.assets.executable_key] = FileReplacement(exe)
        return {}, files

    def _write(self, exe, bank, index, value):
        if self.modern and bank == RINGS and index >= arena_additions.STOCK:
            rings = list(arena_additions.entries(exe))
            i = index - arena_additions.STOCK
            rings[i] = replace(rings[i], flag=value)
            return arena_additions.configure(exe, rings)
        if not self.modern:
            return legacy_arena_availability.write(exe, self.profile, bank, index, value)
        position = index + (9 if bank else 0)
        values = bytearray(arena_availability.overrides(exe))
        values[position] = 255 if value == arena_availability.native_flags(exe)[position] else value
        return arena_availability.store_overrides(exe, values)
