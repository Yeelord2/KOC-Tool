"""Lossless editing of both Survival Road opponent tables, across all courses."""
from dataclasses import dataclass, replace
import struct
from koctool.model.edit_presets import read_records

FILES = (2013, 2014)
ROSTER, COUNT, SIZE = 2020, 512, 0x3800
RANKS = ('A', 'B', 'C', 'D', 'E', 'S')
PATHS = ('New Japan', 'NOAH', 'All Japan', 'ZERO-ONE', 'WJ', 'Pancrase', 'Fighters', 'Superstars')
MODES = ('Singles', 'Tag')


def course(value):
    # EE 1BEF30 swaps on-disc All Japan=2 / NOAH=3 after every table load.
    return {2:3,3:2}.get(value,value)


@dataclass(frozen=True)
class Opponent:
    slot: int | None
    first: int
    second: int
    path: int
    rank: int
    conditions: tuple = (0, 0, 0)


def _arrays(data):
    if len(data)!=SIZE:raise ValueError('The Survival opponent table has an unrecognized size.')
    return (tuple(struct.iter_unpack('<ii',data[:0x1000])),
            tuple(struct.unpack_from('<512i',data,p) for p in range(0x1000,SIZE,0x800)))


def read(data):
    pairs,arrays=_arrays(data);rows=[]
    for i,(a,b) in enumerate(pairs):
        if a==b==-1:continue
        if a<0 or b < -1 or arrays[0][i] not in range(1,9) or arrays[1][i] not in range(1,7):
            raise ValueError('An opponent has an unrecognized wrestler, path or rank. Its data was left unchanged.')
        rows.append(Opponent(i,a,b,course(arrays[0][i]),arrays[1][i],tuple(v[i] for v in arrays[2:])))
    return tuple(rows)


def wrestlers(data):
    appearances={r.offset:r.name for r in read_records('SLPM_656.02',ROSTER,data)}
    count,total=struct.unpack_from('<2I',data);start=16+count*64;result={}
    if len(data)!=start+total*0x8ED:raise ValueError('The Survival wrestler bank has an unrecognized layout.')
    for identity in range(count):
        record=struct.unpack_from('<H',data,16+identity*64+2)[0]
        if record>=total:raise ValueError('A Survival wrestler points outside the appearance bank.')
        name=appearances.get(start+record*0x8ED+0xA8)
        if name:result[identity]=name
    return result


def free_slots(data):
    pairs,arrays=_arrays(data)
    return [i for i,pair in enumerate(pairs) if pair==(-1,-1) and not any(a[i] for a in arrays)]


def validate(row,names,tag=False):
    if type(row.first) is not int or type(row.second) is not int or row.first not in names or (row.second != -1 and row.second not in names):
        raise ValueError('Choose named wrestlers from this project’s Survival Road roster.')
    if row.first==row.second:raise ValueError('Choose two different wrestlers.')
    if tag and row.second == -1:raise ValueError('Choose a second wrestler for a tag team.')
    if type(row.path) is not int or row.path not in range(1,9):raise ValueError('Choose a Survival path.')
    if type(row.rank) is not int or row.rank not in range(1,7):raise ValueError('Choose rank A, B, C, D, E or S.')
    if len(row.conditions)!=3 or any(type(v) is not int or not -2**31<=v<2**31 for v in row.conditions):
        raise ValueError('Invalid native opponent eligibility settings.')


def _write(output,slot,row):
    pair=(row.first,row.second) if row else (-1,-1)
    settings=(course(row.path),row.rank,*row.conditions) if row else (0,)*5
    struct.pack_into('<ii',output,slot*8,*pair)
    for offset,value in zip(range(0x1000,SIZE,0x800),settings):
        struct.pack_into('<i',output,offset+slot*4,value)


def merge(baseline,current,rows,names,*,tag=False):
    """Rebase only edited slots, retaining other paths and concurrent changes."""
    before={r.slot:r for r in read(baseline)};now={r.slot:r for r in read(current)}
    after={r.slot:r for r in rows if r.slot is not None}
    if len(after)!=sum(r.slot is not None for r in rows) or not after.keys()<=before.keys():
        raise ValueError('Opponent slots no longer match the loaded list.')
    result=bytearray(current)
    for slot,old in before.items():
        new=after.get(slot)
        if new==old:continue
        if now.get(slot) not in (old,new):raise ValueError('An opponent changed in another editor. Reset and reopen the list.')
        if new:validate(new,names,tag)
        _write(result,slot,new)
    free=iter(free_slots(result))
    for row in rows:
        if row.slot is not None:continue
        validate(row,names,tag)
        slot=next(free,None)
        if slot is None:raise ValueError('The Survival opponent table is full. Remove an entry before adding another.')
        _write(result,slot,row)
    return bytes(result)


class SurvivalRecords:
    @classmethod
    def open(cls,path,edits,files,*,progress=None):
        from koctool.model.restoration import Restoration
        source=Restoration.open(path,edits,files,progress=(lambda m,p:progress(m,p*.75)) if progress else None)
        if source.profile!='SLPM_656.02':raise ValueError('Survival Mode editing is available for King of Colosseum II.')
        if progress:progress("Reading paths, opponents and match rules…",78)
        records=cls(source)
        if progress:progress("Preparing Survival tables…",97)
        return records

    def __init__(self,source):
        self.source=source;self.text=source.text
        self.baseline={n:self.text.read(n) for n in FILES}
        self.saved={n:read(data) for n,data in self.baseline.items()}
        self.rows=dict(self.saved);self.history=[]
        self.roster=self.text.read(ROSTER);self.names=wrestlers(self.roster)
        self.saved_flags={i:self.roster[32+i*64] for i in self.names}
        self.flags=dict(self.saved_flags)
        from koctool.model import survival_paths
        self.saved_paths=dict(enumerate(survival_paths.flags(source.executable),1))
        self.paths=dict(self.saved_paths)
        from koctool.model import survival_rules
        self.saved_rules={n:self.text.read(n) for n in survival_rules.FILES}
        self.rules=dict(self.saved_rules)
        self.rule_choices=survival_rules.choices(source.executable,self.rules)
        from koctool.archive.file_types import decoded_entry
        original=decoded_entry(self.text.original_document,ROSTER-1)
        self.default_flags={i:original[32+i*64] for i in wrestlers(original)}

    @property
    def dirty(self):return self.rows!=self.saved or self.flags!=self.saved_flags or self.paths!=self.saved_paths or self.rules!=self.saved_rules

    def maximum(self,number):return len(self.saved[number])+len(free_slots(self.baseline[number]))

    def _apply(self,number,rows):
        rows=tuple(rows)
        if rows==self.rows[number]:return False
        self._remember()
        self.rows={**self.rows,number:rows};return True

    def add(self,number,first,second,path,rank):
        if len(self.rows[number])>=self.maximum(number):raise ValueError('This opponent table is full.')
        row=Opponent(None,first,second,path,rank);validate(row,self.names,number==FILES[1])
        return self._apply(number,(*self.rows[number],row))

    def update(self,number,index,**values):
        if not values.keys()<={'first','second','path','rank'}:raise ValueError('Unknown opponent field.')
        rows=list(self.rows[number]);row=replace(rows[index],**values);validate(row,self.names,number==FILES[1])
        rows[index]=row;return self._apply(number,rows)

    def rank(self,number,indices,rank):
        rows=list(self.rows[number])
        for index in indices:
            rows[index]=replace(rows[index],rank=rank);validate(rows[index],self.names,number==FILES[1])
        return self._apply(number,rows)

    def remove(self,number,indices):
        return self._apply(number,[row for i,row in enumerate(self.rows[number]) if i not in set(indices)])

    def _remember(self):
        self.history.append((dict(self.rows),dict(self.flags),dict(self.paths),dict(self.rules)));self.history=self.history[-30:]

    def availability(self,identities,value):
        flags=dict(self.flags)
        if value not in (None,0,2):raise ValueError('Choose Available, Hidden or Original game flag.')
        for identity in identities:
            if identity not in flags:raise ValueError('Choose a named Survival wrestler.')
            if value is None and identity not in self.default_flags:
                raise ValueError('This wrestler has no original game flag.')
            flags[identity]=self.default_flags[identity] if value is None else value
        if flags==self.flags:return False
        self._remember();self.flags=flags;return True

    def path_availability(self,identities,value):
        from koctool.model.survival_paths import DEFAULTS
        if value not in (None,0,1,2):raise ValueError('Choose an availability setting.')
        paths=dict(self.paths)
        for identity in identities:
            if identity not in paths:raise ValueError('Choose a Survival path.')
            paths[identity]=DEFAULTS[identity-1] if value is None else value
        if paths==self.paths:return False
        self._remember();self.paths=paths;return True

    def rule(self,number,index,value):
        from koctool.model import survival_rules
        if number not in self.rules or value not in self.rule_choices[index%30]:raise ValueError('Choose a supported value from this project.')
        data=survival_rules.change(self.rules[number],index,value=value)
        if data!=self.rules[number]:self._remember();self.rules={**self.rules,number:data}

    def rule_flag(self,number,index,flag):
        from koctool.model import survival_rules
        data=survival_rules.change(self.rules[number],index,flag='○' if flag else '×')
        if data!=self.rules[number]:self._remember();self.rules={**self.rules,number:data}

    def original_rules(self,number,group):
        from koctool.model import survival_rules
        from koctool.archive.file_types import decoded_entry
        original=survival_rules.table(decoded_entry(self.text.original_document,number-1));data=self.rules[number]
        for i in range(group*30,group*30+30):data=survival_rules.change(data,i,*original[i])
        if data!=self.rules[number]:self._remember();self.rules={**self.rules,number:data}

    def undo(self):
        if self.history:self.rows,self.flags,self.paths,self.rules=self.history.pop();return True
        return False

    def stage(self,current):
        from koctool.archive.archive_injection import prepare_replacement,build_archive
        from koctool.projects.project_replacements import ArchiveEdit
        from koctool.model import restore_survival, survival_paths
        from koctool.projects.file_replacement import FileReplacement
        payloads={}
        for n in FILES:
            if self.rows[n]!=self.saved[n]:
                data=merge(self.baseline[n],current.baseline[n],self.rows[n],current.names,tag=n==FILES[1])
                if data!=current.baseline[n]:payloads[n]=data
        from koctool.model import survival_rules
        for n,data in self.rules.items():
            if data!=self.saved_rules[n]:payloads[n]=survival_rules.merge(self.saved_rules[n],current.rules[n],data)
        roster=bytearray(current.roster)
        for identity,value in self.flags.items():
            old=self.saved_flags[identity]
            if value==old:continue
            if identity not in current.names or current.flags[identity] not in (old,value):
                raise ValueError('A wrestler’s availability changed in another editor. Reset and reopen the list.')
            roster[32+identity*64]=value
        if roster!=current.roster:payloads[ROSTER]=bytes(roster)
        path_changes={i:value for i,value in self.paths.items() if value!=self.saved_paths[i]}
        for i in path_changes:
            if current.paths[i] not in (self.saved_paths[i],self.paths[i]):
                raise ValueError('A path flag changed in another editor. Reset and reopen the list.')
        executable=survival_paths.configure(current.source.executable,path_changes) if path_changes else current.source.executable
        effective=survival_paths.flags(executable)
        for mode,n in enumerate(FILES):
            if n not in payloads:continue
            rows=read(payloads[n]);supported=set(range(1,9)) if not mode else {1,2,3,4,5,8}
            for i in supported:
                if i!=6 and effective[i-1]!=2 and not any(row.path==i for row in rows):
                    raise ValueError(PATHS[i-1]+' has no '+MODES[mode]+' opponents. Hide this path before saving an empty list.')
        if path_changes:
            for mode,n in enumerate(FILES):
                rows=read(payloads.get(n,current.baseline[n]));supported=set(range(1,9)) if not mode else {1,2,3,4,5,8}
                if not any(effective[i-1]==0 and any(r.path==i for r in rows) for i in supported):
                    raise ValueError('Keep at least one populated path always available in Singles and Tag.')
                for i in path_changes.keys() & supported:
                    if effective[i-1]==0 and not any(r.path==i for r in rows):
                        raise ValueError(PATHS[i-1]+' has no '+MODES[mode]+' opponents. Populate its list before enabling the path.')
        if (FILES[0] in payloads or 6 in path_changes) and restore_survival.enabled(executable):
            problem=restore_survival.readiness(read(payloads.get(FILES[0],current.baseline[FILES[0]])),current.text.read(restore_survival.DIFFICULTY))
            if problem:raise ValueError(problem+' Hide the Pancrase path in Paths or Restore to save an unfinished list.')
        source=current.text;changes=dict(source.replacements)
        for n,data in payloads.items():
            item=prepare_replacement(source.document,n-1,data,mode='Store uncompressed',path='Survival Mode',game_format=source.game)
            previous=changes.get(n-1)
            if previous is not None:
                item=replace(previous,data=item.data,uncomp_size=item.uncomp_size,comp_flag=item.comp_flag,asset_data=item.asset_data,path=item.path)
            changes[n-1]=item
        edits,files={},{}
        if payloads:
            edits[source.iso_key]=ArchiveEdit(source.document,changes,source.game,None,source.baseline)
            files[source.iso_key]=build_archive(source.document,changes,source.game)
        if executable!=current.source.executable:files[current.source.executable_key]=FileReplacement(executable)
        return edits,files
