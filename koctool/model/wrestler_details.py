"""Native fields outside the appearance block; edits preserve unrelated bits.

II: unpack 0x1149C0, profile apply 0x154A48, skills 0x15EE10,
attributes 0x161080 (EE addresses). Legacy profile apply: Red 0x158220.
"""
import struct
from dataclasses import dataclass

from koctool.model.editor_labels import OFFENCE, DEFENCE, SKILLS, LEGACY_SKILLS, II_SKILL_OPTIONS
from koctool.model.wrestler_appearance import ENTRANCE_EXTRA_LABELS
# Only fields used by the edit screen; runtime +0xA2 is not an editable skill.
SKILL_BITS=((128,3),(131,4),(135,2),(137,2),(139,2),(141,2),(143,2),(145,2),
            (147,2),(149,2),(151,2),(153,2),(155,2),(157,2),(184,8),None,(160,8),(168,8),(176,8))
PROFILE_BITS={'nationality':(3,6),'build':(9,3),'fight_style':(46,5),
              'reversal_probability':(51,5),'reversal_moves':(56,6),'voice1':(62,16),'voice2':(78,16),
              'favourite_colour':(94,8),'popularity':(102,2)}
PROFILE_NAMES={'weight_class':'Weight class','nationality':'Nationality','build':'Build','fight_style':'Fighting style',
               'reversal_probability':'Reversal type (probability)','reversal_moves':'Reversal type (moves)',
               'voice1':'Voice 1','voice2':'Voice 2','favourite_colour':'Favourite colour','popularity':'Popularity'}
ENTRANCE={cat:(ENTRANCE_EXTRA_LABELS[cat],pos,width,sound) for cat,pos,width,sound in (
    (19,0x68,8,False),(20,0x69,8,False),(21,0x60,16,True),
    (22,0x62,16,True),(23,0x64,16,True),(24,0x66,16,True))}

def text(data,p=0,size=None):
    return data[p:p+size if size else None].split(b'\0',1)[0].decode('cp932').strip()

def clutch_group(category,ordinal,clutch):
    """II EE 0x163580: ordinal is the row within a clutch, not its button ID."""
    if category>=11:return 84 if 9<=clutch<=11 else clutch+75
    if clutch==1:return 74 if ordinal==4 else 54
    if 17<=clutch<=20:return 70
    if 21<=clutch<=26:return 71
    return clutch+53-(8 if clutch>=27 else 0)

@dataclass(frozen=True)
class Field:
    key:str
    section:str
    label:str
    locations:tuple
    bit:int=0
    width:int=8
    options:tuple=()
    minimum:int=0
    maximum:int=255
    group:str=''

    def read(self,data):
        p=self.locations[0];size=(self.bit+self.width+7)//8
        return (int.from_bytes(data[p:p+size],'little')>>self.bit)&((1<<self.width)-1)

    def write(self,data,value,restore=False):
        if not restore and not self.minimum<=value<=self.maximum:raise ValueError(f'{self.label} must be between {self.minimum} and {self.maximum}.')
        if not restore and self.options and value not in dict(self.options):raise ValueError(f'Choose an available {self.label.lower()}.')
        for p in self.locations:
            size=(self.bit+self.width+7)//8;old=int.from_bytes(data[p:p+size],'little');mask=((1<<self.width)-1)<<self.bit
            data[p:p+size]=((old&~mask)|(value<<self.bit)).to_bytes(size,'little')

@dataclass(frozen=True)
class SkillPreset(Field):
    triples:tuple=()

    def read(self,data):
        # EE 0x15EC78 compares the three IDs without regard to slot order.
        p=self.locations[0];current=sorted(data[p:p+3])
        return next((i for i,t in enumerate(self.triples) if sorted(t)==current),-1)

    def write(self,data,value,restore=False):
        # Custom is a description of the three separate selections.
        if value==-1:return
        if not 0<=value<len(self.triples):raise ValueError('Choose an available special-skill preset.')
        for p in self.locations:data[p:p+3]=bytes(self.triples[value])

class WrestlerDetails:
    def __init__(self,records):
        self.records=records;self.assets=records.assets;self.modern=records.modern
        self._options={};self.move_rows=[];self.logic_rows=[];self._field_cache={}
        if self.modern:
            strings=self.assets.text.read(1442);indices=self.assets.text.read(1443)
            self.strings=[text(strings,p) for (p,) in struct.iter_unpack('<I',indices)]
            for key,start,count in (('weight_class',60,4),('nationality',135,40),('build',64,5),
                 ('fight_style',69,26),('reversal_probability',69,26),('reversal_moves',69,40),('favourite_colour',109,23)):
                self._options[key]=tuple(enumerate(self.strings[start:start+count]))
            self._options['popularity']=tuple((2-i,s) for i,s in enumerate(self.strings[132:135]))
            # 0x1542F8 converts display order to the stored class/style IDs.
            class_ids=struct.unpack('<4I',self.executable(0x3AA090,16))
            style_ids=struct.unpack('<40I',self.executable(0x3AA0A0,160))
            self._options['weight_class']=tuple(zip(class_ids,self.strings[60:64]))
            for key,n in (('fight_style',26),('reversal_probability',26),('reversal_moves',40)):
                self._options[key]=tuple(zip(style_ids[:n],self.strings[69:69+n]))
            voices=self.assets.text.read(1454)
            self._options['voice1']=self._options['voice2']=tuple((struct.unpack_from('<H',voices,p+44)[0],text(voices,p,44)) for p in range(0,len(voices),48))
            menu=self.assets.text.read(1451)
            self.move_rows=[(text(menu,p,28),*struct.unpack_from('<4H',menu,p+28)) for p in range(0,len(menu),36)]
            data=self.assets.text.read(2009);count,total,strings_size=struct.unpack_from('<3I',data)
            start=16+count*8;pool=len(data)-strings_size;self.move_options=[]
            self._move_gates={}         # id(a group's options) -> {move: its Move Edit gate} (move_availability)
            for group in range(count):
                _,n,first=struct.unpack_from('<HHI',data,16+group*8)
                options=tuple((struct.unpack_from('<H',data,start+(first+i)*12+4)[0],
                    text(data,pool+struct.unpack_from('<I',data,start+(first+i)*12)[0])) for i in range(n))
                self.move_options.append(options)
                self._move_gates[id(options)]={value:data[start+(first+i)*12+11] for i,(value,_) in enumerate(options)}
            logic=self.assets.text.read(1452)
            self.logic_rows=[(text(logic,p,32),struct.unpack_from('<8H',logic,p+32)) for p in range(0,len(logic),48)]
            self._options['mode_skill']=((0,'None'),)+tuple((i+1,self.strings[175+i*5]) for i in range(10))
            self._options['match_skill']=((0,'None'),)+tuple((i+1,self.strings[225+i*5]) for i in range(35))
            self.skill_presets=tuple(struct.iter_unpack('<3H',self.executable(0x3AA358,150)))
        else:
            from koctool.model.wrestler_legacy import load_options
            load_options(self)
        from koctool.model.wrestler_points import WrestlerPoints
        self.points=WrestlerPoints(self.executable) if self.modern else None

    def move_gates(self,options):
        """{move: the gate the game's Move Edit gives it in this list} for a move field's options (KOC II), else {}:
        0 / 1 offered, 2 hidden, else offered once that unlock is earned (model.move_availability)."""
        return getattr(self,'_move_gates',{}).get(id(options),{})

    def executable(self,address,size):
        data=self.assets.executable;start=struct.unpack_from('<I',data,32)[0];stride,count=struct.unpack_from('<HH',data,46)
        for i in range(count):
            _,kind,flags,va,pos,n=struct.unpack_from('<6I',data,start+i*stride)
            if kind==1 and flags&2 and va<=address and address+size<=va+n:return data[pos+address-va:pos+address-va+size]
        raise ValueError('The native wrestler table is outside the executable.')

    def fields(self,row):
        fields=self._field_cache.pop(row.key,None)
        if fields is None:fields=tuple(self._fields(row))
        self._field_cache[row.key]=fields
        while len(self._field_cache)>32:self._field_cache.pop(next(iter(self._field_cache)))
        return fields

    def _fields(self,row):
        if not self.modern:
            from koctool.model.wrestler_legacy import fields
            return fields(self,row)
        base=row.name_offset;fields=[]
        fields.append(Field('profile.weight_class','PROFILE','Weight class',(row.descriptor+15,),options=self._options['weight_class'],maximum=3))
        fields.append(Field('profile.flip_name','PROFILE','Name order',(base+0x7A,),bit=2,width=1,options=((0,'Normal'),(1,'Flipped')),maximum=1))
        fields.append(Field('profile.separator','PROFILE','Space separator',(base+0x7A,),width=2,
            options=((0,'Space'),(1,'None'),(2,'・'),(3,'＝')),maximum=3))
        for key,(bit,width) in PROFILE_BITS.items():
            fields.append(Field('profile.'+key,'PROFILE',PROFILE_NAMES[key],(base+0x7A,),bit,width,self._options[key],maximum=(1<<width)-1))
        from koctool.model import crowd_chants
        if 'crowd_chants' not in self._options:
            self._options['crowd_chants'] = crowd_chants.choices(self.records)
        fields.append(Field('crowd.chant','PROFILE','Crowd chant',(base+crowd_chants.OFFSET,),
                            options=self._options['crowd_chants'],maximum=crowd_chants.COUNT-1))
        for i,item in enumerate(SKILL_BITS):
            if item is None:continue
            bit,width=item;options=II_SKILL_OPTIONS.get(i,())
            if i==14:options=self._options['mode_skill']
            elif i>=16:options=self._options['match_skill']
            fields.append(Field(f'skill.{i}','SKILL',SKILLS[i],(base+0x7A,),bit,width,options,maximum=5 if i==0 else 6 if i==1 else (1<<width)-1))
        fields.insert(next(i for i,f in enumerate(fields) if f.key=='skill.16'),
            SkillPreset('skill.preset','SKILL',SKILLS[15],(base+0x8E,),
                options=((-1,'Free Selection'),)+tuple((i,self.strings[400+i*4]) for i in range(25)),
                triples=self.skill_presets))
        for side,names in enumerate((OFFENCE,DEFENCE)):
            for i,name in enumerate(names):fields.append(Field(f'parameter.{side}.{i}','PARAMETER',name,(base+0x92+side*11+i,),maximum=10,minimum=1,group=('OFFENCE','DEFENCE')[side]))
        for cat,(label,pos,width,subtract) in ENTRANCE.items():
            options=tuple((((r['source']-1)&65535) if subtract else r['source'],r['name']) for r in self.assets.category(cat))
            fields.append(Field(f'entrance.{cat}','ENTRANCE',label,(row.appearance.offset+pos,),width=width,options=options,maximum=(1<<width)-1))
        for section,pos in (('MATCH',0x10),('ENTRANCE',0x5A)):
            options=tuple((r['source'],r['name']) for r in self.assets.category(5 if section=='MATCH' else 18))
            fields.append(Field(f'glasses.{section}',''+section,'Sunglasses',(row.appearance.offset+pos,),options=options,maximum=1))
            fields.append(Field(f'glasses_alpha.{section}',section,'Lens opacity',(row.appearance.offset+pos+1,),options=tuple((i,f'{v*100//128}%') for i,v in enumerate(self.executable(0x3A83A8,10))),maximum=9))
        data=self.records.data(row)
        ordinals={};parents=[r for r in self.move_rows if r[3]==4]
        for i,(name,slot,button,cat,group) in enumerate(self.move_rows):
            ordinal=ordinals.get(cat,0);ordinals[cat]=ordinal+1;heading=name
            if 5<=cat<=16:
                # EE 0x163580 selects the move family from the corresponding clutch.
                parent_row=parents[cat-5];parent=parent_row[1]
                clutch=data[base+0x116+parent]|(((data[base+0x233+parent//2]>>(4*(parent%2)))&3)<<8)
                group=clutch_group(cat,ordinal,clutch)
                if not 0<=group<len(self.move_options):group=self.move_rows[i][4]
                clutch_name=dict(self.move_options[parent_row[4]]).get(clutch,str(clutch))
                heading=f'{parent_row[0]} {(cat-5)%6+1} · {clutch_name}'
            # The game stores the low byte and high nibble in separate arrays.
            fields.append(Field(f'move.{i}','MOVES',f'{name} · {i+1}',(base+0x116+i,),options=self.move_options[group],maximum=1023,group=heading))
            fields.append(Field(f'move_modifier.{i}','MOVES',f'Move modifier · {i+1}',(base+0x233+i//2,),bit=4*(i%2)+2,width=2,
                options=((0,'None'),(1,'Voice 1'),(2,'Voice 2')),maximum=2,group=heading))
        for i in range(5):fields.append(Field(f'finisher.{i}','MOVES',('Finishing Move','Signature Move 1','Signature Move 2','Signature Move 3','Signature Move 4')[i],(base+0x2C3+i*2,),width=16,maximum=285,
            options=((0,'None'),)+tuple((j+1,f'{name} · {j+1}') for j,(name,*_) in enumerate(self.move_rows)),group='Finishing / Signature Moves'))
        from koctool.model.wrestler_logic import modern_fields
        fields.extend(modern_fields(self,row))
        return fields

    def legacy_fields(self,row):
        positions={'weight_class':0x48,'nationality':0x35,'build':0x47,'fight_style':0x49,'reversal_probability':0x4A,
                   'reversal_moves':0x4B,'voice1':0x40,'voice2':0x42,'favourite_colour':0x44,'popularity':0x45}
        fields=[Field('profile.'+key,'PROFILE',PROFILE_NAMES[key],tuple(p+pos for p in row.profile_offsets),
                    width=16 if key.startswith('voice') else 8,maximum=65535 if key.startswith('voice') else 255) for key,pos in positions.items()]
        fields.extend((Field('profile.flip_name','PROFILE','Name order',(row.name_offset+0x70,),width=16,options=((0,'Normal'),(1,'Flipped')),maximum=1),
                       Field('profile.separator','PROFILE','Space separator',(row.name_offset+0x72,),width=16,options=((0,'Space'),(1,'None'),(2,'・'),(3,'＝')),maximum=3)))
        for i,pos in enumerate((0x4C,0x4D,0x4E,0x51,0x4F,0x52,0x50,0x53,0x54,0x55,0x56,0x57,0x58,0x59)):
            fields.append(Field(f'skill.{i}','SKILL',LEGACY_SKILLS[i],tuple(p+pos for p in row.profile_offsets),maximum=5 if i==0 else 6 if i==1 else 3))
        return fields

    def read(self,row):
        data=self.records.data(row)
        cache=getattr(self,'_read_cache',{})
        previous=cache.get(row.key)
        if previous is not None and previous[0] is data:return dict(previous[1])
        values={f.key:f.read(data) for f in self.fields(row)}
        if self.modern:
            for i in range(len(self.move_rows)):
                values[f'move.{i}']|=((data[row.name_offset+0x233+i//2]>>(4*(i%2)))&3)<<8
        if len(cache)>=8:cache.pop(next(iter(cache)))
        cache[row.key]=(data,values);self._read_cache=cache
        return dict(values)

    def apply(self,row,output,values,restore=False):
        old=self.read(row);fields={f.key:f for f in self.fields(row)}
        for key,value in values.items():
            if key not in fields:raise ValueError('Unknown wrestler field: '+key)
            if str(value)==str(old[key]):continue
            f=fields[key]
            try:value=int(value)
            except ValueError as exc:raise ValueError(f'{f.label} must be a whole number.') from exc
            if self.modern and key.startswith('move.'):
                if not restore and value not in dict(f.options):raise ValueError('Choose a move available for this slot.')
                i=int(key.split('.')[1]);output[f.locations[0]]=value&255
                p=row.name_offset+0x233+i//2;shift=4*(i%2)
                # Only the two ID bits belong here; the nibble's other bits are voice.
                output[p]=(output[p]&~(3<<shift))|(((value>>8)&3)<<shift)
            else:f.write(output,value,restore)
        if not restore:
            from koctool.model.wrestler_logic import validate
            validate(output,fields,values,old)
            if self.modern:
                if any(k.startswith(('skill.','parameter.')) and str(v)!=str(old[k]) for k,v in values.items()):
                    self.points.validate({k:f.read(output) for k,f in fields.items() if k.startswith(('skill.','parameter.'))},old)
                self._reset_clutch_moves(row,output,values,old)
            else:
                from koctool.model.wrestler_legacy import update_move_dependencies
                self.legacy_menu.validate(values,old)
                update_move_dependencies(self,row,output,values,old)

    def _reset_clutch_moves(self,row,output,values,old):
        # EE 0x164A00 clears all seven move words when a clutch is replaced.
        parents=[i for i,r in enumerate(self.move_rows) if r[3]==4]
        categories={5+parents.index(int(k.split('.')[1])) for k,v in values.items()
            if k.startswith('move.') and int(k.split('.')[1]) in parents and int(v)!=old[k]}
        cleared={i for i,r in enumerate(self.move_rows) if r[3] in categories}
        for i in cleared:
            output[row.name_offset+0x116+i]=0
            p=row.name_offset+0x233+i//2
            output[p]&=~(15<<(4*(i%2)))
        # The native packer derives these references from the cleared flags.
        for i in range(5):
            p=row.name_offset+0x2C3+i*2
            if struct.unpack_from('<H',output,p)[0]-1 in cleared:struct.pack_into('<H',output,p,0)
