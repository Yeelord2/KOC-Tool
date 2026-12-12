"""King of Colosseum Red (SLPM_651.76, KOC1DATA.BIN) and Green (SLPM_652.06, KOC2DATA.BIN): what their .koctext
files' rows are (model.text_formats), read from the game's own loaders (traced in the executables, 2026-10-23).

Trial Road's text is read by three kinds of loader, each a few lines of the same code (archive ids are zero-based in
the code: file N is id N - 1):
  pages   the note skipper (Red 0x1BED58, Green 0x1CBEA8) skips CR/LF and every line starting with // (the writers'
          notes: banners, headings, page markers, speaker tags); then the page — its lines up to the first empty
          line — is copied into a 256-byte slot without a bound, and the CR/LF after it skipped: scenario scripts,
          schedule messages (96 pages: 12 months x 4 weeks x 2), partner / evaluation / advice messages
  lines   each line into a slot of its own (8 to 64 bytes, by the list; no bound), the CR/LF after it skipped, so an
          empty line is no entry (the entries after it would move up a slot); the menus skip // notes first, the
          lists do not
  numbers atoi per line (not text files: 814-817, 853-860, 866-870 …)
A change that would move what the game reads (a page's empty line, a note turned into text, an emptied entry) is
refused; text longer than its slot is refused; names the code compares with its own strings stay as they are; a file
whose reader is not traced keeps its rows (the tool's rule: only what the game is seen reading is editable).
"""
from dataclasses import dataclass
import re
from types import SimpleNamespace

from koctool.model.text_formats import Field, TextFormat, byte_size, check_field, register

RED, GREEN = 'SLPM_651.76', 'SLPM_652.06'
ROUTES = ('Major Conquest New Japan', 'Major Conquest All Japan', 'Stop the VT', 'Top of Junior', 'NOAH', 'ZERO-ONE')
MONTHS = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
          'November', 'December')
NUMERIC = re.compile(r'[\s\d.,+\-]+')       # (GameTextCatalogue.edited_many: number-only script fields stay)
ALL_JAPAN = '全日本隊 / ＢＡＴＴ'              # the player factions sent to Top of Junior's All Japan files (strcmp)


def _hex(address):
    return f'0x{address:X}'


def _plain_problem(old, new):
    """The Text page's own rules for script text (GameTextCatalogue.edited_many), said early."""
    if '\r' in new or new.count('\n') != old.count('\n') or new.count('\t') != old.count('\t'):
        return 'Keep the row\'s line breaks and tabs (script text).'
    if new.count('"') != old.count('"'):
        return 'Keep the row\'s quotation marks (they delimit script records).'
    if '\0' in new:
        return 'A row cannot hold a NUL character.'
    for a, b in zip(old.split('\t'), new.split('\t')):
        if NUMERIC.fullmatch(a) and a != b:
            return 'Number-only script text stays as it is (the Text page\'s rule for script files).'
    if byte_size(new) is None or new.encode('cp932').decode('cp932') != new:
        return 'It has a character the game cannot store (Shift-JIS).'
    return ''


def _numeric(text):
    """Why the Text page keeps ``text`` anyway (a number-only script row), else ''."""
    if text and NUMERIC.fullmatch(text):
        return 'Number-only script text stays as it is (the Text page\'s rule for script files).'
    return ''


def _note_text(line):
    """A // note's words, its marks (//, －, ■, the brackets) taken off."""
    text = line[2:].strip(' \u3000')
    if text.startswith('['):
        return text.strip('[]')
    if text.startswith('<'):
        return text.strip('<>')
    return text.strip('－-■').strip(' \u3000')


def _note_kind(lines, index):
    """What a // note row is by the writers' marks: Banner, Heading, Page marker, Speaker note, Title note, Note."""
    body = lines[index][2:].strip(' \u3000')
    if body and set(body) <= set('■□'):
        return 'Banner'
    if index and lines[index - 1].startswith('//■'):
        return 'Heading'
    if body.startswith(('－', '〈')):
        return 'Page marker'
    if body.startswith('['):
        return 'Speaker note'
    if body.startswith('<'):
        return 'Title note'
    if body.startswith('「'):
        return 'Heading'
    return 'Note'


class _Legacy(TextFormat):
    """A Red / Green format. ``fixed(rows, i)`` says why row i stays as it is ('' when it may change); ``problem``
    starts from it. Its rows are analysed once per text (what a row is depends on the rows around it)."""

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.profile = catalogue.assets.profile
        self.green = self.profile == GREEN
        self._memo = (None, None)

    def analysis(self, rows):
        key = tuple(rows)
        if self._memo[0] != key:
            self._memo = (key, self.analyse(list(key)))
        return self._memo[1]

    def analyse(self, rows):
        return None

    def fixed(self, rows, index):
        return ''

    def _read_lines(self, number):
        """File ``number``'s lines as the game reads them (CRLF separated, cp932)."""
        data = bytes(self.catalogue.source.read(number))
        return data.decode('cp932', errors='replace').split('\r\n')


# ====================================================================== pages (scripts and messages)
def page_spans(lines, limit=None):
    """The pages the loader reads from ``lines`` — the game's own walk (the note skipper, then the page copy):
    [(first, last)] line indexes, at most ``limit``. Before a page, empty lines and // lines are skipped; a page is
    its lines up to the next empty line (a // line inside a page is text); the empty lines after it are skipped."""
    out, i, n = [], 0, len(lines)
    while limit is None or len(out) < limit:
        while i < n and not lines[i]:
            i += 1
        while i < n and lines[i].startswith('//'):
            i += 1
            while i < n and not lines[i]:
                i += 1
        if i >= n:
            break
        start = i
        while i + 1 < n and lines[i + 1]:
            i += 1
        out.append((start, i))
        i += 1
    return out


@dataclass(frozen=True)
class Script:
    kind: str           # scenario · schedule · partner · evaluation · opening · advice · training
    title: str
    reader: int         # the loader's call (the file's id → its page walk)
    note: str           # who reads it, when
    limit: int | None = None
    room: int = 255     # a page's Shift-JIS bytes (its slot less the NUL)


class PageScript(_Legacy):
    """Pages a loader copies one after another (module docstring, 'pages')."""

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.spec = _SCRIPTS[self.profile][number]
        self.title = self.spec.title

    def analyse(self, rows):
        spans = page_spans(rows, self.spec.limit)
        page_of = {}
        for k, (a, b) in enumerate(spans):
            for j in range(a, b + 1):
                page_of[j] = (k, j - a, b - a + 1)
        # each page's marker (the last heading / page marker before it) and speaker (the [..] note in its gap)
        marks, speakers, mark, speaker, k = [], [], '', '', 0
        for j, line in enumerate(rows):
            if k < len(spans) and j == spans[k][0]:
                marks.append(mark)
                speakers.append(speaker)
                speaker = ''
                k += 1
            if j in page_of or not line.startswith('//'):
                continue
            kind = _note_kind(rows, j)
            if kind == 'Speaker note':
                speaker = _note_text(line)
            elif kind in ('Page marker', 'Title note') or (kind == 'Heading' and '「' in line):
                mark = _note_text(line).split('※')[0].strip(' \u3000')
        return SimpleNamespace(spans=spans, page_of=page_of, marks=marks, speakers=speakers)

    def page_label(self, a, k):
        kind, mark = self.spec.kind, a.marks[k] if k < len(a.marks) else ''
        if kind == 'schedule':
            return f'{MONTHS[k // 8]}, week {k // 2 % 4 + 1}, page {k % 2 + 1}'
        if kind == 'evaluation':
            return f'CP group {k // 3 + 1}, message {k % 3 + 1}' + (f' (marked {mark})' if mark else '')
        if kind == 'training':
            found = re.search(r'「(.+?)」', mark)
            return found.group(1) if found else mark or f'Entry {k + 1}'
        if kind == 'advice':
            return f'Tip {k + 1}' + (f' · {mark}' if mark else '')
        if kind == 'partner':
            return f'Page {k + 1}' + (f' · {mark}' if mark else '')
        return f'Page {k + 1} of {len(a.spans)}'

    def summary(self, rows):
        a = self.analysis(rows)
        s = self.spec
        order = {'schedule': 'in week order — January week 1 page 1 to December week 4 page 2, two a week',
                 'evaluation': 'as 5 groups of 3 by the match\'s CP (one of a group\'s 3 shown at random)',
                 'training': 'one a training, from slot 1'}.get(s.kind, 'in order')
        unread = sum(1 for j, line in enumerate(rows) if line and not line.startswith('//') and j not in a.page_of)
        reads = f'{len(a.spans)} pages the game reads {order}' if not s.note.startswith('not read') else \
            f'{len(a.spans)} pages as its loader would read them'
        return (f'{self.title}: {reads} — {s.note}. A page is its text lines up to '
                f'an empty line, copied into a {s.room + 1}-byte slot ({s.room} Shift-JIS bytes with its line breaks; '
                f'{_hex(s.reader)}); the // lines before a page — banners, headings, page markers, speaker notes — are '
                f'the writers\' notes, skipped by the game ({_hex(_SKIPPER[self.profile])})' +
                (f'; {unread} text lines after the {s.limit} pages it reads are not read' if unread else '') + '.')

    def describe(self, rows, index):
        a = self.analysis(rows)
        line = rows[index]
        if index in a.page_of:
            k, j, n = a.page_of[index]
            speaker = a.speakers[k] if k < len(a.speakers) else ''
            return f'{self.page_label(a, k)} · line {j + 1} of {n}' + (f' · {speaker}' if speaker else '')
        if not line:
            return 'Page break (empty line)' if index and (index - 1) in a.page_of else 'Empty line'
        if line.startswith('//'):
            kind = _note_kind(rows, index)
            words = _note_text(line)
            return f'{kind} (a note, skipped by the game)' + (f' · {words}' if words and kind != 'Banner' else '')
        return f'Not read (the game reads {self.spec.limit} pages)'

    def fixed(self, rows, index):
        if not rows[index]:
            return 'An empty line ends a page (the game copies a page up to an empty line): it stays empty.'
        if index in self.analysis(rows).page_of:
            return _numeric(rows[index])
        return ''

    def problem(self, rows, index, text):
        old = rows[index]
        if text == old:
            return ''
        message = self.fixed(rows, index) or _plain_problem(old, text)
        if message:
            return message
        a = self.analysis(rows)
        if index in a.page_of:
            if not text:
                return 'A page\'s line may not be empty: an empty line ends the page, and every page after it would ' \
                       'move.'
            if text.startswith('//'):
                return 'A page\'s line may not start with //: the game skips // lines before a page as notes.'
        elif old.startswith('//') and not text.startswith('//'):
            return 'A note stays a note: keep the // at its start (without it the game would read the line as a page).'
        new = list(rows)
        new[index] = text
        if page_spans(new, self.spec.limit) != a.spans:
            return 'This would change the pages the game reads (their order is their meaning): keep the empty lines ' \
                   'and notes where they are.'
        if index in a.page_of:
            first, last = a.spans[a.page_of[index][0]]
            size = sum(byte_size(new[j]) or 0 for j in range(first, last + 1)) + 2 * (last - first)
            room = self.spec.room
            if size > room:
                return f'A page holds {room} Shift-JIS bytes with its line breaks (a {room + 1}-byte slot the game ' \
                       f'copies it into without a bound); this one would need {size}.'
        return ''


def _scripts(green):
    """Every page script of the game: {file: Script} (the route → file choices traced at the loaders)."""
    out = {}
    names = ROUTES[:6 if green else 4]
    alt = f'Top of Junior when the player\'s faction is {ALL_JAPAN}'

    def scenario(first, title, reader, choose):
        for r, name in enumerate(names):
            note = f'read for {name} (file{first} + route, {_hex(choose)})'
            if r == 3:
                note += f'; file{first + len(names)} instead for {ALL_JAPAN}'
            out[first + r] = Script('scenario', f'{title} · {name}', reader, note)
        out[first + len(names)] = Script('scenario', f'{title} · Top of Junior (All Japan version)', reader,
                                         f'read for {alt} ({_hex(choose)})')

    def by_route(kind, title, reader, choose, files, limit):
        """files: {file: (routes it is read for, words)}"""
        for n, (routes, words) in files.items():
            note = (f'read for {routes} ({_hex(choose)})' if routes else
                    f'not read: Top of Junior\'s own slot, the route reading file{min(files)} / file{min(files) + 1} '
                    f'instead ({_hex(choose)})')
            out[n] = Script(kind, f'{title} · {words}', reader, note, limit)

    if not green:
        scenario(795, 'Scenario opening', 0x1AD954, 0x1AD638)
        scenario(800, 'Good ending', 0x1AD954, 0x1AD8FC)
        scenario(805, 'Bad ending', 0x1AD954, 0x1AD7D8)
        for r, name in enumerate(names):
            out[810 + r] = Script('schedule', f'Schedule messages · {name} (normal)', 0x1AD380,
                                  f'read for {name}\'s weeks whose branch flag is clear (file810 + route, '
                                  f'{_hex(0x1AD35C)})', 96)
            out[818 + r] = Script('schedule', f'Schedule messages · {name} (branch)', 0x1AD380,
                                  f'read for {name}\'s weeks whose branch flag is set (file818 + route, '
                                  f'{_hex(0x1AD35C)})', 96)
        by_route('partner', 'Partner choice messages', 0x1B72B0, 0x1B726C, {
            826: ('Major Conquest New Japan and Top of Junior', 'Major Conquest New Japan'),
            827: (f'Major Conquest All Japan and {alt}', 'Major Conquest All Japan'),
            828: ('Stop the VT', 'Stop the VT (海外修行: training abroad)')}, 15)
        by_route('evaluation', 'Match evaluations', 0x1BCED0, 0x1BCE8C, {
            829: ('Major Conquest New Japan and Top of Junior', 'Major Conquest New Japan'),
            830: (f'Major Conquest All Japan and {alt}', 'Major Conquest All Japan'),
            831: ('Stop the VT', 'Stop the VT')}, 15)
        out[832] = Script('opening', 'Advice opening', 0x1BD1AC, f'read before the advice ({_hex(0x1BD1A4)})', 2)
        for k, n in enumerate(range(833, 845)):
            out[n] = Script('advice', f'Advice · set {k // 4 + 1}, file {k % 4 + 1} of 4', 0x1BD06C,
                            'one of three sets of four files (833-836, 837-840 by route, 841-844) chosen by the '
                            f'game\'s state ({_hex(0x1BCFF0)}); every page to the file\'s end')
        out[1033] = Script('training', 'Training descriptions', 0x1B288C,
                           f'the Training menu\'s help line per training ({_hex(0x1B28B8)}: 64-byte slots)', room=63)
    else:
        scenario(1108, 'Scenario opening', 0x1B904C, 0x1B8D80)
        scenario(1115, 'Bad ending', 0x1B904C, 0x1B8ED0)
        scenario(1122, 'Good ending', 0x1B904C, 0x1B8FF0)
        for r, name in enumerate(names):
            out[1053 + r] = Script('schedule', f'Schedule messages · {name} (normal)', 0x1B8AD0,
                                   f'read for {name}\'s weeks whose branch flag is clear (file1053 + route, '
                                   f'{_hex(0x1B8AA8)})', 96)
            out[1065 + r] = Script('schedule', f'Schedule messages · {name} (branch)', 0x1B8AD0,
                                   f'read for {name}\'s weeks whose branch flag is set (file1065 + route, '
                                   f'{_hex(0x1B8AA8)})', 96)
        by_route('partner', 'Partner choice messages', 0x1C2A8C, 0x1C2A4C, {
            1077: ('Major Conquest New Japan and Top of Junior', 'Major Conquest New Japan'),
            1078: (f'Major Conquest All Japan and {alt}', 'Major Conquest All Japan'),
            1079: ('Stop the VT', 'Stop the VT (海外修行: training abroad)'),
            1080: ('', 'Top of Junior slot (a copy of New Japan\'s)'),
            1081: ('NOAH', 'NOAH'), 1082: ('ZERO-ONE', 'ZERO-ONE')}, 15)
        by_route('evaluation', 'Match evaluations', 0x1C9E9C, 0x1C9E58, {
            1083: ('Major Conquest New Japan and Top of Junior', 'Major Conquest New Japan'),
            1084: (f'Major Conquest All Japan and {alt}', 'Major Conquest All Japan'),
            1085: ('Stop the VT', 'Stop the VT'), 1086: ('', 'Top of Junior slot (a copy of New Japan\'s)'),
            1087: ('NOAH', 'NOAH'), 1088: ('ZERO-ONE', 'ZERO-ONE')}, 15)
        out[1089] = Script('opening', 'Advice opening', 0x1CA174, f'read before the advice ({_hex(0x1CA16C)})', 2)
        for k, n in enumerate(range(1090, 1108)):
            out[n] = Script('advice', f'Advice · set {k // 6 + 1}, file {k % 6 + 1} of 6', 0x1CA034,
                            'one of three sets of six files (1090-1095, 1096-1101 by route, 1102-1107) chosen by the '
                            f'game\'s state ({_hex(0x1C9FBC)}); every page to the file\'s end')
        out[1399] = Script('training', 'Training descriptions', 0x1BE06C,
                           f'the Training menu\'s help line per training ({_hex(0x1BE098)}: 64-byte slots)', room=63)
    return out


_SKIPPER = {RED: 0x1BED58, GREEN: 0x1CBEA8}
_SCRIPTS = {RED: _scripts(False), GREEN: _scripts(True)}


# ====================================================================== lines (lists and menus)
@dataclass(frozen=True)
class Lines:
    kind: str           # roster · factions · team · labels · moves · voice · menu · items · item_text · descriptions
    title: str
    reader: int
    slot: int           # bytes per entry (the text gets slot - 1); 0: the loader truncates instead (voice)
    first: int = 0      # the slot the first entry goes to
    notes: bool = False  # whether // notes are skipped before each entry (the menus' loaders call the note skipper)
    limit: int | None = None
    label: str = 'Entry'
    note: str = ''


def line_entries(lines, notes, limit=None):
    """The rows the loader copies, in order: every non-empty line (not a // note when ``notes``), at most ``limit``."""
    out = []
    for j, line in enumerate(lines):
        if limit is not None and len(out) >= limit:
            break
        if line and not (notes and line.startswith('//')):
            out.append(j)
    return out


class LineList(_Legacy):
    """Entries one a line, each copied into a slot of its own (module docstring, 'lines')."""

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.spec = _LIST_SPECS[self.profile][number]
        self.title = self.spec.title
        self.keys = self._keys()
        self.context = self._context()

    def _keys(self):
        """Names the code finds by their text: a roster's (its compare sites), a Red faction list's (in the
        executable as the strings its faction checks compare with)."""
        if self.spec.kind == 'roster':
            return _ROSTER_KEYS[self.profile]
        if self.spec.kind == 'factions':
            exe = bytes(self.catalogue.assets.executable or b'')
            found = set()
            for line in self._read_lines(self.number):
                try:
                    raw = line.encode('cp932')
                except UnicodeEncodeError:
                    continue
                if line and b'\0' + raw + b'\0' in exe:
                    found.add(line)
            return frozenset(found)
        return frozenset()

    def _context(self):
        """Other files' rows naming this one's (factions, wrestlers, items, clip labels)."""
        kind, n = self.spec.kind, self.number
        try:
            if kind == 'roster':
                route = n - (1129 if self.green else 845)
                if self.green:
                    return {'factions': [''] + self._read_lines(1135 + route)}
                names = self._read_lines(849 + route)
                index = [int(x) for x in self._read_lines(853 + route) if x.strip().isdigit()]
                return {'factions': [names[i] if 0 <= i < len(names) else '' for i in index]}
            if kind == 'factions':
                return {'members': [int(x) for x in self._read_lines(853 + n - 849) if x.strip().isdigit()]}
            if kind == 'team':
                return {'wrestlers': [''] + self._read_lines(1129 + n - 1135)}
            if kind == 'item_text':
                items = self._read_lines(1400 if self.green else 1034)
                return {'items': (['－'] if self.green else []) + items}
            if kind == 'voice':
                return {'clips': self._read_lines(1079)}
        except (IndexError, KeyError, ValueError):
            pass
        return {}

    def analyse(self, rows):
        entries = line_entries(rows, self.spec.notes, self.spec.limit)
        slot_of = {j: k + self.spec.first for k, j in enumerate(entries)}
        heading, headings = '', {}
        for j, line in enumerate(rows):
            if self.spec.notes and line.startswith('//'):
                found = re.search(r'「(.+?)」', line)
                heading = found.group(1) if found else _note_text(line)
            elif j in slot_of:
                headings[j] = heading
        return SimpleNamespace(entries=entries, slot_of=slot_of, headings=headings)

    def summary(self, rows):
        a = self.analysis(rows)
        s = self.spec
        room = (f'{s.slot}-byte slots ({s.slot - 1} Shift-JIS bytes)' if s.slot else
                '64-byte slots (the first 63 bytes of a line)')
        extra = []
        if s.first:
            extra.append(f'the first entry is slot {s.first}')
        if s.notes:
            extra.append('// lines are the writers\' notes, skipped by the game')
        readable = sum(1 for line in rows if line and not (s.notes and line.startswith('//')))
        if s.limit is not None and len(a.entries) < readable:
            extra.append(f'the game reads the first {s.limit}')
        keys = sum(1 for r in rows if r in self.keys)
        if keys:
            extra.append(f'{keys} {"name" if keys == 1 else "names"} the code compares with its own strings '
                         f'{"stays as it is" if keys == 1 else "stay as they are"}')
        if s.note:
            extra.append(s.note)
        return (f'{self.title}: {len(a.entries)} entries, one a line, copied in order into {room} ({_hex(s.reader)}); '
                f'an empty line is no entry' + ('. ' + '; '.join(extra)[:1].upper() + '; '.join(extra)[1:]
                                                if extra else '') + '.')

    def entry_name(self, rows, index, slot, a):
        s, text = self.spec, rows[index]
        kind = s.kind
        if kind == 'roster':
            factions = self.context.get('factions', [])
            faction = factions[slot] if 0 <= slot < len(factions) else ''
            return f'Wrestler {slot} · {text}' + (f' · {faction}' if faction else '')
        if kind == 'factions':
            members = self.context.get('members', [])
            count = sum(1 for m in members if m == slot) if members else None
            return f'Faction {slot} · {text}' + (f' · {count} wrestler{"" if count == 1 else "s"}'
                                                  if count is not None else '')
        if kind == 'team':
            wrestlers = self.context.get('wrestlers', [])
            who = wrestlers[slot] if slot < len(wrestlers) else ''
            return f'Faction of wrestler {slot}' + (f' ({who})' if who else '') + f' · {text}'
        if kind == 'labels':
            return f'{s.label} {slot} · {text}'
        if kind == 'item_text':
            items = self.context.get('items', [])
            item = items[slot] if slot < len(items) else ''
            return f'{s.label} · {item if item and item != "－" else f"slot {slot} (no item)"}'
        if kind == 'descriptions':
            heading = a.headings.get(index, '')
            return f'Description · {heading or f"item {slot // 4}"} · grade {slot % 4 + 1} of 4'
        if kind == 'voice':
            clips = self.context.get('clips', [])
            clip = clips[slot].split()[0] if slot < len(clips) and clips[slot].split() else ''
            return f'Voice {slot + 1}' + (f' · {clip}' if clip else '')
        if kind == 'menu':
            heading = a.headings.get(index, '')
            return f'{s.label} {slot + 1 - s.first}' + (f' · {heading}' if heading else '')
        return f'{s.label} {slot} · {text}'

    def placeholder(self, rows, index):
        """Whether row ``index`` is a Red list's slot-0 '－' (where Green's lists start at slot 1)."""
        a = self.analysis(rows)
        return (a.slot_of.get(index) == 0 and rows[index] == '－' and
                self.spec.kind in ('roster', 'labels', 'items'))

    def describe(self, rows, index):
        a = self.analysis(rows)
        line = rows[index]
        if index in a.slot_of:
            if self.placeholder(rows, index):
                return f'{self.spec.label} 0 · － (the list\'s empty slot)'
            return self.entry_name(rows, index, a.slot_of[index], a)
        if not line:
            return 'Empty line (skipped by the game)'
        if self.spec.notes and line.startswith('//'):
            return f'Heading (a note, skipped by the game) · {_note_text(line)}'
        return f'Not read (the game reads {self.spec.limit} entries)'

    def choices(self, rows, index):
        """A Green faction row's values: its route's factions (the file's own names); () for any other row."""
        if self.spec.kind != 'team' or index not in self.analysis(rows).slot_of or self.fixed(rows, index):
            return ()
        return tuple(dict.fromkeys([rows[index], *(r for r in rows if r and not r.startswith('//'))]))

    def fixed(self, rows, index):
        a = self.analysis(rows)
        old = rows[index]
        if index not in a.slot_of:
            if not old:
                return 'An empty line stays empty (the game skips it; text there would be read as an entry, moving ' \
                       'every entry after it).'
            return ''
        if self.placeholder(rows, index):
            return 'Slot 0 (－) is the list\'s empty choice: it stays as it is.'
        if old in self.keys:
            return f'The game\'s code compares {old} with its own copy of the name ' \
                   f'({_KEY_SITES[self.profile][self.spec.kind]}): it stays as it is.'
        return _numeric(old)

    def problem(self, rows, index, text):
        old = rows[index]
        if text == old:
            return ''
        message = self.fixed(rows, index) or _plain_problem(old, text)
        if message:
            return message
        a = self.analysis(rows)
        s = self.spec
        if index not in a.slot_of:
            if s.notes and old.startswith('//') and not text.startswith('//'):
                return 'A note stays a note: keep the // at its start.'
            return ''           # (after the entries the game reads)
        if not text:
            return 'An entry may not be empty: the game skips empty lines, so every entry after it would move up a ' \
                   'slot.'
        if s.notes and text.startswith('//'):
            return 'An entry may not start with //: the game would skip it as a note.'
        if s.kind == 'team':
            allowed = self.choices(rows, index)
            if text not in allowed:
                return f'A wrestler\'s faction is one of this route\'s: {", ".join(allowed[:8])}.'
            return ''
        size = byte_size(text)
        if s.slot and size > s.slot - 1:
            return f'An entry holds {s.slot - 1} Shift-JIS bytes (a {s.slot}-byte slot the game copies it into ' \
                   f'without a bound); it needs {size}.'
        return ''


def _lists(green):
    out = {}
    if not green:
        counts, factions = (64, 60, 51, 32), (6, 7, 8, 6)
        for r in range(4):
            out[845 + r] = Lines('roster', f'Trial Road wrestlers · {ROUTES[r]}', 0x1A2624, 64, limit=counts[r],
                                 label='Wrestler', note=f'the code sets the count, {counts[r]} ({_hex(0x1A24E0)}); '
                                 f'slot 0 is the list\'s －; a wrestler\'s faction is its number in file{853 + r} '
                                 f'({_hex(0x1A2820)}), naming a row of file{849 + r}')
            out[849 + r] = Lines('factions', f'Trial Road factions · {ROUTES[r]}', 0x1A2724, 32, limit=factions[r],
                                 label='Faction', note=f'the code sets the count, {factions[r]} ({_hex(0x1A25E8)}); '
                                 f'file{845 + r}\'s wrestlers name theirs by number (file{853 + r}); the player\'s is '
                                 'copied and compared by name')
        out[264] = Lines('moves', 'Trial Road move names', 0x1A8AA0, 52, first=1, limit=2435, label='Move',
                         note='52-byte records of a 0x1EF64-byte table, cleared first (0x1A8A00); four disc names are '
                              'longer and run into the next record')
        out[1078] = Lines('voice', 'Commentary voice script (voice test)', 0x1C8570, 0, limit=8192, label='Voice',
                          note='shown with "%s" on the commentary voice test, which plays the row\'s position '
                               '(0x1C9D5C, 0x1C89D4); its clip label is row i of file1079')
        menus = {1031: ('menu', 'Trial Road title menu', 0x1A9548, 64, 0, None, 'Choice'),
                 1032: ('menu', 'Trial Road menu descriptions', 0x1AF2E4, 64, 0, None, 'Menu item'),
                 1034: ('items', 'Trial Road items', 0x1A66F4, 64, 0, 11, 'Item'),
                 1036: ('item_text', 'Trial Road item messages (used)', 0x1A68EC, 64, 0, 11, 'Used message'),
                 1037: ('item_text', 'Trial Road item refusals', 0x1A69D4, 64, 0, 11, 'Refusal'),
                 1038: ('descriptions', 'Trial Road item descriptions', 0x1A6ABC, 64, 0, 44, 'Description'),
                 1039: ('menu', 'Trial Road secret screen messages', 0x1BE180, 64, 0, 8, 'Message'),
                 1040: ('menu', 'Trial Road secret screen page names', 0x1BE094, 32, 0, 8, 'Page name')}
    else:
        for r in range(6):
            out[1129 + r] = Lines('roster', f'Trial Road wrestlers · {ROUTES[r]}', 0x1ABDC8, 64, first=1,
                                  label='Wrestler', note=f'the count is the file\'s (stored, {_hex(0x1ABEC8)}); '
                                  f'row i\'s faction is row i of file{1135 + r}')
            out[1135 + r] = Lines('team', f'Trial Road factions · {ROUTES[r]}', 0x1ABEE0, 64, first=1,
                                  label='Faction', note=f'one a wrestler: row i is the faction of file{1129 + r}\'s '
                                  f'row i, a name the code compares ({ALL_JAPAN}, ＷＡＲ …)')
        out[265] = Lines('moves', 'Trial Road move names', 0x1B3420, 52, first=1, limit=2435, label='Move',
                         note='52-byte records (the loader of Red\'s file264)')
        menus = {1397: ('menu', 'Trial Road title menu', 0x1B3EF8, 64, 0, None, 'Choice'),
                 1398: ('menu', 'Trial Road menu descriptions', 0x1BAABC, 64, 0, None, 'Menu item'),
                 1400: ('items', 'Trial Road items', 0x1B01E4, 64, 1, 10, 'Item'),
                 1402: ('item_text', 'Trial Road item messages (used)', 0x1B03DC, 64, 0, 11, 'Used message'),
                 1403: ('item_text', 'Trial Road item refusals', 0x1B04C4, 64, 0, 11, 'Refusal'),
                 1404: ('descriptions', 'Trial Road item descriptions', 0x1B05AC, 64, 0, 44, 'Description'),
                 1405: ('menu', 'Trial Road secret screen messages', 0x1CB260, 64, 0, 8, 'Message'),
                 1406: ('menu', 'Trial Road secret screen page names', 0x1CB174, 32, 0, 8, 'Page name')}
    for n, (kind, title, reader, slot, first, limit, label) in menus.items():
        out[n] = Lines(kind, title, reader, slot, first, True, limit, label,
                       'four lines an item: its grades (？ before it is known, then 1-3)' if kind == 'descriptions' else
                       '')
    for n, (label, slot, reader) in _LABELS[GREEN if green else RED].items():
        out[n] = Lines('labels', f'Trial Road label list · {label}', reader, slot, 1 if green else 0, label=label,
                       note='a week\'s stored value is its slot number (Trial Road page)' +
                       ('' if green else '; slot 0 is the list\'s －'))
    return out


# Trial Road's label lists: {file: (the Trial Road page's label, slot bytes, loader)} — the slots differ by list
# (model.trial_road says 64 for all; the loaders step 8, 16, 32 or 64 bytes)
_LABELS = {
    RED: {930: ('Match type', 64, 0x1A3404), 865: ('Championship', 32, 0x1A3C2C), 874: ('Time limit', 8, 0x1A34EC),
          879: ('Count (10/20)', 8, 0x1A35D4), 888: ('Level (low/normal/high)', 8, 0x1A36BC),
          893: ('Venue', 32, 0x1A37A4), 902: ('Ring', 32, 0x1A388C), 907: ('Referee', 16, 0x1A3974),
          912: ('Ring announcer', 16, 0x1A3A5C), 917: ('Commentator', 32, 0x1A3B44)},
    GREEN: {1246: ('Match type', 64, 0x1ACE34), 1153: ('Championship', 64, 0x1AD65C),
            1166: ('Time limit', 8, 0x1ACF1C), 1173: ('Count (10/20)', 8, 0x1AD004),
            1186: ('Level (low/normal/high)', 8, 0x1AD0EC), 1193: ('Venue', 32, 0x1AD1D4),
            1206: ('Ring', 32, 0x1AD2BC), 1213: ('Referee', 32, 0x1AD3A4), 1220: ('Ring announcer', 16, 0x1AD48C),
            1227: ('Commentator', 32, 0x1AD574)},
}
# wrestlers the code finds by their name (strcmp of its own copies with the roster's slots and the player's name)
_ROSTER_KEYS = {RED: frozenset(('ジャイアント\u3000馬場', '山崎\u3000一夫')),
                GREEN: frozenset(('ジャイアント\u3000馬場', '山崎\u3000一夫', '百田\u3000光雄'))}
_KEY_SITES = {RED: {'roster': 'strcmp at 0x1BAAE4-0x1BABD0',
                    'factions': 'its faction checks: strcmp at 0x1AD648, 0x1B70A8, 0x1BCE9C, 0x1C0818 …'},
              GREEN: {'roster': 'strcmp at 0x1C7748-0x1C78A4',
                      'factions': 'its faction checks: strcmp at 0x1B8D90, 0x1C2A5C, 0x1C9E68, 0x1CDAB8 …'}}
_LIST_SPECS = {RED: _lists(False), GREEN: _lists(True)}


# ====================================================================== two-value rows
class VoiceLines(_Legacy):
    """Green file1460: a voice clip's label and its words in one row ('ａ1＿パンチを…'), the voice test's text."""
    title = 'Commentary voice script (voice test)'
    PATTERN = re.compile(r'([^＿]+)＿(.*)')

    def summary(self, rows):
        n = sum(1 for r in rows if self.PATTERN.fullmatch(r))
        return (f'{self.title}: {n} voice clips, one a line — Clip · Words, joined by ＿ — copied into 64-byte slots '
                '(the first 63 bytes of a line; 0x1D6588) and shown on the commentary voice test, which plays the '
                'row\'s position: the clip label names the recording and stays.')

    def handles(self, rows, index):
        return bool(self.PATTERN.fullmatch(rows[index]))

    def describe(self, rows, index):
        m = self.PATTERN.fullmatch(rows[index])
        return f'Voice {index + 1} · {m.group(1)}' if m else f'Voice {index + 1}'

    def fields(self, rows, index):
        m = self.PATTERN.fullmatch(rows[index])
        if not m:
            return ()
        return (Field('clip', 'Clip', m.group(1), 'fixed', 'The recording\'s label (shown on the voice test; the '
                      'voice played is the row\'s position)'),
                Field('words', 'Words', m.group(2), 'text', 'What the clip says, as the voice test shows it (the '
                      'loader copies a line\'s first 63 bytes, 0x1D65CC)'))

    def compose(self, rows, index, values):
        m = self.PATTERN.fullmatch(rows[index])
        if not m:
            return rows[index]
        return f'{values.get("clip", m.group(1))}＿{values.get("words", m.group(2))}'

    def problem(self, rows, index, text):
        old = rows[index]
        if text == old:
            return ''
        message = _plain_problem(old, text)
        if message:
            return message
        m = self.PATTERN.fullmatch(text)
        if not m:
            return 'Keep the clip label and the ＿ after it.'
        for field, value in zip(self.fields(rows, index), m.groups()):
            message = check_field(field, value)
            if message:
                return message
        return ''


class ClipLabels(_Legacy):
    """Red file1079: each voice clip's label ('Ａ０００１    ０': its name, then its number — the row's own)."""
    title = 'Commentary voice clip labels'
    PATTERN = re.compile(r'(\S+)(\s+)(\S+)')
    TIP = ('shown as "%s／%d" on the commentary voice test (0x1C8A3C), which plays the row\'s position (0x1C89D4): the '
           'label only names the recording')

    def summary(self, rows):
        n = sum(1 for r in rows if self.PATTERN.fullmatch(r))
        return (f'{self.title}: {n} labels, one a line — Clip · Number (the row\'s position) — copied into 32-byte '
                f'slots (0x1C8698) for the voice test, beside file1078\'s words; {self.TIP}, so they stay.')

    def handles(self, rows, index):
        return bool(self.PATTERN.fullmatch(rows[index]))

    def describe(self, rows, index):
        m = self.PATTERN.fullmatch(rows[index])
        return f'Clip label {index + 1} · {m.group(1)}' if m else 'Clip label'

    def fields(self, rows, index):
        m = self.PATTERN.fullmatch(rows[index])
        if not m:
            return ()
        return (Field('clip', 'Clip', m.group(1), 'fixed', 'The recording\'s name: ' + self.TIP),
                Field('number', 'Number', m.group(3), 'fixed', 'The row\'s position: ' + self.TIP))

    def compose(self, rows, index, values):
        m = self.PATTERN.fullmatch(rows[index])
        if not m:
            return rows[index]
        return f'{values.get("clip", m.group(1))}{m.group(2)}{values.get("number", m.group(3))}'

    def fixed(self, rows, index):
        return f'A clip\'s label stays as it is: it is {self.TIP}.'

    def problem(self, rows, index, text):
        return '' if text == rows[index] else self.fixed(rows, index)


class InfoSys(_Legacy):
    """Red file42 / Green file49: the HDD install's title information, 'key = value' lines in the format of the
    PlayStation BB Navigator's info.sys (the executable names info.sys beside icon.sys and jkt_cp.png, Red 0x302ED0;
    files 38-42 / 45-49 are the install's two icons, jacket and copyright PNGs and this text, read raw by its streaming
    loader, Red 0x16FF34 / Green 0x173EB8): the keys and values are the system's, the game only copies them."""
    title = 'HDD install title information (info.sys)'
    PATTERN = re.compile(r'(\S+?)(\s*=\s?)(.*)')
    TIPS = {'title': 'The title the PlayStation BB Navigator lists for the installed game (one line of Shift-JIS)',
            'title_id': 'The product code the system matches with the disc',
            'release_date': 'The release date (YYYYMMDD)', 'developer_id': 'The developer, as the system lists it',
            'publisher_id': 'The publisher, as the system lists it', 'note': 'A note (empty on the disc)',
            'content_web': 'The web site the system shows', 'genre': 'The genre the system shows',
            'image_count': 'How many jacket pictures (the PNG file before this one)',
            'copyright_imgcount': 'How many copyright pictures'}
    EDITABLE = ('title',)

    def summary(self, rows):
        n = sum(1 for r in rows if self.PATTERN.fullmatch(r))
        return (f'{self.title}: {n} settings, one a line — Key = Value — which the game copies as they are with its '
                'HDD install files for the system to read (info.sys); the keys, IDs, dates and flags stay, the title '
                'may change.')

    def handles(self, rows, index):
        return bool(self.PATTERN.fullmatch(rows[index]))

    def describe(self, rows, index):
        m = self.PATTERN.fullmatch(rows[index])
        return f'Setting · {m.group(1)}' if m else 'Setting'

    def fields(self, rows, index):
        m = self.PATTERN.fullmatch(rows[index])
        if not m:
            return ()
        key, _, value = m.groups()
        tip = self.TIPS.get(key, 'A setting the system reads')
        editable = key in self.EDITABLE
        return (Field('key', 'Key', key, 'fixed', 'The setting\'s name (the system\'s key)'),
                Field('value', 'Value', value, 'text' if editable else 'fixed',
                      tip if editable else tip + ': kept as it is (the system\'s value; the game only copies it)',
                      blank=not editable))

    def compose(self, rows, index, values):
        m = self.PATTERN.fullmatch(rows[index])
        if not m:
            return rows[index]
        key, sep, value = m.groups()
        return f'{values.get("key", key)}{sep}{values.get("value", value)}'

    def problem(self, rows, index, text):
        old = rows[index]
        if text == old:
            return ''
        message = _plain_problem(old, text)
        if message:
            return message
        m, was = self.PATTERN.fullmatch(text), self.PATTERN.fullmatch(old)
        if not m or not was or m.group(2) != was.group(2):
            return 'Keep the line as Key = Value.'
        for field, value in zip(self.fields(rows, index), (m.group(1), m.group(3))):
            message = check_field(field, value)
            if message:
                return message
        return ''


# ====================================================================== Trial Road show names (model.trial_road)
class ShowNames(_Legacy):
    """A route's show names: 48 weeks, an empty line between them, of up to four lines (Trial Road, 'Show name')."""

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        from koctool.model import trial_road as tr
        self.tr = tr
        normal, branch = _show_bases(self.profile)
        route, is_branch = (number - branch, True) if number >= branch else (number - normal, False)
        self.title = f'Trial Road show names · {tr.ROUTE_NAMES[route]} ({"branch" if is_branch else "normal"} ' \
                     'schedule)'

    def analyse(self, rows):
        blocks, start = [], None
        for j, line in enumerate(rows + ['']):
            if line and start is None:
                start = j
            elif not line and start is not None:
                blocks.append((start, j - 1))
                start = None
        week_of = {}
        for k, (a, b) in enumerate(blocks):
            for j in range(a, b + 1):
                week_of[j] = (k, j - a, b - a + 1)
        return SimpleNamespace(blocks=blocks, week_of=week_of)

    def summary(self, rows):
        a = self.analysis(rows)
        return (f'{self.title}: {len(a.blocks)} weeks (Month 1 · Week 1 to Month 12 · Week 4), each up to '
                f'{self.tr.SHOW_LINES} lines of at most {self.tr.SHOW_LINE_BYTES} Shift-JIS bytes, an empty line '
                'between weeks; the game copies each line into a 64-byte slot without a bound, a week\'s lines at '
                f'512 bytes ({_hex(_SHOW_READERS[self.profile])}). Edited on Trial Road too.')

    def describe(self, rows, index):
        a = self.analysis(rows)
        if index in a.week_of:
            k, j, n = a.week_of[index]
            return f'Show name · Month {k // 4 + 1} · Week {k % 4 + 1} · line {j + 1} of {n}'
        return 'Week break (empty line)'

    def fixed(self, rows, index):
        return _numeric(rows[index]) if rows[index] else 'An empty line ends the week (Trial Road): it stays empty.'

    def problem(self, rows, index, text):
        old = rows[index]
        if text == old:
            return ''
        message = self.fixed(rows, index) or _plain_problem(old, text)
        if message:
            return message
        if not text:
            return 'Empty lines end the week: a show-name line may not be empty.'
        size = byte_size(text)
        if size > self.tr.SHOW_LINE_BYTES:
            return f'Each show-name line is limited to {self.tr.SHOW_LINE_BYTES} Shift-JIS bytes; it needs {size}.'
        return ''


_SHOW_READERS = {RED: 0x1A3278, GREEN: 0x1ACCB0}       # (the normal schedule's load; the branch one is its twin)


def _show_bases(profile):
    """(first normal file, first branch file) of the show names (model.trial_road)."""
    from koctool.model import trial_road as tr
    spec = next(s for s in tr._SPECS if s[0] == 'show')
    normal, branch, _ = spec[5] if profile == GREEN else spec[4]
    return normal, branch


def _show_files(profile):
    from koctool.model import trial_road as tr
    normal, branch = _show_bases(profile)
    count = tr.ROUTE_COUNTS[profile]
    return (*range(normal, normal + count), *range(branch, branch + count))


# ====================================================================== files whose reader is not traced
@dataclass(frozen=True)
class Untraced:
    kind: str           # credits · grid · title · list
    title: str
    why: str
    label: str = 'Entry'


class Kept(_Legacy):
    """Rows whose reader in the game is not traced: their breakdown shown, every row kept as it is."""

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.spec = _UNTRACED[self.profile][number]
        self.title = self.spec.title

    def summary(self, rows):
        s, n = self.spec, len(rows)
        if s.kind == 'credits':
            gaps = sum(1 for r in rows if not r.strip(' \u3000'))
            return (f'{self.title}: {n} staff-roll lines in 64-byte slots (63 Shift-JIS bytes; the table\'s header '
                    f'counts {n}) — role headings, each followed by its names, and {gaps} full-width-space lines as '
                    f'the roll\'s gaps. {s.why}')
        if s.kind == 'grid':
            return (f'{self.title}: {n} rows of 15 full-width characters — the name entry\'s kanji, grouped by reading '
                    f'(a group starts with its kana; \u3000 fills the rest). {s.why}')
        if s.kind == 'title':
            return f'{self.title}: one string behind a 16-byte header counting its bytes. {s.why}'
        return f'{self.title}: {n} entries, one a line. {s.why}'

    def describe(self, rows, index):
        s, text = self.spec, rows[index]
        if s.kind == 'credits':
            return 'Staff roll · gap (full-width space)' if not text.strip(' \u3000') else \
                f'Staff roll line {index + 1}'
        if s.kind == 'grid':
            if not text.strip('\u3000'):
                return 'Name entry characters · empty row'
            start = index
            while start and rows[start - 1].strip('\u3000'):
                start -= 1
            return f'Name entry characters · 「{rows[start][:1]}」 row {index - start + 1}'
        if s.kind == 'title':
            return 'Title'
        return f'{s.label} {index + 1} · {text}'

    CREDIT_ROOM = 63            # (a staff-roll line's 64-byte slot)

    def fixed(self, rows, index):
        if self.spec.kind == 'credits':
            return ''           # (editable within its slot: the user, 2026-10-23, "Unlock the Red/Green credits")
        why = self.spec.why
        return f'Kept as it is — {why[0].lower()}{why[1:]}'

    def problem(self, rows, index, text):
        if text == rows[index]:
            return ''
        if self.spec.kind == 'credits':
            if any(c in text for c in '\t\r\n'):
                return 'A staff-roll line may not hold a tab or a line break.'
            size = byte_size(text)
            if size is None:
                return 'This line has a character the game cannot store.'
            if size > self.CREDIT_ROOM:
                return f'A staff-roll line holds {self.CREDIT_ROOM} Shift-JIS bytes; it needs {size}.'
            return ''
        return self.fixed(rows, index)


_NO_LOADER = 'Its reader is not traced (no load of file{} found in the executable): the rows stay as they are.'
_ROLL = 'Its reader (the staff roll) is not traced; each line is edited within its 64-byte slot (63 bytes).'
_GRID = 'Its reader is not traced (the table keeps every row\'s byte and character counts anyway): the rows stay.'
_UNTRACED = {
    RED: {16: Untraced('credits', 'Staff credits', _ROLL), 44: Untraced('grid', 'Name entry characters', _GRID),
          14: Untraced('title', 'Title (タイトル)', 'Its reader is not traced: it stays as it is.'),
          1080: Untraced('list', 'Commentary move names', _NO_LOADER.format(1080), 'Move'),
          1081: Untraced('list', 'Commentary wrestler names', _NO_LOADER.format(1081), 'Wrestler'),
          1082: Untraced('list', 'Fighting styles (commentary)', _NO_LOADER.format(1082), 'Style')},
    GREEN: {17: Untraced('credits', 'Staff credits', _ROLL), 18: Untraced('credits', 'Staff credits (second)', _ROLL),
            51: Untraced('grid', 'Name entry characters', _GRID),
            15: Untraced('title', 'Title (タイトル)', 'Its reader is not traced: it stays as it is.'),
            1461: Untraced('list', 'Commentary wrestler names', _NO_LOADER.format(1461), 'Wrestler'),
            1462: Untraced('list', 'Fighting styles (commentary)', _NO_LOADER.format(1462), 'Style')},
}


# ------------------------------------------------------------------------ registry
for _profile in (RED, GREEN):
    register(_profile, _SCRIPTS[_profile], PageScript)
    register(_profile, _LIST_SPECS[_profile], LineList)
    register(_profile, _UNTRACED[_profile], Kept)
    register(_profile, _show_files(_profile), ShowNames)
register(RED, (42,), InfoSys)
register(GREEN, (49,), InfoSys)
register(RED, (1079,), ClipLabels)
register(GREEN, (1460,), VoiceLines)
