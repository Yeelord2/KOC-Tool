"""Image conversion with strict KOC containers and template-preserving replacement."""

import io
import os
from pathlib import Path
import struct
import tempfile

from PIL import Image

from koctool.codecs.koc_assets import parse_texture, convert_texture_bytes, RED_GREEN_TEXTURE_HEADER, index4_palette_to_gs, index4_palette_from_gs
from koctool.codecs.tm2 import TM2Codec

IMAGE_FORMATS = {"koc2": "KOC2 TM2", "koc1": "Red/Green TM2", "png": "PNG", "jpg": "JPEG",
                 "bmp": "BMP", "tga": "TGA", "tiff": "TIFF", "webp": "WebP", "gif": "GIF"}
PIL_FORMATS = {"jpg": "JPEG", "tiff": "TIFF", **{k: k.upper() for k in ("png", "bmp", "tga", "webp", "gif")}}


def texture_source_info(data):
    """Count pictures from the selected source, without decoding their pixels."""
    if data[:4] != b'TIM2':
        parsed = parse_texture(data)
        return dict(format=parsed.format, pictures=len(parsed.pictures))
    if len(data) < 128 or data[4:6] not in (b'\x04\x01', b'\x03\x00', b'\x04\x00'):
        raise ValueError('Unsupported or truncated TIM2 header.')
    count = struct.unpack_from('<H', data, 6)[0]
    if not count:
        raise ValueError('TIM2 contains no pictures.')
    offset = 128
    for index in range(count):
        if offset + 48 > len(data):
            raise ValueError(f'TIM2 picture {index+1} has a truncated header.')
        total, clut, pixels, header, _ = struct.unpack_from('<IIIHH', data, offset)
        width, height = struct.unpack_from('<HH', data, offset+20)
        if header < 48 or not width or not height or total < header+clut+pixels or offset+total > len(data):
            raise ValueError(f'TIM2 picture {index+1} has invalid extents.')
        offset += total
    return dict(format='koc2', pictures=count)


def texture_image(data, picture_index=0):
    parsed = parse_texture(data)
    if not 0 <= picture_index < len(parsed.pictures):
        raise ValueError("Choose an existing texture picture.")
    pic = parsed.pictures[picture_index]
    codec = TM2Codec()
    if pic.bits_per_pixel == 4:
        image, _ = codec.convert_psmt4(pic.image, index4_palette_to_gs(pic.palette),
                                      pic.width, pic.height, 9, 0x43, alpha_scale=False)
    else:
        image, _ = codec.convert_psmt8(pic.image, pic.palette, pic.width, pic.height, 10, 3)
    image.putalpha(image.getchannel("A").point(lambda a: min(255, a * 2)))
    return image


def _indexed(image, color_count=256):
    rgba = image.convert("RGBA")
    colors = rgba.getcolors(color_count)
    if colors is not None:
        palette = list(dict.fromkeys(rgba.getdata()))
        lookup = {color: i for i, color in enumerate(palette)}
        indices = bytes(lookup[color] for color in rgba.getdata())
    else:
        quantized = rgba.quantize(colors=color_count, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
        indices = quantized.tobytes()
        pal_image = Image.new("P", (color_count, 1))
        pal_image.putpalette(quantized.getpalette("RGBA"), rawmode="RGBA")
        pal_image.putdata(range(color_count))
        palette = list(pal_image.convert("RGBA").getdata())
    return indices, palette + [(0, 0, 0, 0)] * (color_count - len(palette))


def _indexed_keeping(image, pic, keep, tolerance=3):
    """Pixel indices and palette (colours as shown) for ``image`` put into the template's 8-bit picture ``pic``
    whose entries ``keep`` ({index: (r, g, b, a)} as they show) the game overwrites with a part's colour ramps when
    it draws the picture (edit_palettes.recolour). A pixel as the picture shows it keeps its entry (an exported
    picture put back unchanged is the same file); a pixel changed to one of the ramps' colours (within
    ``tolerance``) takes that entry, and the game recolours it as before, or to one of the picture's other colours
    that entry; a new colour an entry the game leaves alone that no pixel uses any more — when there are too few,
    the colours on those entries are merged into as many as there are. The kept entries' stored colours stay the
    template's. Without this an image's first colours landed in the skin and fabric ramps and showed as their
    shades (an all-magenta picture drawn dark brown)."""
    import numpy as np
    codec = TM2Codec()
    _, stored = codec.convert_psmt8(pic.image, pic.palette, pic.width, pic.height, 10, 3)
    stored = [(r, g, b, min(255, a * 2)) for r, g, b, a in stored[:256]] + [(0, 0, 0, 0)] * (256 - len(stored))
    shown = [tuple(keep[i]) if i in keep else stored[i] for i in range(256)]
    old = codec.deswizzle_psmt8(pic.image, pic.width, pic.height)[:pic.width * pic.height]
    pixels = list(image.convert("RGBA").getdata())
    indices, changed = bytearray(len(pixels)), []
    for n, colour in enumerate(pixels):
        if shown[old[n]] == colour:
            indices[n] = old[n]                     # (as it was)
        else:
            changed.append(n)
    free = [i for i in range(256) if i not in keep]
    palette = [stored[i] if i in keep else (0, 0, 0, 0) for i in range(256)]
    moved = set(changed)
    used = {old[n] for n in range(len(pixels)) if n not in moved}     # (the entries the pixels left alone are on)
    for i in used:
        if i not in keep:
            palette[i] = stored[i]
    entries = sorted(keep)
    ramp = np.array([keep[i] for i in entries], dtype=np.int16)
    unique = list(dict.fromkeys(pixels[n] for n in changed))
    own = {stored[i]: i for i in sorted(used, reverse=True) if i not in keep}
    matches = {}
    for start in range(0, len(unique), 2048):      # (each colour's nearest ramp entry, a block at a time)
        block = np.array(unique[start:start + 2048], dtype=np.int16)
        distance = np.abs(block[:, None, :] - ramp[None, :, :]).max(axis=2)
        nearest = distance.argmin(axis=1)
        for colour, best, far in zip(unique[start:start + 2048], nearest, distance[np.arange(len(block)), nearest]):
            matches[colour] = entries[best] if far <= tolerance else own.get(colour)
    new = [n for n in changed if matches[pixels[n]] is None]
    for n in changed:
        if matches[pixels[n]] is not None:
            indices[n] = matches[pixels[n]]
    if not new:
        return bytes(indices), palette
    if not free:
        raise ValueError("Every palette entry of this picture is recoloured by the game; only its own colours can "
                         "be used.")
    colours = list(dict.fromkeys(pixels[n] for n in new))
    spare = [i for i in free if i not in used]
    if len(colours) <= len(spare):
        slot = dict(zip(colours, spare))
        for colour, index in slot.items():
            palette[index] = colour
        for n in new:
            indices[n] = slot[pixels[n]]
        return bytes(indices), palette
    # (too many: every pixel on the entries the game leaves alone, its colours merged into that many)
    placed = set(new)
    loose = [n for n in range(len(pixels)) if n in placed or indices[n] not in keep]
    strip = Image.new("RGBA", (len(loose), 1))
    strip.putdata([pixels[n] for n in loose])
    quantized = strip.quantize(colors=len(free), method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    reduced = Image.new("P", (len(free), 1))
    reduced.putpalette(quantized.getpalette("RGBA"), rawmode="RGBA")
    reduced.putdata(range(len(free)))
    for i in free:
        palette[i] = (0, 0, 0, 0)
    for i, colour in enumerate(reduced.convert("RGBA").getdata()):
        palette[free[i]] = colour
    for n, q in zip(loose, quantized.tobytes()):
        indices[n] = free[q]
    return bytes(indices), palette


def image_to_texture(image, target, *, template=None, picture_index=0, keep=None):
    """``keep``: the template picture's palette entries the game recolours, as they show ({index: (r, g, b, a)}: a
    preview card's ``recoloured``): kept for those colours (_indexed_keeping)."""
    if target not in ("koc1", "koc2"):
        raise ValueError("Choose a KOC texture format.")
    width, height = image.size
    if any(n < 16 or n > 1024 or n & (n - 1) for n in (width, height)):
        raise ValueError("Indexed KOC images require power-of-two dimensions from 16 to 1024 pixels.")
    bits = 8
    if template is not None:
        parsed = parse_texture(template)
        if not 0 <= picture_index < len(parsed.pictures):
            raise ValueError("Choose an existing texture picture.")
        pic = parsed.pictures[picture_index]
        if (width, height) != (pic.width, pic.height):
            raise ValueError(f"Replacement must be {pic.width} x {pic.height}; resize it explicitly first.")
        bits = pic.bits_per_pixel
    keep = keep if template is not None and bits == 8 and keep else None
    indices, palette = _indexed_keeping(image, pic, keep) if keep else _indexed(image, 1 << bits)
    codec = TM2Codec()
    if bits == 4:
        pixels, clut = codec.encode_psmt4_from_indexed(indices, palette, width, height)
        raw_clut = index4_palette_from_gs(clut)
    else:
        pixels, clut = codec.encode_psmt8_from_indexed(indices, palette, width, height)
        # The legacy encoder multiplies alpha. Store PS2's 0..128 alpha explicitly.
        raw_clut = bytearray(clut)
        for i, color in enumerate(palette):
            gs_index = (i & ~31) | ((i & 8) << 1) | ((i & 16) >> 1) | (i & 7)
            raw_clut[gs_index * 4 + 3] = min(128, (color[3] + 1) // 2)
            if keep and i in keep:              # (the template's own bytes: the game writes over them anyway)
                raw_clut[gs_index * 4:gs_index * 4 + 4] = pic.palette[gs_index * 4:gs_index * 4 + 4]
    if template is not None:
        output = bytearray(template)
        if parsed.format == 'koc1':
            pos = sum(16 + len(p.palette) + len(p.image) for p in parsed.pictures[:picture_index])
            palette_start = pos + 16
            pixel_start = palette_start + len(raw_clut)
        else:
            pos = 128 + sum(128 + (128 if p.bits_per_pixel == 4 else 1024) + len(p.image)
                            for p in parsed.pictures[:picture_index])
            pixel_start = pos + 128
            palette_start = pixel_start + len(pixels)
            if bits == 4:
                raw_clut = index4_palette_to_gs(raw_clut)
        output[palette_start:palette_start + len(raw_clut)] = raw_clut
        output[pixel_start:pixel_start + len(pixels)] = pixels
    else:
        if picture_index != 0:
            raise ValueError("A new texture has only picture 1.")
        output = bytearray(RED_GREEN_TEXTURE_HEADER.pack((width.bit_length() - 1) << 4 | 1,
                           height.bit_length() - 1, 0, 128, 0, 16, 16, 0, width // 2, height // 2))
        output.extend(raw_clut)
        output.extend(pixels)
    source_format = parsed.format if template is not None else 'koc1'
    result = bytes(output) if target == source_format else convert_texture_bytes(bytes(output), target)[0]
    verified = texture_image(result, picture_index)
    expected = Image.new("RGBA", (width, height))
    expected.putdata([(*palette[i][:3], min(255, ((palette[i][3] + 1) // 2) * 2)) for i in indices])
    if verified.tobytes() != expected.tobytes():
        raise ValueError("Texture pixel verification failed.")
    return result


def convert_image_bytes(data, target, *, template=None, picture_index=0, keep=None):
    try:
        source = parse_texture(data)
    except ValueError:
        source = None
    if source and target in ("koc1", "koc2"):
        return data[:source.payload_size] if source.format == target else convert_texture_bytes(data, target)[0]
    if source:
        image = texture_image(data, picture_index)
    elif data[:4] == b'TIM2':
        info = texture_source_info(data)
        if not 0 <= picture_index < info['pictures']:
            raise ValueError('Choose an existing texture picture.')
        if target == 'koc2':
            return data
        from koctool.codecs.tm2 import read_tim2_bytes
        image = read_tim2_bytes(data)[picture_index]['pil_image'].convert('RGBA')
        image.putalpha(image.getchannel('A').point(lambda a: min(255, a * 2)))
    else:
        with Image.open(io.BytesIO(data)) as original:
            if getattr(original, "n_frames", 1) != 1:
                raise ValueError("Animated or multi-page input is not supported; export a single image first.")
            original.load()
            image = original.copy()
    if target in ("koc1", "koc2"):
        return image_to_texture(image, target, template=template, picture_index=picture_index, keep=keep)
    if target not in PIL_FORMATS:
        raise ValueError("Unsupported image output format.")
    if target in ("jpg", "bmp"):
        if image.convert("RGBA").getchannel("A").getextrema()[0] != 255:
            raise ValueError("This output cannot preserve transparency. Use PNG, TIFF, TGA or WebP.")
        image = image.convert("RGB")
    buffer = io.BytesIO()
    options = {"lossless": True, "exact": True} if target == "webp" else {"quality": 95, "subsampling": 0} if target == "jpg" else {}
    image.save(buffer, format=PIL_FORMATS[target], **options)
    result = buffer.getvalue()
    with Image.open(io.BytesIO(result)) as check:
        check.load()
        if check.size != image.size:
            raise ValueError("Image verification failed.")
    return result


def convert_image_file(source, output, target, *, template=None, picture_index=0):
    source, output = Path(source), Path(output)
    if source.resolve() == output.resolve() or output.exists() and os.path.samefile(source, output):
        raise ValueError("Input and output must be different files.")
    result = convert_image_bytes(source.read_bytes(), target,
                                 template=Path(template).read_bytes() if template else None,
                                 picture_index=picture_index)
    descriptor, temporary = tempfile.mkstemp(prefix=".image-", suffix=output.suffix, dir=output.parent)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(result)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return f"Saved {IMAGE_FORMATS[target]}: {output.name} ({len(result):,} bytes)"
