"""Fitted hand attachments selected by the native appearance source IDs.

II EE 110688 / table 3A65F0; Red 122F98; Green 1237D8.
The meshes are separate from the body's wrist textures. Archive IDs are
one-based: legacy bank 1, II bank 14019, with 65 fits per attachment kind.
"""
import copy
from collections import OrderedDict
import struct
import numpy as np
from koctool.model.edit_catalog import CATEGORY_NAMES, CATEGORY_SLOTS
from koctool.model.edit_mode import II_ENTRANCE_TYPES, KOC1_ENTRANCE_TYPES
from koctool.model.entrance_props import _source
from koctool.model.materials import material_mapping, required_texture_materials
from koctool.model.texture_sets import PictureRef
from koctool.viewers.ModelViewer import prepare_preview_scene


def hand_specs(assets,state,*,entrance=False):
    modern=assets.profile=='SLPM_656.02'
    if modern:
        sources=tuple(assets.executable[0x2A75F0:0x2A760F])
        gloves,boxing,wrist=sources[:16],sources[16:18],sources[19:31]
    else:
        gloves=(48,99,139,140) if assets.profile=='SLPM_652.06' else (48,99)
        boxing=(49,100)
        wrist=(12,13,28,29,44,45,63,64,79,80,95,96)
    body_type=state.body_type
    if entrance and (not modern or state.outfit_shape>=3):
        body_type=(II_ENTRANCE_TYPES if modern else KOC1_ENTRANCE_TYPES)[body_type]
    fit=5*body_type+state.body_size
    result=[]
    for side,cat in enumerate((9,10)):
        source=_source(assets,state,cat)
        kind=side if source in gloves else 2+side if source in boxing else 6+side if source in wrist else None
        if kind is None:continue
        model=(14019 if modern else 1)+65*kind+fit
        texture=(15969 if modern else 846)+int(kind in (2,3))
        joint=(16 if kind in (6,7) else 17)+13*side
        result.append((cat,kind,model,texture,joint))
    return result


def prepare_hands(assets,state,body,cancelled,*,entrance=False):
    cache=getattr(assets,'_hand_scenes',None)
    if cache is None:cache=assets._hand_scenes=OrderedDict()
    components=[];hidden=set()
    for cat,kind,model,texture,joint in hand_specs(assets,state,entrance=entrance):
        if cancelled.is_set():return [],set()
        if model not in cache:
            scene=prepare_preview_scene(assets.read_file(model))
            materials=required_texture_materials(scene['model_data'],scene['blocks'],scene['geometry_cache'])
            cache[model]=(scene,materials)
            while len(cache)>24:cache.popitem(last=False)
        cache.move_to_end(model);scene,materials=cache[model]
        entry=assets.files[texture-1];slot=CATEGORY_SLOTS[cat][0]
        pictures=assets.context.pictures(entry)
        refs=[PictureRef(entry,i,p[3]['signature'],slot) for i,p in enumerate(pictures)]
        palette_state=copy.deepcopy(state);palette_state.active=cat
        # Legacy edit applies the right-hand colours to the shared glove atlas
        # for both sides (Red 1227F8 / Green 123020). II has separate CLUTs.
        if assets.profile!='SLPM_656.02' and cat==10:
            for channel in range(2):
                key=f'9.{channel}'
                if key in state.palettes:palette_state.palettes[f'10.{channel}']=state.palettes[key]
        ranges=((0,96),) if kind in (6,7) else ((0,0),(1,32))
        pictures=assets.palette_engine.pictures(assets,refs,pictures,palette_state,attachment_ranges=ranges)
        title=CATEGORY_NAMES[cat]
        from koctool.model.edit_palette_links import part_colour_channels
        channels=part_colour_channels(assets.profile,state,cat)
        pictures=[(*p[:3],dict(p[3],assembly_slot=slot,
                  palette_controls=tuple((f'{cat}.{c}','fabric',f'Colour {c+1}') for c,_ in ranges if channels[c]>=0))) for p in pictures]
        if len(material_mapping(materials,[p[3]['signature'] for p in pictures]))!=len(materials):
            raise ValueError(f'{title} texture does not match its native model.')
        cards=[dict(file_id=texture,picture=i,image=p[1],slot=slot,palette=p[3].get('palette',[]),
                    attachment_ranges=ranges,palette_active=cat,palette_controls=p[3]['palette_controls'],recoloured=p[3].get('recoloured') or {})
               for i,p in enumerate(pictures)]
        prepared=dict(entry=assets.files[model-1],cards=cards,animation_parent_joint=joint,
                      scene=dict(scene,automatic_result=(pictures,title,len(materials),1)))
        # The runtime attachment uses the joint's parent matrix (+0x50).
        # Its bind-pose translation is stored at MDL chunk +0x40.
        chunk=body['scene']['chunks'][joint]
        shift=np.array(struct.unpack_from('<3f',body['scene']['model_data'],chunk['offset']+0x40))*(1,-1,-1)
        components.append((prepared,shift,set(),title))
        if kind in (2,3):hidden.update(range(joint,joint+9))
    return components,hidden
