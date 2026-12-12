"""Bind decoded texture pictures to model render keys without any UI toolkit.

Mirrors ModelTextureMixin._textures_loaded (and the Edit Mode composite
override) so every viewer resolves a model's materials the same way.
"""
from dataclasses import dataclass, field

from koctool.model.materials import material_mapping, model_materials


@dataclass
class TextureBinding:
    images: dict = field(default_factory=dict)        # label -> (PIL image, is_ps2_texture)
    metadata: dict = field(default_factory=dict)      # label -> picture metadata
    assignments: dict = field(default_factory=dict)   # render key (or None for all parts) -> label
    status: str = ''

    def label_for(self, block):
        key = block.get('render_key') or b''
        return self.assignments.get(key, self.assignments.get(None))

    @property
    def matched(self):
        return sum(1 for key, label in self.assignments.items() if key is not None and label)


def scene_materials(scene):
    return model_materials(scene['model_data'], scene['blocks']) if scene.get('model_data') else {}


def bind(scene, pictures, *, materials=None, entry=None, start=0):
    """Return a TextureBinding for ``pictures`` = [(name, image, ps2, metadata?), ...]."""
    binding = TextureBinding()
    if not pictures:
        return binding
    assembled = all(len(p) > 3 and 'assembly_keys' in p[3] for p in pictures)
    if scene.get('composite') or assembled:
        # Edit Mode assemblies carry their verified placement per picture.
        for serial, picture in enumerate(pictures, start + 1):
            name, image, ps2 = picture[:3]
            metadata = picture[3] if len(picture) > 3 else {}
            label = f'{serial}: {name}'
            binding.images[label] = (image, ps2)
            binding.metadata[label] = metadata
            for key in metadata.get('assembly_keys', ()):
                binding.assignments[key] = label
        binding.status = f'{len(binding.images)} texture picture(s)'
        return binding
    materials = scene_materials(scene) if materials is None else materials
    try:
        from koctool.model.head_layers import scene_head_layers
        if scene_head_layers(materials, scene['blocks'], scene.get('chunks', ()), scene.get('geometry_cache', {}), entry):
            from koctool.model.texture_sets import head_picture_bindings
            pictures = head_picture_bindings(materials, pictures)
    except (KeyError, ValueError, AttributeError):
        pass
    sets, manual = {}, []
    for serial, picture in enumerate(pictures, start + 1):
        name, image, ps2 = picture[:3]
        metadata = picture[3] if len(picture) > 3 else {}
        label = f'{serial}: {name}'
        binding.images[label] = (image, ps2)
        binding.metadata[label] = metadata
        if metadata.get('signature') is not None and materials:
            sets.setdefault(metadata['source'], []).append((label, metadata['signature']))
        else:
            manual.append(label)
    for entries in sets.values():
        mapping = material_mapping(materials, [signature for _, signature in entries])
        for key, index in mapping.items():
            binding.assignments[key] = entries[index][0]
    if sets:
        binding.status = f'{binding.matched} / {len(materials)} material slots matched'
    elif manual:
        binding.assignments = {None: manual[0]}
        embedded = any(len(p) > 3 and p[3].get('embedded') for p in pictures)
        binding.status = ('Embedded icon texture' if embedded else
                          f'{len(binding.images)} picture(s), assigned to all parts (no material metadata)')
    return binding


def block_roles(scene):
    """{block index: role} for assembled wrestlers ('Blood', 'Glasses', 'Head', …)."""
    named = scene.get('prepared_part_names')
    if isinstance(named, (tuple, list)) and named and isinstance(named[0], dict):
        return dict(named[0])
    return {}


def default_hidden(scene, *, show_glasses=False):
    """Layers the legacy viewers hide by default: blood, and glasses unless requested."""
    hidden_roles = {'Blood'} | (set() if show_glasses else {'Glasses'})
    return {index for index, role in block_roles(scene).items() if role in hidden_roles}


def bind_automatic(scene, result, *, materials=None, entry=None):
    """Bind an auto_textures.find_candidate result: (pictures, set name, count, candidates)."""
    if not result:
        return TextureBinding(status='No matching archive texture found')
    pictures, name, count, candidates = result
    if not pictures:
        return TextureBinding(status=f'{candidates:,} compatible sets; no default allocation identified')
    binding = bind(scene, pictures, materials=materials, entry=entry)
    total = len(materials if materials is not None else scene_materials(scene)) if not scene.get('composite') else 0
    binding.status = f'{name}' + (f' · {count}/{total} slots' if total else '')
    return binding
