"""Rule defaults, native title links and archive rules, with per-cell rebasing."""
from dataclasses import dataclass,replace
import struct
from koctool.model import match_rules_native as native, survival_rules as sr, title_match_settings as titles, restore_pancrase, restore_title_match
from koctool.model.restoration import Restoration
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.survival_opponents import PATHS
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.project_replacements import ArchiveEdit
from koctool.archive.archive_injection import prepare_replacement,build_archive

MODES=('Exhibition','Survival Mode','Match Maker','Title Match')
COUNTS=(9,2,2,7,2,5,16,2,3,5,5,3,8,4,27,9,12,2,2,2,2,3,2,3,10,4,2,3,2,2)
@dataclass(frozen=True)
class RuleSet:
    key:str
    mode:str
    name:str
    source:str
    kind:str
    number:int
    index:int
    mask_file:int=0

class MatchRulesRecords:
    @classmethod
    def open(cls,path,edits,files,*,progress=None):
        source=Restoration.open(path,edits,files,progress=progress)
        if source.profile!='SLPM_656.02':raise ValueError('This rule format requires King of Colosseum II.')
        return cls(source)
    def __init__(self,source):
        self.source=source;self.text=source.text;self.history=[];self.sets=[];self.cells={};self.raw={};self.copy_sources={}
        self.native=native.read(source.executable);self.title_settings=titles.read(source.executable)
        def string(a):
            p=executable_offset(source.executable,a,1)
            return source.executable[p:source.executable.index(b'\0',p)].decode('cp932')
        self.choices=tuple(tuple(string(a) for a in options) for options in sr.ADDRESSES)
        for i,name in enumerate((*self.choices[0],'Reserved style (0008)')):
            key=f'style:{i}';self.sets.append(RuleSet(key,MODES[0],name,f'EE 0012B2C8 · style {i:04X}','style',0,i))
            for f in range(30):self.cells[key,'value',f]=self.native['styles'][i*30+f];self.cells[key,'lock',f]=self.native['locks'][i]>>f&1
            self.cells[key,'available',0]=self.native['options'][i]
        self.cells['special','rounds',0]=self.native['title_rounds']
        data=self.text.read(1448);self.raw[1448]=data
        if len(data)%124 or not 28<=len(data)//124<=256:raise ValueError('The Title Match preset table has an unrecognized length.')
        self.cells['storage','count',0]=max(29,len(data)//124)
        for i in range(self.cells['storage','count',0]):
            key=f'preset:{i}'
            name=('Fallback' if i==0 else f'Title preset {i:04X}' if i<11 else f'Tournament / League preset {i:04X}' if i<28 else 'Pancrase preset' if i==28 else f'Custom preset {i:04X}')
            location=f'KC2FIRE.000 · file05A7 (entry 1448) · +{i*124:04X}' if i*124<len(data) else 'Restoration template · file05A7 (entry 1448)'
            self.sets.append(RuleSet(key,MODES[3],name,location,'preset',1448,i))
            row=data[i*124:(i+1)*124] if i*124<len(data) else self.pancrase_preset(data)
            for f in range(30):
                lock,value=row[4+f*4:6+f*4]
                if lock not in (0,1) or value>=len(self.choices[f]):raise ValueError(f'Unrecognized title rule in preset {i}, field {f}.')
                self.cells[key,'value',f]=value;self.cells[key,'lock',f]=lock
        if any(i>=self.cells['storage','count',0] for i in self.native['links']):raise ValueError('A Title Match link points beyond the stored preset table.')
        self.links=[]
        for n,(p,t) in enumerate(titles.IDENTITIES):
            belt=titles.defaults(source.executable)['belts'][n]
            names={int(row['source']):row['name'] for row in source.text.categories['19']}
            label=f"{titles.COMPANIES[p]} · {names.get(belt,f'Championship {t+1}')}"
            self.links.append((p,t,label));self.cells['links','preset',p*7+t]=self.native['links'][p*7+t]
        # Retain and expose restoration/editor exit overrides. Link changes
        # materialize them for unselected titles before clearing a company.
        for p,name in enumerate(titles.COMPANIES):
            key=f'override:{p}';self.sets.append(RuleSet(key,MODES[3],name+' · final overrides',f'EE {titles.RULES+p*30:08X}','override',0,p))
            for f in range(30):self.cells[key,'value',f]=self.title_settings['rules'][p*30+f]
        for n in sr.FILES:
            if n<2413:name='Singles · '+('Fallback' if n==2404 else PATHS[n-2405])
            elif n<2422:name='Tag · '+('Fallback' if n==2413 else PATHS[n-2414])
            else:name=('Singles' if n==2422 else 'Tag')+' · Final'
            self.add_text(n,MODES[1],name)
        scenarios=('Fallback','New Japan','NOAH','All Japan','ZERO-ONE','WJ','Pancrase','Custom')
        for i,name in enumerate(scenarios):
            self.add_text(2814+i,MODES[2],name+' · Show',2822+i)
            names=self.text.read(2830+i).decode('cp932').splitlines()[::9]
            self.add_text(2838+i,MODES[2],name+' · Title',2846+i,names)
        self.saved=dict(self.cells)
    @staticmethod
    def pancrase_preset(data):
        row=bytearray(data[124:248])
        for f,v in restore_title_match.RULES:row[4+f*4]=1;row[5+f*4]=v
        return bytes(row)
    def add_text(self,n,mode,name,mask_file=0,names=()):
        data=self.text.read(n);self.raw[n]=data;lines=data.decode('cp932').splitlines()
        if len(lines)%30:raise ValueError(f'Rule file {n} does not contain complete sets.')
        if mask_file:
            masks=self.text.read(mask_file);self.raw[mask_file]=masks;mask_lines=masks.decode('cp932').splitlines()
            if any(v not in ('○','×') for v in mask_lines):raise ValueError(f'Option mask file {mask_file} is not recognized.')
        for s in range(len(lines)//30):
            key=f'text:{n}:{s}';label=f'{name} · '+(names[s] if s<len(names) else f'Set {s+1}')
            self.sets.append(RuleSet(key,mode,label,f'KC2FIRE.000 · file{n-1:04X} (entry {n}) · set {s+1}','text',n,s,mask_file))
            for f,line in enumerate(lines[s*30:s*30+30]):
                value,sep,flag=line.partition('\t')
                if not sep or flag not in ('○','×'):raise ValueError(f'Rule file {n}, line {s*30+f+1} is not recognized.')
                self.cells[key,'value',f]=value;self.cells[key,'lock',f]=int(flag=='○')
            if mask_file:
                for j in range(160):self.cells[key,'option',j]=int(mask_lines[s*160+j]=='○') if s*160+j<len(mask_lines) else None
    def entry(self,key):return next(e for e in self.sets if e.key==key)
    def get(self,e,kind,f=0):return self.cells.get((e.key if isinstance(e,RuleSet) else e,kind,f))
    def values_for(self,e,f):
        options=list(self.choices[f]);v=self.get(e,'value',f)
        if e.kind=='text':
            if v not in options:options.append(v)
            return tuple(options)
        return (('Keep current value',)+tuple(options)) if e.kind in ('style','override') else tuple(options)
    def display(self,e,f):
        v=self.get(e,'value',f)
        return v if e.kind=='text' else 'Keep current value' if v==255 else self.choices[f][v]
    def flag(self,e):
        if e.kind!='style':return None
        v=self.get(e,'available')
        if v==255:return 2 if e.index==8 else 0 if e.index!=2 or 'pancrase_rules' in restore_pancrase.selected(self.source.executable) else 3
        return v
    def mask(self,e):return sum((self.get(e,'lock',f) or 0)<<f for f in range(30))
    @property
    def dirty(self):return self.cells!=self.saved
    def change(self,changes):
        for (key,kind,f),v in changes.items():
            if (key,kind,f) not in self.cells:raise ValueError('Unknown rule field.')
            if kind=='available' and v not in (0,1,2,3,255):raise ValueError('Invalid rule availability.')
            if kind=='lock' and v not in (0,1):raise ValueError('Invalid lock flag.')
            if kind=='option' and v not in (0,1,None):raise ValueError('Invalid option flag.')
            if kind=='preset' and v not in range(256):raise ValueError('Choose a supported preset.')
            if kind=='count' and v not in range(29,257):raise ValueError('The preset table is full.')
            if kind=='rounds' and v not in range(len(self.choices[6])):raise ValueError('Choose a round count.')
            if kind=='value':
                e=self.entry(key)
                if e.kind=='text':
                    if v not in self.choices[f] and v!=self.saved.get((key,kind,f)):raise ValueError('Choose a supported rule value.')
                elif v not in range(len(self.choices[f])) and not (v==255 and e.kind in ('style','override')):raise ValueError('Choose a supported rule value.')

        changes={k:v for k,v in changes.items() if self.cells.get(k)!=v}
        if not changes:return
        self.history.append(dict(self.cells));self.history=self.history[-30:];self.cells.update(changes)
    def set_value(self,e,f,label):
        if label not in self.values_for(e,f):raise ValueError('Choose an existing rule value.')
        v=label if e.kind=='text' else 255 if label=='Keep current value' else self.choices[f].index(label)
        if e.kind=='style' and f==0:raise ValueError('A style cannot change its own identity.')
        self.change({(e.key,'value',f):v})
    def set_mask(self,e,mask):
        if e.kind=='override':raise ValueError('Final overrides have no Configuration lock mask.')
        if mask<0 or mask>>30:raise ValueError('The lock mask has 30 bits (00000000–3FFFFFFF).')
        self.change({(e.key,'lock',f):(mask>>f)&1 for f in range(30)})
    @property
    def preset_count(self):return self.cells['storage','count',0]
    def active_sets(self):return [e for e in self.sets if e.kind!='preset' or e.index<self.preset_count]
    def duplicate(self,e):
        if e.kind!='preset':raise ValueError('Only native Title Match presets can be duplicated.')
        index=self.preset_count
        if index>=256:raise ValueError('The preset table is full.')
        key=f'preset:{index}';changes={('storage','count',0):index+1}
        if not any(row.key==key for row in self.sets):self.sets.append(RuleSet(key,MODES[3],f'Custom preset {index:04X}',f'KC2FIRE.000 · file05A7 (entry 1448) · +{index*124:04X}','preset',1448,index))
        self.copy_sources[index]=e.index
        for f in range(30):
            for kind in ('value','lock'):
                k=(key,kind,f);default=self.saved[f'preset:1',kind,f]
                self.saved.setdefault(k,default);self.cells.setdefault(k,default);changes[k]=self.get(e,kind,f)
        self.change(changes);return key
    def set_link(self,p,t,preset):self.set_links([(p,t)],preset)
    def set_links(self,identities,preset):
        if preset not in range(self.preset_count):raise ValueError('Choose a preset.')
        identities=set(identities);changes={('links','preset',p*7+t):preset for p,t in identities}
        count=self.preset_count
        # Old editor/restoration overrides apply to a whole company. Preserve
        # unselected titles by materializing their effective rules into copies.
        for p in sorted({p for p,t in identities}):
            overrides={f:self.get(f'override:{p}','value',f) for f in range(30) if self.get(f'override:{p}','value',f)!=255}
            if not overrides:continue
            copies={}
            for cp,t,name in self.links:
                if cp!=p or (p,t) in identities:continue
                base=self.get('links','preset',p*7+t)
                if base not in copies:
                    if count>=256:raise ValueError('The preset table is full; clear final overrides before changing this link.')
                    key=f'preset:{count}';copies[base]=count;self.copy_sources[count]=base
                    if not any(e.key==key for e in self.sets):
                        self.sets.append(RuleSet(key,MODES[3],f'Custom preset {count:04X}',f'KC2FIRE.000 · file05A7 (entry 1448) · +{count*124:04X}','preset',1448,count))
                    for f in range(30):
                        for kind in ('value','lock'):
                            k=(key,kind,f);default=self.saved[f'preset:1',kind,f]
                            self.saved.setdefault(k,default);self.cells.setdefault(k,default)
                            changes[k]=(overrides[f] if kind=='value' else 1) if f in overrides else self.get(f'preset:{base}',kind,f)
                    count+=1
                changes['links','preset',p*7+t]=copies[base]
            changes.update({(f'override:{p}','value',f):255 for f in range(30)})
        changes['storage','count',0]=count
        self.change(changes)
    def undo(self):
        if self.history:
            self.cells={**self.saved,**self.history.pop()}
    def reset(self):self.cells=dict(self.saved);self.history.clear()
    def reset_set(self,e):self.change({k:v for k,v in self.saved.items() if k[0]==e.key})
    def stage(self,current,archive_edits=None):
        cells={**self.saved,**current.saved}
        # New preset IDs are allocated as a group; concurrent allocations must
        # agree before any archive/executable replacement is installed.
        if self.preset_count!=self.saved['storage','count',0] and current.preset_count!=self.saved['storage','count',0]:
            raise ValueError('Another editor added rule presets. Reload before changing these links.')
        for k,v in self.cells.items():
            a=self.saved[k]
            if v==a:continue
            if cells.get(k) not in (a,v):raise ValueError('This rule changed in another editor. Reload before changing it again.')
            cells[k]=v
        v={k:(list(a) if isinstance(a,(bytes,tuple)) else a) for k,a in current.native.items()}
        exe=current.source.executable;changed_files={};lines={};old_settings=dict(current.title_settings)
        for e in current.sets:
            if e.kind=='style':
                for f in range(30):v['styles'][e.index*30+f]=cells[e.key,'value',f]
                v['locks'][e.index]=sum(cells[e.key,'lock',f]<<f for f in range(30));v['options'][e.index]=cells[e.key,'available',0]
            elif e.kind=='override':
                rules=bytearray(old_settings['rules'])
                for f in range(30):rules[e.index*30+f]=cells[e.key,'value',f]
                old_settings['rules']=bytes(rules)
            elif e.kind=='text':
                ls=lines.setdefault(e.number,current.raw[e.number].decode('cp932').splitlines(keepends=True))
                for f in range(30):
                    i=e.index*30+f;ending=ls[i][len(ls[i].rstrip('\r\n')):]
                    ls[i]=cells[e.key,'value',f]+'\t'+('○' if cells[e.key,'lock',f] else '×')+ending
                if e.mask_file:
                    ls=lines.setdefault(e.mask_file,current.raw[e.mask_file].decode('cp932').splitlines(keepends=True))
                    for j in range(160):
                        flag=cells[e.key,'option',j];i=e.index*160+j
                        if flag is None:continue
                        while len(ls)<=i:ls.append('×\r\n')
                        ending=ls[i][len(ls[i].rstrip('\r\n')):];ls[i]=('○' if flag else '×')+ending
        for n,ls in lines.items():
            data=''.join(ls).encode('cp932')
            if data!=current.raw[n]:changed_files[n]=data
        data=bytearray(current.raw[1448])
        pan_used=any(value==28 for (key,kind,index),value in cells.items() if key=='links') or any(cells[k]!=current.saved[k] for k in cells if k[0]=='preset:28')
        target_count=max(len(data)//124,cells['storage','count',0] if cells['storage','count',0]>29 else 29 if pan_used else 28)
        while len(data)//124<target_count:
            row=len(data)//124;origin=self.copy_sources.get(row,1)
            data.extend(self.pancrase_preset(data) if row==28 else data[origin*124:(origin+1)*124])
        for i in range(len(data)//124):
            for f in range(30):data[i*124+4+f*4]=cells[f'preset:{i}','lock',f];data[i*124+5+f*4]=cells[f'preset:{i}','value',f]
        if data!=current.raw[1448]:changed_files[1448]=bytes(data)
        for p,t,label in self.links:v['links'][p*7+t]=cells['links','preset',p*7+t]
        for k in ('styles','options','arena'):v[k]=bytes(v[k])
        for k in ('links','locks'):v[k]=tuple(v[k])
        v['title_rounds']=cells['special','rounds',0]
        if v['options'][2]!=current.native['options'][2] and v['options'][2]!=255:
            exe=restore_pancrase.configure(exe,{'pancrase_rules':False})
        exe=native.configure(exe,v)
        # A no-op override helper is retained when native links are customized,
        # so the former Pancrase exit helper cannot replace the assigned preset.
        if old_settings!=current.title_settings or v['links']!=native.defaults()['links']:
            exe=titles.configure(exe,old_settings)
        edits,files={},{}
        if exe!=current.source.executable:files[current.source.executable_key]=FileReplacement(exe)
        if changed_files:
            source=current.text;changes=dict(source.replacements)
            for n,data in changed_files.items():
                item=prepare_replacement(source.document,n-1,data,mode='Store uncompressed',path='Match Rules Editor',game_format=source.game)
                if n-1 in changes:item=replace(changes[n-1],data=item.data,uncomp_size=item.uncomp_size,comp_flag=item.comp_flag,asset_data=item.asset_data,path=item.path)
                changes[n-1]=item
            edits[source.iso_key]=ArchiveEdit(source.document,changes,source.game,None,source.baseline)
            files[source.iso_key]=build_archive(source.document,changes,source.game)
        return edits,files
