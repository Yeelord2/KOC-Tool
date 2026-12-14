"""KOC2 created-wrestler capacity: stable IDs, dynamic scans and relocated order.

The additional PT_LOAD holds scan/manager guards and an enlarged native
created-order table. Both EE heap boundaries move past it; stock BSS remains
unchanged. No stock descriptors/packed records are moved or renumbered.
EditData.sav registers the actual archive and enlarged order-table lengths.
"""
import copy
import struct
from dataclasses import replace

from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.wrestler_additions import split,join,defaults
from koctool.archive.archive_injection import prepare_replacement,build_archive

PROFILE='SLPM_656.02'
MINIMUM=100
MAXIMUM=500
ADDRESS=0x427000
TABLE=ADDRESS+0x200
MAGIC=b'KOCCAW01'
HEADER=ADDRESS+0x180
COUNT_WORDS={0x120A84:0x844300C8,0x120AA4:0x844300C8,0x120AB8:0x944300C8,
    0x120B70:0x844300C8,0x120B90:0x844300C8,0x120BA4:0x944300C8,
    0x120BAC:0xA44300C8,0x16D538:0x844300C8,0x171E0C:0x844400C8}
ORIGINAL={**COUNT_WORDS,0x11A578:0x240600CA,0x11A744:0x240600CA,
    0x16E148:0x28620064,0x172608:0x28820064,0x17009C:0x24040064,0x173A74:0x24040064,
    0x11FE08:0x3C02003F,0x11FE0C:0x03E00008,0x11FE10:0x24422A58,
    0x11ECB8:0x84500008,0x11ECBC:0,0x11FE98:0x84500008,0x11FE9C:0,0x1001D0:0x3C040042,0x1001D8:0x24846A70,
    0x289488:0x3C010042,0x28948C:0x24216A70,
    0x100120:0x3C030042,0x100124:0x24425B00,0x100128:0x24636A70,
    0x11EC74:0x24110063,0x11FE94:0x24120063,
    0x115C08:0x8F83A0CC,0x115C18:0x8C42D268,0x115C80:0x8F83A0CC,
    0x11ECCC:0x90450010,0x11ECD0:0x26820001,0x11FEB0:0x90430010,0x11FEB4:0x2652FFFF,
    0x115F70:0x90430010,0x115F74:0x10760016}


def align(n,step=16):return (n+step-1)//step*step

def segments(exe):
    if exe[:6]!=b'\x7fELF\x01\x01':raise ValueError('Expected a little-endian ELF32 executable.')
    ph=struct.unpack_from('<I',exe,28)[0];stride,n=struct.unpack_from('<HH',exe,42)
    if stride!=32 or ph+n*stride>len(exe):raise ValueError('Unknown executable segment layout.')
    return ph,[(ph+i*stride,struct.unpack_from('<8I',exe,ph+i*stride)) for i in range(n)]


def code_parts():
    output=b'';entries={}
    for name,reg,back,empty in (('filled','s1',0x11ECC0,0x11ED3C),('empty','s2',0x11FEA0,0x11FEC4)):
        entries[name]=ADDRESS+len(output);c=Code(entries[name])
        c.i(33,'s0','v0',8);c.i(10,'t0','s0',0)
        c.branch('none','t0',ne=True);c.nop()
        c.jump(0x115C08,True);c.nop();c.r(0x23,reg,'v0','s0')
        c.jump(back);c.i(9,reg,reg,-1)
        c.label('none');c.jump(empty);c.nop();output+=c.finish()
    for name,value,back,counter in (('filled_guard','a1',0x11ECD4,'v0'),('empty_guard','v1',0x11FEB8,'s2')):
        entries[name]=ADDRESS+len(output);c=Code(entries[name])
        c.i(36,value,'v0',11);c.i(9,'t0','zero',40)
        c.branch('created',value,'t0');c.i(36,value,'v0',16)
        c.r(0x2D,value,'zero');c.label('created')
        c.i(9,counter,'s4' if counter=='v0' else 's2',1 if counter=='v0' else -1)
        c.jump(back);c.nop();output+=c.finish()
    entries['manager']=ADDRESS+len(output);c=Code(entries['manager'])
    c.i(36,'v1','v0',11);c.i(9,'t0','zero',40)
    c.branch('skip','v1','t0',ne=True);c.i(36,'v1','v0',16)
    c.branch('empty','v1','s6');c.i(10,'v0','v1',4)
    c.jump(0x115F7C);c.nop();c.label('empty');c.jump(0x115FD0);c.nop()
    c.label('skip');c.jump(0x116008);c.nop();output+=c.finish()
    return output,entries


def extension(n):
    code,_=code_parts();offset=HEADER-ADDRESS;table=TABLE-ADDRESS
    if len(code)>offset:raise ValueError('Created-slot extension code exceeds its reserved area.')
    return code+bytes(offset-len(code))+MAGIC+struct.pack('<2I',n,1)+bytes(table-offset-16)+bytes(align(2*n+2))


def changed_words(capacity):
    end=align(TABLE+2*capacity+2)
    words={**ORIGINAL}
    for a,w in COUNT_WORDS.items():words[a]=(w&0xFFFF0000)|(2*capacity)
    for a in (0x16E148,0x172608,0x17009C,0x173A74):words[a]=(words[a]&0xFFFF0000)|capacity
    words[0x11A578]=words[0x11A744]=0x24060000|(2*capacity+2)
    words[0x11FE08]=0x3C020000|((TABLE+0x8000)>>16)
    words[0x11FE10]=0x24420000|(TABLE&65535)
    _,entries=code_parts()
    for hook,name in ((0x11ECB8,'filled'),(0x11FE98,'empty'),(0x11ECCC,'filled_guard'),(0x11FEB0,'empty_guard'),(0x115F70,'manager')):
        words[hook]=0x08000000|(entries[name]>>2)
    words[0x11ECD0]=words[0x11FEB4]=words[0x115F74]=0
    words[0x1001D0]=0x3C040000|((end+0x8000)>>16)
    words[0x1001D8]=0x24840000|(end&65535)
    words[0x289488]=0x3C010000|((end+0x8000)>>16)
    words[0x28948C]=0x24210000|(end&65535)
    return words


def capacity(exe):
    from koctool.model import legacy_created_capacity as legacy
    profile=legacy.identify(exe)
    if profile:return legacy.capacity(exe,profile)
    _,ss=segments(exe)
    ext=[(p,s) for p,s in ss if s[0]==1 and s[2]==ADDRESS]
    if not ext:return MINIMUM
    if len(ext)!=1:raise ValueError('Duplicate created-slot runtime segments.')
    p,s=ext[0];kind,off,va,pa,fs,ms,flags,alignment=s
    if (pa,flags,alignment)!=(ADDRESS,7,0x1000) or off%0x1000 or ms!=fs or off+fs!=len(exe):
        raise ValueError('The created-slot runtime segment was modified.')
    raw=exe[off:off+fs]
    if raw[HEADER-ADDRESS:HEADER-ADDRESS+8]!=MAGIC or len(raw)<TABLE-ADDRESS:raise ValueError('Unrecognized created-slot runtime segment.')
    n,version=struct.unpack_from('<2I',raw,HEADER-ADDRESS+8)
    if version!=1 or not MINIMUM<n<=MAXIMUM or fs!=align(TABLE-ADDRESS+2*n+2):
        raise ValueError('Invalid created-wrestler capacity metadata.')
    expected=extension(n)
    if raw!=expected:raise ValueError('The created-slot code or initial order table was modified.')
    for a,w in changed_words(n).items():
        if struct.unpack_from('<I',exe,executable_offset(exe,a,4))[0]!=w:
            raise ValueError(f'Created-slot routine {a:08X} was modified.')
    return n


def install(exe,n):
    from koctool.model import legacy_created_capacity as legacy
    profile=legacy.identify(exe)
    if profile:return legacy.install(exe,n,profile)
    if type(n) is not int or not MINIMUM<=n<=MAXIMUM:raise ValueError(f'Choose {MINIMUM} to {MAXIMUM} created-wrestler slots.')
    before=capacity(exe)
    if n<before:raise ValueError('Created-wrestler slots cannot be reduced; this would discard stored slots.')
    if n==before:return exe
    ph,ss=segments(exe)
    old=changed_words(before) if before>MINIMUM else ORIGINAL
    for a,w in old.items():
        if struct.unpack_from('<I',exe,executable_offset(exe,a,4))[0]!=w:
            raise ValueError(f'Unsupported created-slot routine at {a:08X}; no data was changed.')
    if before==MINIMUM:
        # Append one header in verified padding without moving any existing header.
        hp=ph+32*len(ss)
        if exe[hp:hp+32]!=bytes(32):raise ValueError('Executable program-header padding is already in use.')
        if any(s[0]==1 and s[2]+s[5]>ADDRESS for _,s in ss):raise ValueError('Created-slot runtime address is already loaded.')
        off=align(len(exe),0x1000);out=bytearray(exe+bytes(off-len(exe)))
        struct.pack_into('<H',out,44,len(ss)+1)
    else:
        hp,s=next((p,s) for p,s in ss if s[0]==1 and s[2]==ADDRESS)
        off=s[1];out=bytearray(exe[:off])
    raw=extension(n)
    out+=raw;struct.pack_into('<8I',out,hp,1,off,ADDRESS,ADDRESS,len(raw),len(raw),7,0x1000)
    for a,w in changed_words(n).items():struct.pack_into('<I',out,executable_offset(exe,a,4),w)
    result=bytes(out)
    if capacity(result)!=n:raise ValueError('Created-slot runtime verification failed.')
    return result


def created_ids(descriptors):
    # Availability 1 also occurs on a normal Survival Road wrestler. The
    # reserved created-wrestler promotion (40) distinguishes the native pool.
    return [i for i,d in enumerate(descriptors) if d[11]==40 and d[16] in (1,3,5)]


def grow(data,n):
    ds,rs=split(data);created=created_ids(ds)
    if len(created)<MINIMUM:raise ValueError('This roster has no complete native created-wrestler pool.')
    if n<len(created):raise ValueError('Existing created-wrestler slots cannot be removed.')
    if n==len(created):return data
    extra=n-len(created)
    if len(ds)+extra>=32768 or len(rs)+extra>65535:
        raise ValueError('The expansion would exceed the native wrestler or attire ID limit.')
    # Verified retail empty descriptor/packed-record format. Construct it
    # rather than requiring the user to leave an existing slot empty.
    for ordinal in range(len(created),n):
        identity=len(ds);d=bytearray(64)
        struct.pack_into('<2H',d,0,identity,len(rs));struct.pack_into('<H',d,12,ordinal)
        d[10]=d[14]=1;d[11]=40;d[16]=3
        r=bytearray(0x8ED);struct.pack_into('<H',r,0,identity);r[3]=3
        ds.append(bytes(d));rs.append(bytes(r))
    return join(data,ds,rs)


def prepare(assets,n):
    if assets.profile in ('SLPM_651.76','SLPM_652.06'):
        from koctool.model import legacy_created_capacity as legacy
        return None,None,legacy.install(assets.executable,n,assets.profile)
    if assets.profile!=PROFILE:raise ValueError('Choose a supported KOC project.')
    before=capacity(assets.executable)
    if n<before:raise ValueError('Existing created-wrestler slots cannot be removed.')
    files={};bases={}
    # Regular Edit Mode and Survival Road each have a native 100-slot pool.
    # Match Maker has independent scenario records and no such pool.
    for number in (2000,2020):
        data=assets.text.read(number);ds,_=split(data)
        if len(created_ids(ds))!=before:
            raise ValueError('The native archive and configured created-slot counts disagree.')
        files[number]=grow(data,n);bases[number]=grow(defaults(assets.text,number),n)
    exe=install(assets.executable,n);changes=dict(assets.text.replacements)
    for number,data in files.items():
        if data!=assets.text.read(number):
            changes[number-1]=replace(prepare_replacement(assets.text.document,number-1,data,'Match original','Created wrestler slots',assets.text.game),
                asset_data=data,creation=(bases[number],len(bases[number]),0))
    plan=build_archive(assets.text.document,changes,assets.text.game)
    candidate=copy.copy(assets);candidate.text=copy.copy(assets.text);candidate.text.install(changes)
    candidate.executable=exe
    from koctool.model.wrestler_records import WrestlerRecords
    WrestlerRecords(candidate)
    return changes,plan,exe


def checksum(data):
    """EE 118928: sum of signed bytes, modulo 32 bits."""
    return (sum(data)-256*sum(b>=128 for b in data))&0xFFFFFFFF


def migrate_save(data,assets):
    """Expand an extracted KOC2 EditData.sav; never modify its input.

    Registry initialization 121EF0/121F00 places the created order first,
    followed by archives 2000, 2001, 2002 and the signed-byte checksum.
    Existing IDs, saved profiles, attires, moves and promotion bytes survive.
    When the project's roster changed (added/deleted wrestlers or attires),
    the saved created wrestlers and menu order are grafted onto the project's
    file 2000 instead; see graft(). Returns (converted bytes, saved slots).
    """
    if assets.profile in ('SLPM_651.76','SLPM_652.06'):
        from koctool.model import legacy_created_capacity as legacy
        return legacy.migrate_save(data,assets)
    if assets.profile!=PROFILE:raise ValueError('Choose a supported KOC project and extracted save.')
    wanted=capacity(assets.executable)
    if len(data)<16 or struct.unpack_from('<I',data,len(data)-4)[0]!=checksum(data[:-4]):
        raise ValueError('EditData.sav has an invalid checksum or is not an extracted KOC2 save.')
    tail_size=len(assets.text.read(2001))+len(assets.text.read(2002))
    found=[]
    for slots in range(MINIMUM,wanted+1):
        start=2*slots+2
        if start+16+tail_size+4>len(data):continue
        count,total=struct.unpack_from('<2I',data,start)
        end=start+16+64*count+0x8ED*total
        if end+tail_size+4!=len(data):continue
        try:
            ds,rs=split(data[start:end])
            if len(created_ids(ds))!=slots:continue
        except (ValueError,struct.error):continue
        found.append((slots,start,end,ds))
    if len(found)!=1:raise ValueError('The save does not have a supported KOC2 created-slot layout.')
    slots,start,end,ds=found[0]
    order=list(struct.unpack_from('<'+str(slots)+'H',data));used=struct.unpack_from('<H',data,2*slots)[0]
    ids=set(created_ids(ds))
    if used>slots or len(set(order[:used]))!=used or any(i not in ids for i in order[:used]):
        raise ValueError('The saved created-wrestler menu order is invalid.')
    grown=grow(data[start:end],wanted)
    from koctool.model.attire_slots import native_roster
    current,_=native_roster(assets.text.read(2000))
    current_ds,current_rs=split(current);new_ds,new_rs=split(grown)
    if len(new_ds)!=len(current_ds) or len(new_rs)!=len(current_rs) or created_ids(new_ds)!=created_ids(current_ds):
        if len(created_ids(current_ds))!=wanted:raise ValueError('The project roster and created-slot capacity disagree.')
        grown,mapping=graft(data[start:end],current)
        order=[mapping[i] for i in order[:used]]+[0]*(slots-used)
    table=struct.pack('<'+str(wanted)+'H',*(order+[0]*(wanted-slots)))+struct.pack('<H',used)
    raw=table+grown+data[end:-4]
    return raw+struct.pack('<I',checksum(raw)),slots


def graft(saved,current):
    """Carry a save's created wrestlers onto a changed project roster.

    Created slots are matched by rank (ascending descriptor ID), which roster
    additions, deletions and capacity growth all preserve. The saved slot's
    descriptor and records are kept except for their own ID/record numbers;
    every other wrestler comes from the project. Returns (data, saved->new ID).
    """
    sds,srs=split(saved);pds,prs=split(current)
    sc,pc=created_ids(sds),created_ids(pds)
    if len(sc)>len(pc):raise ValueError('The save has more created-wrestler slots than this project.')
    pds=list(pds);prs=list(prs);mapping={}
    for sid,pid in zip(sc,pc):
        sd,pd=sds[sid],pds[pid]
        if sd[10]!=pd[10]:raise ValueError('A saved created wrestler has an unexpected attire count.')
        d=bytearray(sd);d[0:2]=pd[0:2]
        for k in range(pd[10]):
            d[2+2*k:4+2*k]=pd[2+2*k:4+2*k]
            r=bytearray(srs[struct.unpack_from('<H',sd,2+2*k)[0]]);struct.pack_into('<H',r,0,pid)
            prs[struct.unpack_from('<H',pd,2+2*k)[0]]=bytes(r)
        pds[pid]=bytes(d);mapping[sid]=pid
    result=join(current,pds,prs)
    if created_ids(split(result)[0])!=pc:raise ValueError('Created-slot graft verification failed.')
    return result,mapping
