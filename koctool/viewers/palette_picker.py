"""Native palette chips with a colour grid and a separate shade row."""
import tkinter as tk
from tkinter import ttk
from koctool.model.edit_palettes import hsv_rgb
import struct


def palette_dimensions(assets,kind):
    return (10,1) if kind=='opacity' else assets.palette_engine.dimensions(kind)


def opacity_level(assets,value):
    return assets.palette_engine.exe[0x2A93A8+value]


def chip_rgb(assets,kind,value,base=False):
    engine=assets.palette_engine;colour,shade=value&255,value>>8
    if engine.modern:
        if kind=='eyes':
            return struct.unpack_from('<3i',assets.text.read(1450),(47+colour)*44+4)
        # EE 15995C–159A50 draws the main chips through the same HSV tables
        # as the shade row, using shade index 6. file1450's RGB rows are an
        # older ordering and are only used directly for eyes by this menu.
        if base:value=colour|(6<<8)
        # Skin swatches use the applied native ramp, matching the model's
        # skin rather than the generic HSV fabric-chip formula.
        if kind=='skin':return tuple(engine.ramp('skin',value)[256:259])
        h,s,v,_=engine.delta(kind,value)
        if kind=='fabric':s+=50;v+=150
        else:
            # EE 159530: hair's nine base offsets are selected by a jump table.
            target=struct.unpack_from('<I',engine.exe,0x2AB280+colour*4)[0]
            if target==0x159558:s+=30;v+=30
            elif target==0x159570:s+=150;v+=140
            elif target==0x159590:h+=24;s+=120;v+=120
            elif target==0x1595A8:h+=16;s+=120;v+=120
        return hsv_rgb(h,s,v)
    # Legacy files contain complete CLUTs instead of II's HSV chip table.
    ramp=engine.ramp(kind,value)
    index={'skin':64,'hair':16,'fabric':16,'eyes':32}[kind]
    return tuple(ramp[index*4:index*4+3])


def colour_hex(rgb):return '#'+''.join(f'{max(0,min(255,c)):02x}' for c in rgb)


def opacity_preview(canvas,x,y,width,height,rgb,alpha):
    """Composite the lens colour over the current background, with PS2 alpha."""
    background=tuple(c//257 for c in canvas.winfo_rgb(canvas.cget('background')))
    colour=colour_hex(tuple(round((c*alpha+b*(128-alpha))/128) for c,b in zip(rgb,background)))
    canvas.delete('opacity-preview')
    canvas.create_rectangle(x,y,x+width,y+height,fill=colour,outline='',tags=('opacity-preview','swatch'))


class OpacityButton(tk.Canvas):
    def __init__(self,parent,rgb,alpha,command):
        super().__init__(parent,width=26,height=21,bd=0,highlightthickness=0,
                         relief='flat',takefocus=True,cursor='hand2')
        self.command=command
        opacity_preview(self,0,0,26,21,rgb,alpha)
        self.bind('<Button-1>',self._choose);self.bind('<space>',self._choose)

    def _choose(self,event):
        self.focus_set();self.invoke();return 'break'

    def invoke(self):return self.command()


class PaletteChip(tk.Canvas):
    def __init__(self,parent,assets,kind,label,value,command,default=None,opacity_colour=None,default_label='Default',default_action='accept'):
        super().__init__(parent,width=19,height=19,bd=0,highlightthickness=1,highlightbackground='#888',takefocus=True,cursor='hand2')
        self.assets,self.kind,self.label,self.command=assets,kind,label,command
        self.default,self.opacity_colour=default,opacity_colour
        self.default_label=default_label;self.default_action=default_action
        from koctool.viewers.ArchivePreview import Tooltip
        self.tooltip=Tooltip(self,label)
        self.value=None;self.rgb=None;self.enabled=True;self.popup=None
        self.rect=self.create_rectangle(0,0,21,21,outline='',tags='swatch')
        self.set(value)
        self.bind('<Button-1>',self.open);self.bind('<Return>',self.open);self.bind('<space>',self.open)
        # Notebook focus restoration must not open a hover tooltip.
        self.bind('<FocusOut>',self.tooltip.hide,add='+')
        self.bind('<Destroy>',lambda e:self.popup.destroy() if e.widget is self and self.popup and self.popup.winfo_exists() else None,add='+')

    def set(self,value):
        rgb=self.opacity_colour() if self.kind=='opacity' else chip_rgb(self.assets,self.kind,value)
        if value==self.value and rgb==self.rgb:return
        self.value,self.rgb=value,rgb
        if self.kind=='opacity':
            self.itemconfigure(self.rect,state='hidden')
            opacity_preview(self,0,0,21,21,rgb,opacity_level(self.assets,value))
        else:self.itemconfigure(self.rect,fill=colour_hex(rgb))

    def set_enabled(self,enabled):
        if enabled==self.enabled:return
        self.enabled=enabled;self.configure(cursor='hand2' if enabled else '',takefocus=enabled)
        self.itemconfigure('swatch',stipple='' if enabled else 'gray50')

    def open(self,event=None):
        if not self.enabled:return
        self.tooltip.hide()
        if self.popup and self.popup.winfo_exists():self.popup.lift();return
        if self.command(self.value,'begin') is False:return
        popup=tk.Toplevel(self);popup.withdraw();self.popup=popup;popup.title(self.label);popup.transient(self.winfo_toplevel());popup.resizable(False,False)
        body=ttk.Frame(popup,padding=12);body.pack(fill='both',expand=True)
        ttk.Label(body,text=self.label,font=('Segoe UI',11,'bold')).pack(anchor='w',pady=(0,8))
        colours,shades=palette_dimensions(self.assets,self.kind)
        self.pending=self.value;self.pending_default=False;grid=ttk.Frame(body);grid.pack(anchor='w');self.colour_boxes=[]
        def square(parent,rgb,command):
            box=tk.Button(parent,width=3,height=1,bg=colour_hex(rgb),activebackground=colour_hex(rgb),relief='flat',bd=0,
                          highlightthickness=0,command=command,takefocus=True)
            return box
        def place_choice(box,row,column):
            # Native Windows buttons do not paint highlightbackground reliably.
            # A separate frame keeps the selection border visible and its size fixed.
            box.pack(padx=3,pady=3)
            box.master.grid(row=row,column=column,padx=2,pady=2)
        def choose_colour(n):
            self.pending_default=False;self.pending=n|(self.pending&0xff00);refresh();self.command(self.pending,'preview')
        for n in range(colours):
            command=lambda n=n:choose_colour(n)
            border=tk.Frame(grid,bd=0,highlightthickness=0)
            if self.kind=='opacity':box=OpacityButton(border,self.opacity_colour(),opacity_level(self.assets,n),command)
            else:box=square(border,chip_rgb(self.assets,self.kind,n,base=True),command)
            place_choice(box,n//10,n%10);self.colour_boxes.append(box)
            if self.kind=='opacity':
                ttk.Label(grid,text=f'{opacity_level(self.assets,n)*100//128}%',anchor='center').grid(row=1,column=n)
        self.shade_boxes=[]
        if self.kind!='opacity':
            ttk.Label(body,text='Shade').pack(anchor='w',pady=(12,4))
            shade_host=ttk.Frame(body);shade_host.pack(anchor='w')
            def choose_shade(n):self.pending_default=False;self.pending=(self.pending&255)|(n<<8);refresh();self.command(self.pending,'preview')
            for n in range(shades):
                border=tk.Frame(shade_host,bd=0,highlightthickness=0)
                box=square(border,(0,0,0),lambda n=n:choose_shade(n));place_choice(box,0,n);self.shade_boxes.append(box)
                ttk.Label(shade_host,text=str(n+1),anchor='center').grid(row=1,column=n)
        def refresh():
            background=ttk.Style(body).lookup('TFrame','background')
            def border(box,selected):
                colour='#1687ef' if selected else background
                box.master.configure(background=colour)
            for n,box in enumerate(self.colour_boxes):border(box,n==self.pending&255)
            for n,box in enumerate(self.shade_boxes):
                rgb=colour_hex(chip_rgb(self.assets,self.kind,(self.pending&255)|(n<<8)))
                box.configure(bg=rgb,activebackground=rgb);border(box,n==self.pending>>8)
            from koctool.ui.editor_feedback import unsaved_title
            unsaved_title(popup,self.pending!=self.value)
        def accept():
            value=self.pending;popup.destroy()
            self.command(value,self.default_action if self.pending_default else 'accept')
        def cancel():
            popup.destroy();self.command(self.pending,'cancel')
        buttons=ttk.Frame(body);buttons.pack(fill='x',pady=(12,0))
        def reset_default():
            self.pending=self.default();self.pending_default=True
            refresh();self.command(self.pending,'preview')
        if self.default:ttk.Button(buttons,text=self.default_label,command=reset_default).pack(side='left')
        ttk.Button(buttons,text='Cancel',command=cancel).pack(side='right')
        ttk.Button(buttons,text='OK',command=accept).pack(side='right',padx=6)
        popup.protocol('WM_DELETE_WINDOW',cancel)
        popup.bind('<Escape>',lambda e:cancel());popup.bind('<Return>',lambda e:accept())
        from koctool.ui.windows import show_centered
        refresh();show_centered(popup);popup.grab_set();self.colour_boxes[self.value&255].focus_set()
        return popup
