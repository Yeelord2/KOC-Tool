"""Verified KOC II rule-style data and per-title preset links.

Native regions are compacted in place. Archive file 1448 stays the source of
Title Match values and lock flags; this module only changes the dispatch links.
The option helper chains through the existing arena/referee/Pancrase helpers.
"""
import json,struct
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset
NATIVE=json.loads(Path(__file__).with_suffix('.json').read_text())
REGIONS=NATIVE['regions']
TITLE_TABLE=0x12A3C0
STYLE_TABLE=0x12B380
LOCK_TABLE=0x12AE68
OPTION_TABLE=0x12A3F4
VENUE_OPTIONS=((0,1),(2,3,4),(5,),(6,),(7,),(8,),(9,),(10,),(11,))
OPTION_HELPER=0x1013B8

def raw(exe,a,n):
 p=executable_offset(exe,a,n);return exe[p:p+n]
def put(out,a,data):
 p=executable_offset(out,a,len(data));out[p:p+len(data)]=data

def region(name,code,data=()):
 s=REGIONS[name];out=bytearray(len(bytes.fromhex(s['original'])));b=code.finish()
 if len(b)>len(out):raise ValueError('Match rules helper exceeds its verified space.')
 out[:len(b)]=b
 for a,b in data:
  if a<s['start']+len(code.finish()) or a+len(b)>s['start']+len(out):raise ValueError('Match rules data overlaps its instructions.')
  out[a-s['start']:a-s['start']+len(b)]=b
 return bytes(out)

def option_values(options,arena):
 flags=bytearray([255]*161);flags[:9]=bytes(options)
 for value,slots in zip(arena[:9],VENUE_OPTIONS):
  for i in slots:flags[109+i]=value
 flags[73:100]=bytes(arena[9:]);return bytes(flags)

def title_block(links,options=None,arena=None):
 c=Code(REGIONS['title']['start']);c.li('s2',0);c.i(11,'v0','s0',6);c.branch('done','v0');c.i(11,'v0','a0',7)
 c.branch('done','v0');c.shift('v0','s0',3);c.r(0x23,'v0','v0','s0');c.r(0x21,'v0','v0','a0')
 c.i(15,'v1','zero',0x13);c.r(0x21,'v1','v1','v0');c.i(36,'s2','v1',TITLE_TABLE&65535)
 c.label('done');c.jump(0x12A4B8);c.move('s1','zero')
 return region('title',c,((TITLE_TABLE,bytes(links)+b'KOCMRL02'),(OPTION_TABLE,option_values(options if options is not None else [255]*9,arena if arena is not None else [255]*36)+b'KOCOPTS2')))

def style_block(values,title_rounds):
 c=Code(REGIONS['styles']['start']);c.i(35,'v1','a0',12);c.i(32,'t0','v1',0);c.i(11,'v0','t0',9)
 c.branch('done','v0');c.shift('v0','t0',5);c.shift('t1','t0',1);c.r(0x23,'v0','v0','t1')
 c.i(15,'t1','zero',0x13);c.i(9,'t1','t1',STYLE_TABLE&65535);c.r(0x21,'t1','t1','v0');c.li('t2',30);c.li('t3',255)
 c.label('loop');c.i(36,'v0','t1',0);c.branch('next','v0','t3');c.nop();c.i(40,'v0','v1',0)
 c.label('next');c.i(9,'t1','t1',1);c.i(9,'v1','v1',1);c.i(9,'t2','t2',-1);c.branch('loop','t2',ne=True);c.nop()
 c.li('v0',2);c.branch('done','t0','v0',ne=True);c.nop();c.jump(0x11A988,True);c.li('a0',1)
 c.li('v1',4);c.branch('done','v0','v1',ne=True);c.nop();c.i(35,'a0','gp',-0x5e7c);c.i(35,'v1','a0',12)
 c.li('v0',title_rounds);c.i(40,'v0','v1',6)
 c.label('done');c.jump(0x12B4F8);c.i(35,'a0','gp',-0x5e7c)
 return region('styles',c,((STYLE_TABLE,bytes(values)+bytes([title_rounds])+b'KOCMRS01'),))

def lock_block(masks):
 c=Code(REGIONS['locks']['start']);c.i(35,'v0','gp',-0x5e7c);c.i(35,'v0','v0',12);c.i(36,'v1','v0',0)
 c.i(11,'v0','v1',9);c.branch('none','v0');c.i(11,'v0','a0',30);c.branch('none','v0');c.shift('v1','v1',2)
 c.i(15,'v0','zero',0x13);c.r(0x21,'v0','v0','v1');c.i(35,'v0','v0',LOCK_TABLE&65535)
 c.r(6,'v0','a0','v0');c.ret();c.i(12,'v0','v0',1)
 c.label('none');c.ret();c.li('v0',0)
 return region('locks',c,((LOCK_TABLE,struct.pack('<9I',*masks)+b'KOCMRK01'),))

def option_block(flags):
 # Same signed 16-bit table lookup as 101380; the original stack copy was redundant.
 c=Code(REGIONS['options']['start'])
 for reg in ('a0','a1'):
  c.shift(reg,reg,16);c.emit(({'a0':4,'a1':5}[reg]<<16)|({'a0':4,'a1':5}[reg]<<11)|(16<<6)|3)
 c.shift('v0','a0',1);c.i(15,'v1','zero',0x3a);c.r(0x21,'v1','v1','v0');c.i(37,'v0','v1',0x50f0)
 c.r(0x21,'v0','v0','a1');c.shift('v0','v0',16);c.ret();c.emit(0x00021403)
 prefix=c.finish();assert len(prefix)<=OPTION_HELPER-c.address
 h=Code(OPTION_HELPER);h.i(36,'v0','s1',0);h.i(9,'v1','gp',-0x1012);h.r(0x23,'v1','s1','v1');h.i(11,'a0','v1',161)
 h.branch('done','a0');h.nop();h.i(15,'a0','zero',0x13);h.r(0x21,'a0','a0','v1');h.i(36,'v1','a0',OPTION_TABLE&65535)
 h.i(11,'a0','v1',4);h.branch('done','a0');h.nop();h.move('v0','v1')
 h.label('done');h.jump(0x101484);h.i(55,'s0','sp',0)
 b=prefix.ljust(OPTION_HELPER-c.address,b'\0')+h.finish()
 return (b+b'KOCMRO02').ljust(len(bytes.fromhex(REGIONS['options']['original'])),b'\0')

def defaults():
 return {'links':tuple(NATIVE['title_links']),'styles':bytes(v for row in NATIVE['styles'] for v in row)+bytes([255]*30),
  'locks':tuple(NATIVE['locks'])+(0,),'options':bytes([255]*9),'arena':bytes([255]*36),'title_rounds':2}

def read(exe):
 values=defaults();title_old=bytes.fromhex(REGIONS['title']['original'])
 title=raw(exe,REGIONS['title']['start'],len(title_old))
 if title!=title_old:
  values['links']=tuple(raw(exe,TITLE_TABLE,42));flags=raw(exe,OPTION_TABLE,161)
  values['options']=flags[:9];values['arena']=bytes(flags[109+slots[0]] for slots in VENUE_OPTIONS)+flags[73:100]
  if title!=title_block(values['links'],values['options'],values['arena']):raise ValueError('The title rule routine has an unrecognized modification.')
 for name in ('styles','locks'):
  spec=REGIONS[name];old=bytes.fromhex(spec['original']);data=raw(exe,spec['start'],len(old))
  if data==old:continue
  if name=='styles':
   values['styles']=raw(exe,STYLE_TABLE,270);values['title_rounds']=raw(exe,STYLE_TABLE+270,1)[0];expected=style_block(values['styles'],values['title_rounds'])
  else:values['locks']=struct.unpack('<9I',raw(exe,LOCK_TABLE,36));expected=lock_block(values['locks'])
  if data!=expected:raise ValueError(f'The {name} rule routine has an unrecognized modification.')
 old=bytes.fromhex(REGIONS['options']['original']);data=raw(exe,REGIONS['options']['start'],len(old))
 stock_hook=struct.pack('<I',0x02228821)+bytes.fromhex(REGIONS['option_hook']['original'])
 if data==old:
  if raw(exe,0x101478,12)!=stock_hook:raise ValueError('Rule option hook is not recognized.')
  if values['options']!=bytes([255]*9) or values['arena']!=bytes([255]*36):raise ValueError('Rule option override hook is missing.')
 elif data==option_block(values['options']):
  if title==title_old:raise ValueError('Rule option table is missing.')
  if raw(exe,0x101478,12)!=struct.pack('<3I',0x02228821,0x08000000|(OPTION_HELPER>>2),0):raise ValueError('Rule option hook is not recognized.')
 else:
  # Recognize the existing arena extension before migrating its stored flags.
  from koctool.model.arena_availability import legacy_overrides
  values['arena']=legacy_overrides(exe)
 validate(values);return values

def validate(v):
 from koctool.model.survival_rules import ADDRESSES
 if len(v['links'])!=42 or any(n not in range(256) for n in v['links']):raise ValueError('Choose an existing Title Match preset.')
 if len(v['styles'])!=270 or any(n!=255 and (i%30==0 or n not in range(len(ADDRESSES[i%30]))) for i,n in enumerate(v['styles'])):raise ValueError('Choose a supported style default.')
 if len(v['locks'])!=9 or any(n<0 or n>>30 for n in v['locks']):raise ValueError('Rule masks use the first 30 bits.')
 if len(v['options'])!=9 or any(n not in (0,1,2,3,255) for n in v['options']):raise ValueError('Invalid rule availability.')
 if len(v['arena'])!=36 or any(n not in (0,1,2,3,255) for n in v['arena']):raise ValueError('Invalid arena availability.')
 if v['title_rounds'] not in range(16):raise ValueError('Invalid Title Match round count.')

def configure(exe,values):
 read(exe);validate(values);native=defaults();out=bytearray(exe)
 blocks={'title':title_block(values['links'],values['options'],values['arena']),'styles':style_block(values['styles'],values['title_rounds']),
  'locks':lock_block(values['locks']),'options':option_block(values['options'])}
 fields={'title':('links','options','arena'),'styles':('styles','title_rounds'),'locks':('locks',),'options':('options','arena')}
 for name,block in blocks.items():
  active=any(values[k]!=native[k] for k in fields[name]);put(out,REGIONS[name]['start'],block if active else bytes.fromhex(REGIONS[name]['original']))
  if name=='options':
   put(out,0x101478,struct.pack('<I',0x02228821));put(out,0x10147c,struct.pack('<2I',0x08000000|(OPTION_HELPER>>2),0) if active else bytes.fromhex(REGIONS['option_hook']['original']))
 result=bytes(out);read(result);return result
