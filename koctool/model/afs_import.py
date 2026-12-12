"""Read external AFS packs and stage audio slots or a compatible complete archive."""
from dataclasses import dataclass, field
from pathlib import Path
import mmap
import unicodedata

from koctool.archive.archive_injection import ArchivePlan, parse_archive
from koctool.model.wrestler_audio import ANNOUNCEMENT_BANKS, RING_ANNOUNCER_NAMES
from koctool.projects.file_replacement import FileReplacement


RING_ANNOUNCERS = tuple(zip(RING_ANNOUNCER_NAMES, ANNOUNCEMENT_BANKS['SLPM_656.02'][1]))
SOURCE_CATEGORIES = (
    ('theme', 'Entrance themes'), ('speech', 'Introductory speeches'),
    ('call', 'Entrance call names'), ('announcement', 'Ring announcements'),
    ('precall', 'Pre-entrance name calls · Tanaka'),
    ('promotion', 'Promotion calls'), ('other', 'Other entries'),
)
KOC2_AFS = '/DATA/KC2FIRE.AFS'


@dataclass(frozen=True)
class SourceSound:
    title: str
    original: str
    category: str = 'other'
    announcer: int | None = None
    ring_code: int | None = None


def source_sounds(text, entries):
    """Labels for the source disc's stream slots, independent of destination edits."""
    from koctool.archive.file_types import decoded_entry
    from koctool.model import dev_files, promotion_calls
    from koctool.model.caption_english import describe
    from koctool.model.edit_text import parse_catalog
    from koctool.model.wrestler_audio import ENTRANCE_BASES, announcement_index, catalogue_sound_id

    disc = text.original_document
    groups = parse_catalog(decoded_entry(disc, text.number - 1))
    sounds = {}

    def add(index, name, category='other', announcer=None, ring_code=None):
        if 0 <= index < len(entries) and entries[index].block_size and entries[index].filename:
            title = describe(name) or unicodedata.normalize('NFKC', name)
            sounds[index] = SourceSound(title, name, category, announcer, ring_code)

    if len(disc.entries) > dev_files.HEADER:
        script = decoded_entry(disc, dev_files.SCRIPT)
        header = decoded_entry(disc, dev_files.HEADER)
        for index, filename, _, spoken, _ in dev_files.sounds(script, header):
            if index < len(entries) and filename.casefold() == (entries[index].filename or '').casefold():
                if spoken and spoken != 'SFD':
                    add(index, spoken)
        for announcer, recordings in promotion_calls.recordings(script, header).items():
            for index, name in recordings:
                if index in sounds:
                    add(index, name, 'promotion', announcer)

    for number, category in ((21, 'speech'), (22, 'theme'), (23, 'call'), (24, 'announcement')):
        for row in groups.get(str(number), ()):
            code = catalogue_sound_id(text.profile, row['source'])
            if code == 65535:
                continue
            if category == 'announcement':
                limit, bases = ANNOUNCEMENT_BANKS[text.profile]
                announcers = range(len(bases)) if code < limit else (0,)
                for announcer in announcers:
                    add(announcement_index(text.profile, code, announcer), row['name'], category, announcer, code)
                from koctool.model.pre_entrance_calls import BASES, links
                companion = BASES[text.profile][1] + code if code < limit else links(entries, None).get(code)
                if companion is not None:
                    add(companion, row['name'], 'precall', 0, code)
            else:
                add(ENTRANCE_BASES[number] + code, row['name'], category)
    return sounds


def match_source_sounds(entries, reference, sounds):
    """Match named entries, or recover names from an intact KOC II slot layout."""
    if not reference or not sounds:
        return {}
    filenames = [(entry.filename or '').casefold() for entry in entries]
    original = [(entry.filename or '').casefold() for entry in reference]

    def placeholder(name, index):
        return not name or name in (f'unnamed_{index}.adx', f'unnamed_{index}.bin')

    stock_names = any(not placeholder(name, index) for index, name in enumerate(original))
    named_order = stock_names and filenames[:len(original)] == original
    # Some KOC II patches replace the directory with sequential placeholder
    # names without moving the streams. Verify every offset before trusting IDs.
    native_layout = len(entries) >= len(reference) and all(
        entry.offset == stock.offset and bool(entry.block_size) == bool(stock.block_size)
        and (filenames[index] == original[index] or placeholder(filenames[index], index))
        for index, (entry, stock) in enumerate(zip(entries, reference))
    )
    if named_order or native_layout:
        return {index: sound for index, sound in sounds.items() if entries[index].block_size}

    by_name = {}
    for index, name in enumerate(original):
        if not placeholder(name, index):
            by_name.setdefault(name, []).append(index)
    result = {}
    for index, name in enumerate(filenames):
        matches = by_name.get(name, ())
        if len(matches) == 1 and matches[0] in sounds and entries[index].block_size:
            result[index] = sounds[matches[0]]
    return result


@dataclass(frozen=True)
class AfsPack:
    path: str
    stamp: tuple
    entries: tuple
    sounds: dict = field(default_factory=dict)

    def label(self, index):
        return self.entries[index].filename or f'file{index:04X}'

    def title(self, index):
        sound = self.sounds.get(index)
        return sound.title if sound else ''

    def check(self):
        if file_stamp(self.path) != self.stamp:
            raise ValueError('The source AFS changed after it was opened. Open it again before importing.')

    def read(self, index):
        self.check()
        if not 0 <= index < len(self.entries): raise ValueError('The source AFS entry no longer exists.')
        entry = self.entries[index]
        if not entry.block_size: raise ValueError('This AFS entry is empty.')
        with open(self.path, 'rb') as handle:
            handle.seek(entry.offset)
            payload = handle.read(entry.block_size)
        self.check()
        if len(payload) != entry.block_size: raise ValueError('The source AFS entry is truncated.')
        return payload


def file_stamp(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns, stat.st_ino


def open_pack(path, *, reference=(), sounds=None):
    """Read only the TOC/filename directory; never keep a multi-GB copy in RAM."""
    path = str(Path(path).resolve())
    stamp = file_stamp(path)
    if not stamp[0]: raise ValueError('The selected AFS is empty.')
    with open(path, 'rb') as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
        if mapped[:4] != b'AFS\0': raise ValueError('Choose an AFS archive (AFS header not found).')
        document = parse_archive(mapped)
        entries = document.entries
        del document
    if file_stamp(path) != stamp: raise ValueError('The AFS changed while it was being opened. Try again.')
    return AfsPack(path, stamp, entries, match_source_sounds(entries, reference, sounds) if sounds else {})


def current_entries(iso_path, key, edits, files):
    """The destination's effective table, including earlier queued imports."""
    edit = edits.get(key)
    if edit is not None:
        plan = files.get(key)
        if isinstance(plan, ArchivePlan): return plan.entries
        from koctool.archive.archive_injection import build_archive
        return build_archive(edit.base, edit.replacements, edit.game).entries
    value = files.get(key)
    if isinstance(value, ArchivePlan): return value.entries
    if isinstance(value, FileReplacement):
        document = parse_archive(value.data)
        if document.kind != 'afs': raise ValueError('The destination is not an AFS archive.')
        return document.entries
    if value: return open_pack(value).entries
    from koctool.iso.inventory_reader import IsoImage
    with IsoImage(iso_path) as iso:
        entry = next((e for e in iso.entries if e.path == key), None)
        if entry is None: raise ValueError('The selected AFS does not exist in this game.')
        view = iso.view(entry)
        try:
            document = parse_archive(view)
            if document.kind != 'afs': raise ValueError('The destination is not an AFS archive.')
            entries = document.entries
            del document
        finally: view.release()
    return entries


def whole_problem(pack, target_entries):
    """A whole archive must keep every currently allocated slot addressable."""
    pack.check()
    required = [i for i, entry in enumerate(target_entries) if entry.block_size]
    missing = [i for i in required if i >= len(pack.entries) or not pack.entries[i].block_size]
    if missing:
        return (f'This AFS has {len(pack.entries):,} entries and leaves {len(missing):,} required destination '
                f'slots missing or empty (first: {missing[0]:04X}). Use Individual sounds to import this pack.')
    return ''


def decode_entry(pack, index, cancelled=None):
    from koctool.archive.file_types import detect_asset
    from koctool.conversion.audio_conversion import decode_audio_bytes
    if cancelled is not None and cancelled.is_set(): return None
    payload = pack.read(index)
    info = detect_asset(payload)
    if info.family != 'audio' or info.format not in ('adx', 'vag', 'wav', 'mp3'):
        raise ValueError('This entry is not supported audio. Choose an ADX, VAG, WAV or MP3 entry.')
    pcm, decoded = decode_audio_bytes(payload, info.format)
    if cancelled is not None and cancelled.is_set(): return None
    return pcm, decoded.sample_rate


def target_sound(details, row, announcer=0):
    """Resolve the same destination for preview and replacement."""
    from koctool.model.part_sound_import import sound_target

    return sound_target(details, row['key'], row['code'], announcer=announcer)


def preview_target(target, row, announcer, cancelled):
    from koctool.model.wrestler_audio import prepare_audio

    return prepare_audio(target.catalogue.details, row['key'], row['code'], target.iso,
                         target.edits, target.files, cancelled, announcer=announcer)


def encoded_sound(payload, kind, originals):
    """Preserve compatible ADX, including loops; convert other audio for its slot."""
    from koctool.archive.file_types import detect_asset
    from koctool.conversion.audio_conversion import decode_audio_bytes, probe_audio_bytes
    from koctool.model.part_sound_import import encode_sound
    source_info = detect_asset(payload)
    if source_info.family != 'audio' or source_info.format not in ('adx', 'vag', 'wav', 'mp3'):
        raise ValueError('Choose an ADX, VAG, WAV or MP3 audio entry.')
    pcm, source = decode_audio_bytes(payload, source_info.format)
    exact = False
    if kind == 'stream':
        native = detect_asset(originals[0])
        if native.format == source_info.format:
            destination = probe_audio_bytes(originals[0], native.format)
            exact = (source.sample_rate, source.channels) == (destination.sample_rate, destination.channels)
            if exact and native.format == 'adx':
                # Same codec/frame layout and ADX version; retain loop metadata,
                # histories and compressed samples without an extra lossy encode.
                exact = payload[4:7] == originals[0][4:7] and payload[18:20] == originals[0][18:20]
                if exact:
                    from koctool.codecs.adx import validate_adx_termination
                    try: validate_adx_termination(payload)
                    except ValueError: exact = False
    output = (payload,) if exact else encode_sound(kind, originals, pcm, source.sample_rate)
    return output, exact


@dataclass(frozen=True)
class AudioFilePack:
    """A validated snapshot, so queued audio never depends on a temporary file."""
    path: str
    payload: bytes = field(repr=False)
    conversion: str = ''

    def check(self):
        pass  # Immutable bytes are retained until Apply or removal from the queue.

    def read(self, index):
        if index != 0:
            raise ValueError('A single audio file has only one sound.')
        return self.payload

    def label(self, index):
        return Path(self.path).name

    def title(self, index):
        return self.label(index)


def open_audio_file(path, target, row, announcer=0, cancelled=None):
    """Validate a standalone file and prepare ADX before queueing an AFS slot."""
    from concurrent.futures import CancelledError
    from koctool.archive.file_types import detect_asset
    from koctool.conversion.audio_conversion import decode_audio_bytes
    from koctool.model.wrestler_audio import read_archive_entries

    def check():
        if cancelled is not None and cancelled.is_set():
            raise CancelledError()

    check()
    path = Path(path).resolve()
    if path.suffix.lower() not in ('.mp3', '.wav', '.adx'):
        raise ValueError('Choose an MP3, WAV or ADX audio file.')
    stamp = file_stamp(path)
    payload = path.read_bytes()
    if file_stamp(path) != stamp:
        raise ValueError('The audio file changed while it was being read. Choose it again.')
    source = detect_asset(payload)
    if source.family != 'audio' or source.format not in ('mp3', 'wav', 'adx'):
        raise ValueError('This file does not contain supported MP3, WAV or ADX audio.')
    if row['key'] == 'entrance.pre':
        from koctool.model.pre_entrance_calls import BASES, II, address
        archive, index = address(II, row['code'], target.iso, target.edits, target.files) or BASES[II]
        indices, kind = (index,), 'stream'
    else:
        from koctool.model.part_sound_import import project_sound_target
        archive, indices, kind = project_sound_target(target.catalogue.details, row['key'], row['code'],
                                                       target.iso, target.edits, target.files, announcer=announcer)
    check()
    if kind == 'stream':
        originals = read_archive_entries(target.iso, archive, indices, target.edits, target.files)
        if detect_asset(originals[0]).format != 'adx':
            raise ValueError('The selected slot is not an ADX sound slot.')
        output, exact = encoded_sound(payload, kind, originals)
        payload = output[0]
        conversion = 'ADX retained' if exact else 'Converted to ADX'
    else:
        # Short wrestler voices use paired native sound banks, not ADX streams.
        # Validate now; stage_entry converts directly to that bank on Apply.
        decode_audio_bytes(payload, source.format)
        conversion = 'Native voice-bank conversion on Apply'
    check()
    return AudioFilePack(str(path), payload, conversion)


def stage_entry(catalogue, target, pack, index, iso_path, edits, files, *, announcer=0):
    """Preserve compatible encoded audio; otherwise convert for the chosen slot."""
    from koctool.model.part_sound_import import _archive, _current, _staged
    from koctool.model.pre_entrance_calls import II, KEY, stage
    payload = pack.read(index)
    if target['key'] == KEY:
        return stage(II, target['code'], None, 0, iso_path, edits, files, pack.label(index),
                     encoded=payload), 'Imported pre-entrance name call'
    from koctool.model.part_sound_import import project_sound_target
    archive, indices, kind = project_sound_target(catalogue.details, target['key'], target['code'],
                                                   iso_path, edits, files, announcer=announcer)
    if edits.get('/DATA/'+archive) is None and isinstance(files.get('/DATA/'+archive), FileReplacement):
        raise ValueError('Export the in-memory destination AFS to a file and choose that file as a whole-archive '
                         'replacement before editing individual sounds.')
    path, document, game, changes, baseline = _archive(archive, iso_path, edits, files)
    originals = tuple(_current(document, changes, i) for i in indices)
    output, exact = encoded_sound(payload, kind, originals)
    label = (f'Audio file import: {Path(pack.path).name}' if isinstance(pack, AudioFilePack) else
             f'AFS import: {Path(pack.path).name} / {pack.label(index)}')
    result = _staged(path, document, game, changes, baseline, dict(zip(indices, output)), label)
    if isinstance(pack, AfsPack) and target['key'] == 'entrance.24' and announcer == 0:
        selected = pack.sounds.get(index)
        if selected and selected.category == 'announcement' and selected.announcer == 0 and selected.ring_code is not None:
            companions = [i for i, clip in pack.sounds.items() if clip.category == 'precall'
                          and clip.ring_code == selected.ring_code]
            if len(companions) == 1:
                key, edit, plan = result
                result = stage(II, target['code'], None, 0, iso_path, {**edits, key: edit},
                               {**files, key: plan}, label, encoded=pack.read(companions[0]))
    return result, ('Original encoded audio retained' if exact else 'Converted for the destination slot')


@dataclass
class AfsTarget:
    iso: str
    edits: dict
    files: dict
    catalogue: object
    slots: dict
    archives: dict
    native_archives: dict = field(default_factory=dict)
    source_sounds: dict = field(default_factory=dict)

    def required_entries(self, key, current=None):
        """Keep native game slots required even if an earlier file replacement shrank the AFS."""
        current = self.archives[key] if current is None else current
        native = self.native_archives.get(key, ())
        return tuple(current[i] if i < len(current) and current[i].block_size else native[i]
                     if i < len(native) else current[i] for i in range(max(len(current), len(native))))


def open_target(context):
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_text import EditText
    from koctool.model.text_editor_assets import TextEditorAssets
    from koctool.model.edit_text_catalogue import EditTextCatalogue
    from koctool.model.porter_sounds import SOUND_CATEGORIES, sound_rows
    with IsoImage(context.iso) as iso:
        if iso.serial != 'SLPM_656.02': raise ValueError('The AFS importer currently targets King of Colosseum II.')
        text = EditText.open(iso, context.edits, context.files)
        entry = next(e for e in iso.entries if e.name == iso.serial)
        value = context.files.get(entry.path)
        exe = value.data if isinstance(value, FileReplacement) else Path(value).read_bytes() if value else iso.read_entry(entry)
        assets = TextEditorAssets(iso.serial, text, exe, entry.path, iso.read_entry(entry))
        native_archives = {}
        for entry in iso.entries:
            if not entry.name.lower().endswith('.afs'): continue
            view = iso.view(entry)
            try:
                document = parse_archive(view)
                native_archives[entry.path] = document.entries
                del document
            finally: view.release()
    c = EditTextCatalogue(assets)
    slots = {category: sound_rows(c, category) for category, _ in SOUND_CATEGORIES}
    archives = {key: current_entries(context.iso, key, context.edits, context.files)
                if context.edits.get(key) is not None or context.files.get(key) is not None else entries
                for key, entries in native_archives.items()}
    labels = source_sounds(text, native_archives.get(KOC2_AFS, ()))
    return AfsTarget(context.iso, dict(context.edits), dict(context.files), c, slots, archives, native_archives, labels)


@dataclass(frozen=True)
class SoundImport:
    pack: AfsPack | AudioFilePack
    index: int
    category: str
    destination: int
    announcer: int = 0


@dataclass(frozen=True)
class WholeImport:
    pack: AfsPack
    destination: str


def stage(target, operations):
    """Return an atomic project proposal; None edits explicitly clear an old AFS edit."""
    edits, files = dict(target.edits), dict(target.files)
    output_edits, output_files = {}, {}
    for operation in operations:
        operation.pack.check()
        if isinstance(operation, WholeImport):
            if operation.destination not in target.archives: raise ValueError('Choose a game AFS archive.')
            entries = current_entries(target.iso, operation.destination, edits, files)
            problem = whole_problem(operation.pack, target.required_entries(operation.destination, entries))
            if problem: raise ValueError(problem)
            edits.pop(operation.destination, None)
            files[operation.destination] = operation.pack.path
            output_edits[operation.destination] = None
            output_files[operation.destination] = operation.pack.path
        else:
            rows = target.slots[operation.category]
            if not 0 <= operation.destination < len(rows): raise ValueError('The destination sound slot no longer exists.')
            row = rows[operation.destination]
            (path, edit, plan), _ = stage_entry(target.catalogue, row, operation.pack, operation.index,
                                                target.iso, edits, files, announcer=operation.announcer)
            edits[path], files[path] = edit, plan
            output_edits[path], output_files[path] = edit, plan
    return output_edits, output_files
