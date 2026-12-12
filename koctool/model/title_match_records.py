"""Rebased Title Match drafts; native histories and title identities stay intact."""
import struct
from koctool.model import title_match_settings as settings,restore_title_match
from koctool.model.restoration import Restoration
from koctool.model.edit_mode_assets import EditModeAssets
from koctool.model.survival_rules import ADDRESSES
from koctool.model.edit_text_catalogue import executable_offset
from koctool.projects.file_replacement import FileReplacement

class TitleMatchRecords:
    @classmethod
    def open(cls,path,edits,files,*,progress=None):
        source=Restoration.open(path,edits,files,progress=(lambda m,p:progress(m,p*.35)) if progress else None)
        if source.profile!='SLPM_656.02':raise ValueError('Title Match editing requires King of Colosseum II.')
        assets=EditModeAssets.open(path,edits,files,include_presets=False,progress=(lambda m,p:progress(m,35+p*.6)) if progress else None)
        return cls(source,assets)
    def __init__(self,source,assets):
        from koctool.model.match_rules_records import MatchRulesRecords
        self.rule_records=MatchRulesRecords(source)
        self.source=source;self.assets=assets;self.saved=settings.read(source.executable)
        self.values={k:list(v) for k,v in self.saved.items()};self.history=[]
        self.defaults=settings.defaults(source.executable)
        self.original_masks=settings.native_masks(True)
        def string(a):
            p=executable_offset(source.executable,a,1)
            return source.executable[p:source.executable.index(b'\0',p)].decode('cp932')
        self.choices=tuple(tuple(string(a) for a in options) for options in ADDRESSES)
        self.belt_names={int(row['source']):row['name'] for row in assets.category(19)}
        self.title_names=[self.belt_names.get(b,f'Title {i+1}') for i,b in enumerate(settings.defaults(source.executable)['belts'])]
        self.variants=tuple(struct.unpack('<H',settings.raw(source.executable,0x3A9A60+(p*7+t)*2,2))[0] for p,t in settings.IDENTITIES)
        self.tags=tuple(struct.unpack_from('<H',settings.NATIVE[0x3ABCE0],(p*7+t)*2)[0] for p,t in settings.IDENTITIES)
    @property
    def dirty(self):return self.rule_records.dirty or any(tuple(self.values[k])!=tuple(v) for k,v in self.saved.items())
    def remember(self):self.history.append({k:list(v) for k,v in self.values.items()});self.history=self.history[-30:]
    def undo(self):
        if self.history:self.values=self.history.pop()
    def set_many(self,key,changes):
        if any(self.values[key][i]!=v for i,v in changes.items()):
            self.remember()
            for i,v in changes.items():self.values[key][i]=v
    def promotion(self,rows,flag):
        if flag not in (0,2):raise ValueError('Choose an availability setting.')
        self.remember()
        for p in rows:
            self.values['promotions'][p]=flag
            if p==5 and flag==0 and not any(self.values['masks'][19:]):
                self.values['masks'][19:]=[1]*5
                from koctool.model import match_rules_native
                if self.rule_records.native['links'][35:40]==match_rules_native.defaults()['links'][35:40]:
                    for i,v in restore_title_match.RULES:self.values['rules'][150+i]=v
    def championship(self,rows,flag):self.set_many('masks',{i:self.original_masks[i] if flag==0 else 0 for i in rows})
    def belt_choices(self,rows):
        count=max((self.variants[i] for i in rows),default=1)
        return tuple(b for b in self.belt_names if all(b+j in self.belt_names for j in range(count)))
    def belt(self,rows,belt):
        rows=tuple(rows)
        if belt not in self.belt_choices(rows):raise ValueError('Choose an existing design with enough belt variants for these championships.')
        self.set_many('belts',{i:belt for i in rows})
    def reset_rows(self,kind,rows):
        self.remember()
        for i in rows:
            if kind=='promotions':self.values[kind][i]=self.defaults[kind][i]
            else:
                for key in ('belts','masks'):self.values[key][i]=self.defaults[key][i]
    def reset_rules(self,p):self.set_many('rules',{i:self.defaults['rules'][i] for i in range(p*30,p*30+30)})
    def stage(self,current,archive_edits):
        merged={k:list(v) for k,v in current.saved.items()}
        for key,old in self.saved.items():
            for i,(a,b) in enumerate(zip(old,self.values[key])):
                if a==b:continue
                if merged[key][i] not in (a,b):raise ValueError('This Title Match setting changed in another editor. Reset and reopen Title Match.')
                merged[key][i]=b
        edits,files={},{};exe=current.source.executable
        if merged['promotions'][5]==0 and not restore_title_match.enabled(exe):
            edits,files=current.source.stage({restore_title_match.KEY:True},archive_edits)
            exe=files[current.source.executable_key].data
        data={k:tuple(v) if k=='belts' else bytes(v) for k,v in merged.items()}
        exe=settings.configure(exe,data)
        if exe!=current.source.executable:files[current.source.executable_key]=FileReplacement(exe)
        if self.rule_records.dirty:
            import copy
            from dataclasses import replace
            from koctool.model.match_rules_records import MatchRulesRecords
            text=copy.copy(current.source.text)
            if text.iso_key in edits:text.install(edits[text.iso_key].replacements)
            live=MatchRulesRecords(replace(current.source,executable=exe,text=text))
            draft=self.rule_records
            # Enabling Pancrase here creates the old game's final overrides in
            # this same transaction. Rebase requested native links on those new
            # defaults, preserving the other four championships in copied sets.
            pan_links=[(p,t,draft.get('links','preset',p*7+t)) for p,t,name in draft.links if p==5 and draft.get('links','preset',p*7+t)!=draft.saved['links','preset',p*7+t]]
            if pan_links and not restore_title_match.enabled(current.source.executable) and restore_title_match.enabled(exe):
                draft=copy.copy(draft);draft.cells=dict(draft.cells);draft.saved=dict(draft.saved);draft.sets=list(draft.sets);draft.copy_sources=dict(draft.copy_sources);draft.history=[]
                for f in range(30):
                    k=('override:5','value',f)
                    if draft.cells[k]==draft.saved[k]:draft.cells[k]=live.cells[k]
                    draft.saved[k]=live.cells[k]
                for p,t,preset in pan_links:draft.set_link(p,t,preset)
            rule_edits,rule_files=draft.stage(live,archive_edits)
            edits.update(rule_edits);files.update(rule_files)
        return edits,files
