"""Shared row geometry for values, optional Play/colours, and one Reset."""
from tkinter import ttk


BUTTON_WIDTH=8


def actions(line, *, appearance=False):
    if hasattr(line,'_reset_actions'):return line._reset_actions
    host=ttk.Frame(line)
    probe=ttk.Button(host,text='Reset',width=BUTTON_WIDTH)
    width,height=probe.winfo_reqwidth(),probe.winfo_reqheight();probe.destroy()
    host.configure(width=width if appearance else width*2+6,height=height)
    host.pack_propagate(False)
    if appearance:host.grid(row=0,column=3,sticky='e',padx=(6,0))
    else:host.pack(side='right',padx=(6,0))
    line._reset_actions=host
    return host


def row_control(widget,line):
    widget._reset_row=line


def paired_appearance_rows(parent):
    """Two appearance rows with one Reset centered beside both rows."""
    group=ttk.Frame(parent);group.pack(fill='x',padx=6)
    group.columnconfigure(0,weight=1)
    actions(group,appearance=True).grid_configure(column=1,rowspan=2)
    rows=[]
    for index in range(2):
        line=ttk.Frame(group);line.grid(row=index,column=0,sticky='ew',pady=3)
        line._reset_group=group
        rows.append(line)
    return rows


def table_control(widget,parent,row,column):
    widget._reset_row=parent
    widget._reset_grid=(row,column)
    reserved=getattr(parent,'_reset_columns',set())
    if column not in reserved:
        probe=ttk.Button(parent,text='Reset',width=BUTTON_WIDTH)
        parent.columnconfigure(column,minsize=probe.winfo_reqwidth()+8)
        parent._reset_row_height=probe.winfo_reqheight()+8
        probe.destroy();reserved.add(column);parent._reset_columns=reserved
    current=parent.rowconfigure(row)['minsize']
    parent.rowconfigure(row,minsize=max(current,parent._reset_row_height))
