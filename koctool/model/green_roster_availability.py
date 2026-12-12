"""Honor explicitly enabled Red-disc promotions during Green's startup.

EE 1242FC..124368 otherwise erases wrestlers 0000..005F and replaces their
availability with 0040, even when the archive promotion gate is 0000.
Enabled promotions retain their complete archive records, including the four
Red-disc Freelance wrestlers. The startup-only move of visible promotion zero
to position nine is suppressed so the saved promotion order is respected.
Red's equivalent startup does not contain this erasure loop.
"""
import hashlib
import struct
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

START=0x1242FC
END=0x12436C
ORDER_HOOK=0x124388
ORDER_ORIGINAL=struct.pack('<I',0x08000000|(0x1806B0>>2))
ORDER_RETURN=struct.pack('<I',0x03E00008)
ORIGINAL=bytes.fromhex('4000132446f8050c2d2020022d2020020400438c46f8050c340072803400438c2d20200246f8050c00007084ca0f060c2d20400046f8050c2d2020022d2020020400438c46f8050c340072a02d2020023400438c0100312646f8050c000070a46000242a3400438ce6ff8014020073a4')
ORIGINAL_HASH='c41815e8cc5bfb7d3bad18ea7e1194dfc87774fb8c870165b364236421e272e8'


def patch(*,legacy=False,combined=False):
    if combined:return struct.pack('<2I',0x08000000|(END>>2),0).ljust(END-START,b'\0')
    c=Code(START);c.label('loop')
    c.jump(0x17E118,link=True);c.move('a0','s1')
    c.move('s0','v0');c.i(35,'v1','s0',4);c.i(32,'s2','v1',0x34)
    c.i(11,'v0','s2',10 if legacy else 20);c.branch('clear','v0');c.move('a0','s2')
    c.jump(0x17E230,link=True);c.nop()
    c.i(33,'v0','v0',0x2C);c.i(11,'v0','v0',2)
    c.branch('next','v0',ne=True)
    c.label('clear');c.i(35,'v1','s0',0x34)
    c.i(33,'s3','v1',0);c.jump(0x183F28,link=True);c.move('a0','s0')
    c.i(35,'v1','s0',4);c.i(40,'s2','v1',0x34)
    c.i(35,'v1','s0',0x34);c.i(41,'s3','v1',0)
    c.li('v0',0x40);c.i(41,'v0','v1',2)
    c.label('next');c.i(9,'s1','s1',1);c.i(10,'v0','s1',0x60)
    c.branch('loop','v0',ne=True);c.nop()
    result=c.finish();assert len(result)<=END-START
    return result.ljust(END-START,b'\0')


def install(executable,*,preserve=True,order=True,combined=False):
    p=executable_offset(executable,START,END-START);old=executable[p:p+END-START];code=patch(combined=combined)
    h=executable_offset(executable,ORDER_HOOK,4)
    if executable[h:h+4] not in (ORDER_ORIGINAL,ORDER_RETURN):
        raise ValueError('Green promotion startup has an unrecognized modification.')
    if old not in (patch(),patch(legacy=True),patch(combined=True)) and hashlib.sha256(old).hexdigest()!=ORIGINAL_HASH:
        raise ValueError('Green roster startup has an unrecognized modification; cannot safely preserve enabled wrestlers.')
    out=bytearray(executable);out[p:p+len(code)]=code if preserve else ORIGINAL
    out[h:h+4]=ORDER_RETURN if order else ORDER_ORIGINAL;return bytes(out)


def needed(names):
    if len(names)<16+20*48:raise ValueError('Green promotion table is truncated.')
    return any(struct.unpack_from('<H',names,16+i*48+44)[0] in (0,1) for i in range(10))


def configure(executable,names):
    from koctool.model.game_unlocks import selected
    combined=64 in selected(executable,'SLPM_652.06')
    from koctool.model.green_disc_menu import configure as configure_menu
    executable=configure_menu(executable,combined)
    preserve=needed(names) or combined
    reordered=any(struct.unpack_from('<H',names,16+i*48+42)[0]!=i for i in range((len(names)-16)//48))
    p=executable_offset(executable,START,END-START);h=executable_offset(executable,ORDER_HOOK,4)
    installed=executable[p:p+END-START] in (patch(),patch(legacy=True),patch(combined=True)) or executable[h:h+4]==ORDER_RETURN
    if not preserve and not reordered and not installed:return executable
    return install(executable,preserve=preserve,order=preserve or reordered,combined=combined)


def prepare_build(app):
    """Also cover projects that enabled promotions before this correction."""
    replacements=dict(app.replaced_files)
    if app.iso_reader.get_game_name()!='SLPM_652.06':return replacements
    from pathlib import Path
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import EditText
    from koctool.projects.file_replacement import FileReplacement
    with IsoImage(app.current_iso_path) as iso:
        text=EditText.open(iso,app.archive_edits,replacements)
        entry=next(e for e in iso.entries if e.name==iso.serial)
        previous=replacements.get(entry.path)
        executable=(previous.to_bytes() if hasattr(previous,'to_bytes') else Path(previous).read_bytes()) if previous is not None else iso.read_entry(entry)
        new=configure(executable,text.read(8))
        if new!=executable:replacements[entry.path]=FileReplacement(new)
    return replacements
