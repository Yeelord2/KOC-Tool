"""Assemble body pictures using the executable's banks and 22-slot companion."""
from koctool.model.edit_catalog import outfit_shape_source
import json
from functools import lru_cache
from pathlib import Path
from koctool.codecs.part_map import parse_part_map
from koctool.model.materials import material_mapping

BODY_COMPONENTS = ('Upper Body','Right Elbow Pad','Left Elbow Pad',
    'Right Wrist Band/Glove','Left Wrist Band/Glove','Ring Attire',
    'Right Knee Pad','Left Knee Pad','Boots')
RING_SLOTS = (4, 5, 6, 10, 11)
UPPER_SLOTS = (0, 1, 2, 3, 12, 13, 14, 15)


def component_name(name):
    return 'Ring Attire' if name in ('Crotch/Upper Legs','Lower Legs/Knee Pads') else name


@lru_cache(maxsize=1)
def attire_tables():
    return json.loads(Path(__file__).with_name('attire_tables.json').read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def body_tables():
    return json.loads(Path(__file__).with_name('body_tables.json').read_text(encoding='utf-8'))


def allocation_sets(materials, records, companion, profile, cancelled=None, entry=None):
    from koctool.model.texture_sets import PictureRef, TextureSet
    from koctool.viewers.ArchivePreview import preview_payload
    if not companion or not materials:
        return []
    offsets = parse_part_map(preview_payload(*companion))
    by_index = {e.index:(e,signatures) for e,signatures in records}
    # Active companion slots without rendered geometry need no picture.
    active = {slot:offset for slot,offset in enumerate(offsets) if offset!=0xffff and
        any(m.signature[:2]==(0x1a44+offset,0x1a40+offset) for m in materials.values())}
    banks = []
    for group in body_tables()[profile]['groups']:
        slots = [slot for slot in group['slots'] if slot in active]
        if not slots:
            continue
        choices = []
        variants=set(range(group['count']))
        if profile in body_tables():
            from koctool.model.edit_catalog import category,CATEGORY_SLOTS,appearance_source
            for cat,cat_slots in CATEGORY_SLOTS.items():
                if not set(cat_slots)&set(group['slots']):continue
                for row in category(profile,cat):
                    if cat==17 and outfit_shape_source(profile,row)<3:continue
                    value=appearance_source(profile,cat,row)
                    if group['base']+value*group['stride']>body_tables()[profile]['archive_count']:variants.add(value)
            if group['selector']==(2 if profile=='SLPM_656.02' else 1):
                for row in category(profile,17):
                    if outfit_shape_source(profile,row)==1:variants.add(appearance_source(profile,17,row))
        for variant in sorted(variants):
            if cancelled and cancelled.is_set():
                return []
            first = group['base'] + variant*group['stride']
            refs = []
            for slot in slots:
                record = by_index.get(first+slot-group['slots'][0])
                if record is None or len(record[1])!=1:
                    break
                source,signatures = record
                tbp,cbp,w,h,psm = signatures[0]
                if (tbp,cbp)!=(0x1a44,0x1a40):
                    break
                signature = (tbp+active[slot],cbp+active[slot],w,h,psm)
                if not material_mapping(materials,[signature]):
                    break
                refs.append(PictureRef(source,0,signature,slot))
            else:
                name = f"{group['name']} {variant+1} · file{first}–file{first+group['stride']-1}.tm2"
                choices.append((name,tuple(refs)))
        if not choices:
            return []
        banks.append((group,choices))
    defaults = tuple(ref for _,choices in banks for ref in choices[0][1])
    count = len(material_mapping(materials,[ref.signature for ref in defaults]))
    if count != len(materials):
        return []
    result = []
    by_slot_variant = {}
    for group,choices in banks:
        slots = tuple(group['slots'])
        for name,refs in choices:
            pictures = tuple(sorted((*refs,*(r for r in defaults if r.slot not in slots)),key=lambda r:r.slot))
            variant = (refs[0].entry.index-group['base'])//group['stride']+1
            by_slot_variant.update({(r.slot,variant-1):r for r in refs})
            result.append(TextureSet(name,pictures,count,component_slots=slots,
                component=component_name(group['name']),variant=variant,display_name=f"{group['name']} {variant}"))
    from koctool.model.edit_catalog import catalogue_sets, source_label, entry_shape, outfit_shape, category, CATEGORY_SLOTS
    named,defaults = catalogue_sets(profile,defaults,by_slot_variant,materials,entry)
    if named:
        # Keep an explicitly named fallback only for banks the edit catalogue
        # cannot resolve; do not reintroduce forbidden shapes through raw IDs.
        covered={r.slot for s in named for r in s.pictures if r.slot in s.component_slots}
        known=entry_shape(entry) is not None or outfit_shape(entry) is not None
        result=([s for s in result if not covered.intersection(s.component_slots)] if not known else []) + named
    # Stored wrestler appearances link banks by explicit selectors. Equal
    # variant numbers in different banks do not establish a matching garment.
    body_slots = tuple(r.slot for r in defaults if r.slot<16)
    ring_slots = tuple(s for s in RING_SLOTS if s in body_slots)
    upper_slots = tuple(s for s in UPPER_SLOTS if s in body_slots)
    link_upper = any(s<4 for s in upper_slots) and any(s>=12 for s in upper_slots)
    linked, ring, upper, seen, ring_seen, upper_seen = [], [], [], set(), set(), set()
    def assemble(refs, slots):
        return tuple(sorted((*refs,*(r for r in defaults if r.slot not in slots)),key=lambda r:r.slot))
    multiple_banks = len({component_name(g['name']) for g,_ in banks if g['name']!='Costume'})>1
    if multiple_banks:
        linked.append(TextureSet('Allocated textures · '+source_label(r for r in defaults if r.slot in body_slots),defaults,count,
            component_slots=body_slots,component='Matching attire',display_name='Allocated textures'))
        seen.add(tuple((r.slot,r.entry.index) for r in defaults if r.slot in body_slots))
    if ring_slots:
        ring.append(TextureSet('Allocated leg textures · '+source_label(r for r in defaults if r.slot in ring_slots),defaults,count,
            component_slots=ring_slots,component='Ring Attire',display_name='Allocated leg textures'))
        ring_seen.add(tuple((r.slot,r.entry.index) for r in defaults if r.slot in ring_slots))
    if link_upper:
        upper.append(TextureSet('Allocated upper textures · '+source_label(r for r in defaults if r.slot in upper_slots),defaults,count,
            component_slots=upper_slots,component='Upper Body',display_name='Allocated upper textures'))
        upper_seen.add(tuple((r.slot,r.entry.index) for r in defaults if r.slot in upper_slots))
    shape=entry_shape(entry)
    allowed={s:{r['source'] for r in category(profile,c) if r['mask']&(1<<shape)}
             for c,slots in CATEGORY_SLOTS.items() for s in slots} if shape is not None else {}
    for preset in attire_tables()[profile]['presets']:
        if cancelled and cancelled.is_set():
            return []
        refs = tuple(by_slot_variant.get((s,preset['slots'][s])) for s in body_slots)
        if not refs or any(r is None for r in refs):
            continue
        if any(s in allowed and preset['slots'][s] not in allowed[s] for s in body_slots):
            continue
        name = f"{preset['name']} · Attire {preset['costume']}"
        key = tuple((r.slot,r.entry.index) for r in refs)
        if multiple_banks and key not in seen:
            seen.add(key)
            linked.append(TextureSet(name+' · '+source_label(refs),assemble(refs,body_slots),count,
                component_slots=body_slots,component='Matching attire',display_name=name))
        ring_refs = tuple(r for r in refs if r.slot in ring_slots)
        key = tuple((r.slot,r.entry.index) for r in ring_refs)
        if ring_refs and key not in ring_seen:
            ring_seen.add(key)
            ring.append(TextureSet(name+' · '+source_label(ring_refs),assemble(ring_refs,ring_slots),count,
                component_slots=ring_slots,component='Ring Attire',display_name=name))
        upper_refs = tuple(r for r in refs if r.slot in upper_slots)
        key = tuple((r.slot,r.entry.index) for r in upper_refs)
        if link_upper and key not in upper_seen:
            upper_seen.add(key)
            upper.append(TextureSet(name+' · '+source_label(upper_refs),assemble(upper_refs,upper_slots),count,
                component_slots=upper_slots,component='Upper Body',display_name=name))
    # Keep every individual source available as an override in Ring Attire;
    # its component_slots retain the other half of the current leg assembly.
    # The first source stays first, so automatic allocation is unchanged.
    return result + ring + upper + linked
