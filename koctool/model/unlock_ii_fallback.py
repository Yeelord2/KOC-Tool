"""KOC II unlock placement compatible with the English translation.

Use the 88-byte alignment gap between the text segment and .data: 52 bytes
of lookup code, 35 mask bytes and a version byte. Extend only that segment's
file/memory size to cover the gap. Section addresses and file length do not
change. The translation's additions in the data-segment gaps are preserved.
"""
import struct
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
HOOK=0x116910
HELPER=0x323D28
TABLE=HELPER+52
END=0x323D80
MARKER=b'\x01'
ORIGINAL=bytes.fromhex('3f00023c21104400e8f142800800e0030000000000000000')

def pieces():
    c=Code(HOOK)
    c.i(11,'t0','a0',280);c.shift('v1','a0',3,right=True)
    c.jump(HELPER);c.r(10,'v1','zero','t0')
    c.ret();c.r(10,'v0','zero','t0')
    hook=c.finish()
    c=Code(HELPER)
    c.i(15,'v0','zero',(TABLE+0x8000)>>16);c.r(0x21,'v1','v1','v0');c.i(36,'v0','v1',TABLE&65535)
    c.i(12,'v1','a0',7);c.r(6,'v0','v1','v0');c.i(12,'v0','v0',1)
    c.branch('return','v0',ne=True);c.i(15,'v1','zero',0x3F)
    c.r(10,'a0','zero','t0');c.r(0x21,'v1','v1','a0');c.i(32,'v0','v1',0xF1E8)
    c.label('return');c.jump(HOOK+16);c.nop()
    helper=c.finish();assert len(hook)==24 and len(helper)==52
    return hook,helper

def layout(exe):
    # Prove that the gap lies after .reginfo and before .data, outside all
    # allocated sections, and that only the known text load size has changed.
    sh=struct.unpack_from('<I',exe,32)[0];stride,count=struct.unpack_from('<HH',exe,46)
    if stride!=40:raise ValueError('Unrecognized unlock section layout.')
    sections=[struct.unpack_from('<10I',exe,sh+i*stride) for i in range(count)]
    if not any(v[1]==0x70000006 and v[3]==HELPER-24 and v[5]==24 for v in sections) or not any(v[1]==1 and v[3]==END for v in sections):
        raise ValueError('The alternate unlock gap is not recognized.')
    if any(v[2]&2 and v[5] and v[3]<END and v[3]+v[5]>HELPER for v in sections):
        raise ValueError('The alternate unlock gap overlaps a section.')
    ph=struct.unpack_from('<I',exe,28)[0];step,n=struct.unpack_from('<HH',exe,42)
    if step!=32:raise ValueError('Unrecognized unlock segment layout.')
    segments=[(ph+i*step,struct.unpack_from('<8I',exe,ph+i*step)) for i in range(n)]
    text=[(p,v) for p,v in segments if v[0]==1 and v[2]==0x100000]
    if len(text)!=1:raise ValueError('The unlock code segment is not recognized.')
    p,v=text[0]
    if v[1]!=0x1000 or v[3]!=v[2] or v[4]!=v[5] or v[4] not in (HELPER-v[2],END-v[2]) or v[6:]!=(7,0x1000):
        raise ValueError('The unlock code segment was modified.')
    if any(q!=p and w[0]==1 and w[2]<END and w[2]+w[5]>HELPER for q,w in segments):
        raise ValueError('The alternate unlock gap overlaps a load segment.')
    if not any(w[0]==1 and w[1]==END-0xFF000 and w[2]==END for q,w in segments) or END-0xFF000>len(exe):
        raise ValueError('The next unlock load segment is not recognized.')
    return p,v[4]==END-v[2]


def locations(exe):
    layout(exe)
    return executable_offset(exe,HOOK,24),HELPER-0xFF000,TABLE-0xFF000

def selected(exe):
    hook,helper=pieces();p=executable_offset(exe,HOOK,24)
    if exe[p:p+24]!=hook:return None
    p,h,t=locations(exe)
    if exe[h:h+52]!=helper or exe[t+35:t+36]!=MARKER or not layout(exe)[1]:raise ValueError('The alternate unlock lookup was modified.')
    mask=exe[t:t+35]
    return frozenset(i for i in range(280) if mask[i//8]&(1<<(i%8)))

def configure(exe,values):
    previous=selected(exe);p,h,t=locations(exe);hook,helper=pieces();segment,expanded=layout(exe)
    if previous is None:
        if exe[p:p+24]!=ORIGINAL:raise ValueError('The unlock predicate was modified.')
        if expanded or any(exe[h:h+52]) or any(exe[t:t+36]):raise ValueError('The alternate unlock storage is already in use.')
    out=bytearray(exe)
    if values:
        mask=bytearray(35)
        for i in values:mask[i//8]|=1<<(i%8)
        out[p:p+24]=hook;out[h:h+52]=helper;out[t:t+36]=mask+MARKER
    else:out[p:p+24]=ORIGINAL;out[h:h+52]=bytes(52);out[t:t+36]=bytes(36)
    size=(END if values else HELPER)-0x100000
    struct.pack_into('<2I',out,segment+16,size,size)
    return bytes(out)
