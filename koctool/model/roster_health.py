"""Advisory checks for KOC II wrestler select and entrance data."""
from collections import defaultdict
import unicodedata

from koctool.model import crowd_chants, game_unlocks, roster_audio
from koctool.model.edit_presets import read_records, string
from koctool.model.part_availability import state
from koctool.model.short_name_fit import MAX_CHARACTERS, validate_short_name


def names(value):
    from koctool.model.caption_english import describe
    translated = describe(value)
    return {''.join(unicodedata.normalize('NFKC', text).casefold().split())
            for text in (value, translated) if text}


def scan(text, original, records, rows_by_file, path, edits, files, *, check):
    from koctool.model.project_health import Issue
    issues = []

    def wrestler(issue, row, field, detail):
        return Issue('warning', f'{row.name} · attire {row.costume} · {issue}', detail, 'wrestlers',
                     (('wrestler', (row.file, row.roster, row.costume)), ('wrestler_field', field)))

    # Only a named bank tied to one known wrestler can be called out as a
    # possible mismatch. Stock assignments and the game’s generic banks are valid.
    native = original.read(2000)
    owners = defaultdict(dict)
    stock_chants = {}
    for row in read_records(text.profile, 2000, native):
        chant = native[row.offset - 0xA8 + crowd_chants.OFFSET]
        stock_chants[row.roster, row.costume] = chant
        if chant not in (99, 100, 221, 255):
            owners[chant][row.roster] = row.name

    bank = records.banks[0]
    promotions = records.stables(bank)
    retired = records._retired(promotions)
    raw = text.read(bank.file)
    count = int.from_bytes(raw[:4], 'little')
    forced = game_unlocks.effective_gates(text.executable, text.profile,
                                         game_unlocks.selected(text.executable, text.profile))
    for row in rows_by_file.get(bank.file, ()):
        if row.costume != 1 or not 0 <= row.roster < count:
            continue
        pos = 16 + row.roster * 64
        promotion = raw[pos + 11]
        flag = raw[pos + 16]
        if state(1, flag) == 0:
            continue
        if promotion >= len(promotions):
            issues.append(wrestler('invalid promotion', row, 'stable',
                                   f'Promotion {promotion:04X} is outside the regular-roster promotion table.'))
        elif retired is None or promotion != retired.id:
            stable = promotions[promotion]
            if stable.availability not in forced and state(1, stable.availability) == 0:
                name = stable.name or f'Promotion {promotion:04X}'
                issues.append(wrestler('assigned to a hidden promotion', row, 'stable',
                                       f'{name} is hidden in the regular roster. Change the affiliation or promotion availability.'))

    def check_audio(reader, entries, companions, row, role, field, code):
        problem = audio_problems.get((role, code))
        if (role, code) not in audio_problems:
            problem = ''
            try:
                if code not in slots[role]:
                    raise ValueError(f'Slot {code:04X} is missing from the project catalogue.')
                if role == roster_audio.VOICE:
                    roster_audio.voice_assets(text, code)
                else:
                    indices = roster_audio.stream_indices(role, code, companions)
                    if any(i is None for i in indices):
                        raise ValueError(f'Ring announcement {code:04X} has no linked short name call.')
                    for i in indices:
                        if not 0 <= i < len(entries) or not entries[i].block_size:
                            raise ValueError(f'Audio archive entry {i:04X} is missing or empty.')
                    for i, payload in zip(indices, reader.read('KC2FIRE.AFS', indices, limit=20)):
                        if len(payload) < 20 or payload[:2] != b'\x80\x00':
                            raise ValueError(f'Audio archive entry {i:04X} has an invalid ADX header.')
            except roster_audio.AUDIO_ERRORS as exc:
                problem = str(exc) or f'Audio slot {code:04X} could not be read.'
            audio_problems[role, code] = problem
        if problem:
            issues.append(wrestler(f'check {field.label.lower()}', row, field.key, problem))

    slots = roster_audio.sound_slots(text)
    audio_problems = {}
    entries, companions = roster_audio.archives(path, edits, files)
    with roster_audio.audio_context(text, path, edits, files) as reader:
        for number, rows in rows_by_file.items():
            raw = text.read(number)
            for row in rows:
                check()
                base = row.offset - 0xA8
                short = raw[base + 4:base + 19]
                try:
                    if b'\x00' not in short:
                        raise ValueError(f'Short Name needs a terminator after at most {MAX_CHARACTERS} bytes of text.')
                    validate_short_name(string(short), text.executable, fullwidth=False)
                except (ValueError, UnicodeError) as exc:
                    issues.append(wrestler('short name may overflow', row, 'first', str(exc)))

                chant = raw[base + crowd_chants.OFFSET]
                if chant != 255 and not 0 <= chant < crowd_chants.COUNT:
                    issues.append(wrestler('invalid crowd chant', row, 'crowd.chant', f'Bank {chant:04X} is unavailable.'))
                elif number == 2000 and len(owners.get(chant, {})) == 1:
                    identity, owner = next(iter(owners[chant].items()))
                    if (identity != row.roster and stock_chants.get((row.roster, row.costume)) != chant
                            and not names(owner) & names(row.name)):
                        issues.append(wrestler('review crowd chant', row, 'crowd.chant',
                                               f'Bank {chant:04X} is associated with {owner} on the original disc. '
                                               'Check the assignment if this wrestler should have a different chant.'))
                for role, field in roster_audio.references(row):
                    code = field.read(raw)
                    if code != 65535:
                        check_audio(reader, entries, companions, row, role, field, code)
    return issues
