"""Native attire defaults for editing and source/destination comparison."""
import tkinter as tk
from tkinter import ttk, font
from koctool.viewers.palette_picker import PaletteChip


class DefaultColourPreview(ttk.LabelFrame):
    """Compact native colour swatches with optional live pickers."""
    def __init__(self,parent,on_edit=None,*,include_base=False):
        self.on_edit=on_edit;self.include_base=include_base;self.chips={};self.identity=None;self.enabled=True
        super().__init__(parent,text='Default Color Preset',padding=8)
        self.configure(height=font.nametofont('TkDefaultFont',root=parent).metrics('linespace')*3+16)
        self.grid_propagate(False)
        self.values={}
        self.show(None,None)

    def show(self,assets,state):
        if self.on_edit is None:
            entries=default_colour_entries(assets,state)
            self.values={key:value for key,kind,label,value in entries}
            show_colour_swatches(self,assets,entries);return
        from koctool.model.part_colour_transfer import default_colour_fields,menu_colour
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        from koctool.model.part_colour_transfer import import_colour_fields
        fields=import_colour_fields(assets,state) if self.include_base else default_colour_fields(assets,state,include_unset=True)
        self.values={key:value for key,kind,label,value,ref in fields}
        identity=(id(assets),tuple((key,kind,ref) for key,kind,label,value,ref in fields))
        if self.identity!=identity:
            for child in self.winfo_children():child.destroy()
            self.identity=identity;self.chips={}
            if not fields:ttk.Label(self,text='Color N/A').grid(row=0,column=0,sticky='w')
            catalogue=EditTextCatalogue(assets) if fields else None
            for col,(key,kind,label,value,ref) in enumerate(fields):
                row,column=0,col
                ttk.Label(self,text=label).grid(row=row,column=column*2,padx=(0,6))
                chip=PaletteChip(self,assets,kind,'Default '+label,value,
                    lambda v,action,r=ref,k=key,t=kind:self.on_edit(r,k,t,v,action),
                    default=lambda r=ref,t=kind,v=value:menu_colour(assets,catalogue.default(r),t) if r is not None else v,default_label='Restore Original',default_action='restore')
                chip.grid(row=row,column=column*2+1,padx=(0,15));self.chips[key]=chip
        for key,kind,label,value,ref in fields:
            palette_key=f'{state.active}.{key}' if isinstance(key,int) else key
            self.chips[key].assets=assets;self.chips[key].set(state.palettes.get(palette_key,value));self.chips[key].set_enabled(self.enabled)

    def set_enabled(self,enabled):
        self.enabled=enabled
        for chip in self.chips.values():chip.set_enabled(enabled)


def default_colour_entries(assets,state):
    from koctool.model.head_defaults import head_default_colours
    from koctool.model.wrestler_appearance import fabric_default_value
    if state is None:return ()
    if state.active in (0,15):return head_default_colours(assets,state)
    cat=17 if state.active==16 else state.active;index=state.choices.get(cat)
    if cat not in (*range(6,15),17) or index is None:return ()
    p=assets.category(cat)[index]['offset'];data=assets.text.data
    modern=assets.profile=='SLPM_656.02';result=[]
    for ch in (0,1):
        raw=data[p+15+ch]|data[p+20+ch]<<8 if modern else data[p+44+ch]
        valid=(raw&255)<26 and (raw>>8)<10 if modern else 0<=raw<78
        if valid:result.append((ch,'fabric',f'Color {ch+1}',fabric_default_value(assets,raw)))
    return tuple(result)


def show_colour_swatches(frame,assets,entries):
    from koctool.viewers.palette_picker import chip_rgb,colour_hex
    signature=tuple((key,kind,label) for key,kind,label,value in entries)
    if getattr(frame,'_swatch_signature',None)!=signature:
        for child in frame.winfo_children():child.destroy()
        frame._swatch_signature=signature;frame._swatches={}
        if not entries:ttk.Label(frame,text='Color N/A').grid(row=0,column=0,sticky='w')
        for col,(key,kind,label,value) in enumerate(entries):
            ttk.Label(frame,text=label).grid(row=0,column=col*2,padx=(0,6))
            swatch=tk.Canvas(frame,width=19,height=19,bd=0,highlightthickness=1,highlightbackground='#888')
            swatch.grid(row=0,column=col*2+1,padx=(0,15));frame._swatches[key]=swatch
    for key,kind,label,value in entries:
        frame._swatches[key].configure(background=colour_hex(chip_rgb(assets,kind,value)))


class PartDefaultColours:
    def __init__(self,layout,parent):
        self.layout=layout;self.frame=ttk.LabelFrame(parent,text='Default Color Preset',padding=8)
        self.identity=None;self.chips={}
        self.frame.configure(height=font.nametofont('TkDefaultFont',root=parent).metrics('linespace')*3+16)
        self.frame.grid_propagate(False)
        self.frame.pack(side='bottom',fill='x')
        self.unavailable()

    def unavailable(self):
        if self.identity=='unavailable':return
        for child in self.frame.winfo_children():child.destroy()
        self.frame._swatch_signature=None
        self.identity='unavailable';self.chips={}
        ttk.Label(self.frame,text='Color N/A').grid(row=0,column=0,sticky='w')

    def show(self,result):
        state=result['state'];cat=state.active;index=state.choices.get(cat);l=self.layout
        if cat in (0,15):
            from koctool.model.head_defaults import head_default_colours
            if self.identity!='head':self.frame._swatch_signature=None
            self.identity='head';self.chips={}
            show_colour_swatches(self.frame,l.e.assets,head_default_colours(l.e.assets,state))
            return
        if cat not in (*range(6,15),17) or index is None:
            self.unavailable();return
        refs=[l.catalogue.part_palette(cat,index,ch) for ch in (0,1)]
        raw=[l.catalogue.read(ref) for ref in refs]
        channels=[ch for ch,v in enumerate(raw) if (v&255)<26 and (v>>8)<10] if l.catalogue.modern else [ch for ch,v in enumerate(raw) if v<78]
        if not channels:self.unavailable();return
        identity=cat,index,tuple(channels)
        if self.identity!=identity:
            for child in self.frame.winfo_children():child.destroy()
            self.identity=identity;self.chips={}
            for ch in channels:
                ref=refs[ch];label=f'Color {ch+1}'
                ttk.Label(self.frame,text=label).grid(row=0,column=ch*2,padx=(0,6))
                value=self.value(ref)
                chip=PaletteChip(self.frame,l.e.assets,'fabric',f'Default {label}',value,
                    lambda v,action,ref=ref:self.change(ref,v,action),
                    default=lambda ref=ref:self.value(ref,original=True),default_label='Restore Original')
                chip.grid(row=0,column=ch*2+1,padx=(0,15));self.chips[ch]=chip
        for ch in channels:
            l.remember_default(refs[ch])
            self.chips[ch].assets=l.e.assets;self.chips[ch].set(state.palettes.get(f'{cat}.{ch}',self.value(refs[ch])))

    def value(self,ref,original=False):
        from koctool.model.wrestler_appearance import fabric_default_value
        l=self.layout;raw=l.catalogue.read(ref)
        raw=l.remember_default(ref) if original else l.drafts.get(ref,raw)
        return fabric_default_value(l.e.assets,raw)

    def change(self,ref,value,action):
        l=self.layout;e=l.e
        if action=='begin':return not e.busy and e.selection.active==ref.extra and e.selection.choices.get(ref.extra)==ref.index
        if action=='cancel':l.preview_part(ref.extra,ref.index);return
        if action=='accept':
            raw=value if l.catalogue.modern else (value&255)*3+(value>>8)
            l.draft_colour(ref,raw)
        with e.assets.catalogue():e.selection.select_palette(e.assets.profile,f'{ref.extra}.{ref.size}',value)
        e._request_frame()
