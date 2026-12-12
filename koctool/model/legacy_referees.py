"""Red/Green referee render records and Configuration availability.

The 152-byte records are copied directly by 100498 / 1004C0. The editor maps
only appearance fields to the normal wrestler layout, preserving every other
byte. A compact equivalent copy provides space for a pre-count option helper,
chained after (and independent of) the arena override helper.

What the games do with a referee (read from the executables, 2026-10-13; EE addresses Green / Red).
A scene has six model slots of 152-byte render records (Green 0027E0A8): the wrestlers in 0-3, the ring
announcer in 4 (three records follow the referees', chosen by settings + 38), the referee in 5. The record
setup (00100370 / 00100348) is the one place that reads the referee setting (settings + 37). The scene
loader (001DBC48 / 001CD6C8) loads the extras with the wrestlers: Red both (types 4 and 5 in the participant
table), Green only slot 4, into which a match first copies the referee's record over the announcer's
(001DBCC0). It then hides every extra (visibility 0: 001DC2E8 / 001CDBD8) and takes it out of the participant
table again. The entrance scene (0022D318 / 0021C3E0) places, animates and shows the announcer through its
script helpers (0022EA10(4, 1) / 0021DC18); nothing does so for the referee: the match (001DA030 / 001CBAF8)
has no call for his slot, and its state is four wrestlers. So the referee's model is loaded with every match
and never drawn; the setting changes nothing else.
"""
import json,struct
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.legacy_arena_availability import address
SPECS=json.loads(Path(__file__).with_name('legacy_referee_native.json').read_text())
# normal appearance offset, renderer offset, field size. The renderer lists the parts as chest, waist, feet,
# knees, elbows, hands (its colour bytes at +28 follow the same order): a referee's trousers are waist 172 with
# knees 118 at +10 / +12 (the garment's own link, 新日レフリーズボン), and bare hands (0) at +18 / +1A.
FIELDS=((0,0,2),(0,8,2),(0x44,2,2),(3,4,1),(4,5,1),(5,6,1),
 (6,10,2),(16,12,2),(22,14,2),(18,16,2),(20,18,2),(8,20,2),(10,22,2),(12,24,2),(14,26,2),
 (0x22,0x28,2),(0x24,0x2a,2),(0x2e,0x2c,2),(0x34,0x2e,2),(0x30,0x30,2),(0x32,0x32,2),
 (0x26,0x34,2),(0x28,0x36,2),(0x2a,0x38,2),(0x2c,0x3a,2),(0x40,0x7b,1),(0x20,0x7c,1),(0x21,0x7d,1))
WRITTEN=frozenset(i for a,b,n in FIELDS for i in range(a,a+n))

def appearance(raw):
 out=bytearray(84);out[0x42]=78
 for a,b,n in FIELDS:out[a:a+n]=raw[b:b+n]
 return bytes(out)

class Backend:
 def __init__(self,profile):
  self.profile=profile;self.s=SPECS[profile];self.COUNT=self.s['count'];self.SIZE=84;self.WRITTEN=WRITTEN
  self.original=bytes.fromhex(self.s['designs']);self.DEFAULT_DESIGNS=tuple(appearance(self.original[i*152:(i+1)*152]) for i in range(self.COUNT))
 def names(self,exe):
  from koctool.model.edit_catalog import category
  heads={r['source']:r['name'] for r in category(self.profile,0)}
  return tuple(heads[struct.unpack_from('<H',self.original,i*152)[0]] for i in range(self.COUNT))
 def native_flags(self,exe):
  # 1 retains the game's mode restrictions; Green's first seven choices also
  # require the Red/combined-disc state. It is an option status, not unlock ID.
  return tuple(1 if i==2 or (self.profile=='SLPM_652.06' and i<7) else 0 for i in range(self.COUNT))
 def block(self,flags):
  s=self.s;start=s['start'];helper=start+96;table=start+192
  c=Code(start);address(c,'v0',s['rule']);c.i(32,'v1','v0',0)
  c.shift('v0','v1',2);c.r(0x21,'v0','v0','v1');c.shift('v0','v0',2);c.r(0x23,'v0','v0','v1');c.shift('v0','v0',3)
  address(c,'a0',s['base']);c.r(0x21,'v0','v0','a0');address(c,'a0',s['model']+0x2f8);c.li('a1',38)
  c.label('copy');c.i(35,'v1','v0',0);c.i(43,'v1','a0',0);c.i(9,'a1','a1',-1);c.i(9,'v0','v0',4);c.branch('copy','a1',ne=True);c.i(9,'a0','a0',4)
  c.jump(s['done']);c.nop();raw=c.finish();assert len(raw)<=96
  # Keep v0/v1 intact: the count pass has already loaded their high addresses.
  c=Code(helper);address(c,'a1',s['flags']+25*13);address(c,'a2',table);c.li('a3',self.COUNT)
  c.label('flags');c.i(36,'t0','a2',0);c.li('t1',255);c.branch('next','t0','t1');c.nop()
  c.i(14,'t0','t0',2);c.i(11,'t0','t0',1);c.i(14,'t0','t0',1);c.i(40,'t0','a1',0)
  c.label('next');c.i(9,'a2','a2',1);c.i(9,'a3','a3',-1);c.branch('flags','a3',ne=True);c.i(9,'a1','a1',1)
  for w in struct.unpack('<2I',bytes.fromhex(s['hook_original'])):c.emit(w)
  c.jump(s['hook']+8);c.nop();body=c.finish();assert len(body)<=96
  return (raw.ljust(96,b'\0')+body.ljust(96,b'\0')+bytes(flags)+b'KOCREFL1').ljust(264,b'\0')
 def values(self,exe):
  s=self.s;p=s['start']-0xff000;body=exe[p:p+264];hook=exe[s['hook']-0xff000:s['hook']-0xff000+8]
  if body==bytes.fromhex(s['original']) and hook==bytes.fromhex(s['hook_original']):flags=(255,)*self.COUNT
  else:
   flags=tuple(body[192:192+self.COUNT])
   if any(v not in (0,2,255) for v in flags) or body!=self.block(flags) or hook!=struct.pack('<2I',0x08000000|((s['start']+96)>>2),0):raise ValueError('The referee option helper has an unrecognized modification.')
  p=s['base']-0xff000;designs=tuple(appearance(exe[p+i*152:p+(i+1)*152]) for i in range(self.COUNT))
  return designs,flags
 def configure(self,exe,designs=None,flags=None):
  old,previous=self.values(exe);designs=tuple(old if designs is None else designs);flags=tuple(previous if flags is None else flags)
  if len(designs)!=self.COUNT or any(len(d)!=84 for d in designs) or len(flags)!=self.COUNT or any(v not in (0,2,255) for v in flags):raise ValueError('Invalid referee settings.')
  out=bytearray(exe);s=self.s
  for i,(before,after) in enumerate(zip(old,designs)):
   if any(x!=y and j not in WRITTEN for j,(x,y) in enumerate(zip(before,after))):raise ValueError('An unsupported referee field changed.')
   for a,b,n in FIELDS:
    if before[a:a+n]!=after[a:a+n]:p=s['base']-0xff000+i*152+b;out[p:p+n]=after[a:a+n]
  active=any(v!=255 for v in flags);p=s['start']-0xff000;out[p:p+264]=self.block(flags) if active else bytes.fromhex(s['original'])
  p=s['hook']-0xff000;out[p:p+8]=struct.pack('<2I',0x08000000|((s['start']+96)>>2),0) if active else bytes.fromhex(s['hook_original'])
  return bytes(out)
