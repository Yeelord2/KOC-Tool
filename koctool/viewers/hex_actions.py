"""AKI Suite-style hex actions, selection marks and offset navigation."""
from koctool.ui.window_layout import window_header, dialog_actions
import re
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, messagebox, colorchooser
from koctool.viewers.hex_document import ENCODINGS

HIGHLIGHT_COLOURS = dict(Yellow='#fff1a8', Green='#bdebc3', Red='#ffc4c4', Blue='#d9ecff',
                         Orange='#ffd5a3', Cyan='#bdeff2', Purple='#d8c8ff', Pink='#ffcce5')


class HexActions:
    def _build_context_menu(self, event=None):
        menu = tk.Menu(self, tearoff=False)
        selected = self.has_selection and bool(self.document.data)
        editable = not self.readonly and self.editing.get()
        if event is not None:
            column = int(self.text.index(f'@{event.x},{event.y}').split('.')[1])
            self.active_pane = 'decoded' if column >= self.dec_start else 'hex'
        def action(label, command, shortcut='', enabled=True):
            menu.add_command(label=label, command=command, accelerator=shortcut,
                             state='normal' if enabled else 'disabled')
        action('Undo', self.undo, 'Ctrl+Z', editable and bool(self.document.undo_stack))
        menu.add_separator()
        action('Cut', self.cut, 'Ctrl+X', editable and selected)
        action('Copy', self.copy_active, 'Ctrl+C', selected)
        action('Paste Insert', self.paste_insert, 'Ctrl+V', editable)
        action('Paste Write', self.paste_write, 'Ctrl+B', editable)
        action('Delete', self.delete_selection, 'Delete', editable and selected)
        menu.add_separator()
        if editable:
            action('Fill Selection', self.fill, enabled=selected)
            menu.add_separator()
        action('Select Block', self.select_block, 'Ctrl+E', bool(self.document.data))
        action('Select All', self.select_all, 'Ctrl+A', bool(self.document.data))
        return menu

    def copy_active(self):
        self.copy('text' if self.active_pane == 'decoded' else 'compact')

    def _clipboard_bytes(self):
        text = self.clipboard_get()
        if self.active_pane == 'decoded':
            value = text.encode(ENCODINGS[self.encoding.get()])
        else:
            lines = [line.split(':', 1)[-1] for line in text.splitlines()]
            compact = re.sub(r'(?i)0x', '', ' '.join(lines))
            compact = re.sub(r'[\s,;:_-]+', '', compact)
            if not compact or len(compact) % 2 or not re.fullmatch(r'[0-9A-Fa-f]+', compact):
                raise ValueError('The clipboard does not contain complete hexadecimal bytes.')
            value = bytes.fromhex(compact)
        if not value:
            raise ValueError('The clipboard is empty.')
        return value

    def _replace_bytes(self, start, removed, value):
        if not self._allow_edit():
            return False
        before_revision = self.document.revision
        marks = [dict(mark) for mark in self.annotations]
        self.document.replace(start, removed, value)
        if len(value) != removed:
            shifted = []
            for mark in self.annotations:
                mark = dict(mark)
                if mark['start'] >= start + removed:
                    mark['start'] += len(value) - removed
                    mark['end'] += len(value) - removed
                elif mark['end'] > start:
                    continue
                shifted.append(mark)
            self.annotations = shifted
            history = getattr(self, '_annotation_revisions', {})
            history[before_revision] = marks
            history[self.document.revision] = [dict(mark) for mark in shifted]
            self._annotation_revisions = history
        self.move(min(start, max(0, len(self.document.data)-1)))
        self._refresh_annotations()
        return True

    def paste_insert(self):
        self._paste_bytes(True)

    def paste_write(self):
        self._paste_bytes(False)

    def _paste_bytes(self, insert):
        if not self._allow_edit():
            return
        try:
            value = self._clipboard_bytes()
            start = self.selection[0]
            removed = 0 if insert else min(len(value), len(self.document.data)-start)
            if self._replace_bytes(start, removed, value):
                self.anchor, self.cursor, self.has_selection = start, start+len(value)-1, True
                self.render()
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror('Paste bytes', str(exc), parent=self.winfo_toplevel())

    def delete_selection(self):
        if self.document.data and self._allow_edit():
            a, b = self.selection
            self._replace_bytes(a, b-a, b'')

    def cut(self):
        if self.has_selection and self._allow_edit():
            self.copy_active()
            self.delete_selection()

    def select_block(self):
        a, b = self.selection
        window = tk.Toplevel(self)
        window.withdraw()
        window.title('Select Block')
        window_header(window,'Select Block')
        body=ttk.Frame(window,padding=12);body.pack(fill='both',expand=True)
        window.transient(self.winfo_toplevel())
        start, end = tk.StringVar(window, f'{a:X}'), tk.StringVar(window, f'{max(a,b-1):X}')
        for row, (label, variable) in enumerate([('Start offset (hex)', start), ('End offset (hex, inclusive)', end)]):
            ttk.Label(body, text=label).grid(row=row, column=0, padx=10, pady=8, sticky='w')
            ttk.Entry(body, textvariable=variable, width=20).grid(row=row, column=1, padx=10, pady=8)
        def select():
            try:
                first, last = int(start.get(), 16), int(end.get(), 16)
                if not 0 <= first <= last < len(self.document.data):
                    raise ValueError('The block must be within the file.')
                self.select_range(first, last+1)
                window.destroy()
            except ValueError as exc:
                messagebox.showerror('Select Block', str(exc), parent=window)
        dialog_actions(window,primary=('Select',select),cancel=('Cancel',window.destroy))
        window.bind('<Escape>',lambda event:window.destroy())
        window.bind('<Return>', lambda event: select())
        show_centered(window)
        window.grab_set()

    def select_range(self, start, end):
        if not 0 <= start < end <= len(self.document.data):
            raise ValueError('The selection is outside the file.')
        self.move(start)
        self.anchor, self.cursor, self.has_selection = start, end-1, True
        self.render()

    def goto_selected_offset(self):
        a, b = self.selection
        if self.has_selection and 0 < b-a <= 4:
            self._go_to_pointer(int.from_bytes(self.document.data[a:b], 'big'))

    def _go_to_pointer(self, value):
        prefix = (self.block or 0) if self.offset_mode.get() == 'ROM Offset' else 0
        target = value - prefix
        if not 0 <= target < len(self.document.data):
            messagebox.showerror('Go to Offset', f'Offset 0x{value:X} is outside this file.', parent=self.winfo_toplevel())
            return
        self.move(target)

    def custom_mark(self, as_offset=False):
        colour = colorchooser.askcolor(parent=self.winfo_toplevel(), title='Custom Colour')[1]
        if colour:
            self.mark_selection(colour, as_offset)

    def mark_selection(self, colour, as_offset=False):
        a, b = self.selection
        if not self.has_selection or not b-a or as_offset and b-a > 4:
            return
        self.annotations = [m for m in self.annotations if (m['start'], m['end'], m['offset']) != (a, b, as_offset)]
        self.annotations.append(dict(start=a, end=b, colour=colour, offset=as_offset))
        self.render()
        if as_offset:
            self.show_annotations()
        self._refresh_annotations()

    def _render_annotations(self, line, offset, length, spans):
        for index, mark in enumerate(self.annotations):
            start, end = max(offset, mark['start']), min(offset+length, mark['end'])
            if start >= end:
                continue
            tag = f'mark{index}'
            self.text.tag_configure(tag, background=mark['colour'], underline=mark['offset'])
            self.text.tag_lower(tag, 'changed')
            left, right = self.byte_columns[start-offset], self.byte_columns[end-offset-1]+2
            self.text.tag_add(tag, f'{line}.{left}', f'{line}.{right}')
            for i, (a, b) in enumerate(spans):
                if offset+a < end and offset+b > start:
                    self.text.tag_add(tag, f'{line}.{self.dec_start+i}', f'{line}.{self.dec_start+i+1}')

    def show_annotations(self):
        existing = getattr(self, 'annotations_window', None)
        if existing and existing.winfo_exists():
            existing.lift()
            return
        window = self.annotations_window = tk.Toplevel(self)
        window.withdraw()
        window.title('Offsets and Highlights')
        window_header(window,'Offsets and Highlights')
        window.geometry('600x340')
        window.transient(self.winfo_toplevel())
        tree = self.annotations_tree = ttk.Treeview(window, columns=('Range', 'Type', 'Value'), show='headings', selectmode='browse')
        for column in ('Range', 'Type', 'Value'):
            tree.heading(column, text=column)
            tree.column(column, width=180)
        tree.pack(fill='both', expand=True, padx=8, pady=8)
        def selected():
            return int(tree.selection()[0]) if tree.selection() else None
        def go():
            index = selected()
            if index is not None:
                mark = self.annotations[index]
                if mark['offset']:
                    self._go_to_pointer(int.from_bytes(self.document.data[mark['start']:mark['end']], 'big'))
                else:
                    self.select_range(mark['start'], mark['end'])
        def remove():
            index = selected()
            if index is not None:
                self.annotations.pop(index)
                self._refresh_annotations()
                self.render()
        dialog_actions(window,cancel=('Close',window.destroy),secondary=(('Go to',go),('Remove',remove)))
        window.bind('<Escape>',lambda event:window.destroy())
        tree.bind('<Double-1>', lambda event: go())
        self._refresh_annotations()
        show_centered(window)

    def _refresh_annotations(self):
        tree = getattr(self, 'annotations_tree', None)
        if tree and tree.winfo_exists():
            tree.delete(*tree.get_children())
            for i, mark in enumerate(self.annotations):
                value = self.document.data[mark['start']:mark['end']]
                tree.tag_configure(str(i), background=mark['colour'])
                tree.insert('', 'end', iid=str(i), values=(f'{mark["start"]:X}-{mark["end"]-1:X}',
                    'Offset' if mark['offset'] else 'Highlight', f'0x{int.from_bytes(value,"big"):X}' if mark['offset'] else f'{len(value)} bytes'), tags=(str(i),))
