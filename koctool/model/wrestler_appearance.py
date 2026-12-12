"""Appearance menu semantics, separate from model texture-slot companions."""
from koctool.model.edit_catalog import selector_index

MATCH_LABELS={0:'Face',1:'Stance',2:'Body Type',3:'Body Size',4:'Special Attire',
    6:'Chest',7:'Right Elbow',8:'Left Elbow',9:'Right Hand',10:'Left Hand',
    11:'Waist',12:'Right Knee',13:'Left Knee',14:'Feet'}
ENTRANCE_LABELS={15:'Face',16:'Entrance Attire',17:'Attire Type'}
ENTRANCE_EXTRA_LABELS={19:'Belt',20:'Options',21:'Introductory Speech',
    22:'Theme Music',23:'Entrance Commentary',24:'Ring Announcement'}
LEGACY_ENTRANCE_EXTRA_LABELS={18:'Options',19:'Introductory Speech',
    20:'Theme Music',21:'Entrance Commentary',22:'Ring Announcement'}


def part_rows(assets,state,cat):
    """Show the current locked garment component without offering other private rows."""
    rows=assets.allowed(cat,state)
    if cat not in range(6,15):return rows
    index=state.choices.get(cat,-1);catalogue=assets.category(cat)
    if not 0<=index<len(catalogue) or any(i==index for i,_ in rows):return rows
    row=catalogue[index]
    from koctool.model.edit_eligibility import part_locked
    with assets.catalogue():locked=part_locked(assets.profile,state,cat)
    saved_alias=assets.profile!='SLPM_656.02' and not row['mask'] and row['source']==state.sources.get(cat)
    if not locked and not saved_alias:return rows
    # Only the current stored entry is retained. The ordinary allowed rows
    # still govern replacement selections and body-shape compatibility.
    return sorted([*rows,(index,row)],key=lambda item:item[0])


def part_label(assets,state,cat,index,row):
    """The native label fallback is independent of a saved design's artwork."""
    if cat==17 and index==state.choices.get(17):
        from koctool.model.edit_catalog import stored_outfit_source
        saved=state.sources.get(17)
        if stored_outfit_source(assets.profile,state.outfit_shape,saved)!=saved:
            # Koshinaka's untouched third costume renders the saved gi but
            # displays the first catalogue label (Plain T-shirt) in-game.
            return assets.category(17)[0]['name']
    return row['name']


def select_entrance_head(assets,state,index):
    """Set only the entrance head; keep the match face and stored colours."""
    from koctool.model.expanded_assets import head_sources
    rows=assets.category(15)
    if not 0<=index<len(rows) or rows[index]['source'] not in head_sources(assets):
        raise ValueError('This entrance head has no available model on the loaded disc.')
    row=rows[index];state.entrance_head=row['source'];state.active=15
    state.choices[15]=index
    state.head_flags=(state.head_flags[0],row['head_flags'])


def fabric_default_value(assets,raw):
    """Map native unset channels to the same preview defaults as the game."""
    if assets.profile=='SLPM_656.02':
        colour,shade=raw&255,raw>>8;n,m=assets.palette_engine.dimensions('fabric')
        return (colour if colour<n else 0)|((shade if shade<m else 0)<<8)
    value=0 if raw==255 else raw
    return value//3|((value%3)<<8)


def default_palette(assets,state,cat,key,kind):
    """Native reset values: II EE 158618 reads row +0F/+14;
    Red EE 155F38 reads row +2C (skin comes from the body type).
    """
    modern=assets.profile=='SLPM_656.02'
    if modern and cat in (9,10) and kind=='fabric':
        from koctool.model.edit_palette_links import fixed_palette_values
        with assets.catalogue():fixed=fixed_palette_values(assets.profile,state)
        if key in fixed:return fixed[key]
    if key in ('skin','hair','eyes'):
        cat=15 if state.active in (15,16,17) else 0
        if not modern and key=='skin':cat=2
        channel={'skin':0,'hair':1 if modern else 0,'eyes':2 if modern else 1}[key]
    else:
        channel=int(key.split('.')[1])
        if cat in (0,15):channel+=3 if modern else 2
    if cat in (0,15):
        from koctool.model.head_defaults import head_default_raw
        raw=head_default_raw(assets,state,cat,kind,int(key.split('.')[1]) if kind=='fabric' else 0)
        if modern and cat==15 and kind=='skin':
            from koctool.model.head_defaults import valid_head_default
            if not valid_head_default(assets,raw,kind):
                # Entrance colour menus omit Skin, but their preview still uses
                # the matching face's skin preset (or the wearer's face).
                from dataclasses import replace
                head=next((r['source'] for r in assets.category(0)
                           if r['source']==state.entrance_head),state.head)
                raw=head_default_raw(assets,replace(state,head=head),0,kind)
        if raw is None:raw=0xFFFF if modern else 255
    else:
        if cat in (5,18):cat=5;index=next((i for i,r in enumerate(assets.category(5)) if r['source']==1),1) if modern else 1
        elif cat==2:index=next((i for i,r in enumerate(assets.category(2)) if r['source']==state.body_type),0)
        else:index=state.choices.get(cat,0)
        row=assets.category(cat)[index];data=assets.text.data;p=row['offset']
        raw=data[p+15+channel]|data[p+20+channel]<<8 if modern else data[p+44+channel]
    if modern:
        colour,shade=raw&255,raw>>8
        if kind=='fabric':return fabric_default_value(assets,raw)
        if kind=='eyes':shade=0
        n,m=assets.palette_engine.dimensions(kind)
        return (colour if colour<n else 0)|((shade if shade<m else 0)<<8)
    if kind=='fabric':return fabric_default_value(assets,raw)
    value=0 if raw==255 else raw
    # Catalogue defaults are menu indices, unlike stored appearance colours:
    # fabric is still in menu order and eyes occupy every third menu index.
    # Red EE 1560A0 remaps fabric on apply; 155418 divides eyes by three.
    return value//3|((0 if kind=='eyes' else value%3)<<8)



def part_groups(assets,cat,rows):
    """II uses catalogue +7 and file1449; legacy uses its browse classification."""
    groups={}
    for index,row in rows:
        pair=assets.text.browse_group(cat,index,row)
        if pair:key,title=pair
        else:
            title=assets.text.part_group_name(cat,row) or row['name']
            key=('stored',title)
        groups.setdefault(key,[title,[]])[1].append((index,row))
    if assets.profile=='SLPM_656.02':
        groups=dict(sorted(groups.items(),key=lambda item:item[0] if isinstance(item[0],int) else 256))
    return groups



def locked_parts(assets,state):
    """Use the native lock without blocking a linked family's alternatives."""
    from koctool.model.edit_eligibility import part_locked
    with assets.catalogue():
        result={cat for cat in range(6,15) if part_locked(assets.profile,state,cat)}
    if state.outfit_shape==0:result.add(17)
    return result


def attire_reset_groups(assets, current, original):
    """Reset complete garments, following both current and ISO-default links."""
    from koctool.model.edit_catalog import linked_records
    match=set(range(6,15))
    edges={cat:{cat} for cat in {4,16,17}|match}
    def join(categories):
        categories=set(categories)
        for cat in categories:edges[cat].update(categories)
    join((16,17))
    with assets.catalogue():
        for state in (current,original):
            for cat in match:
                index=state.choices.get(cat)
                if index is None:continue
                links=linked_records(assets.profile,cat,index)
                connected={cat}
                for target,expected in links.items():
                    if target not in match:continue
                    rows=assets.category(target);selected=state.choices.get(target,-1)
                    if 0<=selected<len(rows) and rows[selected]['source']==expected['source']:
                        connected.add(target)
                join(connected)
    # Shape selection can replace every match garment. It must be restored
    # together with them, including partially reset projects with invalid parts.
    special=current.body_shape!=original.body_shape or current.body_shape!=0 or original.body_shape!=0
    displaced_shapes=0
    for state in (current,original):
        for cat in match:
            rows=assets.category(cat);index=state.choices.get(cat,-1)
            # Incompatible saved parts have no dropdown choice, only their raw
            # source ID. Recognise those too so an older partial Reset recovers.
            candidates=[rows[index]] if 0<=index<len(rows) else [r for r in rows if r['source']==state.sources.get(cat)]
            if candidates and any(r['mask'] for r in candidates) and not any(r['mask'] & (1<<state.body_shape) for r in candidates):
                special=True
                if state is current:
                    for row in candidates:displaced_shapes|=row['mask']
    if special:
        join({4}|match)
        outfits=assets.category(16)
        original_index=selector_index(assets.profile,outfits,original.outfit_shape)
        original_mask=outfits[original_index]['mask'] if original_index is not None else 0
        current_index=selector_index(assets.profile,outfits,current.outfit_shape)
        current_mask=outfits[current_index]['mask'] if current_index is not None else 0
        # Special attire can also clear an incompatible entrance outfit. Raw
        # stored parts retain that dependency after an older partial Reset.
        cleared_entrance=current.outfit_shape==0 and original.outfit_shape!=0 and displaced_shapes & ~original_mask
        if not original_mask & (1<<current.body_shape) or not current_mask & (1<<original.body_shape) or cleared_entrance:
            join((4,16,17))
    result={}
    for cat in edges:
        linked={cat};pending=[cat]
        while pending:
            for target in edges[pending.pop()]-linked:
                linked.add(target);pending.append(target)
        result[cat]=linked
    return result
