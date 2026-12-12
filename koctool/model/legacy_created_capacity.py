"""Red/Green created-slot runtime storage and EditWrestler.sav expansion.

Only verified created-pool counts, descriptor accessors and save offsets change.
Normal roster arrays, IDs, save sections and unrelated 100-percent constants stay
intact. The new ELF segment reserves distinct banks and moves both heap starts.

Revision 2 runtimes (header versions 3/4) are fully file-backed: the banks lie
outside the crt0 BSS clear, so they must not depend on the loader zero-filling
memory. They also make Green's Red-link save routine (EE 19E188) use the live
normal-roster count and the installed created-slot count.
"""
import hashlib
import json
import struct
from functools import lru_cache
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

MINIMUM,MAXIMUM=100,500
MAGIC=b'KOCLCAW1'
STRIDES=(116,158,158,84,84,84,84,838,838,24,24,1692,1692,4)
HEADER=0x300
FILE_SIZE=0x400
DESCRIPTORS=0x1000
# Green EE 19E188 merges Freelance (promotion 10) ordering with the Red link
# save. Stock code assumes 154 normal wrestlers and 100 created slots. The
# normal count is reloaded from gp-0x5E1C (the count returned by 17DC38 minus
# its created slots); "slti x,s1,154" loops become "bne s1,count" because s1
# always starts at 96 and advances by one. t4 is unused in 19E2BC..19E368.
LINK={'SLPM_652.06':{
    'original':{0x19E2A0:0x2A22009A,0x19E2A4:0x1440FFF6,0x19E2BC:0,0x19E2D0:0x2623009A,
                0x19E2E4:0x2A220064,0x19E314:0x35082ED0,0x19E320:0x2C43009A,0x19E35C:0x00481021,
                0x19E998:0x2A24009A,0x19E9A8:0x1480FFEB,0x19EBB0:0x2A22009A,0x19EBB4:0x1440FFF6,
                0x19EBC4:0x24110063},
    'dynamic':{0x19E2A0:0x8F82A1E4,  # lw v0,-0x5E1C(gp)
               0x19E2A4:0x1622FFF6,  # bne s1,v0,19E280
               0x19E2BC:0x8F8CA1E4,  # lw t4,-0x5E1C(gp)
               0x19E2D0:0x022C1821,  # addu v1,s1,t4 (created ID)
               0x19E314:0x01874018,  # mult t0,t4,a3 (count*5880)
               0x19E320:0x004C182B,  # sltu v1,v0,t4
               0x19E35C:0x00481023,  # subu v0,v0,t0
               0x19E998:0x8F84A1E4,  # lw a0,-0x5E1C(gp)
               0x19E9A8:0x1624FFEB,  # bne s1,a0,19E958
               0x19EBB0:0x8F82A1E4,  # lw v0,-0x5E1C(gp)
               0x19EBB4:0x1622FFF6}, # bne s1,v0,19EB90
    'created':((0x19E2E4,0),(0x19EBC4,-1))}}  # slti v0,s1,n / addiu s1,zero,n-1

@lru_cache(maxsize=1)
def specs():
    data=json.loads(Path(__file__).with_suffix('.json').read_text(encoding='utf-8'))
    for s in data.values():s['original']={int(a):w for a,w in s['original'].items()}
    return data

def align(n,step=16):return (n+step-1)//step*step

def identify(exe):
    from koctool.model.created_wrestler_capacity import segments
    _,ss=segments(exe)
    for profile,s in specs().items():
        if any(v[0]==1 and v[2]==s['address'] for _,v in ss):return profile
        try:
            a=s['init'];raw=exe[executable_offset(exe,a,0x2a8):executable_offset(exe,a,0x2a8)+0x2a8]
            if hashlib.sha256(raw).hexdigest()==s['init_hash']:return profile
        except ValueError:pass
    return None

def layout(s,n):
    p=s['address']+DESCRIPTORS;descriptor=p;p+=56*n;banks=[]
    for stride in STRIDES:
        p=align(p);banks.append(p);p+=stride*n
    return descriptor,tuple(banks),align(p)

def constant(c,reg,value):
    c.i(15,reg,'zero',(value>>16)&65535);c.i(13,reg,reg,value&65535)

def animation_layout(s,n):
    from koctool.model.legacy_motion_buffer import EXPANDED,ACTORS
    base=align(layout(s,n)[2],EXPANDED)
    return base,base+2*EXPANDED*ACTORS

def runtime_end(s,n,animation_buffer=False):
    return animation_layout(s,n)[1] if animation_buffer else layout(s,n)[2]

def version(animation_buffer,revised):
    return (4 if animation_buffer else 3) if revised else (2 if animation_buffer else 1)

def extension(s,n,animation_buffer=False,revised=False):
    descriptor,banks,end=layout(s,n);c=Code(s['address'])
    c.i(9,'sp','sp',-16);c.i(63,'s0','sp',0);c.i(63,'ra','sp',8)
    c.move('s0','a0');c.li('t0',56);c.r(0x18,'t0','s0','t0');constant(c,'t1',descriptor)
    c.r(0x21,'t1','t1','t0')
    for i,(stride,bank) in enumerate(zip(STRIDES,banks)):
        c.li('t0',stride);c.r(0x18,'t0','s0','t0');constant(c,'t2',bank)
        c.r(0x21,'t2','t2','t0');c.i(43,'t2','t1',4*i)
    # Exactly the stock initializer's four skill defaults, promotion and ID.
    c.li('t0',1)
    for i in range(3,7):
        c.i(35,'t2','t1',4*i);c.i(40,'t0','t2',0x51)
    c.i(35,'t2','t1',0x34);c.i(41,'s0','t2',0);c.li('t0',-1);c.i(41,'t0','t2',2)
    c.jump(s['promotion'],True);c.nop()
    c.li('t0',158);c.r(0x18,'t0','s0','t0');constant(c,'t1',banks[1]);c.r(0x21,'t1','t1','t0')
    c.i(40,'v0','t1',0x34);c.i(55,'s0','sp',0);c.i(55,'ra','sp',8);c.ret();c.i(9,'sp','sp',16)
    raw=c.finish()
    if len(raw)>HEADER:raise ValueError('Created-slot initializer exceeds its reserved area.')
    metadata=b''
    if animation_buffer:
        from koctool.model.legacy_motion_buffer import EXPANDED,ACTORS
        base,end=animation_layout(s,n);metadata=struct.pack('<4I',EXPANDED,ACTORS,base,0)
    head=MAGIC+struct.pack('<4I',n,version(animation_buffer,revised),descriptor,end)+metadata
    return raw+bytes(HEADER-len(raw))+head+bytes(FILE_SIZE-HEADER-len(head))

def segment_bytes(s,n,animation_buffer=False,revised=True):
    """Revision 2 stores every reserved byte, so no RAM is assumed to be zero."""
    raw=extension(s,n,animation_buffer,revised)
    return raw+bytes(runtime_end(s,n,animation_buffer)-s['address']-len(raw)) if revised else raw

def pair(words,original,a,b,value):
    # Low-word opcode chooses signed ADDIU/load versus unsigned ORI.
    words[a]=(original[a]&0xffff0000)|(((value+0x8000)>>16) if original[b]>>26!=13 else value>>16)&65535
    words[b]=(original[b]&0xffff0000)|(value&65535)

def link_words(profile,n=None):
    """Green Red-link save routine words; n=None leaves the created counts stock."""
    link=LINK.get(profile)
    if not link:return {}
    words=dict(link['dynamic'])
    for address,delta in link['created']:
        count=MINIMUM if n is None else n
        words[address]=(link['original'][address]&0xffff0000)|((count+delta)&65535)
    return words

def _word(exe,address):return struct.unpack_from('<I',exe,executable_offset(exe,address,4))[0]

def link_state(exe,profile):
    """'stock', 'dynamic' (normal count live, created counts per runtime) or None."""
    link=LINK.get(profile)
    if not link:return None
    dynamic=all(_word(exe,a)==w for a,w in link['dynamic'].items())
    if all(_word(exe,a)==w for a,w in link['original'].items()):return 'stock'
    if dynamic:return 'dynamic'
    raise ValueError('The Green Red-link save routine (EE 19E188) has an unrecognized modification.')

def patch_link(exe,profile):
    """Make Green's link routine follow the live normal-roster count.

    Created-slot counts are left to the runtime installer; without a runtime
    they remain the stock 100. Red has no such routine.
    """
    state=link_state(exe,profile)
    if state in (None,'dynamic'):return exe
    out=bytearray(exe)
    for a,w in LINK[profile]['dynamic'].items():struct.pack_into('<I',out,executable_offset(exe,a,4),w)
    result=bytes(out)
    if link_state(result,profile)!='dynamic':raise ValueError('Green link routine verification failed.')
    return result

def changed_words(s,n,animation_buffer=False,revised=False):
    original=s['original'];words=dict(original);descriptor,banks,end=layout(s,n)
    for a in s['counts']:
        low=original[a]&65535
        if low not in (100,101,0xff9c):raise ValueError('Unverified created-slot count instruction.')
        words[a]=(original[a]&0xffff0000)|((n+1 if low==101 else -n if low==0xff9c else n)&65535)
    for a,b,offset in s['descriptor_pairs']:pair(words,original,a,b,descriptor+offset)
    for a,b,old in s['products']:
        value=((-n*0x16f8) if old<0 else n*0x16f8+old-100*0x16f8)&0xffffffff
        pair(words,original,a,b,value)
    profile=next(p for p,v in specs().items() if v is s)
    if animation_buffer:
        from koctool.model.legacy_motion_buffer import words as buffer_words
        base,end=animation_layout(s,n)
        words.update(buffer_words(profile,base))
    for a,b in s['heap']:pair(words,original,a,b,end)
    words[s['init']]=0x08000000|(s['address']>>2);words[s['init']+4]=0
    if revised:words.update(link_words(profile,n))
    return words

def _runtime(exe,profile=None):
    from koctool.model.created_wrestler_capacity import segments
    profile=profile or identify(exe)
    if profile not in specs():raise ValueError('Choose a supported Red or Green executable.')
    s=specs()[profile];_,ss=segments(exe);ext=[(p,v) for p,v in ss if v[0]==1 and v[2]==s['address']]
    if not ext:return MINIMUM,False,None
    if len(ext)!=1:raise ValueError('Duplicate created-slot runtime segments.')
    _,v=ext[0];_,off,va,pa,fs,ms,flags,alignment=v
    if pa!=va or fs<FILE_SIZE or flags!=7 or alignment!=0x1000 or off%0x1000 or off+fs!=len(exe):
        raise ValueError('The Red/Green created-slot segment was modified.')
    raw=exe[off:off+fs]
    if raw[HEADER:HEADER+8]!=MAGIC:raise ValueError('Unrecognized created-slot runtime segment.')
    n,stored=struct.unpack_from('<2I',raw,HEADER+8)
    if stored not in (1,2,3,4):raise ValueError('Invalid Red/Green created-slot runtime metadata.')
    animation_buffer=stored in (2,4);revised=stored>=3
    end=runtime_end(s,n,animation_buffer) if MINIMUM<=n<=MAXIMUM else 0
    if (not MINIMUM<=n<=MAXIMUM or n==MINIMUM and not animation_buffer or ms!=end-va
            or fs!=(ms if revised else FILE_SIZE) or raw[:FILE_SIZE]!=extension(s,n,animation_buffer,revised)
            or revised and raw[FILE_SIZE:].count(0)!=fs-FILE_SIZE):
        raise ValueError('Invalid Red/Green created-slot runtime metadata.')
    for a,w in changed_words(s,n,animation_buffer,revised).items():
        if _word(exe,a)!=w:raise ValueError(f'Created-slot routine {a:08X} was modified.')
    return n,animation_buffer,revised

def runtime_info(exe,profile=None):
    n,animation_buffer,_=_runtime(exe,profile)
    return n,animation_buffer

def runtime_revised(exe,profile=None):
    """True for file-backed runtimes, False for 0x400-byte ones, None if absent."""
    return _runtime(exe,profile)[2]

def capacity(exe,profile=None):return runtime_info(exe,profile)[0]

def install(exe,n,profile=None,*,animation_buffer=None):
    from koctool.model.created_wrestler_capacity import segments
    profile=profile or identify(exe)
    if profile not in specs():raise ValueError('The Red/Green executable revision is not recognized.')
    if type(n) is not int or not MINIMUM<=n<=MAXIMUM:raise ValueError('Choose 100 to 500 created-wrestler slots.')
    before,had_animation,revised=_runtime(exe,profile)
    animation_buffer=had_animation if animation_buffer is None else animation_buffer
    if had_animation and not animation_buffer:raise ValueError("Animation buffers cannot be reduced while imported clips may use them.")
    if n<before:raise ValueError('Created-wrestler capacity cannot be reduced.')
    existing=revised is not None
    # Re-emit older 0x400-byte runtimes even at the same size: their banks
    # relied on uninitialized RAM being zero.
    if n==before and animation_buffer==had_animation and (revised or not existing):return exe
    s=specs()[profile]
    old=changed_words(s,before,had_animation,bool(revised)) if existing else dict(s['original'])
    if animation_buffer and not had_animation:
        from koctool.model.legacy_motion_buffer import words as buffer_words
        old={**old,**buffer_words(profile)}
    alternatives={}
    if not revised and profile in LINK:
        old.update(LINK[profile]['original'])
        alternatives=link_words(profile)  # a roster addition may already have applied it
    for a,w in old.items():
        current=_word(exe,a)
        if current!=w and alternatives.get(a)!=current:raise ValueError(f'Unsupported created-slot routine {a:08X}; no data changed.')
    ph,ss=segments(exe)
    if not existing:
        hp=ph+32*len(ss)
        if exe[hp:hp+32]!=bytes(32) or any(v[0]==1 and v[2]+v[5]>s['address'] for _,v in ss):
            raise ValueError('The created-slot runtime address or ELF header padding is already in use.')
        off=align(len(exe),0x1000);out=bytearray(exe+bytes(off-len(exe)));struct.pack_into('<H',out,44,len(ss)+1)
    else:
        hp,v=next((p,v) for p,v in ss if v[0]==1 and v[2]==s['address']);off=v[1];out=bytearray(exe[:off])
    raw=segment_bytes(s,n,animation_buffer);out+=raw
    end=runtime_end(s,n,animation_buffer)
    struct.pack_into('<8I',out,hp,1,off,s['address'],s['address'],len(raw),end-s['address'],7,0x1000)
    for a,w in changed_words(s,n,animation_buffer,True).items():struct.pack_into('<I',out,executable_offset(exe,a,4),w)
    result=bytes(out)
    if _runtime(result,profile)!=(n,animation_buffer,True):raise ValueError('Created-slot runtime verification failed.')
    return result

def migrate_save(data,assets):
    """Grow the native extracted save, retaining every existing section byte.

    The native loader (Red EE 193180) reads section offsets from the header and
    clamps the created count, so an unconverted save also loads; conversion only
    pre-sizes the file for the expanded game.
    """
    from koctool.model.created_wrestler_capacity import checksum
    from koctool.model.edit_presets import SPECS
    wanted=capacity(assets.executable,assets.profile)
    if len(data)<0x48 or len(data)%4:raise ValueError('Expected an extracted EditWrestler.sav.')
    header=list(struct.unpack_from('<18I',data));stored=header[7]
    checked=bytearray(data);struct.pack_into('<I',checked,0x1c,0)
    magic=assets.executable[executable_offset(assets.executable,0x317800 if assets.profile=='SLPM_651.76' else 0x33c040,4):][:4]
    if data[:4]!=magic or header[1]!=(1 if assets.profile=='SLPM_651.76' else 2) or header[3]!=0x48 or header[4]!=len(data) or checksum(checked)!=stored:
        raise ValueError('EditWrestler.sav has an invalid header or checksum for this game.')
    previous=header[10];normal=header[8]
    if not MINIMUM<=previous<=wanted or header[9]!=0x48 or header[11]!=0x48+normal*0x16f8:
        raise ValueError('The save has an unsupported created-wrestler layout.')
    end=header[11]+previous*0x16f8
    if header[12]!=10 or header[13]!=end or header[15]!=end+0x2f8 or header[17]!=end+0x2f8+header[14]*48 or len(data)!=header[17]+header[16]*32:
        raise ValueError('The native save sections do not match their stored offsets.')
    # The loader's regular roster count is the native ID-array count, stored in
    # the regular roster header file (Red file 5 / Green file 6).
    counts=struct.unpack_from('<15H',assets.text.read(SPECS[assets.profile][0]+1))
    if normal!=counts[14]:raise ValueError('This save belongs to a different normal roster. Use its matching project.')
    if previous==wanted:return data,previous
    promotion=header[14];new=[]
    for ordinal in range(previous,wanted):
        record=bytearray(0x16f8);record[116+0x34]=promotion
        for i in range(4):record[116+316+84*i+0x51]=1
        struct.pack_into('<Hh',record,0x16f4,ordinal,-1);new.append(bytes(record))
    extra=b''.join(new);out=bytearray(data[:end]+extra+data[end:]);header[4]=len(out);header[10]=wanted;header[7]=0
    for i in (13,15,17):header[i]+=len(extra)
    struct.pack_into('<18I',out,0,*header);struct.pack_into('<I',out,0x1c,checksum(out))
    return bytes(out),previous
