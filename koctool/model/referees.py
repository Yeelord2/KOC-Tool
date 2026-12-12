"""Native referee appearances and option statuses for KOC II.

The ten-way initializer at 19FD20 writes appearance bytes 0..75 and head flags
106..107. A bounded table loop writes those exact fields and leaves all other
match-state bytes intact. Referee flag wrappers compose with arena and Pancrase
option helpers, including settings loaded from existing memory-card saves.

An added referee (2026-10-13; every site read from the executable, none tried in the game yet). The referee
is option 24 of the 31-option settings; the menus are generic over options, and five things know that there
are ten referees:
    the appearance initializer and the option-status hook: this block's table loop and its two wrappers,
        whose bounds and tables grow with the count;
    the number of choices: the main menu's Configuration reads halfword 003A5160, the settings screen
        (001B9760) byte 24 of the table at 0036D598. That table also tells the lock-mask files how many
        lines a rule set has (160), so it stays as it is and the screen's two references to it (001B98F0,
        001BA0E8) are pointed at a copy in this block that says the new count;
    the ring announcer's call of the referee (00229D80): a 10 x 4 table of sound ids (003C2E08) read
        without a bound; it becomes a bounded lookup in a table of this block, where an added referee's row
        is 0 (nothing is called);
    the response time (model.referee_parameters): the game's own routine gives a referee past the tenth
        20.0;
    the rule files, which name their referee: the parser compares the ten names one by one, so an added
        referee cannot be named by a rule file (his name is kept in this block for the tool's lists only).
The settings screens compute a referee's portrait cell and name line from the id, and referee 000A lands on
a free cell and a free line of both sheets (model.referee_art). ID 000B uses the last portrait cell
and a separate name row so the commentator keeps his own label. IDs 000C through 000F read
individual names and portraits from the extra page shared with 000B's portrait. The option-status list of the save
(161 bytes) cannot grow and need not: the hook answers for the added referee from this block, where his
status is 0 (available) or 2 (hidden), never the list's.
"""
import json,struct
from koctool.model import referee_sheet, referee_config_order
from pathlib import Path
from koctool.model.ascii_font import Code
from koctool.model.edit_text_catalogue import executable_offset

SPEC=json.loads(Path(__file__).with_name('referee_native.json').read_text())
START,END=SPEC['start'],SPEC['end']
ORIGINAL=bytes.fromhex(SPEC['original'])
DEFAULT_DESIGNS=tuple(bytes.fromhex(x) for x in SPEC['appearances'])
COUNT,SIZE=10,112
LIMIT=16        # Configuration navigation stores sixteen inverse positions
TABLE=START+0x100
FLAGS=TABLE+COUNT*SIZE
WRAPPER=START+0x80
RETURN=START+0xB0
HOOKS={0x101470:0x0C0404E0,0x101490:0x03E00008}
NAME_ADDRESSES=(0x3ADB68,*range(0x3ADB80,0x3ADC01,16))
WRITTEN=frozenset(range(76))|{106,107}
NAME_ROOM=24    # an added referee's name in the block (cp932, with its end)
MAIN_COUNT=0x3A5160
RULE_COUNTS=(9,2,2,7,2,5,16,2,3,5,5,3,8,4,27,9,12,2,2,2,2,3,2,3,10,4,2,3,2,2,0)   # the bytes at 0036D598
CALLS=(5245,6708,3366,7441,5246,6709,3367,7442,5247,6710,3368,7443,5248,6711,3369,7444,5249,6712,3370,7445,
       5251,6714,3372,7447,5252,6715,3373,7448,5253,6716,3374,7449,5254,6717,3375,7450,5255,6718,3376,7451)
CALL,CALL_END,SETTINGS=0x229D80,0x229E70,0x101A18
# What the game has where an added referee changes it: {address: bytes}.
STOCK={MAIN_COUNT:struct.pack('<H',COUNT),0x1B98F0:struct.pack('<I',0x3C050037),0x1B98F4:struct.pack('<I',0x24A5D598),
       0x1BA0E8:struct.pack('<I',0x3C050037),0x1BA0F0:struct.pack('<I',0x24A4D598),
       CALL:bytes.fromhex('3c00033c50ffbd27082e6324a000b0ff07006230a800bfff190040102d20a003a0006224070065680000656c0f0066680800666c170067681000676c1f0068681800686c070085b0000085b40f0086b0080086b4170087b0100087b41f0088b0180088b4200063240000000000000000ecff6214200084240f00001000000000a0006224000065dc080066dc100067dc180068dc000085fc080086fc100087fc180088fc200063240000000000000000f4ff6214200084248606040c000000008606040c180050801900438080801000a800bfdf21800302808010002118b003a000b0df0000628c0800e003b000bd27')}


def places(n):
 """(count table, call table, names) addresses in a block of ``n`` referees (more than the game's ten)."""
 counts=(TABLE+n*SIZE+n+8+1+3)&~3
 calls=counts+32
 return counts,calls,calls+n*16

# The match-settings menu enumerates available choices for all 31 rule categories.
# Map its referee candidates to stable IDs before the game checks availability.
ORDER_CODE = 0x1A0800
ORDER_TABLE = ORDER_CODE + 0x80
ORDER_MAGIC = b'REFORDER'

def checked_order(order, count):
 order = tuple(order)
 if sorted(order) != list(range(count)):
  raise ValueError('The match menu must contain each referee exactly once.')
 return order

def _stored_order(raw, count):
 offset = ORDER_TABLE - START
 if raw[offset-8:offset] == ORDER_MAGIC:
  return checked_order(raw[offset:offset+count], count)
 return tuple(range(count))

def match_order(exe):
 p = executable_offset(exe, START, END-START)
 raw = exe[p:p+END-START]
 return tuple(range(COUNT)) if raw == ORIGINAL else _stored_order(raw, _count(raw))

def _order_code(count):
 c = Code(ORDER_CODE)
 c.li('v0',24)
 c.branch('lookup','a0','v0',ne=True);c.nop()
 c.i(11,'v0','a1',count);c.branch('lookup','v0');c.nop()
 c.i(15,'v0','zero',(ORDER_TABLE+0x8000)>>16)
 c.r(0x21,'v0','v0','a1');c.i(36,'a1','v0',ORDER_TABLE & 65535)
 c.label('lookup')
 c.i(9,'sp','sp',-32);c.i(63,'ra','sp',24);c.i(43,'a1','sp',16)
 c.jump(0x101440,True);c.nop()
 c.i(35,'v1','sp',16);c.i(55,'ra','sp',24)
 c.ret();c.i(9,'sp','sp',32)
 return c.finish()

def block(designs,flags,names=(),order=None,portrait_entry=None,config_order=True):
 n=len(designs);flag_table=TABLE+n*SIZE
 c=Code(START)
 c.shift('a0','a0',16);c.emit(0x00042403);c.i(11,'v0','a0',n)
 c.branch('invalid','v0');c.nop()
 c.i(9,'sp','sp',-16);c.i(63,'ra','sp',0);c.i(43,'a0','sp',8)
 c.jump(0x101A08,True);c.nop();c.i(35,'a0','sp',8)
 c.shift('v1','a0',3);c.r(0x23,'v1','v1','a0');c.shift('v1','v1',4)
 c.i(15,'a1','zero',(TABLE+0x8000)>>16);c.r(0x21,'a1','a1','v1');c.i(9,'a1','a1',TABLE&65535)
 c.i(9,'v1','v0',0x2A68);c.li('a0',76)
 c.label('copy');c.i(36,'a2','a1',0);c.i(9,'a0','a0',-1);c.i(40,'a2','v1',0)
 c.i(9,'a1','a1',1);c.branch('copy','a0',ne=True);c.i(9,'v1','v1',1)
 c.i(37,'a2','a1',30);c.i(41,'a2','v1',30)
 c.i(55,'ra','sp',0);c.i(9,'sp','sp',16)
 c.label('invalid');c.ret();c.nop()
 raw=c.finish();assert len(raw)<=WRAPPER-START
 raw=raw.ljust(WRAPPER-START,b'\0')
 c=Code(WRAPPER)
 # t9 survives the verified native/arena lookup and Pancrase option helper.
 c.li('t9',-1);c.li('v1',24);c.branch('map','a0','v1',ne=True);c.nop()
 c.i(11,'v1','a1',n);c.branch('map','v1');c.nop();c.move('t9','a1')
 c.label('map');c.jump(0x101380);c.nop()
 raw+=c.finish();assert len(raw)<=RETURN-START
 raw=raw.ljust(RETURN-START,b'\0')
 c=Code(RETURN);c.i(11,'v1','t9',n);c.branch('done','v1');c.nop()
 c.i(15,'v1','zero',(flag_table+0x8000)>>16);c.r(0x21,'v1','v1','t9');c.i(36,'v1','v1',flag_table&65535)
 c.i(11,'t9','v1',3);c.branch('done','t9');c.nop();c.move('v0','v1')
 c.label('done');c.ret();c.nop()
 raw+=c.finish();assert len(raw)<=TABLE-START
 raw=raw.ljust(TABLE-START,b'\0')+b''.join(designs)+bytes(flags)
 if n==COUNT:raw+=b'KOCREF01'
 else:
  # More than the game's ten: the count, the settings screen's count table, the announcer's calls, the names.
  counts,calls,named=places(n)
  raw=(raw+b'KOCREF02'+bytes([n])).ljust(counts-START,b'\0')
  raw+=bytes(n if i==24 else v for i,v in enumerate(RULE_COUNTS))+b'\0'
  raw+=struct.pack(f'<{n*4}I',*CALLS,*(0,)*((n-COUNT)*4))
  assert len(names)==n-COUNT
  for name in names:
   data=name.encode('cp932')
   if not data or len(data)>=NAME_ROOM or b'\0' in data:raise ValueError('A referee name must be 1 to 23 bytes in the game’s text encoding.')
   raw+=data.ljust(NAME_ROOM,b'\0')
 if order is not None and checked_order(order,n)!=tuple(range(n)):
  if config_order and n<=12:
   assert START+len(raw)<=referee_config_order.START
   raw=raw.ljust(referee_config_order.START-START,b'\0')+referee_config_order.build(order)[0]
  assert START+len(raw)<=ORDER_CODE
  raw=raw.ljust(ORDER_CODE-START,b'\0')+_order_code(n)
  assert START+len(raw)<=ORDER_TABLE-len(ORDER_MAGIC)
  raw=raw.ljust(ORDER_TABLE-START-len(ORDER_MAGIC),b'\0')+ORDER_MAGIC+bytes(order)
 if n>12 and portrait_entry is None:
  raise ValueError('Additional referee slots require a dedicated artwork sheet.')
 if n>=12:
  assert START+len(raw)<=EXTRA_ART_CODE
  raw=raw.ljust(EXTRA_ART_CODE-START,b'\0')+(_expanded_art_code() if n>12 else _extra_art_code())
 if portrait_entry is not None:
  if n<12:raise ValueError('The extra portrait sheet requires a twelfth referee.')
  assert len(raw)<=referee_sheet.START-START
  raw=raw.ljust(referee_sheet.START-START,b'\0')+referee_sheet.program(portrait_entry,expanded=n>12)
 if n>12 and config_order and order is not None and tuple(order)!=tuple(range(n)):
  offset=referee_config_order.start_for(n)-START
  assert len(raw)<=offset
  raw=raw.ljust(offset,b'\0')+referee_config_order.build(order)[0]
 assert len(raw)<=END-START
 return raw.ljust(END-START,b'\0')

def _count_sites(n):
 """{address: bytes} of what an executable of ``n`` referees has outside the block."""
 if n==COUNT:return dict(STOCK)
 counts,calls,_=places(n)
 c=Code(CALL)
 # The ring announcer's call of the referee: calls[referee][announcer], 0 (nothing) for no row.
 c.i(9,'sp','sp',-16);c.i(63,'ra','sp',0)
 c.jump(SETTINGS,True);c.nop()
 c.i(32,'a0','v0',24);c.i(32,'v1','v0',25)
 c.i(11,'a1','a0',n);c.branch('none','a1');c.shift('a0','a0',2)
 c.r(0x21,'a0','a0','v1');c.shift('a0','a0',2)
 c.i(15,'a1','zero',(calls+0x8000)>>16);c.r(0x21,'a1','a1','a0')
 c.branch('done');c.i(35,'v0','a1',calls&65535)
 c.label('none');c.move('v0','zero')
 c.label('done');c.i(55,'ra','sp',0);c.ret();c.i(9,'sp','sp',16)
 routine=c.finish();assert len(routine)<=CALL_END-CALL
 high,low=struct.pack('<I',0x3C050000|((counts+0x8000)>>16)),counts&65535
 return {MAIN_COUNT:struct.pack('<H',n),0x1B98F0:high,0x1B98F4:struct.pack('<I',0x24A50000|low),
         0x1BA0E8:high,0x1BA0F0:struct.pack('<I',0x24A40000|low),CALL:routine.ljust(CALL_END-CALL,b'\0')}

# ID 11 has a portrait cell, but its default name overlaps the commentator.
# Both menu copies have a free name row at the bottom of the right column.
EXTRA_ART_CODE = 0x1A0900
MAIN_ART_CODE = EXTRA_ART_CODE + 0x30
EXTRA_NAME_ROW = 17

def _extra_art_code():
 c=Code(EXTRA_ART_CODE)
 c.li('v0',11);c.branch('draw','s0','v0',ne=True);c.nop()
 c.li('a3',18+EXTRA_NAME_ROW)
 c.label('draw');c.jump(0x1B94D4);c.nop()
 match=c.finish()
 assert len(match)<=MAIN_ART_CODE-EXTRA_ART_CODE
 c=Code(MAIN_ART_CODE)
 c.li('v0',24);c.branch('normal','s1','v0',ne=True);c.nop()
 c.li('v0',11);c.branch('normal','s2','v0',ne=True);c.nop()
 c.li('t4',EXTRA_NAME_ROW)
 c.label('normal');c.branch('right','s0',ne=True);c.shift('v0','t4',3)
 c.jump(0x12E01C);c.nop()
 c.label('right');c.jump(0x12E034);c.nop()
 return match.ljust(MAIN_ART_CODE-EXTRA_ART_CODE,b'\0')+c.finish()

EXPANDED_MAIN = EXTRA_ART_CODE + 0x50
RESTORE_TEXTURE = EXTRA_ART_CODE + 0xB0


def _expanded_art_code():
 # The match menu passes a descriptor index and a 256 x 28 cell index to its label drawer.
 c=Code(EXTRA_ART_CODE)
 c.i(10,'v0','s0',12);c.branch('extra','v0');c.li('v0',11)
 c.branch('native','s0','v0',ne=True);c.nop();c.li('a3',18+EXTRA_NAME_ROW)
 c.label('native');c.jump(0x1B94D4);c.nop()
 c.label('extra');c.move('v0','sp');c.i(9,'a3','s0',referee_sheet.NAME_FIRST_ROW-12)
 c.jump(0x1B8C70,True);c.li('a2',referee_sheet.DESCRIPTOR_INDEX)
 c.jump(0x1B94E0);c.nop()
 raw=c.finish()
 assert len(raw)<=EXPANDED_MAIN-EXTRA_ART_CODE

 # Configuration batches rows by native texture. Bind the extra page around each extra row.
 c=Code(EXPANDED_MAIN)
 c.li('v0',24);c.branch('native','s1','v0',ne=True);c.nop()
 c.i(10,'v0','s2',12);c.branch('extra','v0');c.li('v0',11)
 c.branch('native','s2','v0',ne=True);c.nop();c.li('t4',EXTRA_NAME_ROW)
 c.label('native');c.branch('right','s0',ne=True);c.shift('v0','t4',3)
 c.jump(0x12E01C);c.nop()
 c.label('extra');c.jump(0x198D28,True);c.li('a0',referee_sheet.CONFIG_SLOT)
 c.move('s0','zero');c.i(9,'t4','s2',referee_sheet.NAME_FIRST_ROW-12);c.shift('v0','t4',3)
 c.label('right');c.jump(0x12E034);c.nop()
 raw=raw.ljust(EXPANDED_MAIN-EXTRA_ART_CODE,b'\0')+c.finish()
 assert len(raw)<=RESTORE_TEXTURE-EXTRA_ART_CODE
 c=Code(RESTORE_TEXTURE)
 c.li('v0',24);c.branch('done','s1','v0',ne=True);c.nop()
 c.i(10,'v0','s2',12);c.branch('done','v0',ne=True);c.nop()
 c.i(35,'a0','sp',120);c.jump(0x198D28,True);c.i(35,'a0','a0',0)
 c.label('done');c.i(35,'a3','sp',116);c.jump(0x12E084);c.nop()
 return raw.ljust(RESTORE_TEXTURE-EXTRA_ART_CODE,b'\0')+c.finish()


def sites(n,order=None,portrait_entry=None,config_order=True,restore_config=False):
 result=_count_sites(n)
 result.update(referee_sheet.sites(portrait_entry is not None,expanded=n>12))
 result[0x1B94C0]=struct.pack('<II', (0x08000000 | EXTRA_ART_CODE>>2) if n>=12 else 0x10000004, 0x26070012)
 result[0x12E014]=struct.pack('<II', (0x08000000 | (EXPANDED_MAIN if n>12 else MAIN_ART_CODE)>>2) if n>=12 else 0x16000007, 0x000C10C0)
 result[0x12E07C]=struct.pack('<II',*(((0x08000000 | RESTORE_TEXTURE>>2),0x27DE0001) if n>12 else (0x8FA70074,0x27DE0001)))
 active=order is not None and checked_order(order,n)!=tuple(range(n))
 if (active and config_order) or restore_config:
  hooks=referee_config_order.build(order if active else tuple(range(n)))[1]
  for addr,(original,installed) in hooks.items():
   result[addr]=struct.pack('<I',installed if active and config_order else original)
 result[0x1B9924]=struct.pack('<I',0x0C000000 | ((ORDER_CODE if active else 0x101440)>>2))
 result[0x1B9948]=struct.pack('<I',0xAC430000 if active else 0xAC510000)
 return result

def _count(raw):
 if raw[FLAGS-START+COUNT:FLAGS-START+COUNT+8]==b'KOCREF01':return COUNT
 for n in range(COUNT+1,LIMIT+1):
  at=TABLE-START+n*SIZE+n
  if raw[at:at+9]==b'KOCREF02'+bytes([n]):return n
 raise ValueError('The referee initializer has a custom modification.')

def _added(raw,n):
 """The names of the referees past the game's ten, from the block."""
 at=places(n)[2]-START if n>COUNT else 0
 return tuple(raw[at+i*NAME_ROOM:at+(i+1)*NAME_ROOM].split(b'\0')[0].decode('cp932') for i in range(n-COUNT))

def _check_sites(exe,n,order=None,portrait_entry=None,config_order=True):
 for address,data in sites(n,order,portrait_entry,config_order).items():
  p=executable_offset(exe,address,len(data))
  if exe[p:p+len(data)]!=data:raise ValueError('The referee count was modified outside the referee editor.')

def values(exe):
 p=executable_offset(exe,START,END-START);raw=exe[p:p+END-START]
 if raw==ORIGINAL:
  for a,w in HOOKS.items():
   if struct.unpack_from('<I',exe,executable_offset(exe,a,4))[0]!=w:raise ValueError('The referee option lookup was modified.')
  _check_sites(exe,COUNT)
  return DEFAULT_DESIGNS,(255,)*COUNT
 n=_count(raw)
 designs=tuple(raw[TABLE-START+i*SIZE:TABLE-START+(i+1)*SIZE] for i in range(n))
 flags=tuple(raw[TABLE-START+n*SIZE:TABLE-START+n*SIZE+n])
 if any(a!=b and i not in WRITTEN for old,new in zip(DEFAULT_DESIGNS,designs) for i,(a,b) in enumerate(zip(old,new))):raise ValueError('Unsupported referee appearance fields were modified.')
 if any(v not in (0,1,2,255) for v in flags[:COUNT]) or any(v not in (0,2) for v in flags[COUNT:]):raise ValueError('The referee initializer has a custom modification.')
 order=_stored_order(raw,n)
 portrait_entry=referee_sheet.read(raw,START)
 offset=referee_config_order.start_for(n)-START
 config_order=raw[offset:offset+8]==referee_config_order.MAGIC
 try:same=raw==block(designs,flags,_added(raw,n),order,portrait_entry,config_order)
 except (ValueError,UnicodeError):same=False
 if not same:raise ValueError('The referee initializer has a custom modification.')
 for a,w in ((0x101470,0x0C000000|WRAPPER>>2),(0x101490,0x08000000|RETURN>>2)):
  if struct.unpack_from('<I',exe,executable_offset(exe,a,4))[0]!=w:raise ValueError('The referee option hook was modified.')
 _check_sites(exe,n,order,portrait_entry,config_order)
 return designs,flags

def portrait_sheet(exe):
 p=executable_offset(exe,START,END-START)
 raw=exe[p:p+END-START]
 return None if raw==ORIGINAL else referee_sheet.read(raw,START)

def configure(exe,designs=None,flags=None,names=None,order=None,portrait_entry=None):
 """``names``: the names of the referees past the game's ten (kept as they are when None)."""
 old_designs,old_flags=values(exe);designs=tuple(designs if designs is not None else old_designs);flags=tuple(flags if flags is not None else old_flags)
 n=len(designs)
 if not COUNT<=n<=LIMIT:raise ValueError(f'This game can have {COUNT} to {LIMIT} referees.')
 if n>=12 and portrait_entry is None:portrait_entry=portrait_sheet(exe)
 if order is None:
  previous=match_order(exe)
  order=tuple(i for i in previous if i<n)+tuple(range(len(previous),n))
 order=checked_order(order,n)
 added=tuple(names if names is not None else added_names(exe))
 if len(flags)!=n or len(added)!=n-COUNT or any(len(d)!=SIZE for d in designs):raise ValueError('Invalid referee data.')
 # An added referee has no status of the game's own to fall back on (255): available instead.
 flags=flags[:COUNT]+tuple(0 if v==255 else v for v in flags[COUNT:])
 if any(v not in (0,1,2,255) for v in flags[:COUNT]) or any(v not in (0,2) for v in flags[COUNT:]):raise ValueError('Invalid referee data.')
 for before,after in zip(DEFAULT_DESIGNS,designs):
  if any(a!=b and i not in WRITTEN for i,(a,b) in enumerate(zip(before,after))):raise ValueError('A referee design changed an unsupported appearance field.')
 out=bytearray(exe);native=designs==DEFAULT_DESIGNS and flags==(255,)*COUNT and order==tuple(range(n))
 p=executable_offset(exe,START,END-START);out[p:p+END-START]=ORIGINAL if native else block(designs,flags,added,order,portrait_entry)
 for a,w in HOOKS.items():
  target=w if native else (0x0C000000|WRAPPER>>2) if a==0x101470 else (0x08000000|RETURN>>2)
  struct.pack_into('<I',out,executable_offset(exe,a,4),target)
 old_config_at=executable_offset(exe,referee_config_order.start_for(len(old_designs)),8)
 old_config=exe[old_config_at:old_config_at+8]==referee_config_order.MAGIC
 if not old_config and order!=tuple(range(n)):
  for addr,(original,_) in referee_config_order.build(order)[1].items():
   at=executable_offset(exe,addr,4)
   if struct.unpack_from('<I',exe,at)[0]!=original:
    raise ValueError(f'Cannot install referee ordering: Configuration already has a change at {addr:08X}.')
 for address,data in sites(n,order,portrait_entry,restore_config=old_config).items():
  p=executable_offset(exe,address,len(data));out[p:p+len(data)]=data
 return bytes(out)

def added_names(exe):
 """The names of the referees past the game's ten."""
 p=executable_offset(exe,START,END-START);raw=exe[p:p+END-START]
 if raw==ORIGINAL:return ()
 n=_count(raw)
 return _added(raw,n)

def names(exe):
 result=[]
 for a in NAME_ADDRESSES:
  p=executable_offset(exe,a,1);result.append(exe[p:exe.index(b'\0',p)].decode('cp932'))
 return (*result,*added_names(exe))

def native_flags(exe):
 result=[0]*161;registers={0:0,2:2,3:1,4:3}
 for a in range(0x101254,0x1012C0,4):
  w=struct.unpack_from('<I',exe,executable_offset(exe,a,4))[0]
  if w>>26==40 and w>>21&31==29:result[w&65535]=registers[w>>16&31]
 from koctool.model.restore_pancrase import selected
 if 'pancrase_referee' in selected(exe):result[145]=0
 # (a referee past the game's ten has no status of the game's own: available)
 return tuple(result[137:147])+(0,)*len(added_names(exe))

def availability(exe):return tuple(n if v==255 else v for n,v in zip(native_flags(exe),values(exe)[1]))

def set_pancrase_rules(data,name):
 """Change just the referee value in the five retained 30-option rule sets."""
 lines=data.splitlines(keepends=True)
 # splitlines handles CRLF without interpreting CP932 trail bytes as whitespace.
 if len(lines)!=150:raise ValueError('The Pancrase Survival rules have an unrecognized layout.')
 out=list(lines)
 for index in range(24,150,30):
  value,separator,rest=lines[index].partition(b'\t')
  if not separator:raise ValueError('A Survival referee rule is not recognized.')
  out[index]=name.encode('cp932')+separator+rest
 return b''.join(out)


def for_profile(profile):
 if profile=="SLPM_656.02":
  import sys
  return sys.modules[__name__]
 from koctool.model.legacy_referees import Backend
 return Backend(profile)
