"""Propose known English tooltip translations through the existing text encoders."""
from dataclasses import dataclass, field
import re

from koctool.model import caption_english, text_width

TEXT_KINDS = {'part', 'indexed', 'move', 'exe', 'fixed', 'archive_text', 'mm_page', 'dojo_line'}
JAPANESE = re.compile(r'[\u3040-\u30ff\u3400-\u9fff\uff61-\uff9f]')


@dataclass
class TranslationBatch:
    values: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)
    skipped: list = field(default_factory=list)


def all_refs(c):
    """Native text references, avoiding duplicate raw views of structured files."""
    refs = list(c.menu_text) + list(c.menu_labels)
    for groups in (c.promotions, c.profile_options, c.skill_options):
        for items in groups.values():
            refs.extend(item if hasattr(item, 'kind') else item[1] for item in items)
    for items in c.skill_descriptions.values():
        refs.extend(items)
    for side in c.parameter_refs:
        refs.extend(ref for _, ref in side)
    for pair in c.moves:
        for group in pair:
            refs.extend(group.rows)
            if group.ref is not None: refs.append(group.ref)
    for group in c.logic:
        refs.extend(group.rows)
        if group.ref is not None: refs.append(group.ref)
    for category, items in c.source.categories.items():
        refs.extend(c.part(int(category), index) for index in range(len(items)))
    covered = {ref.file for ref in refs}
    # Include complete indexed menus and every live Move Edit family.
    for number in ((1444, 1446, 2009) if c.modern else ()):
        refs.extend(c.file_refs(number)); covered.add(number)
    dialogue_files = set()
    for _, _, factory, _ in c.dialogue_groups():
        items = tuple(factory()); refs.extend(items)
        dialogue_files.update(ref.file for ref in items)
    from koctool.model.game_text_catalogue import II_DESCRIPTIONS
    identified = {number for number, _ in c.mode_sources()}
    if c.modern: identified.update(II_DESCRIPTIONS)
    for item in c.files:
        if item.number not in covered | dialogue_files:
            # Bulk mode uses identified game lists. Raw/inferred binary text
            # can still be translated explicitly from Current list.
            if item.number not in identified: continue
            try: refs.extend(c.file_refs(item.number))
            except (ValueError, IndexError, KeyError, UnicodeError): continue
    return tuple(dict.fromkeys(ref for ref in refs if ref.kind in TEXT_KINDS))


def propose(catalogue, refs, width, *, drafted=(), progress=None, cancelled=None):
    """Leave edited entries intact; skip any translation the normal editor rejects."""
    from concurrent.futures import CancelledError
    result = TranslationBatch()
    drafted = set(drafted)
    draft_kinds = {}
    for ref in drafted:
        if hasattr(ref, 'file'): draft_kinds.setdefault(ref.file, set()).add(ref.kind)
    refs = tuple(dict.fromkeys(refs))
    for index, ref in enumerate(refs):
        if cancelled is not None and cancelled.is_set(): raise CancelledError()
        if progress and index % 40 == 0:
            progress('Checking available English translations…', int(index * 100 / max(1, len(refs))))
        if ref.kind not in TEXT_KINDS: continue
        try:
            current = catalogue.read(ref)
            if not isinstance(current, str) or not JAPANESE.search(current): continue
            translated = caption_english.describe(current)
            if not translated or translated == current: continue
            reason = ''
            if (ref in drafted or current != catalogue.default(ref) or
                    ref.file in draft_kinds and ref.kind not in draft_kinds[ref.file]):
                reason = 'Existing project edit kept'
            elif text_width.is_script(catalogue, ref):
                reason = 'Raw script syntax: edit this entry manually'
            elif caption_english._CODE.match(current):
                reason = 'Script/code prefix: edit this entry manually'
            elif text_width.FORMAT_TOKEN.findall(current) != text_width.FORMAT_TOKEN.findall(translated):
                reason = 'Formatting placeholders differ'
            value = text_width.convert(translated, width)
            if not reason:
                reason = text_width.validate(catalogue, ref, value)
            if reason:
                result.skipped.append((ref, current, translated, reason))
            else:
                result.values[ref] = value
                result.rows.append((ref, current, value))
        except (ValueError, IndexError, KeyError, UnicodeError) as exc:
            result.skipped.append((ref, '', '', str(exc)))
    # Check interactions as one operation too. This builds native payloads,
    # without rebuilding an ISO or changing the project.
    if result.values:
        catalogue.edited_many(result.values, restore=set(result.values))
    return result
