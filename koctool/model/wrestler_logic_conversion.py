"""Compare native COM decision menus and convert lossless shared groups.

Legacy bytes and II packed seven-bit values are addressed through their own
Field definitions. Action positions are not interchangeable. Roots are paired
by situation, children through matching actions, and moves through the verified
move-situation correspondence (never by a coincidentally equal move ID).
"""
from dataclasses import replace
import unicodedata

from koctool.model.wrestler_logic import menus


ROOTS = (
    (0, 0), (12, 17), (35, 40), (58, 63), (107, 112), (156, 168),
    (180, 192), (197, 222), (228, 254), (253, 279), (266, 286), (278, 298),
    (301, 315), (312, 326), (323, 332), (329, 338), (335, 344),
    (353, 362), (379, 388), (386, 395), (392, 400), (398, 405),
    (404, 410), (410, 415), (416, 420), (422, 460), (429, 467),
    (436, 474), (443, 481), (464, 497), (467, 500), (470, 503),
    (473, 506), (476, 509), (507, 164), (510, 546), (514, 548),
    (516, 550), (518, 544),
)

# Explicit native caption equivalents, used only inside a paired situation.
# No fuzzy name matching or positional fallback is used for action choices.
CAPTIONS = {
    '前から組む': '正面から組む', '後ろから組む': '背後から組む',
    'ホーミングダッシュ技へ': 'ホーミングダッシュ技を出す',
    'ロープダッシュ技へ': 'ロープダッシュ技を出す',
    'カウンター技へ': 'カウンター技を出す',
    '対角線ダッシュ技へ': '対角線ダッシュ技を出す',
    'コーナー組みから雪崩式へ': 'コーナー組み技を出す',
    '転がす（うつ伏せへ）': 'うつ伏せにする',
    '転がす（仰向けへ）': '仰向けにする',
    '各引き起こしへ': '引き起こす', '引き起こしへ': '引き起こす',
    'ダウンダッシュ技へ': 'ダウンダッシュ技を出す',
    '半ダウン技（背後）へ': '半ダウン技を出す',
    '片膝ダウン技へ': '片膝ダウン技を出す',
    '片膝ダウンダッシュ技へ': '片膝ダウンダッシュ技を出す',
    '正面登り飛び技へ': '正面登り飛び技を出す',
    '背面・特殊正面登り飛び技へ': '背面登り飛び技を出す',
    'スワンダイブ技を出さない': 'エプロンに出ない',
    'スワンダイブ技へ': 'エプロン場内技を出す',
    '場外に降りる': '場外へ降りる',
    'ダッシュして場外に降りる': 'ダッシュして場外へ降りる',
    'プランチャへ': 'ロープ越し場外技を出す',
    'トペへ': '走り場外技を出す',
    'エプロンダッシュ技へ': 'エプロンダッシュ場外技を出す',
    '必殺技フィニッシュ': '必殺技を出す',
}
for _posture in ('仰向け', 'うつ伏せ', '四つん這い'):
    for _side in ('頭側', '腕側', '足側'):
        CAPTIONS[f'{_posture}技（{_side}）へ'] = f'{_posture}技（{_side}）を出す'
for _skill in range(1, 5):
    CAPTIONS[f'得意技{_skill}フィニッシュ'] = f'得意技{_skill}を出す'


def normal(value):
    return unicodedata.normalize('NFKC', value).strip()


CAPTIONS = {normal(k): normal(v) for k, v in CAPTIONS.items()}


def caption(first, label):
    label = normal(label)
    if first in (514, 516, 518):
        return {'多い': 'する', '少ない': 'しない'}.get(label, label)
    if first == 507:
        return {'ノーマル': 'ロープへ', '対角線': '対角線へ', '場外': '場外へ'}.get(label, label)
    if first in (353, 379) and label == 'ロープ越しに組みに行く':
        return 'リング内からの掴み技を出す' if first == 353 else 'エプロンからの掴み技を出す'
    if first in (482, 487, 492, 497, 502) and label == 'しない':
        return '技の前にアピールしない'
    if first in (386, 392, 398, 404, 410, 416) and label == 'しない':
        return 'アピールしない'
    return CAPTIONS.get(label, label)


def action_pairs(legacy, modern, move_slots):
    """Match actions one-to-one within a verified pair of decision menus."""
    mapped = {}
    for i, action in enumerate(legacy.actions):
        ref = move_slots.get(action.move)
        if action.move >= 0 or action.move in (-1, -2):
            # The native counter menu changed its button notation from
            # grapple-direction commands to the corresponding strike buttons.
            button = action.button
            if legacy.first == 176 and modern.first == 188:
                button = {16: 0, 17: 1, 18: 2, 22: 6}.get(button, button)
            candidates = [j for j, other in enumerate(modern.actions)
                          if ref is not None and other.move == ref and other.button == button]
        else:
            candidates = [j for j, other in enumerate(modern.actions)
                          if other.move == 9999 and other.button == 9999
                          and caption(legacy.first, action.label) == normal(other.label)]
        if len(candidates) == 1:
            mapped[i] = candidates[0]
    # Never resolve ambiguous duplicate labels by their positions.
    return {i: j for i, j in mapped.items() if list(mapped.values()).count(j) == 1}


DAMAGE = {
    '小': (0,), '中': (1,), '大': (2,), '瀕死': (3,),
    '小/中': (0, 1), '大/瀕死': (2, 3), '全て': (0, 1, 2, 3),
    'Low damage': (0,), 'Medium damage': (1,), 'High damage': (2,),
    'Critical damage': (3,), 'Low / medium damage': (0, 1),
    'High / critical damage': (2, 3), 'All damage levels': (0, 1, 2, 3),
}


def condition_values(source, target, actions, values):
    """Expand combined bands; merge only equal values, never average them."""
    source_bands = [DAMAGE.get(normal(label)) for label in source.conditions]
    target_bands = [DAMAGE.get(normal(label)) for label in target.conditions]
    if any(band is None for band in source_bands + target_bands):
        raise ValueError('Unrecognized native damage condition; its meaning needs verification.')
    if {d for band in source_bands for d in band} != {d for band in target_bands for d in band}:
        raise ValueError('The source and destination damage conditions cover different states.')
    updates = {}
    for si, ti in actions.items():
        atomic = {}
        for band, fields in zip(source_bands, source.fields):
            value = values[fields[si].key]
            if not 0 <= value <= 100:
                raise ValueError('A source COM percentage is outside 0..100.')
            for damage in band:
                if damage in atomic:
                    raise ValueError('Overlapping source damage conditions.')
                atomic[damage] = value
        for band, fields in zip(target_bands, target.fields):
            percentages = {atomic[damage] for damage in band}
            if len(percentages) != 1:
                raise ValueError('The destination combines damage bands whose source percentages differ; an explicit choice is required.')
            updates[fields[ti].key] = next(iter(percentages))
    for fields in target.fields:
        if sum(updates[f.key] for f in fields) > 100:
            raise ValueError('The converted COM action percentages would exceed 100.')
    return updates


def transfer(sd, td, source_fields, target_fields, sv, source_data, write, add, check):
    """Write complete lossless groups into the private conversion only.

    Unpaired menus, added/removed actions, flattened trees, differing native
    banks and lossy condition merges remain explicit review dependencies.
    Missing moves are independently reported by the moveset converter; COM
    mapping cannot authorize import of a missing move or animation.
    """
    from koctool.model.wrestler_import_conversion import situations
    legacy, modern = (td, sd) if sd.modern else (sd, td)
    lf, mf = (target_fields, source_fields) if sd.modern else (source_fields, target_fields)
    _, lg = menus(legacy, lf.values())
    modern_situations, mg = menus(modern, mf.values())
    if len(lg) != 113 or len(mg) != 117:
        add('COM logic', None, 'Native menu layout', 'Blocked', None,
            'The COM menus differ from the compared Red/Green and KOC2 layouts.')
        return
    move_slots = situations(legacy, modern)
    move_slots.update({-1: 39, -2: 45})  # The fixed tie-up and German clutches.
    move_slots.update({206 + i: 159 + i for i in range(5)})  # Pick-up clutches.
    names = {}
    for s in modern_situations:
        for i, first in enumerate(s.groups):
            names[first] = s.label + (' / ' + s.variants[i] if s.variants else '')
    queue = list(ROOTS)
    visited = {}; destinations = set(); source_seen = set(); target_seen = set()
    for old, new in queue:
        check()
        if old in visited:
            if visited[old] != new:
                raise ValueError('Ambiguous native COM child mapping.')
            continue
        if new in destinations:
            raise ValueError('Several native COM groups map to the same destination.')
        visited[old] = new; destinations.add(new)
        left, right = lg[old], mg[new]
        pairs = action_pairs(left, right, move_slots)
        name = names.get(new, right.label)
        for li, mi in pairs.items():
            lc, mc = left.actions[li].next_group, right.actions[mi].next_group
            if lc is not None and mc is not None:
                names.setdefault(mc, f'{name} / {right.actions[mi].label}')
                queue.append((lc, mc))
        source, target = (right, left) if sd.modern else (left, right)
        source_seen.add(source.first); target_seen.add(target.first)
        if len(pairs) != len(left.actions) or len(pairs) != len(right.actions):
            missing_old = [a.label for i, a in enumerate(left.actions) if i not in pairs]
            missing_new = [a.label for i, a in enumerate(right.actions) if i not in pairs.values()]
            detail = (f'{len(pairs)} corresponding actions. '
                      f'Red/Green unmatched: {", ".join(missing_old) or "none"}. '
                      f'KOC2 unmatched: {", ".join(missing_new) or "none"}. ')
            if old in (386, 392, 398, 404, 410, 416):
                detail += 'Legacy chooses whether to taunt, then which taunt; KOC2 stores one flat choice. The probabilities need a tree conversion.'
            else:
                detail += 'Added/removed choices need an explicit distribution; destination template percentages are not copied.'
            add('COM logic', source.first, name, 'Blocked', target.first, detail)
            continue
        actions = {j: i for i, j in pairs.items()} if sd.modern else pairs
        try:
            if not sd.modern:
                for fields in source.fields:
                    for f in fields:
                        if len({replace(f, locations=(loc,)).read(source_data) for loc in f.locations}) > 1:
                            raise ValueError('The two legacy COM banks differ; one KOC2 bank cannot preserve both without mode routing.')
            updates = condition_values(source, target, actions, sv)
        except ValueError as exc:
            add('COM logic', source.first, name, 'Blocked', target.first, str(exc))
            continue
        for key, value in updates.items():
            write(key, value)
        add('COM logic', source.first, name, 'Copy', target.first,
            f'{len(updates)} percentages mapped by situation, action and damage condition. '
            'Combined damage bands are expanded, or merged only when equal. Move dependencies are checked separately.')
    for groups, seen, category in ((mg if sd.modern else lg, source_seen, 'Source COM logic'),
                                   (lg if sd.modern else mg, target_seen, 'Destination COM logic')):
        for first, group in groups.items():
            if first not in seen:
                modern_side = (category == 'Source COM logic') == sd.modern
                label = names.get(first, group.label) if modern_side else group.label
                add(category, first if category == 'Source COM logic' else None,
                    label, 'Blocked', first if category == 'Destination COM logic' else None,
                    'No verified counterpart for this decision menu or branch. Its percentages require an explicit mapping.')
