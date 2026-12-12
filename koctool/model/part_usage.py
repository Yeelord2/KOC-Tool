"""Find the attires assigned to an Edit Mode catalogue entry."""
from collections import defaultdict

from koctool.model.edit_catalog import appearance_source, outfit_shape_source, stored_outfit_source
from koctool.model.edit_presets import II_FIELDS, OLD_FIELDS, short
from koctool.model.wrestler_audio import catalogue_sound_id
from koctool.model.wrestler_details import ENTRANCE
from koctool.model.wrestler_records import MODERN


def assignment_test(profile, cat, index, row):
    """Build the comparison once. Some selectors store a row, others a source ID."""
    modern = profile == MODERN
    source = row['source'] & 0xffff
    if modern and cat in ENTRANCE:
        _, pos, width, sound = ENTRANCE[cat]
        expected = catalogue_sound_id(profile, source) if sound else source
        if width == 8:
            return lambda data: data[pos] == expected
        return lambda data: short(data, pos) == expected
    if not modern and cat >= 18:
        if cat == 18:
            return lambda data: short(data, 0x1e) == index
        pos = 0x48 + 2 * (cat - 19)
        return lambda data: short(data, pos) == catalogue_sound_id(profile, source)
    if cat == 17:
        shape = outfit_shape_source(profile, row)
        design = appearance_source(profile, cat, row)
        shape_pos, design_pos = (0x52, II_FIELDS[17]) if modern else (0x1a, OLD_FIELDS[17])
        return lambda data: (shape != 0 and short(data, shape_pos) == shape and
                             stored_outfit_source(profile, shape, short(data, design_pos)) == design)
    fields = II_FIELDS if modern else OLD_FIELDS
    if cat in fields:
        return lambda data: short(data, fields[cat]) == source
    if cat in (0, 15, 16):
        pos = ({0: 6, 15: 0x4c, 16: 0x52} if modern else {0: 0, 15: 0x18, 16: 0x1a})[cat]
        expected = index if cat == 16 and not modern else source
        return lambda data: short(data, pos) == expected
    if cat == 5 and not modern:
        return lambda data: int(data[0x42] != 78) == index
    if modern and cat in (5, 18):
        pos = 0x10 if cat == 5 else 0x5a
        return lambda data: data[pos] == source
    if 1 <= cat <= 4:
        pos = cat - 1 if modern else cat + 1
        return lambda data: data[pos] == source
    raise ValueError(f'Unknown Edit Mode category {cat}.')


def find_users(records, cat, index, part):
    matches = assignment_test(records.assets.profile, cat, index, part)
    groups = defaultdict(set)
    for wrestler in records.rows:
        if matches(records.appearance_data(wrestler)):
            attire = wrestler.appearance
            name = attire.sample_name or attire.name
            groups[wrestler.section, attire.roster, name].add(attire.costume)
    return [(section, roster, name, sorted(attires))
            for (section, roster, name), attires in groups.items()]
