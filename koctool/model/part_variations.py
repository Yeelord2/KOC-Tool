"""Every native model fitting for a part, without changing its catalogue identity."""
import copy
from koctool.model.edit_mode import model_id


SIZES=('S','MS','M','ML','L')
# A head's model (edit_mode.model_id): the large head for these body types, the ninja / tracksuit one for these body
# shapes, and one model shared by these sizes (SS and LL have their own).
HEAD_TYPES=(4,12)
HEAD_SHAPES=(3,6)
HEAD_SIZES=(1,2,3)


def _game_names(assets,cat):
    """{index: name} of the game's own Body Type (2), Body Size (3) or Body Shape (4) list."""
    try:return {int(r['source']):str(r['name']).strip() for r in assets.category(cat)}
    except Exception:return {}


def model_file_name(assets,number):
    """A variation's model file as the Files page names it (file + its zero-based hex ID + its extension)."""
    from koctool.archive.file_ids import format_file_id
    try:entry=assets.files[number-1]
    except (IndexError,TypeError,AttributeError):entry=None
    return getattr(entry,'filename',None) or f'file{format_file_id(number)}{getattr(entry,"ext",None) or ".mdl"}'


def _english(text):
    """The English of a game name, or of each of several joined by ・."""
    from koctool.model.caption_english import describe
    return describe(text) or ' · '.join(describe(part) or part for part in text.split('・'))


def head_cover(assets,state):
    """In English: the body shapes, types and sizes a head variation's model is worn with (model_id's groups)."""
    shapes,types,sizes=_game_names(assets,4),_game_names(assets,2),_game_names(assets,3)

    def group(names,special,value,noun):
        named=' · '.join(_english(names.get(k) or f'{k:02X}') for k in special)
        return f'{noun}s {named}' if value in special else f'every {noun} but {named}'
    size=state.body_size
    size_part=('sizes '+' · '.join(sizes.get(s) or SIZES[s] for s in HEAD_SIZES) if size in HEAD_SIZES else
               f'size {sizes.get(size) or SIZES[size]}')
    return (f'This head is worn with {group(shapes,HEAD_SHAPES,state.body_shape,"body shape")}, '
            f'{group(types,HEAD_TYPES,state.body_type,"body type")}, {size_part}')


def variation_hover(text,number=None,state=None,assets=None):
    """A variation's label (the game's Body Shape / Body Type / Body Size names), its English, which body shapes, types
    and sizes a head's model is worn with, its model file."""
    from koctool.archive.file_ids import format_file_id
    english=' / '.join(_english(part) for part in text.split(' / '))
    lines=[text]+([english] if english!=text else [])
    if state is not None and assets is not None and getattr(state,'active',None) in (0,5,15):
        try:lines.append(head_cover(assets,state))
        except Exception:pass
    if number is not None:lines.append(f'file{format_file_id(number)}.mdl')
    return '\n'.join(lines)


def variations(assets,result,named=False):
    """(file, label, state) per fitted model. ``named``: the body shape, type and size by the game's own names (its
    Body Shape, Body Type and Body Size lists — Manage Part; the user, 2026-10-24: "Instead of Shape 00 etc pull the
    labels from the in game text"), else the numbers."""
    state=result['state'];cat=state.active
    if named:
        shape_names,type_names,size_names=_game_names(assets,4),_game_names(assets,2),_game_names(assets,3)
        shape_text=lambda shape:shape_names.get(shape) or f'Shape {shape:02X}'
        body_text=lambda kind:type_names.get(kind) or f'Body {kind:02X}'
        size_text=lambda size:size_names.get(size) or SIZES[size]
    else:
        shape_text=lambda shape:f'Shape {shape:02X}'
        body_text=lambda kind:f'Body {kind:02X}'
        size_text=lambda size:SIZES[size]
    if result.get('prop_preview'):
        from koctool.model.entrance_props import prop_specs
        rows=[];seen=set()
        for shape in ((0,1) if assets.profile!='SLPM_656.02' else (state.body_shape,)):
            for kind in range(13):
                for size in range(5):
                    selected=copy.deepcopy(state);selected.body_shape=shape;selected.body_type=kind;selected.body_size=size
                    for title,number,_,_,_ in prop_specs(assets,selected):
                        if title=='Gi Belt' or number in seen:continue
                        seen.add(number);rows.append((number,f'{title} / {body_text(kind)} / {size_text(size)}',selected))
        if rows:return rows
        return [(result['entry'].index,'Selected model',copy.deepcopy(state))]
    rows=[];seen=set()
    mask=assets.category(cat)[state.choices[cat]].get('mask',0xffff)
    heads=cat in (0,5,15)
    known_shapes=sorted({r['source'] for r in assets.category(4)})
    shapes=(0,3) if heads else tuple(i for i in known_shapes if mask&(1<<i)) or (state.body_shape,)
    if cat in (16,17) and state.outfit_shape>=3:shapes=(state.body_shape,)
    for shape in shapes:
        for kind in ((0,4) if heads else range(13)):
            for size in ((0,2,4) if heads else range(5)):
                selected=copy.deepcopy(state);selected.body_shape=shape;selected.body_type=kind;selected.body_size=size
                number=model_id(assets.profile,selected)
                if number in seen or not 1<=number<=len(assets.files):continue
                if assets.files[number-1].asset_type.family!='model':continue
                seen.add(number)
                if heads and named:
                    # (a head's model is chosen by groups: each named by its members' game names where it has a
                    # few, by its first where it is "every other" — the hover says which: the user, 2026-10-24,
                    # "Yes, change the head labels too")
                    label=' / '.join(('・'.join(text(k) for k in group) if value in group else text(value))
                                     for value,group,text in ((shape,HEAD_SHAPES,shape_text),(kind,HEAD_TYPES,body_text),
                                                              (size,HEAD_SIZES,size_text)))
                else:
                    label=(('Large head' if kind==4 else 'Standard head')+' / '+('Ninja / Tracksuit' if shape==3 else 'Regular')) if heads else f'{shape_text(shape)} / {body_text(kind)}'
                    label+=' / '+size_text(size)
                rows.append((number,label,selected))
                if cat in (9,10):
                    from koctool.model.hand_models import hand_specs
                    for target,_,hand,_,_ in hand_specs(assets,selected):
                        if target==cat and hand not in seen:
                            seen.add(hand);rows.append((hand,f'Hand attachment / {body_text(kind)} / {size_text(size)}',copy.deepcopy(selected)))
    return rows
