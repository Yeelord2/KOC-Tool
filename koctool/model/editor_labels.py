"""English screen captions shared by the wrestler and text editors.

Verified against native artwork:
II KC2FIRE.000 file1672.tm2 (Skill), file1673.tm2 (settings), file1678.tm2
(Parameter); Red KOC1DATA.BIN file121.piw; Green KOC2DATA.BIN file89.piw.
These captions describe controls; they do not replace editable ISO strings.
"""
PARAMETER_HEADINGS = ('OFFENSE', 'DEFENSE')
OFFENCE = ('Strikes', 'Kicks', 'Throws', 'Joint Locks', 'Chokeholds', 'Raw Power',
           'Explosive Power', 'Arm Strength', 'Technique', 'Rough Fighting', 'Vale Tudo')
DEFENCE = ('Strikes', 'Kicks', 'Throws', 'Joint Locks', 'Chokeholds', 'Aerial Moves',
           'Slams', 'Lariats', 'Technique', 'Rough Fighting', 'Vale Tudo')
# Legacy artwork says tsuki (punches) and sougou (mixed martial arts).
LEGACY_PARAMETERS = (('Punches',) + OFFENCE[1:-1] + ('Mixed Martial Arts',),
                     DEFENCE[:-1] + ('Mixed Martial Arts',))
SKILLS = ('Number of Soul Buttons', 'Critical', 'Health Recovery', 'Health Recovery (Bleeding)',
          'Breathing Technique', 'Breathing Technique (Bleeding)', 'Mental Strength', 'Mental Strength (Bleeding)',
          'Neck Durability', 'Arm Durability', 'Lower Back Durability', 'Leg Durability',
          'Movement Speed', 'Ring Post Climbing', 'Mode Special Skill', 'Match Special Skills',
          'Setting 1', 'Setting 2', 'Setting 3')
# Shared captions follow II; legacy-only fields keep their own identities.
LEGACY_SKILLS = SKILLS[:12] + ('Ring Post Climbing', 'Recovery Count')
CRITICAL_OPTIONS = tuple(enumerate(('None', 'Finisher', 'Suplex', 'Power',
                                   'Technical', 'Striking', 'Submission')))
II_SKILL_OPTIONS = {1: CRITICAL_OPTIONS,
    **{i: ((2, 'Slow'), (1, 'Normal'), (0, 'Fast')) for i in (2, 3)},
    **{i: ((2, 'Poor'), (1, 'Normal'), (0, 'Good')) for i in (4, 5)},
    **{i: ((2, 'Weak'), (1, 'Normal'), (0, 'Strong')) for i in (6, 7)},
    **{i: ((2, 'Low'), (1, 'Normal'), (0, 'High'), (3, 'Bomb')) for i in (8, 9, 10, 11)},
    12: ((0, 'Slow'), (1, 'Normal'), (2, 'Fast')),
    13: ((0, 'Cannot Climb'), (1, 'Can Climb'), (2, 'Jump Up'), (3, 'Run Up')),
}
# Only translate known native generic labels. Custom names remain intact.
GENERIC_SKILL_TEXT = {
    '\u306a\u3057': 'None', '\u5fc5\u6bba': 'Finisher',
    '\u30b9\u30fc\u30d7\u30ec\u30c3\u30af\u30b9': 'Suplex',
    '\u30d1\u30ef\u30fc': 'Power', '\u30c6\u30af\u30cb\u30ab\u30eb': 'Technical',
    '\u6253\u6483': 'Striking', '\u30b5\u30d6\u30df\u30c3\u30b7\u30e7\u30f3': 'Submission',
    '\u5f31\u3044': 'Weak', '\u666e\u901a': 'Normal', '\u5f37\u3044': 'Strong',
    '\u4e0b\u624b': 'Poor', '\u4e0a\u624b\u3044': 'Good',
    '\u9045\u3044': 'Slow', '\u901f\u3044': 'Fast',
    '\u767b\u308c\u306a\u3044': 'Cannot Climb', '\u767b\u308c\u308b': 'Can Climb',
    '\u98db\u3073\u4e57\u308a': 'Jump Up',
}
def english_skill_text(text):
    return GENERIC_SKILL_TEXT.get(text, text)
def english_skill_options(options):
    return tuple((code, english_skill_text(label)) for code, label in options)
