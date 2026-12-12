"""Find identical KOC II recordings and relink the wrestler fields that use them."""
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from types import SimpleNamespace
import struct

from koctool.model.afs_import import current_entries
from koctool.model.edit_presets import read_records, string
from koctool.model.stable_records import StableRecords
from koctool.model.stored_copies import HIDDEN_FILES
from koctool.model.wrestler_audio import ENTRANCE_BASES, announcement_index, catalogue_sound_id, voice_sample
from koctool.model.wrestler_details import ENTRANCE, PROFILE_BITS, Field
from koctool.model.wrestler_sound_match import CatalogueReader, stream_digest
from koctool.model import announcement_variants as variants
from koctool.model import pre_entrance_calls as pre


VOICE = 'voice'
ROLES = {VOICE: 'Wrestler voices', **{cat: ENTRANCE[cat][0] for cat in ENTRANCE_BASES}}
AUDIO_ERRORS = (ValueError, IndexError, KeyError, OSError, StopIteration, struct.error)


def references(row):
    for label in ('voice1', 'voice2'):
        bit, width = PROFILE_BITS[label]
        yield VOICE, Field('profile.' + label, 'PROFILE', 'Voice ' + label[-1],
                           (row.offset - 0xA8 + 0x7A,), bit, width, maximum=(1 << width) - 1)
    for cat in ENTRANCE_BASES:
        label, offset, width, _ = ENTRANCE[cat]
        yield cat, Field(f'entrance.{cat}', 'ENTRANCE', label, (row.offset + offset,), width=width,
                         maximum=(1 << width) - 1)


def sound_slots(text):
    voices = text.read(1454)
    if len(voices) % 48:
        raise ValueError('The voice catalogue has an incomplete row.')
    result = {VOICE: {struct.unpack_from('<H', voices, p + 44)[0]: string(voices[p:p+44])
                      for p in range(0, len(voices), 48)}}
    for cat in ENTRANCE_BASES:
        result[cat] = {catalogue_sound_id(text.profile, row['source']): row['name']
                       for row in text.categories[str(cat)]}
    for choices in result.values():
        choices.pop(65535, None)
    return result


def voice_assets(text, code):
    if not 0 <= code < 32767:
        raise ValueError('Voice ID is outside the supported range.')
    header, body = (text.read(2*code + n) for n in (6, 7))
    sample, _ = voice_sample(header, body)
    if len(sample) <= 16 or len(sample) % 16:
        raise ValueError('Voice sample is empty or truncated.')
    return header, body


def voice_key(header, body):
    """Keep instrument and playback settings, excluding unused bank alignment."""
    from koctool.codecs.soundbank import sections
    sample, _ = voice_sample(header, body)
    blocks = sections(header)
    metadata = bytearray(header)
    start = len(body) - len(sample)
    if not any(body[:start]):
        for block in blocks:
            offset = block['offset']
            if block['name'] == 'Vagi':
                record = offset + struct.unpack_from('<I', header, offset + 16)[0]
                struct.pack_into('<I', metadata, record, 0)
            elif block['name'] == 'Head' and block['size'] >= 20:
                if struct.unpack_from('<I', header, offset + 16)[0] == len(body):
                    struct.pack_into('<I', metadata, offset + 16, len(sample))
        body = sample
    end = blocks[-1]['offset'] + blocks[-1]['size']
    if not any(metadata[end:]):
        del metadata[end:]
    return sha256(metadata).digest(), sha256(body).digest()


def stream_indices(role, code, companions):
    if role != 24:
        return (ENTRANCE_BASES[role] + code,)
    from koctool.model.wrestler_audio import ANNOUNCEMENT_BANKS
    limit, bases = ANNOUNCEMENT_BANKS[pre.II]
    if 0 <= code < limit:
        # A native call is one choice for all four announcers and both short cues.
        return (*(announcement_index(pre.II, code, i) for i in range(len(bases))),
                pre.BASES[pre.II][1] + code, 0x1D4A + code)
    if code >= pre.FIRST_CUSTOM:
        return (bases[0] + code, companions.get(code))
    raise ValueError('Ring announcement ID is outside the supported banks.')


def audio_context(text, path, edits, files):
    return CatalogueReader(SimpleNamespace(path=path, assets=SimpleNamespace(text=text),
                                           edits=edits, files=files), None)


def archives(path, edits, files):
    entries = current_entries(path, pre.AFS, edits, files)
    return entries, pre.links(entries, edits.get(pre.AFS))


@dataclass(frozen=True)
class Assignment:
    file: int
    roster: int
    attire: int
    name: str
    field: Field
    code: int


@dataclass(frozen=True)
class Duplicate:
    role: int | str
    slots: tuple
    assignments: tuple


def roster_rows(text):
    for bank in StableRecords(text).banks:
        if bank.scenario is not None or bank.file in HIDDEN_FILES:
            continue
        data = text.read(bank.file)
        yield bank.file, data, read_records(text.profile, bank.file, data)


def duplicate_groups(text, path, edits, files, *, context):
    entries, companions = archives(path, edits, files)
    by_code = defaultdict(list)
    for number, data, rows in roster_rows(text):
        for row in rows:
            context.check()
            for role, field in references(row):
                code = field.read(data)
                if code != 65535:
                    by_code[role, code].append(Assignment(number, row.roster, row.costume,
                                                          row.name, field, code))
    result = []
    takes = variants.links(entries)
    quiet = stream_digest(variants.silence())
    streams = {}

    def digest(index):
        if index is None:
            return quiet  # The compiler emits this exact stream for a missing alternate take.
        if not 0 <= index < len(entries) or not entries[index].block_size:
            raise ValueError('Missing AFS entry.')
        if index not in streams:
            streams[index] = stream_digest(reader.read('KC2FIRE.AFS', (index,))[0])
        return streams[index]

    with audio_context(text, path, edits, files) as reader:
        for role, choices in sound_slots(text).items():
            context.progress(f'Comparing {ROLES[role].lower()}…')
            hashes = defaultdict(list)
            for code, name in choices.items():
                context.check()
                try:
                    if role == VOICE:
                        key = voice_key(*voice_assets(text, code))
                    else:
                        indices = stream_indices(role, code, companions)
                        if role == 24 and code >= pre.FIRST_CUSTOM:
                            short = companions.get(code)
                            if short is None:
                                continue
                            indices = (*(variants.playback_index(code, speaker, takes.get(code))
                                         for speaker in range(4)), short)
                        key = tuple(digest(index) for index in indices)
                    hashes[key].append((code, name))
                except AUDIO_ERRORS:
                    continue
            for group in hashes.values():
                if len(group) < 2:
                    continue
                slots = tuple(sorted(group))
                assignments = tuple(item for code, _ in slots for item in by_code[role, code])
                result.append(Duplicate(role, slots, assignments))
    return sorted(result, key=lambda g: (not any(a.code != g.slots[0][0] for a in g.assignments),
                                         not g.assignments, g.role != VOICE, -len(g.assignments), g.slots[0][0]))


def relink(text, group, keep):
    return relink_many(text, [(group, keep)])


def relink_many(text, choices):
    changed = {}
    for group, keep in choices:
        if keep not in dict(group.slots):
            raise ValueError('Choose a recording from this duplicate group.')
        for assignment in group.assignments:
            if assignment.code == keep:
                continue
            if assignment.file not in changed:
                changed[assignment.file] = bytearray(text.read(assignment.file))
            data = changed[assignment.file]
            if assignment.field.read(data) != assignment.code:
                raise ValueError('An assignment changed. Scan for duplicates again.')
            assignment.field.write(data, keep)
    return {number: bytes(data) for number, data in changed.items()}
