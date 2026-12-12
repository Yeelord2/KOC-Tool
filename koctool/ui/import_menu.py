"""The shared Import button menu for assets, sounds and promotion logos."""
import tkinter as tk


def show_asset_import(parent, button, from_file, from_iso):
    previous = getattr(parent, '_asset_import_menu', None)
    if previous is not None:
        previous.destroy()
    menu = parent._asset_import_menu = tk.Menu(parent, tearoff=False)
    menu.add_command(label='Asset from File…', command=from_file)
    menu.add_command(label='Asset from ISO…', command=from_iso)
    anchor = button if button is not None else parent
    try:
        menu.tk_popup(anchor.winfo_rootx(), anchor.winfo_rooty() + anchor.winfo_height())
    finally:
        menu.grab_release()
    return menu
