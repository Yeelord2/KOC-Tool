"""Width-aware text entry for editors: what is shown is exactly what is stored.

Editors keep a per-editor Full / Half choice and convert typed or pasted
characters immediately, so a draft already holds the final characters. Staging
passes those refs as ``restore`` so the catalogue never re-normalises them with
the project-wide width (``text_style``), which these helpers never change.

* ``convert(value, width)``: full-width (double-byte) or half-width (ASCII)
  Latin, preserving printf placeholders, Japanese text and line breaks.
* ``canonical(value)``: cp932 substitutions and round-trip canonical forms.
* ``byte_length(value)``: Shift-JIS byte count plus unencodable characters.
* ``limit(catalogue, ref)``: the field's native byte capacity.
* ``validate(catalogue, ref, value)``: the catalogue's own encoder checks for one
  field, with an explanation suitable for showing next to the row.
"""
from dataclasses import dataclass
import re

WIDTHS = ('full', 'half')

# Printf placeholders, identical to the catalogue's FORMAT_TOKEN.
FORMAT_TOKEN = re.compile(r'%%|%(?:\d+\$)?[-+ #0]*(?:\d+|\*(?:\d+\$)?)?(?:\.(?:\d+|\*(?:\d+\$)?))?'
                          r'[hlLjzt]*[diuoxXfFeEgGaAcspn]')

# Double-byte Latin used by the game's name font (same table as edit_text).
FULL = {code: code + 0xFEE0 for code in range(0x21, 0x7F)}
FULL.update({ord(' '): 0x3000, ord("'"): 0x2019, ord('"'): 0x201D})
# Single-byte ASCII, available once the project's ASCII font patch is installed.
HALF = {code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)}
HALF.update({0x3000: 0x20, 0x2019: 0x27, 0x201D: 0x22, 0x2018: 0x27, 0x201C: 0x22})

# Characters Shift-JIS cannot store, replaced by their nearest cp932 glyph.
SUBSTITUTE = {0x2014: 0x2015, 0x2013: 0x2010, 0x00B7: 0x30FB, 0x00A5: 0xFFE5, 0x203E: 0xFFE3}


def canonical(value):
    """Apply cp932 substitutions and canonical forms (e.g. 〜 → ～, − → －).

    Characters that still cannot be encoded are kept so the caller can name them.
    """
    out = []
    for char in value:
        code = ord(char)
        if code in SUBSTITUTE:
            char = chr(SUBSTITUTE[code])
        try:
            char = char.encode('cp932').decode('cp932')
        except UnicodeError:
            pass
        out.append(char)
    return ''.join(out)


def _segments(value):
    """Yield (text, is_token) pieces; tokens are printf placeholders."""
    start = 0
    for token in FORMAT_TOKEN.finditer(value):
        if token.start() > start:
            yield value[start:token.start()], False
        yield token.group(), True
        start = token.end()
    if start < len(value):
        yield value[start:], False


def convert(value, width, *, protect_percent=False):
    """Return ``value`` in ``width`` ('full', 'half' or None for as-typed).

    Placeholders such as ``%d`` stay ASCII in every width. ``protect_percent``
    keeps a lone '%' while the user is still typing a placeholder; a final
    conversion without it turns any remaining '%' into the chosen width.
    """
    value = canonical(value)
    if width not in WIDTHS:
        return value
    table = FULL if width == 'full' else HALF
    if protect_percent and width == 'full':
        table = dict(table)
        table.pop(ord('%'), None)
    return ''.join(text if token else text.translate(table) for text, token in _segments(value))


def detect(value):
    """'full', 'half', 'mixed' or None, from the Latin characters in ``value``."""
    full = half = False
    for text, token in _segments(value):
        if token:
            continue
        full |= any(0xFF01 <= ord(c) <= 0xFF5E or c == '　' for c in text)
        half |= any(0x21 <= ord(c) < 0x7F or c == ' ' for c in text)
    return 'mixed' if full and half else 'full' if full else 'half' if half else None


def byte_length(value):
    """(Shift-JIS bytes, characters that cannot be encoded)."""
    size, bad = 0, []
    for char in value:
        try:
            size += len(char.encode('cp932'))
        except UnicodeError:
            size += 2
            if char not in bad:
                bad.append(char)
    return size, bad


@dataclass(frozen=True)
class Limit:
    size: int | None          # maximum (or exact) bytes; None = no fixed limit
    exact: bool = False       # the field must keep exactly ``size`` bytes
    chars: int | None = None  # exact character count (headered script lists)
    script: bool = False      # script text: stored exactly as typed
    note: str = ''

    def describe(self, used):
        if self.size is None:
            return f'{used:,} bytes'
        return f'{used:,} / {self.size:,} bytes' + (' (exact)' if self.exact else '')

    def over(self, used, chars=None):
        if self.size is None:
            return False
        if self.exact:
            return used != self.size or (self.chars is not None and chars is not None and chars != self.chars)
        return used > self.size


SCRIPT_STRUCTURES = ('plain', 'nul', 'headered')


def record(catalogue, ref):
    """The archive_text record for ``ref`` (GameTextCatalogue only)."""
    info, records = catalogue.records(ref.file)
    return info, records[ref.index]


def is_script(catalogue, ref):
    if ref.kind != 'archive_text':
        return False
    files = getattr(catalogue, 'by_file', {})
    item = files.get(ref.file)
    return bool(item and item.info.get('structure') in SCRIPT_STRUCTURES)


def limit(catalogue, ref):
    """The native capacity of a text field, matching the catalogue's encoders."""
    if ref.kind == 'archive_text':
        info, item = record(catalogue, ref)
        structure = info.get('structure')
        if structure == 'embedded':
            return Limit(item.get('capacity', item['length']), note='Fixed field inside a binary file')
        if structure == 'fixed':
            return Limit(info['entry_size'] - 1)
        if structure == 'records':
            room = getattr(catalogue, 'name_room', lambda r: None)(ref)     # (a promotion name: its field's room)
            return Limit(item['length'] if room is None else room)
        if structure == 'nul':
            return Limit(item['length'], exact=True, script=True,
                         note='This pool has no pointer table; entries keep their byte length')
        if structure == 'headered':
            return Limit(item['length'], exact=True, chars=len(item['text']), script=True,
                         note='Character-list text keeps its byte and character counts')
        if structure == 'plain':
            return Limit(None, script=True, note='Script text: separators, quotes and numbers are kept')
        return Limit(None, note='Pointer table text: the pool is rebuilt')
    capacity = getattr(catalogue, 'capacity', None)
    if capacity is None:
        return Limit(None)
    return Limit(capacity(ref))


def needs_name(ref):
    return ref.kind == 'part'


def validate(catalogue, ref, value):
    """Return an error message for storing ``value`` exactly, or ''.

    Uses the catalogue's own encoder for the single field (with ``restore`` so
    the value is not re-normalised), plus the checks ``restore`` skips.
    """
    if '\0' in value:
        return 'Text cannot contain a NUL character.'
    size, bad = byte_length(value)
    if bad:
        shown = ' '.join(bad[:6])
        return f'Shift-JIS has no character for {shown}. Replace it to store this text.'
    if needs_name(ref):
        if not value.strip():
            return 'Enter a non-empty name.'
        if any(c in value for c in '\r\n\t'):
            return 'Names are single-line.'
    if ref.kind == 'archive_text' and hasattr(catalogue, 'editable') and not catalogue.editable(ref):
        return 'This entry contains invalid encoded bytes. Use View Hex to inspect the file.'
    field = limit(catalogue, ref)
    if field.over(size, len(value)):
        if field.exact:
            extra = f' and {field.chars} characters' if field.chars is not None else ''
            return f'This entry must keep exactly {field.size} bytes{extra}; the text has {size}.'
        return f'This field allows {field.size} Shift-JIS bytes; the text needs {size}.'
    try:
        if catalogue.read(ref) != value:
            if ref.kind == 'part':
                # Name-only checks need no rebuilt catalogue. A later Apply
                # validates the combined payload through edited_many.
                from koctool.model.edit_text import name_bytes
                name_bytes(value, catalogue.source.header, fullwidth=False)
            else:
                catalogue.edited_many({ref: value}, restore={ref})
    except (ValueError, UnicodeError, KeyError, IndexError) as exc:
        return str(exc)
    return ''


def convert_drafts(values, width):
    """Convert a mapping of text values in one step (used by bulk actions)."""
    return {ref: convert(value, width) for ref, value in values.items()}
