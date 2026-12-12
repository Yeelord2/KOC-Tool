"""Compact added head sets for Red/Green; original IDs keep their arithmetic.

The model caller passes source+1 (Red 154318/119558). Texture selector zero
passes source unchanged. The shim uses verified section alignment padding;
no assets, data sections or BSS addresses move. Native heads use signed IDs.
"""
import struct
from koctool.model.ascii_font import Code
SPECS={'SLPM_651.76': (13449, 2102676, 1142268, 1145652, 39, 'c08810002118720001001224211030028018030080100200211883002110500044036324', '2700013c21082600389d268c'), 'SLPM_652.06': (16518, 1521544, 1143700, 1147084, 40, 'c08810002118720001001224211030028018030080100200211883002110500044036324', '2800013c21082600d8d6268c')}
MAX_ID=32766-12


def blocks(profile):
    first,gap,model,texture,high,_,_=SPECS[profile];address=gap+0xFF000
    c=Code(address);c.shift('s1','s0',3);c.i(11,'at','s2',first+1)
    c.branch('old','at',ne=True);c.nop()
    c.i(9,'v1','s2',-1);c.r(0x21,'v1','a0','v1');c.branch('common');c.nop()
    c.label('old');c.r(0x21,'v1','v1','s2');c.shift('v1','v1',2);c.r(0x21,'v1','a0','v1');c.i(9,'v1','v1',0x344)
    c.label('common');c.li('s2',1);c.r(0x21,'v0','s1','s0');c.shift('v0','v0',2);c.jump(model+36);c.r(0x21,'v0','v0','s0')
    raw=c.finish();assert len(raw)==68
    t=Code(address+len(raw));t.branch('old','a3',ne=True);t.i(11,'at','v1',first)
    t.branch('new','at');t.nop()
    t.label('old');t.i(15,'at','zero',high);t.r(0x21,'at','at','a2');t.jump(texture+8);t.nop()
    t.label('new');t.jump(texture+12);t.li('a2',12)
    return raw+t.finish(),struct.pack('<2I',0x08000000|(address>>2),0),struct.pack('<2I',0x08000000|((address+68)>>2),0)


def enabled(exe,profile):
    _,gap,model,texture,_,_,_=SPECS[profile];raw,m,t=blocks(profile)
    return exe[gap:gap+len(raw)]==raw and exe[model-0xFF000:model-0xFF000+8]==m and exe[texture-0xFF000:texture-0xFF000+8]==t


def install(exe,profile):
    _,gap,model,texture,_,mo,to=SPECS[profile];raw,m,t=blocks(profile);active=enabled(exe,profile)
    mo=bytes.fromhex(mo);to=bytes.fromhex(to);out=bytearray(exe)
    for address,original,hook in ((model,mo,m),(texture,to,t)):
        pos=address-0xFF000;expected=hook+original[8:] if active else original
        if exe[pos:pos+len(original)]!=expected:raise ValueError('The native head loader was modified. No files were added.')
    if not active and any(exe[gap:gap+len(raw)]):raise ValueError('The head extension padding is already in use.')
    ph=struct.unpack_from('<I',exe,28)[0];stride,count=struct.unpack_from('<HH',exe,42)
    if stride!=32:raise ValueError('Unknown executable segment layout.')
    covered=False
    for n in range(count):
        p=ph+n*stride;kind,offset,va,pa,size,mem,flags,align=struct.unpack_from('<8I',exe,p)
        if kind!=1:continue
        if offset<=gap and gap+len(raw)<=offset+size:
            if va-offset!=0xFF000:raise ValueError('Unexpected head extension address.')
            struct.pack_into('<I',out,p+24,flags|1);covered=True
        elif profile=='SLPM_652.06' and offset==0x1000 and size in (0x172788,0x172800):
            if mem!=size or flags!=7 or va!=0x100000:raise ValueError('Unexpected code segment.')
            # Next PT_LOAD begins at 173800; extend only existing alignment padding.
            next_segment=any(struct.unpack_from('<4I',exe,ph+i*stride)==(1,0x173800,0x272800,0x272800) for i in range(count))
            if not next_segment:raise ValueError('Unexpected data segment boundary.')
            struct.pack_into('<2I',out,p+16,0x172800,0x172800);covered=True
    if not covered:raise ValueError('Head extension does not fit a verified load segment.')
    out[gap:gap+len(raw)]=raw;out[model-0xFF000:model-0xFF000+8]=m;out[texture-0xFF000:texture-0xFF000+8]=t
    return bytes(out)
