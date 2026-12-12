"""Reversible arena choices applied before the native available-count pass.

Only the venue/ring bytes are overridden; every unedited choice retains the
original match-mode and combined-disc rules. The native single-choice helper
is compacted equivalently to make room; no archive entries or RAM move.
"""
import struct
from koctool.model.ascii_font import Code
# helper, count table, runtime flags, pre-count hook, verified linker padding
SPECS={'SLPM_651.76':(0x142DA8,0x27B378,0x484A18,0x143854,0x25F048),
       'SLPM_652.06':(0x143FD8,0x28EE50,0x4A92B8,0x144C1C,0x339C48)}
STOCK_COUNTS={'SLPM_651.76':(11,10),'SLPM_652.06':(12,11)}
ASSET_COUNTS={'SLPM_651.76':(12,11),'SLPM_652.06':(13,11)}
MARKER=b'KOCARENA1'+bytes(8)
ORIGINAL={'SLPM_651.76': ('2d3880002800043c2120870078b38480150080584800043c80100700c0180700211047002d30800021186200401007004800013c184a2124211823004800043cffffc624000060a0000000000000000000000000faffc014010063240400001021104700000000004010070021104700184a84248010020001000324211047002110a200211044000800e003000043a0', '4800023c2800033c'), 'SLPM_652.06': ('2d3880002900043c2120870050ee8480150080584b00043c80100700c0180700211047002d30800021186200401007004b00013cb8922124211823004b00043cffffc624000060a0000000000000000000000000faffc014010063240400001021104700000000004010070021104700b89284248010020001000324211047002110a200211044000800e003000043a0', '4b00023c2900033c')}


def address(c,r,a):
    c.i(15,r,'zero',(a+0x8000)>>16);c.i(9,r,r,a&65535)


def code(profile):
    start,counts,flags,hook,table=SPECS[profile]
    c=Code(start)
    c.i(15,'a2','zero',(counts+0x8000)>>16);c.r(0x21,'a2','a2','a0');c.i(32,'a2','a2',counts&65535)
    c.shift('a3','a0',1);c.r(0x21,'a3','a3','a0');c.shift('a3','a3',2);c.r(0x21,'a3','a3','a0')
    address(c,'v0',flags);c.r(0x21,'a3','a3','v0');c.r(0x21,'a0','a3','a1')
    c.fixups.append((len(c.words),'return'));c.emit(6<<26|6<<21);c.li('v1',1) # blez a2
    c.label('clear');c.i(40,'zero','a3',0);c.i(9,'a2','a2',-1);c.branch('clear','a2',ne=True);c.i(9,'a3','a3',1)
    c.label('return');c.ret();c.i(40,'v1','a0',0)
    assert c.pc==start+76
    helper=c.pc
    address(c,'a0',flags+22*13);address(c,'a1',table);c.li('a2',39)
    c.label('override');c.i(32,'v0','a1',0)
    # BGEZL executes the byte store only for 0/1; FF leaves native state alone.
    c.emit(0x04430001);c.i(40,'v0','a0',0)
    c.i(9,'a1','a1',1);c.i(9,'a2','a2',-1);c.branch('override','a2',ne=True);c.i(9,'a0','a0',1)
    for (w,) in struct.iter_unpack('<I',bytes.fromhex(ORIGINAL[profile][1])):c.emit(w)
    c.jump(hook+8);c.nop()
    raw=c.finish().ljust(144,b'\0');assert len(raw)==144
    return raw,struct.pack('<2I',0x08000000|(helper>>2),0)


def overrides(exe,profile):
    start,_,_,hook,table=SPECS[profile];raw,jump=code(profile)
    body=exe[start-0xFF000:start-0xFF000+144];h=exe[hook-0xFF000:hook-0xFF000+8]
    data=exe[table-0xFF000:table-0xFF000+56]
    original,original_hook=map(bytes.fromhex,ORIGINAL[profile])
    if body==original and h==original_hook and data==bytes(56):return bytes([255]*39)
    if body!=raw or h!=jump or data[39:]!=MARKER or any(n not in (0,1,255) for n in data[:39]):
        raise ValueError('The arena option routine has an unrecognized modification.')
    return data[:39]


def native_flag(profile,bank,index):
    if index>=STOCK_COUNTS[profile][bank]:return 0xFFFF
    if profile=='SLPM_652.06':
        return 64 if (bank==0 and index in (0,5)) or (bank==1 and 1<=index<=6) else 0
    return 0xFFFF if bank==1 and index in (7,8,9) else 0


def read(exe,profile,bank,index):
    value=overrides(exe,profile)[index+(26 if bank else 0)]
    return native_flag(profile,bank,index) if value==255 else (0 if value else 0xFFFF)


def write(exe,profile,bank,index,value):
    start,counts,_,hook,table=SPECS[profile]
    if bank not in (0,1) or not 0<=index<ASSET_COUNTS[profile][bank]:raise ValueError('Invalid native arena choice.')
    native=native_flag(profile,bank,index)
    # The override table stores only available (1), cleared (0) or native (FF).
    # Any other unlock number would silently become Hidden, so reject it.
    if type(value) is not int or value not in (0,0xFFFF,native):
        raise ValueError('Red/Green venues and rings support Available, Hidden or Unlockable (their original game condition).')
    if profile=='SLPM_651.76' and bank and index in (7,8,9) and value==0:
        raise ValueError('This Red ring has no native texture set. It cannot be enabled without adding its missing assets.')
    values=bytearray(overrides(exe,profile));values[index+(26 if bank else 0)]=255 if value==native else (1 if value==0 else 0)
    # Matching the native status removes the override and restores game rules.
    active=any(v!=255 for v in values);out=bytearray(exe)
    raw,jump=code(profile) if active else tuple(map(bytes.fromhex,ORIGINAL[profile]))
    out[start-0xFF000:start-0xFF000+144]=raw;out[hook-0xFF000:hook-0xFF000+8]=jump
    out[table-0xFF000:table-0xFF000+56]=values+MARKER if active else bytes(56)
    # Match Maker already accepts the additional scene IDs. Grow only within
    # the existing thirteen-choice native option storage when one is enabled.
    for b,option in ((0,22),(1,24)):
        stock=STOCK_COUNTS[profile][b];capacity=ASSET_COUNTS[profile][b];pos=counts-0xFF000+option
        if not stock<=exe[pos]<=capacity:raise ValueError('Unexpected native arena option count.')
        enabled=[i+1 for i in range(stock,capacity) if values[i+(26 if b else 0)]==1]
        out[pos]=max([stock,*enabled])
    if profile=='SLPM_651.76':
        ph=struct.unpack_from('<I',exe,28)[0];stride,n=struct.unpack_from('<HH',exe,42)
        position=next((ph+i*stride for i in range(n) if struct.unpack_from('<4I',exe,ph+i*stride)==(1,0x1000,0x100000,0x100000)),None)
        if position is None or struct.unpack_from('<2I',exe,position+16) not in ((0x15F048,0x15F048),(0x15F080,0x15F080)):
            raise ValueError('Unexpected executable segment boundary.')
        size=0x15F080 if active else 0x15F048
        struct.pack_into('<2I',out,position+16,size,size)
    return bytes(out)
