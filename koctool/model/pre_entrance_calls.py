"""The short name cue paired with the regular ring call (Tanaka's native bank)."""
from dataclasses import replace
from hashlib import sha256
import re
import struct

from koctool.archive.archive_injection import ArchivePlan, Replacement, build_archive
from koctool.model.wrestler_audio import ANNOUNCEMENT_BANKS, read_archive_entries

II = 'SLPM_656.02'
AFS = '/DATA/KC2FIRE.AFS'
KEY = 'entrance.pre'
BASES = {'SLPM_651.76': ('KOC1ACTU.BIN', 0xBC0),
         'SLPM_652.06': ('KOC2ACTU.BIN', 0xD2E), II: ('KC2FIRE.AFS', 0x155F)}
FIRST_CUSTOM = 9003 - 0x1325
HOOK, END = 0x2294AC, 0x229540
STOCK = '0403e2949723f4eb3235e878747cffba4e032e8fc6801dc3e62e6c0e6441d2eb'


def links(entries, edit):
    result = {}
    for i, e in enumerate(entries):
        match = re.fullmatch(r'kpre([0-9a-f]{4})\.adx', e.filename or '', re.I)
        if match:
            result[int(match[1], 16)] = i
    if edit:
        for i, change in edit.replacements.items():
            for kind, key, code in change.row_keys:
                if (kind, key) == ('sound', KEY):
                    result[code] = i
    return result


def address(profile, code, path, edits, files):
    archive, base = BASES[profile]
    if 0 <= code < ANNOUNCEMENT_BANKS[profile][0]:
        return archive, base + code
    if profile == II and FIRST_CUSTOM <= code < 32767:
        from koctool.model.afs_import import current_entries
        rows = current_entries(path, AFS, edits, files)
        index = links(rows, edits.get(AFS)).get(code)
        if index is not None:
            return archive, index
    return None


def recording(profile, code, path, edits, files):
    slot = address(profile, code, path, edits, files)
    if slot:
        return read_archive_entries(path, slot[0], [slot[1]], edits, files)[0]
    return None


def preview(profile, code, path, edits, files, cancelled):
    raw = recording(profile, code, path, edits, files)
    if raw is None or cancelled.is_set():
        return None
    if profile == II:
        from koctool.codecs.audio_preview import decode_stream
        return decode_stream(raw, cancelled)
    from koctool.codecs.psx_adpcm import decode_headerless_psx_adpcm_mono
    return decode_headerless_psx_adpcm_mono(raw, skip_bytes=16).reshape(-1, 1), 48000


def stage(profile, code, pcm, rate, path, edits, files, label, *, encoded=None):
    from koctool.model.part_sound_import import _archive, _current, _staged, encode_sound
    from koctool.archive.archive_injection import prepare_replacement
    from koctool.projects.project_replacements import ArchiveEdit
    slot = address(profile, code, path, edits, files)
    archive, base = BASES[profile]
    if slot is None and not (profile == II and FIRST_CUSTOM <= code < 32767):
        raise ValueError('This ring call has no supported pre-entrance slot.')
    key, doc, game, changes, baseline = _archive(archive, path, edits, files)
    template = _current(doc, changes, slot[1] if slot else base)
    if encoded is None:
        audio, = encode_sound('stream' if profile == II else 'adpcm', (template,), pcm, rate)
    else:
        from koctool.model.afs_import import encoded_sound
        (audio,), _ = encoded_sound(encoded, 'stream', (template,))
    if slot:
        return _staged(key, doc, game, changes, baseline, {slot[1]: audio}, label)
    index = max(len(doc.entries), max(changes, default=-1) + 1)
    if index >= 32767:
        raise ValueError('No signed AFS stream IDs remain.')
    value = prepare_replacement(doc, index, audio, 'Store uncompressed', label, game)
    changes[index] = replace(value, filename=f'kpre{code:04x}.adx', asset_data=audio,
                             creation=(audio, len(audio), 0), row_keys=(('sound', KEY, code),))
    return key, ArchiveEdit(doc, changes, game, None, baseline), build_archive(doc, changes, game)


def with_companion(update, source_profile, src, source_path, source_edits, source_files,
                   target_profile, dst, path, edits, files, cancelled, label):
    result = preview(source_profile, src, source_path, source_edits, source_files, cancelled)
    if cancelled.is_set():
        from concurrent.futures import CancelledError
        raise CancelledError()
    if result is None:
        return update
    key, edit, plan = update
    return stage(target_profile, dst, *result, path, {**edits, key: edit},
                 {**files, key: plan}, label)


def routine(first, count, start):
    from koctool.model.ascii_font import Code
    c = Code(HOOK)
    c.i(32, 'a1', 'v0', 0x19)
    c.i(35, 'v1', 'gp', -0x5FF0)
    c.shift('v0', 's0', 3)
    c.r(0x21, 'v0', 'v0', 's0')
    c.shift('v0', 'v0', 2)
    c.r(0x21, 'v0', 'v0', 'v1')
    c.i(37, 'a0', 'v0', 0x16)
    c.branch('tanaka', 'a1')
    c.li('v1', 3)
    c.branch('return', 'a1', 'v1', ne=True)
    c.move('v0', 'zero')
    c.li('a2', 0x1D4A)
    c.branch('native')
    c.li('a3', 0x1D83)
    c.label('tanaka')
    c.li('a2', 0x155F)
    c.li('a3', 0x16B5)
    c.label('native')
    c.i(13, 'v1', 'zero', 65535)
    c.branch('return', 'v1', 'a0')
    c.move('v0', 'a3')
    c.i(11, 'v1', 'a0', 344)
    c.branch('return', 'v1', ne=True)
    c.r(0x21, 'v0', 'a0', 'a2')
    c.branch('return', 'a1', ne=True)
    c.move('v0', 'zero')
    c.i(9, 'v1', 'a0', -first)
    c.i(11, 'a2', 'v1', count)
    c.branch('return', 'a2')
    c.nop()
    c.i(9, 'v0', 'v1', start)
    c.label('return')
    c.i(55, 's0', 'sp', 0)
    c.i(55, 'ra', 'sp', 8)
    c.ret()
    c.i(9, 'sp', 'sp', 16)
    return c.finish().ljust(END - HOOK, b'\0')


def patch(exe, first, count, start):
    from koctool.model.edit_text_catalogue import executable_offset
    pos = executable_offset(exe, HOOK, END - HOOK)
    old = exe[pos:pos + END - HOOK]
    if sha256(old).hexdigest() != STOCK:
        # Recognize only the exact code we install, with its three variable operands.
        previous = [-struct.unpack_from('<h', old, 24*4)[0],
                    struct.unpack_from('<H', old, 25*4)[0],
                    struct.unpack_from('<H', old, 28*4)[0]]
        if old != routine(*previous):
            raise ValueError('Unrecognized KOC II pre-entrance call lookup.')
    code = routine(first, count, start)
    if len(code) != len(old):
        raise ValueError('Pre-entrance lookup exceeds its original function.')
    return exe[:pos] + code + exe[pos + len(code):]


def build_bank(app, files, entries, catalogue):
    """Compile linked AFS IDs into a range. A single link needs no additional disc data."""
    from koctool.model.part_sound_import import _archive, _current
    edit = app.archive_edits.get(AFS)
    valid = {r['source'] - 1 for r in catalogue['24']}
    mapped = {k: i for k, i in links(entries, edit).items()
              if k in valid and FIRST_CUSTOM <= k < 32767 and 0 < i < len(entries)}
    if not mapped:
        return entries, (0, 0, 0)
    first, last = min(mapped), max(mapped)
    count = last - first + 1
    if len(mapped) == count and all(i == mapped[first] + k - first for k, i in mapped.items()):
        return entries, (first, count, mapped[first])
    # Only nonconsecutive links need a playback bank. Keep every project slot at its
    # original ID. Empty positions play a single silent ADX frame.
    import numpy as np
    from koctool.codecs.adx import pcm_to_adx
    silence = pcm_to_adx(np.zeros((32, 1), dtype=np.int16), 48000)
    _, doc, game, changes, _ = _archive('KC2FIRE.AFS', app.current_iso_path, app.archive_edits, files)
    start = len(entries)
    # Reuse a previously built bank when a built ISO is the new source.
    names = {e.filename: i for i, e in enumerate(entries) if e.filename and e.filename.startswith('kpbank')}
    bank = names.get(f'kpbank{first:04x}.adx')
    if bank is not None and all(names.get(f'kpbank{k:04x}.adx') == bank+k-first for k in range(first,last+1)):
        start = bank
    if start + count > 32767:
        raise ValueError('Linked pre-entrance calls exceed the signed AFS stream range.')
    for k in range(first, last + 1):
        audio = _current(doc, changes, mapped[k]) if k in mapped else silence
        changes[start + k - first] = Replacement(audio, len(audio), 0, filename=f'kpbank{k:04x}.adx')
    plan = build_archive(doc, changes, game)
    files[AFS] = plan
    return plan.entries, (first, count, start)

