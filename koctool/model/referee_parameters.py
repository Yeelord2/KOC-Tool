"""Referee-selected participant response timing at EE 1E9F18.

This is the delay used by the participant response state machine (state +CE,
1EA018–1EA168), not a verified count interval or movement multiplier. Preserve
that distinction in the editor. Values are native timing units, not seconds.

The game's routine knows its ten referees and gives any id past them 20.0 (the value preset at 1E9F3C), so
a referee added to the ten (model.referees) has that until it is changed; the extended table holds all supported values.
"""
import json,struct,math
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
SPEC=json.loads(Path(__file__).with_name('referee_parameters_native.json').read_text())
START,END=SPEC['start'],SPEC['end'];TABLE=0x1E9FA0
DEFAULTS=tuple(SPEC['defaults']);ORIGINAL=bytes.fromhex(SPEC['original'])
from koctool.model.referees import LIMIT
COUNT=len(DEFAULTS)
ADDED=20.0      # what the game's own routine gives a referee past its ten
def table_for(n):
    # The earlier ten/eleven-value blocks keep their original encoding.
    return min(TABLE, END - 8 - 4*n)

def block(values):
    n=len(values);table=table_for(n)
    c=Code(START);c.i(11,'v0','v1',n);c.branch('done','v0');c.shift('v0','v1',2)
    c.i(15,'v1','zero',(table+0x8000)>>16);c.r(0x21,'v1','v1','v0')
    c.emit((49<<26)|(3<<21)|(20<<16)|(table&65535))
    c.label('done');c.jump(END);c.i(36,'v0','s1',0xce)
    data=c.finish();assert len(data)<=table-START
    data=data.ljust(table-START,b'\0')+struct.pack(f'<{n}f',*values)+b'KOCRPAR1'
    assert len(data)<=END-START
    return data.ljust(END-START,b'\0')
def validate(values):
    if not COUNT<=len(values)<=LIMIT or any(not math.isfinite(v) or not 0<=v<=600 for v in values):raise ValueError('Response delay must be between 0 and 600 native timing units.')
def read(exe):
    p=executable_offset(exe,START,END-START);data=exe[p:p+END-START]
    if data==ORIGINAL:return DEFAULTS
    for n in range(COUNT,LIMIT+1):
        values=struct.unpack_from(f'<{n}f',data,table_for(n)-START)
        try:validate(values)
        except ValueError:continue
        if data==block(values):return values
    raise ValueError('The referee response timing routine has an unrecognized modification.')

def configure(exe,values):
    read(exe);validate(values);values=tuple(values)
    # The game's own routine while it would give the same values (its ten, and 20.0 for one added).
    native=values[:COUNT]==DEFAULTS and all(v==ADDED for v in values[COUNT:])
    data=ORIGINAL if native else block(values)
    out=bytearray(exe);p=executable_offset(exe,START,len(data));out[p:p+len(data)]=data
    return bytes(out)
