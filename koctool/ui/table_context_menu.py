"""Copy table cells/rows; paste only through a registered editor callback."""
import tkinter as tk
from tkinter import messagebox


def column(tree,x=None):
    if x is not None:
        key=tree.identify_column(x)
        if key:return key
    names=tree.cget('columns')
    return next((k for k in ('new','name','text','value','current') if k in names),'#0')


def rows(tree):
    selected=set(tree.selection())
    def walk(parent=''):
        for iid in tree.get_children(parent):
            if iid in selected:yield iid
            yield from walk(iid)
    return tuple(walk())


def cell(tree,iid,key):
    return str(tree.item(iid,'text') if key=='#0' else tree.set(iid,key))


def copy(tree,key=None,whole_rows=False):
    selected=rows(tree)
    if not selected:return
    if whole_rows:
        columns=tree.cget('displaycolumns')
        if columns==('#all',):columns=tree.cget('columns')
        text='\n'.join('\t'.join(cell(tree,iid,c) for c in columns) for iid in selected)
    else:
        getter=getattr(tree,'table_copy_text',None)
        text='\n'.join(str(getter(iid)) if getter else cell(tree,iid,key or column(tree)) for iid in selected)
    tree.clipboard_clear();tree.clipboard_append(text)


def writable(tree,key=None):
    selected=tree.selection();callback=getattr(tree,'table_paste',None)
    if callback is None or len(selected)!=1:return False
    key=key or column(tree)
    # Treeview resolves display columns (#1 etc.) after hiding/reordering columns.
    key=tree.column(key,'id') if key!='#0' else key
    return bool(tree.table_can_paste(selected[0],key))


def paste(tree,key=None):
    key=key or column(tree)
    if not writable(tree,key):return
    key=tree.column(key,'id') if key!='#0' else key
    try:
        text=tree.clipboard_get()
        tree.table_paste(tree.selection()[0],key,text)
    except tk.TclError:return
    except (ValueError,UnicodeError) as exc:
        messagebox.showerror('Paste',str(exc),parent=tree.winfo_toplevel())


def register(tree,callback,can_paste):
    tree.table_paste=callback;tree.table_can_paste=can_paste
    tree.bind('<Control-c>',lambda event:copy(tree) or 'break',add='+')
    tree.bind('<Control-v>',lambda event:paste(tree) or 'break',add='+')


def show(event):
    tree=event.widget
    if tree.winfo_class()!='Treeview':return
    iid=tree.identify_row(event.y)
    if not iid:return 'break'
    if iid not in tree.selection():tree.selection_set(iid)
    tree.focus(iid);tree.focus_set();key=column(tree,event.x)
    menu=getattr(tree,'_table_context_menu',None)
    if menu is None:menu=tree._table_context_menu=tk.Menu(tree,tearoff=False)
    menu.delete(0,'end')
    menu.add_command(label='Copy',command=lambda:copy(tree,key))
    if not getattr(tree,'table_copy_text',None):menu.add_command(label='Copy Row',command=lambda:copy(tree,whole_rows=True))
    try:has_text=bool(tree.clipboard_get())
    except tk.TclError:has_text=False
    menu.add_command(label='Paste',state='normal' if writable(tree,key) and has_text else 'disabled',command=lambda:paste(tree,key))
    try:menu.tk_popup(event.x_root,event.y_root)
    finally:menu.grab_release()
    return 'break'


def copy_names(tree,getter):
    """Copy the underlying part name, independent of its displayed ID."""
    tree.table_copy_text=getter
    tree.bind('<Control-c>',lambda event:copy(tree) or 'break',add='+')
