"""KOC II: the ring announcer's call of each promotion, played as the wrestlers are introduced (the user,
2026-10-22: "there are call names for each the stables which are played during match introductions. I want this
to appear under the promotion logo. This to be editable too").

EE 0x3C2EC0 holds 19 rows of four u32, one row per regular-roster promotion ID 0-18 (names file 2001), one word
per ring announcer (the rules' リングアナ setting, settings byte 25: 田中秀和 · 仲田龍 · 木原文人 · オッキー沖田): the
zero-based KC2FIRE.AFS index of the ADX the game streams (ks / ns / fs / os####.adx). Only 22A300 reads it, with
no bounds check: ``table[row * 4 + announcer]``. Before that, 22A2A8 maps a promotion to the row it plays through
the 19 bytes at EE 0x3C2EA8 (0 1 2 0 4 4 4 7 8 9 8 11 12 11 14 15 16 17 18): 新日本Ｊｒ． plays 新日本プロレス's
call, バーニング and スターネス ノア's, 全日本Ｊｒ． 全日本プロレス's, 13 ZERO-ONE's; their own rows hold copies the
game never reads. The same map decides "the same company": no call plays when two sides map to one row.

The intro (231058 / 231084) calls 22A038, which calls only when every side has a company and all differ. A side's
company is its entrant's +18, filled by the match setup 19DB48 in every mode from the wrestler's descriptor (its
promotion when under 19, else none); Match Maker replaces it with 1CE898's scenario-group company (0-14 and 18;
15 with the Pancrase restore). So the stock game calls promotions 0-18 in every mode; from 19 on (フリー, 新規団体,
引退 and every added one) none has a row or a call — until all_modes (below) gives every ID up to CAPACITY its own.
(The first reading of this, 2026-10-22, missed 19DB48's write and took calls for Match Maker only.)
"""
import struct

from koctool.model.edit_text_catalogue import executable_offset

KOC2 = 'SLPM_656.02'
TABLE = 0x3C2EC0
REMAP = 0x3C2EA8
ROWS = 19
ARCHIVE = 'KC2FIRE.AFS'
ANNOUNCER_SETTING = 25      # the rules' ring announcer (survival_rules.LABELS): its choices in the table's order
ANNOUNCERS = ('田中秀和', '仲田龍', '木原文人', 'オッキー沖田')         # (as the disc has them)
PLAYED = frozenset((*range(15), 18))         # rows Match Maker's 1CE898 can give a side (other modes: any 0-18)


def supported(profile):
    return profile == KOC2


def announcers(exe):
    """The four ring announcers' names as the executable spells them (the rules' choices)."""
    from koctool.model.survival_rules import ADDRESSES
    names = []
    for address, fallback in zip(ADDRESSES[ANNOUNCER_SETTING], ANNOUNCERS):
        try:
            p = executable_offset(exe, address, 1)
            names.append(exe[p:exe.index(b'\0', p)].decode('cp932') or fallback)
        except (ValueError, UnicodeDecodeError):
            names.append(fallback)
    return tuple(names)


def table(exe):
    """((k, n, f, o), ...) for every promotion ID the executable has a call row for (capacity: 0-18 on the disc,
    0 to CAPACITY - 1 with all_modes): each announcer's KC2FIRE.AFS index (zero-based; 0 = no call). Row 19
    (フリー) is never read: (0, 0, 0, 0)."""
    p = executable_offset(exe, TABLE, ROWS * 16)
    rows = [struct.unpack_from('<4I', exe, p + 16 * row) for row in range(ROWS)]
    if is_all_modes(exe):
        rows.append((0, 0, 0, 0))
        q = executable_offset(exe, TABLE_HIGH, (CAPACITY - FIRST_HIGH_ROW) * 16)
        rows += [struct.unpack_from('<4I', exe, q + 16 * n) for n in range(CAPACITY - FIRST_HIGH_ROW)]
    return tuple(rows)


def remap(exe):
    """The row each promotion ID plays (22A2A8; NONE = no call): 0-18 on the disc, every ID up to the
    capacity with all_modes."""
    p = executable_offset(exe, REMAP, ROWS)
    rows = list(exe[p:p + ROWS])
    if is_all_modes(exe):
        q = executable_offset(exe, REMAP_HIGH, CAPACITY - ROWS)
        rows += list(exe[q:q + CAPACITY - ROWS])
    return tuple(rows)


def played_row(exe, stable):
    """The row promotion ``stable`` (a regular-roster ID) plays, or None (no call)."""
    rows = remap(exe)
    if not 0 <= stable < len(rows):
        return None
    row = rows[stable]
    return row if row != NONE and row < len(rows) else None


def sharing(exe, row):
    """The promotions (IDs) that play ``row``."""
    return tuple(stable for stable, played in enumerate(remap(exe)) if played == row)


def with_call(exe, row, announcer, index):
    """``exe`` with promotion ``row``'s call by ``announcer`` read from KC2FIRE.AFS entry ``index`` (that row
    alone: each promotion its own call, own_rows). A row past 18 needs all_modes first; 19 (フリー) has none."""
    if not 0 <= announcer < 4 or row == NONE or not 0 <= row < capacity(exe):
        raise ValueError('No such promotion call.' if row < ROWS or is_all_modes(exe) else
                         'Promotions past ID 18 have calls only once all_modes is applied.')
    if row < ROWS:
        address = TABLE + 16 * row + 4 * announcer
    else:
        address = TABLE_HIGH + 16 * (row - FIRST_HIGH_ROW) + 4 * announcer
    data = bytearray(exe)
    struct.pack_into('<I', data, executable_offset(exe, address, 4), index)
    return bytes(data)


# Each promotion its own call (the user, 2026-10-22: "Each stable to have their own unique call. I don't want shared
# calls. Example changing New Japan call name also changes New Japan Jr."): the remap made the identity, so every
# promotion 0-18 plays its own row (rows 3, 5, 6, 10 and 13 hold copies of the calls they played: nothing sounds
# different until one is changed). 22A2A8 is called only by 22A1D8 (a side's company, for 22A038 / 229EC8, the
# calls), so the one other effect is the one the user asks for: promotions that shared a call no longer count as
# one company — a call now plays when 新日本プロレス meets 新日本Ｊｒ．, ノア バーニング, and so on.
def own_rows(exe):
    """``exe`` with every promotion 0-18 playing its own call row."""
    data = bytearray(exe)
    p = executable_offset(exe, REMAP, ROWS)
    data[p:p + ROWS] = bytes(range(ROWS))
    return bytes(data)


def separate(exe):
    """Whether every promotion 0-18 plays its own row already."""
    return remap(exe)[:ROWS] == tuple(range(ROWS))


def grouped(exe):
    """``exe`` with the remap made from the calls themselves: each promotion plays its own row, except that
    promotions whose four calls are all the same count as one company (the first of them), as the disc has
    新日本プロレス and 新日本Ｊｒ． — so the same call is never heard twice in one match: no call when they meet (the
    user, 2026-10-22: "If groups have the same call name, do they get calls?"). Editing one promotion's call never
    changes another's (each its own row); the disc's own table gives the disc's own remap. NONE (フリー, 引退) kept."""
    rows, mapping = table(exe), list(remap(exe))
    first = {}
    for promotion, row in enumerate(rows):
        if promotion == NONE or mapping[promotion] == NONE:
            continue
        mapping[promotion] = first.setdefault(row, promotion)
    return with_remap(exe, mapping)


def routing_repairs(exe, count, retired=None):
    """Actual promotion IDs whose inherited no-company route needs repair.

    Older promotion insertions could leave Retired's NONE route on a normal
    promotion even after recordings were assigned. One such entrant suppresses
    every promotion announcement in the match (22A038), not just its own.
    """
    if not is_all_modes(exe):return ()
    if not 0<=count<=CAPACITY:raise ValueError('Promotion calls exceed their supported capacity.')
    rows,mapping=table(exe),remap(exe)
    repairs=[]
    for identity in range(count):
        if identity==NONE:continue
        if identity==retired:
            if mapping[identity]!=NONE:repairs.append(identity)
        elif mapping[identity]==NONE and any(rows[identity]):
            repairs.append(identity)
    return tuple(repairs)


def repair_routing(exe, count, retired=None):
    """Restore assigned calls while keeping Free and actual Retired silent."""
    repairs=routing_repairs(exe,count,retired)
    if not repairs:return exe
    mapping=list(remap(exe))
    for identity in repairs:mapping[identity]=NONE if identity==retired else identity
    return grouped(with_remap(exe,mapping))


def same_call(rows, promotion):
    """The promotions before ``promotion`` whose four calls are all its own (``rows``: each promotion's four
    entries, as they will be): the game counts them as one company."""
    return [other for other in range(len(rows)) if other != promotion and rows[other] == rows[promotion]]


def with_remap(exe, rows):
    """``exe`` with the promotions playing ``rows`` (the disc's again, once every call is the disc's): the first
    19 the game's own remap, any more (with all_modes) the block's."""
    rows = list(rows)
    data = bytearray(exe)
    p = executable_offset(exe, REMAP, ROWS)
    data[p:p + ROWS] = bytes(rows[:ROWS])
    if len(rows) > ROWS:
        if not is_all_modes(exe) or len(rows) > CAPACITY:
            raise ValueError('This executable has call rows for IDs 0-18 only.' if not is_all_modes(exe) else
                             f'Promotion calls cover IDs 0-{CAPACITY - 1}.')
        q = executable_offset(exe, REMAP_HIGH, CAPACITY - ROWS)
        data[q:q + len(rows) - ROWS] = bytes(rows[ROWS:])
    return bytes(data)


# EE 296D00 clamps speech / call streams below the music bank (sound_additions): an appended call needs the limit
# raised past it, or the game plays the last old sound instead.
STREAM_LIMIT = 0x197D0C         # (file offset: sltiu limit, addiu fallback)


def with_stream_limit(exe, last):
    """``exe`` streaming KC2FIRE.AFS entries up to ``last``."""
    limit, fallback = struct.unpack_from('<II', exe, STREAM_LIMIT)
    if limit >> 16 != 0x2CC3 or fallback >> 16 != 0x2402 or (fallback & 0xFFFF) != (limit & 0xFFFF) - 1:
        raise ValueError('Unsupported native speech-stream limit.')
    if last < (limit & 0xFFFF):
        return exe
    if last + 1 >= 0x8000:
        raise ValueError('KC2FIRE.AFS has no stream IDs left for another call.')
    out = bytearray(exe)
    struct.pack_into('<II', out, STREAM_LIMIT, 0x2CC30000 | (last + 1), 0x24020000 | last)
    return bytes(out)


# Calls for every promotion, in every mode (the user, 2026-10-22, asked whether added promotions' calls should play
# in Match Maker only or everywhere: "All modes"; of the free block the kactusken English patch also uses: "Don't
# worry about kactusken. Put it where it should be").
#
# Where a side's company comes from: the match setup 19DB48 (every mode: called by 1A1974, 1C6A70 and Match Maker's
# 1DE764, when the rules' Entrances setting, settings byte 28, is on) fills each entrant record (36 bytes at
# [gp-0x5FF0] + 36 × entrant) from the wrestler's descriptor in the roster in play (115C80: 64-byte records): +12
# its promotion (descriptor +11), +18 its promotion when under 19 (19DCB4 sltiu v0, v1, 19), else 255 (none). So
# the stock game calls promotions 0-18 in every mode already; Match Maker alone overrides +12 / +18 (1DE8A8, from
# 1CE898's scenario groups). An added promotion (ID 19 on) was 255: no call, and no call for the whole match.
# The patch:
#   19DCB4   sltiu v0, v1, CAPACITY: an entrant keeps its promotion up to the capacity (one word);
#   22A2A8   the remap made a bounded lookup: IDs 0-18 the game's 19 bytes at 3C2EA8, 19 to CAPACITY - 1 the
#            block's REMAP_HIGH, anything else NONE (stock: an unchecked read of a 19-byte copy on the stack);
#   22A300   the call lookup bounded: rows 0-18 the game's table at 3C2EC0, 20 to CAPACITY - 1 the block's
#            TABLE_HIGH, anything else 0 — the intro plays nothing for 0 (2310C0 beq s1, zero) (stock: an
#            unchecked read of a 304-byte copy on the stack);
#   31E2B8   the block (31E2B8-31E680, three library routines nothing calls, jumps to or points at): the marker,
#            the capacity, REMAP_HIGH, TABLE_HIGH. Rows 0-18 and their remap stay where the game has them.
# A side whose company maps to NONE gets no call, and neither does anyone in that match (22A038: every side must
# have a company, all different): フリー (19) and 引退 map to NONE, as they were none before; every other ID plays
# its own row, silent (0) until a call is chosen. Nothing but the calls reads entrant +18 (22A214 / 22A264 only).
NONE = 19                       # 22A1D8 / 22A038's "no company"
CAPACITY = 75                   # promotion IDs 0-74: as many as the block holds
FIRST_HIGH_ROW = 20
RETIRED = 40                    # 引退's ID on the disc (the regular roster's last row)
ROUTINES, LOOKUP, ROUTINES_END = 0x22A2A8, 0x22A300, 0x22A40C
ROUTINES_SHA1 = 'f34c281a4812b5a4af1e2d76ce9c97bf6270adb2'
BLOCK, BLOCK_END = 0x31E2B8, 0x31E680
BLOCK_SHA1 = '42cdfc59ac39cd94949e4e6cc610d416545aeb26'
MARKER = b'KOCCALL1'
REMAP_HIGH = BLOCK + 16         # IDs 19 to CAPACITY - 1 (56 bytes)
TABLE_HIGH = BLOCK + 72         # rows 20 to CAPACITY - 1, 16 bytes each (880 bytes)
COMPANY_LIMIT = 0x19DCB4        # sltiu v0, v1, 19 (stock)
SETTINGS = 0x101A18             # returns the rules' settings (byte 25: the ring announcer)
assert TABLE_HIGH + 16 * (CAPACITY - FIRST_HIGH_ROW) <= BLOCK_END and REMAP_HIGH + CAPACITY - ROWS <= TABLE_HIGH


def _routines():
    """The bounded 22A2A8 and 22A300, filling 22A2A8-22A40C."""
    from koctool.model.ee_asm import assemble
    symbols = dict(REMAP=REMAP, REMAP_HIGH=REMAP_HIGH, TABLE=TABLE, TABLE_HIGH=TABLE_HIGH, SETTINGS=SETTINGS)
    remap_code = assemble(f'''
        andi  a0, a0, 0xFF              # a0: a promotion -> v0: the row it plays (NONE: no call)
        sltiu v0, a0, {ROWS}
        beq   v0, zero, high
        lui   v1, %hi(REMAP)
        addu  v1, v1, a0
        jr    ra
        lbu   v0, %lo(REMAP)(v1)
    high:
        addiu a0, a0, -{ROWS}
        sltiu v0, a0, {CAPACITY - ROWS}
        beq   v0, zero, none
        lui   v1, %hi(REMAP_HIGH)
        addu  v1, v1, a0
        jr    ra
        lbu   v0, %lo(REMAP_HIGH)(v1)
    none:
        jr    ra
        li    v0, {NONE}
    ''', ROUTINES, symbols)
    lookup_code = assemble(f'''
        addiu sp, sp, -16               # a0: a row -> v0: its call's KC2FIRE.AFS entry for the rules' announcer
        sd    ra, 0(sp)
        sd    s0, 8(sp)
        jal   SETTINGS
        andi  s0, a0, 0xFF
        lbu   v1, {ANNOUNCER_SETTING}(v0)
        sltiu a1, v1, 4
        beq   a1, zero, none
        sltiu a1, s0, {ROWS}
        beq   a1, zero, high
        sll   a0, s0, 4
        lui   a1, %hi(TABLE)
        b     read
        addiu a1, a1, %lo(TABLE)
    high:
        addiu a0, s0, -{FIRST_HIGH_ROW}
        sltiu a1, a0, {CAPACITY - FIRST_HIGH_ROW}
        beq   a1, zero, none
        sll   a0, a0, 4
        lui   a1, %hi(TABLE_HIGH)
        addiu a1, a1, %lo(TABLE_HIGH)
    read:
        addu  a1, a1, a0
        sll   v1, v1, 2
        addu  a1, a1, v1
        b     done
        lw    v0, 0(a1)
    none:
        move  v0, zero
    done:
        ld    ra, 0(sp)
        ld    s0, 8(sp)
        jr    ra
        addiu sp, sp, 16
    ''', LOOKUP, symbols)
    assert ROUTINES + len(remap_code) <= LOOKUP and LOOKUP + len(lookup_code) <= ROUTINES_END
    return remap_code.ljust(LOOKUP - ROUTINES, b'\0') + lookup_code.ljust(ROUTINES_END - LOOKUP, b'\0')


def _area(exe, start, end):
    p = executable_offset(exe, start, end - start)
    return p, bytes(exe[p:p + end - start])


def _limit_word(limit):
    return 0x2C620000 | limit       # sltiu v0, v1, limit


def is_all_modes(exe):
    """Whether ``exe`` has the all-modes calls (its block's marker)."""
    try:
        _, block = _area(exe, BLOCK, BLOCK_END)
    except ValueError:
        return False
    return block[:len(MARKER)] == MARKER


def check(exe):
    """'stock', 'all modes', or ValueError for an executable whose routines, block or limit someone else
    changed."""
    import hashlib
    _, routines = _area(exe, ROUTINES, ROUTINES_END)
    _, block = _area(exe, BLOCK, BLOCK_END)
    p, word = _area(exe, COMPANY_LIMIT, COMPANY_LIMIT + 4)
    limit = struct.unpack('<I', word)[0]
    if hashlib.sha1(routines).hexdigest() == ROUTINES_SHA1 and hashlib.sha1(block).hexdigest() == BLOCK_SHA1 \
            and limit == _limit_word(ROWS):
        return 'stock'
    if routines == _routines() and block[:len(MARKER)] == MARKER and block[len(MARKER)] == CAPACITY \
            and limit == _limit_word(CAPACITY):
        return 'all modes'
    raise ValueError('The promotion-call routines, or the free block they need, are not the game\'s own here.')


def capacity(exe):
    """How many promotion IDs have a call row (0 to capacity - 1)."""
    return CAPACITY if is_all_modes(exe) else ROWS


def all_modes(exe, retired=RETIRED):
    """``exe`` calling every promotion up to the capacity in every mode: each ID past 18 plays its own row, silent
    until a call is chosen; フリー (19) and 引退 (``retired``: its ID when the patch goes in) none. An executable
    that has it already is returned as it is (引退 moves with inserted / removed, or is set with with_none)."""
    if check(exe) == 'all modes':
        return exe
    data = bytearray(exe)
    p, _ = _area(exe, ROUTINES, ROUTINES_END)
    data[p:p + ROUTINES_END - ROUTINES] = _routines()
    p, _ = _area(exe, BLOCK, BLOCK_END)
    block = bytearray(BLOCK_END - BLOCK)
    block[:len(MARKER) + 1] = MARKER + bytes([CAPACITY])
    high = [NONE] + list(range(ROWS + 1, CAPACITY))          # (19 フリー none, then each ID its own row)
    block[REMAP_HIGH - BLOCK:REMAP_HIGH - BLOCK + len(high)] = bytes(high)
    data[p:p + len(block)] = block
    struct.pack_into('<I', data, executable_offset(exe, COMPANY_LIMIT, 4), _limit_word(CAPACITY))
    exe = bytes(data)
    return with_none(exe, retired) if retired is not None else exe


def stock(exe, original):
    """``exe`` with the game's own routines, block and limit again, from ``original`` (the disc's executable),
    once no promotion past 18 has a call. Rows 0-18 and their remap are kept."""
    if check(exe) == 'stock':
        return exe
    if any(any(row) for row in table(exe)[FIRST_HIGH_ROW:]):
        raise ValueError('A promotion past ID 18 has a call: take it out first.')
    if check(original) != 'stock':
        raise ValueError('The original executable is not the game\'s own.')
    data = bytearray(exe)
    for start, end in ((ROUTINES, ROUTINES_END), (BLOCK, BLOCK_END), (COMPANY_LIMIT, COMPANY_LIMIT + 4)):
        p, _ = _area(exe, start, end)
        _, raw = _area(original, start, end)
        data[p:p + end - start] = raw
    return bytes(data)


def with_none(exe, promotion, none=True):
    """``exe`` with ``promotion`` (an ID past 19) given no call (``none``: 引退) or its own row again."""
    if not is_all_modes(exe) or not ROWS < promotion < CAPACITY:
        raise ValueError(f'Only promotions 20-{CAPACITY - 1} of an all-modes executable can be given no call.')
    data = bytearray(exe)
    data[executable_offset(exe, REMAP_HIGH + promotion - ROWS, 1)] = NONE if none else promotion
    return bytes(data)


def _rewritten(exe, rows, mapping):
    """``exe`` with the rows / remap past 19 as ``rows`` / ``mapping`` (lists over every ID up to the capacity)."""
    data = bytearray(exe)
    q = executable_offset(exe, TABLE_HIGH, (CAPACITY - FIRST_HIGH_ROW) * 16)
    for n, row in enumerate(rows[FIRST_HIGH_ROW:CAPACITY]):
        struct.pack_into('<4I', data, q + 16 * n, *row)
    q = executable_offset(exe, REMAP_HIGH, CAPACITY - ROWS)
    data[q:q + CAPACITY - ROWS] = bytes(mapping[ROWS:CAPACITY])
    return bytes(data)


def reordered(exe, order):
    """Keep calls and shared-call references attached to their promotion rows."""
    if not is_all_modes(exe):
        raise ValueError('Apply all_modes first.')
    if sorted(order) != list(range(len(order))) or len(order) > CAPACITY:
        raise ValueError('Promotion call reordering requires a complete row permutation.')
    if any(old != new for new, old in enumerate(order[:FIRST_HIGH_ROW])):
        raise ValueError('The native promotion call rows cannot be renumbered.')
    old_rows, old_map = table(exe), remap(exe)
    rows, mapping = list(old_rows), list(old_map)
    moved = {old: new for new, old in enumerate(order)}
    for old in range(CAPACITY):
        new = moved.get(old, old)
        rows[new] = old_rows[old]
        mapping[new] = moved.get(old_map[old], old_map[old])
    return _rewritten(exe, rows, mapping)


def inserted(exe, at):
    """A promotion added at ID ``at`` (stable_records.add_stable: the new promotion takes the ID 引退 had, 引退
    moves to the next): the rows and remap from ``at`` on move down one with their promotions; the new ID plays its
    own row, silent. The last ID's row falls off the capacity (refused while it has a call)."""
    if not is_all_modes(exe):
        raise ValueError('Apply all_modes first.')
    if not FIRST_HIGH_ROW <= at < CAPACITY - 1:
        raise ValueError(f'Promotion calls follow added promotions from ID {FIRST_HIGH_ROW} to {CAPACITY - 2} only.')
    rows, mapping = list(table(exe)), list(remap(exe))
    if any(rows[-1]):
        raise ValueError(f'Promotion {CAPACITY - 1} has a call: no room to move it down.')
    rows.insert(at, (0, 0, 0, 0))
    rows.pop()
    mapping = [NONE if m == NONE else m + 1 if m >= at else m for m in mapping]
    mapping.insert(at, at)
    mapping.pop()
    return _rewritten(exe, rows, mapping)


def removed(exe, at):
    """The promotion at ID ``at`` taken out (the ones after it move up one ID): its row and remap go, the others
    follow their promotions; the last ID gets an own, silent row."""
    if not is_all_modes(exe):
        raise ValueError('Apply all_modes first.')
    if not FIRST_HIGH_ROW <= at < CAPACITY:
        raise ValueError(f'Only promotions {FIRST_HIGH_ROW}-{CAPACITY - 1} can be taken out of the calls.')
    rows, mapping = list(table(exe)), list(remap(exe))
    del rows[at]
    rows.append((0, 0, 0, 0))
    del mapping[at]
    mapping = [NONE if m == NONE else m - 1 if m > at else m for m in mapping]
    mapping.append(CAPACITY - 1)
    return _rewritten(exe, rows, mapping)


# Every recording that names a promotion, team or gym (the user, 2026-10-22: "There are more promotion call names which
# are not listed. I want them all listed"; "WEW, Michinoku Pro, Pancrase etc calls are there in addition to others"),
# named from the disc's own developer files, which the game never reads: KC2FIRE.000 entry 2030 is the script of
# every KC2FIRE.AFS clip (Shift-JIS, a line ``<clip>＿<transcript>[＿<note>]``, the clip the file's name without its
# zeros: ks0006.adx = ks6; not in the AFS's order for every family, so matched by name), 2031 the C header of the same
# files (``#define KS0006_ADX (5974) /* ks0006.adx */``). Each announcer's ring calls are an ``?s`` family numbered
# alike (s6 is 新日本プロレス for all four): the names are 6-25, 320-322 and 390-404 (38, for every announcer); 田中秀和
# also has km27-46 (the s6-25 names again), km103 ブラジリアントップチーム, km104 UFO and km105 炎武連夢 (the game's
# own call for 炎武連夢; s322 エンブレム, its reading, for the other three).
SCRIPT, HEADER = 2030, 2031             # (0-based KC2FIRE.000 entries)
FAMILIES = (('ks', 'km'), ('ns',), ('fs',), ('os',))    # (the announcers' order)
NAME_NUMBERS = {'s': (*range(6, 26), 320, 321, 322, *range(390, 405)), 'm': (*range(27, 47), 103, 104, 105)}


def _clip(name):
    """('ks', 6) for 'ks0006.adx' / 'KS0006_ADX' / 'ks6', else None."""
    import re
    m = re.fullmatch(r'([A-Za-z]+?)(\d+)(?:[._]adx)?', name.strip(), re.IGNORECASE)
    return (m.group(1).lower(), int(m.group(2))) if m else None


def _scripts(script):
    """{(family, number): transcript} from entry 2030."""
    texts = {}
    for line in bytes(script).decode('cp932', 'replace').split('\r\n'):
        clip, sep, rest = line.partition('＿')
        key = _clip(clip) if sep else None
        if key is not None:
            texts[key] = rest.partition('＿')[0]
    return texts


def _entries(header):
    """{(family, number): KC2FIRE.AFS entry} from entry 2031."""
    import re
    found = {}
    for entry, name in re.findall(r'\((\d+)\)\s*/\*\s*([^*\s]+)\s*\*/', bytes(header).decode('cp932', 'replace')):
        key = _clip(name)
        if key is not None:
            found[key] = int(entry)
    return found


def file_names(header):
    """{KC2FIRE.AFS entry: its file name} from entry 2031."""
    import re
    return {int(entry): name for entry, name in
            re.findall(r'\((\d+)\)\s*/\*\s*([^*\s]+)\s*\*/', bytes(header).decode('cp932', 'replace'))}


def recordings(script, header):
    """{announcer 0-3: [(KC2FIRE.AFS entry, its name as the script says it)]}: every recording of that announcer
    naming a promotion, team or gym, 田中秀和's second takes (km) included."""
    texts, entries = _scripts(script), _entries(header)
    result = {}
    for announcer, families in enumerate(FAMILIES):
        found = []
        for family in families:
            for number in NAME_NUMBERS[family[-1]]:
                key = (family, number)
                text = texts.get(key)
                if key in entries and text and text != 'ダミー':
                    found.append((entries[key], text))
        result[announcer] = found
    return result


# The one name the four announcers' recordings spell apart: s322 is エンブレム, how 炎武連夢 is read; 田中秀和's call
# for 炎武連夢 in the game's table is his km105 take (炎武連夢), the others' their s322.
OWN_TAKES = {0: {322: ('km', 105)}}


def catalogue(script, header):
    """{announcer 0-3: [(KC2FIRE.AFS entry, name)]}: the same 38 names for every announcer, in one order, each once
    (the user, 2026-10-22: "Why are there duplicates?" — 田中秀和's second km takes of the names, which nothing in
    the game uses — and "As there are 4 announcers, there should be the same number of calls"). Each name is
    spelled as most of the four recordings of it say it (田中秀和's ぬるま湯 is the others' ぬるま湯振興会); 田中秀和's
    エンブレム is his km105 炎武連夢, the take the game's own call table gives him."""
    from collections import Counter
    texts, entries = _scripts(script), _entries(header)
    families = [family[0] for family in FAMILIES]
    numbers = [n for n in NAME_NUMBERS['s'] if all((f, n) in entries and texts.get((f, n)) not in (None, '', 'ダミー')
                                                   for f in families)]
    result = {}
    for announcer, family in enumerate(families):
        found = []
        for number in numbers:
            spelled = Counter(texts[(f, number)] for f in families).most_common()
            name = max((text for text, count in spelled if count == spelled[0][1]), key=len)
            # (a name the game's own take spells as the promotion does — km105 炎武連夢, the others' エンブレム being
            # its reading — is spelled so for every announcer; the user, 2026-10-22, "Emblem is spelt different?")
            own = next((texts.get(take) for takes in OWN_TAKES.values() for n, take in takes.items()
                        if n == number and texts.get(take)), None)
            name = own or name
            key = OWN_TAKES.get(announcer, {}).get(number, (family, number))
            found.append((entries.get(key, entries[(family, number)]), name))
        result[announcer] = found
    return result


def stage_archive(iso_path, edits, files, replaced, imports, label='Promotion call'):
    """(path, ArchiveEdit, plan, {(row, announcer): entry}) for KC2FIRE.AFS: ``replaced`` ({entry: ADX}) in place
    of stock entries (a payload that is the disc's own gives the entry back to the disc), and ``imports``
    ({(row, announcer): (ADX, entry it has now)}) each as a file of its own: appended after the archive's last
    entry, or in place of the one appended for that call before (its row_keys say whose it is) — so no recording
    two promotions use is ever overwritten (each promotion its own call)."""
    from dataclasses import replace as updated
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.model.part_sound_import import _archive
    from koctool.model.wrestler_audio import read_archive_entries
    from koctool.projects.project_replacements import ArchiveEdit
    path, document, game, changes, baseline = _archive(ARCHIVE, iso_path, edits, files)
    if replaced:
        indices = sorted(replaced)
        discs = dict(zip(indices, read_archive_entries(iso_path, ARCHIVE, indices, {}, {})))
        for index in indices:
            if bytes(discs[index]) == bytes(replaced[index]):
                changes.pop(index, None)
                continue
            previous = changes.get(index)
            changes[index] = updated(prepare_replacement(document, index, replaced[index], 'Match original', label,
                                                         game),
                                     creation=getattr(previous, 'creation', ()),
                                     filename=getattr(previous, 'filename', ''),
                                     row_keys=getattr(previous, 'row_keys', ()))
    assigned = {}
    end = max([len(document.entries), *(i + 1 for i in changes)])
    for (row, announcer), (adx, owned) in sorted(imports.items()):
        key = ('call', row, announcer)
        if owned is not None and key in getattr(changes.get(owned), 'row_keys', ()):
            index = owned                       # (this call's own file from before: replaced)
        else:
            index, end = end, end + 1
        value = prepare_replacement(document, index, adx, 'Store uncompressed', label)
        changes[index] = updated(value, asset_data=adx, filename=f'file{index:04X}.adx', creation=(adx, len(adx), 0),
                                 row_keys=(key,))
        assigned[(row, announcer)] = index
    return (path, ArchiveEdit(document, changes, game, None, baseline), build_archive(document, changes, game),
            assigned)


def read_call(iso_path, edits, files, index):
    """The ADX of KC2FIRE.AFS entry ``index`` as the project has it."""
    from koctool.model.wrestler_audio import read_archive_entries
    return read_archive_entries(iso_path, ARCHIVE, (index,), edits, files)[0]


def encode_call(original, pcm, rate):
    """``pcm`` as an ADX like ``original`` (its sample rate and channels: as the game streams it)."""
    from koctool.model.part_sound_import import encode_sound
    return encode_sound('stream', (original,), pcm, rate)[0]
