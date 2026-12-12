"""Read-only build checks using native tables, without loading preview models."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import copy
import struct

from koctool.archive.archive_injection import ArchivePlan, parse_archive
from koctool.archive.file_types import decoded_entry
from koctool.iso.inventory_reader import IsoImage, SECTOR
from koctool.model.edit_text import EditText
from koctool.model.stable_records import StableRecords
from koctool.projects.file_replacement import FileReplacement


@dataclass(frozen=True)
class Issue:
    severity: str
    title: str
    detail: str
    page: str = 'files'
    target: tuple = ()
    repair: str = ''


@dataclass(frozen=True)
class Report:
    issues: tuple
    checks: tuple

    @property
    def errors(self):
        return sum(issue.severity == 'error' for issue in self.issues)

    @property
    def warnings(self):
        return sum(issue.severity == 'warning' for issue in self.issues)


def file_target(path, number=None):
    return (('path', path),) + ((('entry', number - 1),) if number is not None else ())


def _archive(iso, name, edits, files):
    """Access one archive lazily, including appended project entries."""
    from koctool.archive.source_mapping import region
    from koctool.viewers.ArchivePreview import preview_payload
    entry = next((e for e in iso.entries if e.name == name), None)
    if entry is None:
        raise ValueError(f'{name} is missing from the source ISO.')
    edit = edits.get(entry.path)
    replacement = files.get(entry.path)
    if edit is not None:
        document, changes = edit.base, edit.replacements
    elif isinstance(replacement, ArchivePlan):
        def read(number):
            item = replacement.entries[number - 1]
            payload = replacement.payloads[number - 1]
            return preview_payload(payload, len(payload), item.uncomp_size, bool(item.comp_flag))
        return SimpleNamespace(count=len(replacement.entries), read=read)
    else:
        raw = (replacement.data if isinstance(replacement, FileReplacement) else
               Path(replacement).read_bytes() if replacement else
               region(iso.path, entry.location * SECTOR, entry.size))
        document, changes = parse_archive(raw, iso.game), {}
    count = max(len(document.entries), max(changes, default=-1) + 1)
    def read(number):
        change = changes.get(number - 1)
        if change is None:
            return decoded_entry(document, number - 1)
        if change.asset_data is not None:
            return change.asset_data
        return preview_payload(change.data, len(change.data), change.uncomp_size, bool(change.comp_flag))
    return SimpleNamespace(count=count, read=read)


def _original(text):
    from koctool.model.wrestler_additions import default_files
    original = copy.copy(text)
    original.document = text.original_document
    original._decoded_cache = {}
    original.install(default_files(text))
    return original


def _promotions(text, issues, check):
    from koctool.model.promotion_logos import logo_bank
    from koctool.model.part_availability import state
    records = StableRecords(text)
    logo_count = logo_bank(text).count
    tables = {}
    checked_rosters = {}
    for bank in records.banks:
        check()
        target = (('promotion', (bank.names_file, 0)),)
        try:
            stables = tables.get(bank.names_file)
            if stables is None:
                stables = tables[bank.names_file] = records.stables(bank)
                raw = records.read(bank.names_file)
                expected = len(stables) if records.modern else len(stables) * 48
                if struct.unpack_from('<I', raw)[0] != expected:
                    issues.append(Issue('error', 'Promotion table has an incorrect row count',
                                        f'{bank.label}: the header does not match the stored promotion rows.',
                                        target=file_target(text.iso_key, bank.names_file)))
                for stable in stables:
                    if stable.logo != 255 and stable.logo >= logo_count:
                        issues.append(Issue('error', f'{stable.name or "Unnamed promotion"} references a missing logo',
                            f'Logo {stable.logo:04X} is outside the project’s {logo_count} available logo entries.',
                            'promotions', (('promotion', (bank.names_file, stable.id)),)))
                orders = [s.order for s in stables]
                unique = sorted(orders) == list(range(len(stables)))
                if not unique:
                    repeated = [str(code) for code, count in Counter(orders).items() if count > 1]
                    detail = 'Menu positions must be unique and consecutive. Open Promotions and restore or correct the order.'
                    if repeated:
                        detail += ' Shared positions: ' + ', '.join(repeated) + '.'
                    issues.append(Issue('error', 'Promotion menu positions overlap or have gaps', detail,
                                        'promotions', target))
                retired = records._retired(stables)
                if records.modern and retired is None:
                    native = decoded_entry(text.original_document, bank.names_file - 1)
                    if any(native[p + 39] == records.RETIRED for p in range(16, len(native) - 39, 40)):
                        issues.append(Issue('error', 'The required Retired group cannot be identified',
                            f'{bank.label}: both its special availability marker and its Retired logo marker '
                            'are missing. Restore the group before building.', 'promotions', target))
                if retired is not None and not records.retired_last(bank):
                    issues.append(Issue('error', 'Retired is outside its required final position',
                        f'{bank.label}: the game can hide or merge a newly added promotion when Retired is not '
                        'the final row and final menu position. Its current name and availability can be preserved.',
                        'promotions', (('promotion', (bank.names_file, retired.id)),),
                        f'retired:{bank.names_file}' if unique else ''))
            if bank.scenario is not None:
                continue
            members = checked_rosters[bank.file] = records.members(bank)
            if bank is records.banks[0]:
                available = defaultdict(int)
                raw = records.read(bank.file)
                for member in members:
                    flag = raw[16 + member.id * 64 + 16] if records.modern else member.availability_id
                    if member.name and state(1, flag, records.modern) != 0:
                        available[member.stable] += 1
                retired = records._retired(stables)
                for stable in stables:
                    if stable.reserved or (retired and stable.id == retired.id):
                        continue
                    if state(1, stable.availability, records.modern) == 1 and not available[stable.id]:
                        issues.append(Issue('warning', f'{stable.name or "Unnamed promotion"} has no selectable wrestlers',
                            'The promotion is marked available, but its roster has no named, non-hidden wrestlers. '
                            'This may be intentional while you are setting it up.', 'promotions',
                            (('promotion', (bank.names_file, stable.id)),)))
        except (ValueError, IndexError, KeyError, struct.error, UnicodeError) as exc:
            issues.append(Issue('error', f'{bank.label} has an invalid roster or promotion reference', str(exc),
                                target=file_target(text.iso_key, bank.file)))
    return records, checked_rosters


def _wrestlers(text, records, issues, check):
    from koctool.model.edit_presets import read_records
    from koctool.model.edit_catalog import CATEGORY_NAMES, appearance_source
    from koctool.model.stored_copies import HIDDEN_FILES
    from koctool.model.ascii_font import installed
    modern = text.profile == 'SLPM_656.02'
    if not modern:
        return
    original = _original(text)
    live = {int(cat): {appearance_source(text.profile, int(cat), row) for row in rows}
            for cat, rows in text.categories.items()}
    native = {int(cat): {appearance_source(text.profile, int(cat), row) for row in rows}
              for cat, rows in original.categories.items()}
    exceptions = defaultdict(set)
    rows_by_file = {}
    for bank in records.banks:
        if bank.scenario is not None or bank.file in HIDDEN_FILES or bank.file in rows_by_file:
            continue
        check()
        try:
            rows_by_file[bank.file] = list(read_records(text.profile, bank.file, text.read(bank.file)))
            for row in read_records(text.profile, bank.file, original.read(bank.file)):
                for cat, value in _part_values(row.data):
                    if value not in native.get(cat, set()):
                        exceptions[cat].add(value)
        except (ValueError, IndexError, KeyError, struct.error, UnicodeError) as exc:
            issues.append(Issue('error', f'{bank.label} appearance records cannot be read', str(exc),
                                target=file_target(text.iso_key, bank.file)))
    for number, rows in rows_by_file.items():
        for row in rows:
            check()
            missing = []
            for cat, value in _part_values(row.data):
                if value not in live.get(cat, set()) and value not in exceptions[cat]:
                    missing.append(f'{CATEGORY_NAMES.get(cat, "Part")}: {value:04X}')
            if missing:
                issues.append(Issue('error', f'{row.name} · attire {row.costume} references unavailable parts',
                    'These stored choices have no matching entry in the project’s live catalogue: ' +
                    ', '.join(missing) + '. Choose valid replacements in Appearance.',
                    'wrestlers', (('wrestler', (number, row.roster)),)))
    # Native value 25 is the editor's base marker, even when that wrestler is renamed.
    raw, old = text.read(2000), original.read(2000)
    count, native_count = struct.unpack_from('<I', raw)[0], struct.unpack_from('<I', old)[0]
    bases = [i for i in range(native_count) if old[16 + i * 64 + 16] == 25]
    if any(i >= count or raw[16 + i * 64 + 16] != 25 for i in bases):
        issues.append(Issue('error', 'Original Wrestler Edit has lost its required base wrestler',
            'The native base marker was removed or hidden. Entering Original Wrestler Edit can freeze the game. '
            'Restore the base wrestler’s original availability in Unlocks & Hidden.', 'unlocks'))
    if not installed(text.executable, text.profile):
        for number, rows in rows_by_file.items():
            if any(any(0x21 <= ord(char) < 0x7F for char in row.name) for row in rows):
                issues.append(Issue('warning', 'English wrestler names need half-width font support',
                    'Single-byte English letters are stored in wrestler names, but the project has no recognized '
                    'ASCII font support. Check Game Text before building.', 'text'))
                break
    return rows_by_file


def _part_values(data):
    from koctool.model.edit_presets import II_FIELDS, short
    from koctool.model.edit_catalog import stored_outfit_source
    yield from ((2, data[1]), (3, data[2]), (4, data[3]), (0, short(data, 6)),
                (15, short(data, 0x4C)), (16, short(data, 0x52)))
    for cat, offset in II_FIELDS.items():
        if cat == 17:
            shape = short(data, 0x52)
            if not shape:
                continue
            yield cat, stored_outfit_source('SLPM_656.02', shape, short(data, offset))
        else:
            yield cat, short(data, offset)


def scan(iso_path, edits, files, *, context=None, roster_checks=True):
    """Return only small report data. Never stage edits or create disk files."""
    issues, checks = [], []
    def check(message=None, percent=None):
        if context is not None:
            context.check()
            if message:
                context.progress(message, percent)
    check('Checking source and replacement files…', 5)
    for key, value in files.items():
        if not isinstance(value, (ArchivePlan, FileReplacement)) and not Path(value).is_file():
            issues.append(Issue('error', 'A replacement file is missing',
                f'{key}: {value}. Restore the file or remove its replacement in Files.', target=file_target(key)))
    for key, edit in edits.items():
        baseline = edit.baseline_replacement
        if baseline and not isinstance(baseline, (FileReplacement, ArchivePlan)) and not Path(baseline).is_file():
            issues.append(Issue('error', 'An archive baseline file is missing',
                f'{key}: {baseline}. Restore the archive used as this project’s baseline.', target=file_target(key)))
        if key not in files:
            issues.append(Issue('error', 'Archive edits have no staged build output',
                f'{key}: reopen the affected editor and apply its changes again.', target=file_target(key)))
    checks.append('Source and replacement files')
    try:
        with IsoImage(iso_path) as iso:
            known = {entry.path for entry in iso.entries if not entry.is_directory}
            for key in set(files) | set(edits):
                if key not in known:
                    issues.append(Issue('error', 'A replacement targets a file absent from the source ISO',
                                        key, target=file_target(key)))
            check('Reading promotion and wrestler tables…', 20)
            text = EditText.open(iso, edits, files)
            records, _ = _promotions(text, issues, check)
            checks.extend(('Promotion order, logos and Retired position', 'Wrestler references, including stored copies'))
            check('Checking live part references…', 50)
            rows = _wrestlers(text, records, issues, check)
            if text.profile == 'SLPM_656.02':
                checks.extend(('Live part catalogue references', 'Original Wrestler Edit base marker', 'Half-width font support'))
                from koctool.model import compact_heads, promotion_calls
                from koctool.model.edit_mode import HEAD_COUNTS, PROFILES
                assets = _archive(iso, PROFILES[text.profile][0], edits, files)
                used = {value for appearances in (rows or {}).values() for row in appearances
                        for cat, value in _part_values(row.data) if cat in (0, 15)}
                light = SimpleNamespace(profile=text.profile, executable=text.executable)
                for source in sorted(used):
                    check()
                    if source < HEAD_COUNTS[text.profile]:
                        continue
                    try:
                        first, texture = compact_heads.files(light, source)
                        if not (0 < first and first + 11 <= assets.count and 0 < texture <= assets.count):
                            raise ValueError('The required model or texture entries are outside the asset archive.')
                        if not assets.read(first) or not assets.read(texture):
                            raise ValueError('The required model or texture entry is empty.')
                    except (ValueError, IndexError, KeyError, struct.error) as exc:
                        issues.append(Issue('error', f'Added head {source:04X} has missing assets or loader support',
                                            str(exc), 'edit_mode'))
                checks.append('Used added-head assets and loader support')
                if promotion_calls.is_all_modes(text.executable) or promotion_calls.supported(text.profile):
                    from koctool.model.afs_import import current_entries
                    audio = current_entries(iso_path, '/DATA/' + promotion_calls.ARCHIVE, edits, files)
                    for identity, calls in enumerate(promotion_calls.table(text.executable)):
                        if any(entry >= len(audio) for entry in calls):
                            issues.append(Issue('error', f'Promotion {identity:04X} references missing announcer audio',
                                'A ring-announcer call points outside the current audio archive.', 'promotions',
                                (('promotion', (2001, identity)),)))
                    checks.append('Promotion announcer audio references')
                    if records is not None:
                        bank=next(b for b in records.banks if b.names_file==2001 and b.scenario is None)
                        stables=records.stables(bank);retired=records._retired(stables)
                        retired_id=retired.id if retired is not None else None
                        for identity in promotion_calls.routing_repairs(text.executable,len(stables),retired_id):
                            name=stables[identity].name or f'Promotion {identity:04X}'
                            detail=('Restore the actual Retired group’s silent route.' if identity==retired_id else
                                    'Recordings are assigned, but an inherited no-company route suppresses all '
                                    'promotion calls in matches involving this promotion.')
                            issues.append(Issue('error',f'{name} has incorrect announcer-call routing',detail,
                                'promotions',(('promotion',(2001,identity)),),'promotion-calls'))
                        checks.append('Assigned promotion-call routing')
                if roster_checks:
                    from koctool.model import roster_health
                    check('Checking wrestler audio, promotions and short names…', 80)
                    issues.extend(roster_health.scan(text, _original(text), records, rows or {},
                                                     iso_path, edits, files, check=check))
                    checks.extend(('Wrestler voice and entrance audio assignments', 'Crowd chant assignments',
                                   'Wrestlers in hidden promotions', 'Short-name storage and width'))
            check('Project health check complete', 100)
    except (OSError, ValueError, IndexError, KeyError, StopIteration, struct.error, UnicodeError) as exc:
        issues.append(Issue('error', 'Project tables could not be checked completely',
                            str(exc) + '\nResolve this issue and run the check again.'))
    ordered = sorted(issues, key=lambda issue: (issue.severity != 'error', issue.title.casefold()))
    return Report(tuple(ordered), tuple(checks))


def prepare_repair(iso_path, edits, files, repair):
    """Prepare a reviewable repair plan without modifying the open project."""
    from koctool.qt.pages import promotion_model as pm
    if repair=='promotion-calls':
        from koctool.model import promotion_calls
        model=pm.PromotionData.open(iso_path,edits,files,logos=False)
        stables=model.records.stables(model.names_bank(2001));retired=model.retired_id()
        repairs=promotion_calls.routing_repairs(model.executable,len(stables),retired)
        if not repairs:raise ValueError('Promotion call routing no longer needs repair. Run the check again.')
        changes,replacements=pm.stage(model,{(pm.CALL_ROUTING,2001):True})
        lines=[f'{stables[i].name or f"Promotion {i:04X}"}: '+
               ('restore Retired’s silent route.' if i==retired else 'restore its assigned announcer calls.') for i in repairs]
        summary=('Repair promotion announcement routing:\n\n'+'\n'.join(lines)+
                 '\n\nKeep every selected recording, audio file, promotion name and wrestler affiliation.')
        return changes,replacements,summary
    if not repair.startswith('retired:'):
        raise ValueError('This issue has no automatic repair.')
    number = int(repair.split(':')[1])
    model = pm.PromotionData.open(iso_path, edits, files, logos=False)
    bank = model.names_bank(number)
    before = model.records.stables(bank)
    if sorted(s.order for s in before) != list(range(len(before))):
        raise ValueError('Correct duplicate or missing menu positions before repairing Retired.')
    retired = model.records._retired(before)
    if retired is None or model.records.retired_last(bank):
        raise ValueError('The Retired group no longer needs this repair. Run the check again.')
    members = len(model.records._users(bank, retired.id))
    new_edits, new_files = pm.stage(model, {(pm.RETIRED, number): True})
    moved = [f'{stable.name or "Unnamed promotion"}: {stable.id:04X} → '
             f'{(len(before)-1 if stable.id == retired.id else stable.id-1):04X}'
             for stable in before if stable.id >= retired.id]
    summary = (f'Move {retired.name or "Retired"} to the final row and final menu position.\n'
               f'Preserve its current availability value ({retired.availability}).\n'
               f'Keep {members} wrestler references attached to the Retired group.\n'
               'Keep promotion names, logos, memberships and announcer calls attached to their promotions.\n\n'
               'Promotion IDs that will change:\n' + '\n'.join(moved))
    return new_edits, new_files, summary
