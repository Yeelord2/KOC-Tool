"""A record's fields as the text catalogues edit them: a number packed into its bits — TextRef('record_bits', file,
the word's byte offset, its first bit, its width) — and a string in its own room — TextRef('record_text', file, its
offset, its size). KOC II's wrestler profile (names at record +4 / +19 / +40 / +73, height, weight, birthday in the
word at +0x7A: wrestler_records) — Game Text's screens write them from the lines the game prints them in (SELECT
WRESTLER's 蝶野　正洋, １８６ｃｍ　１０８ｋｇ: the agent's trace of the unpacker 001149C0, 2026-10-30), as the
Wrestlers page writes them. Text Files' rows of the roster know a name only as long as the disc's text is (正洋: 4
bytes of its 21).
"""
from koctool.model.edit_text_catalogue import TextRef

KINDS = ('record_bits', 'record_text')
NAMES = {'first': (4, 15), 'last': (19, 21), 'nickname': (40, 33), 'finisher': (73, 49)}   # (KOC II: record +, size)


def field(file, word, bit, width):
    return TextRef('record_bits', file, word, bit, width)


def text_field(file, offset, size):
    return TextRef('record_text', file, offset, size)


def read_text(catalogue, ref):
    data = catalogue.source.read(ref.file)
    if not 0 <= ref.index <= len(data) - ref.size:
        raise ValueError('The name lies outside its record file.')
    return data[ref.index:ref.index + ref.size].split(b'\0', 1)[0].decode('cp932', errors='replace')


def write_text(data, ref, value, fullwidth=True):
    """``data`` with the string in its room (the Wrestlers page's rule: full width, at most size - 1 bytes)."""
    from koctool.model.wrestler_records import encoded_name
    if not 0 <= ref.index <= len(data) - ref.size:
        raise ValueError('The name lies outside its record file.')
    out = bytearray(data)
    out[ref.index:ref.index + ref.size] = encoded_name(value, ref.size, fullwidth=fullwidth)
    return bytes(out)


def exe_number(offset, size, signed):
    """A number stored as it is in the game's executable (``size`` bytes, little-endian, at file ``offset``): KOC II's
    first title holders' records at EE 0032FF60 (the year, month, day the title was won, its defences)."""
    return TextRef('exe_number', 0, offset, size, 1 if signed else 0)


def read_exe_number(executable, ref):
    if not 0 <= ref.index <= len(executable) - ref.size:
        raise ValueError('The number lies outside the executable.')
    return int.from_bytes(executable[ref.index:ref.index + ref.size], 'little', signed=bool(ref.extra))


def write_exe_number(executable, ref, value):
    low = -(1 << (8 * ref.size - 1)) if ref.extra else 0
    high = (1 << (8 * ref.size - 1)) - 1 if ref.extra else (1 << (8 * ref.size)) - 1
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f'The number must be between {low} and {high}.')
    if not 0 <= ref.index <= len(executable) - ref.size:
        raise ValueError('The number lies outside the executable.')
    out = bytearray(executable)
    out[ref.index:ref.index + ref.size] = value.to_bytes(ref.size, 'little', signed=bool(ref.extra))
    return bytes(out)


def exe_chars(offset, size):
    """Characters inside a table of the game's executable (``size`` bytes at file ``offset``, no end of their own):
    KOC II's name entry's characters, 2 bytes each in a run (EE 003AB0E8 + 2 × n) — written as many bytes."""
    return TextRef('exe_chars', 0, offset, size)


def read_exe_chars(executable, ref):
    if not 0 <= ref.index <= len(executable) - ref.size:
        raise ValueError('The characters lie outside the executable.')
    return executable[ref.index:ref.index + ref.size].decode('cp932', errors='replace')


def write_exe_chars(executable, ref, value, fullwidth=True):
    from koctool.model.edit_text_catalogue import fullwidth_text
    if fullwidth:
        value = fullwidth_text(value)
    try:
        raw = value.encode('cp932')
    except UnicodeEncodeError as exc:
        raise ValueError('This text contains a character unavailable in the game’s Shift-JIS encoding.') from exc
    if len(raw) != ref.size:
        raise ValueError(f'Write {ref.size} Shift-JIS bytes here (the table keeps its size): {len(raw)} written.')
    out = bytearray(executable)
    out[ref.index:ref.index + ref.size] = raw
    return bytes(out)


def write(data, ref, value, fullwidth=True):
    return write_text(data, ref, value, fullwidth) if ref.kind == 'record_text' else write_field(data, ref, value)


def read(catalogue, ref):
    return read_text(catalogue, ref) if ref.kind == 'record_text' else read_field(catalogue, ref)


def read_field(catalogue, ref):
    data = catalogue.source.read(ref.file)
    size = (ref.size + ref.extra + 7) // 8
    if not 0 <= ref.index <= len(data) - size:
        raise ValueError('The number lies outside its record file.')
    return (int.from_bytes(data[ref.index:ref.index + size], 'little') >> ref.size) & ((1 << ref.extra) - 1)


def write_field(data, ref, value):
    """``data`` (the file) with the number written into its bits, the word's other bits as they were."""
    from koctool.model.wrestler_records import put_bits
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value < 1 << ref.extra:
        raise ValueError(f'The number must be between 0 and {(1 << ref.extra) - 1}.')
    size = (ref.size + ref.extra + 7) // 8
    if not 0 <= ref.index <= len(data) - size:
        raise ValueError('The number lies outside its record file.')
    out = bytearray(data)
    put_bits(out, ref.index, ref.size, ref.extra, value)
    return bytes(out)
