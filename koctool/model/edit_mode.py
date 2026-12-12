"""Edit catalogue navigation and the game's model-selection arithmetic.

IDs returned here are one-based archive IDs. Appearance selections are preview
state; replacing an asset is a separate, reversible project operation.
"""
from koctool.model.edit_catalog import outfit_shape_source, selector_index
from dataclasses import dataclass, field
from koctool.model.edit_catalog import category, CATEGORY_NAMES, CATEGORY_SLOTS, linked_records

PROFILES = {
    'SLPM_656.02': ('KC2FIRE.001', 1, 5137, 5565, 7255),
    'SLPM_651.76': ('KOC1WRES.BIN', 849, 3717, 4011, 9766),
    'SLPM_652.06': ('KOC2WRES.BIN', 849, 5493, 5968, 12281),
}
# II /SLPM_656.02, EE 0x3A6620 / ELF 0x2A7620. Used by the
# entrance model loader at EE 0x10D9E4 and the edit refresh at 0x10F124.
II_ENTRANCE_TYPES = (0, 1, 2, 3, 4, 5, 6, 2, 2, 3, 2, 6, 4)
# Red EE 0x302898 / ELF 0x203898; Green EE 0x324E98 / ELF 0x225E98.
# Their edit entrance path remaps types before selecting any entrance shape.
KOC1_ENTRANCE_TYPES = (0, 1, 2, 3, 4, 5, 6, 2, 2, 3, 1, 1, 4)
HEAD_COUNTS = {'SLPM_656.02':428, 'SLPM_651.76':239, 'SLPM_652.06':387}
# Red EE 0x153BA8 and Green EE 0x154C70 select these immediate values.
# Columns match II's four-byte rows: upper body, elbows, ring attire, knees.
KOC1_JUDOGI = ((52,10,88,48), (53,11,110,78), (79,25,132,48), (86,27,88,48))
# English browsing captions for II's actual subgroup IDs (record +0x07).
# The membership/order comes from the catalogue, not name matching.
II_SUBGROUPS = {
    0:('New Japan','NOAH','All Japan','ZERO-ONE','WJ','Pancrase','Freelance / Other','Original heads'),
    6:('Body / Basic clothing','Body paint / Tattoos','Singlets','Long sleeves','T-shirts'),
    9:('Wrist bands','Finger tape','Hand tape','Gloves','Wrist bands / Hair',
       'Finger tape / Hair','Hand tape / Hair'),
    11:('Short tights / Other attire','Spats','Half tights','Long tights'),
}


def sunglasses_supported(profile, head_flags):
    """Native head capability, independent of the saved on/off selection.

    II EE 158220/158230 reads match/entrance flags and tests 0x11 at 158254.
    Red EE 155820/155A48 and Green EE 156990/156BC8 test 0x1100.
    """
    return bool(head_flags & (0x11 if profile == 'SLPM_656.02' else 0x1100))


def legacy_entrance_glasses(profile, option):
    """Red/Green repeat each belt/accessory group with sunglasses added."""
    belt_count = 21 if profile == 'SLPM_652.06' else 15
    return option % (2 * belt_count) >= belt_count


def subgroup_title(profile,cat,group):
    if profile != 'SLPM_656.02':return None
    labels=II_SUBGROUPS.get({15:0,10:9}.get(cat,cat))
    return labels[group] if labels and 0 <= group < len(labels) else None


@dataclass
class EditSelection:
    body_type: int = 0
    body_size: int = 2
    body_shape: int = 0
    outfit_shape: int = 0
    head: int = 0
    entrance_head: int = 0
    glasses: bool = False
    active: int = 0
    choices: dict = field(default_factory=dict)
    sources: dict = field(default_factory=dict)
    palettes: dict = field(default_factory=dict)
    head_flags: tuple = (1,1)
    mask_enabled: tuple = (False,False)
    mask_alpha: tuple = (5,5)
    belt: int = 0
    accessory: int = 0
    preset_name: str = ''

    def select_palette(self, profile, key, value):
        from koctool.model.edit_palette_links import palette_keys
        targets=palette_keys(profile,self,key)
        for target in targets:
            if value is None:
                self.palettes.pop(target, None)
            else:
                self.palettes[target] = value
        from koctool.model.edit_palette_links import fixed_palette_values
        affected={int(k.split('.')[0]) for k in targets if k.split('.')[0].isdigit()}
        self.palettes.update(fixed_palette_values(profile,self,categories=affected))

    def _clear_links(self, profile, cat):
        """II EE 0x157550 clears the previous selection's linked categories."""
        index = self.choices.get(cat)
        if cat not in CATEGORY_SLOTS or index is None:
            return
        previous = linked_records(profile, cat, index)
        for target in previous:
            if target == cat or target not in range(6,15):
                continue
            # The native routine selects row zero. If a different body shape
            # excludes zero, use its first valid default instead.
            self.choices.pop(target, None)
            self.sources.pop(target, None)
            defaults = allowed_rows(profile, target, self)
            if defaults:
                self.choices[target] = defaults[0][0]

    def select(self, profile, cat, index):
        rows = category(profile, cat)
        if not 0 <= index < len(rows):
            raise ValueError('Edit part is outside the catalogue.')
        if index not in {i for i, _ in allowed_rows(profile, cat, self)}:
            raise ValueError('This edit part is not compatible with the selected body/outfit shape.')
        row = rows[index]
        previous_hands={c:(self.choices.get(c),self.sources.get(c)) for c in (9,10)}
        self.active = cat
        if cat in (0, 15):
            setattr(self, 'head' if cat == 0 else 'entrance_head', row['source'])
            flags=list(self.head_flags);flags[int(cat==15)]=row.get('head_flags',1);self.head_flags=tuple(flags)
            if cat == 0:
                # EE 157190 resets the entrance face to the newly chosen face.
                self.entrance_head=self.head
                self.head_flags=(self.head_flags[0],self.head_flags[0])
                match=next((i for i,r in enumerate(category(profile,15)) if r['source']==self.head),None)
                if match is not None:self.choices[15]=match
        elif cat in (2, 3, 4):
            setattr(self, {2:'body_type', 3:'body_size', 4:'body_shape'}[cat], row['source'])
        elif cat in (5, 18) and profile == 'SLPM_656.02':
            enabled = bool(row['source'])
            masks = list(self.mask_enabled); masks[int(cat == 18)] = enabled
            self.mask_enabled = tuple(masks)
            if cat == 5: self.glasses = enabled
        elif cat == 5:
            self.glasses = index != 0
        elif cat == 16:
            self.outfit_shape = row['source'] if profile == 'SLPM_656.02' else index
        links = linked_records(profile, cat, index)
        self._clear_links(profile, cat)
        # Replacing a linked destination can itself remove an older garment
        # (for example, a singlet replacing long tights clears their knees).
        for target in links:
            if target != cat and target in range(6,15):
                self._clear_links(profile, target)
        for target, item in links.items():
            if target in (16,) or target != cat and target not in range(6,15):
                continue
            self.choices.pop(target,None)
            self.choices[target] = category(profile,target).index(item)
            self.sources.pop(target,None)
        self.choices.pop(cat,None)
        self.choices[cat] = index
        if cat in CATEGORY_SLOTS:
            for channel in range(2):
                key = f'{cat}.{channel}'
                self.select_palette(profile, key, self.palettes.get(key))
        # Linked garment selection/removal can change hands without making
        # their fixed channels part of the parent's editable colour links.
        from koctool.model.edit_palette_links import fixed_palette_values
        affected=set(links)|{c for c,old in previous_hands.items()
                             if old!=(self.choices.get(c),self.sources.get(c))}
        self.palettes.update(fixed_palette_values(profile,self,categories=affected))
        shapes = category(profile,16)
        shape_index = selector_index(profile,shapes,self.outfit_shape)
        if shape_index is None or not shapes[shape_index]['mask'] & (1 << self.body_shape):
            self.outfit_shape = 0


def allowed_rows(profile, cat, state):
    """Mirror the edit-menu masks and the entrance design's shape selector."""
    from koctool.model.edit_eligibility import selection_gate,candidate_allowed
    gate=selection_gate(profile,state,cat)
    result = []
    # Shapes with no selectable variants still need their fixed design.
    # II's waist wrap and hooded gown have zero-mask design rows, unlike
    # their selectable shape buttons. Keep only their first/default row.
    outfit_rows=[r for r in category(profile,17) if outfit_shape_source(profile,r)==state.outfit_shape] if cat==17 and profile=='SLPM_656.02' else []
    match_head=next((r for r in category(profile,0) if r['source']==state.head),{}) if cat==15 else {}
    for i, row in enumerate(category(profile, cat)):
        if not candidate_allowed(profile,cat,row,gate):continue
        if cat in (0,1,2,3,4,5,15):
            if cat in (0,15) and not valid_head_source(profile,row['source']):
                continue
            if cat==15 and profile=='SLPM_656.02':
                # EE 1573E0: current face, universal group 100, and the
                # current face's matching entrance-only family (110+).
                # Also retain a valid saved entrance face (Akiyama costume 3
                # uses his blond match head). Display its catalogue name
                # without replacing the saved model or opening every head.
                group=row.get('colour_group',0)
                if not (row['source'] in (state.head,state.entrance_head) or group==100 or
                        group>=110 and group==match_head.get('colour_group')):continue
        elif cat == 17:
            shape = outfit_shape_source(profile,row)
            if shape != state.outfit_shape or shape == 0:
                continue
            # II EE 157738 calls the body-mask gate at 156E28 for outfits
            # too. Zero-mask roster aliases (e.g. Baba / Fujinami) are not
            # selectable menu designs, despite sharing a texture selector.
            if profile == 'SLPM_656.02' and not row['mask'] & (1 << state.body_shape):
                from koctool.model.edit_catalog import stored_outfit_source, appearance_source
                saved=state.sources.get(17)
                resolved=stored_outfit_source(profile,state.outfit_shape,saved)
                # Retain a known roster-only alias for the stored appearance;
                # do not expose zero-mask aliases as ordinary menu designs.
                fixed=row is outfit_rows[0] and not any(r['mask'] for r in outfit_rows)
                if not fixed and (resolved==saved or appearance_source(profile,17,row)!=resolved):continue
        elif not row['mask'] & (1 << state.body_shape):
            continue
        result.append((i,row))
    # The game walks catalogue indices in order, skipping unavailable heads.
    # Keep the match face in its native position among entrance variants.
    # II EE 1579D8 / 157F50; do not promote the selected match head.
    return result


def model_id(profile, state):
    _, head_base, _, body_base, outfit_base = PROFILES[profile]
    kind, size, shape = state.body_type, state.body_size, state.body_shape
    entrance = state.active in (15,16,17)
    if entrance:
        if profile != 'SLPM_656.02':
            kind = KOC1_ENTRANCE_TYPES[kind]
        elif state.outfit_shape >= 3:
            kind = II_ENTRANCE_TYPES[kind]
    if entrance and state.outfit_shape == 2:
        shape = 1
    if state.active in (0,5,15):
        head = state.entrance_head if state.active == 15 else state.head
        # II helpers 0x106C40/60/88; Red/Green use the same classification.
        fit = (6 if kind in (4,12) else 0) + (3 if shape in (3,6) else 0)
        fit += 0 if size == 0 else 2 if size == 4 else 1
        from koctool.model.compact_heads import model_first
        return model_first(profile,head)+fit
    if entrance and state.outfit_shape >= 3:
        return outfit_base + 2 * (65 * (state.outfit_shape-3) + 5 * kind + size)
    return body_base + 2 * (65 * shape + 5 * kind + size)


def category_title(cat):
    return CATEGORY_NAMES.get(cat,{18:'Belt / Accessories',19:'Championship Belt',20:'Accessories'}.get(cat,'Entrance'))


def valid_head_source(profile,source):
    if 0<=source<HEAD_COUNTS[profile]:return True
    return (0<=source<=(0xffff-12 if profile=='SLPM_656.02' else 32766-12) and
            any(r['source']==source for cat in (0,15) for r in category(profile,cat)))
