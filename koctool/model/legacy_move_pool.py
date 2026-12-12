"""Private Red/Green move programs in the vacated retail motion workspace.

The verified buffer patch relocates every actor buffer. A load segment then
initializes part of that former workspace. The workspace lies inside the stock
BSS range that crt0 (EE 10011C-100144) clears after loading, so the pool uses
a 64 KiB-aligned window [lo,hi) and crt0's clear loop skips exactly that
window. The window avoids the actor-6/7 areas still addressed directly
(Red EE 111F00 uses 478A30; Green 112398 uses 49D2B0). The created-slot
runtime stays last on disk, so its expansion remains valid.

Pools written by earlier versions at the workspace base were cleared by crt0
in game. They remain readable, and the next Pool() relocates them.
"""
import hashlib,json,struct
from copy import deepcopy
from functools import lru_cache
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.created_wrestler_capacity import segments
from koctool.model.legacy_motion_buffer import SPECS,install as expand_buffers
from koctool.model.legacy_created_capacity import align,runtime_info
MAGIC=b'KOCLMOV1'
HEADER=0x2000
LEGACY_CAPACITY=0x40000
# Pool window (lo,hi): both lui-only addresses inside the vacated workspace.
WINDOWS={'SLPM_651.76':(0x450000,0x470000),'SLPM_652.06':(0x470000,0x490000)}
CAPACITY=0x20000
CRT0=0x10012C
CRT0_STOCK=(0x7C400000,0,0x0043082B,0,0,0x1420FFFA,0x24420010)


def crt0_words(profile):
    """Clear [_fbss,lo) and [hi,_end); six-instruction loop keeps a NOP delay slot."""
    lo,hi=WINDOWS[profile]
    return (0x3C050000|(lo>>16),  # lui a1,lo
            0x50450001,           # beql v0,a1,+1
            0x3C020000|(hi>>16),  # lui v0,hi (likely delay)
            0x7C400000,           # sq zero,0(v0)
            0x24420010,           # addiu v0,v0,16
            0x1443FFFB,           # bne v0,v1,10012C+4
            0)                    # nop


def crt0_state(exe,profile):
    words=struct.unpack_from('<7I',exe,executable_offset(exe,CRT0,28))
    if words==CRT0_STOCK:return 'stock'
    if words==crt0_words(profile):return 'protected'
    raise ValueError('The startup BSS clear (EE 10012C) has an unrecognized modification.')


def _protect(exe,profile):
    if crt0_state(exe,profile)=='protected':return exe
    out=bytearray(exe);struct.pack_into('<7I',out,executable_offset(exe,CRT0,28),*crt0_words(profile))
    return bytes(out)


@lru_cache(maxsize=4)
def _read(exe,profile):
    base,_=WINDOWS[profile];old=SPECS[profile][-1]
    found=[(p,v) for p,v in segments(exe)[1] if v[0]==1 and v[2] in (base,old)]
    if not found:return None
    if len(found)!=1:raise ValueError('Duplicate native move pools.')
    hp,v=found[0];_,off,va,pa,fs,ms,flags,alignment=v
    capacity=CAPACITY if va==base else LEGACY_CAPACITY
    if pa!=va or ms!=capacity or not HEADER<=fs<=capacity or flags!=6 or alignment!=16 or off%16:
        raise ValueError('Invalid native move pool segment.')
    if va==base and crt0_state(exe,profile)!='protected':
        raise ValueError('The native move pool is not protected from the startup BSS clear.')
    raw=exe[off:off+fs]
    if raw[:8]!=MAGIC or len(raw)!=fs:raise ValueError('Unrecognized native move pool.')
    length=struct.unpack_from('<I',raw,8)[0]
    if not 0<length<HEADER-48:raise ValueError('Invalid move-pool directory.')
    if hashlib.sha256(raw[48:]).digest()!=raw[16:48]:raise ValueError('Native move-pool checksum mismatch.')
    info=json.loads(raw[48:48+length].decode('utf8'))
    runtime_info(exe,profile)
    return hp,v,raw,info


def read(exe,profile):
    """Validate once per executable; callers get their own mutable directory."""
    value=_read(bytes(exe),profile)
    return (*value[:3],deepcopy(value[3])) if value else None


def resolve_table(exe,profile,address):
    pool=_read(bytes(exe),profile)
    return pool[3]['tables'].get(str(address),{}).get('address',address) if pool else address


def layout_problem(exe,profile):
    """A user-facing message when an earlier pool is cleared at game start."""
    pool=_read(bytes(exe),profile)
    if pool and pool[1][2]==SPECS[profile][-1]:
        return ('This project contains imported taunts stored where the game clears memory at start-up, '
                'so they do not work in game. Import another taunt, or re-apply the taunt transfer, to relocate them.')
    return None


def _relocate(raw,info,old,new):
    """Rebase the only absolute pool pointers this module writes."""
    source=bytes(raw);raw=bytearray(raw);delta=new-old;end=old+len(raw);fixed=set()
    def inside(value):return old<=value<end
    for table in info['tables'].values():
        start=table['address']-old
        for i in range(table['count']):
            value=struct.unpack_from('<I',source,start+4*i)[0]
            if inside(value):struct.pack_into('<I',raw,start+4*i,value+delta);fixed.add(start+4*i)
        table['address']+=delta
    for move in info['moves']:
        p=move['program']-old+4;value=struct.unpack_from('<I',source,p)[0]
        if not inside(value):raise ValueError('An imported taunt program has an unrecognized parameter address.')
        struct.pack_into('<I',raw,p,value+delta);fixed.add(p);move['program']+=delta
    for p in range(HEADER,len(source)-3,4):
        if p not in fixed and inside(struct.unpack_from('<I',source,p)[0]):
            raise ValueError('The earlier taunt pool contains an unrecognized address. Restore the executable and re-apply the transfer.')
    return raw


class Pool:
    def __init__(self,exe,profile):
        self.profile=profile;self.exe=expand_buffers(exe,profile);self.base=WINDOWS[profile][0]
        old=read(self.exe,profile)
        self.raw=bytearray(old[2] if old else bytes(HEADER))
        self.info=old[3] if old else {'tables':{},'moves':[]}
        if old and old[1][2]!=self.base:
            if len(self.raw)>CAPACITY:
                raise ValueError('The earlier taunt pool is too large to relocate. Restore the executable and re-apply the transfer.')
            self.raw=_relocate(self.raw,self.info,old[1][2],self.base)

    def allocate(self,payload,alignment=16):
        offset=align(len(self.raw),alignment)
        if offset+len(payload)>CAPACITY:raise ValueError('The private native move-program pool is full.')
        self.raw.extend(bytes(offset-len(self.raw)));self.raw.extend(payload)
        return self.base+offset

    def table(self,address,minimum):
        key=str(address)
        if key in self.info['tables']:return self.info['tables'][key]
        exe=self.exe
        # Keep all contiguous native pointer entries, including unnamed ones.
        words=struct.unpack('<256I',exe[executable_offset(exe,address,1024):][:1024])
        n=0
        from koctool.model.wrestler_legacy_moves import script_tables
        disc='green' if self.profile=='SLPM_652.06' else 'red'
        boundaries=[v for v in script_tables()[disc].values() if v>address]
        boundaries += [v for v in words[:minimum] if v>address]
        bound=min(boundaries,default=address+1024)
        for i,w in enumerate(words):
            if address+4*i>=bound:break
            if w:
                try:executable_offset(exe,w,8)
                except ValueError:break
                if w&3:break
            n=i+1
        # A zero word after the last pointer starts the following data, not an
        # entry: Red 7:0 has 126 entries, then 0 at the start of its programs.
        while n>minimum and not words[n-1]:n-=1
        if n<minimum or n>=256:raise ValueError('Native move-table extent is unsupported.')
        clone=self.allocate(struct.pack('<256I',*words[:n],*([0]*(256-n))))
        refs=self.references(address)
        if not refs:raise ValueError('Native move-table references were not found.')
        record={'address':clone,'count':n,'references':refs}
        self.info['tables'][key]=record
        return record

    def references(self,address):
        exe=self.exe;ss=segments(exe)[1];refs=[]
        for _,v in ss:
            if v[0]!=1 or v[2] in (self.base,SPECS[self.profile][-1]):continue
            if v[6]&1:
                words=struct.unpack('<'+'I'*(v[4]//4),exe[v[1]:v[1]+v[4]//4*4])
                for i,w in enumerate(words):
                    if w>>26!=15:continue
                    reg=w>>16&31
                    for j in range(i+1,min(i+9,len(words))):
                        x=words[j];op=x>>26;rs=x>>21&31;rt=x>>16&31
                        if rs==reg and op in (9,13):
                            low=x&65535
                            value=((w&65535)<<16)+(low if op==13 or low<32768 else low-65536)
                            if value==address:refs.append(['pair',v[2]+4*i,v[2]+4*j,w,x])
                        if (op==0 and x>>11&31==reg) or op not in (0,2,3,4,5,6,7,40,41,43,63) and rt==reg:break
            elif v[2]<self.base:
                for off in range(v[1],v[1]+v[4]-3,4):
                    if struct.unpack_from('<I',exe,off)[0]==address:
                        refs.append(['pointer',v[2]+off-v[1],address])
        return refs

    def append(self,table,program):
        count=table['count']
        if count>=256:raise ValueError('The legacy move family has reached its byte-ID limit.')
        struct.pack_into('<I',self.raw,table['address']-self.base+4*count,program)
        table['count']=count+1
        return count

    def finish(self):
        data=json.dumps(self.info,ensure_ascii=True,separators=(',',':')).encode('utf8')
        if len(data)>HEADER-48:raise ValueError('The native move-pool directory is full.')
        self.raw[:HEADER]=bytes(HEADER)
        self.raw[:8]=MAGIC;struct.pack_into('<I',self.raw,8,len(data))
        self.raw[48:48+len(data)]=data;self.raw[16:48]=hashlib.sha256(self.raw[48:]).digest()
        from koctool.model.legacy_created_capacity import specs
        runtime=specs()[self.profile]['address']
        ph,ss=segments(self.exe)
        rp,rv=next((p,v) for p,v in ss if v[0]==1 and v[2]==runtime)
        old=read(self.exe,self.profile)
        off=old[1][1] if old else align(rv[1],16)
        out=bytearray(self.exe[:off]);out.extend(bytes(off-len(out)));out.extend(self.raw)
        runtime_off=align(len(out),0x1000);out.extend(bytes(runtime_off-len(out)));out.extend(self.exe[rv[1]:rv[1]+rv[4]])
        if old:hp=old[0]
        else:
            hp=ph+32*len(ss)
            if out[hp:hp+32]!=bytes(32):raise ValueError('No free ELF program header for move assets.')
            struct.pack_into('<H',out,44,len(ss)+1)
        struct.pack_into('<8I',out,hp,1,off,self.base,self.base,len(self.raw),CAPACITY,6,16)
        rv=list(rv);rv[1]=runtime_off;struct.pack_into('<8I',out,rp,*rv)
        updates={}
        for original,table in self.info['tables'].items():
            target=table['address']
            for ref in table['references']:
                if ref[0]=='pointer':updates[ref[1]]=target
                else:
                    _,a,b,w,x=ref
                    high=((target+0x8000)>>16) if x>>26!=13 else target>>16
                    for addr,new in ((a,(w&0xffff0000)|(high&65535)),(b,(x&0xffff0000)|(target&65535))):
                        if addr in updates and updates[addr]!=new:raise ValueError('Move tables share an incompatible address instruction.')
                        updates[addr]=new
        for address,value in updates.items():struct.pack_into('<I',out,executable_offset(out,address,4),value)
        result=_protect(bytes(out),self.profile)
        if read(result,self.profile)[2]!=bytes(self.raw):raise ValueError('Move-pool verification failed.')
        return result
