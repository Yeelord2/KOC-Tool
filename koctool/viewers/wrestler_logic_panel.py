"""COM situations, damage levels and native nested action percentages."""
import tkinter as tk
from koctool.ui.layout import batched_layout
from tkinter import ttk
from koctool.model.wrestler_logic import menus
from koctool.model.wrestler_moves import button_parts,logic_action_label
from koctool.viewers.controller_input import ControllerInput
from koctool.viewers.EditModeViewer import ScrollFrame
from koctool.viewers.wrestler_layout import category_rail_width
from koctool.ui.theme import EDITOR_GAP, NAV_BUTTON_PADDING, NAV_BUTTON_GAP, NAV_RAIL_PADDING


class LogicPanel(ttk.Frame):
    def __init__(self,parent,editor):
        super().__init__(parent);self.editor=editor
        self.active=0;self.variant=0;self.damage=0;self.path=[];self.keys=set();self.rendered_group=None
        self.buttons={};self.variant_buttons={};self.damage_buttons={};self.next_buttons={}
        self.move_names={};self.action_labels={}
        self.pack(fill='both',expand=True)
        self.columnconfigure(1,weight=1);self.rowconfigure(0,weight=1)
        rail_host=ttk.Frame(self,width=category_rail_width(self));rail_host.grid(row=0,column=0,sticky='ns',padx=(0,10))
        rail_host.pack_propagate(False)
        self.rail=ScrollFrame(rail_host,content_padding=NAV_RAIL_PADDING);self.rail.pack(fill='both',expand=True)
        self.right=ttk.Frame(self);self.right.grid(row=0,column=1,sticky='nsew')
        self.right.columnconfigure(1,weight=1);self.right.rowconfigure(2,weight=1)
        self.heading=ttk.Label(self.right,font=('Segoe UI',11,'bold'),wraplength=440)
        self.heading.grid(row=0,column=0,columnspan=2,sticky='w',padx=4,pady=(5,10))
        self.variants=ttk.Frame(self.right);self.variants.grid(row=1,column=0,columnspan=2,sticky='ew')
        self.damage_host=ttk.Frame(self.right,width=112)
        self.damage_host.grid(row=2,column=0,sticky='ns',padx=(0,10))
        self.damage_host.pack_propagate(False)
        ttk.Label(self.damage_host,text='Damage',font=('Segoe UI',9,'bold')).pack(pady=(0,8))
        self.damage_choices=ttk.Frame(self.damage_host,padding=(EDITOR_GAP,0));self.damage_choices.pack(fill='x')
        actions=ttk.Frame(self.right);actions.grid(row=2,column=1,sticky='nsew')
        self.actions_host=actions
        self.back_button=ttk.Button(actions,text='← Back',command=self.back)
        self.breadcrumb=ttk.Label(actions,wraplength=400)
        self.rows=ScrollFrame(actions);self.rows.pack(fill='both',expand=True)
        footer=ttk.Frame(actions,padding=(4,8));footer.pack(fill='x')
        ttk.Label(footer,text='Total',font=('Segoe UI',9,'bold')).pack(side='left')
        self.total=tk.StringVar(self);self.total_label=ttk.Label(footer,textvariable=self.total)
        self.total_label.pack(side='right')
        self.refresh()

    def destroy(self):
        super().destroy()
        self.total=None;self.action_names={};self.move_names={}

    def refresh(self):
        e=self.editor;self.situations,self.groups=menus(e.records.details,e.detail_fields)
        self.fields_by_key={f.key:f for f in e.detail_fields}
        if not self.buttons:
            for i,situation in enumerate(self.situations):
                button=ttk.Button(self.rail.content,text=situation.label.replace('\n',' '),padding=NAV_BUTTON_PADDING,command=lambda n=i:self.choose(n))
                button.pack(fill='x',pady=NAV_BUTTON_GAP);self.rail.bind_wheel(button);self.buttons[i]=button
            self._show_situation()
        else:self.update_values()

    def choose(self,index):
        if index==self.active:return
        if not self.editor.flush_to_memory():return
        self.active=index;self.variant=0;self.path=[];self._show_situation()

    def _show_situation(self):
        situation=self.situations[self.active];self.heading.configure(text=situation.label)
        for i,button in self.buttons.items():button.state(['pressed'] if i==self.active else ['!pressed'])
        for child in self.variants.winfo_children():child.destroy()
        self.variant_buttons={}
        for i,label in enumerate(situation.variants):
            button=ttk.Button(self.variants,text=label,command=lambda n=i:self.choose_variant(n),padding=NAV_BUTTON_PADDING)
            button.grid(row=i//2,column=i%2,sticky='ew',padx=(0,EDITOR_GAP),pady=NAV_BUTTON_GAP)
            self.variants.columnconfigure(i%2,weight=1);self.variant_buttons[i]=button
        self._show()

    def choose_variant(self,index):
        if index==self.variant and not self.path:return
        if not self.editor.flush_to_memory():return
        self.variant=index;self.path=[];self._show()

    @property
    def group(self):
        return self.groups[self.path[-1][0] if self.path else self.situations[self.active].groups[self.variant]]

    def choose_damage(self,index):
        if index==self.damage:return
        if not self.editor.flush_to_memory():return
        self.damage=index;self._show()

    def next(self,action):
        if action.next_group not in self.groups or not self.editor.flush_to_memory():return
        self.path.append((action.next_group,action.label));self._show()

    def back(self):
        if not self.path or not self.editor.flush_to_memory():return
        self.path.pop();self._show()

    @batched_layout(lambda self:self)
    def _show(self):
        e=self.editor;group=self.group;self.damage=min(self.damage,len(group.conditions)-1)
        if self.rendered_group==group.first:
            # Damage changes only rebind the percentage slots. Retain the
            # action rows, images, focus and scroll position.
            fields=group.fields[self.damage];old_keys=self.slot_keys
            variables=[e.detail_vars.pop(k) for k in old_keys]
            controls=[e.detail_controls.pop(k) for k in old_keys]
            self.slot_keys=[f.key for f in fields];self.keys=set(self.slot_keys)
            for name in ('action_labels','action_names','move_names','next_buttons'):
                mapping=getattr(self,name)
                setattr(self,name,{new:mapping[old] for old,new in zip(old_keys,self.slot_keys) if old in mapping})
            for key,var,box in zip(self.slot_keys,variables,controls):
                e.detail_vars[key]=var;e.detail_controls[key]=box
            values=e.records.details.read(e.records.by_key[e.current_key]);loading=e._loading_fields;e._loading_fields=True
            try:
                for key,var in zip(self.slot_keys,variables):var.set(str(values[key]))
            finally:e._loading_fields=loading
            for i,button in self.damage_buttons.items():button.state(['pressed'] if i==self.damage else ['!pressed'])
            self.update_values();return
        self.rendered_group=group.first
        for i,button in self.variant_buttons.items():button.state(['pressed'] if i==self.variant else ['!pressed'])
        for child in self.damage_choices.winfo_children():child.destroy()
        self.damage_buttons={}
        for i,label in enumerate(group.conditions):
            title=label.replace(' damage','').replace('Medium','Mid').replace('Critical','Crit.').replace(' / ',' /\n').title()
            button=ttk.Button(self.damage_choices,text=title,command=lambda n=i:self.choose_damage(n),padding=NAV_BUTTON_PADDING)
            button.pack(fill='x',pady=NAV_BUTTON_GAP);self.damage_buttons[i]=button
            button.state(['pressed'] if i==self.damage else ['!pressed'])
        self.back_button.pack_forget();self.breadcrumb.pack_forget()
        if self.path:
            self.back_button.pack(anchor='w',before=self.rows,padx=4,pady=(0,6))
            self.breadcrumb.configure(text=' › '.join(title for _,title in self.path))
            self.breadcrumb.pack(fill='x',before=self.rows,padx=4,pady=(0,8))
        for key in self.keys:
            e.detail_vars.pop(key,None);e.detail_controls.pop(key,None)
        self.keys=set();self.move_names={};self.action_labels={};self.action_names={};self.next_buttons={}
        self.slot_keys=[f.key for f in group.fields[self.damage]]
        parent=self.rows.content
        for child in parent.winfo_children():child.destroy()
        has_moves=any(f'move.{a.move}' in self.fields_by_key for a in group.actions)
        parent.columnconfigure(0,weight=0,minsize=240 if has_moves else 0)
        parent.columnconfigure(1,weight=0,minsize=140 if has_moves else 0)
        parent.columnconfigure(2,weight=1);parent.columnconfigure(3,minsize=76);parent.columnconfigure(4,minsize=90)
        for column,label in ((0,'Situation' if has_moves else 'Action'),(1,'Buttons'),(2,'Move'),(4,'Percentage')):
            if not has_moves and column in (1,2):continue
            ttk.Label(parent,text=label,font=('Segoe UI',9,'bold')).grid(row=0,column=column,sticky='w',padx=4,pady=(0,8))
        values=e.records.details.read(e.records.by_key[e.current_key])
        for i,(action,field) in enumerate(zip(group.actions,group.fields[self.damage]),start=1):
            name=tk.StringVar(self,action.label)
            self.action_names[field.key]=name
            move_key=f'move.{action.move}'
            display=(ttk.Label(parent,textvariable=name,wraplength=232) if has_moves else
                     ttk.Entry(parent,textvariable=name,state='disabled',width=12))
            parent.rowconfigure(i,minsize=32)
            display.grid(row=i,column=0,columnspan=1 if has_moves else 3,sticky='nsew',padx=4,pady=4)
            self.action_labels[field.key]=display
            tokens=button_parts(self.editor.records.details,action.button)
            if tokens:
                icons=ControllerInput(parent,'',tokens)
                icons.grid(row=i,column=1,sticky='w',padx=4,pady=4);self.rows.bind_wheel(icons)
            if move_key in self.fields_by_key:
                var=tk.StringVar(self);self.move_names[field.key]=(move_key,var,name,action)
                ttk.Entry(parent,textvariable=var,state='disabled',width=12).grid(row=i,column=2,sticky='nsew',padx=4,pady=4)
            if action.next_group is not None:
                button=ttk.Button(parent,text='Next →',width=8,command=lambda a=action:self.next(a))
                button.grid(row=i,column=3,sticky='nsew',padx=4,pady=4);self.next_buttons[field.key]=button
            var=tk.StringVar(self,str(values[field.key]));self.keys.add(field.key);e.detail_vars[field.key]=var
            cell=ttk.Frame(parent);cell.grid(row=i,column=4,sticky='nsew',padx=4,pady=4)
            box=ttk.Spinbox(cell,from_=0,to=100,textvariable=var,width=5,justify='center',
                validate='key',validatecommand=(self.register(lambda proposed,n=i-1:self.valid_percentage(n,proposed)),'%P'))
            box.pack(side='left',fill='y');ttk.Label(cell,text='%').pack(side='left',fill='y',padx=(4,0))
            e.detail_controls[field.key]=box
            from koctool.viewers.wrestler_row import table_control
            table_control(box,parent,i,5)
            var.trace_add('write',lambda *a,n=i-1:self.changed(self.slot_keys[n]))
            self.rows.bind_wheel(display);self.rows.bind_wheel(box)
        self.rows.canvas.yview_moveto(0);self.update_values()

    def changed(self,key):
        e=self.editor
        if not e._loading_fields:
            value=e.detail_vars[key].get()
            if value.isdigit():
                remaining=max(0,100-sum(int(e.detail_vars[k].get() or 0) for k in self.keys if k!=key))
                if int(value)>remaining:
                    e.detail_vars[key].set(str(remaining))
        e._detail_changed(key);self.update_total()

    def valid_percentage(self,index,proposed):
        if self.editor._loading_fields or not proposed:return True
        if not proposed.isascii() or not proposed.isdigit():return False
        key=self.slot_keys[index]
        other=sum(int(self.editor.detail_vars[k].get() or 0) for k in self.keys if k!=key)
        return 0<=int(proposed)<=max(0,100-other)

    def update_values(self):
        e=self.editor;values=e.records.details.read(e.records.by_key[e.current_key])
        for move_key,var,name,action in self.move_names.values():
            field=self.fields_by_key[move_key]
            var.set(dict(field.options).get(values[move_key],str(values[move_key])))
            name.set(logic_action_label(e.records.details,field,action.label))
        self.update_total()
        e._queue_feedback()

    def update_total(self):
        try:
            values=[int(self.editor.detail_vars[key].get()) for key in self.keys]
            total=sum(values);valid=all(0<=v<=100 for v in values) and total<=100
            self.total.set(f'{total}% / 100%')
        except ValueError:
            valid=False;self.total.set('— / 100%')
        self.total_label.configure(foreground='' if valid else '#b42318')
