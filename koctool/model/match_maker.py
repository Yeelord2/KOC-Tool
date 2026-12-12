"""KOC II Match Maker scenario data, edited at the field level.

Scenario p = 1..7 is the campaign byte at [gp-0x56D0]. Its archive files are
loaded through 0x1B2ED8 with zero-based IDs base + p (one-based = +1):

  file2010        8-byte pool entries (all scenarios), initializer 0x1D1420
  file(2798+p)    group quotas, 0x1D113C; byte quotas per show
  file(2806+p)    show definitions, parser 0x1CEC88 (0x228-byte records)
  file(2830+p)    titles: name, three starting-champion columns, five flags;
                  champion text is matched with strstr over pool names (0x1D2A80)
  file(2886+p)    advice index: per category the advice items each show offers (loaded with the briefing and
                  advice files, 0x1D5140-0x1D5180; exposed read-only)
  file(2894+p)    attendance rows, parser 0x1D3440: u16 and byte per row,
                  groups of eight rows

Only fields whose native parsing has been traced are editable. Everything
else is exposed read-only and is preserved byte for byte.
"""
from dataclasses import dataclass
import re
import struct

from koctool.model.trial_road import Units, merge_units, merge_bytes, stage_archive, encode_text

PROFILE = 'SLPM_656.02'
SCENARIOS = ((1, 'New Japan'), (2, 'NOAH'), (3, 'All Japan'), (4, 'ZERO-ONE'), (5, 'WJ'), (6, 'Pancrase'), (7, 'Scenario 7'))
POOL = 2010
BASES = {'quotas': 2798, 'shows': 2806, 'titles': 2830, 'boss': 2886, 'attendance': 2894}
SECTIONS = (('pool', 'Scenario pool (file2010)'), ('quotas', 'Group quotas'), ('shows', 'Shows'),
            ('titles', 'Titles and starting champions'), ('attendance', 'Attendance'), ('boss', 'Advice index'))
LINE = re.compile(rb'[^\r\n]+')
VENUE_COMPARE = (0x1CEDB4, 0x1CEF3C)  # strcmp chain that maps venue text to +0x225
NAME_BYTES = 127                       # +0x000 and +0x080 are 128-byte slots
VENUE_BYTES = 31                       # +0x100: the parser copies the rules text to +0x120 right after (0x1CEC88)
CHAMPION_BYTES = 31
META = ((0, '0 (runtime 2)'), (1, '1 (runtime 3)'), (2, '2 (runtime 1)'))


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    kind: str                 # 'label' | 'int' | 'text' | 'bool'
    editable: bool
    choices: tuple = ()       # ((value, text), ...) for 'label'
    minimum: int | None = None
    maximum: int | None = None
    note: str = ''


def _cstring(raw):
    return raw.split(b'\0', 1)[0].decode('cp932', errors='replace')


class MatchMaker:
    @classmethod
    def open(cls, path, edits, files, *, progress=None):
        from pathlib import Path
        from koctool.iso.inventory_reader import IsoImage
        from koctool.model.edit_text import EditText
        from koctool.projects.file_replacement import FileReplacement
        if progress:
            progress('Reading Match Maker scenarios…', 10)
        with IsoImage(path) as iso:
            if iso.serial != PROFILE:
                raise ValueError('Match Maker exists only in King of Colosseum II.')
            entry = next(e for e in iso.entries if e.name == iso.serial)
            value = files.get(entry.path)
            executable = (value.data if isinstance(value, FileReplacement) else
                          Path(value).read_bytes() if value else bytes(iso.read_entry(entry)))
            text = EditText.open(iso, edits, files)
        if progress:
            progress('Checking Match Maker tables…', 80)
        return cls(text, executable)

    def __init__(self, text, executable=b''):
        if text.profile != PROFILE:
            raise ValueError('Match Maker exists only in King of Colosseum II.')
        self.text = text
        self.profile = text.profile
        self.scenarios = SCENARIOS
        self.sections = SECTIONS
        self.venues = self._venue_names(executable)
        self.separators = self._separators(executable)
        numbers = [POOL] + [base + p for base in BASES.values() for p, _ in SCENARIOS]
        self.saved = {n: text.read(n) for n in numbers}
        self.files = dict(self.saved)
        self.history = []
        for p, _ in SCENARIOS:
            for section, _ in SECTIONS:
                self.rows(section, p)  # Validate every table before editing.

    # ---- native lookups ---------------------------------------------------
    @staticmethod
    def _venue_names(exe):
        if not exe:
            return ()
        from koctool.model.edit_text_catalogue import executable_offset
        names, high = [], {}
        try:
            for address in range(*VENUE_COMPARE, 4):
                word = struct.unpack_from('<I', exe, executable_offset(exe, address, 4))[0]
                op, rs, rt, imm = word >> 26, word >> 21 & 31, word >> 16 & 31, word & 0xFFFF
                if op == 15:
                    high[rt] = imm << 16
                elif op == 9 and rt == 5 and rs in high:  # addiu a1, <lui reg>, lo
                    target = (high[rs] + (imm - 0x10000 if imm & 0x8000 else imm)) & 0xFFFFFFFF
                    p = executable_offset(exe, target, 1)
                    name = exe[p:exe.index(b'\0', p)].decode('cp932')
                    if name not in names:
                        names.append(name)
        except (ValueError, UnicodeDecodeError, struct.error):
            return ()
        return tuple(names)

    def _pool(self, p, data=None):
        data = self.files[POOL] if data is None else data
        count, total = struct.unpack_from('<2I', data)
        start = 16 + count * 8
        if not 1 <= p <= count or start + total * 8 != len(data):
            raise ValueError('The Match Maker pool table (file2010) is not recognized.')
        identity, size, first = struct.unpack_from('<HHI', data, 16 + (p - 1) * 8)
        if identity != p - 1 or first + size > total:
            raise ValueError('The Match Maker pool range is not recognized.')
        return [start + (first + j) * 8 for j in range(size)]

    @staticmethod
    def _separators(exe):
        """Name separators used by 0x116940 for styles 0..3 (style 1 has none)."""
        result = ['　', '', '・', '＝']
        if exe:
            from koctool.model.edit_text_catalogue import executable_offset
            try:
                for style, address in ((0, 0x3E4B48), (2, 0x3E4B50), (3, 0x3E4B58)):
                    p = executable_offset(exe, address, 1)
                    result[style] = exe[p:exe.index(b'\0', p)].decode('cp932')
            except (ValueError, UnicodeDecodeError):
                pass
        return tuple(result)

    def _names(self):
        """{wrestler ID: name forms} from file2019, formatted like EE 0x116940.

        Parsed once per model: this module never edits file2019, and re-reading it
        for every pool cell cost about a second per table.
        """
        cached = getattr(self, '_names_cache', None)
        if cached is None:
            cached = self._names_cache = self._parse_names()
        return cached

    def _parse_names(self):
        data = self.text.read(2019)
        count, total = struct.unpack_from('<2I', data)
        result = {}
        for i in range(count):
            record = struct.unpack_from('<H', data, 16 + i * 64 + 2)[0]
            if record >= total:
                continue
            q = 16 + count * 64 + record * 0x8ED
            first, last, style = _cstring(data[q + 4:q + 19]), _cstring(data[q + 19:q + 40]), data[q + 0x7A]
            parts = [last, first] if style & 4 else [first, last]
            native = self.separators[style & 3].join(x for x in parts if x)
            # The runtime order/separator bytes are assumed to follow +0x7A;
            # alternative orders are accepted so validation never under-reports.
            forms = {native, *(sep.join(x for x in order if x) for sep in self.separators
                               for order in ((first, last), (last, first)))}
            result[i] = (native, tuple(sorted(forms)))
        return result

    def champion_matches(self, p, value):
        """Pool members whose name contains value (native strstr at 0x1D2A80)."""
        names = self._names()
        found = []
        for offset in self._pool(p):
            identity = struct.unpack_from('<H', self.files[POOL], offset)[0]
            _, forms = names.get(identity, ('', ()))
            if any(value in form for form in forms):
                found.append(identity)
        return tuple(found)

    # ---- table parsing ------------------------------------------------------
    def _file(self, section, p):
        if type(p) is not int or p not in dict(SCENARIOS):
            raise ValueError('Choose Match Maker scenario 1-7.')
        return POOL if section == 'pool' else BASES[section] + p

    def _lines(self, section, p):
        return Units(self.files[self._file(section, p)], LINE)

    def _show_records(self, units):
        records, i = [], 0
        while i < len(units):
            if i + 10 > len(units):
                raise ValueError('A Match Maker show definition is incomplete.')
            j = start = i + 9
            if units[j].startswith(b'"'):
                while not (units[j].endswith(b'"') and (j > start or len(units[j]) > 1)):
                    j += 1
                    if j >= len(units):
                        raise ValueError('A Match Maker show rule text is not closed.')
            records.append((tuple(range(i, i + 9)), (start, j)))
            for k in (3, 5, 6, 7):
                if not re.fullmatch(rb'\d+', units[i + k]):
                    raise ValueError('A Match Maker show definition is not recognized.')
            i = j + 1
        return records

    def columns(self, section, p):
        self._file(section, p)
        if section == 'pool':
            return (Column('wrestler', 'Wrestler ID', 'int', False), Column('name', 'Name', 'text', False),
                    Column('parent', 'Parent order code', 'int', False, note='Edited in the Promotion Editor.'),
                    Column('subgroup', 'Subgroup order code', 'int', False, note='Edited in the Promotion Editor.'),
                    Column('meta', 'Entry +4', 'label', True, META, note='Initializer maps 0/1/2 to 2/3/1.'),
                    Column('value', 'Entry +5', 'int', True, (), 0, 100, 'Copied into two runtime arrays.'),
                    Column('mask', 'Show eligibility mask', 'int', True, (), 0, 255, 'Bit 0 = show 1.'),
                    Column('trailing', 'Entry +7', 'int', False))
        if section == 'quotas':
            units = self._lines(section, p)
            width = max((units[i].count(b'\t') for i in range(len(units))), default=0)
            return (Column('group', 'Group', 'text', False, note='Renamed through the Promotion Editor.'),
                    *(Column(f'show{n}', f'Show {n} quota', 'int', True, (), 0, 255) for n in range(1, width + 1)))
        if section == 'shows':
            return (Column('name', 'Show name', 'text', True, maximum=NAME_BYTES),
                    Column('objective', 'Objective', 'text', True, maximum=NAME_BYTES),
                    Column('venue', 'Venue', 'text', True, tuple((v, v) for v in self.venues), maximum=VENUE_BYTES,
                           note='Choices select their native arena; any other name is shown as written '
                                'and uses the generic venue (ID 11). Text from "(" is not displayed.'),
                    Column('capacity', 'Capacity', 'int', True, (), 0, 65535, 'Native u16 at +0x220.'),
                    Column('fan', 'Fan type', 'text', False, note='Not read by the show parser.'),
                    Column('matches', 'Matches', 'int', True, (), 1, 10, 'Native byte at +0x224.'),
                    Column('column7', 'Column 7', 'int', False, note='Native u16 at +0x222; unidentified.'),
                    Column('column8', 'Column 8', 'int', False, note='Native byte at +0x226; unidentified.'),
                    Column('column9', 'Column 9', 'text', False, note='Participant text.'),
                    Column('rules', 'Rules text', 'text', False))
        if section == 'titles':
            champions = tuple(Column(f'set{s}_{side}', f'Champions {s} ({"first" if side == "a" else "partner"})',
                                     'text', True, maximum=CHAMPION_BYTES,
                                     note='Must match a wrestler in this scenario pool.')
                              for s in (1, 2, 3) for side in 'ab')
            flags = tuple(Column(f'flag{n}', f'Flag {n}', 'bool', True, note='Title/show eligibility flag.') for n in range(1, 6))
            return (Column('name', 'Title', 'text', False), *champions, *flags)
        if section == 'attendance':
            return (Column('group', 'Group', 'int', False, note='Rows are parsed in groups of eight.'),
                    Column('attendance', 'Attendance', 'int', True, (), 0, 65535, 'Native u16.'),
                    Column('percent', 'Percent', 'int', True, (), 0, 255, 'Native byte.'))
        if section == 'boss':
            return (Column('line', 'Line', 'text', False),)
        raise ValueError('Unknown Match Maker section.')

    def rows(self, section, p):
        number = self._file(section, p)
        if section == 'pool':
            return len(self._pool(p))
        units = self._lines(section, p)
        if section == 'shows':
            return len(self._show_records(units))
        if section == 'titles':
            if len(units) % 9:
                raise ValueError(f'Match Maker title file {number} is not recognized.')
            return len(units) // 9
        if section == 'attendance':
            for i in range(len(units)):
                if not re.fullmatch(rb'\d+\t\d+', units[i]):
                    raise ValueError(f'Match Maker attendance file {number} is not recognized.')
        if section == 'quotas':
            for i in range(len(units)):
                if not re.fullmatch(rb'[^\t]+(?:\t\d*)*', units[i]):
                    raise ValueError(f'Match Maker quota file {number} is not recognized.')
        return len(units)

    def _cell(self, section, p, row, key):
        """(unit index, column index or None) for a text-backed cell."""
        units = self._lines(section, p)
        if not 0 <= row < self.rows(section, p):
            raise ValueError('Choose an existing row.')
        if section == 'quotas':
            return row, 0 if key == 'group' else int(key[4:])
        if section == 'shows':
            fields, rules = self._show_records(units)[row]
            names = ('name', 'objective', 'venue', 'capacity', 'fan', 'matches', 'column7', 'column8', 'column9')
            return (fields[names.index(key)], None) if key in names else (rules, None)
        if section == 'titles':
            if key == 'name':
                return row * 9, 0
            if key.startswith('set'):
                return row * 9 + int(key[3]), 0 if key[5] == 'a' else 1
            return row * 9 + 3 + int(key[4:]), 0
        if section == 'attendance':
            return row, {'attendance': 0, 'percent': 1}[key]
        return row, None

    # ---- values -----------------------------------------------------------
    def value(self, section, p, row, key):
        columns = {c.key: c for c in self.columns(section, p)}
        if key not in columns:
            raise ValueError('Unknown Match Maker column.')
        if section == 'pool':
            offsets = self._pool(p)
            if not 0 <= row < len(offsets):
                raise ValueError('Choose an existing pool entry.')
            entry = self.files[POOL][offsets[row]:offsets[row] + 8]
            identity = struct.unpack_from('<H', entry)[0]
            if key == 'name':
                return self._names().get(identity, ('', ()))[0]
            return {'wrestler': identity, 'parent': entry[2], 'subgroup': entry[3], 'meta': entry[4],
                    'value': entry[5], 'mask': entry[6], 'trailing': entry[7]}[key]
        if section == 'attendance' and key == 'group':
            return row // 8 + 1
        unit, column = self._cell(section, p, row, key)
        units = self._lines(section, p)
        if section == 'shows' and key == 'rules':
            start, end = unit
            return '\n'.join(units[i].decode('cp932') for i in range(start, end + 1))
        raw = units[unit] if column is None else (units[unit].split(b'\t') + [b''])[column]
        kind = columns[key].kind
        if kind == 'int':
            return int(raw) if raw else None
        if kind == 'bool':
            return raw == '○'.encode('cp932')
        return raw.decode('cp932')

    def _install(self, number, data):
        if data == self.files[number]:
            return False
        self.history.append(dict(self.files))
        self.history = self.history[-50:]
        self.files = {**self.files, number: data}
        return True

    def set(self, section, p, row, key, value):
        column = {c.key: c for c in self.columns(section, p)}.get(key)
        if column is None or not column.editable:
            raise ValueError('This Match Maker field is read-only.')
        number = self._file(section, p)
        if column.kind == 'int':
            # The stored value is always accepted (e.g. the free show's 0 matches).
            if type(value) is not int or not (column.minimum <= value <= column.maximum
                                              or value == self.value(section, p, row, key)):
                raise ValueError(f'{column.label} must be {column.minimum}-{column.maximum}.')
        if section == 'pool':
            if key == 'meta' and value not in dict(META):
                raise ValueError('Entry +4 must be 0, 1 or 2.')
            offsets = self._pool(p)
            if not 0 <= row < len(offsets):
                raise ValueError('Choose an existing pool entry.')
            data = bytearray(self.files[POOL])
            data[offsets[row] + {'meta': 4, 'value': 5, 'mask': 6}[key]] = value
            return self._install(POOL, bytes(data))
        unit, index = self._cell(section, p, row, key)
        units = self._lines(section, p)
        original = units[unit]
        if column.kind == 'int':
            raw = str(value).encode('ascii')
        elif column.kind == 'bool':
            if type(value) is not bool:
                raise ValueError('Choose on or off.')
            raw = ('○' if value else '×').encode('cp932')
        elif column.kind == 'label':
            if value not in dict(column.choices):
                raise ValueError(f'Choose an existing {column.label.lower()} entry.')
            raw = str(value).encode('ascii')
        else:
            raw = encode_text(value, column.maximum, column.label.lower())
            if '"' in value:
                raise ValueError('Quotation marks delimit Match Maker text; remove them.')
            if section == 'titles':
                parts = original.split(b'\t')
                if not parts[index]:
                    raise ValueError('This title has no partner column.')
                # Retail Pancrase champions are absent from its retained pool; the
                # native lookup then yields no champion. Keep such values as-is.
                if value != self.value(section, p, row, key) and not self.champion_matches(p, value):
                    raise ValueError(f'No wrestler in this scenario pool matches “{value}”.')
        if index is None:
            line = raw
        else:
            parts = original.split(b'\t')
            if index >= len(parts):
                raise ValueError('This row has no such column.')
            parts[index] = raw
            line = b'\t'.join(parts)
        return self._install(number, units.rebuild({unit: line}))

    # ---- session ------------------------------------------------------------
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
        """Return (archive_edits_delta, replaced_files_delta), rebased on current."""
        base = current or self
        payloads = {}
        for number in self.changed_files():
            if number == POOL:
                merged = merge_bytes(self.saved[number], self.files[number], base.files[number])
            else:
                merged = merge_units(LINE, self.saved[number], self.files[number], base.files[number], cells=True)
            if merged != base.text.read(number):
                payloads[number] = merged
        if payloads:
            check = MatchMaker.__new__(MatchMaker)
            check.__dict__.update(base.__dict__)
            check.files = {**base.files, **payloads}
            for p, _ in SCENARIOS:
                for section, _ in SECTIONS:
                    check.rows(section, p)
        return stage_archive(base.text, payloads, 'Match Maker')
