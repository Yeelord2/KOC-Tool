"""Saved, serial-validated source discs for the Edit Mode import browser."""
from koctool.ui.window_layout import window_header, dialog_actions
import configparser
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, filedialog, messagebox

from koctool.iso.inventory_reader import GAMES
# Shared with the Qt interface; kept importable from here for the classic UI.
from koctool.projects.app_settings import (read_config, load_default_isos, import_sources,  # noqa: F401
                                           initial_import_source, validate_iso, save_default_isos)


def show_default_isos(parent, config_file):
    window = tk.Toplevel(parent)
    window.withdraw();window.title('Default King of Colosseum ISOs')
    window.transient(parent);window.resizable(True, False)
    window_header(window,'Default ISOs')
    body = ttk.Frame(window, padding=12);body.pack(fill='both', expand=True)
    defaults=load_default_isos(config_file)
    fields = {}
    for row, (serial, (_, title)) in enumerate(GAMES.items()):
        ttk.Label(body, text=title).grid(row=row, column=0, sticky='w', padx=(0,12), pady=4)
        fields[serial] = tk.StringVar(window, defaults.get(serial, ''))
        ttk.Entry(body, textvariable=fields[serial], width=65).grid(row=row, column=1, sticky='ew')
        def browse(serial=serial):
            path = filedialog.askopenfilename(parent=window, title=GAMES[serial][1],
                filetypes=[('ISO images','*.iso'),('All files','*.*')])
            if path:
                try: fields[serial].set(validate_iso(path, serial))
                except (OSError, ValueError) as exc: messagebox.showerror('Default ISO', str(exc), parent=window)
        ttk.Button(body, text='Browse…', command=browse).grid(row=row, column=2, padx=(6,0))
    body.columnconfigure(1, weight=1)
    def save():
        try: save_default_isos(config_file, {s:v.get() for s,v in fields.items()})
        except (OSError, ValueError, configparser.Error) as exc:
            messagebox.showerror('Default ISOs', str(exc), parent=window);return
        window.destroy()
    dialog_actions(window,primary=('Save',save),cancel=('Cancel',window.destroy))
    window.bind('<Escape>',lambda event:window.destroy())
    window.update_idletasks()
    w,h = window.winfo_reqwidth(),window.winfo_reqheight()
    window.geometry(f'{w}x{h}+{max(0,(window.winfo_screenwidth()-w)//2)}+{max(0,(window.winfo_screenheight()-h)//2)}')
    show_centered(window)
    window.deiconify();window.grab_set()
    return window
