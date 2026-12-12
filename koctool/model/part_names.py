"""Name model surfaces from verified companion slots and head atlas regions."""
from koctool.model.head_layers import scene_head_layers
from koctool.model.body_textures import body_tables, component_name

SLOT_NAMES = ('Front / chest', 'Back', 'Right upper arm', 'Left upper arm',
    'Hips / crotch', 'Right upper leg', 'Left upper leg',
    'Right boot', 'Left boot', 'Soles', 'Right lower leg / knee', 'Left lower leg / knee',
    'Right elbow', 'Left elbow', 'Right wrist / hand', 'Left wrist / hand')
OUTFIT_SLOT_NAMES = ('Outfit front', 'Outfit back', 'Outfit lower section',
                    'Sleeves', 'Outfit trim', 'Cuffs / trim')


def model_part_names(materials, blocks, chunks, geometry, entry=None):
    roles = scene_head_layers(materials,blocks,chunks,geometry,entry)
    details = {}
    if roles:
        # Untextured head details are still named; they are not blood/glasses.
        for b in blocks:
            roles.setdefault(b['index'],'Head details')
        return roles, details, 'Head layers (remembered)'
    companion = getattr(entry,'texture_part_map',None)
    profile = getattr(entry,'texture_profile','')
    if companion and profile in body_tables():
        from koctool.codecs.part_map import parse_part_map
        from koctool.viewers.ArchivePreview import preview_payload
        offsets = parse_part_map(preview_payload(*companion))
        from koctool.model.edit_catalog import CATEGORY_NAMES,CATEGORY_SLOTS
        groups = {s:CATEGORY_NAMES[c] for c,slots in CATEGORY_SLOTS.items() for s in slots}
        for b in blocks:
            mat = materials.get(b.get('render_key') or b'')
            if not mat or not mat.verified_register:
                continue
            slots = [s for s,o in enumerate(offsets) if o!=0xffff and mat.signature[:2]==(0x1a44+o,0x1a40+o)]
            if len(slots)==1:
                slot=slots[0]
                roles[b['index']]=groups[slot]
                details[b['index']]=SLOT_NAMES[slot] if slot<16 else OUTFIT_SLOT_NAMES[slot-16]
        return roles,details,'Body layers (remembered)'
    return {},{},'Model layers'


def fallback_part_name(entry, number, total):
    info = getattr(entry,'asset_type',None)
    if getattr(info,'format','')=='save-icon':
        return 'Save icon' if total==1 else f'Save icon surface {number}'
    basis = getattr(entry,'texture_source_basis','')
    if basis.startswith('Game ') and basis.endswith(' table'):
        category = basis[5:-6].capitalize()
        return category if total==1 else f'{category} surface {number}'
    return 'Model surface' if total==1 else f'Model surface {number}'
