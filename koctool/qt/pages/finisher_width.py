"""Width-only conversion of finisher drafts, preserving names and unrelated edits."""
from dataclasses import dataclass

from koctool.model import text_width
from koctool.model.wrestler_records import encoded_name


@dataclass
class Conversion:
    drafts: dict
    changed: int
    skipped: list


def convert_existing(model, drafts, width, *, identities=None, edited_only=False):
    if width not in text_width.WIDTHS: raise ValueError('Choose full or half width.')
    records = model.records
    if width == 'half' and not records.halfwidth_names:
        raise ValueError('Install Half-Width Text Support in Game Text before converting finishers to half width.')
    if edited_only and model.ensure_original() is None:
        raise ValueError('The original finisher names could not be read, so edited names cannot be identified.')
    result = dict(drafts)
    changed, skipped = 0, []
    for identity in dict.fromkeys(identities if identities is not None else model.by_identity):
        row = model.row(identity)
        if row is None: continue
        base = records.profile(row)['finisher']
        key = (identity, 'profile', 'finisher')
        current = str(drafts.get(key, base))
        if edited_only:
            original = model.original_row(identity)
            if original is None or current == model.original.profile(original)['finisher']: continue
        converted = text_width.convert(current, width)
        if converted == current: continue
        try: encoded_name(converted, 49 if model.modern else 52, fullwidth=False)
        except ValueError as exc:
            skipped.append((identity, str(exc)))
            continue
        if converted == base: result.pop(key, None)
        else: result[key] = converted
        result.pop((identity, 'restore', 'finisher'), None)
        changed += 1
    return Conversion(result, changed, skipped)
