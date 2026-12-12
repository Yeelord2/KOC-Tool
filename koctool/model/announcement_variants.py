"""Per-announcer recordings for appended KOC II ring announcement slots."""
from concurrent.futures import CancelledError
from dataclasses import replace
import re

from koctool.archive.archive_injection import Replacement, build_archive
from koctool.model.pre_entrance_calls import AFS, FIRST_CUSTOM, II
from koctool.model.wrestler_audio import ANNOUNCEMENT_BANKS, announcement_index

VARIANT_NAME = re.compile(r'kr([0-9a-f]{4})([0-3])\.adx', re.I)
# File 2006's sample fighter 観月 みつる uses catalogue call 0x157 (Original Wrestler).
OKITA_ORIGINAL_WRESTLER = announcement_index(II, 0x157, 3)


def links(entries):
    """Saved AFS filenames carry the destination code and the selected announcer."""
    result = {}
    for index, entry in enumerate(entries):
        match = VARIANT_NAME.fullmatch(entry.filename or '')
        if match and entry.block_size:
            code, announcer = int(match[1], 16), int(match[2])
            if code >= FIRST_CUSTOM:
                result.setdefault(code, {})[announcer] = index
    return result


def take_indices(entries, code):
    return links(entries).get(code, {})


def playback_index(code, announcer, takes):
    """Resolve an appended call for playback. Only an explicit take is writable."""
    if not announcer or not takes:
        return ANNOUNCEMENT_BANKS[II][1][0] + code
    if announcer in takes:
        return takes[announcer]
    if announcer == 3:
        return OKITA_ORIGINAL_WRESTLER
    return None


def silence():
    import numpy as np
    from koctool.codecs.adx import pcm_to_adx
    return pcm_to_adx(np.zeros((32, 1), dtype=np.int16), 48000)


def stage(update, code, takes, cancelled):
    """Store distinct recordings. A silent marker makes missing takes intentional."""
    from koctool.model.part_sound_import import _current, encode_sound
    key, edit, plan = update
    if key != AFS or code < FIRST_CUSTOM:
        raise ValueError('Choose an appended KOC II announcement slot.')
    existing = take_indices(plan.entries, code)
    changes = dict(edit.replacements)
    _, bases = ANNOUNCEMENT_BANKS['SLPM_656.02']
    template = _current(edit.base, changes, bases[0] + code)
    # KOC1 provides no Okita take. Preserve any Okita variation already installed.
    wanted = {speaker: take for speaker, take in takes.items() if speaker in (1, 2)}
    if not wanted and not existing:
        wanted[0] = None
    for speaker, take in wanted.items():
        if cancelled.is_set():
            raise CancelledError()
        if speaker in existing:
            continue
        index = max(len(edit.base.entries), max(changes, default=-1) + 1)
        if index >= 32767:
            raise ValueError('No signed AFS stream IDs remain.')
        payload = silence() if take is None else encode_sound('stream', (template,), *take)[0]
        changes[index] = Replacement(payload, len(payload), 0, 'Imported ring announcer take',
                                     asset_data=payload, filename=f'kr{code:04x}{speaker}.adx',
                                     creation=(payload, len(payload), 0))
    if len(changes) == len(edit.replacements):
        return update
    return key, replace(edit, replacements=changes), build_archive(edit.base, changes, edit.game)


def build_bank(app, files, entries, catalogue):
    """Translate sparse project slots into the contiguous range the game reads."""
    from koctool.archive.archive_injection import ArchivePlan
    from koctool.archive.file_types import decoded_plan_entry
    from koctool.model.part_sound_import import _archive, _current
    valid = {r['source'] - 1 for r in catalogue['24']}
    managed = {code: takes for code, takes in links(entries).items() if code in valid}
    if not managed:
        return entries, (0, 0, 0)
    first, last = min(managed), max(managed)
    count = last - first + 1
    start = len(entries)
    names = {entry.filename: i for i, entry in enumerate(entries)
             if entry.filename and entry.filename.startswith('krbank')}
    prior = names.get(f'krbank{first:04x}1.adx')
    if prior is not None and all(names.get(f'krbank{code:04x}{speaker}.adx') == prior + 3*(code-first) + speaker-1
                                 for code in range(first, last+1) for speaker in (1, 2, 3)):
        start = prior
    if start + count*3 > 32767:
        raise ValueError('Ring announcer variants exceed the signed AFS stream range.')
    key, doc, game, changes, _ = _archive('KC2FIRE.AFS', app.current_iso_path, app.archive_edits, files)
    # The short name call compiler runs first and may have generated its own bank.
    previous = files.get(key)
    for i, entry in enumerate(entries):
        if isinstance(previous, ArchivePlan) and entry.filename and entry.filename.startswith('kpbank'):
            data = decoded_plan_entry(previous, i)
            changes[i] = Replacement(data, len(data), 0, filename=entry.filename)
    quiet = silence()
    for code in range(first, last + 1):
        takes = managed.get(code)
        for speaker in (1, 2, 3):
            source = playback_index(code, speaker, takes) if code in valid else None
            audio = _current(doc, changes, source) if source is not None else quiet
            index = start + 3*(code-first) + speaker-1
            changes[index] = Replacement(audio, len(audio), 0, filename=f'krbank{code:04x}{speaker}.adx')
    plan = build_archive(doc, changes, game)
    files[key] = plan
    return plan.entries, (first, count, start)
