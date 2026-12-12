"""Recognise head surfaces from their materials and atlas regions, not part IDs."""
import numpy as np


def head_layer_roles(materials, blocks, geometry, *, head=False):
    if not head:
        return {}
    regions = {}
    for block in blocks:
        material = materials.get(block.get('render_key') or b'')
        uv = geometry[block['index']]['uvs']
        if material and material.verified_register and len(uv) and np.isfinite(uv).all():
            regions[block['index']] = (material.signature, uv.min(axis=0), uv.max(axis=0))
    # Identify the inset atlas rectangles actually sampled by the geometry.
    # Masked heads can reorder every picture, and even move blood into a
    # chunk shared with glasses. Neither picture nor chunk numbers identify it.
    def atlas(size, low_corner, high_corner, tolerance=.002):
        # One head crops the top of its blood patch at V=.05; keep the
        # horizontal bounds tight while allowing that authored vertical crop.
        limits = (.002, tolerance, (tolerance, 1/16)) if size == (64, 64) else (.002,)
        for limit in limits:
            candidates = {}
            for sig, low, high in regions.values():
                if sig[2:] != (*size, 19) or sig[0] < 0x1AC8:
                    continue
                if size == (64, 64) and not (low[0] > .501 and low[1] > .001 and high[0] < .999 and high[1] < .499):
                    continue
                if np.all(low >= np.array(low_corner)-limit) and np.all(high <= np.array(high_corner)+limit):
                    candidates.setdefault(sig, []).append((low, high))
            matched = [sig for sig, values in candidates.items()
                if np.allclose(np.min([v[0] for v in values], axis=0), low_corner, atol=limit, rtol=0)
                and np.allclose(np.max([v[1] for v in values], axis=0), high_corner, atol=limit, rtol=0)]
            if matched:
                return matched[0] if len(matched) == 1 else None
        return None
    details = atlas((64, 64), (.509615, .009615), (.990385, .490385), 1/64)
    if details is None:
        return {}
    # The front lenses occupy the lower-left rectangle. Temple UVs can be
    # cropped or extended independently (e.g. II heads 1898, 2022, 2357), so
    # their combined bounds are not a reliable atlas signature.
    glasses = atlas((256, 128), (.009615, .754808), (.490385, .995192))
    if glasses is None:
        glasses = atlas((256, 128), (.009615, .754808), (.990385, .995192))
    if glasses is None:
        # Cropped lens variants still have a left-half lens strip and separate
        # right-half temple strips spanning the bottom quarter of the atlas.
        candidates = {}
        for sig,low,high in regions.values():
            if (sig[2:] == (256,128,19) and sig[0]>=0x1ac8
                    and .745<=low[1]<=.775 and .98<=high[1]<=1.01):
                side = 'lens' if 0<=low[0]<=.05 and .45<=high[0]<=.51 else 'temple' if .49<=low[0]<=.55 and .9<=high[0]<=1.01 else None
                if side:
                    candidates.setdefault(sig,set()).add(side)
        matches = [sig for sig,sides in candidates.items() if sides=={'lens','temple'}]
        glasses = matches[0] if len(matches)==1 else None
    result = {}
    epsilon = 1 / 4096
    for block in blocks:
        region = regions.get(block['index'])
        if region is None:
            continue
        sig, low, high = region
        role = None
        if sig == glasses and low[1] >= .75 - epsilon and high[1] <= 1 + epsilon:
            role = 'Glasses'
        elif sig == glasses and high[1] <= .75 + epsilon:
            role = 'Long Hair'
        elif sig == details:
            # This picture also contains eyes, teeth and the mouth. Never hide
            # the entire material to turn off the blood overlay.
            if low[0] >= .5 - epsilon and high[0] <= 1 + epsilon and low[1] >= -epsilon and high[1] <= .5 + epsilon:
                role = 'Blood'
            elif low[0] >= -.02 and high[0] <= .5 + epsilon and low[1] >= -.02 and high[1] <= .5 + epsilon:
                # Red/Green eye strips can extend a fraction of a texel past
                # the top/left edge of the eye quadrant.
                role = 'Eyes'
            elif low[0] >= -epsilon and high[0] <= .5 + epsilon and low[1] >= .5 - epsilon and high[1] <= 1 + epsilon:
                role = 'Teeth'
            else:
                role = 'Mouth'
        elif sig[:2] == (0x1A44, 0x1A40):
            role = 'Face / scalp'
        elif sig != glasses and sig != details and sig[0] >= 0x1AC8 and sig[-1] == 19:
            role = 'Hair / headwear'
        if role:
            result[block['index']] = role
    return result


def scene_head_layers(materials, blocks, chunks, geometry, entry=None):
    """Archive identity takes precedence; extracted heads need structural proof."""
    if entry is not None:
        return head_layer_roles(materials, blocks, geometry,
            head=getattr(entry, 'texture_source_basis', '') == '12-model head set')
    if not 17 <= len(chunks) <= 32:
        return {}
    if not any(m.signature == (0x1A44, 0x1A40, 256, 128, 19) for m in materials.values()):
        return {}
    roles = head_layer_roles(materials, blocks, geometry, head=True)
    # The complete face/detail layout is structural proof; extra hair chunks
    # and masks vary. Do not require glasses or fixed chunk indices.
    return roles if {'Face / scalp', 'Blood', 'Eyes', 'Teeth'} <= set(roles.values()) else {}
