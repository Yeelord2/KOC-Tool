"""Resolve actual artwork, not catalogue row positions. Leave existing slots untouched."""
import struct
from hashlib import sha256
from koctool.model.body_textures import body_tables
from koctool.model.compact_heads import files as head_files
from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source, outfit_shape_source
from koctool.model.edit_presets import II_FIELDS, OLD_FIELDS, short
from koctool.model.edit_text_catalogue import EditTextCatalogue
from koctool.model.expanded_assets import allocate_set, head_sources, bank_sources
from koctool.model.expanded_belts import MODEL_TABLE, texture_number, source_ids
from koctool.model.part_additions import clone_record
from koctool.model.wrestler_import_assets import AppearanceTransfer
from koctool.model.wrestler_records import MODERN


def slots(edit,rows):
    modern = edit.game == MODERN
    for r in rows if modern else rows[3:7]:
        base = 0xA8 if modern else 0
        for p in ((6,0x4C) if modern else (0,0x18)):
            yield r,base+p,0,0,short(r,base+p)
        if modern and r[base+0x68]:
            yield r,base+0x68,19,0,r[base+0x68]
        for cat,pos in (II_FIELDS if modern else OLD_FIELDS).items():
            shape = short(r,base+(0x52 if modern else 0x1A)) if cat==17 else 0
            if cat==17 and shape in (0,2):
                continue  # fixed, game-defined selectors (none / judogi)
            yield r,base+pos,cat,shape,short(r,base+pos)


def bank(a,cat,shape):
    slot = 0 if cat==17 and shape==1 else CATEGORY_SLOTS[cat][0]
    return next(b for b in body_tables()[a.profile]['groups'] if slot in b['slots'])


def numbers(a,cat,shape,code):
    if cat==0:
        first,tex = head_files(a,code)
        return [*range(first,first+12),tex]
    if cat==19:
        return [texture_number(a,code)]
    b = bank(a,cat,shape)
    start = b['base']+code*b['stride']-b['slots'][0]
    used = range(4) if cat==17 and shape==1 else CATEGORY_SLOTS[cat]
    return [start+s for s in used]


def catalog(a,cat,shape):
    return [(i,r) for i,r in enumerate(a.category(cat))
            if cat!=17 or outfit_shape_source(a.profile,r)==shape]


def collect(edit,a,context):
    for _,_,cat,shape,code in slots(edit,edit.records):
        tag = f'{cat}/{shape}/{code}'
        if tag in edit.parts:
            continue
        context.check()
        row = next((r for _,r in catalog(a,cat,shape) if appearance_source(a.profile,cat,r)==code),None)
        meta = ''
        if row:
            pos = row['offset']
            meta = a.text.data[pos:pos+(32 if a.profile==MODERN else 64)].hex()
        ids = numbers(a,cat,shape,code)
        if any(n<1 or n>len(a.files) for n in ids):
            raise ValueError(f'Part {tag} points outside the game archive.')
        edit.parts[tag] = dict(name=(row or {}).get('name') or f'Part {code:04X}',meta=meta,
                               belt=a.executable[MODEL_TABLE+code-1] if cat==19 else 0,
                               files=[edit.store(a.read_file(n)) for n in ids])


def append(a,cat,shape,template,name,meta,raw):
    from koctool.codecs.koc_assets import parse_texture, parse_model
    for i,data in enumerate(raw):
        parser = parse_model if cat==0 and i<12 else parse_texture
        if parser(data).format != a.game:
            raise ValueError(f'{name} uses incompatible artwork.')
    a,stored,_,_,_ = allocate_set(a,cat,template)
    for group in ((0,15) if cat==0 else (cat,)):
        c = EditTextCatalogue(a)
        row = bytearray(clone_record(c,group,template if group==cat else 0,stored))
        if meta:
            if c.modern:
                if short(meta,8):
                    row[8:10] = meta[8:10]
                row[14:26] = meta[14:26]
                if group in (0,15):
                    row[30:32] = meta[30:32]
            else:
                row[44:50] = meta[44:50]
                if short(meta,52):
                    row[52:54] = meta[52:54]
        if not c.modern and group==15:
            struct.pack_into('<I',row,32,len(a.category(0))-1)
        changes,_,_ = c.stage_many({},add_records=[(group,bytes(row),name)])
        a.text.install(changes)
        a._allowed_cache = {}
    code = appearance_source(a.profile,cat,a.category(cat)[-1])
    dest = numbers(a,cat,shape,code)
    if any(n<=len(a.document.entries) for n in dest):
        raise ValueError('A new part did not receive private storage.')
    AppearanceTransfer(a,a,None).stage_assets(dict(zip(dest,raw,strict=True)))
    return a,code


def fingerprint(raw, model):
    """Strip only archive padding verified by the native readers.

    Keep the full TIM2 headers, including custom hair maps, along with the
    indexed pixels and palettes. All twelve fitted MDLs must match a head.
    """
    from koctool.codecs.LZSS import mdl_payload_size
    from koctool.codecs.koc_assets import parse_texture
    if model:
        end = mdl_payload_size(raw)
    else:
        try:
            end = parse_texture(raw).payload_size
        except ValueError:
            # Some native slots contain placeholders. Only reuse exact bytes.
            end = len(raw)
    return sha256(memoryview(raw)[:end]).digest()


def resolve(edit, a, cat, shape, code, context, assets, cache):
    info = edit.parts.get(f'{cat}/{shape}/{code}')
    if not isinstance(info,dict) or not isinstance(info.get('files'),list) or not isinstance(info.get('name'),str):
        raise ValueError(f'Missing artwork for part {code:04X}.')
    name = info['name']
    ids = info['files']
    meta = bytes.fromhex(info.get('meta',''))
    if (meta and len(meta)!=(32 if a.profile==MODERN else 64) or
            not all(isinstance(h,str) and h in edit.blobs for h in ids)):
        raise ValueError('Incomplete part data.')
    if not isinstance(info.get('belt'), int):
        raise ValueError('Invalid belt model.')
    wanted = tuple(fingerprint(edit.blobs[h], cat == 0 and i < 12)
                   for i,h in enumerate(ids))
    key = (cat, shape, info['belt'] if cat == 19 else None, wanted)
    if key in assets.parts:
        return a, assets.parts[key]
    if cat==0:
        valid = head_sources(a)
    elif cat==19:
        valid = [v for v in source_ids(a) if v and a.executable[MODEL_TABLE+v-1]==info.get('belt')]
    else:
        valid = bank_sources(a,bank(a,cat,shape))
    choices = catalog(a,cat,shape)
    if cat==19:
        choices = [(i,r) for i,r in choices if r['source'] in valid]
    known = {appearance_source(a.profile,cat,r) for _,r in choices}
    if cat == 0:
        known.update(r['source'] for r in a.category(15))

    def matches(ns):
        for i, n in enumerate(ns):
            is_model = cat == 0 and i < 12
            ref = (is_model, n)
            if ref not in cache:
                cache[ref] = fingerprint(a.read_file(n), is_model)
            if cache[ref] != wanted[i]:
                return False
        return True

    for v in sorted(valid,key=lambda n:(n!=code,n)):
        context.check()
        if v!=code and v not in known:
            continue
        ns = numbers(a,cat,shape,v)
        if len(ids)!=len(ns):
            raise ValueError('Wrong number of files in an appearance part.')
        if matches(ns):
            return a,v
    if not choices or not meta:
        raise ValueError(f'{name} requires a compatible part in the destination game.')
    assets.require_new('part', name)
    a, new = append(a,cat,shape,choices[0][0],name,meta,[edit.blobs[h] for h in ids])
    assets.parts[key] = new
    return a, new


def install(edit, a, rows, context, assets):
    mapping, cache = {}, {}
    for row,pos,cat,shape,code in slots(edit,rows):
        key = cat,shape,code
        if key not in mapping:
            context.progress(f'Matching part set {len(mapping)+1} of {len(edit.parts)}…')
            a,mapping[key] = resolve(edit,a,*key,context,assets,cache)
        struct.pack_into('<B' if cat==19 else '<H',row,pos,mapping[key])
    return a
