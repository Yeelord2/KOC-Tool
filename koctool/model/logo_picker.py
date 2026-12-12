"""KOC II: more promotion logos (the user, 2026-10-18: "can there be an option to add new logos?", then the
"Denser single page" picker, "Integrate it if the logos are increased").

The disc holds the 62 logos (61 and the Retired marker, logo 61) three times (``stored_copies.KOC2_LOGO_COPIES``)
and none of the sets can grow where it is. A project with more logos gets two new runs at the end of the
archive: all its logos as files of their own (read one by one: 0701 + logo at EE 00127624, 0012A1D8, 00173ED0;
0896 + logo at 001B7E04, 001C14AC, 001E0D08, 002826C4) and all of them as one group (loaded whole: 073F at
00174F54, the logo picker, and 00176844, 00178B24), and those ten places name the new runs. 001C72DC turns a
logo of 61 or more into logo 16 for the screen of 002824D0: it turns the Retired marker alone (``RETIRED``).

The logo picker ("SELECT COMPANY LOGO", read 2026-10-18 and run in an emulator of the EE from the executable)
lays 61 logos out on a 10 x 7 grid (rows of 10, 10, 7, 7, 7, 10, 10; the enlarged logo where three rows are
short), 40 x 40 on a 50 x 44 pitch. With more logos it is rewritten (``PATCH``) to a 12 x 8 grid on a 42 x 38
pitch, the enlarged logo in the 3 x 3 cells of columns 8-10, rows 2-4: 87 places, logos 0-60 then 62 on (the
Retired marker is not a choice, as in the game). One table (``CELLS``: a cell's place, 255 for the enlarged
logo's) drives the set-up, the entry animation, the cursor (a move skips the cells that are no place: the
enlarged logo's, and the end of a last row not filled) and the cursor's logo. The routines are rewritten in
their own room; the tables the game's own read (003AA670, 003AA6F0) give theirs to ``CELLS``. With 62 logos the
game's own code and files are put back (``stock``).
"""
import struct

from koctool.model.ee_asm import assemble
from koctool.model.edit_text_catalogue import executable_offset

SERIAL = 'SLPM_656.02'
LOGOS = 62                          # the game's: 61 to choose and the Retired marker (logo 61)
RETIRED_LOGO = 61
FIRST_SET, GROUP_SET, THIRD_SET = 0x0701, 0x073F, 0x0896
COLUMNS, ROWS = 12, 8
HOLE = (8, 2, 3, 3)                 # the enlarged logo: column 8, row 2, 3 x 3 cells
PLACES = COLUMNS * ROWS - HOLE[2] * HOLE[3]         # 87
MOST = PLACES + 1                   # logos a project can have (with the Retired marker)
TABLE = 0x3AA670                    # CELLS, where the game's two tables were (to 003AA700)
TABLE_ROOM = 0x90
STATE_SIZE = 1368                   # the picker's state (876 in the game's): the 12-byte turns of 87 places from
DELAYS = 144 + 12 * PLACES          # +144, then their delays (the game's at +10: the room of 61)
PITCH = (42, 38)
FRAME = (63, 51, 50)                # a place's frame: x, y of the first, size (the game's 65, 51, 60)
ICON = (69, 59, 33)                 # its logo (72, 61, 40)
CURSOR = (61, 53, 47)               # the cursor (62, 54, 56)
BIG_FRAME = (403, 130, 128)         # the enlarged logo's yellow frame (420, 143, 152)
BIG = (412, 137, 108)               # the enlarged logo (430, 151, 128)
ARROWS = ((395, 181), (522, 181), (459, 120), (459, 247))      # ((410, 203), (562, 203), (486, 131), (486, 282))
SCISSOR = (415, 140, 517, 242)      # where the enlarged logo slides (433, 154, 555, 276)
SLIDE_DIVISOR = 0x413D              # lui: 11.8125: a slide of 10 frames moves 108 (the game's 10.0: 128)


def _cells():
    found, place = [], 0
    for row in range(ROWS):
        for column in range(COLUMNS):
            inside = HOLE[0] <= column < HOLE[0] + HOLE[2] and HOLE[1] <= row < HOLE[1] + HOLE[3]
            found.append(255 if inside else place)
            place += not inside
    return bytes(found)


CELLS = _cells()


def place_of(logo):
    """The picker's place of a logo (None for the Retired marker)."""
    return None if logo == RETIRED_LOGO else logo - (logo > RETIRED_LOGO)


def logo_of(place):
    return place + (place >= RETIRED_LOGO)


def cell_of(place):
    """(column, row) of a place."""
    index = CELLS.index(place)
    return index % COLUMNS, index // COLUMNS


def _f32_high(value):
    bits = struct.unpack('<I', struct.pack('<f', value))[0]
    assert bits & 0xFFFF == 0, value
    return bits >> 16


# ------------------------------------------------------------------ the routines
_CELL = f'''
        sll   {{t}}, {{row}}, 2
        sll   {{u}}, {{row}}, 3
        addu  {{t}}, {{t}}, {{u}}
        addu  {{t}}, {{t}}, {{col}}
        lui   {{u}}, %hi({TABLE})
        addu  {{t}}, {{t}}, {{u}}
        lbu   {{out}}, %lo({TABLE})({{t}})
'''


def _cell(out, row, col, t, u):
    """The place of cell (col, row) into ``out`` (``t``, ``u``: scratch)."""
    return _CELL.format(out=out, row=row, col=col, t=t, u=u)


def _init(places):
    """00174F70: every place's delay (2 x (row + column): the game's own rule, its table) and turns (-90, 90),
    and the cursor on the place of the promotion's logo (the first for the Retired marker)."""
    return f'''
        lw    a0, -23516(gp)
        lh    v0, 2(a0)
        sltiu v1, v0, 62
        xori  v1, v1, 1
        subu  t5, v0, v1                 # the place: logo - (logo > 61)
        xori  v1, v0, 61
        movz  t5, zero, v1               # (the Retired marker: the first place)
        sltiu v1, t5, {places}
        movz  t5, zero, v1
        lui   at, 0xC2B4
        mtc1  at, f1                     # -90
        lui   at, 0x42B4
        mtc1  at, f0                     # 90
        move  t0, zero                   # row
    rows:
        move  t1, zero                   # column
    columns:
        {_cell('t2', 't0', 't1', 'v0', 'v1')}
        sltiu v0, t2, {places}
        beq   v0, zero, next
        addu  v1, t0, t1
        sll   v1, v1, 1
        sll   v0, t2, 1
        addu  v0, v0, a0
        sh    v1, {DELAYS}(v0)
        sll   v0, t2, 2
        sll   v1, t2, 3
        addu  v0, v0, v1
        addu  v0, v0, a0
        swc1  f1, 144(v0)
        bne   t2, t5, next
        swc1  f0, 148(v0)
        sh    t1, 4(a0)
        sh    t0, 6(a0)
    next:
        addiu t1, t1, 1
        slti  v0, t1, {COLUMNS}
        bne   v0, zero, columns
        nop
        addiu t0, t0, 1
        slti  v0, t0, {ROWS}
        bne   v0, zero, rows
        nop
        jr    ra
        nop
    '''


def _step(places):
    """In set-up's room (its logo-to-cell arithmetic, now in the new 00174F70): the cursor's step past the cells
    that are no place: a0 column, a1 row (as the game's cursor routine left them), t1 / t4 the step (-1, 0, 1).
    Uses t2, t3."""
    return f'''
        b     0x1751F4
        nop
    step:
        {_cell('t2', 'a1', 'a0', 't2', 't3')}
        sltiu t2, t2, {places}
        beq   t2, zero, further
        nop
        jr    ra
        nop
    further:
        addu  a0, a0, t1
        addiu t3, a0, {COLUMNS}
        slt   t2, a0, zero
        movn  a0, t3, t2
        addiu t3, a0, -{COLUMNS}
        slti  t2, a0, {COLUMNS}
        movz  a0, t3, t2
        addu  a1, a1, t4
        b     step
        andi  a1, a1, {ROWS - 1}
    '''


STEP = 0x175138                     # (``_step``'s label: two words in)


def _grid(places):
    """00175504...: every place's logo sprite (group 7) and frame (group 6), cell by cell."""
    ix, iy, isz = ICON
    fx, fy, fsz = FRAME
    return f'''
        move  s4, zero                   # row
    rows:
        move  s3, zero                   # column
    columns:
        {_cell('s5', 's4', 's3', 'v0', 'v1')}
        sltiu v0, s5, {places}
        beq   v0, zero, next
        sll   s1, s3, 2
        addu  s1, s1, s3
        sll   s1, s1, 2
        addu  s1, s1, s3
        sll   s1, s1, 1                  # 42 x column
        sll   s2, s4, 3
        addu  s2, s2, s4
        sll   s2, s2, 1
        addu  s2, s2, s4
        sll   s2, s2, 1                  # 38 x row
        li    a0, 7
        jal   0x1990F0
        sll   a1, s5, 1
        move  a0, v0
        addiu a1, s1, {ix}
        addiu a2, s2, {iy}
        li    a3, {isz}
        li    t0, {isz}
        move  t1, zero
        move  t2, zero
        li    t3, 128
        li    v1, 128
        jal   0x199170
        sw    v1, 0(sp)
        li    a0, 6
        jal   0x1990F0
        sll   a1, s5, 1
        move  a0, v0
        addiu a1, s1, {fx}
        addiu a2, s2, {fy}
        li    a3, {fsz}
        li    t0, {fsz}
        li    t1, 64
        li    t2, 152
        li    t3, 120
        li    v1, 208
        jal   0x199170
        sw    v1, 0(sp)
    next:
        addiu s3, s3, 1
        slti  v0, s3, {COLUMNS}
        bne   v0, zero, columns
        nop
        addiu s4, s4, 1
        slti  v0, s4, {ROWS}
        bne   v0, zero, rows
        nop
    '''


def _logo():
    """00175BC0: the logo of the cursor's cell (its place, past the Retired marker); the logo before it kept for a
    slide, as the game's."""
    return f'''
        addiu sp, sp, -16
        lw    a1, -23516(gp)
        sd    ra, 0(sp)
        lh    v0, 136(a1)
        slti  v0, v0, 10
        bne   v0, zero, cell
        lhu   v0, 2(a1)
        addiu v0, v0, 7
        sh    v0, 134(a1)
    cell:
        lh    a0, 4(a1)
        lh    v1, 6(a1)
        {_cell('v0', 'v1', 'a0', 'v0', 'v1')}
        sltiu v1, v0, {RETIRED_LOGO}
        xori  v1, v1, 1
        addu  v0, v0, v1
        sh    v0, 2(a1)
        addiu v0, v0, 7
        sh    v0, 8(a1)
        ld    ra, 0(sp)
        j     0x1A3628
        addiu sp, sp, 16
    '''


_ACROSS = '''
        lh    a0, 4(v1)
        lh    a1, 6(v1)
        sll   t1, s0, 1
        li    t2, 3
        subu  t1, t2, t1                 # the game's 1 (right): +1, 2 (left): -1
        jal   {step}
        move  t4, zero
        lw    v1, -23516(gp)
        sh    a0, 4(v1)
        b     0x1759D8
        sh    a1, 6(v1)
'''
_DOWN = '''
        move  v1, a0
        lh    a0, 4(v1)
        lh    a1, 6(v1)
        sll   t4, s0, 1
        li    t2, 3
        subu  t4, t2, t4                 # 1 (down): +1, 2 (up): -1
        jal   {step}
        move  t1, zero
        lw    v1, -23516(gp)
        sh    a0, 4(v1)
        sh    a1, 6(v1)
'''
_ICON_SLOT = '''
        slti  a0, s1, 61
        addu  a1, s0, v0
        addiu s0, s0, 12
        subu  a0, s1, a0
        lwc1  f21, 152(a1)
        addiu a0, a0, 8                  # the texture of the place's logo: place + 7, past the Retired marker's
        lwc1  f22, 144(a1)
        jal   0x198D28
        lwc1  f20, 148(a1)
'''
_CURSOR = f'''
        lh    a1, 4(a0)
        lh    a2, 6(a0)
        sll   v1, a1, 2
        lh    a3, 0(a0)
        sll   v0, a2, 3
        addu  v1, v1, a1
        addu  v0, v0, a2
        sll   v1, v1, 2
        sll   v0, v0, 1
        addu  v1, v1, a1
        addu  v0, v0, a2
        sll   v1, v1, 1
        sll   v0, v0, 1
        slti  a3, a3, 3
        addiu s1, v1, {CURSOR[0]}
        bne   a3, zero, 0x175D00
        addiu s0, v0, {CURSOR[1]}
'''

# (address, words of room): the routines replaced whole
ROOMS = {0x174F70: 84, 0x175130: 49, 0x1754A0: 72, 0x175BC0: 47, 0x1758EC: 19, 0x175994: 17, 0x176228: 9,
         0x175CA0: 17}


def _code(text, address, room):
    code = assemble(text, address)
    if len(code) > room * 4:
        raise ValueError(f'{address:08X}: {len(code) // 4} words in a room of {room}')
    return code + bytes(room * 4 - len(code))


# (address, the game's word, its new immediate or a function of the places): one immediate changed
def _immediates(places):
    last = max((p for p in range(places)), key=lambda p: (sum(cell_of(p)), p))
    turned = 144 + 12 * last
    bx, by, bsz = BIG
    ff, fy, fs = BIG_FRAME
    cx, cy, cs = CURSOR
    x0, y0, x1, y1 = SCISSOR
    words = [
        (0x1750F0, 0x2404036C, STATE_SIZE), (0x1750F8, 0x2406036C, STATE_SIZE),   # the state: malloc, memset
        (0x17525C, 0x2405007A, 2 * places), (0x175268, 0x2405007A, 2 * places),   # sprite groups 6, 7
        (0x175448, 0x24060036, cy), (0x17544C, 0x24070038, cs), (0x175450, 0x24080038, cs), (0x175460, 0x2405003E, cx),
        (0x175478, 0x240501A4, ff), (0x175480, 0x2406008F, fy), (0x175484, 0x24070098, fs), (0x175488, 0x24080098, fs),
        (0x1755CC, 0x240501AE, bx), (0x1755D4, 0x24060097, by), (0x1755D8, 0x24070080, bsz), (0x1755DC, 0x24080080, bsz),
        (0x175604, 0x240501AE, bx), (0x17560C, 0x24060097, by), (0x175610, 0x24070080, bsz), (0x175614, 0x24080080, bsz),
        (0x175678, 0x2406019A, ARROWS[0][0]), (0x17567C, 0x240700CB, ARROWS[0][1]),
        (0x1756A4, 0x24060232, ARROWS[1][0]), (0x1756A8, 0x240700CB, ARROWS[1][1]),
        (0x1756D0, 0x240601E6, ARROWS[2][0]), (0x1756D4, 0x24070083, ARROWS[2][1]),
        (0x175700, 0x240601E6, ARROWS[3][0]), (0x175704, 0x2407011A, ARROWS[3][1]),
        (0x175898, 0x2406000A, COLUMNS), (0x175940, 0x24060007, ROWS),            # the cursor's ranges
        (0x175AA0, 0x24A2000A, DELAYS), (0x175AB4, 0x28E8003D, places),           # the entry animation
        (0x175B5C, 0xC4A00360, turned), (0x175B70, 0xC4A00364, turned + 4), (0x175B80, 0xC4A00368, turned + 8),
        (0x176210, 0x2A22003D, places), (0x176280, 0x2A22003D, places),           # the drawing loops
        (0x1762B4, 0x3C050114, y1), (0x1762B8, 0x34A5009A, y0), (0x1762C0, 0x34A5022B, x1), (0x1762C8, 0x34A501B1, x0),
    ]
    divisor = SLIDE_DIVISOR
    x, y = _f32_high(float(bx)), _f32_high(float(by))
    words += [(a, 0x3C014120, divisor) for a in (0x175E3C, 0x175EB8, 0x175F38, 0x175F94)]
    words += [(a, 0x3C0143D7, x) for a in (0x175E4C, 0x175EC8)]
    words += [(a, 0x3C014317, y) for a in (0x175F48, 0x175FA4)]
    words += [(a, 0x24070097, by) for a in (0x175E7C, 0x175EAC, 0x175EF8, 0x175F28)]
    words += [(a, 0x240601AE, bx) for a in (0x175F78, 0x175FD4, 0x176004)]
    words += [(0x175E8C, 0x2631FF80, -bsz), (0x175F08, 0x26310080, bsz), (0x175F88, 0x2610FF80, -bsz),
              (0x175FE0, 0x26100080, bsz)]
    return words


# the archive's logo entries the game names (0-based entries, as its code numbers them)
SINGLES_SITES = ((0x127624, 0x24840701), (0x12A1D8, 0x24A50701), (0x173ED0, 0x24840701),
                 (0x1B7E04, 0x26650896), (0x1C14AC, 0x24A50896), (0x1E0D08, 0x24A50896), (0x2826C4, 0x25050896))
GROUP_SITES = ((0x174F54, 0x2404073F), (0x176844, 0x2404073F), (0x178B24, 0x2404073F))
RETIRED = (0x1C72DC, 0x2C62003D, 0x3862003D)        # sltiu v0, v1, 61 → xori v0, v1, 61


def patch(places, singles, group):
    """{address: bytes} of the picker for ``places`` choices (62-87) and the logos at the archive entries
    ``singles`` (the run of files) and ``group`` (the group), 0-based."""
    if not LOGOS - 1 < places <= PLACES:
        raise ValueError(f'{places} logo choices: the picker holds {LOGOS} to {PLACES}')
    out = {}
    for address, text in ((0x174F70, _init(places)), (0x175130, _step(places)), (0x1754A0, _grid(places)),
                          (0x175BC0, _logo()), (0x1758EC, _ACROSS.format(step=STEP)),
                          (0x175994, _DOWN.format(step=STEP)), (0x176228, _ICON_SLOT), (0x175CA0, _CURSOR)):
        out[address] = _code(text, address, ROOMS[address])
    for address, word, value in _immediates(places):
        out[address] = struct.pack('<I', (word & 0xFFFF0000) | (value & 0xFFFF))
    for address, word in SINGLES_SITES:
        out[address] = struct.pack('<I', (word & 0xFFFF0000) | singles)
    for address, word in GROUP_SITES:
        out[address] = struct.pack('<I', (word & 0xFFFF0000) | group)
    out[RETIRED[0]] = struct.pack('<I', RETIRED[2])
    out[TABLE] = CELLS + bytes(TABLE_ROOM - len(CELLS))
    return out


def _read(exe, address, size):
    p = executable_offset(exe, address, size)
    return bytes(exe[p:p + size])


def expected(exe):
    """Whether ``exe`` has the game's own words where ``patch`` goes (the stock KOC II executable's)."""
    checks = [(a, w) for a, w, _ in _immediates(PLACES)] + list(SINGLES_SITES) + list(GROUP_SITES) + [RETIRED[:2]]
    return all(struct.unpack('<I', _read(exe, a, 4))[0] == w for a, w in checks)


def stock(original):
    """{address: bytes} of the game's own code and tables where the patch goes, read from the disc's executable."""
    return {address: _read(original, address, len(code)) for address, code in patch(PLACES, 0, 0).items()}


def applied(exe, original, logos, singles=None, group=None):
    """The executable for a project with ``logos`` logos (the Retired marker counted): the game's own code and
    files for 62; the patch, naming the new runs, for more."""
    if logos <= LOGOS:
        changes = stock(original)
    else:
        if singles is None or group is None:
            raise ValueError('More logos need their runs of files in the archive.')
        changes = patch(min(logos, MOST) - 1, singles, group)
    out = bytearray(exe)
    for address, code in changes.items():
        p = executable_offset(out, address, len(code))
        out[p:p + len(code)] = code
    return bytes(out)


def logos_of(exe):
    """(the picker's choices: 61, or the patch's places; the run of single files; the group) the executable
    names — the game's own (61, 0701, 073F) when unpatched; None for an executable not laid out as the game's."""
    if exe is None:
        return None
    try:
        word = lambda a: struct.unpack('<I', _read(exe, a, 4))[0]
        draw, singles, group = word(0x176210), word(SINGLES_SITES[0][0]), word(GROUP_SITES[0][0])
    except (KeyError, ValueError, IndexError, struct.error):
        return None
    if (draw >> 16, singles >> 16, group >> 16) != (0x2A22, 0x2484, 0x2404):
        return None
    places = draw & 0xFFFF
    if places != LOGOS - 1 and not LOGOS - 1 < places <= PLACES:
        return None
    return places, singles & 0xFFFF, group & 0xFFFF
