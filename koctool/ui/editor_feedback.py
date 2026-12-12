"""Explicit feedback for editor saves that retain changes in the project session."""
from tkinter import messagebox


def unsaved_title(window,pending):
    title=window.title();wanted=title.removesuffix(' *')+(' *' if pending else '')
    if wanted!=title:window.title(wanted)


def confirm_session_save(window):
    messagebox.showinfo('Changes saved',
        'Changes saved in the project session.\n\nUse Save Project to save them to disk.',parent=window)
