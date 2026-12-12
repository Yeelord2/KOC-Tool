"""KOC1 -> II wrestler data; reuse existing edit parts, never transfer their assets."""
from koctool.model.edit_catalog import outfit_shape_source
import copy
from dataclasses import dataclass, field
from threading import Event

from koctool.model.wrestler_import import Source, Proposal, SoundTransfer, snapshot, stage_text, attire_gameplay_source
from koctool.model.wrestler_records import WrestlerRecords, MODERN
from koctool.model.wrestler_import_conversion import convert, normal
from koctool.model.moveset_import import Review as MovesReview, prepare as pack_moves


def identity(row):
    a=row.appearance
    return a.file,a.roster,a.costume


def row_at(records,key):
    return next(r for r in records.rows if identity(r)==tuple(key[:3]))


def reference_records(assets):
    from koctool.model.wrestler_additions import default_files
    original=snapshot(assets)
    original.text.document=original.text.original_document
    original.text.install(default_files(original.text))
    return WrestlerRecords(original)


def semantic_records(records, reference):
    """Use baseline labels for matching; keep current record layouts and values."""
    result=copy.copy(records);details=copy.copy(records.details)
    details.records=result;details._field_cache={};details._read_cache={}
    native=reference.details
    details._options={key:tuple((code,dict(native._options.get(key,())).get(code,name)) for code,name in values)
                      for key,values in details._options.items()}
    details.strings=native.strings
    if len(details.logic_rows)==len(native.logic_rows):details.logic_rows=native.logic_rows
    if details.modern:
        details.move_options=[tuple((code,dict(native.move_options[i] if i<len(native.move_options) else ()).get(code,name))
                                    for code,name in values) for i,values in enumerate(details.move_options)]
    else:
        details.logic_groups=native.logic_groups
        details.legacy_menu=copy.copy(details.legacy_menu);details.legacy_menu.details=details
    result._details=details
    return result


def aliases(name):
    from koctool.model.caption_english import describe
    result={normal(name)}
    english=describe(name)
    if english:result.add(normal(english))
    return result


def part_names(assets, reference, cat, index):
    row=assets.category(cat)[index];result=aliases(row['name'])
    if cat==16 and assets.profile!='SLPM_656.02':
        # Legacy source is a loader-family code shared by many gown shapes;
        # the saved shape identity is the catalogue index, not that code.
        original=reference.assets.category(cat)
        if index<len(original):result.update(aliases(original[index]['name']))
        return result
    for original in reference.assets.category(cat):
        if original['source']!=row['source']:continue
        if cat==17 and outfit_shape_source(assets.profile,original)!=outfit_shape_source(assets.profile,row):continue
        result.update(aliases(original['name']))
    return result


def part_match_keys(cat, names):
    """Compare edited labels and stock aliases without losing part variants."""
    keys = set()
    for name in names:
        key = ''.join(normal(name).split())
        if not key:
            continue
        if cat in (0, 2, 6, 9, 10, 11, 12, 13, 14, 15):
            key = key.replace('セイバー', 'ベイダー').replace('sabre', 'vader').replace('saber', 'vader')
        if cat == 2 and key in ('エンペラー型', 'emperorbuild', 'vaderbuild'):
            key = 'vader'
        if cat == 2 and key == 'ベイダー':
            key = 'vader'
        if cat == 6:
            for variant in ('1', '2'):
                if key in (f'エンペラーvタンクトップ{variant}', f'エンペラーsタンクトップ{variant}',
                           f'emperorvtanktop{variant}', f'emperorstanktop{variant}'):
                    key = f'emperortanktop{variant}'
        if cat in (0, 15) and key in ('maskedvader', 'vadermask', 'maskvader'):
            key = 'マスクベイダー'
        if cat in (9, 10):
            if key in ('毛:ベイダーグローブ', 'ベイダーグローブ(毛)', 'vaderglove(hair)', 'vadergloves(hair)'):
                key = 'vaderglovehair'
            elif key in ('ベイダーグローブ', 'vadergloves'):
                key = 'vaderglove'
        if cat == 14 and key in ('ベイダーシューズ', 'vaderboots'):
            key = 'vadershoes'
        keys.add(key)
    return keys


def existing_appearance(source, target, old, current, sr, tr, add, *, matcher=None, matched_parts=None):
    from koctool.model.edit_mode import category_title, legacy_entrance_glasses
    from koctool.model.wrestler_appearance import part_rows, default_palette
    from koctool.model.part_colour_transfer import convert_colour
    result=copy.deepcopy(current);matched=set()
    # Shape/fit before designs; all selectors go through II's native eligibility.
    for cat in (2,3,4,16,1,0,15,*range(6,15),17):
        index=old.choices.get(cat)
        if index is None:continue
        incoming=source.category(cat)[index]['name'];names=part_names(source,sr,cat,index)
        choices=part_rows(target,result,cat)
        if cat==15:
            # The saved entrance-head field supports every allocated head,
            # including an added mask whose edit-menu family differs. Use the
            # same validated selector as the Appearance editor.
            from koctool.model.expanded_assets import head_sources
            allocated=set(head_sources(target))
            choices=[(i,row) for i,row in enumerate(target.category(cat)) if row['source'] in allocated]
        labelled = [(i, row, part_names(target,tr,cat,i)) for i, row in choices]
        candidates = [(i, row) for i, row, labels in labelled if names & labels]
        if not candidates:
            keys = part_match_keys(cat, names)
            candidates = [(i, row) for i, row, labels in labelled if keys & part_match_keys(cat, labels)]
        if cat in (2,3,4,16):
            shared=(old.body_type if cat==2 else old.body_size if cat==3 else old.body_shape if cat==4 else old.outfit_shape)
            limit={2:12,3:5,4:8,16:23}[cat]
            if 0<=shared<limit:
                candidates=[(i,row) for i,row in choices if row['source']==shared]
        # Aliases sharing a native design are equivalent; distinct designs are not.
        from koctool.model.edit_catalog import appearance_source
        identities={appearance_source(target.profile,cat,row) for _,row in candidates}
        content_match=False
        if len(identities)!=1:
            if matcher is None:
                from koctool.model.existing_part_match import ExistingPartMatcher
                matcher=ExistingPartMatcher(source,target)
            candidates=matcher.matches(cat,index,choices)
            identities={appearance_source(target.profile,cat,row) for _,row in candidates}
            content_match=len(identities)==1
        if len(identities)!=1:
            kept=result.choices.get(cat);label=target.category(cat)[kept]['name'] if kept is not None else '(native default)'
            add('Missing KOC2 part',index,f'{category_title(cat)}: {incoming}','Fallback',kept,
                f'No unique compatible KOC2 part. Keep {label}. No model, texture or catalogue entry is added.')
            continue
        chosen,row=candidates[0]
        try:
            # A linked component already installed by its parent is valid
            # even when the native menu disallows selecting it independently.
            linked = (cat in range(6,15) and chosen == result.choices.get(cat)
                      and all(i != chosen for i, _ in target.allowed(cat,result)))
            if cat==15:
                from koctool.model.wrestler_appearance import select_entrance_head
                select_entrance_head(target,result,chosen)
            elif not linked:
                target.select(result,cat,chosen)
        except ValueError as exc:
            add('Missing KOC2 part',index,f'{category_title(cat)}: {incoming}','Fallback',None,str(exc));continue
        matched.add(cat)
        if matched_parts is not None:matched_parts[cat]=chosen
        add('Appearance',index,f'{category_title(cat)}: {incoming}','Reuse',chosen,
            f'Use existing KOC2 part {row["name"]}. '+
            ('Exact texture/palette content and all twelve fitted head models match.' if content_match and cat in (0,15) else
             'Exact texture pixels, palettes and picture layouts match.' if content_match else
             'Its KOC2 model and fitting are retained.'))
    converted={}
    for key,value in old.palettes.items():
        if key in ('skin','hair','eyes'):cat=0;kind=key
        else:
            try:cat=int(key.split('.')[0])
            except ValueError:continue
            kind='fabric'
        if cat not in matched and kind != 'skin':continue
        try:
            if value is None:value=default_palette(source,old,cat,key,kind)
            if value is None:continue
            token=(kind,value)
            if token not in converted:
                if kind=='skin':
                    from koctool.model.skin_colour_conversion import head_skin_usage, match_applied_skin
                    usage = head_skin_usage(source, old.head)
                    converted[token]=match_applied_skin(source.palette_engine,target.palette_engine,value,usage)
                else:converted[token]=convert_colour(source.palette_engine,target.palette_engine,value,kind)
            result.palettes[key]=converted[token]
            if kind=='skin':
                add('Appearance colours',value,'Skin tone','Map',converted[token],
                    'Closest playable KOC2 preset using visible KOC1 face colours and the body palette. Saved manual colour corrections still take precedence.')
        except (ValueError,IndexError,KeyError) as exc:
            add('Appearance colours',None,key,'Fallback',None,f'Keep the KOC2 colour: {exc}')
    flags=list(result.head_flags)
    for cat in (0,15):
        if cat in matched:
            i=int(cat==15);value=old.head_flags[i]
            flags[i]=(flags[i]&0x11)|(4 if value&0x200 else 0)|(2 if not value&0x300 else 0)
    result.head_flags=tuple(flags)
    # Legacy combines belts, accessories and glasses into one menu index.
    index=old.choices.get(18,0);count=21 if source.profile=='SLPM_652.06' else 15
    for cat,code in ((19,index%count),(20,index//(2*count))):
        if code==0:
            value=0
        else:
            # A plain legacy belt row carries the belt's name; combined accessory
            # labels have no verified one-to-one split, so report those explicitly.
            label=source.category(18)[index%count]['name'] if cat==19 else source.category(18)[index]['name']
            candidates=[r['source'] for i,r in enumerate(target.category(cat))
                        if aliases(label)&part_names(target,tr,cat,i)]
            value=candidates[0] if len(set(candidates))==1 else None
        if value is None:
            add('Missing KOC2 part',index,'Belt / accessories','Fallback',None,
                'No unique mapping from the KOC1 combined options menu. Keep the KOC2 belt/accessory.');continue
        setattr(result,'belt' if cat==19 else 'accessory',value)
    enabled=list(result.mask_enabled);enabled[1]=legacy_entrance_glasses(source.profile,index)
    result.mask_enabled=tuple(enabled)
    # Sunglasses capability differs; retain matching II head's supported layer.
    if old.glasses!=current.glasses:
        add('Appearance',None,'Match sunglasses','Fallback',None,'Keep the KOC2 head’s sunglasses setting; the legacy frame selectors differ.')
    if converted:
        add('Appearance colours',None,'Colour palettes','Adapt',None,
            'Convert KOC1 colour settings to the closest applied KOC2 colour ramps; retain existing KOC2 textures.')
    return result


@dataclass
class ImportPlan:
    source: Source
    base: Source
    destination: Source
    target: tuple
    pairs: list
    dependencies: list=field(default_factory=list)
    moves: dict=field(default_factory=dict)
    new: bool=False
    _initial: Source | None=None
    appearance_origins: dict=field(default_factory=dict)

    def add(self, attire, category, src, name, action, dest, detail):
        from koctool.model.wrestler_import import Dependency
        if action=='Blocked':action='Fallback'
        self.dependencies.append(Dependency(category,src,f'Attire {attire} · {name}',action,dest,detail))


def prepare(source, target, destination, source_identity, *, bank=None, all_attires=True, new=False,
            names=False, sounds=True, add_unmatched_sounds=False, source_reference=None, target_reference=None, cancelled=None, progress=None,
            corrections=None, move_corrections=None):
    cancelled=cancelled or Event();progress=progress or (lambda *a:None)
    if source.assets.profile==MODERN or target.assets.profile!=MODERN or destination[0]!=2000:
        raise ValueError('Choose KOC1 Red/Green and a KOC2 normal-roster destination.')
    source=attire_gameplay_source(source,*source_identity[:2],bank)
    sr=WrestlerRecords(source.assets);source_reference=source_reference or reference_records(source.assets)
    target_reference=target_reference or reference_records(target.assets)
    a=snapshot(target.assets);destination_source=Source(a,target.path,dict(target.edits),dict(target.files))
    plan=ImportPlan(source,target,destination_source,tuple(destination),[],new=new)
    def check():
        if cancelled.is_set():raise InterruptedError('Import cancelled.')
    def add_record(operation):
        from koctool.model.wrestler_additions import prepare as addition
        records=WrestlerRecords(a);row=row_at(records,plan.target)
        changes,_,exe,new_target=addition(a,*plan.target[:3],operation=operation,promotion=row.stable)
        a.text.install(changes);a.executable=exe;a.palette_engine.exe=exe
        return new_target
    if new:
        plan.target=add_record('copy');names=True
    incoming=sorted((r for r in sr.rows if (r.appearance.file,r.appearance.roster)==tuple(source_identity[:2])),key=lambda r:r.appearance.costume)
    if not incoming:raise ValueError('The selected source wrestler has no attires.')
    if not all_attires:incoming=[next(r for r in incoming if r.appearance.costume==source_identity[2])]
    for old in incoming:
        check();slot=old.appearance.costume if all_attires else plan.target[2]
        while not any(r.appearance.costume==slot for r in WrestlerRecords(a).rows
                      if (r.appearance.file,r.appearance.roster)==tuple(plan.target[:2])):
            add_record('attire')
        plan.pairs.append((identity(old),(plan.target[0],plan.target[1],slot)))
    semantic_source=semantic_records(sr,source_reference)
    sound_maps={}
    from koctool.model.existing_part_match import ExistingPartMatcher
    part_matcher=ExistingPartMatcher(source.assets,a,cancelled)
    for old_key,new_key in plan.pairs:
        check();slot=new_key[2];old=row_at(sr,old_key)
        add=lambda *args:plan.add(slot,*args)
        add('Source gameplay', old.gameplay_bank, f'Stored bank {old.gameplay_bank + 1}', 'Map', None,
            'Selected by the source attire.' if bank is None else 'Manual bank override.')
        progress(f'Converting attire {slot}: profile, skills, parameters and COM logic…')
        tr=WrestlerRecords(a);row=row_at(tr,new_key);semantic_target=semantic_records(tr,target_reference)
        review=Proposal(old.appearance.name)
        converted=convert(semantic_source,old,semantic_target,row,review,cancelled,adapt=True,tolerant=True)
        # Moves use the separate reviewable converter, with original-name aliases.
        details={k:v for k,v in converted.values.items() if k.startswith(('skill.','parameter.','logic.'))}
        output=bytearray(tr.data(row));tr.details.apply(row,output,details,restore=True)
        stage_text(a,{2000:bytes(output)})
        for dep in review.dependencies:
            if dep.category in ('Parameters','Skills','Special skills','COM logic'):
                add(dep.category,dep.source,dep.name,dep.action,dep.destination,dep.detail)
        tr=WrestlerRecords(a);row=row_at(tr,new_key)
        profile=tr.profile(row);incoming_profile=sr.profile(old)
        from koctool.model.wrestler_import import destination_promotions
        source_promotions=sr.stable_names(old);source_original=source_reference.stable_names(old)
        affiliation=aliases(source_promotions[old.stable])
        if old.stable<len(source_original):affiliation.update(aliases(source_original[old.stable]))
        native_promotions=target_reference.stable_names(row)
        promotions=tr.stable_names(row);available={p.id for p in destination_promotions(a)}
        matching=[i for i,name in enumerate(promotions) if i in available and affiliation &
                  (aliases(name)|(aliases(native_promotions[i]) if i<len(native_promotions) else set()))]
        if len(matching)==1:
            incoming_profile['stable']=matching[0]
        else:
            incoming_profile['stable']=profile['stable']
            add('Profile',old.stable,'Affiliation','Fallback',profile['stable'],
                'No unique available KOC2 promotion matches the source. Keep the destination promotion.')
        keys=('height','weight','year','month','day','stable')+(('first','last','nickname','finisher') if names else ())
        for key in keys:
            candidate=dict(profile,**{key:incoming_profile[key]})
            try:
                changed=tr._edited_files(row,None,candidate)
                stage_text(a,changed);tr=WrestlerRecords(a);row=row_at(tr,new_key);profile=tr.profile(row)
                add('Profile',None,key,'Copy',None,f'{key}: {incoming_profile[key]}')
            except (ValueError,UnicodeError) as exc:add('Profile',None,key,'Fallback',None,str(exc)+' Keep the KOC2 text/value.')
        sf={f.key:f for f in semantic_source.details.fields(old)}
        semantic_target=semantic_records(tr,target_reference);tf={f.key:f for f in semantic_target.details.fields(row)}
        sv=semantic_source.details.read(old);out=bytearray(tr.data(row))
        for key,f in sf.items():
            if not key.startswith('profile.') or key.startswith('profile.voice') or key not in tf:continue
            if not names and key in ('profile.flip_name','profile.separator'):continue
            if key in ('profile.weight_class','profile.flip_name','profile.separator'):value=sv[key]
            else:
                label=dict(f.options or semantic_source.details._options.get(key[8:],())).get(sv[key])
                choices=tf[key].options or semantic_target.details._options.get(key[8:],())
                found={code for code,name in choices if label is not None and aliases(label)&aliases(name)}
                value=next(iter(found)) if len(found)==1 else None
            if value is None:
                add('Profile',sv[key],f.label,'Fallback',None,'No unique KOC2 option; keep the current value.');continue
            tf[key].write(out,value,restore=True)
            add('Profile',sv[key],f.label,'Map',value,'Corresponding native profile option, matched using original labels.')
        stage_text(a,{2000:bytes(out)})
        tr=WrestlerRecords(a);row=row_at(tr,new_key)
        current=tr.selection(row)
        state=existing_appearance(source.assets,a,sr.selection(old),current,source_reference,target_reference,add,
                                  matcher=part_matcher)
        from koctool.model.koc1_appearance_memory import origin,apply_saved
        source_origin=origin(source.assets,old,sr.selection(old))
        plan.appearance_origins[new_key]=source_origin
        if corrections is not None:
            resolved=set()
            state=apply_saved(corrections,source_origin,a,state,add,cancelled,resolved)
            from dataclasses import replace
            from koctool.model.edit_mode import category_title
            for cat in resolved:
                prefix=f'Attire {slot} · {category_title(cat)}: '
                plan.dependencies=[replace(dep,category='Saved corrections',action='Reuse',destination=state.choices[cat],
                                           detail='Use your saved, validated KOC2 replacement part.')
                                   if dep.category=='Missing KOC2 part' and dep.name.startswith(prefix) else dep
                                   for dep in plan.dependencies]
        try:
            state.active=4
            # Validate the native part selections and both body/entrance assemblies.
            for active in (4,15):
                state.active=active;a.prepare(state,cancelled,complete=True)
            appearance_files=tr._edited_files(row,state,tr.profile(row))
            output=bytearray(appearance_files.get(2000,tr.data(row)))
            # Sunglasses, opacity and entrance props are detail fields; the
            # appearance-byte helper deliberately leaves them to that editor.
            extra={f'glasses.{label}':int(state.mask_enabled[i]) for i,label in enumerate(('MATCH','ENTRANCE'))}
            extra.update({f'glasses_alpha.{label}':state.mask_alpha[i] for i,label in enumerate(('MATCH','ENTRANCE'))})
            extra.update({'entrance.19':state.belt,'entrance.20':state.accessory})
            tr.details.apply(row,output,extra,restore=True)
            appearance_files[2000]=bytes(output);stage_text(a,appearance_files)
        except (ValueError,IndexError,KeyError) as exc:
            add('Appearance',None,'Complete appearance','Fallback',None,str(exc)+' Keep the complete destination appearance.')
        if sounds:
            from koctool.model.crowd_chants import assign
            chant_record = WrestlerRecords(a)
            chant_row = row_at(chant_record, new_key)
            output = bytearray(chant_record.data(chant_row))
            assign(source.assets, old, chant_row, output, add)
            stage_text(a, {2000: bytes(output)})
            for dst,src in [('profile.voice1','profile.voice1'),('profile.voice2','profile.voice2')]+[(f'entrance.{i+2}',f'entrance.{i}') for i in range(19,23)]:
                check();progress(f'Converting attire {slot}: {src}…')
                trial=Source(snapshot(a),target.path,dict(destination_source.edits),dict(destination_source.files));notes=Proposal('Sounds')
                try:
                    transfer=SoundTransfer(source,trial,notes,cancelled,progress);transfer.maps=dict(sound_maps)
                    current_records=WrestlerRecords(a)
                    keep=current_records.details.read(row_at(current_records,new_key))[dst]
                    value=transfer.map(dst,sv[src],source_key=src,add_unmatched=add_unmatched_sounds,keep=keep)
                    rr=WrestlerRecords(trial.assets);r=row_at(rr,new_key);out=bytearray(rr.data(r))
                    rr.details.apply(r,out,{dst:value},restore=True);stage_text(trial.assets,{2000:bytes(out)})
                    a=trial.assets;destination_source=trial;sound_maps.update(transfer.maps)
                    for dep in notes.dependencies:add(dep.category,dep.source,dep.name,dep.action,dep.destination,dep.detail)
                except (ValueError,IndexError,KeyError) as exc:add('Sounds',sv.get(src),src,'Fallback',None,str(exc)+' Keep the KOC2 sound.')
        tr=WrestlerRecords(a);row=row_at(tr,new_key)
        points=tr.details.points.calculate(tr.details.read(row))
        if points.total>400 or points.special>60:
            add('Edit points',None,'Native roster ratings','Adapt',None,
                f'This conversion totals {points.total} edit points ({points.special} special-skill points). '
                'Ratings are preserved for the normal roster; copying this wrestler into a created-wrestler slot may require reducing points.')
    if a.replacements!=target.assets.replacements:
        raise ValueError('This import unexpectedly changed edit-part assets.')
    destination_source.assets=a;plan.destination=destination_source
    tr=WrestlerRecords(a)
    for old_key,new_key in plan.pairs:
        plan.moves[new_key[2]]=MovesReview(sr,row_at(sr,old_key),tr,row_at(tr,new_key),
                                           source_reference=source_reference,target_reference=target_reference)
        if move_corrections is not None:
            from koctool.model.koc1_move_memory import apply_saved
            apply_saved(plan.moves[new_key[2]],move_corrections)
    plan._initial=Source(a,target.path,dict(destination_source.edits),dict(destination_source.files))
    return plan


def finish(plan, *, moves=True, finishers=True):
    """Pack the exact reviewed choices; do not recompute or import part assets."""
    source=plan._initial
    a=snapshot(source.assets)
    notices=[]
    if moves:
        for _,key in plan.pairs:
            review=plan.moves[key[2]];changes,notes=review.result(finishers=finishers);notices.extend(notes)
            records=WrestlerRecords(a)
            changeset,_=pack_moves(records,row_at(records,key),review.base,changes)
            a.text.install(changeset)
    if plan.new:
        import struct
        from koctool.model.wrestler_additions import split,defaults,copy_to_roster
        descriptors,records=split(a.text.read(2000));descriptor=descriptors[plan.target[1]]
        payloads=[records[struct.unpack_from('<H',descriptor,2+i*2)[0]] for i in range(descriptor[10])]
        baseline,identity=copy_to_roster(defaults(plan.base.assets.text,2000),descriptor,payloads,descriptor[11])
        if identity!=plan.target[1]:raise ValueError('Imported wrestler baseline IDs do not match.')
        stage_text(a,{2000:a.text.read(2000)},{2000:baseline})
    from koctool.archive.archive_injection import build_archive
    from koctool.projects.project_replacements import ArchiveEdit
    from koctool.projects.file_replacement import FileReplacement
    edits={key:value for key,value in source.edits.items() if value is not plan.base.edits.get(key)}
    files={key:value for key,value in source.files.items() if value is not plan.base.files.get(key)}
    text=a.text
    edits[text.iso_key]=ArchiveEdit(text.document,dict(text.replacements),text.game,None,text.baseline)
    files[text.iso_key]=build_archive(text.document,text.replacements,text.game)
    if a.executable!=plan.base.assets.executable:files[a.executable_key]=FileReplacement(a.executable)
    if a.iso_key in edits or a.iso_key in files:
        raise ValueError('Part archive changes are not permitted by this importer.')
    return a,edits,files,notices
