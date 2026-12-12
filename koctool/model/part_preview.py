"""Preview catalogue parts independently of a wrestler's saved costume."""
from koctool.model.edit_catalog import outfit_shape_source
from koctool.model.edit_mode import EditSelection, HEAD_COUNTS
from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source, linked_records


def fitted_distance(extents,rot_x,rot_y,aspect):
    """Fit the visible part in both viewport dimensions with a 16% margin."""
    import math
    from itertools import product
    sx,cx=math.sin(math.radians(rot_x)),math.cos(math.radians(rot_x))
    sy,cy=math.sin(math.radians(rot_y)),math.cos(math.radians(rot_y))
    tangent=math.tan(math.pi/8)*.84;distance=.1
    for signs in product((-1,1),repeat=3):
        x,y,z=(e*s for e,s in zip(extents,signs))
        x,z=cy*x+sy*z,-sy*x+cy*z
        y,z=cx*y-sx*z,sx*y+cx*z
        distance=max(distance,z+abs(x)/(tangent*max(.01,aspect)),z+abs(y)/tangent)
    return distance


def outfit_parts(assets):
    """One native model/texture allocation, keeping roster aliases as text only."""
    groups={}
    for i,row in enumerate(assets.category(17)):
        shape=outfit_shape_source(assets.profile,row)
        key=shape,appearance_source(assets.profile,17,row)
        current=groups.get(key)
        if current is None or not current[1]['mask'] and row['mask']:groups[key]=(i,row)
    return sorted(groups.values())


def part_slots(assets,state,choice):
    """Isolate an anatomical part, or assemble a complete parent garment.

    Links are texture assignments, not a universal definition of a preview.
    An elbow's link can continue through the other sleeve to the trousers.
    Only the upper/ring-attire controllers own those linked garment sections.
    """
    cat=state.active
    if cat not in (*CATEGORY_SLOTS,16):return None
    if cat==16:
        if state.outfit_shape==0:return set()
        return set(choice.component_slots)
    slots=set(CATEGORY_SLOTS[cat])
    index=state.choices.get(cat)
    if (cat in (6,11) or getattr(state,'preview_chain',False)) and index is not None:
        with assets.catalogue():
            for linked in linked_records(assets.profile,cat,index):slots.update(CATEGORY_SLOTS.get(linked,()))
    if cat==17:slots.update(choice.component_slots)
    return slots


def dependent_part(profile,cat,row):
    """Native locked garment records, rather than independent menu parts."""
    if cat not in CATEGORY_SLOTS:return False
    if profile!='SLPM_656.02':
        return cat in (7,8,11,12,13) and bool(row.get('link_flags',0)&2)
    if row.get('link_category',-1)>=-1:return False
    group=row.get('colour_group',0)
    owner=6 if 1<=group<=10 else 11 if 11<=group<=20 else 7 if 21<=group<=30 else 8 if 31<=group<=40 else None
    return owner is None or owner==cat


def catalogue_parts(assets,cat):
    if cat==15:return entrance_heads(assets)
    if cat==17:return outfit_parts(assets)
    rows=list(enumerate(assets.category(cat)))
    if assets.profile=='SLPM_656.02':rows.sort(key=lambda pair:(pair[1].get('subgroup',0),pair[0]))
    if cat in CATEGORY_SLOTS:
        from koctool.model.body_textures import body_tables
        bank=next(g for g in body_tables()[assets.profile]['groups'] if CATEGORY_SLOTS[cat][0] in g['slots'])
        # II's feet catalogue ends in an empty record pointing past the bank.
        # Keep unnamed but valid parts; omit only records with no actual asset.
        rows=[(i,r) for i,r in rows if r['name'] or 0<=appearance_source(assets.profile,cat,r)<bank['count']]
        # The archive also stores locked sleeves, lower legs, and unused
        # roster records in these banks. They remain editable as text, but
        # must not masquerade as independently selectable parts/imports.
        rows=[(i,r) for i,r in rows if r['mask'] and not dependent_part(assets.profile,cat,r)]
    return rows


def entrance_heads(assets):
    """Entrance additions retain their native identities when lists are reordered."""
    from koctool.model.edit_catalog import catalogs
    from koctool.model.head_order import identities
    native=catalogs()[assets.profile]['categories']
    original=native['15'];seen=set();extras=set()
    for i,(row,identity) in enumerate(zip(original,identities(original))):
        if assets.profile!='SLPM_656.02':
            if i>=len(native['0']):extras.add(identity)
        else:
            group=row.get('colour_group',0)
            if group==100 or group>=110 and group in seen:extras.add(identity)
            if group>=110:seen.add(group)
    # Names and displayed order always come from the live ISO catalogue.
    rows=assets.category(15)
    from koctool.model.expanded_assets import head_sources
    valid=set(head_sources(assets))
    return [(i,row) for i,(row,identity) in enumerate(zip(rows,identities(rows)))
            if row['source'] in valid and (identity in extras or row['source']>=HEAD_COUNTS[assets.profile])]


def preview_selection(assets,previous,cat,index):
    """Choose native geometry for one catalogue row, keeping its identity.

    The text catalogue also contains dependent and roster-only designs.
    Their selectors can be previewed without making them selectable in the
    Wrestler Editor or propagating changes into a wrestler record.
    """
    rows=assets.category(cat)
    if not 0<=index<len(rows):raise ValueError('Unknown catalogue part.')
    row=rows[index];modern=assets.profile=='SLPM_656.02'
    state=EditSelection(body_type=previous.body_type,body_size=previous.body_size,
                        body_shape=previous.body_shape,head=previous.head,entrance_head=previous.entrance_head)
    if cat in ((19,20) if modern else (18,)):
        state.active=cat;state.choices[cat]=index
        if modern:setattr(state,'belt' if cat==19 else 'accessory',row['source'])
        else:state.glasses=index%(42 if assets.profile=='SLPM_652.06' else 30)>=(21 if assets.profile=='SLPM_652.06' else 15)
        return state
    shape=outfit_shape_source(assets.profile,row)
    if cat==16:state.outfit_shape=row['source'] if modern else index
    elif cat==17:state.outfit_shape=shape
    if cat==15 and modern:
        group=row.get('colour_group',0)
        if group>=110:
            state.head=next(r['source'] for r in assets.category(0) if r.get('colour_group')==group)
    mask=row.get('mask',0) if cat not in (0,1,2,3,4,5,15) else 0
    if not mask and cat in CATEGORY_SLOTS:
        # Hidden aliases inherit a matching bank's real geometry mask.
        source=appearance_source(assets.profile,cat,row)
        for other in rows:
            if appearance_source(assets.profile,cat,other)==source:mask|=other.get('mask',0)
        if not mask and cat==17:mask=assets.category(16)[row['link_index'] if modern else shape]['mask']
    shapes=[(i,r) for i,r in enumerate(assets.category(4)) if mask&(1<<r['source'])]
    if shapes and not mask&(1<<state.body_shape):state.body_shape=shapes[0][1]['source']
    if cat==15:
        # Catalogue/Head Order previews browse the whole entrance list,
        # independently of the previous wrestler's allowed entrance choices.
        from koctool.model.wrestler_appearance import select_entrance_head
        select_entrance_head(assets,state,index)
    elif index in {i for i,_ in assets.allowed(cat,state)}:assets.select(state,cat,index)
    elif cat==0:
        from koctool.model.expanded_assets import head_sources
        if row['source'] not in head_sources(assets):raise ValueError('This head has no allocated model bank.')
        state.active=cat;state.choices[cat]=index;state.head=state.entrance_head=row['source']
        state.head_flags=(row.get('head_flags',1),)*2
    elif cat==16:
        # Red/Green retain models for two hidden entrance-shape menu rows.
        state.active=16;state.choices[16]=index
    elif cat in CATEGORY_SLOTS:
        state.active=cat;state.choices[cat]=index
        # A hidden garment's chain chosen with it, as the edit menu's own select chooses a listed one's: its parts'
        # colours then follow the garment's through the game's links (a lower body chained to a hidden chest wore its
        # own colours in the preview: the user, 2026-10-24, "Parts in the attire chain should be linked to the color").
        with assets.catalogue():
            for linked,item in linked_records(assets.profile,cat,index).items():
                if linked!=cat and linked in range(6,15):
                    state.choices[linked]=next(i for i,r in enumerate(assets.category(linked)) if r is item or r==item)
    else:raise ValueError('This catalogue entry has no available part model.')
    if cat==17:
        # Some stored Red/Green designs use hidden entrance shape rows whose
        # menu mask is zero. Selecting one for the catalogue must retain its
        # native model; the wrestler-menu gate otherwise resets it to a body.
        state.outfit_shape=shape
    if cat in CATEGORY_SLOTS:
        # A selectable parent can point at zero-mask/locked texture records
        # which are absent from the model's selectable TextureSets (II referee
        # sleeves, for example). Bind their explicit source selectors too.
        with assets.catalogue():
            for linked,item in linked_records(assets.profile,cat,index).items():
                if linked in CATEGORY_SLOTS:state.sources[linked]=appearance_source(assets.profile,linked,item)
    if cat==16:
        designs=assets.allowed(17,state)
        if designs:
            state.choices[17]=designs[0][0]
            state.sources[17]=appearance_source(assets.profile,17,designs[0][1])
        state.active=16
    # Preview native default colours, rather than inheriting the last part's.
    from koctool.model.wrestler_appearance import default_palette
    for key in ('skin','hair','eyes'):
        state.palettes[key]=default_palette(assets,state,cat,key,key)
    if cat in (0,5,15):
        headcat=15 if cat==15 else 0
        for channel in range(2):
            key=f'{headcat}.{channel}'
            state.palettes[key]=default_palette(assets,state,headcat,key,'fabric')
        if cat==5:
            for channel in range(2):
                key=f'mask0.{channel}'
                state.palettes[key]=default_palette(assets,state,5,key,'fabric')
    for c in state.choices:
        if c in CATEGORY_SLOTS:
            for channel in range(2):state.palettes[f'{c}.{channel}']=default_palette(assets,state,c,f'{c}.{channel}','fabric')
    # Native defaults on dependent rows are placeholders. Apply the owning
    # garment's defaults through the game's palette links after initializing
    # independent colours, preserving exceptions such as knee-pad trim.
    apply_garment_colours(assets,state)
    from koctool.model.head_defaults import retain_head_presets
    retain_head_presets(assets,state)
    return state


def apply_garment_colours(assets,state):
    owner=17 if state.active==16 else state.active
    if owner in CATEGORY_SLOTS:
        with assets.catalogue():
            for channel in range(2):
                key=f'{owner}.{channel}'
                if key in state.palettes:state.select_palette(assets.profile,key,state.palettes[key])


def import_parts(assets,cat):
    """Every catalogue record in the Edit Mode Parts' native Part ID order."""
    return sorted(enumerate(assets.category(cat)),key=lambda pair:(pair[1]['source']&0xffff,pair[0]))


def porter_parts(assets,cat):return import_parts(assets,cat)


def import_preview(assets,previous,cat,index,cancelled=None,*,palette_overrides=None):
    """Keep text-only/unused catalogue rows visible without inventing an asset."""
    import copy
    from types import SimpleNamespace
    state=copy.deepcopy(previous);state.active=cat;state.choices[cat]=index
    text_only=cat in (1,2,3,4,5) or assets.profile=='SLPM_656.02' and cat==18
    error='This option has no independent model or texture.'
    if not text_only:
        try:
            state=preview_selection(assets,previous,cat,index)
            if palette_overrides:
                state.preview_palette_overrides=dict(palette_overrides)
                with assets.catalogue():
                    for key,value in palette_overrides.items():state.select_palette(assets.profile,key,value)
            return assets.prepare(state,cancelled)
        except (ValueError,IndexError,StopIteration) as exc:error=str(exc)
    row=assets.category(cat)[index]
    return dict(state=state,entry=None,component_entries={},scene={'automatic_result':([],row['name'],0,1)},
                cards=[],texture_ids=[],choices=[],actual={},part_slots=set(),
                choice=SimpleNamespace(component_slots=()),unavailable=error)
