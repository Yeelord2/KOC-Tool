"""Editable fixed hair colours for heads whose game palette is linked to skin.

Each picture records its last hair preset and the shade of each dedicated CLUT
entry. The game gets ordinary texture bytes. Editing the preset reuses those
entries and never requires reconstructing a mask from the colour on screen.
"""
import numpy as np

from koctool.codecs.koc_assets import parse_texture
from koctool.codecs.tm2 import TM2Codec


def hair_ramp(engine, value):
    from koctool.model.painted_hair_runtime import SHADE_SLOTS
    rgb = np.frombuffer(engine.ramp('hair', value), np.uint8).reshape(32, 4)[:, :3]
    return rgb[list(SHADE_SLOTS)]


def records(data):
    """Read the optional JSON representation, checking indices before use."""
    result = []
    pictures = set()
    for picture, value, pairs in data:
        pairs = tuple((slot, level) for slot, level in pairs)
        if (not isinstance(picture, int) or picture < 0 or picture in pictures
                or not isinstance(value, int) or not 0 <= value >> 8 < 10 or not 0 <= value & 255 < 9
                or len({slot for slot, _ in pairs}) != len(pairs)
                or any(not isinstance(slot, int) or not 0 <= slot < 256
                       or not isinstance(level, int) or not 0 <= level < 32 for slot, level in pairs)):
            raise ValueError('Invalid painted hair palette in the project.')
        pictures.add(picture)
        result.append((picture, value, pairs))
    return tuple(result)


def recolour(raw, mapping, value, engine):
    """Update RGB only. Offsets and indices in the mapping use GS palette order."""
    colours = hair_ramp(engine, value)
    output = bytearray(raw)
    start = 128
    pictures = parse_texture(raw).pictures
    for n, pic in enumerate(pictures):
        start += 128 + len(pic.image)
        for picture, _, entries in mapping:
            if picture == n and pic.bits_per_pixel == 8:
                for slot, level in entries:
                    offset = start + 4 * slot
                    output[offset:offset + 3] = colours[level].tobytes()
        start += 128 if pic.bits_per_pixel == 4 else len(pic.palette)
    return bytes(output)


def recover(assets, number, flags):
    """Recover older generated hair only from changed, exclusively painted entries."""
    replacement = assets.replacements.get(number - 1)
    from koctool.model.painted_hair_runtime import START, END, MAGIC, embedded_mapping, runtime
    if replacement is None:
        # A rebuilt disc can itself be opened as a project's source.
        if assets.executable[START-0xff000:END-0xff000] == runtime():
            cache = getattr(assets, '_disc_painted_hair', None)
            if cache is None:
                cache = assets._disc_painted_hair = {}
            if number not in cache:
                cache[number] = embedded_mapping(assets.read_file(number))
            return cache[number]
        return ()
    if replacement.painted_hair:
        return replacement.painted_hair
    cached = getattr(assets, '_legacy_painted_hair', None)
    if cached and cached[0] is replacement and cached[1] == flags:
        return cached[2]
    raw = assets.read_file(number)
    if MAGIC in raw and raw.startswith(b'TIM2'):
        embedded = embedded_mapping(raw)
        if embedded:
            return embedded
    from koctool.archive.file_types import decoded_entry
    from koctool.model.texture_generator import gs
    if replacement.creation:
        from koctool.viewers.ArchivePreview import preview_payload
        data, size, flag = replacement.creation
        baseline = preview_payload(data, len(data), size, bool(flag))
    elif number <= len(assets.document.entries):
        baseline = decoded_entry(assets.document, number - 1)
    else:
        return ()
    if not baseline.startswith(b'TIM2'):
        return ()
    before = parse_texture(baseline).pictures
    after = parse_texture(raw).pictures
    if len(before) != len(after):
        return ()
    codec = TM2Codec()
    def pixels(pic):
        flat = np.frombuffer(bytes(codec.deswizzle_psmt8(pic.image, pic.width, pic.height)), np.uint8)
        return gs(flat[:pic.width * pic.height].astype(int))
    result = []
    ramps = {}
    for n, (old, pic) in enumerate(zip(before, after)):
        if (pic == old or pic.bits_per_pixel != 8 or pic.picture_format in (2, 5)
                or (pic.width, pic.height, pic.picture_format, 8) !=
                   (old.width, old.height, old.picture_format, old.bits_per_pixel)):
            continue
        src, dst = pixels(old), pixels(pic)
        original = np.frombuffer(old.palette, np.uint8).reshape(256, 4)
        palette = np.frombuffer(pic.palette, np.uint8).reshape(256, 4)
        same = np.all(original[src] == palette[dst], axis=1)
        if not np.any(same & (palette[dst, 3] != 0)):
            # An unrelated head supplied as this slot's replacement cannot
            # establish which regions the older generator actually painted.
            continue
        slots = np.setdiff1d(np.unique(dst), np.unique(dst[same]))
        # Skin, any native hair, and mask ranges remain owned by the renderer.
        first_free = 192 if flags & 4 else 224 if flags & 2 else 160
        slots = [int(i) for i in slots if i >= first_free and palette[i, 3]]
        if len(slots) < 3:
            continue
        if not ramps:
            for shade in range(10):
                for colour in range(9):
                    value = shade << 8 | colour
                    ramps[value] = {rgb.tobytes(): level for level, rgb in
                                    enumerate(hair_ramp(assets.palette_engine, value)) if 3 <= level <= 28}
        candidates = []
        for value, shades in ramps.items():
            pairs = tuple((i, shades[palette[i, :3].tobytes()]) for i in slots if palette[i, :3].tobytes() in shades)
            score = len({level for _, level in pairs})
            if score >= 3:
                candidates.append((score, value, pairs))
        if candidates:
            best = max(score for score, _, _ in candidates)
            winners = [(value, pairs) for score, value, pairs in candidates if score == best]
            if len({pairs for _, pairs in winners}) == 1:
                value, pairs = winners[0]
                result.append((n, value, pairs))
    mapping = tuple(result)
    assets._legacy_painted_hair = replacement, flags, mapping
    return mapping


def changed_texture(assets, cat, index, value):
    if (assets.profile != 'SLPM_656.02' or cat not in (0, 15) or value is None
            or value >> 8 >= 10 or value & 255 >= 9):
        return None
    from koctool.model.compact_heads import files
    row = assets.category(cat)[index]
    _, number = files(assets, row['source'])
    mapping = recover(assets, number, row['head_flags'])
    if not any(previous != value for _, previous, _ in mapping):
        return None
    raw = recolour(assets.read_file(number), mapping, value, assets.palette_engine)
    return number, raw, tuple((pic, value, pairs) for pic, _, pairs in mapping)


def head_mapping(assets, row):
    if assets.profile != 'SLPM_656.02' or row is None:
        return ()
    from koctool.model.compact_heads import files
    _, number = files(assets, row['source'])
    return recover(assets, number, row['head_flags'])


def preview_assets(assets, cat, index, value):
    change = changed_texture(assets, cat, index, value)
    if change is None:
        return assets
    from dataclasses import replace
    from koctool.model.wrestler_import import snapshot
    number, raw, mapping = change
    preview = snapshot(assets)
    texture = replace(assets.replacements[number-1], data=raw, asset_data=raw,
                      uncomp_size=len(raw), comp_flag=0, copy_from=None, painted_hair=mapping)
    preview.install({**assets.replacements, number-1: texture})
    return preview
