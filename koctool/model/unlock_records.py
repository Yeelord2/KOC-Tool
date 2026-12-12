"""Unlock IDs and the project content known to reference each native gate."""
from dataclasses import dataclass
from pathlib import Path
import struct
from koctool.iso.inventory_reader import IsoImage
from koctool.model.edit_text import EditText
from koctool.model.stable_records import StableRecords
from koctool.model import game_unlocks
from koctool.projects.file_replacement import FileReplacement

@dataclass(frozen=True)
class UnlockRow:
    id:int
    name:str
    groups:str
    content:tuple
    editable:bool


class UnlockRecords:
    @classmethod
    def open(cls,path,edits,files,*,progress=None):
        if progress:progress("Reading unlock flags and menu archive…",5)
        self=cls()
        with IsoImage(path) as iso:
            self.profile=iso.serial;self.text=EditText.open(iso,edits,files)
            entry=next(e for e in iso.entries if e.name==iso.serial);self.key=entry.path
            value=files.get(self.key)
            self.executable=value.to_bytes() if hasattr(value,'to_bytes') else Path(value).read_bytes() if value else iso.read_entry(entry)
        self.selected=game_unlocks.selected(self.executable,self.profile)
        if progress:progress("Finding content associated with each unlock…",75)
        self.rows=self.catalogue()
        if progress:progress("Preparing unlock table…",97)
        return self

    def catalogue(self):
        text=self.text;modern=self.profile=='SLPM_656.02';count=game_unlocks.SPECS[self.profile][2]
        uses={i:set() for i in range(count)}
        def add(flag,group,name):
            if flag in uses:uses[flag].add((group,name))
        from koctool.viewers.part_list_panel import part_sections
        titles={cat:title for _,tabs in part_sections(modern) for cat,title in tabs};titles.update({0:'Heads',15:'Entrance Heads'})
        for cat,rows in text.categories.items():
            for row in rows:
                flag=struct.unpack_from('<H',text.data,row['offset']+(26 if modern else 50))[0]
                add(flag,titles.get(int(cat),f'Parts {int(cat):04X}'),f"{row['source']:04X} - {row['name']}")
        store=StableRecords(text)
        seen=set()
        for bank in store.banks:
            if bank.names_file not in seen:
                for r in store.stables(bank):add(r.availability,'Promotions',f'{bank.label}: {r.name}')
                seen.add(bank.names_file)
            if bank.scenario is not None:continue
            raw=store.read(bank.file)
            for m in store.members(bank):
                flag=raw[16+m.id*64+16] if modern else m.availability_id
                add(flag,'Wrestlers',f'{bank.label}: {m.id:04X} - {m.name}')
        if modern:
            raw=text.read(1453)
            for p in range(0,len(raw)-127,128):
                flag=struct.unpack_from('<H',raw,p+124)[0]
                if flag==9999:break
                name=raw[p:p+40].split(b'\0')[0].decode('cp932')
                add(flag,'Edit Mode samples',name)
            # The game's Move Edit gates each move by an unlock (file 2009 +11, move_availability): the 17 that
            # ID 0002 hides (it is never earned).
            from koctool.model import move_availability
            moves=text.read(move_availability.FILE);groups,total,size=struct.unpack_from('<3I',moves)
            start=16+groups*8;pool=len(moves)-size
            for record,flag in move_availability.gates(moves).items():
                at=pool+struct.unpack_from('<I',moves,start+record*12)[0]
                name=moves[at:moves.index(b'\0',at)].decode('cp932','replace') or '－'
                add(flag,'Moves',f'{record:04X} - {name}')
            # Native initialization copies these persistent gates to menu gates.
            from koctool.model.edit_text_catalogue import executable_offset
            a0=source=None
            for address in range(0x100C80,0x101018,4):
                w=struct.unpack_from('<I',self.executable,executable_offset(self.executable,address,4))[0]
                if w>>26==9 and w>>21&31==0 and w>>16&31==4:a0=w&65535
                if w>>26==3:
                    target=(w&0x3ffffff)<<2
                    delay=struct.unpack_from('<I',self.executable,executable_offset(self.executable,address+4,4))[0]
                    if delay>>26==9 and delay>>21&31==0 and delay>>16&31==4:a0=delay&65535
                    if target==0x116910:source=a0
                    elif target==0x116928 and source in uses and a0 in uses:uses[source].update(uses[a0])
        result=[]
        for i in range(count):
            title=('Available' if i in (0,1) else 'Hidden' if i==2 or (modern and i in (3,5)) else f'Unlock {i:04X}')
            if self.profile=='SLPM_652.06' and i==64:
                title='Combine Red and Green discs'
                add(i,'Combined discs','Native combined-disc menu and content checks')
                add(i,'Venues','Exhibition venue choices 0000 and 0005')
                add(i,'Ring Designs','0001-0006: New Japan designs, All Japan, Pancrase and BLADE')
                add(i,'Trial Road','Red-disc routes and options controlled by the combined-disc state')
                add(i,'Wrestlers','Preserve all Red-disc roster records, including the four Freelance wrestlers')
            content=tuple(sorted(uses[i]));groups=', '.join(sorted({g for g,n in content}))
            result.append(UnlockRow(i,title,groups or 'Not yet identified',content,game_unlocks.editable(self.profile,i)))
        return tuple(result)

    def stage(self,values):
        executable=game_unlocks.set_selected(self.executable,self.profile,values)
        if self.profile=='SLPM_652.06':
            from koctool.model.green_roster_availability import configure
            executable=configure(executable,self.text.read(8))
        return FileReplacement(executable)

    def part_masks(self,values):
        """Restore compatibility independently of the project-wide unlock choices."""
        from types import SimpleNamespace
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model import part_availability as parts
        c=EditTextCatalogue(SimpleNamespace(profile=self.profile,text=self.text,executable=self.executable,
            category=lambda cat:self.text.categories.get(str(cat),[])))
        gates=game_unlocks.effective_gates(self.executable,self.profile,values)
        changes=parts.compatibility_repairs(c);open_heads=False
        for cat,rows in self.text.categories.items():
            cat=int(cat)
            for index,row in enumerate(rows):
                if parts.protected(cat,row,c.modern):continue
                maskref,flagref=parts.refs(c,cat,index);flag=c.read(flagref)
                if flag not in gates:continue
                if not c.read(maskref) and row['name'].strip():changes[maskref]=parts.enabled_mask(c,cat,index,0)
                if c.modern and cat==0 and row['subgroup']==5:open_heads=True
        return c,changes,open_heads

    def stage_parts(self,values):
        """Archive repairs plus whether the hidden Face category must open.

        stage_many may itself open the category for repaired Mystery rows
        (including entrance heads, category 15). Its only executable change is
        that idempotent gate, so report it through open_heads rather than
        discarding it; callers apply it to the final unlock executable.
        """
        c,changes,open_heads=self.part_masks(values)
        replacements,plan,executable=c.stage_many(changes)
        if executable is not None and executable!=self.executable:
            from koctool.model.head_categories import open_category
            if open_category(self.executable)!=executable:
                raise ValueError('Unlock compatibility repairs changed the executable unexpectedly.')
            open_heads=True
        return replacements,plan,open_heads

    def stage_all(self,values):
        """One transaction: (executable replacement, archive replacements, archive plan).

        The archive values are None when no compatibility repair is needed.
        """
        replacement=self.stage(values)
        changes,plan,open_heads=self.stage_parts(values)
        if open_heads and self.profile=='SLPM_656.02':
            from koctool.model.head_categories import open_category
            replacement=FileReplacement(open_category(replacement.data))
        return replacement,(changes if plan is not None else None),plan
