"""Assemble the edit rest pose using the game's head joint and offset table."""
import copy
import struct
import numpy as np
from koctool.model.edit_mode import II_ENTRANCE_TYPES, KOC1_ENTRANCE_TYPES
from koctool.model.materials import model_materials, material_mapping
from koctool.model.part_names import model_part_names

# Executable file offsets. II's second table is used for body shape 1.
HEAD_OFFSETS = {'SLPM_656.02':0x230AA8, 'SLPM_651.76':0x16ACD0, 'SLPM_652.06':0x17E670}


def head_translation(assets, body, state):
    data = body['scene']['model_data']
    joint = body['scene']['chunks'][12]['offset']
    # Chunk +0x30 stores the bind-pose world position. The draw routine
    # builds joint 12's matrix; 0x1072FC attaches the head to that matrix.
    position = np.array(struct.unpack_from('<3f',data,joint+0x30))
    table = HEAD_OFFSETS[assets.profile]
    if assets.profile == 'SLPM_656.02' and state.body_shape == 1:table += 40
    y,z = struct.unpack_from('<2f',assets.executable,table+state.body_size*8)
    # The loader rounds to sixteenths before setting the translation.
    position += (0,round(y*16)/16,round(z*16)/16)
    return position * (1,-1,-1)


def outfit_hidden(assets, shape):
    """II EE 0x1073A0 dispatches the twenty outerwear shapes."""
    if assets.profile != 'SLPM_656.02':
        return set(),set()
    target = struct.unpack_from('<I',assets.executable,0x2A68F0+(shape-3)*4)[0]
    if target in (0x1073E8,0x107448):
        body = set(struct.unpack_from('<8I',assets.executable,0x230B88))
        return body,{13 if target==0x1073E8 else 39}
    if target == 0x1074A8:
        return set(struct.unpack_from('<4I',assets.executable,0x230BA8)),set()
    return set(),set()


def prepare_complete(assets, state, cancelled, *, only_props=False):
    entrance = only_props or state.active in (15,16,17)
    base_state = copy.deepcopy(state)
    base_state.active = 16 if entrance else 4
    outer = None
    if entrance and state.outfit_shape >= 3:
        outer = assets._prepare_part(base_state,cancelled)
        base_state.active = 4
        base_state.body_type = (II_ENTRANCE_TYPES if assets.profile=='SLPM_656.02' else KOC1_ENTRANCE_TYPES)[state.body_type]
    body = assets._prepare_part(base_state,cancelled)
    head_state = copy.deepcopy(state);head_state.active = 15 if entrance else 0
    head = assets._prepare_part(head_state,cancelled)
    if cancelled.is_set() or body is None or head is None:return None
    primary=head if state.active in (0,5,15) else outer or body
    attach_state = copy.deepcopy(state)
    if entrance and state.outfit_shape==2:attach_state.body_shape=1
    translation = head_translation(assets,body,attach_state)
    hidden_body,hidden_outer = outfit_hidden(assets,state.outfit_shape) if outer else (set(),set())
    from koctool.model.hand_models import prepare_hands
    hands,hidden_hands=prepare_hands(assets,state,body,cancelled,entrance=entrance) if not only_props else ([],set())
    hidden_body.update(hidden_hands)
    # Draw the head first so body clothing and outerwear are submitted after it.
    # Keep this order for the file list, texture cards and layer tree as well.
    components = [(head,translation,set(),'Head'),(body,np.zeros(3),hidden_body,'Body')]
    if outer:components.append((outer,np.zeros(3),hidden_outer | hidden_hands,'Outfit'))
    components.extend(hands)
    from koctool.model.entrance_props import prepare_props
    components.extend(prepare_props(assets,state,body,cancelled,entrance=entrance))
    if only_props:
        components=[c for c in components if c[3] not in ('Head','Body','Outfit','Gi Belt') or c[3]=='Head' and state.glasses]
        # A None row still provides a valid scene, hidden by the isolated view.
        if not components:components=[(head,translation,set(),'Head')]
        primary=dict(body,entry=components[0][0]['entry'])
    return assemble_components(assets,state,primary,components,cancelled,
                               head_translation=tuple(translation),prop_preview=only_props)


def prepare_hand_preview(assets,state,cancelled):
    from koctool.model.hand_models import prepare_hands
    body=assets._prepare_part(state,cancelled)
    if body is None or cancelled.is_set():return None
    hands,hidden=prepare_hands(assets,state,body,cancelled)
    if not hands:return body
    return assemble_components(assets,state,body,[(body,np.zeros(3),hidden,'Body'),*hands],cancelled)


def assemble_components(assets,state,primary,components,cancelled,**metadata):
    # Palette/garment changes usually keep the same meshes. Retain their
    # transformed arrays and identity so the viewport can retain its VBOs.
    cache=getattr(assets,'_assembly_geometry',{})
    cache_key=tuple((id(r['scene']['geometry_cache']),tuple(shift),tuple(sorted(hidden)),r['entry'].index)
                    for r,shift,hidden,_ in components)
    cached=cache.get(cache_key)
    blocks,chunks,geometry,pictures,cards,entries = [],[],{},[],[],[]
    roles,details,bounds = {},{},[]
    animation_components = {}
    data = bytearray()
    for result,shift,hidden,component in components:
        if cancelled.is_set():return None
        scene = result['scene'];entry = result['entry'];entries.append(entry)
        source = scene['model_data'];offset = len(data)
        if not cached:data.extend(source)
        mats = model_materials(source,scene['blocks'])
        if not cached:names,subnames,_ = model_part_names(mats,scene['blocks'],scene['chunks'],scene['geometry_cache'],entry)
        source_pictures = scene['automatic_result'][0]
        bindings = material_mapping(mats,[p[3]['signature'] for p in source_pictures])
        # A head and a body can use identical TEX0 addresses. Bind inside each
        # component first, then namespace the keys; never match across models.
        keys = {key:key+struct.pack('<I',entry.index) for key in mats}
        for i,p in enumerate(source_pictures):
            picture_metadata = dict(p[3],assembly_keys=tuple(keys[k] for k,j in bindings.items() if j==i),component=component)
            pictures.append((*p[:3],picture_metadata))
        cards.extend(dict(c,component=component) for c in result['cards'])
        if cached:continue
        from koctool.model.move_pose import component_binding
        binding = component_binding(scene,shift,component)
        animation_components[component] = binding
        binding['attachment'] = result.get('animation_parent_joint')
        for chunk in scene['chunks']:
            if chunk['index'] in hidden:continue
            chunks.append(dict(chunk,index=len(chunks),offset=chunk['offset']+offset,end=chunk['end']+offset))
        for block in scene['blocks']:
            chunk = next(c for c in scene['chunks'] if c['offset']<=block['sig_offset']<c['end'])
            if chunk['index'] in hidden:continue
            number = len(blocks);b = dict(block,index=number,render_key=keys[block['render_key']],component=component)
            for field in ('sig_offset','header_offset','vertex_offset','end_offset','chunk_limit'):
                if field in b:b[field]+=offset
            blocks.append(b)
            g = dict(scene['geometry_cache'][block['index']])
            g['vertices'] = (g['vertices']+shift).astype('float32')
            g['center'] = tuple(np.asarray(g['center'])+shift)
            geometry[number]=g
            binding['blocks'][number] = chunk['index']
            bounds.extend((g['vertices'].min(0),g['vertices'].max(0)))
            roles[number] = names.get(block['index'],component)
            if block['index'] in subnames:details[number]=subnames[block['index']]
    if not cached:
        low,high = np.min(bounds,axis=0),np.max(bounds,axis=0)
        cached=dict(primary['scene'],model_data=bytes(data),blocks=blocks,chunks=chunks,
            geometry_cache=geometry,scene_center=tuple((low+high)/2),scene_radius=float(np.linalg.norm(high-low)/2),
            prepared_part_names=(roles,details,'Model layers (remembered)'),composite=True,
            animation_components=animation_components)
        cached.pop('automatic_result',None)
        # Hold source scenes too: an evicted model's id must not be reused.
        cached['_assembly_sources']=tuple(r['scene']['geometry_cache'] for r,_,_,_ in components)
        if len(cache)>=4:cache.pop(next(iter(cache)))
        cache[cache_key]=cached;assets._assembly_geometry=cache
    scene=dict(cached,automatic_result=(pictures,'Allocated edit appearance',len(cached['blocks']),1))
    return dict(primary,state=copy.deepcopy(state),scene=scene,cards=cards,model_entries=entries,
        component_entries={component:result['entry'] for result,_,_,component in components},
        texture_ids=list(dict.fromkeys(c['file_id'] for c in cards)),**metadata)
