"""Additional KOC II ring designs. Keep physical files independent and use a native
ring layout for corner placement. The stock ring and fan parsers are equivalent
linear searches; their old instruction space holds both loops and the new slots.
"""
from dataclasses import dataclass
import hashlib
import struct
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

STOCK, LIMIT = 27, 30
START, FAN, END = 0x1B4A30, 0x1B4CD8, 0x1B4D98
META, POINTERS = 0x1B4C20, FAN + 16
MAGIC = b'KOCRING1'
COUNT = META + 8
FLAGS, TEMPLATES, BASES, NAMES = META+9, META+12, META+16, META+28
NAME_BYTES = 32
ORIGINAL = '44fef821d4b62ee130b51a5c4886411403d49dcde26fdde6843957eb01f1525d'
# Pointers used by the original ring/fan rule-file comparisons, in their original order.
RING_WORDS = (0x3ad8c8,0x3ad8d8,0x3ad8e8,0x3e5298,0x3e52a0,0x3e52a8,0x3e52b0,0x3e52b8,0x3e52c0,0x3ad8f8,0x3ad908,0x3ad918,0x3e52c8,0x3ad930,0x3ad940,0x3ad950,0x3e52d0,0x3e52d8,0x3ad960,0x3ad970,0x3e52e0,0x3ad980,0x3ad990,0x3ad9a8,0x3ad9c0,0x3ad9d0,0x3e52e8)
FAN_WORDS = tuple(0x3b0000 + i for i in (-9760,-9744,-9728,-9712,-9696,-9680,-9656,-9632,-9608))


@dataclass(frozen=True)
class Ring:
    name: str
    base: int
    template: int
    flag: int = 0


def _at(exe, addr, size):
    pos = executable_offset(exe, addr, size)
    return exe[pos:pos+size]


def entries(exe):
    if _at(exe,META,8) != MAGIC:
        return ()
    n = _at(exe,COUNT,1)[0] - STOCK
    if not 1 <= n <= LIMIT-STOCK:
        raise ValueError('Invalid additional ring count.')
    return tuple(Ring(_at(exe,NAMES+i*NAME_BYTES,NAME_BYTES).split(b'\0')[0].decode('cp932'),
                      struct.unpack('<I',_at(exe,BASES+i*4,4))[0],
                      _at(exe,TEMPLATES+i,1)[0],_at(exe,FLAGS+i,1)[0]) for i in range(n))


def layout_id(exe, ring):
    return ring if ring < STOCK else entries(exe)[ring-STOCK].template


def _runtime(rings):
    count = STOCK + len(rings)
    data = bytearray(END-START)
    def put(address, content):
        data[address-START:address-START+len(content)] = content
    c = Code(START)
    hooks = {}
    def hook(address, old, delay, *, link=False):
        hooks[address] = (old, ((0x0c000000 if link else 0x08000000) | (c.pc >> 2), delay))
    def address(reg, value):
        c.i(15,reg,'zero',(value+0x8000)>>16); c.i(9,reg,reg,value)
    def indexed(dst, idx, addr, op):
        c.i(15,dst,'zero',(addr+0x8000)>>16); c.r(0x21,dst,dst,idx); c.i(op,dst,dst,addr)
    # Both rule parsers receive their token on the caller's stack; keep the loop
    # registers across strcmp, including all original callee-saved values.
    address('a2',POINTERS);c.li('a3',count)
    parse=c.pc
    c.i(9,'sp','sp',-32)
    for i,r in enumerate(('s2','s3','s4')):c.i(63,r,'sp',i*8)
    c.move('s2','a2');c.move('s3','zero');c.move('s4','a3')
    c.label('word');c.i(35,'a1','s2',0);c.jump(0x30c884,True);c.i(9,'a0','sp',32)
    c.branch('found','v0');c.i(9,'s2','s2',4)
    c.i(9,'s3','s3',1);c.branch('word','s3','s4',ne=True);c.nop()
    c.branch('exit');c.nop()
    c.label('found');c.i(40,'s3','s1',0)
    c.label('exit')
    for i,r in enumerate(('s2','s3','s4')):c.i(55,r,'sp',i*8)
    c.jump(0x1b525c);c.i(9,'sp','sp',32)
    # Select independent model/texture groups, then let the native match
    # initializer use the template ID for its twenty-byte layout and corners.
    hook(0x1030ac,(0x3c060032,0x00c23021),0)
    c.i(11,'v1','a0',STOCK);c.branch('added_files','v1');c.nop()
    c.i(15,'a2','zero',0x32);c.jump(0x1030b4);c.r(0x21,'a2','a2','v0')
    c.label('added_files');indexed('a2','v0',BASES-4*STOCK,35)
    indexed('a3','a0',TEMPLATES-STOCK,36);c.move('a0','a3')
    c.shift('v0','a0',2);c.jump(0x1030c4);c.i(9,'a3','a2',10)
    # Added flags are private. The memory-card byte after ring 26 belongs to fans.
    hook(0x101440,(0x27bdffe0,0xffb00000),0)
    c.li('v0',14);c.branch('status','a0','v0',ne=True);c.i(9,'v1','a1',-STOCK)
    c.i(11,'v0','v1',len(rings));c.branch('status','v0');c.nop()
    indexed('v0','v1',FLAGS,36);c.ret();c.nop()
    c.label('status');c.i(9,'sp','sp',-32);c.jump(0x101448);c.i(63,'s0','sp',0)
    # Only redirect option 14. Referee extensions own the upstream count-table
    # pointer. The native lock-file parser keeps its original 160-byte layout.
    hook(0x1b98f8,(0x02451821,0x80620000),0x02451821)
    c.li('v0',14);c.branch('count1','s2','v0',ne=True);c.nop();address('v1',COUNT)
    c.label('count1');c.jump(0x1b9900);c.i(32,'v0','v1',0)
    hook(0x1ba0f8,(0x00441021,0x80440000),0)
    c.li('a1',14);c.branch('count2','v0','a1',ne=True);c.r(0x21,'v0','v0','a0')
    address('v0',COUNT)
    c.label('count2');c.jump(0x1ba100);c.i(32,'a0','v0',0)
    # Last two thumbnail cells form a 256-wide label area. Both menus have
    # this texture loaded already: descriptor 13 in Match and slot 11 in Configuration.
    hook(0x1b93a8,(0x10000004,0x0200382d),0x0200382d)
    c.i(11,'v0','s0',STOCK);c.branch('new_label','v0');c.nop()
    c.jump(0x1b93bc);c.nop()
    c.label('new_label');c.i(9,'a3','s0',5);c.move('v0','sp')
    c.jump(0x1b8c70,True);c.li('a2',13);c.jump(0x1b93c8);c.nop()
    hook(0x12dfcc,(0x0c04ae26,0x0220202d),0x0220202d,link=True)
    c.li('v0',14);c.branch('old_label','s1','v0',ne=True);c.i(10,'v0','s2',STOCK)
    c.branch('old_label','v0',ne=True);c.nop()
    c.jump(0x198d28,True);c.li('a0',11);c.li('s0',1);c.i(9,'t4','s2',-13)
    c.jump(0x12e034);c.shift('v0','t4',3)
    c.label('old_label');c.jump(0x12b898);c.nop()
    hook(0x12e074,(0x0c066678,0xafac0008),0xafac0008,link=True)
    c.li('v0',14);c.branch('regular_draw','s1','v0',ne=True);c.i(10,'v0','s2',STOCK)
    c.branch('regular_draw','v0',ne=True);c.nop();c.jump(0x1999e0,True);c.nop()
    c.i(35,'a0','sp',120);c.jump(0x198d28,True);c.i(35,'a0','a0',0)
    c.jump(0x12e07c);c.nop()
    c.label('regular_draw');c.jump(0x1999e0);c.nop()
    if c.pc > META:raise ValueError('Ring code exceeds its reserved region.')
    put(START,c.finish())
    f=Code(FAN);f.i(15,'a2','zero',0x1b);f.i(9,'a2','a2',POINTERS+LIMIT*4)
    f.jump(parse);f.li('a3',9);put(FAN,f.finish())
    put(META,MAGIC+bytes([count]))
    for i,r in enumerate(rings):
        name=r.name.encode('cp932')
        if not 0<len(name)<NAME_BYTES or b'\0' in name or not 0<=r.template<STOCK or r.flag not in (0,2) or not 0<r.base<0x7ff5:
            raise ValueError('Invalid ring name, template, availability or archive entry.')
        put(NAMES+i*NAME_BYTES,name+b'\0')
        put(BASES+4*i,struct.pack('<I',r.base));put(FLAGS+i,bytes([r.flag]));put(TEMPLATES+i,bytes([r.template]))
    names=(*RING_WORDS,*(NAMES+i*NAME_BYTES for i in range(LIMIT-STOCK)),*FAN_WORDS)
    put(POINTERS,struct.pack(f'<{len(names)}I',*names))
    hooks[0x103094]=((0x2c82001b,),(0x2c820000|count,))
    return bytes(data),hooks


def configure(exe, rings):
    rings=tuple(rings);old=entries(exe)
    if not 1<=len(rings)<=LIMIT-STOCK:raise ValueError('All additional ring slots are in use.')
    new,hooks=_runtime(rings)
    prior, installed = _runtime(old) if old else (None,{})
    block=_at(exe,START,END-START)
    if (block!=prior if old else hashlib.sha256(block).hexdigest()!=ORIGINAL):
        raise ValueError('The ring rule parser was changed outside Arenas.')
    out=bytearray(exe)
    def write(a,b):
        i=executable_offset(exe,a,len(b));out[i:i+len(b)]=b
    for a,(native,wanted) in hooks.items():
        expected=installed[a][1] if old else native
        if _at(exe,a,4*len(expected))!=struct.pack(f'<{len(expected)}I',*expected):
            raise ValueError(f'The ring menu or loader was modified at {a:08X}.')
        write(a,struct.pack(f'<{len(wanted)}I',*wanted))
    if _at(exe,0x3a514c,2)!=struct.pack('<H',STOCK+len(old)):
        raise ValueError('The ring count has a different layout.')
    write(0x3a514c,struct.pack('<H',STOCK+len(rings)));write(START,new)
    return bytes(out)

@dataclass(frozen=True)
class Import:
    slot: int
    template: int
    name: str
    label: object
    look: object
    corner_pictures: dict


def prepare(source, ring, template, slot, name, label):
    from koctool.model import arena_picture
    from koctool.model.arena_art import KOC2, RED, GREEN
    if source.profile not in (RED, GREEN) or ring not in dict(source.rings):
        raise ValueError('Choose a ring with artwork on a KOC1 disc.')
    seen = arena_picture.converted(source.look(ring, arena_picture.FINE), source.profile, KOC2)
    pictures = {f'{kind}{n}': source.piece_picture(ring, f'{kind}{n}')
                for kind in ('pad', 'turnbuckle') for n in range(1, 5)}
    return Import(slot, template, name, label, seen, pictures)


def stage(model, draft, edits, files):
    from dataclasses import replace
    from PIL import Image
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.conversion.image_conversion import image_to_texture
    from koctool.model import arena_art, arena_parts, arena_picture, arena_textures, referee_art
    from koctool.projects.file_replacement import FileReplacement
    from koctool.projects.project_replacements import ArchiveEdit
    text, key = model.text, model.assets.executable_key
    exe = files[key].to_bytes() if key in files else model.assets.executable
    previous = entries(exe)
    if draft.slot != STOCK + len(previous) or draft.slot >= LIMIT:
        raise ValueError('The available ring slots changed. Reopen the ring importer.')
    if not 0 <= draft.template < STOCK:
        raise ValueError('Select an original KOC2 ring layout.')
    if draft.name in arena_art.ring_names(exe):
        raise ValueError('Choose a distinct ring name so rule files can identify it.')
    changes = dict(edits[text.iso_key].replacements if text.iso_key in edits else text.replacements)
    base = max(len(text.document.entries), max(changes, default=-1) + 1)
    new_exe = configure(exe, (*previous, Ring(draft.name, base, draft.template)))
    def current(index):
        if index not in changes or text.replacements.get(index) is changes[index]:
            return bytes(text.read(index + 1))
        item = changes[index]
        if item.comp_flag:
            from koctool.archive.archive_injection import decompress_comp
            return decompress_comp(item.data)
        return item.data
    def store(index, data, group=None, suffix=None):
        item = prepare_replacement(text.document, index, data, 'Store uncompressed', 'Arena Editor', text.game)
        if group is not None:
            item = replace(item, append_group=group, filename=f'file{index:04X}.{suffix}', asset_data=data)
        elif index in changes:
            item = replace(changes[index], data=data, asset_data=data, comp_flag=0, uncomp_size=len(data))
        changes[index] = item
    first, texture = arena_parts.ring_files(model.assets, draft.template)
    models = [current(first - 1 + i) for i in range(10)]
    textures = [current(texture - 1 + i) for i in range(2)]
    pieces, _ = arena_parts.ring_parts(model.assets, draft.template)
    picked = set()
    for bank, original in enumerate(textures):
        slots = range(7, 10) if bank else range(0, 7)
        live = [models[i] for i in slots if not arena_parts._empty(models[i])]
        pixels = None
        if bank == 0:
            pixels = arena_picture.repainted(arena_picture.texture_array(original), models[0], draft.look, live[1:])
        for part in pieces:
            slot = part.number - first
            picture = draft.corner_pictures.get(part.key)
            if slot not in slots or slot in picked or picture is None:
                continue
            if pixels is None:
                pixels = arena_picture.texture_array(original)
            pixels = arena_textures.piece_painted(pixels, models[slot], picture, live)
            picked.add(slot)
        if pixels is not None:
            textures[bank] = image_to_texture(Image.fromarray(arena_picture.in_colours(pixels)), 'koc2',
                                              template=original, picture_index=0)
    for i, data in enumerate(models + textures):
        store(base + i, data, 10 if i == 0 else 2 if i == 10 else 1, 'mdl' if i < 10 else 'tm2')
    _, thumbs, names = arena_art.crops(arena_art.KOC2, ring_count=draft.slot+1)
    thumb, label = thumbs[-1], names[-1]
    boxes = {thumb.box: arena_picture.menu_picture(draft.look, thumb.size), label.box: draft.label}
    for sheet in (thumb.entry, 0x5EA):
        original = current(sheet)
        image = referee_art.sheet_image(original)
        if any(referee_art.drawn(image.crop(box)) is not None for box in boxes):
            raise ValueError('The menu artwork space for this ring is already occupied.')
        store(sheet, referee_art.rebuild(original, None, boxes, boxes))
    archive = build_archive(text.document, changes, text.game)
    edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
    files[text.iso_key] = archive
    files[key] = FileReplacement(new_exe)
