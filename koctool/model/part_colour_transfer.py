"""Read, edit and transfer native Default presets independently of textures."""
import copy

from koctool.model.edit_text_catalogue import EditTextCatalogue
from koctool.model.wrestler_appearance import default_palette
from koctool.model.part_preview import apply_garment_colours

ATTIRE = (*range(6, 15), 17)


def convert_colour(source, target, value, kind='fabric'):
    """Match the applied colour ramp when games use different palettes.

    II has ten shades; Red/Green have three. Copying the packed menu number
    across those formats would select a different colour, or an invalid shade.
    """
    if kind=='skin':
        from koctool.model.skin_colour_conversion import convert_skin
        return convert_skin(source,target,value)
    if source.profile == target.profile:
        return value
    rgb = lambda ramp: tuple(v for i, v in enumerate(ramp) if i % 4 != 3)
    incoming = rgb(source.ramp(kind, value))
    colours, shades = target.dimensions(kind)
    choices = (colour | shade << 8 for colour in range(colours) for shade in range(shades))
    return min(choices, key=lambda v: (sum((a-b)**2 for a, b in
        zip(incoming, rgb(target.ramp(kind, v)))), v != value, v))


def texture_defaults(target, target_state, source, source_state, pairs):
    """Return destination catalogue fields for the pictures actually imported.

    Copy effective defaults for linked garment sections too, including an
    unset Default channel so an old destination colour cannot survive it.
    Skin, props and raw texture files have no per-attire Default fields here.
    """
    # A texture selected in the Wrestler Editor's Files tab can belong to an
    # elbow, boot, etc. while the active preview category remains Head. The
    # imported pictures identify the owners, not the preview tab's category.
    if not pairs:
        return {}
    state = copy.deepcopy(source_state)
    for cat in state.choices:
        if cat in ATTIRE:
            for channel in (0, 1):
                key = f'{cat}.{channel}'
                if key not in getattr(state,'preview_palette_overrides',{}):
                    state.palettes[key] = default_palette(source, state, cat, key, 'fabric')
    apply_garment_colours(source, state)
    catalogue = EditTextCatalogue(target)
    from koctool.model.edit_palette_links import palette_keys
    def has_default(cat, channel):
        with source.catalogue():keys=palette_keys(source.profile,state,f'{cat}.{channel}')
        for key in keys:
            c,ch=map(int,key.split('.'));index=state.choices.get(c)
            if index is None:continue
            p=source.category(c)[index]['offset'];data=source.text.data
            if source.profile=='SLPM_656.02':
                if data[p+15+ch]<26 and data[p+20+ch]<10:return True
            elif data[p+44+ch]<78:return True
        return False
    result = {}; converted = {}
    for incoming, destination in pairs:
        if any(card.get('component') not in (None,'Body','Outfit') for card in (incoming,destination)):continue
        sc = source.palette_engine.picture_category(state, incoming['slot'])
        tc = target.palette_engine.picture_category(target_state, destination['slot'])
        if sc not in ATTIRE or tc not in ATTIRE or tc not in target_state.choices:
            continue
        for channel in (0, 1):
            key = f'{sc}.{channel}'
            ref = catalogue.part_palette(tc, target_state.choices[tc], channel)
            if not has_default(sc,channel):
                result[ref]=0xFFFF if catalogue.modern else 0xFF
                continue
            if key not in state.palettes:continue
            value = state.palettes[key]
            if value not in converted:
                converted[value] = convert_colour(source.palette_engine, target.palette_engine, value)
            value = converted[value]
            result[ref] = value if catalogue.modern else (value & 255)*3 + (value >> 8)
    return result


def palette_kind(modern,cat,channel):
    if cat in ATTIRE and channel in (0,1):return 'fabric'
    if cat in (0,15):
        kinds=('skin','hair','eyes','fabric','fabric') if modern else ('hair','eyes','fabric','fabric') if cat==0 else ('fabric','fabric')
        if 0<=channel<len(kinds):return kinds[channel]
    raise ValueError('Unknown default colour field.')


def raw_colour(assets,value):
    return value if assets.profile=='SLPM_656.02' else (value&255)*3+(value>>8)


def preview_palette_key(modern, cat, channel):
    """Translate a catalogue column to the palette used by the model renderer."""
    kind = palette_kind(modern, cat, channel)
    if kind != 'fabric':
        return kind
    if cat in (0, 15):
        channel -= 3 if modern else 2 if cat == 0 else 0
    return f'{cat}.{channel}'


def menu_colour(assets,raw,kind):
    colours,shades=assets.palette_engine.dimensions(kind)
    colour,shade=(raw&255,raw>>8) if assets.profile=='SLPM_656.02' else divmod(raw,3)
    return (colour if colour<colours else 0)|((shade if shade<shades else 0)<<8)


def default_colour_fields(assets,state,*,include_unset=False):
    """Visible preset chips and the native fields they edit (including inherited hair)."""
    if state is None:return ()
    from koctool.model.head_defaults import head_default_colours,head_default_field
    from koctool.model.edit_text_catalogue import TextRef
    ref_for=lambda cat,index,ch:TextRef('part_palette',assets.text.number,index,size=ch,extra=cat)
    modern=assets.profile=='SLPM_656.02';cat=state.active;result=[]
    if cat in (0,15):
        for key,kind,label,value in head_default_colours(assets,state,include_unset=include_unset):
            field=head_default_field(assets,state,cat,kind,int(key.split('.')[1]) if kind=='fabric' else 0)
            if field is not None:result.append((key,kind,label,value,ref_for(*field)))
    else:
        cat=17 if cat==16 else cat;index=state.choices.get(cat)
        if cat not in ATTIRE or index is None:return ()
        for ch in (0,1):
            ref=ref_for(cat,index,ch);p=assets.category(cat)[index]['offset'];data=assets.text.data
            raw=data[p+15+ch]|data[p+20+ch]<<8 if modern else data[p+44+ch]
            valid=(raw&255)<26 and raw>>8<10 if modern else 0<=raw<78
            if valid:result.append((ch,'fabric',f'Color {ch+1}',menu_colour(assets,raw,'fabric'),ref))
    return tuple(result)


def import_colour_fields(assets,state):
    """Compact picker fields, including skin/eyes even without per-head storage."""
    fields=default_colour_fields(assets,state,include_unset=True)
    if state is None or state.active not in (0,15):return fields
    from koctool.model.head_defaults import head_default_field,head_row
    from koctool.model.edit_text_catalogue import TextRef
    base=[]
    for kind,label in (('skin','Skin'),('eyes','Eyes')):
        field=head_default_field(assets,state,state.active,kind)
        if assets.profile=='SLPM_656.02' and state.active==15 and kind=='skin':
            # Entrance skin inherits its matching face; do not enable an
            # independent entrance skin channel by replacing its sentinel.
            field=head_default_field(assets,state,0,kind)
        ref=TextRef('part_palette',assets.text.number,field[1],size=field[2],extra=field[0]) if field else None
        value=state.palettes.get(kind,default_palette(assets,state,state.active,kind,kind))
        base.append((kind,kind,label,value,ref))
    by_key={key:(key,kind,label,state.palettes.get(key,value),ref) for key,kind,label,value,ref in fields}
    by_key.update((entry[0],entry) for entry in base)
    return tuple(by_key[key] for key in ('skin','hair','eyes',f'{state.active}.0',f'{state.active}.1') if key in by_key)


def cross_attire_defaults(target,ts,source,ss):
    """Chest/judogi and entrance garment defaults share two fabric channels.

    This copies colour settings only. Their model/texture allocations and
    availability/compatibility records are independent and remain untouched.
    """
    catalogue=EditTextCatalogue(target);result={}
    fields={key:(value,ref) for key,kind,label,value,ref in default_colour_fields(source,ss)}
    for channel in (0,1):
        ref=catalogue.part_palette(ts.active,ts.choices[ts.active],channel)
        if channel not in fields:result[ref]=0xffff if catalogue.modern else 0xff;continue
        value=ss.palettes.get(f'{ss.active}.{channel}',fields[channel][0])
        result[ref]=raw_colour(target,convert_colour(source.palette_engine,target.palette_engine,value))
    return result


def part_defaults(target,target_result,source,source_result):
    """Copy presets independently of any model or texture replacement."""
    ts,ss=target_result['state'],source_result['state']
    if ts.active in (0,15):
        identity=lambda key,kind:(kind,int(str(key).split('.')[-1]) if kind=='fabric' else 0)
        incoming={identity(key,kind):(kind,ss.palettes.get(key,value)) for key,kind,label,value,ref in default_colour_fields(source,ss)}
        result={}
        from koctool.model.head_defaults import head_default_field,shared_head_rows,imported_head_skin
        from koctool.model.edit_text_catalogue import TextRef
        values={}
        for kind,channel in (('skin',0),('hair',0),('eyes',0),('fabric',0),('fabric',1)):
            if kind=='skin':
                if target.profile!='SLPM_656.02':continue
                value=imported_head_skin(target,ts,source,ss)
            else:
                match=('eyes',ss.palettes.get('eyes',0)) if kind=='eyes' else incoming.get((kind,channel))
                # N/A is an explicit absence, not permission to retain an old tint.
                value=(0xffff if target.profile=='SLPM_656.02' else 0xff) if match is None else raw_colour(
                    target,convert_colour(source.palette_engine,target.palette_engine,match[1],kind))
            values[kind,channel]=value
        # All twelve fits and their texture are shared by both menu catalogues.
        # Leaving entrance defaults behind gives the imported mask the old
        # head's channel count (Alien, for example, has only one there).
        for cat,index in shared_head_rows(target,ts.active,ts.choices[ts.active]):
            state=copy.deepcopy(ts);state.active=cat;state.choices[cat]=index
            head=target.category(cat)[index]['source']
            state.head=state.entrance_head=head
            if (cat == 15 and target.profile == 'SLPM_656.02' and
                    not target.category(cat)[index]['palette_mode'] and
                    any(values.get(('fabric', ch), 0xffff) != 0xffff for ch in (0, 1))):
                # An imported mask can inherit an unmasked entrance row's disabled menu.
                result[TextRef('part_palette_mode', target.text.number, index, extra=cat)] = 1
            for (kind,channel),value in values.items():
                field=head_default_field(target,state,cat,kind,channel)
                if field is None:continue
                c,i,ch=field
                # Entrance has no independent skin selector. In particular,
                # a universal mask must retain the negative channel sentinel;
                # adding a skin default enables an extra in-game colour row.
                if target.profile=='SLPM_656.02' and c==15 and kind=='skin':
                    result[TextRef('part_palette',target.text.number,i,size=ch,extra=c)]=0xffff
                else:result[TextRef('part_palette',target.text.number,i,size=ch,extra=c)]=value
        return result
    if {ts.active,ss.active}=={6,17}:return cross_attire_defaults(target,ts,source,ss)
    if ts.active not in ATTIRE or ss.active not in ATTIRE:return {}
    from koctool.model.part_preview import part_slots
    scope=part_slots(source,ss,source_result['choice'])
    targets={c['slot']:c for c in target_result['cards'] if c.get('component') in (None,'Body','Outfit')}
    pairs=[(card,targets[card['slot']]) for card in source_result['cards']
           if card.get('component') in (None,'Body','Outfit') and card['slot'] in targets
           and (scope is None or card['slot'] in scope)]
    return texture_defaults(target,ts,source,ss,pairs)


def part_palette_refs(catalogue,cat,index):
    """All fields owned by a part for saved/unsaved feedback and Reset."""
    if cat in ATTIRE:return tuple(catalogue.part_palette(cat,index,ch) for ch in (0,1))
    if cat not in (0,15):return ()
    refs=[catalogue.part_palette(cat,index,ch) for ch in range(5 if catalogue.modern else 4 if cat==0 else 2)]
    if not catalogue.modern and cat==15:
        from koctool.model.edit_mode import EditSelection
        from koctool.model.head_defaults import head_default_field
        source=catalogue.assets.category(cat)[index]['source']
        state=EditSelection(head=source,entrance_head=source,active=cat,choices={cat:index})
        for kind in ('hair','eyes'):
            field=head_default_field(catalogue.assets,state,cat,kind)
            if field is not None:refs.append(catalogue.part_palette(*field))
    return tuple(dict.fromkeys(refs))


def head_palette_import(target,target_state,source,source_state):
    """Translate only the head flags controlling ordinary hair and mask colour."""
    if target_state.active not in (0,15) or source_state.active not in (0,15):return {}
    flags=source_state.head_flags[int(source_state.active==15)]
    special=bool(flags&(4 if source.profile=='SLPM_656.02' else 0x200))
    fabric=bool(flags&2) if source.profile=='SLPM_656.02' else not bool(flags&0x300)
    modern=target.profile=='SLPM_656.02';mask=6 if modern else 0x300
    mapped=(4 if special else 0)|(2 if fabric else 0) if modern else 0x200 if special else 0 if fabric else 0x100
    from koctool.model.edit_text_catalogue import TextRef
    from koctool.model.head_defaults import shared_head_rows
    cat=target_state.active;index=target_state.choices[cat]
    result={TextRef('part_head_flags',target.text.number,i,extra=c):
            (target.category(c)[i]['head_flags']&~mask)|mapped
            for c,i in shared_head_rows(target,cat,index)}
    if modern:
        from koctool.model.head_glasses import head_palette_refs
        result.update((ref,mapped) for ref in head_palette_refs(target,target.category(cat)[index]['source']))
    return result



def part_default_refs(catalogue,cat,index):
    """Native presets and palette behaviour owned by a head or attire part."""
    if cat not in (0,15):return part_palette_refs(catalogue,cat,index)
    from koctool.model.head_defaults import shared_head_rows
    from koctool.model.head_glasses import head_glasses_refs,head_palette_refs
    refs=[]
    for c,i in shared_head_rows(catalogue.assets,cat,index):
        # Both catalogue names refer to this same physical head bank.
        refs.append(catalogue.part(c,i))
        refs.extend(part_palette_refs(catalogue,c,i))
        refs.append(catalogue.part_head_flags(c,i))
        if catalogue.modern and c == 15:
            from koctool.model.edit_text_catalogue import TextRef
            refs.append(TextRef('part_palette_mode', catalogue.source.number, i, extra=c))
    head=catalogue.assets.category(cat)[index]['source']
    refs.extend(head_glasses_refs(catalogue.assets,head))
    refs.extend(head_palette_refs(catalogue.assets,head))
    return tuple(dict.fromkeys(refs))
