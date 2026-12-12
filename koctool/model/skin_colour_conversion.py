"""Convert skin colours through native shade tables using a shared calibration.

Red/Green store RGB bias/contrast transforms; II stores HSV deltas. The
reference CLUT is shared, but matching absolute RGB preserves the older
orange shade instead of reproducing II's tone. Calibrate with the supplied
Fujinami comparison: legacy neutral 0000/0001 and II 0005/0004. Measure the
source adjustment relative to that reference in HSV for every CLUT entry,
apply it to the destination reference, then fit a native preset. This is a
single palette conversion for every head, not a lookup of a wrestler's name
or the preset belonging to the destination part being replaced.
"""
import struct
from koctool.model.edit_palettes import LEGACY, rgb_hsv, hsv_rgb

REFERENCE_SHADES={'SLPM_651.76':0x100,'SLPM_652.06':0x100,'SLPM_656.02':0x405}


def reference_ramp(engine):return engine.ramp('skin',REFERENCE_SHADES[engine.profile])


def base_ramp(engine):
    offset=0x22A998 if engine.modern else LEGACY[engine.profile]['base']
    return engine.exe[offset:offset+512]


def converted_ramp(source,target,value):
    incoming=source.ramp('skin',value)
    output=bytearray()
    for old,new,colour in zip(struct.iter_unpack('4B',reference_ramp(source)),
                             struct.iter_unpack('4B',reference_ramp(target)),
                             struct.iter_unpack('4B',incoming)):
        if colour[:3]==old[:3]:output.extend(new);continue
        oh,os,ov=rgb_hsv(*old[:3]);nh,ns,nv=rgb_hsv(*new[:3]);h,s,v=rgb_hsv(*colour[:3])
        dh=(h-oh+180)%360-180 if os and s else 0
        output.extend((*hsv_rgb(nh+dh,ns+s-os,nv+v-ov),new[3]))
    return bytes(output)


def convert_skin(source,target,value):
    if source is target or source.profile==target.profile and source.exe==target.exe:
        source.ramp('skin',value)  # Validate even an otherwise unchanged ID.
        return value
    n,m=target.dimensions('skin')
    if value&255<n and value>>8<m and reference_ramp(source)==reference_ramp(target) and source.ramp('skin',value)==target.ramp('skin',value):return value
    cache=getattr(target,'_skin_conversion_cache',None)
    identity=(source.profile,id(source.exe),id(target.exe))
    if cache is None or cache[0]!=identity:
        cache=target._skin_conversion_cache=(identity,{})
    if value not in cache[1]:
        wanted=converted_ramp(source,target,value)
        rgb=lambda ramp:tuple(v for i,v in enumerate(ramp) if i%4!=3)
        incoming=rgb(wanted);colours,shades=target.dimensions('skin')
        choices=(c|s<<8 for c in range(colours) for s in range(shades))
        cache[1][value]=min(choices,key=lambda v:(sum((a-b)**2 for a,b in zip(incoming,rgb(target.ramp('skin',v)))),v))
    return cache[1][value]


def head_skin_usage(assets, head):
    """Count pixels which use the native skin ramp, in stored CLUT order."""
    from koctool.codecs.koc_assets import parse_texture
    from koctool.model.compact_heads import files
    import numpy as np

    cache = getattr(assets, '_head_skin_usage', None)
    if cache is None:
        assets._head_skin_usage = cache = {}
    if head not in cache:
        counts = np.zeros(128, dtype=np.int64)
        try:
            _, texture = files(assets, head)
            pictures = parse_texture(assets.read_file(texture)).pictures
            positions = np.arange(128)
            pixels = (positions & ~24) | ((positions & 8) << 1) | ((positions & 16) >> 1)
            for picture in pictures:
                if picture.bits_per_pixel == 8 and picture.picture_format not in (2, 5):
                    counts += np.bincount(np.frombuffer(picture.image, dtype=np.uint8),
                                          minlength=256)[pixels]
        except (ValueError, IndexError, KeyError):
            pass  # An unresolved texture can still use the native body ramp.
        cache[head] = tuple(map(int, counts))
    return cache[head]


def skin_lab(ramp):
    """CIELAB under D65 for the RGB values rendered by the palette preview."""
    import numpy as np

    rgb = np.frombuffer(ramp, dtype=np.uint8).reshape(-1, 4)[:, :3] / 255.0
    linear = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    xyz = linear @ np.array([[0.4124564, 0.2126729, 0.0193339],
                             [0.3575761, 0.7151522, 0.1191920],
                             [0.1804375, 0.0721750, 0.9503041]])
    xyz /= (0.95047, 1.0, 1.08883)
    d = 6 / 29
    x, y, z = np.where(xyz > d**3, np.cbrt(xyz), xyz / (3*d*d) + 4/29).T
    return np.column_stack((116*y - 16, 500*(x-y), 200*(y-z)))


def match_applied_skin(source, target, value, usage=None):
    """Choose a playable preset using visible face colours and the body ramp."""
    import numpy as np

    incoming = source.ramp('skin', value)
    if source.profile == target.profile and source.exe == target.exe:
        return value
    cache = getattr(target, '_applied_skin_cache', None)
    if cache is None or cache[0] is not target.exe:
        colours, shades = target.dimensions('skin')
        choices = tuple(c | s << 8 for c in range(colours) for s in range(shades))
        ramps = np.stack([skin_lab(target.ramp('skin', choice)) for choice in choices])
        cache = target._applied_skin_cache = (target.exe, choices, ramps)
    weights = np.full(128, 1/128)
    if usage is not None and sum(usage):
        # Give face pixels and the full ramp used by the body equal influence.
        weights = (weights + np.asarray(usage) / sum(usage)) / 2
    distances = np.linalg.norm(cache[2] - skin_lab(incoming), axis=2)
    return cache[1][int(np.argmin((distances * weights).sum(axis=1)))]
