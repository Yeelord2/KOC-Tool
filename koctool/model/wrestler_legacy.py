"""Red/Green wrestler sections. Red EE 0x182EE8 maps saved moves to menus."""
import struct
from dataclasses import dataclass
from koctool.model.wrestler_details import Field,text,PROFILE_NAMES
from koctool.model.editor_labels import LEGACY_PARAMETERS, LEGACY_SKILLS, english_skill_options
from koctool.model.wrestler_records import STRIDES
from koctool.model.wrestler_appearance import LEGACY_ENTRANCE_EXTRA_LABELS


def load_options(s):
    green=s.assets.profile=='SLPM_652.06';delta=int(green)
    data=s.assets.text.read(12+delta);indices=s.assets.text.read(13+delta)
    s.strings=[text(data,16+p) for (p,) in struct.iter_unpack('<I',indices[16:])]
    from koctool.model.legacy_sound_additions import voice_layout
    _,voice_start,voice_count=voice_layout(s.assets.executable,s.assets.profile)
    starts={'nationality':(779,40) if green else (622,38),'fight_style':(819 if green else 660,26),
            'reversal_probability':(819 if green else 660,26),'reversal_moves':(819 if green else 660,46),
            'favourite_colour':(1644 if green else 1416,23),'voice1':(voice_start,voice_count)}
    for key,(start,count) in starts.items():s._options[key]=tuple(enumerate(s.strings[start:start+count]))
    s._options['voice2']=s._options['voice1']
    s._options['popularity']=tuple((i,s.strings[(1667 if green else 1439)+i]) for i in range(3))
    from koctool.model.wrestler_legacy_menu import LegacyMenu
    s.legacy_menu=LegacyMenu(s)
    s._options.update(s.legacy_menu.options)
    s._options['critical']=tuple(enumerate(s.strings[(1281 if green else 1122):(1288 if green else 1129)]))
    # These selectors use a permutation of the saved skill codes, not row IDs.
    special=s.executable(0x325088 if green else 0x302948,31)
    composite=s.executable(0x3250C8 if green else 0x302988,73)
    s._options['special']=tuple(zip(special,s.strings[(865 if green else 706):(896 if green else 737)]))
    s._options['composite']=tuple(zip(composite,s.strings[(896 if green else 737):(969 if green else 810)]))
    d=s.assets.text.read(9+delta)
    s.move_catalog=[(text(d,p,52),*struct.unpack_from('<3h',d,p+52),d[p+59],d[p+60]) for p in range(16,len(d),64)]
    d=s.assets.text.read(10+delta)
    s.move_kind_names=[text(d,p,28) for p in range(16,len(d),36)]
    s.move_category_dependencies=[struct.unpack_from('<h',d,p+28)[0] for p in range(16,len(d),36)]
    s.move_kinds=[struct.unpack_from('<3h',d,p+30) for p in range(16,len(d),36)]
    d=s.assets.text.read(11+delta)
    s.move_rows=[(text(d,p,28),struct.unpack_from('<7h',d,p+30)) for p in range(16,len(d),44)]
    s.move_buttons=[struct.unpack_from('<h',d,p+28)[0] for p in range(16,len(d),44)]
    d=s.assets.text.read(19 if green else 17)
    s.logic_groups=[(text(d,p,68),struct.unpack_from('<4h',d,p+68)) for p in range(16,len(d),76)]
    d=s.assets.text.read(20 if green else 18)
    s.logic_rows=[(text(d,p,68),struct.unpack_from('<6h',d,p+68)) for p in range(16,len(d),80)]


def banks(s,row,indices):
    counts=struct.unpack_from('<15H',s.assets.text.read(row.appearance.file+1))
    bank = row.gameplay_bank
    if bank is None and indices == (7,8) and getattr(s.assets, 'use_attire_moveset', False):
        bank = row.appearance.data[0x50]
    if bank is not None and indices in ((7,8), (9,10), (11,12)):
        if bank not in (0, 1):
            raise ValueError('The attire selects an invalid gameplay bank.')
        indices = (indices[bank],)
        if row.appearance.roster >= counts[indices[0]]:
            raise ValueError(f'Attire {row.appearance.costume} is missing its selected gameplay record.')
    starts=[];p=0
    for count,stride in zip(counts,STRIDES):starts.append(p);p+=count*stride
    return tuple(starts[i]+row.appearance.roster*STRIDES[i] for i in indices if row.appearance.roster<counts[i])


def move_positions():
    result={}
    def add(slot,pos,count):
        for i in range(count):result[slot+i]=pos+i*2
    for slot,pos in ((280,0x10),(0,0x18),(4,0x20),(8,0x28),(60,0x30),(12,0x38),(16,0x40),
        (20,0x48),(24,0x50),(28,0x58),(32,0x60),(40,0x68),(36,0x70),(44,0x78),(48,0x80),
        (52,0x88),(56,0x90),(64,0x98),(68,0xA4),(72,0xB0),(76,0xBC),(80,0xC8),(84,0xD4),
        (88,0x104),(92,0x110),(96,0x11C),(100,0xE0),(104,0xF8),(108,0x128)):add(slot,pos,4)
    add(284,0,6);add(290,0xC,1);add(275,0x14C,2);add(277,0x150,3)
    for slot,pos in ((253,0x320),(256,0x326),(259,0x32C),(262,0x332)):add(slot,pos,3)
    for slot,pos in ((122,0x1D0),(129,0x1A0),(136,0x1B0),(143,0x1C0),(150,0x1E0),
        (157,0x1F0),(211,0x200),(218,0x210),(246,0x220),(232,0x230),(239,0x240),
        (164,0x290),(171,0x260),(178,0x270),(185,0x280),(192,0x2A0),(199,0x2B0),(225,0x2C0)):add(slot,pos,7)
    add(265,0x2F0,4);add(270,0x300,4);add(269,0x2FA,1);add(274,0x30A,1)
    return result


@dataclass(frozen=True)
class GlassesField(Field):
    """Red EE 0x151930: frame colour 78 is the native 'None' sentinel."""
    defaults:bytes=b''

    def read(self,data):
        return int(data[self.locations[0]+1]!=78)

    def write(self,data,value,restore=False):
        if value not in (0,1):raise ValueError('Choose an available sunglasses setting.')
        for p in self.locations:
            data[p:p+3]=self.defaults if value else bytes((0,78,0))


@dataclass(frozen=True)
class ClutchField(Field):
    def read(self,data):
        p=self.locations[0];return data[p]|(data[p+24]<<8)
    def write(self,data,value,restore=False):
        if not restore and value not in dict(self.options):raise ValueError('Choose an available clutch.')
        for p in self.locations:data[p]=value&255;data[p+24]=value>>8

def clutch_offset(slot):
    return (0x158 if slot<117 else 0x164)+(0,1,2,4,5)[(slot-112)%5]

@dataclass(frozen=True)
class TransitionField(Field):
    index:int=0

    def write(self,data,value,restore=False):
        if not restore and value not in dict(self.options):raise ValueError('Choose an available clutch transition.')
        for p in self.locations:
            data[p]=value
            data[p-6]=255 if value==255 else data[p-self.index-0x1E6+value]


def move_fields(s,row,locations,data=None):
    data=s.assets.text.read(row.appearance.file) if data is None else data;positions=move_positions();result=[]
    for i,(name,meta) in enumerate(s.move_rows):
        if i in range(206,211):continue # Derived transition, exposed separately below.
        kind,selector,subgroup,dependency,_,animation,limit=meta
        if kind<0:continue
        native_kind=s.move_kinds[kind][selector]
        if subgroup==112:
            if dependency==-1:subgroup=0
            elif dependency==-2:subgroup=22
            elif 112<=dependency<122:
                p=locations[0]+clutch_offset(dependency)
                subgroup=data[p]
        options=[]
        for label,k,g,ident,level,variant in s.move_catalog:
            if k!=native_kind or g!=subgroup or level>limit:continue
            value=((ident&255)|(variant<<8)) if 112<=i<122 else abs(ident)&255
            options.append((value,label))
        options=tuple(dict(options).items())
        group=f'{kind+1:02} · {name}'
        if meta[2]==112:
            if 112<=dependency<122:
                parent=s.move_rows[dependency][1];p=locations[0]+clutch_offset(dependency)
                code=data[p]|(data[p+24]<<8);parent_kind=s.move_kinds[parent[0]][parent[1]]
                clutch=next((label for label,k,g,ident,level,variant in s.move_catalog
                             if k==parent_kind and g==parent[2] and ((ident&255)|(variant<<8))==code),name)
                group=f'{kind+1:02} · {clutch}'
            else:
                group=f'{kind+1:02} · {s.move_kind_names[kind]}'
        if 112<=i<122:
            p=clutch_offset(i)
            result.append(ClutchField(f'move.{i}','MOVES',f'{name} · {i+1}',tuple(b+p for b in locations),options=options,maximum=65535,group=group))
        elif i in positions:
            result.append(Field(f'move.{i}','MOVES',f'{name} · {i+1}',tuple(b+positions[i] for b in locations),options=options,group=group))
            # Red 15D498/15D4F8: voice occupies bits 9..10 of the saved word.
            result.append(Field(f'move_modifier.{i}','MOVES','Voice',tuple(b+positions[i]+1 for b in locations),
                                bit=1,width=2,options=((0,'None'),(1,'Voice 1'),(2,'Voice 2')),maximum=2,group=group))
            if i<280:
                # Red 15D16C/15FE14: five independent skill flags at bits 11..15.
                result.append(Field(f'move_skill.{i}','MOVES','Skill',tuple(b+positions[i]+1 for b in locations),
                                    bit=3,width=5,maximum=31,group=group))
    # Red 0x183E98: store the selected front/back clutch ID AND its bank index.
    # Index 3 is a reserved auxiliary slot; the five menu rows are 206..210.
    for slot,i in enumerate((0,1,2,4,5)):
        options=[(255,'None')]
        if 1<=data[locations[0]+0x158+i]<=16:options.append((i,'Front Clutch'))
        if data[locations[0]+0x164+i]<28:options.append((12+i,'Back Clutch'))
        result.append(TransitionField(f'clutch_transition.{i}','MOVES',s.move_rows[206+slot][0],tuple(b+0x33E+i for b in locations),
                            options=tuple(options),group='Clutch Transitions',index=i))
    return result

def update_move_dependencies(s,row,output,values,old):
    changed={int(k.split('.')[1]) for k,v in values.items() if k.startswith('move.') and str(v)!=str(old[k])}
    if not changed:return
    locations=banks(s,row,(7,8))
    if changed.intersection(range(112,122)):
        available=move_fields(s,row,locations,output)
        for f in available:
            if not f.key.startswith('move.'):continue
            slot=int(f.key.split('.')[1]);dependency=s.move_rows[slot][1][3]
            if dependency in changed and f.options and f.read(output) not in dict(f.options):
                f.write(output,f.options[0][0])
        for b in locations:
            for i in (0,1,2,4,5):
                front,back=output[b+0x158+i],output[b+0x164+i]
                output[b+0x188+i]=int(front in (17,18));output[b+0x194+i]=int(back==28)
                target=output[b+0x33E+i]
                if target==i and 1<=front<=16:output[b+0x338+i]=front
                elif target==i+12 and back<28:output[b+0x338+i]=back
                else:output[b+0x338+i]=output[b+0x33E+i]=255
    # Native packer mirrors the first backdrop/German-suplex clutch's moves.
    if changed.intersection(range(117,122)) or changed.intersection(range(164,206)):
        for b in locations:
            for ident,dest in ((20,0x2D0),(21,0x2E0)):
                i=next((i for i in range(6) if output[b+0x164+i]==ident),None)
                if i is not None:output[b+dest:b+dest+16]=output[b+0x260+i*16:b+0x270+i*16]


def fields(s,row):
    fields=s.legacy_fields(row)
    fields=[Field(**{**f.__dict__,'options':s._options.get(f.key.removeprefix('profile.'),s._options['critical'] if f.key=='skill.1' else f.options)}) for f in fields]
    from dataclasses import replace
    if row.gameplay_bank is None and getattr(s.assets, 'use_attire_moveset', False):
        bank = row.appearance.data[0x50]
        if bank >= len(row.profile_offsets):
            raise ValueError('The attire has no matching voice bank.')
        fields = [replace(f, locations=(f.locations[bank],)) if f.key in ('profile.voice1', 'profile.voice2')
                  else f for f in fields]
    fields=[replace(f,label=s.strings[21].strip(),options=((0,s.strings[15].strip()),(1,s.strings[14].strip()))) if f.key=='profile.flip_name'
            else replace(f,label=s.strings[16],options=tuple(enumerate(s.strings[17:21]))) if f.key=='profile.separator' else f for f in fields]
    for i,f in enumerate(fields):
        if not f.key.startswith('skill.'):continue
        n=int(f.key.split('.')[1]);options=()
        if n in (2,3,6,7,8,9,10,11):options=s._options['strength']
        elif n in (4,5):options=s._options['breathing']
        elif n==12:options=s._options['climbing']
        f=Field(**{**f.__dict__,'label':LEGACY_SKILLS[n],
                    'options':english_skill_options(f.options)})
        fields[i]=f
        if n==0:fields[i]=Field(**{**f.__dict__,'maximum':4})
        elif n==13:fields[i]=Field(**{**f.__dict__,'maximum':20})
        elif options:fields[i]=Field(**{**f.__dict__,'options':english_skill_options(options),'maximum':2})
    for key,label,pos in (('tag','Tagging',0x5A),('cut','Breakup',0x3E)):
        fields.append(Field('skill.'+key,'SKILL',label,tuple(p+pos for p in row.profile_offsets),
                            options=english_skill_options(s._options['speed']),maximum=2))
    # Parameter columns have one reserved byte each (Red drawing +0x485A08/+0x485A14).
    for side,names in enumerate(LEGACY_PARAMETERS):
        for i,name in enumerate(names):fields.append(Field(f'parameter.{side}.{i}','PARAMETER',name,
            tuple(p+side*12+i for p in banks(s,row,(9,10))),minimum=1,maximum=10,group=('OFFENCE','DEFENCE')[side]))
    for i in range(4):
        fields.append(Field(f'skill.extra.{i}','SKILL',f'Setting {i+1}' if i<3 else 'Special Skills',
            tuple(p+0x5C+i for p in row.profile_offsets),options=s._options['special' if i<3 else 'composite'],maximum=255))
    fields.extend(move_fields(s,row,banks(s,row,(7,8))))
    from koctool.model.wrestler_logic import legacy_fields
    fields.extend(legacy_fields(s,row,banks(s,row,(11,12))))
    # Menu defaults at catalogue +2C/+2D are colour-order indices;
    # +2E is the saved opacity. Red apply: 0x150CFC..0x150D58.
    from koctool.model.edit_palettes import LEGACY
    glasses=s.assets.category(5);p=glasses[1]['offset']+44
    defaults=s.assets.text.data[p:p+3];order=LEGACY[s.assets.profile]['order']
    defaults=bytes((s.assets.executable[order+defaults[0]],s.assets.executable[order+defaults[1]],defaults[2]))
    fields.append(GlassesField('glasses.MATCH','MATCH','Sunglasses',(row.appearance.offset+0x41,),
        options=tuple((i,r['name']) for i,r in enumerate(glasses)),maximum=1,defaults=defaults))
    for cat,pos in ((18,0x1E),(19,0x48),(20,0x4A),(21,0x4C),(22,0x4E)):
        label=LEGACY_ENTRANCE_EXTRA_LABELS[cat]
        # EE 0x153DCC copies the menu index for the combined belt/accessory
        # selector. Many rows share a belt source but have different accessories.
        options=tuple((i if cat==18 else r['source']&65535,r['name']) for i,r in enumerate(s.assets.category(cat)))
        fields.append(Field(f'entrance.{cat}','ENTRANCE',label,(row.appearance.offset+pos,),width=16,options=options,maximum=65535))
    return fields
