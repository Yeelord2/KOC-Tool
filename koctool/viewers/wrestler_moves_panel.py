"""A persistent category rail and aligned skill/voice/situation/input/move rows."""
import tkinter as tk
from koctool.ui.layout import batched_layout
from tkinter import ttk,font
from koctool.viewers.EditModeViewer import ScrollFrame
from koctool.model.wrestler_moves import categories,category_id,category_buttons,input_parts,attack_info
from koctool.model.wrestler_moves import MOVE_SKILLS,move_skill,assign_move_skill,can_assign_move_skill,matching_moves,inactive_clutch
from koctool.viewers.controller_input import ControllerInput,controller_photo
from koctool.viewers.wrestler_layout import category_rail_width
from koctool.ui.theme import EDITOR_GAP, NAV_BUTTON_PADDING, NAV_BUTTON_GAP, NAV_RAIL_PADDING


class MovePanel(ttk.Frame):
    def __init__(self,parent,editor):
        super().__init__(parent);self.editor=editor;self.active=None;self.focus_key=None;self.buttons={};self.keys=set()
        self.pack(fill='both',expand=True)
        ttk.Style(self).configure('MoveCategory.TButton',anchor='center')
        self.columnconfigure(1,weight=1);self.rowconfigure(1,weight=1)
        info=ttk.Frame(self,borderwidth=1,relief='solid',padding=6)
        info.grid(row=0,column=0,sticky='ew',padx=6,pady=(6,10));self.attack_panel=info
        info.columnconfigure(1,weight=1)
        legacy=not editor.records.modern
        self.attack_heading=ttk.Label(info,text='Parameters' if legacy else 'Attack Type',anchor='center',font=('Segoe UI',10,'bold'))
        self.attack_heading.grid(row=0,column=0,columnspan=3,sticky='ew',pady=(0,6))
        from koctool.viewers.ArchivePreview import Tooltip
        Tooltip(self.attack_heading,'Values follow the selected move. Clutch setups, taunts and empty moves have no attack ratings (N/A).')
        self.info_vars=[tk.StringVar(self,'N/A') for _ in range(5)]
        for row,(label,indices) in enumerate((('Main',(0,1)),('Sub',(2,3)),('Compatibility' if legacy else 'Breathing',(4,))),start=1):
            ttk.Label(info,text=label,anchor='center',width=5).grid(
                row=row,column=0,columnspan=2 if row==3 else 1,sticky='ew',padx=(0,4),pady=3)
            for index in indices:
                rating=index in (1,3,4)
                ttk.Entry(info,textvariable=self.info_vars[index],state='readonly',
                          justify='center',width=3 if rating else 1).grid(
                              row=row,column=2 if rating else 1,sticky='ew',padx=0 if rating else (0,4),pady=3)
        body=ttk.Frame(self,height=240);body.grid(row=1,column=0,columnspan=2,sticky='nsew');body.pack_propagate(False)
        self.body=body
        rail=ttk.Frame(body,width=category_rail_width(self));rail.pack(side='left',fill='y',padx=(0,10));rail.pack_propagate(False)
        self.rail_frame=rail
        self.rail=ScrollFrame(rail,content_padding=NAV_RAIL_PADDING);self.rail.pack(fill='both',expand=True)
        # Reserve the final width before this initially hidden page is mapped.
        probe=ttk.Scrollbar(self)
        self.rail.canvas.configure(width=category_rail_width(self)-probe.winfo_reqwidth());probe.destroy()
        self.rail.canvas.bind('<Configure>',self._align_attack_panel,add='+')
        self.rail.bind_wheel(self.rail.content)
        self.rows=ScrollFrame(body);self.rows.pack(side='left',fill='both',expand=True)
        # One grid contract for every category, including rows without Skill
        # or Voice. Only the Move column absorbs available window space.
        sizer=ttk.Combobox(self,width=9)
        selector_width=sizer.winfo_reqwidth()+8;sizer.destroy()
        self.situation_width=112
        input_width=max(5*(ControllerInput.SIZE+3)-3,
                        ControllerInput.SIZE+6+font.nametofont('TkDefaultFont').measure('(Right Stick)'))
        for column,width in enumerate((selector_width,selector_width,self.situation_width+8,input_width+8)):
            self.rows.content.columnconfigure(column,weight=0,minsize=width)
        self.rows.content.columnconfigure(4,weight=1)
        self.skill_controls={};self.situation_labels={};self.input_widgets={}
        self.refresh()

    def destroy(self):
        super().destroy()
        self.info_vars.clear()  # Release Tk variables on the UI thread.
        for button in self.buttons.values():button.controller_image=None

    def refresh(self):
        e=self.editor
        # Finisher/signature references are edited by each move's Skill
        # selector. Keep their saved fields without a duplicate menu page.
        self.fields=[f for f in e.detail_fields if f.section=='MOVES' and not f.key.startswith('finisher.')]
        groups=categories(e.records.details,self.fields,e.records.details.read(e.records.by_key[e.current_key]))
        for cat,label in groups.items():
            if cat not in self.buttons:
                button=ttk.Button(self.rail.content,text=label,command=lambda c=cat:self.choose(c),
                                  padding=NAV_BUTTON_PADDING,style='MoveCategory.TButton')
                tokens=category_buttons(e.records.details,cat)
                button.controller_buttons=tokens
                # Center the visible text/icon group, without a padded image
                # reserving empty space to the right of shorter icon strips.
                button.controller_image=controller_photo(tokens,button)
                button.configure(image=button.controller_image,compound='right')
                button.pack(fill='x',pady=NAV_BUTTON_GAP);self.rail.bind_wheel(button);self.buttons[cat]=button
            elif self.buttons[cat]['text']!=label:self.buttons[cat].configure(text=label)
        rail_width=category_rail_width(self)
        self.rail_frame.configure(width=rail_width);self.columnconfigure(0,minsize=rail_width)
        if self.active not in groups:self.show(next(iter(groups),None))
        else:self.update_options();self.update_info();self.update_situations();self.update_skills()

    def _align_attack_panel(self,event):
        # Match the actual button edges, excluding the rail's scrollbar and
        # the same inset used by every category button.
        if event.width<=1:return
        inset=max(EDITOR_GAP,self.rail_frame.winfo_width()-event.width+EDITOR_GAP)
        self.attack_panel.grid_configure(padx=(EDITOR_GAP,inset))

    def choose(self,cat):
        if cat==self.active:return
        if self.editor.flush_to_memory():
            motion=getattr(self.editor,'move_preview',None)
            if motion:motion.clear()
            self.show(cat)
            self.preview_move()

    @batched_layout(lambda self:self)
    def show(self,cat):
        e=self.editor;self.active=cat
        for key in self.keys:
            if not key.startswith('finisher.'):e.detail_vars.pop(key,None)
            e.detail_controls.pop(key,None);e.detail_options.pop(key,None)
        self.keys=set()
        self.skill_controls={};self.situation_labels={};self.input_widgets={}
        for child in self.rows.content.winfo_children():child.destroy()
        fields=[f for f in self.fields if category_id(e.records.details,f)==cat]
        values=e.records.details.read(e.records.by_key[e.current_key])
        by_key={f.key:f for f in fields}
        parent=self.rows.content
        for col,text in enumerate(('Skill','Voice','Situation','Buttons','Move')):
            ttk.Label(parent,text=text,font=('Segoe UI',9,'bold')).grid(row=0,column=col,sticky='w',padx=4,pady=(0,8))
        rowno=1
        for field in fields:
            if field.key.startswith(('move_modifier.','move_skill.')):continue
            modifier=by_key.get(field.key.replace('move.','move_modifier.')) if field.key.startswith('move.') else None
            if modifier:
                skill=ttk.Combobox(parent,state='readonly',values=[s for _,s in MOVE_SKILLS],width=9)
                skill.grid(row=rowno,column=0,sticky='ew',padx=4,pady=4)
                skill.bind('<<ComboboxSelected>>',lambda event,k=field.key,b=skill:self.choose_skill(k,b.current()))
                skill.bind('<FocusIn>',lambda event,k=field.key:self.focus(k))
                self.skill_controls[field.key]=skill;self.rows.bind_wheel(skill)
                from koctool.viewers.wrestler_row import table_control
                table_control(skill,parent,rowno,5)
                self.control(parent,modifier,values[modifier.key],rowno,1,width=9)
            else:
                for col in (0,1):ttk.Label(parent,text='N/A',width=9).grid(row=rowno,column=col,sticky='w',padx=4)
            text,buttons=input_parts(e.records.details,field)
            situation=ttk.Label(parent,text=text,wraplength=self.situation_width)
            situation.grid(row=rowno,column=2,sticky='ew',padx=4,pady=4)
            self.situation_labels[field.key]=situation;self.rows.bind_wheel(situation)
            inputs=ControllerInput(parent,'',buttons)
            inputs.grid(row=rowno,column=3,sticky='w',padx=4,pady=4)
            self.input_widgets[field.key]=inputs;self.rows.bind_wheel(inputs)
            self.control(parent,field,values[field.key],rowno,4,width=24);rowno+=1
        for key,button in self.buttons.items():button.state(['pressed'] if key==cat else ['!pressed'])
        self.focus_key=next((f.key for f in fields if f.key.startswith('move.')),None)
        self.rows.canvas.yview_moveto(0);self.update_info();self.update_skills()
        self.editor._queue_feedback()

    def control(self,parent,field,value,row,col,width):
        from koctool.viewers.wrestler_row import table_control
        e=self.editor;var=e.detail_vars.get(field.key)
        if var is None:
            var=tk.StringVar(e.window,str(value))
            var.trace_add('write',lambda *a:e._detail_changed(field.key))
        options,inactive=self.options(field,value,self.current_values())
        box=ttk.Combobox(parent,state='disabled' if inactive else 'readonly',values=[s for _,s in options],width=width)
        box.current(next(i for i,(v,_) in enumerate(options) if v==value));box.grid(row=row,column=col,sticky='ew',padx=4,pady=4)
        table_control(box,parent,row,5)
        e.detail_vars[field.key]=var;e.detail_options[field.key]=options;e.detail_controls[field.key]=box;self.keys.add(field.key)
        def changed(event=None):
            value=e.detail_options[field.key][box.current()][0]
            if field.key.startswith('move_modifier.'):
                values=self.current_values();index=int(field.key.split('.')[1])
                linked=matching_moves(e.records.details,values,index)
                self.apply_changes({f'move_modifier.{i}':value for i in linked},values)
            else:var.set(str(value))
            self.focus_key=field.key.replace('move_modifier.','move.');self.update_info();self.update_skills()
            self.preview_move()
        box.bind('<<ComboboxSelected>>',changed)
        box.bind('<FocusIn>',lambda event:self.focus(field.key))
        self.rows.bind_wheel(box)

    def options(self,field,value,values):
        inactive=inactive_clutch(self.editor.records.details,field.key,values)
        options=[(value,field.group.rsplit(' · ',1)[-1])] if inactive else list(field.options)
        if value not in dict(options):options.append((value,f'Stored Value {value}'))
        return options,inactive

    def update_options(self):
        # A record switch can activate/deactivate the currently visible clutch
        # without rebuilding this panel. Keep its label, choices and state in sync.
        e=self.editor;values=self.current_values()
        for field in self.fields:
            if field.key not in self.keys or not field.key.startswith('move.'):continue
            value=int(values[field.key]);options,inactive=self.options(field,value,values)
            box=e.detail_controls[field.key]
            if e.detail_options[field.key]!=options:
                e.detail_options[field.key]=options;box.configure(values=[s for _,s in options])
            box.configure(state='disabled' if inactive else 'readonly')
            label=dict(options)[value]
            if box.get()!=label:box.set(label)

    def current_values(self):
        e=self.editor;values=e.records.details.read(e.records.by_key[e.current_key])
        values.update({key:var.get() for key,var in e.detail_vars.items()})
        return values

    def update_situations(self):
        for field in self.fields:
            label=self.situation_labels.get(field.key)
            if label is not None:
                text,_=input_parts(self.editor.records.details,field)
                if label['text']!=text:label.configure(text=text)

    def update_skills(self):
        if not self.skill_controls:return
        values=self.current_values();details=self.editor.records.details
        for key,box in self.skill_controls.items():
            skill=move_skill(values,int(key.split('.')[1]),details)
            if box.current()!=skill:box.current(skill)
            inactive=inactive_clutch(details,key,values)
            state='readonly' if not inactive and (skill or can_assign_move_skill(details,key,values)) else 'disabled'
            if str(box['state'])!=state:box.configure(state=state)
            voice=self.editor.detail_controls.get(key.replace('move.','move_modifier.'))
            if voice is not None:
                state='disabled' if inactive or int(values[key])==0 else 'readonly'
                if str(voice['state'])!=state:voice.configure(state=state)

    def choose_skill(self,key,skill):
        e=self.editor;values=self.current_values()
        if skill and not can_assign_move_skill(e.records.details,key,values):self.update_skills();return
        changes=assign_move_skill(values,int(key.split('.')[1]),skill,e.records.details)
        self.apply_changes(changes,values)
        self.update_skills()

    def apply_changes(self,changes,values):
        e=self.editor
        for name,value in changes.items():
            if name not in e.detail_vars:
                var=tk.StringVar(e.window,str(values[name]));e.detail_vars[name]=var
                var.trace_add('write',lambda *a,k=name:e._detail_changed(k))
            e.detail_vars[name].set(str(value))
        if not e.flush_to_memory(refresh_form=False):
            for name in changes:e.detail_vars[name].set(str(values[name]))
        # Off-screen linked slots are retained until committed. Comboboxes use
        # display labels rather than textvariables, so synchronize them too.
        for name in changes:
            box=e.detail_controls.get(name)
            if box is not None:box.set(dict(e.detail_options[name])[int(e.detail_vars[name].get())])

    def focus(self,key):
        previous=self.focus_key;self.focus_key=key.replace('move_modifier.','move.');self.update_info()
        if previous!=self.focus_key or not getattr(self.editor,'move_preview',None):self.preview_move()

    def preview_move(self,*,autoplay=False):
        e=self.editor
        if not self.focus_key or not self.focus_key.startswith('move.'):return
        if not e.flush_to_memory(refresh_form=False):return
        values=self.current_values();index=int(self.focus_key.split('.')[1]);value=int(values[self.focus_key])
        label=dict(e.detail_options.get(self.focus_key,())).get(value,f'Move {value:04X}')
        from koctool.viewers.move_preview_dialog import MovePreviewDialog
        motion=getattr(e,'move_preview',None)
        if motion and not motion.closed:motion.load(e,index,value,values,label,autoplay=autoplay)
        else:MovePreviewDialog(e,index,value,values,label,autoplay=autoplay)

    def update_info(self):
        e=self.editor;result=None
        if self.focus_key in e.detail_vars:
            row=e.records.by_key[e.current_key];values=e.records.details.read(row)
            values.update({k:v.get() for k,v in e.detail_vars.items()})
            try:result=attack_info(e.records.details,self.focus_key,int(values[self.focus_key]),values)
            except (ValueError,KeyError):pass
        for var,value in zip(self.info_vars,result or ('N/A',)*5):
            if var.get()!=value:var.set(value)
