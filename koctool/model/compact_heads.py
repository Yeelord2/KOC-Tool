"""Compact KOC2 head extension: twelve fitted models followed by one texture.

Head IDs >= 3E91 are the zero-based archive entry of their first model.
Lower IDs retain the original arithmetic, including older expanded projects.
Two leaf helpers occupy verified ELF alignment padding, made loadable by
extending the existing first PT_LOAD segment up to the next segment boundary.
Belt texture indirection uses 124 bytes of .lit4/.sdata alignment padding;
the containing load segment gains execute permission. No original code/data
is displaced and no new RAM/BSS range is allocated.
"""
import struct

FIRST_ID=16017
MAX_ID=0xffff-12
GAP=0x224D28
GAP_ADDRESS=0x323D28
GAP_SIZE=0x58
BELT_GAP=0x2E5A04
BELT_ADDRESS=0x3E4A04
BELT_SIZE=124
BELT_MAP=BELT_GAP+56
MODEL_OFFSET=0x7CA8
TEXTURE_OFFSET=0x8EA8
MODEL_ORIGINAL=bytes.fromhex('4010050021104500801002000800e00321108200')
TEXTURE_ORIGINAL=bytes.fromhex('802004003300033c2118640058fc638c3300023c2110440008fc428c1828a3000800e00321104500')


def words(*items):return struct.pack('<'+'I'*len(items),*items)
def jump(address):return 0x08000000|(address>>2)

# Preserve a0/a1 and ra. v0 is the return value; v1 is caller-saved.
MODEL_CODE=words(
    0x2CA30000|FIRST_ID,  # sltiu v1,a1,FIRST_ID
    0x10600005,          # beq v1,zero,return
    0x00851021,          # addu v0,a0,a1 (delay; direct model ID)
    0x00051840,          # sll v1,a1,1
    0x00651821,          # addu v1,v1,a1
    0x00031880,          # sll v1,v1,2
    0x00831021,          # addu v0,a0,v1 (original ID*12+fit)
    0x03E00008,0)        # jr ra; nop
TEXTURE_ADDRESS=GAP_ADDRESS+len(MODEL_CODE)
TEXTURE_CODE=words(
    0x14800005,          # bne a0,zero,original (non-head selector)
    0x2CA30000|FIRST_ID,  # sltiu v1,a1,FIRST_ID (delay)
    0x14600003,          # bne v1,zero,original (old head)
    0x24A2000C,          # addiu v0,a1,12 (delay; new head texture)
    0x03E00008,0,        # jr ra; nop
    jump(BELT_ADDRESS),0, # other selectors / legacy heads
    0,0)
PATCH=MODEL_CODE+TEXTURE_CODE+b'KOCHDC03'+words(1)
# Thirty-three unused belt model selectors get their own texture addresses.
# This occupies verified linker padding between .lit4 and .sdata.
BELT_CODE=words(
    0x2483FFEF,          # addiu v1,a0,-17
    0x14600008,          # bne v1,zero,original
    0x24A3FFE1,          # addiu v1,a1,-31 (delay)
    0x2C620021,          # sltiu v0,v1,33
    0x10400005,          # beq v0,zero,original
    0x00031840,          # sll v1,v1,1 (delay)
    0x3C02003E,          # lui v0,0x3e
    0x00431021,          # addu v0,v0,v1
    0x03E00008,          # jr ra
    0x94424A3C,          # lhu v0,0x4a3c(v0) (delay)
    0x00042080,          # original: sll a0,a0,2
    0x3C030033,          # lui v1,0x33
    jump(0x107EB0),0)
assert len(BELT_CODE)==56
assert len(PATCH)==GAP_SIZE
MODEL_HOOK=words(jump(GAP_ADDRESS),0)
TEXTURE_HOOK=words(jump(TEXTURE_ADDRESS),0)


def enabled(exe):
    return (exe[GAP:GAP+GAP_SIZE]==PATCH and exe[BELT_GAP:BELT_MAP]==BELT_CODE
            and exe[BELT_GAP+122:BELT_GAP+124]==b'B3' and exe[MODEL_OFFSET:MODEL_OFFSET+8]==MODEL_HOOK
            and exe[TEXTURE_OFFSET:TEXTURE_OFFSET+8]==TEXTURE_HOOK)


def validate(exe):
    if len(exe)<BELT_GAP+BELT_SIZE or exe[:6]!=b'\x7fELF\x01\x01':raise ValueError('Unsupported head-loader executable.')
    phoff=struct.unpack_from('<I',exe,28)[0];size,count=struct.unpack_from('<HH',exe,42)
    if size!=32 or phoff+count*size>len(exe):raise ValueError('Unsupported executable segment layout.')
    entries=[(phoff+i*size,struct.unpack_from('<8I',exe,phoff+i*size)) for i in range(count)]
    code=next(((p,v) for p,v in entries if v[:4]==(1,0x1000,0x100000,0x100000)),None)
    data=next((v for p,v in entries if v[:4]==(1,0x224D80,0x323D80,0x323D80)),None)
    active=enabled(exe);expected=0x223D80 if active else 0x223D28
    from koctool.model.game_unlocks import selected as unlocks_selected
    unlocks=bool(unlocks_selected(exe,'SLPM_656.02'))
    if (not code or not data or code[1][4:8]!=(expected,expected,7,0x1000)
            or data[4:8]!=(0xC1D4F,0x102CF0,7 if active or unlocks else 6,0x1000)):
        raise ValueError('Unsupported executable load segments; no head files were added.')
    if not active:
        if (exe[GAP:GAP+GAP_SIZE]!=bytes(GAP_SIZE) or exe[BELT_GAP:BELT_GAP+BELT_SIZE]!=bytes(BELT_SIZE)
                or exe[MODEL_OFFSET:MODEL_OFFSET+20]!=MODEL_ORIGINAL
                or exe[TEXTURE_OFFSET:TEXTURE_OFFSET+40]!=TEXTURE_ORIGINAL):
            raise ValueError('This executable already changes the head loader or its reserved padding. No head files were added.')
    elif (exe[MODEL_OFFSET+8:MODEL_OFFSET+20]!=MODEL_ORIGINAL[8:]
            or exe[TEXTURE_OFFSET+8:TEXTURE_OFFSET+40]!=TEXTURE_ORIGINAL[8:]):
        raise ValueError('The compact head loader has been modified.')
    return code[0],active


def install(exe):
    position,active=validate(exe)
    if active:return exe
    result=bytearray(exe);result[GAP:GAP+GAP_SIZE]=PATCH
    result[MODEL_OFFSET:MODEL_OFFSET+8]=MODEL_HOOK
    result[TEXTURE_OFFSET:TEXTURE_OFFSET+8]=TEXTURE_HOOK
    struct.pack_into('<II',result,position+16,0x223D80,0x223D80)
    phoff=struct.unpack_from('<I',exe,28)[0];size,count=struct.unpack_from('<HH',exe,42)
    data=next(phoff+i*size for i in range(count) if struct.unpack_from('<4I',exe,phoff+i*size)==(1,0x224D80,0x323D80,0x323D80))
    struct.pack_into('<I',result,data+24,7)
    base=struct.unpack_from('<I',exe,0x230C4C)[0]
    if base+63>0xffff:raise ValueError('The belt texture bank exceeds the native file-ID range.')
    result[BELT_GAP:BELT_MAP]=BELT_CODE
    struct.pack_into('<33H',result,BELT_MAP,*(base+n for n in range(31,64)))
    result[BELT_GAP+122:BELT_GAP+124]=b'B3'
    return bytes(result)


def model_first(profile,source):
    # Public archive numbers are one-based; native game file IDs are not.
    from koctool.model.edit_mode import PROFILES
    threshold=FIRST_ID if profile=='SLPM_656.02' else __import__('koctool.model.legacy_compact_heads',fromlist=['SPECS']).SPECS[profile][0]
    return source+1 if source>=threshold else PROFILES[profile][1]+12*source


def files(assets,source):
    from koctool.model.edit_mode import PROFILES
    if assets.profile=='SLPM_656.02':
        if source>=FIRST_ID:
            if not enabled(assets.executable):raise ValueError('This added head requires the compact head loader.')
            return source+1,source+13
        texture=struct.unpack_from('<I',assets.executable,0x230C08)[0]+1
    else:
        from koctool.model.legacy_compact_heads import SPECS,enabled as legacy_enabled
        if source>=SPECS[assets.profile][0]:
            if not legacy_enabled(assets.executable,assets.profile):raise ValueError('This added head requires the compact head loader.')
            return source+1,source+13
        texture=PROFILES[assets.profile][2]
    return model_first(assets.profile,source),texture+source
