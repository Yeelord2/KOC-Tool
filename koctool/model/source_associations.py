"""Archive ordering relationships, separate from GS picture-slot matching."""
import json
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def scene_tables():
    return json.loads(Path(__file__).with_name('koc2_scene_tables.json').read_text(encoding='utf-8'))


def associate_sources(files):
    """Annotate validated structural candidates without claiming a roster identity.

    All three discs store head variants in a contiguous 12-model-per-texture
    section. II scene associations come from the executable's source and
    binding tables, not adjacency. Picture signatures are checked on loading.
    """
    for entry in files:
        entry.texture_source_index = None
        entry.texture_source_indices = ()
        entry.texture_source_basis = ''
        entry.texture_part_map = None
        entry.texture_mode = ''
        entry.texture_profile = ''
        entry.texture_head_profile = ''
    i = 0
    while i < len(files):
        first = i
        if files[i].asset_type.format not in ('koc1', 'koc2') or files[i].asset_type.family != 'model':
            i += 1
            continue
        while i < len(files) and files[i].asset_type.family == 'model' and files[i].asset_type.format in ('koc1', 'koc2'):
            i += 1
        end = i
        while i < len(files) and files[i].asset_type.family == 'texture' and files[i].asset_type.format in ('koc1', 'koc2'):
            i += 1
        count = i - end
        if count and end - first == 12 * count:
            for n in range(first, end):
                files[n].texture_source_index = files[end + (n-first)//12].index
                files[n].texture_source_basis = '12-model head set'
                files[n].texture_head_profile = {428:'SLPM_656.02',239:'SLPM_651.76',387:'SLPM_652.06'}.get(count,'')
    by_index = {e.index: e for e in files}
    def is_type(number, family, fmt):
        e = by_index.get(number)
        return e is not None and e.asset_type.family == family and e.asset_type.format == fmt
    # Check the archive layout before applying tables from this executable.
    if (len(files) == 7519 and is_type(3380, 'model', 'draw-int16')
            and is_type(3390, 'texture', 'koc2') and is_type(7519, 'model', 'draw-int16')):
        for table in scene_tables()['tables']:
            for model_base, texture_base in zip(table['model_bases'], table['texture_bases']):
                for offset, binding in enumerate(table['bindings']):
                    slot = binding[0] - table['texture_origin']
                    number = texture_base + slot
                    entry = by_index.get(model_base + offset)
                    if (entry and entry.asset_type.family == 'model' and 0 <= slot < 64
                            and is_type(number, 'texture', 'koc2')):
                        entry.texture_source_index = number
                        entry.texture_source_basis = f"Game {table['name'].lower()} table"
    if (len(files) >= 16017 and is_type(5137, 'texture', 'koc2')
            and is_type(7256, 'binary', 'part-map') and is_type(13413, 'texture', 'koc2')):
        for number in range(7255, 9854, 2):
            entry, companion = by_index[number], by_index[number+1]
            if entry.asset_type.family != 'model' or companion.asset_type.format != 'part-map':
                continue
            entry.texture_mode = 'koc2-outfit'
            if hasattr(companion, 'data'):
                entry.texture_part_map = (companion.data, companion.block_size, companion.uncomp_size, bool(companion.comp_flag))
    from koctool.model.body_textures import body_tables
    for serial, profile in body_tables().items():
        if len(files)<profile['archive_count'] or not all(
                is_type(group['base'],'texture',profile['format']) for group in profile['groups']):
            continue
        for entry,companion in zip(files,files[1:]):
            if entry.asset_type.family!='model' or companion.asset_type.format!='part-map':
                continue
            entry.texture_profile = serial
            entry.texture_mode = 'body-parts'
            if hasattr(companion, 'data'):
                entry.texture_part_map = (companion.data,companion.block_size,companion.uncomp_size,bool(companion.comp_flag))

    # Appended head texture banks carry a validated marker so Archive Explorer
    # can resolve them too, without a project sidecar or loaded executable.
    if len(files)>16017:
        import struct
        from koctool.viewers.ArchivePreview import preview_payload
        for marker in files[16017:]:
            if not getattr(marker,'data',None) or not 0<marker.uncomp_size<=128 or marker.asset_type.family!='binary':continue
            data=preview_payload(marker.data,marker.block_size,marker.uncomp_size,bool(marker.comp_flag))
            if len(data)!=16 or data[:8]!=b'KOCHDT01':continue
            capacity=struct.unpack_from('<I',data,8)[0];base=marker.index+1
            if not 428<=capacity<=5461 or base+capacity-1>len(files):continue
            for source in range(min(capacity,len(files)//12)):
                texture=by_index.get(base+source)
                models=[by_index.get(1+12*source+fit) for fit in range(12)]
                if texture is None or texture.asset_type.family!='texture' or any(m is None or m.asset_type.family!='model' or m.asset_type.format!='koc2' for m in models):continue
                for model in models:
                    model.texture_source_index=texture.index;model.texture_source_basis='12-model head set';model.texture_head_profile='SLPM_656.02'

    # Compact heads are twelve consecutive new fitted models immediately
    # followed by their texture. This also handles adjacency to an older
    # appended model block, where the maximal model run exceeds twelve.
    for pos in range(16029,len(files)):
        texture=files[pos];models=files[pos-12:pos]
        if (texture.asset_type.family=='texture' and texture.asset_type.format=='koc2'
                and all(m.asset_type.family=='model' and m.asset_type.format=='koc2' for m in models)):
            for model in models:
                model.texture_source_index=texture.index;model.texture_source_basis='12-model head set';model.texture_head_profile='SLPM_656.02'

    # Legacy appended heads use the same compact twelve-model layout.
    # Identify the disc from its original head-bank boundary, not the enlarged count.
    for serial,minimum,head_texture in (('SLPM_651.76',13449,3717),('SLPM_652.06',16518,5493)):
        if len(files)<minimum or not is_type(head_texture,'texture','koc1') or not is_type(head_texture-1,'model','koc1'):continue
        for pos in range(minimum+12,len(files)):
            texture=files[pos];models=files[pos-12:pos]
            if texture.asset_type.family=='texture' and texture.asset_type.format=='koc1' and all(m.asset_type.family=='model' and m.asset_type.format=='koc1' for m in models):
                for model in models:
                    model.texture_source_index=texture.index;model.texture_source_basis='12-model head set';model.texture_head_profile=serial
