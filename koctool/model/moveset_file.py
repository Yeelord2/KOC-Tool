"""Same-edition moveset exchange with embedded, lossless wrestler voices."""
import base64
import json
from dataclasses import replace
from pathlib import Path

from koctool.archive.archive_injection import build_archive, prepare_replacement
from koctool.model.edit_text_catalogue import EditTextCatalogue
from koctool.model.part_sound_import import sound_target
from koctool.model.roster_audio import voice_key
from koctool.model.sound_additions import prepare_add
from koctool.model.wrestler_import import Source, snapshot
from koctool.model.wrestler_import_conversion import options, parent
from koctool.model.wrestler_records import WrestlerRecords
from koctool.model.wrestler_sound_match import CatalogueReader, Recording
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.project_replacements import ArchiveEdit

FORMAT = 'KOC moveset'
FILTER = 'KOC movesets (*.kocmoves)'
MAX_BYTES = 16 * 1024 * 1024
VOICES = ('profile.voice1', 'profile.voice2')


def export_bytes(model, values, fields):
    owner = Source(model.assets, model.iso, model.edits, model.files)
    details = model.records.details
    voices = {}
    with CatalogueReader(owner, details) as reader:
        for key in VOICES:
            code = values[key]
            if code == 65535 or str(code) in voices:
                continue
            audio = reader.get(key, code).data
            voices[str(code)] = {
                'name': dict(details._options['voice1']).get(code) or f'Voice {code:04X}',
                'audio': [base64.b64encode(part).decode('ascii') for part in audio]}
    doc = {'format': FORMAT, 'version': 1, 'game': model.profile,
           'moves': {f.key: values[f.key] for f in fields if f.section == 'MOVES'},
           'voice_slots': [values[k] for k in VOICES], 'voices': voices}
    data = json.dumps(doc, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(data) > MAX_BYTES:
        raise ValueError('This moveset exceeds the 16 MiB file limit.')
    return data


def read_file(path, profile):
    with Path(path).open('rb') as handle:
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('This moveset exceeds the 16 MiB file limit.')
    doc = json.loads(data)
    if (not isinstance(doc, dict) or doc.get('format') != FORMAT
            or type(doc.get('version')) is not int or doc['version'] != 1):
        raise ValueError('Choose a supported .kocmoves file.')
    if doc.get('game') != profile:
        raise ValueError('This moveset uses a different game edition. For KOC1 to KOC2 use Import KOC1 moveset.')
    slots, voices = doc.get('voice_slots'), doc.get('voices')
    if (not isinstance(slots, list) or len(slots) != 2 or
            any(type(v) is not int or not 0 <= v <= 65535 for v in slots) or
            not isinstance(voices, dict) or set(voices) != {str(v) for v in slots if v != 65535}):
        raise ValueError('The moveset has an incomplete voice list.')
    if not isinstance(doc.get('moves'), dict):
        raise ValueError('The file is missing its move selections.')
    return doc


def recording_key(kind, data):
    if kind == 'bank':
        return voice_key(*data)
    from koctool.codecs.vag import parse_vag_header
    header = parse_vag_header(data[0][:48])
    if (header.Channels != 1 or not 1000 <= header.SampleRate <= 192000
            or not 32 <= header.DataSize <= len(data[0]) - 48):
        raise ValueError('Invalid wrestler voice recording.')
    return data[0][:32], data[0][48:48 + header.DataSize]


def install_voice(owner, details, template, name, audio, updates):
    stages, exe, new, _ = prepare_add(EditTextCatalogue(owner.assets), VOICES[0], template,
                                      name, owner.path, owner.edits, owner.files)
    owner.assets.executable = exe
    owner.assets.palette_engine.exe = exe
    archive, indices, _ = sound_target(details, VOICES[0], new)
    for path, edit, plan in stages:
        if path == '/DATA/' + archive:
            changes = dict(edit.replacements)
            for index, part in zip(indices, audio, strict=True):
                prior = changes[index]
                mode = 'Compress' if prior.comp_flag else 'Store uncompressed'
                native = prepare_replacement(edit.base, index, part, mode, 'Moveset voice', edit.game)
                changes[index] = replace(prior, data=native.data, comp_flag=native.comp_flag,
                    uncomp_size=native.uncomp_size, asset_data=part,
                    creation=(native.data, native.uncomp_size, native.comp_flag))
            edit = replace(edit, replacements=changes)
            plan = build_archive(edit.base, changes, edit.game)
        owner.edits[path], owner.files[path] = edit, plan
        updates[path] = edit
        if path == owner.assets.text.iso_key:
            owner.assets.text.install(edit.replacements)
    return new


def resolve_voices(owner, doc, context):
    updates = {}
    mapped = {65535: 65535}
    for number, entry in doc['voices'].items():
        context.check()
        details = WrestlerRecords(owner.assets).details
        kind = 'bank' if details.modern else 'vag'
        if (not isinstance(entry, dict) or not isinstance(entry.get('name'), str) or
                not isinstance(entry.get('audio'), list) or len(entry['audio']) != (2 if details.modern else 1)
                or not all(isinstance(s, str) for s in entry['audio'])):
            raise ValueError('Invalid embedded wrestler voice.')
        audio = tuple(base64.b64decode(s, validate=True) for s in entry['audio'])
        signature = recording_key(kind, audio)
        choices = dict(details._options['voice1'])
        code = int(number)
        with CatalogueReader(owner, details) as reader:
            for candidate in sorted(choices, key=lambda c: (c != code, c)):
                context.check()
                if candidate == 65535:
                    continue
                try:
                    sound = reader.get(VOICES[0], candidate)
                    candidate_key = recording_key(kind, sound.data)
                except (ValueError, KeyError, IndexError):
                    continue
                if candidate_key == signature:
                    mapped[code] = candidate
                    break
        if code not in mapped:
            Recording(kind, audio).pcm
            template = next(c for c in choices if c != 65535)
            mapped[code] = install_voice(owner, details, template, entry['name'], audio, updates)
    return dict(zip(VOICES, (mapped[n] for n in doc['voice_slots']))), updates


def move_values(records, row, moves):
    details = records.details
    fields = {f.key: f for f in details.fields(row) if f.section == 'MOVES'}
    if fields.keys() != moves.keys():
        raise ValueError('The file does not contain the full moveset layout for this edition.')
    for key, field in fields.items():
        value = moves[key]
        if type(value) is not int or not field.minimum <= value <= field.maximum:
            raise ValueError(f'Invalid value for {field.label}.')
    for key, value in moves.items():
        if key.startswith('clutch_transition.'):
            slot = int(key.split('.')[1])
            if value not in (slot, 12 + slot, 255):
                raise ValueError('Invalid clutch transition.')
        if not key.startswith('move.'):
            continue
        index = int(key.split('.')[1])
        setup = parent(details, index)
        if setup is not None:
            clutch = moves[f'move.{setup}']
            if (clutch == 0 if details.modern else clutch & 255 == 255):
                continue
        if value == 0 or (not details.modern and value == 255):
            continue
        if value not in dict(options(details, index, moves)):
            raise ValueError(f'{fields[key].label} uses a move missing from this project.')
    return dict(moves)


def import_file(model, identity, doc, context):
    row = model.row(identity)
    if row is None or model.profile != doc['game']:
        raise ValueError('The selected wrestler or game changed. Open the moveset again.')
    moves = move_values(model.records, row, doc['moves'])
    owner = Source(snapshot(model.assets), model.iso, dict(model.edits), dict(model.files))
    voices, edits = resolve_voices(owner, doc, context)
    records = WrestlerRecords(owner.assets)
    row = records.by_key[row.key]
    before = records.data(row)
    out = bytearray(before)
    # Apply the complete set together. Interactive parent edits reset child moves and tags.
    records.details.apply(row, out, {**moves, **voices}, restore=True)
    if not records.modern:
        from koctool.model.wrestler_legacy import update_move_dependencies
        update_move_dependencies(records.details, row, out, moves, records.details.read(row))
    files = {key: owner.files[key] for key in edits}
    if before != out:
        payloads = records._route_files(row, {row.appearance.file: bytes(out)})
        changes, plan = records.stage(payloads, repair_edit_base=False)
        t = records.text
        edits[t.iso_key] = ArchiveEdit(t.document, changes, t.game, None, t.baseline)
        files[t.iso_key] = plan
    if owner.assets.executable != model.assets.executable:
        files[owner.assets.executable_key] = FileReplacement(owner.assets.executable)
    context.check()
    return edits, files, identity
