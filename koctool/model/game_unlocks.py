"""Global native unlock predicates with reversible, per-ID force-on settings.

Green also has a separate combined-disc predicate. ID 0040 opts into both.
Unselected IDs retain native behavior, including hidden/reserved defaults.
Default Red/II helpers use loaded alignment padding disjoint from head, belt
and arena extensions. II translations can use a separate guarded placement;
occupied extension storage is never overwritten. No archive IDs or RAM
allocations move.
"""
import struct
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

SPECS={
 'SLPM_651.76':(0x177EC0,0x3170B4,64,0x48C558,76,68),
 'SLPM_652.06':(0x17C4C0,0x17C4C0,83,0x4B0498,112,100),
 'SLPM_656.02':(0x116910,0x3E2A18,280,0x3EF1E8,104,68),
}
ORIGINAL={'SLPM_651.76': '040080042d1000004900023c2110440058c542800800e0030000000000000000', 'SLPM_652.06': 'f0ffbd272d1000000000b0ff2d8080000800bfff12000006fdff03263900622c06004050400002248af9050c000000000c0040500000b0df4000022405000216000000008af9050c00000000050040500000b0df4b00023c21105000980442800000b0df0800bfdf0800e0031000bd27', 'SLPM_656.02': '3f00023c21104400e8f142800800e0030000000000000000'}
COMBINED=0x17E628
COMBINED_ORIGINAL=struct.pack('<2I',0x03E00008,0x8F82A180)
COMBINED_ENABLED=struct.pack('<2I',0x03E00008,0x24020001)


def editable(profile,index):
    return 0<=index<SPECS[profile][2]


def code(profile,combined=False):
    hook,address,count,native,size,table=SPECS[profile];c=Code(address)
    c.i(11,'v1','a0',count);c.branch('return','v1');c.move('v0','zero')
    c.shift('v1','a0',3,right=True)
    ptr=address+table;c.i(15,'v0','zero',(ptr+0x8000)>>16);c.r(0x21,'v1','v1','v0')
    c.i(36,'v0','v1',ptr&65535);c.i(12,'v1','a0',7)
    c.r(6,'v0','v1','v0');c.i(12,'v0','v0',1)
    c.branch('return','v0',ne=True)
    if profile=='SLPM_652.06':
        c.i(9,'v1','a0',-3);c.i(11,'v0','v1',57)
        c.branch('cross','v0',ne=True);c.li('v1',64)
        c.branch('native','a0','v1',ne=True);c.nop()
        c.label('cross')
        if combined:c.li('v0',1)
        else:c.i(35,'v0','gp',-0x5E80)
        c.branch('return','v0');c.nop()
    else:c.nop()
    c.label('native');c.i(15,'v0','zero',(native+0x8000)>>16);c.r(0x21,'v0','v0','a0');c.i(32,'v0','v0',native&65535)
    c.label('return');c.ret();c.nop()
    raw=c.finish();assert len(raw)==table
    return raw


def block_offset(exe,profile):
    _,address,_,_,size,_=SPECS[profile]
    ph=struct.unpack_from('<I',exe,28)[0];stride,n=struct.unpack_from('<HH',exe,42)
    if stride!=32:raise ValueError('Unknown executable segment layout.')
    for i in range(n):
        kind,offset,va,pa,fs,ms,flags,align=struct.unpack_from('<8I',exe,ph+i*stride)
        if kind==1 and va<=address and address+size<=va+fs:
            if va-offset!=0xFF000:raise ValueError('Unexpected unlock block address.')
            return offset+address-va
    raise ValueError('Unlock block is outside loaded executable data.')


def selected(exe,profile):
    if profile=='SLPM_656.02':
        from koctool.model import unlock_ii_fallback
        alternative=unlock_ii_fallback.selected(exe)
        if alternative is not None:return alternative
    hook,address,count,native,size,table=SPECS[profile]
    p=executable_offset(exe,hook,len(bytes.fromhex(ORIGINAL[profile])))
    old=bytes.fromhex(ORIGINAL[profile]);target=block_offset(exe,profile)
    green=profile=='SLPM_652.06'
    if exe[p:p+len(old)]==old:
        if green and exe[executable_offset(exe,COMBINED,8):executable_offset(exe,COMBINED,8)+8]!=COMBINED_ORIGINAL:
            raise ValueError('Combined-disc predicate has an unrecognized modification.')
        return frozenset()
    mask=exe[target+table:target+size]
    values=frozenset(i for i in range(count) if mask[i//8]&(1<<(i%8)))
    prefix=code(profile,green and 64 in values)
    expected=prefix+mask if green else struct.pack('<2I',0x08000000|(address>>2),0)+old[8:]
    if exe[p:p+len(old)]!=expected or exe[target:target+table]!=prefix:
        raise ValueError('The unlock routine has an unrecognized modification.')
    if any(not editable(profile,i) for i in values):raise ValueError('Invalid unlock ID.')
    if green:
        q=executable_offset(exe,COMBINED,8)
        if exe[q:q+8]!=(COMBINED_ENABLED if 64 in values else COMBINED_ORIGINAL):
            raise ValueError('Combined-disc and unlock settings do not match.')
    return values


def set_selected(exe,profile,values):
    values=frozenset(values)
    if any(type(i) is not int or not editable(profile,i) for i in values):raise ValueError('Choose a valid game unlock ID.')
    previous=selected(exe,profile);hook,address,count,native,size,table=SPECS[profile]
    old=bytes.fromhex(ORIGINAL[profile]);p=executable_offset(exe,hook,len(old));q=block_offset(exe,profile)
    green=profile=='SLPM_652.06';out=bytearray(exe)
    alternative=False
    if profile=='SLPM_656.02':
        from koctool.model import unlock_ii_fallback
        alternative=unlock_ii_fallback.selected(exe) is not None or (not previous and any(exe[q:q+size]))
    if not values and exe[p:p+len(old)]==old:return exe
    if alternative:
        out=bytearray(unlock_ii_fallback.configure(exe,values))
    else:
        if not green and not previous and any(exe[q:q+size]):raise ValueError('Unlock extension padding is already in use.')
        mask=bytearray(size-table)
        for i in values:mask[i//8]|=1<<(i%8)
        if values:
            out[q:q+size]=code(profile,green and 64 in values)+mask
            if not green:out[p:p+8]=struct.pack('<2I',0x08000000|(address>>2),0)
        else:
            if not green:out[q:q+size]=bytes(size)
            out[p:p+len(old)]=old
    if green:
        k=executable_offset(exe,COMBINED,8);out[k:k+8]=COMBINED_ENABLED if 64 in values else COMBINED_ORIGINAL
        from koctool.model.green_disc_menu import configure
        out=bytearray(configure(bytes(out),64 in values))
    elif not alternative:
        ph=struct.unpack_from('<I',exe,28)[0];stride,n=struct.unpack_from('<HH',exe,42)
        found=False
        for i in range(n):
            at=ph+i*stride;kind,offset,va,pa,fs,ms,flags,align=struct.unpack_from('<8I',exe,at)
            if kind==1 and offset<=q and q+size<=offset+fs:
                if va-offset!=0xFF000 or flags not in (6,7):raise ValueError('Unexpected unlock load segment.')
                from koctool.model.compact_heads import enabled
                from koctool.model.legacy_compact_heads import enabled as legacy_enabled
                other=enabled(exe) if profile=='SLPM_656.02' else legacy_enabled(exe,profile)
                struct.pack_into('<I',out,at+24,7 if values or other else 6);found=True
        if not found:raise ValueError('Unlock extension is not inside a verified load segment.')
    return bytes(out)


def effective_gates(exe,profile,values):
    """Include menu gates initialized from forced persistent KOC2 unlocks."""
    result=set(values)
    if profile=='SLPM_656.02':
        a0=source=None
        for address in range(0x100C80,0x101018,4):
            w=struct.unpack_from('<I',exe,executable_offset(exe,address,4))[0]
            if w>>26==9 and w>>21&31==0 and w>>16&31==4:a0=w&65535
            if w>>26==3:
                target=(w&0x3ffffff)<<2
                delay=struct.unpack_from('<I',exe,executable_offset(exe,address+4,4))[0]
                if delay>>26==9 and delay>>21&31==0 and delay>>16&31==4:a0=delay&65535
                if target==0x116910:source=a0
                elif target==0x116928 and source in result:result.add(a0)
    return frozenset(result)
