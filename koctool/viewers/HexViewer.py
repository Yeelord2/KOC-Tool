"""Virtual hex viewer/editor with the original offset / hex / decoded layout."""
from __future__ import annotations
from koctool.ui.window_layout import window_header
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from koctool.viewers.hex_document import HexDocument, parse_pattern, decoded_cells, ENCODINGS
from koctool.viewers.hex_actions import HexActions


def _decode_chunk_bytes(chunk, enc):
    return decoded_cells(chunk, enc)[0]


def build_initial_render_cache(data, **kwargs):
    # Kept for original callers. Rendering is now bounded by the viewport size.
    return {}


def show_hex_view(*args, **kwargs) -> tk.Toplevel:
    """
    Open a hex viewer window.

    Compatible with multiple KOCTool/ArchiveTool call styles.

    Recognized keyword args:
      data (bytes/bytearray/memoryview), parent (tk.Misc), title (ignored if filename provided),
      filename/name (str), raw (bool), block_hex/block (int), length_hex/length (int)

    Positional mixes supported (common):
      - show_hex_view(data)
      - show_hex_view(data, title="...", parent=...)
      - show_hex_view(parent, filename, data, raw=True, block_hex=..., length_hex=...)
    """
    # Pull kwargs
    parent = kwargs.pop("parent", None)
    raw = kwargs.pop("raw", False)
    filename = kwargs.pop("filename", None) or kwargs.pop("name", None)
    block_hex = kwargs.pop("block_hex", None)
    length_hex = kwargs.pop("length_hex", None)

    if block_hex is None and "block" in kwargs:
        block_hex = kwargs.pop("block")
    if length_hex is None and "length" in kwargs:
        length_hex = kwargs.pop("length")

    data = kwargs.pop("data", None)

    # Some call sites pass title both ways; ignore unless no filename provided.
    title = kwargs.pop("title", "Hex Viewer")

    # Parse positional args
    pos = list(args)

    # Parent may be first positional
    if parent is None and pos and isinstance(pos[0], tk.Misc):
        parent = pos.pop(0)

    # If data not provided, find first bytes-like positional
    if data is None:
        for i, a in enumerate(pos):
            if isinstance(a, (bytes, bytearray, memoryview)):
                data = bytes(a)
                pos.pop(i)
                break

    # If filename not provided, take first string positional
    if filename is None:
        for i, a in enumerate(pos):
            if isinstance(a, str):
                filename = a
                pos.pop(i)
                break

    # If still no data, maybe the remaining positional is data
    if data is None and pos and isinstance(pos[0], (bytes, bytearray, memoryview)):
        data = bytes(pos[0])

    if data is None:
        raise TypeError("show_hex_view requires bytes data (positional or data=...)")

    # Build title per KOCTool requirement when filename known
    if filename:
        title = f"King of Colosseum Tool: Hex Viewer - {filename}" + (" (RAW)" if raw else "")

    return _show_hex_view_impl(
        data=data,
        title=title,
        parent=parent,
        block_hex=block_hex,
        length_hex=length_hex,
        on_apply=kwargs.pop("on_apply", None),
        readonly=kwargs.pop("readonly", False)
    )


def _show_hex_view_impl(*, data, title, parent, block_hex=None, length_hex=None, on_apply=None, readonly=False):
    window = tk.Toplevel(parent)
    window.withdraw()
    window.title(title)
    window_header(window,'Hex Editor')
    width, height = min(720, window.winfo_screenwidth()-60), min(960, window.winfo_screenheight()-100)
    window.geometry(f'{width}x{height}')
    window.minsize(670, 420)
    editor = HexEditor(window, data, title=title, block=block_hex, length=length_hex,
                       on_apply=on_apply, readonly=readonly)
    editor.pack(fill='both', expand=True)
    window.hex_editor = editor
    window.protocol('WM_DELETE_WINDOW', editor.close)
    window.update_idletasks()
    window.geometry(f'+{max(0, (window.winfo_screenwidth() - width) // 2)}+{max(0, (window.winfo_screenheight() - height) // 2)}')
    show_centered(window,maximized=True)
    editor.text.focus_set()
    return window


class HexEditor(HexActions, ttk.Frame):
    def __init__(self, parent, data, *, title='Hex Viewer', block=None, length=None, on_apply=None, readonly=False, compact=False):
        super().__init__(parent)
        self.document = HexDocument(data)
        self.base_title, self.block, self.file_length = title, block, length
        self.on_apply, self.readonly = on_apply, readonly
        self.compact = compact
        self.cursor = self.anchor = self.top_row = 0
        self.has_selection = False
        self.active_pane = 'hex'
        self.annotations = []
        self.nibble = None
        self.render_job = None
        self.page_rows = 32
        self.encoding = tk.StringVar(self, 'Shift-JIS')
        self.base = tk.StringVar(self, 'Hexadecimal')
        self.offset_mode = tk.StringVar(self, 'Start at 00000000')
        self.group = tk.StringVar(self, '4')
        self.row_size = tk.StringVar(self, '16')
        self.endian = tk.StringVar(self, 'Little endian')
        self.editing = tk.BooleanVar(self, False)
        self.search_mode = tk.StringVar(self, 'Hex')
        self.search_value = tk.StringVar(self)
        self.status = tk.StringVar(self)
        self.inspector = tk.StringVar(self)
        self._build()
        self.bind('<Destroy>', self._destroyed, add='+')
        self.render()

    def _build(self):
        from koctool.ui.hex_layout import build_hex_layout
        build_hex_layout(self)

    def focus_search(self):
        if not self.search_bar.winfo_manager():
            self.search_bar.pack(fill='x', before=self.body_host)
        self.search_entry.focus_set()
        self.search_entry.selection_range(0, 'end')

    def toggle_inspector(self):
        if self.show_inspector.get():
            self.inspector_panel.pack(fill='x', before=self.footer)
        else:
            self.inspector_panel.pack_forget()

    def refresh_footer(self, *_args):
        parts = [part.strip() for part in self.status.get().split('|')]
        for i, variable in enumerate(self.footer_fields):
            variable.set(parts[i] if i < len(parts) else '')

    def offset_click(self, event):
        line = int(self.offset_text.index(f'@0,{event.y}').split('.')[0])
        self.move((self.top_row + line - 1) * self.bpr, bool(event.state & 1))
        self.text.focus_set()
        return 'break'

    @property
    def bpr(self):
        return max(4, min(256, int(self.row_size.get())))

    @property
    def selection(self):
        if not self.document.data:
            return 0, 0
        a, b = sorted((self.anchor, self.cursor)) if self.has_selection else (self.cursor, self.cursor)
        return a, b + 1

    def _layout_changed(self):
        self.top_row = self.cursor // self.bpr
        self.nibble = None
        self.render()

    def _editing_changed(self):
        self.nibble = None
        self._status()

    def _schedule_render(self, _event=None):
        if self.render_job is None:
            self.render_job = self.after_idle(self.render)

    def _destroyed(self, event):
        if event.widget is self and self.render_job:
            self.after_cancel(self.render_job)
            self.render_job = None

    def _format_offset(self, value):
        fmt = {'Hexadecimal': 'X', 'Decimal': 'd', 'Octal': 'o'}[self.base.get()]
        prefix = (self.block or 0) if self.offset_mode.get() == 'ROM Offset' else 0
        return format(value + prefix, fmt).zfill(max(8, len(format(max(0, len(self.document.data) - 1) + prefix, fmt))))

    def render(self):
        self.render_job = None
        data, bpr, group = self.document.data, self.bpr, int(self.group.get())
        self.page_rows = max(1, (self.text.winfo_height() - 4) // self.line_height)
        rows = max(1, (len(data) + bpr - 1) // bpr)
        self.top_row = max(0, min(self.top_row, max(0, rows - self.page_rows)))
        self.hex_start = 0
        self.byte_columns = [i * 2 + i // group for i in range(bpr)]
        hex_width = self.byte_columns[-1] + 2
        self.dec_start = self.hex_start + hex_width + 3
        fmt = {'Hexadecimal': '02X', 'Decimal': '02d', 'Octal': '02o'}[self.base.get()]
        header = ' '.join(format(j, fmt).ljust(min(group, bpr-j)*2) for j in range(0, bpr, group)) + '   DECODED TEXT'
        self.header.configure(state='normal')
        self.header.delete('1.0', 'end')
        self.header.insert('1.0', header)
        self.header.configure(state='disabled')
        self.offset_heading.configure(text={'Hexadecimal': 'OFFSET(H)', 'Decimal': 'OFFSET(D)', 'Octal': 'OFFSET(O)'}[self.base.get()])
        self.offset_text.configure(state='normal', width=len(self._format_offset(0)))
        self.offset_text.delete('1.0', 'end')
        xview = self.text.xview()[0]
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        self.line_spans = {}
        a, b = self.selection
        for line, row in enumerate(range(self.top_row, min(rows, self.top_row + self.page_rows + 1)), 1):
            offset = row * bpr
            chunk = data[offset:offset + bpr]
            hex_part = ' '.join(bytes(chunk[i:i + group]).hex().upper() for i in range(0, len(chunk), group))
            decoded, spans = decoded_cells(chunk, self.encoding.get())
            self.line_spans[line] = spans
            self.offset_text.insert('end', self._format_offset(offset) + '\n')
            self.text.insert('end', hex_part.ljust(hex_width) + '   ' + decoded + '\n')
            if row % 2:
                self.text.tag_add('stripe', f'{line}.0', f'{line+1}.0')
                self.offset_text.tag_add('stripe', f'{line}.0', f'{line+1}.0')
            self._render_annotations(line, offset, len(chunk), spans)
            for i, byte in enumerate(chunk):
                pos = self.hex_start + self.byte_columns[i]
                tag = 'selected' if self.has_selection and a <= offset + i < b else 'caret' if offset + i == self.cursor else 'changed' if offset + i >= len(self.document.original) or byte != self.document.original[offset + i] else None
                if tag:
                    self.text.tag_add(tag, f'{line}.{pos}', f'{line}.{pos + 2}')
                    if tag == 'selected' and i + 1 < len(chunk) and a <= offset+i+1 < b:
                        self.text.tag_add(tag, f'{line}.{pos+2}', f'{line}.{self.byte_columns[i+1]}')
            for index, (start, end) in enumerate(spans):
                if self.has_selection and offset + start < b and offset + end > a:
                    self.text.tag_add('decoded_sel', f'{line}.{self.dec_start + index}', f'{line}.{self.dec_start + index + 1}')
        self.text.configure(state='disabled')
        self.offset_text.configure(state='disabled')
        self.scroll.set(self.top_row / rows, min(1, (self.top_row + self.page_rows) / rows))
        self.scroll_x('moveto', xview)
        self._status()

    def _status(self):
        a, b = self.selection
        fmt, unit = {'Hexadecimal': ('X', 'H'), 'Decimal': ('d', 'D'), 'Octal': ('o', 'O')}[self.base.get()]
        prefix = (self.block or 0) if self.offset_mode.get() == 'ROM Offset' else 0
        block = f'{a+prefix:{fmt}}-{b-1+prefix:{fmt}}' if self.has_selection else ''
        length = b-a if self.has_selection else len(self.document.data)
        self.status.set(f'OFFSET({unit}): {self.cursor+prefix:{fmt}} | BLOCK({unit}): {block} | LENGTH({unit}): {length:{fmt}}')
        self.inspector.set(self.document.inspect(self.cursor, self.endian.get()) or 'Empty file')
        if self.compact:
            self.status.set(f'0x{self.cursor:X} | {b-a if self.has_selection else len(self.document.data):,} bytes')
        else:
            self.winfo_toplevel().title(self.base_title + (' *' if self.document.dirty else ''))

    def scroll_x(self, *args):
        self.text.xview(*args)
        self.header.xview(*args)

    def scroll_rows(self, action, value, unit=None):
        rows = max(1, (len(self.document.data) + self.bpr - 1) // self.bpr)
        if action == 'moveto':
            self.top_row = int(float(value) * rows)
        else:
            self.top_row += int(value) * (max(1, self.page_rows - 1) if unit == 'pages' else 1)
        self.render()

    def wheel(self, event):
        self.top_row -= (1 if event.delta > 0 else -1) * 3
        self.render()
        return 'break'

    def _event_offset(self, event):
        line, col = map(int, self.text.index(f'@{max(0, event.x)},{max(0, event.y)}').split('.'))
        if col >= self.dec_start:
            spans = self.line_spans.get(line, [])
            byte = spans[min(len(spans) - 1, col - self.dec_start)][0] if spans else 0
        else:
            byte = max(0, min(self.bpr - 1, next((i - 1 for i, start in enumerate(self.byte_columns) if col - self.hex_start < start), self.bpr - 1)))
        return max(0, min(len(self.document.data) - 1, (self.top_row + line - 1) * self.bpr + byte))

    def _decoded_end(self, event, offset):
        line, col = map(int, self.text.index(f'@{max(0, event.x)},{max(0, event.y)}').split('.'))
        spans = self.line_spans.get(line, [])
        if col >= self.dec_start and spans:
            start, end = spans[min(len(spans) - 1, col - self.dec_start)]
            return min(len(self.document.data) - 1, offset + end - start - 1)
        return offset

    def click(self, event):
        column = int(self.text.index(f'@{event.x},{event.y}').split('.')[1])
        self.active_pane = 'decoded' if column >= self.dec_start else 'hex'
        self.text.focus_set()
        self.nibble = None
        offset = self._event_offset(event)
        if event.state & 1:
            self.has_selection = True
        else:
            self.anchor, self.has_selection = offset, False
        self.cursor = self._decoded_end(event, offset)
        self.has_selection = self.has_selection or self.cursor != offset
        self.render()
        return 'break'

    def drag(self, event):
        if event.y < 0:
            self.top_row = max(0, self.top_row - 1)
        elif event.y >= self.text.winfo_height():
            self.top_row += 1
        self.cursor = self._event_offset(event)
        if self.cursor >= self.anchor:
            self.cursor = self._decoded_end(event, self.cursor)
        self.has_selection = True
        self.render()
        return 'break'

    def move(self, offset, extend=False):
        self.cursor = max(0, min(len(self.document.data) - 1, offset))
        self.has_selection = extend
        if not extend:
            self.anchor = self.cursor
        row = self.cursor // self.bpr
        if row < self.top_row or row >= self.top_row + self.page_rows:
            self.top_row = max(0, row - self.page_rows // 2)
        self.nibble = None
        self.render()

    def key(self, event):
        ctrl, shift = bool(event.state & 4), bool(event.state & 1)
        key = event.keysym.lower()
        if ctrl:
            actions = {'a': self.select_all, 'c': self.copy_active, 'v': self.paste_insert, 'b': self.paste_write,
                       'x': self.cut, 'e': self.select_block, 'z': self.undo, 'y': self.redo,
                       's': self.save_as if shift or not self.on_apply else self.apply, 'g': self.goto_dialog, 'f': self.focus_search, 'h': self.replace_dialog}
            if key in actions:
                actions[key]()
                return 'break'
        if key == 'f3':
            self.find(shift)
            return 'break'
        movement = {'left': -1, 'right': 1, 'up': -self.bpr, 'down': self.bpr,
                    'prior': -self.bpr * self.page_rows, 'next': self.bpr * self.page_rows}
        if key in movement:
            self.move(self.cursor + movement[key], shift)
        elif key in ('home', 'end'):
            offset = (0 if key == 'home' else len(self.document.data) - 1) if ctrl else (self.cursor // self.bpr * self.bpr + (0 if key == 'home' else self.bpr - 1))
            self.move(offset, shift)
        elif key == 'escape':
            self.has_selection, self.nibble = False, None
            self.render()
        elif key == 'delete':
            self.delete_selection()
        elif not ctrl and self.active_pane == 'decoded' and self.editing.get() and not self.readonly and event.char and event.char.isprintable():
            try:
                value = event.char.encode(ENCODINGS[self.encoding.get()])
                start = self.selection[0]
                if self._replace_bytes(start, min(len(value), len(self.document.data)-start), value):
                    self.move(start+len(value))
            except UnicodeError as exc:
                self.status.set(str(exc))
        elif not ctrl and self.editing.get() and not self.readonly and len(event.char) == 1 and event.char in '0123456789abcdefABCDEF':
            if self.nibble is None:
                self.nibble = event.char.upper()
                self._status()
            else:
                value, self.nibble = bytes.fromhex(self.nibble + event.char), None
                self._overwrite(self.cursor, value)
                self.move(self.cursor + 1)
        return 'break'

    def select_all(self):
        self.anchor, self.cursor, self.has_selection = 0, max(0, len(self.document.data) - 1), True
        self.render()

    def copy(self, style='spaces'):
        a, b = self.selection
        data = self.document.data[a:b]
        if style == 'offsets':
            value = '\n'.join(f'{a + i:08X}  ' + bytes(data[i:i + self.bpr]).hex(' ').upper() for i in range(0, len(data), self.bpr))
        elif style == 'text':
            value = bytes(data).decode(ENCODINGS[self.encoding.get()], errors='replace')
        else:
            value = data.hex(' ' if style == 'spaces' else '').upper() if style == 'spaces' else data.hex().upper()
        self.clipboard_clear()
        self.clipboard_append(value)

    def _allow_edit(self):
        if not self.editing.get() or self.readonly:
            self.status.set('Enable Edit → Edit Bytes to change data.')
            return False
        return True

    def _overwrite(self, offset, value):
        if not self._allow_edit():
            return False
        try:
            self.document.overwrite(offset, value)
            self.render()
            return True
        except ValueError as exc:
            messagebox.showerror('Hex edit', str(exc), parent=self.winfo_toplevel())
            return False

    def paste(self):
        if not self._allow_edit():
            return
        try:
            value = parse_pattern(self.clipboard_get())
            a, b = self.selection
            if self.has_selection and len(value) != b - a:
                raise ValueError('The pasted bytes must match the selected length. Clear the selection to overwrite from the cursor.')
            if self._overwrite(a, value):
                self.move(a + len(value))
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror('Paste hex', str(exc), parent=self.winfo_toplevel())

    def undo(self):
        if self._allow_edit():
            offset = self.document.undo()
            if offset is not None:
                if self.document.revision in getattr(self, '_annotation_revisions', {}):
                    self.annotations = [dict(mark) for mark in self._annotation_revisions[self.document.revision]]
                self.move(offset)
                self._refresh_annotations()

    def redo(self):
        if self._allow_edit():
            offset = self.document.redo()
            if offset is not None:
                if self.document.revision in getattr(self, '_annotation_revisions', {}):
                    self.annotations = [dict(mark) for mark in self._annotation_revisions[self.document.revision]]
                self.move(offset)
                self._refresh_annotations()

    def goto_dialog(self):
        value = simpledialog.askstring('Go to offset', 'Offset (0x prefix for hex; otherwise the selected base):', parent=self.winfo_toplevel())
        if value is None:
            return
        try:
            offset = int(value, 0 if value.lower().startswith(('0x', '0o')) else {'Hexadecimal': 16, 'Decimal': 10, 'Octal': 8}[self.base.get()])
            if self.offset_mode.get() == 'ROM Offset':
                offset -= self.block or 0
            if not 0 <= offset < len(self.document.data):
                raise ValueError('Offset is outside this file.')
            self.move(offset)
        except ValueError as exc:
            messagebox.showerror('Go to offset', str(exc), parent=self.winfo_toplevel())

    def find(self, backwards=False):
        try:
            pattern = parse_pattern(self.search_value.get(), self.search_mode.get(), self.encoding.get())
            start = self.selection[0] if backwards else self.selection[0] + 1 if self.has_selection else self.cursor
            found = self.document.find(pattern, start, backwards)
            if found < 0:
                self.status.set('No match found.')
                return
            self.move(found)
            self.anchor, self.cursor, self.has_selection = found, found + len(pattern) - 1, True
            self.render()
        except (ValueError, UnicodeError) as exc:
            self.status.set(str(exc))

    def replace_dialog(self):
        if not self._allow_edit():
            return
        a, b = self.selection
        value = simpledialog.askstring('Replace bytes', f'Overwrite {b-a} selected byte(s) at 0x{a:X}. Enter hex bytes:', parent=self.winfo_toplevel())
        if value is None:
            return
        try:
            replacement = parse_pattern(value)
            if self.has_selection and len(replacement) != b - a:
                raise ValueError('Replacement length must equal the selected byte count.')
            self._overwrite(a, replacement)
        except ValueError as exc:
            messagebox.showerror('Replace bytes', str(exc), parent=self.winfo_toplevel())

    def fill(self):
        if not self._allow_edit():
            return
        value = simpledialog.askstring('Fill selection', 'Byte value (00–FF):', parent=self.winfo_toplevel())
        if value is None:
            return
        try:
            byte = parse_pattern(value)
            if len(byte) != 1:
                raise ValueError('Enter exactly one byte.')
            a, b = self.selection
            self._overwrite(a, byte * (b - a))
        except ValueError as exc:
            messagebox.showerror('Fill selection', str(exc), parent=self.winfo_toplevel())

    def context_menu(self, event):
        menu = self._build_context_menu(event)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
            menu.destroy()
        return 'break'

    def _write(self, data, title):
        path = filedialog.asksaveasfilename(parent=self.winfo_toplevel(), title=title,
                                           defaultextension='.bin', filetypes=[('Binary file', '*.bin'), ('All files', '*.*')])
        if not path:
            return False
        try:
            from koctool.codecs.koc_assets import _write_converted_file
            _write_converted_file(Path(path), bytes(data))
            messagebox.showinfo('File saved',f'Edited bytes saved to:\n{path}',parent=self.winfo_toplevel())
            return True
        except OSError as exc:
            messagebox.showerror('Save bytes', str(exc), parent=self.winfo_toplevel())
            return False

    def save_as(self):
        if self._write(self.document.data, 'Save edited bytes as'):
            self.document.mark_saved()
            self._status()

    def export_selection(self):
        a, b = self.selection
        self._write(self.document.data[a:b], 'Export selected bytes')

    def apply(self):
        if self.on_apply:
            try:
                # The archive owns validation, compression, staging and any disk write.
                self.on_apply(bytes(self.document.data))
            except Exception as exc:
                messagebox.showerror('Apply hex edit', str(exc), parent=self.winfo_toplevel())

    def close(self):
        if self.document.dirty:
            answer = messagebox.askyesnocancel('Unsaved hex edits', 'Export edited bytes before closing?', parent=self.winfo_toplevel())
            if answer is None:
                return
            if answer and not self._write(self.document.data, 'Save edited bytes as'):
                return
        self.winfo_toplevel().destroy()

