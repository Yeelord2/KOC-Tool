"""One texture conversion form used by the viewer and conversion tools."""
import tkinter as tk
from tkinter import ttk
from koctool.ui.windows import show_centered
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.ui.theme import WINDOW_PADDING,ERROR_FOREGROUND


def show_texture_settings(parent,png_img,default_mode,default_colors):
    dialog=tk.Toplevel(parent);dialog.withdraw();dialog.title('Texture Conversion Settings')
    dialog.transient(parent.winfo_toplevel());dialog.resizable(True,False)
    window_header(dialog,'Texture Conversion Settings')
    previous=parent.grab_current();result={}
    body=ttk.Frame(dialog,padding=WINDOW_PADDING);body.pack(fill='both',expand=True)
    indexed=png_img.mode=='P'
    used=png_img.getextrema()[1]+1 if indexed and png_img.width and png_img.height else 0
    initial='INDEX4' if indexed and used<=16 else 'INDEX8' if indexed else 'RGBA32'
    mode=tk.StringVar(dialog,initial);colors=tk.IntVar(dialog,32 if initial=='INDEX4' else 256 if indexed else 0)
    texture_type=tk.StringVar(dialog,'UI')
    info=ttk.LabelFrame(body,text='Image Information',padding=WINDOW_PADDING);info.pack(fill='x')
    ttk.Label(info,text=f'Dimensions: {png_img.width} × {png_img.height}').pack(anchor='w')
    labels={'P':'Indexed (Palette)','RGBA':'RGBA (truecolor + alpha)','RGB':'RGB (truecolor)'}
    ttk.Label(info,text='Mode: '+labels.get(png_img.mode,png_img.mode)).pack(anchor='w')
    if indexed:ttk.Label(info,text=f'Palette entries used: {used}').pack(anchor='w')
    for title,variable,options in (
        ('Texture Type',texture_type,(('UI Texture','UI'),('Model Texture','MODEL'))),
        ('Picture Format',mode,(('PSMT4 (4-bit indexed)','INDEX4'),('PSMT8 (8-bit indexed)','INDEX8'),('PSMCT32 (32-bit RGBA)','RGBA32')))):
        section=ttk.LabelFrame(body,text=title,padding=WINDOW_PADDING);section.pack(fill='x',pady=(8,0))
        for label,value in options:ttk.Radiobutton(section,text=label,variable=variable,value=value).pack(anchor='w',pady=2)
    color_frame=ttk.LabelFrame(body,text='Color Count',padding=WINDOW_PADDING);color_frame.pack(fill='x',pady=(8,0))
    ttk.Label(color_frame,text='Colors').pack(side='left',padx=(0,8))
    spin=ttk.Spinbox(color_frame,from_=2,to=256,textvariable=colors,width=10);spin.pack(side='left')
    error=ttk.Label(body,foreground=ERROR_FOREGROUND,wraplength=450);error.pack(fill='x',pady=(8,0))
    def sync(*_):
        value=mode.get();colors.set(0 if value=='RGBA32' else 32 if value=='INDEX4' else 256)
        spin.configure(state='disabled' if indexed or value=='RGBA32' else 'normal')
    mode.trace_add('write',sync);sync()
    def apply():
        try:
            count=colors.get()
            if mode.get()!='RGBA32' and not 2<=count<=256:raise ValueError('Choose 2 to 256 colors.')
        except (ValueError,tk.TclError):error.configure(text='Choose 2 to 256 colors.');return
        result.update(mode=mode.get(),colors=count,width=png_img.width,height=png_img.height,
                      picture_format_byte=1 if texture_type.get()=='MODEL' else 0)
        dialog.destroy()
    dialog_actions(dialog,primary=('Convert',apply),cancel=('Cancel',dialog.destroy))
    dialog.bind('<Escape>',lambda event:dialog.destroy());dialog.protocol('WM_DELETE_WINDOW',dialog.destroy)
    show_centered(dialog);dialog.grab_set();parent.wait_window(dialog)
    if previous is not None and previous.winfo_exists() and previous.winfo_viewable():previous.grab_set()
    return result or None
