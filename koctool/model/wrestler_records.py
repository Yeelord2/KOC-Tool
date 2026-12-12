"""Lossless edits to native wrestler databases, with explicit field boundaries.

II unpacker: /SLPM_656.02 EE 0x1149C0, profile bits at 0x114B70.
Legacy database partitioner: Red EE 0x178CB0 / 0x178FE0.
Never rebuild a wrestler from just the fields exposed by the editor.
"""
import copy
import struct
from koctool.model.legacy_scenarios import LABELS as SCENARIO_LABELS
from dataclasses import dataclass, replace

from koctool.model.edit_presets import Appearance, SPECS, II_FIELDS, OLD_FIELDS, read_records, read_samples, short, string, wrestler_name
from koctool.model.edit_text import game_name as fullwidth_name
from koctool.model.edit_palettes import LEGACY

MODERN = 'SLPM_656.02'
# Menu entry points 0x1CD190 (lpMatchmaker) and 0x1BBF28 (lpSurvival)
# call the loaders for 2019 and 2020 respectively. The older copies have
# matching bytes but no roster installer path in the retail executable audit.
II_BANKS={2000:('Default appearances',2001),
          2003:('Stored copy · Match Maker (no roster use found)',2004),
          2005:('Stored copy · Survival Road (no roster use found)',2018),
          2006:('Sample wrestlers',2001),
          2017:('Stored copy · Regular roster (no roster use found)',2001),
          2019:('Match Maker',2021),2020:('Survival Road',2018)}
STRIDES = (116,158,158,84,84,84,84,838,838,24,24,1692,1692,4,4)
PROFILE_LABELS = dict(first='Name (first field)', last='Name (second field)', nickname='Nickname',
    nickname2='Alternate nickname', finisher='Finisher name', stable='Promotion / affiliation',
    height='Height (cm)', weight='Weight (kg)', year='Birth year', month='Birth month', day='Birth day',
    template='Template menu name')
# Packed profile fields, relative to record +0x7A. Other bits stay untouched.
II_BITS = dict(height=(12,8),weight=(20,9),year=(29,8),month=(37,4),day=(41,5))


def put_bits(data, offset, bit, width, value):
    size=(bit+width+7)//8
    old=int.from_bytes(data[offset:offset+size],'little')
    mask=((1<<width)-1)<<bit
    data[offset:offset+size]=((old&~mask)|(value<<bit)).to_bytes(size,'little')


def encoded_name(value, size, *, fullwidth=True):
    if fullwidth:value=fullwidth_name(value)
    if any(c in value for c in '\0\r\n\t'):
        raise ValueError('Names must be a single line without control characters.')
    try:raw=value.encode('cp932')
    except UnicodeEncodeError as exc:
        raise ValueError('The name contains a character unavailable in Shift-JIS.') from exc
    if len(raw)>=size:
        raise ValueError(f'The name uses {len(raw)} bytes; this field allows {size-1}.')
    return raw.ljust(size,b'\0')


@dataclass(frozen=True)
class Wrestler:
    appearance: Appearance
    descriptor: int | None
    name_offset: int
    profile_offsets: tuple
    stable: int
    section: str
    gameplay_bank: int | None = None

    @property
    def key(self):return self.appearance.file,self.appearance.offset

    @property
    def wrestler_key(self):return self.appearance.file,self.appearance.roster


class WrestlerRecords:
    def __init__(self, assets):
        self.assets=assets;self.text=assets.text;self.modern=assets.profile==MODERN
        from koctool.model.ascii_font import installed
        self.halfwidth_names=installed(assets.executable,assets.profile)
        self.stable_file=2001 if self.modern else 7 if assets.profile=='SLPM_651.76' else 8
        data=self.text.read(self.stable_file)
        stride,capacity=(40,37) if self.modern else (48,40)
        if len(data)<16 or (len(data)-16)%stride:
            raise ValueError('Invalid promotion-name table.')
        self.stables=[string(data[p:p+capacity]) for p in range(16,len(data),stride)]
        self.bank_stables={}
        if self.modern:
            for number in {names for _,names in II_BANKS.values()}:
                data=self.text.read(number)
                if len(data)<16 or (len(data)-16)%40:raise ValueError('Invalid mode promotion table.')
                self.bank_stables[number]=[string(data[p:p+37]) for p in range(16,len(data),40)]
        self.scenario_stables=self.stables
        if not self.modern:
            data=self.text.read(31 if assets.profile=='SLPM_651.76' else 37)
            if len(data)<16 or (len(data)-16)%48:
                raise ValueError('Invalid scenario promotion-name table.')
            self.scenario_stables=[string(data[p:p+40]) for p in range(16,len(data),48)]
        self.rows=[]
        from koctool.model.wrestler_legacy_samples import sample_ids
        legacy_samples=sample_ids(assets.profile) if not self.modern else ()
        # Mode-specific records stay separate even when their original bytes match.
        numbers=tuple(II_BANKS) if self.modern else SPECS[assets.profile]
        for number in numbers:
            data=self.text.read(number)
            header=None if self.modern else self.text.read(number+1)
            appearances=list(read_records(assets.profile,number,data,header))
            samples={}
            if self.modern and number==2006:
                samples={r.roster:r for r in read_samples(data,self.text.read(1453))}
            for a in appearances:
                if self.modern:
                    count,total=struct.unpack_from('<2I',data)
                    if not 0<=a.roster<count:raise ValueError('Wrestler descriptor is outside the database.')
                    descriptor=16+a.roster*64
                    p=a.offset-0xA8
                    if number==2006 and a.roster in samples:
                        sample=samples[a.roster]
                        a=replace(a,sample_name=sample.sample_name,menu_index=sample.menu_index,group=sample.group)
                    section=a.group if number==2006 else II_BANKS[number][0]
                    self.rows.append(Wrestler(a,descriptor,p,(p,),data[descriptor+11],section))
                else:
                    counts=struct.unpack_from('<15H',header)
                    offsets=[];pos=counts[0]*116
                    for c in counts[1:3]:
                        if a.roster<c:offsets.append(pos+a.roster*158)
                        pos+=c*158
                    if not offsets:continue
                    section=('Sample wrestlers' if (number,a.roster) in legacy_samples else
                             'Default appearances' if number==numbers[0] else SCENARIO_LABELS[assets.profile][number])
                    bank = None
                    selection = getattr(assets, 'import_gameplay', None)
                    if selection and selection[:2] == (number, a.roster):
                        # Match loader: Red 180994 / Green 1853A0, selected costume +0x50.
                        bank = a.data[0x50] if selection[2] is None else selection[2]
                        if bank not in (0, 1) or bank >= len(offsets):
                            raise ValueError(f'Attire {a.costume} has an unavailable KOC1 gameplay bank ({bank}).')
                        offsets = [offsets[bank]]
                    self.rows.append(Wrestler(a,None,a.roster*116,tuple(offsets),data[offsets[0]+0x34],section,bank))
        self.by_key={r.key:r for r in self.rows}
        self.match_maker_memberships={}
        if self.modern:
            from koctool.model.wrestler_match_maker import read_scenarios, membership_index
            self.match_maker_memberships=membership_index(read_scenarios(self.text.read(2010)))
        if self.modern:
            from koctool.model.wrestler_links import link_records
            self.links,self.visible_rows=link_records(self.rows)
        else:
            from koctool.model.wrestler_links import link_legacy_records
            self.links,self.visible_rows=link_legacy_records(self.rows,assets.profile)
            sample_order={identity:i for i,identity in enumerate(legacy_samples)}
            self.visible_rows=sorted(self.visible_rows,key=lambda r:(
                0 if r.section=='Default appearances' else 1 if r.section=='Sample wrestlers' else 2,
                sample_order.get(r.wrestler_key,r.appearance.file*1000+r.appearance.roster),r.appearance.costume))
        self._record_data={n:self.text.read(n) for n in numbers}
        from koctool.model.wrestler_mode_data import ModeData
        self.mode_data=ModeData(self)

    def stable_names(self,row):
        if self.modern and getattr(self,'bank_stables',None):
            return self.bank_stables[II_BANKS[row.appearance.file][1]]
        if not self.modern and row.appearance.file!=SPECS[self.assets.profile][0]:
            return self.scenario_stables
        return self.stables

    def navigation_groups(self,row):
        """Browse actual mode memberships without rewriting base affiliations.

        Scenarios share file2019's appearance records. The unconfirmed stored
        copy in file2003 retains its own raw affiliations and independent edits.
        """
        if self.modern and row.appearance.file==2019:
            memberships=getattr(self,'match_maker_memberships',{}).get(row.appearance.roster,())
            if memberships:
                return tuple((f'Match Maker · Scenario {scenario+1}',
                              self._navigation_index(row,scenario)[1][row.appearance.roster].stable)
                             for scenario,_ in memberships)
            return (('Match Maker · Other stored wrestlers',row.stable),)
        return ((row.section,-1 if row.section.startswith('Sample') else row.stable),)

    def _navigation_index(self,row,scenario=None):
        """Share Stable Editor's native order/ID interpretation, cached by bytes."""
        from koctool.model.stable_records import StableRecords,StableBank
        if not hasattr(self,'_order_store'):
            self._order_store=StableRecords(self.text);self._order_cache={}
        file=row.appearance.file
        if self.modern:names=II_BANKS[file][1]
        elif file==SPECS[self.assets.profile][0]:names=self.stable_file
        else:names=31 if self.assets.profile=='SLPM_651.76' else 37
        bank=StableBank(2010 if scenario is not None else file,names,'',scenario)
        inputs=(self.text.read(bank.file),self.text.read(names),
                self.text.read(file) if scenario is not None else self.text.read(file+1) if not self.modern else None)
        cached=self._order_cache.get(bank.key)
        if cached is None or any(a is not b for a,b in zip(inputs,cached[0])):
            stables={s.id:s for s in self._order_store.stables(bank)}
            members={m.id:m for m in self._order_store.members(bank)}
            cached=self._order_cache[bank.key]=(inputs,stables,members)
        return cached[1:]

    def navigation_stable_order(self,row,stable):
        if stable<0:return (stable,stable)
        stables,_=self._navigation_index(row)
        return (stables[stable].order,stable)

    def navigation_member_order(self,row,group):
        scenario=int(group[0].rsplit(' ',1)[1])-1 if group[0].startswith('Match Maker · Scenario ') else None
        _,members=self._navigation_index(row,scenario)
        member=members[row.appearance.roster]
        return member.slot,member.id

    def refresh(self,numbers):
        """Refresh fixed-size record edits without reparsing the entire roster."""
        if not self.modern:
            fresh=WrestlerRecords(self.assets)
            details=getattr(self,'_details',None)
            if details:
                details._field_cache.clear();fresh._details=details;details.records=fresh
            self.__dict__.update(fresh.__dict__)
            if details:details.records=self
            return
        data={n:self.text.read(n) for n in numbers}
        if 2000 in data and hasattr(self,'_details'):
            # Mode clutch options and dependent move lists use regular data.
            self._details._field_cache.clear()
        if 2010 in data:
            from koctool.model.wrestler_match_maker import read_scenarios, membership_index
            self.match_maker_memberships=membership_index(read_scenarios(data[2010]))
        menu=data.get(1453);updated={}
        for row in self.rows:
            a=row.appearance;raw=data.get(a.file)
            if raw is None and not (menu is not None and a.menu_index is not None):continue
            native=raw if raw is not None else self.text.read(a.file)
            p=row.name_offset
            old=self._record_data[a.file]
            menu_changed=menu is not None and a.menu_index is not None
            if not menu_changed and old[p:p+0x8ED]==native[p:p+0x8ED] and old[row.descriptor+11]==native[row.descriptor+11]:continue
            name=wrestler_name(string(native[p+4:p+19]),string(native[p+19:p+40]),bool(native[p+0x7A]&4),native[p+0x7A]&3)
            appearance=replace(a,name=name,data=native[a.offset:a.offset+len(a.data)],
                sample_name=string(menu[a.menu_index*128:a.menu_index*128+40]) if menu is not None and a.menu_index is not None else a.sample_name)
            updated[row.key]=replace(row,appearance=appearance,stable=native[row.descriptor+11])
            if hasattr(self,'_details') and old[p+0x116:p+0x2C3]!=native[p+0x116:p+0x2C3]:
                self._details._field_cache.pop(row.key,None)
        self.by_key.update(updated)
        self.rows=[self.by_key[r.key] for r in self.rows]
        self.visible_rows=[self.by_key[r.key] for r in self.visible_rows]
        groups={}
        self.links={key:groups.setdefault(peers[0].key,tuple(self.by_key[p.key] for p in peers)) for key,peers in self.links.items()}
        self._record_data.update({n:v for n,v in data.items() if n in self._record_data})

    def linked_rows(self,row):
        return getattr(self,'links',{}).get(row.key,(row,))

    def primary_key(self,key):
        return self.links[key][0].key if key in self.links else key

    def data(self,row):
        mode_data=getattr(self,'mode_data',None)
        return mode_data.read(row) if mode_data else self.text.read(row.appearance.file)

    def appearance_data(self,row):
        if row.key in getattr(getattr(self,'mode_data',None),'sources',{}):
            a=row.appearance
            return self.data(row)[a.offset:a.offset+len(a.data)]
        return row.appearance.data

    def _route_files(self,row,files):
        mode_data=getattr(self,'mode_data',None)
        return mode_data.route(row,files) if mode_data else files

    def profile(self, row):
        a=row.appearance;data=self.data(row)
        n,p=row.name_offset,row.profile_offsets[0]
        if self.modern:
            values={key:string(data[n+pos:n+pos+size]) for key,(pos,size) in
                    dict(first=(4,15),last=(19,21),nickname=(40,33),finisher=(73,49)).items()}
            bits=int.from_bytes(data[p+0x7A:p+0x82],'little')
            values.update({key:(bits>>bit)&((1<<width)-1) for key,(bit,width) in II_BITS.items()})
            values['year']='' if values['year']==255 else values['year']+1900
        else:
            values={key:string(data[n+pos:n+pos+size]) for key,(pos,size) in
                    dict(first=(72,16),last=(88,24),nickname=(0,36),nickname2=(36,36)).items()}
            values['finisher']=string(data[p:p+52])
            values.update(height=short(data,p+0x36),weight=short(data,p+0x38),
                          year=short(data,p+0x3A),month=data[p+0x3C],day=data[p+0x3D])
            if values['year'] in (0,65535):values['year']=''
        values['stable']=row.stable
        if a.menu_index is not None:values['template']=a.sample_name
        return values

    def template_name(self,row,values,details=None):
        """The sample menu follows the formatted, stored two-part II name."""
        flags=self.data(row)[row.name_offset+0x7A]
        details=details or {}
        flip=int(details.get('profile.flip_name',(flags>>2)&1))
        separator=int(details.get('profile.separator',flags&3))
        before=self.profile(row)
        names=[fullwidth_name(values[k]) if values[k]!=before[k] and not self.halfwidth_names else values[k]
               for k in ('first','last')]
        return wrestler_name(*(name.strip() for name in names),flip,separator)

    def selection(self, row):
        data=self.appearance_data(row)
        state=replace(row.appearance,data=data).selection(self.assets)
        stance=data[0 if self.modern else 2]
        state.choices[1]=next((i for i,r in enumerate(self.assets.category(1)) if r['source']==stance),0)
        return state

    def appearance_bytes(self, row, state):
        if state is None:return self.appearance_data(row)
        old=self.selection(row);out=bytearray(self.appearance_data(row))
        def put(pos,value):struct.pack_into('<H',out,pos,value)
        for key,pos in (('body_type',1 if self.modern else 3),('body_size',2 if self.modern else 4),('body_shape',3 if self.modern else 5)):
            if getattr(state,key)!=getattr(old,key):out[pos]=getattr(state,key)
        for key,pos in (('head',6 if self.modern else 0),('entrance_head',0x4C if self.modern else 0x18),('outfit_shape',0x52 if self.modern else 0x1A)):
            if getattr(state,key)!=getattr(old,key):put(pos,getattr(state,key))
        if state.choices.get(1)!=old.choices.get(1):
            out[0 if self.modern else 2]=self.assets.category(1)[state.choices[1]]['source']
        for cat,pos in (II_FIELDS if self.modern else OLD_FIELDS).items():
            source=state.sources.get(cat)
            if source is None and cat in state.choices:
                from koctool.model.edit_catalog import appearance_source
                source=appearance_source(self.assets.profile,cat,self.assets.category(cat)[state.choices[cat]])
            if source is not None and source!=short(out,pos):put(pos,source)
        for i,pos in enumerate((0x6A,0x6C) if self.modern else (0x44,0x46)):
            if state.head_flags[i]!=old.head_flags[i]:put(pos,state.head_flags[i])
        positions={'skin':(4,'skin'),'hair':(8,'hair'),'eyes':(0xA,'eyes')} if self.modern else {
            'skin':(0x40,'skin'),'hair':(0x20,'hair'),'eyes':(0x21,'eyes')}
        if self.modern:
            for cat,pos in II_FIELDS.items():
                positions.update({f'{cat}.{i}':(pos+2+2*i,'fabric') for i in range(2)})
            for cat,pos in ((0,0xC),(15,0x4E),('mask0',0x12),('mask1',0x5C)):
                positions.update({f'{cat}.{i}':(pos+2*i,'fabric') for i in range(2)})
        else:
            for cat,pos in ((0,0x22),(6,0x24),(7,0x26),(8,0x28),(9,0x2A),(10,0x2C),(11,0x2E),(12,0x30),(13,0x32),(14,0x34),(15,0x36),(17,0x38)):
                positions.update({f'{cat}.{i}':(pos+i,'fabric') for i in range(2)})
        for key,(pos,kind) in positions.items():
            value=state.palettes.get(key)
            if value is None or value==old.palettes.get(key):continue
            colours,shades=self.assets.palette_engine.dimensions(kind)
            if not 0<=value&255<colours or not 0<=value>>8<shades:raise ValueError('Invalid palette selection.')
            if self.modern:
                if kind=='eyes':out[pos]=value  # Native apply reads a byte; preserve +0x0B.
                else:put(pos,value)
            else:
                index=(value&255)*3+(value>>8) if kind!='eyes' else value
                if kind=='fabric':index=self.assets.executable[LEGACY[self.assets.profile]['order']+index]
                out[pos]=index
        return bytes(out)

    @property
    def details(self):
        if not hasattr(self,'_details'):
            from koctool.model.wrestler_details import WrestlerDetails
            self._details=WrestlerDetails(self)
        return self._details

    def edited_files(self, row, state, values, details=None, *, restore=()):
        """Edit effective data, routing shared mode fields to the regular roster."""
        before=self.profile(row)
        current=self.details.read(row) if details else {}
        extra={k:v for k,v in (details or {}).items() if str(v)!=str(current[k])}
        sync_name=self.modern and (any(values[k]!=before[k] for k in ('first','last')) or
            bool({'profile.flip_name','profile.separator'}&extra.keys()) or
            'template' in values and values['template']!=before['template'])
        if sync_name and row.appearance.menu_index is not None:
            values=dict(values,template=self.template_name(row,values,extra))
        result=self._edited_files(row,state,values,restore=restore)
        if extra:
            data=bytearray(result.get(row.appearance.file,self.data(row)))
            self.details.apply(row,data,extra);result[row.appearance.file]=bytes(data)
        if not result:return result
        changed={k:v for k,v in values.items() if str(v)!=str(before[k])}
        old=self.selection(row) if state is not None else None
        for peer in self.linked_rows(row):
            if peer.key==row.key:continue
            profile=self.profile(peer)
            for key,value in changed.items():
                if key not in profile:continue
                if key=='stable':
                    # Combined file2003 has its own inactive-bank grouping.
                    # Sample descriptors likewise have a separate menu role.
                    # Only the normal roster in 2000/2005 shares affiliations.
                    if not self.modern:
                        # Scenario factions have their own name/ID table.
                        label=self.stable_names(row)[int(value)]
                        names=self.stable_names(peer)
                        if label not in names:continue
                        value=names.index(label)
                    elif {row.appearance.file,peer.appearance.file}!={2000,2005}:continue
                profile[key]=value
            if sync_name and peer.appearance.menu_index is not None:
                profile['template']=self.template_name(peer,profile,extra)
            selection=None
            if state is not None:
                selection=copy.deepcopy(self.selection(peer))
                for key in ('body_type','body_size','body_shape','head','entrance_head','outfit_shape'):
                    if getattr(state,key)!=getattr(old,key):setattr(selection,key,getattr(state,key))
                if state.choices.get(1)!=old.choices.get(1):selection.choices[1]=state.choices[1]
                selection.head_flags=tuple(new if new!=previous else current for new,previous,current in
                    zip(state.head_flags,old.head_flags,selection.head_flags))
                for key,value in state.palettes.items():
                    if value is not None and value!=old.palettes.get(key):selection.palettes[key]=value
                native=self.appearance_bytes(row,state)
                for cat,pos in (II_FIELDS if self.modern else OLD_FIELDS).items():
                    if short(native,pos)!=short(row.appearance.data,pos):selection.sources[cat]=short(native,pos)
            peer_files=self._edited_files(peer,selection,profile,restore=restore)
            if extra:
                data=bytearray(peer_files.get(peer.appearance.file,self.text.read(peer.appearance.file)))
                self.details.apply(peer,data,extra);peer_files[peer.appearance.file]=bytes(data)
            result.update(peer_files)
        return self._route_files(row,result)

    def reset_files(self,row,original):
        """Restore effective baseline fields to their regular or mode source."""
        result={}
        for peer in self.linked_rows(row):
            previous=original.by_key[peer.key]
            number=peer.appearance.file;old=original.data(previous)
            data=bytearray(result.get(number,self.data(peer)))
            if self.modern:
                ranges=[(peer.name_offset,0x8ED),(peer.descriptor+11,1),(peer.descriptor+15,1)]
            else:
                from koctool.model.wrestler_legacy import banks
                ranges=[(peer.name_offset,116),(peer.appearance.offset,84)]+[(p,158) for p in peer.profile_offsets]
                ranges.extend((p,STRIDES[i]) for i in range(7,13) for p in banks(self.details,peer,(i,)))
            for p,size in ranges:data[p:p+size]=old[p:p+size]
            if data!=self.data(peer):result[number]=bytes(data)
            if peer.appearance.menu_index is not None:
                p=peer.appearance.menu_index*128;menu=bytearray(result.get(1453,self.text.read(1453)))
                menu[p:p+40]=original.text.read(1453)[p:p+40]
                if menu!=self.text.read(1453):result[1453]=bytes(menu)
        return self._route_files(row,result)

    def _edited_files(self, row, state, values, *, restore=()):
        """Validate all edits first, then return changed native files only."""
        original=self.data(row);out=bytearray(original)
        appearance=self.appearance_bytes(row,state)
        a=row.appearance;out[a.offset:a.offset+len(appearance)]=appearance
        old=self.profile(row);n=row.name_offset
        fields=dict(first=(4,15),last=(19,21),nickname=(40,33),finisher=(73,49)) if self.modern else dict(first=(72,16),last=(88,24),nickname=(0,36),nickname2=(36,36))
        for key,(pos,size) in fields.items():
            if values[key]!=old[key]:
                full=key not in restore and not (key in ('first','last','nickname','nickname2','finisher') and self.halfwidth_names)
                encoded=encoded_name(values[key],size,fullwidth=full)
                if self.modern and key=='first' and key not in restore:
                    from koctool.model.short_name_fit import validate_short_name
                    validate_short_name(values[key],self.assets.executable,fullwidth=full)
                out[n+pos:n+pos+size]=encoded
        if not (values['first'].strip() or values['last'].strip()):raise ValueError('Enter at least one name field.')
        numeric={}
        for key in ('height','weight','year','month','day','stable'):
            text=str(values[key]).strip()
            if not text and key in ('year','month','day'):
                numeric[key]=255 if key=='year' and self.modern else 0;continue
            try:number=int(text)
            except ValueError as exc:raise ValueError(f'{PROFILE_LABELS[key]} must be a whole number.') from exc
            limit={'height':(150,250),'weight':(50,400),
                   'year':(1900,2154) if self.modern else (1,65534),'month':(0,12),'day':(0,31),'stable':(0,len(self.stable_names(row))-1)}[key]
            if str(values[key])!=str(old[key]) and not limit[0]<=number<=limit[1]:
                raise ValueError(f'{PROFILE_LABELS[key]} must be between {limit[0]} and {limit[1]}.')
            numeric[key]=number-1900 if key=='year' and self.modern else number
        if self.modern:
            for key,(bit,width) in II_BITS.items():
                if str(values[key])!=str(old[key]):put_bits(out,n+0x7A,bit,width,numeric[key])
            if str(values['stable'])!=str(old['stable']):out[row.descriptor+11]=numeric['stable']
        else:
            # Both normal/alternate profile arrays share these biographical
            # fields. Change only requested fields, preserving other settings.
            for p in row.profile_offsets:
                if values['finisher']!=old['finisher']:out[p:p+52]=encoded_name(values['finisher'],52,fullwidth='finisher' not in restore and not self.halfwidth_names)
                for key,pos,fmt in (('stable',0x34,'B'),('height',0x36,'H'),('weight',0x38,'H'),('year',0x3A,'H'),('month',0x3C,'B'),('day',0x3D,'B')):
                    if str(values[key])!=str(old[key]):struct.pack_into('<'+fmt,out,p+pos,numeric[key])
        result={a.file:bytes(out)} if out!=original else {}
        if a.menu_index is not None and values['template']!=old['template']:
            menu=bytearray(self.text.read(1453));p=a.menu_index*128
            menu[p:p+40]=encoded_name(values['template'],40,fullwidth=False);result[1453]=bytes(menu)
        return result

    def stage(self, files, *, repair_edit_base=True):
        if repair_edit_base and self.modern and 2000 in files:
            from koctool.model.wrestler_availability import restore_edit_base
            from koctool.archive.file_types import decoded_entry
            fixed=restore_edit_base(files[2000],decoded_entry(self.text.original_document,1999))
            files=dict(files)
            files[2000]=fixed
        from koctool.archive.archive_injection import prepare_replacement,build_archive
        changes=dict(self.text.replacements)
        updates={}
        for number,data in files.items():
            updates[number-1]=changes[number-1]=prepare_replacement(self.text.document,number-1,data,
                mode='Match original',path=f'Wrestler editor: file{number}',game_format=self.text.game)
            previous=self.text.replacements.get(number-1)
            if previous and previous.creation:
                updates[number-1]=changes[number-1]=replace(changes[number-1],creation=previous.creation)
        from koctool.model.wrestler_staging import patch_record_plan
        previous=getattr(self,'_stage_plan',None)
        plan=patch_record_plan(previous,updates,changes,self.text.document) if previous is not None else None
        if plan is None:plan=build_archive(self.text.document,changes,self.text.game)
        self._stage_plan=plan
        return changes,plan
