"""Reversible Pancrase options and Match Maker repairs for retail KOC II.

The original affiliation switch is expressed as an equivalent bounded lookup.
Its freed instructions hold the small helpers; no ELF segments or IDs move.
Championship captions are reconstructed in five previously empty text slots.
"""
import struct
import hashlib
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.edit_text import parse_catalog

START, END = 0x1CE898, 0x1CEA60
MAP, OPTION_HELPER, TITLE_HELPER = 0x1CE8F8, 0x1CE968, 0x1CE9C8
BELT_HELPER, LABEL_HELPER, BELT_MAP = 0x1CE9E8, 0x1CEA10, 0x1CEA30
MARKER = 0x1CEA38
KEYS = ('pancrase_rules', 'pancrase_fans', 'pancrase_referee', 'pancrase_campaign', 'pancrase_title_match')
# Native option-array offsets: category 0/style 2, 15/fans 5, 24/referee 8.
DEFAULTS = ((0x10125C, 0xA3A40002, 2), (0x1012B4, 0xA3A40069, 105),
            (0x101254, 0xA3A40091, 145))
BELTS = (15, 16, 17, 18, 30)
CAPTIONS = tuple('ＫＯＰ' + weight + '選手権試合' for weight in
                 ('無差別級', 'ヘビー級', 'ライトヘビー級', 'ミドル級', 'ウェルター級'))


def words(*values):
    return struct.pack('<' + 'I' * len(values), *values)


def jump(address):
    return 0x08000000 | address >> 2


# Filled from the verified original SLPM_656.02 function, not a whole executable.
ORIGINAL = bytes.fromhex('30a9828fa0a9838f0000458021208300ffffa5240700a22c6700401002068480801005003b00033c2118620030e9638c0800600000000000ffff83240800622c5e004010ff000224801003003b00033c2118620050e9638c0800600000000000ffff83240800622c54004010ff000224801003003b00033c2118620070e9638c0800600000000000ffff83240800622c4a004010ff000224801003003b00033c2118620090e9638c0800600000000000ffff83240900622c40004010ff000224801003003b00033c21186200b0e9638c080060000000000004000324370083100800022405008228070040100500022401000324310083100e0002240800e003ff000224000000002c008254ff0002240800e0030b000224ffff83241000622c26004010ff000224801003003b00033c21186200e0e9638c08006000000000000800e0032d1000000800e003030002240800e003010002240800e003020002240800e003040002240800e003050002240800e003060002240800e003070002240800e003080002240800e003090002240800e0030a0002240800e0030c0002240800e0030d0002240800e0030e0002240800e00312000224ff0002240800e0030000000000000000')
LOGOS = ((0, 3, 1, 2, 255, 255, 4, 8, 255, 255, 255, 255, 255, 255, 255, 255), (4, 5, 6, 7, 255, 0, 8, 11, 255, 255, 255, 255, 255, 255, 255, 255), (8, 9, 10, 255, 255, 0, 11, 12, 255, 255, 255, 255, 255, 255, 255, 255), (11, 12, 13, 255, 255, 0, 4, 8, 14, 255, 255, 255, 255, 255, 255, 255), (14, 255, 255, 8, 11, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255), (255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255, 255), (0, 3, 1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 18))
HOOKS = {
    0x101484: words(0xDFB10008, 0xDFB20010),
    0x1D36A0: words(0x24130006),
    0x3AEFC4: words(0x1D33C8),
    0x3AF3F4: words(0x1DEEEC),
    0x19F598: words(0x10000033, 0x2472000B),
}


def block(flags):
    out = bytearray(END - START)
    def put(address, limit, c):
        raw = c.finish()
        if address + len(raw) > limit:
            raise ValueError('Pancrase helper exceeds its verified instruction space.')
        out[address-START:address-START+len(raw)] = raw
    # Preserve the same signed promotion/group checks and result for all other
    # campaigns. a0 is a roster index; +602 is its scenario-local affiliation.
    c = Code(START)
    c.i(35, 'v0', 'gp', -0x56D0); c.i(35, 'v1', 'gp', -0x5660)
    c.i(32, 'a1', 'v0', 0); c.r(0x21, 'a0', 'a0', 'v1')
    c.i(32, 'a0', 'a0', 0x602); c.i(9, 'a1', 'a1', -1)
    c.i(11, 'v0', 'a1', 7); c.branch('invalid', 'v0'); c.i(9, 'v1', 'a0', -1)
    c.i(11, 'v0', 'v1', 16); c.branch('invalid', 'v0'); c.shift('v0', 'a1', 4)
    c.r(0x21, 'v0', 'v0', 'v1'); c.i(15, 'v1', 'zero', (MAP+0x8000)>>16)
    c.r(0x21, 'v1', 'v1', 'v0'); c.ret(); c.i(36, 'v0', 'v1', MAP & 65535)
    c.label('invalid'); c.ret(); c.li('v0', 255)
    put(START, MAP, c)
    rows = [list(row) for row in LOGOS]
    if flags & 8:
        # Surviving campaign groups: visitors, free agents, U-FILE, New Japan.
        rows[5][:4] = [255, 255, 15, 0]
    out[MAP-START:MAP-START+112] = bytes(v for row in rows for v in row)
    # Runs after either the stock option lookup or v3's arena override helper.
    # Only selected Pancrase options return 00; existing save bytes stay intact.
    c = Code(OPTION_HELPER)
    c.i(9, 'v1', 'gp', -0x1012); c.r(0x23, 'v1', 's1', 'v1')
    for i, (_, _, offset) in enumerate(DEFAULTS):
        if flags & (1 << i):
            c.li('a0', offset); c.branch('available', 'v1', 'a0'); c.nop()
    c.jump(0x10148C); c.i(55, 's1', 'sp', 8)
    c.label('available'); c.li('v0', 0); c.jump(0x10148C); c.i(55, 's1', 'sp', 8)
    put(OPTION_HELPER, TITLE_HELPER, c)
    # Match Maker title kinds 1..5 use display IDs 19..23. The game's separate
    # Exhibition championship records are only accessed in mode 4, not MM.
    c = Code(TITLE_HELPER)
    c.jump(0x101A28, True); c.nop(); c.i(32, 'v1', 's6', 3)
    c.i(9, 'v1', 'v1', 18); c.i(40, 'v1', 'v0', 9)
    c.jump(0x1DEEEC); c.nop()
    put(TITLE_HELPER, BELT_HELPER, c)
    c = Code(BELT_HELPER)
    c.i(9, 'v1', 'a0', -1); c.i(11, 'v0', 'v1', 5)
    c.branch('none', 'v0'); c.i(15, 'v0', 'zero', (BELT_MAP+0x8000)>>16)
    c.r(0x21, 'v1', 'v1', 'v0'); c.ret(); c.i(36, 'v0', 'v1', BELT_MAP & 65535)
    c.label('none'); c.ret(); c.li('v0', 0)
    put(BELT_HELPER, LABEL_HELPER, c)
    c = Code(LABEL_HELPER)
    c.i(9, 'v0', 'v1', -19); c.i(11, 'v0', 'v0', 5)
    c.branch('return', 'v0'); c.nop(); c.i(9, 's2', 'v1', 50)
    c.label('return'); c.jump(0x19F668); c.nop()
    put(LABEL_HELPER, BELT_MAP, c)
    out[BELT_MAP-START:BELT_MAP-START+5] = bytes(BELTS)
    out[MARKER-START:MARKER-START+9] = b'KOCPAN01' + bytes([flags])
    return bytes(out)


def patches(flags):
    result = dict(HOOKS)
    if flags & 7:
        result[0x101484] = words(jump(OPTION_HELPER), 0xDFB20010)
    if flags & 8:
        result.update({0x1D36A0: words(0x2413FFFF),
                       0x3AEFC4: words(BELT_HELPER),
                       0x3AF3F4: words(TITLE_HELPER)})
    if flags & 24:
        result[0x19F598] = words(jump(LABEL_HELPER), 0x2472000B)
    for i, (address, old, _) in enumerate(DEFAULTS):
        result[address] = words(old & ~(31 << 16) if flags & (1 << i) else old)
    result[START] = block(flags) if flags else ORIGINAL
    return result


def selected(exe):
    # These are the native affiliation jump tables used to derive LOGOS.
    p = executable_offset(exe, 0x3AE930, 0xF0)
    if hashlib.sha256(exe[p:p+0xF0]).hexdigest() != '4be579b2e211a40d7447c8f426f174e5d1e7de49e0d30ad3e088ef14bafbc421':
        raise ValueError('The Match Maker affiliation tables have a custom modification.')
    p = executable_offset(exe, START, END-START)
    raw = exe[p:p+END-START]
    if raw == ORIGINAL:
        flags = 0
    else:
        m = MARKER - START
        if raw[m:m+8] != b'KOCPAN01' or raw[m+8] not in range(1, 32):
            raise ValueError('The Pancrase restoration routines have an unrecognized modification.')
        flags = raw[m+8]
    for address, expected in patches(flags).items():
        p = executable_offset(exe, address, len(expected))
        if exe[p:p+len(expected)] != expected:
            raise ValueError(f'The Pancrase instruction at {address:08X} is not recognized.')
    return {key for i, key in enumerate(KEYS) if flags & (1 << i)}


def configure(exe, settings):
    choices = selected(exe)
    for key, value in settings.items():
        if key not in KEYS or type(value) is not bool:
            raise ValueError('Invalid Pancrase restoration setting.')
        if value: choices.add(key)
        else: choices.discard(key)
    flags = sum(1 << i for i, key in enumerate(KEYS) if key in choices)
    out = bytearray(exe)
    for address, raw in patches(flags).items():
        p = executable_offset(exe, address, len(raw)); out[p:p+len(raw)] = raw
    # A Match Rules Editor override of style 2 belongs to that editor and is
    # left intact. At runtime this helper runs after the override helper, so
    # an enabled switch still makes the style available.
    return bytes(out)


def rules_override(exe):
    """Match Rules Editor status for rule style 2 (Pancrase); 255 = native."""
    from koctool.model import match_rules_native
    return match_rules_native.read(exe)['options'][2]


def captions(data, indices, enable, *, already_enabled=False):
    """Use empty IDs 69..73, preserving every other string and index exactly.

    Appended strings are removed only when still owned by this restoration.
    Disabling preserves customized captions for the Text Editor.
    """
    if len(indices) % 4 or len(indices) < 74*4:
        raise ValueError('The match-title text index is not recognized.')
    out, ix = bytearray(data), bytearray(indices)
    old_offsets = [struct.unpack_from('<I', indices, i*4)[0] for i in range(69,74)]
    if any(p >= len(data) or data.find(b'\0', p) < 0 for p in old_offsets):
        raise ValueError('The match-title text slots are invalid.')
    existing = [data[p:data.index(b'\0',p)] for p in old_offsets]
    if enable:
        for i, (old, title) in enumerate(zip(existing, CAPTIONS), 69):
            if old:
                if not already_enabled and old != title.encode('cp932'):
                    raise ValueError('A reserved Pancrase title caption is already used by custom text.')
                continue
            raw = title.encode('cp932') + b'\0'
            struct.pack_into('<I', ix, i*4, len(out)); out.extend(raw)
        return bytes(out), bytes(ix)
    # Retail unused strings each occupy two zero bytes. Do not rewrite unknown
    # customized layouts; disabling the code is enough to hide the captions.
    payload = b''.join(s.encode('cp932') + b'\0' for s in CAPTIONS)
    if data.endswith(payload) and existing == [s.encode('cp932') for s in CAPTIONS]:
        base = len(data) - len(payload)
        prev = struct.unpack_from('<I', indices, 68*4)[0]
        empty = data.index(b'\0', prev) + 1
        if empty & 1: empty += 1
        if data[empty:empty+10] == bytes(10) and empty+10 <= base:
            del out[base:]
            for i in range(5): struct.pack_into('<I', ix, (69+i)*4, empty+i*2)
    return bytes(out), bytes(ix)


def belt_rows(data):
    rows = parse_catalog(data)['19']
    result = [row for row in rows if row['source'] in BELTS]
    if len(result) != 5 or {row['source'] for row in result} != set(BELTS):
        raise ValueError('The five King of Pancrase belt records are not recognized.')
    for row in result:
        if row['mask'] not in (0, 0xFFF) or struct.unpack_from('<H', data, row['offset']+26)[0] != 0:
            raise ValueError('A King of Pancrase belt has custom availability settings.')
    return result


def belt_state(data):
    flags = [bool(row['mask']) for row in belt_rows(data)]
    return 1 if all(flags) else 0 if not any(flags) else -1


def set_belts(data, enable):
    if type(enable) is not bool: raise ValueError('Invalid Pancrase belt setting.')
    out = bytearray(data)
    for row in belt_rows(data):
        if row['mask'] not in (0, 0xFFF):
            raise ValueError('A King of Pancrase belt has a custom compatibility mask.')
        struct.pack_into('<H', out, row['offset']+8, 0xFFF if enable else 0)
    return bytes(out)
