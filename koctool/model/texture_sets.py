"""Compatible source sets and game-defined outfit picture relocations.

Candidates contain headers and references only. Pixels are decoded only for
the selected set, so listing all costumes does not delay the visible model.
"""
from koctool.archive.file_ids import format_file_id
from dataclasses import dataclass
from koctool.model.materials import material_mapping
from koctool.model.source_associations import scene_tables


@dataclass(frozen=True)
class PictureRef:
    entry: object
    index: int
    signature: tuple | None
    slot: int | None = None


@dataclass(frozen=True)
class TextureSet:
    name: str
    pictures: tuple
    count: int
    note: str = ''
    embedded: tuple = ()
    component_slots: tuple = ()
    component: str = ''
    variant: int = 0
    edit_category: int = -1
    edit_index: int = -1
    display_name: str = ''

    def with_current_components(self, previous):
        """A body-bank choice changes that bank, retaining other chosen parts."""
        if not self.component_slots or previous is None or not previous.component_slots:
            return self
        from dataclasses import replace
        old = {ref.slot:ref for ref in previous.pictures if ref.slot is not None}
        refs = tuple(old[ref.slot] if ref.slot not in self.component_slots and ref.slot in old
                     and old[ref.slot].signature==ref.signature else ref for ref in self.pictures)
        return replace(self,pictures=refs)

    def load(self, context):
        result = []
        for picture in self.embedded:
            metadata = dict(picture[3]) if len(picture) > 3 else {}
            metadata.update(set_name=self.name, assignment_note=self.note)
            result.append((*picture[:3], metadata))
        for ref in self.pictures:
            picture = context.pictures(ref.entry)[ref.index]
            metadata = dict(picture[3])
            metadata['native_signature'] = metadata.get('signature')
            metadata['signature'] = ref.signature
            metadata['set_name'] = self.name
            metadata['source_entry'] = ref.entry.index
            if ref.slot is not None:
                metadata['assembly_slot'] = ref.slot
            if self.note:
                metadata['assignment_note'] = self.note
            result.append((*picture[:3], metadata))
        return result


def embedded_sets(pictures, context, cancelled=None):
    """Keep the icon's own texture first; expose same-size image replacements.

    Icons have direct UVs and no TEX0 slots. Image dimensions allow a preview
    replacement, but do not establish a game costume/source association.
    """
    if not pictures:
        return []
    result = [TextureSet('Embedded icon texture', (), 1,
                         'Original texture stored in the icon file', tuple(pictures), display_name='Embedded texture')]
    sizes = {picture[1].size for picture in pictures}
    for entry, signatures in context.records() if context is not None else ():
        if cancelled and cancelled.is_set():
            return []
        name = entry.filename or f'file{format_file_id(entry.index)}{entry.ext}'
        for i, signature in enumerate(signatures):
            if tuple(signature[2:4]) in sizes:
                label = name + (f' · picture {i+1}' if len(signatures) > 1 else '')
                result.append(TextureSet(label, (PictureRef(entry, i, None),), 1,
                    'Same-size image replacement; not a game costume assignment'))
    return result


def native_sets(materials, entry, signatures, *, head=False):
    """Separate repeating picture-slot cycles into selectable texture frames."""
    frames, frame, seen = [], [], set()
    for i, signature in enumerate(signatures):
        signature = tuple(signature)
        if signature in seen:
            frames.append(frame)
            frame, seen = [], set()
        frame.append(PictureRef(entry, i, signature))
        seen.add(signature)
    if frame:
        frames.append(frame)
    name = entry.filename or f'file{format_file_id(entry.index)}{entry.ext}'
    result = []
    for i, refs in enumerate(frames):
        note = ''
        if head and len(refs) == 5:
            # Some body-fit variants swap the two headwear allocations (64x64
            # and 128x64). Face, detail atlas and glasses still match exactly.
            # Resolve only this complete, unambiguous swap within a head set.
            mapping = material_mapping(materials, [r.signature for r in refs])
            missing = [m.signature for k, m in materials.items() if k not in mapping and m.verified_register]
            unused = [j for j in range(len(refs)) if j not in mapping.values()]
            if (len(mapping) == 3 and unused == [1, 2] and len(missing) == 2
                    and {s[2:] for s in missing} == {(64, 64, 19), (128, 64, 19)}
                    and {refs[j].signature[2:] for j in unused} == {(64, 64, 19), (128, 64, 19)}
                    and all(0x1AC8 <= s[0] < refs[3].signature[0] for s in missing)):
                refs = list(refs)
                for j in unused:
                    target = next(s for s in missing if s[2:] == refs[j].signature[2:])
                    refs[j] = PictureRef(entry, refs[j].index, target)
                note = 'Head body-fit variant: hair/headwear picture slots reordered'
        count = len(material_mapping(materials, [r.signature for r in refs]))
        if count:
            label = name + (f' · frame {i+1}/{len(frames)}' if len(frames) > 1 else '')
            result.append(TextureSet(label, tuple(refs), count, note,
                display_name=f'Frame {i+1}/{len(frames)}' if len(frames)>1 else ''))
    return result


def head_picture_bindings(materials, pictures):
    """Apply the same verified hair-slot correction to manually added TM2s."""
    from types import SimpleNamespace
    groups = {}
    result = list(pictures)
    for i, picture in enumerate(pictures):
        metadata = picture[3] if len(picture) > 3 else {}
        if metadata.get('signature') is not None and metadata.get('source'):
            groups.setdefault(metadata['source'], []).append(i)
    for source, indices in groups.items():
        if len(indices) != 5:
            continue
        signatures = [pictures[i][3]['signature'] for i in indices]
        choices = native_sets(materials, SimpleNamespace(filename=source, index=0), signatures, head=True)
        if len(choices) != 1 or not choices[0].note:
            continue
        for ref in choices[0].pictures:
            index = indices[ref.index]
            metadata = dict(pictures[index][3])
            metadata.setdefault('native_signature', metadata['signature'])
            metadata.update(signature=ref.signature, assignment_note=choices[0].note)
            result[index] = (*pictures[index][:3], metadata)
    return result


def outfit_sets(materials, records, companion, cancelled=None):
    """Bind the six costume pictures through slots 16..21 of the .parts map.

    The executable uses CBP = base + map[slot], TBP = CBP + 4.
    Standalone meshes retain base 0x1A40; assembled outfits relocate it to
    0x1E04. Body slots use the default body components as a preview, since
    their selected skin/costume is independent of the outfit's shape.
    """
    if not companion:
        return []
    from koctool.viewers.ArchivePreview import preview_payload
    from koctool.codecs.part_map import parse_part_map
    offsets = parse_part_map(preview_payload(*companion))
    by_index = {entry.index: (entry, signatures) for entry, signatures in records}
    table = scene_tables()['outfit']
    result = []
    for variant in range(table['variants']):
        if cancelled and cancelled.is_set():
            return []
        start = table['texture_base'] + variant * table['texture_stride']
        # A set is complete even when this mesh has no geometry for a slot.
        if not all(n in by_index for n in range(start, start+6)):
            continue
        sources = table['body_default_sources'] + list(range(start, start+6))
        refs = []
        for slot, offset in enumerate(offsets):
            if offset == 0xFFFF:
                continue
            record = by_index.get(sources[slot])
            if record is None or len(record[1]) != 1:
                break
            entry, signatures = record
            tbp, cbp, width, height, psm = signatures[0]
            if (tbp, cbp, psm) != (0x1A44, 0x1A40, 0x13):
                break
            signature = (tbp+offset, cbp+offset, width, height, psm)
            if not material_mapping(materials, [signature]):
                break
            refs.append(PictureRef(entry, 0, signature))
        else:
            count = len(material_mapping(materials, [ref.signature for ref in refs]))
            if count == len(materials) and count:
                name = f'Costume {variant+1} · file{format_file_id(start)}–file{format_file_id(start+5)}.tm2'
                note = 'Game .parts slots; default body textures for preview'
                result.append(TextureSet(name, tuple(refs), count, note, display_name=f'Costume {variant+1}'))
    return result


def compatible_sets(materials, context, entry=None, cancelled=None, records=None):
    if cancelled and cancelled.is_set():
        return []
    if getattr(entry, 'texture_profile', ''):
        from koctool.model.body_textures import allocation_sets
        records = context.records() if records is None else records
        return allocation_sets(materials, records, getattr(entry,'texture_part_map',None), entry.texture_profile, cancelled,entry)
    if getattr(entry, 'texture_mode', '') == 'koc2-outfit':
        records = context.records() if records is None else records
        return outfit_sets(materials, records, getattr(entry, 'texture_part_map', None), cancelled)
    records = context.matching_records(materials) if records is None else records
    head = getattr(entry, 'texture_source_basis', '') == '12-model head set'
    if head:
        records=[r for r in records if r[0].index==getattr(entry,'texture_source_index',None)]
    result = []
    for source, signatures in records:
        if cancelled and cancelled.is_set():
            return []
        result.extend(native_sets(materials, source, signatures, head=head))
    preferred = getattr(entry, 'texture_source_index', None)
    return sorted(result, key=lambda item: (-item.count,
        not any(ref.entry.index == preferred for ref in item.pictures), item.pictures[0].entry.index,
        item.pictures[0].index))
