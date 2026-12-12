"""Shared availability and unlock-value editor."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import ERROR_FOREGROUND
import tkinter as tk
from tkinter import ttk
from koctool.ui.windows import show_centered
from koctool.ui.availability_choice import AvailabilityChoice

def availability_dialog(parent,*,title,name,current,original,apply,help_text,unlocks,hidden=2,state=None,restore=None):
    window=tk.Toplevel(parent);window.withdraw();window.title(title)
    window.transient(parent);window.resizable(False,False)
    window_header(window,title)
    body=ttk.Frame(window,padding=12);body.pack(fill='both',expand=True)
    ttk.Label(body,text=name,style='Subheading.TLabel').pack(anchor='w',pady=(0,12))
    choice=AvailabilityChoice(body,current=current,original=original,unlocks=unlocks,hidden=hidden,state=state)
    choice.pack(fill='x');window.availability_choice=choice
    ttk.Label(body,text=help_text,wraplength=450,justify='left').pack(fill='x',pady=12)
    error=ttk.Label(body,foreground=ERROR_FOREGROUND,wraplength=450);error.pack(fill='x')
    use_default=[False]
    def defaults():choice.set(original);use_default[0]=True
    def changed():use_default[0]=False
    choice.command=changed
    def commit():
        try:apply(restore if use_default[0] and restore is not None else choice.value())
        except ValueError as exc:error.configure(text=str(exc));return
        window.destroy()
    dialog_actions(window,primary=('Apply',commit),cancel=('Cancel',window.destroy),secondary=(('ISO Defaults',defaults),))
    window.bind('<Escape>',lambda event:window.destroy());window.bind('<Return>',lambda event:commit())
    show_centered(window);window.grab_set();choice.kind.focus_set()
    return window
