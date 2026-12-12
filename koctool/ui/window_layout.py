"""Shared window headings and fixed action rows.

Window content remains free to use tables, forms or model viewers. Headings,
spacing and action placement follow the same rules in each of those layouts.
"""
from tkinter import ttk
from koctool.ui.theme import WINDOW_PADDING, CONTROL_GAP, install_theme, action_bar


def window_header(window,title,*,subtitle=None):
    install_theme(window)
    header=ttk.Frame(window,padding=WINDOW_PADDING)
    existing=window.pack_slaves()
    header.pack(fill='x',**({'before':existing[0]} if existing else {}))
    label=ttk.Label(header,text=title.upper(),style='Title.TLabel')
    label.pack(side='left')
    if subtitle is not None:
        ttk.Label(header,text=subtitle).pack(side='left',padx=(2*CONTROL_GAP,0))
    window._koc_header=header
    return header


def dialog_actions(window,*,primary=None,cancel=None,secondary=()):
    """Keep Cancel/Close at the far right, after the main action."""
    bar=action_bar(window)
    buttons={}
    for action in (cancel,primary):
        if action is None:continue
        label,command=action
        button=ttk.Button(bar,text=label,command=command,style='Action.TButton')
        button.pack(side='right',padx=(0,CONTROL_GAP if buttons else 0))
        buttons[label]=button
    for label,command in secondary:
        button=ttk.Button(bar,text=label,command=command,style='Action.TButton')
        button.pack(side='left',padx=(0,CONTROL_GAP));buttons[label]=button
    return bar,buttons
