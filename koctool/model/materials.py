"""GS material metadata validated against the local v2 implementation.

TEX0 identifies VRAM slots, not wrestler/costume identities. Multiple texture
sets can legitimately match the same model. Only unique pictures within each
chosen source set are bound automatically.
"""
from dataclasses import dataclass
import struct


@dataclass(frozen=True)
class Material:
    tex0: int
    command_offset: int
    verified_register: bool

    @property
    def signature(self):
        v = self.tex0
        return (v & 0x3FFF, (v >> 37) & 0x3FFF,
                1 << ((v >> 26) & 15), 1 << ((v >> 30) & 15), (v >> 20) & 63)

    @property
    def label(self):
        tbp, cbp, w, h, psm = self.signature
        return f'TBP {tbp:04X} · CBP {cbp:04X} · {w} × {h} · PSM {psm:02X}'


def block_material(data, block):
    start = block['vertex_offset'] - 56
    if start < 0 or start + 56 > len(data) or struct.unpack_from('<I', data, start)[0] != 0x6C038000:
        return None
    return Material(struct.unpack_from('<Q', data, start + 20)[0], start,
                    struct.unpack_from('<Q', data, start + 12)[0] == 6)


def model_materials(data, blocks):
    result = {}
    for block in blocks:
        material = block_material(data, block)
        if material is not None:
            result[block.get('render_key') or b''] = material
    return result


def required_texture_materials(data, blocks, geometry):
    """Keep source-less constant-UV head details out of texture requirements.

    II's Jackson Frasier head has TEX0=0x400000000: address zero,
    1x1 RGBA, no matching upload, and every S/T coordinate is zero.
    It remains an untextured surface; do not reject the head or invent a
    picture binding for it. Other missing materials still require a source.
    """
    result = model_materials(data, blocks)
    for key, material in list(result.items()):
        if material.tex0 != 0x400000000 or not material.verified_register:
            continue
        matching = [b for b in blocks if (b.get('render_key') or b'') == key]
        if matching and all(len(geometry[b['index']]['uvs']) and
                            not geometry[b['index']]['uvs'].any() for b in matching):
            del result[key]
    return result


def texture_signatures(data, allocated=None):
    """Read picture upload metadata, including TIM2's implicit indexed PSM.

    A prefix is sufficient for a single picture when its allocation is known.
    Multi-picture sources require each picture header, but no pixel decoding.
    """
    length = len(data) if allocated is None else allocated
    result = []
    if data[:4] == b'TIM2':
        if len(data) < 176 or data[4:6] not in (b'\x04\x01', b'\x04\0', b'\x03\0'):
            raise ValueError('Unsupported TIM2 metadata.')
        count, offset = struct.unpack_from('<H', data, 6)[0], 128
        if not 0 < count <= 4096:
            raise ValueError('Invalid picture count.')
        for _ in range(count):
            if offset + 48 > len(data):
                raise ValueError('More picture headers are needed.')
            total, clut, pixels, header = struct.unpack_from('<IIIH', data, offset)
            w, h = struct.unpack_from('<HH', data, offset + 20)
            tex0 = struct.unpack_from('<Q', data, offset + 24)[0]
            if not (0 < w <= 32768 and 0 < h <= 32768 and header >= 48
                    and total >= header + pixels + clut and offset + total <= length):
                raise ValueError('Invalid TIM2 picture extent.')
            psm = (19 if clut and pixels == w*h else 20 if clut and pixels*2 == w*h
                   else {4: 0, 3: 1, 2: 2}.get(pixels // (w*h)) if not clut and pixels % (w*h) == 0 else None)
            if psm is None and clut:
                # Small native TIM2 uploads occupy a full 128-byte transfer.
                # II .000 entry 7035 is an 8x8 INDEX4 image (32 pixel bytes)
                # in such an allocation; image_type explicitly records INDEX4.
                image_type = data[offset+19]
                logical = (w*h+1)//2 if image_type in (5,9) else w*h if image_type == 10 else 0
                if logical and logical < pixels == (logical+127)//128*128:
                    psm = 20 if image_type in (5,9) else 19
                    if offset+header+pixels <= len(data) and any(data[offset+header+logical:offset+header+pixels]):
                        raise ValueError('Nonzero data after the small texture pixel plane.')
            if psm is None:
                raise ValueError('Unsupported texture pixel layout.')
            result.append((tex0 & 0x3FFF, (tex0 >> 37) & 0x3FFF, w, h, psm))
            offset += total
    else:
        offset = 0
        while True:
            if offset + 16 > len(data):
                raise ValueError('More picture headers are needed.')
            x, y, reserved, flags, cbp, cx, cy, tbp, w, h = struct.unpack_from('<4B6H', data, offset)
            bits = {0: 4, 1: 8}.get(x & 15)
            if (bits is None or (cx, cy) != ((8, 2) if bits == 4 else (16, 16))
                    or reserved or flags & ~128 or not w or not h or cbp > 0x3FFF or tbp > 0x3FFF):
                raise ValueError('Not native texture metadata.')
            width, height = 1 << (x >> 4), 1 << (y & 15)
            if (w*2, h*(4 if bits == 4 else 2)) != (width, height):
                raise ValueError('Invalid native dimensions.')
            offset += 16 + cx*cy*4 + width*height*bits//8
            if offset > length:
                raise ValueError('Invalid native texture extent.')
            result.append((tbp, cbp, width, height, 20 if bits == 4 else 19))
            if flags & 128:
                break
            if len(result) > 4096:
                raise ValueError('Too many pictures.')
    return tuple(result)


def material_mapping(materials, signatures):
    result = {}
    for key, material in materials.items():
        matches = [i for i, signature in enumerate(signatures) if material.signature == tuple(signature)]
        if material.verified_register and len(matches) == 1:
            result[key] = matches[0]
    return result
