"""AKI Suite's table layout adapted to Tk, with standard menus instead of ribbons."""
import tkinter as tk
from tkinter import ttk
import tkinter.font as tkfont
from koctool.viewers.hex_document import ENCODINGS


def build_hex_layout(editor):
    e = editor
    if not e.compact:
        e.menubar = tk.Menu(e, tearoff=False)
        menus = {}
        for title in ('File', 'Edit', 'Search', 'View'):
            menus[title] = tk.Menu(e.menubar, tearoff=False)
            e.menubar.add_cascade(label=title, menu=menus[title])
        file_menu = menus['File']
        if e.on_apply:
            file_menu.add_command(label='Save to Archive', command=e.apply, accelerator='Ctrl+S')
        file_menu.add_command(label='Save As…', command=e.save_as, accelerator='Ctrl+Shift+S' if e.on_apply else 'Ctrl+S')
        file_menu.add_command(label='Export Selection…', command=e.export_selection)
        file_menu.add_separator()
        file_menu.add_command(label='Close', command=e.close)
        edit_menu = menus['Edit']
        edit_menu.add_checkbutton(label='Edit Bytes', variable=e.editing, command=e._editing_changed,
                                  state='disabled' if e.readonly else 'normal')
        edit_menu.add_separator()
        for label, command, shortcut in [('Undo', e.undo, 'Ctrl+Z'), ('Redo', e.redo, 'Ctrl+Y'),
                ('Cut', e.cut, 'Ctrl+X'), ('Copy', e.copy_active, 'Ctrl+C'),
                ('Paste Insert', e.paste_insert, 'Ctrl+V'), ('Paste Write', e.paste_write, 'Ctrl+B'),
                ('Delete', e.delete_selection, 'Delete'), ('Select Block', e.select_block, 'Ctrl+E'),
                ('Select All', e.select_all, 'Ctrl+A'),
                ('Replace Bytes…', e.replace_dialog, 'Ctrl+H'), ('Fill Selection…', e.fill, ''),
                ]:
            if label in ('Cut', 'Select Block', 'Replace Bytes…'):
                edit_menu.add_separator()
            edit_menu.add_command(label=label, command=command, accelerator=shortcut)
        for label, command, shortcut in [('Find…', e.focus_search, 'Ctrl+F'), ('Find Next', e.find, 'F3'),
                ('Find Previous', lambda: e.find(True), 'Shift+F3'), ('Go to Offset…', e.goto_dialog, 'Ctrl+G')]:
            menus['Search'].add_command(label=label, command=command, accelerator=shortcut)
        e.winfo_toplevel().configure(menu=e.menubar)

    style = ttk.Style(e)
    style.configure('Hex.Controls.TFrame', background=style.lookup('TFrame','background'))
    style.configure('Hex.Caption.TLabel', font='TkDefaultFont')
    e.view_controls = controls = ttk.Frame(e, padding=(8, 12, 8, 5), style='Hex.Controls.TFrame')
    if not e.compact:
        controls.pack(fill='x')
    for column, (label, variable, values, width) in enumerate([
            ('ROM Offset', e.offset_mode, ['Start at 00000000', 'ROM Offset'], 19),
            ('Offset Base', e.base, ['Hexadecimal', 'Decimal', 'Octal'], 14),
            ('Byte Group Size', e.group, ['1', '2', '4'], 6),
            ('Bytes Per Row', e.row_size, ['4', '8', '16', '24', '32', '64', '128', '256'], 6),
            ('Text Encoding', e.encoding, list(ENCODINGS), 18)]):
        if column:
            ttk.Separator(controls, orient='vertical').pack(side='left', fill='y', padx=9)
        group = ttk.Frame(controls, style='Hex.Controls.TFrame')
        group.pack(side='left', fill='y', padx=2)
        combo = ttk.Combobox(group, textvariable=variable, values=values, state='readonly', width=width)
        combo.pack(pady=(0, 13))
        ttk.Label(group, text=label, anchor='center', style='Hex.Caption.TLabel').pack(fill='x')
        combo.bind('<<ComboboxSelected>>', lambda event: e._layout_changed())
    e.edit_toggle = ttk.Checkbutton(controls, text='Edit bytes', variable=e.editing, command=e._editing_changed)
    if e.readonly:
        e.edit_toggle.state(['disabled'])

    e.search_bar = ttk.Frame(e, padding=(10, 3, 10, 7))
    if e.compact:
        e.search_bar.pack(fill='x')
    ttk.Label(e.search_bar, text='Find').pack(side='left', padx=(0, 4))
    ttk.Combobox(e.search_bar, textvariable=e.search_mode, values=['Hex', 'Text'], state='readonly', width=6).pack(side='left')
    e.search_entry = ttk.Entry(e.search_bar, textvariable=e.search_value)
    e.search_entry.pack(side='left', fill='x', expand=True, padx=5)
    ttk.Button(e.search_bar, text='Previous', width=8, command=lambda: e.find(True)).pack(side='left')
    ttk.Button(e.search_bar, text='Next', width=8, command=e.find).pack(side='left', padx=(4, 0))
    if not e.compact:
        ttk.Button(e.search_bar, text='Close', width=8, command=e.search_bar.pack_forget).pack(side='left', padx=(4, 0))
    e.search_entry.bind('<Return>', lambda event: e.find())
    e.search_entry.bind('<Shift-Return>', lambda event: e.find(True))
    if e.compact:
        encoding_bar = ttk.Frame(e, padding=(10, 0, 10, 4))
        encoding_bar.pack(fill='x')
        ttk.Label(encoding_bar, text='Text encoding').pack(side='left', padx=(0, 6))
        e.preview_encoding = ttk.Combobox(encoding_bar, textvariable=e.encoding,
            values=list(ENCODINGS), state='readonly', width=18)
        e.preview_encoding.pack(side='left')
        e.preview_encoding.bind('<<ComboboxSelected>>', lambda event: e._layout_changed())

    e.hex_font = font = tkfont.Font(e, family='Consolas', size=9)
    e.offset_font = tkfont.Font(e, family='Consolas', size=9, weight='bold', slant='italic')
    e.line_height = font.metrics('linespace')
    e.body_host = body = ttk.Frame(e, padding=(6, 20 if not e.compact else 4, 6, 6))
    body.pack(fill='both', expand=True)
    body.rowconfigure(1, weight=1)
    body.columnconfigure(1, weight=1)
    e.offset_heading = ttk.Label(body, text='OFFSET(H)', anchor='center', padding=(6, 7), foreground='#123047', font=('Segoe UI', 8))
    e.offset_heading.grid(row=0, column=0, sticky='nsew')
    e.header = tk.Text(body, height=1, wrap='none', font=font, bg='#f7f7f7', fg='#123047', relief='flat', padx=3, pady=7)
    e.header.grid(row=0, column=1, sticky='ew')
    e.offset_text = tk.Text(body, wrap='none', font=e.offset_font, relief='flat', padx=12, pady=1,
                           width=8, height=1, bg='white', fg='#123047', cursor='arrow', takefocus=False)
    e.offset_text.grid(row=1, column=0, sticky='ns')
    e.text = tk.Text(body, wrap='none', font=font, relief='flat', padx=3, pady=1,
                     exportselection=False, cursor='xterm', width=1, height=1, fg='#123047')
    e.text.grid(row=1, column=1, sticky='nsew')
    e.scroll = ttk.Scrollbar(body, command=e.scroll_rows)
    e.scroll.grid(row=1, column=2, sticky='ns')
    horizontal = ttk.Scrollbar(body, orient='horizontal', command=e.scroll_x)
    horizontal.grid(row=2, column=1, sticky='ew')
    e.text.configure(xscrollcommand=horizontal.set)
    e.text.tag_configure('stripe', background='#f5f5f5')
    e.offset_text.tag_configure('stripe', background='#f5f5f5')
    e.text.tag_configure('changed', foreground='#d92727', background='#fff0cc')
    e.text.tag_configure('selected', foreground='white', background='#0078d7')
    e.text.tag_configure('decoded_sel', background='#d9ecff')
    e.text.tag_configure('caret', background='#b9d8f6')
    e.text.tag_raise('selected')
    for sequence, command in [('<Button-1>', e.click), ('<B1-Motion>', e.drag), ('<KeyPress>', e.key),
                              ('<MouseWheel>', e.wheel), ('<Button-3>', e.context_menu)]:
        e.text.bind(sequence, command)
    e.offset_text.bind('<MouseWheel>', e.wheel)
    e.offset_text.bind('<Button-1>', e.offset_click)
    e.text.bind('<Configure>', e._schedule_render)
    e.header.configure(state='disabled')
    e.offset_text.configure(state='disabled')

    e.inspector_panel = ttk.Frame(e, padding=(10, 5))
    endian = ttk.Combobox(e.inspector_panel, textvariable=e.endian,
                         values=['Little endian', 'Big endian'], state='readonly', width=13)
    endian.pack(side='left', padx=(0, 10))
    endian.bind('<<ComboboxSelected>>', lambda event: e._status())
    e.inspect_label = ttk.Label(e.inspector_panel, textvariable=e.inspector, anchor='w', wraplength=700)
    e.inspect_label.pack(side='left', fill='x', expand=True)
    e.inspect_label.bind('<Configure>', lambda event: e.inspect_label.configure(wraplength=max(150, event.width-10)))
    e.show_inspector = tk.BooleanVar(e, False)
    if not e.compact:
        menus['View'].add_checkbutton(label='Data Inspector', variable=e.show_inspector, command=e.toggle_inspector)
        menus['View'].add_command(label='Find Bar', command=e.focus_search)
    from koctool.ui.status_bar import StatusBar
    e.footer_fields = [tk.StringVar(e) for _ in range(3)]
    e.footer = StatusBar(e, textvariable=e.footer_fields[0], rightvariable=e.footer_fields[2])
    e.footer.pack(fill='x')
    ttk.Label(e.footer, textvariable=e.footer_fields[1], anchor='w', style='Status.TLabel').pack(side='left', fill='x', expand=True)
    e.status.trace_add('write', e.refresh_footer)
