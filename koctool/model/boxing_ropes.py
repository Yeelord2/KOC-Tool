"""Optional four evenly spaced ropes for the native Pancrase and S-1 corners.

Replace only the 32-word rope-count/height selector. Reuse BLADE's existing
height setup for IDs 13 and 17, with four levels. Other rings retain their
native count and heights, including BLADE's fifth low rope.
"""
import struct
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

KEY='boxing_ropes'
START,END=0x270FF0,0x271070
RINGS=(13,17)
ORIGINAL=bytes.fromhex('0f0002240c00621010006228060040101300022406000224050062104caf838f1600001003000224130062144caf838f12000010040002244caf838f050002244c9c80c7a0c1013c00088144509c82c7549c83c738c1013c00208144040062ac0000a0e70400a1e70800a2e70c00a3e7030000101000a4e703000224040062ac')

def code():
    c=Code(START)
    # (ring - 13) with bit 2 cleared is zero only for IDs 13 and 17.
    c.i(9,'v0','v1',-13);c.i(12,'v0','v0',0xFFFB)
    c.branch('boxing','v0');c.li('v0',15)
    c.branch('blade','v1','v0');c.li('v0',6)
    c.branch('four','v1','v0');c.li('v0',19)
    c.branch('four','v1','v0');c.i(35,'v1','gp',-0x50B4)
    c.branch('store');c.li('v0',3)
    c.label('four');c.branch('store');c.li('v0',4)
    c.label('blade');c.branch('heights');c.li('v0',5)
    c.label('boxing');c.li('v0',4)
    c.label('heights');c.i(35,'v1','gp',-0x50B4)
    for word in (0xC7809C4C,0x3C01C1A0,0x44810800,0xC7829C50,
                 0xC7839C54,0x3C01C138,0x44812000,
                 0xE7A00000,0xE7A10004,0xE7A20008,0xE7A3000C,0xE7A40010):c.emit(word)
    c.label('store');c.i(35,'v1','gp',-0x50B4);c.i(43,'v0','v1',4)
    result=c.finish();assert len(result)==END-START
    return result

PATCH=code()

def read(exe,fmt,address):
    return struct.unpack_from(fmt,exe,executable_offset(exe,address,struct.calcsize(fmt)))

def enabled(exe):
    p=executable_offset(exe,START,END-START);raw=exe[p:p+END-START]
    if raw not in (ORIGINAL,PATCH):raise ValueError('The rope setup has an unrecognized modification.')
    return raw==PATCH

def heights(exe):
    return (-read(exe,'<f',0x3E46BC)[0],20.,-read(exe,'<f',0x3E46C0)[0],-read(exe,'<f',0x3E46C4)[0])

def validate_alignment(exe):
    levels=heights(exe)
    if any(abs((levels[i]-levels[i+1])-3.3)>0.001 for i in range(3)):
        raise ValueError('BLADE rope heights have been modified; check their spacing before enabling boxing ropes.')
    for ring in RINGS:
        _,table,count,*_=read(exe,'<2I4B2I',0x327C58+ring*20)
        if count!=4:raise ValueError('Pancrase and S-1 must have four turnbuckles per corner.')
        for corner in range(4):
            for level,height in enumerate(levels):
                target=read(exe,'<f',table+(corner*4+level)*16+12)[0]
                if abs(target-height)>0.001:
                    raise ValueError('The ring corner heights were customized and do not align with the boxing ropes.')

def set_enabled(exe,value):
    if type(value) is not bool:raise ValueError('Choose enabled or disabled for boxing ropes.')
    enabled(exe)
    if value:validate_alignment(exe)
    result=bytearray(exe);p=executable_offset(exe,START,END-START)
    result[p:p+END-START]=PATCH if value else ORIGINAL
    return bytes(result)
