"""Persistent build destinations, independent of the source disc."""
from pathlib import Path


def default_output_iso(source_iso):
    if not source_iso:return ''
    source=Path(source_iso).expanduser().resolve()
    return str(source.with_name(source.stem+'_modified.iso'))


def resolve_output_iso(value,source_iso,project_path=None):
    if not isinstance(value,str) or not value.strip():
        raise ValueError('Enter an Output ISO path.')
    value=value.strip()
    if value.endswith(('/',chr(92))):
        raise ValueError('The Output ISO must include a filename.')
    output=Path(value).expanduser()
    if not output.suffix:output=output.with_suffix('.iso')
    if output.suffix.lower()!='.iso':
        raise ValueError('The Output ISO filename must end in .iso.')
    if not output.is_absolute():
        base=Path(project_path or source_iso).expanduser().resolve().parent
        output=base/output
    return str(output.resolve())
