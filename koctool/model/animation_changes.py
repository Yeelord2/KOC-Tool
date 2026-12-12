"""Per-clip change tracking, including individual clips in legacy motion banks."""
from hashlib import sha256
from koctool.archive.file_types import decoded_entry
from koctool.codecs.motion_bundle import split
from koctool.codecs.LZSS import inspect_comp
from koctool.model.wrestler_audio import read_archive_entries


def fingerprint(data):
    # Bank alignment is storage, not part of the animation.
    _, end = inspect_comp(data)
    return sha256(data[:end]).digest()


def changed_clips(library):
    source = library.source
    changed = {}
    if library.legacy:
        text = source.assets.text
        for bank, clips in library.banks.items():
            index = library.start + bank - 1
            if index not in text.replacements and text.original_document is text.document:
                continue
            original = split(decoded_entry(text.original_document, index))
            for identity, raw in enumerate(clips):
                value = fingerprint(raw)
                if identity >= len(original) or value != fingerprint(original[identity]):
                    changed[bank, identity] = value
        return changed
    key = '/DATA/KC2FIRE.MVS'
    edit = source.edits.get(key)
    if not edit and key not in source.files:
        return changed
    count = len(library.rows)
    if edit and edit.baseline_replacement is None:
        identities = {i if i < 0x208a else i-0x208a for i in edit.replacements}
        identities = sorted(i for i in identities if i < count)
    else:
        identities = list(range(count))
    if not identities:
        return changed
    slots = {i: ((i, 0x208a+i) if i < 0x208a else (0x208a+i,)) for i in identities}
    indices = tuple(n for i in identities for n in slots[i])
    current = dict(zip(indices,read_archive_entries(source.path, 'KC2FIRE.MVS', indices, source.edits, source.files)))
    # Either the preload or on-demand copy can be edited in Archive Explorer.
    # Newly appended IDs have no retail/preload counterpart.
    old_indices = tuple(n for i in identities if i < 0x208a for n in slots[i])
    old = dict(zip(old_indices, read_archive_entries(source.path, 'KC2FIRE.MVS',old_indices,{},{}))) if old_indices else {}
    for identity in identities:
        value = tuple(fingerprint(current[n]) for n in slots[identity])
        original = tuple(fingerprint(old[n]) for n in slots[identity]) if identity < 0x208a else None
        if value != original:
            changed[0, identity] = value
    return changed


class AnimationChanges:
    def __init__(self, library):
        self.current = changed_clips(library)
        self.saved = dict(self.current)

    def refresh(self, library):
        self.current = changed_clips(library)

    def accept(self):
        self.saved = dict(self.current)

    def status(self, row):
        key = row.bank, row.identity
        if self.current.get(key) != self.saved.get(key):
            return 'changed'
        return 'saved' if key in self.current else ''
