"""Scrollable source/edit tables backed by stable native text references."""
from koctool.ui.theme import EDIT_CHANGED, EDIT_SAVED, ROW_FOREGROUND
from dataclasses import dataclass
import tkinter as tk
from koctool.ui.layout import batched_layout
from koctool.ui.theme import EDITOR_GAP, NAV_BUTTON_PADDING, NAV_BUTTON_GAP, NAV_RAIL_PADDING
import unicodedata
from tkinter import ttk
from koctool.viewers.EditModeViewer import ScrollFrame


@dataclass(frozen=True)
class CatalogueRow:
    ref: object = None
    label: str = ''
    code: int | None = None
    detail: bool = False
    context: str = ''
    context_ref: object = None
    buttons: tuple = ()


@dataclass(frozen=True)
class CatalogueGroup:
    key: str
    title: str
    rows: object
    ref: object = None
    part: int | None = None
    sound: str | None = None
    note: str = ''
    buttons: tuple = ()
    move_names: tuple | None = None


class AudioCell:
    """The audio controller's button interface, drawn in a table cell."""
    def __init__(self, rows, iid):
        self.rows=rows;self.iid=iid;self.generation=rows.generation

    def winfo_exists(self):
        return (self.rows.frame.winfo_exists() and self.generation==self.rows.generation
                and self.rows.table.exists(self.iid))

    def configure(self, **options):
        if self.winfo_exists() and 'text' in options:
            self.rows.table.set(self.iid,'sound',options['text'])
            button=self.rows.action_buttons.get((self.iid,'sound'))
            if button:button.configure(text=options['text'])


class TextRows:
    def __init__(self,layout,parent):
        self.layout=layout;self.group=None;self.items={};self.generation=0
        self.row_values={};self.row_tags={}
        self.editor=None;self.editing=None;self.preview_job=None;self.filter_job=None
        self.needs_render=True;self.disposed=False;self.rendering=False
        self.action_buttons={};self.button_pool={};self.action_job=None;self.drawing_actions=False
        self.input_cells={};self.input_pool=[];self.input_photos={}
        self.frame=ttk.Frame(parent);self.frame.pack(fill='both',expand=True)
        self.heading=ttk.Label(self.frame,font=('Segoe UI',10,'bold'));self.heading.pack(anchor='w',pady=(4,8))
        search=ttk.Frame(self.frame);search.pack(fill='x',pady=(0,6))
        ttk.Label(search,text='Search').pack(side='left',padx=(0,6))
        self.query=tk.StringVar(parent,'');ttk.Entry(search,textvariable=self.query).pack(fill='x',expand=True)
        self.query_trace=self.query.trace_add('write',lambda *a:self.filter_changed())
        grid=ttk.Frame(self.frame);grid.pack(fill='both',expand=True)
        grid.rowconfigure(0,weight=1);grid.columnconfigure(0,weight=1)
        probe=ttk.Button(self.frame,text='Import');height=probe.winfo_reqheight()+2;probe.destroy()
        ttk.Style(self.frame).configure('Catalogue.Treeview',rowheight=height)
        ttk.Style(self.frame).map('Catalogue.Treeview',background=[('selected','#dcecff')],foreground=[('selected',ROW_FOREGROUND)])
        self.table=ttk.Treeview(grid,columns=('current','new','buttons','type','sound','import','reset'),show='headings',displaycolumns=('current','new','type','sound','import'),selectmode='browse',style='Catalogue.Treeview')
        for key,title in (('current','Default Text'),('new','Editable Text'),('buttons','Buttons'),('type','Attire'),('sound','Sound'),('import','Import'),('reset','Reset')):
            self.table.heading(key,text=title)
            action=key in ('sound','import','reset')
            self.table.column(key,width=70 if action else 240,minwidth=70 if action else 90,stretch=not action)
        self.table.tag_configure('readonly',foreground='#777777')
        self.table.column('type',width=130,minwidth=130,stretch=False)
        self.table.column('buttons',width=140,minwidth=140,stretch=False)
        self.table.tag_configure('changed',background=EDIT_CHANGED,foreground=ROW_FOREGROUND)
        self.table.tag_configure('saved',background=EDIT_SAVED,foreground=ROW_FOREGROUND)
        self.table.grid(row=0,column=0,sticky='nsew')
        y=ttk.Scrollbar(grid,orient='vertical',command=self.scroll_y);y.grid(row=0,column=1,sticky='ns')
        x=ttk.Scrollbar(grid,orient='horizontal',command=self.scroll_x);x.grid(row=1,column=0,sticky='ew')
        self.table.configure(yscrollcommand=lambda *a:self.scrolled(y,*a),xscrollcommand=lambda *a:self.scrolled(x,*a))
        actions=ttk.Frame(self.frame);actions.pack(fill='x',pady=8)
        self.reset_selected_button=ttk.Button(actions,text='Reset Selected',command=self.reset_selected);self.reset_selected_button.pack(side='right')
        self.audio_selection=None
        self.count=ttk.Label(self.frame,anchor='w');self.count.pack(fill='x',pady=(5,0))
        self.add_voice_button=ttk.Button(self.frame,text='Add Voice…',command=self.add_voice)
        self.table.bind('<<TreeviewSelect>>',self.selected)
        self.table.bind('<Button-1>',self.clicked)
        self.table.bind('<Double-1>',self.double_clicked)
        self.menu=tk.Menu(self.table,tearoff=False)
        self.menu.add_command(label='Edit Text',command=lambda:self.start_edit(self.table.focus()))
        if hasattr(layout,'view_hex'):
            self.menu.add_command(label='View Hex',command=lambda:layout.view_hex(ref=self.items[self.table.focus()].ref))
        from koctool.ui.table_context_menu import register,copy,paste
        register(self.table,self.paste_text,self.can_paste_text)
        self.menu.add_separator()
        self.menu.add_command(label='Copy',command=lambda:copy(self.table,getattr(self,'context_column','new')))
        self.menu.add_command(label='Paste',command=lambda:paste(self.table,'new'))
        self.table.bind('<Button-3>',self.context_menu)
        self.table.bind('<F2>',lambda event:self.start_edit(self.table.focus()))
        self.table.bind('<Return>',lambda event:self.start_edit(self.table.focus()))
        self.table.bind('<MouseWheel>',self.wheel)
        self.table.bind('<Configure>',lambda event:(self.position_editor(),self.queue_actions()))
        self.frame.bind('<Map>',lambda event:self.activate())

    def activate(self):
        if self.disposed or self.group is None:return
        if self.needs_render:self.render();return
        # Retain row widgets, selection and scrolling when revisiting a page.
        for iid,row in self.items.items():
            original=self.layout.original_value(row)
            value=self.layout.drafts.get(row.ref,self.value(row))
            for column,text in (('current',self.display(original)),('new',self.display(value)),('type',self.context_value(row))):
                if self.table.set(iid,column)!=text:
                    self.table.set(iid,column,text);self.row_values.pop(iid,None)
        self.layout.configure_caption(self.heading,self.group)
        if self.table.selection():self.selected()
        else:self.layout.table_model_visibility(self)
        self.update_styles()

    def add_voice(self):
        row=self.items.get(self.table.focus())
        if row is None or row.code is None or self.layout.e.busy:return
        from koctool.viewers.sound_add_dialog import AddSoundDialog
        return AddSoundDialog(self.layout,self.group.sound,row.code,self.layout.catalogue.read(row.ref))

    def filter_changed(self):
        self.finish_edit();self.layout.stop_audio()
        if self.filter_job:self.frame.after_cancel(self.filter_job)
        self.filter_job=self.frame.after(120,self.apply_filter)

    def apply_filter(self):
        self.filter_job=None;self.render()

    def select(self,group):
        self.finish_edit();self.cancel_preview();self.group=group
        self.table.yview_moveto(0)
        if self.filter_job:self.frame.after_cancel(self.filter_job);self.filter_job=None
        self.query.set('')
        if self.filter_job:self.frame.after_cancel(self.filter_job);self.filter_job=None
        self.render()

    @staticmethod
    def display(value):return value.replace('\r','').replace('\n',' ↵ ')

    @batched_layout(lambda self:self.frame)
    def render(self):
        if self.disposed or self.group is None:return
        self.needs_render=True
        g=self.group;l=self.layout
        if g.sound in ('profile.voice1','profile.voice2'):self.add_voice_button.pack(anchor='w',pady=6)
        else:self.add_voice_button.pack_forget()
        # Establish headings and action columns while a page is still hidden.
        # Callable file catalogues remain lazy; they have no context column.
        static_rows=g.rows() if callable(g.rows) and (g.part in (0,15) or g.sound) else () if callable(g.rows) else g.rows
        attire=g.part in (6,11,17) and any(r.context or r.context_ref for r in static_rows)
        translation=not attire and any(r.context for r in static_rows)
        inputs=any(r.buttons for r in static_rows)
        columns=('current','new') if getattr(self,'move_panel',None) else ('current','new')+(('buttons',) if inputs else ())+('type','sound','import')
        if tuple(self.table.cget('displaycolumns'))!=columns:self.table.configure(displaycolumns=columns)
        self.table.column('buttons',width=max(140,max((len(r.buttons)*27+5 for r in static_rows),default=0)))
        sound=bool(g.sound) and any(r.code not in (None,65535) and not r.detail for r in static_rows)
        imports=sound or g.part is not None and any(r.code is not None and not r.detail for r in static_rows)
        for key,title in (('type','Text Type' if g.move_names is not None else 'Attire' if attire else 'English' if translation else ''),('sound','Sound' if sound else ''),('import','Import' if imports else '')):
            if self.table.heading(key,'text')!=title:self.table.heading(key,text=title)
        l.configure_caption(self.heading,g)
        if not self.frame.winfo_viewable():return
        self.finish_edit();self.cancel_preview();self.layout.stop_audio()
        self.rendering=True;self.generation+=1
        selected=self.items.get(self.table.focus())
        previous_order=tuple(self.items);previous=set(self.items);self.items={};chosen=None
        rows=g.rows() if callable(g.rows) else g.rows
        if g.ref:rows=(CatalogueRow(g.ref,detail=True,context='Category name' if g.move_names is not None else ''),)+tuple(rows)
        normalize=lambda s:unicodedata.normalize('NFKC',s).casefold()
        needle=normalize(self.query.get());total=len(rows)
        truncated=False
        for n,row in enumerate(rows):
            original=l.original_value(row);value=l.drafts.get(row.ref,self.value(row))
            if needle and needle not in normalize(original) and needle not in normalize(value):continue
            if len(self.items)>=getattr(self,'limit',total):truncated=True;break
            iid=str(n);self.items[iid]=row
            sound='Play' if g.sound and row.code not in (None,65535) and not row.detail else ''
            can_import=not row.detail and (g.part is not None and row.code is not None or bool(sound))
            values=(self.display(original),self.display(value),'',self.context_value(row),sound,
                'Import' if can_import else '','Reset' if row.ref is not None or can_import else '')
            if iid not in previous:self.table.insert('','end',iid=iid,values=values)
            elif self.row_values.get(iid)!=values:self.table.item(iid,values=values)
            self.row_values[iid]=values
            if row==selected:chosen=iid
        removed=previous-self.items.keys()
        if removed:
            self.table.delete(*removed)
            for iid in removed:self.row_values.pop(iid,None);self.row_tags.pop(iid,None)
        if previous_order!=tuple(self.items):self.table.set_children('',*self.items)
        self.count.configure(text=f'{len(self.items):,} of {total:,} entries'+(' · Refine Search to find other entries.' if truncated else ''))
        if self.items:
            if chosen is None:chosen=next((iid for iid,row in self.items.items() if g.part is not None and
                row.code is not None and not row.detail),next(iter(self.items)))
            self.table.selection_set(chosen);self.table.focus(chosen)
        selected=self.table.selection()
        l.table_model_visibility(self,self.items.get(selected[0]) if selected else None)
        self.needs_render=False;self.rendering=False
        # Reusing the same item ID may not emit TreeviewSelect for a new group.
        if selected:self.selected()
        else:self.update_styles()
        self.queue_actions()

    def scrolled(self,scrollbar,*args):
        scrollbar.set(*args)
        if not self.rendering:self.queue_actions()

    def queue_actions(self):
        if not self.disposed and self.action_job is None:self.action_job=self.frame.after_idle(self.draw_actions)

    def draw_actions(self):
        """Reuse stationary screen-row buttons; scrolling only rebinds actions."""
        if self.disposed or self.drawing_actions:return
        self.drawing_actions=True
        if self.action_job:self.frame.after_cancel(self.action_job);self.action_job=None
        visible={}
        if self.frame.winfo_viewable():
            columns=self.table.cget('displaycolumns');actions=sum(self.table.column(c,'width') for c in columns if c not in ('current','new'))
            width=max(90,(self.table.winfo_width()-actions-4)//2)
            for column in ('current','new'):
                if self.table.column(column,'width')!=width:self.table.column(column,width=width)
            y=0;view_height=self.table.winfo_height()
            while y<view_height:
                iid=self.table.identify_row(y)
                box=self.table.bbox(iid) if iid else ()
                if not box:y+=5;continue
                # Visit each visible row once instead of scanning every five pixels.
                y=max(y+1,box[1]+box[3])
                for column in ('sound','import'):
                    if column not in columns:continue
                    value=self.table.set(iid,column)
                    box=self.table.bbox(iid,column)
                    if value and box:
                        x,top,width,height=box
                        if top<self.table.winfo_height() and x<self.table.winfo_width() and x+width>0:visible[iid,column]=(value,box)
        self.action_buttons={};used=set();indices={}
        for key,(text,box) in visible.items():
            iid,column=key;slot=indices.get(column,0);indices[column]=slot+1;poolkey=slot,column;used.add(poolkey)
            button=self.button_pool.get(poolkey)
            if button is None:
                button=ttk.Button(self.table,takefocus=False)
                button.configure(command=lambda b=button:self.action(*b.row_action))
                button.bind('<MouseWheel>',self.wheel)
                self.button_pool[poolkey]=button
            button.row_action=key;self.action_buttons[key]=button
            if button.cget('text')!=text:button.configure(text=text)
            button.state(['disabled'] if column=='reset' and not self.layout.row_can_reset(self.group,self.items[iid]) else ['!disabled'])
            x,y,w,h=box;placement=(x+2,y,w-4,h)
            if getattr(button,'placement',None)!=placement or not button.winfo_manager():
                button.place(x=placement[0],y=y,width=w-4,height=h);button.placement=placement
        for key,button in self.button_pool.items():
            if key not in used and button.winfo_manager():button.place_forget()
        self.draw_inputs()
        self.position_editor()
        self.drawing_actions=False

    def draw_inputs(self):
        """Keep controller artwork aligned with its source row while scrolling."""
        from koctool.viewers.controller_input import controller_photo
        self.input_cells={};used=0
        if self.frame.winfo_viewable() and 'buttons' in self.table.cget('displaycolumns'):
            selected=set(self.table.selection())
            for iid,row in self.items.items():
                if not row.buttons:continue
                box=self.table.bbox(iid,'buttons')
                if not box:continue
                x,y,w,h=box
                if y<0 or x>=self.table.winfo_width() or x+w<=0:continue
                if used==len(self.input_pool):
                    label=tk.Label(self.table,borderwidth=0,highlightthickness=0,anchor='w')
                    label.bind('<MouseWheel>',self.wheel)
                    label.bind('<Button-1>',lambda event,b=label:self.select_input(b.row_id))
                    self.input_pool.append(label)
                label=self.input_pool[used];used+=1;label.row_id=iid
                photo=self.input_photos.get(row.buttons)
                if photo is None:
                    photo=controller_photo(row.buttons,self.table);self.input_photos[row.buttons]=photo
                tags=self.table.item(iid,'tags')
                background='#dcecff' if iid in selected else EDIT_CHANGED if 'changed' in tags else EDIT_SAVED if 'saved' in tags else 'white'
                label.configure(image=photo,background=background)
                label.place(x=x+2,y=y,width=w-4,height=h)
                self.input_cells[iid]=label
        for label in self.input_pool[used:]:label.place_forget()

    def select_input(self,iid):
        self.finish_edit();self.table.selection_set(iid);self.table.focus(iid)
        self.table.focus_set()
        return 'break'

    def update_styles(self):
        selected=self.table.selection()
        for iid,row in self.items.items():
            status=self.layout.row_status(self.group,row)
            tags=(status,) if status else ('readonly',) if row.ref is None else ()
            if self.row_tags.get(iid)!=tags:self.table.item(iid,tags=tags);self.row_tags[iid]=tags
        if self.frame.winfo_viewable():
            self.layout.show_replacement_reference(self.group,self.items.get(selected[0]) if selected else None)
        self.queue_actions()
        self.layout.queue_buttons()

    def reset_selected(self):
        self.finish_edit();self.cancel_preview()
        selected=self.table.selection()
        if selected and selected[0] in self.items:self.layout.reset_row(self.group,self.items[selected[0]])

    def action(self,iid,column):
        if iid not in self.items:return
        self.finish_edit();self.table.selection_set(iid);self.table.focus(iid)
        row=self.items[iid]
        if column=='sound':self.layout.play(self.group.sound,row.code,AudioCell(self,iid))
        elif column=='reset':self.cancel_preview();self.layout.reset_row(self.group,row)
        else:self.layout.import_option(self.group,row,self.action_buttons.get((iid,column)))

    def clicked(self,event):
        self.finish_edit()
        iid=self.table.identify_row(event.y);column=self.table.identify_column(event.x)
        if iid not in self.items:return
        self.table.selection_set(iid);self.table.focus(iid)
        self.table.focus_set()
        # The Treeview class binding would steal focus from the cell editor.
        return 'break'

    def can_paste_text(self,iid,key):
        row=self.items.get(iid)
        return (key=='new' and row is not None and row.ref is not None and not self.layout.e.busy
                and getattr(self.layout,'editable',lambda ref:True)(row.ref))

    def paste_text(self,iid,key,value):
        self.finish_edit();row=self.items[iid]
        value=self.layout.draft(row.ref,value)
        self.table.set(iid,'new',self.display(value));self.row_values.pop(iid,None);self.update_styles()

    def context_menu(self,event):
        self.finish_edit();iid=self.table.identify_row(event.y)
        if iid not in self.items:return
        self.table.selection_set(iid);self.table.focus(iid)
        ref=self.items[iid].ref
        editable=ref is not None and getattr(self.layout,'editable',lambda ref:True)(ref)
        self.menu.entryconfigure(0,state='normal' if editable else 'disabled')
        from koctool.ui.table_context_menu import column
        self.context_column=column(self.table,event.x)
        try:has_text=bool(self.table.clipboard_get())
        except tk.TclError:has_text=False
        self.menu.entryconfigure('Paste',state='normal' if has_text and self.can_paste_text(iid,'new') else 'disabled')
        if hasattr(self.layout,'view_hex'):self.menu.entryconfigure('View Hex',state='normal' if ref else 'disabled')
        try:self.menu.tk_popup(event.x_root,event.y_root)
        finally:self.menu.grab_release()
        return 'break'

    def double_clicked(self,event):
        iid=self.table.identify_row(event.y)
        column=self.table.identify_column(event.x)
        if iid not in self.items:return 'break'
        if column=='#1' and getattr(self,'move_panel',None):
            self.cancel_preview()
            if self.table.selection()!=(iid,):self.table.selection_set(iid)
            from koctool.viewers.move_preview_dialog import catalogue_preview
            catalogue_preview(self.move_panel,autoplay=True)
        elif column in ('#1','#2'):self.start_edit(iid)
        return 'break'

    def selected(self,event=None):
        self.cancel_preview()
        if self.rendering:return
        if not self.table.selection():
            if getattr(self,'move_panel',None):
                motion=getattr(self.layout.e,'move_preview',None)
                if motion:motion.clear()
                self.layout.e.viewer._category_keys=set();self.layout.e.viewer.queue_redraw()
            return
        self.update_styles()
        iid=self.table.selection()[0];row=self.items.get(iid);g=self.group
        key=(g.key,row.ref if row else None,row.code if row else None)
        if key!=self.audio_selection:self.layout.stop_audio();self.audio_selection=key
        self.reset_selected_button.state(['!disabled' if row and self.layout.row_can_reset(g,row) else 'disabled'])
        self.layout.table_model_visibility(self,row)
        if getattr(self,'move_panel',None):
            from koctool.viewers.move_preview_dialog import catalogue_preview
            motion=getattr(self.layout.e,'move_preview',None)
            from koctool.model.move_preview import name_selector
            if motion and row and row.ref is not None:
                try:same=getattr(motion,'catalogue_selector',None)==name_selector(self.layout.catalogue,row.ref)
                except (ValueError,IndexError,KeyError):same=False
                if same:return
            if motion:motion.clear()
            def load_move():
                self.preview_job=None
                if self.frame.winfo_viewable():catalogue_preview(self.move_panel)
            self.preview_job=self.frame.after(120,load_move)
        if row and g.part is not None and row.code is not None and not row.detail:
            # Holding an arrow key should not queue dozens of model builds.
            self.preview_job=self.frame.after(120,lambda:self.preview(g.part,row.code))

    def preview(self,part,code):
        self.preview_job=None
        if self.frame.winfo_viewable():self.layout.preview_part(part,code)

    def cancel_preview(self):
        if self.preview_job:self.frame.after_cancel(self.preview_job);self.preview_job=None

    def start_edit(self,iid):
        if iid not in self.items or self.items[iid].ref is None:return 'break'
        if not getattr(self.layout,'editable',lambda ref:True)(self.items[iid].ref):return 'break'
        if self.editing==iid:return 'break'
        self.finish_edit();self.table.see(iid)
        box=self.table.bbox(iid,'new')
        if not box:return 'break'
        x,y,width,height=box;row=self.items[iid]
        value=self.layout.drafts.get(row.ref,self.value(row))
        self.editing=iid;self.editor=tk.Text(self.table,wrap='word',font='TkDefaultFont',undo=True,borderwidth=1,relief='sunken')
        self.editor.insert('1.0',value)
        self.editor.place(x=x,y=y,width=width,height=min(max(height,(value.count('\n')+1)*height),max(height,self.table.winfo_height()-y)))
        self.editor.focus_set();self.editor.tag_add('sel','1.0','end-1c')
        self.editor.bind('<Return>',lambda event:self.finish_edit() or 'break')
        self.editor.bind('<Shift-Return>',lambda event:self.newline())
        self.editor.bind('<Escape>',lambda event:self.finish_edit(False) or 'break')
        self.editor.bind('<Tab>',lambda event:self.next_edit())
        self.editor.bind('<Shift-Tab>',lambda event:self.next_edit(-1))
        self.editor.bind('<FocusOut>',lambda event:self.finish_edit())
        self.editor.bind('<Control-s>',lambda event:self.save())
        self.editor.bind('<KeyRelease>',lambda event:self.layout.queue_buttons(),add='+')
        def modified(event):
            if self.editor is event.widget and event.widget.edit_modified():
                event.widget.edit_modified(False);self.layout.queue_buttons()
        self.editor.bind('<<Modified>>',modified)
        return 'break'

    def save(self):self.layout.save();return 'break'

    def position_editor(self):
        # Showing/hiding the model pane can finish its geometry pass after a
        # double-click has started editing. Keep that edit open at its new cell.
        if self.editor is None:return
        box=self.table.bbox(self.editing,'new')
        if not box:return
        x,y,width,height=box;value=self.editor.get('1.0','end-1c')
        self.editor.place(x=x,y=y,width=width,height=min(max(height,(value.count('\n')+1)*height),max(height,self.table.winfo_height()-y)))

    def newline(self):
        self.editor.insert('insert','\n');return 'break'

    def next_edit(self,step=1):
        keys=list(self.items);index=keys.index(self.editing)
        self.finish_edit()
        for i in range(index+step,len(keys) if step>0 else -1,step):
            if self.items[keys[i]].ref is not None:
                self.table.selection_set(keys[i]);self.table.focus(keys[i]);self.start_edit(keys[i]);break
        return 'break'

    def finish_edit(self,apply=True):
        if self.editor is None:return
        widget=self.editor;iid=self.editing;self.editor=None;self.editing=None
        value=widget.get('1.0','end-1c');widget.destroy()
        if apply and iid in self.items:
            row=self.items[iid];value=self.layout.draft(row.ref,value)
            self.table.set(iid,'new',self.display(value));self.row_values.pop(iid,None)
            self.update_styles()

    def scroll_y(self,*args):self.finish_edit();self.table.yview(*args)
    def scroll_x(self,*args):self.finish_edit();self.table.xview(*args)
    def wheel(self,event):
        self.finish_edit();self.table.yview_scroll(-int(event.delta/120),'units');self.draw_actions();return 'break'
    def value(self,row):return self.layout.catalogue.read(row.ref) if row.ref is not None else row.label
    def context_value(self,row):
        if self.group.move_names is not None:return row.context or 'Situation'
        if self.group.part not in (6,11,17):return row.context
        if row.context_ref is None:return row.context
        return self.layout.drafts.get(row.context_ref,self.layout.catalogue.read(row.context_ref))
    def collect(self):self.finish_edit()

    def discard(self):
        self.finish_edit(False);self.cancel_preview()
        self.table.delete(*self.table.get_children());self.items.clear();self.row_values.clear();self.row_tags.clear();self.needs_render=True

    def dispose(self):
        if self.disposed:return
        self.disposed=True;self.cancel_preview();self.finish_edit(False)
        if self.action_job:self.frame.after_cancel(self.action_job);self.action_job=None
        for button in self.button_pool.values():button.destroy()
        self.action_buttons.clear();self.button_pool.clear()
        for label in self.input_pool:label.destroy()
        self.input_cells.clear();self.input_pool.clear();self.input_photos.clear()
        if self.filter_job:self.frame.after_cancel(self.filter_job);self.filter_job=None
        self.query.trace_remove('write',self.query_trace)
        self.query=None


class CataloguePanel:
    def __init__(self,layout,parent,groups):
        from koctool.viewers.wrestler_layout import category_rail_width
        self.layout=layout;self.groups=groups;self.active=0
        host=ttk.Frame(parent);host.pack(fill='both',expand=True)
        left=ttk.Frame(host,width=category_rail_width(host));left.pack(side='left',fill='y',padx=(0,EDITOR_GAP));left.pack_propagate(False)
        self.rail=ScrollFrame(left,content_padding=NAV_RAIL_PADDING);self.rail.pack(fill='both',expand=True)
        right=ttk.Frame(host);right.pack(side='left',fill='both',expand=True)
        self.names=None
        if any(g.move_names is not None for g in groups):
            self.tabs=ttk.Notebook(right);self.tabs.pack(fill='both',expand=True)
            situations=ttk.Frame(self.tabs);names=ttk.Frame(self.tabs)
            self.tabs.add(situations,text='SITUATIONS');self.tabs.add(names,text='MOVE NAMES')
            self.rows=TextRows(layout,situations);self.names=TextRows(layout,names)
            self.names.move_panel=self
            self.names.table.configure(displaycolumns=('current','new'))
            self.tabs.bind('<<NotebookTabChanged>>',self.tab_changed,add='+')
        else:self.rows=TextRows(layout,right)
        self.buttons=[];self.button_holders=[]
        for i,g in enumerate(groups):
            holder=ttk.Frame(self.rail.content,height=next(iter(layout.e.section_buttons.values())).winfo_reqheight())
            holder.pack(fill='x',pady=NAV_BUTTON_GAP);holder.pack_propagate(False)
            button=ttk.Button(holder,text=layout.title(g),padding=NAV_BUTTON_PADDING,command=lambda n=i:self.select(n))
            layout.configure_caption(button,g)
            if g.buttons:
                holder.configure(height=max(holder.winfo_reqheight(),button.winfo_reqheight()))
            button.pack(fill='both',expand=True);self.rail.bind_wheel(button);self.buttons.append(button);self.button_holders.append(holder)
            if g.ref:
                button.bind('<Double-1>',lambda event,n=i:self.edit_title(n))
                button.bind('<Button-3>',lambda event,n=i:self.edit_title(n))
        if groups:self.select(0)

    @property
    def tables(self):return (self.rows,self.names) if self.names else (self.rows,)

    def tab_changed(self,event=None):
        if self.tabs.index(self.tabs.select())==0:
            self.names.cancel_preview()
            motion=getattr(self.layout.e,'move_preview',None)
            if motion:motion.close()
        else:self.names.selected()

    def edit_title(self,index):
        self.select(index)
        if self.names:self.tabs.select(0)
        def edit():
            self.rows.render()
            iid=next((i for i,r in self.rows.items.items() if r.ref==self.groups[index].ref),None)
            if iid is not None:self.rows.start_edit(iid)
        self.rows.frame.after_idle(edit)
        return 'break'

    def select(self,index):
        if self.rows.group is self.groups[index]:return
        for rows in self.tables:rows.collect();rows.cancel_preview()
        motion=getattr(self.layout.e,'move_preview',None)
        if self.names and motion:motion.clear()
        self.layout.stop_audio();self.active=index
        for i,b in enumerate(self.buttons):b.state(['pressed'] if i==index else ['!pressed'])
        group=self.groups[index];self.rows.select(group)
        if self.names:self.names.select(CatalogueGroup(group.key+'.names','Move Names',group.move_names or ()))

    def refresh(self):
        for button,group in zip(self.buttons,self.groups):self.layout.configure_caption(button,group)
        for rows in self.tables:rows.render()
