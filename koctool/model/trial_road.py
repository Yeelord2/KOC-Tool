"""Red/Green Trial Road schedules: twelve months x four weeks per route.

Every schedule table is plain CP932 text in the main data archive
(KOC1DATA.BIN for Red, KOC2DATA.BIN for Green). Archive files are one-based;
the native loaders pass zero-based IDs computed as base + route:

  Red   loads 0x1A2624..0x1A5E98 via 0x19F078, route halfword at state+0x3108
  Green loads 0x1ABDC8..0x1AF8D0 via 0x1A8828, route halfword at state+0x1710

Route numbers follow the menu (0 New Japan, 1 All Japan, 2 Vale Tudo,
3 Top of Junior, Green 4 NOAH, 5 ZERO-ONE); the message files confirm it.

Numeric tables hold one decimal value per week. Red's parser at 0x1A3E10
reads months 1..12 x weeks 1..4 with atoi and stores words at
[gp-0x5C78]+0xA188+month*40+week*8 (match type). Label lists are parsed into
slots of their list's size — 8 bytes (time, count, level), 16 (Red's referee,
announcer), 32 or 64 (model.text_formats_legacy, traced 2026-10-23): Red's
files keep a '－' placeholder in slot 0, Green's parser
(0x1ACE44) starts at slot 1, so a stored value is always the slot number.
Show names (0x1A4C38) are blank-line separated weeks of up to four lines,
each copied into a 64-byte slot without a bounds check.
Unidentified columns are exposed read-only and preserved byte for byte.
"""
from dataclasses import dataclass, replace
import re

PROFILES = {'SLPM_651.76': 'Red', 'SLPM_652.06': 'Green'}
ROUTE_NAMES = ('New Japan', 'All Japan', 'Pro Wrestling vs. Vale Tudo', 'Top of Junior', 'NOAH', 'ZERO-ONE')
ROUTE_COUNTS = {'SLPM_651.76': 4, 'SLPM_652.06': 6}
MONTHS, WEEKS_PER_MONTH = 12, 4
WEEKS = MONTHS * WEEKS_PER_MONTH
SHOW_LINES, SHOW_LINE_BYTES = 4, 63
RECORD = re.compile(rb'[^\r\n]*\d[^\r\n]*')
BLOCK = re.compile(rb'[^\r\n]+(?:\r\n[^\r\n]+)*')
# atoi tolerates surrounding spaces; Green file1238 stores '23 \t0'.
NUMBER = re.compile(rb' *\d+ *')
COLUMNS = re.compile(rb' *\d+ *(?:\t *\d+ *)*')

# key, label, kind, editable, Red (normal, branch, labels), Green (...), columns, note
_SPECS = (
    ('show', 'Show name', 'text', True, (861, 947, None), (1147, 1271, None), 0,
     'Up to four lines of at most 63 CP932 bytes.'),
    ('match', 'Match type', 'label', True, (931, 1007, 930), (1247, 1361, 1246), 1, ''),
    ('title', 'Championship', 'label', True, (866, 951, 865), (1154, 1277, 1153), 1, ''),
    ('time', 'Time limit', 'label', True, (875, 959, 874), (1167, 1289, 1166), 1, ''),
    ('count', 'Count (10/20)', 'label', True, (880, 963, 879), (1174, 1295, 1173), 1,
     'Native label list contains 10 and 20.'),
    ('level', 'Level (low/normal/high)', 'label', True, (889, 971, 888), (1187, 1307, 1186), 1,
     'Native label list: low, normal, high.'),
    ('venue', 'Venue', 'label', True, (894, 975, 893), (1194, 1313, 1193), 1, ''),
    ('ring', 'Ring', 'label', True, (903, 983, 902), (1207, 1325, 1206), 1, ''),
    ('referee', 'Referee', 'label', True, (908, 987, 907), (1214, 1331, 1213), 1, ''),
    ('announcer', 'Ring announcer', 'label', True, (913, 991, 912), (1221, 1337, 1220), 1, ''),
    ('commentator', 'Commentator', 'label', True, (918, 995, 917), (1228, 1343, 1227), 1, ''),
    ('column_a', 'Column A', 'int', False, (870, 955, None), (1160, 1283, None), 1, 'Unidentified 0/1 values.'),
    ('column_b', 'Column B', 'int', False, (935, 1011, None), (1253, 1367, None), 1, 'Unidentified 0/1 values.'),
    ('column_c', 'Column C', 'int', False, (884, 967, None), (1180, 1301, None), 1, 'Unidentified small values.'),
    ('column_d', 'Column D', 'int', False, (898, 979, None), (1200, 1319, None), 1, 'Unidentified 0/1 values.'),
    ('column_e', 'Column E', 'text', False, (922, 999, None), (1234, 1349, None), 2, 'Two unidentified values.'),
    ('column_f', 'Column F', 'text', False, (926, 1003, None), (1240, 1355, None), 2, 'Two unidentified values.'),
    ('column_g', 'Column G', 'text', False, (939, 1015, None), (1259, 1373, None), 6, 'Six unidentified values.'),
    ('column_h', 'Column H', 'text', False, (943, 1019, None), (1265, 1379, None), 6, 'Six unidentified values.'),
    ('column_i', 'Column I', 'int', False, (1023, None, None), (1385, None, None), 1,
     'Unidentified per-route table loaded once (no branch copy).'),
    ('column_j', 'Column J', 'int', False, (1027, None, None), (1391, None, None), 1,
     'Unidentified per-route table loaded once (no branch copy).'),
)


@dataclass(frozen=True)
class Field:
    key: str
    label: str
    kind: str                 # 'label' | 'int' | 'text'
    editable: bool
    normal: tuple             # one-based archive file per route
    branch: tuple | None      # branch ('分岐') schedule files, or None
    labels_file: int | None
    choices: tuple = ()       # ((stored value, label text), ...) for 'label'
    columns: int = 1          # values per week; 0 for show names
    note: str = ''


class Units:
    """Matched records with every byte between them preserved verbatim."""
    def __init__(self, data, pattern):
        self.data = bytes(data)
        self.spans = [m.span() for m in pattern.finditer(self.data)]

    def __len__(self):
        return len(self.spans)

    def __getitem__(self, index):
        start, end = self.spans[index]
        return self.data[start:end]

    def rebuild(self, changes):
        out, pos = bytearray(), 0
        for i, (start, end) in enumerate(self.spans):
            if i in changes:
                out += self.data[pos:start] + changes[i]
                pos = end
        out += self.data[pos:]
        extra = sorted(i for i in changes if i >= len(self.spans))
        if extra:
            if extra != list(range(len(self.spans), len(self.spans) + len(extra))):
                raise ValueError('Missing records can only be appended in order.')
            if out and not out.endswith(b'\r\n'):
                out += b'\r\n'
            for i in extra:
                out += changes[i] + b'\r\n'
        return bytes(out)


def _merge_cells(old, new, now):
    """Tab-separated cell rebase; None when the rows cannot be merged."""
    a, b, c = old.split(b'\t'), new.split(b'\t'), now.split(b'\t')
    if not len(a) == len(b) == len(c):
        return None
    out = []
    for x, y, z in zip(a, b, c):
        if x == y:
            out.append(z)
        elif z in (x, y):
            out.append(y)
        else:
            return None
    return b'\t'.join(out)


def merge_units(pattern, saved, mine, live, *, cells=False):
    """Apply record-level edits (saved -> mine) to the live project bytes.

    With cells=True, concurrent edits to different tab-separated cells of the
    same record are combined; the same cell edited differently still conflicts.
    """
    a, b, c = Units(saved, pattern), Units(mine, pattern), Units(live, pattern)
    if len(c) < len(a):
        raise ValueError('Records were removed in another editor. Reset and reopen the editor.')
    changes = {}
    for i in range(max(len(a), len(b))):
        old = a[i] if i < len(a) else None
        new = b[i] if i < len(b) else None
        if old == new:
            continue
        if new is None:
            raise ValueError('Records cannot be removed.')
        now = c[i] if i < len(c) else None
        if now not in (old, new):
            merged = _merge_cells(old, new, now) if cells and old is not None and now is not None else None
            if merged is None:
                raise ValueError('This entry changed in another editor. Reset and reopen the editor.')
            new = merged
        if now != new:
            changes[i] = new
    return c.rebuild(changes)


def merge_bytes(saved, mine, live):
    """Byte-level rebase for fixed binary records."""
    if not len(saved) == len(mine) == len(live):
        raise ValueError('The binary table changed size in another editor.')
    out = bytearray(live)
    for i, (old, new) in enumerate(zip(saved, mine)):
        if old == new:
            continue
        if live[i] not in (old, new):
            raise ValueError('This entry changed in another editor. Reset and reopen the editor.')
        out[i] = new
    return bytes(out)


def stage_archive(text, payloads, label):
    """Install decoded payloads as uncompressed replacements, keeping metadata."""
    from koctool.archive.archive_injection import prepare_replacement, build_archive
    from koctool.projects.project_replacements import ArchiveEdit
    if not payloads:
        return {}, {}
    changes = dict(text.replacements)
    for number, data in sorted(payloads.items()):
        item = prepare_replacement(text.document, number - 1, data, mode='Store uncompressed',
                                   path=label, game_format=text.game)
        previous = changes.get(number - 1)
        if previous is not None:
            item = replace(previous, data=item.data, uncomp_size=item.uncomp_size,
                           comp_flag=item.comp_flag, asset_data=item.asset_data, path=item.path)
        changes[number - 1] = item
    return ({text.iso_key: ArchiveEdit(text.document, changes, text.game, None, text.baseline)},
            {text.iso_key: build_archive(text.document, changes, text.game)})


def encode_text(value, limit, what):
    if not isinstance(value, str) or not value or any(c in value for c in '\r\n\t\0'):
        raise ValueError(f'Enter {what} on a single line.')
    try:
        raw = value.encode('cp932')
    except UnicodeEncodeError:
        raise ValueError(f'{what[0].upper()}{what[1:]} contains characters the game font cannot store.') from None
    if raw.decode('cp932') != value:
        raise ValueError(f'{what[0].upper()}{what[1:]} does not round-trip through Shift-JIS.')
    if len(raw) > limit:
        raise ValueError(f'{what[0].upper()}{what[1:]} is limited to {limit} Shift-JIS bytes.')
    return raw


def _labels(data, green):
    lines = data.split(b'\r\n')
    if lines and lines[-1] == b'':
        lines.pop()
    texts = [line.decode('cp932') for line in lines]
    if green:
        return ((0, '－'),) + tuple((i + 1, t) for i, t in enumerate(texts))
    return tuple(enumerate(texts))


class TrialRoad:
    @classmethod
    def open(cls, path, edits, files, *, progress=None):
        from koctool.iso.inventory_reader import IsoImage
        from koctool.model.edit_text import EditText
        if progress:
            progress('Reading Trial Road schedules…', 10)
        with IsoImage(path) as iso:
            if iso.serial not in PROFILES:
                raise ValueError('Trial Road exists on King of Colosseum Red and Green.')
            text = EditText.open(iso, edits, files)
        if progress:
            progress('Checking schedule tables…', 80)
        return cls(text)

    def __init__(self, text):
        self.text = text
        self.profile = text.profile
        if self.profile not in PROFILES:
            raise ValueError('Trial Road exists on King of Colosseum Red and Green.')
        green = self.profile == 'SLPM_652.06'
        count = ROUTE_COUNTS[self.profile]
        self.routes = tuple((i, ROUTE_NAMES[i]) for i in range(count))
        fields = []
        for key, label, kind, editable, red, grn, columns, note in _SPECS:
            normal, branch, labels = grn if green else red
            choices = _labels(text.read(labels), green) if labels else ()
            fields.append(Field(key, label, kind, editable, tuple(normal + r for r in range(count)),
                                tuple(branch + r for r in range(count)) if branch else None,
                                labels, choices, columns, note))
        self.fields = tuple(fields)
        self.by_key = {f.key: f for f in self.fields}
        self.saved = {}
        for f in self.fields:
            for number in f.normal + (f.branch or ()):
                data = text.read(number)
                self._validate(f, number, data)
                self.saved[number] = data
        self.files = dict(self.saved)
        self.history = []

    # ---- structure -------------------------------------------------------
    def _validate(self, field, number, data):
        if field.key == 'show':
            blocks = Units(data, BLOCK)
            if len(blocks) != WEEKS:
                raise ValueError(f'Trial Road show file {number} has {len(blocks)} weeks, not {WEEKS}.')
            for i in range(WEEKS):
                lines = blocks[i].split(b'\r\n')
                if len(lines) > SHOW_LINES or any(len(line) > SHOW_LINE_BYTES for line in lines):
                    raise ValueError(f'Trial Road show file {number}, week {i + 1} exceeds the native slots.')
                for line in lines:
                    line.decode('cp932')
            return
        records = Units(data, RECORD)
        if not 1 <= len(records) <= WEEKS:
            raise ValueError(f'Trial Road table file {number} has {len(records)} weeks.')
        pattern = NUMBER if field.columns == 1 else COLUMNS
        for i in range(len(records)):
            value = records[i]
            if not pattern.fullmatch(value) or (field.columns > 1 and value.count(b'\t') != field.columns - 1):
                raise ValueError(f'Trial Road table file {number}, week {i + 1} is not recognized.')

    def file(self, route, branch, key):
        f = self.by_key[key]
        if not 0 <= route < len(self.routes):
            raise ValueError('Choose a Trial Road route.')
        files = f.branch if branch else f.normal
        if files is None:
            raise ValueError(f'{f.label} has no branch schedule.')
        return files[route]

    @staticmethod
    def index(month, week):
        if type(month) is not int or type(week) is not int or not 1 <= month <= MONTHS or not 1 <= week <= WEEKS_PER_MONTH:
            raise ValueError('Choose month 1-12 and week 1-4.')
        return (month - 1) * WEEKS_PER_MONTH + week - 1

    # ---- values ------------------------------------------------------------
    def value(self, route, branch, key, month, week):
        """label/int: stored int (None if the week is absent); text: tuple of strings."""
        number, i = self.file(route, branch, key), self.index(month, week)
        f = self.by_key[key]
        if key == 'show':
            return self.show_name(route, branch, month, week)
        records = Units(self.files[number], RECORD)
        if i >= len(records):
            return None
        raw = records[i]
        if f.columns == 1:
            return int(raw)
        return tuple(part.decode('ascii').strip() for part in raw.split(b'\t'))

    def label_text(self, key, value):
        f = self.by_key[key]
        return dict(f.choices).get(value, f'{value:04X}' if isinstance(value, int) else '')

    def _install(self, number, data):
        if data == self.files[number]:
            return False
        self.history.append(dict(self.files))
        self.history = self.history[-50:]
        self.files = {**self.files, number: data}
        return True

    def set(self, route, branch, key, month, week, value):
        f = self.by_key[key]
        if key == 'show':
            return self.set_show_name(route, branch, month, week, value)
        if not f.editable:
            raise ValueError(f'{f.label} is not identified and stays read-only.')
        number, i = self.file(route, branch, key), self.index(month, week)
        allowed = {v for v, _ in f.choices}
        if type(value) is not int or value not in allowed:
            raise ValueError(f'Choose an existing {f.label.lower()} entry.')
        records = Units(self.files[number], RECORD)
        if i > len(records):
            raise ValueError('Fill the earlier missing weeks first.')
        return self._install(number, records.rebuild({i: str(value).encode('ascii')}))

    def show_name(self, route, branch, month, week):
        number, i = self.file(route, branch, 'show'), self.index(month, week)
        return tuple(line.decode('cp932') for line in Units(self.files[number], BLOCK)[i].split(b'\r\n'))

    def set_show_name(self, route, branch, month, week, lines):
        if isinstance(lines, str):
            lines = lines.split('\n')
        lines = tuple(lines)
        if not 1 <= len(lines) <= SHOW_LINES:
            raise ValueError(f'A week has one to {SHOW_LINES} show-name lines.')
        # encode_text rejects empty lines: an empty line would end the week.
        raw = b'\r\n'.join(encode_text(line, SHOW_LINE_BYTES, 'each show-name line') for line in lines)
        number, i = self.file(route, branch, 'show'), self.index(month, week)
        return self._install(number, Units(self.files[number], BLOCK).rebuild({i: raw}))

    # ---- session -----------------------------------------------------------
    @property
    def dirty(self):
        return self.files != self.saved

    def changed_files(self):
        return tuple(n for n in sorted(self.files) if self.files[n] != self.saved[n])

    def undo(self):
        if not self.history:
            return False
        self.files = self.history.pop()
        return True

    def reset(self):
        self.files = dict(self.saved)
        self.history.clear()

    def stage(self, current=None):
        """Return (archive_edits_delta, replaced_files_delta).

        current: a TrialRoad freshly opened from the live project. Edited weeks
        are rebased onto it and conflicting concurrent edits are rejected.
        """
        base = current or self
        if base.profile != self.profile:
            raise ValueError('The project changed game. Reopen Trial Road.')
        payloads = {}
        for number in self.changed_files():
            pattern = BLOCK if number in self.by_key['show'].normal + self.by_key['show'].branch else RECORD
            merged = merge_units(pattern, self.saved[number], self.files[number], base.files[number])
            field = next(f for f in self.fields if number in f.normal + (f.branch or ()))
            self._validate(field, number, merged)
            if merged != base.text.read(number):
                payloads[number] = merged
        return stage_archive(base.text, payloads, 'Trial Road')
