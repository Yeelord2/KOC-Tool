"""Title Match presets, belt mappings and selection masks in verified native space.

Two read-only tag lookup functions are compacted without changing their results.
The released instructions hold six 30-byte presets and an exit helper. No file,
segment, heap or save layout moves. Native eligibility masks still apply.
"""
import json,struct
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model import restore_title_match as restoration
START,END=0x190A70,0x190C18
RULES,PROMOTIONS,MARKER,MASKS=0x190AA0,0x190B54,0x190B5C,0x190B64
FLAT,HELPER=0x190B94,0x190BAC
BELTS,ELIGIBILITY,HOOK=0x3A9960,0x3A9AC8,0x13945C
NATIVE={int(a,16):bytes.fromhex(v) for a,v in json.loads(Path(__file__).with_name('title_match_settings_native.json').read_text()).items()}
COUNTS=restoration.COUNTS
COMPANIES=('New Japan','NOAH','All Japan','ZERO-ONE','WJ','Pancrase')
IDENTITIES=tuple((p,t) for p,n in enumerate(COUNTS) for t in range(n))

def raw(exe,address,n):
    p=executable_offset(exe,address,n);return exe[p:p+n]
def put(out,address,data):
    p=executable_offset(out,address,len(data));out[p:p+len(data)]=data

def pancrase(exe):
    # All restoration guards are checked after removing the editor's own data.
    return raw(exe,restoration.RULE_HELPER,4)==restoration.patches()[restoration.RULE_HELPER][:4]

def native_masks(pan):return NATIVE[ELIGIBILITY][:19]+(bytes([1]*5) if pan else bytes(5))
def defaults(exe):
    pan=pancrase(exe);rules=[255]*180
    if pan:
        for i,v in restoration.RULES:rules[150+i]=v
    return {'rules':bytes(rules),'promotions':bytes([0]*5+[0 if pan else 2]),'masks':native_masks(pan),
        'belts':tuple(struct.unpack_from('<H',NATIVE[BELTS],(p*7+t)*2)[0] if p<5 else restoration.BELTS[t] for p,t in IDENTITIES)}

def inert_default(settings,defaults,pan):
    """True when only fields that cannot take effect differ from the defaults.

    Without the Pancrase restoration, company 5 cannot be selected, so its
    masks, belts and final-rule overrides are inert. Keeping the helper block
    installed just to store them would prevent exact reversal.
    """
    if pan:return settings==defaults
    s=dict(settings)
    s['masks']=bytes(settings['masks'][:19])+bytes(defaults['masks'][19:])
    s['belts']=tuple(settings['belts'][:19])+tuple(defaults['belts'][19:])
    s['rules']=bytes(settings['rules'][:150])+bytes(defaults['rules'][150:])
    return s==defaults

def block(settings):
    out=bytearray(END-START)
    def code(c,limit):
        value=c.finish()
        if c.address+len(value)>limit:raise ValueError('Title Match settings exceed the verified routine.')
        out[c.address-START:c.address-START+len(value)]=value
    c=Code(START)
    for reg in ('a0','a1'):restoration.short(c,reg)
    c.shift('v0','a0',3);c.r(0x23,'v0','v0','a0');c.r(0x21,'v0','v0','a1');c.shift('v0','v0',1)
    c.i(15,'v1','zero',0x3B);c.r(0x21,'v1','v1','v0');c.ret();c.i(33,'v0','v1',0xBCE0)
    code(c,RULES)
    c=Code(0x190B80)
    c.i(15,'v0','zero',0x19);c.r(0x21,'v0','v0','a0');c.ret();c.i(36,'v0','v0',FLAT&65535)
    code(c,FLAT)
    tags=bytes(struct.unpack_from('<H',NATIVE[0x3ABCE0],(p*7+t)*2)[0] for p,t in IDENTITIES)
    out[FLAT-START:FLAT-START+24]=tags
    c=Code(HELPER)
    c.i(33,'t0','gp',0x4D78);c.branch('done','t0',ne=True);c.i(33,'t0','gp',0x4D8A)
    c.i(11,'t1','t0',6);c.branch('done','t1');c.shift('t2','t0',5)
    c.shift('t0','t0',1);c.r(0x23,'t2','t2','t0')
    c.i(15,'t1','zero',0x19);c.i(9,'t1','t1',RULES&65535);c.r(0x21,'t1','t1','t2')
    c.i(9,'t2','t1',30);c.i(9,'t3','gp',0x5086);c.li('t4',255)
    c.label('loop');c.i(36,'t0','t1',0);c.branch('next','t0','t4');c.nop();c.i(40,'t0','t3',0)
    c.label('next');c.i(9,'t1','t1',1);c.branch('loop','t1','t2',ne=True);c.i(9,'t3','t3',1)
    c.label('done');c.jump(0x198850);c.nop()
    code(c,END)
    for address,value in ((RULES,settings['rules']),(PROMOTIONS,settings['promotions']),(MARKER,b'KOCTIT01'),(MASKS,settings['masks'])):
        out[address-START:address-START+len(value)]=value
    out[0x190B5A-START:0x190B5C-START]=bytes(settings['belts'][19:21])
    out[0x190B7C-START:0x190B7F-START]=bytes(settings['belts'][21:24])
    return bytes(out)

def installed(exe):return raw(exe,MARKER,8)==b'KOCTIT01'

def read(exe):
    if not installed(exe):return defaults(exe)
    value={'rules':raw(exe,RULES,180),'promotions':raw(exe,PROMOTIONS,6),'masks':raw(exe,MASKS,24),
        'belts':tuple(struct.unpack('<H',raw(exe,BELTS+(p*7+t)*2,2))[0] if p<5 else (raw(exe,0x190B5A,2)+raw(exe,0x190B7C,3))[t] for p,t in IDENTITIES)}
    from koctool.model.survival_rules import ADDRESSES
    if any(not 0<=v<=64 for v in value['belts']):raise ValueError('A Title Match belt mapping is outside the supported designs.')
    if any(v!=255 and v>=len(ADDRESSES[i%30]) for i,v in enumerate(value['rules'])) or any(v not in (0,2) for v in value['promotions']):raise ValueError('Invalid Title Match settings.')
    if raw(exe,START,END-START)!=block(value) or raw(exe,HOOK,4)!=restoration.words(0x0C000000|(HELPER>>2)):
        raise ValueError('The Title Match settings routine has an unrecognized modification.')
    expected=bytes(mask if value['promotions'][p]==0 else 0 for mask,(p,t) in zip(value['masks'],IDENTITIES))
    if raw(exe,ELIGIBILITY,24)!=expected:raise ValueError('Title Match selection masks were modified outside the editor.')
    if pancrase(exe) and raw(exe,restoration.BELT_MAP,5)!=bytes(value['belts'][19:]):raise ValueError('Pancrase belt designs were modified outside the editor.')
    return value

def strip(exe):
    if not installed(exe):return exe
    read(exe);out=bytearray(exe);pan=pancrase(exe)
    put(out,START,NATIVE[START]);put(out,BELTS,NATIVE[BELTS]);put(out,ELIGIBILITY,native_masks(pan))
    put(out,HOOK,restoration.words(0x0C000000|(restoration.RULE_HELPER>>2)) if pan else NATIVE[HOOK])
    if pan:put(out,restoration.BELT_MAP,bytes(restoration.BELTS))
    return bytes(out)

def configure(exe,settings):
    base=strip(exe);pan=restoration.enabled(base)
    if raw(base,START,END-START)!=NATIVE[START] or raw(base,0x3ABCE0,84)!=NATIVE[0x3ABCE0]:
        raise ValueError('The Title Match lookup routines were modified outside the editor.')
    if len(settings['rules'])!=180 or len(settings['masks'])!=24 or len(settings['promotions'])!=6 or len(settings['belts'])!=24:raise ValueError('Invalid Title Match settings.')
    from koctool.model.survival_rules import ADDRESSES
    if any(v!=255 and not 0<=v<len(ADDRESSES[i%30]) for i,v in enumerate(settings['rules'])):raise ValueError('Choose a supported match rule.')
    if any(v not in (0,2) for v in settings['promotions']):raise ValueError('Choose an availability setting.')
    if any(not 0<=v<=64 for v in settings['belts']):raise ValueError('Choose a supported belt design.')
    if settings['promotions'][5]==0 and not pan:raise ValueError('Restore Pancrase before enabling its titles.')
    if not any(settings['promotions'][p]==0 and settings['masks'][i] for i,(p,t) in enumerate(IDENTITIES)):
        raise ValueError('Keep at least one championship available.')
    from koctool.model import match_rules_native
    custom_links=match_rules_native.read(base)['links']!=match_rules_native.defaults()['links']
    if inert_default(settings,defaults(base),pan) and not custom_links:return base
    out=bytearray(base);put(out,START,block(settings));put(out,HOOK,restoration.words(0x0C000000|(HELPER>>2)))
    put(out,ELIGIBILITY,bytes(mask if settings['promotions'][p]==0 else 0 for mask,(p,t) in zip(settings['masks'],IDENTITIES)))
    for (p,t),belt in zip(IDENTITIES,settings['belts']):
        if p<5:put(out,BELTS+(p*7+t)*2,struct.pack('<H',belt))
        elif pan:put(out,restoration.BELT_MAP+t,bytes([belt]))
    result=bytes(out);read(result);return result
