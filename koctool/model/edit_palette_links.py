"""Native edit colour links, resolved against the currently selected records.

II EE 0x159158 follows +0x0C/+0x0A and copies colours only when the
destination's +0x0E is zero. Red 0x156538 / Green 0x1576F8 use +0x3B
bit 0, with an independent second colour for destination group 0x18.
"""
from koctool.model.edit_catalog import category, CATEGORY_SLOTS


def palette_keys(profile, state, key):
    """Return the colour controls sharing this selection, including reverse edits."""
    if '.' not in key or not key.split('.')[0].isdigit():
        return {key}
    cat, channel = map(int, key.split('.'))
    if cat not in CATEGORY_SLOTS or channel not in (0, 1):
        return {key}
    modern = profile == 'SLPM_656.02'
    rows = {c: category(profile, c)[i] for c, i in state.choices.items()
            if c in CATEGORY_SLOTS and 0 <= i < len(category(profile, c))}
    edges = {c: set() for c in rows}
    for origin, first in rows.items():
        # In II the linked destinations have no colour editor of their own.
        # Starting another copy walk there would join independent controllers.
        if modern and first.get('palette_mode', 0) == 0:
            continue
        current, row, seen = origin, first, {origin}
        while True:
            if not modern and not row.get('link_flags', 0) & 1:
                break
            target = row['link_category']
            if target in (-1, -2):
                break
            if target < -2:
                target = -target - 3
            if target not in rows or target in seen:
                break
            actual = rows[target]
            candidates = category(profile, target)
            if not 0 <= row['link_index'] < len(candidates):
                break
            expected = candidates[row['link_index']]
            group = actual.get('colour_group', 0) if modern else actual.get('link_flags', 0) & 0xFC
            expected_group = expected.get('colour_group', 0) if modern else expected.get('link_flags', 0) & 0xFC
            if actual != expected and not (group and group == expected_group):
                break  # A separately selected garment no longer belongs to this chain.
            copy_colour = actual.get('palette_mode', 0) == 0 if modern else not (channel == 1 and group == 0x18)
            if modern and target in (9, 10) and actual.get('colour_channels', [0, 0])[channel] < 0:
                copy_colour = False  # 0x158EC8: unused wrist channels get fixed 0x0400.
            source = origin if modern else current
            if copy_colour:
                edges[source].add(target)
                edges[target].add(source)
            seen.add(target)
            current, row = target, actual
    connected, pending = {cat}, [cat]
    while pending:
        for target in edges.get(pending.pop(), ()):
            if target not in connected:
                connected.add(target)
                pending.append(target)
    return {f'{c}.{channel}' for c in connected}


def legacy_glove_sources(profile):
    return (48,49,99,100,139,140) if profile=='SLPM_652.06' else (48,49,99,100)


def part_colour_channels(profile,state,cat):
    """Native colour visibility, including legacy's shared left-glove colour."""
    from koctool.model.edit_eligibility import selected_row
    row=selected_row(profile,state,cat)
    channels=list(row.get('colour_channels',(0,0)))
    if profile!='SLPM_656.02' and cat==10:
        # Red 156800 / Green 157A38 hides Colour 1 while a right glove
        # supplies the shared atlas. It is not an absent white channel.
        if selected_row(profile,state,9).get('source') in legacy_glove_sources(profile):
            channels[0]=-1
    return tuple(channels)


def fixed_palette_values(profile,state,*,categories=None):
    """Colours supplied by native rules instead of an independent control.

    II EE 158EC8/158F40 writes 0x0400 for either unavailable wrist channel;
    1586C0 also resets the secondary colour when selecting a one-colour wrist.
    Red 1566D8 / Green 157898 copies the right glove's first colour to the
    left when both hands use gloves. Other parts can inherit hidden colours
    from a parent garment and must not be forced to white.

    Rendering uses all fixed values. Edits pass only their affected categories
    so correcting a hidden channel cannot change an unrelated saved part.
    """
    from koctool.model.edit_eligibility import selected_row
    if profile!='SLPM_656.02':
        gloves=legacy_glove_sources(profile)
        affected=categories is None or bool({9,10}&set(categories))
        if affected and '9.0' in state.palettes and all(selected_row(profile,state,c).get('source') in gloves for c in (9,10)):
            return {'10.0':state.palettes['9.0']}
        return {}
    result={}
    for cat in (9,10):
        if categories is not None and cat not in categories:continue
        if cat not in state.choices and cat not in state.sources:continue
        row=selected_row(profile,state,cat)
        for channel,value in enumerate(row.get('colour_channels',())[:2]):
            if value<0:result[f'{cat}.{channel}']=0x0400
    return result
