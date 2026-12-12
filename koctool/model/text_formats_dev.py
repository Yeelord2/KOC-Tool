"""KOC II's other structured text files on Game Text › Text files (model.text_formats): every .koctext file of
KC2FIRE.000 outside the Secret Shop, the rules and Match Maker whose rows hold several values or play different roles
— what each row is, its fields, and whether the game reads the file. Traced in the executable (2026-10-23): its
KC2FIRE.000 loaders 0x1B2ED8 (a0 = the 0-based entry; it calls 0x28B178 with archive 1) / 0x28B178 (a2) /
0x28B0A0 (a1) and every entry number written as an immediate (``li``) or reached by a computed one.

  2016  the name entry's kanji list: 928 rows of 15 full-width characters, 32-byte records after a 16-byte header
        (row n at +16 + 32n, 0x10B858; the header's byte count gives the rows, 0x10B8B8). Loaded at 0x10B6BC; the
        name entry draws a row's 15 cells and appends the one picked (0x189150); a reading's first row is the
        executable's table at 0x3A63D8 (not the file's blank rows). Unlocks › Hidden Content's password must stay
        typable with it (unlock_extras.typable).
  2030  the developers' move spreadsheet (model.dev_files): never loaded. Its name is text, the rest fixed.
  2031  the developers' voice script (model.dev_files): never loaded; ``<clip>＿<words>[＿<note>]`` or a file name.
        The Promotions page names its calls by the ring announcers' words (promotion_calls.catalogue).
  2033  a wrestler appearance list (ID · name · appearance · number): never loaded.
  2050 / 2051  the developers' motion name / motion group lists: never loaded.
  2381  labels of match criteria (the audience, how it ended, events, counts): never loaded.
  2399 / 2400  a Survival Road message, loaded by 0x1B2740 and drawn whole as a printf format (0x1B2D08).
  3134 / 3135  the ending's staff / sound credits (loaded at 0x1BB2A8 / 0x1BB2B4): ``role<TAB>name`` into 64-byte
        slots; 3134 shown a card a row ("%s %s", 0x1BB77C) until the first row without a name; 3135 scrolled
        (0x1BB850: rows 1-64 only, drawn as printf formats, the roll ends when no line on screen has a name).
"""
import struct
from dataclasses import replace

from koctool.model.text_formats import Column, Field, TabbedFormat, TextFormat, check_field, register

II = 'SLPM_656.02'
SLOT = 64                       # the credits' role / name slots (63 bytes + NUL: copied without a bound)


def _never(number):
    """Why a file is not the game's (no loader reaches its entry)."""
    return f'never loaded by the game (no load of its KC2FIRE.000 entry {number - 1} in the executable)'


def _printf(text):
    """Whether ``text`` holds a printf directive: a % that is not %% (a percent sign)."""
    return '%' in text.replace('%%', '')


# ------------------------------------------------------------------ 2030: the developers' move spreadsheet
class DevMoves(TabbedFormat):
    """file2030 (dev_files.MOVES): 3,591 rows of 19 tab-separated cells; the Unlocks › developers' Moves tab shows it."""
    title = 'Developers\' move spreadsheet'
    record = 'Move'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        from koctool.model.dev_files import MOVE_COLUMNS
        kept = 'the developers\' data, which the game never reads: kept as it is'
        columns = []
        for n, (title, tip) in enumerate(MOVE_COLUMNS):
            if n == 3:
                columns.append(Column('name', title, 'text', 'The move or action\'s name, as Unlocks & Hidden › '
                                      'developers\' Moves tab shows it (the game never reads this file)'))
                continue
            reading = ' (a reading of the data, not certain)' if n >= 2 else ''
            columns.append(Column(('id', 'motion')[n] if n < 2 else f'c{n}', title, 'fixed', f'{tip}{reading}; {kept}'))
        self.columns = tuple(columns)

    def summary(self, rows):
        return f'{super().summary(rows)}. The developers\' spreadsheet, {_never(self.number)}; only a name is ' \
               'editable (Unlocks & Hidden › developers\' Moves tab shows it), the rest are kept as they are'

    def name(self, cells):
        return f'Move {cells[0]} · {cells[1]} · {cells[3]}'


# ------------------------------------------------------------------ 2031: the developers' voice script
class VoiceScript(TextFormat):
    """file2031 (dev_files.SCRIPT): a line per KC2FIRE.AFS file — ``<clip>＿<what is said>[＿<note>]``, or the file's
    name with nothing said (``K06``, ``GN0163＿ADX``, ``K06＿2＿ADX``, ``#define VS356＿ADX``, ``MOVTOP＿SFD``)."""
    title = 'Developers\' voice script'
    SEP = '＿'
    FILE_ENDS = ('ADX', 'SFD')

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        from koctool.model import promotion_calls as calls
        self.calls = calls
        # (the clips whose words name the Promotions page's calls: each ring announcer's s-family names, and the own
        # takes promotion_calls.catalogue spells a call by — km105 炎武連夢)
        self.call_clips = {(families[0], n): (calls.ANNOUNCERS[a], n) for a, families in enumerate(calls.FAMILIES)
                           for n in calls.NAME_NUMBERS['s']}           # {clip: (announcer, the call's s-number)}
        for announcer, takes in calls.OWN_TAKES.items():
            for n, take in takes.items():
                self.call_clips[take] = (calls.ANNOUNCERS[announcer], n)
        self.speakers = {family: calls.ANNOUNCERS[a] for a, families in enumerate(calls.FAMILIES)
                         for family in families}

    def _parts(self, text):
        return text.split(self.SEP)

    def _is_file(self, parts):
        return len(parts) == 1 or parts[-1].strip().upper() in self.FILE_ENDS

    def _file_name(self, parts):
        if len(parts) == 1:
            return parts[0].strip().lower() + '.adx'
        stem = '_'.join(p.strip() for p in parts[:-1]).split()
        stem = stem[-1] if stem else ''
        return f'{stem}.SFD' if parts[-1].strip().upper() == 'SFD' else stem.lower() + '.adx'

    def _key(self, clip):
        return self.calls._clip(clip)

    def summary(self, rows):
        parts = [self._parts(r) for r in rows]
        files = sum(1 for p in parts if self._is_file(p))
        notes = sum(1 for p in parts if not self._is_file(p) and len(p) == 3)
        calls = sum(1 for p in parts if not self._is_file(p) and self._key(p[0]) in self.call_clips)
        return f'{self.title}: {len(rows):,} lines, one per KC2FIRE.AFS file — {len(rows) - files:,} clips as Clip ＿ ' \
               f'What is said (＿ Note on {notes}) and {files} file names with nothing said. {_never(self.number)[0].upper()}' \
               f'{_never(self.number)[1:]}; Unlocks & Hidden › developers\' Sounds tab joins it to the files by name ' \
               f'(with file2032) and the Promotions page names its calls (コール) by the ring announcers\' {calls} ' \
               'name clips. The clip and the file names stay; the words and notes are text'

    def describe(self, rows, index):
        parts = self._parts(rows[index])
        if self._is_file(parts):
            name = self._file_name(parts)
            return f'File name · {name}' + (' (a movie)' if name.endswith('.SFD') else '')
        key = self._key(parts[0])
        speaker = self.speakers.get(key[0]) if key else None
        return f'Clip {parts[0].strip()}' + (f' · {speaker}' if speaker else '') + (
            ' · promotion call' if key in self.call_clips else '')

    def fields(self, rows, index):
        parts = self._parts(rows[index])
        if self._is_file(parts):
            return ()
        key = self._key(parts[0])
        call = key in self.call_clips
        said = 'What is said in the clip, as Unlocks & Hidden › developers\' Sounds tab shows it (the game never ' \
               'reads this file); no ＿ in it'
        if call:
            announcer, n = self.call_clips[key]
            if key[0] == 'km':
                said += f'. The Promotions page (コール) names call s{n} by this take of {announcer}\'s, for every ' \
                        'announcer: it may not be empty or ダミー'
            else:
                said += f'. The Promotions page (コール) names {announcer}\'s call s{n} by it — with the other ' \
                        'announcers\', the spelling most of them use: it may not be empty or ダミー'
        out = [Field('clip', 'Clip', parts[0], 'fixed', 'The KC2FIRE.AFS file it is: the file\'s name without its '
                     'zeros (ks0006.adx = ks6), matched by name by the Sounds tab and the Promotions page'),
               Field('said', 'What is said', parts[1], 'text', said, blank=not call)]
        if len(parts) == 3:
            out.append(Field('note', 'Note', parts[2], 'text', 'The developers\' note on the clip (whose entrance, '
                             'which title …); no ＿ in it'))
        return tuple(out)

    def compose(self, rows, index, values):
        fields = self.fields(rows, index)
        if not fields:
            return rows[index]
        return self.SEP.join(values.get(f.key, f.value) for f in fields)

    def problem(self, rows, index, text):
        old = self._parts(rows[index])
        if self._is_file(old):
            if text == rows[index]:
                return ''
            return 'This line names a KC2FIRE.AFS file (nothing is said in it): it stays as it is, the developers\' ' \
                   'Sounds tab finds the file by it.'
        new = self._parts(text)
        if len(new) != len(old):
            shape = 'Clip＿What is said' + ('＿Note' if len(old) == 3 else '')
            return f'Keep the line\'s {len(old)} parts, {shape}: no ＿ inside them.'
        key = self._key(old[0])
        if key in self.call_clips and new[1] != old[1] and new[1].strip(' 　') in ('', 'ダミー'):
            return 'These words name a promotion call on the Promotions page (コール): a call named empty or ダミー ' \
                   'is left out of its list for every announcer.'
        fields = self.fields(rows, index)
        for field, value in zip(fields, new):
            message = check_field(field, value)
            if message:
                return message
        if new[-1] != old[-1] and new[-1].strip().upper() in self.FILE_ENDS:
            return f'{fields[-1].label} cannot be {new[-1].strip()}: a line ending in ＿{new[-1].strip()} is read as a ' \
                   'file name, not words.'
        return ''


# ------------------------------------------------------------------ 2033: a wrestler appearance list
class Appearances(TabbedFormat):
    """file2033: ID · name · appearance · number, a row per wrestler appearance (the regular roster's, then the
    fighting-style samples' and the fictional wrestlers')."""
    title = 'Wrestler appearance list'
    record = 'Appearance'
    KEPT = 'a developers\' list the game never reads: kept as it is'
    columns = (Column('id', 'ID', 'fixed', f'The list\'s row number (1-677, with gaps); {KEPT}'),
               Column('name', 'Name', 'text', 'The wrestler\'s name (the game never reads this file)'),
               Column('appearance', 'Appearance', 'fixed', f'Which of the wrestler\'s appearances (0-3: the first to '
                      f'the fourth); {KEPT}'),
               Column('number', 'Number', 'fixed', f'A number per appearance (0-233): each real wrestler\'s own (an '
                      f'alternate version\'s its own: 藤波 辰爾\'s third and fourth 189), the fictional wrestlers\' their '
                      f'fighting style sample\'s (ジュニア 207, ヒール 209 …); what it numbers is not traced; {KEPT}'))

    def summary(self, rows):
        return f'{super().summary(rows)}. {_never(self.number)[0].upper()}{_never(self.number)[1:]}; only a name ' \
               'is editable'

    def name(self, cells):
        return f'ID {cells[0]} · {cells[1]} · appearance {cells[2]}'


# ------------------------------------------------------------------ 2016: the name entry's kanji list
class KanjiList(TextFormat):
    """file2016 (unlock_extras.KANJI + 1): the name entry's kanji grid, 15 full-width characters a row."""
    title = 'Name entry kanji list'
    WIDTH = 15
    READINGS_AT = 0x3A63D8          # (u32 first rows, in this order; ・ = an unused slot)
    KANA = 'あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもや・ゆ・よらりるれろわ'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self._readings = None
        self._dictionary = None

    def _cells(self, text):
        """The row's characters, or None when it is not 15 full-width ones."""
        if len(text) != self.WIDTH:
            return None
        try:
            return list(text) if all(len(c.encode('cp932')) == 2 for c in text) else None
        except UnicodeEncodeError:
            return None

    def handles(self, rows, index):
        return self._cells(rows[index]) is not None

    def readings(self, rows):
        """{first row: kana} of the readings the name entry jumps to (the executable's table; else the file's blank
        rows' groups)."""
        if self._readings is None:
            found = {}
            try:
                from koctool.model.edit_text_catalogue import executable_offset
                exe = bytes(self.catalogue.assets.executable)
                values = struct.unpack_from(f'<{len(self.KANA)}I', exe,
                                            executable_offset(exe, self.READINGS_AT, 4 * len(self.KANA)))
                found = {v: kana for k, (v, kana) in enumerate(zip(values, self.KANA))
                         if kana != '・' and (v or k == 0) and v < len(rows)}
            except (ValueError, struct.error, AttributeError, TypeError):
                found = {}
            if len(found) < 2:
                starts = [0] + [i + 1 for i, r in enumerate(rows[:-1]) if not r.strip('　')]
                found = {s: rows[s][:1] for s in starts}
            self._readings = found
        return self._readings

    def summary(self, rows):
        groups = self.readings(rows)
        return f'{self.title}: {len(rows)} rows of {self.WIDTH} full-width characters — the kanji the name entry ' \
               f'offers, {len(groups)} readings ({"".join(groups[k] for k in sorted(groups))}), each its kana then ' \
               'its kanji, 　 an empty cell. Read by the game (EE 0x10B6BC): each row a 32-byte record, so it keeps ' \
               f'{self.WIDTH} full-width characters; a reading\'s first row is the executable\'s table (0x3A63D8). ' \
               'Unlocks & Hidden › Hidden Content\'s password must stay typable'

    def describe(self, rows, index):
        groups = self.readings(rows)
        start = max((s for s in groups if s <= index), default=None)
        if not rows[index].strip('　'):
            return 'Empty row' + (f' · after {groups[start]}' if start is not None else '')
        if start is None:
            return f'Kanji row {index + 1}'
        return f'Kanji · {groups[start]} · row {index - start + 1}'

    def fields(self, rows, index):
        cells = self._cells(rows[index])
        if cells is None:
            return ()
        tip = 'A character the name entry\'s kanji list offers here (one full-width character; 　 an empty cell): ' \
              'picked, it is added to the name'
        return tuple(Field(f'c{k}', f'Column {k + 1}', c, 'text', tip, room=2, blank=False)
                     for k, c in enumerate(cells))

    def compose(self, rows, index, values):
        cells = self._cells(rows[index])
        if cells is None:
            return rows[index]
        return ''.join(values.get(f'c{k}', c) for k, c in enumerate(cells))

    def problem(self, rows, index, text):
        if text == rows[index] or self._cells(rows[index]) is None:
            return ''
        if len(text) != self.WIDTH:
            return f'A row of the kanji list keeps its {self.WIDTH} characters ({len(text)} now): the name entry ' \
                   'reads it as a 32-byte record.'
        for k, c in enumerate(text):
            try:
                size = len(c.encode('cp932'))
            except UnicodeEncodeError:
                return f'Column {k + 1} has a character the game cannot store.'
            if size != 2 or c in '\t\r\n':
                return f'Column {k + 1} must be one full-width character (　 for an empty cell).'
        return self._password_problem(rows, index, text)

    def _password_problem(self, rows, index, text):
        """Why the edit leaves Hidden Content's password untypable on the name entry ('' when it does not)."""
        lost = set(rows[index]) - set(text)
        if not lost:
            return ''
        try:
            from koctool.model import unlock_extras
            password = unlock_extras.password(bytes(self.catalogue.assets.executable))
            if self._dictionary is None:
                self._dictionary = unlock_extras.typable(b'', self.catalogue.source.read(unlock_extras.DICTIONARY + 1))
        except (ValueError, UnicodeError, AttributeError, TypeError, KeyError, IndexError):
            return ''
        kept = set(''.join(r for i, r in enumerate(rows) if i != index)) | set(text) | self._dictionary
        missing = ''.join(dict.fromkeys(c for c in password if c in lost and c not in kept))
        if missing:
            return f'The name entry could no longer type {missing} of the Hidden Content password ({password}): keep ' \
                   'it in the kanji list, or change the password on Unlocks & Hidden first.'
        return ''


# ------------------------------------------------------------------ 3134 / 3135: the ending's credits
class _Credits(TabbedFormat):
    record = 'Credit'

    def heading(self, rows, index):
        """The role a row is under: its own, else the last one above it."""
        for i in range(index, -1, -1):
            cells = rows[i].split('\t')
            if len(cells) == 2 and cells[0]:
                return cells[0]
        return ''

    def describe(self, rows, index):
        cells = self.cells(rows, index)
        if cells is None:
            return self.record
        if not cells[0] and not cells[1]:
            return f'{self.record} {index + 1} · spacer'
        heading = self.heading(rows, index)
        return f'{self.record} {index + 1}' + (f' · {heading}' if heading else '')


class StaffCredits(_Credits):
    """file3134: the ending's staff credits, one card a row ("%s %s": role and name, centred, 0x1BB77C)."""
    title = 'Staff credits'
    columns = (Column('role', 'Role', 'text', 'The job, shown before the name; empty: the row above\'s (the game copies '
                      'it, EE 0x1BB370). A 64-byte slot (63 bytes)', SLOT - 1),
               Column('name', 'Name', 'text', 'Who did it. A 64-byte slot (63 bytes); not empty: the credits end at the '
                      'first row without a name (EE 0x1BB680)', SLOT - 1))

    def check_row(self, rows, index, cells):
        if not cells[1] and rows[index].split('\t')[1]:
            return f'A credit keeps a name: the credits end at the first row without one (EE 0x1BB680), so the ' \
                   f'{len(rows) - index - 1} after this would never be shown.'
        return ''

    def summary(self, rows):
        return f'{super().summary(rows)}. Read by the game for its ending (EE 0x1BB2A8): a card a row, role and name ' \
               'centred, until the first row without a name; each field a 64-byte slot, an empty role the row above\'s'


class SoundCredits(_Credits):
    """file3135: the ending's sound and thanks credits, scrolled (role right-aligned at x 240, name from x 272)."""
    title = 'Sound credits'
    SHOWN = 64                  # (0x1BB8B8: slti s3, 64 — the rows the roll draws)
    PRINTF = 'drawn as a printf format (EE 0x1BB898): a % would read a value that is not there (%% for a percent sign)'
    columns = (Column('role', 'Role', 'text', 'The heading of a group, right of centre; empty: none (the line continues '
                      'the group above). A 64-byte slot (63 bytes), ' + PRINTF, SLOT - 1),
               Column('name', 'Name', 'text', 'Who, left of centre; empty: a blank line. A 64-byte slot (63 bytes), '
                      + PRINTF, SLOT - 1))

    def summary(self, rows):
        hidden = f' (rows {self.SHOWN + 1}-{len(rows)} are never shown)' if len(rows) > self.SHOWN else ''
        return f'{super().summary(rows)}. Read by the game for its ending (EE 0x1BB2B4): scrolled up, rows 1-' \
               f'{self.SHOWN} only{hidden}; the roll ends once no line on screen has a name; each field a 64-byte ' \
               'slot drawn as a printf format (no %)'

    def describe(self, rows, index):
        text = super().describe(rows, index)
        return text + (' (never shown)' if index >= self.SHOWN else '')

    def column(self, rows, index, column, value):
        if index >= self.SHOWN:
            return replace(column, tip=column.tip + f'. Never shown: the roll draws rows 1-{self.SHOWN} only '
                                                    '(EE 0x1BB8B8)')
        return column

    @staticmethod
    def unshown(named):
        """The rows (of the first SHOWN) with a name that the roll ends before showing: it scrolls 2.5 px a frame
        from y 400 (0x1BB800), a row each 48 px, drawing rows whose y + 24 is 0-472, and stops on a frame when none
        of those has a name (0x1BB90C)."""
        count = min(len(named), SoundCredits.SHOWN)
        shown = [False] * count
        y = 400.0
        while True:
            y -= 2.5
            seen = False
            low = max(0, int((-24 - y) // 48) - 1)
            for k in range(low, count):
                top = int(y + 48 * k)
                if top + 24 >= 473:
                    break
                if top + 24 >= 0:
                    shown[k] = True
                    seen = seen or named[k]
            if not seen:
                break
        return {k for k in range(count) if named[k] and not shown[k]}

    def check_row(self, rows, index, cells):
        old = rows[index].split('\t')
        for column, value, before in zip(self.columns, cells, old):
            if value != before and _printf(value):
                return f'{column.label} is {self.PRINTF}.'
        if index < self.SHOWN and bool(cells[1]) != bool(old[1]):
            named = [len(r.split('\t')) != 2 or bool(r.split('\t')[1]) for r in rows]
            before = self.unshown(named)
            named[index] = bool(cells[1])
            lost = sorted(self.unshown(named) - before)
            if lost:
                return f'The credits would end before row {lost[0] + 1}: they scroll while a line on screen has a ' \
                       'name, and this makes a screenful without one.'
        return ''


# ------------------------------------------------------------------ 2381: labels of match criteria
class MatchCriteria(TextFormat):
    """file2381: 62 labels — 5 headings, 8 endings, 2 comparisons, 18 events, 29 counts (by their place)."""
    title = 'Audience and match options'
    ROLES = ((0, 1, 'Heading · the audience'), (1, 2, 'Heading · singles or tag'), (2, 3, 'Heading · how it ends'),
             (3, 11, 'Ending'), (11, 12, 'Heading · stamina left after the match'), (12, 14, 'Comparison'),
             (14, 15, 'Heading · match time'), (15, 33, 'Event'), (33, 62, 'Count'))

    def handles(self, rows, index):
        return len(rows) == 62

    def summary(self, rows):
        return f'{self.title}: {len(rows)} labels of match criteria — 5 headings (ファン層 the audience, シングル ｏｒ ' \
               'タッグ, 決着方法 how it ends, 試合後の残り体力差 stamina left, 試合時間 match time), 8 endings (フォール … ' \
               '引き分け), 2 comparisons (以下 / 以上), 18 events (必殺技成功後に勝利 …) and 29 counts (… 回数). A ' \
               f'developers\' list, {_never(self.number)}: free text'

    def describe(self, rows, index):
        for start, end, role in self.ROLES:
            if start <= index < end:
                return role if end - start == 1 else f'{role} {index - start + 1} of {end - start}'
        return 'Label'


# ------------------------------------------------------------------ 2050 / 2051: the developers' motion lists
class MotionList(TextFormat):
    """file2050 (motion names) / file2051 (motion groups, 最大数 last: the count): a name a line, numbered from 0."""

    def summary(self, rows):
        if self.number == 2051:
            return f'Developers\' motion groups: {len(rows) - 1} group names a line, numbered from 0, and 最大数 (the ' \
                   f'count) last. {_never(self.number)[0].upper()}{_never(self.number)[1:]}: free text'
        return f'Developers\' motion names: {len(rows)} names a line, numbered from 0 (rope rebounds, ring entries, ' \
               f'corner and top-rope moves, avalanche moves …). {_never(self.number)[0].upper()}' \
               f'{_never(self.number)[1:]}: free text'

    def describe(self, rows, index):
        if self.number == 2051:
            return 'Count (最大数: the number of groups)' if index == len(rows) - 1 else f'Motion group {index}'
        return f'Motion {index}'


# ------------------------------------------------------------------ 2399 / 2400: a Survival Road message
class ModeMessage(TextFormat):
    """file2399 / file2400: one message of three lines, drawn whole and centred as a printf format (0x1B2D08)."""
    WHEN = {2399: 'when Survival Road\'s state byte +3 is 1 (EE 0x1B275C)',
            2400: 'when Survival Road\'s state byte +41 is 0 (EE 0x1B2768)'}

    def summary(self, rows):
        return f'A message of {len(rows)} lines, read by the game {self.WHEN.get(self.number, "")} for the screen ' \
               'at EE 0x1B2740 (where Match Maker shows a hint of file2902) and drawn together, centred, as one ' \
               'printf format (EE 0x1B2D08): no % in it (%% for a percent sign)'

    def describe(self, rows, index):
        return f'Line {index + 1} of {len(rows)}'

    def problem(self, rows, index, text):
        if text != rows[index] and _printf(text):
            return 'The game draws this message as a printf format (EE 0x1B2D08): a % would read a value that is ' \
                   'not there (write %% for a percent sign).'
        return ''


register(II, (2016,), KanjiList)
register(II, (2030,), DevMoves)
register(II, (2031,), VoiceScript)
register(II, (2033,), Appearances)
register(II, (2050, 2051), MotionList)
register(II, (2381,), MatchCriteria)
register(II, (2399, 2400), ModeMessage)
register(II, (3134,), StaffCredits)
register(II, (3135,), SoundCredits)
