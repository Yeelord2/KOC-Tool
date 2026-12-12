"""Native archive references for catalogue options, independent of import history.

Project entry indices are zero-based; the game's model and texture tables use
one-based file numbers. Shared geometry really affects every option using it,
whereas a sleeve texture must not mark the rest of its linked suit as replaced.
No models or preview images need to be decoded to build these references.
"""
from koctool.model.edit_catalog import outfit_shape_source
from functools import lru_cache

from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source, linked_records
from koctool.model.edit_mode import PROFILES, HEAD_COUNTS, EditSelection, KOC1_JUDOGI, model_id
from koctool.model.body_textures import body_tables


class PartAssetReferences:
    def __init__(self, assets):
        self.assets = assets
        self.profile = assets.profile
        self.modern = self.profile == 'SLPM_656.02'
        self.body_models=lru_cache(maxsize=None)(self.body_models)
        self.active_slots=lru_cache(maxsize=None)(self.active_slots)
        self.part_files=lru_cache(maxsize=None)(self.part_files)
        self._slot_maps={}

    def body_models(self, mask, outfit=0, body_type=None, body_size=None):
        """Every supported fit of a native shape, including its slot map."""
        result=set()
        shapes=[r['source'] for r in self.assets.category(4) if mask & (1 << r['source'])]
        for shape in shapes:
            for kind in range(13) if body_type is None else (body_type,):
                for size in range(5) if body_size is None else (body_size,):
                    state=EditSelection(body_type=kind,body_size=size,body_shape=shape,
                                        outfit_shape=outfit,active=17 if outfit else 6)
                    number=model_id(self.profile,state)
                    result.update((number,number+1))
        return frozenset(result)

    def active_slots(self, models):
        from koctool.codecs.part_map import parse_part_map
        slots=set()
        for n in models:
            if 1 <= n <= len(self.assets.files) and self.assets.files[n-1].ext=='.parts':
                if n not in self._slot_maps:
                    self._slot_maps[n]=tuple(i for i,offset in enumerate(parse_part_map(self.assets.read_file(n))) if offset!=0xffff)
                slots.update(self._slot_maps[n])
        return frozenset(slots)

    def textures(self, selectors, slots):
        result=set()
        for slot,source in selectors.items():
            if slot not in slots:continue
            bank=next(g for g in body_tables()[self.profile]['groups'] if slot in g['slots'])
            from koctool.model.expanded_assets import bank_sources
            if source in bank_sources(self.assets,bank):
                result.add(bank['base']+source*bank['stride']+slot-bank['slots'][0])
        return result

    def part_files(self, cat, index):
        """Return native file numbers owned/used by this catalogue option."""
        a=self.assets;rows=a.category(cat)
        if not 0 <= index < len(rows):return frozenset()
        row=rows[index];source=appearance_source(self.profile,cat,row)
        if cat in (0,15):
            from koctool.model.expanded_assets import head_sources
            if source not in head_sources(a):return frozenset()
            from koctool.model.compact_heads import files
            first,texture=files(a,source)
            return frozenset((*range(first,first+12),texture))
        if cat in (2,3,4):
            # Type/size/shape options share the body model banks. Their
            # textures belong to the individual parts, not these selectors.
            mask=(1 << source) if cat==4 else sum(1 << r['source'] for r in a.category(4))
            return self.body_models(mask,body_type=source if cat==2 else None,
                                    body_size=source if cat==3 else None)
        if cat in ((19,20) if self.modern else (18,)):
            from koctool.model.entrance_props import prop_specs
            result=set()
            for shape in (0,1):
                state=EditSelection(body_size=0,body_shape=shape,active=cat,choices={cat:index})
                if self.modern:setattr(state,'belt' if cat==19 else 'accessory',row['source'])
                for _,model,texture,*_ in prop_specs(a,state):
                    result.update(range(model,model+65));result.add(texture)
            return frozenset(result)
        if cat==16:
            # The shape selector previews a design from the same attire bank.
            return frozenset(n for i,r in enumerate(a.category(17))
                if (r['link_index'] if self.modern else r['model'])==index and index
                for n in self.part_files(17,i))
        if cat not in CATEGORY_SLOTS:return frozenset()
        mask=row['mask']
        if not mask:
            for r in rows:
                if appearance_source(self.profile,cat,r)==source:mask|=r['mask']
        outfit=outfit_shape_source(self.profile,row) if cat==17 else 0
        if cat==17 and not outfit:return frozenset()
        if not mask and cat==17:mask=a.category(16)[row['link_index'] if self.modern else outfit]['mask']
        models=self.body_models(mask,outfit)
        selectors={}
        if cat==17 and outfit in (1,2):
            if outfit==1:selectors=dict.fromkeys(range(4),source)
            else:
                if self.modern:
                    start=0x2A92D0+row['source']*4
                    upper,elbow,ring,knee=a.executable[start:start+4]
                else:upper,elbow,ring,knee=KOC1_JUDOGI[row['source']]
                for slots,value in ((range(4),upper),((12,13),elbow),((4,5,6),ring),((10,11),knee)):
                    selectors.update(dict.fromkeys(slots,value))
        else:
            with a.catalogue():linked=linked_records(self.profile,cat,index)
            for target,item in linked.items():
                if target==cat or cat in (6,11,17):
                    selectors.update(dict.fromkeys(CATEGORY_SLOTS.get(target,()),appearance_source(self.profile,target,item)))
        return frozenset(models | self.textures(selectors,self.active_slots(models)))


def referenced_replacements(assets, details, groups, edits):
    """Map actual project replacement entries to every affected visible row.

Older projects and Archive Explorer imports have no editor_rows metadata.
Their archive path and entry index remain the authoritative references.
"""
    from koctool.model.part_row_changes import RowChanges
    from koctool.model.part_sound_import import sound_target
    result={};parts=None
    model_path=getattr(assets,'iso_key',None)
    model_edit=edits.get(model_path)
    if model_edit and model_edit.replacements and hasattr(assets,'files'):
        parts=PartAssetReferences(assets)
    for group in groups:
        if group.part is None and not group.sound:continue
        rows=group.rows() if callable(group.rows) else group.rows
        for row in rows:
            key=RowChanges.key(group,row)
            if key is None:continue
            if group.sound:
                archive,indices,_=sound_target(details,group.sound,row.code)
                path='/DATA/'+archive
            elif parts:
                path=model_path
                indices=(n-1 for n in parts.part_files(group.part,row.code))
            else:continue
            edit=edits.get(path)
            if not edit:continue
            for index in indices:
                value=edit.replacements.get(index)
                if value is not None and (value.copy_from is None or value.creation):result.setdefault((path,index),set()).add(key)
    return result
