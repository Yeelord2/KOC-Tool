"""Native entrance prop banks and rest-pose attachment joints.

II EE 106F50/107EA8 select the model/texture banks; 10DDFC–10E058
dispatch belts, towels and hand props. 1076A8 attaches them to the body.
Archive IDs below are one-based, unlike the executable's file indices.
"""
import struct
from collections import OrderedDict
import numpy as np
from koctool.model.edit_mode import II_ENTRANCE_TYPES
from koctool.model.materials import material_mapping, required_texture_materials
from koctool.viewers.ModelViewer import prepare_preview_scene

# None plus the 31 native belt designs; 0016 has no stock catalogue row.
II_BELT_SET_COUNT = 0x20


def _source(assets,state,cat):
    from koctool.model.edit_catalog import appearance_source
    if cat in state.sources:return state.sources[cat]
    index=state.choices.get(cat)
    return appearance_source(assets.profile,cat,assets.category(cat)[index]) if index is not None else None


def gi_belt_category(assets,state,entrance):
    """II EE 110A10 / 111254 selects prop 12 and its garment colour."""
    if assets.profile!='SLPM_656.02':return None
    exe=assets.executable
    if entrance and state.outfit_shape==2 and _source(assets,state,17) in tuple(exe[0x2A7617:0x2A761B]):return 17
    if _source(assets,state,11) in tuple(exe[0x2A7613:0x2A7616]):return 11
    return None


def prop_specs(assets,state,*,entrance=True):
    if assets.profile!='SLPM_656.02':return legacy_prop_specs(assets,state) if entrance else []
    exe=assets.executable
    kind=II_ENTRANCE_TYPES[state.body_type] if entrance and state.outfit_shape>=3 else state.body_type
    fit=kind*5+state.body_size
    result=[]
    # EE 106F50 loads the fitted gi knot/tails model; 108978 binds
    # texture bank 12. It is separate from both body and championship belts.
    if gi_belt_category(assets,state,entrance) is not None:
        result.append(('Gi Belt',14799+fit,15969,2,False))
    if not entrance:return result
    if state.belt and exe[0x2A7630+state.outfit_shape]:
        from koctool.model.expanded_belts import source_ids,texture_number,MODEL_TABLE
        if state.belt not in source_ids(assets):raise ValueError('This belt design has no allocated texture set.')
        shape=exe[MODEL_TABLE+state.belt-1]
        result.append(('Championship Belt',0x3B14+65*shape+fit,texture_number(assets,state.belt),2,False))
    accessory=state.accessory
    design=state.sources.get(17)
    if design is None and 17 in state.choices:design=assets.category(17)[state.choices[17]]['source']
    towel=(design-67 if state.outfit_shape==8 and design in (67,68) else 2 if accessory==5 else None)
    if towel is not None:
        result.append(('Accessories',0x3A51+65*towel+fit,15973+towel,39,True))
    elif accessory:
        index=0 if accessory==100 else accessory if accessory<5 else accessory-1
        if not 0<=index<=10:raise ValueError('This entrance accessory is unavailable on this disc.')
        result.append(('Accessories',0x3B96+65*index+fit,16007+index,17,True))
    return result


def legacy_prop_specs(assets,state):
    """Red EE 1543F4 / Green EE 1554DC dispatch the combined menu index.

    The catalogue's belt source is deliberately absent on some combinations;
    the game uses remainder/division of the row ID, not that field.
    Model loaders: Red 117050 / Green 1175E8. Texture loaders:
    Red 117AB8 (table 269D38), Green 118050 (table 27D6D8).
    """
    index=state.choices.get(18,0);green=assets.profile=='SLPM_652.06'
    count=21 if green else 15;belt=index%count;accessory=index//(2*count)
    fit=state.body_type*5+state.body_size;result=[]
    if belt:
        result.append(('Championship Belt',(0x3B25 if green else 0x3152)+65*(state.body_shape==1)+fit,
                       (16488 if green else 13427)+belt-1,2,False))
    if accessory==5:
        result.append(('Accessories',(0x3A62 if green else 0x308F)+130+fit,
                       (16485 if green else 13424)+2,39,True))
    elif accessory:
        kind=accessory-1 if green and accessory>5 else accessory
        result.append(('Accessories',(0x3BA7 if green else 0x31D4)+65*kind+fit,
                       (16508 if green else 13445)+kind,17,True))
    return result


def prepare_props(assets,state,body,cancelled,*,entrance=True):
    cache=getattr(assets,'_prop_scenes',None)
    if cache is None:cache=assets._prop_scenes=OrderedDict()
    result=[]
    for title,model,texture,joint,translated in prop_specs(assets,state,entrance=entrance):
        if cancelled.is_set():return []
        if model not in cache:
            scene=prepare_preview_scene(assets.read_file(model))
            materials=required_texture_materials(scene['model_data'],scene['blocks'],scene['geometry_cache'])
            cache[model]=(scene,materials)
            while len(cache)>24:cache.popitem(last=False)
        cache.move_to_end(model);scene,materials=cache[model]
        entry=assets.files[texture-1]
        pictures=assets.context.pictures(entry)
        if title=='Gi Belt':
            import copy
            from koctool.model.texture_sets import PictureRef
            # EE 11129C / 11139C puts the second garment colour in the
            # prop's first fabric ramp (CLUT 128..159).
            palette_state=copy.deepcopy(state);palette_state.active=17
            cat=gi_belt_category(assets,state,entrance)
            value=state.palettes.get(f'{cat}.1')
            palette_state.palettes={'17.0':value} if value is not None else {}
            refs=[PictureRef(entry,i,p[3]['signature'],16) for i,p in enumerate(pictures)]
            pictures=assets.palette_engine.pictures(assets,refs,pictures,palette_state)
        if len(material_mapping(materials,[p[3]['signature'] for p in pictures]))!=len(materials):
            raise ValueError(f'{title} texture does not match its native model.')
        cards=[dict(file_id=texture,picture=i,image=p[1],slot=None,palette=p[3].get('palette',[]),palette_controls=(),
                    recoloured=p[3].get('recoloured') or {}) for i,p in enumerate(pictures)]
        prepared=dict(entry=assets.files[model-1],cards=cards,animation_parent_joint=joint,
                      scene=dict(scene,automatic_result=(pictures,title,len(materials),1)))
        # EE 295D60 captures the parent matrix at runtime joint +50 before
        # applying this joint's local transform (the +10 matrix). Prop
        # vertices already include that local offset. Its rest-pose anchor
        # is the MDL parent origin at +40, not the joint origin at +30.
        # Adding +30 again raised the towel by the entire neck-to-head offset.
        chunk=body['scene']['chunks'][joint]
        shift=np.array(struct.unpack_from('<3f',body['scene']['model_data'],chunk['offset']+0x40))*(1,-1,-1)
        result.append((prepared,shift,set(),title))
    return result
