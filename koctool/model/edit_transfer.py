"""Native extraction and atomic, allocation-checked cross-game part imports."""
import copy
import struct
from dataclasses import dataclass,field
from pathlib import Path

from koctool.model.edit_mode import PROFILES
from koctool.model.expanded_assets import head_sources
from koctool.model.edit_catalog import CATEGORY_SLOTS
from koctool.model.edit_mode_assets import EditModeAssets, filename
from koctool.codecs.koc_assets import parse_texture, convert_texture_bytes, convert_model_bytes, parse_model, index4_palette_to_gs
from koctool.archive.archive_injection import prepare_replacement, build_archive


@dataclass
class ImportProposal:
    changes: dict
    plan: object
    numbers: list
    colours: dict
    names: dict
    text_changes: dict | None = None
    text_plan: object = None
    normalized_vertex_colours: int = 0
    head_flags: dict = field(default_factory=dict)
    executable: bytes | None = None   # set when names/colours need an executable patch (e.g. opening a head category)

    def __iter__(self):
        # Retain the existing three-value API for archive-only callers.
        return iter((self.changes, self.plan, self.numbers))


def component(result):
    state=result['state']
    if result.get('prop_preview'):return next(iter(result['component_entries']))
    return 'Head' if state.active in (0,5,15) else 'Outfit' if state.active in (16,17) and state.outfit_shape>=3 else 'Body'


def entries(result):
    return result.get('component_entries', {component(result):result['entry']})


def head_model_group(profile, number, assets=None):
    """Identify stock, older expanded and compact head model groups."""
    if assets is not None:
        from koctool.model.compact_heads import model_first
        return next((value for value in head_sources(assets) if model_first(profile,value)<=number<model_first(profile,value)+12),None)
    _,base,end,*_=PROFILES[profile]
    return (number-base)//12 if base<=number<end else None


def extraction_files(assets, result, family):
    numbers = list(dict.fromkeys(e.index for e in entries(result).values())) if family=='model' else result['texture_ids']
    output = {}
    for n in numbers:
        output[Path(filename(assets.files[n-1])).name] = assets.read_file(n)
        if family=='model' and n<len(assets.files) and assets.files[n].ext=='.parts':
            output[Path(filename(assets.files[n])).name] = assets.read_file(n+1)
    return output


def copy_picture(target, source, target_picture, source_picture):
    """Copy indexed pixels and palette exactly, retaining destination addresses."""
    destination, incoming = parse_texture(target), parse_texture(source)
    dst,src=destination.pictures[target_picture],incoming.pictures[source_picture]
    if (src.width,src.height,src.bits_per_pixel)!=(dst.width,dst.height,dst.bits_per_pixel):
        raise ValueError(f'Texture picture requires {dst.width} × {dst.height}, {dst.bits_per_pixel}-bit; '
                         f'the source is {src.width} × {src.height}, {src.bits_per_pixel}-bit. Choose a compatible part.')
    output=bytearray(target)
    if destination.format=='koc1':
        offset=sum(16+len(p.palette)+len(p.image) for p in destination.pictures[:target_picture])
        output[offset+1]=(src.picture_format<<4)|(output[offset+1]&15)
        offset+=16
        output[offset:offset+len(dst.palette)]=src.palette
        output[offset+len(dst.palette):offset+len(dst.palette)+len(dst.image)]=src.image
    else:
        offset=128
        for _ in range(target_picture):offset+=struct.unpack_from('<I',target,offset)[0]
        output[offset+16]=src.picture_format
        image_start=offset+128;palette_start=image_start+len(dst.image)
        output[image_start:palette_start]=src.image
        palette=index4_palette_to_gs(src.palette) if src.bits_per_pixel==4 else src.palette
        output[palette_start:palette_start+len(palette)]=palette
    result=bytes(output);actual=parse_texture(result).pictures[target_picture]
    if actual.image!=src.image or actual.palette!=src.palette:
        raise ValueError('Imported texture failed pixel/palette verification.')
    return result


def prepare_import(target, target_result, source, source_result, *, models=True, textures=True, name=False, colours=False, one_file=None, progress=None, default_values=None):
    """Validate assets, Default presets and optional name as one transaction."""
    if not any((models,textures,name,colours)):raise ValueError('Select at least one import option.')
    ts,ss=target_result['state'],source_result['state']
    tc,sc=component(target_result),component(source_result)
    cat=ts.active
    # Chest/judogi <-> entrance attire: all but the model (the two are fitted differently) -- the name, the textures
    # picture by picture on the body slots they share, the Color 1 / Color 2 defaults (the user, 2026-10-24: "Allow
    # for Name, Texture import"; it was the colours alone).
    cross_attire=one_file is None and {cat,ss.active}=={6,17} and not models
    if one_file is None and cat==ss.active==17 and (textures or models) and ts.outfit_shape!=ss.outfit_shape:
        raise ValueError('Choose a target slot with the same entrance attire shape.')
    if one_file is None and not cross_attire and (tc!=sc or (cat in CATEGORY_SLOTS and ss.active!=cat and {cat,ss.active}!={16,17})):
        raise ValueError('Choose the same part category as the destination shown above the browser.')
    from koctool.model.expanded_assets import is_added
    private_body=cat in (*range(6,15),17,19) and is_added(target,cat,ts.choices.get(cat,-1))
    if private_body and models:raise ValueError('Added parts reuse their existing fitted models. Import textures and colors for this part.')
    head_pair=None
    if one_file and one_file[2] is None:
        sn,dn,_,_=one_file
        source_head,target_head=head_model_group(source.profile,sn,source),head_model_group(target.profile,dn,target)
        if source_head is not None or target_head is not None:
            if source_head is None or target_head is None:
                raise ValueError('A head model must be imported into a head model destination.')
            head_pair=source_head,target_head
    elif one_file is None and tc=='Head' and models and not target_result.get('prop_preview'):
        head_pair=(ss.entrance_head if ss.active==15 else ss.head,
                   ts.entrance_head if ts.active==15 else ts.head)
    changes=dict(target.replacements);imported=[];normalized_colours=0
    def stage(number,data,label,strict=True):
        nonlocal changes
        if progress:progress(f'Importing {filename(target.files[number-1])} ({len(imported)+1})…')
        if strict:
            changes,_=target.stage_bytes(number,data,path=label,changes=changes)
        else:
            prepared=prepare_replacement(target.document,number-1,data,'Match original',label,target.game)
            from dataclasses import replace
            changes[number-1]=replace(prepared,asset_data=data,append_group=getattr(changes.get(number-1),"append_group",1),creation=getattr(changes.get(number-1),"creation",()))
        imported.append(number)
    def model(source_number,target_number,strict=True):
        nonlocal normalized_colours
        payload=source.read_file(source_number)
        if parse_model(payload).format!=target.game:
            scale=4096 if head_model_group(source.profile,source_number,source) is not None else 16
            payload,conversion=convert_model_bytes(payload,target.game,position_scale=scale)
            normalized_colours+=conversion.normalized_vertex_colours
        stage(target_number,payload,f'{source.archive}/file{source_number}.mdl',strict)
        if strict and source_number<len(source.files) and source.files[source_number].ext=='.parts':
            from koctool.codecs.part_map import parse_part_map
            if (target_number>=len(target.files) or target.files[target_number].ext!='.parts'
                    or parse_part_map(source.read_file(source_number+1))!=parse_part_map(target.read_file(target_number+1))):
                raise ValueError('These models use different body/outfit slot layouts. Choose a model with the same allocation.')
    if head_pair is not None:
        # One character has twelve fitted heads sharing one texture. Transfer
        # every fit together so changing body type/size does not break the head.
        source_head,target_head=head_pair
        from koctool.model.compact_heads import files as head_files
        source_model,sn=head_files(source,source_head);target_model,dn=head_files(target,target_head)
        for fit in range(12):model(source_model+fit,target_model+fit,False)
        if textures:
            payload=source.read_file(sn)
            if parse_texture(payload).format!=target.game:payload=convert_texture_bytes(payload,target.game)[0]
            stage(dn,payload,f'{source.archive}/file{sn}.tm2',False)
    elif one_file:
        sn,dn,sp,dp=one_file
        if sp is None:model(sn,dn)
        else:
            data=copy_picture(target.read_file(dn),source.read_file(sn),dp,sp)
            stage(dn,data,f'{source.archive}/file{sn}.tm2')
    elif target_result.get('prop_preview'):
        te,se=entries(target_result),entries(source_result)
        if not source_result.get('prop_preview') or set(te)!=set(se):
            raise ValueError('Choose a source with the same belt/accessory components.')
        if models:
            for role in te:model(se[role].index,te[role].index)
        if textures:
            targets={(c['component'],c['picture']):c for c in target_result['cards']}
            for card in source_result['cards']:
                target_card=targets.get((card['component'],card['picture']))
                if target_card is None:raise ValueError('The source prop uses a different texture allocation.')
                sn,dn=card['file_id'],target_card['file_id']
                current=current_payload(target,changes,dn)
                payload=copy_picture(current,source.read_file(sn),target_card['picture'],card['picture'])
                stage(dn,payload,f'{source.archive}/file{sn}.tm2')
    else:
        if models:
            model(entries(source_result)[sc].index,entries(target_result)[tc].index)
        if textures:
            # Use the same isolated scope as the visible source. Following an
            # elbow's entire texture chain would also replace the other sleeve
            # and even trousers. Parent garments already include their links.
            from koctool.model.part_preview import part_slots
            scope=part_slots(source,ss,source_result['choice'])
            slots=({0,1,2,3} if cat==17 and ts.outfit_shape==1 else set(CATEGORY_SLOTS[cat])) if private_body else set(range(22)) if scope is None else scope
            target_cards={(c.get('component',tc),c['slot'],c['picture'] if tc=='Head' else 0):c for c in target_result['cards']}
            for card in source_result['cards']:
                if card.get('component',sc)!=sc or sc!='Head' and card['slot'] not in slots:continue
                key=(tc,card['slot'],card['picture'] if tc=='Head' else 0)
                if key not in target_cards:raise ValueError('The selected source uses a body slot absent from the destination.')
                dst=target_cards[key];sn,dn=card['file_id'],dst['file_id']
                current=current_payload(target,changes,dn)
                data=copy_picture(current,source.read_file(sn),dst['picture'],card['picture'])
                stage(dn,data,f'{source.archive}/file{sn}.tm2')
    if (models or textures) and not imported:raise ValueError('This selection has no importable models or textures.')
    # Validate the assembled destination before returning anything to the UI.
    if progress:progress('Checking the assembled model and allocated textures…')
    candidate=EditModeAssets(target.profile,target.document,target.original_files,changes,target.baseline,target.executable)
    candidate.text=target.text
    from koctool.model.expanded_assets import annotate_heads
    annotate_heads(candidate);state=copy.deepcopy(ts)
    from koctool.model.part_colour_transfer import part_defaults,head_palette_import
    head_flags=head_palette_import(target,ts,source,ss) if colours or head_pair is not None else {}
    if head_pair is not None:
        from koctool.model.head_glasses import imported_head_glasses
        head_flags.update(imported_head_glasses(target,source,*head_pair))
    colours=part_defaults(target,target_result,source,source_result) if colours else {}
    if target.profile=='SLPM_656.02' and source.profile!=target.profile and ts.active in (0,15) and ss.active in (0,15) and one_file is None and (models or textures):
        # The incoming head's skin must never retain an unrelated destination
        # preset, even when other Default Colors were deliberately excluded.
        from koctool.model.head_defaults import imported_head_skin,shared_head_rows
        from koctool.model.edit_text_catalogue import TextRef
        converted=imported_head_skin(target,ts,source,ss)
        colours.update({TextRef('part_palette',target.text.number,i,size=0,extra=c):converted if c==0 else 0xffff
                        for c,i in shared_head_rows(target,ts.active,ts.choices[ts.active])})
    if default_values:
        from koctool.model.part_colour_transfer import import_colour_fields
        allowed={ref for key,kind,label,value,ref in import_colour_fields(target,ts) if ref is not None}
        if not set(default_values)<=allowed:raise ValueError('A selected colour does not belong to this destination part.')
        colours.update(default_values)
    # The entrance menu switch belongs with head settings; only palette values
    # are serialized as per-channel colour edits.
    for field in tuple(colours):
        if field.kind == 'part_palette_mode':
            head_flags[field] = colours.pop(field)
    if private_body:colours={ref:value for ref,value in colours.items() if ref.extra==cat and ref.index==ts.choices[cat]}
    names={};text_changes=text_plan=text_executable=None
    if colours or name or head_flags:
        from koctool.model.edit_text_catalogue import EditTextCatalogue,fullwidth_text
        catalogue=EditTextCatalogue(target)
        if name:
            index=ts.choices.get(cat);source_index=ss.choices.get(ss.active)
            if index is None or source_index is None:
                raise ValueError('Select the source and destination parts before importing a name.')
            from koctool.model.head_defaults import shared_head_rows
            destinations=shared_head_rows(target,cat,index) if cat in (0,15) else ((cat,index),)
            title=fullwidth_text(source.category(ss.active)[source_index]['name'])
            names.update((catalogue.part(c,i),title) for c,i in destinations)
        if progress:progress('Importing and checking part name and Default color presets…' if name else 'Importing and checking Default color presets…')
        # Names and presets share the catalogue file. Stage them together so
        # neither replacement overwrites the other, and validate before commit.
        text_changes,text_plan,text_executable=catalogue.stage_many({**colours,**names,**head_flags})
        candidate.text=copy.copy(target.text);candidate.text.install(text_changes)
        if (colours or head_flags) and not target_result['scene'].get('composite',False):
            from koctool.model.part_preview import preview_selection
            state=preview_selection(candidate,ts,ts.active,ts.choices[ts.active])
    candidate.prepare(state,complete=target_result['scene'].get('composite',False))
    if head_pair is not None:
        from koctool.model.materials import required_texture_materials, material_mapping, texture_signatures
        from koctool.viewers.ModelViewer import prepare_preview_scene
        signatures=texture_signatures(candidate.read_file(dn))
        for fit in range(12):
            data=candidate.read_file(target_model+fit);scene=prepare_preview_scene(data)
            mats=required_texture_materials(data,scene['blocks'],scene['geometry_cache'])
            if len(material_mapping(mats,signatures))!=len(mats):raise ValueError('A fitted head lacks an allocated picture.')
    return ImportProposal(changes,build_archive(target.document,changes,target.game) if imported else None,
                          list(dict.fromkeys(imported)),colours,names,text_changes,text_plan,normalized_colours,head_flags,text_executable)


def current_payload(assets,changes,number):
    value=changes.get(number-1)
    if value is None:return assets.read_file(number)
    if value.asset_data is not None:return value.asset_data
    from koctool.viewers.ArchivePreview import preview_payload
    return preview_payload(value.data,len(value.data),value.uncomp_size,bool(value.comp_flag))
