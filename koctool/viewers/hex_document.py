"""Byte-addressed overwrite, insertion and deletion independent of Tk rendering."""
from dataclasses import dataclass
import struct


ENCODINGS = {'Shift-JIS': 'cp932', 'Windows (ANSI)': 'cp1252', 'ANSI': 'cp1252', 'ASCII': 'ascii', 'UTF-8': 'utf-8'}


def parse_pattern(text, mode='Hex', encoding='Shift-JIS'):
    if mode == 'Hex':
        try:
            value = bytes.fromhex(text)
        except ValueError as exc:
            raise ValueError('Enter complete hexadecimal bytes, for example 54 49 4D 32.') from exc
    else:
        value = text.encode(ENCODINGS[encoding])
    if not value:
        raise ValueError('Enter at least one byte or character.')
    return value


def decoded_cells(chunk, encoding):
    """Return decoded text and (start byte, end byte) per display character."""
    codec = ENCODINGS[encoding]
    chars, spans, index = [], [], 0
    while index < len(chunk):
        size = 1
        if codec == 'cp932' and (0x81 <= chunk[index] <= 0x9f or 0xe0 <= chunk[index] <= 0xfc):
            size = min(2, len(chunk) - index)
        elif codec == 'utf-8':
            first = chunk[index]
            size = min(4 if 0xf0 <= first <= 0xf4 else 3 if 0xe0 <= first <= 0xef else 2 if 0xc2 <= first <= 0xdf else 1, len(chunk) - index)
        try:
            char = bytes(chunk[index:index + size]).decode(codec)
        except UnicodeError:
            size, char = 1, '.'
        chars.append(char if char.isprintable() else '.')
        spans.append((index, index + size))
        index += size
    return ''.join(chars), spans


@dataclass(frozen=True)
class Edit:
    offset: int
    before: bytes
    after: bytes


class HexDocument:
    def __init__(self, data):
        self.original = bytes(data)
        self.data = self.original
        self.undo_stack, self.redo_stack = [], []
        self.revision = self.saved_revision = 0
        self.next_revision = 1

    @property
    def dirty(self):
        return self.revision != self.saved_revision

    def mark_saved(self):
        self.saved_revision = self.revision

    def overwrite(self, offset, value):
        value = bytes(value)
        if offset < 0 or offset + len(value) > len(self.data):
            raise ValueError('The edit extends past the end of the file. Edits keep the file size unchanged.')
        return self.replace(offset, len(value), value)

    def replace(self, offset, removed, value):
        value = bytes(value)
        if offset < 0 or removed < 0 or offset + removed > len(self.data):
            raise ValueError('The edit range is outside the file.')
        before = bytes(self.data[offset:offset + removed])
        if before == value:
            return False
        if isinstance(self.data, bytes):
            self.data = bytearray(self.data)
        self.undo_stack.append((Edit(offset, before, value), self.revision, self.next_revision))
        self.revision = self.next_revision
        self.next_revision += 1
        self.redo_stack.clear()
        self.data[offset:offset + removed] = value
        return True

    def undo(self):
        if not self.undo_stack:
            return None
        item = self.undo_stack.pop()
        edit, before_revision, _ = item
        self.data[edit.offset:edit.offset + len(edit.after)] = edit.before
        self.redo_stack.append(item)
        self.revision = before_revision
        return edit.offset

    def redo(self):
        if not self.redo_stack:
            return None
        item = self.redo_stack.pop()
        edit, _, after_revision = item
        self.data[edit.offset:edit.offset + len(edit.before)] = edit.after
        self.undo_stack.append(item)
        self.revision = after_revision
        return edit.offset

    def find(self, pattern, start=0, backwards=False):
        if not pattern:
            raise ValueError('The search pattern cannot be empty.')
        if backwards:
            end = max(0, min(len(self.data), start + len(pattern) - 1))
            found = self.data.rfind(pattern, 0, end)
            return found if found >= 0 else self.data.rfind(pattern)
        found = self.data.find(pattern, max(0, start))
        return found if found >= 0 else self.data.find(pattern, 0, max(0, start) + len(pattern) - 1)

    def inspect(self, offset, endian='Little endian'):
        prefix = '<' if endian == 'Little endian' else '>'
        values = []
        for label, fmt in [('u8', 'B'), ('i8', 'b'), ('u16', 'H'), ('i16', 'h'), ('u32', 'I'), ('i32', 'i'), ('f32', 'f'), ('u64', 'Q'), ('f64', 'd')]:
            if offset + struct.calcsize(fmt) <= len(self.data):
                value = struct.unpack_from(prefix + fmt, self.data, offset)[0]
                values.append(f'{label}: {value:.6g}' if isinstance(value, float) else f'{label}: {value}')
        return '   |   '.join(values)
