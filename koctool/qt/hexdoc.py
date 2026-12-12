"""Editable byte buffer for the hex editor: grouped undo, change tracking, search."""
from dataclasses import dataclass
import re

ENCODINGS = {'Shift-JIS (cp932)': 'cp932', 'ASCII': 'ascii', 'Windows-1252': 'cp1252', 'UTF-8': 'utf-8'}


@dataclass
class Edit:
    offset: int
    old: bytes
    new: bytes


class HexDocument:
    def __init__(self, data=b'', *, name='', readonly=False, size_locked=False):
        self.data = bytearray(data)
        self.original = bytes(data)
        self.name = name
        self.readonly = readonly
        self.size_locked = size_locked
        self.undo_stack = []      # list of edit groups (lists of Edit)
        self.redo_stack = []
        self.saved_depth = 0
        self._group = None
        self._changed = []        # merged [start, end) intervals in current coordinates
        self.bookmarks = {}       # offset -> (length, note)

    # ------------------------------------------------------------- properties
    def __len__(self):
        return len(self.data)

    @property
    def dirty(self):
        return len(self.undo_stack) != self.saved_depth

    @property
    def size_changed(self):
        return len(self.data) != len(self.original)

    def mark_saved(self):
        self.saved_depth = len(self.undo_stack)

    def to_bytes(self):
        return bytes(self.data)

    # ---------------------------------------------------------------- editing
    def begin_group(self):
        if self._group is None:
            self._group = []

    def end_group(self):
        group, self._group = self._group, None
        if group:
            self.undo_stack.append(group)
            self.redo_stack.clear()

    def replace(self, offset, length, new):
        """Replace ``length`` bytes at ``offset`` with ``new`` (insert: length 0, delete: new b'')."""
        if self.readonly:
            raise ValueError('This document is read-only.')
        offset = max(0, min(offset, len(self.data)))
        length = max(0, min(length, len(self.data) - offset))
        new = bytes(new)
        if self.size_locked and len(new) != length:
            raise ValueError('The size is locked for this file: inserting or deleting bytes would move every '
                             'following offset. Use overwrite mode or unlock the size.')
        old = bytes(self.data[offset:offset + length])
        if old == new:
            return
        self._apply(Edit(offset, old, new))
        if self._group is not None:
            self._group.append(Edit(offset, old, new))
        else:
            self.undo_stack.append([Edit(offset, old, new)])
            self.redo_stack.clear()

    def overwrite(self, offset, new):
        """Overwrite in place; never grows past the end when the size is locked."""
        new = bytes(new)
        if self.size_locked:
            new = new[:max(0, len(self.data) - offset)]
        span = min(len(new), max(0, len(self.data) - offset))
        if len(new) > span and not self.size_locked:
            self.replace(offset, span, new)
        else:
            self.replace(offset, span, new[:span])

    def insert(self, offset, new):
        self.replace(offset, 0, new)

    def delete(self, offset, length):
        self.replace(offset, length, b'')

    def fill(self, offset, length, value):
        self.replace(offset, length, bytes(value) * (length // max(1, len(value))) + bytes(value)[:length % max(1, len(value))])

    def _apply(self, edit, reverse=False):
        old, new = (edit.new, edit.old) if reverse else (edit.old, edit.new)
        self.data[edit.offset:edit.offset + len(old)] = new
        self._track(edit.offset, len(old), len(new))

    def undo(self):
        if not self.undo_stack:
            return None
        group = self.undo_stack.pop()
        for edit in reversed(group):
            self._apply(edit, reverse=True)
        self.redo_stack.append(group)
        return group[0].offset

    def redo(self):
        if not self.redo_stack:
            return None
        group = self.redo_stack.pop()
        for edit in group:
            self._apply(edit)
        self.undo_stack.append(group)
        return group[-1].offset + len(group[-1].new)

    # ---------------------------------------------------------- change tracking
    def _track(self, offset, removed, added):
        delta = added - removed
        updated = []
        for start, end in self._changed:
            if end <= offset:
                updated.append([start, end])
            elif start >= offset + removed:
                updated.append([start + delta, end + delta])
            else:  # overlaps the edited region: keep the parts outside it
                if start < offset:
                    updated.append([start, offset])
                if end > offset + removed:
                    updated.append([offset + added, end + delta])
        if added:
            updated.append([offset, offset + added])
        updated.sort()
        merged = []
        for start, end in updated:
            if merged and start <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], end)
            elif end > start:
                merged.append([start, end])
        self._changed = merged

    def changed_in(self, start, end):
        """Offsets in [start, end) that differ from the original data."""
        result = set()
        if not self.size_changed:
            original = self.original
            for i in range(start, min(end, len(self.data))):
                if self.data[i] != original[i]:
                    result.add(i)
            return result
        for a, b in self._changed:
            if b <= start or a >= end:
                continue
            result.update(range(max(a, start), min(b, end)))
        return result

    # ----------------------------------------------------------------- search
    @staticmethod
    def parse_hex(text):
        """'DE AD ?? EF' → (bytes, regex pattern). '??' or '?' is a wildcard byte."""
        cleaned = re.sub(r'0x|[\s,]', '', text, flags=re.IGNORECASE)
        if not cleaned or not re.fullmatch(r'(?:\?\?|[0-9A-Fa-f]{2})+', cleaned):
            raise ValueError('Enter whole hex bytes such as “82 60 ?? 00” (?? matches any byte).')
        tokens = re.findall(r'\?\?|[0-9A-Fa-f]{2}', cleaned)
        pattern = b''.join(b'.' if '?' in t else re.escape(bytes([int(t, 16)])) for t in tokens)
        literal = None if any('?' in t for t in tokens) else bytes(int(t, 16) for t in tokens)
        return literal, re.compile(pattern, re.DOTALL)

    @staticmethod
    def text_pattern(text, encoding, *, ignore_case=False, either_width=False):
        variants = {text}
        if either_width:
            from koctool.model.edit_text import _FULLWIDTH_NAME
            from koctool.model.text_style import _HALF
            variants.add(text.translate(_FULLWIDTH_NAME))
            variants.add(text.translate(_HALF))
        parts = []
        for value in variants:
            try:
                encoded = value.encode(encoding)
            except UnicodeEncodeError:
                continue
            parts.append(re.escape(encoded))
        if not parts:
            raise ValueError(f'The text cannot be encoded as {encoding}.')
        flags = re.DOTALL | (re.IGNORECASE if ignore_case else 0)
        return re.compile(b'|'.join(sorted(parts, key=len, reverse=True)), flags)

    def find(self, pattern, start, *, backwards=False, wrap=True):
        """Return (offset, length) or None. ``pattern`` is a compiled bytes regex."""
        data = self.data
        if not backwards:
            match = pattern.search(data, start)
            if match is None and wrap:
                match = pattern.search(data, 0, start)
            return (match.start(), match.end() - match.start()) if match else None
        last = None
        for match in pattern.finditer(data, 0, max(0, start)):
            last = match
        if last is None and wrap:
            for match in pattern.finditer(data, start):
                last = match
        return (last.start(), last.end() - last.start()) if last else None

    def find_all(self, pattern, limit=100000):
        result = []
        for match in pattern.finditer(self.data):
            result.append((match.start(), match.end() - match.start()))
            if len(result) >= limit:
                break
        return result

    def replace_all(self, pattern, new):
        matches = self.find_all(pattern)
        if not matches:
            return 0
        if self.size_locked and any(length != len(new) for _, length in matches):
            raise ValueError('The replacement has a different length and the size is locked.')
        self.begin_group()
        try:
            for offset, length in reversed(matches):
                self.replace(offset, length, new)
        finally:
            self.end_group()
        return len(matches)

    # ---------------------------------------------------------------- decoding
    def decode_row(self, start, end, encoding):
        """Characters for each byte in [start, end): a list of (text, width_in_bytes).

        Multi-byte characters start on their lead byte; a lead byte that ends the
        previous row is carried, so its trail byte is shown as a continuation.
        """
        data = self.data
        cells = []
        position = start
        if encoding == 'cp932' and start > 0:
            # Resynchronise from the nearest byte below 0x40, which can be neither a
            # lead nor a trail byte, to see whether ``start`` is a trail byte.
            i = start - 1
            limit = max(0, start - 256)
            while i >= limit and data[i] >= 0x40:
                i -= 1
            i += 1
            while i < start:
                b = data[i]
                i += 2 if (0x81 <= b <= 0x9f or 0xe0 <= b <= 0xfc) and i + 1 < len(data) else 1
            if i > start:
                cells.append(('', 1))
                position = start + 1
        while position < end:
            b = data[position]
            if encoding == 'cp932' and (0x81 <= b <= 0x9f or 0xe0 <= b <= 0xfc) and position + 1 < len(data):
                pair = bytes(data[position:position + 2])
                try:
                    char = pair.decode('cp932')
                except UnicodeDecodeError:
                    char = None
                if char and char.isprintable():
                    cells.append((char, 2))
                    position += 2
                    continue
            if encoding in ('cp932',) and 0xa1 <= b <= 0xdf:
                cells.append((bytes([b]).decode('cp932'), 1))
            elif 0x20 <= b < 0x7f:
                cells.append((chr(b), 1))
            elif encoding == 'cp1252' and b >= 0xa0:
                cells.append((bytes([b]).decode('cp1252', errors='replace'), 1))
            elif encoding == 'utf-8' and b >= 0xc2:
                width = 2 if b < 0xe0 else 3 if b < 0xf0 else 4
                try:
                    char = bytes(data[position:position + width]).decode('utf-8')
                    cells.append((char, width))
                    position += width
                    continue
                except UnicodeDecodeError:
                    cells.append(('.', 1))
            else:
                cells.append(('.', 1))
            position += 1
        return cells
