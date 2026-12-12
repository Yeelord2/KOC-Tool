"""Dedicated artwork page for additional referees in both KOC II settings menus."""
import struct
from dataclasses import replace

from koctool.model.ascii_font import Code

START = 0x1A0A00
MARKER = b'REFSHEET'
MATCH_INIT = START + 16
MATCH_FREE = START + 0x70
MATCH_DRAW = START + 0xA0
CONFIG_INIT = START + 0xE0
CONFIG_DRAW = START + 0x120
# The texture list in Configuration flattens its two stock groups before our group.
CONFIG_SLOT = 18
DESCRIPTOR = 4816
FRAME = DESCRIPTOR + 32
# An expanded match page also goes through the native label renderer, whose
# descriptors start at stack offset 4320 and are twenty bytes apart.
DESCRIPTOR_INDEX = 28
EXPANDED_DESCRIPTOR = 4320 + 20 * DESCRIPTOR_INDEX
NAME_FIRST_ROW = 10
ART_PAGE = -1   # draft key only; the archive entry is allocated on Apply


def portrait_box(referee):
    index = referee - 11
    x, y = (index % 4) * 128, (index // 4) * 128
    return (x + 1, y + 1, x + 127, y + 127)


def name_box(referee):
    y = (NAME_FIRST_ROW + referee - 12) * 28
    return (0, y, 256, y + 28)


def entry_for(text):
    groups = text.document.entries
    if (groups[0x05C0].flag1, groups[0x05E3].flag1) != (4, 14):
        raise ValueError('The Configuration texture groups have a different layout.')
    return max(len(groups), max(text.replacements, default=-1) + 1)



def read(raw, start):
    pos = START-start
    if raw[pos:pos+8] == MARKER:
        return struct.unpack_from('<I',raw,pos+8)[0]
    return None


def sites(active, *, expanded=False):
    frame = EXPANDED_DESCRIPTOR + 32 if expanded else FRAME
    words = {
        0x1B9760: (0x27BDED30, 0x27BD0000 | (-frame & 0xffff)),
        0x1BB0A8: (0x27BD12D0, 0x27BD0000 | frame),
        0x1B9A40: (0x0C06C20C, 0x0C000000 | MATCH_INIT>>2),
        0x1BAFDC: (0x2411000D, 0x08000000 | MATCH_FREE>>2),
        0x1BAAB8: (0x28640000, 0x08000000 | MATCH_DRAW>>2),
        0x12BB08: (0x0C066288, 0x0C000000 | CONFIG_INIT>>2),
        0x12D644: (0x26230003, 0x08000000 | CONFIG_DRAW>>2),
    }
    return {a:struct.pack('<I',pair[int(active)]) for a,pair in words.items()}


def program(entry, *, expanded=False):
    descriptor = EXPANDED_DESCRIPTOR if expanded else DESCRIPTOR
    if not 0 < entry < 0x8000:
        raise ValueError('The new portrait sheet exceeds the game’s signed texture ID range.')
    raw = MARKER + struct.pack('<I',entry)
    def add(code):
        nonlocal raw
        assert START+len(raw)<=code.address
        raw=raw.ljust(code.address-START,b'\0')+code.finish()

    c=Code(MATCH_INIT)
    c.i(9,'sp','sp',-32);c.i(63,'ra','sp',24)
    c.jump(0x1B0830,True);c.nop()  # finish registering the last native sheet
    c.i(55,'ra','sp',24);c.i(9,'sp','sp',32)
    c.i(9,'a0','sp',descriptor)
    for offset in (0,8,16):c.i(63,'zero','a0',offset)
    c.jump(0x1B0830);c.li('a1',entry)
    add(c)

    c=Code(MATCH_FREE)
    c.jump(0x1B0958,True);c.i(9,'a0','sp',descriptor)
    c.jump(0x1BAFE4);c.li('s1',13)
    add(c)

    c=Code(MATCH_DRAW)
    if expanded:
        c.i(10,'a0','v1',11);c.branch('stock','a0',ne=True);c.i(9,'s0','v1',-11)
        c.shift('s1','s0',2,right=True);c.shift('s1','s1',7)
        c.i(12,'s0','s0',3);c.shift('s0','s0',7)
        c.jump(0x1BABD0);c.i(9,'s2','sp',descriptor)
    else:
        c.li('a0',11);c.branch('stock','v1','a0',ne=True);c.nop()
        c.i(9,'s2','sp',descriptor);c.move('s0','zero');c.jump(0x1BABD0);c.move('s1','zero')
    c.label('stock');c.jump(0x1BAAC0);c.i(10,'a0','v1',0)
    add(c)

    c=Code(CONFIG_INIT)
    c.i(9,'sp','sp',-32);c.i(63,'ra','sp',24)
    c.jump(0x198948,True);c.li('a0',entry)
    c.i(55,'ra','sp',24);c.jump(0x198A20);c.i(9,'sp','sp',32)
    add(c)

    c=Code(CONFIG_DRAW)
    if expanded:
        c.i(10,'a0','s1',11);c.branch('stock','a0',ne=True);c.nop()
        c.li('a0',8);c.jump(0x1990F0,True);c.move('a1','zero')
        c.i(9,'t0','s1',-11);c.i(12,'a2','t0',3);c.shift('a2','a2',7)
        c.shift('a3','t0',2,right=True);c.shift('a3','a3',7)
        c.move('a0','v0');c.li('a1',2);c.i(9,'t0','a2',128)
        c.jump(0x1994B0,True);c.i(9,'t1','a3',128)
    else:
        c.li('a0',11);c.branch('stock','s1','a0',ne=True);c.nop()
        c.li('a0',8);c.jump(0x1990F0,True);c.move('a1','zero')
        c.move('a0','v0');c.li('a1',2);c.move('a2','zero');c.move('a3','zero')
        c.li('t0',128);c.jump(0x1994B0,True);c.li('t1',128)
    c.i(35,'v1','gp',-24188);c.li('v0',CONFIG_SLOT)
    c.jump(0x12D878);c.i(41,'v0','v1',10)
    c.label('stock');c.jump(0x12D64C);c.i(9,'v1','s1',3)
    add(c)
    return raw


def stage(model, edits, files, pictures=None):
    """Stage the extra artwork and its executable reference in the same apply operation."""
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.conversion.image_conversion import image_to_texture
    from koctool.projects.file_replacement import FileReplacement
    from koctool.projects.project_replacements import ArchiveEdit
    from koctool.model import referee_art, referees
    from koctool.viewers.ArchivePreview import preview_payload
    from PIL import Image

    text = model.text
    exe_key = model.source.executable_key
    exe = files[exe_key].to_bytes() if exe_key in files else model.source.executable
    if len(referees.added_names(exe)) < 2:
        return
    previous = referees.portrait_sheet(model.source.executable)
    entry = referees.portrait_sheet(exe)
    current = edits.get(text.iso_key)
    changes = dict(current.replacements if current else text.replacements)
    source = 0x0B59
    refresh_duke = previous is None or changes.get(source) != text.replacements.get(source)
    if previous is not None and not refresh_duke and not pictures:
        return
    if previous is None:
        candidate = entry_for(text)
        if candidate in changes or entry not in (None, candidate):
            raise ValueError('The new referee texture entry is already in use. Reload Referees.')
        entry = candidate
        exe = referees.configure(exe, portrait_entry=entry)
        files[exe_key] = FileReplacement(exe)

    if refresh_duke:
        change = changes.get(source)
        if change is None:
            payload = text.read(source + 1)
        elif change.asset_data is not None:
            payload = change.asset_data
        else:
            payload = preview_payload(change.data,len(change.data),change.uncomp_size,bool(change.comp_flag))
        duke = referee_art.sheet_image(payload).crop((384,384,512,512))
    if previous is None:
        page = Image.new('RGBA', (512,512))
        page.paste(duke,(0,0))
        data = image_to_texture(page,'koc2')
    else:
        data = text.read(previous + 1)
    cells = dict(pictures or {})
    if previous is not None and refresh_duke:
        cells[(0,0,128,128)] = duke
    if cells:
        data = referee_art.rebuild(data, None, cells, cells)
    item = prepare_replacement(text.document,entry,data,'Store uncompressed','Referee portrait sheet',text.game)
    if entry in changes:
        item = replace(changes[entry],data=item.data,asset_data=data,uncomp_size=item.uncomp_size,comp_flag=item.comp_flag)
    elif entry >= len(text.document.entries):
        item = replace(item,filename=f'file{entry:04X}.tm2',append_group=1,asset_data=data)
    changes[entry] = item
    edits[text.iso_key] = ArchiveEdit(text.document,changes,text.game,None,text.baseline)
    files[text.iso_key] = build_archive(text.document,changes,text.game)
