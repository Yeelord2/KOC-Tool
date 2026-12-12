"""Resolve the II model archive's companion texture archive on demand."""
from koctool.archive.file_ids import format_file_id
from pathlib import Path
from types import SimpleNamespace
from koctool.archive.archive_injection import ArchivePlan, parse_archive
from koctool.archive.catalog_cache import index_cached
from koctool.archive.catalog import classify
from koctool.codecs.LZSS import decompress_comp


def related_texture_loader(archive):
    """Capture the current project baseline on Tk's thread; return background work."""
    name = archive.iso_file_path or archive.archive_path or ''
    if not name.upper().endswith('KC2FIRE.001'):
        return None
    sibling = name[:-3] + '000'
    app = archive.main_app
    edit = getattr(app, 'archive_edits', {}).get(sibling)
    replacements = dict(edit.replacements) if edit else {}
    source = getattr(app, 'replaced_files', {}).get(sibling) if archive.iso_file_path else sibling
    if not archive.iso_file_path and not Path(sibling).is_file():
        return None
    reader = getattr(app, 'iso_reader', None)
    iso_entry = None
    if not source and not edit and reader:
        iso_entry, _ = app._find_file_with_record_offset(sibling)
    if not edit and not source and iso_entry is None:
        return None
    def load():
        if edit:
            document = edit.base
        else:
            data = source.to_bytes() if isinstance(source, ArchivePlan) else Path(source).read_bytes() if source else reader.extract_file_to_memory(iso_entry)
            document = parse_archive(data, 'koc2')
        rows = index_cached(document, 'KC2FIRE.000')
        entries = []
        for row, record in zip(rows, document.entries):
            replacement = replacements.get(row.index)
            info = row.info
            if replacement:
                raw, allocation, compressed = replacement.data, replacement.uncomp_size, replacement.comp_flag
                decoded = decompress_comp(raw, max_output_size=allocation) if compressed else raw[:allocation]
                info = classify(decoded, name=replacement.filename)
            elif info.family in ('texture', 'image'):
                raw = bytes(document.data[record.offset:record.offset+record.block_size])
                allocation, compressed = record.uncomp_size, record.comp_flag
            else:
                continue
            if info.family in ('texture', 'image'):
                entries.append(SimpleNamespace(index=row.index+1, data=raw, block_size=len(raw), uncomp_size=allocation,
                    comp_flag=compressed, ext=info.extension, group=row.group,
                    filename=f'KC2FIRE.000 / file{format_file_id(row.index+1)}{info.extension}', asset_type=info))
        return entries
    return load
