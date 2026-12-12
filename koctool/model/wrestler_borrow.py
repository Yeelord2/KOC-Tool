"""Copy selected native KOC2 data into one existing normal-roster attire."""
import struct

from koctool.model.wrestler_records import II_BITS, MODERN, put_bits
from koctool.model.wrestler_additions import SIZE, split, is_created_slot


CATEGORIES = (
    ('names', 'Name / nickname'),
    ('profile', 'Profile'),
    ('appearance', 'Appearance'),
    ('skills', 'Skills'),
    ('parameters', 'Parameters'),
    ('moves', 'Moves / finisher name'),
    ('logic', 'COM logic'),
    ('sounds', 'Sounds'),
)


def prepare(records, source, target, categories):
    """Return a staged text plan. No roster flags, pointers, or game code change.

    Source data is the effective record shown by the editor, including native
    mode inheritance. Destination descriptors stay intact: affiliation and
    weight class belong to the wrestler, not to an individual attire.
    """
    if records.assets.profile != MODERN or target.appearance.file != 2000:
        raise ValueError('Select a KOC2 normal-roster attire as the destination.')
    categories = frozenset(categories)
    if not categories or categories - {key for key, _ in CATEGORIES}:
        raise ValueError('Choose the data to copy.')
    if source.key == target.key:
        raise ValueError('Choose another wrestler or a different source attire.')
    raw = records.text.read(2000)
    descriptors, payloads = split(raw)
    a = target.appearance
    descriptor = descriptors[a.roster]
    if is_created_slot(descriptor, payloads):
        raise ValueError('Choose a normal-roster wrestler, rather than a memory-card edit slot.')
    if not 1 <= a.costume <= descriptor[10]:
        raise ValueError('The destination attire no longer exists.')
    index = struct.unpack_from('<H', descriptor, a.costume * 2)[0]
    start = 16 + len(descriptors) * 64 + index * SIZE
    if (index >= len(payloads) or start != target.name_offset or
            struct.unpack_from('<H', raw, start)[0] != a.roster or raw[start + 2] & 3 != a.costume - 1):
        raise ValueError('The destination attire does not match its native descriptor.')
    references = sum(struct.unpack_from('<H', d, 2 + slot * 2)[0] == index
                     for d in descriptors for slot in range(d[10]))
    if references != 1:
        raise ValueError('This record is shared by multiple slots. Copy the wrestler to the roster first.')

    incoming = records.data(source)
    p, q = source.name_offset, target.name_offset
    out = bytearray(raw)
    if 'names' in categories:
        out[q + 4:q + 73] = incoming[p + 4:p + 73]
        out[q + 0x7A] = (out[q + 0x7A] & ~7) | (incoming[p + 0x7A] & 7)
    if 'profile' in categories:
        # Copy the native biography without converting/reformatting text.
        for bit, width in II_BITS.values():
            size = (bit + width + 7) // 8
            value = (int.from_bytes(incoming[p + 0x7A:p + 0x7A + size], 'little') >> bit) & ((1 << width) - 1)
            put_bits(out, q + 0x7A, bit, width, value)
    if 'appearance' in categories:
        # The parser's 0x70-byte appearance view overlaps the first TWO move
        # bytes. Stop at +0x116, and leave its four entrance sound IDs alone.
        for first, end in ((0xA8, 0x108), (0x110, 0x116)):
            out[q + first:q + end] = incoming[p + first:p + end]
    if 'moves' in categories:
        out[q + 73:q + 122] = incoming[p + 73:p + 122]

    values = records.details.read(source)
    selected = {}
    for f in records.details.fields(target):
        key = f.key
        copy = (
            'profile' in categories and key.startswith('profile.') and
            key not in ('profile.weight_class', 'profile.flip_name', 'profile.separator',
                        'profile.voice1', 'profile.voice2') or
            'skills' in categories and key.startswith('skill.') and key != 'skill.preset' or
            'parameters' in categories and key.startswith('parameter.') or
            'moves' in categories and key.startswith(('move.', 'move_modifier.', 'finisher.')) or
            'logic' in categories and key.startswith('logic.') or
            'sounds' in categories and key in ('crowd.chant', 'profile.voice1', 'profile.voice2',
                                             'entrance.21', 'entrance.22', 'entrance.23', 'entrance.24')
        )
        if copy:
            selected[key] = values[key]
    # Restore mode applies an already-valid native record atomically. Normal
    # per-field editing would clear child attacks after changing grapple setup.
    # skill.preset is a derived shortcut; copying it can overwrite explicit IDs.
    records.details.apply(target, out, selected, restore=True)
    if len(out) != len(raw):
        raise ValueError('Copying data unexpectedly changed the database size.')
    if out == raw:
        raise ValueError('The selected data already matches this attire.')
    return records.stage({2000: bytes(out)})
