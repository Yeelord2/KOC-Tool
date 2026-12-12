"""The parts a ring design is made of, for the Arenas page: each piece the game puts in the ring, the model
file it is drawn from, and the ring's texture pictures; by archive entry, as the game's own ring tables name
them (the same tables ``arena_preview`` builds the 3D ring from).

KOC II (EE 00103180 loads a ring's models into slots 1-10; 00103650 draws them): a ring has a block of ten
model entries from its base (table 003277C8), its textures in the two entries after them (table 00327838:
the first; the second holds the extra pads' picture), and a 20-byte layout record (00327C58) that says
where the corner pieces stand:
    base + 0        the mat and the apron
    base + 1, 2, 3  the corner pads: corner 1, corner 2, and corners 3 and 4 from the same file
    base + 4, 5     the turnbuckles: corners 1 and 3 from the first file, corners 2 and 4 from the second
                    (and the corner accessories, where a ring has them); base + 6 a special turnbuckle, for
                    the last two corners of the two rings that have one
    base + 7, 8, 9  extra corner pads (1, 2, and 3 with 4), textured from the ring's second texture
An entry of 32 bytes is an empty placeholder: the ring has no such piece.

So the game draws some pieces from one file: a model chosen for corner pad 3 is corner pad 4's too. The page
lists every piece (``Part``) and says which share a file (``Part.number``).

Every ring's texture is bound alike (512 x 256, 8-bit, the same GS addresses), and every ring model asks for
that one texture: a model of one ring can be drawn in another (``models``: the different files the game has
for a kind of piece: the 27 rings have 4 mats, 23 corner pads, 15 turnbuckle files and 6 extra pads).

Red and Green (tables ``LEGACY_TABLES``) build a ring from a bank of 18 models that several rings share (three
banks: Red's rings 0-3, 8, 10 / 4, 7 / 5, 6, 9, Green's alike) and 23 texture files of the ring's own, one
picture each, uploaded one after the other; the bank's binding table says where in them each model reads
(``arena_preview``). Bank slot 0 is the mat and apron (one 512 x 512 picture), 1-2 ringside layouts and 3-5
trophies (not in the ring), 6-9 the four corners' turnbuckles, 10-13 their pads (two pictures each), 14-17
their posts: every corner its own file. A model chosen for a piece is the bank's: every ring of the bank
changes with it; a picture is the ring's own.
"""
import struct
from dataclasses import dataclass, field

from koctool.model.edit_text_catalogue import executable_offset

KOC2, GREEN = 'SLPM_656.02', 'SLPM_652.06'
MODELS, TEXTURES, LAYOUT = 0x3277C8, 0x327838, 0x327C58
LEGACY_TABLES = {GREEN: (0x27DEA8, 0x27DF08), 'SLPM_651.76': (0x26A4E8, 0x26A540)}
RINGS = 27
EMPTY = bytes.fromhex('00000060')
KINDS = {'mat': 'Mat', 'apron': 'Apron', 'pad': 'Corner Pad', 'turnbuckle': 'Turnbuckles', 'extra': 'Extra Pad',
         'post': 'Corner Post'}
# the slots (entries from a ring's base) that hold models of a kind (the mat and the apron are one file)
KIND_SLOTS = {'mat': (0,), 'apron': (0,), 'pad': (1, 2, 3), 'turnbuckle': (4, 5, 6), 'extra': (7, 8, 9)}
LEGACY_SLOTS = {'mat': (0,), 'apron': (0,), 'turnbuckle': (6, 7, 8, 9), 'pad': (10, 11, 12, 13),
                'post': (14, 15, 16, 17)}
LEGACY_BINDING = {GREEN: 0x27D778, 'SLPM_651.76': 0x269DD8}


@dataclass
class Part:
    """A piece of the ring, as the page lists it."""
    key: str                    # 'mat', 'apron', 'pad1' ... 'pad4', 'turnbuckle1' ..., 'extra1' ..., 'post1' ...
    title: str
    kind: str                   # 'mat', 'apron', 'pad', 'turnbuckle', 'extra', 'post'
    number: int                 # the archive entry of its model, 1-based (file{number - 1:04X}.mdl)
    components: list = field(default_factory=list)     # the preview's component names that are this piece
    shared: tuple = ()          # the titles of the other pieces drawn from the same file
    textures: tuple = ()        # Red / Green: the texture entries (1-based) the piece is drawn from, its own
    rings: tuple = ()           # Red / Green: the rings whose bank the model is in (they change with it)

    @property
    def file(self):
        return f'file{self.number - 1:04X}.mdl'


@dataclass
class Picture:
    number: int                 # the texture's archive entry, 1-based
    index: int                  # the picture in it (0-based)
    image: object               # PIL image, as stored (PS2 alpha)
    size: tuple
    bits: int

    @property
    def file(self):
        return f'file{self.number - 1:04X}.tm2'


def _unpack(exe, fmt, address):
    return struct.unpack_from(fmt, exe, executable_offset(exe, address, struct.calcsize(fmt)))


def ring_files(assets, index):
    """(the first model entry: the mat's, the first texture entry) of ring ``index``, 1-based, in any of the
    three games."""
    if assets.profile == KOC2 and index >= RINGS:
        from koctool.model.arena_additions import entries
        base = entries(assets.executable)[index - RINGS].base
        return base + 1, base + 11
    models, textures = (MODELS, TEXTURES) if assets.profile == KOC2 else LEGACY_TABLES[assets.profile]
    exe = assets.executable
    return _unpack(exe, '<I', models + index * 4)[0] + 1, _unpack(exe, '<I', textures + index * 4)[0] + 1


def _empty(raw):
    return len(raw) == 32 and bytes(raw[:4]) == EMPTY


def legacy_bank(assets, index):
    """Red / Green: (the bank's first model entry, its model count, [the texture entries each model of the
    bank reads, in this ring]) of ring ``index``, entries 1-based; None for a ring without a whole bank (Red's
    rings 7-9 have one texture file)."""
    import math
    from koctool.model.textures import load_texture_data
    exe, text = assets.executable, assets.text
    base, texture = ring_files(assets, index)
    document = text.document
    count, pictures = document.entries[base - 1].flag1, document.entries[texture - 1].flag1
    if count < 18 or pictures < 2:
        return None
    starts, cursor = {}, 0                      # (each picture's place in the upload, in the GS's units)
    for number in range(texture, texture + pictures):
        for picture in load_texture_data(text.read(number), f'Texture {number - 1:04X}'):
            starts[cursor] = number
            _, _, w, h, psm = picture[3]['signature']
            cursor += math.ceil((w * h * (4 if psm == 20 else 8) // 8 + (64 if psm == 20 else 1024)) / 256)
    offsets, offset = [], 0
    for i in range(count + 1):
        offset += _unpack(exe, '<h', LEGACY_BINDING[assets.profile] + 4 * i)[0]
        offsets.append(offset)
    reads = []
    for i in range(count):
        start = offsets[i]
        end = next((v for v in offsets[i + 1:] if v > start), cursor)
        reads.append(tuple(sorted({number for position, number in starts.items() if start <= position < end})))
    return base, count, reads


def _legacy_parts(assets, index):
    from koctool.model.textures import load_texture_data
    found = legacy_bank(assets, index)
    if found is None:
        return [], []
    base, _, reads = found
    models, _ = LEGACY_TABLES[assets.profile]
    rings = tuple(ring for ring in range(11) if _unpack(assets.executable, '<I', models + ring * 4)[0] + 1 == base)
    parts, pictures = [], []
    order = [('mat', 'Mat', 'mat', 0), ('apron', 'Apron', 'apron', 0)]
    for kind, title in (('pad', 'Corner Pad'), ('turnbuckle', 'Turnbuckle'), ('post', 'Corner Post')):
        order += [(f'{kind}{n + 1}', f'{title} {n + 1}', kind, slot) for n, slot in enumerate(LEGACY_SLOTS[kind])]
    for key, title, kind, slot in order:
        parts.append(Part(key, title, kind, base + slot, [f'Ring component {slot:04X}'], (), reads[slot], rings))
        for number in reads[slot]:
            if any(p.number == number for p in pictures):
                continue
            try:
                loaded = load_texture_data(assets.text.read(number), f'Texture {number - 1:04X}')
            except Exception:
                continue
            for n, picture in enumerate(loaded):
                _, _, width, height, psm = picture[3]['signature']
                pictures.append(Picture(number, n, picture[1], (width, height), 4 if psm == 20 else 8))
    for part in parts:
        part.shared = tuple(other.title for other in parts if other is not part and other.number == part.number)
    return parts, pictures


def ring_parts(assets, index):
    """([Part] in the order the game puts them in the ring, [Picture] of its texture(s)) of ring ``index``.
    Red / Green: the bank's pieces with their own texture files (``Part.textures``), and those pictures."""
    if assets.profile != KOC2:
        return _legacy_parts(assets, index)
    from koctool.model import ring_corners
    from koctool.model.textures import load_texture_data
    exe, text = assets.executable, assets.text
    base, texture = ring_files(assets, index)
    from koctool.model.arena_additions import layout_id
    index = layout_id(exe, index)
    posts, pads, count, special, _floor, _, extras, extra_pads = _unpack(exe, '<2I4B2I', LAYOUT + index * 20)
    parts = {}

    def add(key, title, kind, slot, component):
        if _empty(text.read(base + slot)):
            return
        if key not in parts:
            parts[key] = Part(key, title, kind, base + slot)
        parts[key].components.append(component)
    add('mat', 'Mat', 'mat', 0, 'Mat and apron')
    add('apron', 'Apron', 'apron', 0, 'Mat and apron')
    # (the slots the game's corner routines give, ring_corners: any corner piece from its slot of the second
    # texture, 8-10, when the ring's byte says so)
    for corner in range(4):
        add(f'pad{corner + 1}', f'Corner Pad {corner + 1}', 'pad', ring_corners.slot_of(exe, index, f'pad{corner + 1}') - 1,
            f'Corner {corner + 1} pad')
    for i in range(4 * count):
        corner = i // count
        slot = ring_corners.slot_of(exe, index, f'turnbuckle{corner + 1}') - 1
        add(f'turnbuckle{corner + 1}', f'Turnbuckles {corner + 1}', 'turnbuckle', slot,
            f'Corner {corner + 1} turnbuckle {i % count + 1}')
    second = any(part.number - base >= 7 for part in parts.values())     # (slots 8-10: the second texture)
    if extras:                                  # (drawn from the turnbuckles' files: theirs to choose)
        for i in range(4):
            key = f'turnbuckle{i + 1}'
            if key in parts and parts[key].number == base + 4 + i % 2:
                parts[key].components.append(f'Corner accessory {i + 1}')
    if extra_pads:
        for i in range(4):
            add(f'extra{i + 1}', f'Extra Pad {i + 1}', 'extra', 7 + min(i, 2), f'Corner extra pad {i + 1}')
            second = second or f'extra{i + 1}' in parts
    found = list(parts.values())
    for part in found:
        part.shared = tuple(other.title for other in found if other is not part and other.number == part.number)
    pictures = []
    for number in (texture, texture + 1) if second else (texture,):
        try:
            loaded = load_texture_data(text.read(number), f'Texture {number - 1:04X}')
        except Exception:
            continue
        for n, picture in enumerate(loaded):
            _, _, width, height, psm = picture[3]['signature']
            pictures.append(Picture(number, n, picture[1], (width, height), 4 if psm == 20 else 8))
    return found, pictures


def models(assets, kind, names=None, english=None, slot=None):
    """[(archive entry (1-based) of one copy, label, hover text)] of the different model files the game has
    for a ``kind`` of piece ('mat', 'pad', 'turnbuckle', 'extra'), each once (many rings hold the same file),
    in the order of the first ring that has it. ``names``: the rings' names for the labels (the game's own);
    ``english``: their English, for the hover text. The files are
    read as the disc has them: a model the project changed is still offered as it was. Red / Green: the
    files of that kind in the three banks; ``slot``: of that bank slot alone (a corner's own: the user,
    2026-10-18, "Corner Pad 1 to have only the Corner Pad 1 options")."""
    from koctool.archive.file_types import decoded_entry
    document = assets.text.original_document
    if assets.profile == KOC2:
        slots, count = KIND_SLOTS.get(kind, ()), RINGS     # (KOC II's posts are the mat model's)
        titles = {0: 'Mat and Apron', 1: 'Corner Pad 1', 2: 'Corner Pad 2', 3: 'Corner Pads 3, 4', 4: 'Turnbuckles 1, 3',
                  5: 'Turnbuckles 2, 4', 6: 'Special Turnbuckles', 7: 'Extra Pad 1', 8: 'Extra Pad 2', 9: 'Extra Pads 3, 4'}
    else:
        slots, count = LEGACY_SLOTS.get(kind, ()), 11
        if slot is not None and slot in slots:
            slots = (slot,)
        titles = {0: 'Mat and Apron'}
        for name, title in (('pad', 'Corner Pad'), ('turnbuckle', 'Turnbuckle'), ('post', 'Corner Post')):
            titles.update({slot: f'{title} {n + 1}' for n, slot in enumerate(LEGACY_SLOTS[name])})
    found = {}                                  # the file's bytes -> [its entry, the first ring, its slot, rings]
    for ring in range(count):
        base, _ = ring_files(assets, ring)
        if assets.profile != KOC2 and document.entries[base - 1].flag1 < 18:
            continue
        for slot in slots:
            try:
                raw = bytes(decoded_entry(document, base + slot - 1))
            except Exception:
                continue
            if _empty(raw):
                continue
            entry = found.setdefault(raw, [base + slot, ring, slot, []])
            if ring not in entry[3]:
                entry[3].append(ring)

    def named(ring):
        return names[ring] if names and ring < len(names) else f'Ring {ring:04X}'

    def told(ring):                             # (the game's name, its English on the hover)
        other = english[ring] if english and ring < len(english) else None
        return named(ring) + (f' ({other})' if other and other != named(ring) else '')
    options = []
    for number, ring, slot, rings in found.values():
        options.append((number, f'{named(ring)}  ·  {titles[slot]}',
                        f'file{number - 1:04X}.mdl, the {titles[slot].lower()} of ' + ', '.join(told(r) for r in rings)))
    return options
