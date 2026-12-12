"""KOC II's unlocks and hidden extras beyond the unlock IDs (checked on the disc; first documented by the KOC II
English-patch notes).

Password (EE 0x3AB7A0, 20 bytes + NUL: 小橋蝶野武藤橋本三沢): the name entry (0x18A640) copies the 20 bytes (0x18A698)
and compares a confirmed name with them — Edit Mode → a wrestler → given name. On a match: all 84 Dojo lessons
cleared, 山本 小鉄 unlocked (as the Dojo does), then 0x100C40, the developers' unlock-everything routine, whose ONLY
caller is that check (0x18A788): unlock flags 60-278 with their derived wrestler / colour flags, every ring, every
shop row bought, Edit points 400, Survival souls 9,999 and every promotion's rank — all SAVE data (the player's memory
card). The Unlocks tab's force-on gives the same availability without touching saves. The password can be changed:
full-width, 20 bytes, typable on the name-entry keyboard (kana, then kanji through entries 2014 / 2015).

Hidden wrestlers (the regular roster's records, byte +0x10 = unlock flag; the same in every roster copy):
  147  (promotion 19 フリー)       flag 25 — nothing sets it, not even 0x100C40: never seen in the stock game
  151-154 the Trainees (引退)      flag 24 (and flag 4 for the 引退 group)
  45   山本 小鉄                   flag 13 — the Dojo's course 10, or the password
Making one available = forcing its flags on (the Unlocks tab: 0019; 0018 + 0004; 000D + 0047).

Dojo courses (EE 0x3A8D58, u16 lesson counts, 12 courses, 84 lessons: 13 11 12 7 3 8 7 5 3 13 1 1); cleared lessons
are SAVE data (0x3F1EC8). Clearing course 10 runs 0x17AC80: unlock flags 13 (山本 小鉄, wrestler 45) and 71 (his shop
row) and referee option 9 (山本 小鉄 as a referee). Its dialogue is entry 1455 (Text → Mode text).

Option values (0x101230 builds the defaults: 161 state bytes, 0 = shown, 1 = locked until the shop / Dojo, 2 / 3 =
never shown; each non-zero one an ``sb`` at 0x101254-0x1012BC; categories by the u16 bases at 0x3A50F0 in the rules'
order, survival_rules.LABELS). The tool edits these through its option overrides (Match Rules, Arenas, Referees,
the Pancrase restorations).
"""
import struct

PASSWORD_AT, PASSWORD_BYTES = 0x3AB7A0, 20
PASSWORD = '小橋蝶野武藤橋本三沢'
UNLOCK_ALL, PASSWORD_CHECK = 0x100C40, 0x18A640
KANJI, DICTIONARY = 2015, 2014                  # (0-based KC2FIRE.000 entries: the name entry's conversion lists)
# wrestler -> the unlock IDs that make it available
HIDDEN_WRESTLERS = {147: (25,), 151: (24, 4), 152: (24, 4), 153: (24, 4), 154: (24, 4), 45: (13, 71)}
NEVER_EARNED = frozenset((25,))                 # (nothing in the game sets 0019, not even 0x100C40: 147 is hidden)
DEFAULTS_FROM, DEFAULTS_TO = 0x101254, 0x1012C0
CATEGORY_BASES = 0x3A50F0
STATES = {1: 'Unlockable', 2: 'Hidden', 3: 'Hidden'}         # (the badges' words)
LESSONS_AT, COURSES = 0x3A8D58, 12
KOTETSU = {'unlocks': (13, 71), 'referee': 9, 'course': 10}


def _offset(exe, address, size):
    from koctool.model.edit_text_catalogue import executable_offset
    return executable_offset(exe, address, size)


def password(exe):
    p = _offset(exe, PASSWORD_AT, PASSWORD_BYTES + 1)
    return exe[p:p + PASSWORD_BYTES + 1].split(b'\0')[0].decode('cp932')


def password_problem(text, typable=None):
    """Why ``text`` cannot be the password, or ''."""
    try:
        raw = text.encode('cp932')
    except UnicodeEncodeError:
        return 'The password has a character the game cannot store.'
    if not raw or len(raw) > PASSWORD_BYTES:
        return f'The password is 1-{PASSWORD_BYTES // 2} full-width characters.'
    if len(raw) % 2 or any(raw[i] < 0x81 for i in range(0, len(raw), 2)):
        return 'The password is typed in the given-name field: full-width characters only.'
    if typable is not None:
        missing = ''.join(dict.fromkeys(c for c in text if c not in typable))
        if missing:
            return f'The name-entry keyboard cannot type {missing}.'
    return ''


def with_password(exe, text, typable=None):
    """``exe`` with the password ``text`` (``typable``: the characters the name entry can produce)."""
    problem = password_problem(text, typable)
    if problem:
        raise ValueError(problem)
    out = bytearray(exe)
    p = _offset(exe, PASSWORD_AT, PASSWORD_BYTES + 1)
    out[p:p + PASSWORD_BYTES + 1] = text.encode('cp932').ljust(PASSWORD_BYTES + 1, b'\0')
    return bytes(out)


def typable(kanji_list, dictionary):
    """The characters the name entry can produce: kana (its keyboards), the single-kanji list (2015) and every
    candidate of the conversion dictionary (2014). An approximation: the dictionaries read as plain text."""
    chars = set(bytes(kanji_list).decode('cp932', 'ignore'))
    chars |= set(bytes(dictionary[516:]).decode('cp932', 'ignore'))
    chars |= {chr(c) for c in range(0x3041, 0x3097)} | {chr(c) for c in range(0x30A1, 0x30FB)}
    return chars - set('\r\n\0\t')


def option_defaults(exe):
    """[(category, item, state)] of every option value the game does not show at first."""
    states = [0] * 161
    registers = {0: 0, 2: 2, 3: 1, 4: 3}            # (the routine loads v1 = 1, a0 = 3, v0 = 2 first)
    for address in range(DEFAULTS_FROM, DEFAULTS_TO, 4):
        w = struct.unpack_from('<I', exe, _offset(exe, address, 4))[0]
        if w >> 26 == 40 and w >> 21 & 31 == 29 and w & 0xFFFF < 161:
            states[w & 0xFFFF] = registers.get(w >> 16 & 31, -1)
    bases = struct.unpack_from('<31H', exe, _offset(exe, CATEGORY_BASES, 62))
    out = []
    for offset, state in enumerate(states):
        if state:
            category = max(i for i in range(30) if bases[i] <= offset)
            out.append((category, offset - bases[category], state))
    return out


def option_name(exe, category, item):
    """The value's name as the game's option lists spell it (survival_rule_options), or None."""
    from koctool.model.survival_rules import ADDRESSES
    addresses = ADDRESSES[category] if category < len(ADDRESSES) else ()
    if item >= len(addresses):
        return None
    p = _offset(exe, addresses[item], 1)
    return exe[p:exe.index(b'\0', p)].decode('cp932', 'replace')


def lesson_counts(exe):
    p = _offset(exe, LESSONS_AT, 2 * COURSES)
    return struct.unpack_from(f'<{COURSES}H', exe, p)
