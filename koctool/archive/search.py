"""Search metadata without reading or decompressing archive payloads."""
from koctool.archive.file_ids import parse_file_id
import shlex
import tkinter as tk
from tkinter import ttk


def search_tokens(query):
    try:
        return shlex.split(query.casefold())
    except ValueError:
        return query.casefold().split()


def matches(record, tokens, extension='All types', storage='All storage', changes='All entries'):
    if extension != 'All types' and record['extension'] != extension:
        return False
    if storage != 'All storage' and record['compressed'] != (storage == 'Compressed'):
        return False
    if changes != 'All entries' and record['modified'] != (changes == 'Modified'):
        return False
    return all(token in record['text'] for token in tokens)


class ArchiveSearchMixin:
    def _create_search(self, parent):
        self._filter_job = None
        self._all_rows, self._search_records, self._entries_by_id = [], {}, {}
        self._sort_column, self._sort_reverse = 'File ID', False
        self.search_var = tk.StringVar(self.window)
        self.type_filter = tk.StringVar(self.window, 'All types')
        self.storage_filter = tk.StringVar(self.window, 'All storage')
        self.change_filter = tk.StringVar(self.window, 'All entries')
        bar = ttk.Frame(parent, padding=(0, 0, 0, 5))
        bar.grid(row=0, column=0, columnspan=2, sticky='ew')
        ttk.Label(bar, text='Search').pack(side='left', padx=(0, 4))
        self.search_entry = ttk.Entry(bar, textvariable=self.search_var, width=14)
        self.search_entry.pack(side='left', fill='x', expand=True)
        filters = ttk.Frame(bar)
        filters.pack(side='left', padx=(5, 0), fill='y')
        self.filter_controls = []
        for column, (variable, values) in enumerate((
            (self.type_filter, ['All types']),
            (self.storage_filter, ['All storage', 'Compressed', 'Uncompressed']),
            (self.change_filter, ['All entries', 'Modified', 'Original']))):
            combo = ttk.Combobox(filters, textvariable=variable, values=values, state='readonly', width=14)
            combo.grid(row=0, column=column, sticky='nsew', padx=2)
            filters.columnconfigure(column, weight=1, uniform='filter')
            self.filter_controls.append(combo)
        self.type_combo = self.filter_controls[0]
        clear = ttk.Button(filters, text='Clear', width=14, command=self._clear_filters)
        clear.grid(row=0, column=3, sticky='nsew', padx=2)
        filters.columnconfigure(3, weight=1, uniform='filter')
        self.filter_controls.append(clear)
        for variable in (self.search_var, self.type_filter, self.storage_filter, self.change_filter):
            variable.trace_add('write', self._schedule_filter)
        self.window.bind('<Control-f>', lambda e: (self.search_entry.focus_set(), self.search_entry.selection_range(0, 'end'), 'break')[-1])
        self.search_entry.bind('<Escape>', lambda e: self._clear_filters())
        self.window.bind('<Destroy>', self._search_destroyed, add='+')

    def _search_destroyed(self, event):
        if event.widget is self.window and self._filter_job:
            self.window.after_cancel(self._filter_job)
            self._filter_job = None

    def _clear_filters(self):
        for var, value in ((self.search_var, ''), (self.type_filter, 'All types'),
                           (self.storage_filter, 'All storage'), (self.change_filter, 'All entries')):
            var.set(value)
        self._apply_filters()

    def _schedule_filter(self, *_args):
        if self._filter_job:
            self.window.after_cancel(self._filter_job)
        self._filter_job = self.window.after(120, self._apply_filters)

    def _index_rows(self, row_values=None):
        self._entries_by_id = {entry.index: entry for entry in self.archive_files}
        self._search_records = {}
        types = set()
        columns = list(self.archive_tree['columns'])
        for row in self._all_rows:
            values = row_values[row] if row_values is not None else self.archive_tree.item(row, 'values')
            entry = self._entries_by_id[parse_file_id(values[0])]
            extension = str(values[2]).casefold()
            types.add(extension)
            info = getattr(entry, 'asset_type', None)
            detail = f'{info.family} {info.format} {info.description}' if info else ''
            self._search_records[row] = dict(text=(' '.join(map(str, values)) + ' ' + detail).casefold(),
                extension=extension, compressed=bool(entry.comp_flag), modified=bool(entry.modified),
                values=dict(zip(columns, values)))
        self.type_combo.configure(values=['All types'] + sorted(types))
        if self.type_filter.get() not in self.type_combo['values']:
            self.type_filter.set('All types')
        for column in columns:
            self.archive_tree.heading(column, command=lambda col=column: self._sort_archive(col))
        self._apply_filters()

    def _sort_archive(self, column):
        self._sort_reverse = not self._sort_reverse if column == self._sort_column else False
        self._sort_column = column
        self._apply_filters()

    def _apply_filters(self):
        if self._filter_job:
            self.window.after_cancel(self._filter_job)
            self._filter_job = None
        tokens = search_tokens(self.search_var.get())
        rows = [row for row in self._all_rows if matches(self._search_records[row], tokens,
                self.type_filter.get(), self.storage_filter.get(), self.change_filter.get())]
        numeric = {'File ID', 'Address', 'File Size', 'Size in Archive', 'Flag'}
        def key(row):
            value = str(self._search_records[row]['values'].get(self._sort_column, ''))
            return int(value, 16 if self._sort_column == 'File ID' or value.startswith('0x') else 10) if self._sort_column in numeric else value.casefold()
        rows.sort(key=key, reverse=self._sort_reverse)
        tree = self.archive_tree
        visible = set(rows)
        selected = [row for row in tree.selection() if row in visible]
        tree.selection_set(selected)
        # Tcl detaches hidden rows in one call; no destruction/reinsertion on each keystroke.
        tree.set_children('', *rows)
        self._visible_count = len(rows)
        self._update_status_bar()
        self._refresh_preview()
