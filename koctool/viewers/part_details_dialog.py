"""Combined native selectors, colours, masks and asset inspection for a part."""
from koctool.ui.window_layout import window_header
from koctool.ui.theme import EDIT_CHANGED, ERROR_FOREGROUND
import tkinter as tk
from tkinter import ttk
from threading import Event
from PIL import Image, ImageTk
from koctool.model import part_details as details, part_availability as availability


class PartDetailsDialog:
    def __init__(self, controls, index, enable=False):
        self.controls=controls;self.panel=controls.panel;self.layout=controls.layout;self.e=self.layout.e
        self.c=self.layout.catalogue;self.cat=self.panel.cat;self.index=index
        self.row=self.c.assets.category(self.cat)[index];self.snapshot=self.e._project_token()
        self.closed=False;self.viewer=None;self.cancelled=Event();self.generation=0;self.images=[]
        self.refs=details.detail_refs(self.c,self.cat,index)
        self.initial={r:self.layout.drafts.get(r,self.c.read(r)) for r in self.refs}
        self.restores=set(self.layout.restore_refs)&set(self.refs)
        for ref,value in zip(availability.refs(self.c,self.cat,index),controls.values(index)):self.initial[ref]=value
        if self.cat==0 and self.c.modern:self.initial[details.ref(self.c,self.cat,index,'subgroup')]=self.layout.head_order.groups[index]
        if enable:
            maskref,flagref=availability.refs(self.c,self.cat,index)
            self.initial[flagref]=0
            self.initial[maskref]=availability.enabled_mask(self.c,self.cat,index,self.initial[maskref])
        self.protected=availability.protected(self.cat,self.row,self.c.modern)
        w=self.window=tk.Toplevel(self.e.window);w.withdraw();w.title('Part Details');w.transient(self.e.window)
        w._part_details=self
        w.minsize(1200,650);w.geometry('1560x940')
        window_header(w,'Part Details')
        body=ttk.Frame(w,padding=12);body.pack(fill='both',expand=True)
        ttk.Label(body,text=f"{self.row['source']&0xFFFF:04X} · {self.row['name'] or '(unnamed)'}",style='Subheading.TLabel').pack(anchor='w')
        ttk.Label(body,text='IDs are hexadecimal.').pack(anchor='w',pady=(4,10))
        content=ttk.Frame(body);content.pack(fill='both',expand=True)
        content.rowconfigure(0,weight=1)
        for col,weight,size in ((0,3,590),(1,2,310),(2,1,230)):
            content.columnconfigure(col,weight=weight,minsize=size)
        from koctool.viewers.EditModeViewer import ScrollFrame
        self.detail_tabs=ttk.Notebook(content);self.detail_tabs.grid(row=0,column=0,sticky='nsew',padx=(0,10))
        self.form=ScrollFrame(self.detail_tabs);self.detail_tabs.add(self.form,text='Details')
        self.chain_tab=ttk.Frame(self.detail_tabs);self.chain_editor=None
        if self.cat in details.LINK_CATEGORIES:self.detail_tabs.add(self.chain_tab,text='Attire Chain')
        self.sections={}
        for key,title in (('details','Part'),('links','Links'),('colours','Default Colors'),('flags','Availability and Compatibility')):
            section=ttk.LabelFrame(self.form.content,text=title,padding=8)
            if key!='links':section.pack(fill='x',pady=(0,8))
            self.sections[key]=section
        self.model_frame=ttk.LabelFrame(content,text='Model Preview',padding=8)
        self.model_frame.grid(row=0,column=1,sticky='nsew',padx=(0,10))
        self.texture_frame=ttk.LabelFrame(content,text='Texture Preview',padding=8)
        self.texture_frame.grid(row=0,column=2,sticky='nsew')
        self.chain_drafts={};self.chain_preview={};self.fields={};self.bits={};self.colours={};self.colour_original={};self.preview_job=None
        self.texture_cards=[];self.texture_image=None;self.picture_job=None;self.selected_texture=None;self.selected_texture_role=None;self.has_preview=False
        self.build_details();self.build_links();self.build_flags();self.build_colours();self.build_previews()
        self.error=ttk.Label(body,foreground=ERROR_FOREGROUND,wraplength=1100);self.error.pack(side='bottom',fill='x',pady=6,before=content)
        from koctool.ui.theme import action_bar
        buttons=action_bar(w)
        original_rows=getattr(self.c.source,'_original_categories',{}).get(str(self.cat),())
        from koctool.model.expanded_assets import is_added
        defaults_title='Creation Defaults' if is_added(self.c.assets,self.cat,self.index) or self.cat==19 and self.index>=len(original_rows) else 'ISO Defaults'
        ttk.Button(buttons,text=defaults_title,command=self.defaults).pack(side='left')
        ttk.Button(buttons,text='Refresh Preview',command=self.refresh_assets).pack(side='left',padx=8)
        ttk.Button(buttons,text='Cancel',command=self.close).pack(side='right')
        ttk.Button(buttons,text='Apply',command=self.apply).pack(side='right',padx=(0,8))
        from koctool.ui.jobs import BackgroundJobs
        self.jobs=BackgroundJobs(w)
        if self.cat in details.LINK_CATEGORIES:
            from koctool.viewers.part_chain_dialog import PartChainDialog
            self.chain_editor=PartChainDialog(self,container=self.chain_tab)
        self.detail_tabs.bind('<<NotebookTabChanged>>',self.detail_tab_changed)
        def bind_scroll(widget):
            self.form.bind_wheel(widget)
            for child in widget.winfo_children():bind_scroll(child)
        bind_scroll(self.form.content)
        self.form.content.bind('<Configure>',self.resize_form,add='+')
        w.protocol('WM_DELETE_WINDOW',self.close);w.bind('<Escape>',lambda e:self.close())
        w.bind('<Destroy>',lambda event:self.dispose() if event.widget is w else None,add='+')
        from koctool.ui.windows import show_centered
        show_centered(w);w.grab_set()
        self.refresh_assets()

    def ref(self,field):return details.ref(self.c,self.cat,self.index,field)

    def build_details(self):
        page=self.sections['details'];page.columnconfigure(1,weight=1)
        self.name=tk.StringVar(page,self.initial[self.c.part(self.cat,self.index)])
        ttk.Label(page,text='Name').grid(row=0,column=0,sticky='w',padx=(0,12),pady=4)
        ttk.Entry(page,textvariable=self.name,width=18).grid(row=0,column=1,sticky='ew')
        self.source=tk.StringVar(page,f"{self.initial[self.ref('source')]:04X}")
        ttk.Label(page,text=details.source_label(self.cat,self.c.modern)).grid(row=1,column=0,sticky='w',pady=4)
        self.source_box=ttk.Combobox(page,textvariable=self.source,state='readonly',width=18,height=18)
        self.source_box.grid(row=1,column=1,sticky='ew')
        self.source_box.configure(postcommand=lambda:self.window.after_idle(self.color_source_choices))
        self.source_box.bind('<<ComboboxSelected>>',lambda e:self.queue_preview())
        self.category_options=details.subgroup_options(self.c.assets,self.cat,bilingual=False)
        self.category=ttk.Combobox(page,state='readonly',width=18)
        self.category.grid(row=2,column=1,sticky='ew')
        self.category.bind('<<ComboboxSelected>>',self.category_changed)
        ttk.Label(page,text='Category').grid(row=2,column=0,sticky='w',pady=4)
        if self.cat==17:
            self.category_options=tuple((i,f'{i:04X} · {details.ENTRANCE_SHAPES[i] if i<len(details.ENTRANCE_SHAPES) else "Shape"}') for i in range(len(self.c.assets.category(16))))
            self.category_ref=self.ref('link_index' if self.c.modern else 'model')
        else:self.category_ref=self.ref('subgroup')
        if self.category_options:
            self.category.configure(values=[s for _,s in self.category_options]);self.set_category(self.initial[self.category_ref])
        else:
            self.category.set(f'{self.cat:04X} · {self.c.assets.text.title(self.cat)}');self.category.state(['disabled'])
        self.update_source_choices()
        if self.cat in (0,15):explanation='The set selects the head’s models and texture together.'
        elif not self.c.modern and self.cat>=19:explanation='Sound ID FFFF means None. Audio entries have no model or texture.'
        elif self.cat in (2,3,4):explanation='Body type, size and shape select the fitted model.'
        elif self.cat==17:explanation='Category chooses the entrance model shape. Texture Set chooses its design.'
        elif self.cat in range(6,15):explanation='Texture Set chooses the design. Body shape, type and size select the fitted model.'
        elif not self.c.modern and self.cat==18:explanation='The game combines belts, accessories and glasses using the catalogue row ID. Import changes the selected combination’s shared assets.'
        elif self.cat in (19,20):explanation='The set selects a model and texture pair, fitted to the body type and size.'
        elif self.cat>=21:explanation='Sound ID 0000 means None. Audio entries have no model or texture.'
        else:explanation='This source ID is informational; the option is selected by its catalogue row.'
        self.explanation=ttk.Label(page,text=explanation,wraplength=565,justify='left')
        self.explanation.grid(row=4,column=0,columnspan=2,sticky='ew',pady=(8,0))

    def build_links(self):
        page=self.sections['links'];page.columnconfigure(1,weight=1)
        if self.cat not in details.LINK_CATEGORIES:
            text='Entrance model shape is selected under Category.' if self.cat==17 else 'This category has no body-part links.'
            ttk.Label(page,text=text,wraplength=565).pack(anchor='w');return
        self.link_enabled=tk.BooleanVar(page)
        self.link_dependent=tk.BooleanVar(page)
        ttk.Checkbutton(page,text='Link another part',variable=self.link_enabled,command=self.links_changed).grid(row=0,column=0,columnspan=2,sticky='w')
        self.link_categories=tuple(c for c in details.LINK_CATEGORIES if c!=self.cat)
        ttk.Label(page,text='Linked category').grid(row=1,column=0,sticky='w',padx=(0,12),pady=4)
        self.link_category=ttk.Combobox(page,state='readonly',width=18,values=[details.LINK_CATEGORIES[c] for c in self.link_categories])
        self.link_category.grid(row=1,column=1,sticky='ew');self.link_category.bind('<<ComboboxSelected>>',self.link_category_changed)
        ttk.Label(page,text='Linked part').grid(row=2,column=0,sticky='w',pady=4)
        self.link_part=ttk.Combobox(page,state='readonly',width=18,height=18)
        self.link_part.grid(row=2,column=1,sticky='ew');self.link_part.bind('<<ComboboxSelected>>',self.links_changed)
        ttk.Checkbutton(page,text='Dependent part',variable=self.link_dependent,command=self.links_changed).grid(row=3,column=0,columnspan=2,sticky='w',pady=(4,0))
        ttk.Label(page,text='Part choices show row ID, texture set ID and name. Links select the next part and follow its links. Dependent parts are controlled by a garment; color families can allow alternatives. Availability is edited separately.',wraplength=565,justify='left').grid(row=4,column=0,columnspan=2,sticky='ew',pady=(6,0))
        self.link_summary=ttk.Label(page,wraplength=565,justify='left');self.link_summary.grid(row=5,column=0,columnspan=2,sticky='ew',pady=(6,0))
        ttk.Button(page,text="Edit Entire Chain…",command=self.edit_chain).grid(row=6,column=0,columnspan=2,sticky="w",pady=(8,0))
        self.restore_links()

    def edit_chain(self):
        from koctool.viewers.part_chain_dialog import PartChainDialog
        if self.chain_editor:self.detail_tabs.select(self.chain_tab);return self.chain_editor
        return PartChainDialog(self)

    def link_rows(self,cat):
        rows=[]
        for i,row in enumerate(self.c.assets.category(cat)):
            row=dict(row)
            for field in ('source','link_category','link_index'):
                r=details.ref(self.c,cat,i,field);row[field]=self.chain_drafts.get(r,self.layout.drafts.get(r,row[field]))
            row['name']=self.layout.drafts.get(self.c.part(cat,i),row['name'])
            mr,fr=availability.refs(self.c,cat,i)
            row['mask']=self.chain_drafts.get(mr,self.layout.drafts.get(mr,row['mask']))
            row['availability']=self.chain_drafts.get(fr,self.layout.drafts.get(fr,self.c.read(fr)))
            if cat==self.cat and i==self.index and self.bits:
                row['mask']=sum(1<<bit for bit,var in self.bits.items() if var.get())
            rows.append(row)
        return rows

    def update_link_parts(self,index=0):
        cat=self.link_categories[self.link_category.current()]
        rows=self.link_rows(cat)
        self.link_part.configure(values=[f"{i:04X} · {r['source']:04X} · {r['name'] or '(unnamed)'}" for i,r in enumerate(rows)])
        self.link_part.current(index if 0<=index<len(rows) else 0)

    def restore_links(self):
        if self.cat not in details.LINK_CATEGORIES:return
        code=self.initial[self.ref('link_category')];cat=details.link_target(code)
        self.link_enabled.set(cat is not None);self.link_dependent.set(code<-1)
        self.link_category.current(self.link_categories.index(cat) if cat in self.link_categories else 0)
        self.update_link_parts(self.initial[self.ref('link_index')] if cat is not None else 0)
        self.links_changed(refresh=False)

    def link_category_changed(self,event=None):
        self.update_link_parts();self.links_changed()

    def link_values(self):
        if not self.link_enabled.get():
            return (-2 if self.link_dependent.get() else -1),self.initial[self.ref('link_index')]
        cat=self.link_categories[self.link_category.current()]
        return (-cat-3 if self.link_dependent.get() else cat),self.link_part.current()

    def links_changed(self,event=None, *, refresh=True):
        enabled=self.link_enabled.get()
        for widget in (self.link_category,self.link_part):widget.configure(state='readonly' if enabled else 'disabled')
        rows={str(cat):self.link_rows(cat) for cat in details.LINK_CATEGORIES}
        code,index=self.link_values();rows[str(self.cat)][self.index].update(link_category=code,link_index=index)
        try:
            chain=details.link_chain(rows,self.cat,self.index)
            text='No linked part.' if len(chain)==1 else 'Chain: '+' → '.join(f"{details.LINK_CATEGORIES[c]} {rows[str(c)][i]['source']:04X}" for c,i in chain)
            self.link_summary.configure(text=text,foreground='')
        except ValueError as exc:self.link_summary.configure(text=str(exc),foreground=ERROR_FOREGROUND)
        if refresh:self.queue_preview()

    def set_category(self,value):
        self.category.current(next((i for i,(v,_) in enumerate(self.category_options) if v==value),0))

    def update_source_choices(self, *, choose_valid=False):
        shape=self.category_options[self.category.current()][0] if self.cat==17 else None
        ids=details.source_ids(self.c.assets,self.cat,shape=shape)
        current=details.parse_id(self.source.get())
        if choose_valid and current not in ids and ids:
            self.source.set(f'{ids[0]:04X}');current=ids[0]
        # An existing reserved/sentinel ID remains inspectable and lossless.
        self.source_box.configure(values=tuple(f'{n:04X}' for n in sorted(set(ids)|{current})))
        if self.cat in (1,5,16,18) or self.protected:self.source_box.state(['disabled'])

    def color_source_choices(self):
        """Mark bank allocations with no catalogue use, including hidden uses."""
        from koctool.model.edit_catalog import CATEGORY_SLOTS,appearance_source
        cats=(0,15) if self.cat in (0,15) else (self.cat,)
        if self.cat in CATEGORY_SLOTS:
            from koctool.model.body_textures import body_tables
            slot=CATEGORY_SLOTS[self.cat][0]
            if self.cat==17 and self.category.current()>=0 and self.category_options[self.category.current()][0]==1:slot=0
            bank=next((b for b in body_tables()[self.c.assets.profile]['groups'] if slot in b['slots']),None)
            if bank:cats=tuple(c for c,slots in CATEGORY_SLOTS.items() if set(slots)&set(bank['slots']))+(17,)
        used=set()
        for cat in cats:
            for index,original in enumerate(self.c.assets.category(cat)):
                row=dict(original)
                row['source']=self.layout.drafts.get(details.ref(self.c,cat,index,'source'),row['source'])
                if cat==17:
                    shape=self.layout.drafts.get(details.ref(self.c,cat,index,'link_index' if self.c.modern else 'model'),row['link_index'] if self.c.modern else row['model'])
                    selected=self.category_options[self.category.current()][0] if self.cat==17 and self.category.current()>=0 else None
                    if self.cat==17 and shape!=selected:continue
                    if self.cat!=17 and (shape!=1 or self.cat!=6):continue
                value=row['source'] if self.cat==17 else appearance_source(self.c.assets.profile,cat,row)
                if self.cat==17 and cat!=17:
                    if self.c.modern:value=value-156
                    if value<0:continue
                used.add(value)
                if self.cat==17 and self.c.modern:used.add(value-1000 if value>=1000 else value+1000)
        pop=self.window.tk.call('ttk::combobox::PopdownWindow',str(self.source_box))
        count=int(self.window.tk.call(pop+'.f.l','size'))
        for index,value in enumerate(self.source_box.cget('values')):
            if index>=count:break
            self.window.tk.call(pop+'.f.l','itemconfigure',index,'-background',EDIT_CHANGED if int(value,16) not in used else 'white')

    def category_changed(self,event=None):
        self.update_source_choices(choose_valid=self.cat==17);self.queue_preview()

    def build_flags(self):
        page=self.sections['flags'];mask,flag=(self.initial[r] for r in availability.refs(self.c,self.cat,self.index))
        original=self.c.default(availability.refs(self.c,self.cat,self.index)[1])
        from koctool.ui.availability_choice import AvailabilityChoice
        from koctool.model.availability_values import policy
        self.flag=AvailabilityChoice(page,current=flag,original=original,
            unlocks=policy(self.c,availability.refs(self.c,self.cat,self.index)[1]),hidden=availability.hidden_flag(self.c.modern),
            state=lambda v:availability.state(1,v,self.c.modern),command=self.availability_changed)
        self.flag.pack(fill='x',pady=(0,10))
        self.summary=ttk.Label(page);self.summary.pack(anchor='w',pady=(0,10))
        group=self.compatibility_frame=ttk.LabelFrame(page,text='Body-shape compatibility / 体型適合',padding=6);group.pack(fill='x')
        self.shape_checks=[];self.shape_columns=2
        for i in range(16):
            en,jp=availability.SHAPES[i] if i<(12 if self.c.modern else 8) else (f'Unknown bit {i}','未確認')
            var=self.bits[i]=tk.BooleanVar(page,bool(mask&(1<<i)))
            box=ttk.Checkbutton(group,text=f'{1<<i:04X} · {en} / {jp}',variable=var,command=self.compatibility_changed)
            box.grid(row=i//2,column=i%2,sticky='w',padx=2,pady=1);self.shape_checks.append(box)
            if self.protected:box.state(['disabled'])
        ttk.Label(page,text='Body shape selects the fitted geometry, not height or muscular build. Keep at least one shape selected, including for Hidden parts. Linked parts need a shared shape.',wraplength=565,justify='left').pack(fill='x',pady=(8,0))
        self.flag_summary()
        if self.protected:
            self.flag.set_enabled(False);ttk.Label(page,text='Calls 0136–014F: original availability is protected.').pack(anchor='w',pady=8)
        suggested=availability.suggested_mask(self.c,self.cat,self.index)
        if suggested and not self.protected:
            ttk.Button(page,text='Suggested Mask',command=lambda:(self.set_mask(suggested),self.queue_preview())).pack(anchor='w',pady=8)
        if self.cat in (0,15):ttk.Label(page,text='Original available heads allow all 12 known shapes (0FFF).' if self.c.modern else 'Original available heads allow all 8 known shapes (00FF).',wraplength=565).pack(anchor='w',pady=(4,0))

    def flag_summary(self):
        mask=sum(1<<i for i,v in self.bits.items() if v.get())
        from koctool.viewers.availability_status import effective_state,LABELS
        try:flag=self.flag.value()
        except ValueError as exc:self.summary.configure(text=str(exc));return
        state=effective_state(self.layout,availability,flag,mask=mask)
        self.summary.configure(text=f'Result: 0x{mask:04X} · {LABELS[state]} ({flag:04X})')

    def availability_changed(self,event=None):
        mask=sum(1<<i for i,v in self.bits.items() if v.get())
        if not self.protected:
            self.set_mask(availability.enabled_mask(self.c,self.cat,self.index,mask))
        self.compatibility_changed()

    def compatibility_changed(self):
        self.flag_summary();self.queue_preview()
        chain=getattr(self,'chain_editor',None)
        if chain is not None:chain.validate()

    def set_mask(self,value):
        for i,var in self.bits.items():var.set(bool(value&(1<<i)))
        self.flag_summary()

    def build_colours(self):
        page=self.sections['colours']
        if self.cat not in (0,15,*range(6,15),17):
            ttk.Label(page,text='No default colors for this part.').pack(anchor='w');return
        from koctool.model.part_colour_transfer import palette_kind,menu_colour
        from koctool.viewers.palette_picker import PaletteChip
        ttk.Label(page,text='Choose a swatch or edit its color and shade IDs. Unset uses the game’s default.',wraplength=565).pack(anchor='w',pady=(0,12))
        grid=ttk.Frame(page);grid.pack(fill='x')
        for col,title in enumerate(('Channel','Color ID','Shade ID','Swatch','Unset')):ttk.Label(grid,text=title).grid(row=0,column=col,padx=6,pady=2)
        for ch in range(details.colour_count(self.c.modern,self.cat)):
            r=self.c.part_palette(self.cat,self.index,ch);kind=palette_kind(self.c.modern,self.cat,ch);raw=self.initial[r]
            value=menu_colour(self.c.assets,raw,kind)
            label=(('Skin','Hair','Eyes','Color 1','Color 2') if self.c.modern else ('Hair','Eyes','Color 1','Color 2') if self.cat==0 else ('Color 1','Color 2'))[ch] if self.cat in (0,15) else f'Color {ch+1}'
            colour=tk.StringVar(page,f'{value&255:04X}');shade=tk.StringVar(page,f'{value>>8:04X}');unset=tk.BooleanVar(page,(raw&255)==255 or raw>>8==255)
            ttk.Label(grid,text=label).grid(row=ch+1,column=0,sticky='w',padx=6,pady=3)
            for column,var in ((1,colour),(2,shade)):
                field=ttk.Entry(grid,textvariable=var,width=7);field.grid(row=ch+1,column=column,padx=6)
                field.bind('<FocusOut>',lambda e:self.queue_preview())
            def choose(v,action,ch=ch):
                if action=='begin':return True
                if action in ('accept','restore'):
                    item=self.colours[ch];item[1].set(f'{v&255:04X}');item[2].set(f'{v>>8:04X}');item[3].set(False);item[4].set(v);self.queue_preview()
                if action in ('accept','restore','cancel') and not self.closed:self.window.grab_set()
            chip=PaletteChip(grid,self.c.assets,kind,label,value,choose)
            chip.grid(row=ch+1,column=3,padx=10)
            ttk.Checkbutton(grid,variable=unset,command=self.queue_preview).grid(row=ch+1,column=4,padx=10)
            self.colours[ch]=(r,colour,shade,unset,chip)
            self.colour_original[r]=(raw,colour.get(),shade.get(),unset.get())
        if self.cat in (0,15) and self.c.modern:
            raw=self.initial[self.c.part_head_flags(self.cat,self.index)]
            self.fabric=tk.BooleanVar(page,bool(raw&2));self.fixed_hair=tk.BooleanVar(page,bool(raw&4))
            self.palette=tk.BooleanVar(page,bool(self.initial[self.ref('palette_mode')]))
            ttk.Checkbutton(page,text='Enable palette controls',variable=self.palette,command=self.queue_preview).pack(anchor='w',pady=(8,2))
            ttk.Checkbutton(page,text='Apply mask / fabric colors (0002)',variable=self.fabric,command=self.queue_preview).pack(anchor='w',pady=2)
            ttk.Checkbutton(page,text='Keep hair texture colors (0004)',variable=self.fixed_hair,command=self.queue_preview).pack(anchor='w',pady=2)
            ttk.Label(page,text='Entrance skin, hair and eyes may inherit the Match head’s colors.',wraplength=565).pack(anchor='w',pady=(6,0))
        elif self.cat in (0,15):
            raw=self.initial[self.c.part_head_flags(self.cat,self.index)]
            self.no_mask=tk.BooleanVar(page,bool(raw&0x100));self.fixed_hair=tk.BooleanVar(page,bool(raw&0x200))
            ttk.Checkbutton(page,text='Disable mask / fabric colors (0100)',variable=self.no_mask,command=self.queue_preview).pack(anchor='w',pady=(8,2))
            ttk.Checkbutton(page,text='Keep hair texture colors (0200)',variable=self.fixed_hair,command=self.queue_preview).pack(anchor='w',pady=2)

    def build_previews(self):
        self.model_note=ttk.Label(self.model_frame,text='Loading preview…',width=1)
        self.model_note.pack(fill='x',pady=(0,6))
        self.model_host=ttk.Frame(self.model_frame);self.model_host.pack(fill='both',expand=True)
        self.layer_host=ttk.Frame(self.model_frame)
        self.texture_choice=ttk.Combobox(self.texture_frame,state='disabled',width=12,height=15)
        self.texture_choice.pack(fill='x',pady=(0,8));self.texture_choice.bind('<<ComboboxSelected>>',self.select_texture)
        self.picture=tk.Canvas(self.texture_frame,background='#505050',highlightthickness=0,width=220,height=280)
        self.picture.pack(fill='both',expand=True)
        self.texture_item=self.picture.create_image(0,0,state='hidden')
        self.picture.bind('<Configure>',self.resize_texture)
        self.texture_note=ttk.Label(self.texture_frame,text='Loading textures…\n ',width=1,wraplength=225,justify='left')
        self.texture_note.pack(fill='x',pady=(8,0))

    def resize_form(self,event=None):
        if self.closed:return
        width=max(220,self.form.content.winfo_width()-26)
        def wrap(widget):
            for child in widget.winfo_children():
                if isinstance(child,ttk.Label) and int(child.cget('wraplength') or 0)>0 and int(child.cget('wraplength') or 0)!=width:
                    child.configure(wraplength=width)
                wrap(child)
        wrap(self.form.content)
        required=sum(max(w.winfo_reqwidth() for w in self.shape_checks[col::2])+4 for col in (0,1))+16
        columns=2 if width>=required else 1
        if columns!=self.shape_columns:
            self.shape_columns=columns
            for i,check in enumerate(self.shape_checks):check.grid(row=i//columns,column=i%columns)

    def queue_preview(self):
        if self.closed or not hasattr(self,'jobs'):return
        # Reject an earlier result even during the dropdown's debounce delay.
        self.cancelled.set()
        if self.preview_job is not None:self.window.after_cancel(self.preview_job)
        self.preview_job=self.window.after(250,self.refresh_assets)

    def values(self):
        values=dict(self.initial);values.update(self.chain_drafts)
        values[self.c.part(self.cat,self.index)]=self.name.get()
        values[self.ref('source')]=details.parse_id(self.source.get())
        if self.category_options:values[self.category_ref]=self.category_options[self.category.current()][0]
        if self.cat in details.LINK_CATEGORIES:
            values[self.ref('link_category')],values[self.ref('link_index')]=self.link_values()
        maskref,flagref=availability.refs(self.c,self.cat,self.index)
        values[maskref]=sum(1<<i for i,v in self.bits.items() if v.get());values[flagref]=self.flag.value()
        for r,colour,shade,unset,chip in self.colours.values():
            c,s=details.parse_id(colour.get()),details.parse_id(shade.get())
            if not unset.get() and (c>255 or s>255):raise ValueError('Color and shade IDs must each fit one byte (0000–00FF).')
            old,oc,os,ou=self.colour_original[r]
            from koctool.model.part_colour_transfer import raw_colour
            values[r]=old if (colour.get(),shade.get(),unset.get())==(oc,os,ou) else (65535 if self.c.modern else 255) if unset.get() else raw_colour(self.c.assets,c|(s<<8))
        if self.cat in (0,15) and not self.c.modern:values[self.ref('model')]=values[self.ref('source')]
        if self.cat in (0,15) and not self.c.modern:
            r=self.c.part_head_flags(self.cat,self.index)
            values[r]=(self.initial[r]&~0x300)|(0x100 if self.no_mask.get() else 0)|(0x200 if self.fixed_hair.get() else 0)
        if self.cat in (0,15) and self.c.modern:
            r=self.c.part_head_flags(self.cat,self.index)
            values[r]=(self.initial[r]&~6)|(2 if self.fabric.get() else 0)|(4 if self.fixed_hair.get() else 0)
            old=self.initial[self.ref('palette_mode')]
            values[self.ref('palette_mode')]=(old or 1) if self.palette.get() else 0
        return values

    def restore_fields(self,values):
        return (self.layout.restore_refs-set(self.refs))|{r for r in self.restores if values[r]==self.c.default(r)}

    def detail_tab_changed(self,event=None):
        if self.detail_tabs.select()==str(self.form):self.chain_preview.clear()
        if self.chain_editor:self.queue_preview()

    def pending_assets(self):
        pending=dict(self.layout.drafts);pending.update(self.values());pending.update(self.chain_preview)
        # Unchanged blank names and reserved native values remain byte-identical.
        return details.preview_assets(self.c,pending,restore=self.restore_fields(pending))

    def refresh_assets(self):
        if self.closed:return
        if self.preview_job is not None:self.window.after_cancel(self.preview_job);self.preview_job=None
        self.cancelled.set();self.cancelled=Event();self.generation+=1
        # Leave both viewers mounted and keep the last frame until its
        # replacement is ready. Clearing/unmapping here causes visible flicker.
        try:self.preview=self.pending_assets()
        except (ValueError,IndexError,KeyError) as exc:
            self.preview_failed(exc);return
        self.error.configure(text='');self.render_model()

    def preview_failed(self,exc):
        note=' Previous preview kept.' if self.has_preview else ''
        self.error.configure(text=f'{exc}{note}')
        if not self.has_preview:
            self.model_note.configure(text='Preview unavailable.')
            self.clear_textures('No preview for this selection.')
        else:self.model_note.configure(text='Previous preview kept.')

    def clear_textures(self,message):
        self.picture.itemconfigure(self.texture_item,image='',state='hidden')
        self.texture_cards=[];self.texture_image=None;self.images.clear()
        self.texture_choice.configure(values=(),state='disabled');self.texture_choice.set('')
        self.texture_note.configure(text=message)

    def show_textures(self,result):
        cards=result['cards'];slots=result.get('part_slots')
        if slots is not None:cards=[c for c in cards if c.get('slot') in slots or c.get('slot') is None]
        self.texture_cards=cards
        if not cards:self.clear_textures('This part has no texture preview.');return
        self.texture_choice.configure(values=tuple(f"{c['file_id']:04X} · Picture {c['picture']:04X}" for c in cards),state='readonly')
        # File IDs change with the set; keep the same picture/part slot.
        fallback=next((i for i,c in enumerate(cards) if self.texture_role(c)==self.selected_texture_role),0)
        choice=next((i for i,c in enumerate(cards) if (c['file_id'],c['picture'])==self.selected_texture),fallback)
        self.texture_choice.current(choice);self.select_texture()

    @staticmethod
    def texture_role(card):
        return card.get('component'),card.get('slot'),card['picture']

    def select_texture(self,event=None):
        index=self.texture_choice.current()
        if not 0<=index<len(self.texture_cards):return
        card=self.texture_cards[index];self.texture_image=card['image'];self.selected_texture=(card['file_id'],card['picture']);self.selected_texture_role=self.texture_role(card)
        self.texture_note.configure(text=f"Texture {card['file_id']:04X} · {self.texture_image.width} × {self.texture_image.height}\nShown with the selected default colors.")
        self.draw_texture()

    def resize_texture(self,event=None):
        if self.closed:return
        if self.picture_job is not None:self.window.after_cancel(self.picture_job)
        self.picture_job=self.window.after(40,self.draw_texture)

    def draw_texture(self):
        if self.picture_job is not None:self.window.after_cancel(self.picture_job)
        self.picture_job=None
        if self.closed or self.texture_image is None:return
        width=max(1,self.picture.winfo_width()-16);height=max(1,self.picture.winfo_height()-16)
        scale=min(width/self.texture_image.width,height/self.texture_image.height)
        size=(max(1,round(self.texture_image.width*scale)),max(1,round(self.texture_image.height*scale)))
        from koctool.ui.texture_display import display_rgba
        picture=display_rgba(self.texture_image,ignore_ps2=True).resize(size,Image.Resampling.NEAREST)
        image=ImageTk.PhotoImage(picture,master=self.window)
        self.picture.itemconfigure(self.texture_item,image=image,state='normal')
        self.picture.coords(self.texture_item,self.picture.winfo_width()//2,self.picture.winfo_height()//2)
        # Keep the old PhotoImage alive until the canvas has its replacement.
        self.images=[image]

    def render_model(self):
        if self.cat in ((1,18) if self.c.modern else (1,)) or self.cat>=(21 if self.c.modern else 19):
            self.model_note.configure(text='No standalone model for this option.')
            self.clear_textures('No texture for this option.');return
        from koctool.model.part_preview import preview_selection
        try:
            state=preview_selection(self.preview,self.e.selection,self.cat,self.index)
            state.preview_chain=bool(self.chain_editor and self.detail_tabs.select()==str(self.chain_tab))
        except (ValueError,IndexError,StopIteration) as exc:
            self.preview_failed(exc);return
        if self.viewer is None:
            from koctool.viewers.EditModeViewer import PartViewport
            self.viewer=PartViewport(self.model_host,self.layer_host,isolated=True)
        self.model_note.configure(text='Updating preview…' if self.has_preview else 'Loading preview…')
        cancelled=self.cancelled;assets=self.preview;generation=self.generation
        def loaded(result):
            if self.closed or cancelled.is_set() or generation!=self.generation or result is None:return
            self.viewer.show_result(result,False,preserve_view=True);self.show_textures(result)
            self.has_preview=True
            self.model_note.configure(text='Drag to rotate. Scroll to zoom.')
        def failed(exc):
            if not self.closed and not cancelled.is_set() and generation==self.generation:self.preview_failed(exc)
        self.jobs.submit(lambda:assets.prepare(state,cancelled),loaded,failed)

    def defaults(self):
        self.chain_drafts.clear();self.chain_preview.clear()
        values={r:self.c.default(r) for r in self.refs};values.update(availability.compatibility_defaults(self.c,self.cat,self.index));self.initial=values;self.restores=set(self.refs)
        self.name.set(values[self.c.part(self.cat,self.index)]);self.source.set(f"{values[self.ref('source')]:04X}")
        if self.category_options:self.set_category(values[self.category_ref])
        self.update_source_choices();self.restore_links()
        mask,flag=(values[r] for r in availability.refs(self.c,self.cat,self.index));self.set_mask(mask);self.flag.set(flag);self.flag_summary()
        from koctool.model.part_colour_transfer import menu_colour,palette_kind
        for ch,(r,colour,shade,unset,chip) in self.colours.items():
            raw=values[r];v=menu_colour(self.c.assets,raw,palette_kind(self.c.modern,self.cat,ch));colour.set(f'{v&255:04X}');shade.set(f'{v>>8:04X}');unset.set((raw&255)==255 or raw>>8==255);chip.set(v)
            self.colour_original[r]=(raw,colour.get(),shade.get(),unset.get())
        if self.cat in (0,15) and not self.c.modern:
            raw=values[self.c.part_head_flags(self.cat,self.index)];self.no_mask.set(bool(raw&0x100));self.fixed_hair.set(bool(raw&0x200))
        if self.cat in (0,15) and self.c.modern:
            raw=values[self.c.part_head_flags(self.cat,self.index)];self.fabric.set(bool(raw&2));self.fixed_hair.set(bool(raw&4));self.palette.set(bool(values[self.ref('palette_mode')]))
        if self.chain_editor:
            self.chain_editor.reset_defaults()
        self.refresh_assets()

    def apply(self):
        if self.chain_editor and self.chain_editor.dirty and self.chain_editor.validate() is None:
            self.detail_tabs.select(self.chain_tab);return
        if self.snapshot!=self.e._project_token() or self.c.source.data is not self.layout.catalogue.source.data:
            self.error.configure(text='Project content changed. Close and reopen Part Details before applying.');return
        try:
            values=self.values()
            if not self.protected and self.row['name'].strip() and not values[availability.refs(self.c,self.cat,self.index)[0]]:
                raise ValueError('Select at least one body shape. Use Hidden to hide the part without clearing compatibility.')
            pending=dict(self.layout.drafts);pending.update(values)
            restored=self.restore_fields(pending)
            self.c.edited_many(pending,restore=restored)
        except (ValueError,UnicodeError) as exc:self.error.configure(text=str(exc));return
        for r,value in values.items():
            self.layout.remember_default(r)
            if r in restored:self.layout.restore_refs.add(r)
            else:self.layout.restore_refs.discard(r)
            if r.kind=='part' and r not in restored and value!=self.c.read(r):value=self.c.normalize(r,value)
            if self.c.read(r)==value:self.layout.drafts.pop(r,None)
            else:self.layout.drafts[r]=value
        if self.cat==0 and self.c.modern:self.layout.head_order.groups[self.index]=values[self.ref('subgroup')]
        self.panel.refresh(self.index);self.layout.queue_buttons();self.close()
        self.panel.selected()

    def dispose(self):
        if self.closed:return
        self.closed=True;self.cancelled.set();self.jobs.close()
        if self.chain_editor:self.chain_editor.close();self.chain_editor=None
        for name in ('preview_job','picture_job'):
            if getattr(self,name,None) is not None:self.window.after_cancel(getattr(self,name));setattr(self,name,None)
        if self.viewer:self.viewer.dispose()
        self.images.clear();self.texture_cards=[];self.texture_image=None;self.bits.clear();self.colours.clear()
        self.window._part_details=None
        # Release Tcl variables on the UI thread, including after a parent close.
        for name,value in tuple(vars(self).items()):
            if isinstance(value,tk.Variable):setattr(self,name,None)

    def close(self):
        self.dispose();self.window.destroy()
