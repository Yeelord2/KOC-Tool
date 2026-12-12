"""Explicit partial cross-family imports assembled and checked in private snapshots.

Unsupported source values retain the selected native starter, with every such
fallback recorded in the review. A failed asset/sound trial is discarded.
"""
from koctool.model.edit_catalog import selector_index
import copy
import struct
from dataclasses import replace
from koctool.model.wrestler_import import Source,Proposal,snapshot,stage_text,SoundTransfer,destination_promotions,normal
from koctool.model.wrestler_records import WrestlerRecords,MODERN
from koctool.model.wrestler_import_conversion import convert,options,parent
from koctool.model.wrestler_additions import prepare as add_wrestler,defaults
from koctool.archive.archive_injection import build_archive
from koctool.projects.project_replacements import ArchiveEdit


def rows_for(assets,file,identity):
    return sorted((r for r in WrestlerRecords(assets).rows if r.appearance.file==file and r.appearance.roster==identity),key=lambda r:r.appearance.costume)


def install_add(a,result):
    changes,_,exe,target=result;a.text.install(changes);a.executable=exe;a.palette_engine.exe=exe
    return target


def appearance(source,target,old,current,proposal,*,complete=False):
    """Trial shared fitted selectors and convert each head/clothing asset bank."""
    from koctool.model.wrestler_import_assets import AppearanceTransfer
    from koctool.model.part_colour_transfer import convert_colour
    class Transfer(AppearanceTransfer):
        def body(self,state):
            if self.source.game==self.target.game:return super().body(state)
            if not (0<=state.body_type<12 and 0<=state.body_size<5 and 0<=state.body_shape<8 and 0<=state.outfit_shape<23):
                raise ValueError('An additional body type, body shape or entrance shape has no verified native counterpart.')
            self.record('Models',state.body_type,'Shared fitted body selectors','Map',state.body_type,
                'Use the destination native fit for the shared body type, size and shape. Its geometry can differ from the source.')
    tr=Transfer(source,target,proposal.add)
    tr.hashes=copy.deepcopy(getattr(target,'_import_asset_hashes',{}))
    incoming=copy.deepcopy(old);incoming.choices.pop(16,None)
    result=tr.state(incoming)
    result.outfit_shape=old.outfit_shape
    index=selector_index(target.profile,target.category(16),old.outfit_shape)
    if index is not None:result.choices[16]=index
    same_game=source.profile==target.profile
    if same_game:
        # The native selector formats agree. Verify the actual fitted prop
        # models, textures and attachments before retaining source props.
        from koctool.model.entrance_props import prop_specs
        for cat in (5,18):
            if cat in old.choices:
                incoming=source.category(cat)[old.choices[cat]]
                index=next((i for i,r in enumerate(tr.target.category(cat)) if r['source']==incoming['source']),None)
                if index is not None:result.choices[cat]=index
        def props(assets,state):
            return [(title,assets.read_file(model),assets.read_file(texture),joint,shift)
                for title,model,texture,joint,shift in prop_specs(assets,state)]
        if props(source,old)!=props(tr.target,result):
            raise ValueError('An entrance prop differs and needs its own native asset/attachment mapping.')
        proposal.add('Belts / accessories',None,'Native entrance props','Reuse',None,
            'Fitted prop models, textures and attachment joints match. Preserve source selectors, including the mapped belt.')
    elif complete:
        from koctool.model.wrestler_prop_transfer import transfer_props
        transfer_props(tr, old, result, proposal)
    else:
        # Cross-game prop selectors remain unverified, including Red/Green's
        # different combined-accessory table sizes.
        result.belt=current.belt;result.accessory=current.accessory;result.glasses=current.glasses
        result.mask_enabled=current.mask_enabled;result.mask_alpha=current.mask_alpha
        for cat in (5,18,19,20):
            if cat in current.choices:result.choices[cat]=current.choices[cat]
        def flags(value):
            special=bool(value&(4 if source.profile==MODERN else 0x200))
            fabric=bool(value&2) if source.profile==MODERN else not bool(value&0x300)
            return (4 if special else 0)|(2 if fabric else 0) if target.profile==MODERN else 0x200 if special else 0 if fabric else 0x100
        result.head_flags=tuple(flags(v)|(current.head_flags[i]&(0x11 if target.profile==MODERN else 0x1100)) for i,v in enumerate(old.head_flags))
        proposal.add('Belts / accessories',None,'Starter entrance props','Fallback',None,
            'Cross-game attachment/selector mappings are unverified. Keep the selected starter sunglasses, belts and accessories.')
    tr.finish_links()
    # Validate the assembled native models and all referenced texture slots.
    for active in (0,15):
        result.active=active;tr.target.prepare(result,complete=True)
    tr.target._import_asset_hashes=tr.hashes
    return tr.target,result


def transfer_same_family_finishers(sd,td,sv,tv,sf,tf,raw,mapped,write,add):
    """Move markers follow transferred attacks, never unmapped starter moves."""
    from koctool.model.wrestler_moves import matching_moves,can_assign_move_skill
    if not sd.modern:
        for key,f in tf.items():
            if not key.startswith('move_skill.'):continue
            write(key,0)
            index=int(key.split('.')[1]);source=sf.get(key)
            if source is None or not sv[key]:continue
            p=parent(sd,index)
            if index not in mapped or not can_assign_move_skill(sd,f'move.{index}',sv) or p is not None and sv[f'move.{p}']&255==255:
                add('Move skills',sv[key],f.label,'Skipped',0,
                    'The marked source attack was not transferred or is inactive. Do not mark the unrelated starter move.');continue
            if len(source.locations)>1 and len({replace(source,locations=(loc,)).read(raw) for loc in source.locations})>1:
                add('Move skills',sv[key],f.label,'Skipped',0,
                    'The source mode banks use different markers. Select a source gameplay bank before importing.');continue
            write(key,sv[key])
        return
    claimed=set()
    for number in range(5):
        key=f'finisher.{number}';code=sv[key];write(key,0)
        if not code:continue
        index=code-1;p=parent(sd,index)
        linked=set(matching_moves(sd,sv,index))
        candidates=sorted(linked.intersection(mapped),key=lambda i:(i!=index,i))
        candidates=[i for i in candidates if can_assign_move_skill(td,f'move.{i}',tv)
                    and (parent(td,i) is None or tv[f'move.{parent(td,i)}']!=0)]
        if not can_assign_move_skill(sd,f'move.{index}',sv) or p is not None and sv[f'move.{p}']==0 or not candidates:
            add('Move skills',code,tf[key].label,'Skipped',0,
                'The referenced source attack was not transferred or is inactive. No unrelated starter assignment is imported.');continue
        selected=candidates[0];affected=set(matching_moves(td,tv,selected))
        if claimed.intersection(affected):
            add('Move skills',code,tf[key].label,'Adapt',0,
                'The destination groups this attack with an earlier marker. Preserve the finisher first, then earlier signatures.');continue
        write(key,selected+1);claimed.update(affected)
        add('Move skills',code,tf[key].label,'Copy',selected+1,
            'Follow the transferred attack, even when other moves in the bank could not be imported.')


def convert_same_family(sr,old,tr,newrow,proposal,cancelled,*,move_assets=None):
    from koctool.model.wrestler_import_conversion import Conversion,named
    sv=sr.details.read(old);tv=tr.details.read(newrow)
    sf={f.key:f for f in sr.details.fields(old)};tf={f.key:f for f in tr.details.fields(newrow)}
    result=Conversion(b'');out=bytearray(tr.data(newrow))
    for key,f in sf.items():
        if not key.startswith(('parameter.','skill.','logic.')):continue
        dest=tf.get(key)
        if dest is None:continue
        raw=sr.data(old)
        if len(f.locations)>1 and len({replace(f,locations=(loc,)).read(raw) for loc in f.locations})>1:
            proposal.add('Record banks',None,f.label,'Skipped',None,'Distinct native source mode values cannot be flattened into this field; retain the starter value.');continue
        value=sv[key]
        if f.options or dest.options:
            label=dict(f.options).get(value)
            value=named(dest.options,label) if label is not None else None
        if value is None or not dest.minimum<=value<=dest.maximum:
            proposal.add('Gameplay',sv[key],f.label,'Skipped',None,'No corresponding native field option; retain the starter setting.');continue
        try:
            tr.details.apply(newrow,out,{key:value},restore=True);result.values[key]=tv[key]=value
            proposal.add('Gameplay',sv[key],f.label,'Copy',value,'Shared native field and matching option meaning.')
        except ValueError as exc:proposal.add('Gameplay',sv[key],f.label,'Skipped',None,str(exc))
    moves=[int(k.split('.')[1]) for k in sf if k.startswith('move.')]
    for i in sorted(moves,key=lambda n:(parent(sr.details,n) is not None,n)):
        if cancelled.is_set():raise InterruptedError('Import cancelled.')
        key=f'move.{i}'
        if key not in tf:continue
        f=sf[key];raw=sr.data(old)
        if len(f.locations)>1 and len({replace(f,locations=(loc,)).read(raw) for loc in f.locations})>1:
            proposal.add('Record banks',None,f.label,'Skipped',None,'Retain the starter move because the source mode banks select different moves.');continue
        p=parent(sr.details,i)
        if p is not None and p not in result.moves:
            proposal.add('Moves',sv[key],sf[key].label,'Skipped',None,'Retain the starter child because its parent has not been transferred.');continue
        labels={n for v,n in options(sr.details,i,sv) if v==sv[key]}
        value=named(options(tr.details,i,tv),next(iter(labels))) if len(labels)==1 else None
        if value is None and move_assets is None:
            proposal.add('Moves',sv[key],sf[key].label,'Skipped',None,'No unique move name in the corresponding destination situation.');continue
        if move_assets is not None:
            from koctool.model.wrestler_import_modern import group_for
            sm,tm=move_assets
            try:
                value=tm.equivalent(group_for(tr.details,tv,i),sm.signature(group_for(sr.details,sv,i),sv[key]),sv[key] if value is None else value,
                    dict(options(tr.details,i,tv)))
                if value is None:
                    raise ValueError('No selectable native move has the same definition, playback metadata and all animations. Adding that complete move remains unsupported.')
            except (ValueError,IndexError) as exc:
                proposal.add('Moves',sv[key],f.label,'Skipped',None,str(exc)+' Retain the native starter move.');continue
        tr.details.apply(newrow,out,{key:value},restore=True);result.values[key]=tv[key]=value;result.moves[i]=i
        modifier=f'move_modifier.{i}'
        if modifier in sf and modifier in tf:tr.details.apply(newrow,out,{modifier:sv[modifier]},restore=True)
        detail=('Definition, playback metadata and every animation match in this native situation.' if move_assets is not None else
            'Use the existing destination move and animation with the matching name in this native situation.')
        proposal.add('Moves',sv[key],next(iter(labels)) if len(labels)==1 else f.label,'Reuse',value,detail)
    def write_marker(key,value):
        tr.details.apply(newrow,out,{key:value},restore=True)
        result.values[key]=tv[key]=value
    transfer_same_family_finishers(sr.details,tr.details,sv,tv,sf,tf,sr.data(old),
                                   result.moves,write_marker,proposal.add)
    # Transition routing still needs the complete bank; marker routing above
    # is independently checked against the attacks that actually transferred.
    if len(result.moves)==len(moves):
        linked={k:sv[k] for k in sf if k in tf and k.startswith('clutch_transition.')}
        tr.details.apply(newrow,out,linked,restore=True)
    else:proposal.add('Moves',None,'Clutch transition routing','Fallback',None,'The complete move bank did not match; retain the starter transition routing. Finisher/signature markers were checked separately.')
    result.output=bytes(out);return result


def prepare(source,target,file,identity,promotion,cancelled,progress,template,*,complete=False,add_unmatched_sounds=True):
    sr=WrestlerRecords(source.assets);incoming=rows_for(source.assets,file,identity)
    if not incoming:raise ValueError('Select a source wrestler with stored appearances.')
    a=snapshot(target.assets);proposal=Proposal(incoming[0].appearance.name)
    native=WrestlerRecords(a)
    starters=[r for r in native.visible_rows if r.section=='Default appearances' and r.appearance.costume==1]
    starter=next((r for r in starters if (r.appearance.file,r.appearance.roster)==template),None) if template else next((r for r in starters if normal(r.appearance.name)==normal(proposal.name)),starters[0] if starters else None)
    if starter is None:raise ValueError('Choose a native normal-roster starter for unsupported fields.')
    if not any(s.id==promotion for s in destination_promotions(a)):raise ValueError('Choose an available destination promotion.')
    new=install_add(a,add_wrestler(a,starter.appearance.file,starter.appearance.roster,1,operation='copy',promotion=promotion))
    main,new_id,_=new
    while a.profile==MODERN and len(rows_for(a,main,new_id))<len(incoming):
        install_add(a,add_wrestler(a,main,new_id,1,operation='attire'))
    if not complete:
        proposal.add('Starter',starter.appearance.roster,starter.appearance.name,'Fallback',new_id,
            'Partial import was requested. Unsupported fields retain this native starter; no existing wrestler is overwritten.')
    destination=Source(a,target.path,dict(target.edits),dict(target.files))
    move_assets=None;move_audit=None;move_transfer=None
    if sr.modern!=native.modern:
        from koctool.model.missing_move_audit import MissingMoveAudit
        move_audit=MissingMoveAudit(source,sr.details,cancelled)
        if complete:
            from koctool.model.cross_move_transfer import CrossMoveTransfer
            move_transfer=CrossMoveTransfer(source,destination,proposal,cancelled,progress)
    if sr.modern and native.modern:
        from koctool.model.move_animation_data import ModernMoves
        move_assets=ModernMoves(source),ModernMoves(target)
    count=len(rows_for(a,main,new_id))
    if count>len(incoming):proposal.add('Attires',len(incoming),'Additional native attire slots','Copy',count,'Repeat source attire 1 into the extra native slots; the source has fewer stored attires.')
    assignments=incoming+[incoming[0]]*(count-len(incoming))
    sound_maps={}
    for ordinal,old in enumerate(assignments):
        if cancelled.is_set():raise InterruptedError('Import cancelled.')
        progress(f'Converting attire {old.appearance.costume}: gameplay and appearance...')
        tr=WrestlerRecords(a);newrow=rows_for(a,main,new_id)[ordinal]
        if move_transfer:move_transfer.target=destination;destination.assets=a
        first=len(proposal.dependencies)
        if ordinal and not tr.modern:
            from koctool.model.wrestler_import_conversion import Conversion
            converted=Conversion(tr.data(newrow))
            differences=[k for k,v in sr.details.read(old).items() if k.startswith(('parameter.','skill.','move.','logic.')) and v!=sr.details.read(incoming[0]).get(k)]
            if differences:proposal.add('Attire gameplay',ordinal+1,f'Attire {ordinal+1}','Adapt' if complete else 'Skipped',None,f'Legacy stores shared gameplay banks. Keep the converted attire-1 gameplay; {len(differences)} attire-specific values cannot be stored separately.')
        elif sr.modern==tr.modern:
            converted=convert_same_family(sr,old,tr,newrow,proposal,cancelled,move_assets=move_assets)
        else:converted=convert(sr,old,tr,newrow,proposal,cancelled,move_audit=move_audit,adapt=complete,move_transfer=move_transfer,adapt_finishers=True)
        output=bytearray(converted.output)
        if not sr.modern and tr.modern:
            from koctool.model.crowd_chants import assign
            assign(source.assets, old, newrow, output, proposal.add)
        # A changed clutch cannot leave an invalid starter move in its children.
        td=tr.details;fields={f.key:f for f in td.fields(newrow)};values=td.read(newrow);values.update(converted.values)
        for key,f in fields.items():
            if not key.startswith('move.'):continue
            index=int(key.split('.')[1]);p=parent(td,index)
            if p is not None and values.get(f'move.{p}')==(0 if td.modern else 255):continue
            allowed=options(td,index,values)
            if allowed and values[key] not in dict(allowed):
                if complete:
                    proposal.add('Moves',values[key],f.label,'Blocked',None,'No valid converted move for this dependent situation.');continue
                value=next((v for v,_ in allowed if v==0),allowed[0][0]);td.apply(newrow,output,{key:value},restore=True);values[key]=value
                proposal.add('Moves',None,f.label,'Fallback',value,'The starter child is invalid after its parent was converted. Use the native empty/default option for this situation.')
        for j in range(first,len(proposal.dependencies)):
            d=proposal.dependencies[j]
            if not complete and d.action=='Blocked':proposal.dependencies[j]=replace(d,action='Skipped',detail=d.detail+' This source setting was not transferred. See the mapped settings and starter fallbacks in this review.')
        stage_text(a,{main:bytes(output)})
        tr=WrestlerRecords(a);newrow=rows_for(a,main,new_id)[ordinal]
        profile=tr.profile(newrow);before=sr.profile(old)
        for key in ('first','last','nickname','nickname2','finisher','height','weight','year','month','day'):
            if key not in profile or key not in before or ordinal and not tr.modern:continue
            trial=dict(profile);trial[key]=before[key]
            try:
                files=tr._edited_files(newrow,None,trial,restore=(key,));stage_text(a,files)
                tr=WrestlerRecords(a);newrow=rows_for(a,main,new_id)[ordinal];profile=tr.profile(newrow)
            except (ValueError,UnicodeError) as exc:proposal.add('Profile',None,key,'Blocked' if complete else 'Skipped',None,str(exc)+' Keep starter value.')
        sf={f.key:f for f in sr.details.fields(old)};tf={f.key:f for f in tr.details.fields(newrow)}
        sv=sr.details.read(old);out=bytearray(tr.data(newrow))
        for key,f in sf.items():
            if not key.startswith('profile.') or key.startswith('profile.voice') or ordinal and not tr.modern:continue
            if key not in tf:
                proposal.add('Profile',sv[key],f.label,'Adapt' if complete else 'Skipped',None,'No corresponding destination profile field; use destination native behavior.');continue
            source_options=f.options or sr.details._options.get(key.removeprefix('profile.'),())
            dest_options=tf[key].options or tr.details._options.get(key.removeprefix('profile.'),())
            if key=='profile.weight_class':
                # All three games store Junior/Free/Heavy/Super-heavy = 0/1/2/3
                # (II's display-to-storage table 3AA090; Red/Green draw order).
                value=sv[key]
                if value not in dict(dest_options):raise ValueError('Unrecognized weight-class selector.')
                tf[key].write(out,value,restore=True)
                proposal.add('Profile',sv[key],f.label,'Copy',value,'Same Junior/Free/Heavy/Super-heavy stored class ID in every game.')
                continue
            if key in ('profile.flip_name','profile.separator'):
                # These are the same stored selectors, despite localized labels.
                value=sv[key]
                if value not in dict(dest_options):raise ValueError('Unrecognized name-format selector.')
                tf[key].write(out,value,restore=True)
                proposal.add('Profile',value,f.label,'Copy',value,'Shared native name order/separator selector.')
                continue
            label=dict(source_options).get(sv[key]);matches={v for v,n in dest_options if label is not None and normal(n)==normal(label)}
            if len(matches)==1:
                value=next(iter(matches));tf[key].write(out,value,restore=True)
                proposal.add('Profile',sv[key],f.label,'Map',value,'Unique matching native option name.')
            else:proposal.add('Profile',sv[key],f.label,'Blocked' if complete else 'Skipped',None,'No unique destination profile option.')
        stage_text(a,{main:bytes(out)})
        tr=WrestlerRecords(a);newrow=rows_for(a,main,new_id)[ordinal]
        trial=snapshot(a);review=Proposal(proposal.name)
        try:
            trial,state=appearance(source.assets,trial,sr.selection(old),tr.selection(newrow),review,complete=complete)
            tt=WrestlerRecords(trial);rr=rows_for(trial,main,new_id)[ordinal]
            files=tt._edited_files(rr,state,tt.profile(rr));stage_text(trial,files)
            a=trial;destination.assets=a;proposal.dependencies.extend(review.dependencies)
        except (ValueError,IndexError,KeyError) as exc:
            proposal.add('Appearance',None,f'Attire {ordinal+1}','Blocked' if complete else 'Fallback',None,str(exc)+(' Appearance conversion failed; nothing will be installed.' if complete else ' Keep the complete validated starter appearance; discard this asset trial.'))
        # Resolve role names rather than coincidentally equal category numbers.
        tr=WrestlerRecords(a);newrow=rows_for(a,main,new_id)[ordinal]
        sv=sr.details.read(old);offset=0 if sr.modern==tr.modern else 2 if tr.modern else -2
        sound_pairs=[(k,k) for k in ('profile.voice1','profile.voice2')]
        sound_pairs += [(f'entrance.{cat+offset}',f'entrance.{cat}') for cat in (range(21,25) if sr.modern else range(19,23))]
        for dst,src in sound_pairs:
            if src not in sv or ordinal and not tr.modern and src.startswith('profile.voice'):continue
            trial=Source(snapshot(a),target.path,dict(destination.edits),dict(destination.files));review=Proposal(proposal.name)
            try:
                transfer=SoundTransfer(source,trial,review,cancelled,progress);transfer.maps=dict(sound_maps)
                value=transfer.map(dst,sv[src],source_key=src,add_unmatched=add_unmatched_sounds,
                                   keep=tr.details.read(newrow)[dst])
                tt=WrestlerRecords(trial.assets);rr=rows_for(trial.assets,main,new_id)[ordinal];out=bytearray(tt.data(rr))
                tt.details.apply(rr,out,{dst:value},restore=True);stage_text(trial.assets,{main:bytes(out)})
                a=trial.assets;destination=trial;sound_maps.update(transfer.maps);proposal.dependencies.extend(review.dependencies)
            except (ValueError,IndexError,KeyError) as exc:proposal.add('Sounds',sv[src],src,'Blocked' if complete else 'Skipped',None,str(exc)+(' Sound conversion failed; nothing will be installed.' if complete else ' Keep starter sound; discard this sound trial.'))
    if complete and any(d.action=='Blocked' for d in proposal.dependencies):return proposal
    # Imported content becomes the new wrestler's creation baseline, while
    # existing records keep their earlier defaults and their current edits.
    if a.profile==MODERN:
        from koctool.model.wrestler_additions import split,copy_to_roster,SIZE
        ds,rs=split(a.text.read(main));d=ds[new_id];payloads=[rs[struct.unpack_from('<H',d,2+i*2)[0]] for i in range(d[10])]
        baseline,check_id=copy_to_roster(defaults(target.assets.text,main),d,payloads,promotion)
        if check_id!=new_id:raise ValueError('Roster creation defaults have mismatched IDs.')
        stage_text(a,{main:a.text.read(main)},{main:baseline})
    else:
        from koctool.model.legacy_wrestler_additions import split,copy_to_roster
        arrays=split(a.text.read(main),a.text.read(main+1));payloads=[[bank[new_id]] for bank in arrays]
        base,header,check_id=copy_to_roster(defaults(target.assets.text,main),defaults(target.assets.text,main+1),payloads,0,promotion)
        if check_id!=new_id:raise ValueError('Roster creation defaults have mismatched IDs.')
        stage_text(a,{main:a.text.read(main),main+1:a.text.read(main+1)},{main:base,main+1:header})
    for row in rows_for(a,main,new_id):
        for active in (0,15):
            state=WrestlerRecords(a).selection(row);state.active=active;a.prepare(state,cancelled,complete=True)
    for path,doc,changes,game,baseline in ((a.iso_key,a.document,a.replacements,a.game,a.baseline),(a.text.iso_key,a.text.document,a.text.replacements,a.text.game,a.text.baseline)):
        destination.edits[path]=ArchiveEdit(doc,changes,game,None,baseline);destination.files[path]=build_archive(doc,changes,game)
    proposal.updates=[(p,e,destination.files[p]) for p,e in destination.edits.items() if e is not target.edits.get(p)]
    proposal.executable=a.executable;proposal.assets=a;proposal.target=(main,new_id,1)
    proposal.add('Wrestler',identity,proposal.name,'Add',new_id,'Append the converted wrestler with its attires, gameplay and assets; all adaptations are listed. Existing roster and created slots are preserved.' if complete else 'Append a normal-roster wrestler. Review every Skipped/Fallback row before importing; existing roster and created slots are preserved.')
    return proposal
