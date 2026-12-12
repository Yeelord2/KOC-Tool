"""Edit-mode part records, category links and model-shape restrictions."""
import json
from functools import lru_cache
from pathlib import Path
from contextvars import ContextVar
from contextlib import contextmanager

_live_catalogue = ContextVar('edit_catalogue', default=None)

@contextmanager
def using_catalogue(profile, rows):
    """Keep each project's current disc records local to its UI/worker call."""
    token = _live_catalogue.set((profile, rows))
    try:
        yield
    finally:
        _live_catalogue.reset(token)

# Category IDs are normalised to II's edit menu. Slots follow the loader's
# right/left selector order, not the viewer's former guessed anatomical labels.
CATEGORY_SLOTS = {6:(0,1,2,3), 7:(12,), 8:(13,), 9:(14,), 10:(15,),
                  11:(4,5,6), 12:(10,), 13:(11,), 14:(7,8,9), 17:(16,17,18,19,20,21)}
CATEGORY_NAMES = {0:'Head',1:'Stance',2:'Body type',3:'Body size',4:'Body shape',5:'Glasses',
    6:'Upper Body',7:'Right Elbow Pad',8:'Left Elbow Pad',9:'Right Wrist Band/Glove',
    10:'Left Wrist Band/Glove',11:'Ring Attire',12:'Right Knee Pad',13:'Left Knee Pad',
    14:'Boots',15:'Entrance head',16:'Entrance outfit shape',17:'Outfit'}


def selector_index(profile, rows, source):
    """Translate a saved entrance shape into its current menu position."""
    if profile != 'SLPM_656.02':
        return source if 0 <= source < len(rows) else None
    return next((i for i, row in enumerate(rows) if row['source'] == source), None)


def outfit_shape_source(profile, row):
    """Physical shape for a design, distinct from its catalogue row link."""
    return row.get('_shape_source', row['link_index']) if profile == 'SLPM_656.02' else row.get('model', 0)


def appearance_source(profile, cat, row):
    """II EE 0x15AABC: outfit catalogue IDs differ from saved texture banks."""
    source=row['source']
    if profile=='SLPM_656.02' and cat==17:
        if source>=1000:source-=1000
        if outfit_shape_source(profile,row)==1:source+=156
    return source

def stored_outfit_source(profile, shape, source):
    """Resolve the loader's saved-design aliases without rewriting the record.

    Koshinaka's stock judogi selector 234 opens in Edit Mode as local
    variant 3, verified against the live edit record and its Savage art.
    EE 0x10F398/0x10F408 indexes that variant at 0x3A83F8: catalogue
    source 77. The separate match loader's 234 -> 78 fallback differs.
    """
    if profile=='SLPM_656.02' and shape==2 and source==234:return 77
    return source


@lru_cache(maxsize=1)
def catalogs():
    return json.loads(Path(__file__).with_name('edit_catalog.json').read_text(encoding='utf-8'))

@lru_cache(maxsize=1)
def outfit_aliases():
    return json.loads(Path(__file__).with_name('outfit_aliases.json').read_text(encoding='utf-8'))

def category(profile, number):
    live = _live_catalogue.get()
    if live and live[0] == profile:
        return live[1].get(str(number), [])
    return catalogs().get(profile,{}).get('categories',{}).get(str(number),[])

def linked_records(profile, cat, index):
    """Follow the edit menu's explicit links, including locked reverse links."""
    result={};seen=set()
    while (cat,index) not in seen:
        seen.add((cat,index))
        rows=category(profile,cat)
        if not 0<=index<len(rows):break
        row=rows[index];result[cat]=row
        target=row['link_category']
        if target in (-1,-2):break
        cat=-target-3 if target < -2 else target
        index=row['link_index']
    return result

def entry_shape(entry):
    profile=getattr(entry,'texture_profile','')
    n=getattr(entry,'index',-1)
    base,count={'SLPM_656.02':(5565,13),'SLPM_651.76':(4011,8),'SLPM_652.06':(5968,8)}.get(profile,(0,0))
    if base<=n<base+count*130 and (n-base)%2==0:
        return (n-base)//130
    return None

def source_label(refs):
    numbers=sorted({r.entry.index for r in refs})
    ranges=[]
    for n in numbers:
        if ranges and ranges[-1][1]+1==n:ranges[-1][1]=n
        else:ranges.append([n,n])
    return ', '.join(f'file{a}.tm2' if a==b else f'file{a}.tm2–file{b}.tm2' for a,b in ranges)

def head_label(entry):
    n=getattr(entry,'texture_source_index',None)
    if getattr(entry,'texture_source_basis','')!='12-model head set' or n is None:return ''
    for profile,first,count in [('SLPM_656.02',5137,428),('SLPM_651.76',3717,239),('SLPM_652.06',5493,387)]:
        known=getattr(entry,'texture_head_profile','')
        if known and known!=profile:continue
        if first<=n<first+count:
            row=next((r for r in category(profile,0) if r['source']==n-first),None)
            if row:return f"{row['name']} · file{n}.tm2"
    return f'Allocated head · file{n}.tm2'

def outfit_shape(entry):
    profile=getattr(entry,'texture_profile','');n=getattr(entry,'index',-1)
    n=outfit_aliases().get(profile,{}).get(str(n),n)
    base={'SLPM_656.02':7255,'SLPM_651.76':9766,'SLPM_652.06':12281}.get(profile,0)
    if base and base<=n<base+2600 and (n-base)%2==0:
        return 3+(n-base)//130
    return None

def catalogue_sets(profile, defaults, variants, materials, entry):
    """Build the menu's named parts; follow links before binding the pictures."""
    from koctool.model.texture_sets import TextureSet
    from koctool.model.materials import material_mapping
    active={r.slot for r in defaults};shape=entry_shape(entry);outfit=outfit_shape(entry)
    defaults={r.slot:r for r in defaults}
    selections=[]
    for cat,slots in CATEGORY_SLOTS.items():
        if not active.intersection(slots):continue
        for index,row in enumerate(category(profile,cat)):
            linked=linked_records(profile,cat,index)
            if cat==17:
                mode=outfit_shape_source(profile,row)
                if mode<3 or (outfit is not None and mode!=outfit):continue
            elif not row['mask'] or (shape is not None and not row['mask']&(1<<shape)):
                continue
            refs={};valid=True
            for target,item in linked.items():
                source=item['source']
                if target==17:
                    source=source-1000 if profile=='SLPM_656.02' else source
                for slot in CATEGORY_SLOTS.get(target,()):
                    if slot not in active:continue
                    ref=variants.get((slot,source))
                    if ref is None:valid=False;break
                    refs[slot]=ref
            if valid and refs:
                selections.append((cat,index,row,refs))
    # Select the first allowed edit entry for each material bank. This also
    # gives trousers/judogi their own defaults instead of short-tights art.
    set_slots=set()
    for cat,index,row,refs in selections:
        primary=active.intersection(CATEGORY_SLOTS[cat])
        if primary-set_slots:
            for slot,ref in refs.items():
                if slot not in set_slots:defaults[slot]=ref
            set_slots.update(refs)
    result=[]
    for cat,index,row,refs in selections:
        pictures=tuple((refs|{s:r for s,r in defaults.items() if s not in refs})[s] for s in sorted(defaults))
        count=len(material_mapping(materials,[r.signature for r in pictures]))
        if count!=len(materials):continue
        changed=tuple(sorted(refs))
        name=f"{row['name']} · {source_label(refs.values())}"
        result.append(TextureSet(name,pictures,count,component_slots=changed,component=CATEGORY_NAMES[cat],
            variant=row['source']+1,edit_category=cat,edit_index=index,display_name=row['name']))
    return result,tuple(defaults[s] for s in sorted(defaults))
