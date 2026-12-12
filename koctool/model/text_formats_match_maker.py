"""KOC II's Match Maker text files as Game Text › Text files edits them (model.text_formats; the user, 2026-10-23:
"Some of the koctext files contain more than just text ... This should be reflected when editing that text file").

KC2FIRE.000, the tool's 1-based numbers, one file per campaign slot 0-7. Match Maker loads slots 1-7 (the campaign
byte, model.match_maker); every slot-0 file is a byte copy of slot 1's.

  2798-2805  group quotas (loader 0x1D113C): a promotion's name — file2021's, the key the group is found by, renamed
             with it (stable_records.rename_stable_files) — then a byte quota per show; slot 7 (フリー) names only
  2806-2813  shows (loader 0x1CEAF0, parser 0x1CEC88 into 0x228-byte records; traced 2026-10-23 for this module):
             blocks of ten records and a blank line —
               name +0x000, objective +0x080   copied to the line's end: 127 bytes each (the next field follows)
               venue +0x100                    31 bytes (the rules text is copied to +0x120 after it); strcmp'd
                                               with the game's venue names → venue ID +0x225; cut at "("
               capacity u16 +0x220, matches byte +0x224, attendance goal u16 +0x222, satisfaction goal byte
                                               +0x226 (atoi; the goals are compared with the show's result at
                                               0x1CD704 / 0x1CD71C and drawn with 人 / ％ at 0x1D7924 / 0x1D7978 —
                                               the Match Maker page's Column 7 / Column 8)
               rules text +0x120               every byte but " up to a blank line: 255 bytes
               fan type, participants          skipped (the file is freed after parsing; no other loader): fixed
  2830-2837  titles, 9 rows each (parser 0x1D2B00): the name (a 32-byte slot; its words ジュニア / ライトヘビー /
             ウェルター / ミドル / ヘビー decide who may challenge, strstr 0x1E1230-0x1E1480, and strcmp 0x1DC260
             compares it: a key), three starting-champion rows (first │ partner, searched in the scenario's pool
             names with strstr, 0x1D2A80), five show flags ○ / ×
  2886-2893  the advice index, loaded with the briefings and the advice (0x1D5140-0x1D5180): per advice category a
             header and a row per show of comma-separated advice item numbers (0: none); model.match_maker's
             'boss' section (named Advice index since 2026-10-23); read-only, its parsing not traced
  2854-2885, 2902  speeches and tips (model.mm_dialogue): a quoted record is one speech; its pages, their tags and
             the headers stay as the game parses them, the words are checked as Mode text checks them
(The attendance files 2894-2901 are not text files: Game Text does not list them.)
"""
import re
import struct

from koctool.model.text_formats import Field, TextFormat, byte_size, check_field, register

SERIAL = 'SLPM_656.02'
QUOTAS, SHOWS, TITLES, INDEX, ADVICE = 2798, 2806, 2830, 2886, 2878
DIGITS = re.compile(r'[0-9]+')         # (ASCII digits: what atoi reads)
SLOTS = ('新日本', '新日本', 'ノア', '全日本', 'ゼロワン', 'WJ', 'パンクラス', 'フリー')     # (mm_dialogue.SLOTS)
CATEGORIES = ('Matchmaking', 'Match Rating', 'Other')


def _scenario(slot):
    if slot == 0:
        return 'scenario 0 (a copy of scenario 1\'s; Match Maker loads scenarios 1-7)'
    return f'scenario {slot} · {SLOTS[slot]}'


def _rows(catalogue, number, original=False):
    try:
        return [r['text'] for r in catalogue.records(number, original)[1]]
    except (KeyError, IndexError, ValueError, UnicodeError):
        return []


def _check(field, value, low=None, high=None):
    """check_field, then what the file's parsers need: no quotation mark, plain digits within their range."""
    if value == field.value:
        return ''
    message = check_field(field, value)
    if message:
        return message
    if '"' in value:
        return f'{field.label} may not hold " (quotation marks open and close the file\'s multi-line records).'
    if field.kind == 'number':
        if not DIGITS.fullmatch(value):
            return f'{field.label} is a whole number: digits only ({low}-{high}).'
        if not low <= int(value) <= high:
            return f'{field.label} must be {low}-{high}.'
    return ''


def _show_layout(rows):
    """[(show, role) | (show, None) for a blank line | None] per row: blocks of ten records (name … rules text) as
    0x1CEC88 and model.match_maker read them; rows after one it cannot read are left to the script rules."""
    out, i, show = [None] * len(rows), 0, 0
    while i < len(rows):
        if rows[i] == '':
            out[i] = (show, None)
            i += 1
            continue
        block = rows[i:i + 10]
        if (len(block) < 10 or any(not r for r in block) or any('\n' in r for r in block[:9])
                or any(not DIGITS.fullmatch(block[k]) for k in (3, 5, 6, 7))):
            break
        show += 1
        for k in range(10):
            out[i + k] = (show, k)
        i += 10
    return out


def _show_names(rows):
    layout = _show_layout(rows)
    return [rows[i] for i, place in enumerate(layout) if place and place[1] == 0]


# ------------------------------------------------------------------ 2798-2805 group quotas
class GroupQuotas(TextFormat):
    """A group (a promotion's name: file2021's) and its quota per show (model.match_maker 'quotas')."""
    title = 'Match Maker group quotas'
    ROW = re.compile(r'[^\t"]+(?:\t[0-9]*)*')

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.slot = number - QUOTAS
        self.shows = _show_names(_rows(catalogue, SHOWS + self.slot))

    def handles(self, rows, index):
        return bool(self.ROW.fullmatch(rows[index]))

    def summary(self, rows):
        groups = [r for r in rows if self.ROW.fullmatch(r)]
        width = max((r.count('\t') for r in groups), default=0)
        head = f'{self.title} · {_scenario(self.slot)}: {len(groups)} groups'
        if not width:
            return head + ' — promotion names only, no quotas (the free show). A name is file2021\'s promotion, ' \
                          'renamed with it on the Promotions page.'
        return head + f' of {width + 1} tab-separated fields — Group · ' + ' · '.join(
            f'Show {n} quota' for n in range(1, width + 1)) + '. The group is a promotion of file2021 by its name ' \
            '(renamed with it on the Promotions page); a quota is how many of its wrestlers that show may book ' \
            '(0-255, a byte: 0x1D113C).'

    def _group(self, value):
        return Field('group', 'Group', value, 'fixed',
                     'The group is a promotion of file2021, found by this name: rename it on the Promotions page, '
                     'which renames it here too (stable_records.rename_stable_files)')

    def _quota(self, n, value):
        show = self.shows[n - 1] if n <= len(self.shows) else ''
        where = f'Show {n} ({show})' if show else f'Show {n} (this scenario has no show {n}: unused)'
        return Field(f'show{n}', f'Show {n} quota', value, 'number',
                     f'{where}: how many of this group\'s wrestlers it may book — 0-255, a byte (0x1D113C)',
                     blank=False)

    def describe(self, rows, index):
        if not self.handles(rows, index):
            return ''
        number = sum(1 for r in rows[:index] if self.ROW.fullmatch(r)) + 1
        return f'Group {number} · {rows[index].split(chr(9))[0]}'

    def fields(self, rows, index):
        # (a names-only row too: its one fixed field says why it stays)
        if not self.handles(rows, index):
            return ()
        cells = rows[index].split('\t')
        return (self._group(cells[0]), *(self._quota(n, v) for n, v in enumerate(cells[1:], 1)))

    def compose(self, rows, index, values):
        fields = self.fields(rows, index)
        return '\t'.join(values.get(f.key, f.value) for f in fields) if fields else rows[index]

    def problem(self, rows, index, text):
        if text == rows[index] or not self.handles(rows, index):
            return ''
        old, cells = rows[index].split('\t'), text.split('\t')
        if len(cells) != len(old):
            return f'Keep the group\'s {len(old)} field' + ('s' if len(old) != 1 else '') + f' ({len(cells)} now).'
        if cells[0] != old[0]:
            return 'The group stays as it is: it is a promotion of file2021, found by this name — rename it on the ' \
                   'Promotions page, which renames it here too.'
        for field, value in zip(self.fields(rows, index)[1:], cells[1:]):
            message = _check(field, value, 0, 255)
            if message:
                return message
        return ''


# ------------------------------------------------------------------ 2806-2813 shows
# (key, label, kind, room, (low, high), tip) per record of a show, in file order
SHOW_FIELDS = (
    ('name', 'Show name', 'text', 127, None,
     'The show\'s name (+0x000 of its record, copied to the line\'s end: 127 Shift-JIS bytes)'),
    ('objective', 'Objective', 'text', 127, None,
     'The show\'s objective line (+0x080, 127 bytes)'),
    ('venue', 'Venue', 'text', 31, None,
     'Where it is held (+0x100: 31 bytes — the rules text is copied to +0x120 after it). One of the game\'s venue '
     'names selects that arena (strcmp at 0x1CEDB4-0x1CEF3C → +0x225); any other name is shown as written and uses '
     'the generic venue (ID 11). Text from an ASCII "(" on is not shown'),
    ('capacity', 'Capacity', 'number', None, (0, 65535),
     'The venue\'s capacity: 0-65535 (u16 +0x220)'),
    ('fan', 'Fan type', 'fixed', None, None,
     'Not read by the game: the show parser 0x1CEC88 skips this line, so it stays as it is (an edit would change '
     'nothing in the game)'),
    ('matches', 'Matches', 'number', None, (1, 10),
     'How many matches the show has: 1-10 (byte +0x224)'),
    ('attendance', 'Attendance goal', 'number', None, (0, 65535),
     'The 目標観客動員数 the show must reach: 0-65535 (u16 +0x222, the Match Maker page\'s Column 7; compared '
     'with the attendance at 0x1CD704, drawn with 人 at 0x1D7924)'),
    ('satisfaction', 'Satisfaction goal', 'number', None, (0, 100),
     'The 目標観客満足度 the show must reach, in ％: 0-100 (byte +0x226, the Match Maker page\'s Column 8; '
     'compared with the satisfaction at 0x1CD71C, drawn with ％ at 0x1D7978)'),
    ('participants', 'Participants', 'fixed', None, None,
     'Not read by the game: the show parser 0x1CEC88 skips this line (the Match Maker page\'s Column 9), so it stays '
     'as it is'),
    ('rules', 'Rules text', 'text', 255, None,
     'The show\'s matchmaking rules (+0x120: every byte but " up to the blank line after it, line breaks 2 bytes '
     'each: 255 bytes before its numbers at +0x220). No line may be empty: a blank line ends the record'),
)
RULES_BYTES = 255


class Shows(TextFormat):
    """A scenario's show definitions (model.match_maker 'shows'), as 0x1CEC88 parses them."""
    title = 'Match Maker shows'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.slot = number - SHOWS
        self.venues = ()
        try:
            from koctool.model.match_maker import MatchMaker
            self.venues = MatchMaker._venue_names(catalogue.assets.executable)
        except (ImportError, AttributeError, ValueError):
            pass

    def handles(self, rows, index):
        return _show_layout(rows)[index] is not None

    def summary(self, rows):
        names = _show_names(rows)
        labels = ' · '.join(f[1] for f in SHOW_FIELDS)
        count = f'{len(names)} show' + ('s' if len(names) != 1 else '')
        return f'{self.title} · {_scenario(self.slot)}: {count} ({" · ".join(names)}), each ten records ' \
               f'and a blank line — {labels} (one row: a quoted record of several lines). Read by 0x1CEC88; the fan ' \
               'type and participants lines are skipped.'

    def describe(self, rows, index):
        place = _show_layout(rows)[index]
        if place is None:
            return ''
        show, role = place
        if role is None:
            return f'Blank line · ends show {show}' if show else 'Blank line'
        return f'Show {show} · {SHOW_FIELDS[role][1]}'

    def tip(self, rows, index):
        place = _show_layout(rows)[index]
        if place is None:
            return ''
        if place[1] is None:
            return 'A blank line ends a show: the game reads a show\'s rules text up to it'
        tip = SHOW_FIELDS[place[1]][5]
        if place[1] == 2 and self.venues:
            tip += '. The game\'s venues: ' + ', '.join(self.venues)
            if rows[index] not in self.venues:
                tip += f'. “{rows[index]}” is not one of them: the show uses the generic venue'
        return tip

    def problem(self, rows, index, text):
        if text == rows[index]:
            return ''
        layout = _show_layout(rows)
        place = layout[index]
        if place is None:
            return ''
        show, role = place
        if role is None:
            return 'A blank line ends a show (the game reads the rules text up to it): it stays blank.'
        key, label, kind, room, span, tip = SHOW_FIELDS[role]
        if role == 9:
            last = index + 1 >= len(rows) or layout[index + 1] != (show, None)
            return self._rules_problem(rows[index], text, last)
        return _check(Field(key, label, rows[index], kind, tip, room=room, blank=False), text, *(span or (None, None)))

    @staticmethod
    def _rules_problem(old, text, last):
        if text.count('\n') != old.count('\n'):
            return f'Keep the rules text\'s {old.count(chr(10)) + 1} lines (the row is the whole record).'
        if text.count('"') != old.count('"') or old.count('"') and not (text[:1] == text[-1:] == '"'):
            return 'Keep the rules text\'s quotation marks as they are: they open and close the record.'
        if any(not line.strip('"') for line in text.split('\n')):
            return 'A line of the rules text may not be empty: the game reads the rules up to a blank line.'
        size = byte_size(text.replace('\n', '\r\n').replace('"', ''))
        if size is None:
            return 'Rules text has a character the game cannot store.'
        size += 2 if last else 0           # (the file's last show: its final line break is copied too)
        if size > RULES_BYTES:
            return f'Rules text holds {RULES_BYTES} Shift-JIS bytes (each line break counts 2: the game copies it ' \
                   f'to +0x120 of the show\'s record, before its numbers at +0x220); it needs {size}.'
        return ''


# ------------------------------------------------------------------ 2830-2837 titles
class Titles(TextFormat):
    """A scenario's titles (model.match_maker 'titles'): 9 rows each — name, three champion sets, five show flags."""
    title = 'Match Maker titles'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.slot = number - TITLES
        self.shows = _show_names(_rows(catalogue, SHOWS + self.slot))
        self._matcher = None

    def _ok(self, rows):
        return bool(rows) and not len(rows) % 9

    def handles(self, rows, index):
        return self._ok(rows) and rows[index].count('\t') == 1 and '\n' not in rows[index]

    def summary(self, rows):
        if not self._ok(rows):
            return self.title
        names = [rows[i].split('\t')[0] for i in range(0, len(rows), 9)]
        return f'{self.title} · {_scenario(self.slot)}: {len(names)} titles ({" · ".join(names)}) of 9 rows — ' \
               'Title │ (empty) · Champions 1-3 (first │ partner: names searched in the scenario\'s pool) · Flags ' \
               'for shows 1-5 (○ / ×) │ (empty). Read by 0x1D2B00.'

    def _name(self, rows, index):
        return rows[index - index % 9].split('\t')[0]

    def describe(self, rows, index):
        if not self.handles(rows, index):
            return ''
        number, role, name = index // 9 + 1, index % 9, self._name(rows, index)
        if role == 0:
            return f'Title {number} · {name}'
        if role <= 3:
            return f'Title {number} · {name} · Champions {role}'
        return f'Title {number} · {name} · Flag {role - 3}'

    def matches(self, value):
        """IDs of the scenario's pool wrestlers whose name holds ``value`` (model.match_maker, as 0x1D2A80), or
        None when there is no pool to search (scenario 0)."""
        if not 1 <= self.slot <= 7:
            return None
        from koctool.model import match_maker as mm
        source = self.catalogue.source
        try:
            # (the pool and the names as the session has them now: the format outlives edits on other pages)
            names = source.read(2019)
            key = hash(names if isinstance(names, bytes) else bytes(names))
            if self._matcher is None or self._names_key != key:
                matcher = mm.MatchMaker.__new__(mm.MatchMaker)     # (only its pool lookup: not every table checked)
                matcher.text = source
                matcher.separators = mm.MatchMaker._separators(self.catalogue.assets.executable)
                self._matcher, self._names_key = matcher, key
            self._matcher.files = {mm.POOL: bytes(source.read(mm.POOL))}
            return self._matcher.champion_matches(self.slot, value)
        except (ValueError, IndexError, KeyError, struct.error):
            return None

    def _champion(self, key, label, value):
        tip = 'A wrestler of this scenario\'s pool whose name holds this text starts as champion (the game searches ' \
              'the pool\'s names with strstr, 0x1D2A80): 31 Shift-JIS bytes'
        if not value:
            return Field(key, label, value, 'fixed', 'A singles title: no partner (the empty cell stays)')
        found = self.matches(value)
        if found is None:
            tip += ' (scenario 0 is not loaded: no pool to search)' if self.slot == 0 else ' (its pool could not be read)'
        elif not found:
            tip += '. Nobody matches it now: the title starts without this champion'
        else:
            names = []
            try:
                names = [self._matcher._names().get(i, ('',))[0] or f'{i:04X}' for i in found]
            except (ValueError, IndexError, KeyError):
                pass
            tip += '. Matches: ' + ', '.join(names or (f'{i:04X}' for i in found))
        return Field(key, label, value, 'text', tip, room=31, blank=False)

    def fields(self, rows, index):
        if not self.handles(rows, index):
            return ()
        cells, role = rows[index].split('\t'), index % 9
        if role == 0:
            return (Field('name', 'Title', cells[0], 'fixed',
                          'The title\'s name is a key: its words ジュニア / ライトヘビー / ウェルター / ミドル / ヘビー '
                          'decide who may challenge (strstr, 0x1E1230-0x1E1480) and the code compares it (strcmp, '
                          '0x1DC260); Match Rules names its title rule sets by it'),)
        if role <= 3:
            return (self._champion('first', f'Champions {role} (first)', cells[0]),
                    self._champion('partner', f'Champions {role} (partner)', cells[1]))
        n = role - 3
        show = self.shows[n - 1] if n <= len(self.shows) else ''
        return (Field('flag', f'Flag {n}', cells[0], 'flag',
                      f'Show {n}' + (f' ({show})' if show else ' (this scenario has no such show)') + '\'s flag for '
                      'this title, ○ on / × off: on the disc ○ marks the shows whose rules allow this title'),)

    def compose(self, rows, index, values):
        fields = self.fields(rows, index)
        if not fields:
            return rows[index]
        cells = rows[index].split('\t')
        if len(fields) == 2:
            return '\t'.join(values.get(f.key, f.value) for f in fields)
        return '\t'.join((values.get(fields[0].key, cells[0]), cells[1]))

    def problem(self, rows, index, text):
        if text == rows[index] or not self.handles(rows, index):
            return ''
        cells, old = text.split('\t'), rows[index].split('\t')
        if len(cells) != 2:
            return f'Keep the row\'s 2 fields, a tab between them ({len(cells)} now).'
        fields = self.fields(rows, index)
        if len(fields) == 1 and cells[1] != old[1]:
            return 'The second field stays empty, as the game reads this row.'
        for field, value in zip(fields, cells):
            message = _check(field, value)
            if message:
                return message
            if field.key in ('first', 'partner') and value != field.value and self.matches(value) == ():
                return f'No wrestler in {_scenario(self.slot)}\'s pool has “{value}” in its name: the title would ' \
                       'start without this champion.'
        return ''


# ------------------------------------------------------------------ 2886-2893 advice index
LIST = re.compile(r'[0-9]+(?:,[0-9]+)*')


def _is_speech(text):
    return '\n' in text or len(text) > 1 and text[0] == text[-1] == '"'


def _advice_items(rows):
    """[[row text of item 1, …] per block] of an advice file: block 0 the prompts, then the categories."""
    blocks = []
    for text in rows:
        if not _is_speech(text) and text not in ('', 'なし'):
            blocks.append([])
        elif blocks and text:
            blocks[-1].append(text)
    return blocks


def _opening(text, size=28):
    line = text.strip('"').split('\n')[0].strip(' 　↓')
    return '「' + (line[:size] + '…' if len(line) > size else line) + '」'


class AdviceIndex(TextFormat):
    """The advice index (model.match_maker 'boss'): per category a header, then per show the advice items offered."""
    title = 'Match Maker advice index'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.slot = number - INDEX
        self.advice = _advice_items(_rows(catalogue, ADVICE + self.slot))[1:]
        self.shows = _show_names(_rows(catalogue, SHOWS + self.slot))

    def _layout(self, rows):
        out, block, show = [], -1, 0
        for text in rows:
            if LIST.fullmatch(text) and block >= 0:
                show += 1
                out.append((block, show))
            else:
                block, show = block + 1, 0
                out.append((block, 0))
        return out

    def _category(self, block):
        return CATEGORIES[block] if 0 <= block < len(CATEGORIES) else f'Block {block + 1}'

    def summary(self, rows):
        layout = self._layout(rows)
        blocks = 1 + max((b for b, _ in layout), default=-1)
        shows = max((s for _, s in layout), default=0)
        return f'{self.title} · {_scenario(self.slot)}: {blocks} blocks ({", ".join(map(self._category, range(blocks)))}' \
               f' advice), each a header then {shows} rows, one per show: the numbers of the advice items (in ' \
               f'file{ADVICE + self.slot}\'s lists) the office offers at that show, comma-separated (0: none). Read ' \
               'with the advice (0x1D5180); its parsing is not traced, so it stays as it is (as on the Match Maker ' \
               'page\'s Advice index).'

    def describe(self, rows, index):
        block, show = self._layout(rows)[index]
        if not show:
            return f'{self._category(block)} advice · header · {rows[index]}'
        name = self.shows[show - 1] if show <= len(self.shows) else ''
        return f'{self._category(block)} advice · Show {show}' + (f' · {name}' if name else '')

    def fields(self, rows, index):
        block, show = self._layout(rows)[index]
        if not show:
            return (Field('header', 'Header', rows[index], 'fixed',
                          f'The {self._category(block)} block\'s header (the office\'s presidents); the index stays as '
                          'it is (its parsing is not traced)'),)
        items = self.advice[block] if block < len(self.advice) else []
        out = []
        for j, value in enumerate(rows[index].split(',')):
            n = int(value)
            if not n:
                tip = '0: no advice at this show'
            elif n <= len(items):
                tip = f'{self._category(block)} advice {n} of file{ADVICE + self.slot}: ' + (
                    'なし (no answer)' if items[n - 1] == 'なし' else _opening(items[n - 1]))
            else:
                tip = f'{self._category(block)} advice {n}: beyond file{ADVICE + self.slot}\'s list'
            out.append(Field(f'item{j + 1}', f'Item {j + 1}', value, 'fixed',
                             tip + '. The index stays as it is (its parsing is not traced)'))
        return tuple(out)

    def compose(self, rows, index, values):
        fields = self.fields(rows, index)
        if len(fields) == 1 and fields[0].key == 'header':
            return values.get('header', rows[index])
        return ','.join(values.get(f.key, f.value) for f in fields) if fields else rows[index]

    def problem(self, rows, index, text):
        if text == rows[index]:
            return ''
        return 'The advice index stays as it is: the office reads it with the advice (0x1D5180) and its format is not ' \
               'traced (the Match Maker page keeps it read-only too).'


# ------------------------------------------------------------------ 2854-2885, 2902 speeches and tips
class Speeches(TextFormat):
    """Match Maker briefings, verdicts, advice and tips (model.mm_dialogue): a row is a speech (a quoted record) or
    a line of the file's structure (a header, なし, a blank line), which stays."""

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        from koctool.model import mm_dialogue as mm
        self.mm = mm
        self.kind, self.slot = mm.KINDS[number - 1]
        self.title = mm.TITLES[self.kind] + (f' · {mm.SLOTS[self.slot]}' if self.slot is not None else '')
        self.disc = _rows(catalogue, number, True)

    # ---- structure
    def _layout(self, rows):
        """[(role, speech number, context)] per row: role 'speech' | 'header' | 'none' | 'blank'; context: the
        advice category and item, or the verdict's show and place (a show's verdicts best first)."""
        out, speech, block, item = [], 0, -1, 0
        for text in rows:
            role = 'speech' if _is_speech(text) else 'blank' if text == '' else 'none' if text == 'なし' else 'header'
            if role == 'speech':
                speech += 1
            if self.kind == self.mm.ADVICE:
                if role == 'header':
                    block, item = block + 1, 0
                elif role in ('speech', 'none'):
                    item += 1
                out.append((role, speech, (block, item)))
            else:
                out.append((role, speech, None))
        if self.kind in (self.mm.VERDICT, self.mm.MISSED):
            show, place, sizes = 1, 0, {}
            for i, (role, speech, _) in enumerate(out):
                if role == 'blank':
                    show, place = show + (place > 0), 0
                    continue
                place += 1
                sizes[show] = place
                out[i] = (role, speech, (show, place))
            out = [(r, s, c and (c[0], c[1], sizes[c[0]])) for r, s, c in out]
        return out

    def _inner(self, text):
        return text[1:-1] if '\n' not in text and len(text) > 1 and text[0] == text[-1] == '"' else text

    def _pages(self, text):
        return self.mm.pages(self._inner(text).replace('\n', '\r\n'))

    def _tags(self, text):
        found = []
        for body, _ in self._pages(text):
            for tag in self.mm.TAG.findall(self.mm.split(body)[1]):
                if tag not in found:
                    found.append(tag)
        return ''.join(found)

    def summary(self, rows):
        layout = self._layout(rows)
        speeches = sum(1 for role, _, _ in layout if role == 'speech')
        noun = 'tips' if self.kind == self.mm.TIPS else 'speeches'
        size, lines = self.mm.limits(self.number - 1)
        text = f'{self.title}: {speeches} {noun}, a row each (a quoted record) — pages ended by ↓, each page\'s ' \
               f'expression / speaker tags （笑）（怒）（気）（藤波）（井上） at its end; a page holds {size} bytes in ' \
               f'{lines} lines (model.mm_dialogue). Their words are edited; the pages, tags and quotes stay.'
        if self.kind == self.mm.ADVICE:
            text += ' Headers (' + next((rows[i] for i, l in enumerate(layout) if l[0] == 'header'), '') + ') open ' \
                    'the prompts and the Matchmaking / Match Rating / Other lists, whose items the advice index ' \
                    f'(file{INDEX + self.slot}) numbers; なし: no answer. They stay as they are.'
        elif self.kind in (self.mm.VERDICT, self.mm.MISSED):
            shows = max((c[0] for _, _, c in layout if c), default=0)
            text += f' {shows} shows\' verdicts, best first, between blank lines.'
        elif self.kind == self.mm.TIPS:
            text = f'{self.title}: {speeches} loading tips (one shown at random, 0x1B27AC), a row each: one page of ' \
                   f'up to {lines} lines, {size} bytes. Their words are edited; the quotes stay.'
        main = self.mm.FIRST.get(self.kind)
        if main is not None:
            copies = [e + 1 for e in self.mm.copies(self.number - 1)]
            if self.number != main + 2 and len(copies) > 1:
                text += f' A copy of file{main + 2} (slots 0, 1 and 7 hold the same text; the game reads slot 1\'s): ' \
                        'Mode text writes all three, a Text files edit only this file.'
            elif len(copies) > 1:
                others = [n for n in copies if n != self.number]
                text += f' Its copies file{others[0]} and file{others[1]} hold the same text: Mode text writes all ' \
                        'three, a Text files edit only this file.'
        return text

    def describe(self, rows, index):
        role, speech, context = self._layout(rows)[index]
        if role == 'speech':
            pages = len(self._pages(rows[index]))
            bits = [f'Tip {speech}' if self.kind == self.mm.TIPS else f'Speech {speech}']
            if self.kind == self.mm.ADVICE and context:
                block, item = context
                bits.append(f'Prompt {item}' if block == 0 else
                            f'{CATEGORIES[block - 1] if block <= len(CATEGORIES) else "Block " + str(block)} {item}')
            elif context:
                bits.append(f'Show {context[0]}, verdict {context[1]} of {context[2]}')
            bits.append(f'{pages} page' + ('s' if pages != 1 else ''))
            tags = self._tags(rows[index])
            if tags:
                bits.append(tags)
            return ' · '.join(bits)
        if role == 'header':
            return f'Header · {rows[index]}'
        if role == 'none':
            if self.kind == self.mm.ADVICE and context and context[0] > 0:
                block, item = context
                return f'{CATEGORIES[block - 1] if block <= len(CATEGORIES) else "Block " + str(block)} {item} · ' \
                       'なし (no answer)'
            return 'なし (no speech)'
        return 'Blank line'

    def tip(self, rows, index):
        role, _, _ = self._layout(rows)[index]
        if role == 'speech':
            tags = [self.mm.describe_tags(self.mm.split(body)[1]) for body, _ in self._pages(rows[index])]
            return ' / '.join(f'page {k + 1}: {t}' for k, t in enumerate(tags) if t)
        return {'header': 'A header the code compares: it stays as it is',
                'none': 'なし marks an item without a speech: it stays as it is',
                'blank': 'A blank line between speeches: it stays blank'}[role]

    # ---- checks
    def problem(self, rows, index, text):
        if text == rows[index]:
            return ''
        role, _, _ = self._layout(rows)[index]
        if role != 'speech':
            return {'header': f'A header ({rows[index]}) is a key the game compares: it stays as it is.',
                    'none': 'なし marks an item without a speech (the game compares it): it stays as it is.',
                    'blank': 'A blank line between speeches stays blank.'}[role]
        old = rows[index]
        if text.count('\n') != old.count('\n'):
            return f'Keep the speech\'s {old.count(chr(10)) + 1} lines (the file\'s lines: move words between them).'
        if text.count('"') != old.count('"') or self._inner(old) != old and self._inner(text) == text:
            return 'Keep the quotation marks as they are: they open and close the speech.'
        mm = self.mm
        old_pages, new_pages = self._pages(old), self._pages(text)
        if len(new_pages) != len(old_pages):
            return f'Keep its {len(old_pages)} page' + ('s' if len(old_pages) != 1 else '') + \
                   ': ↓ ends a page (the game turns the page there).'
        disc = self._pages(self.disc[index]) if index < len(self.disc) and _is_speech(self.disc[index]) else []
        if len(disc) != len(old_pages):
            disc = []
        for k, ((old_body, _), (body, _)) in enumerate(zip(old_pages, new_pages)):
            if body == old_body:
                continue
            old_words, suffix = mm.split(old_body)
            words, new_suffix = mm.split(body)
            if new_suffix != suffix:
                tags = suffix.strip(' 　')
                return f'Page {k + 1} ends with its tags {tags}: keep them at its end as they are (its expression / ' \
                       'speaker).' \
                    if tags else f'Page {k + 1} has no tags: （…） at a page\'s end marks its expression or speaker ' \
                                 '(use ( ) for words).'
            original = old_words.replace('\r\n', '\n')
            if disc:
                stored = mm.split(disc[k][0])[0].replace('\r\n', '\n')
                if stored.count('\n') > original.count('\n'):
                    original = stored
            found = mm.problems(self.number - 1, words.replace('\r\n', '\n'), original, suffix)
            if found:
                return f'Page {k + 1} cannot hold it: ' + '; '.join(found) + '.'
        return ''


# ------------------------------------------------------------------------ registry
register(SERIAL, range(QUOTAS, QUOTAS + 8), GroupQuotas)
register(SERIAL, range(SHOWS, SHOWS + 8), Shows)
register(SERIAL, range(TITLES, TITLES + 8), Titles)
register(SERIAL, range(INDEX, INDEX + 8), AdviceIndex)
register(SERIAL, (*range(2854, 2886), 2902), Speeches)
