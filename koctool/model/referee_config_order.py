"""KOC II Configuration navigation for a custom referee order.

The settings byte always holds the referee's game ID. Only the cursor and the
ten-line scrolling window need positions in the user's ordered list.
"""
from koctool.model.ascii_font import Code

START = 0x1A0490
MAGIC = b'REFCFG01'
INVERSE = START + 8
FIRST = INVERSE + 16
NEXT = FIRST + 1
CODE = START + 0x30
ORDER = 0x1A0880
STATUS = 0x1A0800


def start_for(count):
    # Sixteen records fill the space previously used by the order table.
    return 0x1A0B84 if count > 12 else START


def build(order):
    n = len(order)
    start = start_for(n)
    delta = start - START
    inverse = [order.index(i) for i in range(n)]
    following = [order[(pos+1) % n] for pos in inverse]
    head = MAGIC + bytes(inverse).ljust(16,b'\0') + bytes([order[0], *following])
    code = Code(CODE + delta)
    hooks = {}

    def hook(address, original, link=True):
        hooks[address] = (original, (0x0C000000 if link else 0x08000000) | code.pc>>2)

    def indexed(dst, index, table, scratch):
        code.i(15,scratch,'zero',(table+0x8000)>>16)
        code.r(0x21,scratch,scratch,index)
        code.i(36,dst,scratch,table & 0xffff)

    # Convert the selected ID to a cursor position for the native pad handler.
    hook(0x12C738,0x0C063330)
    code.li('v0',24);code.branch('pad','s2','v0',ne=True);code.nop()
    code.i(37,'v0','a0',0)
    code.i(11,'v1','v0',n);code.branch('pad','v1');code.nop()
    indexed('v0','v0',INVERSE + delta,'v1');code.i(41,'v0','a0',0)
    code.label('pad');code.jump(0x18CCC0);code.nop()

    # Its two skip-hidden loops test the ID at that position.
    for addr in (0x12C780,0x12C7C0):
        hooks[addr]=(0x0C040510,0x0C000000 | STATUS>>2)

    # Original delay slot loads v1 = settings. Convert back before the store.
    hook(0x12C7D4,0x93A40000,False)
    code.i(36,'a0','sp',0);code.li('v0',24)
    code.branch('save','s2','v0',ne=True);code.nop()
    code.i(11,'v0','a0',n);code.branch('save','v0');code.nop()
    indexed('a0','a0',ORDER,'v0')
    code.label('save');code.jump(0x12C7DC);code.nop()

    # Texture collection and drawing each walk the same window. Both loops
    # carry real IDs in s2 so names, previews and availability agree.
    for addr,old,taken,fall in ((0x12DDC0,0x56800009,0x12DDE8,0x12DDC8),
                                (0x12DEF8,0x56800005,0x12DF10,0x12DF00)):
        hook(addr,old,False)
        hooks[addr+4]=(0x26520001,0)  # displaced likely-branch delay slot
        label=f'list{addr:x}'
        code.branch(label,'s4',ne=True);code.nop()
        code.jump(fall);code.nop()
        code.label(label);code.li('a0',24)
        code.branch(label+'ref','s1','a0');code.nop()
        code.jump(taken);code.i(9,'s2','s2',1)
        code.label(label+'ref');indexed('s2','s2',NEXT + delta,'a0')
        code.jump(taken);code.nop()

    # Scroll arrows/highlight need the visible rank. The row renderer needs
    # the previous ID + 1 (the native caller subtracts 1 before both loops).
    for label, funcs, old, native, window in (
            ('rank',(0x12CA6C,0x12CD58),0x0C040590,0x101640,0),
            ('window',(0x12DD70,),0x0C0405B8,0x1016E0,1)):
        for addr in funcs:hook(addr,old)
        code.li('v0',24);code.branch(label,'a0','v0');code.nop()
        code.jump(native);code.nop()
        code.label(label);code.branch('scan');code.li('v0',window)
    code.label('scan');code.i(9,'sp','sp',-112)
    for i,reg in enumerate(('s0','s1','s2','s3','s4','ra')):
        code.i(63,reg,'sp',48+i*8)
    code.move('s0','zero');code.move('s1','zero');code.move('s2','a1')
    code.li('s3',-1);code.move('s4','v0')
    code.label('item');code.li('a0',24);code.move('a1','s0')
    code.jump(STATUS,True);code.nop()  # v0 = status, v1 = stable referee ID
    code.branch('next','v0',ne=True);code.nop()
    code.r(0x21,'a0','sp','s1');code.i(40,'v1','a0',16)
    code.branch('count','v1','s2',ne=True);code.nop()
    code.move('s3','s1')
    code.label('count');code.i(9,'s1','s1',1)
    code.label('next');code.i(9,'s0','s0',1);code.i(11,'v0','s0',n)
    code.branch('item','v0',ne=True);code.nop()
    code.i(10,'v0','s3',0);code.r(11,'s3','s1','v0')
    code.branch('done','s4');code.move('v0','s3')
    # First visible rank = max(0, min(selected rank - 4, visible count - 10)).
    code.i(9,'a0','s3',-4);code.i(9,'a1','s1',-10)
    code.r(0x2a,'v1','a1','a0');code.r(11,'a0','a1','v1')
    code.i(10,'v1','a0',1);code.branch('done','v1',ne=True);code.move('v0','zero')
    code.r(0x21,'a0','sp','a0');code.i(36,'v0','a0',15);code.i(9,'v0','v0',1)
    code.label('done')
    for i,reg in enumerate(('s0','s1','s2','s3','s4','ra')):
        code.i(55,reg,'sp',48+i*8)
    code.ret();code.i(9,'sp','sp',112)
    raw=head.ljust(CODE-START,b'\0')+code.finish()
    assert start+len(raw) <= (0x1A0D88 if n > 12 else STATUS)
    return raw,hooks


def prepare_build(app, replacements):
    """Existing projects with the first version of the order get upgraded on Build ISO."""
    from pathlib import Path
    from koctool.model import referees
    from koctool.iso.inventory_reader import IsoImage
    from koctool.projects.file_replacement import FileReplacement
    serial='SLPM_656.02'
    if app.iso_reader.get_game_name()!=serial:
        return replacements
    key='/'+serial
    source=replacements.get(key)
    if isinstance(source,FileReplacement):
        exe=source.to_bytes()
    elif source is not None:
        exe=Path(source).read_bytes()
    else:
        with IsoImage(app.current_iso_path) as iso:
            exe=iso.read_entry(next(entry for entry in iso.entries if entry.path==key))
    at=referees.executable_offset(exe,referees.ORDER_TABLE-8,8)
    if exe[at:at+8]==referees.ORDER_MAGIC:
        revised=referees.configure(exe)
        if revised!=exe:
            replacements=dict(replacements)
            replacements[key]=FileReplacement(revised)
    return replacements
