"""Native arena option flags; KOC2 statuses are not Edit Mode unlock indices."""
import struct
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import TextRef,executable_offset
from koctool.model.wrestler_availability import Row

VENUES=('Spike Dome','Nippon Butokan','Oedo Kokugikan','Rinkai Colosseum','Yurakuen Hall','Meifa Ariake','Sendagaya Gymnasium','Kawashima Stadium','Local Venue')
RINGS=('Plain Blue','Plain White','Plain Black','New Japan 1','New Japan 2','New Japan 3','New Japan (VT)','NOAH','All Japan','All Japan Retro 1','All Japan Retro 2','ZERO-ONE','WJ','Pancrase','U-FILE','BLADE','WAR','S-1','Muscle-1','DARK','EWF','Heisei Ishingun','UWH Integral','Yukiguni Pro Wrestling','Kansai Pro Wrestling','Gongs','Choryukan')
START=0x101380;END=0x101440;HOOK=0x101478;TABLE=0x101410
ORIGINAL=bytes.fromhex('c0ffbd273a00023c00240400f0504824070003690000036d0f0006690800066d170007691000076d0700a3b30000a3b70f00a6b30800a6b71700a7b31000a7b71f0003691800036d270006692000066d2f0007692800076d1f00a3b31800a3b72700a6b32000a6b72f00a7b32800a7b7370003693000036d3b000689380006993c0007853700a3b33000a3b73b00a6ab3800a6bb3c00a7a7c3230400001405002118a40303140200000064942110440000140200031402000800e0034000bd27')
HOOK_ORIGINAL=struct.pack('<2I',0x02228821,0xDFB00000)

def code():
    c=Code(START)
    # Equivalent leaf lookup, avoiding the original copy of 31 halfwords.
    c.shift('a0','a0',16);c.emit(0x000423C3) # sra a0,a0,15
    c.i(15,'v1','zero',0x3A);c.r(0x21,'v1','v1','a0')
    c.i(37,'a0','v1',0x50F0);c.shift('v0','a1',16);c.emit(0x00021403)
    c.r(0x21,'v0','v0','a0');c.shift('v0','v0',16);c.ret();c.emit(0x00021403)
    helper=c.pc
    c.r(0x21,'s1','s1','v0');c.i(15,'v1','zero',0x3F);c.i(9,'v1','v1',-0x65A2)
    c.r(0x23,'v1','s1','v1');c.i(11,'v0','v1',9);c.branch('lookup','v0',ne=True);c.nop()
    c.i(9,'v1','v1',-73);c.i(11,'v0','v1',27);c.branch('native','v0');c.i(9,'v1','v1',9)
    c.label('lookup');c.i(15,'v0','zero',0x10);c.r(0x21,'v0','v0','v1');c.i(36,'v0','v0',TABLE&65535)
    c.i(11,'v1','v0',4);c.branch('return','v1',ne=True);c.nop()
    c.label('native');c.i(36,'v0','s1',0)
    c.label('return');c.jump(0x101484);c.nop()
    result=c.finish();assert START+len(result)<=TABLE
    return result.ljust(TABLE-START,b'\0'),struct.pack('<2I',0x08000000|(helper>>2),0xDFB00000)


def legacy_overrides(exe):
    p=executable_offset(exe,START,END-START);h=executable_offset(exe,HOOK,8)
    prefix,hook=code();old=exe[p:p+END-START]
    if old==ORIGINAL and exe[h:h+8]==HOOK_ORIGINAL:return bytes([255]*36)
    if old[:len(prefix)]!=prefix or exe[h:h+8]!=hook or old[-12:]!=b'KOCAR01'+bytes(5):
        raise ValueError('The arena option routine has an unrecognized modification.')
    return old[TABLE-START:TABLE-START+36]


def overrides(exe):
    from koctool.model import match_rules_native
    return match_rules_native.read(exe)['arena']


def native_flags(exe):
    result=[0]*161
    registers={0:0,2:2,3:1,4:3}
    for address in range(0x101254,0x1012C0,4):
        w=struct.unpack_from('<I',exe,executable_offset(exe,address,4))[0]
        if w>>26==40 and w>>21&31==29:
            result[w&65535]=registers[w>>16&31]
    from koctool.model.restore_rings import native_state
    if native_state(exe)==1:result[0x56]=result[0x59]=0
    from koctool.model.match_rules_native import VENUE_OPTIONS
    return tuple(result[109+slots[0]] for slots in VENUE_OPTIONS)+tuple(result[73:100])


def rows(c,bank):
    if not c.modern:
        names=(('Plain Blue','New Japan - Plain','New Japan - B.V.G.','New Japan - Lion Mark','All Japan','Pancrase','BLADE','NOAH','ZERO-ONE','ZERO-ONE - Shingeki','UFO - Legend') if bank else
               ('Spike Dome','Oedo Kokugikan','Yurakuen Hall','Nippon Butokan','Meifa Ariake','Overseas','Gruesome Colosseum','Shingu Stadium',
                'Venue 0008','Venue 0009','Venue 000A','Venue 000B')+ (('Venue 000C',) if c.green else ()))
        from koctool.model.legacy_arena_availability import ASSET_COUNTS
        count=ASSET_COUNTS[c.assets.profile][bank]
        return tuple(Row(i,name,'Ring Designs' if bank else 'Venues',TextRef('arena_availability',0,i,extra=bank),None,not c.green and bank==1 and i in (7,8,9)) for i,name in enumerate(names[:count]))
    names=RINGS if bank else VENUES
    return tuple(Row(i,name,'Ring Designs' if bank else 'Venues',TextRef('arena_availability',0,i,extra=bank),None) for i,name in enumerate(names))


def banks(c):return ((0,'Venues'),(1,'Ring Designs'))
def position(ref):
    if ref.extra not in (0,1) or not 0<=ref.index<(27 if ref.extra else 9):raise ValueError('Invalid arena ID.')
    return ref.index+(9 if ref.extra else 0)

def read_field(c,ref):
    if not c.modern:
        from koctool.model.legacy_arena_availability import read
        return read(c.assets.executable,c.assets.profile,ref.extra,ref.index)
    i=position(ref);value=overrides(c.assets.executable)[i]
    return native_flags(c.assets.executable)[i] if value==255 else value

def write_field(c,ref,value,exe):
    if not c.modern:
        from koctool.model.legacy_arena_availability import write
        return write(exe,c.assets.profile,ref.extra,ref.index,value)
    if type(value) is not int or value not in (0,1,2,c.read(ref),c.default(ref)):raise ValueError('Choose a known arena status.')
    i=position(ref);values=bytearray(overrides(exe));values[i]=255 if value==native_flags(exe)[i] else value
    return store_overrides(exe,values)

def store_overrides(exe,values):
    from koctool.model import match_rules_native
    settings=match_rules_native.read(exe);settings['arena']=bytes(values)
    return match_rules_native.configure(exe,settings)


def state(flag,modern=True):
    if not modern:return 1 if flag==0 else 0 if flag==0xFFFF else -1
    return 1 if flag==0 else -1 if flag==1 else 0
def label(flag,modern=True):return 'Not mapped' if flag<0 else {1:'Available',0:'Hidden',-1:'Unlockable'}[state(flag,modern)]
def mark(flag,modern=True):return '-' if flag<0 else {1:'\u2611',0:'\u2610',-1:'\u25a3'}[state(flag,modern)]
def flag_text(flag,modern=True):return label(flag,modern) if flag<0 else f'{label(flag,modern)} ({flag:04X})'
