"""Native ASCII rendering for II, Red and Green, retaining original SJIS glyphs.

The common renderer discards single-byte Latin characters. Add 94 narrow
Latin glyphs after each existing font collection, extend its offset table,
and update glyph lookup, drawing, measurement and clipping. Code stays in
its original functions; no code caves, heap addresses or load segments move.
"""
import struct
import hashlib
from koctool.codecs.cmp1 import decode_member

SPECS={
 'SLPM_656.02':(0x10C938,((1437,1438),(1439,1440),(2026,2025),(2028,2027))),
 'SLPM_651.76':(0x188CF0,((1,2),(248,249))),
 'SLPM_652.06':(0x18DFD8,((2,3),(249,250))),
}
TABLE_BYTES=61120
ASCII_BASE=TABLE_BYTES//4
MARKER=b'KOCASCII1'
# Fingerprints of the complete original functions/blocks replaced below.
ORIGINAL_HASHES={'SLPM_656.02': '956a77b6dbe751b9b175aa60cb34f730d16bac89b6f6ca510089cb386e2947e6', 'SLPM_651.76': '4ec32627ff74d5fa154b93aa4367c2af5938c88978932740bc75583cad0f5d56', 'SLPM_652.06': '5d25ab5404dcda56b2583d63678d4afa7e8b950379c2e6c2ba4a42524318deae'}
NATIVE_WORDS={'SLPM_656.02': (1006764095, 608488304, 2407768232, 2407833764, 134490600), 'SLPM_651.76': (1006764114, 608498576, 2407768568, 2407834100, 134623208), 'SLPM_652.06': (1006764116, 608449264, 2407768880, 2407834412, 134628514)}
REG={name:i for i,name in enumerate(('zero','at','v0','v1','a0','a1','a2','a3','t0','t1','t2','t3','t4','t5','t6','t7','s0','s1','s2','s3','s4','s5','s6','s7','t8','t9','k0','k1','gp','sp','fp','ra'))}

class Code:
    def __init__(self,address):self.address=address;self.words=[];self.labels={};self.fixups=[]
    @property
    def pc(self):return self.address+4*len(self.words)
    def label(self,name):self.labels[name]=self.pc
    def emit(self,word):self.words.append(word)
    def i(self,op,rt,rs,imm):self.emit(op<<26|REG[rs]<<21|REG[rt]<<16|(imm&65535))
    def r(self,fn,rd,rs,rt='zero'):self.emit(REG[rs]<<21|REG[rt]<<16|REG[rd]<<11|fn)
    def move(self,rd,rs):self.r(0x21,rd,rs)
    def li(self,r,n):self.i(9,r,'zero',n)
    def shift(self,rd,rt,n,right=False):self.emit(REG[rt]<<16|REG[rd]<<11|n<<6|(2 if right else 0))
    def branch(self,label,rs='zero',rt='zero',ne=False):
        self.fixups.append((len(self.words),label));self.emit((5 if ne else 4)<<26|REG[rs]<<21|REG[rt]<<16)
    def jump(self,address,link=False):self.emit((0x0C000000 if link else 0x08000000)|(address>>2))
    def ret(self,reg='ra'):self.emit(REG[reg]<<21|8)
    def nop(self):self.emit(0)
    def finish(self):
        words=list(self.words)
        for i,label in self.fixups:
            target=self.labels[label] if isinstance(label,str) else label
            delta=(target-(self.address+i*4+4))//4
            if not -32768<=delta<32768:raise ValueError('Native text branch is out of range.')
            words[i]|=delta&65535
        return struct.pack('<'+'I'*len(words),*words)


def ranges(profile):
    base=SPECS[profile][0]
    return [(base+0x4C,base+0xB4),(base+0x15C,base+0x1B0),
            (base+0x2E8,base+0x3B8),(base+0x3EC,base+0x418),
            (base+0x730,base+0xA58)]


def code_patch(exe,profile,width=8,spacing=0,native_space=False):
    base=SPECS[profile][0];off=lambda a:a-0xFF000
    blocks={}
    def put(address,limit,c):
        raw=c.finish()
        if address+len(raw)>limit:raise ValueError(f'Text routine exceeds reserved block at {address:08X}.')
        blocks[address]=raw+bytes(limit-address-len(raw))
    decoder=base+0x2E8;measure=base+0x3B8
    # Always let the glyph resolver decide whether the character is supported.
    c=Code(base+0x4C);c.i(36,'v1','s3',0);c.i(36,'a0','s3',1)
    c.shift('s0','v1',8);c.r(0x25,'s0','s0','a0')
    # Reuse the original scratch-buffer address (different in every game).
    c.emit(NATIVE_WORDS[profile][0])
    c.emit(NATIVE_WORDS[profile][1])
    c.jump(decoder,True);c.move('a1','s0')
    c.jump(base+0xB4);c.nop()
    put(base+0x4C,base+0x74 if native_space else base+0xB4,c)
    if native_space:
        # Apply tracking after copying the glyph: narrowing the copy width
        # itself would cut off the right side of wide letters.
        c=Code(base+0x74);c.i(36,'v0','s3',0);c.i(9,'v0','v0',-33)
        c.i(11,'v0','v0',94);c.li('v1',spacing);c.r(0x0A,'v1','zero','v0')
        c.r(0x21,'v0','t3','v1');c.i(37,'v1','s1',0)
        c.r(0x21,'v1','v1','v0');c.i(41,'v1','s1',0)
        c.jump(base+0x2C0);c.i(55,'s1','sp',0x18)
        put(base+0x74,base+0xB4,c)
        c=Code(base+0x2B4);c.jump(base+0x74);c.i(55,'s0','sp',0x10)
        put(base+0x2B4,base+0x2BC,c)
    # Draw printable ASCII as well as valid double-byte characters.
    c=Code(base+0x15C);c.shift('v0','s0',8,right=True)
    c.i(9,'v1','v0',-33);c.i(11,'v1','v1',94)
    c.branch(base+0x1B0,'v1',ne=True);c.r(0x21,'v1','t0','t3')
    c.i(9,'a0','v0',-0x81);c.i(11,'a0','a0',31)
    c.branch('trail','a0',ne=True);c.i(9,'v0','v0',-0xE0)
    c.i(11,'v0','v0',29);c.branch(base+0x2B0,'v0');c.nop()
    c.label('trail');c.i(12,'a0','s0',255);c.i(9,'v0','a0',-64);c.i(11,'v0','v0',189)
    c.branch(base+0x2B0,'v0');c.li('v0',127)
    c.branch(base+0x2B0,'a0','v0');c.nop()
    put(base+0x15C,base+0x1B0,c)
    # Offset-table lookup. A single-byte letter is in the HIGH byte because
    # the caller reads a two-byte lookahead even for ASCII.
    c=Code(decoder);c.shift('v1','a1',8,right=True);c.i(12,'v1','v1',255);c.move('a3','a0')
    c.i(9,'v0','v1',-33);c.i(11,'v0','v0',94)
    c.branch('ascii','v0',ne=True);c.i(12,'a0','a1',255)
    c.i(9,'v0','v1',-0x81);c.i(11,'v0','v0',31)
    c.branch('trail','v0',ne=True);c.i(9,'v0','v1',-0xE0)
    c.i(11,'v0','v0',29);c.branch('return','v0');c.nop()
    c.label('trail');c.i(9,'v0','a0',-64);c.i(11,'v0','v0',189)
    c.branch('return','v0');c.li('v0',127)
    c.branch('return','a0','v0');c.i(11,'v0','v1',0xA0)
    c.i(15,'a2','zero',0xFFFF);c.i(13,'a2','a2',0x7EF0)
    c.branch('index','v0',ne=True);c.nop()
    c.i(15,'a2','zero',0xFFFF);c.i(13,'a2','a2',0x3EB0)
    c.label('index');c.r(0x21,'a2','a1','a2');c.branch('lookup');c.nop()
    c.label('ascii');c.i(9,'a2','v1',ASCII_BASE-33)
    c.label('lookup');c.emit(NATIVE_WORDS[profile][2])
    c.shift('v0','a2',2);c.r(0x21,'v0','v0','v1');c.i(35,'a2','v0',0)
    c.li('v0',-1);c.branch('return','a2','v0')
    c.emit(NATIVE_WORDS[profile][3])
    c.move('a1','a3');c.r(0x21,'a0','a0','a2')
    c.emit(NATIVE_WORDS[profile][4]);c.nop()
    c.label('return');c.ret();c.nop()
    put(decoder,measure-36 if native_space else measure,c)
    if native_space:
        c=Code(measure-36);c.li('v0',spacing//2);c.r(0x0B,'v0','zero','a3')
        c.r(0x0A,'v0','zero','v1');c.r(0x21,'v1','v1','v0')
        c.branch(base+0x63C);c.nop()
        put(measure-36,measure-8,c)
        c=Code(measure-8);c.branch(base+0x63C);c.li('v1',4)
        put(measure-8,measure,c)
    # Configurable ASCII cells; retain newline and unsupported-byte behaviour.
    c=Code(base+0x3EC);c.i(9,'v0','t0',-32)
    if native_space:c.branch(measure-8,'v0')
    c.i(11,'v0','v0',95)
    if width==8:c.shift('v1','v0',2)
    else:c.li('v1',width//2);c.r(0x0A,'v1','zero','v0')
    c.li('v0',10);c.branch(measure-36 if native_space else base+0x63C,'t0','v0',ne=True);c.nop()
    c.branch(base+0x63C);c.li('v1',-1)
    put(base+0x3EC,base+0x418,c)
    # Compact equivalents of the four fixed-width measurement helpers.
    # Each keeps its original entry point and now advances one byte for ASCII.
    whole=base+0x730;prefix=base+0x810;fit=base+0x8D8;count=base+0x998;step=count+8
    c=Code(whole);c.move('t9','ra');c.move('a2','zero');c.move('a3','zero')
    c.label('loop');c.i(36,'v0','a0',0);c.branch('end','v0');c.nop()
    c.jump(step,True);c.nop();c.li('v1',-1);c.branch('newline','v0','v1');c.nop()
    c.r(0x21,'a2','a2','v0');c.branch('loop');c.nop()
    c.label('newline');c.r(0x2A,'v1','a3','a2');c.r(0x0B,'a3','a2','v1');c.branch('loop');c.move('a2','zero')
    c.label('end');c.r(0x2A,'v1','a3','a2');c.r(0x0B,'a3','a2','v1');c.ret('t9');c.move('v0','a3')
    put(whole,prefix,c)
    c=Code(prefix);c.move('t9','ra');c.move('a2','zero')
    c.label('loop');c.r(0x2A,'v0','zero','a1');c.branch('end','v0');c.i(36,'v0','a0',0)
    c.branch('end','v0');c.nop();c.jump(step,True);c.nop()
    c.r(0x2A,'v1','v0','zero');c.r(0x0B,'v0','zero','v1')
    c.r(0x21,'a2','a2','v0');c.branch('loop');c.i(9,'a1','a1',-1)
    c.label('end');c.ret('t9');c.move('v0','a2')
    put(prefix,fit,c)
    c=Code(fit);c.li('t7',0);c.label('start');c.move('t9','ra');c.move('a2','zero');c.move('a3','zero')
    c.label('loop');c.i(36,'v0','a0',0);c.branch('end','v0');c.nop();c.jump(step,True);c.nop()
    c.r(0x2A,'v1','v0','zero');c.r(0x0B,'v0','zero','v1')
    c.r(0x21,'v0','a2','v0');c.r(0x2A,'v1','a1','v0');c.branch('end','v1',ne=True);c.nop()
    c.move('a2','v0');c.branch('loop');c.i(9,'a3','a3',1)
    c.label('end');c.move('v0','a2');c.r(0x0B,'v0','a3','t7');c.ret('t9');c.nop()
    put(fit,count,c)
    c=Code(count);c.jump(fit+4);c.li('t7',1);put(count,step,c)
    c=Code(step);c.i(36,'t0','a0',0);c.i(9,'a0','a0',1);c.i(11,'t1','t0',128)
    c.branch('ascii','t1',ne=True);c.li('v0',8)
    c.i(36,'t1','a0',0);c.i(9,'a0','a0',1);c.shift('t0','t0',8);c.r(0x25,'t0','t0','t1')
    c.i(13,'t1','zero',0x875F);c.r(0x2B,'v0','t0','t1');c.branch('wide','v0');c.nop()
    wide_ranges=((0x829F,83),(0x81B0,8),(0x81C0,8),(0x81D0,10))
    for i,(start,size) in enumerate(wide_ranges):
        if not native_space or i==0:c.i(13,'t1','zero',start)
        c.r(0x23,'t1','t0','t1');c.i(11,'t1','t1',size);c.branch('wide','t1',ne=True)
        if native_space and i+1<len(wide_ranges):c.i(13,'t1','zero',wide_ranges[i+1][0])
        else:c.nop()
    c.ret();c.li('v0',16)
    c.label('wide');c.ret();c.li('v0',24)
    c.label('ascii')
    if native_space:
        c.i(9,'t1','t0',-32);c.branch('return','t1');c.li('v0',8)
    c.li('t1',10);c.branch('return','t0','t1');c.li('v0',-1)
    c.i(9,'t1','t0',-32);c.i(11,'t1','t1',95)
    advance=width+spacing
    if advance==8:c.shift('v0','t1',3)
    else:c.li('v0',advance);c.r(0x0A,'v0','zero','t1')
    c.label('return');c.ret();c.nop()
    put(step,base+0xA58,c)
    return blocks


def installed(exe,profile):
    base=SPECS[profile][0];p=base+0x730-0xFF000
    return exe[p+0xD0:p+0xD0+len(MARKER)]==MARKER


def font_width(exe,profile):
    """The installed ASCII advance; old installations use eight pixels."""
    if not installed(exe,profile):return 8
    p=SPECS[profile][0]+0x800-0xFF000+len(MARKER)
    extra=exe[p:p+2]
    if extra==bytes(2):return 8
    if len(extra)==2 and extra[0]==ord('W') and extra[1] in (8,10,12,14,16):return extra[1]
    raise ValueError('Unrecognized ASCII font width settings.')


def font_settings(exe,profile):
    width=font_width(exe,profile)
    if not installed(exe,profile):return width,0,False
    p=SPECS[profile][0]+0x800-0xFF000+len(MARKER)+2
    raw=exe[p:p+3]
    if raw==bytes(3):return width,0,False
    if len(raw)==3 and raw[0]==ord('S') and raw[2]==1:
        spacing=struct.unpack('b',raw[1:2])[0]
        if spacing in (-2,0,2,4,6,8):return width,spacing,True
    raise ValueError('Unrecognized ASCII letter spacing settings.')


def _blocks(exe,profile,width,spacing=0,native_space=False):
    blocks=code_patch(exe,profile,width,spacing,native_space)
    p=SPECS[profile][0]+0x800
    for address,payload in blocks.items():
        if address<=p<address+len(payload):
            data=bytearray(payload);at=p-address
            marker=MARKER+(b'W'+bytes([width]) if width!=8 or native_space else b'')
            if native_space:marker+=b'S'+struct.pack('b',spacing)+b'\x01'
            data[at:at+len(marker)]=marker;blocks[address]=bytes(data)
    return blocks


def patch_executable(exe,profile,width=None,spacing=None,*,upgrade=False):
    if profile not in SPECS:raise ValueError('Unsupported game for ASCII text.')
    if profile == 'SLPM_656.02':
        from koctool.model.short_name_fit import without_fit, patch_executable as fit_short_names
        original = without_fit(exe)
        if original != exe:
            updated = patch_executable(original, profile, width, spacing, upgrade=upgrade)
            return fit_short_names(updated)
    if width is not None and (type(width) is not int or width not in (8,10,12,14,16)):
        raise ValueError('Choose an even ASCII letter width from 8 to 16 pixels.')
    if spacing is not None and (type(spacing) is not int or spacing not in (-2,0,2,4,6,8)):
        raise ValueError('Choose even letter spacing from -2 to 8 pixels.')
    before=8;before_spacing=0;native_space=False
    if installed(exe,profile):
        before,before_spacing,native_space=font_settings(exe,profile)
        for address,payload in _blocks(exe,profile,before,before_spacing,native_space).items():
            if exe[address-0xFF000:address-0xFF000+len(payload)]!=payload:
                raise ValueError('The ASCII font code has been modified.')
        if (width is None or width==before) and (spacing is None or spacing==before_spacing) and not upgrade:
            return exe
    else:
        regions=ranges(profile)
        digest=hashlib.sha256(b''.join(exe[a-0xFF000:b-0xFF000] for a,b in regions)).hexdigest()
        if digest!=ORIGINAL_HASHES.get(profile):raise ValueError('This executable has an unrecognized font routine. ASCII support was not applied.')
    width=before if width is None else width
    spacing=before_spacing if spacing is None else spacing
    new_style=native_space or upgrade or spacing!=0
    hook=SPECS[profile][0]+0x2B4-0xFF000
    if not native_space and new_style and exe[hook:hook+8]!=struct.pack('<2I',0xA6230000,0xDFB00010):
        raise ValueError('The font drawing tail has been changed; letter spacing was not applied.')
    out=bytearray(exe)
    for address,payload in _blocks(exe,profile,width,spacing,new_style).items():out[address-0xFF000:address-0xFF000+len(payload)]=payload
    return bytes(out)


def extend_font(table,font,fallback_table,fallback_font,width=8):
    if len(table)!=TABLE_BYTES:raise ValueError('Unsupported character offset table size.')
    from koctool.model.edit_text import _FULLWIDTH_NAME
    lookup=bytearray(table);glyphs=bytearray(font)
    for code in range(33,127):
        char=chr(code).translate(_FULLWIDTH_NAME);sjis=int.from_bytes(char.encode('cp932'),'big')
        index=sjis-(0x8140 if sjis<0xA000 else 0xC180)+0x30
        position=struct.unpack_from('<I',table,index*4)[0];source=font
        if position==0xFFFFFFFF:position=struct.unpack_from('<I',fallback_table,index*4)[0];source=fallback_font
        if position==0xFFFFFFFF:raise ValueError(f'The source font lacks ASCII character {chr(code)!r}.')
        original=decode_member(source,position).data
        if len(original)!=512:raise ValueError('Unexpected native glyph size.')
        # The original Latin glyphs occupy a 16-pixel cell. Keep their height
        # and reduce horizontally to the selected width, retaining thin strokes.
        narrow=bytearray(512)
        for y in range(32):
            for x in range(width):
                # Preserve strokes when reducing the original game's glyph.
                values=[]
                for sx in range(x*16//width,((x+1)*16+width-1)//width):
                    byte=original[y*16+sx//2];values.append((byte>>(4*(sx%2)))&15)
                narrow[y*16+x//2]|=max(values)<<(4*(x%2))
        packed=b'CMP1'+struct.pack('<I',512)+b'\xff\x80\xfe'+b'\x02\x00'+bytes(narrow)
        if decode_member(packed).data!=narrow:raise ValueError('ASCII glyph did not round-trip.')
        lookup.extend(struct.pack('<I',len(glyphs)));glyphs.extend(packed)
    return bytes(lookup),bytes(glyphs)


def prepare_project(iso_path,edits,files,width=None,spacing=None):
    from pathlib import Path
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import EditText
    from koctool.archive.archive_injection import prepare_replacement,build_archive
    from koctool.projects.project_replacements import ArchiveEdit
    from koctool.projects.file_replacement import FileReplacement
    with IsoImage(iso_path) as iso:
        profile=iso.serial
        if profile not in SPECS:raise ValueError('Unsupported game for ASCII text.')
        entry=next(e for e in iso.entries if e.name==profile);key=entry.path
        value=files.get(key)
        exe=value.to_bytes() if hasattr(value,'to_bytes') else Path(value).read_bytes() if value else iso.read_entry(entry)
        text=EditText.open(iso,edits,files)
        already=installed(exe,profile)
        patched=patch_executable(exe,profile,width,spacing,upgrade=True)
        if already:
            for t,g in SPECS[profile][1]:
                table,font=text.read(t),text.read(g)
                if len(table)!=TABLE_BYTES+94*4:raise ValueError('ASCII font tables are missing or changed.')
                for pos in struct.unpack('<94I',table[TABLE_BYTES:]):
                    if pos>=len(font) or len(decode_member(font,pos).data)!=512:
                        raise ValueError('An ASCII font glyph is missing or changed.')
            if patched==exe:return {},{}
            if font_width(patched,profile)==font_width(exe,profile):
                return {},{key:FileReplacement(patched)}
        width=font_width(patched,profile);changes=dict(text.replacements)
        main_table,main_font=(text.read(n) for n in SPECS[profile][1][0])
        for t,g in SPECS[profile][1]:
            table,font=text.read(t),text.read(g)
            if already:
                positions=struct.unpack('<94I',table[TABLE_BYTES:])
                # Our appended literal glyphs can be replaced without growing
                # the archive on every adjustment. Keep unfamiliar tails intact.
                if tuple(positions)==tuple(range(positions[0],len(font),525)) and len(font)-positions[0]==94*525:
                    font=font[:positions[0]]
                table=table[:TABLE_BYTES]
            table,font=extend_font(table,font,main_table[:TABLE_BYTES],main_font,width)
            for number,data in ((t,table),(g,font)):
                changes[number-1]=prepare_replacement(text.document,number-1,data,'Match original','Half-width ASCII font',text.game)
        plan=build_archive(text.document,changes,text.game)
        return {text.iso_key:ArchiveEdit(text.document,changes,text.game,None,text.baseline)}, {text.iso_key:plan,key:FileReplacement(patched)}
