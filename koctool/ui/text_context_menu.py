"""Shared editing menu for native text controls, including read-only fields."""
import tkinter as tk


TEXT_CLASSES = {'Entry', 'TEntry', 'Text', 'Spinbox', 'TSpinbox', 'TCombobox'}


def install(root):
    if getattr(root, '_koc_text_menu', None) is not None:
        return
    menu = tk.Menu(root, tearoff=False)
    root._koc_text_menu = menu

    def show(event):
        widget = event.widget
        if widget.winfo_class()=='Treeview':
            # Archive and other specialised tables own their context menus.
            if widget.bind('<Button-3>'):return
            from .table_context_menu import show as show_table
            return show_table(event)
        if widget.winfo_class() not in TEXT_CLASSES:
            return
        try:
            state = str(widget.cget('state'))
            writable = state not in ('disabled', 'readonly')
            selected = bool(widget.tag_ranges('sel')) if isinstance(widget, tk.Text) else bool(widget.selection_present())
            try:
                paste = bool(root.clipboard_get())
            except tk.TclError:
                paste = False
            widget.focus_set()
            menu.delete(0, 'end')
            for label, enabled in (('Copy', selected), ('Cut', selected and writable), ('Paste', paste and writable)):
                menu.add_command(label=label, state='normal' if enabled else 'disabled',
                                 command=lambda action=label: widget.event_generate('<<' + action + '>>'))
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()
            return 'break'
        except tk.TclError:
            return

    root.bind_all('<Button-3>', show, add='+')
