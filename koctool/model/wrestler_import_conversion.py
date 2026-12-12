"""Verified shared fields for Red/Green <-> KOC2 wrestler conversion.

The result is a private destination-format record, not an installable wrestler.
Only mapped fields are written. Unresolved gameplay and asset dependencies must
still pass the whole-wrestler review before any roster/archive can be installed.
"""
from dataclasses import dataclass, field, replace
import re
import unicodedata

from koctool.model.wrestler_details import clutch_group


def normal(value):
    return unicodedata.normalize('NFKC', value).strip().casefold()


def named(options, name):
    """Never use the numeric ID to break an ambiguous name match."""
    matches = {code for code, label in options if normal(label) == normal(name)}
    return next(iter(matches)) if len(matches) == 1 else None


@dataclass
class Conversion:
    output: bytes
    values: dict = field(default_factory=dict)
    moves: dict = field(default_factory=dict)


# Native menu situations: legacy file11/12 and KOC2 file1451. These are
# situation correspondences, NOT move-ID conversions. Matching is restricted
# to each destination situation's own menu, including its selected clutch.
# The reserved tie-up/German positions sit between the first three and last
# two configurable clutches. Button identities are checked below.
SITUATIONS = (
    (0, 0, 8), (8, 24, 4), (12, 8, 4), (16, 16, 4), (20, 172, 4),
    (24, 12, 4), (28, 28, 4), (32, 20, 4), (36, 196, 4), (40, 200, 4),
    (44, 204, 4), (48, 208, 4), (52, 188, 4), (56, 192, 4), (60, 32, 4),
    (64, 135, 12), (76, 147, 12), (88, 176, 12), (100, 164, 4), (108, 168, 4),
    (112, 36, 3), (115, 40, 2), (117, 42, 3), (120, 46, 2),
    (122, 69, 7), (129, 48, 7), (136, 55, 7), (143, 62, 7),
    (150, 76, 7), (157, 83, 7), (164, 111, 7), (171, 90, 7),
    (178, 97, 7), (185, 104, 7), (192, 118, 7), (199, 125, 7),
    (211, 222, 21), (232, 243, 7), (253, 250, 12), (265, 212, 10),
    (246, 264, 7), (275, 262, 2), (277, 271, 3), (280, 274, 4), (284, 278, 7),
)


def situations(legacy, modern):
    if len(legacy.move_rows) != 291 or len(modern.move_rows) != 285:
        raise ValueError('The move situation layout differs from the verified native menus.')
    pairs = {}
    for old, new, count in SITUATIONS:
        for i in range(count):
            a, b = old + i, new + i
            old_button, new_button = legacy.move_buttons[a], modern.move_rows[b][2]
            # Native entrance rows have no button; the corner double-team
            # command moved from button code 4 to code 6 in II.
            if (old_button != new_button and not (a >= 284 and (old_button, new_button) == (-1, 999))
                    and not (a == 279 and (old_button, new_button) == (4, 6))):
                raise ValueError(f'Changed button mapping at legacy situation {a}, KOC2 situation {b}.')
            if modern.move_rows[b][1] != b:
                raise ValueError('The destination move slot identifiers were reordered.')
            pairs[a] = b
    return pairs


def parent(details, index):
    if details.modern:
        category = details.move_rows[index][3]
        if 5 <= category <= 16:
            return [i for i, r in enumerate(details.move_rows) if r[3] == 4][category - 5]
    else:
        meta = details.move_rows[index][1]
        if meta[2] == 112 and 112 <= meta[3] < 122:
            return meta[3]
    return None


def options(details, index, values):
    if details.modern:
        row = details.move_rows[index]
        group = row[4]
        p = parent(details, index)
        if p is not None:
            ordinal = sum(r[3] == row[3] for r in details.move_rows[:index])
            group = clutch_group(row[3], ordinal, values[f'move.{p}'])
        return details.move_options[group] if 0 <= group < len(details.move_options) else ()
    kind, selector, group, dependency, _, _, limit = details.move_rows[index][1]
    if kind < 0:
        return ()
    kind = details.move_kinds[kind][selector]
    if group == 112:
        group = 0 if dependency == -1 else 22 if dependency == -2 else values[f'move.{dependency}'] & 255
    is_parent = 112 <= index < 122
    return tuple((((ident & 255) | (variant << 8)) if is_parent else abs(ident) & 255, name)
                 for name, k, g, ident, level, variant in details.move_catalog
                 if k == kind and g == group and level <= limit)


def skill_name(label):
    # A legacy star marks an individual skill. Composite level annotations
    # are handled separately and never silently discarded.
    return normal(label).rstrip(' ☆').strip()


def convert(source, source_row, target, target_row, proposal, cancelled=None, *, move_audit=None, adapt=False, move_transfer=None, tolerant=False, adapt_finishers=None):
    """Convert compatible values into a private copy, preserving all other bits."""
    sd, td = source.details, target.details
    if sd.modern == td.modern:
        raise ValueError('This converter is for Red/Green and KOC2 in opposite directions.')
    sv, tv = sd.read(source_row), td.read(target_row)
    sf = {f.key: f for f in sd.fields(source_row)}
    tf = {f.key: f for f in td.fields(target_row)}
    output = bytearray(target.data(target_row))
    result = Conversion(b'')

    def check():
        if cancelled is not None and cancelled.is_set():
            raise InterruptedError('Import cancelled.')

    def add(category, code, name, action, dest, detail):
        proposal.add(category, code, name, action, dest, detail)

    def write(key, value):
        f = tf[key]
        if not f.minimum <= value <= f.maximum:
            raise ValueError(f'{f.label}: {value} is outside the destination range {f.minimum}..{f.maximum}.')
        if key.startswith('move.') and td.modern:
            index = int(key.split('.')[1])
            output[f.locations[0]] = value & 255
            pos, shift = target_row.name_offset + 0x233 + index // 2, 4 * (index % 2)
            output[pos] = (output[pos] & ~(3 << shift)) | ((value >> 8) << shift)
        else:
            f.write(output, value, restore=True)
        result.values[key] = tv[key] = value

    # Legacy can hold different mode/profile/moveset banks. A single II
    # attire must not silently collapse distinct source values into one.
    ambiguous=set()
    if not sd.modern:
        raw = source.data(source_row)
        for f in sf.values():
            if len(f.locations) > 1 and f.key.startswith(('parameter.', 'skill.', 'move.', 'move_modifier.', 'move_skill.')):
                values = {replace(f, locations=(loc,)).read(raw) for loc in f.locations}
                if len(values) > 1:
                    ambiguous.add(f.key)
                    add('Record banks', None, f.label, 'Blocked', None,
                        'The source stores different values in its two native banks; they need explicit mode routing before import.')

    # All 22 parameter meanings and 1..10 ranges agree. Legacy has a reserved
    # byte after each eleven-value column; II stores the columns contiguously.
    for side in range(2):
        for index in range(11):
            check()
            key = f'parameter.{side}.{index}'
            value = sv[key]
            if key in ambiguous:continue
            try:
                write(key, value)
                add('Parameters', value, f'{tf[key].group}: {tf[key].label}', 'Copy', value,
                    'Identical parameter value; written to the destination field without changing reserved bytes.')
            except ValueError as exc:
                add('Parameters', value, sf[key].label, 'Blocked', None, str(exc))

    # Skill ID 12 is climbing in legacy; II inserts movement speed before it.
    pairs = [(f'skill.{i}', f'skill.{i}') for i in range(12)] + [('skill.12', 'skill.13')]
    for old, new in pairs:
        check()
        src, dst = (new, old) if sd.modern else (old, new)
        if src in ambiguous:continue
        value = sv[src]
        bomb=sd.modern and src in ('skill.8','skill.9','skill.10','skill.11') and value==3
        if bomb:value=2
        climb=adapt and sd.modern and src=='skill.13' and value==3
        if climb:value=2
        try:
            if tf[dst].options and value not in dict(tf[dst].options):
                raise ValueError(f'{sf[src].label}: value {value} is not in the destination field. '
                                 + ('Legacy Bomb injuries are separate special skills; their conversion is not yet verified.'
                                    if sd.modern and src in ('skill.8', 'skill.9', 'skill.10', 'skill.11') and value == 3
                                    else 'No conversion for this extra option has been verified.'))
            write(dst, value)
            add('Skills', sv[src], sf[src].label, 'Adapt' if bomb or climb else 'Copy', value,
                'Bomb converted to Weak as requested; injury behavior is not retained.' if bomb else 'Run Up becomes Jump Up; legacy has no Run Up climbing style.' if climb else f'Shared native meaning and value; {src} maps to {dst}.')
        except ValueError as exc:
            add('Skills', value, sf[src].label, 'Blocked', None, str(exc))

    # Special skills have reorganized code tables. Link exact normalized
    # names, but keep unresolved levels, injury semantics and slot overflow
    # visible rather than silently dropping them from a whole wrestler.
    if adapt:
        from koctool.model.wrestler_skill_adaptation import transfer as transfer_skills
        if tolerant:
            pending, notes = {}, []
            try:
                transfer_skills(sd, td, sv, sf, tf, pending.__setitem__, lambda *args: notes.append(args))
            except ValueError as exc:
                add('Special skills', None, 'Unmapped special-skill group', 'Blocked', None,
                    str(exc) + ' Retain the destination special skills; review these manually.')
            else:
                for key, value in pending.items(): write(key, value)
                for args in notes: add(*args)
        else:
            transfer_skills(sd, td, sv, sf, tf, write, add)
    else:
        entries = []
        if any(k.startswith('skill.extra.') for k in ambiguous):
            add('Special skills',None,'Conflicting source skill banks','Blocked',None,
                'The separate native mode banks contain different special skills; retain the starter special-skill group in partial import.')
        elif not sd.modern:
            for i in range(3):
                code = sv[f'skill.extra.{i}']
                name = dict(sd._options['special']).get(code)
                if code == 0:
                    continue
                if name is None:
                    add('Special skills', code, f'Setting {i + 1}', 'Blocked', None, 'Unknown individual skill code.')
                else:
                    entries.append((code, skill_name(name), 1))
            composite = sv['skill.extra.3']
            if composite not in dict(sd._options['composite']):
                add('Special skills', composite, 'Combined skills', 'Blocked', None, 'Unknown combined-skill code.')
            else:
                for label in sd.legacy_menu.components(composite):
                    value = normal(label)
                    if value in ('なし', 'none'):
                        continue
                    match = re.fullmatch(r'(.*?)\s*lv\s*(\d+)', value)
                    entries.append((composite, match[1].strip() if match else value, int(match[2]) if match else None))
            match_skills, mode_skills = [], []
            for code, name, level in entries:
                m = named(td._options['match_skill'], name)
                mode = named(td._options['mode_skill'], name)
                if level != 1:
                    add('Special skills', code, name, 'Blocked', m if m is not None else mode,
                        f'Legacy level {level} has no verified KOC2 level mapping; the name match alone cannot preserve that level.')
                elif m is not None and mode is None:
                    match_skills.append((code, name, m))
                elif mode is not None and m is None:
                    mode_skills.append((code, name, mode))
                else:
                    add('Special skills', code, name, 'Blocked', None,
                        'No unique destination skill name. Injury and game-specific skill effects require an explicit mapping.')
            for entries, keys in ((match_skills, ['skill.16', 'skill.17', 'skill.18']), (mode_skills, ['skill.14'])):
                if len(entries) > len(keys) or len({v for _, _, v in entries}) != len(entries):
                    for code, name, value in entries:
                        add('Special skills', code, name, 'Blocked', value, 'The matching skills exceed destination slots or repeat an effect.')
                    continue
                for key in keys:
                    write(key, 0)
                for key, (code, name, value) in zip(keys, entries):
                    write(key, value)
                    add('Special skills', code, name, 'Reuse', value, f"Matching destination skill name; mapped to {key}. Reuses the destination game's version; effect strength and activation conditions follow that game.")
            for key in ('skill.13', 'skill.tag', 'skill.cut'):
                add('Skills', sv[key], sf[key].label, 'Blocked', None,
                    'No verified KOC2 field mapping for Recovery Count yet.' if key == 'skill.13' else
                    'Legacy tag/cut settings may relate to KOC2 COM Tag Timing/Save Timing; conversion from an enum to damage-dependent percentages is unverified.')
            add('Skills', None, 'Movement speed', 'Blocked', None, 'KOC2 adds an independent movement-speed field; legacy tagging/breakup values are not substitutes.')
        else:
            choices = [(code, skill_name(name)) for code, name in td._options['special'] if code]
            for key in ('skill.14', 'skill.16', 'skill.17', 'skill.18'):
                code = sv[key]
                if code:
                    name = dict(sf[key].options).get(code)
                    value = named(choices, name) if name is not None else None
                    if value is None:
                        add('Special skills', code, name or key, 'Blocked', None, 'No unique legacy individual skill with this name.')
                    else:
                        entries.append((code, name, value))
            if len(entries) <= 3 and len({v for _, _, v in entries}) == len(entries):
                for i in range(3):
                    write(f'skill.extra.{i}', 0)
                # 72 is the native None composite, verified from the loaded table.
                none = named(td._options['composite'], 'なし')
                if none is None:
                    add('Special skills', None, 'Combined skills', 'Blocked', None, 'No unique empty combined-skill entry.')
                else:
                    write('skill.extra.3', none)
                for i, (code, name, value) in enumerate(entries):
                    write(f'skill.extra.{i}', value)
                    add('Special skills', code, name, 'Reuse', value, "Matching legacy individual skill name. Reuses the destination game's version; effect strength and activation conditions follow that game.")
            else:
                add('Special skills', None, 'Special skill slots', 'Blocked', None, 'Four KOC2 selections cannot be silently truncated into three legacy individual slots.')
            add('Skills', sv['skill.12'], sf['skill.12'].label, 'Blocked', None, 'No independent legacy movement-speed field has been verified.')
            for key in ('skill.13', 'skill.tag', 'skill.cut'):
                add('Skills', None, tf[key].label, 'Blocked', None,
                    'No verified KOC2 source field for legacy Recovery Count yet.' if key == 'skill.13' else
                    'KOC2 COM Tag Timing/Save Timing may relate to legacy tag/cut settings; conversion from damage-dependent percentages to an enum is unverified.')

    legacy, modern = (td, sd) if sd.modern else (sd, td)
    correspondence = situations(legacy, modern)
    pairs = {b: a for a, b in correspondence.items()} if sd.modern else correspondence
    # Populate the two fixed legacy clutches when converting to II, and refuse
    # to overwrite them when a source II project has changed those positions.
    fixed_ok = set()
    for old_child, new_parent, label in ((122, 39, 'タイアップ'), (164, 45, 'ジャーマン')):
        if sd.modern:
            if normal(dict(options(sd, new_parent, sv)).get(sv[f'move.{new_parent}'], '')) == normal(label):
                fixed_ok.add(new_parent)
                add('Moves', sv[f'move.{new_parent}'], label, 'Reuse', None, 'Legacy uses this fixed default clutch; its dependent moves are mapped separately.')
            else:
                add('Moves', sv[f'move.{new_parent}'], label, 'Blocked', None, 'Legacy reserves this position for its fixed default clutch.')
        else:
            value = named(options(td, new_parent, tv), label)
            if value is not None:
                write(f'move.{new_parent}', value)
                fixed_ok.add(new_parent)
            else:
                add('Moves', None, label, 'Blocked', None, 'The destination is missing the fixed legacy clutch.')

    parents = lambda d, i: d.move_rows[i][3] == 4 if d.modern else 112 <= i < 122
    for si, ti in sorted(pairs.items(), key=lambda pair: (not parents(sd, pair[0]), pair[0])):
        check()
        key, dest_key = f'move.{si}', f'move.{ti}'
        if key not in sf or dest_key not in tf:
            add('Moves', None, sd.move_rows[si][0], 'Blocked', None, 'The mapped situation is not an editable native field.')
            continue
        if key in ambiguous:continue
        sp, tp = parent(sd, si), parent(td, ti)
        source_inactive = sp is not None and sv[f'move.{sp}'] == (0 if sd.modern else 255)
        if source_inactive:
            add('Moves', sv[key], sd.move_rows[si][0], 'Unused', None, 'This child is unreachable because its source clutch is None.')
            continue
        if (sp is not None and sp not in result.moves and sp not in fixed_ok) or (tp is not None and f'move.{tp}' not in result.values):
            add('Moves', sv[key], sd.move_rows[si][0], 'Blocked', None, 'Resolve the selected parent clutch before mapping its dependent moves.')
            continue
        labels = {normal(n) for c, n in options(sd, si, sv) if c == sv[key]}
        if len(labels) != 1:
            add('Moves', sv[key], sd.move_rows[si][0], 'Blocked', None, 'The source move name is missing or ambiguous in its native family.')
            continue
        name = next(iter(labels))
        value = named(options(td, ti, tv), name)
        if value is None:
            aliases = {'ガードポジションヘッドバット':'ガードポジションヘッドバッド',
                       '両足を刈ってガードポジションヘ':'両足を刈ってガードポジションへ',
                       'エルボーパット':'エルボーパッド', '腕回し1':'腕回し',
                       '横抱えバックドロップクラッチに移行':'横抱え式バックドロップクラッチに移行'}
            equivalents = {normal(k):normal(v) for k,v in aliases.items()}
            equivalents.update({v:k for k,v in tuple(equivalents.items())})
            if name in equivalents:value = named(options(td, ti, tv), equivalents[name])
        if value is None and move_transfer is not None:
            value = move_transfer.map(sd, td, si, ti, sv, tv, name)
        if value is None:
            add('Moves', sv[key], name, 'Blocked', None,
                f'No unique destination move in situation {ti:04X}; adding/converting this complete move and its animations is required.')
            if move_audit is not None:move_audit.add(si,sv[key],sv,proposal,name)
            continue
        write(dest_key, value)
        result.moves[si] = ti
        add('Moves', sv[key], name, 'Reuse', value,
            f'Name match within corresponding situations {si:04X} -> {ti:04X}; use the destination native move and its existing animations.')
        modifier = f'move_modifier.{si}'
        if modifier in sv and modifier not in ambiguous and f'move_modifier.{ti}' in tf:
            if sv[modifier] in (0, 1, 2):
                write(f'move_modifier.{ti}', sv[modifier])
            else:
                add('Moves', sv[modifier], 'Move voice', 'Blocked', None, 'Unrecognized voice modifier.')


    for key in sf:
        if key.startswith('move.'):
            index = int(key.split('.')[1])
            if index not in pairs and not (sd.modern and (index in (39, 45) or 159 <= index < 164)):
                engine_only = adapt and (not sd.modern and 239 <= index <= 245 or sd.modern and 132 <= index <= 134)
                add('Moves', sv[key], sd.move_rows[index][0], 'Adapt' if engine_only else 'Blocked', None,
                    f'This source situation {index:04X} is not separately selectable in the destination engine; use its native clutch/reversal behavior.' if engine_only else
                    f'No verified destination situation for source slot {index:04X}.')

    transfer_transitions(sd, td, sv, tv, result, write, add)
    for key in tf:
        if not key.startswith('move.') or key in result.values:
            continue
        index = int(key.split('.')[1])
        p = parent(td, index)
        if p is not None and f'move.{p}' in result.values and tv[f'move.{p}'] == (0 if td.modern else 255):
            write(key, 0)
            if f'move_modifier.{index}' in tf:
                write(f'move_modifier.{index}', 0)
        elif adapt and (td.modern and 132 <= index <= 134 or not td.modern and 239 <= index <= 245):
            choices = options(td,index,tv)
            value = named(choices,'何もしない')
            if value is None:value = next((v for v,_ in choices if v==0),None)
            if value is None:
                add('Destination moves',None,td.move_rows[index][0],'Blocked',index,'No neutral choice for this destination-only situation.')
            else:
                write(key,value)
                if f'move_modifier.{index}' in tf:write(f'move_modifier.{index}',0)
                add('Destination moves',None,td.move_rows[index][0],'Adapt',value,
                    'Use the native neutral/default action in this destination-only selectable situation.')
        else:
            add('Destination moves', None, td.move_rows[index][0], 'Blocked', index,
                'This destination situation has no converted source value. A template move cannot be retained silently.')
    if any(k.startswith('move_skill.') for k in ambiguous):
        for number in range(5):write(f'finisher.{number}',0)
        add('Move skills',None,'Conflicting source finisher banks','Blocked',None,
            'The native mode banks assign different move markers. Select a source gameplay bank; no unrelated starter assignments are imported.')
    else:transfer_finishers(sd, td, sv, tv, result, tf, write, add,
                           adapt=adapt if adapt_finishers is None else adapt_finishers)
    if adapt:
        from koctool.model.wrestler_logic_adaptation import transfer as transfer_logic
    else:
        from koctool.model.wrestler_logic_conversion import transfer as transfer_logic
    if tolerant:
        pending, notes = {}, []
        try:
            transfer_logic(sd, td, sf, tf, sv, source.data(source_row), pending.__setitem__,
                           lambda *args: notes.append(args), check)
        except ValueError as exc:
            add('COM logic', None, 'Unmapped COM decision tree', 'Blocked', None,
                str(exc) + ' Retain the complete destination COM tree.')
        else:
            for key, value in pending.items(): write(key, value)
            for args in notes: add(*args)
    else:
        transfer_logic(sd, td, sf, tf, sv, source.data(source_row), write, add, check)
    result.output = bytes(output)
    return result


def transfer_transitions(sd, td, sv, tv, result, write, add):
    """Legacy stores a selected clutch-bank index plus a derived clutch ID;
    II stores the picked-up clutch in a separate move family instead.
    """
    for ordinal, offset in enumerate((0, 1, 2, 4, 5)):
        old_key, new_key = f'clutch_transition.{offset}', f'move.{159 + ordinal}'
        if not sd.modern:
            source = sv[old_key]
            if source == 255:
                name = '何もしない'
            else:
                index = 112 + ordinal if source == offset else 117 + ordinal if source == 12 + offset else None
                if index is None or index not in result.moves:
                    add('Clutch transitions', source, f'Pick-up {ordinal + 1}', 'Blocked', None,
                        'The referenced front/back clutch was not mapped.')
                    continue
                names = {normal(n) for c, n in options(sd, index, sv) if c == sv[f'move.{index}']}
                name = next(iter(names)) if len(names) == 1 else ''
            value = named(options(td, 159 + ordinal, tv), name)
            if value is None:
                add('Clutch transitions', source, name or f'Pick-up {ordinal + 1}', 'Blocked', None,
                    'No unique destination pick-up clutch matches the source selection.')
                continue
            write(new_key, value)
            write(f'move_modifier.{159 + ordinal}', 0)
        else:
            source = sv[new_key]
            names = {normal(n) for c, n in options(sd, 159 + ordinal, sv) if c == source}
            name = next(iter(names)) if len(names) == 1 else ''
            value = 255 if name == normal('何もしない') else None
            if value is None:
                choices = []
                for index, code, valid in ((112 + ordinal, offset, lambda v: 1 <= v <= 16),
                                            (117 + ordinal, 12 + offset, lambda v: v < 28)):
                    if f'move.{index}' not in result.values or not valid(tv[f'move.{index}'] & 255):
                        continue
                    selected_names = {normal(n) for c, n in options(td, index, tv) if c == tv[f'move.{index}']}
                    if selected_names == {name}:
                        choices.append(code)
                if len(choices) == 1:
                    value = choices[0]
            if value is None:
                add('Clutch transitions', source, name or f'Pick-up {ordinal + 1}', 'Blocked', None,
                    'Legacy pick-up must reference the corresponding selected front/back clutch; no unique compatible reference exists.')
                continue
            write(old_key, value)
            if sv.get(f'move_modifier.{159 + ordinal}', 0):
                add('Clutch transitions', None, 'Pick-up voice', 'Blocked', None,
                    'Legacy has no separate voice field for this pick-up transition.')
        add('Clutch transitions', source, name, 'Reuse', value,
            'Mapped through the selected clutch name; destination index and derived clutch reference are written together.')


def transfer_finishers(sd, td, sv, tv, result, fields, write, add, *, adapt=False):
    from koctool.model.wrestler_moves import matching_moves, can_assign_move_skill
    masks = (16, 1, 2, 4, 8)  # Native legacy Finisher, Skill 1, 2, 3, 4.
    if not sd.modern:
        claimed={}
        # A requested source-marker import replaces the five assignments.
        # Failed conversions must not leave unrelated starter markers, even
        # when a partial import later turns Blocked notes into Skipped notes.
        for number in range(5):write(f'finisher.{number}',0)
        for number, mask in enumerate(masks):
            source_slots = {int(k.split('.')[1]) for k, value in sv.items() if k.startswith('move_skill.') and value & mask}
            key = f'finisher.{number}'
            if adapt:
                active={i for i in source_slots if can_assign_move_skill(sd,f'move.{i}',sv)
                        and (parent(sd,i) is None or sv[f'move.{parent(sd,i)}']&255!=255)}
                if active!=source_slots:
                    add('Move skills',mask,fields[key].label,'Adapt',None,
                        'Ignore marker bits on empty or inactive KOC1 move situations.')
                source_slots=active
            if not source_slots:
                write(key, 0)
                continue
            if not source_slots.issubset(result.moves):
                mapped=source_slots.intersection(result.moves)
                missing=source_slots.difference(result.moves)
                if adapt and mapped and all(mapped.intersection(matching_moves(sd,sv,i)) for i in missing):
                    add('Move skills',mask,fields[key].label,'Adapt',None,
                        'Copy the marker to the mapped instances of the same native KOC1 attack. '
                        'Other source instances were not imported; unrelated kept moves are not marked.')
                    source_slots=mapped
                else:
                    add('Move skills', mask, fields[key].label, 'Blocked', None,
                        'A marked source attack has no mapped KOC2 instance. No unrelated starter assignment is imported.'
                        if adapt else 'At least one move carrying this marker has not been mapped.')
                    continue
            targets = {result.moves[i] for i in source_slots}
            candidates = [i for i in sorted(targets) if can_assign_move_skill(td, f'move.{i}', tv)
                          and targets.issubset(matching_moves(td, tv, i))]
            if not candidates:
                add('Move skills', mask, fields[key].label, 'Blocked', None,
                    'The marked legacy moves do not form one destination move group.')
                continue
            selected = candidates[0]
            affected = set(matching_moves(td, tv, selected))
            conflicts={claimed[i] for i in affected if i in claimed}
            if conflicts:
                labels=', '.join(fields[f'finisher.{i}'].label for i in sorted(conflicts))
                add('Move skills',mask,fields[key].label,'Adapt' if adapt else 'Blocked',0,
                    f'Not assigned separately: KOC2 groups these moves with {labels}. '
                    'Preserve the finisher first, then earlier signature assignments; do not attach this marker to an unrelated move.')
                continue
            # KOC2 propagates a reference to every matching native move.
            # Preserve distinctions that legacy keeps in separate families.
            source_affected = {i for i, j in result.moves.items() if j in affected}
            if any(not sv.get(f'move_skill.{i}', 0) & mask for i in source_affected):
                add('Move skills', mask, fields[key].label, 'Adapt' if adapt else 'Blocked', selected + 1,
                    'KOC2 shares this marker across move situations whose legacy markers differ.')
                if not adapt:continue
            write(key, selected + 1)
            claimed.update((i,number) for i in affected)
            add('Move skills', mask, fields[key].label, 'Copy', selected + 1,
                'Converted the legacy marker into a destination finisher/signature reference after remapping its moves.')
    else:
        for key in fields:
            if key.startswith('move_skill.'):
                write(key, 0)
        for number, mask in enumerate(masks):
            code = sv[f'finisher.{number}']
            if not code:
                continue
            source_slot = code - 1
            if source_slot not in result.moves:
                add('Move skills', code, f'Finisher / Skill {number}', 'Blocked', None,
                    'The referenced source move has not been mapped.')
                continue
            source_slots = set(matching_moves(sd, sv, source_slot))
            if not source_slots.issubset(result.moves):
                add('Move skills', code, f'Finisher / Skill {number}', 'Blocked', None,
                    'One of the linked source moves carrying this marker has not been mapped.')
                continue
            targets = {result.moves[i] for i in source_slots}
            affected = {j for i in targets for j in matching_moves(td, tv, i)}
            affected = {i for i in affected if f'move_skill.{i}' in fields}
            if not targets.issubset(affected) or any(i not in set(result.moves.values()) for i in affected):
                add('Move skills', code, f'Finisher / Skill {number}', 'Blocked', None,
                    'The marker would affect an unmapped legacy move situation.')
                continue
            for index in affected:
                key = f'move_skill.{index}'
                write(key, tv[key] | mask)
            add('Move skills', code, f'Finisher / Skill {number}', 'Copy', mask,
                'Converted the KOC2 reference into legacy per-move flags, following the destination native matching rules.')


def review(source, target, rows, proposal, cancelled, progress):
    from koctool.model.wrestler_records import WrestlerRecords
    sr, tr = WrestlerRecords(source.assets), WrestlerRecords(target.assets)
    from koctool.model.missing_move_audit import MissingMoveAudit
    move_audit=MissingMoveAudit(source,sr.details,cancelled)
    # A destination record supplies field positions only. Its unconverted
    # values can never be installed as the imported wrestler.
    destination = next(r for r in tr.visible_rows if r.section == 'Default appearances' and r.appearance.costume == 1)
    for row in rows:
        progress(f'Checking attire {row.appearance.costume}: shared parameters, skills, named moves and COM logic...')
        convert(sr, row, tr, destination, proposal, cancelled,move_audit=move_audit)
    proposal.add('Wrestler assembly', None, proposal.name, 'Blocked', None,
                 'Shared-field conversion is checked above. Whole-wrestler assembly still needs cross-format appearance/prop mappings, profile/sound routing and all unresolved gameplay dependencies. No template data is installed.')
    return proposal
