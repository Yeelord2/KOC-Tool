"""Stable names, affiliations and member order in native roster databases.

II: descriptor +0x0B / +0x0C (EE 0x116FE4 / 0x116FE8).
Red/Green: profile +0x34 and the first halfword of array 13's four-byte
records (Red EE 0x17BB90/94; Green EE 0x18032C–0x180348).
Match Maker: file2010 eight-byte entries, parent at +2, subgroup at +3.
"""
from dataclasses import dataclass
import struct

from koctool.model.edit_presets import SPECS, string, wrestler_name
from koctool.model.legacy_scenarios import LABELS as SCENARIO_LABELS
from koctool.model.edit_text import game_name as fullwidth_name
from koctool.model.edit_text_catalogue import replace_fixed, encoded_text
from koctool.model.wrestler_records import II_BANKS, STRIDES
from koctool.model.wrestler_match_maker import read_scenarios


@dataclass(frozen=True)
class StableBank:
    file: int
    names_file: int
    label: str
    scenario: int | None = None

    @property
    def key(self):return self.file, self.scenario


@dataclass(frozen=True)
class Stable:
    id: int
    name: str
    order: int
    reserved: bool = False
    logo: int = 0
    availability: int | None = None


@dataclass(frozen=True)
class Member:
    id: int
    name: str
    stable: int
    slot: int
    order_offset: int
    parent: int | None = None
    availability_id: int | None = None


def rename_stable_files(read, number, identity, value, modern, *, fullwidth=True):
    """Rename one native stable, including Match Maker's name-based lookups.

    The MM parser copies each lookup key into a 32-byte buffer. Its name
    limit is therefore 31 bytes, even though the affiliation table allows 36.
    Replace only the first TSV column, retaining all gameplay values/endings.
    """
    stride, capacity = (40, 37) if modern else (48, 40)
    data = read(number)
    if len(data)<16 or (len(data)-16)%stride or not 0<=identity<(len(data)-16)//stride:
        raise ValueError('Invalid promotion-name record.')
    p = 16 + identity*stride
    old = data[p:p+capacity].split(b'\0',1)[0].decode('cp932')
    if value == old:return {}
    if fullwidth:value = fullwidth_name(value)
    if not value.strip() or any(c in value for c in '\0\r\n\t'):
        raise ValueError('Enter a promotion name on a single line.')
    new_bytes = encoded_text(value, old, 31 if modern and number==2021 else capacity-1)
    files = {number:replace_fixed(data,p,capacity,value)}
    if modern and number==2021:
        other_names = [data[q:q+capacity].split(b'\0',1)[0].decode('cp932')
                       for q in range(16,len(data),stride) if q!=p]
        if value in other_names:raise ValueError('Match Maker promotion names must be unique.')
        old_bytes = old.encode('cp932')
        for file in range(2798,2806):
            source = read(file)
            lines = source.splitlines(keepends=True)
            updated = []
            for line in lines:
                stop = next((i for i,b in enumerate(line) if b in (0,9,10,13)),len(line))
                updated.append(new_bytes+line[stop:] if line[:stop]==old_bytes else line)
            output = b''.join(updated)
            if output != source:files[file] = output
    return files


class StableRecords:
    def __init__(self, source):
        self.source = source
        self.modern = source.profile=='SLPM_656.02'
        self.drafts = {}
        self.history = []
        self.revision = 0
        # files new to the archive (appended): {file number: (its group count, its file name)} (the added
        # promotion logos' runs, promotion_logos.LogoBank: a group's first file counts its members)
        self.layout = {}
        if self.modern:
            self.banks = [StableBank(2000,2001,'Regular roster')]
            self.banks += [StableBank(2010,2021,f'Match Maker · Scenario {i+1}',i)
                           for i in range(len(read_scenarios(self.read(2010))))]
            self.banks += [StableBank(n,II_BANKS[n][1],label) for n,label in (
                (2019,'Match Maker · Base roster'), (2020,'Survival Road'),
                (2006,'Sample wrestlers'), (2003,'Stored copy · Match Maker (no roster use found)'),
                (2005,'Stored copy · Survival Road (no roster use found)'),
                (2017,'Stored copy · Regular roster (no roster use found)'))]
        else:
            green = source.profile=='SLPM_652.06'
            files = SPECS[source.profile]
            self.banks = [StableBank(n,(8 if green else 7) if i==0 else (37 if green else 31),
                                    'Regular roster' if i==0 else SCENARIO_LABELS[source.profile][n])
                          for i,n in enumerate(files)]

    def read(self, number):return self.drafts[number] if number in self.drafts else self.source.read(number)

    @property
    def dirty(self):return bool(self.drafts)

    def _stored(self, number):
        """The file as the project holds it; None for one new to the archive (not stored yet)."""
        try:return self.source.read(number)
        except (IndexError,KeyError,ValueError):return None

    def apply(self, files):
        draft = dict(self.drafts)
        for number,data in files.items():
            if data==self._stored(number):draft.pop(number,None)
            else:draft[number]=data
        if draft==self.drafts:return False
        self.history.append(self.drafts)
        self.history=self.history[-30:]
        self.drafts=draft;self.revision+=1
        return True

    def undo(self):
        if not self.history:return False
        self.drafts=self.history.pop();self.revision+=1
        return True

    def reset(self):
        self.drafts={};self.history=[];self.revision+=1

    def stables(self, bank):
        data=self.read(bank.names_file)
        stride,size=(40,37) if self.modern else (48,40)
        if len(data)<16 or (len(data)-16)%stride:raise ValueError('Invalid promotion-name table.')
        return tuple(Stable(i,string(data[p:p+size]),data[p+38] if self.modern else struct.unpack_from('<H',data,p+42)[0],
                            self.modern and data[p+39]==3,
                            data[p+37] if self.modern else struct.unpack_from('<H',data,p+40)[0],
                            data[p+39] if self.modern else struct.unpack_from('<H',data,p+44)[0])
                     for i,p in enumerate(range(16,len(data),stride)))

    def set_availability(self,bank,identity,value):
        if not 0<=identity<len(self.stables(bank)):raise ValueError('Choose a promotion.')
        current=self.stables(bank)[identity].availability
        from koctool.model.availability_values import valid_flag
        # Same rule as the Edit Mode availability panel: always/hidden flags,
        # the stored value, or a verified game-unlock ID for this game.
        if not valid_flag(self.source.profile,value,1 if self.modern else 2,(current,)):
            raise ValueError('Choose a known promotion availability value.')
        data=bytearray(self.read(bank.names_file))
        if self.modern:data[16+identity*40+39]=value
        else:struct.pack_into('<H',data,16+identity*48+44,value)
        return self.apply({bank.names_file:bytes(data)})

    def set_logo(self, bank, identity, logo):
        from koctool.model.promotion_logos import SPECS as LOGOS,logo_bank
        spec=LOGOS[self.source.profile]
        if not 0<=identity<len(self.stables(bank)):raise ValueError('Choose a promotion.')
        retired = self._retired(self.stables(bank))
        if retired is not None and identity == retired.id and logo != retired.logo:
            raise ValueError('The Retired group keeps its special logo marker so the game table can be identified safely.')
        if logo not in (getattr(self,'logos',None) or logo_bank(self.source)).choices():raise ValueError('Choose one of this game’s promotion logos.')
        data=bytearray(self.read(bank.names_file))
        p=16+identity*spec.stride+spec.offset
        data[p:p+spec.size]=logo.to_bytes(spec.size,'little')
        return self.apply({bank.names_file:bytes(data)})

    # KOC II's 引退 (retired) group: availability 4. The game's menu-order pass at load (EE 0x116E24-0x116F2C)
    # skips the table's LAST row and gives any earlier row whose order code is not below the count of the others
    # the first free code. It is written for 引退 in the last row with the highest code: with another row last
    # (or 引退 moved up the order), 引退 is renumbered onto that row's code, the two share one menu entry and
    # its member list wraps round (a promotion's wrestlers listed twice). So 引退 stays last, in both senses.
    RETIRED = 4

    def _retired(self, stables):
        if not self.modern:
            return None
        # The marker is excluded from the normal logo picker. It still identifies
        # this group after its name is translated or its availability is hidden.
        from koctool.model.promotion_logos import SPECS as LOGOS
        marked = [s for s in stables if s.logo == LOGOS[self.source.profile].count]
        if len(marked) == 1:
            return marked[0]
        return next((s for s in stables if s.availability == self.RETIRED), None)

    def retired_last(self, bank):
        """Whether 引退 is where KOC II expects it: the last row, last in the menu order."""
        stables = self.stables(bank)
        retired = self._retired(stables)
        return retired is None or (retired.id == len(stables) - 1 and retired.order == len(stables) - 1)

    def _rosters(self, bank):
        """The wrestler databases whose promotion bytes index ``bank``'s promotion table (stored copies follow
        their regular files and scenarios use order codes, so neither is listed)."""
        from koctool.model.stored_copies import HIDDEN_FILES
        return sorted({b.file for b in self.banks if b.names_file == bank.names_file and b.scenario is None
                       and not (self.modern and b.file in HIDDEN_FILES)})

    def _renumber(self, bank, rows, mapping):
        """Write the promotion table as ``rows`` and re-point every wrestler's promotion byte through
        ``mapping`` (old ID → new ID) in the databases that use the table."""
        stride = 40 if self.modern else 48
        data = bytearray(self.read(bank.names_file)[:16]) + b''.join(bytes(row) for row in rows)
        struct.pack_into('<I', data, 0, len(rows) if self.modern else len(rows) * stride)
        files = {bank.names_file: bytes(data)}
        moved = {old: new for old, new in mapping.items() if old != new}
        if moved and self.modern:
            for number in self._rosters(bank):
                raw = bytearray(self.read(number))
                for i in range(struct.unpack_from('<I', raw)[0]):
                    p = 16 + i * 64 + 11
                    if raw[p] in moved:
                        raw[p] = moved[raw[p]]
                files[number] = bytes(raw)
        elif moved:
            # Red / Green: the promotion byte of each wrestler's two profile copies (arrays 1 and 2, +0x34; the
            # roster's members, as members() / move() read them: array 2's two records past them hold 0xBA there)
            for number in self._rosters(bank):
                counts, pos = self._legacy_positions(StableBank(number, bank.names_file, ''))
                raw = bytearray(self.read(number))
                for array in (1, 2):
                    for i in range(counts[13]):
                        p = pos[array] + i * 158 + 0x34
                        if raw[p] in moved:
                            raw[p] = moved[raw[p]]
                files[number] = bytes(raw)
        return self.apply(files)

    def _users(self, bank, identity):
        """The wrestlers still filed under promotion ``identity`` in the rosters that use ``bank``'s table:
        [(roster file, wrestler ID)]."""
        found = []
        for number in self._rosters(bank):
            raw = self.read(number)
            if self.modern:
                found += [(number, i) for i in range(struct.unpack_from('<I', raw)[0]) if raw[16 + i * 64 + 11] == identity]
            else:
                counts, pos = self._legacy_positions(StableBank(number, bank.names_file, ''))
                found += [(number, i) for i in range(counts[13])
                          if any(raw[pos[array] + i * 158 + 0x34] == identity for array in (1, 2))]
        return found

    def remove_stable(self, bank, identity):
        """Take promotion ``identity`` out of the table: the inverse of add_stable, for a promotion the project
        added (the user, 2026-10-23: "users can remove a newly added promotion"). The promotions after it move up
        one ID and their wrestlers with them, the menu order closes up (KOC II's 引退 stays the last row with the
        highest code, see RETIRED), the header counts one row less. Its wrestlers must have gone first."""
        stables = self.stables(bank)
        if not 0 <= identity < len(stables):
            raise ValueError('Choose a promotion.')
        retired = self._retired(stables)
        if retired is not None and identity == retired.id:
            raise ValueError('引退 (the retired group) cannot be taken out: the game expects it in the last row.')
        if self._users(bank, identity):
            raise ValueError(f'{stables[identity].name.strip() or "This promotion"} still has wrestlers: trade them '
                             'to another promotion first.')
        stride = 40 if self.modern else 48
        data = self.read(bank.names_file)
        rows = [bytearray(data[16 + s.id * stride:16 + (s.id + 1) * stride]) for s in stables]
        gone = stables[identity].order
        for s in stables:                            # (the menu order closed up: every code after its one, one less)
            if s.id != identity and s.order > gone:
                if self.modern:
                    rows[s.id][38] = s.order - 1
                else:
                    struct.pack_into('<H', rows[s.id], 42, s.order - 1)
        del rows[identity]
        mapping = {s.id: s.id - (s.id > identity) for s in stables if s.id != identity}
        return self._renumber(bank, rows, mapping)

    def repair_retired(self, bank):
        """Put 引退 back in the last row with the highest order code (see RETIRED): the rows after it move up
        one ID, the others keep their relative menu order, and wrestlers follow their promotions."""
        if self.retired_last(bank):
            return False
        stables = self.stables(bank)
        retired = self._retired(stables)
        data = self.read(bank.names_file)
        rows = {s.id: bytearray(data[16 + s.id * 40:16 + (s.id + 1) * 40]) for s in stables}
        ids = [s.id for s in stables if s.id != retired.id] + [retired.id]
        mapping = {old: new for new, old in enumerate(ids)}
        others = sorted((s for s in stables if s.id != retired.id), key=lambda s: (s.order, s.id))
        for code, s in enumerate(others):
            rows[s.id][38] = code
        rows[retired.id][38] = len(stables) - 1
        return self._renumber(bank, [rows[old] for old in ids], mapping)

    def add_stable(self, bank):
        """Add a promotion and return its ID. The row starts as a copy of a created-promotion slot (KOC II's
        reserved 新規団体 rows) or, without one, the last row, made available and placed last in the menu order.
        KOC II: it goes in just before 引退, which must stay the last row (see RETIRED) — the new promotion takes
        the ID 引退 had, 引退 and its wrestlers move down one; every other promotion keeps its ID. Red / Green:
        the next row. The header counts rows (II) or bytes (Red / Green)."""
        self.repair_retired(bank)
        stables = self.stables(bank)
        stride = 40 if self.modern else 48
        data = self.read(bank.names_file)
        rows = [bytearray(data[16 + s.id * stride:16 + (s.id + 1) * stride]) for s in stables]
        template = next((s for s in stables if s.reserved), stables[-1])
        row = bytearray(rows[template.id])
        count = len(stables)
        retired = self._retired(stables)
        if retired is not None:
            row[38], row[39] = count - 1, 0          # the place 引退 had in the order; always available
            rows[retired.id][38] = count             # 引退: still last
            rows.insert(retired.id, row)
            mapping = {s.id: s.id for s in stables}
            mapping[retired.id] = count
            self._renumber(bank, rows, mapping)
            return count - 1
        if self.modern:
            row[38], row[39] = count, 0
        else:
            struct.pack_into('<HH', row, 42, count, 0)
        self._renumber(bank, rows + [row], {})
        return count

    def _scenario_stables(self, bank):
        stables=self.stables(bank)
        if sorted(s.order for s in stables)!=list(range(len(stables))):
            raise ValueError('Match Maker has invalid promotion order values. Restore its promotion table first.')
        return {s.order:s.id for s in stables}

    def move_promotion(self, bank, stable, position):
        """Change display order without moving name rows or wrestler records.

        Match Maker scenario affiliations use the promotion's order code, so
        remap both affiliation bytes in every scenario sharing file2021.
        """
        stables=self.stables(bank)
        if sorted(s.order for s in stables)!=list(range(len(stables))):
            raise ValueError('Promotion order values must be unique and consecutive before reordering.')
        ordered=sorted(stables,key=lambda s:s.order)
        if stable not in {s.id for s in stables} or not isinstance(position,int) or not 0<=position<len(stables):
            raise ValueError('Choose a promotion and a valid destination position.')
        retired=self._retired(stables)
        if retired is not None and ordered[-1].id==retired.id:
            # 引退 stays last in the menu order (see RETIRED): it does not move, and nothing goes after it.
            # (Leaving it where it is must pass: replaying a saved order names every promotion, 引退 included.)
            if stable==retired.id:
                if position==len(stables)-1:return False
                raise ValueError('引退 (the retired group) stays last: the game expects it at the end of the list.')
            position=min(position,len(stables)-2)
        old=next(i for i,s in enumerate(ordered) if s.id==stable)
        if old==position:return False
        ordered.insert(position,ordered.pop(old))
        new_codes={s.id:i for i,s in enumerate(ordered)}
        stride,offset,size=(40,38,1) if self.modern else (48,42,2)
        names=bytearray(self.read(bank.names_file))
        for s in stables:
            p=16+s.id*stride+offset
            names[p:p+size]=new_codes[s.id].to_bytes(size,'little')
        files={bank.names_file:bytes(names)}
        if self.modern and bank.names_file==2021:
            data=bytearray(self.read(2010));scenarios=read_scenarios(data)
            remap={s.order:new_codes[s.id] for s in stables}
            for p in range(16+len(scenarios)*8,len(data),8):
                for offset in (2,3):
                    if data[p+offset] not in remap:
                        raise ValueError('Match Maker membership refers to an unavailable promotion.')
                    data[p+offset]=remap[data[p+offset]]
            files[2010]=bytes(data)
        return self.apply(files)

    def assignable_stables(self, bank):
        stables=[s for s in self.stables(bank) if s.name and not s.reserved]
        if bank.scenario is not None:
            keys={line.split(b'\t',1)[0].rstrip(b'\r\n\0').decode('cp932')
                  for line in self.read(2799+bank.scenario).splitlines(keepends=True)}
            stables=[s for s in stables if s.name in keys]
        return tuple(sorted(stables,key=lambda s:(s.order,s.id)))

    @staticmethod
    def _modern_name(raw,p):
        return wrestler_name(string(raw[p+4:p+19]),string(raw[p+19:p+40]),bool(raw[p+0x7A]&4),raw[p+0x7A]&3)

    def _legacy_positions(self, bank):
        counts=struct.unpack_from('<15H',self.read(bank.file+1))
        if sum(c*s for c,s in zip(counts,STRIDES))!=len(self.read(bank.file)):
            raise ValueError('Invalid wrestler database size.')
        if counts[13]!=counts[14] or counts[13]>min(counts[0],counts[1],counts[2]):
            raise ValueError('Invalid wrestler order-array size.')
        return counts,tuple(sum(c*s for c,s in zip(counts[:i],STRIDES[:i])) for i in range(15))

    def members(self, bank):
        raw=self.read(bank.file);members=[]
        if bank.scenario is not None:
            scenarios=read_scenarios(raw)
            names={m.id:m.name for m in self.members(StableBank(2019,2021,'Match Maker'))}
            codes=self._scenario_stables(bank);slots={}
            first=struct.unpack_from('<I',raw,16+bank.scenario*8+4)[0]
            for i,m in enumerate(scenarios[bank.scenario]):
                if m.roster not in names or m.subgroup not in codes or m.promotion not in codes:
                    raise ValueError('Match Maker membership refers to an unavailable wrestler or promotion.')
                stable=codes[m.subgroup];slot=slots.get(stable,0);slots[stable]=slot+1
                members.append(Member(m.roster,names[m.roster],stable,slot,16+len(scenarios)*8+(first+i)*8,codes[m.promotion]))
        elif self.modern:
            count,total=struct.unpack_from('<2I',raw);start=16+count*64
            if start+total*0x8ED!=len(raw):raise ValueError('Invalid wrestler database size.')
            for i in range(count):
                p=16+i*64;record=struct.unpack_from('<H',raw,p+2)[0]
                if record>=total:raise ValueError('Invalid wrestler appearance pointer.')
                members.append(Member(i,self._modern_name(raw,start+record*0x8ED),raw[p+11],struct.unpack_from('<H',raw,p+12)[0],p+12))
        else:
            counts,pos=self._legacy_positions(bank)
            for i in range(counts[13]):
                p=i*116;offset=pos[13]+i*4
                name=wrestler_name(string(raw[p+72:p+88]),string(raw[p+88:p+112]),
                                  struct.unpack_from('<H',raw,p+112)[0],struct.unpack_from('<H',raw,p+114)[0])
                members.append(Member(i,name,raw[pos[1]+i*158+0x34],struct.unpack_from('<H',raw,offset)[0],offset,
                                      availability_id=struct.unpack_from('<h',raw,offset+2)[0]))
        stable_count=len(self.stables(bank))
        invalid = next((m for m in members if m.stable >= stable_count), None)
        if invalid is not None:
            raise ValueError(f'Wrestler affiliation is outside the promotion table: {bank.label}, wrestler '
                             f'{invalid.id:04X}, promotion {invalid.stable:04X}. '
                             f'Promotion table file{bank.names_file} has {stable_count} rows.')
        return tuple(members)

    def group(self, bank, stable):
        return sorted((m for m in self.members(bank) if m.stable==stable),key=lambda m:(m.slot,m.id))

    def rename(self, bank, stable, value):
        return self.apply(rename_stable_files(self.read,bank.names_file,stable,value,self.modern))

    def move(self, bank, wrestler, stable, position, *, parent=None):
        """Insert a member and rewrite only affected groups' order fields.

        Moving a member moves their whole scenario entry, preserving its other
        four gameplay bytes. Normal roster records/appearance data never move.
        """
        members=self.members(bank);by_id={m.id:m for m in members}
        if wrestler not in by_id:raise ValueError('Select a wrestler in this database.')
        selected=by_id[wrestler]
        if stable not in {s.id for s in self.assignable_stables(bank)}:
            raise ValueError('That promotion is reserved or unavailable in this scenario.')
        target=self.group(bank,stable);old_position=next((i for i,m in enumerate(target) if m.id==wrestler),None)
        target=[m for m in target if m.id!=wrestler]
        if not isinstance(position,int) or not 0<=position<=len(target):
            raise ValueError(f'Position must be between 0 and {len(target)} (0 is first).')
        if bank.scenario is not None:
            parent=selected.parent if parent is None else parent
            if parent not in {s.id for s in self.assignable_stables(bank)}:
                raise ValueError('That parent promotion is unavailable in this scenario.')
        if selected.stable==stable and old_position==position and (bank.scenario is None or selected.parent==parent):return False
        target.insert(position,selected)
        raw=bytearray(self.read(bank.file))
        if bank.scenario is not None:
            codes={identity:code for code,identity in self._scenario_stables(bank).items()}
            raw[selected.order_offset+2]=codes[parent];raw[selected.order_offset+3]=codes[stable]
            # Retain the global interleaving with other groups. Only target
            # group's occupied entry positions are reused, including the move.
            positions=sorted(m.order_offset for m in members if m.stable==stable or m.id==wrestler)
            entries={m.id:bytes(raw[m.order_offset:m.order_offset+8]) for m in target}
            for p,m in zip(positions,target):raw[p:p+8]=entries[m.id]
        else:
            for i,m in enumerate(target):struct.pack_into('<H',raw,m.order_offset,i)
            if selected.stable!=stable:
                for i,m in enumerate(m for m in self.group(bank,selected.stable) if m.id!=wrestler):
                    struct.pack_into('<H',raw,m.order_offset,i)
                if self.modern:raw[16+wrestler*64+11]=stable
                else:
                    _,pos=self._legacy_positions(bank)
                    for array in (1,2):raw[pos[array]+wrestler*158+0x34]=stable
        return self.apply({bank.file:bytes(raw)})

    def stage(self):
        from koctool.archive.archive_injection import prepare_replacement,build_archive
        changes=dict(self.source.replacements)
        for n,data in self.drafts.items():
            changes[n-1]=prepare_replacement(self.source.document,n-1,data,mode='Match original',
                path=f'Promotion editor: file{n}',game_format=self.source.game)
            previous=self.source.replacements.get(n-1)
            from dataclasses import replace
            if previous and previous.creation:
                changes[n-1]=replace(changes[n-1],creation=previous.creation)
            if n-1>=len(self.source.document.entries):
                # (an appended file keeps its group count and name; a new one takes the layout's)
                group,name=self.layout.get(n,(previous.append_group,previous.filename) if previous else (1,''))
                changes[n-1]=replace(changes[n-1],append_group=group,filename=name or f'file{n-1:04X}.bin')
        for n,(group,name) in self.layout.items():
            previous=changes.get(n-1)
            if previous is not None and previous.append_group!=group:
                from dataclasses import replace
                changes[n-1]=replace(previous,append_group=group)
        return changes,build_archive(self.source.document,changes,self.source.game)
