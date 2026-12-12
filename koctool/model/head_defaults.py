"""Default head palettes from the selected native catalogue record."""
import struct


def head_row(assets,state,cat):
    rows=assets.category(cat)
    source=state.entrance_head if cat==15 else state.head
    index=state.choices.get(cat,-1)
    if 0<=index<len(rows) and rows[index]['source']==source:return rows[index]
    return next((row for row in rows if row['source']==source),None)


def head_menu_colours(assets,state,cat):
    """Face menu controls, in game order; separate from texture CLUT ranges."""
    if cat not in (0,15):return ()
    base=(('skin','skin','Skin'),('hair','hair','Hair'),('eyes','eyes','Eyes'))
    masks=tuple((f'{cat}.{ch}','fabric',f'Color {ch+1}') for ch in (0,1))
    if assets.profile=='SLPM_656.02':
        row=head_row(assets,state,cat)
        if row is None:return ()
        from koctool.model.painted_hair import head_mapping
        painted = head_mapping(assets, row)
        if not row['palette_mode']:
            # Older ported masks can have a disabled native menu even though
            # their renderer uses the entrance attire's two fabric colours.
            if cat == 15 and row['head_flags'] & 2:
                return ((base[1],) if painted else ()) + tuple(control for channel, control in enumerate(masks, 3)
                             if row['colour_channels'][channel] >= 0)
            return (base[1],) if painted else ()
        # II EE 158430/1584F8 walks signed record bytes +0F..+13.
        # Negative defaults disable individual menu channels. Head flags
        # describe texture apply paths, not Hair/Eyes/Pattern availability.
        return tuple(control for ch,control in enumerate(base+masks)
                     if (ch==1 and painted) or (row['colour_channels'][ch]>=0 and (cat==0 or ch>=3)))
    # Keep Red/Green's base-colour behaviour, with mask colours last.
    flags=state.head_flags[int(cat==15)]
    controls=tuple(control for control in base
                   if cat==0 and (control[0]!='hair' or not flags&0x200))
    return controls+(masks if not flags&0x300 else ())


def shared_head_rows(assets,cat,index):
    """The match/entrance catalogue uses of one imported model/texture bank."""
    source=assets.category(cat)[index]['source']
    return tuple((c,i) for c in (0,15) for i,row in enumerate(assets.category(c))
                 if row['source']==source)


def head_default_field(assets,state,cat,kind,channel=0):
    row=head_row(assets,state,cat)
    if row is None:return None
    data=assets.text.data
    if assets.profile=='SLPM_656.02':
        channel={'skin':0,'hair':1,'eyes':2}.get(kind,3+channel)
        return cat,assets.category(cat).index(row),channel
    # Red/Green skin defaults belong to the shared body-type record, not
    # this head. A head import must never overwrite that shared setting.
    if kind=='skin':return None
    if cat==15 and kind in ('hair','eyes'):
        # Entrance records contain two mask colours at +2C/+2D, not hair
        # and eyes. +20 identifies the match head whose colours they inherit.
        parent=struct.unpack_from('<I',data,row['offset']+32)[0]
        matches=assets.category(0)
        row=matches[parent] if parent<len(matches) else next(
            (r for r in matches if r['source']==row['source']),None)
        # Universal masks use the wearer's hair/eyes rather than a fixed face.
        if row is None:row=head_row(assets,state,0)
        if row is None:return None
        cat=0
    channel={'hair':0,'eyes':1}.get(kind,channel+(2 if cat==0 else 0))
    return cat,assets.category(cat).index(row),channel


def head_default_raw(assets,state,cat,kind,channel=0):
    field=head_default_field(assets,state,cat,kind,channel)
    if field is None:return None
    cat,index,channel=field;p=assets.category(cat)[index]['offset'];data=assets.text.data
    return data[p+15+channel]|data[p+20+channel]<<8 if assets.profile=='SLPM_656.02' else data[p+44+channel]



def valid_head_default(assets,raw,kind):
    if raw is None:return False
    n,m=assets.palette_engine.dimensions(kind)
    return (raw&255)<n and (raw>>8)<m if assets.profile=='SLPM_656.02' else 0<=raw<n*m


def retain_head_presets(assets,state):
    """Unspecified catalogue colours keep the texture's own CLUT, not a fallback tint."""
    if state.active not in (0,5,15):return
    cat=15 if state.active==15 else 0
    for key,kind,ch in (('hair','hair',0),(f'{cat}.0','fabric',0),(f'{cat}.1','fabric',1)):
        if not valid_head_default(assets,head_default_raw(assets,state,cat,kind,ch),kind):
            state.palettes.pop(key,None)


def head_default_colours(assets,state,*,include_unset=False):
    """Native head presets; editable masks can expose unset but usable channels."""
    cat=state.active
    if cat not in (0,15):return ()
    modern=assets.profile=='SLPM_656.02';flags=state.head_flags[int(cat==15)]
    channels=[]
    from koctool.model.painted_hair import head_mapping
    painted = head_mapping(assets, head_row(assets,state,cat)) if modern else ()
    if painted or not flags&(4 if modern else 0x200):channels.append(('hair','hair','Hair',0))
    if (flags&2 if modern else not flags&0x300):
        channels.extend((f'{cat}.{ch}','fabric',f'Color {ch+1}',ch) for ch in (0,1))
    from koctool.model.wrestler_appearance import default_palette
    # Offer the missing partner of an existing mask preset, but do not turn
    # a completely unset/N/A mask into two invented colour defaults.
    has_fabric=any(valid_head_default(assets,head_default_raw(assets,state,cat,'fabric',ch),'fabric') for ch in (0,1))
    result=[]
    for key,kind,label,ch in channels:
        raw=head_default_raw(assets,state,cat,kind,ch)
        if raw is None:continue
        valid=valid_head_default(assets,raw,kind)
        unset=((raw&255)==255 or (raw>>8)==255) if modern else raw==255
        if not valid and kind == 'hair' and painted:
            result.append((key,kind,label,painted[0][1]))
        elif valid or include_unset and kind=='fabric' and unset and has_fabric:
            result.append((key,kind,label,default_palette(assets,state,cat,key,kind)))
    return tuple(result)


def imported_head_skin(target,target_state,source,source_state):
    """Convert the incoming native skin shade without inspecting its destination."""
    from koctool.model.wrestler_appearance import default_palette
    from koctool.model.skin_colour_conversion import convert_skin
    value=source_state.palettes.get('skin')
    if value is None:value=default_palette(source,source_state,source_state.active,'skin','skin')
    return convert_skin(source.palette_engine,target.palette_engine,value)
