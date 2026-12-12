"""Verified animation conversion with a separate, atomically written output."""
import os
from pathlib import Path
import tempfile
from koctool.codecs.motion import convert_motion

ANIMATION_FORMATS={'red':'KOC Red','green':'KOC Green','koc2':'KOC2'}


def convert_animation_file(source,output,source_format,target_format):
    if source_format not in ANIMATION_FORMATS or target_format not in ANIMATION_FORMATS:
        raise ValueError('Choose the source and destination KOC games.')
    source,output=Path(source),Path(output)
    if source.resolve()==output.resolve():raise ValueError('Choose a separate output file.')
    raw,info=convert_motion(source.read_bytes(),source_legacy=source_format!='koc2',target_legacy=target_format!='koc2')
    temporary=None
    try:
        with tempfile.NamedTemporaryFile(dir=output.parent,prefix=output.name+'.',suffix='.tmp',delete=False) as f:
            temporary=Path(f.name);f.write(raw)
        os.replace(temporary,output)
    finally:
        if temporary is not None and temporary.exists():temporary.unlink()
    return info
