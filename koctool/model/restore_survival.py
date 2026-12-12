"""Editable Pancrase singles opponents and the guarded Survival route switch.

Rows in file2013 are pairs at +0000 followed by five 512-word arrays. Course
6 is suppressed at EE 1C2F94. Keep the separate Tag-mode exclusion intact.
The original route has no opponents, so enablement requires a populated pool
that cannot run dry under its retained difficulty/progression matrix.
"""
import struct
from collections import Counter
from functools import lru_cache
from itertools import combinations_with_replacement
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.survival_opponents import read as opponents, RANKS

FILE, DIFFICULTY, COURSE = 2013, 2402, 6
GATE = 0x1C2F94
GUARDS = {
    0x1C2F6C:0x8F82A8D8, 0x1C2F70:0x24040003, 0x1C2F74:0x80430001,
    0x1C2F78:0x14640003, 0x1C2F7C:0x0000902D, 0x1C2F80:0x2662FFFA,
    0x1C2F84:0x2C520002, 0x1C2F88:0x3A620006, 0x1C2F8C:0x24030007,
    0x1C2F90:0x16630017,
    # Retained finals rank threshold and maximum rounds, used by readiness.
    0x1BF114:0x28420005, 0x1BCBD4:0x24050003,
    0x1BCC04:0x24020005, 0x1BCC18:0x24020004,
}


def enabled(executable):
    from koctool.model import survival_paths
    for address, expected in GUARDS.items():
        if survival_paths.START <= address < survival_paths.END:continue
        if struct.unpack_from('<I',executable,executable_offset(executable,address,4))[0] != expected:
            raise ValueError('The Survival Road progression has a custom modification.')
    return survival_paths.flags(executable)[5] == 0


def set_enabled(executable, value):
    from koctool.model import survival_paths
    if type(value) is not bool:raise ValueError('Invalid Survival Road setting.')
    enabled(executable)
    return survival_paths.configure(executable,{6:0 if value else None})


def rounds(data):
    """The native matrix is 8 courses x 5 rounds x 5 difficulty columns."""
    try:
        rows=data.rstrip(b'\0\r\n').decode('cp932').splitlines()
        grid=[line.split('\t') for line in rows]
    except UnicodeError as exc:raise ValueError('The Survival difficulty table is not recognized.') from exc
    if len(grid)!=40 or any(len(row)!=5 for row in grid):
        raise ValueError('The Survival difficulty table is not recognized.')
    course=grid[(COURSE-1)*5:COURSE*5]
    if any(c not in RANKS for row in course for text in row for c in text):
        raise ValueError('A Pancrase difficulty uses an unknown opponent rank.')
    return tuple(tuple(tuple(RANKS.index(c)+1 for c in row[level]) for row in course if row[level])
                 for level in range(5))


@lru_cache(maxsize=16)
def readiness(rows, difficulty):
    """Prove every possible random draw retains a next opponent.

    Distinct single opponents cannot eliminate each other. Account for both
    player-ID slots checked by the native filter, then enumerate rank-count
    states across every round at each difficulty, rather than trusting a
    non-empty list or choosing a favourable draw order.
    """
    levels=rounds(difficulty)
    all_rows=rows
    pancrase=tuple(r for r in rows if r.path==COURSE)
    groups={}
    for row in pancrase:groups.setdefault(row.first,[]).append(row)
    if any(len({r.rank for r in group})!=1 for group in groups.values()):
        return 'Give each Pancrase wrestler one rank before enabling the route.'
    rows=tuple(r for r in pancrase if not any(r.conditions))
    if not rows:return 'Add Pancrase opponents in the Survival Mode Editor before enabling this route.'
    groups={}
    for row in rows:groups.setdefault(row.first,[]).append(row)
    players={-1}|{r.first for r in rows}|{r.second for r in rows if r.second>=0}
    possible_counts=set()
    for pair in combinations_with_replacement(players,2):
        excluded=set(pair)-{-1}
        counts=Counter(group[0].rank for first,group in groups.items()
                       if first not in excluded and any(r.second not in excluded for r in group))
        possible_counts.add(tuple(counts[rank] for rank in range(1,7)))
    for level,sequence in enumerate(levels,1):
        if not sequence:return f'Difficulty {level} has no Pancrase rounds in this project.'
        for available in possible_counts:
            states={available}
            for number,allowed in enumerate(sequence,1):
                following=set()
                for remaining in states:
                    choices=[rank for rank in allowed if remaining[rank-1]>0]
                    if not choices:
                        needed='/'.join(RANKS[rank-1] for rank in allowed)
                        return (f'Add more rank {needed} opponents: difficulty {level}, round {number} '
                                'can run out after earlier draws or the player’s selection.')
                    for rank in choices:
                        new=list(remaining);new[rank-1]-=1;following.add(tuple(new))
                states=following
    # Finals ignore path and draw rank E/S globally. Up to five matches remain.
    # Reserve finalists that no possible preliminary draw can eliminate.
    prelim_ranks={rank for sequence in levels for allowed in sequence for rank in allowed}
    used={r.first for r in pancrase if r.rank in prelim_ranks}
    finalists={}
    for row in all_rows:
        if row.rank>=5 and not any(row.conditions) and row.first not in used:
            finalists.setdefault(row.first,[]).append(row)
    players={-1}|set(finalists)|{r.second for group in finalists.values() for r in group if r.second>=0}
    for pair in combinations_with_replacement(players,2):
        excluded=set(pair)-{-1}
        count=sum(first not in excluded and any(r.second not in excluded for r in group)
                  for first,group in finalists.items())
        if count<5:
            return ('Keep more rank E/S opponents for the shared finals: at least five distinct first wrestlers '
                    'must remain eligible after preliminary matches and both player selections.')
    return None
