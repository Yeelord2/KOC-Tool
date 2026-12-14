"""Reorder complete KOC2 attire records without moving roster IDs or changing game code."""
from dataclasses import replace
import struct
from koctool.model import attire_slots as extended

from koctool.model.wrestler_additions import SIZE, split, defaults, SYNC_OFFSET, SYNC_EXPANDED, is_created_slot


def slots(assets, number, identity):
    if assets.profile != 'SLPM_656.02':
        raise ValueError('Complete attire swapping is available for the KOC2 normal roster.')
    if number != 2000:
        raise ValueError('Choose this wrestler in Default appearances to swap normal-roster attires.')
    descriptors, records = split(assets.text.read(number))
    if not 0 <= identity < len(descriptors):
        raise ValueError('The wrestler database has changed. Reload the wrestler first.')
    descriptor = descriptors[identity]
    if is_created_slot(descriptor, records):
        raise ValueError('Created-wrestler save slots are reserved for the game.')
    return tuple(range(1, extended.count(descriptor)+1))


def mode_pairs(assets, identity, first, second):
    """Mode-local profiles follow the swap only when both native slots exist."""
    limit = 155 if struct.unpack_from('<I', assets.executable, SYNC_OFFSET)[0] == SYNC_EXPANDED else 32768
    if identity >= limit:
        # Added normal-roster IDs overlap existing mode-only/sample IDs. Those
        # are different wrestlers, not copies of the new normal-roster entry.
        return (), ()
    available, missing = [], []
    for number, title in ((2019, 'Match Maker'), (2020, 'Survival Road')):
        raw = assets.text.read(number)
        count, _ = struct.unpack_from('<2I', raw)
        if identity < count and max(first, second) <= raw[16+64*identity+10]:
            available.append((number, title))
        else:
            missing.append(title)
    return tuple(available), tuple(missing)


def swap_data(data, identity, first, second):
    """Exchange two descriptor pointers and repair their records' two-bit type tags.

    Opaque profile, appearance, skill, move and logic bytes stay together. Shared
    records are rejected so another wrestler/slot cannot be changed incidentally.
    """
    if type(first) is not int or type(second) is not int or first == second:
        raise ValueError('Choose two different attires.')
    descriptors, records = split(data)
    if not 0 <= identity < len(descriptors): raise ValueError('Select an existing wrestler.')
    descriptor = descriptors[identity]
    if not 1 <= first <= extended.count(descriptor) or not 1 <= second <= extended.count(descriptor):
        raise ValueError('Both selected attires must exist for this wrestler.')
    selected = [extended.refs(descriptor)[slot-1] for slot in (first, second)]
    references = {index: 0 for index in selected}
    for row in descriptors:
        for index in extended.refs(row):
            if index in references: references[index] += 1
    if len(references) != 2 or any(count != 1 for count in references.values()):
        raise ValueError('These attire records are shared with another slot. They cannot be swapped independently.')
    for index, slot in zip(selected, (first, second)):
        record = records[index]
        if struct.unpack_from('<H', record)[0] != identity or record[2]&3 != (slot-1)&3:
            raise ValueError('The attire identity does not match its descriptor. No swap was applied.')
    out = bytearray(data)
    descriptor_offset = 16+64*identity
    struct.pack_into('<H', out, descriptor_offset+extended.offset(first-1), selected[1])
    struct.pack_into('<H', out, descriptor_offset+extended.offset(second-1), selected[0])
    start = 16+64*len(descriptors)
    for index, new_slot in zip(selected, (second, first)):
        at = start+SIZE*index+2
        out[at] = (out[at]&0xFC)|((new_slot-1)&3)
    result = bytes(out)
    split(result)
    return result


def prepare(assets, number, identity, first, second, *, follow_modes=True):
    available = slots(assets, number, identity)
    if first not in available or second not in available or first == second:
        raise ValueError('Choose two different existing attires.')
    text = assets.text
    files = {number: swap_data(text.read(number), identity, first, second)}
    if follow_modes:
        modes, _ = mode_pairs(assets, identity, first, second)
        for file, _ in modes:
            files[file] = swap_data(text.read(file), identity, first, second)
    from koctool.archive.archive_injection import prepare_replacement, build_archive
    changes = dict(text.replacements)
    for file, payload in files.items():
        previous = changes.get(file-1)
        baseline = swap_data(defaults(text, file), identity, first, second)
        value = prepare_replacement(text.document, file-1, payload, 'Match original', 'Swap attires', text.game)
        metadata = {key: getattr(previous, key) for key in (
            'append_group', 'filename', 'row_keys', 'row_colours', 'face_category_order',
            'head_row_order', 'added_parts') if previous is not None}
        # Origins move with their attire. Defaults and original-name/nickname
        # comparisons must still refer to the persona now occupying each slot.
        changes[file-1] = replace(value, asset_data=payload, creation=(baseline, len(baseline), 0), **metadata)
    # Stored native copies follow the same policy as other wrestler edits.
    plan = build_archive(text.document, changes, text.game)
    return changes, plan, (number, identity, first)
