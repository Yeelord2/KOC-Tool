"""KOC2 head capabilities and palette flags, including saved appearance copies."""
import struct
from koctool.model.edit_text_catalogue import TextRef

MASK = 0x11


def head_glasses_refs(assets, head):
    """References shared by all fits and both catalogue uses of a II head."""
    if assets.profile != 'SLPM_656.02':return ()
    text=assets.text
    revision=(id(text.document),tuple((n,id(v)) for n,v in sorted(text.replacements.items())))
    cached=getattr(assets,'_head_glasses_records',None)
    if cached is None or cached[0]!=revision:
        from koctool.model.wrestler_records import WrestlerRecords
        records=WrestlerRecords(assets);by_head={}
        for row in records.rows:
            # Inspect stored bytes, not a mode's effective appearance inherited
            # from the regular roster. Only that physical owner needs a patch.
            data=text.read(row.appearance.file)
            for slot,pos in enumerate((6,0x4C)):
                source=struct.unpack_from('<H',data,row.appearance.offset+pos)[0]
                ref=TextRef('saved_head_glasses',row.appearance.file,row.appearance.offset,slot,source)
                by_head.setdefault(source,set()).add(ref)
        cached=(revision,by_head);assets._head_glasses_records=cached
    refs=[TextRef('part_head_glasses',text.number,i,extra=cat)
          for cat in (0,15) for i,row in enumerate(assets.category(cat)) if row['source']==head]
    refs.extend(sorted(cached[1].get(head,()),key=lambda r:(r.file,r.index,r.size)))
    return tuple(refs)



def head_palette_refs(assets, head):
    """Only the hair/mask bits cached in existing wearers of this head."""
    return tuple(TextRef('saved_head_palette',r.file,r.index,r.size,r.extra)
                 for r in head_glasses_refs(assets,head) if r.kind=='saved_head_glasses')


def _saved_offsets(ref, data):
    if ref.size not in (0, 1):raise ValueError('Invalid saved head slot.')
    if ref.index < 0 or ref.index + 0x70 > len(data):
        raise ValueError('The saved head appearance is outside its wrestler database. Reload before importing.')
    return ref.index + (6 if ref.size == 0 else 0x4C), ref.index + (0x6A if ref.size == 0 else 0x6C)


def saved_head_default(catalogue, baseline, ref):
    """Resolve a physical appearance against its roster creation baseline.

    Adding a II descriptor shifts every packed record by 64 bytes; added
    wrestlers/attires also have no record in the original ISO. Their creation
    snapshot supplies the defaults. Packed record indices remain stable, so
    translate the appearance offset if the descriptor block sizes differ.
    Catalogue capability fallback still uses the head's original/added default.
    """
    from dataclasses import replace
    from types import SimpleNamespace
    from koctool.model.wrestler_additions import defaults, SIZE
    current = catalogue.source.read(ref.file)
    original = defaults(catalogue.source, ref.file)
    if len(current) < 16 or len(original) < 16:
        raise ValueError('Truncated wrestler database while reading head defaults.')
    count, total = struct.unpack_from('<2I', current)
    base_count, base_total = struct.unpack_from('<2I', original)
    if 16 + count * 64 + total * SIZE != len(current) or 16 + base_count * 64 + base_total * SIZE != len(original):
        raise ValueError('Invalid wrestler database while reading head defaults.')
    relative = ref.index - (16 + count * 64 + 0xA8)
    if relative < 0 or relative % SIZE or relative // SIZE >= total:
        raise ValueError('The saved head reference does not identify a wrestler appearance.')
    if relative // SIZE >= base_total:
        raise ValueError('Missing creation default for this added wrestler appearance.')
    translated = replace(ref, index=16 + base_count * 64 + 0xA8 + relative)
    source = SimpleNamespace(read=lambda number: original if number == ref.file else baseline.source.read(number))
    return read_glasses(SimpleNamespace(assets=baseline.assets, source=source), translated)


def read_glasses(catalogue, ref):
    """Read the requested capability bits, never the user's on/off selection."""
    mask=6 if ref.kind=='saved_head_palette' else MASK
    if ref.kind=='part_head_glasses':
        pos=catalogue.assets.category(ref.extra)[ref.index]['offset']+30
    else:
        data=catalogue.source.read(ref.file)
        head_pos,pos=_saved_offsets(ref,data)
        source=struct.unpack_from('<H',data,head_pos)[0]
        if source!=ref.extra:
            # An appearance may originally have worn a different head.
            # Reset this imported model to its own baseline capability.
            rows=catalogue.assets.category(0 if ref.size==0 else 15)
            return next((r['head_flags']&mask for r in rows if r['source']==ref.extra),0)
    return struct.unpack_from('<H',catalogue.source.read(ref.file),pos)[0]&mask


def write_glasses(catalogue, ref, value, data):
    mask=6 if ref.kind=='saved_head_palette' else MASK
    if not catalogue.modern or not isinstance(value,int) or value<0 or value&~mask:
        raise ValueError('Invalid KOC2 head capability flags.')
    if ref.kind=='part_head_glasses':
        if ref.extra not in (0,15):raise ValueError('Sunglasses capability requires a head.')
        pos=catalogue.assets.category(ref.extra)[ref.index]['offset']+30
    else:
        head_pos,pos=_saved_offsets(ref,data)
        source=struct.unpack_from('<H',data,head_pos)[0]
        if source!=ref.extra:raise ValueError('The saved appearance now uses another head. Reload before importing.')
    output=bytearray(data);old=struct.unpack_from('<H',data,pos)[0]
    struct.pack_into('<H',output,pos,(old&~mask)|value)
    return bytes(output)


def imported_head_glasses(target, source, source_head, target_head):
    """Model imports into II carry their native accessory layout capability."""
    if target.profile!='SLPM_656.02':return {}
    row=next((r for r in source.category(0) if r['source']==source_head),None)
    if row is None:raise ValueError('The source head has no capability record.')
    flags=row['head_flags']
    if source.profile=='SLPM_656.02':
        value=flags&MASK
    else:
        # Legacy 0x100 and 0x1000 both enable ordinary glasses. II bit 0
        # drives their frame/lens alpha; bit 4 is a different accessory ramp.
        value=int(bool(flags&0x1100))
        if value:
            from threading import Event
            from koctool.model.edit_mode import PROFILES
            from koctool.model.head_layers import head_layer_roles
            _,scene,materials,_=source._model(PROFILES[source.profile][1]+12*source_head+1,Event())
            roles=head_layer_roles(materials,scene['blocks'],scene['geometry_cache'],head=True)
            # Some legacy animal rows claim 0x100 but have no glasses mesh.
            value=int('Glasses' in roles.values())
    return {ref:value for ref in head_glasses_refs(target,target_head)}
