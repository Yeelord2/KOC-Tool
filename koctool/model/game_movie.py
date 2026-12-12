"""The movies the games play behind their menus (MODE SELECT's grille, bars and bolts are a frame of \\DATA\\2GREEN.PSS
on Green, \\DATA\\MODESEL.PSS on Red: an MPEG-2 stream the game composites under the menu's layout at VRAM 2FC0) —
one frame decoded from the project's disc for Game Text's screens (the user, 2026-10-26: "BACKGROUNDS ARE MISSING.
I NEED PROPER RECREATIONS"; "Show me when the backgrounds are in"), kept in the label cache by the disc file.

    picture = game_movie.frame(iso_path, '2GREEN.PSS', 180)   # RGB 640 x 448, or None (no decoder, no such file)
"""
import io
import os
import tempfile
from pathlib import Path


def _cache_path(iso_path, name, index):
    try:
        stat = os.stat(iso_path)
        key = f'{Path(iso_path).name}-{stat.st_size}-{int(stat.st_mtime)}'
    except OSError:
        return None
    base = Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()) / 'KOCTool' / 'label-cache'
    return base / f'movie-{name}-{index}-{key}.png'


def _file(tree, name):
    for child in tree.children:
        if child.is_directory:
            found = _file(child, name)
            if found is not None:
                return found
        elif child.name.upper().split(';')[0] == name.upper():
            return child
    return None


def frame(iso_path, name, index):
    """Frame ``index`` of the movie ``name`` on the disc ``iso_path`` (RGB), or None."""
    from PIL import Image
    cache = _cache_path(iso_path, name, index)
    if cache is not None and cache.exists():
        try:
            return Image.open(cache).convert('RGB')
        except OSError:
            pass
    try:
        import av
        from koctool.iso.reader import PS2ISOReader
    except ImportError:
        return None
    reader = PS2ISOReader(iso_path)
    try:
        reader.open()
        entry = _file(reader.get_file_tree(), name)
        if entry is None:
            return None
        data = reader.extract_file_to_memory(entry)
    except Exception:
        return None
    finally:
        reader.close()
    picture = None
    try:
        with av.open(io.BytesIO(data), format='mpeg') as container:
            video = next((s for s in container.streams if s.type == 'video'), None)
            if video is None:
                return None
            for n, decoded in enumerate(container.decode(video)):
                if n == index:
                    picture = decoded.to_image().convert('RGB')
                    break
    except Exception:
        return None
    if picture is not None and cache is not None:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            picture.save(cache)
        except OSError:
            pass
    return picture
