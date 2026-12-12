"""Restricted source list, side-by-side isolated models and texture strips."""
from koctool.ui.window_layout import window_header
import tkinter as tk
import unicodedata
from tkinter import ttk
from PIL import Image,ImageTk
from koctool.iso.inventory_reader import GAMES
from koctool.model.edit_mode import category_title
from koctool.model.edit_transfer import entries
from koctool.model.part_preview import import_parts,preview_selection
from koctool.viewers.EditModeViewer import PartViewport
from koctool.ui.texture_display import display_rgba
from koctool.ui.theme import EDITOR_GAP, NAV_BUTTON_PADDING, NAV_BUTTON_GAP


class TextureStrip:
    def __init__(self,parent):
        self.frame=ttk.Frame(parent);self.frame.pack(fill='x',pady=(8,0))
        self.title=ttk.Label(self.frame,text='TEXTURES',style='Subheading.TLabel');self.title.pack(anchor='w')
        self.canvas=tk.Canvas(self.frame,height=120,highlightthickness=0,background='#f0f0f0');self.canvas.pack(fill='x')
        ttk.Scrollbar(self.frame,orient='horizontal',command=self.canvas.xview).pack(fill='x')
        bar=self.frame.winfo_children()[-1];self.canvas.configure(xscrollcommand=bar.set)
        self.photos=[];self.cards=[];self.active=0;self.canvas.bind('<Button-1>',self.select)
        self.canvas.bind('<MouseWheel>',lambda e:self.canvas.xview_scroll(-int(e.delta/120),'units'))

    def show(self,result):
        slots=result.get('part_slots')
        self.cards=[c for c in result['cards'] if slots is None or result.get('prop_preview') or c['slot'] in slots]
        self.active=0;self.photos=[];self.canvas.delete('all')
        self.title.configure(text=f'TEXTURES ({len(self.cards)})')
        for i,card in enumerate(self.cards):
            picture=display_rgba(card['image'],ignore_ps2=True)
            picture.thumbnail((88,88),Image.Resampling.NEAREST)
            photo=ImageTk.PhotoImage(picture,master=self.canvas);self.photos.append(photo)
            x=i*102;self.canvas.create_rectangle(x+2,2,x+98,98,fill='#ddd',outline='#aaa',tags=f'border:{i}')
            self.canvas.create_image(x+50,50,image=photo)
            self.canvas.create_text(x+50,110,text=f'Picture {card["picture"]+1}',font='TkDefaultFont')
        self.canvas.configure(scrollregion=(0,0,max(1,len(self.cards))*102,120));self.canvas.xview_moveto(0);self.highlight()

    def select(self,event):
        index=int(self.canvas.canvasx(event.x)//102)
        if index<len(self.cards):self.active=index;self.highlight()

    def highlight(self):
        for i in range(len(self.cards)):self.canvas.itemconfigure(f'border:{i}',outline='#1687ef' if i==self.active else '#aaa',width=3 if i==self.active else 1)


class PartImportLayout:
    def __init__(self,e,*,browser=False):
        self.e=e;e.import_layout=self;self.source_rows=[];self.preview_job=None
        self.target_cat=self.destination_category();self.source_part_cat=None
        self.source_colour_overrides={};self.destination_colour_overrides={};self.destination_palette_overrides={}
        w=e.window;w.minsize(1180,720)
        e.status=tk.StringVar(w,'');e.search=tk.StringVar(w,'');e.title=tk.StringVar(w,'')
        e.whole=tk.BooleanVar(w,False);e.ignore_alpha=tk.BooleanVar(w,False)
        e.game_name=tk.StringVar(w,'');e.configuration=tk.StringVar(w,'')
        e.import_models=tk.BooleanVar(w,True);e.import_textures=tk.BooleanVar(w,True);e.import_names=tk.BooleanVar(w,True);e.import_colours=tk.BooleanVar(w,True)
        self.bar=bar=window_header(w,'KOC PORTER' if browser else 'IMPORT FROM ANOTHER GAME')
        ttk.Label(bar,text='Source Game').pack(side='left',padx=(24,8))
        e.source_game=ttk.Combobox(bar,state='readonly',width=28,values=[g[1] for g in GAMES.values()])
        e.source_game.set(GAMES[e.source_serial][1]);e.source_game.pack(side='left');e.source_game.bind('<<ComboboxSelected>>',e._change_game)
        ttk.Button(bar,text='Browse ISO…',command=lambda:e._change_game(browse=True)).pack(side='left',padx=EDITOR_GAP)
        if hasattr(e,'_change_project'):ttk.Button(bar,text='Browse Project…',command=e._change_project).pack(side='left',padx=(0,8))
        ttk.Button(bar,text='Default ISOs…',command=e._settings).pack(side='left')
        from koctool.ui.status_bar import StatusBar
        e.status_bar=StatusBar(w,textvariable=e.status);e.status_bar.pack(side='bottom',fill='x')
        outer=ttk.Frame(w);outer.pack(fill='both',expand=True)
        if browser:
            self.category_host=ttk.Frame(outer,width=200,padding=(EDITOR_GAP,0,0,EDITOR_GAP))
            self.category_host.pack(side='left',fill='y');self.category_host.pack_propagate(False)
        self.body=body=ttk.Frame(outer,padding=(EDITOR_GAP,0,EDITOR_GAP,EDITOR_GAP));body.pack(side='left',fill='both',expand=True)
        body.rowconfigure(1,weight=1)
        for i,weight in [(0,2),(1,3),(2,0),(3,4)]:body.columnconfigure(i,weight=weight)
        body.columnconfigure(0,minsize=210);body.columnconfigure(1,minsize=300);body.columnconfigure(3,minsize=340)
        if browser:
            w.minsize(1400,720)
            for column,weight,minimum in ((0,2,150),(1,4,270),(3,4,270),(4,2,150)):
                body.columnconfigure(column,weight=weight,minsize=minimum,uniform='import')
        title=category_title(self.target_cat)
        self.available_heading=ttk.Label(body,text='SOURCE '+title.upper(),style='Subheading.TLabel')
        self.available_heading.grid(row=0,column=0,sticky='w',pady=10)
        self.source_heading=ttk.Label(body,text='SOURCE PART · '+title,style='Subheading.TLabel')
        self.source_heading.grid(row=0,column=1,sticky='w',pady=10)
        self.current_heading=ttk.Label(body,text='CURRENT PART · '+GAMES[e.target.assets.profile][1],style='Subheading.TLabel')
        self.current_heading.grid(row=0,column=3,sticky='w',pady=10)
        rail=ttk.Frame(body);rail.grid(row=1,column=0,sticky='nsew',padx=(0,10));rail.rowconfigure(2,weight=1);rail.columnconfigure(0,weight=1)
        self.source_kind_host=ttk.Frame(rail);self.source_kind_host.grid(row=0,column=0,columnspan=2,sticky='ew',pady=(0,6))
        ttk.Label(self.source_kind_host,text='Source parts').pack(side='left',padx=(0,6))
        self.source_kind=ttk.Combobox(self.source_kind_host,state='readonly',width=18,values=('Chest / Judogi','Entrance Attire'))
        self.source_kind.pack(side='left',fill='x',expand=True);self.source_kind.bind('<<ComboboxSelected>>',self.change_source_kind)
        self.source_kind_host.grid_remove()
        entry=ttk.Entry(rail,textvariable=e.search);entry.grid(row=1,column=0,columnspan=2,sticky='ew',pady=(0,6))
        self.search_trace=e.search.trace_add('write',lambda *a:self.populate())
        e.tree=ttk.Treeview(rail,show='tree',selectmode='browse');e.tree.column('#0',width=150 if browser else 220,minwidth=100)
        e.tree.grid(row=2,column=0,sticky='nsew');scroll=ttk.Scrollbar(rail,command=e.tree.yview);scroll.grid(row=2,column=1,sticky='ns');e.tree.configure(yscrollcommand=scroll.set)
        from koctool.viewers.availability_status import configure_hidden
        configure_hidden(e.tree)
        e.tree.bind('<<TreeviewSelect>>',self.selected)
        from koctool.ui.table_context_menu import copy_names
        copy_names(e.tree,self.source_copy_name)
        self.source_preview_host=source=ttk.Frame(body);source.grid(row=1,column=1,sticky='nsew')
        self.destination_preview_host=destination=ttk.Frame(body);destination.grid(row=1,column=3,sticky='nsew')
        from tkinter import font
        name_font=font.Font(root=w,family='Segoe UI',size=12,weight='bold')
        self.name_font=name_font
        def part_name(parent):
            host=ttk.Frame(parent,height=name_font.metrics('linespace')*2+8)
            host.pack(fill='x');host.pack_propagate(False)
            label=ttk.Label(host,text='',font=name_font,anchor='w',wraplength=350)
            label.pack(fill='both',expand=True)
            host.bind('<Configure>',lambda event:label.configure(wraplength=max(80,event.width-6)))
            return label
        self.source_name=part_name(source);self.destination_name=part_name(destination)
        self.source_model_host=ttk.Frame(source);self.source_model_host.pack(fill='both',expand=True)
        self.destination_model_host=ttk.Frame(destination);self.destination_model_host.pack(fill='both',expand=True)
        e.viewer=PartViewport(self.source_model_host,ttk.Frame(source),isolated=True)
        self.destination_viewer=PartViewport(self.destination_model_host,ttk.Frame(destination),isolated=True)
        actions=ttk.Frame(body,padding=(EDITOR_GAP,80,EDITOR_GAP,0));actions.grid(row=1,column=2,sticky='ns')
        self.option_buttons=[];self.import_ready=False
        for label,var in (('Name',e.import_names),('Model',e.import_models),('Texture',e.import_textures),('Default Colors',e.import_colours)):
            check=ttk.Checkbutton(actions,text=label,variable=var,command=self.options_changed)
            check.pack(anchor='w',pady=NAV_BUTTON_GAP);self.option_buttons.append(check)
        e.import_button=ttk.Button(actions,text='Import  →',padding=NAV_BUTTON_PADDING,command=e.import_part)
        e.import_button.pack(fill='x',pady=NAV_BUTTON_GAP)
        if e.destination_file:
            e.import_button.configure(text='Import Selected File →')
            for check in self.option_buttons:check.pack_forget()
        from koctool.model.expanded_assets import is_added
        target_state=e.target.result['state'] if getattr(e.target,'result',None) else None
        target_index=target_state.choices.get(self.target_cat) if target_state else None
        self.private_body=(not browser and self.target_cat in (*range(6,15),17,19) and target_index is not None
                and is_added(e.target.assets,self.target_cat,target_index))
        if self.private_body:
            e.import_models.set(False);self.option_buttons[1].state(['disabled'])
        self.buttons=(e.import_button,)
        self.set_enabled(False)
        from koctool.viewers.part_default_colours import DefaultColourPreview
        self.source_colours=DefaultColourPreview(body,on_edit=self.edit_source_colour,include_base=True);self.source_colours.grid(row=3,column=1,sticky='ew',pady=(6,0))
        self.destination_colours=DefaultColourPreview(body,on_edit=e.edit_default_colour if browser else self.edit_destination_colour,include_base=True);self.destination_colours.grid(row=3,column=3,sticky='ew',pady=(6,0))
        self.source_texture_host=source_textures=ttk.Frame(body);source_textures.grid(row=4,column=1,sticky='ew')
        self.destination_texture_host=destination_textures=ttk.Frame(body);destination_textures.grid(row=4,column=3,sticky='ew')
        self.source_textures=TextureStrip(source_textures);self.destination_textures=TextureStrip(destination_textures)

    def destination_category(self):
        e=self.e;state=e.target_result['state'];cat=state.active
        if e.destination_file:
            number,picture=e.destination_file
            if picture is None:
                role=next((r for r,entry in entries(e.target_result).items() if entry.index==number),None)
                cat={'Head':15 if state.active in (15,16,17) else 0,'Outfit':16,'Championship Belt':19,'Accessories':20}.get(role,cat)
            else:
                c=next(c for c in e.target_result['cards'] if (c['file_id'],c['picture'])==(number,picture))
                from koctool.model.edit_palettes import SLOT_CATEGORY
                cat={'Head':0,'Outfit':17,'Championship Belt':19,'Accessories':20}.get(c.get('component'),SLOT_CATEGORY.get(c['slot'],cat))
        return cat

    def load_destination(self):
        e=self.e;cat=self.target_cat;previous=e.target_result['state'];index=previous.choices.get(cat)
        if index is None:
            value=previous.entrance_head if cat==15 else previous.head if cat in (0,5) else previous.body_shape
            index=next((i for i,r in enumerate(e.target.assets.category(cat)) if r['source']==value),0)
        state=preview_selection(e.target.assets,previous,cat,index)
        state.palettes=dict(previous.palettes)
        def ready(result):
            self.destination_viewer.show_result(result,False);self.destination_textures.show(result)
            self.destination_colours.show(e.target.assets,result['state'])
            self.destination_name.configure(text=e.target.assets.category(cat)[index]['name'])
        e.jobs.submit(lambda:e.target.assets.prepare(state),ready,e._failed)

    def source_category(self):
        if self.target_cat in (6,17) and self.source_part_cat in (6,17):return self.source_part_cat
        cat=self.target_cat;e=self.e
        if e.target.assets.profile!=e.assets.profile and e.target_result.get('prop_preview'):
            if e.assets.profile=='SLPM_656.02':return 19 if 'Championship Belt' in entries(e.target_result) else 20
            return 18
        if e.target.assets.profile=='SLPM_656.02' and e.assets.profile!='SLPM_656.02':
            return 5 if cat==18 else 18 if cat in (19,20) else cat
        if e.target.assets.profile!='SLPM_656.02' and e.assets.profile=='SLPM_656.02' and cat==18:return 19
        return cat

    def loaded(self):
        e=self.e;self.configure_source_kind();self.cat=self.source_category();self.source_rows=import_parts(e.assets,self.cat)
        self.populate()
        if self.source_rows:e.select_part(self.cat,self.source_rows[0][0])
        else:e.status.set('This game has no matching part category.')

    @staticmethod
    def row_flag(assets,row):
        import struct
        return struct.unpack_from('<H',assets.text.data,row['offset']+(26 if assets.game=='koc2' else 50))[0]

    def row_title(self,assets,cat,index,row):
        group=assets.text.part_group_name(cat,row)
        return f"{row['source']&0xffff:04X} · {row['name']}"

    def source_copy_name(self,iid):
        if not iid.startswith('part:'):return self.e.tree.item(iid,'text')
        _,cat,index=iid.split(':')
        return self.e.assets.category(int(cat))[int(index)]['name']

    def populate(self):
        e=self.e;self.building=True;selected=e.tree.selection();e.tree.delete(*e.tree.get_children())
        normalize=lambda s:unicodedata.normalize('NFKC',s).casefold()
        needle=normalize(e.search.get())
        for index,row in self.source_rows:
            title=self.row_title(e.assets,self.cat,index,row)
            if not needle or needle in normalize(title):
                from koctool.model.part_availability import state
                tags=('hidden',) if state(row['mask'],self.row_flag(e.assets,row),e.assets.profile=='SLPM_656.02')==0 else ()
                e.tree.insert('','end',iid=f'part:{self.cat}:{index}',text=title,tags=tags)
        if selected and e.tree.exists(selected[0]):e.tree.selection_set(selected[0])
        self.building=False

    def selected(self,event=None):
        audio=getattr(self.e,'audio',None)
        if audio and audio.active:return audio.selected('source')
        e=self.e
        if self.building or e.busy or not e.tree.selection():return
        _,cat,index=e.tree.selection()[0].split(':');cat,index=int(cat),int(index)
        if self.preview_job:e.window.after_cancel(self.preview_job);self.preview_job=None
        if e.frame_pending and e.selection.active==cat and e.selection.choices.get(cat)==index:return
        if not e.frame_pending and e.result and e.result['state'].active==cat and e.result['state'].choices.get(cat)==index:
            self.set_enabled(bool(list(e.viewer._iter_visible_blocks())))
            return
        self.set_enabled(False)
        def preview():self.preview_job=None;e.select_part(cat,index,reveal=False)
        self.preview_job=e.window.after(100,preview)

    def show_source(self,result):
        self.e.viewer.show_result(result,False);self.source_textures.show(result)
        self.source_colours.show(self.e.assets,result['state'])
        state=result['state'];index=state.choices[state.active]
        self.source_name.configure(text=self.e.assets.category(state.active)[index]['name'])
        self.set_enabled(bool(list(self.e.viewer._iter_visible_blocks())))

    def set_enabled(self,value):
        from koctool.model.expanded_assets import is_added
        state=self.e.target_result['state'] if self.e.target_result else None
        self.private_body=bool(state and state.active in (*range(6,15),17,19) and is_added(self.e.target.assets,state.active,state.choices.get(state.active,-1)))
        if self.private_body:self.e.import_models.set(False)
        self.import_ready=value
        source_cat=getattr(self,'cat',self.target_cat)
        cross=self.target_cat in (6,17) and source_cat in (6,17) and source_cat!=self.target_cat
        if cross:
            self.e.import_models.set(False);self.e.import_textures.set(False);self.e.import_names.set(False);self.e.import_colours.set(True)
        name_only=(self.e.import_names.get() or self.e.import_colours.get()) and not self.e.import_models.get() and not self.e.import_textures.get()
        value=value or name_only and self.e.result is not None and self.e.target_result is not None
        unavailable=bool(self.e.result and self.e.result.get('unavailable') or self.e.target_result and self.e.target_result.get('unavailable'))
        if unavailable:
            if not hasattr(self,'asset_options'):self.asset_options=tuple(var.get() for var in (self.e.import_models,self.e.import_textures,self.e.import_colours))
            self.e.import_models.set(False);self.e.import_textures.set(False);self.e.import_colours.set(False)
            value=self.e.import_names.get()
        elif hasattr(self,'asset_options'):
            for var,choice in zip((self.e.import_models,self.e.import_textures,self.e.import_colours),self.asset_options):var.set(choice)
            del self.asset_options
        ready=value and not getattr(self.e,'destination_pending',False) and not self.e.busy and not self.e.frame_pending and self.preview_job is None
        selected=self.e.destination_file or any(var.get() for var in (self.e.import_models,self.e.import_textures,self.e.import_names,self.e.import_colours))
        self.e.import_button.state(['!disabled'] if ready and selected else ['disabled'])
        for check in self.option_buttons:check.state(['disabled'] if self.e.busy else ['!disabled'])
        if cross:
            for check in self.option_buttons[:3]:check.state(['disabled'])
        self.source_kind.state(['disabled'] if self.e.busy else ['!disabled'])
        if hasattr(self,'source_colours'):self.source_colours.set_enabled(not self.e.busy and not self.e.frame_pending)
        if unavailable:
            for check in self.option_buttons[1:]:check.state(['disabled'])
        if getattr(self,'private_body',False):self.e.import_models.set(False);self.option_buttons[1].state(['disabled'])
        if hasattr(self,'destination_colours'):
            self.destination_colours.set_enabled(not self.e.busy and not getattr(self.e,'destination_pending',False))

    def configure_source_kind(self):
        if self.target_cat in (6,17) and not self.e.destination_file:
            self.source_kind_host.grid()
            self.source_kind.current(0 if self.source_category()==6 else 1)
        else:self.source_kind_host.grid_remove();self.source_part_cat=None

    def change_source_kind(self,event=None):
        e=self.e
        if e.busy or e.assets is None or self.target_cat not in (6,17):return
        old=self.source_category();self.source_part_cat=(6,17)[self.source_kind.current()]
        if old==self.source_part_cat:return
        cross=self.source_part_cat!=self.target_cat
        if cross:
            self.same_category_options=tuple(v.get() for v in (e.import_names,e.import_models,e.import_textures,e.import_colours))
        elif hasattr(self,'same_category_options'):
            for var,value in zip((e.import_names,e.import_models,e.import_textures,e.import_colours),self.same_category_options):var.set(value)
            del self.same_category_options
        e.cancelled.set();e.serial+=1;e.frame_pending=False;e.result=None
        self.building=True
        try:e.search.set('');e.tree.delete(*e.tree.get_children())
        finally:self.building=False
        self.loaded()
        e.status.set('Choose a source part. Only its Color 1 / Color 2 defaults will be imported.' if cross else 'Choose a source part.')

    def source_palette_values(self,state):
        index=state.choices.get(state.active)
        return dict(self.source_colour_overrides.get((id(self.e.assets),state.active,index),{}))

    def edit_source_colour(self,ref,key,kind,value,action):
        e=self.e
        if action=='begin':
            if e.busy or e.frame_pending or not e.result:return False
            state=e.result['state'];identity=id(e.assets),state.active,state.choices[state.active]
            self.source_colour_context=identity,key,dict(self.source_colour_overrides.get(identity,{}))
            return True
        context=getattr(self,'source_colour_context',None)
        if context is None or e.closed:return
        identity,channel,before=context
        state=e.selection
        if identity!=(id(e.assets),state.active,state.choices.get(state.active)):return
        palette_key=f'{state.active}.{key}' if isinstance(key,int) else key
        if action=='cancel':self.source_colour_overrides[identity]=before;self.source_colour_context=None
        elif action in ('preview','accept','restore'):
            self.source_colour_overrides.setdefault(identity,{})[palette_key]=value
            if action in ('accept','restore'):self.source_colour_context=None
        else:return
        e._request_frame()

    def edit_destination_colour(self,ref,key,kind,value,action):
        # In the modal importer, selected colours are a preview until Import.
        e=self.e
        if action=='begin':
            if e.busy or not e.target_result:return False
            try:e._destination_ok()
            except ValueError as exc:e._failed(exc);return False
            self.destination_colour_before=(dict(self.destination_colour_overrides),dict(self.destination_palette_overrides))
            return True
        if e.closed:return
        if action=='cancel':
            self.destination_colour_overrides,self.destination_palette_overrides=self.destination_colour_before
        elif action in ('preview','accept','restore'):
            if ref is not None:self.destination_colour_overrides[ref]=value
            self.destination_palette_overrides[f'{self.target_cat}.{key}' if isinstance(key,int) else key]=value
        else:return
        self.load_destination_colours(key,kind,value if action!='cancel' else None)
        if action in ('accept','restore'):e.status.set('Colour selected. Import applies it when Default Colors is checked.')

    def load_destination_colours(self,key,kind,value):
        import copy
        from koctool.model.part_preview import import_preview
        e=self.e;state=copy.deepcopy(e.target_result['state']);cat=self.target_cat;index=state.choices[cat]
        overrides=dict(self.destination_palette_overrides)
        self.destination_colour_serial=getattr(self,'destination_colour_serial',0)+1;serial=self.destination_colour_serial
        def ready(result):
            if e.closed or serial!=self.destination_colour_serial:return
            self.destination_viewer.show_result(result,False);self.destination_textures.show(result)
            self.destination_colours.show(e.target.assets,result['state'])
        e.jobs.submit(lambda:import_preview(e.target.assets,state,cat,index,palette_overrides=overrides),ready,e._failed)

    def options_changed(self):
        audio=getattr(self.e,'audio',None)
        if audio and audio.active:return audio.update_buttons()
        self.set_enabled(self.import_ready)

    def close(self):
        if self.preview_job:self.e.window.after_cancel(self.preview_job);self.preview_job=None
        self.e.search.trace_remove('write',self.search_trace)
        self.destination_viewer.dispose();self.source_textures.photos.clear();self.destination_textures.photos.clear()
