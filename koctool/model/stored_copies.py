"""KOC II's stored copies follow their regular databases, and its twin textures each other.

The disc holds byte-identical copies of the regular roster (file2000 → file2017), the Survival Road roster
(file2020 → file2005), the Match Maker roster (file2019 → file2003) and the Match Maker promotion names
(file2021 → file2004); no game code reading the copies was found. The editors do not list the copies:
whenever a project changes one of the regular files, its copy receives the same contents, so the two never
drift apart.

The Configuration screen's fourteen textures are on the disc twice as well, and the game reads both sets:
the main menu's Configuration (scene 7, EE 0012BAE0) loads the group at 05E3 and draws the portraits from
its 05E7 and the names from its 05EE (0012CFE8, 0012DC88); the settings screen of 001B9760 loads files
0B56-0B63 one by one and draws the same from 0B59 and 0B5F. A change to one that does not reach its twin
shows on one screen only, so the twins are kept the same. The promotion logos are on the disc three times,
each set read by screens of its own (``KOC2_LOGO_COPIES``).
"""

# Archive entry indices (file number - 1): regular file → its stored copy.
KOC2_COPIES = {1999: 2016, 2019: 2004, 2018: 2002, 2020: 2003}
# The files the editors hide (their file numbers).
HIDDEN_FILES = frozenset(index + 1 for index in KOC2_COPIES.values())
# The Configuration textures: entry of the 0B56 set → its twin in the 05E3 group (which is in another order).
KOC2_TWINS = {0x0B56: 0x05E3, 0x0B57: 0x05E4, 0x0B58: 0x05E5, 0x0B5B: 0x05E6, 0x0B59: 0x05E7, 0x0B5A: 0x05E8,
              0x0B62: 0x05E9, 0x0B63: 0x05EA, 0x0B5C: 0x05EB, 0x0B5D: 0x05EC, 0x0B5E: 0x05ED, 0x0B5F: 0x05EE,
              0x0B60: 0x05EF, 0x0B61: 0x05F0}
# The promotion logos, three times (2026-10-18): entries 0701-073E, read one by one as 0701 + the promotion's
# logo (EE 00127624, 0012A1D8, 00173ED0); the group at 073F (62 files, flag 62), which the logo picker ("SELECT
# COMPANY LOGO", EE 00174F18) loads whole and draws from (texture slot logo + 7, 00175128), as do the screens of
# 00176844 and 00178B24; and entries 0896-08D3, read one by one as 0896 + a logo (EE 001B7E04, 001C14AC,
# 001E0D08, 002826C4: four promotions' logos at once at 002824D0). A logo replaced in one set alone kept its
# old picture on the other sets' screens.
KOC2_LOGO_COPIES = {0x0701 + n: (0x073F + n, 0x0896 + n) for n in range(62)}
KOC2_LOGO_TWINS = {first: copies[0] for first, copies in KOC2_LOGO_COPIES.items()}     # (the picker's set)
# Every set of entries that hold one file: the Configuration pairs, the logos' threes.
KOC2_COPY_SETS = [*((first, second) for first, second in KOC2_TWINS.items()),
                  *((first, *copies) for first, copies in KOC2_LOGO_COPIES.items())]
KOC2_TWINS.update(KOC2_LOGO_TWINS)
_SETS = {entry: group for group in KOC2_COPY_SETS for entry in group}


def _for_copy(value):
    """A replacement given to a file's copy: the same bytes, without the original's file name (a saved project
    names each replacement by its file: the copy is saved under its own; two under one name refused the save,
    2026-10-18: "Duplicate replacement filename: file07CF.bin")."""
    if getattr(value, 'filename', ''):
        from dataclasses import replace
        return replace(value, filename='')
    return value


def _same(document, first, second):
    """Whether two entries are one file twice on this disc: the same size, storage and bytes. (Their
    blocks may differ: a file inside a group is stored without the padding a file of its own has.)"""
    entries = document.entries
    if first >= len(entries) or second >= len(entries):
        return False
    a, b = entries[first], entries[second]
    if (a.uncomp_size, a.comp_flag) != (b.uncomp_size, b.comp_flag):
        return False
    if a.comp_flag and a.block_size != b.block_size:
        return False
    size = a.block_size if a.comp_flag else a.uncomp_size
    data = document.data
    return data[a.offset:a.offset + size] == data[b.offset:b.offset + size]


def copies(document, index):
    """[the other entries that hold the file of entry ``index`` on this disc] (each one checked: the same
    bytes as it on the disc); [] for a file held once."""
    group = _SETS.get(index)
    if group is None or getattr(document, 'kind', None) != 'koc':
        return []
    return [other for other in group if other != index and _same(document, index, other)]


def twin(document, index):
    """The first entry that holds the file of entry ``index`` again on this disc, or None (``copies``: all)."""
    found = copies(document, index)
    return found[0] if found else None


def follow(document, before, after):
    """After an edit turned the replacements ``before`` into ``after``: give the copies of every entry the
    edit changed or reset the same (in place; returns ``after``). A copy the edit set itself is kept."""
    for index in set(before) | set(after):
        if before.get(index) is after.get(index):
            continue
        for other in copies(document, index):
            if before.get(other) is not after.get(other):
                continue
            if index in after:
                after[other] = _for_copy(after[index])
            else:
                after.pop(other, None)
    return after


def mirror(document, replacements):
    """Give each stored copy the replacement of its regular file (in place; returns ``replacements``).

    Only for an archive that holds the copies untouched on disc: the regular entry and its copy must have
    identical original payloads and allocations, so one replacement is valid for both.
    """
    if getattr(document, 'kind', None) != 'koc':
        return replacements
    entries = document.entries
    for source, copy in KOC2_COPIES.items():
        if source not in replacements or copy >= len(entries) or source >= len(entries):
            continue
        a, b = entries[source], entries[copy]
        if (a.block_size, a.uncomp_size, a.comp_flag) != (b.block_size, b.uncomp_size, b.comp_flag):
            continue
        data = document.data
        if data[a.offset:a.offset + a.block_size] != data[b.offset:b.offset + b.block_size]:
            continue
        replacements[copy] = _for_copy(replacements[source])
    # A file held several times with a replacement some of its copies lack (a project from before the copies
    # were kept together — the logos' third set came on 2026-10-18 —, or an edit that reached one only): they
    # all get it (the first set's, where several differ).
    for group in KOC2_COPY_SETS:
        given = [entry for entry in group if entry in replacements]
        if not given or len(given) == len(group):
            continue
        source = given[0]
        for entry in group:
            if entry not in replacements and _same(document, source, entry):
                replacements[entry] = _for_copy(replacements[source])
    return replacements
