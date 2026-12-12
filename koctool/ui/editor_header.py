"""Shared heading and session Save/Reset controls for project editors."""
from tkinter import ttk
from koctool.ui.theme import CONTROL_GAP
from koctool.ui.window_layout import window_header


def editor_header(window,title,game_name,save,reset):
    header=window_header(window,title)
    if game_name is not None:ttk.Label(header,textvariable=game_name).pack(side='left',padx=(2*CONTROL_GAP,0))
    reset_button=ttk.Button(header,text='Reset',command=reset,state='disabled',style='Action.TButton');reset_button.pack(side='right')
    save_button=ttk.Button(header,text='Save Changes',command=save,state='disabled',style='Action.TButton');save_button.pack(side='right',padx=(0,CONTROL_GAP))
    return header,save_button,reset_button
