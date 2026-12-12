"""Texture library and material assignments shared by both model viewports."""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.archive.file_ids import format_file_id
from pathlib import Path
from types import SimpleNamespace
from queue import SimpleQueue, Empty
from threading import Event
import copy
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from koctool.ui.jobs import BackgroundJobs
from koctool.model.materials import model_materials, texture_signatures, material_mapping
from koctool.model.costumes import CostumeMixin


def load_texture_data(data, name):
    from koctool.archive.catalog import classify
    from koctool.codecs.LZSS import decompress_comp, inspect_comp
    from koctool.viewers.ArchivePreview import decode_pictures
    if len(data) > 128 * 1024 * 1024:
        raise ValueError('Texture file exceeds the 128 MiB limit.')
    if classify(data, name=name).family == 'binary' and Path(name).suffix.lower() == '.comp':
        size, _ = inspect_comp(data)
        if size > 128 * 1024 * 1024:
            raise ValueError('Texture expands beyond the 128 MiB limit.')
        data = decompress_comp(data)
    info = classify(data, name=name)
    if info.family not in ('texture', 'image'):
        raise ValueError(f'{name}: no supported texture pictures found.')
    pictures = decode_pictures(data, info)
    signatures = texture_signatures(data) if info.format in ('koc1', 'koc2') and info.family == 'texture' else ()
    return [(f'{name} · {i + 1}' if len(pictures) > 1 else name, p['pil_image'], info.family == 'texture',
             dict(source=name, picture=i+1, signature=signatures[i] if i < len(signatures) else None,
                  palette=p.get('palette') or [],
                  palette_picture=SimpleNamespace(bits_per_pixel={'INDEX4':4,'INDEX8':8}.get(p.get('storage_mode'),32),
                      picture_format=p.get('raw_picture_format',0))))
            for i, p in enumerate(pictures)]


class ModelTextureMixin(CostumeMixin):
    texture_selection_enabled = True

    def _init_textures(self):
        self.texture_images = {}
        self.texture_metadata = {}
        self.texture_assignments = {}
        self.texture_revision = 0
        self.texture_serial = 0
        self.texture_generation = 0
        self.texture_flip_v = tk.BooleanVar(self.root, False)
        self.texture_ps2_alpha = tk.BooleanVar(self.root, False)
        self.texture_enabled = tk.BooleanVar(self.root, True)
        self.texture_target = tk.StringVar(self.root, 'All parts')
        self.texture_choice = tk.StringVar(self.root, 'No texture')
        self.texture_status = tk.StringVar(self.root, 'No textures added')
        self.texture_jobs = BackgroundJobs(self.root)
        self.archive_texture_sources = []
        self.texture_source_index = None
        self.related_texture_factory = None
        self.texture_auto = tk.BooleanVar(self.root, True)
        self._auto_texture_cancel = None
        self._auto_texture_started = None
        self._auto_texture_labels = set()
        self._init_costumes()

    def _texture_controls(self, parent):
        if not self.texture_selection_enabled:
            return
        panel = ttk.LabelFrame(parent, text='Textures', padding=5)
        panel.pack(fill='x', padx=5, pady=5)
        self._costume_controls(panel)
        self.texture_options = ttk.Frame(panel)
        self.texture_options.pack(fill='x')
        # Keep the internal selectors for renderer/manual-load compatibility;
        # the browsing UI now uses named edit parts rather than raw assignments.
        panel = ttk.Frame(self.texture_options)
        self.texture_targets = ttk.Combobox(panel, textvariable=self.texture_target, state='readonly', values=['All parts'], width=1)
        self.texture_targets.pack(fill='x')
        self.texture_targets.bind('<<ComboboxSelected>>', self._texture_target_changed)
        self.texture_choices = ttk.Combobox(panel, textvariable=self.texture_choice, state='readonly', values=['No texture'], width=1)
        self.texture_choices.pack(fill='x', pady=4)
        self.texture_choices.bind('<<ComboboxSelected>>', self._assign_texture)
        options = ttk.Frame(self.texture_options)
        options.pack(fill='x')
        ttk.Checkbutton(options, text='Show', variable=self.texture_enabled, command=self._texture_changed).pack(side='left')
        ttk.Checkbutton(options, text='Flip V', variable=self.texture_flip_v, command=self._texture_changed).pack(side='left')
        ttk.Checkbutton(options, text='PS2 alpha transparency', variable=self.texture_ps2_alpha, command=self._texture_changed).pack(side='left')
        ttk.Checkbutton(options, text='Auto assign', variable=self.texture_auto, command=self._auto_texture_changed).pack(side='left')
        self.reset_textures_button = ttk.Button(options,text='Reset textures',command=self.reset_textures)
        self.reset_textures_button.pack(side='right')
        return panel

    def reset_textures(self):
        """Restore the game's allocation, leaving camera and hidden layers intact."""
        if not getattr(self,'model_data',b''):
            return
        self._cancel_auto_texture()
        self._costume_choice_serial += 1
        serial, generation = self._costume_choice_serial, self.texture_generation
        cancelled = self._costume_cancel
        self._pending_costume = None
        context = self.texture_source_index
        materials = dict(self.materials)
        entry = getattr(self,'current_archive_file',None)
        embedded = tuple(getattr(self,'embedded_textures',()))
        preferred = (getattr(entry,'texture_source_index',None),)+getattr(entry,'texture_source_indices',())
        related = self.related_texture_factory() if self.related_texture_factory else None
        def work():
            if cancelled.is_set() or serial!=self._costume_choice_serial:
                return None
            if embedded and not materials:
                return embedded,'Embedded icon texture',1,1
            if context is None:
                return None
            from koctool.model.auto_textures import find_candidate
            return find_candidate(materials,context,related,cancelled,preferred,entry,use_selected=False)
        def loaded(result):
            if cancelled.is_set() or generation!=self.texture_generation or serial!=self._costume_choice_serial:
                return
            if context is not None and entry is not None:
                context.selected_sets.pop(entry.index,None)
            self.texture_assignments.clear()
            self.texture_images.clear()
            self.texture_metadata.clear()
            self._auto_texture_labels.clear()
            self._selected_set_name=''
            self.texture_enabled.set(True)
            self.texture_flip_v.set(False)
            self.texture_ps2_alpha.set(False)
            self.texture_choice.set('No texture')
            if hasattr(self, 'texture_choices'):
                self.texture_choices.configure(values=['No texture'])
            self._load_automatic_result(result)
            if not result or not result[0]:
                self._sync_costume_controls()
                self._texture_changed()
        def failed(exc):
            if not cancelled.is_set() and generation==self.texture_generation and serial==self._costume_choice_serial:
                self._texture_error(exc)
        self.texture_jobs.submit(work,loaded,failed)

    def _texture_model_changed(self):
        self._cancel_auto_texture()
        self._auto_texture_started = None
        for label in self._auto_texture_labels:
            self.texture_images.pop(label, None)
            self.texture_metadata.pop(label, None)
        self._auto_texture_labels.clear()
        self.texture_generation += 1
        self.texture_assignments.clear()
        self.texture_revision += 1
        self._texture_keys = {'All parts': None}
        self.materials = model_materials(self.model_data, self.blocks)
        self._reset_costumes()
        for block in self.blocks:
            key = block.get('render_key') or b''
            material = self.materials.get(key)
            label = f'{material.label} · {material.tex0:016X}' if material and material.verified_register else f'Render key {key.hex(" ").upper()}' if key else 'Unassigned render key'
            self._texture_keys[label] = key
        self.texture_target.set('All parts')
        self.texture_choice.set('No texture')
        if hasattr(self, 'texture_targets'):
            self.texture_targets.configure(values=list(self._texture_keys))
            self.texture_choices.configure(values=['No texture'] + list(self.texture_images))
        self.texture_status.set('No textures assigned')

    def set_archive_textures(self, entries, related_factory=None, *, context=None, auto=True):
        from koctool.model.texture_catalog import TextureSourceIndex
        self.archive_texture_sources = list(entries)
        self.texture_source_index = context or TextureSourceIndex(entries)
        self.related_texture_factory = related_factory
        if auto:
            self.auto_assign_texture()
        if getattr(self, 'model_data', b''):
            self._list_costumes()

    def _load_automatic_result(self, result):
        self._auto_texture_started = self.texture_generation
        if result is None:
            self.costume_choice.set('No matching archive texture found')
            return
        pictures, name, count, candidates = result
        if not pictures:
            self.texture_status.set(f'{candidates:,} compatible sets; no default allocation identified.')
            return
        before = set(self.texture_images)
        self._textures_loaded(pictures, self.texture_generation)
        self._auto_texture_labels.update(set(self.texture_images) - before)
        self._selected_set_name = name
        basis = getattr(getattr(self, 'current_archive_file', None), 'texture_source_basis', '')
        known_index = getattr(getattr(self, 'current_archive_file', None), 'texture_source_index', None)
        known_source = next((e for e in self.archive_texture_sources if e.index == known_index), None)
        known_name = (known_source.filename or f'file{format_file_id(known_source.index)}{known_source.ext}') if known_source else ''
        if not known_name or not any(len(p)>3 and p[3].get('source') == known_name for p in pictures):
            basis = ''
        note = pictures[0][3].get('assignment_note', '') if len(pictures[0]) > 3 else ''
        coverage = f' · {count}/{len(self.materials)} slots' if self.materials else ''
        self.texture_status.set(f'{name}{coverage}' + (f' · {note or basis}' if note or basis else ''))
        self._sync_costume_controls()

    def _cancel_auto_texture(self):
        if getattr(self, '_auto_texture_cancel', None) is not None:
            self._auto_texture_cancel.set()

    def _auto_texture_changed(self):
        self._cancel_auto_texture()
        if self.texture_auto.get():
            self._auto_texture_started = None
            self.auto_assign_texture(force=True)

    def auto_assign_texture(self, force=False):
        if not self.texture_auto.get() or not getattr(self, 'materials', {}):
            return
        if not self.archive_texture_sources and not self.related_texture_factory:
            return
        if not force and (self.texture_assignments or self._auto_texture_started == self.texture_generation):
            return
        self._cancel_auto_texture()
        cancelled = self._auto_texture_cancel = Event()
        generation = self.texture_generation
        self._auto_texture_started = generation
        materials = dict(self.materials)
        sources = self.texture_source_index or [copy.copy(entry) for entry in self.archive_texture_sources]
        entry = getattr(self, 'current_archive_file', None)
        preferred = (getattr(entry, 'texture_source_index', None),) + getattr(entry, 'texture_source_indices', ())
        related = self.related_texture_factory() if self.related_texture_factory else None
        self.texture_status.set('Finding matching archive textures…')
        def work():
            from koctool.model.auto_textures import find_candidate
            return find_candidate(materials, sources, related, cancelled, preferred, entry,
                                  use_selected=self.texture_selection_enabled)
        def loaded(result):
            if cancelled.is_set() or generation != self.texture_generation:
                return
            self._load_automatic_result(result)
        def failed(exc):
            if not cancelled.is_set() and generation == self.texture_generation:
                self.texture_status.set(f'Automatic texture lookup failed: {exc}')
        self.texture_jobs.submit(work, loaded, failed)

    def add_textures(self):
        if not self.texture_selection_enabled:
            return
        paths = filedialog.askopenfilenames(parent=self.root.winfo_toplevel(), title='Add model textures',
            filetypes=[('Textures / images', '*.tm2 *.bin *.piw *.pal *.comp *.png *.bmp *.tga *.jpg *.jpeg'), ('All files', '*.*')])
        if paths:
            self._cancel_auto_texture()
            generation = self.texture_generation
            self.texture_status.set('Loading textures…')
            def work():
                pictures = []
                for path in paths:
                    if Path(path).stat().st_size > 128 * 1024 * 1024:
                        raise ValueError('Texture file exceeds the 128 MiB limit.')
                    pictures.extend(load_texture_data(Path(path).read_bytes(), Path(path).name))
                return pictures
            self.texture_jobs.submit(work, lambda value: self._textures_loaded(value, generation), self._texture_error)

    def add_archive_texture(self):
        if not self.texture_selection_enabled:
            return
        from koctool.model.texture_sets import TextureSet, compatible_sets
        from koctool.model.texture_catalog import TextureSourceIndex
        related = self.related_texture_factory() if self.related_texture_factory else None
        if not self.archive_texture_sources and not related:
            return
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title('Add texture from archive')
        window_header(dialog,'Add Archive Texture')
        dialog.transient(self.root.winfo_toplevel())
        dialog.geometry('630x460')
        query = tk.StringVar(dialog)
        ttk.Entry(dialog, textvariable=query).pack(fill='x', padx=8, pady=8)
        matching = tk.BooleanVar(dialog, bool(getattr(self, 'materials', {})))
        ttk.Checkbutton(dialog, text='Show matching material slots only', variable=matching).pack(anchor='w', padx=8)
        status = tk.StringVar(dialog, 'Reading texture material metadata…')
        from koctool.ui.status_bar import StatusBar
        dialog.status_bar = StatusBar(dialog, textvariable=status)
        dialog.status_bar.pack(side='bottom', fill='x')
        frame = ttk.Frame(dialog)
        frame.pack(fill='both', expand=True, padx=8)
        choices = tk.Listbox(frame, selectmode='extended', exportselection=False)
        scroll = ttk.Scrollbar(frame, command=choices.yview)
        choices.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        choices.pack(fill='both', expand=True)
        shown = []
        records = []
        materials = dict(getattr(self, 'materials', {}))
        model_entry = getattr(self, 'current_archive_file', None)
        context = self.texture_source_index or TextureSourceIndex(self.archive_texture_sources)
        def item_name(item):
            return item.name if isinstance(item, TextureSet) else item.filename or f'file{format_file_id(item.index)}{item.ext}'
        def refresh(*_):
            shown.clear()
            choices.delete(0, 'end')
            for entry, count in records:
                label = item_name(entry)
                if query.get().casefold() in label.casefold() and (count or not matching.get()):
                    shown.append(entry)
                    choices.insert('end', f'{count}/{len(materials)} slots · {label}' if materials else label)
        query.trace_add('write', refresh)
        matching.trace_add('write', refresh)
        refresh()
        progress_queue = SimpleQueue()
        indexing = True
        poll_job = None
        sources = list(self.archive_texture_sources)
        def identify():
            nonlocal context
            if not sources and related:
                context = context.related_context(related)
            sets = compatible_sets(materials, context, model_entry)
            if sources and related and getattr(model_entry, 'texture_mode', '') not in ('koc2-outfit','body-parts'):
                sets += compatible_sets(materials, context.related_context(related))
            represented = {id(ref.entry) for item in sets for ref in item.pictures}
            return [(item, item.count) for item in sets] + [(entry, 0) for entry in context.entries if id(entry) not in represented]
        def identified(result):
            nonlocal indexing
            indexing = False
            if not dialog.winfo_exists():
                return
            records[:] = sorted(result, key=lambda item: -item[1])
            refresh()
            status.set(f'{sum(count > 0 for _, count in records):,} compatible sets. '
                       'Costume sets include all their part assignments; repeated picture slots are listed by frame.')
        def identify_failed(exc):
            nonlocal indexing
            indexing = False
            if dialog.winfo_exists():
                status.set(str(exc))
        def poll():
            nonlocal poll_job
            poll_job = None
            if not dialog.winfo_exists() or not indexing:
                return
            try:
                while True:
                    i, total = progress_queue.get_nowait()
                    status.set(f'Reading picture headers {i:,} / {total:,}…')
            except Empty:
                pass
            poll_job = dialog.after(60, poll)
        def closed(event):
            nonlocal poll_job, query, matching, status
            if event.widget is dialog:
                if poll_job is not None:
                    dialog.after_cancel(poll_job)
                    poll_job = None
                # Dispose Tcl-backed variables on the UI thread, before a worker can collect closures.
                query = matching = status = None
        dialog.bind('<Destroy>', closed, add='+')
        self.texture_jobs.submit(identify, identified, identify_failed)
        poll_job = dialog.after(60, poll)
        self.texture_archive_dialog = dialog
        def add():
            entries = [shown[i] for i in choices.curselection()]
            if not entries:
                return
            self._cancel_auto_texture()
            generation = self.texture_generation
            # Capture immutable payloads on Tk's thread; workers never access live entries.
            payloads = [e if isinstance(e, TextureSet) else
                (e.data, e.block_size, e.uncomp_size, bool(e.comp_flag), item_name(e)) for e in entries]
            dialog.destroy()
            def work():
                from koctool.viewers.ArchivePreview import preview_payload
                pictures = []
                for payload in payloads:
                    if isinstance(payload, TextureSet):
                        pictures.extend(payload.load(context))
                    else:
                        data, block, allocation, compressed, name = payload
                        pictures.extend(load_texture_data(preview_payload(data, block, allocation, compressed), name))
                return pictures
            self.texture_status.set('Loading archive textures…')
            self.texture_jobs.submit(work, lambda value: self._textures_loaded(value, generation), self._texture_error)
        dialog_actions(dialog,primary=('Add Selected',add),cancel=('Cancel',dialog.destroy))
        dialog.bind('<Escape>',lambda event:dialog.destroy())
        from koctool.ui.windows import show_centered
        show_centered(dialog, 630, 460)
        dialog.grab_set()

    def _texture_error(self, exc):
        self.texture_status.set('Texture could not be loaded')
        messagebox.showerror('Add texture', str(exc), parent=self.root.winfo_toplevel())

    def _textures_loaded(self, pictures, generation=None):
        if generation is not None and generation != self.texture_generation:
            return
        from koctool.model.head_layers import scene_head_layers
        if scene_head_layers(getattr(self, 'materials', {}), self.blocks, self.chunks,
                             self.geometry_cache, self.current_archive_file):
            from koctool.model.texture_sets import head_picture_bindings
            pictures = head_picture_bindings(self.materials, pictures)
        self._cancel_auto_texture()
        sets, manual = {}, []
        for picture in pictures:
            name, image, ps2 = picture[:3]
            metadata = picture[3] if len(picture) > 3 else {}
            self.texture_serial += 1
            label = f'{self.texture_serial}: {name}'
            self.texture_images[label] = (image, ps2)
            self.texture_metadata[label] = metadata
            if metadata.get('signature') is not None and getattr(self, 'materials', {}):
                sets.setdefault(metadata['source'], []).append((label, metadata['signature']))
            else:
                manual.append(label)
        if hasattr(self, 'texture_choices'):
            self.texture_choices.configure(values=['No texture'] + list(self.texture_images))
        bound = set()
        for entries in sets.values():
            mapping = material_mapping(getattr(self, 'materials', {}), [signature for _, signature in entries])
            for key, index in mapping.items():
                self.texture_assignments[key] = entries[index][0]
                bound.add(key)
        if sets:
            self._texture_target_changed()
            self._texture_changed()
            self.texture_status.set(f'{len(bound)} / {len(getattr(self, "materials", {}))} material slots matched.')
        elif manual:
            # Raster images and embedded icon textures have no TEX0 metadata.
            self.texture_choice.set(manual[0])
            if self.texture_selection_enabled:
                self._assign_texture()
            else:
                self.texture_assignments = {None: manual[0]}
                self._texture_changed()
            self.texture_status.set('Embedded texture from the icon file.' if any(len(p)>3 and p[3].get('embedded') for p in pictures)
                else f'{len(self.texture_images)} texture picture(s). Manual assignment; no game material metadata.')

    def _texture_target_changed(self, _event=None):
        key = getattr(self, '_texture_keys', {'All parts': None})[self.texture_target.get()]
        if key is None and None not in self.texture_assignments and any(self.texture_assignments.values()):
            self.texture_choice.set('Pictures matched to parts')
        else:
            self.texture_choice.set(self.texture_assignments.get(key) or 'No texture')

    def _assign_texture(self, _event=None):
        if not self.texture_selection_enabled:
            return
        self._cancel_auto_texture()
        key = getattr(self, '_texture_keys', {'All parts': None})[self.texture_target.get()]
        label = self.texture_choice.get()
        if key is None:
            self.texture_assignments.clear()
        self.texture_assignments[key] = label if label in self.texture_images else None
        self._texture_changed()

    def _texture_changed(self):
        self.texture_revision += 1
        self.queue_redraw()

    def remove_texture(self):
        if not self.texture_selection_enabled:
            return
        self._cancel_auto_texture()
        label = self.texture_choice.get()
        self.texture_images.pop(label, None)
        self.texture_metadata.pop(label, None)
        self.texture_assignments = {key: value for key, value in self.texture_assignments.items() if value != label}
        self.texture_choices.configure(values=['No texture'] + list(self.texture_images))
        self.texture_choice.set('No texture')
        self.texture_status.set(f'{len(self.texture_images)} texture picture(s)')
        self._texture_changed()

    def texture_for_block(self, block):
        if not self.texture_enabled.get():
            return None
        key = block.get('render_key') or b''
        return self.texture_assignments.get(key, self.texture_assignments.get(None))
