"""Browse compatible texture sets without rebuilding the model viewport."""
from threading import Event
import tkinter as tk
from tkinter import ttk
from koctool.model.texture_sets import compatible_sets, embedded_sets


class CostumeMixin:
    def _init_costumes(self):
        self.costume_choice = tk.StringVar(self.root, 'No model loaded')
        self.costume_sets = []
        self._costume_cancel = Event()
        self._costume_choice_serial = 0
        self._selected_set_name = ''
        self._pending_costume = None
        self.component_choices = {}
        self.component_sets = {}
        self.component_sources = {}
        self.component_source_labels = {}

    def _costume_controls(self, parent):
        self.costume_panel = ttk.Frame(parent)
        self.costume_panel.pack(fill='x')
        ttk.Label(self.costume_panel, text='Compatible costumes / texture sets').pack(anchor='w', pady=(4, 0))
        row = ttk.Frame(self.costume_panel)
        row.pack(fill='x', pady=(0, 4))
        row.columnconfigure(0, weight=3)
        row.columnconfigure(1, weight=2)
        self.costume_choices = ttk.Combobox(row, textvariable=self.costume_choice, state='readonly', width=1)
        self.costume_choices.grid(row=0, column=0, sticky='ew', padx=(0,8))
        self.costume_choices.bind('<<ComboboxSelected>>', self._costume_selected)
        self.costume_source = tk.StringVar(self.root, '')
        self._source_label(row, self.costume_source).grid(row=0,column=1,sticky='ew')
        self.component_panel = ttk.Frame(parent)
        self.component_panel.columnconfigure(0, weight=1)
        self.head_panel=ttk.Frame(parent)
        self.head_name=tk.StringVar(self.root,'')
        self.head_name_label=ttk.Label(self.head_panel,textvariable=self.head_name,wraplength=500)
        self.head_name_label.pack(fill='x',pady=4)
        self.head_panel.bind('<Configure>',lambda e:self.head_name_label.configure(wraplength=max(100,e.width-10)))
        from koctool.model.body_textures import BODY_COMPONENTS
        self.component_cells = {}
        for row_number, name in enumerate(('Matching attire', *BODY_COMPONENTS, 'Outfit')):
            cell = ttk.Frame(self.component_panel)
            cell.grid(row=row_number, column=0, sticky='ew', pady=3)
            cell.columnconfigure(0, minsize=125)
            cell.columnconfigure(1, weight=3, minsize=100)
            cell.columnconfigure(2, weight=2, minsize=105)
            ttk.Label(cell,text=name,width=1,wraplength=117).grid(row=0,column=0,sticky='new',padx=(0,8))
            combo = ttk.Combobox(cell, state='readonly', width=1)
            combo.grid(row=0,column=1,sticky='new',padx=(0,8))
            combo.bind('<<ComboboxSelected>>',lambda event, component=name:self._component_selected(component))
            self.component_choices[name]=combo
            source=tk.StringVar(self.root,'')
            label=self._source_label(cell,source)
            label.grid(row=0,column=2,sticky='new')
            self.component_sources[name]=source
            self.component_source_labels[name]=label
            if name=='Matching attire':self.attire_cell=cell
            elif name=='Outfit':self.outfit_cell=cell
            else:self.component_cells[name]=cell

    def _source_label(self, parent, variable):
        label=ttk.Label(parent,textvariable=variable,width=1,wraplength=180,justify='left')
        label.bind('<Configure>',lambda e:label.configure(wraplength=max(50,e.width)))
        return label

    def _choice_sources(self, choice):
        from koctool.model.edit_catalog import source_label
        refs=[r for r in choice.pictures if not choice.component_slots or r.slot in choice.component_slots]
        if choice.component_slots:
            return source_label(refs)
        if refs:
            return ', '.join(dict.fromkeys(getattr(r.entry,'filename','') or f'file{r.entry.index}.tm2' for r in refs))
        return getattr(getattr(self,'current_archive_file',None),'filename','') if choice.embedded else ''

    @staticmethod
    def _choice_title(choice, index):
        return choice.display_name or f'Texture set {index+1}'

    def _show_costume_controls(self):
        body = bool(getattr(getattr(self,'current_archive_file',None),'texture_profile',''))
        self.costume_panel.pack_forget()
        self.component_panel.pack_forget()
        self.head_panel.pack_forget()
        from koctool.model.edit_catalog import head_label
        head=head_label(getattr(self,'current_archive_file',None))
        self.head_name.set(head)
        panel = self.head_panel if head else self.component_panel if body else self.costume_panel
        panel.pack(fill='x', before=self.texture_options)

    def _sync_costume_controls(self):
        """Show each bank's actual or pending choice, including mixed assemblies."""
        if not self.texture_selection_enabled:
            return
        self._show_costume_controls()
        current_name = self._pending_costume.name if self._pending_costume else self._selected_set_name
        selected = next((i for i,s in enumerate(self.costume_sets) if s.name==current_name),None)
        if selected is not None:
            self.costume_choices.current(selected)
        self.costume_source.set(self._choice_sources(self.costume_sets[selected]) if selected is not None else '')
        pending = self._pending_costume
        slots = {ref.slot:(ref.entry.index,ref.index) for ref in pending.pictures} if pending else {
            meta['assembly_slot']:(meta.get('source_entry'),meta.get('picture',1)-1)
            for label,meta in self.texture_metadata.items()
            if label in self.texture_assignments.values() and 'assembly_slot' in meta}
        for name, combo in self.component_choices.items():
            choices = self.component_sets.get(name, [])
            combo.configure(values=[self._choice_title(s,i) for i,s in enumerate(choices)],state='readonly' if choices else 'disabled')
            index = next((i for i,s in enumerate(choices) if all(
                slots.get(r.slot)==(r.entry.index,r.index) for r in s.pictures if r.slot in s.component_slots)),None)
            if index is None:
                active={r.slot for s in choices for r in s.pictures if r.slot in s.component_slots}
                from types import SimpleNamespace
                from koctool.model.edit_catalog import source_label
                current=[SimpleNamespace(entry=SimpleNamespace(index=slots[s][0])) for s in sorted(active) if s in slots]
                self.component_sources[name].set(source_label(current))
                if not choices:
                    combo.set('Not used by this model')
                elif name=='Matching attire':
                    combo.set('Individual choices' if slots else 'Choose attire')
                else:
                    combo.set('Mixed choices' if current else 'Choose attire')
            else:
                combo.current(index)
                self.component_sources[name].set(self._choice_sources(choices[index]))
        for name,cell in self.component_cells.items():
            if self.component_sets.get(name):cell.grid()
            else:cell.grid_remove()
        if self.component_sets.get('Outfit'):
            self.outfit_cell.grid()
        else:
            self.outfit_cell.grid_remove()
        if self.component_sets.get('Matching attire'):
            self.attire_cell.grid()
        else:
            self.attire_cell.grid_remove()

    def _reset_costumes(self):
        self._costume_cancel.set()
        self._costume_cancel = Event()
        self._costume_choice_serial += 1
        self._selected_set_name = ''
        self.costume_sets = []
        self.component_sets = {}
        self._pending_costume = None
        if hasattr(self, 'costume_choices'):
            self.costume_choices.configure(values=())
        self.costume_choice.set('Reading compatible sets…' if self.materials else 'Embedded texture / no material slots')
        self._sync_costume_controls()

    def _list_costumes(self):
        if not self.texture_selection_enabled:
            return
        context = self.texture_source_index
        embedded = tuple(getattr(self, 'embedded_textures', ()))
        if not getattr(self, 'materials', {}) and not embedded:
            return
        # Sources can be attached after a standalone model has been loaded.
        # Superseded index jobs must not replace the new archive's list.
        self._costume_cancel.set()
        self._costume_cancel = Event()
        cancelled, generation = self._costume_cancel, self.texture_generation
        materials, entry = dict(self.materials), getattr(self, 'current_archive_file', None)
        related = self.related_texture_factory() if self.related_texture_factory else None
        def work():
            if embedded and not materials:
                return embedded_sets(embedded, context, cancelled)
            if context is None:
                return []
            sets = compatible_sets(materials, context, entry, cancelled)
            if (related and not cancelled.is_set() and getattr(entry, 'texture_mode', '') not in ('koc2-outfit','body-parts')
                    and getattr(entry,'texture_source_basis','')!='12-model head set'):
                sets += compatible_sets(materials, context.related_context(related), cancelled=cancelled)
            return sorted(sets, key=lambda item: -item.count)
        def loaded(sets):
            if cancelled.is_set() or generation != self.texture_generation:
                return
            self.costume_sets = sets
            self.component_sets = {}
            for choice in sets:
                if choice.component:
                    name='Outfit' if choice.component=='Costume' else choice.component
                    self.component_sets.setdefault(name,[]).append(choice)
            # Reflect the actual edit part before a stored wrestler preset
            # which happens to contain the same pictures.
            for name in ('Ring Attire','Upper Body'):
                if name in self.component_sets:
                    self.component_sets[name].sort(key=lambda s:(s.edit_category<0,-len(s.component_slots)))
            labels = [self._choice_title(item,i) for i,item in enumerate(sets)]
            self.costume_choices.configure(values=labels)
            if embedded and not self._selected_set_name:
                self._selected_set_name = 'Embedded icon texture'
            selected = next((i for i, item in enumerate(sets) if item.name == self._selected_set_name), None)
            if selected is not None:
                self.costume_choices.current(selected)
            else:
                self.costume_choice.set(f'Choose from {len(sets):,} compatible sets' if sets else 'No compatible sets')
            self._sync_costume_controls()
        def failed(exc):
            if not cancelled.is_set():
                self.costume_choice.set(f'Could not read sets: {exc}')
        self.texture_jobs.submit(work, loaded, failed)

    def _costume_selected(self, _event=None):
        if not self.texture_selection_enabled:
            return
        index = self.costume_choices.current()
        if not 0 <= index < len(self.costume_sets):
            return
        self._select_costume(self.costume_sets[index])

    def _component_selected(self, component):
        if not self.texture_selection_enabled:
            return
        index = self.component_choices[component].current()
        choices = self.component_sets.get(component, [])
        if 0 <= index < len(choices):
            self._select_costume(choices[index])

    def _select_costume(self, choice, *, reset=False):
        if not self.texture_selection_enabled:
            return
        context = self.texture_source_index
        entry = getattr(self, 'current_archive_file', None)
        previous = self._pending_costume
        if entry is not None and context is not None:
            previous = previous or context.selected_sets.get(entry.index)
        if previous is None:
            previous = next((s for s in self.costume_sets if s.name==self._selected_set_name),None)
        if not reset:
            choice = choice.with_current_components(previous)
        self._pending_costume = choice
        self._sync_costume_controls()
        cancelled = self._costume_cancel
        self._cancel_auto_texture()
        self._costume_choice_serial += 1
        serial, generation = self._costume_choice_serial, self.texture_generation
        self.texture_status.set(f'Loading {choice.name}…')
        def work():
            # Scrolling may enqueue several choices before one image decode
            # finishes. Skip stale choices instead of decoding the whole queue.
            if cancelled.is_set() or serial != self._costume_choice_serial:
                return None
            return choice.load(context)
        def loaded(pictures):
            if cancelled.is_set() or generation != self.texture_generation or serial != self._costume_choice_serial:
                return
            self.texture_assignments.clear()
            for label in self._auto_texture_labels:
                self.texture_images.pop(label, None)
                self.texture_metadata.pop(label, None)
            self._auto_texture_labels.clear()
            self._pending_costume = None
            self._load_automatic_result((pictures, choice.name, choice.count, len(self.costume_sets)))
            entry = getattr(self, 'current_archive_file', None)
            if entry is not None and context is not None:
                context.selected_sets[entry.index] = choice
        def failed(exc):
            if not cancelled.is_set() and generation == self.texture_generation and serial == self._costume_choice_serial:
                self._pending_costume = None
                self._sync_costume_controls()
                self._texture_error(exc)
        self.texture_jobs.submit(work, loaded, failed)
