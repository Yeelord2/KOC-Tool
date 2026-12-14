"""KOC II manual match selection. Store extra outfits outside the game's
saveable four-reference roster, indexed by wrestler ID and attire.
"""
import struct

from koctool.model.ascii_font import Code
from koctool.model.attire_badges import SELECT, STEP, build_sheets
from koctool.model.created_wrestler_capacity import align, segments
from koctool.model.wrestler_additions import SIZE
from koctool.model.wrestler_records import MODERN

BASE = 0x427000
DATA = BASE + 0x200
OFFSET = 0xFF000
BSS_END = 0x426A70
INITIAL_BREAK = 0x3A3900


def runtime(bank):
    # One 32-byte row per ID through the last extended wrestler. Word zero
    # is the total count (zero delegates to stock), words 4..7 are pointers.
    limit = max(bank)+1
    code = Code(BASE)

    def lookup(fail):
        # t2 = unsigned wrestler ID. Preserve a0, a1, v0 and v1 for stock.
        code.i(11, 't1', 't2', limit)
        code.branch(fail, 't1')
        code.shift('t3', 't2', 5)
        code.i(15, 't1', 'zero', DATA >> 16)
        code.r(0x21, 't1', 't1', 't3')
        code.i(35, 't3', 't1', DATA & 65535)
        code.branch(fail, 't3')
        code.nop()

    # Only the manual attire cycle at 1288C8 sees this count. Other callers
    # (random selection, edit mode, save and mode sync) retain their counts.
    count = code.pc
    code.i(35, 't1', 'gp', -0x5F34)
    code.branch('stock_count', 't1', ne=True)
    code.i(37, 't2', 'a0', 0)
    lookup('stock_count')
    code.ret()
    code.move('v0', 't3')
    code.label('stock_count')
    code.jump(0x115D18)
    code.nop()

    # At 114A24, v0=bank*4, v1=ID*64, a1=slot*2, a0=descriptor
    # base. The original delay slot already set t0 to the output body.
    unpack = code.pc
    code.i(11, 't1', 'a1', 8)
    code.branch('stock', 't1', ne=True)
    code.shift('t2', 'v1', 6, right=True)
    code.branch('fallback', 'v0', ne=True)
    code.nop()
    lookup('fallback')
    # A selection left over from another wrestler must never index flags.
    code.shift('t4', 'a1', 1, right=True)
    code.r(0x2B, 't3', 't4', 't3')
    code.branch('fallback', 't3')
    code.nop()
    code.i(41, 't2', 's0', 0)
    code.i(40, 't4', 's0', 2)
    code.shift('t2', 'a1', 1)
    code.r(0x21, 't1', 't1', 't2')
    code.i(35, 'a1', 't1', DATA & 65535)
    code.jump(0x114A60)
    code.i(9, 'a1', 'a1', 2)
    code.label('fallback')
    code.move('a1', 'zero')
    code.label('stock')
    code.jump(0x114A2C)
    code.r(0x21, 'v1', 'v1', 'a0')

    # Never let an extended selection reach the four-reference packer.
    pack = code.pc
    code.i(11, 't1', 'a1', 4)
    code.branch('pack', 't1', ne=True)
    code.nop()
    code.ret()
    code.move('v0', 'zero')
    code.label('pack')
    code.emit(0x27BDFFB0)
    code.jump(0x115190)
    code.emit(0xFFB10008)

    # Redirect only the UV call, keeping the game's original sprite and fade.
    # The delay slot sets a2 to 160. a3 and t1 are the native top and bottom.
    _, left, top, width, _, x, y = SELECT
    badge = code.pc
    code.i(11, 't2', 's0', 4 * STEP)
    code.branch('draw', 't2', ne=True)
    code.i(11, 't2', 's0', 8 * STEP)
    code.branch('extra', 't2', ne=True)
    code.nop()
    code.li('a3', top)
    code.jump(0x1994B0)
    code.li('t1', top + STEP)
    code.label('extra')
    code.li('a2', x)
    code.li('t0', x + width)
    code.i(9, 'a3', 'a3', y - top - 4 * STEP)
    code.i(9, 't1', 't1', y - top - 4 * STEP)
    code.label('draw')
    code.jump(0x1994B0)
    code.nop()

    raw = code.finish()
    if len(raw) > DATA - BASE:
        raise ValueError('Extended attire code exceeds the reserved header.')
    payload = bytearray(raw.ljust(DATA - BASE + limit * 32, b'\0'))
    for wid, records in sorted(bank.items()):
        entry = DATA - BASE + 32 * wid
        struct.pack_into('<I', payload, entry, 4 + len(records))
        for slot, record in enumerate(records, 4):
            struct.pack_into('<I', payload, entry + 4*slot, BASE + len(payload))
            payload.extend(record.ljust(align(SIZE), b'\0'))
    hooks = {0x1288C8: (0x0C045746, 0x0C000000 | (count >> 2)),
             0x114A24: (0x00641821, 0x08000000 | (unpack >> 2)),
             0x115188: (0x27BDFFB0, 0x08000000 | (pack >> 2)),
             0x11518C: (0xFFB10008, 0),
             0x12912C: (0x0C06652C, 0x0C000000 | (badge >> 2))}
    return payload, hooks


def patch(exe, bank):
    if not bank:
        return exe
    for wid, records in bank.items():
        if not 0 <= wid < 32767 or not 1 <= len(records) <= 4:
            raise ValueError('Invalid extended attire selection.')
        if any(len(r) != SIZE or struct.unpack_from('<H', r)[0] != wid for r in records):
            raise ValueError('An extended attire does not belong to this wrestler.')
    ph, headers = segments(exe)
    hp = ph + len(headers)*32
    if not any(h[0] == 1 and h[1:3] == (0x1000, 0x100000) and h[4] >= 0x189490
               for _, h in headers):
        raise ValueError('Unrecognized KOC II executable layout.')
    if (hp + 32 > 0x1000 or exe[hp:hp+32] != bytes(32) or
            any(h[0] == 1 and h[2]+h[5] > BASE for _, h in headers)):
        raise ValueError('The extra attire segment conflicts with another extension, such as extra created-wrestler slots.')
    payload, hooks = runtime(bank)
    # The allocator at 316020 takes its first address from a writable word
    # in the second PT_LOAD. SetupHeap and the arena size alone do not move
    # it. Otherwise the opening sound sequence overwrites the unpack hook.
    if not any(h[0] == 1 and h[2] - h[1] == OFFSET and
               h[2] <= INITIAL_BREAK and INITIAL_BREAK + 4 <= h[2] + h[4]
               and h[2] + h[5] == BSS_END for _, h in headers):
        raise ValueError('Unrecognized KOC II heap layout. Cannot build the attire extension.')
    # Shift allocations by whole pages to preserve the original alignment.
    # Keep the BSS clear loop at its original end so it never erases the code.
    end = BSS_END + align(BASE + len(payload) - BSS_END, 0x1000)
    if end + 0x101000 >= 0x1ffeff0:
        raise ValueError('The extended attire data exceeds the KOC II memory arena.')
    hooks[INITIAL_BREAK] = BSS_END, end
    for addr, old, part in ((0x1001D0, 0x3C040042, (end+0x8000) >> 16),
                            (0x1001D8, 0x24846A70, end & 65535),
                            (0x289488, 0x3C010042, (end+0x8000) >> 16),
                            (0x28948C, 0x24216A70, end & 65535)):
        hooks[addr] = old, (old & 0xffff0000) | part
    checks = {0x316044: 0x3C12003A, 0x316068: 0x8E423900, 0x31606C: 0x8E423900,
              0x3160AC: 0xAE503900, 0x100120: 0x3C030042, 0x100124: 0x24425B00,
              0x100128: 0x24636A70, 0x1288CC: 0x8F84A168,
              0x114A00: 0x00041980, 0x114A10: 0x00052840, 0x114A20: 0x240608ED,
              0x115D3C: 0x9062000A, 0x1290E0: 0x00028040, 0x1290E4: 0x02028021,
              0x114A28: 0x26080008, 0x114A2C: 0x00651821, 0x114A60: 0x90A30000,
              0x115190: 0x00C0882D, 0x1290F0: 0x0C06643C, 0x1290F4: 0x00108100,
              0x129100: 0x26130118, 0x12911C: 0x26090148, 0x129120: 0x24080140,
              0x129128: 0x0260382D, 0x129130: 0x240600A0}
    checks.update({addr: pair[0] for addr, pair in hooks.items()})
    for addr, expected in checks.items():
        if exe[addr-OFFSET:addr-OFFSET+4] != struct.pack('<I', expected):
            raise ValueError(f'Unexpected KOC II value at {addr:08X}. Cannot build the attire extension.')
    pos = align(len(exe), 0x1000)
    out = bytearray(exe.ljust(pos, b'\0'))
    struct.pack_into('<H', out, 44, len(headers)+1)
    struct.pack_into('<8I', out, hp, 1, pos, BASE, BASE, len(payload), len(payload), 7, 0x1000)
    for addr, (_, word) in hooks.items():
        struct.pack_into('<I', out, addr-OFFSET, word)
    return bytes(out + payload)


def prepare_build(session, replacements):
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import project_executable
    from koctool.model.wrestler_audio import read_archive_entries
    from koctool.model.attire_slots import native_roster
    from koctool.projects.file_replacement import FileReplacement

    key = '/DATA/KC2FIRE.000'
    if session.serial != MODERN or key not in replacements:
        return replacements
    roster, = read_archive_entries(session.current_iso_path, 'KC2FIRE.000', [1999],
                                    session.archive_edits, replacements)
    native, bank = native_roster(roster)
    if not bank:
        return replacements
    result = dict(replacements)
    with IsoImage(session.current_iso_path) as iso:
        exe = project_executable(iso, replacements)
        if not exe:
            raise ValueError('The KOC II executable could not be read.')
        result['/' + MODERN] = FileReplacement(patch(exe, bank))
        result[key] = build_sheets(session, replacements, iso, native)
    return result
