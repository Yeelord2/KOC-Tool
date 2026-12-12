"""Red / Green: more promotion logos (the user, 2026-10-18: "Do the same for KOC Green and Red").

The two games have no logo picker of their own: a promotion's logo is its record's selector (two bytes at +40),
set by the data (the tool's Promotions page). One module draws logos: the promotion select screens (Green EE
0014A410-0014B510, Red 001493F0-0014A470; read 2026-10-18, with every reference to the logo table): it loads every
logo at once through an 8-byte record per logo (Green 0028F5F8: 46, Red 0027B9B0: 34; the file at +0, the loaded
picture at +4), draws a promotion's from record ``selector``, and frees them all. Other data follows the table,
so it cannot grow where it is.

With more logos the module is rewritten in place (``patch``): the file is worked out from the logo (the game's
own run, first file Green 0092 / Red 00A4, then the project's added run at the archive's end), so a record is the
loaded picture alone, four bytes, and the table's own room holds twice the logos (Green 92, Red 68, the Retired
marker counted). The loader's loop (26 words) is rewritten; the lookups and the freeing loop change a scale, a
base or a count. With the game's own count the game's code and table are put back (``stock``).
"""
import struct

from koctool.model.ee_asm import assemble
from koctool.model.edit_text_catalogue import executable_offset

GREEN, RED = 'SLPM_652.06', 'SLPM_651.76'
SPECS = {
    GREEN: dict(table=0x28F5F8, stock=46, first=0x92, load=0x18B548, loader=0x14A580, flag=-19388,
                words=((0x14AA44, 0x2456F5FC, 0x2456F5F8),          # addiu s6, v0, table+4 -> table
                       (0x14AA94, 0x000318C0, 0x00031880),          # sll v1, v1, 3 -> 2
                       (0x14AAB8, 0x000318C0, 0x00031880),
                       (0x14B288, 0x000210C0, 0x00021080),          # sll v0, v0, 3 -> 2
                       (0x14B294, 0x8C63F5FC, 0x8C63F5F8),          # lw v1, table+4(v1) -> table
                       (0x14B4D4, 0x24500004, 0x24500000),          # addiu s0, v0, 4 -> 0
                       (0x14B4EC, 0x26100008, 0x26100004)),         # addiu s0, s0, 8 -> 4
                count=(0x14B4BC, 0x2411002D)),                       # li s1, 45 (the last logo)
    RED: dict(table=0x27B9B0, stock=34, first=0xA4, load=0x186260, loader=0x149560, flag=-19788,
              words=((0x149A24, 0x2456B9B4, 0x2456B9B0),
                     (0x149A74, 0x000318C0, 0x00031880),
                     (0x149A98, 0x000318C0, 0x00031880),
                     (0x14A268, 0x000210C0, 0x00021080),
                     (0x14A274, 0x8C63B9B4, 0x8C63B9B0),
                     (0x14A44C, 0x24500004, 0x24500000),
                     (0x14A464, 0x26100008, 0x26100004)),
              count=(0x14A434, 0x24110021)),
}
LOADER_WORDS = 26


def most(profile):
    """The most logos the rewritten module holds (the Retired marker counted)."""
    return SPECS[profile]['stock'] * 2


def _loader(spec, logos, singles):
    """The loading loop: logo n's file (the game's run, then the added one from ``singles``) into slot n."""
    loader, stock = spec['loader'], spec['stock']
    text = f'''
        lui   v1, %hi({spec['table']})
        addiu s0, v1, %lo({spec['table']})
        move  s1, zero
        xori  a0, v0, 0x3
        movz  v0, zero, a0
        li    s2, -1
        sw    v0, {spec['flag']}(gp)
    each:
        slti  v0, s1, {logos}
        beq   v0, zero, done
        slti  t0, s1, {stock}
        addiu a0, s1, {spec['first']}
        addiu t1, s1, {singles - stock}
        movz  a0, t1, t0                 # (an added logo: the project's run)
        move  a1, s0
        sw    zero, 0(s0)
        addiu s0, s0, 4
        jal   {spec['load']}
        move  a2, zero
        bne   v0, s2, each
        addiu s1, s1, 1
        li    v1, -5
        b     {loader + 4 * LOADER_WORDS}
        li    v0, -5
    done:
        li    v1, -3
        li    v0, -3
        nop
    '''
    code = assemble(text, loader)
    assert len(code) == 4 * LOADER_WORDS
    return code


def patch(profile, logos, singles):
    """{address: bytes} of the module for ``logos`` logos (more than the game's, at most ``most``), the added ones
    from archive entry ``singles`` (0-based) on."""
    spec = SPECS[profile]
    if not spec['stock'] < logos <= most(profile):
        raise ValueError(f'{logos} logos: this game\'s module holds {spec["stock"] + 1} to {most(profile)}')
    if not 0 < singles - spec['stock'] < 0x8000:
        raise ValueError('The added logos\' files are out of the module\'s reach.')
    out = {spec['loader']: _loader(spec, logos, singles), spec['table']: bytes(8 * spec['stock'])}
    for address, _, new in spec['words']:
        out[address] = struct.pack('<I', new)
    address, word = spec['count']
    out[address] = struct.pack('<I', (word & 0xFFFF0000) | (logos - 1))
    return out


def _read(exe, address, size):
    p = executable_offset(exe, address, size)
    return bytes(exe[p:p + size])


def expected(exe, profile):
    """Whether ``exe`` has the game's own words where ``patch`` goes."""
    spec = SPECS[profile]
    word = lambda a: struct.unpack('<I', _read(exe, a, 4))[0]
    try:
        return (all(word(a) == old for a, old, _ in spec['words']) and word(spec['count'][0]) == spec['count'][1]
                and all(struct.unpack_from('<H', _read(exe, spec['table'] + 8 * n, 2))[0] == spec['first'] + n
                        for n in range(spec['stock'])))
    except ValueError:
        return False


def stock(original, profile):
    """{address: bytes} of the game's own code and table where the patch goes, read from the disc's executable."""
    return {address: _read(original, address, len(code)) for address, code in patch(profile, most(profile), 0x7000).items()}


def logos_of(exe, profile):
    """(logos, singles) the executable's module loads: (the game's count, None) when it is the game's own; None
    for an executable not laid out as the game's."""
    if exe is None or profile not in SPECS:
        return None
    spec = SPECS[profile]
    try:
        loader = _read(exe, spec['loader'], 4 * LOADER_WORDS)
    except ValueError:
        return None
    if expected(exe, profile):
        return spec['stock'], None
    logos = struct.unpack_from('<I', loader, 28)[0] & 0xFFFF
    singles = (struct.unpack_from('<I', loader, 44)[0] & 0xFFFF) + spec['stock']     # (addiu t1, s1, singles - stock)
    try:
        if spec['stock'] < logos <= most(profile) and all(
                _read(exe, a, len(c)) == c for a, c in patch(profile, logos, singles).items()):
            return logos, singles
    except ValueError:
        return None
    return None


def applied(exe, original, profile, logos, singles=None):
    """The executable for a project with ``logos`` logos: the game's own code for its own count, the patch for
    more."""
    if logos <= SPECS[profile]['stock']:
        changes = stock(original, profile)
    else:
        if singles is None:
            raise ValueError('More logos need their run of files in the archive.')
        changes = patch(profile, logos, singles)
    out = bytearray(exe)
    for address, code in changes.items():
        p = executable_offset(out, address, len(code))
        out[p:p + len(code)] = code
    return bytes(out)
