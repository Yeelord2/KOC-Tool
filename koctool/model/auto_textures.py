"""Find preview candidates using exact, verified texture upload slots."""
from koctool.model.materials import material_mapping
from koctool.model.texture_catalog import TextureSourceIndex, source_signatures
from koctool.model.texture_sets import native_sets, compatible_sets


def ranked_candidates(materials, sources, preferred=()):
    candidates = [(entry, len(material_mapping(materials, signatures))) for entry, signatures in sources]
    return sorted((item for item in candidates if item[1]), key=lambda item: (-item[1], item[0].index not in preferred, item[0].index))


def find_candidate(materials, sources, related, cancelled, preferred=(), model_entry=None, *, use_selected=True):
    if cancelled.is_set():
        return None
    context = sources if isinstance(sources, TextureSourceIndex) else TextureSourceIndex(sources)
    selected = context.selected_sets.get(getattr(model_entry, 'index', None)) if use_selected else None
    if selected and not cancelled.is_set():
        if len(material_mapping(materials, [r.signature for r in selected.pictures])) == selected.count:
            return selected.load(context), selected.name, selected.count, 1
    if getattr(model_entry, 'texture_mode', '') in ('koc2-outfit','body-parts'):
        choices = compatible_sets(materials, context, model_entry, cancelled)
        if not choices or cancelled.is_set():
            return None
        choice = choices[0]
        return choice.load(context), choice.name, choice.count, len(choices)
    # Known archive relationships need only their own upload headers. Avoid
    # hashing and indexing thousands of unrelated textures on every selection.
    for entry in context.entries:
        if cancelled.is_set():
            return None
        if entry.index not in preferred:
            continue
        try:
            choices = native_sets(materials, entry, source_signatures(entry),
                head=getattr(model_entry, 'texture_source_basis', '') == '12-model head set')
            if choices:
                choice = choices[0]
                return choice.load(context), choice.name, choice.count, len(choices)
        except ValueError:
            continue
    choices = compatible_sets(materials, context, model_entry, cancelled)
    if (related and not cancelled.is_set() and (not choices or choices[0].count < len(materials))
            and getattr(model_entry,'texture_source_basis','')!='12-model head set'):
        choices += compatible_sets(materials, context.related_context(related), cancelled=cancelled)
    if not choices or cancelled.is_set():
        return None
    complete = [r for r in choices if r.count == len(materials)]
    if len(complete) != 1:
        return [], '', 0, len(choices)
    # A complete material match is a valid preview candidate, not proof of costume identity.
    # Try the next candidate if a matching header has an unsupported/corrupt pixel payload.
    for choice in complete:
        if cancelled.is_set():
            return None
        try:
            pictures = choice.load(context)
        except ValueError:
            continue
        return pictures, choice.name, choice.count, len(choices)
    return None
