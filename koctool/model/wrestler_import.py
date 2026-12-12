"""Whole-wrestler dependency review and atomic roster import proposals.

A proposal owns independent archive/ELF snapshots. Nothing is installed until
all dependencies have passed and the caller accepts that exact proposal.
"""
import copy
import hashlib
import struct
import unicodedata
from dataclasses import dataclass,field,replace
from threading import Event
from koctool.model.wrestler_records import WrestlerRecords,MODERN
from koctool.model.wrestler_import_assets import AppearanceTransfer
from koctool.archive.archive_injection import prepare_replacement,build_archive
from koctool.projects.project_replacements import ArchiveEdit


def normal(value):return unicodedata.normalize('NFKC',value).strip().casefold()


@dataclass
class Source:
    assets:object
    path:str
    edits:dict=field(default_factory=dict)
    files:dict=field(default_factory=dict)


@dataclass(frozen=True)
class Dependency:
    category:str
    source:int|None
    name:str
    action:str
    destination:int|None
    detail:str


@dataclass
class Proposal:
    name:str
    dependencies:list=field(default_factory=list)
    updates:list=field(default_factory=list)
    executable:bytes|None=None
    target:tuple|None=None
    assets:object=None

    @property
    def ready(self):return self.target is not None and not any(d.action=='Blocked' for d in self.dependencies)

    def add(self,category,source,name,action,destination,detail):
        row=Dependency(category,source,name,action,destination,detail)
        if row not in self.dependencies:self.dependencies.append(row)


def snapshot(assets):
    a=copy.copy(assets);a.text=copy.copy(assets.text)
    a.text.replacements=dict(assets.text.replacements)
    a.palette_engine=copy.copy(assets.palette_engine);a.palette_engine.cache=__import__('collections').OrderedDict()
    a._scenes=__import__('collections').OrderedDict();a.install(dict(assets.replacements))
    return a


def stage_text(a,files,baselines=None):
    changes=dict(a.text.replacements)
    for number,data in files.items():
        value=prepare_replacement(a.text.document,number-1,data,'Match original','Whole wrestler import',a.text.game)
        old=changes.get(number-1);baseline=(baselines or {}).get(number)
        changes[number-1]=replace(value,asset_data=data,creation=(baseline,len(baseline),0) if baseline is not None else getattr(old,'creation',()),
            added_parts=getattr(old,'added_parts',()))
    a.text.install(changes)


def destination_promotions(assets):
    """Offer the same effective promotion availability as the editors."""
    from koctool.model.stable_records import StableRecords
    from koctool.model import game_unlocks
    store=StableRecords(assets.text)
    forced=game_unlocks.effective_gates(assets.executable,assets.profile,
        game_unlocks.selected(assets.executable,assets.profile))
    return [p for p in store.stables(store.banks[0])
            if p.name and not p.reserved and (p.availability in (0,1) or p.availability in forced)]


class SoundTransfer:
    def __init__(self,source,target,proposal,cancelled,progress):
        self.source=source;self.target=target;self.proposal=proposal;self.cancelled=cancelled;self.progress=progress
        self.cache={};self.maps={}

    def payloads(self,source,details,key,code):
        from koctool.model.part_sound_import import sound_target
        from koctool.model.wrestler_audio import read_archive_entries
        archive,indices,kind=sound_target(details,key,code)
        if '/DATA/'+archive==source.assets.text.iso_key:
            values=tuple(source.assets.text.read(i+1) for i in indices)
        else:values=tuple(read_archive_entries(source.path,archive,indices,source.edits,source.files))
        return kind,values

    def signature(self,source,details,key,code):
        voice=key.startswith('profile.voice');cache=(id(source),voice if voice else key,code)
        if cache not in self.cache:
            kind,payloads=self.payloads(source,details,key,code)
            # VAG's name is not part of the sound. Retain rate/size/channel
            # fields and encoded samples; other containers compare in full.
            if kind=='vag':payloads=tuple(p[:32]+bytes(16)+p[48:] for p in payloads)
            self.cache[cache]=(kind,tuple(hashlib.sha256(p).digest() for p in payloads))
        return self.cache[cache]

    def apply_update(self,update):
        path,edit,plan=update;self.target.edits[path]=edit;self.target.files[path]=plan
        if path==self.target.assets.text.iso_key:self.target.assets.text.install(edit.replacements)

    def map(self,key,code,*,source_key=None,add_unmatched=True,keep=None):
        source_key=source_key or key
        if code==65535:return code
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model.wrestler_audio import prepare_audio
        from koctool.model.sound_additions import prepare_add
        from koctool.model.part_sound_import import stage_sound
        mk=('voice' if key.startswith('profile.voice') else key,code,'voice' if source_key.startswith('profile.voice') else source_key)
        if mk in self.maps:return self.maps[mk]
        sd=WrestlerRecords(self.source.assets).details;td=WrestlerRecords(self.target.assets).details
        def options(d,role):
            if role.startswith('profile.voice'):return d._options[role.removeprefix('profile.')]
            return tuple((((r['source']-int(d.modern))&65535),r['name']) for r in d.assets.category(int(role.split('.')[1])))
        from koctool.model.wrestler_sound_match import CatalogueReader, Recording
        name=dict(options(sd,source_key)).get(code,f'Sound {code:04X}')
        candidates=sorted(options(td,key),key=lambda p:(normal(p[1])!=normal(name),p[0]!=code,p[0]))
        voice = key.startswith('profile.voice')
        search = sorted(candidates, key=lambda item: item[0] >= 480) if voice and td.modern else candidates
        with CatalogueReader(self.source, sd) as src, CatalogueReader(self.target, td) as dst:
            incoming = src.get(source_key, code)
            alternate_takes = {}
            target_variants = None
            if key == 'entrance.24' and td.modern and not sd.modern:
                from koctool.model.wrestler_audio import ANNOUNCEMENT_BANKS, announcement_options
                if code < ANNOUNCEMENT_BANKS[sd.assets.profile][0]:
                    alternate_takes = {speaker: src.get(source_key, code, announcer=speaker)
                                       for speaker, _ in announcement_options(sd.assets.profile) if speaker != 0}
                    alternate_takes = {speaker: take for speaker, take in alternate_takes.items() if take.pcm[0].any()}
            similar = None
            for value, _ in search:
                if self.cancelled.is_set():
                    raise InterruptedError('Import cancelled.')
                if value == 65535:
                    continue
                try:
                    candidate = dst.get(key, value)
                    if not incoming.matches(candidate, voice=voice, approximate=False):
                        if voice and similar is None:
                            from koctool.model.wrestler_sound_match import same_voice
                            a, rate = incoming.pcm
                            b, target_rate = candidate.pcm
                            if rate == target_rate and same_voice(a, b):
                                similar = value
                        continue
                except (ValueError, IndexError, KeyError, OSError, struct.error, StopIteration):
                    continue  # An unreadable candidate cannot be reused.
                if key == 'entrance.24' and td.modern:
                    from koctool.model.pre_entrance_calls import FIRST_CUSTOM, recording
                    if not sd.modern:
                        if value >= FIRST_CUSTOM:
                            if target_variants is None:
                                from koctool.model.announcement_variants import links
                                from koctool.model.roster_audio import archives
                                entries, _ = archives(self.target.path, self.target.edits, self.target.files)
                                target_variants = links(entries)
                        try:
                            if value >= FIRST_CUSTOM:
                                from koctool.model.wrestler_sound_match import matches_imported_announcers
                                if not matches_imported_announcers(dst, value, target_variants.get(value), alternate_takes):
                                    continue
                            elif any(not take.matches(dst.get(key, value, announcer=speaker))
                                     for speaker, take in alternate_takes.items()):
                                continue
                        except (ValueError, IndexError, OSError, KeyError, struct.error, StopIteration):
                            continue
                    def companion(owner, call):
                        return recording(owner.assets.profile, call, owner.path, owner.edits, owner.files)
                    before = companion(self.source, code)
                    after = companion(self.target, value)
                    if before != after and (before is None or after is None or not
                            Recording('stream' if sd.modern else 'adpcm', (before,)).matches(Recording('stream', (after,)))):
                        continue
                self.proposal.add('Sounds',code,name,'Reuse',value,'Matched the recording in the destination sound catalogue.')
                self.maps[mk]=value
                return value
            if similar is not None:
                self.proposal.add('Sounds',code,name,'Reuse',similar,'Matched the voice waveform in the destination sound catalogue.')
                self.maps[mk]=similar
                return similar
        if not add_unmatched:
            if keep is None:
                raise ValueError('Choose a destination sound to keep for an unmatched recording.')
            self.proposal.add('Sounds',code,name,'Fallback',keep,'No verified recording match. Keep this attire’s destination sound.')
            return keep
        self.progress('Adding sound: '+name)
        template=next((v for v,_ in candidates if v!=65535),None)
        if template is None:raise ValueError('No compatible native sound template exists.')
        c=EditTextCatalogue(self.target.assets)
        stored_name=name
        if not td.modern and key.startswith('entrance.'):
            from koctool.model.edit_text import game_name
            stored_name=game_name(name)
            while len(stored_name.encode('cp932'))>31:stored_name=stored_name[:-1]
            if stored_name!=game_name(name):
                self.proposal.add('Sound name',code,name,'Adapt',None,
                    f'Red/Green allows 31 Shift-JIS bytes. Store "{stored_name}"; preserve the complete audio and list the original name here.')
        updates,exe,value,_=prepare_add(c,key,template,stored_name,self.target.path,self.target.edits,self.target.files)
        for update in updates:self.apply_update(update)
        self.target.assets.executable=exe;self.target.assets.palette_engine.exe=exe
        td=WrestlerRecords(self.target.assets).details
        pcm,rate=prepare_audio(sd,source_key,code,self.source.path,self.source.edits,self.source.files,self.cancelled)
        update=stage_sound(td,key,value,self.target.path,self.target.edits,self.target.files,pcm,rate,'Imported wrestler sound: '+name)
        # Reset on a newly imported sound restores that sound, not the old
        # template from which its container was allocated.
        from koctool.model.part_sound_import import sound_target
        path,edit,plan=update
        _,indices,_=sound_target(td,key,value)
        changes=dict(edit.replacements)
        for index in indices:
            r=changes[index];changes[index]=replace(r,creation=(r.data,r.uncomp_size,r.comp_flag))
        edit=replace(edit,replacements=changes)
        update = (path, edit, build_archive(edit.base, changes, edit.game))
        if key == 'entrance.24' and td.modern:
            from koctool.model.pre_entrance_calls import with_companion
            update = with_companion(update, self.source.assets.profile, code, self.source.path,
                                    self.source.edits, self.source.files, self.target.assets.profile, value,
                                    self.target.path, self.target.edits, self.target.files, self.cancelled, name)
            if not sd.modern:
                from koctool.model.announcement_variants import stage as stage_takes
                update = stage_takes(update, value, {speaker: take.pcm for speaker, take in alternate_takes.items()},
                                     self.cancelled)
        self.apply_update(update)
        self.proposal.add('Sounds',code,name,'Add',value,'Append a native sound and catalogue entry; convert audio for its destination container.')
        self.maps[mk]=value;return value


def legacy_moves(source,target,source_arrays,identity,proposal):
    """Map by the native kind/group and move name, never a bare numeric ID.

    Red/Green's saved situations and COM actions share their layout. Reused
    moves intentionally use the destination game's native implementation.
    """
    from koctool.model.wrestler_legacy import move_positions,clutch_offset
    sr=WrestlerRecords(source);tr=WrestlerRecords(target);sd=sr.details;td=tr.details
    if sd.move_kinds!=td.move_kinds or any(s[1][:-1]!=t[1][:-1] for s,t in zip(sd.move_rows,td.move_rows)) or len(sd.move_rows)!=len(td.move_rows):
        raise ValueError('The source and destination move situations need an explicit conversion.')
    if sd.logic_rows!=td.logic_rows or sd.logic_groups!=td.logic_groups:
        raise ValueError('The source and destination COM actions need an explicit conversion.')
    positions=move_positions();outputs=[]
    for bank in (7,8):
        raw=bytearray(source_arrays[bank][identity]);before=bytes(raw)
        for i,(name,meta) in enumerate(sd.move_rows):
            if i not in positions and i not in range(112,122):continue
            category,selector,group,dep,_,_,limit=meta
            if category<0:continue
            kind=sd.move_kinds[category][selector]
            parent=i in range(112,122)
            p=clutch_offset(i) if parent else positions[i]
            code=raw[p]|(raw[p+24]<<8) if parent else raw[p]
            if parent and code&255==255:continue
            if group==112:
                group=0 if dep==-1 else 22 if dep==-2 else before[clutch_offset(dep)]
                if group==255:continue  # The parent clutch has no live child menu.
            incoming=[r for r in sd.move_catalog if r[1]==kind and r[2]==group and
                      (((r[3]&255)|(r[5]<<8)) if parent else abs(r[3])&255)==code]
            if not incoming:
                if code==0:continue
                proposal.add('Moves',code,name,'Blocked',None,f'No source definition in native family {kind}, group {group:04X}.');continue
            labels={normal(r[0]) for r in incoming}
            choices=[r for r in td.move_catalog if r[1]==kind and r[2]==group and normal(r[0]) in labels]
            codes={((r[3]&255)|(r[5]<<8)) if parent else abs(r[3])&255 for r in choices}
            if code in codes:value=code
            elif len(codes)==1:value=codes.pop()
            else:
                proposal.add('Moves',code,incoming[0][0],'Blocked',None,'No unambiguous native destination move. Its scripts, animation and attack dependencies must be converted together.');continue
            if parent and value!=code:
                proposal.add('Moves',code,incoming[0][0],'Blocked',None,'This clutch needs its dependent moves and transition references remapped.');continue
            raw[p]=value&255
            if parent:raw[p+24]=value>>8
            proposal.add('Moves',code,incoming[0][0],'Reuse',value,f'Destination native move; family {kind}, group {group:04X}.')
        outputs.append(bytes(raw))
    proposal.add('COM logic',None,'All COM actions and conditions','Copy',None,'The complete native action and condition mappings match; preserve all 1690 values in both banks.')
    return outputs


def prepare(source,target,file,identity,*,promotion,cancelled=None,progress=None,allow_partial=False,template=None,source_bank=None,add_unmatched_sounds=True):
    cancelled=cancelled or Event();progress=progress or (lambda message:None)
    bank_label=None
    if source.assets.profile != MODERN and target.assets.profile == MODERN:
        source = attire_gameplay_source(source, file, identity, source_bank)
    elif source_bank is not None:
        if source.assets.profile==MODERN or source_bank not in (0,1):
            raise ValueError('Choose Red/Green stored gameplay bank 1 or 2.')
        source=select_gameplay_bank(source,file,identity,source_bank)
        bank_label=f'Stored gameplay bank {source_bank+1}'
    if allow_partial:
        if (source.assets.profile==MODERN)==(target.assets.profile==MODERN):
            full=prepare(source,target,file,identity,promotion=promotion,cancelled=cancelled,progress=progress)
            if full.ready:
                if bank_label:full.add('Source gameplay',source_bank,bank_label,'Map',None,'Use this explicitly selected stored bank for skills, parameters, moves and COM logic in the import snapshot. The source project is unchanged.')
                return full
        from koctool.model.wrestler_import_partial import prepare as partial_prepare
        proposal=partial_prepare(source,target,file,identity,promotion,cancelled,progress,template,add_unmatched_sounds=add_unmatched_sounds)
        if bank_label:proposal.add('Source gameplay',source_bank,bank_label,'Map',None,'Use this explicitly selected stored bank for skills, parameters, moves and COM logic. Source files are unchanged; unsupported destination settings retain the starter.')
        return proposal
    if source.assets.profile==target.assets.profile==MODERN:
        from koctool.model.wrestler_import_modern import prepare as modern_prepare
        return modern_prepare(source,target,file,identity,promotion,cancelled,progress)
    sr=WrestlerRecords(source.assets)
    rows=sorted([r for r in sr.rows if r.appearance.file==file and r.appearance.roster==identity],key=lambda r:r.appearance.costume)
    if not rows:raise ValueError('Select a source wrestler with stored appearances.')
    proposal=Proposal(rows[0].appearance.name)
    def check():
        if cancelled.is_set():raise InterruptedError('Import cancelled.')
    def blocked(category,exc):proposal.add(category,None,proposal.name,'Blocked',None,str(exc))
    if source.assets.profile==MODERN or target.assets.profile==MODERN:
        from koctool.model.wrestler_import_partial import prepare as assemble
        result=assemble(source,target,file,identity,promotion,cancelled,progress,template,complete=True,add_unmatched_sounds=add_unmatched_sounds)
        if bank_label:result.add('Source gameplay',source_bank,bank_label,'Adapt',None,
            'Use this stored bank consistently for skills, parameters, moves and COM logic. II has one gameplay bank per attire; the source project is unchanged.')
        return result
    a=snapshot(target.assets);destination=Source(a,target.path,dict(target.edits),dict(target.files))
    from koctool.model.legacy_wrestler_additions import split,copy_to_roster
    from koctool.model.edit_presets import SPECS,Appearance
    from koctool.model.wrestler_additions import defaults
    if not any(s.id==promotion for s in destination_promotions(a)):
        raise ValueError('Choose an available destination promotion.')
    source_arrays=split(source.assets.text.read(file),source.assets.text.read(file+1))
    if any(identity>=len(array) for array in source_arrays):raise ValueError('This wrestler has incomplete native record banks.')
    payloads=[[array[identity]] for array in source_arrays]
    progress('Checking move families, skills, parameters and COM logic...');check()
    try:payloads[7][0],payloads[8][0]=legacy_moves(source.assets,a,source_arrays,identity,proposal)
    except ValueError as exc:blocked('Moves / COM logic',exc)
    sd=sr.details;td=WrestlerRecords(a).details
    # The same 158-byte profile layout is retained in full, including fields
    # that are not exposed by the UI. Only referenced option IDs are remapped.
    for bank in (1,2):
        raw=bytearray(payloads[bank][0])
        for key,pos in (('nationality',0x35),('build',0x47),('weight_class',0x48),('fight_style',0x49),('reversal_probability',0x4A),('reversal_moves',0x4B),('favourite_colour',0x44),('popularity',0x45)):
            so=sd._options.get(key,());to=td._options.get(key,())
            if so==to:continue
            name=dict(so).get(raw[pos]);matches=[v for v,n in to if name is not None and normal(n)==normal(name)]
            if len(matches)==1:raw[pos]=matches[0]
            else:blocked('Profile',ValueError(f'{key}: source value {raw[pos]:04X} has no unambiguous destination equivalent.'))
        payloads[bank][0]=bytes(raw)
    proposal.add('Profile / skills / parameters',None,proposal.name,'Copy',None,'Copy both complete native profiles and parameter banks; remap nationality and other referenced option IDs.')
    if any(d.action=='Blocked' for d in proposal.dependencies):return proposal
    transfer=AppearanceTransfer(source.assets,a,proposal.add)
    states=[]
    for row in rows:
        check();progress(f'Checking attire {row.appearance.costume} models and textures...')
        try:states.append(transfer.state(sr.selection(row)))
        except (ValueError,IndexError) as exc:blocked('Appearance',exc);return proposal
    try:transfer.finish_links()
    except (ValueError,IndexError) as exc:blocked('Attire chain',exc);return proposal
    a=transfer.target;destination.assets=a
    # Materialize a private temporary roster to serialize remapped appearance
    # selectors with the destination's own colour storage rules.
    main=SPECS[a.profile][0]
    data,header,new_id=copy_to_roster(a.text.read(main),a.text.read(main+1),payloads,0,promotion)
    stage_text(a,{main:data,main+1:header})
    tr=WrestlerRecords(a);newrows=sorted([r for r in tr.rows if r.appearance.file==main and r.appearance.roster==new_id],key=lambda r:r.appearance.costume)
    data=bytearray(a.text.read(main))
    from koctool.model.entrance_props import prop_specs
    for source_row,dest_row,state in zip(rows,newrows,states):
        check();oldstate=sr.selection(source_row)
        # Find the combined belt/accessory/glasses choice by its actual assets.
        def prop_signature(assets,s):
            parts=[]
            for title,model,texture,joint,translated in prop_specs(assets,s):
                parts.append((title,assets.read_file(model),assets.read_file(texture),joint,translated))
            return parts
        sig=prop_signature(source.assets,oldstate);matching=[]
        for index in range(len(a.category(18))):
            candidate=copy.deepcopy(state);candidate.choices[18]=index
            from koctool.model.edit_mode import legacy_entrance_glasses
            if legacy_entrance_glasses(a.profile,index)!=oldstate.mask_enabled[1]:continue
            if prop_signature(a,candidate)==sig:matching.append(index)
        if not matching:blocked('Belts / accessories',ValueError('No matching combined belt/accessory model and texture set. Native prop extension is needed.'));continue
        state.choices[18]=matching[0]
        raw=bytearray(tr.appearance_bytes(dest_row,state));struct.pack_into('<H',raw,0x1E,matching[0])
        data[dest_row.appearance.offset:dest_row.appearance.offset+len(raw)]=raw
        proposal.add('Belts / accessories',oldstate.choices.get(18,0),'Entrance props','Reuse',matching[0],'Model, texture, attachment and sunglasses selection match.')
    if any(d.action=='Blocked' for d in proposal.dependencies):return proposal
    stage_text(a,{main:bytes(data)})
    sounds=SoundTransfer(source,destination,proposal,cancelled,progress)
    arrays=split(a.text.read(main),a.text.read(main+1))
    try:
        for bank in (1,2):
            raw=bytearray(arrays[bank][new_id])
            for key,pos in (('profile.voice1',0x40),('profile.voice2',0x42)):
                check();struct.pack_into('<H',raw,pos,sounds.map(key,struct.unpack_from('<H',raw,pos)[0]))
            arrays[bank][new_id]=bytes(raw)
        for bank in range(3,7):
            raw=bytearray(arrays[bank][new_id])
            for cat,pos in ((19,0x48),(20,0x4A),(21,0x4C),(22,0x4E)):
                check();struct.pack_into('<H',raw,pos,sounds.map(f'entrance.{cat}',struct.unpack_from('<H',raw,pos)[0]))
            arrays[bank][new_id]=bytes(raw)
    except (ValueError,IndexError) as exc:blocked('Sounds',exc);return proposal
    # Preserve creation defaults of existing added wrestlers; the new record's
    # baseline is its complete imported content, never the temporary template.
    a=destination.assets;data=b''.join(b''.join(x) for x in arrays)
    imported=[[x[new_id]] for x in arrays]
    baseline,basehead,baseid=copy_to_roster(defaults(target.assets.text,main),defaults(target.assets.text,main+1),imported,0,promotion)
    if baseid!=new_id:raise ValueError('Roster creation defaults do not match the destination IDs.')
    stage_text(a,{main:data,main+1:header},{main:baseline,main+1:basehead})
    fresh=WrestlerRecords(a)
    imported_rows=[r for r in fresh.rows if r.appearance.file==main and r.appearance.roster==new_id]
    if len(imported_rows)!=4:raise ValueError('The imported wrestler does not have all four attire records.')
    for row in imported_rows:
        check();fresh.details.read(row)
        for active,label in ((0,'Match'),(15,'Entrance')):
            progress(f'Validating attire {row.appearance.costume}: {label} models and textures...')
            state=fresh.selection(row);state.active=active
            a.prepare(state,cancelled,complete=True)
    for path,document,changes,game,base in ((a.iso_key,a.document,a.replacements,a.game,a.baseline),
            (a.text.iso_key,a.text.document,a.text.replacements,a.text.game,a.text.baseline)):
        destination.edits[path]=ArchiveEdit(document,changes,game,None,base)
        destination.files[path]=build_archive(document,changes,game)
    proposal.updates=[(path,edit,destination.files[path]) for path,edit in destination.edits.items()
                      if edit is not target.edits.get(path)]
    # As wrestler_additions.prepare: Green's Red-link save routine must read
    # the live normal-roster count once a wrestler is appended (no-op on Red).
    from koctool.model.legacy_created_capacity import patch_link
    a.executable=patch_link(a.executable,a.profile);a.palette_engine.exe=a.executable
    proposal.executable=a.executable;proposal.assets=a;proposal.target=(main,new_id,1)
    proposal.add('Wrestler',identity,proposal.name,'Add',new_id,'Append a normal-roster wrestler with four attires; preserve all existing roster and created-wrestler slots.')
    return proposal


def attire_gameplay_source(source, file, identity, bank=None):
    """Scope a read-only bank choice to the imported wrestler, including move-dependent menus."""
    if source.assets.profile == MODERN or bank not in (None, 0, 1):
        raise ValueError('Choose a KOC1 attire or stored gameplay bank.')
    assets = snapshot(source.assets)
    assets.import_gameplay = (file, identity, bank)
    return replace(source, assets=assets)


def select_gameplay_bank(source,file,identity,bank):
    """Select a consistent native mode in a private source snapshot."""
    from dataclasses import replace
    a=snapshot(source.assets);records=WrestlerRecords(a)
    rows=[r for r in records.rows if r.appearance.file==file and r.appearance.roster==identity]
    if not rows:raise ValueError('The selected wrestler has no source records.')
    out=bytearray(a.text.read(file))
    for row in rows:
        fields=records.details.fields(row)
        chosen=[(f,replace(f,locations=(f.locations[bank],)).read(out)) for f in fields
            if len(f.locations)>bank and len(f.locations)>1 and f.key.startswith(('skill.','parameter.','move.','move_modifier.','move_skill.','clutch_transition.','logic.'))]
        for f,value in chosen:f.write(out,value,restore=True)
    stage_text(a,{file:bytes(out)})
    return Source(a,source.path,dict(source.edits),dict(source.files))
