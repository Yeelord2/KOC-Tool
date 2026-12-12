"""Separate KOC2 belt textures using the existing fitted belt model table.

The three native dispatch paths index the model byte table at EE 3A83B8
by belt ID minus one. Its 64 entries precede the gi table at EE 3A83F8.
Texture selector 17 similarly uses belt ID minus one, with a one-file stride.
New designs use a compact texture-address table and append one texture.
The copied banks from earlier projects remain supported without migration.
"""
import struct

BASE_WORD=0x230C4C
STOCK_BASE=0x3E67
STOCK_COUNT=31
CAPACITY=64
MODEL_TABLE=0x2A93B8
MARKER=b'KOCBLT01'


def texture_base(assets):
    return struct.unpack_from('<I',assets.executable,BASE_WORD)[0]


def expanded_base(assets):
    base=texture_base(assets)
    if base==STOCK_BASE:return None
    if not 16017<base or base+CAPACITY>len(assets.files):
        raise ValueError('Unrecognized belt texture bank.')
    if assets.read_file(base)!=struct.pack('<8sII',MARKER,CAPACITY,0):
        raise ValueError('Unrecognized expanded belt texture bank.')
    return base


def texture_number(assets,source):
    from koctool.model.compact_heads import enabled,BELT_MAP
    if STOCK_COUNT<source<=CAPACITY and enabled(assets.executable):
        return struct.unpack_from("<H",assets.executable,BELT_MAP+2*(source-STOCK_COUNT-1))[0]+1
    return texture_base(assets)+source


def source_ids(assets):
    values=set(range(STOCK_COUNT+1));base=expanded_base(assets)
    if base is not None:
        values.update(source for source in range(STOCK_COUNT+1,CAPACITY+1)
                      if assets.files[base+source-1].asset_type.family=='texture')
    from koctool.model.compact_heads import enabled
    if enabled(assets.executable):
        values.update(source for source in range(STOCK_COUNT+1,CAPACITY+1)
                      if texture_number(assets,source)!=texture_base(assets)+source
                      and texture_number(assets,source)<=len(assets.files)
                      and assets.files[texture_number(assets,source)-1].asset_type.family=="texture")
    return tuple(sorted(values))


def allocate(assets,index,changes,append,append_copy):
    exe=assets.executable;row=assets.category(19)[index];source=row['source']
    if source==0 or source not in source_ids(assets):raise ValueError('Select an existing belt design to copy.')
    # Check every native belt-model lookup plus its texture stride. Unknown
    # loader modifications must not silently read outside another table.
    for offset,expected in (
        (0xEE04,'3b00063c2130d400b783c690'),
        (0xF074,'3b00063c2130d000b883c690'),
        (0x102B0,'3b00063c2130de00b783c690')):
        data=bytes.fromhex(expected)
        if exe[offset:offset+len(data)]!=data:raise ValueError('This executable uses an unsupported belt model loader.')
    if struct.unpack_from('<I',exe,BASE_WORD+0x50)[0]!=1:
        raise ValueError('This executable uses an unsupported belt texture stride.')
    if any(shape>1 for shape in exe[MODEL_TABLE:MODEL_TABLE+CAPACITY]):
        raise ValueError('This executable uses an unsupported belt model table.')
    from koctool.model.compact_heads import install,BELT_MAP
    used=set(source_ids(assets))|{r['source'] for r in assets.category(19)}
    target=next((n for n in range(STOCK_COUNT+1,CAPACITY+1) if n not in used),None)
    if target is None:raise ValueError('All 0040 belt design slots are in use. Reuse an existing texture set.')
    # The native model table still owns shape selection. Only the new belt's
    # texture-address entry and its unused model-shape byte are changed.
    texture=texture_number(assets,source)
    count=max([len(assets.document.entries),*(i+1 for i in changes)])
    if count>0xffff:raise ValueError('The archive has reached its file-ID limit.')
    result=bytearray(install(exe));struct.pack_into('<H',result,BELT_MAP+2*(target-STOCK_COUNT-1),count)
    result[MODEL_TABLE+target-1]=exe[MODEL_TABLE+source-1]
    append_copy(texture)
    return target,bytes(result)
