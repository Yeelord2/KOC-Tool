"""Guarded, reversible Pancrase Title Match restoration for KOC II.

Compact the native read-only table accessors in place. Their freed instructions
hold the helpers; no translation padding, ELF growth or save-layout changes.
The five original histories survive, with unplayed placeholder champions vacant.
"""
import json
import hashlib
import struct
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

TABLE_GUARDS = ((1275240, 80), (3840352, 70), (3840432, 104), (3840536, 70), (3840608, 84), (4082792, 8), (3849424, 12))
TABLE_HASH = 'b5a260ad2552d92ed946f731a11080992e243f9d6520bc52072c84c603e7a7b8'

KEY = 'pancrase_title_match'
BELTS = (15, 16, 17, 18, 30)
COUNTS = (6, 4, 4, 3, 2, 5)
TABLE, STRIDE = 0x32FF60, 0x352
BELT_MAP, REIGNS, RULE_DATA = 0x1374D0, 0x1374D8, 0x1374E0
RULE_HELPER, SANITIZE = 0x137640, 0x137888
# Retained Pancrase title rules (archive file 2844). Preserve the user's venue,
# ramp, difficulty, speed, criticals, commentary and entrance preferences.
RULES = ((0,2),(1,1),(2,0),(3,3),(4,0),(5,1),(6,2),(7,1),(8,0),
         (9,0),(10,0),(11,0),(14,13),(15,5),(18,1),(19,1),(20,0),
         (21,2),(22,1),(24,8))
ORIGINAL = {int(a,16):bytes.fromhex(raw) for a,raw in json.loads(
    Path(__file__).with_name('restore_title_match_native.json').read_text()).items()}


def words(*values):return struct.pack('<'+'I'*len(values),*values)


def address(c, reg, value):
    c.i(15,reg,'zero',(value+0x8000)>>16);c.i(9,reg,reg,value&65535)


def short(c, reg):
    c.shift(reg,reg,16);c.emit(({'a0':4,'a1':5,'a2':6}[reg]<<16)|
        ({'a0':4,'a1':5,'a2':6}[reg]<<11)|(16<<6)|3)


def patches():
    result = {}
    def put(start,end,c):
        raw=c.finish() if isinstance(c,Code) else c
        if len(raw)>end-start:raise ValueError(f'Title Match helper exceeds {start:08X}.')
        result[start]=raw+bytes(end-start-len(raw))
    # Preserve the native Triple Crown variant switch and its stack epilogue.
    c=Code(0x137458);c.i(9,'sp','sp',-0x50)
    for reg in ('a0','a1','a2'):short(c,reg)
    c.i(12,'a3','a3',255);c.li('v0',5)
    c.branch('retail','a0','v0',ne=True);c.nop()
    address(c,'v1',BELT_MAP);c.r(0x21,'v1','v1','a1');c.i(36,'v1','v1',0)
    c.branch('variant');c.nop()
    c.label('retail');c.shift('v0','a0',3);c.r(0x23,'v0','v0','a0')
    c.r(0x21,'v0','v0','a1');c.shift('v0','v0',1)
    c.i(15,'v1','zero',0x3B);c.r(0x21,'v1','v1','v0');c.i(37,'v1','v1',0x9960)
    c.label('variant');c.r(0x21,'a0','v1','a2');short(c,'a0')
    c.jump(0x137568);c.li('a1',6)
    put(0x137458,0x137568,c)
    # Data lives only in the now-unreachable portion of that accessor.
    raw=bytearray(result[0x137458])
    def data(at,value):raw[at-0x137458:at-0x137458+len(value)]=value
    assert 0x137458+len(c.finish())<=BELT_MAP
    data(BELT_MAP,bytes(BELTS));data(REIGNS,bytes((10,1,2,3,1)))
    data(RULE_DATA,bytes(v for pair in RULES for v in pair)+b'\xff')
    result[0x137458]=bytes(raw)
    # Existing 2D belt portraits cover only five companies. Use the retained
    # Pancrase logo (archive file 2390); the actual 3D belts use BELTS above.
    c=Code(0x1375B8)
    for reg in ('a0','a1','a2'):short(c,reg)
    c.li('v0',5);c.branch('retail','a0','v0',ne=True);c.nop()
    c.ret();c.li('v0',2389)
    c.label('retail');c.li('v0',2);c.branch('ordinary','a0','v0',ne=True);c.shift('v0','a0',3)
    c.shift('v0','a1',1);c.i(15,'v1','zero',0x3E);c.r(0x21,'v1','v1','v0')
    c.i(33,'v0','v1',0x4C68);c.r(0x21,'v0','v0','a2')
    c.branch('lookup');c.i(9,'v0','v0',14)
    c.label('ordinary');c.r(0x23,'v0','v0','a0');c.r(0x21,'v0','v0','a1')
    c.label('lookup');c.shift('v0','v0',1);c.i(15,'v1','zero',0x3B)
    c.r(0x21,'v1','v1','v0');c.ret();c.i(33,'v0','v1',0x9A18)
    put(0x1375B8,RULE_HELPER,c)
    # Title-menu exit: only apply the preset when starting a Pancrase match.
    c=Code(RULE_HELPER);c.i(15,'t0','zero',0x3F);c.i(33,'t1','t0',0xF7E8)
    c.branch('done','t1',ne=True);c.i(33,'t1','t0',0xF7FA)
    c.li('t2',5);c.branch('done','t1','t2',ne=True);c.nop()
    address(c,'t0',0x3EFAF6);address(c,'t1',RULE_DATA);c.li('t2',255)
    c.label('copy');c.i(36,'t3','t1',0);c.branch('done','t3','t2');c.i(36,'t4','t1',1)
    c.r(0x21,'t3','t3','t0');c.i(40,'t4','t3',0)
    c.branch('copy');c.i(9,'t1','t1',2)
    c.label('done');c.jump(0x198850);c.nop()
    put(RULE_HELPER,0x137708,c)
    # Native six-company table already contains all five Pancrase variants.
    c=Code(0x137848);short(c,'a0');short(c,'a1')
    c.shift('v0','a0',3);c.r(0x23,'v0','v0','a0');c.r(0x21,'v0','v0','a1')
    c.shift('v0','v0',1);c.i(15,'v1','zero',0x3B);c.r(0x21,'v1','v1','v0')
    c.ret();c.i(33,'v0','v1',0x9A60)
    put(0x137848,SANITIZE,c)
    # Called at champion collection/validation, never during an award. ID zero
    # remains a valid future champion: a won title advances the recorded reign.
    c=Code(SANITIZE);address(c,'v0',TABLE);address(c,'t0',TABLE+19*STRIDE)
    address(c,'t1',REIGNS);c.i(9,'t2','t1',5)
    c.label('title');c.i(33,'t3','t0',0x348);c.branch('next','t3',ne=True);c.li('t4',10)
    c.i(9,'t5','t0',74);c.li('t6',0)
    c.label('history');c.i(37,'t7','t5',0);c.r(0x2A,'v1','t6','t7')
    c.r(11,'t6','t7','v1');c.i(9,'t4','t4',-1)
    c.branch('history','t4',ne=True);c.i(9,'t5','t5',84)
    c.i(36,'t7','t1',0);c.branch('next','t6','t7',ne=True);c.li('t3',-1)
    c.i(41,'t3','t0',0x348);c.i(41,'t3','t0',0x34A)
    c.i(41,'zero','t0',0x34C);c.i(40,'zero','t0',0x34E);c.i(40,'zero','t0',0x34F)
    c.label('next');c.i(9,'t1','t1',1);c.branch('title','t1','t2',ne=True);c.i(9,'t0','t0',STRIDE)
    c.ret();c.nop()
    put(SANITIZE,0x137958,c)
    # Avoid copying the count table onto the stack; support company five.
    c=Code(0x190988);short(c,'a0');c.i(10,'v0','a0',0)
    c.branch('nonnegative','v0');c.nop();c.li('a0',0)
    c.label('nonnegative');c.i(10,'v0','a0',6);c.li('v1',5);c.r(10,'a0','v1','v0')
    c.shift('v0','a0',1);c.i(15,'v1','zero',0x3B);c.r(0x21,'v1','v1','v0')
    c.ret();c.i(33,'v0','v1',0xBCD0)
    put(0x190988,0x1909F0,c)
    # Initialize all 24 selection masks, including the five formerly unused
    # bytes. The original stack copy only initialized nineteen of them.
    c=Code(0x1389CC);c.move('t0','s0');c.li('t1',24)
    c.label('copy');c.i(36,'t2','a3',0);c.i(40,'t2','t0',0);c.i(9,'a3','a3',1)
    c.i(9,'t1','t1',-1);c.branch('copy','t1',ne=True);c.i(9,'t0','t0',1)
    put(0x1389CC,0x138A04,c)
    for at,word in {
        0x11A808:0x0C000000|(SANITIZE>>2),0x11B160:0x0C000000|(SANITIZE>>2),
        0x11A87C:0x2A440018,0x11A934:0x2A230018,0x11B2E4:0x2A620018,
        0x13796C:0x2C420006,0x137974:0x24030006,
        0x1382A0:0x24820006,0x1382E8:0x28420006,0x1382F4:0x2482FFFA,
        0x1383C0:0x24420006,0x138478:0x28630006,0x138484:0x2442FFFA,
        0x138E98:0x2A420006,0x138A28:0x2A450018,0x13945C:0x0C000000|(RULE_HELPER>>2),
    }.items():result[at]=words(word)
    result[0x3A9AC8+19]=bytes([1]*5)
    return result


def enabled(exe):
    from koctool.model.title_match_settings import strip
    exe=strip(exe)
    pieces=[]
    for at,size in TABLE_GUARDS:
        p=executable_offset(exe,at,size);pieces.append(exe[p:p+size])
    if hashlib.sha256(b''.join(pieces)).hexdigest()!=TABLE_HASH:
        raise ValueError('The Title Match lookup tables have a custom modification.')
    changes=patches();statuses=[]
    for at,old in ORIGINAL.items():
        new=changes[at];p=executable_offset(exe,at,len(old));raw=exe[p:p+len(old)]
        if raw not in (old,new):raise ValueError(f'The Title Match instruction at {at:08X} is not recognized.')
        statuses.append(raw==new)
    if any(statuses) and not all(statuses):raise ValueError('The Pancrase Title Match restoration is incomplete.')
    return all(statuses)


def set_enabled(exe,value):
    if type(value) is not bool:raise ValueError('Invalid Pancrase Title Match setting.')
    from koctool.model import title_match_settings as settings
    previous=settings.read(exe) if settings.installed(exe) else None
    exe=settings.strip(exe)
    was=enabled(exe);out=bytearray(exe)
    for at,raw in (patches() if value else ORIGINAL).items():
        p=executable_offset(exe,at,len(raw));out[p:p+len(raw)]=raw
    result=bytes(out)
    if previous is not None:
        previous['promotions']=previous['promotions'][:5]+bytes([0 if value else 2])
        if value:
            previous['masks']=previous['masks'][:19]+bytes(v or 1 for v in previous['masks'][19:])
            rules=bytearray(previous['rules'])
            from koctool.model import match_rules_native
            linked=match_rules_native.read(result)['links'][35:40]!=match_rules_native.defaults()['links'][35:40]
            for i,v in RULES:
                if rules[150+i]==255 and not linked:rules[150+i]=v
            previous['rules']=bytes(rules)
        elif was:
            # Disabling removes exactly what enabling supplied: the five
            # selection masks and the retained Pancrase presets. Other user
            # edits survive; title_match_settings drops inert-only blocks.
            previous['masks']=previous['masks'][:19]+bytes(5)
            rules=bytearray(previous['rules'])
            for i,v in RULES:
                if rules[150+i]==v:rules[150+i]=255
            previous['rules']=bytes(rules)
        result=settings.configure(result,previous)
    return result
