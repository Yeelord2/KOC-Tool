"""KOC II's Secret Shop (Survival Road's souls shop): KC2FIRE.000 entry 2396 (0-based; EditText.read(2397)), read by
EE 0x1BF340 when the shop opens.

Shift-JIS text, CR LF lines, 9 tab-separated cells a row, 228 rows:
    flag id · name · category · price · description · course · courses · difficulty · picture
  flag id     the row's unlock flag (60-279; -1 for the course / difficulty rows the code finds by name). Leaving
              the shop sets flag[id] = bought, with the derived wrestler / colour flags, ring options and linked rows
              hard-coded at 0x1CA974-0x1CB030 (the same pairs in 0x100C80): it stays as it is.
  name        drawn; a 64-byte slot (63 bytes). Five rows are found BY NAME by the code (NAME_KEYS: the two courses,
              SUPER HARD, MASTER, Edit P+50): their names must stay the executable's key strings.
  category    prefix-matched against 2397's names (隠しレスラー / レスラーサンプル / 格闘家サンプル / Ｅｔｃ．); empty:
              never offered.
  price       souls (10-500 on the disc; half with the King of Kings title); empty: never offered.
  description drawn; a 64-byte slot.
  course      matched against 2400 (新日本 … Sスターズ; 16-byte slots): with it the row goes on sale once that course
              is cleared at the row's difficulty or harder.
  courses     without a course: how many courses must be cleared.
  difficulty  matched against the executable's イージー / ノーマル / ハード / Sハード / マスター (0x3AE3F0).
  picture     the preview picture (entry 2475 + n; -1 none; some rows overridden by code at 0x1BF9A8).
What has been bought, and what is on sale now, is the player's SAVE (Survival data +0x55AC + row: 0 hidden, 1 for
sale, 2 bought), not the disc. Reading and writing a row back unchanged gives the disc's bytes.
"""
from dataclasses import dataclass, replace

ENTRY = 2396
CATEGORIES = 2397
COURSES = 2400
DIFFICULTIES = ('イージー', 'ノーマル', 'ハード', 'Sハード', 'マスター')         # 0x3AE3F0, in that order
NAME_KEYS = {'格闘家コース': 0x3AE460, 'Ｓスターズコース': 0x3AE470, 'ＳＵＰＥＲ ＨＡＲＤ': 0x3AE4A8,
             'ＭＡＳＴＥＲ': 0x3AE4C0, 'エディットＰ＋５０': 0x3AE5F0}
SLOT = 64                       # name / description / category: 63 bytes + NUL
SHORT = 16                      # course / difficulty
# Rows bought with another (state copied at shop exit, 0x1CA974-0x1CAB50): parent -> linked
LINKED = {60: (61,), 68: (69,), 82: (83, 84, 85, 86, 87, 88, 89), 90: (91,), 92: (93,), 95: (96,), 188: (189,)}
# A shop flag -> the wrestler / colour flags set with it (0x1CACA4-0x1CB030)
DERIVED = ((60, 6), (64, 7), (65, 8), (66, 9), (67, 10), (68, 11), (70, 12), (71, 13), (72, 14), (77, 15),
           (78, 16), (79, 17), (82, 18), (90, 19), (95, 20), (97, 21), (102, 22), (99, 45), (100, 46),
           (62, 26), (62, 27), (63, 28), (63, 29), (73, 30), (73, 31), (74, 32), (75, 33), (75, 34),
           (76, 35), (76, 36), (80, 37), (81, 38), (92, 39), (94, 40), (94, 41), (98, 42), (98, 43), (101, 44))
# Ring rows -> the Ring option value they switch on (0x101498(0xE, n))
RING_OF = {265: 9, 266: 10, 268: 17, 269: 18, 270: 19, 271: 20, 272: 21, 273: 22, 274: 23, 275: 24,
           276: 25, 277: 26, 279: 15}
EDITABLE = ('category', 'price', 'description', 'course', 'courses', 'difficulty', 'picture')


@dataclass(frozen=True)
class ShopRow:
    line: int               # its line in the file
    flag: int
    name: str
    category: str
    price: str              # kept as text: empty = not for sale
    description: str
    course: str
    courses: str
    difficulty: str
    picture: str

    @property
    def offered(self):
        """Whether the shop can ever put it on sale (a category, a price and a requirement)."""
        return bool(self.category and self.price.strip() and (self.course or self.courses.strip()))

    @property
    def keyed(self):
        """Found by name by the code: its name stays the executable's key."""
        return self.name in NAME_KEYS

    def cells(self):
        return (str(self.flag), self.name, self.category, self.price, self.description, self.course,
                self.courses, self.difficulty, self.picture)

    def requirement(self):
        """What puts it on sale, in the game's words (a course and its difficulty, or a number of courses)."""
        if self.course:
            return f'{self.course} · {self.difficulty}' if self.difficulty else self.course
        if self.courses.strip():
            return f'{self.courses.strip()} · {self.difficulty}' if self.difficulty else self.courses.strip()
        return ''


def read(data):
    """([ShopRow], the text after the last CR LF) of the entry's bytes."""
    text = bytes(data).decode('cp932')
    lines = text.split('\r\n')
    rows = []
    for n, line in enumerate(lines[:-1]):
        cells = line.split('\t')
        if len(cells) != 9:
            raise ValueError(f'Secret Shop line {n + 1}: {len(cells)} cells, 9 expected.')
        rows.append(ShopRow(n, int(cells[0]), *cells[1:]))
    return rows, lines[-1]


def write(rows, tail=''):
    return ('\r\n'.join('\t'.join(r.cells()) for r in rows) + '\r\n' + tail).encode('cp932')


def edited(row, **values):
    """``row`` with ``values`` (EDITABLE fields only; a key-named row's name, and every flag id, stay)."""
    unknown = set(values) - set(EDITABLE)
    if unknown:
        raise ValueError(f'{", ".join(sorted(unknown))} cannot be changed.')
    return replace(row, **values)


def validate(row, categories, courses):
    """Problems with an edited row (empty when it is fine)."""
    out = []
    for field, value, size in (('name', row.name, SLOT), ('description', row.description, SLOT),
                               ('category', row.category, SLOT), ('course', row.course, SHORT),
                               ('difficulty', row.difficulty, SHORT)):
        try:
            if len(value.encode('cp932')) >= size:
                out.append(f'The {field} is {len(value.encode("cp932"))} bytes; {size - 1} fit.')
        except UnicodeEncodeError:
            out.append(f'The {field} has a character the game cannot store.')
        if '\t' in value or '\r' in value or '\n' in value:
            out.append(f'The {field} may not hold a tab or a line break.')
    if row.category and not any(c.startswith(row.category) or row.category.startswith(c) for c in categories):
        out.append('The category is none of the shop\'s categories.')
    if row.course and row.course not in courses:
        out.append('The course is none of the Survival Road courses.')
    if row.difficulty and row.difficulty not in DIFFICULTIES:
        out.append('The difficulty is none of the game\'s.')
    if row.price.strip() and (not row.price.strip().isdigit() or not 0 < int(row.price) <= 9999):
        out.append('The price must be 1-9,999 souls.')
    for field, value in (('courses', row.courses), ('picture', row.picture)):
        text = value.strip()
        if text and not (text.isdigit() or text == '-1'):
            out.append(f'The {field} must be a number.')
    return out


def categories(data):
    return [line.split('\t')[0] for line in bytes(data).decode('cp932').split('\r\n') if line.strip()]


def courses(data):
    return [line for line in bytes(data).decode('cp932').split('\r\n') if line.strip()]


def unlocks(flag):
    """The unlock flags a bought row sets: its own, the derived ones, and its linked rows' (and theirs)."""
    found = [flag, *(d for f, d in DERIVED if f == flag)]
    for linked in LINKED.get(flag, ()):
        found += [linked, *(d for f, d in DERIVED if f == linked)]
    return found
