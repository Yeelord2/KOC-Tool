"""Assemble ring models using the native scene and texture-allocation tables."""
from types import SimpleNamespace
import math
import struct
import numpy as np
from koctool.model.edit_text_catalogue import executable_offset
from koctool.model.materials import model_materials,material_mapping
from koctool.model.textures import load_texture_data
from koctool.viewers.ModelViewer import prepare_preview_scene
from koctool.model.edit_assembly import assemble_components


def prepare_ring(assets,index,cancelled,only=None):
    """``only``: the names of the components to put in (KOC II: one piece of the ring alone, without ropes)."""
    text=assets.text;exe=assets.executable;modern=assets.profile=='SLPM_656.02'
    def word(address):return struct.unpack_from('<I',exe,executable_offset(exe,address,4))[0]
    if modern:return prepare_modern_ring(assets,index,cancelled,only)
    if not 0<=index<11:raise ValueError('Unknown ring ID.')
    green=assets.profile=='SLPM_652.06'
    base=word((0x27DEA8 if green else 0x26A4E8)+index*4)+1
    texture=word((0x27DF08 if green else 0x26A540)+index*4)+1
    count=text.document.entries[base-1].flag1
    numbers=[(base+i,None) for i in range(count)]
    # Each texture bank is uploaded consecutively. Model binding records
    # advance by GS allocation units, including the palette allocation.
    starts={};cursor=0
    for number in range(texture,texture+text.document.entries[texture-1].flag1):
        pp=load_texture_data(text.read(number),f'Texture {number-1:04X}')
        for picture in pp:
            starts[cursor]=(number,picture)
            _,_,w,h,psm=picture[3]['signature']
            cursor+=math.ceil((w*h*(4 if psm==20 else 8)//8+(64 if psm==20 else 1024))/256)
    binding=0x27D778 if green else 0x269DD8
    offsets=[];offset=0
    for i in range(count+1):
        offset+=struct.unpack_from('<h',exe,executable_offset(exe,binding+4*i,2))[0]
        offsets.append(offset)
    cache=getattr(assets,'_arena_scenes',None)
    if cache is None:cache=assets._arena_scenes={}
    components=[]
    for i,(number,tex) in enumerate(numbers):
        if cancelled.is_set():return None
        # Bank slots 1/2 are alternate ringside layouts; 3/4/5 are ceremony trophies.
        if i in (1,2,3,4,5):continue
        if only is not None and f'Ring component {i:04X}' not in only:continue
        raw=text.read(number)
        key=(number,id(raw))
        if key not in cache:
            if len(cache)>64:cache.pop(next(iter(cache)))
            cache[key]=prepare_preview_scene(raw)
        scene=cache[key];pictures=[];cards=[]
        start=offsets[i];end=next((v for v in offsets[i+1:] if v>start),cursor)
        entries=[]
        for position,(n,p) in starts.items():
            if start<=position<end:
                meta=dict(p[3]);tbp,cbp,w,h,psm=meta['signature']
                meta['signature']=(tbp+position-start,cbp+position-start,w,h,psm)
                entries.append((n,(*p[:3],meta)))
        for n,p in entries:
            pictures.append(p);cards.append(dict(file_id=n,picture=p[3]['picture']-1,image=p[1],slot=None,palette=p[3].get('palette',[]),palette_controls=()))
        mats=model_materials(scene['model_data'],scene['blocks'])
        if len(material_mapping(mats,[p[3]['signature'] for p in pictures]))!=len(mats):
            raise ValueError(f'Ring {index:04X}: texture allocation for component {i:04X} could not be verified.')
        entry=SimpleNamespace(index=number,filename=f'file{number-1:04X}.mdl',ext='.mdl')
        result=dict(entry=entry,cards=cards,scene=dict(scene,automatic_result=(pictures,'Ring textures',len(mats),1)))
        shift=np.zeros(3)
        components.append((result,shift,set(),f'Ring component {i:04X}'))
    if cancelled.is_set() or not components:return None
    result=assemble_components(assets,SimpleNamespace(active=100,glasses=False),components[0][0],components,cancelled)
    if result:
        result['scene']['prepared_part_names']=({b['index']:b['component'] for b in result['scene']['blocks']},{},'Ring components')
        result['prop_preview']=True
        if only is None:
            from koctool.model.arena_ropes import legacy_ropes
            legacy_ropes(result,assets,texture)
    return result


def transformed_scene(scene,angle=0):
    """Rotate component instances in viewport coordinates, including lighting."""
    t=math.radians(angle);co,si=math.cos(t),math.sin(t)
    rotation=np.array(((co,0,si),(0,1,0),(-si,0,co)))
    geometry={}
    for i,g in scene['geometry_cache'].items():
        geometry[i]=dict(g,vertices=(g['vertices']@rotation.T).astype('float32'),
            normals=(g['normals']@rotation.T).astype('float32'),
            face_normals=(g['face_normals']@rotation.T).astype('float32'),center=tuple(np.asarray(g['center'])@rotation.T))
    return dict(scene,geometry_cache=geometry)


def prepare_modern_ring(assets,index,cancelled,only=None):
    from koctool.model.arena_additions import layout_id
    from koctool.model.arena_parts import ring_files
    from koctool.model.model_render import build_geometry
    exe=assets.executable;text=assets.text
    def unpack(fmt,a):return struct.unpack_from(fmt,exe,executable_offset(exe,a,struct.calcsize(fmt)))
    base,tex=ring_files(assets,index)
    index=layout_id(exe,index)
    posts,pads,count,special,floor,_,extras,extra_pads=unpack('<2I4B2I',0x327C58+index*20)
    components=[];sources={}
    def add(number,texture,label,angle=0,shift=(0,0,0)):
        if cancelled.is_set():return
        if only is not None and label not in only:return
        key=(number,texture)
        if key not in sources:
            raw=text.read(number)
            if len(raw)==32 and raw[:4]==bytes.fromhex('00000060'):return
            scene=prepare_preview_scene(raw)
            # Ring world coordinates use sixteenths. The generic model heuristic
            # mistakes the large mat vertices for high-precision head geometry.
            if scene['vertex_format']=='koc2':
                geometry,center,radius=build_geometry(raw,scene['blocks'],'koc2',16.,drawing_flags=True)
                scene=dict(scene,geometry_cache=geometry,scene_center=center,scene_radius=radius,koc2_position_scale=16.)
            pictures=load_texture_data(text.read(texture),f'Texture {texture-1:04X}')
            mats=model_materials(raw,scene['blocks'])
            if len(material_mapping(mats,[p[3]['signature'] for p in pictures]))!=len(mats):
                raise ValueError(f'Ring {index:04X}: missing texture binding for {number-1:04X}.')
            scene=dict(scene,automatic_result=(pictures,'Ring textures',len(mats),1))
            cards=[dict(file_id=texture,picture=p[3]['picture']-1,image=p[1],slot=None,palette=p[3].get('palette',[]),palette_controls=()) for p in pictures]
            sources[key]=(scene,cards)
        scene,cards=sources[key]
        result=dict(entry=SimpleNamespace(index=number,filename=f'file{number-1:04X}.mdl',ext='.mdl'),
                    scene=transformed_scene(scene,angle),cards=cards)
        components.append((result,np.asarray(shift),set(),label))
    # EE 103180 allocates model slots 1..10; 103650 draws and instances them (the corner pieces' slots as
    # ring_corners picks them: the game's own, or a piece's own file in slots 8-10, drawn from the second texture).
    from koctool.model import ring_corners
    add(base,tex,'Mat and apron')
    for i in range(4):
        x,z,angle,height=unpack('<4f',posts+i*16)
        slot=ring_corners.slot_of(exe,index,f'pad{i+1}')
        add(base+slot-1,tex+(slot>=8),f'Corner {i+1} pad',angle,(x,height,-z))
    for i in range(4*count):
        x,z,angle,height=unpack('<4f',pads+i*16)
        slot=ring_corners.slot_of(exe,index,f'turnbuckle{i//count+1}')
        add(base+slot-1,tex+(slot>=8),f'Corner {i//count+1} turnbuckle {i%count+1}',angle,(x,height,-z))
    for table,label,offset in ((extras,'Corner accessory',4),(extra_pads,'Corner extra pad',7)):
        if table:
            for i in range(4):
                x,z,angle,height=unpack('<4f',table+i*16)
                model=offset+(i%2 if offset==4 else min(i,2))
                add(base+model,tex+(model>=7),f'{label} {i+1}',angle,(x,height,-z))
    # The dynamic rope renderer is separate from these static corner meshes.
    if cancelled.is_set() or not components:return None
    result=assemble_components(assets,SimpleNamespace(active=100,glasses=False),components[0][0],components,cancelled)
    if result:
        result['prop_preview']=True
        result['scene']['prepared_part_names']=({b['index']:b['component'] for b in result['scene']['blocks']},{},'Ring components')
        if only is None:
            from koctool.model.arena_ropes import modern_ropes
            modern_ropes(result,assets,index)
    return result

