"""KOC II's editable part selectors and lossless preview snapshots."""
from koctool.model.edit_catalog import outfit_shape_source
import copy
import re
import struct
from koctool.model.edit_text_catalogue import TextRef

FIELDS = {'source': (4, 'H'), 'subgroup': (7, 'B'), 'link_index': (10, 'H'), 'link_category': (12, 'b'), 'colour_group': (13, 'B'), 'palette_mode': (14, 'B')}


def ref(catalogue, cat, index, field):
    return TextRef('part_'+field, catalogue.source.number, index, extra=cat)


def parse_id(text):
    if not re.fullmatch(r'[0-9a-fA-F]{4}', text.strip()):
        raise ValueError('Enter an ID as four hexadecimal characters, for example 000A.')
    return int(text.strip(), 16)


def field_spec(catalogue,field):
    name=field.kind[5:]
    if catalogue.modern:return FIELDS[name]
    if name=='source':return (32 if field.extra in (1,16) else 36 if field.extra in (2,3,4) else 40),'I'
    return {'model':(36,'I'),'subgroup':(None,'B'),'link_index':(56,'H'),'link_category':(58,'b')}[name]


def read_field(catalogue, field):
    offset, fmt = field_spec(catalogue,field)
    if offset is None:return 0
    if not catalogue.modern and field.kind=='part_link_category':
        row=catalogue.assets.category(field.extra)[field.index]
        return row['link_category']
    row = catalogue.assets.category(field.extra)[field.index]
    value=struct.unpack_from('<'+fmt, catalogue.source.read(field.file), row['offset']+offset)[0]
    return 0xFFFF if value==0xFFFFFFFF else value


def write_field(catalogue, field, value, data):
    name = field.kind[5:]
    if field.file != catalogue.source.number or name not in (*FIELDS,'model'):
        raise ValueError('Part details require a native catalogue record.')
    if name == 'colour_group' and (not catalogue.modern or field.extra not in (0, 15)):
        raise ValueError('Entrance head families belong to KOC II head rows.')
    offset, fmt = field_spec(catalogue,field)
    if offset is None:raise ValueError('This game has no editable subgroup field.')
    low,high=(-128,127) if fmt=='b' else (0,255 if fmt=='B' else 65535)
    if type(value) is not int or not low <= value <= high:
        raise ValueError('The ID is outside this native field’s range.')
    if name=='link_category' and field.extra not in LINK_CATEGORIES:
        raise ValueError('Part links belong to body clothing categories.')
    if name=='link_index' and field.extra not in (*LINK_CATEGORIES,17):
        raise ValueError('Only clothing links and entrance model shapes use this selector.')
    if name == 'palette_mode' and field.extra not in (0, 15, *(LINK_CATEGORIES if catalogue.modern else ())):
        raise ValueError('Palette controls belong to heads and chained parts.')
    row = catalogue.assets.category(field.extra)[field.index]
    result = bytearray(data)
    if not catalogue.modern and name=='link_category':
        dependent=value<-1;target=link_target(value)
        value=-1 if target is None else target+int(target>=6)
        # +0x3B: bit 1 dependent; bit 0 set on every part that links on (all of Red's 316, Green's 385) — what Red
        # 0x156538 / Green 0x1576F8 follow to give the next part the garment's colours (edit_palette_links)
        flags=(result[row['offset']+59]&~2)|(2 if dependent else 0)
        result[row['offset']+59]=flags|1 if target is not None else flags
    elif not catalogue.modern and fmt=='I' and value==0xFFFF:value=0xFFFFFFFF
    struct.pack_into('<'+fmt, result, row['offset']+offset, value)
    return bytes(result)


def subgroup_options(assets, cat, *, bilingual=True):
    from koctool.model.edit_mode import subgroup_title
    parent = 0 if cat == 15 else 9 if cat == 10 else cat
    menus = assets.text.menus.get(parent, ())
    if not menus or not menus[0]['submenu']:return ()
    from koctool.model.head_order import category_identities
    identities=category_identities(assets) if cat in (0,15) else range(len(menus))
    return tuple((n, f'{n:04X} · {subgroup_title(assets.profile,cat,identities[n]) or assets.text.title(cat)}'
                  +(f' / {m["name"]}' if bilingual else '')) for n, m in enumerate(menus))


def _hover(english, name, value):
    """A category's hover: its English, what the game's caption itself says where that differs, and its ID."""
    from koctool.model.caption_english import describe
    literal = describe(name) if name else None
    said = f' (the game’s caption reads “{literal}”)' if literal and literal.casefold() != english.casefold() else ''
    return f'{english}{said} · ID {value:04X}'


def subgroup_choices(assets, cat):
    """(value, the game's own name, English hover) for the categories of a part's menu (its menu text, as the
    game's Edit Mode lists them)."""
    from koctool.model.caption_english import describe
    from koctool.model.edit_mode import subgroup_title
    parent = 0 if cat == 15 else 9 if cat == 10 else cat
    menus = assets.text.menus.get(parent, ())
    if not menus or not menus[0]['submenu']:
        return ()
    from koctool.model.head_order import category_identities
    identities = category_identities(assets) if cat in (0, 15) else range(len(menus))
    result = []
    for n, menu in enumerate(menus):
        name = (menu['name'] or '').strip()
        english = subgroup_title(assets.profile, cat, identities[n]) or describe(name) or assets.text.title(cat)
        result.append((n, name or english, _hover(english, name, n)))
    return tuple(result)


def entrance_shape_choices(assets):
    """(value, the game's own name, English hover) for an entrance attire's model shape: the Entrance shapes list."""
    result = []
    for n, row in enumerate(assets.category(16)):
        source = row['source'] if assets.profile=='SLPM_656.02' else n
        english = ENTRANCE_SHAPES[source] if source < len(ENTRANCE_SHAPES) else f'Shape {source}'
        name = row['name'].strip()
        result.append((n, name or english, _hover(english, name, n)))
    return tuple(result)


def category_caption(assets, cat, index, row):
    """(the game's caption, English hover) for a part whose category has no choices: its browse group (Red /
    Green) or its menu's own caption (KOC II), else the tool's title."""
    from koctool.model.caption_english import describe
    title = assets.text.title(cat)
    text = None
    if assets.text.header is not None:
        group = assets.text.browse_group(cat, index, row)
        text = group[1] if group and group[1] else None
    else:
        menus = assets.text.menus.get(9 if cat == 10 else 0 if cat == 15 else cat, ())
        if len(menus) == 1 and (menus[0]['name'] or '').strip() not in ('', '未定'):
            text = menus[0]['name'].strip()
    if not text:
        return title, ''
    from koctool.model.edit_groups import english
    return text, english(text) or describe(text) or title


def source_label(cat,modern=True):
    # (heads' and attire's alike "Model / Texture Set": the user, 2026-10-24, of "Texture set ID", "Should be "Model /
    # Texture Set"")
    if not modern:
        if cat in (0,15):return 'Model / Texture Set'
        if cat>=19:return 'Sound ID'
        if cat==18:return 'Stored belt ID'          # (informational: the note under the Part frame says so)
    if cat in (0, 15, 19, 20):return 'Model / Texture Set'
    if cat in (2, 3, 4):return 'Model selector ID'
    if cat >= 21:return 'Sound ID'
    if cat in (*range(6, 15), 17):return 'Model / Texture Set'
    return 'Native source ID'           # (one line, as every Part frame's rows: the note under it says informational)


def validate(catalogue, values, data):
    """Validate combined fields, so switching texture and shape is atomic."""
    from koctool.model.edit_text import parse_catalog
    from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source
    from koctool.model.body_textures import body_tables
    from koctool.model.part_availability import protected
    rows = parse_catalog(data,catalogue.source.header)
    for cat, index in {(r.extra,r.index) for r in values if r.kind.startswith('part_') and r.file==catalogue.source.number}:
        before = catalogue.assets.category(cat)[index]; row = rows[str(cat)][index]
        changed = lambda name: ref(catalogue,cat,index,name) in values and before[name]!=row[name]
        if protected(cat,before,catalogue.modern) or protected(cat,row,catalogue.modern):
            p = before['offset']
            if any(data[p+n]!=catalogue.source.data[p+n] for n in (4,5,8,9,26,27)):
                raise ValueError('Entrance calls 0136–014F keep their original sound ID and availability.')
        if changed('subgroup') and row['subgroup'] not in dict(subgroup_options(catalogue.assets,cat)):
            raise ValueError('Choose a category from this part’s native menu.')
        if cat in LINK_CATEGORIES and (changed('link_category') or changed('link_index')):
            link_chain(rows,cat,index)
        if not catalogue.modern:
            if cat in (0,15) and (changed('source') or changed('model')) and row['source']!=row['model']:
                raise ValueError('Red/Green store one head set in the appearance. Its model and texture IDs must match.')
            if changed('source') and (row['source']&0xFFFF) not in source_ids(catalogue.assets,cat,shape=row.get('model')):
                raise ValueError('Choose an existing texture or sound set in this category.')
            if cat==17 and changed('model') and not 0<=row['model']<len(rows['16']):
                raise ValueError('Unknown entrance model shape.')
            if cat in (0,15) and changed('model') and row['model'] not in source_ids(catalogue.assets,cat):
                raise ValueError('Choose an existing head model set.')
            continue
        if not (changed('source') or cat==17 and changed('link_index')):continue
        source = row['source']; valid = False
        if cat in (0,15):valid = source in source_ids(catalogue.assets,cat)
        elif cat in (2,3,4):valid = source in {r['source'] for r in catalogue.assets.category(cat)}
        elif cat == 17:
            shape = row['link_index']
            if not 0 <= shape < len(rows['16']):raise ValueError('Unknown entrance model-shape ID.')
            shape = rows['16'][shape]['source']
            if shape in (0,2):
                valid = source in {r['source'] for r in catalogue.assets.category(17) if outfit_shape_source(catalogue.assets.profile,r)==shape}
            else:
                slot = 0 if shape == 1 else 16
                bank = next(g for g in body_tables()[catalogue.assets.profile]['groups'] if slot in g['slots'])
                from koctool.model.expanded_assets import bank_sources
                valid = appearance_source(catalogue.assets.profile,cat,row) in bank_sources(catalogue.assets,bank)
        elif cat in CATEGORY_SLOTS:
            bank = next(g for g in body_tables()[catalogue.assets.profile]['groups'] if CATEGORY_SLOTS[cat][0] in g['slots'])
            from koctool.model.expanded_assets import bank_sources
            valid = source in bank_sources(catalogue.assets,bank)
        elif cat == 19:
            valid = source in source_ids(catalogue.assets,cat)
        elif cat == 20 or cat >= 21:
            valid = source in {r['source'] for r in catalogue.assets.category(cat)}
        if not valid:raise ValueError(f'{source_label(cat)} {source:04X} does not address a supported set in this category.')


def preview_assets(catalogue, values, *, restore=()):
    """Separate catalogue and caches; never mutate the saved project for a preview."""
    if not values:return catalogue.assets
    files, _ = catalogue.edited_many(values,restore=restore)
    data = files.get(catalogue.source.number, catalogue.source.data)
    from koctool.model.edit_text import parse_catalog
    assets = copy.copy(catalogue.assets); source = assets.text = copy.copy(catalogue.source)
    source.data = data; source.categories = parse_catalog(data,source.header)
    source.read = lambda n: files[n] if n in files else catalogue.source.read(n)
    from koctool.model.head_order import PART_ORDER_CATEGORIES
    for cat in PART_ORDER_CATEGORIES:
        for old,new in zip(catalogue.assets.category(cat),source.categories.get(str(cat),())):
            for key in ('_identity','_original_index'):
                if key in old:new[key]=old[key]
    from collections import OrderedDict
    assets._scenes=OrderedDict();assets._prop_scenes=OrderedDict();assets._hand_scenes=OrderedDict();assets._assembly_geometry={}
    assets.palette_engine=copy.copy(assets.palette_engine);assets.palette_engine.cache=OrderedDict()
    assets._allowed_catalogue = None
    return assets


def detail_refs(catalogue, cat, index):
    from koctool.model.part_availability import refs
    fields = ['source','subgroup']
    if cat == 17:fields.append('link_index' if catalogue.modern else 'model')
    elif cat in LINK_CATEGORIES:
        fields.extend(('link_category','link_index'))
        # (II: a chained part's +0x0E — 0, its colours the garment's: chain_colour_values)
        if catalogue.modern:fields.append('palette_mode')
    if cat in (0,15):fields.append('palette_mode' if catalogue.modern else 'model')
    result = [catalogue.part(cat,index),*refs(catalogue,cat,index),*(ref(catalogue,cat,index,f) for f in fields)]
    if cat in (0,15):result.append(catalogue.part_head_flags(cat,index))
    if cat in (0,15,*range(6,15),17):
        result.extend(catalogue.part_palette(cat,index,ch) for ch in range(colour_count(catalogue.modern,cat)))
    return tuple(result)


ENTRANCE_SHAPES = ('None','Entrance T-shirt','Judogi','Folded-collar jacket','Gown',
    'Open-chest gown','Hooded gown','Fringed gown','Haori','Shoulder pads','Vest',
    'Texas costume','Waist wrap','Panther cape','Liger cape','Tenzan gown',
    'Sleeveless gown','Hooded open-chest gown','Kokushi haori','Collared gown',
    'Sukajan jacket','Leather jacket','Raised-collar jacket')


def colour_count(modern,cat):return (5 if modern else 4 if cat==0 else 2) if cat in (0,15) else 2


def source_ids(assets, cat, *, shape=None):
    """Native set choices, including unlisted texture slots and stored aliases."""
    from koctool.model.edit_catalog import CATEGORY_SLOTS
    from koctool.model.body_textures import body_tables
    rows=assets.category(cat)
    if cat in (0,15):
        from koctool.model.expanded_assets import head_sources
        return head_sources(assets)
    if cat==19 and assets.profile=='SLPM_656.02':
        from koctool.model.expanded_belts import source_ids as belt_sources
        return belt_sources(assets)
    if assets.profile!='SLPM_656.02':
        if cat==17 and shape not in (None,0,2):
            bank=next(g for g in body_tables()[assets.profile]['groups'] if (0 if shape==1 else 16) in g['slots'])
            from koctool.model.expanded_assets import bank_sources
            return bank_sources(assets,bank)
        if cat==17 or cat not in CATEGORY_SLOTS:
            return tuple(sorted({r['source']&0xFFFF for r in rows if cat!=17 or r['model']==shape}))
    if cat==17:
        if shape is not None:
            shape=assets.category(16)[shape]['source']
        if shape in (0,2):return tuple(sorted({r['source'] for r in rows if outfit_shape_source(assets.profile,r)==shape}))
        slot=0 if shape==1 else 16
        bank=next(g for g in body_tables()[assets.profile]['groups'] if slot in g['slots'])
        count=bank['count']-(156 if shape==1 else 0)
        aliases={r['source'] for r in rows if outfit_shape_source(assets.profile,r)==shape and 1000<=r['source']<1000+count}
        from koctool.model.expanded_assets import bank_sources
        extra={n-156+(1000 if n-156>=1000 else 0) if shape==1 else n+1000
               for n in bank_sources(assets,bank) if n>=bank['count']}
        return tuple(sorted(set(range(count))|aliases|extra))
    if cat in CATEGORY_SLOTS:
        bank=next(g for g in body_tables()[assets.profile]['groups'] if CATEGORY_SLOTS[cat][0] in g['slots'])
        from koctool.model.expanded_assets import bank_sources
        return bank_sources(assets,bank)
    return tuple(sorted({r['source'] for r in rows if cat!=23 or not 310<=r['source']<=335}))


LINK_CATEGORIES = {6:'Chest',7:'Right Elbow',8:'Left Elbow',9:'Right Wrist',
                   10:'Left Wrist',11:'Lower Body',12:'Right Knee',13:'Left Knee',14:'Boots'}


def link_target(code):
    return None if code in (-1,-2) else code if code>=0 else -code-3


def link_chain(rows,cat,index):
    """Resolve exact catalogue rows and reject invalid or cyclic new links."""
    result=[];seen=set()
    while True:
        if cat not in LINK_CATEGORIES or not 0<=index<len(rows[str(cat)]):
            raise ValueError('Choose a linked part from a body clothing category.')
        if cat in seen:raise ValueError('Part links cannot loop back to a category already in the chain.')
        seen.add(cat);result.append((cat,index))
        row=rows[str(cat)][index];cat=link_target(row['link_category'])
        if cat is None:return result
        index=row['link_index']


def chain_values(catalogue, rows, chain, dependents):
    """Stage an explicit ordered garment chain; keep every other field intact."""
    if not chain or len(chain)!=len(dependents):raise ValueError('Choose a starting part and its linked parts.')
    if len({cat for cat,index in chain})!=len(chain):raise ValueError('Use each body-part category only once in a chain.')
    patched=copy.deepcopy(rows);values={}
    for pos,(cat,index) in enumerate(chain):
        if cat not in LINK_CATEGORIES or not 0<=index<len(patched[str(cat)]):
            raise ValueError('Choose a valid body part for each chain entry.')
        next_cat,next_index=chain[pos+1] if pos+1<len(chain) else (None,patched[str(cat)][index]['link_index'])
        code=(-2 if dependents[pos] else -1) if next_cat is None else (-next_cat-3 if dependents[pos] else next_cat)
        patched[str(cat)][index].update(link_category=code,link_index=next_index)
        values[ref(catalogue,cat,index,'link_category')]=code
        values[ref(catalogue,cat,index,'link_index')]=next_index
        # II: a part the chain reaches takes the garment's colours (+0x0E 0: EE 0x159158 copies them only then), as
        # every chained part on the disc has it; Red / Green carry them with the link itself (+0x3B bit 0: write_field)
        # — the user, 2026-10-24: "Parts in the attire chain should be linked to the color"
        if catalogue.modern and pos:values[ref(catalogue,cat,index,'palette_mode')]=0
        # Hidden records can have a stripped compatibility mask. A linked
        # garment still needs its fitted body shape even while unavailable.
        if not patched[str(cat)][index]['mask']:
            from koctool.model.part_availability import refs,enabled_mask
            mr,_=refs(catalogue,cat,index)
            mask=enabled_mask(catalogue,cat,index,0)
            if mask:values[mr]=mask;patched[str(cat)][index]['mask']=mask
    # Other garments can enter a shared node. Validate their paths too, while
    # permitting unrelated unusual stock paths that this edit does not change.
    for cat in LINK_CATEGORIES:
        for index in range(len(patched[str(cat)])):
            try:link_chain(patched,cat,index)
            except ValueError as exc:
                try:link_chain(rows,cat,index)
                except ValueError:continue
                raise ValueError(f'This order breaks the linked chain starting at {LINK_CATEGORIES[cat]} row {index:04X}: {exc}') from exc
    return values


def chain_colour_restore(catalogue, previous, chain, original):
    """II: the parts ``previous`` chained that ``chain`` no longer does, their own colours again (+0x0E as
    ``original(ref)`` has it: the disc's); chain_values gives the chained ones the garment's."""
    if not catalogue.modern:return {}
    kept=set(chain)
    return {r:original(r) for r in (ref(catalogue,cat,index,'palette_mode') for cat,index in previous[1:]
                                    if (cat,index) not in kept)}


def recommended_chain_order(chain):
    """Keep the selected owner first; arrange remaining parts top to bottom."""
    return chain[:1]+sorted(chain[1:],key=lambda item:tuple(LINK_CATEGORIES).index(item[0]))
