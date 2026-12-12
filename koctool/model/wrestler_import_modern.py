"""Complete KOC2-to-KOC2 project transfers with native dependency checks."""
import copy
import struct
from koctool.model.wrestler_import import Source,Proposal,snapshot,stage_text,SoundTransfer,destination_promotions
from koctool.model.wrestler_import_assets import AppearanceTransfer
from koctool.model.wrestler_records import WrestlerRecords
from koctool.model.wrestler_additions import split,copy_to_roster,defaults,SIZE,SYNC_OFFSET,SYNC_ORIGINAL,SYNC_EXPANDED
from koctool.model.move_animation_data import ModernMoves
from koctool.model.wrestler_details import clutch_group
from koctool.archive.archive_injection import build_archive
from koctool.projects.project_replacements import ArchiveEdit


def group_for(details,values,index):
    row=details.move_rows[index];cat=row[3]
    if 5<=cat<=16:
        parents=[i for i,r in enumerate(details.move_rows) if r[3]==4]
        return 1+clutch_group(cat,sum(r[3]==cat for r in details.move_rows[:index]),values[f'move.{parents[cat-5]}'])
    return row[4]+1


def prepare(source,target,file,identity,promotion,cancelled,progress):
    proposal=Proposal('');sr=WrestlerRecords(source.assets);sd=sr.details
    rows=sorted([r for r in sr.rows if r.appearance.file==file and r.appearance.roster==identity],key=lambda r:r.appearance.costume)
    if not rows:raise ValueError('Select a source wrestler with stored appearances.')
    source_descriptors,_=split(source.assets.text.read(file));descriptor=source_descriptors[identity]
    start=16+64*len(source_descriptors)
    offsets=[start+struct.unpack_from('<H',descriptor,2+i*2)[0]*SIZE for i in range(descriptor[10])]
    by_offset={r.name_offset:r for r in rows}
    if any(p not in by_offset for p in offsets):raise ValueError('The source descriptor references an absent attire.')
    rows=[by_offset[p] for p in offsets]
    proposal.name=rows[0].appearance.name
    a=snapshot(target.assets);destination=Source(a,target.path,dict(target.edits),dict(target.files))
    td=WrestlerRecords(a).details
    if sd.move_rows!=td.move_rows or sd.logic_rows!=td.logic_rows:
        raise ValueError('The KOC2 move situations or COM layout differ between these projects.')
    for key in sd._options:
        if key.startswith('voice'):continue
        if tuple(i for i,_ in sd._options[key])!=tuple(i for i,_ in td._options.get(key,())):
            raise ValueError('The projects use different '+key+' codes. A verified option mapping is required.')
    if not any(p.id==promotion for p in destination_promotions(a)):
        raise ValueError('Choose an available destination promotion.')
    from koctool.model.modern_move_transfer import ModernMoveTransfer
    move_transfer=ModernMoveTransfer(source,destination,proposal,cancelled,progress)
    sm=move_transfer.sm
    checked=set();motion_ids=set();move_map={};attire_moves=[]
    for row in rows:
        values=sd.read(row);attire_moves.append({})
        fields={f.key:f for f in sd.fields(row)}
        for i in range(len(sd.move_rows)):
            if cancelled.is_set():raise InterruptedError('Import cancelled.')
            group=group_for(sd,values,i);value=values[f'move.{i}'];key=(group,value)
            if key in checked:
                if key in move_map:attire_moves[-1][i]=move_map[key]
                continue
            checked.add(key);progress(f'Checking native move {group:04X}:{value:04X} and its animations...')
            try:
                allowed=dict(td.move_options[group-1])
                name=dict(fields[f'move.{i}'].options).get(value,sd.move_rows[i][0])
                mapped=move_transfer.map(group,value,allowed,name,clutch=sd.move_rows[i][3]==4)
                if mapped!=value and sd.move_rows[i][3]==4:
                    raise ValueError('This clutch has a different native ID; its dependent move families and transitions require explicit remapping.')
                move_map[key]=mapped;attire_moves[-1][i]=mapped
                motion_ids.update(sm.move(group,value).animations)
                name=dict(fields[f'move.{i}'].options).get(value,sd.move_rows[i][0])
                if not any(d.category=='Moves' and d.action=='Add' and d.destination==mapped and d.source==value for d in proposal.dependencies):
                    proposal.add('Moves',value,name,'Reuse',mapped,f'Native family {group:04X}: definition and every referenced animation match.')
            except (ValueError,IndexError) as exc:proposal.add('Moves',value,sd.move_rows[i][0],'Blocked',None,str(exc))
    proposal.add('Animations',None,'Referenced motion clips','Checked',None,f'{len(motion_ids)} distinct clips checked, including playback metadata and all packed keyframes. Missing clips are listed separately.')
    if any(d.action=='Blocked' for d in proposal.dependencies):return proposal
    transfer=AppearanceTransfer(source.assets,a,proposal.add);states=[]
    for row in rows:
        if cancelled.is_set():raise InterruptedError('Import cancelled.')
        progress(f'Checking attire {row.appearance.costume} parts...')
        states.append(transfer.state(sr.selection(row)))
    transfer.finish_links();a=transfer.target;destination.assets=a
    records=[sr.data(r)[r.name_offset:r.name_offset+SIZE] for r in rows]
    data,new_id=copy_to_roster(a.text.read(2000),source_descriptors[identity],records,promotion)
    word,delay=struct.unpack_from('<2I',a.executable,SYNC_OFFSET)
    if word not in (SYNC_ORIGINAL,SYNC_EXPANDED) or delay:raise ValueError('Unsupported KOC2 mode synchronization code.')
    exe=bytearray(a.executable);struct.pack_into('<I',exe,SYNC_OFFSET,SYNC_EXPANDED);a.executable=bytes(exe);a.palette_engine.exe=a.executable
    stage_text(a,{2000:data});tr=WrestlerRecords(a)
    newrows=sorted([r for r in tr.rows if r.appearance.file==2000 and r.appearance.roster==new_id],key=lambda r:r.appearance.costume)
    output=bytearray(data)
    from koctool.model.entrance_props import prop_specs
    for old,new,state,mapped_moves in zip(rows,newrows,states,attire_moves):
        # A belt's model shape and accessory attachments are part of its
        # identity. Identical selector numbers alone are insufficient.
        def props(assets,s):
            return [(title,assets.read_file(m),assets.read_file(t),joint,shift) for title,m,t,joint,shift in prop_specs(assets,s)]
        if props(source.assets,sr.selection(old))!=props(a,state):raise ValueError('An entrance belt/accessory differs and needs its own native asset mapping.')
        raw=bytearray(tr.appearance_bytes(new,state));raw[0x68]=state.belt;raw[0x69]=state.accessory
        output[new.appearance.offset:new.appearance.offset+len(raw)]=raw
        for i,value in mapped_moves.items():
            output[new.name_offset+0x116+i]=value&255
            p=new.name_offset+0x233+i//2;shift=4*(i%2)
            output[p]=(output[p]&~(3<<shift))|((value>>8)<<shift)
    stage_text(a,{2000:bytes(output)});sounds=SoundTransfer(source,destination,proposal,cancelled,progress)
    tr=WrestlerRecords(a);output=bytearray(a.text.read(2000))
    for row in newrows:
        for f in tr.details.fields(row):
            if f.key.startswith('profile.voice') or f.key in ('entrance.21','entrance.22','entrance.23','entrance.24'):
                f.write(output,sounds.map(f.key,f.read(output)),restore=True)
    a=destination.assets;stage_text(a,{2000:bytes(output)})
    fresh=WrestlerRecords(a);imported=[r for r in fresh.rows if r.appearance.file==2000 and r.appearance.roster==new_id]
    ds,rs=split(a.text.read(2000));d=ds[new_id];payloads=[rs[struct.unpack_from('<H',d,2+i*2)[0]] for i in range(d[10])]
    base,default_id=copy_to_roster(defaults(target.assets.text,2000),d,payloads,promotion)
    if default_id!=new_id:raise ValueError('Roster creation defaults have different IDs.')
    stage_text(a,{2000:a.text.read(2000)},{2000:base})
    for row in imported:
        fresh.details.read(row)
        for active,label in ((0,'Match'),(15,'Entrance')):
            if cancelled.is_set():raise InterruptedError('Import cancelled.')
            progress(f'Validating attire {row.appearance.costume}: {label} models and textures...')
            state=fresh.selection(row);state.active=active;a.prepare(state,cancelled,complete=True)
    for path,document,changes,game,baseline in ((a.iso_key,a.document,a.replacements,a.game,a.baseline),(a.text.iso_key,a.text.document,a.text.replacements,a.text.game,a.text.baseline)):
        destination.edits[path]=ArchiveEdit(document,changes,game,None,baseline);destination.files[path]=build_archive(document,changes,game)
    proposal.updates=[(path,edit,destination.files[path]) for path,edit in destination.edits.items() if edit is not target.edits.get(path)]
    proposal.executable=a.executable;proposal.assets=a;proposal.target=(2000,new_id,1)
    proposal.add('Profile / skills / parameters',None,proposal.name,'Copy',None,'Preserve the complete packed records for every stored attire, including skill codes and finishers.')
    proposal.add('COM logic',None,'All COM actions and conditions','Copy',None,'The native action layout matches. Preserve all 1786 values per attire.')
    proposal.add('Wrestler',identity,proposal.name,'Add',new_id,f'Append a normal-roster wrestler with {len(imported)} stored attires. All existing roster and created-wrestler slots remain.')
    return proposal
