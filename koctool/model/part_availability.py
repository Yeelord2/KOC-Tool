"""Individual KOC II catalogue availability; never rewrites neighbouring rows."""
from functools import lru_cache
from pathlib import Path
import json
import struct
from koctool.model.edit_text_catalogue import TextRef

SHAPES = (
    ('Normal', '通常'), ('Judogi', '柔道着'), ('Flared trousers', 'パンタロン'),
    ('Ninja', '忍者'), ('Monpe trousers', 'もんぺ'), ('Tucked jeans', 'ジーンズイン'),
    ('Tracksuit', 'ジャージ'), ('Trunks', 'トランクス'), ('President suit', '社長スーツ'),
    ('Kero', 'ケロ'), ('Kihara', '木原'), ('Shape 11 (unnamed)', '形状１１（名称なし）'),
)
HELP = ('Enabled: checked = Available; empty = Hidden; square = Unlockable. '
        'Click to cycle Available, Unlockable and Hidden; compatibility is retained.\n'
        'Body shape means the normal body or a special attire model, such as a judogi or suit; it is not height or muscular build. '
        'Each checked mask bit allows one shape. 0x0000 allows none; 0x0FFF allows all 12 native shapes. It does not create missing assets '
        'or remove linked-part and entrance-shape requirements.\n'
        'Availability is an index, not a bitmask: 0/1 = available, 2 = hidden, '
        '3 = reserved/hidden, other values = a game-controlled unlock. A zero mask is Hidden regardless of the flag. Reset restores the ISO value.')

def refs(catalogue,cat,index):
    return tuple(TextRef(kind,catalogue.source.number,index,extra=cat)
                 for kind in ('part_mask','part_availability'))

def read_field(catalogue,ref):
    p=catalogue.assets.category(ref.extra)[ref.index]['offset']
    return struct.unpack_from('<H',catalogue.source.read(ref.file),p+((8 if ref.kind=='part_mask' else 26) if catalogue.modern else (52 if ref.kind=='part_mask' else 50)))[0]

def write_field(catalogue,ref,value,data):
    if type(value) is not int or not 0<=value<=0xffff:
        raise ValueError('Invalid native availability field.')
    if ref.file!=catalogue.source.number:raise ValueError('Availability must belong to the part catalogue.')
    from koctool.model.availability_values import valid_flag
    if ref.kind=='part_availability' and not valid_flag(catalogue.assets.profile,value,existing=(catalogue.read(ref),catalogue.default(ref))):
        raise ValueError('Choose a known availability value for this entry.')
    p=catalogue.assets.category(ref.extra)[ref.index]['offset']
    result=bytearray(data);struct.pack_into('<H',result,p+((8 if ref.kind=='part_mask' else 26) if catalogue.modern else (52 if ref.kind=='part_mask' else 50)),value)
    return bytes(result)

def hidden_flag(modern=True):return 2 if modern else 0xFFFF

def state(mask,flag,modern=True):
    # Legacy gates load a signed halfword: negative IDs always return false.
    hidden=flag in (2,3) if modern else bool(flag&0x8000) or flag==2
    return 0 if not mask or hidden else 1 if flag in (0,1) else -1

def mark(mask,flag,modern=True):return {0:'☐',1:'☑',-1:'▣'}[state(mask,flag,modern)]

def flag_label(flag,modern=True):
    return {0:'Hidden',1:'Available',-1:'Unlockable'}[state(1,flag,modern)]

def mask_text(mask,flag,modern=True):
    label={0:'Hidden',1:'Available',-1:'Unlockable'}[state(mask,flag,modern)]
    return f'0x{mask:04X} · {label} ({flag:04X})'

@lru_cache(maxsize=1)
def mask_defaults():
    return {(cat,source,occurrence):mask for cat,source,occurrence,mask in
            json.loads(Path(__file__).with_name('part_mask_defaults.json').read_text(encoding='utf-8'))}

def suggested_mask(catalogue,cat,index):
    from koctool.model.head_order import identities
    row=catalogue.assets.category(cat)[index]
    if cat in (0,15):return 0x0fff if catalogue.modern else 0xff
    if not catalogue.modern:
        # Only suggest a mask from this exact native source/model family.
        masks={r['mask'] for r in catalogue.assets.category(cat) if r['mask'] and r['source']==row['source'] and r.get('model')==row.get('model')}
        if len(masks)==1:return next(iter(masks))
        # Red/Green have eight body shapes. Keep private announcer pieces
        # on Normal; their II-only special body models do not exist here.
        if cat in (16,17):return 0xB5
        if cat>=18 or cat in (9,10,14):return 0xFF
        if cat in (12,13) and row['source']==0xAB:return 0x0004
        return 1
    return mask_defaults().get((cat,*identities(catalogue.assets.category(cat))[index]),0)

def protected(cat,row,modern=True):return modern and cat==23 and 310<=row['source']<=335

def needs_head_category(catalogue,values,data):
    from koctool.model.edit_text import parse_catalog
    # Only an explicit availability/mask edit may open the hidden menu category.
    changed=[r for r in values if r.kind in ('part_mask','part_availability','part_subgroup') and r.extra in (0,15)]
    if not changed:return False
    from koctool.model import game_unlocks
    forced=game_unlocks.effective_gates(catalogue.assets.executable,catalogue.assets.profile,game_unlocks.selected(catalogue.assets.executable,catalogue.assets.profile))
    rows=parse_catalog(data)
    for ref in changed:
        row=rows[str(ref.extra)][ref.index]
        match=row if ref.extra==0 else next((r for r in rows['0'] if r['source']==row['source']),None)
        flag=struct.unpack_from('<H',data,row['offset']+26)[0]
        if match and match['subgroup']==5 and row['mask'] and (flag not in (2,3) or flag in forced):
            return True
    return False


def enabled_mask(catalogue,cat,index,mask):
    """Use the same compatibility defaults for every explicit Enable action."""
    return mask or suggested_mask(catalogue,cat,index) or 1


def compatibility_repairs(catalogue, values=None):
    """Populate compatibility independently and retain explicit visibility.

    A stock zero-mask row with flag 0/1 was hidden by its mask alone. Move
    that restriction to the availability field when restoring its mask.
    """
    values=values or {};result={}
    for cat,rows in catalogue.source.categories.items():
        cat=int(cat)
        for index,row in enumerate(rows):
            if protected(cat,row,catalogue.modern) or not row['name'].strip():continue
            maskref,flagref=refs(catalogue,cat,index)
            if not values.get(maskref,catalogue.read(maskref)):
                result[maskref]=enabled_mask(catalogue,cat,index,0)
                if flagref not in values and catalogue.read(flagref) in (0,1):
                    result[flagref]=hidden_flag(catalogue.modern)
    return result


def shape_labels(catalogue):
    """(label, English hover) for each of the 16 compatibility bits: the game's own name for the body shape (its
    Body shape list, catalogue category 4, by source ID); the bit's value where the game names none."""
    names = {}
    for row in catalogue.assets.category(4):
        names.setdefault(row['source'] & 0xFFFF, row['name'].strip())
    known = 12 if catalogue.modern else 8
    result = []
    for bit in range(16):
        english = SHAPES[bit][0].replace(' (unnamed)', '') if bit < known else None
        name = names.get(bit)
        if name:
            result.append((name, f'{english or "Body shape"} · bit {1 << bit:04X}'))
        elif english:
            result.append((f'{1 << bit:04X}', f'{english}: no name in the game · bit {1 << bit:04X}'))
        else:
            result.append((f'{1 << bit:04X}', f'Bit {bit}: not one of the game’s body shapes'))
    return tuple(result)


def compatibility_defaults(catalogue,cat,index):
    """ISO visibility with usable compatibility, including mask-only hidden rows."""
    mr,fr=refs(catalogue,cat,index);mask,flag=catalogue.default(mr),catalogue.default(fr)
    row=catalogue.assets.category(cat)[index]
    if not mask and row['name'].strip() and not protected(cat,row,catalogue.modern):
        mask=enabled_mask(catalogue,cat,index,0)
        if flag in (0,1):flag=hidden_flag(catalogue.modern)
    return {mr:mask,fr:flag}
