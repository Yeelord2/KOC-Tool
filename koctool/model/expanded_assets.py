"""Append-only asset allocation using each game's native file arithmetic.

Body IDs may address later archive groups; no original bank moves. New heads
use compact twelve-model/one-texture groups. Older expanded head banks remain
readable without changing their IDs or stored assets.
"""
from koctool.model.edit_catalog import outfit_shape_source
import copy
import struct
from dataclasses import replace
from koctool.archive.archive_injection import prepare_replacement,build_archive
from koctool.model.body_textures import body_tables
from koctool.model.edit_catalog import CATEGORY_SLOTS,appearance_source

HEAD_TEXTURE_BASE=0x230C08


def profile_files(assets):
    from koctool.model.edit_mode import PROFILES
    values=list(PROFILES[assets.profile])
    if assets.profile=='SLPM_656.02' and len(assets.executable)>HEAD_TEXTURE_BASE+4:
        values[2]=struct.unpack_from('<I',assets.executable,HEAD_TEXTURE_BASE)[0]+1
    return tuple(values)


def head_sources(assets):
    from koctool.model.edit_mode import HEAD_COUNTS
    result=set(range(HEAD_COUNTS[assets.profile]))
    if assets.profile in HEAD_COUNTS:
        from koctool.model.compact_heads import files,FIRST_ID,MAX_ID,enabled
        if assets.profile=='SLPM_656.02':compact=enabled(assets.executable)
        else:
            from koctool.model import legacy_compact_heads as legacy
            FIRST_ID=legacy.SPECS[assets.profile][0];MAX_ID=legacy.MAX_ID;compact=legacy.enabled(assets.executable,assets.profile)
        for cat in (0,15):
            for row in assets.category(cat):
                value=row['source']
                if (value>=FIRST_ID and not compact) or not 0<=value<=MAX_ID:continue
                first,texture=files(assets,value)
                if (first+11<=len(assets.files) and texture<=len(assets.files)
                        and assets.files[first-1].asset_type.family=='model'
                        and assets.files[texture-1].asset_type.family=='texture'):result.add(value)
    return tuple(sorted(result))


def bank_sources(assets,bank):
    result=set(range(bank['count']))
    for cat,slots in CATEGORY_SLOTS.items():
        if not set(slots)&set(bank['slots']):continue
        for row in assets.category(cat):
            source=appearance_source(assets.profile,cat,row)
            if cat==17 and outfit_shape_source(assets.profile,row)<3:continue
            first=bank['base']+bank['stride']*source
            if source>=bank['count'] and first>body_tables()[assets.profile]['archive_count'] and first+bank['stride']-1<=len(assets.files):result.add(source)
    # Entrance T-shirts share the chest bank.
    if bank['selector']==(2 if assets.profile=='SLPM_656.02' else 1):
        for row in assets.category(17):
            source=appearance_source(assets.profile,17,row)
            if outfit_shape_source(assets.profile,row)==1 and bank['base']+bank['stride']*(source+1)-1<=len(assets.files):result.add(source)
    return tuple(sorted(result))


def annotate_heads(assets):
    if not assets.text:return
    from koctool.model.compact_heads import files
    for source in head_sources(assets):
        first,texture=files(assets,source)
        for number in range(first,first+12):
            if number>len(assets.files):continue
            entry=assets.files[number-1]
            if entry.asset_type.family!='model':continue
            entry.texture_source_index=texture
            entry.texture_source_basis='12-model head set';entry.texture_head_profile=assets.profile


def allocate_set(assets,cat,index):
    """Return a candidate snapshot and private source ID, without installation."""
    modern=assets.profile=='SLPM_656.02'
    if not modern and cat not in (0,15,*CATEGORY_SLOTS):raise ValueError('This category needs a verified native asset extension.')
    changes=dict(assets.replacements);exe=assets.executable
    from koctool.model.compact_heads import validate
    if modern:validate(exe)

    count=max([len(assets.document.entries),*(i+1 for i in changes)])
    def append(data,*,group=1,ext='.bin'):
        nonlocal count
        if count>0xffff:raise ValueError('The archive has reached its four-character file-ID limit.')
        prepared=prepare_replacement(assets.document,count,data,'Compress' if data else 'Store uncompressed','New part asset',assets.game)
        changes[count]=replace(prepared,asset_data=data,filename=f'file{count:04X}{ext}',append_group=group)
        count+=1;return count
    def append_copy(number,*,group=1,ext='.tm2',creation=True):
        nonlocal count
        if count>0xffff:raise ValueError('The archive has reached its file-ID limit.')
        entry=assets.files[number-1]
        mode='Already compressed' if entry.comp_flag else 'Store uncompressed'
        data=entry.data
        if not entry.comp_flag:data=data[:entry.uncomp_size]
        prepared=prepare_replacement(assets.document,count,data,mode,'New part asset',assets.game)
        changes[count]=replace(prepared,filename=f'file{count:04X}{ext}',append_group=group,creation=(prepared.data,prepared.uncomp_size,prepared.comp_flag) if creation else (),copy_from=number-1 if number<=len(assets.document.entries) and number-1 not in assets.replacements else None)
        count+=1
    row=assets.category(cat)[index]
    if cat in (0,15):
        from koctool.model.compact_heads import install,files,MAX_ID
        if not modern:
            from koctool.model.legacy_compact_heads import install as legacy_install,MAX_ID
        if count>MAX_ID:raise ValueError('The archive has no room for another complete head set.')
        first,texture=files(assets,row['source'])
        if row['source'] not in head_sources(assets):raise ValueError('Choose an allocated head set.')
        source=count
        exe=install(exe) if modern else legacy_install(exe,assets.profile)
        for fit in range(12):append_copy(first+fit,ext='.mdl')
        append_copy(texture)
    elif cat==19:
        from koctool.model.expanded_belts import allocate
        source,exe=allocate(assets,index,changes,append,append_copy)
    elif cat in CATEGORY_SLOTS:
        shape=outfit_shape_source(assets.profile,row) if cat==17 else None
        if cat==17 and shape in (0,2):raise ValueError('This entrance shape uses a fixed texture mapping. Choose another shape.')
        slot=0 if cat==17 and shape==1 else CATEGORY_SLOTS[cat][0]
        bank=next(g for g in body_tables()[assets.profile]['groups'] if slot in g['slots'])
        # Native bases below are one-based; align the next zero-based entry
        # to its bank's stride before deriving the new catalogue selector.
        base=bank['base']-1;stride=bank['stride']
        table=HEAD_TEXTURE_BASE if modern else int(body_tables()[assets.profile]['source_table'],16)-0xFF000
        if struct.unpack_from('<I',exe,table+bank['selector']*4)[0]!=base:raise ValueError('This executable uses a different texture bank. No files were added.')
        while (count-base)%stride:append(b'')
        source=(count-base)//stride
        previous=appearance_source(assets.profile,cat,row)
        for offset in range(stride):
            number=bank['base']+stride*previous+offset
            append_copy(number,group=assets.files[number-1].flag1)
        if cat==17 and modern:
            source=source-156 if shape==1 else source
            if shape!=1 or source>=1000:source+=1000
    else:raise ValueError('Private model/texture sets are supported for heads, clothing and entrance attire.')
    if not 0<=source<(0xffff if modern else 0x7fff):raise ValueError('The new texture-set ID is outside the native field range.')
    # A parse/build validation checks new groups and all replacement payloads.
    plan=build_archive(assets.document,changes,assets.game)
    candidate=copy.copy(assets);candidate.executable=exe;candidate._scenes=__import__('collections').OrderedDict()
    candidate.palette_engine=copy.copy(assets.palette_engine);candidate.palette_engine.exe=exe
    candidate.install(changes)
    return candidate,source,changes,plan,exe


def is_added(assets,cat,index):
    if assets.text is None or index is None or not 0<=index<len(assets.category(cat)):return False
    row=assets.category(cat)[index]
    identity=row.get('_original_index',index)
    return any(c==cat and i==identity for c,i,record,name in getattr(assets.text.replacements.get(assets.text.number-1),'added_parts',()))
