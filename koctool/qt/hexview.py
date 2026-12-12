"""Custom-painted hex editor view (offset | hex | text) drawing only visible rows."""
import struct

from PyQt6.QtCore import QRect, Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QFontMetrics, QGuiApplication, QKeySequence, QPainter
from PyQt6.QtWidgets import QAbstractScrollArea, QInputDialog, QMenu

from koctool.qt import theme
from koctool.qt.hexdoc import HexDocument

HEX_DIGITS = '0123456789abcdefABCDEF'


class HexView(QAbstractScrollArea):
    cursor_changed = pyqtSignal()
    modified = pyqtSignal()
    message = pyqtSignal(str)
    find_requested = pyqtSignal()

    def __init__(self, document=None, parent=None, *, compact=False):
        super().__init__(parent)
        self.doc = document or HexDocument()
        self.compact = compact
        self.bytes_per_row = 16
        self.group = 1
        self.encoding = 'cp932'
        self.typed_width = 'keep'     # 'keep' | 'full' | 'half' for text-pane typing
        self.insert_mode = False
        self.base = 16                # offset display base
        self.cursor = 0
        self.anchor = None
        self.nibble = 0
        self.pane = 'hex'
        self.highlights = []          # (start, length) search matches
        self._dragging = False
        self.setFont(theme.mono_font(9 if compact else 10))
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setFrameShape(QAbstractScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._metrics()
        theme.follow(self, lambda: self.viewport().update())

    # --------------------------------------------------------------- document
    def set_document(self, document):
        self.doc = document
        self.cursor, self.anchor, self.nibble = 0, None, 0
        self.highlights = []
        self._update_scroll()
        self.viewport().update()
        self.cursor_changed.emit()

    def set_bytes_per_row(self, count):
        self.bytes_per_row = max(4, min(64, int(count)))
        self._metrics()

    def set_group(self, size):
        self.group = max(1, int(size))
        self._metrics()

    def set_encoding(self, encoding):
        self.encoding = encoding
        self.viewport().update()

    def setFont(self, font):
        super().setFont(font)
        self._metrics()

    # ----------------------------------------------------------------- layout
    def _metrics(self):
        fm = QFontMetrics(self.font())
        self.cw = fm.horizontalAdvance('0')
        self.lh = fm.height() + (2 if self.compact else 4)
        self.ascent = fm.ascent() + (1 if self.compact else 2)
        digits = max(6, len(f'{max(1, len(self.doc)):X}'))
        self.offset_digits = digits
        pad = self.cw
        self.x_offset = pad
        self.x_hex = self.x_offset + (digits + 2) * self.cw
        self.hex_width = self.bytes_per_row * 3 * self.cw + (self.bytes_per_row // self.group - 1) * (self.cw // 2 + 2)
        self.x_text = self.x_hex + self.hex_width + 2 * self.cw
        self.total_width = self.x_text + self.bytes_per_row * self.cw + 2 * pad
        self._update_scroll()
        self.viewport().update()

    def _hex_x(self, column):
        return self.x_hex + column * 3 * self.cw + (column // self.group) * (self.cw // 2 + 2)

    def rows(self):
        return len(self.doc) // self.bytes_per_row + 1

    def visible_rows(self):
        return max(1, self.viewport().height() // self.lh)

    def _update_scroll(self):
        bar = self.verticalScrollBar()
        bar.setRange(0, max(0, self.rows() - self.visible_rows() + 1))
        bar.setPageStep(self.visible_rows())
        bar.setSingleStep(1)
        horizontal = self.horizontalScrollBar()
        horizontal.setRange(0, max(0, self.total_width - self.viewport().width()))
        horizontal.setPageStep(self.viewport().width())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_scroll()

    # -------------------------------------------------------------- selection
    def selection(self):
        if self.anchor is None or self.anchor == self.cursor:
            return None
        return (min(self.anchor, self.cursor), max(self.anchor, self.cursor))

    def selected_bytes(self):
        sel = self.selection()
        if sel:
            return bytes(self.doc.data[sel[0]:sel[1]])
        return bytes(self.doc.data[self.cursor:self.cursor + 1])

    def move_to(self, offset, *, select=False, length=0):
        offset = max(0, min(len(self.doc), offset))
        if select:
            if self.anchor is None:
                self.anchor = self.cursor
        else:
            self.anchor = None
        self.cursor = offset
        if length:
            self.anchor, self.cursor = offset, min(len(self.doc), offset + length)
        self.nibble = 0
        self.ensure_visible(self.cursor if not length else offset)
        self.viewport().update()
        self.cursor_changed.emit()

    def select_range(self, start, end):
        self.anchor, self.cursor = start, end
        self.ensure_visible(start)
        self.viewport().update()
        self.cursor_changed.emit()

    def ensure_visible(self, offset):
        row = offset // self.bytes_per_row
        bar = self.verticalScrollBar()
        first = bar.value()
        if row < first:
            bar.setValue(row)
        elif row >= first + self.visible_rows() - 1:
            bar.setValue(row - self.visible_rows() + 2)

    # --------------------------------------------------------------- painting
    def paintEvent(self, event):
        t = theme.tokens()
        painter = QPainter(self.viewport())
        painter.setFont(self.font())
        painter.fillRect(self.viewport().rect(), QColor(t.surface))
        first = self.verticalScrollBar().value()
        dx = -self.horizontalScrollBar().value()
        painter.translate(dx, 0)
        count = self.visible_rows() + 1
        bpr = self.bytes_per_row
        start = first * bpr
        end = min(len(self.doc), (first + count) * bpr)
        changed = self.doc.changed_in(start, end)
        selection = self.selection()
        marks = [(s, s + l) for s, l in self.highlights if s < end and s + l > start]
        bookmarks = [(s, s + max(1, info[0])) for s, info in self.doc.bookmarks.items() if s < end and s + max(1, info[0]) > start]
        colors = dict(changed=QColor(t.changed), select=QColor(t.accent_soft), match=QColor(t.warning),
                      mark=QColor(t.info), text=QColor(t.text), faint=QColor(t.text_faint), muted=QColor(t.text_muted),
                      accent=QColor(t.accent), zero=QColor(t.text_faint))
        colors['match'].setAlpha(110)
        colors['mark'].setAlpha(90)
        header_line = QColor(t.border)
        painter.setPen(header_line)
        painter.drawLine(self.x_hex - self.cw, 0, self.x_hex - self.cw, self.viewport().height())
        painter.drawLine(self.x_text - self.cw, 0, self.x_text - self.cw, self.viewport().height())
        focus_hex = self.pane == 'hex'
        for line in range(count):
            row = first + line
            row_start = row * bpr
            if row_start > len(self.doc):
                break
            y = line * self.lh
            if row % 2:
                painter.fillRect(QRect(0, y, self.total_width, self.lh), QColor(t.surface_alt))
            painter.setPen(colors['faint'])
            offset_text = (f'{row_start:0{self.offset_digits}X}' if self.base == 16 else f'{row_start:0{self.offset_digits + 2}d}')
            painter.drawText(self.x_offset, y + self.ascent, offset_text)
            row_end = min(len(self.doc), row_start + bpr)
            cells = self.doc.decode_row(row_start, row_end, self.encoding) if row_end > row_start else []
            # Byte backgrounds and hex digits.
            for column in range(row_end - row_start):
                offset = row_start + column
                x = self._hex_x(column)
                tx = self.x_text + column * self.cw
                background = None
                if selection and selection[0] <= offset < selection[1]:
                    background = colors['select']
                elif any(a <= offset < b for a, b in marks):
                    background = colors['match']
                elif any(a <= offset < b for a, b in bookmarks):
                    background = colors['mark']
                elif offset in changed:
                    background = colors['changed']
                if background is not None:
                    painter.fillRect(QRect(x - 2, y, 2 * self.cw + 4, self.lh), background)
                    painter.fillRect(QRect(tx, y, self.cw, self.lh), background)
                value = self.doc.data[offset]
                painter.setPen(colors['zero'] if value == 0 else colors['text'])
                painter.drawText(x, y + self.ascent, f'{value:02X}')
            # Text column (wide characters span their bytes).
            column = 0
            for char, width in cells:
                if char and column < bpr:
                    painter.setPen(colors['muted'] if char == '.' else colors['text'])
                    painter.drawText(self.x_text + column * self.cw, y + self.ascent, char)
                column += width
        # Caret.
        caret_row = self.cursor // bpr - first
        if 0 <= caret_row < count:
            column = self.cursor % bpr
            y = caret_row * self.lh
            hx = self._hex_x(column) + (self.cw if self.nibble else 0)
            tx = self.x_text + column * self.cw
            active, passive = colors['accent'], QColor(colors['accent'])
            passive.setAlpha(120)
            width = 2 if self.insert_mode else self.cw
            for x, w, color in ((hx, width if focus_hex else 2 * self.cw, active if focus_hex else passive),
                                (tx, width if not focus_hex else self.cw, active if not focus_hex else passive)):
                if self.hasFocus() or not self.compact:
                    if (color is active) and not self.insert_mode:
                        painter.fillRect(QRect(x - 1, y + self.lh - 3, w + 2, 2), color)
                        painter.setPen(color)
                        painter.drawRect(QRect(x - 1, y, w + 1, self.lh - 1))
                    elif color is active:
                        painter.fillRect(QRect(x - 1, y + 1, 2, self.lh - 2), color)
                    else:
                        painter.setPen(color)
                        painter.drawRect(QRect(x - 1, y, w + 1, self.lh - 1))
        painter.end()

    # ------------------------------------------------------------------ mouse
    def _hit(self, position):
        x = position.x() + self.horizontalScrollBar().value()
        row = self.verticalScrollBar().value() + position.y() // self.lh
        bpr = self.bytes_per_row
        if x >= self.x_text - self.cw:
            column = max(0, min(bpr - 1, (x - self.x_text) // self.cw))
            pane = 'text'
        else:
            column = 0
            for c in range(bpr):
                if x >= self._hex_x(c) - self.cw // 2:
                    column = c
            pane = 'hex'
        return min(len(self.doc), row * bpr + column), pane

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            return
        offset, pane = self._hit(event.position().toPoint())
        self.pane = pane
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if shift:
            if self.anchor is None:
                self.anchor = self.cursor
        else:
            self.anchor = offset
        self.cursor = offset
        self.nibble = 0
        self._dragging = True
        self.viewport().update()
        self.cursor_changed.emit()

    def mouseMoveEvent(self, event):
        if not self._dragging:
            return
        offset, _ = self._hit(event.position().toPoint())
        if offset != self.cursor:
            self.cursor = min(len(self.doc), offset + (1 if offset >= (self.anchor or 0) else 0))
            if self.cursor == len(self.doc) + 1:
                self.cursor = len(self.doc)
            self.ensure_visible(offset)
            self.viewport().update()
            self.cursor_changed.emit()

    def mouseReleaseEvent(self, event):
        self._dragging = False
        if self.anchor == self.cursor:
            self.anchor = None

    def wheelEvent(self, event):
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() - event.angleDelta().y() // 40)

    # --------------------------------------------------------------- keyboard
    def _edit(self, action):
        try:
            action()
        except ValueError as exc:
            self.message.emit(str(exc))
            return False
        self._metrics()
        self.modified.emit()
        return True

    def keyPressEvent(self, event):
        key, mods = event.key(), event.modifiers()
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        bpr = self.bytes_per_row
        moves = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -bpr, Qt.Key.Key_Down: bpr,
                 Qt.Key.Key_PageUp: -bpr * (self.visible_rows() - 1), Qt.Key.Key_PageDown: bpr * (self.visible_rows() - 1)}
        if key in moves:
            if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and self.nibble and not shift:
                self.nibble = 0
            self.move_to(self.cursor + moves[key], select=shift)
            return
        if key == Qt.Key.Key_Home:
            self.move_to(0 if ctrl else self.cursor - self.cursor % bpr, select=shift)
            return
        if key == Qt.Key.Key_End:
            self.move_to(len(self.doc) if ctrl else min(len(self.doc), self.cursor - self.cursor % bpr + bpr - 1), select=shift)
            return
        if key == Qt.Key.Key_Tab:
            self.pane = 'text' if self.pane == 'hex' else 'hex'
            self.nibble = 0
            self.viewport().update()
            return
        if key == Qt.Key.Key_Insert and not mods:
            self.insert_mode = not self.insert_mode
            self.message.emit('Insert mode' if self.insert_mode else 'Overwrite mode')
            self.viewport().update()
            self.cursor_changed.emit()
            return
        if event.matches(QKeySequence.StandardKey.Undo):
            self.undo()
            return
        if event.matches(QKeySequence.StandardKey.Redo) or (ctrl and key == Qt.Key.Key_Y):
            self.redo()
            return
        if event.matches(QKeySequence.StandardKey.Copy):
            self.copy('hex' if self.pane == 'hex' else 'text')
            return
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste(insert=self.insert_mode)
            return
        if event.matches(QKeySequence.StandardKey.SelectAll):
            self.select_range(0, len(self.doc))
            return
        if ctrl and key == Qt.Key.Key_F:
            self.find_requested.emit()
            return
        if ctrl and key == Qt.Key.Key_G:
            self.goto_dialog()
            return
        if ctrl and key == Qt.Key.Key_D:
            self.toggle_bookmark()
            return
        if key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.delete_key(backspace=key == Qt.Key.Key_Backspace)
            return
        if self.doc.readonly:
            if event.text() and event.text().isprintable() and not ctrl:
                self.message.emit('This view is read-only.')
            super().keyPressEvent(event)
            return
        text = event.text()
        if text and not ctrl and text.isprintable():
            if self.pane == 'hex':
                if text in HEX_DIGITS:
                    self.type_nibble(int(text, 16))
                return
            self.type_text(text)
            return
        super().keyPressEvent(event)

    def type_nibble(self, value):
        doc, offset = self.doc, self.cursor
        if self.nibble == 0:
            if self.insert_mode or offset >= len(doc):
                if not self._edit(lambda: doc.insert(offset, bytes([value << 4]))):
                    return
            else:
                current = doc.data[offset]
                if not self._edit(lambda: doc.overwrite(offset, bytes([(value << 4) | (current & 0x0F)]))):
                    return
            self.nibble = 1
        else:
            current = doc.data[offset]
            if not self._edit(lambda: doc.overwrite(offset, bytes([(current & 0xF0) | value]))):
                return
            self.nibble = 0
            self.cursor = min(len(doc), offset + 1)
        self.anchor = None
        self.ensure_visible(self.cursor)
        self.viewport().update()
        self.cursor_changed.emit()

    def convert_typed(self, text):
        if self.typed_width == 'keep':
            return text
        from koctool.model.edit_text import _FULLWIDTH_NAME
        from koctool.model.text_style import _HALF
        return text.translate(_FULLWIDTH_NAME if self.typed_width == 'full' else _HALF)

    def type_text(self, text):
        try:
            encoded = self.convert_typed(text).encode(self.encoding)
        except UnicodeEncodeError:
            self.message.emit(f'“{text}” cannot be encoded as {self.encoding}.')
            return
        doc, offset = self.doc, self.cursor
        selection = self.selection()
        if selection:
            offset = selection[0]
        if self.insert_mode:
            ok = self._edit(lambda: doc.replace(offset, selection[1] - selection[0] if selection else 0, encoded))
        else:
            ok = self._edit(lambda: doc.overwrite(offset, encoded))
        if ok:
            self.anchor = None
            self.cursor = min(len(doc), offset + len(encoded))
            self.nibble = 0
            self.ensure_visible(self.cursor)
            self.viewport().update()
            self.cursor_changed.emit()

    def delete_key(self, backspace=False):
        doc = self.doc
        selection = self.selection()
        if doc.readonly:
            self.message.emit('This view is read-only.')
            return
        if not self.insert_mode and not selection:
            if backspace:
                self.move_to(self.cursor - 1)
            else:
                self.message.emit('Overwrite mode: press Insert to delete bytes, or use Fill to zero them.')
            return
        if selection:
            start, length = selection[0], selection[1] - selection[0]
        elif backspace:
            if self.cursor == 0:
                return
            start, length = self.cursor - 1, 1
        else:
            start, length = self.cursor, 1
        if self._edit(lambda: doc.delete(start, length)):
            self.move_to(start)

    # ------------------------------------------------------------- operations
    def undo(self):
        offset = self.doc.undo()
        if offset is not None:
            self._metrics()
            self.move_to(offset)
            self.modified.emit()

    def redo(self):
        offset = self.doc.redo()
        if offset is not None:
            self._metrics()
            self.move_to(offset)
            self.modified.emit()

    def copy(self, mode='hex'):
        data = self.selected_bytes()
        if mode == 'hex':
            text = ' '.join(f'{b:02X}' for b in data)
        elif mode == 'c':
            text = ', '.join(f'0x{b:02X}' for b in data)
            text = f'unsigned char data[{len(data)}] = {{ {text} }};'
        elif mode == 'offsets':
            start = (self.selection() or (self.cursor, self.cursor + 1))[0]
            lines = []
            for i in range(0, len(data), self.bytes_per_row):
                chunk = data[i:i + self.bytes_per_row]
                lines.append(f'{start + i:08X}  ' + ' '.join(f'{b:02X}' for b in chunk))
            text = '\n'.join(lines)
        else:
            text = ''.join(c for c, _ in HexDocument(data).decode_row(0, len(data), self.encoding))
        QGuiApplication.clipboard().setText(text)
        self.message.emit(f'Copied {len(data):,} byte(s).')

    def paste(self, insert=False):
        text = QGuiApplication.clipboard().text()
        if not text:
            return
        if self.pane == 'hex':
            try:
                literal, _ = HexDocument.parse_hex(text)
            except ValueError:
                self.message.emit('The clipboard does not contain hex bytes.')
                return
            data = literal
            if data is None:
                self.message.emit('Wildcards cannot be pasted.')
                return
        else:
            try:
                data = self.convert_typed(text).encode(self.encoding)
            except UnicodeEncodeError:
                self.message.emit(f'The clipboard text cannot be encoded as {self.encoding}.')
                return
        selection = self.selection()
        offset = selection[0] if selection else self.cursor
        doc = self.doc
        if insert:
            ok = self._edit(lambda: doc.replace(offset, selection[1] - selection[0] if selection else 0, data))
        else:
            if offset + len(data) > len(doc) and doc.size_locked:
                data = data[:len(doc) - offset]
                self.message.emit('Paste truncated at the end of the file (size locked).')
            ok = self._edit(lambda: doc.overwrite(offset, data))
        if ok:
            self.move_to(offset, length=len(data))

    def fill_selection(self):
        selection = self.selection()
        if not selection:
            self.message.emit('Select bytes to fill.')
            return
        text, ok = QInputDialog.getText(self, 'Fill selection', 'Fill with hex byte(s):', text='00')
        if not ok:
            return
        try:
            literal, _ = HexDocument.parse_hex(text)
        except ValueError as exc:
            self.message.emit(str(exc))
            return
        start, end = selection
        self._edit(lambda: self.doc.fill(start, end - start, literal))
        self.viewport().update()

    def goto_dialog(self):
        text, ok = QInputDialog.getText(self, 'Go to offset', 'Offset (hex, or decimal with a leading #; +/- relative):')
        if not ok or not text.strip():
            return
        value = text.strip()
        relative = value[0] in '+-'
        sign = -1 if value.startswith('-') else 1
        value = value.lstrip('+-')
        try:
            number = int(value[1:], 10) if value.startswith('#') else int(value.removeprefix('0x'), 16)
        except ValueError:
            self.message.emit('Enter a hexadecimal offset such as 1A40.')
            return
        target = self.cursor + sign * number if relative else number
        self.move_to(target)

    def toggle_bookmark(self):
        selection = self.selection()
        start = selection[0] if selection else self.cursor
        if start in self.doc.bookmarks:
            del self.doc.bookmarks[start]
            self.message.emit(f'Bookmark at {start:X} removed.')
        else:
            note, ok = QInputDialog.getText(self, 'Bookmark', f'Note for offset {start:X}:')
            if not ok:
                return
            self.doc.bookmarks[start] = ((selection[1] - selection[0]) if selection else 1, note)
            self.message.emit(f'Bookmarked {start:X}.')
        self.viewport().update()
        self.cursor_changed.emit()

    def follow_pointer(self, big_endian=False):
        if self.cursor + 4 > len(self.doc):
            return
        value = struct.unpack_from('>I' if big_endian else '<I', self.doc.data, self.cursor)[0]
        if value <= len(self.doc):
            self.move_to(value)
        else:
            self.message.emit(f'Pointer {value:08X} is outside this file. (EE addresses need the file’s load base.)')

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        def add(text, slot, shortcut=None, enabled=True):
            action = QAction(text, menu)
            if shortcut:
                action.setShortcut(QKeySequence(shortcut))
            action.triggered.connect(slot)
            action.setEnabled(enabled)
            menu.addAction(action)
        editable = not self.doc.readonly
        add('Undo', self.undo, 'Ctrl+Z', editable and bool(self.doc.undo_stack))
        add('Redo', self.redo, 'Ctrl+Y', editable and bool(self.doc.redo_stack))
        menu.addSeparator()
        copy = menu.addMenu('Copy as')
        for text, mode in (('Hex bytes', 'hex'), ('Text', 'text'), ('C array', 'c'), ('Hex with offsets', 'offsets')):
            action = copy.addAction(text)
            action.triggered.connect(lambda _=False, m=mode: self.copy(m))
        add('Paste (overwrite)', lambda: self.paste(False), None, editable)
        add('Paste (insert)', lambda: self.paste(True), None, editable and not self.doc.size_locked)
        add('Fill selection…', self.fill_selection, None, editable and bool(self.selection()))
        menu.addSeparator()
        add('Toggle bookmark', self.toggle_bookmark, 'Ctrl+D')
        add('Follow pointer (u32 LE)', self.follow_pointer)
        add('Go to offset…', self.goto_dialog, 'Ctrl+G')
        add('Select all', lambda: self.select_range(0, len(self.doc)), 'Ctrl+A')
        menu.exec(event.globalPos())
