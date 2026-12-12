"""Enable expanded KOC II entrance sound IDs in matches and Edit Mode."""
import hashlib
import struct

from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.wrestler_audio import ENTRANCE_BASES, ANNOUNCEMENT_BANKS

SERIAL = 'SLPM_656.02'
STOCK_AFS_COUNT = 9003
VALIDATORS = {21: 0x19DCE8, 22: 0x19DD6C, 23: 0x19DD40, 24: 0x19DD14}
ANNOUNCER_START = 0x229624
ANNOUNCER_END = 0x2296BC
ANNOUNCER_STOCK = '61733a2c3217bc73aa3b58f5b4377517ca608c0d148c3d2404839d8ef663a089'


def _announcement_lookup():
    """Use the one appended recording for any announcer, keeping native banks."""
    _, bases = ANNOUNCEMENT_BANKS[SERIAL]
    code = Code(ANNOUNCER_START)
    # This function's prologue has already called the settings getter and
    # saved the entrant index in s0.
    code.i(36, 'a3', 'v0', 0x19)
    code.shift('v1', 's0', 3)
    code.r(0x21, 'v1', 'v1', 's0')
    code.shift('v1', 'v1', 2)
    code.i(35, 'v0', 'gp', -0x5FF0)
    code.r(0x21, 'v1', 'v1', 'v0')
    code.i(37, 'a1', 'v1', 0x16)
    code.i(13, 'v1', 'zero', 0xFFFF)
    code.branch('return', 'a1', 'v1')
    code.move('v0', 'zero')
    code.i(11, 'a2', 'a1', STOCK_AFS_COUNT - bases[0])
    code.branch('play', 'a2')
    code.li('a2', bases[0])
    code.branch('play', 'a3')
    code.li('v1', 1)
    for announcer in (1, 2, 3):
        code.branch(f'announcer{announcer}', 'a3', 'v1')
        code.li('v1', announcer + 1)
    code.branch('play')
    code.move('a2', 'zero')
    for announcer in (1, 2):
        code.label(f'announcer{announcer}')
        code.branch('play')
        code.li('a2', bases[announcer])
    code.label('announcer3')
    code.li('a2', bases[3])
    code.label('play')
    code.r(0x21, 'v0', 'a1', 'a2')
    code.label('return')
    code.i(55, 's0', 'sp', 0)
    code.i(55, 'ra', 'sp', 8)
    code.ret()
    code.i(9, 'sp', 'sp', 16)
    result = code.finish()
    if len(result) > ANNOUNCER_END - ANNOUNCER_START:
        raise ValueError('Expanded ring call routine exceeds its original space.')
    return result.ljust(ANNOUNCER_END - ANNOUNCER_START, b'\0')


def _variant_lookup(first, count, start):
    _, bases = ANNOUNCEMENT_BANKS[SERIAL]
    table = ANNOUNCER_END - 20
    c = Code(ANNOUNCER_START)
    c.i(36, 'a3', 'v0', 0x19)
    c.i(12, 'a3', 'a3', 3)
    c.shift('v1', 's0', 3)
    c.r(0x21, 'v1', 'v1', 's0')
    c.shift('v1', 'v1', 2)
    c.i(35, 'v0', 'gp', -0x5FF0)
    c.r(0x21, 'v1', 'v1', 'v0')
    c.i(37, 'a1', 'v1', 0x16)
    c.i(13, 'v1', 'zero', 0xFFFF)
    c.branch('return', 'a1', 'v1')
    c.move('v0', 'zero')
    c.i(11, 'a2', 'a1', STOCK_AFS_COUNT - bases[0])
    c.branch('native', 'a2', ne=True)
    c.li('a2', bases[0])
    c.branch('return', 'a3')
    c.r(0x21, 'v0', 'a1', 'a2')
    c.i(9, 'v1', 'a1', -first)
    c.i(11, 'a2', 'v1', count)
    c.branch('return', 'a2')
    c.shift('a2', 'v1', 1)
    c.r(0x21, 'a2', 'a2', 'v1')
    c.r(0x21, 'a2', 'a2', 'a3')
    c.branch('return')
    c.i(9, 'v0', 'a2', start-1)
    c.label('native')
    c.shift('v1', 'a3', 1)
    c.i(15, 'a2', 'zero', (table+0x8000)>>16)
    c.r(0x21, 'a2', 'a2', 'v1')
    c.i(37, 'a2', 'a2', table & 0xffff)
    c.r(0x21, 'v0', 'a1', 'a2')
    c.label('return')
    c.i(55, 's0', 'sp', 0)
    c.i(55, 'ra', 'sp', 8)
    c.ret()
    c.i(9, 'sp', 'sp', 16)
    routine = c.finish()
    if len(routine) > table-ANNOUNCER_START:
        raise ValueError('Ring announcer variant lookup exceeds its original space.')
    return routine.ljust(table-ANNOUNCER_START, b'\0') + struct.pack('<4H4s3H2x', *bases, b'KORA', first, count, start)


def patch_executable(executable, catalogue, entries, routing=(0, 0, 0)):
    if len(entries) <= STOCK_AFS_COUNT:
        return executable
    output = bytearray(executable)

    def put_word(address, original, replacement, *, replace_immediate=False):
        offset = executable_offset(executable, address, 4)
        current, = struct.unpack_from('<I', executable, offset)
        if current not in (original, replacement) and not (
                replace_immediate and current >> 16 == replacement >> 16):
            raise ValueError(f'Unrecognized KOC II match audio routine at {address:08X}.')
        struct.pack_into('<I', output, offset, replacement)

    enabled = set()
    for category, base in ENTRANCE_BASES.items():
        rows = catalogue[str(category)]
        codes = [
            row['source'] - 1 for row in rows
            if 0 < row['source'] and base + row['source'] - 1 < len(entries)
            and entries[base + row['source'] - 1].block_size
        ]
        if not any(base + code >= STOCK_AFS_COUNT for code in codes):
            continue
        limit = max(len(rows) - 1, max(codes) + 1)
        if limit > 0x7FFF:
            raise ValueError('Expanded KOC II entrance sounds exceed the signed sound ID range.')
        # The original routine compares the ID with the number of rows.
        # Added entries use sparse IDs derived from their actual AFS index.
        put_word(VALIDATORS[category], 0x0062182A, 0x2C630000 | limit,
                 replace_immediate=True)
        enabled.add(category)

    if 22 in enabled:
        # The entrance choreography table has five bytes per native theme.
        # Added themes use the game's default timing instead of reading past it.
        put_word(0x22469C, 0x3404FFFF, 0x3C04003C)
        put_word(0x2246B8, 0x10E400A9, 0x2CE200F0)
        put_word(0x2246BC, 0x00A0802D, 0x104000A8)
        put_word(0x2246C0, 0x3C03003C, 0x00A0802D)
        put_word(0x2246C4, 0x24641CB0, 0x24841CB0)
    if 24 in enabled:
        offset = executable_offset(executable, ANNOUNCER_START, ANNOUNCER_END - ANNOUNCER_START)
        shared = _announcement_lookup()
        current = executable[offset:offset + len(shared)]
        payload = _variant_lookup(*routing) if routing[1] else shared
        variant = current[-12:-8] == b'KORA' and current == _variant_lookup(*struct.unpack_from('<3H', current, len(current)-8))
        if current != shared and not variant and hashlib.sha256(current).hexdigest() != ANNOUNCER_STOCK:
            raise ValueError('Unrecognized KOC II ring-announcer lookup.')
        output[offset:offset + len(payload)] = payload

    if enabled:
        # Appearance loads the four saved sound IDs, adds one (FFFF = None),
        # then scans unlocked catalogue rows for that source. The branch at
        # 15A708 used to overwrite the search key with zero when it exceeded
        # the row count. Keep the key for the bounded search at 15A73C–15A798.
        # A missing or locked source still falls back to row zero.
        put_word(0x15A70C, 0xA6800000, 0x00000000)
        # Apply the speech stream limit at build too, including older projects.
        offset = executable_offset(executable, 0x296D0C, 8)
        limit, fallback = struct.unpack_from('<2I', executable, offset)
        if (limit >> 16, fallback >> 16) != (0x2CC3, 0x2402) or (fallback & 65535) + 1 != (limit & 65535):
            raise ValueError('Unrecognized KOC II speech stream limit.')
        if len(entries) > 0x7FFF:
            raise ValueError('Expanded KOC II AFS exceeds the supported stream count.')
        struct.pack_into('<2I', output, offset, 0x2CC30000 | len(entries),
                         0x24020000 | (len(entries) - 1))
    return bytes(output)


def prepare_build(app, replacements):
    """Fix existing projects on rebuild, including their already imported audio."""
    if app.iso_reader.get_game_name() != SERIAL:
        return replacements

    from koctool.archive.archive_injection import ArchivePlan
    from koctool.archive.file_types import decoded_entry, decoded_plan_entry
    from koctool.archive.archive_injection import parse_archive
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.afs_import import KOC2_AFS, current_entries
    from koctool.model.edit_text import parse_catalog, project_executable
    from koctool.projects.file_replacement import FileReplacement

    entries = current_entries(app.current_iso_path, KOC2_AFS, app.archive_edits, replacements)
    if len(entries) <= STOCK_AFS_COUNT:
        return replacements
    key = '/DATA/KC2FIRE.000'
    replacement = replacements.get(key)
    with IsoImage(app.current_iso_path) as iso:
        if isinstance(replacement, ArchivePlan):
            raw = decoded_plan_entry(replacement, 2010)
        elif replacement is not None:
            from pathlib import Path
            data = replacement.data if isinstance(replacement, FileReplacement) else Path(replacement).read_bytes()
            raw = decoded_entry(parse_archive(data, iso.game), 2010)
        else:
            with iso.view(next(entry for entry in iso.entries if entry.path == key)) as view:
                archive = parse_archive(view, iso.game)
                raw = decoded_entry(archive, 2010)
                del archive
        executable = project_executable(iso, replacements)
    if executable is None:
        raise ValueError('The KOC II executable for the audio fix could not be read.')
    from koctool.model import pre_entrance_calls
    catalogue = parse_catalog(raw)
    entries, linked = pre_entrance_calls.build_bank(app, replacements, entries, catalogue)
    from koctool.model import announcement_variants
    entries, routing = announcement_variants.build_bank(app, replacements, entries, catalogue)
    output = patch_executable(executable, catalogue, entries, routing)
    if any(row['source'] - 1 >= pre_entrance_calls.FIRST_CUSTOM for row in catalogue['24']):
        output = pre_entrance_calls.patch(output, *linked)
    if output != executable:
        replacements['/' + SERIAL] = FileReplacement(output)
    return replacements
