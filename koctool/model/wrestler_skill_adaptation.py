"""Explicit cross-generation skill choices. Every approximation is reported."""
import re

LEGACY_EFFECTS = {
    'グリーンボーイ': 'スター性', 'グラウンドテクニック': '熟練の妙技',
    'リングマスター': '集中力', '鮮血の悪魔': '流血', '凶器の悦楽': '残忍',
    'タッグ屋': '熟練の妙技', 'シャイニング': '一撃必殺', '業師': '熟練の妙技',
    'ハードコア': '残忍', 'パニッシャー': '一撃必殺', 'まむし': '根性',
    '仁王立ち': 'タフ', '切り返し': '反撃', '光りを消す男': '集中力',
    '魂のエール': '魂の咆哮', '血の契約': '根性', '独裁者': '残忍',
    '鬼門の一回戦': '大穴', '鬼門の決勝戦': '大本命', 'g1男': 'お祭り男',
}
MODERN_EFFECTS = {'魂の咆哮': '魂のエール'}


def transfer(sd, td, sv, sf, tf, write, add):
    from koctool.model.wrestler_import_conversion import named, normal, skill_name
    entries = []
    if not sd.modern:
        for i in range(3):
            code = sv[f'skill.extra.{i}']
            if code:
                label = dict(sd._options['special']).get(code)
                if label is None:raise ValueError('Unknown native special-skill code.')
                entries.append((code, skill_name(label), 1))
        code = sv['skill.extra.3']
        for label in sd.legacy_menu.components(code):
            text = normal(label)
            if text in ('なし', 'none'):continue
            match = re.fullmatch(r'(.*?)\s*lv\s*(\d+)', text)
            entries.append((code, skill_name(match[1] if match else text), int(match[2]) if match else 1))
        grouped = {'match_skill': [], 'mode_skill': []}
        for code, name, level in entries:
            if name.startswith('バクダン('):
                body = {'首': 8, '腕': 9, '腰': 10, '足': 11}
                part = name.removeprefix('バクダン(').removesuffix(')')
                if part not in body:raise ValueError('Unknown legacy Bomb injury.')
                write(f'skill.{body[part]}', 2)
                add('Special skills', code, name, 'Adapt', 2, 'Use Weak durability for this body region, as requested.')
                continue
            equivalent = MODERN_EFFECTS.get(name, name)
            found = [(kind, named(td._options[kind], equivalent)) for kind in grouped]
            found = [(kind, value) for kind, value in found if value is not None]
            if len(found) != 1:raise ValueError(f'No defined skill adaptation for {name}.')
            kind, value = found[0]
            grouped[kind].append((code, name, value))
            if level != 1 or equivalent != name:
                add('Special skills', code, name, 'Adapt', value,
                    f'Use {equivalent} at destination native strength; source level {level} is not independently adjustable.')
        for kind, keys in (('match_skill', ('skill.16', 'skill.17', 'skill.18')), ('mode_skill', ('skill.14',))):
            unique = list(dict.fromkeys(value for _, _, value in grouped[kind]))
            for i, key in enumerate(keys):write(key, unique[i] if i < len(unique) else 0)
            for code, name, value in grouped[kind]:
                kept = value in unique[:len(keys)]
                add('Special skills', code, name, 'Reuse' if kept else 'Adapt', value if kept else None,
                    'Use the corresponding destination effect.' if kept else
                    'Destination skill slots are full. Preserve earlier source selections; this additional effect has no remaining slot.')
        write('skill.12', 1)
        add('Skills', None, 'Movement speed', 'Adapt', 1, 'Use Normal speed; Red/Green has no separate movement-speed setting.')
        add('Skills', sv['skill.13'], 'Recovery count', 'Adapt', None,
            'Use II recovery behavior with the copied health-recovery skill; II has no separate recovery-count field.')
    else:
        choices = [(c, skill_name(n)) for c, n in td._options['special'] if c]
        for key in ('skill.14', 'skill.16', 'skill.17', 'skill.18'):
            code = sv[key]
            if not code:continue
            name = skill_name(dict(sf[key].options)[code])
            equivalent = LEGACY_EFFECTS.get(name, name)
            value = named(choices, equivalent)
            if value is None:raise ValueError(f'No defined skill adaptation for {name}.')
            entries.append((code, name, value))
            if equivalent != name:
                add('Special skills', code, name, 'Adapt', value,
                    f'Closest available legacy effect: {equivalent}. Activation and strength follow Red/Green.')
        unique = list(dict.fromkeys(v for _, _, v in entries))
        desired = {dict(choices)[v] for v in unique}
        composites = []
        for code, _ in td._options['composite']:
            components = set()
            for label in td.legacy_menu.components(code):
                label = normal(label)
                if label in ('なし', 'none'):continue
                components.add(skill_name(re.sub(r'\s*lv\s*\d+$', '', label)))
            if components.issubset(desired):composites.append((len(components), -code, code, components))
        _, _, composite, covered = max(composites) if composites else (0, 0, named(td._options['composite'], 'なし'), set())
        if composite is None:raise ValueError('The legacy empty composite is absent.')
        if len(unique) <= 3:composite = named(td._options['composite'], 'なし'); covered = set()
        remaining = [v for v in unique if dict(choices)[v] not in covered]
        write('skill.extra.3', composite)
        for i in range(3):write(f'skill.extra.{i}', remaining[i] if i < len(remaining) else 0)
        for code, name, value in entries:
            kept = value in remaining[:3] or dict(choices)[value] in covered
            add('Special skills', code, name, 'Reuse' if kept else 'Adapt', value if kept else None,
                'Use the corresponding native legacy effect.' if kept else
                'All legacy skill slots are occupied. Preserve preceding effects; this additional effect cannot fit.')
        value = max(tf['skill.13'].minimum, min(8, tf['skill.13'].maximum))
        write('skill.13', value)
        add('Skills', None, 'Recovery count', 'Adapt', value, 'Use a legacy recovery count of 8; II has no independent recovery-count setting.')
        add('Skills', sv['skill.12'], 'Movement speed', 'Adapt', None,
            'Use legacy engine movement speed, which is not independently configurable.')

