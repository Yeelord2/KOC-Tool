"""Generate the selected KOC II picture using its native Edit Mode palette controls."""
from copy import deepcopy
import numpy as np
from PIL import Image
from koctool.codecs.koc_assets import parse_texture
from koctool.codecs.tm2 import TM2Codec
from koctool.model.edit_palettes import recoloured_entries



def gs(index):
    return (index & ~24) | ((index & 8) << 1) | ((index & 16) >> 1)


class TextureGenerator:
    def __init__(self, assets, state, card, image=None):
        self.assets = assets
        self.template = assets.read_file(card['file_id'])
        parsed = parse_texture(self.template)
        self.number = card['picture']
        self.picture = pic = parsed.pictures[self.number]
        if parsed.format != 'koc2' or pic.bits_per_pixel != 8:
            raise ValueError('Choose an 8-bit KOC2 wrestler texture for Edit Mode colours.')
        self.slot = card.get('slot')
        self.attachment = card.get('attachment_ranges')
        self.state = deepcopy(state)
        self.state.active = card.get('palette_active', self.state.active)
        self.engine = assets.palette_engine
        controls = list(card.get('palette_controls', ()))
        self.head = self.state.active in (0, 15)
        if self.head:
            # Unset presets leave the native artwork intact. Reserve their ranges
            # anyway, since another attire can supply those colours at runtime.
            for key, _, _ in controls:
                if key.startswith('mask'):
                    self.state.palettes.setdefault(key, 0)
        else:
            if self.state.active not in (*range(6, 15), 16, 17) or self.slot is None:
                raise ValueError('Select a head or clothing texture picture.')
            cat = self.engine.picture_category(self.state,self.slot)
            for key in ['skin', f'{cat}.0', f'{cat}.1']:
                self.state.palettes.setdefault(key,0)
        owners = {}
        self.shown = self.recolour(self.template, self.state, owners)
        self.groups = [entry for entry in controls if entry[0] in owners.values()]
        if self.head:
            prefix = str(self.state.active) + '.'
            self.groups = [(key, kind, f'Mask {int(key.split(".")[1])+1}' if key.startswith(prefix) else label)
                           for key, kind, label in self.groups]
            probe = deepcopy(self.state)
            for key, _, _ in controls:
                probe.palettes.setdefault(key, 0)
            probe.palettes.setdefault('skin', 0)
            self.recolour(self.template, probe, owners)
        self.available = [np.array([i for i in range(256) if gs(i) not in owners], dtype=int)]
        for key,kind,label in self.groups:
            self.available.append(np.array([gs(i) for i,owner in owners.items() if owner == key]))
        palette = recoloured_entries(self.shown,self.number,range(256))
        self.colours = np.array([palette[i] for i in range(256)],dtype=np.uint8)
        self.codec = TM2Codec()
        self.original = np.frombuffer(bytes(self.codec.deswizzle_psmt8(pic.image,pic.width,pic.height)),dtype=np.uint8)[:pic.width*pic.height].reshape(pic.height,pic.width)
        lut = np.zeros(256,dtype=np.uint8)
        for role, entries in enumerate(self.available[1:],1):
            lut[entries] = role
        self.roles = lut[self.original]
        current_art = image is None
        if current_art:
            from koctool.conversion.image_conversion import texture_image
            image = texture_image(self.shown, self.number)
        if image.size != (pic.width, pic.height):
            raise ValueError(f'This picture needs a {pic.width} × {pic.height} PNG.')
        self.image = image.convert('RGBA')
        # Transparent artwork can use a fixed transparent entry even when its template region was fabric.
        if len(self.available[0]):
            transparent = np.asarray(self.image)[:, :, 3] == 0
            for role, entries in enumerate(self.available[1:], 1):
                if not np.any(self.colours[entries, 3] == 0):
                    self.roles[transparent & (self.roles == role)] = 0
        self.original_roles = self.roles.copy()
        self.offset = 128 + sum(128+len(p.image)+(128 if p.bits_per_pixel==4 else len(p.palette)) for p in parsed.pictures[:self.number]) + 128
        self.painted_colours = {}
        self.hair_record = None
        self.hair_mapping = ()
        self.old_hair_levels = np.full(256, -1, dtype=int)
        if self.head and pic.picture_format != 2 and len(self.available[0]):
            # Add permanent colours for heads without native hair or mask controls.
            # These occupy fixed slots. Skin and accessories keep their own ramps.
            incoming = {key for key, _, _ in self.groups}
            if pic.picture_format != 5:
                from koctool.model.painted_hair import recover
                flags = self.state.head_flags[int(self.state.active == 15)]
                self.hair_mapping = recover(assets, card['file_id'], flags)
            existing = next((r for r in self.hair_mapping if r[0] == self.number), None)
            channels = [('hair', 'hair', 'Hair', 0x0404)] if pic.picture_format != 5 else []
            channels += [(f'{self.state.active}.{i}', 'fabric', f'Mask {i+1}', 0x0400) for i in (0, 1)]
            for key, kind, label, default in channels:
                if key not in incoming or (key == 'hair' and existing):
                    paint_key = 'paint.' + key
                    self.groups.append((paint_key, kind, label + ' (painted)'))
                    self.painted_colours[len(self.groups)] = (paint_key, kind)
                    self.state.palettes[paint_key] = self.state.palettes.get(key, default) if key == 'hair' else default
                    if paint_key == 'paint.hair' and existing:
                        _, value, pairs = existing
                        self.state.palettes[paint_key] = value
                        indices = [gs(slot) for slot, _ in pairs]
                        self.roles[np.isin(self.original, indices)] = len(self.groups)
                        if current_art:
                            self.old_hair_levels[indices] = [level for _, level in pairs]
                        self.original_roles = self.roles.copy()
        if not self.groups:
            raise ValueError('This picture has no editable wrestler colour channels.')

    def recolour(self, raw, state, owners=None):
        with self.assets.catalogue():
            return self.engine.recolour(raw,self.number,state,self.slot,preview_glasses=True,
                                        attachment_ranges=self.attachment,owners=owners)

    def generate(self, paint_values=None):
        rgba=np.array(self.image)
        roles = self.roles
        hair = None
        self.hair_record = None
        if self.painted_colours:
            roles = self.roles.copy()
            values = self.state.palettes if paint_values is None else paint_values
            for role, (key, kind) in self.painted_colours.items():
                region = self.roles == role
                visible = region & (rgba[:,:,3] != 0)
                roles[region] = np.where(self.original_roles[region] < len(self.available),
                                         self.original_roles[region], 0)
                roles[visible] = 0
                if not visible.any():
                    continue
                # Preserve the source's shadows and highlights in the new hue.
                ramp = np.frombuffer(self.engine.ramp(kind, values[key]), np.uint8).reshape(-1,4)[:,:3]
                weights = [.299, .587, .114]
                if key == 'paint.hair':
                    from koctool.model.painted_hair_runtime import SHADE_SLOTS
                    ramp = ramp[list(SHADE_SLOTS)]
                else:
                    ramp = ramp[np.argsort(ramp @ weights)]
                light = rgba[visible, :3] @ weights
                low, high = np.percentile(light, [2, 98])
                level = np.clip((light-low) / (high-low), 0, 1) if high > low else np.full(light.shape, .5)
                levels = np.rint((.1 + .8*level)*(len(ramp)-1)).astype(int)
                if key == 'paint.hair':
                    original = self.old_hair_levels[self.original[visible]]
                    levels = np.where(original >= 0, original, levels)
                    hair = (visible, levels, values[key], ramp)
                rgba[visible, :3] = ramp[levels]
        pic=self.picture
        native=np.frombuffer(pic.palette,dtype=np.uint8).reshape(256,4).copy()
        output=self.original.copy()
        # Unchanged pixels keep their exact index, even when several ramp shades look alike.
        same=(self.colours[self.original]==rgba).all(axis=2)
        for role,entries in enumerate(self.available):
            area=roles==role
            if role == 0:
                keep_original = (self.roles == 0) | (rgba[:,:,3] == 0)
                protected = same & keep_original & (self.original_roles == 0) & ~np.isin(self.original, entries)
                area &= ~protected
            unchanged=area & same & np.isin(self.original,entries)
            change=area & ~unchanged
            if not change.any():continue
            if role:
                for alpha in np.unique(rgba[change,3]):
                    targets=entries[self.colours[entries,3]==alpha]
                    if not len(targets):
                        raise ValueError('The painted channel has no shade with this opacity. Mark those pixels Fixed or change their opacity.')
                    mask=change & (rgba[:,:,3]==alpha)
                    colours,inverse=np.unique(rgba[mask,:3],axis=0,return_inverse=True)
                    shades=self.colours[targets,:3].astype(np.int32)
                    choices=[]
                    for start in range(0,len(colours),512):
                        delta=colours[start:start+512,None,:].astype(np.int32)-shades
                        choices.extend(targets[(delta**2 @ [3,6,1]).argmin(axis=1)])
                    output[mask]=np.asarray(choices,dtype=np.uint8)[inverse.reshape(-1)]
                continue
            if not len(entries):
                raise ValueError('This picture has no fixed palette slots. Assign the artwork to an editable channel.')
            # Keep existing fixed details byte-for-byte when the new artwork fits in unused slots.
            retained = np.unique(self.original[unchanged])
            spare = np.setdiff1d(entries, retained)
            known = {tuple(self.colours[index]): int(index) for index in retained}
            wanted, inverse = np.unique(rgba[change], axis=0, return_inverse=True)
            pending = [colour for colour in wanted if tuple(colour) not in known]
            if len(pending) <= len(spare):
                for colour, index in zip(pending, spare):
                    known[tuple(colour)] = int(index)
                    native[gs(int(index))] = (*colour[:3], (int(colour[3])+1)//2)
                choices = np.array([known[tuple(colour)] for colour in wanted], dtype=np.uint8)
                output[change] = choices[inverse.reshape(-1)]
                continue
            # Allocate separate entries for different opacities so transparency is never lost by quantizing RGB.
            if self.head:
                # Never requantize the unpainted face to make space for a mask or hair.
                area = change
                entries = spare
            colours=rgba[area]
            alphas,counts=np.unique(colours[:,3],return_counts=True)
            if len(alphas)>len(entries):
                raise ValueError('Too few free fixed palette slots for these colours and opacity levels.')
            budget=np.ones(len(alphas),dtype=int)
            limits=[len(np.unique(colours[colours[:,3]==a,:3],axis=0)) for a in alphas]
            for _ in range(len(entries)-len(alphas)):
                score=np.where(budget<limits,counts/budget,0)
                if not score.any():break
                budget[score.argmax()]+=1
            at=0
            for alpha,n in zip(alphas,budget):
                mask=area & (rgba[:,:,3]==alpha)
                pixels=rgba[mask,:3]
                pal,inv=np.unique(pixels,axis=0,return_inverse=True)
                if len(pal)>n:
                    reduced=Image.fromarray(pixels.reshape(-1,1,3)).quantize(colors=int(n),dither=Image.Dither.NONE)
                    pal=np.asarray(reduced.getpalette(),dtype=np.uint8).reshape(-1,3)[:n]
                    inv=np.asarray(reduced).reshape(-1)
                slots=entries[at:at+len(pal)].astype(int)
                native[[gs(int(i)) for i in slots],:3]=pal
                native[[gs(int(i)) for i in slots],3]=(int(alpha)+1)//2
                output[mask]=slots[inv.reshape(-1)]
                at+=len(pal)
        if hair is not None:
            # Give painted hair its own entries, even if a lip or an eyebrow
            # currently has the same RGB. Keep their shade identity across edits.
            visible, levels, value, ramp = hair
            spare = np.setdiff1d(self.available[0], np.unique(output[~visible]))
            alphas = rgba[visible, 3]
            opacities, counts = np.unique(alphas, return_counts=True)
            limits = np.array([len(np.unique(levels[alphas == alpha])) for alpha in opacities])
            budget = np.ones(len(opacities), dtype=int)
            if len(spare) < len(budget):
                raise ValueError('This picture has too few free palette entries for separate hair colours.')
            for _ in range(min(len(spare), sum(limits)) - len(budget)):
                budget[np.where(budget < limits, counts / budget, 0).argmax()] += 1
            at = 0
            hair_indices = np.empty(len(levels), dtype=np.uint8)
            pairs = []
            for alpha, count in zip(opacities, budget):
                region = alphas == alpha
                unique = np.unique(levels[region])
                selected = unique[np.rint(np.linspace(0, len(unique)-1, count)).astype(int)]
                if count == 1:
                    selected = np.array([int(np.median(levels[region]))])
                slots = spare[at:at+count]
                hair_indices[region] = slots[np.abs(levels[region, None] - selected).argmin(axis=1)]
                for index, shade in zip(slots, selected):
                    slot = gs(int(index))
                    native[slot] = (*ramp[shade], (int(alpha)+1)//2)
                    pairs.append((slot, int(shade)))
                at += count
            output[visible] = hair_indices
            self.hair_record = (self.number, value, tuple(pairs))
        encoded,_=self.codec.encode_psmt8_from_indexed(output.tobytes(),[],pic.width,pic.height)
        if len(encoded)!=len(pic.image):
            raise ValueError('This picture uses an unsupported pixel layout.')
        raw=bytearray(self.template)
        raw[self.offset:self.offset+len(encoded)]=encoded
        start=self.offset+len(encoded)
        raw[start:start+1024]=native.tobytes()
        header = self.offset - 128
        if raw[header+48:header+52] == b'KPH1':
            # Regenerating an already compiled picture replaces its old mask.
            raw[header+48:header+128] = bytes(80)
            if self.hair_record:
                from koctool.model.painted_hair_runtime import texture
                return texture(bytes(raw), (self.hair_record,))
        return bytes(raw)

