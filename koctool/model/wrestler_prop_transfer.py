"""Map entrance prop selectors by their actual textures and attachment roles."""
import copy
from koctool.model.wrestler_records import MODERN
from koctool.model.entrance_props import prop_specs
from koctool.model.wrestler_import_assets import texture_identity


def transfer_props(transfer, old, result, proposal):
    source, target = transfer.source, transfer.target
    def signature(assets, state):
        return tuple((title, texture_identity(assets.read_file(texture)), joint, translated)
            for title, _, texture, joint, translated in prop_specs(assets,state))
    wanted = signature(source,old)
    result.glasses=old.glasses
    result.mask_enabled=old.mask_enabled;result.mask_alpha=old.mask_alpha
    enabled=old.mask_enabled[0] if source.profile==MODERN else old.glasses
    result.choices[5]=next((i for i,r in enumerate(target.category(5)) if bool(r['source'])==enabled),0)
    # The match/entrance heads have already been converted, including all their
    # glasses models and texture pictures. Retain the source capability flags.
    def flags(value):
        if source.profile==MODERN:
            return ((value&1)<<8)|((value&16)<<8)|(0x200 if value&4 else 0 if value&2 else 0x100)
        return ((value&0x100)>>8)|((value&0x1000)>>8)|(4 if value&0x200 else 0)|(2 if not value&0x300 else 0)
    result.head_flags=tuple(flags(v) for v in old.head_flags)
    if target.profile==MODERN:
        from koctool.model.expanded_belts import source_ids
        accessories=[r['source'] for r in target.category(20)]
        candidates=((belt,accessory) for belt in source_ids(target) for accessory in dict.fromkeys(accessories))
        match=None
        for belt,accessory in candidates:
            trial=copy.deepcopy(result);trial.belt=belt;trial.accessory=accessory
            try:actual=signature(target,trial)
            except (ValueError,IndexError):continue
            if actual==wanted:match=trial;break
        if match is None:raise ValueError('No matching destination belt/accessory textures and attachment roles; a new prop design is required.')
        result.belt=match.belt;result.accessory=match.accessory
        for cat,value in ((19,result.belt),(20,result.accessory)):
            choices=[i for i,r in enumerate(target.category(cat)) if r['source']==value]
            if not choices:raise ValueError('The mapped prop has no destination menu row.')
            result.choices[cat]=choices[0]
    else:
        from koctool.model.edit_mode import legacy_entrance_glasses
        match=None
        for i in range(len(target.category(18))):
            if legacy_entrance_glasses(target.profile,i)!=old.mask_enabled[1]:continue
            trial=copy.deepcopy(result);trial.choices[18]=i
            if signature(target,trial)==wanted:match=i;break
        if match is None:raise ValueError('No matching legacy combined belt/accessory/glasses selection; a new prop design is required.')
        result.choices[18]=match
    proposal.add('Belts / accessories',None,'Match and entrance props','Reuse',None,
        'Prop textures and attachment roles match. Use destination fitted geometry and retain source sunglasses/mask settings.')

