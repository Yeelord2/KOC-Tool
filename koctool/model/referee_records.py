"""Referee drafts rebased on the live project before saving.

KOC II can have six referees beyond its ten (model.referees): ``add`` appends him as a copy of another
referee's appearance, response time and nothing else; ``remove`` takes him away again. The lists (designs,
flags, parameters, names) are then one longer than the saved ones, and everything that compares a draft with
what is saved asks ``saved`` (None for a referee who is not in the project yet).
"""
from dataclasses import replace
from koctool.model import referees
from koctool.model.restoration import Restoration  # noqa: F401  (as before: the import order of the two)
from koctool.model.edit_mode_assets import EditModeAssets
from koctool.model.edit_presets import Appearance
from koctool.model.wrestler_records import WrestlerRecords

class RefereeRecords:
    modern=True
    @classmethod
    def open(cls,path,edits,files,*,progress=None):
        assets=EditModeAssets.open(path,edits,files,include_presets=False,progress=progress)
        records=cls(assets,assets)
        # The project the records were read from (the 3D preview and the Configuration-screen art read it too).
        records.iso,records.edits,records.files=path,edits,files
        return records
    def __init__(self,source,assets):
        self.source=source;self.assets=assets;self.text=source.text;self.profile=source.profile
        self.iso=self.edits=self.files=None
        self.modern=source.profile=="SLPM_656.02";self.backend=referees.for_profile(source.profile)
        self.stock=len(self.backend.DEFAULT_DESIGNS)        # the game's own referees
        designs,flags=self.backend.values(source.executable)
        self.saved_designs=designs;self.designs=list(designs)
        self.saved_flags=flags;self.flags=list(flags)
        self.names=tuple(self.backend.names(source.executable));self.saved_names=self.names
        self.native_flags=tuple(self.backend.native_flags(source.executable));self.saved_native=self.native_flags
        # An added referee has no design of the game's to go back to: his own, as saved.
        self.defaults=(*self.backend.DEFAULT_DESIGNS,*designs[self.stock:]);self.saved_defaults=self.defaults
        self.saved_rules=source.text.read(2410) if self.modern else b"";self.rules=self.saved_rules
        from koctool.model import referee_parameters
        self.saved_parameters=()
        if self.modern:
            values=tuple(referee_parameters.read(source.executable))
            self.saved_parameters=values[:len(designs)]+(referee_parameters.ADDED,)*(len(designs)-len(values))
        self.parameters=list(self.saved_parameters)
        self.saved_order = referees.match_order(source.executable) if self.modern else tuple(range(len(designs)))
        self.order = self.saved_order
        self.history=[]
    @property
    def dirty(self):return self.order!=self.saved_order or tuple(self.parameters)!=self.saved_parameters or tuple(self.designs)!=self.saved_designs or tuple(self.flags)!=self.saved_flags or self.rules!=self.saved_rules or self.names!=self.saved_names
    def remember(self):
        self.history.append((list(self.designs),list(self.flags),self.rules,list(self.parameters),self.names,self.native_flags,self.defaults,self.order));self.history=self.history[-30:]
    def undo(self):
        if self.history:self.designs,self.flags,self.rules,self.parameters,self.names,self.native_flags,self.defaults,self.order=self.history.pop()
    # ------------------------------------------------------------- an added referee
    def reorder(self, order):
        order = referees.checked_order(order, len(self.names))
        if self.order != order:
            self.remember()
            self.order = order

    def added(self,row):
        """Whether the referee is one added to the game's own."""
        return row>=self.stock
    def saved(self,row):
        """Whether the referee is in the project already (an added one is not, until applied)."""
        return row<len(self.saved_designs)
    @property
    def can_add(self):return self.modern and len(self.designs)<referees.LIMIT
    def add(self,source,name):
        """A new referee after the last: ``source``'s appearance and response time, available, named ``name``
        (for the tool's lists; the game shows the name picture). Returns his row."""
        if not self.can_add:raise ValueError(f'This game can have {referees.LIMIT} referees at the most.')
        name=''.join(name.split())
        data=name.encode('cp932')
        if not data or len(data)>=referees.NAME_ROOM:raise ValueError('Give the referee a name of up to eleven full-width characters.')
        self.remember()
        self.designs.append(self.designs[source]);self.flags.append(0);self.parameters.append(self.parameters[source])
        self.names=(*self.names,name);self.native_flags=(*self.native_flags,0);self.defaults=(*self.defaults,self.designs[source])
        self.order += (len(self.designs)-1,)
        return len(self.designs)-1
    def remove(self,row):
        """Take an added referee away again (the last one)."""
        if not self.added(row) or row!=len(self.designs)-1:raise ValueError('Only the referee added last can be removed.')
        self.remember()
        self.order = tuple(i for i in self.order if i != row)
        self.designs.pop();self.flags.pop();self.parameters.pop()
        self.names=self.names[:-1];self.native_flags=self.native_flags[:-1];self.defaults=self.defaults[:-1]
    # --------------------------------------------------------------------- drafts
    def appearance_data(self,row):return self.designs[row]
    def selection(self,row):return Appearance(self.names[row],1,0,0,self.designs[row],row,'Referees').selection(self.assets)
    def design(self,row,state):
        data=WrestlerRecords.appearance_bytes(self,row,state)
        data=bytes(v if i in self.backend.WRITTEN else self.designs[row][i] for i,v in enumerate(data))
        if data!=self.designs[row]:self.remember();self.designs[row]=data
    def reset(self):
        """Discard the unsaved draft without reopening archives or losing assets."""
        self.designs=list(self.saved_designs);self.flags=list(self.saved_flags)
        self.order=self.saved_order
        self.rules=self.saved_rules;self.parameters=list(self.saved_parameters);self.history.clear()
        self.names,self.native_flags,self.defaults=self.saved_names,self.saved_native,self.saved_defaults
    def default_parameter(self,row):
        from koctool.model import referee_parameters
        return referee_parameters.DEFAULTS[row] if row<len(referee_parameters.DEFAULTS) else referee_parameters.ADDED
    def parameter(self,row,value):
        from koctool.model import referee_parameters
        values=list(self.parameters);values[row]=value;referee_parameters.validate(values)
        if values!=self.parameters:self.remember();self.parameters=values
    def reset_parameters(self,row):
        self.parameter(row,self.default_parameter(row))
    def native_flag(self,row):
        """The stored value that means the game's own status: 255, or 0 (available) for an added referee."""
        return 0 if self.added(row) else 255
    def reset_design(self,row):
        if self.designs[row]!=self.defaults[row]:self.remember();self.designs[row]=self.defaults[row]
    def reset_selected(self,row):
        if self.designs[row]!=self.defaults[row] or self.flags[row]!=self.native_flag(row):
            self.remember();self.designs[row]=self.defaults[row];self.flags[row]=self.native_flag(row)
    def availability(self,rows,value):
        if value not in (0,1,2,255):raise ValueError('Choose an availability setting.')
        rows=tuple(rows)
        if any(self.added(i) and value==1 for i in rows):raise ValueError('An added referee is available or hidden; the game has no unlock for him.')
        wanted={i:(self.native_flag(i) if value==255 else value) for i in rows}
        if any(self.flags[i]!=v for i,v in wanted.items()):
            self.remember()
            for i,v in wanted.items():self.flags[i]=v
    def flag(self,row):return self.native_flags[row] if self.flags[row]==255 else self.flags[row]
    def pancrase(self,row):
        data=referees.set_pancrase_rules(self.rules,self.names[row])
        if data!=self.rules:self.remember();self.rules=data
    def stage(self,current):
        from koctool.projects.file_replacement import FileReplacement
        from koctool.projects.project_replacements import ArchiveEdit
        from koctool.archive.archive_injection import prepare_replacement,build_archive
        designs=[];flags=[]
        for i in range(len(self.designs)):
            if not (self.saved(i) and current.saved(i)):        # a referee added here: as drafted
                designs.append(self.designs[i]);flags.append(self.flags[i]);continue
            data=bytearray(current.designs[i])
            for j,(old,new) in enumerate(zip(self.saved_designs[i],self.designs[i])):
                if old==new:continue
                if data[j] not in (old,new):raise ValueError('This referee design changed in another editor. Reset and reopen Referees.')
                data[j]=new
            designs.append(bytes(data));flag=current.flags[i]
            if self.flags[i]!=self.saved_flags[i]:
                if flag not in (self.saved_flags[i],self.flags[i]):raise ValueError('This referee flag changed in another editor.')
                flag=self.flags[i]
            flags.append(flag)
        if self.modern:
            from koctool.model import referee_sheet
            entry = self.backend.portrait_sheet(current.source.executable) if len(designs) >= 12 else None
            if len(designs) > 12 and entry is None:
                entry = referee_sheet.entry_for(current.text)
            exe=self.backend.configure(current.source.executable,designs,flags,self.names[self.stock:],self.order,entry)
        else:exe=self.backend.configure(current.source.executable,designs,flags)
        if self.modern:
            from koctool.model import referee_parameters
            values=[]
            for i,new in enumerate(self.parameters):
                if not (self.saved(i) and i<len(current.parameters)):values.append(new);continue
                value,old=current.parameters[i],self.saved_parameters[i]
                if old!=new:
                    if value not in (old,new):raise ValueError('This referee parameter changed in another editor.')
                    value=new
                values.append(value)
            exe=referee_parameters.configure(exe,values)
        edits,files={},{}
        if exe!=current.source.executable:files[current.source.executable_key]=FileReplacement(exe)
        if self.rules!=self.saved_rules:
            # Only referee values are owned here; preserve all other live options.
            old=self.saved_rules.splitlines(keepends=True);new=self.rules.splitlines(keepends=True);now=current.rules.splitlines(keepends=True)
            if len(now)!=150:raise ValueError('The Survival rules changed format.')
            for j in range(24,150,30):
                a=old[j].partition(b'\t')[0];b=new[j].partition(b'\t')[0];c,sep,rest=now[j].partition(b'\t')
                if a!=b:
                    if c not in (a,b):raise ValueError('The Pancrase referee assignment changed in another editor.')
                    now[j]=b+sep+rest
            source=current.text;data=b''.join(now);changes=dict(source.replacements)
            item=prepare_replacement(source.document,2409,data,mode='Store uncompressed',path='Referee Editor',game_format=source.game)
            if 2409 in changes:item=replace(changes[2409],data=item.data,uncomp_size=item.uncomp_size,comp_flag=item.comp_flag,asset_data=item.asset_data,path=item.path)
            changes[2409]=item
            edits[source.iso_key]=ArchiveEdit(source.document,changes,source.game,None,source.baseline)
            files[source.iso_key]=build_archive(source.document,changes,source.game)
        return edits,files
