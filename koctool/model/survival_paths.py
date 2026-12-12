"""Survival path visibility, preserving native unlock tests and Tag exclusions."""
import json,struct
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

START,END=0x1C2F6C,0x1C3058
TABLE=END-16
NATIVE=bytes.fromhex(json.loads(Path(__file__).with_name('survival_path_native.json').read_text())['original'])
DEFAULTS=(0,0,0,0,0,2,1,1)
# Course 6 (Pancrase) has no native unlock: its native gate hides it in every
# mode, so "Game unlock" would be identical to Hidden. Offer only real states.
PANCRASE=6

def allowed(path):
 """Availability values the selector can express for a menu path (1..8)."""
 if type(path) is not int or path not in range(1,9):raise ValueError('Choose a Survival path.')
 return (0,2) if path==PANCRASE else (0,1,2)

def code(values,legacy=False):
 c=Code(START)
 c.i(35,'v0','gp',-0x5728)
 # The outer loop re-enters at START+4 with the match-state pointer in v0.
 c.i(32,'v1','v0',1);c.li('a0',3);c.branch('flags','v1','a0',ne=True);c.move('s2','zero')
 c.i(9,'v0','s3',-6);c.i(11,'v0','v0',2);c.branch(END,'v0',ne=True);c.move('s2','v0')
 c.label('flags');c.i(15,'v0','zero',(TABLE+0x8000)>>16);c.r(0x21,'v0','v0','s3');c.i(36,'v0','v0',(TABLE-1)&65535)
 if legacy:c.i(11,'v1','v0',3);c.branch('native','v1')
 else:c.i(12,'v1','v0',1);c.branch('native','v1',ne=True)
 c.nop()
 c.branch(END);c.shift('s2','v0',1,right=True)
 c.label('native');c.i(14,'v0','s3',6);c.r(10,'s2','fp','v0')
 c.i(11,'v0','s3',7);c.branch(END,'v0',ne=True);c.nop()
 c.i(35,'a0','gp',-0x5708);c.i(32,'v0','a0',0x844);c.branch(END,'v0');c.nop()
 # The two native special-path scans differ only by the string address.
 c.i(9,'s5','s3',-7);c.shift('s5','s5',4);c.i(15,'v0','zero',0x3B);c.r(0x21,'s5','s5','v0');c.i(9,'s5','s5',-0x1BA0)
 c.li('s4',1);c.li('s1',64);c.i(9,'s0','s7',0x55AD)
 c.label('loop');c.r(0x21,'a0','a0','s1');c.i(9,'s1','s1',64);c.i(9,'a0','a0',0x804)
 c.jump(0x30C884,True);c.move('a1','s5')
 c.branch('next','v0',ne=True);c.i(35,'a0','gp',-0x5708)
 c.i(32,'v0','s0',0);c.i(14,'v0','v0',2);c.r(11,'s2','s4','v0')
 c.label('next');c.r(0x21,'v0','s1','a0');c.i(32,'v1','v0',0x804)
 c.branch('loop','v1',ne=True);c.i(9,'s0','s0',1)
 c.branch(END);c.i(15,'s5','zero',0x3B)
 raw=c.finish()
 if START+len(raw)>TABLE:raise ValueError('Survival path helper exceeds its reserved routine.')
 return raw.ljust(TABLE-START,b'\0')+bytes(values)+b'KOCSRP01'

def overrides(exe):
 p=executable_offset(exe,START,END-START);raw=exe[p:p+END-START]
 if raw==NATIVE:return (255,)*8
 old=bytearray(NATIVE);struct.pack_into('<I',old,0x1C2F94-START,0)
 if raw==old:return (255,)*5+(0,255,255)
 if raw[-8:]!=b'KOCSRP01':raise ValueError('The Survival path selector has an unrecognized modification.')
 values=tuple(raw[TABLE-START:TABLE-START+8])
 if any(v not in (0,1,2,255) for v in values) or raw not in (code(values),code(values,legacy=True)):raise ValueError('The Survival path selector was modified outside this editor.')
 return values

def flags(exe):
 # A stored Pancrase "game unlock" (1) from older projects behaves as Hidden.
 return tuple(2 if path==PANCRASE and v==1 else default if v==255 else v
              for path,(v,default) in enumerate(zip(overrides(exe),DEFAULTS),1))

def configure(exe,changes):
 values=list(overrides(exe))
 for path,value in changes.items():
  if type(path) is not int or path not in range(1,9) or value not in (None,0,1,2):raise ValueError('Choose Available, Unlockable or Hidden.')
  # Pancrase "game unlock" is the native hidden state; store no override.
  if path==PANCRASE and value==1:value=None
  values[path-1]=255 if value is None or value==DEFAULTS[path-1] else value
 p=executable_offset(exe,START,END-START);out=bytearray(exe)
 if all(v==255 for v in values):raw=NATIVE
 elif values==[255]*5+[0,255,255]:
  raw=bytearray(NATIVE);struct.pack_into('<I',raw,0x1C2F94-START,0)
 else:raw=code(values)
 out[p:p+END-START]=raw
 return bytes(out)
