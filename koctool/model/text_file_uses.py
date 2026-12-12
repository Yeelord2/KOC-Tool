"""Where else the tool uses each of Game Text's text files (the user, 2026-10-23: "which files in this list have been
reference in other parts of the tool. Example file2001.koctext would probably be used in the Promotion screen"), for
the Text files list: a file's contents named where the disc scan only knew its layout ("KOC text table records" →
"Promotion names · Regular roster"), and on its hover the pages that read or edit it and the Game Text sections that
show it too. Traced from the pages' and models' own reads (2026-10-23); size-only reads are marked as such.

``uses(serial, number)`` → (contents or None, ((page, what, edited), ...), (Game Text section, ...)).
"""

E, R = True, False

_II = {
    1442: ('Shared menus and edit text', (('Wrestlers', 'profile and skill option labels', R),)),
    1446: (None, (('Unlocks & Hidden', 'captions rewritten by the Pancrase / title match restores', E),)),
    1449: ('Edit menu labels', (('Edit Mode Parts', 'the part lists\' group names', R),)),
    1451: ('Move menu situations', (('Wrestlers', 'move menu situations, Add move', R), ('KOC Porter', 'moves', R))),
    1452: ('COM logic labels', (('Wrestlers', 'COM logic labels', R),)),
    1453: ('Sample wrestlers\' names and availability', (('Wrestlers', 'sample wrestlers\' names and availability', E),
                                                        ('Unlocks & Hidden', 'sample wrestlers\' unlock flags', R))),
    1454: ('Voice names', (('Wrestlers', 'Voice 1 / Voice 2 choices', R),)),
    2000: ('Wrestler database · Regular roster', (
        ('Wrestlers', 'the regular roster', E), ('Promotions', 'members and their order', E),
        ('Edit Mode Parts', 'created-wrestler room', E), ('Unlocks & Hidden', 'wrestlers\' unlock flags', R),
        ('KOC Porter', 'wrestler import', E))),
    2001: ('Promotion names · Regular roster', (
        ('Promotions', 'names, logos, availability and order', E), ('Wrestlers', 'promotion names', R),
        ('Unlocks & Hidden', 'promotions\' unlock flags', R), ('KOC Porter', 'destination promotions', R))),
    2002: (None, (('Edit Mode Parts', 'save size check (its length only)', R),)),
    2003: ('Stored copy of file2019 (every build writes it the same)', ()),
    2004: ('Stored copy of file2021 (every build writes it the same)', ()),
    2005: ('Stored copy of file2020 (every build writes it the same)', ()),
    2006: ('Wrestler database · Sample wrestlers', (
        ('Wrestlers', 'the sample wrestlers', E), ('Promotions', 'members and their order', E),
        ('Unlocks & Hidden', 'unlock flags', R))),
    2009: ('Move names (Move Edit)', (
        ('Wrestlers', 'move names (Add move appends)', E), ('KOC Porter', 'move transfer', E),
        ('Unlocks & Hidden', 'Move Edit gates', R))),
    2011: ('Edit Mode part catalogue', (
        ('Edit Mode Parts', 'part names, links, masks and palettes', E), ('Unlocks & Hidden', 'part unlock flags', E),
        ('Title Matches', 'belt names', R), ('Match Rules', 'belt names', R), ('KOC Porter', 'parts', E))),
    2012: ('Runtime move names', (('Wrestlers', 'Add move', E), ('KOC Porter', 'move transfer', E))),
    2015: ('Name entry dictionary (readings and words)', (('Unlocks & Hidden', 'password check (Hidden Content)', R),)),
    2016: ('Name entry characters', (('Unlocks & Hidden', 'password check (Hidden Content)', R),)),
    2017: ('Stored copy of file2000 (every build writes it the same)', ()),
    2018: ('Promotion names · Survival Road', (
        ('Promotions', 'names, logos, availability and order', E), ('Wrestlers', 'promotion names', R),
        ('Unlocks & Hidden', 'promotions\' unlock flags', R))),
    2019: ('Wrestler database · Match Maker', (
        ('Wrestlers', 'the Match Maker roster', E), ('Promotions', 'members and their order', E),
        ('Match Maker', 'pool wrestlers\' names', R), ('Unlocks & Hidden', 'unlock flags', R))),
    2020: ('Wrestler database · Survival Road', (
        ('Wrestlers', 'the Survival Road roster', E), ('Promotions', 'members and their order', E),
        ('Survival', 'opponents and their availability', E), ('Edit Mode Parts', 'created-wrestler room', E),
        ('Unlocks & Hidden', 'unlock flags', R))),
    2021: ('Promotion names · Match Maker', (
        ('Promotions', 'names (a rename also renames them in files 2798-2805), logos, availability and order', E),
        ('Match Maker', 'promotion names', R), ('Wrestlers', 'promotion names', R),
        ('Unlocks & Hidden', 'promotions\' unlock flags', R))),
    2030: ('Developers\' move list', (('Unlocks & Hidden', 'developers\' Moves tab', R),)),
    2031: ('Commentary and voice script', (('Unlocks & Hidden', 'developers\' Sounds tab', R),
                                           ('Promotions', 'コール: the calls\' names', R))),
    2397: (None, (('Unlocks & Hidden', 'Secret Shop items', E),)),
    2398: (None, (('Unlocks & Hidden', 'Secret Shop categories', R),)),
    2401: ('Secret Shop courses', (('Unlocks & Hidden', 'Secret Shop courses', R),)),
    2798: ('Match Maker promotion lookups', (('Promotions', 'renamed with file2021\'s promotions', E),)),
    2830: ('Fallback title sets', (('Match Rules', 'fallback title-set names', R),)),
}
for _n in range(2404, 2424):
    _kind = 'Singles' if _n < 2413 else 'Tag' if _n < 2422 else 'Final'
    _II[_n] = (f'Survival Road rules · {_kind}', (('Survival', 'rules', E), ('Match Rules', 'Survival Mode tab', E)))
_II[2410] = (_II[2410][0], _II[2410][1] + (('Referees', 'the Pancrase route\'s referee', E),
                                           ('Unlocks & Hidden', 'Enable Pancrase Referee', E)))
for _n in range(2799, 2806):
    _II[_n] = (f'Match Maker scenario {_n - 2798} groups', (
        ('Match Maker', 'group quotas', E), ('Promotions', 'promotions per scenario (renamed with file2021\'s)', E)))
for _n in range(2807, 2814):
    _II[_n] = (None, (('Match Maker', 'shows: names, objectives, venues, matches', E),))
for _n in range(2814, 2822):
    _II[_n] = ('Match Maker show rules', (('Match Rules', 'Match Maker show rule sets', E),))
for _n in range(2831, 2838):
    _II[_n] = ('Match Maker titles', (('Match Maker', 'titles: starting champions and flags', E),
                                      ('Match Rules', 'title-set names', R)))
for _n in range(2838, 2846):
    _II[_n] = ('Match Maker title rules', (('Match Rules', 'Match Maker title rule sets', E),))
for _n in range(2887, 2894):
    _II[_n] = ('Match Maker advice index', (('Match Maker', 'advice index (read-only)', R),))


def _legacy(roster, names, scenario_rosters, scenario_names, moves, menu, logic, catalogue, save, shows, choices):
    table = {
        roster: ('Wrestler database · Regular roster', (
            ('Wrestlers', 'the regular roster', E), ('Promotions', 'members and their order', E),
            ('KOC Porter', 'wrestler import', E), ('Unlocks & Hidden', 'unlock flags', R),
            ('Edit Mode Parts', 'head faction groups', R))),
        names: ('Promotion names · Regular roster', (
            ('Promotions', 'names, logos, availability and order', E), ('Wrestlers', 'promotion names', R),
            ('Edit Mode Parts', 'faction captions', R), ('Unlocks & Hidden', 'promotions\' unlock flags', R))),
        save: (None, (('Edit Mode Parts', 'save size check (its header only)', R),)),
        moves: ('Move catalogue', (('Wrestlers', 'moves and their preview', R), ('KOC Porter', 'taunts appended', E))),
        moves + 1: ('Move kinds', (('Wrestlers', 'move kinds', R),)),
        moves + 2: ('Move menu rows', (('Wrestlers', 'move menu rows', R),)),
        menu: ('Shared menus and edit text', (('Wrestlers', 'option labels', R),)),
        catalogue: ('Edit Mode part catalogue', (
            ('Edit Mode Parts', 'part names and settings', E), ('Unlocks & Hidden', 'part unlock flags', E),
            ('KOC Porter', 'parts', E))),
        scenario_names: ('Promotion names · Trial Road', (
            ('Promotions', 'names, logos, availability and order', E), ('Wrestlers', 'promotion names', R),
            ('Unlocks & Hidden', 'promotions\' unlock flags', R))),
    }
    for n in logic:
        table[n] = ('COM logic', (('Wrestlers', 'COM logic', R),))
    for n in scenario_rosters:
        table[n] = ('Wrestler database · Trial Road', (
            ('Wrestlers', 'a Trial Road roster', E), ('Promotions', 'members and their order', E),
            ('Unlocks & Hidden', 'unlock flags', R), ('Edit Mode Parts', 'head faction groups', R)))
    for n in shows:
        table[n] = ('Trial Road show names', (('Trial Road', 'show names', E),))
    for n in choices:
        table[n] = ('Trial Road choices', (('Trial Road', 'the choices\' labels', R),))
    return table


_RED = _legacy(4, 7, (23, 25, 27, 29), 31, 9, 12, (17, 18), 22, 8, (*range(861, 865), *range(947, 951)),
               (865, 874, 879, 888, 893, 902, 907, 912, 917, 930))
_GREEN = _legacy(5, 8, (25, 27, 29, 31, 33, 35), 37, 10, 13, (19, 20), 24, 9,
                 (*range(1147, 1153), *range(1271, 1277)), (1153, 1166, 1173, 1186, 1193, 1206, 1213, 1220, 1227, 1246))

# Game Text's own other sections showing a file's text too (its Text files rows are the same text)
_SECTIONS = {
    'SLPM_656.02': {**{n: ('Menu Text',) for n in (1444, 1446, 1449)}, 1442: ('Menu Text', 'OPTION TEXT'),
                    **{n: ('OPTION TEXT',) for n in (1451, 1452, 1454, 2009)},
                    **{n: ('Mode Text',) for n in (1456, 2397, 2398, 2399, 2400, 2902, *range(2806, 2814),
                                                     *range(2854, 2886))}},
    'SLPM_651.76': {12: ('Menu Text', 'OPTION TEXT'), **{n: ('OPTION TEXT',) for n in (9, 10, 11, 17, 18)},
                    **{n: ('Mode Text',) for n in range(795, 810)}},
    'SLPM_652.06': {13: ('Menu Text', 'OPTION TEXT'), **{n: ('OPTION TEXT',) for n in (10, 11, 12, 19, 20)},
                    **{n: ('Mode Text',) for n in range(1108, 1129)}},
}
_TABLES = {'SLPM_656.02': _II, 'SLPM_651.76': _RED, 'SLPM_652.06': _GREEN}

# What the files no other page uses hold, read from their text (2026-10-23, the user: "break down every single
# .koctext file"), where the disc scan only knew the layout ("Plain text", "Binary data · …").
_CONTENTS = {
    'SLPM_656.02': {1455: 'Entrance theme names', 2002: 'Faction names', 2033: 'Wrestler appearance list (ID, name, '
                    'appearance, number)', 2050: 'Motion names', 2051: 'Motion groups',
                    2886: 'Match Maker advice index (set 0: not read)'},
}


def _legacy_contents(factions, venues, title, credits, icons, icon_text, dictionary, characters, moves_bin, moves,
                     scenarios, schedules, branching, partner, evaluation, mothers, manual, rosters, groups, menus,
                     commentary):
    names = {}
    for n in factions:
        names[n] = 'Faction names'
    names.update({venues: 'Venue names', title: 'Title (one string behind a header)', icon_text: 'HDD install title '
                  'information (info.sys)', dictionary: 'Name entry dictionary (readings and words)', characters:
                  'Name entry characters', moves_bin: 'Move names', moves: 'Move names (list)'})
    for n in credits:
        names[n] = 'Staff credits'
    for n in icons:
        names[n] = 'Memory card icon names'
    for n, scenario in zip(schedules, scenarios):
        names[n] = f'Trial Road schedule messages · {scenario}'
    for n, scenario in zip(branching, scenarios):
        names[n] = f'Trial Road schedule messages (branching) · {scenario}'
    for n, scenario in zip(rosters, scenarios):
        names[n] = f'Trial Road wrestlers · {scenario}'
    for n, scenario in zip(groups, scenarios):
        names[n] = f'Trial Road factions · {scenario}'
    for n in partner:
        names[n] = 'Trial Road partner / opponent choice messages'
    for n in evaluation:
        names[n] = 'Trial Road match evaluations'
    for n in mothers:
        names[n] = 'Trial Road advice opening'
    for n in manual:
        names[n] = 'Trial Road advice'
    names.update(zip(menus, ('Trial Road title menu', 'Trial Road menu descriptions', 'Trial Road training '
                             'descriptions', 'Trial Road items', 'Trial Road item messages', 'Trial Road item '
                             'refusals', 'Trial Road item descriptions', 'Trial Road secret screen messages',
                             'Trial Road secret screen pages')))
    names.update(zip(commentary, ('Commentary voice test lines', 'Commentary voice test clip labels',
                                  'Commentary move names (no reader found)', 'Commentary wrestler names (no reader found)',
                                  'Fighting styles (no reader found)')))
    return names


_RED_SCENARIOS = ('Major Conquest New Japan', 'Major Conquest All Japan', 'Stop the VT', 'Top of Junior')
_CONTENTS['SLPM_651.76'] = _legacy_contents(
    (6,), 8, 14, (16,), (32,), 42, 43, 44, 250, 264, _RED_SCENARIOS, range(810, 814), range(818, 822),
    range(826, 829), range(829, 832), (832,), range(833, 845), range(845, 849), range(849, 853),
    (1031, 1032, 1033, 1034, 1036, 1037, 1038, 1039, 1040), (1078, 1079, 1080, 1081, 1082))
_CONTENTS['SLPM_652.06'] = _legacy_contents(
    (7,), 9, 15, (17, 18), (38, 39), 49, 50, 51, 251, 265, _RED_SCENARIOS + ('NOAH', 'ZERO-ONE'), range(1053, 1059),
    range(1065, 1071), range(1077, 1083), range(1083, 1089), (1089,), range(1090, 1108), range(1129, 1135),
    range(1135, 1141), (1397, 1398, 1399, 1400, 1402, 1403, 1404, 1405, 1406), (1460, None, None, 1461, 1462))
_CONTENTS['SLPM_652.06'].pop(None, None)


def uses(serial, number):
    """(contents or None, ((page, what, edited), ...), (Game Text section, ...)) for file ``number``."""
    contents, pages = _TABLES.get(serial, {}).get(number, (None, ()))
    return contents or _CONTENTS.get(serial, {}).get(number), pages, _SECTIONS.get(serial, {}).get(number, ())


# Copies the game never loads (Match Maker's scenario-0 shows file: scenario 1's, model.match_maker loads 1-7)
UNREAD_COPIES = {'SLPM_656.02': frozenset({2806})}


def elsewhere(serial, number):
    """Whether another page reads or edits file ``number`` (or the game never loads it): Mode text leaves it to them
    (the user, 2026-10-23: "If all the Match Maker files are referenced already in the match maker section, remove the
    files from the list on Mode text. Same for all other koctext files which are already referenced. Secret Shop
    included"); Text files still lists it."""
    return bool(uses(serial, number)[1]) or number in UNREAD_COPIES.get(serial, ())


def describe(serial, number):
    """The hover lines naming where else the file is used ('' for none)."""
    _, pages, sections = uses(serial, number)
    lines = [f'{page}: {what}' + (' (edited there)' if edited else '') for page, what, edited in pages]
    lines += [f'Game Text › {section}: the same text' for section in sections]
    return ('Also used on —\n' + '\n'.join(lines)) if lines else ''
