"""What a text file's rows ARE, beyond their text (the user, 2026-10-23: "Some of the koctext files contain more than
just text. This is why I want a full breakdown of each file. Secret Shop for example is just more than text. This
should be reflected when editing that text file").

A ``TextFormat`` reads one kind of file as Game Text lists its rows (GameTextCatalogue.records: a script line per row,
a quoted record as one row) and says, for the Text page:
  summary(rows)               the file's breakdown: its records and their fields (the file's hover, the breakdown)
  describe(rows, i)           what row i is ("Item 60 · 藤波 辰爾", "Venue", "Comment"): its Row frame's title
  fields(rows, i)             its fields when the row holds several (the Fields frame), else ()
  compose(rows, i, values)    the row's text with {field key: value} put in (a field edited)
  problem(rows, i, text)      why ``text`` cannot be row i ('' when it can): every edit is checked by it
Fields whose use by the game is traced are editable (as the page that owns the file allows them); the others are
shown, fixed, with why on their hover. Every row a format does not recognise is left to the plain script rules.

``format_for(catalogue, number)`` gives the file's format, or None (its rows are text only).
"""
from dataclasses import dataclass

# kinds of field: text (typed; Full / Half as the page's width), number (digits, -1 where the file has it), flag
# (○ / ×), choice (one of ``choices``), fixed (shown, not editable: the game's code depends on it, or its use is not
# traced)
KINDS = ('text', 'number', 'flag', 'choice', 'fixed')


@dataclass(frozen=True)
class Field:
    key: str
    label: str                  # the owning page's word for it (English UI chrome, as a column title)
    value: str                  # as stored
    kind: str = 'text'
    tip: str = ''               # what it means and its rule, on hover
    choices: tuple = ()         # a choice's values ('' among them: none allowed)
    room: int | None = None     # a text's Shift-JIS bytes
    blank: bool = True          # whether it may be empty

    @property
    def editable(self):
        return self.kind != 'fixed'


@dataclass(frozen=True)
class Column:
    """A tab-separated field: ``Field`` without its value."""
    key: str
    label: str
    kind: str = 'text'
    tip: str = ''
    room: int | None = None
    blank: bool = True
    choices: tuple = ()


def byte_size(text):
    try:
        return len(text.encode('cp932'))
    except UnicodeEncodeError:
        return None


def check_field(field, value):
    """Why ``value`` cannot be ``field``'s ('' when it can)."""
    if field.kind == 'fixed':
        return '' if value == field.value else f'{field.label} stays as it is: {field.tip or "the game depends on it"}.'
    if value == field.value:
        return ''                               # (as the file has it: always fine)
    if any(c in value for c in '\t\r\n'):
        return f'{field.label} may not hold a tab or a line break.'
    if not value and not field.blank:
        return f'{field.label} may not be empty.'
    if field.kind == 'number' and value.strip() and not (value.strip().lstrip('-').isdigit()):
        return f'{field.label} must be a number.'
    if field.kind == 'flag' and value not in ('○', '×'):
        return f'{field.label} is ○ or ×.'
    if field.kind == 'choice' and field.choices and value not in field.choices:
        return f'{field.label} must be one of the game\'s: {", ".join(c or "(none)" for c in field.choices[:8])}.'
    size = byte_size(value)
    if size is None:
        return f'{field.label} has a character the game cannot store.'
    if field.room is not None and size > field.room:
        return f'{field.label} holds {field.room} Shift-JIS bytes; it needs {size}.'
    return ''


class TextFormat:
    """A kind of text file (subclass per kind). ``catalogue`` reads the other files and the executable it needs."""
    title = ''

    def __init__(self, catalogue, number):
        self.catalogue, self.number = catalogue, number

    def summary(self, rows):
        return self.title

    def handles(self, rows, index):
        """Whether row ``index`` is one of this format's (the others keep the plain script rules)."""
        return True

    def describe(self, rows, index):
        return ''

    def tip(self, rows, index):
        """What row ``index`` is and its rule, for a row of one value (its Row frame title's hover)."""
        return ''

    def fixed(self, rows, index):
        """Why row ``index`` (of one value) stays as it is ('' when it may be edited): its Row frame is read-only."""
        return ''

    def choices(self, rows, index):
        """The values row ``index`` (of one value) may be, when it is one of a few (a faction among its route's): it
        is then chosen, in the Fields frame, rather than typed. () for a typed row."""
        return ()

    def fields(self, rows, index):
        return ()

    def compose(self, rows, index, values):
        return rows[index]

    def problem(self, rows, index, text):
        return ''


class TabbedFormat(TextFormat):
    """Rows of tab-separated fields (``columns``); a row of another field count is left to the script rules."""
    columns = ()
    record = 'Row'              # what a row is called ("Item", "Rule")

    def cells(self, rows, index):
        cells = rows[index].split('\t')
        return cells if len(cells) == len(self.columns) else None

    def handles(self, rows, index):
        return self.cells(rows, index) is not None

    def summary(self, rows):
        fields = ' · '.join(c.label for c in self.columns)
        return f'{self.title}: {sum(1 for i in range(len(rows)) if self.cells(rows, i))} {self.record.lower()}s of ' \
               f'{len(self.columns)} tab-separated fields — {fields}'

    def describe(self, rows, index):
        cells = self.cells(rows, index)
        return self.record if cells is None else self.name(cells)

    def name(self, cells):
        return self.record

    def column(self, rows, index, column, value):
        """``column`` for this row (a subclass fixes a field for some rows, or gives its choices)."""
        return column

    def fields(self, rows, index):
        cells = self.cells(rows, index)
        if cells is None:
            return ()
        out = []
        for column, value in zip(self.columns, cells):
            column = self.column(rows, index, column, value)
            out.append(Field(column.key, column.label, value, column.kind, column.tip, column.choices, column.room,
                             column.blank))
        return tuple(out)

    def compose(self, rows, index, values):
        cells = self.cells(rows, index)
        if cells is None:
            return rows[index]
        return '\t'.join(values.get(c.key, value) for c, value in zip(self.columns, cells))

    def problem(self, rows, index, text):
        if self.cells(rows, index) is None:
            return ''
        cells = text.split('\t')
        if len(cells) != len(self.columns):
            return f'Keep the {len(self.columns)} fields of a {self.record.lower()} ({len(cells)} now).'
        for field, value in zip(self.fields(rows, index), cells):
            message = check_field(field, value)
            if message:
                return message
        return self.check_row(rows, index, cells)

    def check_row(self, rows, index, cells):
        return ''


# ------------------------------------------------------------------ KOC II's Secret Shop (model.secret_shop)
class SecretShop(TabbedFormat):
    """file2397: the souls shop's 228 rows (model.secret_shop; edited on Unlockables › Secret Shop too)."""
    title = 'Secret Shop items'
    record = 'Item'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        from koctool.model import secret_shop as shop
        self.shop = shop
        read = catalogue.source.read
        self.categories = tuple(shop.categories(read(shop.CATEGORIES + 1)))
        self.courses = tuple(shop.courses(read(shop.COURSES + 1)))
        T = 'Souls it costs (half with the King of Kings title); empty: never on sale'
        self.columns = (
            Column('flag', 'ID', 'fixed', 'The row\'s unlock flag (the Unlocks tab\'s ID): the shop sets it when '
                   'bought, with the flags and rows the code links to it'),
            Column('name', 'Name', 'text', 'Its name in the shop (63 bytes)', shop.SLOT - 1, blank=False),
            Column('category', 'Category', 'choice', 'The shop\'s list it is in (file2398); none: never on sale'),
            Column('price', 'Price', 'number', T),
            Column('description', 'Description', 'text', 'What the shop says about it (63 bytes)', shop.SLOT - 1),
            Column('course', 'Course', 'choice', 'The Survival Road course whose clearing puts it on sale (file2401)'),
            Column('courses', 'Courses cleared', 'number', 'Without a course: how many courses must be cleared'),
            Column('difficulty', 'Difficulty', 'choice', 'At this difficulty or harder'),
            Column('picture', 'Picture', 'number', 'Its preview picture (entry 2475 + this; -1: none)'))

    def name(self, cells):
        return f'Item {cells[0]} · {cells[1]}'

    def column(self, rows, index, column, value):
        from dataclasses import replace
        if column.key == 'name' and value in self.shop.NAME_KEYS:
            return replace(column, kind='fixed', tip='The game\'s code finds this row by its name: it stays the '
                                                     'executable\'s key string')
        if column.key == 'category':
            # (matched by their start: the file's own values are the game's too)
            seen = tuple(dict.fromkeys(r.split('\t')[2] for r in rows if r.count('\t') == 8))
            return replace(column, choices=tuple(dict.fromkeys(('', *self.categories, *seen))))
        if column.key == 'course':
            return replace(column, choices=('', *self.courses))
        if column.key == 'difficulty':
            return replace(column, choices=('', *self.shop.DIFFICULTIES))
        return column

    def check_row(self, rows, index, cells):
        row = self.shop.ShopRow(index, int(cells[0]), *cells[1:])
        problems = self.shop.validate(row, self.categories, self.courses)
        return problems[0] if problems else ''


class ShopCategories(TabbedFormat):
    """file2398: the shop's four lists (their names are matched by the items' Category)."""
    title = 'Secret Shop categories'
    record = 'Category'
    columns = (Column('name', 'Name', 'fixed', 'The items\' Category names it (matched by its start): renaming it '
                      'takes its items out of the shop'),
               Column('description', 'Description', 'text', 'What the shop says about the list (63 bytes)', 63))

    def name(self, cells):
        return f'Category · {cells[0]}'


class ShopCourses(TextFormat):
    """file2401: the Survival Road courses an item's Course names (16-byte slots)."""
    title = 'Secret Shop courses'

    def summary(self, rows):
        return f'{self.title}: {len([r for r in rows if r.strip()])} course names (15 bytes each), matched by the ' \
               'items\' Course'

    def describe(self, rows, index):
        return 'Course'

    def problem(self, rows, index, text):
        if text != rows[index]:
            return 'A course\'s name is matched by the shop\'s items: it stays as it is (change it with its items on ' \
                   'Unlockables › Secret Shop).'
        return ''


# ------------------------------------------------------------------------ registry
_FAMILIES = {
    'SLPM_656.02': {2397: SecretShop, 2398: ShopCategories, 2401: ShopCourses},
}


def register(serial, numbers, cls):
    """Add a format for files ``numbers`` of the game ``serial`` (the family modules call it)."""
    for number in numbers:
        _FAMILIES.setdefault(serial, {})[number] = cls


def _load_families():
    """The family modules (each registers its formats), once."""
    global _LOADED
    if _LOADED:
        return
    _LOADED = True
    import importlib
    for name in FAMILY_MODULES:
        try:
            importlib.import_module(f'koctool.model.{name}')
        except ModuleNotFoundError:
            pass
        except Exception:                       # (a family that cannot load leaves its files text only)
            import traceback
            traceback.print_exc()


_LOADED = False
FAMILY_MODULES = ('text_formats_survival', 'text_formats_match_maker', 'text_formats_dev', 'text_formats_legacy')


def format_for(catalogue, number):
    """File ``number``'s TextFormat (made for ``catalogue``), or None."""
    _load_families()
    cls = _FAMILIES.get(catalogue.assets.profile, {}).get(number)
    if cls is None:
        return None
    try:
        return cls(catalogue, number)
    except (ValueError, IndexError, KeyError, UnicodeError):
        return None
