"""Catalogue-driven Edit Mode part browser with project asset replacements."""
import copy
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, filedialog, messagebox, simpledialog
from pathlib import Path
from threading import Event
from PIL import Image, ImageTk

from koctool.model.edit_mode import EditSelection, allowed_rows, category_title, subgroup_title
from koctool.model.edit_catalog import category, CATEGORY_SLOTS
from koctool.model.edit_mode_assets import EditModeAssets, filename
from koctool.projects.project_replacements import ArchiveEdit
from koctool.ui.jobs import BackgroundJobs
from koctool.ui.loading import EditorLoading
from koctool.viewers.ModelViewer import ModelViewerGUI


class PartViewport(ModelViewerGUI):
    """Reuse geometry, native layer controls and GPU resources without a sidebar."""
    texture_selection_enabled = True

    def __init__(self, parent, layers, *, controls=True, isolated=False):
        self.layer_host = layers
        self.preview_controls = controls
        self.isolated = isolated
        super().__init__(parent,archive_mode=True,embedded=True)

    def _setup_preview_ui(self):
        self.status_var = tk.StringVar(self.root,'')
        self.wireframe_var = tk.BooleanVar(self.root,False)
        if self.preview_controls:
            toolbar = self.preview_toolbar = ttk.Frame(self.root);toolbar.pack(fill='x',pady=(0,4))
            self.reset_camera_button=ttk.Button(toolbar,text='Reset camera',command=self.zoom_reset);self.reset_camera_button.pack(side='left')
            self.pose_button=ttk.Button(toolbar,text='T-Pose')
            ttk.Checkbutton(toolbar,text='Edges',variable=self.wireframe_var,command=self.toggle_wireframe).pack(side='left',padx=6)
            ttk.Checkbutton(toolbar,text='Textures',variable=self.texture_enabled,command=self._texture_changed).pack(side='left')
        # The renderer's internal selectors are not part of this interface.
        self.internal_controls = ttk.Frame(self.root)
        self._texture_controls(self.internal_controls)
        from koctool.model.parts import build_parts_panel
        build_parts_panel(self,self.layer_host).pack(fill='both',expand=True)
        self.viewport_container = ttk.Frame(self.root,width=450,height=430)
        self.viewport_container.pack(fill='both',expand=True)
        self.viewport_container.pack_propagate(False)
        self.scene_radius,self.scene_center = 1.0,(0.,0.,0.)
        self._build_viewport()

    def pose_control(self,command,animated,visible=True):
        if not hasattr(self,'pose_button'):return
        self.pose_button.configure(text='T-Pose' if animated else 'Animate',command=command)
        if visible:self.pose_button.pack(side='left',after=self.reset_camera_button,padx=(6,0))
        else:self.pose_button.pack_forget()

    def _list_costumes(self):
        pass  # The edit tree, rather than material candidates, owns selection.

    def _sync_costume_controls(self):
        pass

    def auto_assign_texture(self,force=False):
        pass  # Every accepted frame already contains its verified pictures.

    def zoom_reset(self,redraw=True):
        super().zoom_reset(redraw=False)
        # Fit once to the reset view. Rotating the mesh must not refit/zoom it.
        self._fit_rotation=(self.rot_x,self.rot_y)
        if not self.isolated and getattr(self,'composite',False) and not getattr(self,'prop_preview',False):
            self.zoom_level=1.40 if getattr(self,'character_preview',False) else .90
        if getattr(self,'animation_preview',False):self.zoom_level=1.40 if getattr(self,'character_preview',False) else .90
        self._update_status_zoom()
        if redraw:self.queue_redraw()

    def _fit_distance(self,width,height):
        if getattr(self,'animation_preview',False) and getattr(self,'animation_extents',None) is not None:
            from koctool.model.part_preview import fitted_distance
            return fitted_distance(self.animation_extents,*self._fit_rotation,width/height)
        if getattr(self,'animation_preview',False) or not self.isolated or not hasattr(self,'part_extents'):
            return super()._fit_distance(width,height)
        from koctool.model.part_preview import fitted_distance
        return fitted_distance(self.part_extents,*self._fit_rotation,width/height)

    def _textures_loaded(self,pictures,generation=None):
        if not getattr(self,'composite',False):
            return super()._textures_loaded(pictures,generation)
        for name,image,ps2,metadata in pictures:
            self.texture_serial += 1
            label = f'{self.texture_serial}: {name}'
            self.texture_images[label] = (image,ps2)
            self.texture_metadata[label] = metadata
            for key in metadata['assembly_keys']:self.texture_assignments[key] = label
        self.texture_choices.configure(values=['No texture']+list(self.texture_images))
        self._texture_changed()

    def _replace_part_textures(self,result):
        # The renderer batches surfaces by texture label. Retain those labels
        # when the new pictures cover the same surfaces, so only pixels upload.
        def bindings():
            groups={}
            for key,label in self.texture_assignments.items():groups.setdefault(label,set()).add(key)
            return {label:frozenset(keys) for label,keys in groups.items()}
        old_labels={keys:label for label,keys in bindings().items()}
        self._texture_model_changed()
        self._load_automatic_result(result)
        rename={label:old_labels[keys] for label,keys in bindings().items() if keys in old_labels}
        self.texture_images={rename.get(label,label):value for label,value in self.texture_images.items()}
        self.texture_metadata={rename.get(label,label):value for label,value in self.texture_metadata.items()}
        self.texture_assignments={key:rename.get(label,label) for key,label in self.texture_assignments.items()}
        self._auto_texture_labels={rename.get(label,label) for label in self._auto_texture_labels}
        self.texture_choices.configure(values=['No texture']+list(self.texture_images))
        self._texture_target_changed()

    def show_result(self,result,whole, *, preserve_view=False):
        if result.get('unavailable'):
            self._category_keys=set();self.queue_redraw();return
        state = result['state']
        scope = (state.active in (15,16,17) if whole else state.active,whole)
        camera = {name:getattr(self,name) for name in ('zoom_level','rot_x','rot_y','pan_x','pan_y')}
        if hasattr(self,'_fit_rotation'):camera['_fit_rotation']=self._fit_rotation
        keep_camera = getattr(self,'_scope',None) == scope
        self._scope = scope
        self.current_archive_file = result['entry']
        self.current_model_name = filename(result['entry'])
        was_composite=getattr(self,'composite',False)
        self.composite = result['scene'].get('composite',False)
        self.prop_preview=result.get('prop_preview',False)
        self.prepared_part_names = result['scene'].get('prepared_part_names')
        from koctool.model.layer_visibility import session_visibility
        memory = session_visibility(self.root)
        memory.roles.setdefault('Blood',False)
        memory.roles.setdefault('Glasses',False)
        if state.active == 5 or self.prop_preview:
            memory.set_role('Glasses',state.glasses)
        elif self.isolated and not whole and state.active in (0,15):
            memory.set_role('Glasses',False)
        same_mesh=getattr(self,'geometry_cache',None) is result['scene']['geometry_cache']
        # Part Details prepares an isolated catalogue snapshot for each edit.
        # Identical source geometry can still keep its tree and GPU buffers
        # when that snapshot only selects different textures or colors.
        if preserve_view and keep_camera and not self.composite and not was_composite:
            same_mesh = same_mesh or all(getattr(self,key,None)==result['scene'].get(key)
                for key in ('model_data','vertex_format','koc2_position_scale'))
        if same_mesh and self.composite:
            # Keep layer rows, mesh buffers and stable material labels when
            # only the allocated pictures have changed.
            from collections import defaultdict,Counter
            labels=defaultdict(list)
            for label,metadata in self.texture_metadata.items():labels[tuple(metadata.get('assembly_keys',()))].append(label)
            pictures=result['scene']['automatic_result'][0]
            if Counter({keys:len(items) for keys,items in labels.items()})==Counter(tuple(p[3]['assembly_keys']) for p in pictures):
                for name,picture,ps2,metadata in pictures:
                    label=labels[tuple(metadata['assembly_keys'])].pop(0)
                    self.texture_images[label]=(picture,ps2);self.texture_metadata[label]=metadata
                self._texture_changed()
            else:
                # Changing attire can split one shared texture into several
                # materials. Rebind those pictures without rebuilding the tree.
                self._load_automatic_result(result['scene']['automatic_result'])
            changed=False
            for block in self.blocks:
                index=block['index'];item=self.block_iids[index]
                visible=memory.visible(self.visibility_model,index,self.block_roles.get(index))
                if self.visibility[item]!=visible:self.visibility[item]=visible;changed=True
            if changed:
                for item in reversed(self.item_meta):
                    children=self.model_tree.get_children(item)
                    if children:self.visibility[item]=any(self.visibility[c] for c in children)
                self._sync_visibility_to_tree()
        elif same_mesh and preserve_view:
            self._replace_part_textures(result['scene']['automatic_result'])
        else:self.load_preview_scene(result['scene'])
        self._category_keys = None
        self._glasses_only=self.isolated and not whole and state.active==5
        if not whole and state.active in (*CATEGORY_SLOTS,16):
            slots = set(CATEGORY_SLOTS.get(state.active,()))
            if state.active in (16,17) or not self.isolated and state.active==result['choice'].edit_category:
                slots.update(result['choice'].component_slots)
            if self.isolated and result.get('part_slots') is not None:slots=set(result['part_slots'])
            keys = {key for key,label in self.texture_assignments.items()
                    if self.texture_metadata[label].get('assembly_slot') in slots}
            if keys or self.isolated:
                self._category_keys = keys
            if self.isolated and state.active==16 and state.outfit_shape==0:self._category_keys=set()
        if not same_mesh:self._sync_visibility_to_tree()
        visible = list(self._iter_visible_blocks())
        # Loading the same mesh with new textures restores the scene's original
        # full-body bounds. Refit the isolated region on every part selection.
        if visible and (self.isolated or not same_mesh or not keep_camera):
            import numpy as np
            vertices = np.concatenate([geometry['vertices'] for block,geometry in visible])
            low,high = vertices.min(axis=0),vertices.max(axis=0)
            self.part_extents=(high-low)/2
            self.scene_center = tuple((low+high)/2)
            self.scene_radius = max(.001,float(np.linalg.norm(high-low))/2)
        if keep_camera:
            for name,value in camera.items():setattr(self,name,value)
            self._update_status_zoom()
        else:self.zoom_reset(redraw=False)
        self.queue_redraw()

    def _iter_visible_blocks(self):
        keys = getattr(self,'_category_keys',None)
        for block,geometry in super()._iter_visible_blocks():
            if getattr(self,'prop_preview',False) and block.get('component')=='Head' and self.block_roles.get(block['index'])!='Glasses':continue
            if getattr(self,'_glasses_only',False) and self.block_roles.get(block['index'])!='Glasses':continue
            if keys is None or block.get('render_key',b'') in keys:
                yield block,geometry


class ScrollFrame(ttk.Frame):
    def __init__(self,parent,*,stretch=False,fit_content=False,content_padding=0):
        super().__init__(parent)
        self.canvas = tk.Canvas(self,highlightthickness=0,bg='#f0f0f0',width=300)
        scrollbar = ttk.Scrollbar(self,orient='vertical',command=self.canvas.yview)
        if not fit_content:scrollbar.pack(side='right',fill='y')
        self.canvas.pack(side='left',fill='both',expand=True)
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.content = ttk.Frame(self.canvas,padding=content_padding)
        self.item = self.canvas.create_window(0,0,window=self.content,anchor='nw')
        self._layout_job=None;self._region=None;self._content_width=None
        self.stretch=stretch;self.fit_content=fit_content;self._content_height=None
        self.content.bind('<Configure>',self._schedule_layout)
        # A shrinking canvas window can move wholly outside the viewport;
        # Tk then unmaps it instead of delivering its new actual size.
        self.content.bind('<Unmap>',self._schedule_layout)
        self.content.bind('<Map>',self._schedule_layout)
        self.canvas.bind('<Configure>',self._resize_canvas)
        self.bind('<Destroy>',self._destroy_scroll,add='+')
        # Scope wheel events to this frame; never install an application-wide bind_all.
        self.bind_wheel(self.canvas)

    def bind_wheel(self,widget):
        widget.bind('<MouseWheel>',self._wheel)

    def _wheel(self,event):
        # Once clicked (or reached by Tab), let the native combobox binding
        # scroll its choices and emit <<ComboboxSelected>>. Hovering an
        # unfocused field still scrolls the containing form.
        widget=event.widget
        if isinstance(widget,ttk.Combobox) and str(widget.tk.call('focus'))==str(widget):
            return
        if self.content.winfo_reqheight()>self.canvas.winfo_height():
            self.canvas.yview_scroll(-int(event.delta/120),'units')
        return 'break'

    def _resize_canvas(self,event):
        # Size the form before its first paint; delaying this to idle exposes
        # its natural width for one frame, then squeezes all its controls.
        if event.width>1 and event.width!=self._content_width:
            self._content_width=event.width
            self.canvas.itemconfigure(self.item,width=event.width)
        self._schedule_layout()

    def _schedule_layout(self,event=None):
        if self._layout_job is None:self._layout_job=self.after_idle(self._layout)

    def _layout(self):
        self._layout_job=None
        if self.fit_content:
            wanted=self.content.winfo_reqheight()
            if int(self.canvas['height'])!=wanted:self.canvas.configure(height=wanted)
        width,height=self.canvas.winfo_width(),self.canvas.winfo_height()
        if width<=1 or height<=1:return
        if width!=self._content_width:
            self._content_width=width;self.canvas.itemconfigure(self.item,width=width)
        # Tk allows a negative scroll origin when a region is shorter than
        # its viewport. Keep short forms pinned to the top, including after
        # switching from a longer form or resizing the window.
        region=(0,0,width,max(height,self.content.winfo_reqheight()))
        if self.stretch and self._content_height!=region[3]:
            self._content_height=region[3];self.canvas.itemconfigure(self.item,height=region[3])
        if region!=self._region:
            self._region=region;self.canvas.configure(scrollregion=region)
        if self.canvas.canvasy(0)<0 or region[3]<=height:
            if self.canvas.canvasy(0)!=0:self.canvas.yview_moveto(0)

    def _destroy_scroll(self,event):
        if event.widget==self and self._layout_job is not None:
            self.after_cancel(self._layout_job);self._layout_job=None


class EditModeViewer(EditorLoading):
    start_maximized = True

    def __init__(self,parent,main_app):
        self.app = main_app
        self.project_iso = main_app.current_iso_path
        self.window = tk.Toplevel(parent)
        self.window.title('King of Colosseum Tool: Edit Mode Editor')
        self.window.withdraw()
        self.window.minsize(1080,650)
        width = min(1500,self.window.winfo_screenwidth()-60)
        height = min(900,self.window.winfo_screenheight()-90)
        self.window.geometry(f'{width}x{height}+{(self.window.winfo_screenwidth()-width)//2}+{(self.window.winfo_screenheight()-height)//2}')
        self.window.protocol('WM_DELETE_WINDOW',self.request_close)
        self.closed,self.busy = False,False
        self._pending_change = False
        from koctool.model.edit_session import EditMemorySession
        self.memory_session = EditMemorySession(main_app)
        self.assets,self.result = None,None
        self.selection = EditSelection()
        self.serial = 0
        self.cancelled = Event()
        self.photo_refs = []
        self.file_controls,self.picture_controls = {},{}
        self.jobs = BackgroundJobs(self.window)
        self._build()
        self.window.bind('<Destroy>',self._destroyed,add='+')
        show_centered(self.window,maximized=self.start_maximized)
        self.reload()

    def _build(self):
        from koctool.viewers.part_catalogue_layout import PartCatalogueLayout
        PartCatalogueLayout(self)

    def _build_browser(self):
        header = ttk.Frame(self.window,padding=(10,8));header.pack(fill='x')
        ttk.Label(header,text='EDIT MODE · PARTS',style='Title.TLabel').pack(side='left')
        self.game_name = tk.StringVar(self.window,'Reading project…')
        ttk.Label(header,textvariable=self.game_name).pack(side='left',padx=20)
        self.refresh_button = ttk.Button(header,text='Reset',command=self.reset)
        self.refresh_button.pack(side='right')
        self.import_button = ttk.Button(header,text='Import',command=self.import_options)
        self.import_button.pack(side='right',padx=5)
        self.whole = tk.BooleanVar(self.window,True)
        ttk.Checkbutton(header,text='Complete model',variable=self.whole,command=self._scope_changed).pack(side='right',padx=10)
        presets = ttk.Frame(self.window,padding=(10,0,10,7));presets.pack(fill='x')
        ttk.Label(presets,text='Appearance').pack(side='left',padx=(0,6))
        self.preset_group=ttk.Combobox(presets,state='readonly',width=28)
        self.preset_group.pack(side='left',padx=(0,6));self.preset_group.bind('<<ComboboxSelected>>',self._preset_group_changed)
        self.preset_choice=ttk.Combobox(presets,state='readonly',width=35)
        self.preset_choice.pack(side='left',fill='x',expand=True);self.preset_choice.bind('<<ComboboxSelected>>',self._preset_selected)
        self.preset_source=tk.StringVar(self.window,'')
        ttk.Label(presets,textvariable=self.preset_source).pack(side='left',padx=10)
        self.status = tk.StringVar(self.window,'')
        from koctool.ui.status_bar import StatusBar
        self.status_bar=StatusBar(self.window,textvariable=self.status);self.status_bar.pack(side='bottom',fill='x')
        panes = ttk.Panedwindow(self.window,orient='horizontal');panes.pack(fill='both',expand=True,padx=8,pady=(0,8))
        left = ttk.Frame(panes,width=285);panes.add(left,weight=0)
        centre = ttk.Frame(panes,width=500);panes.add(centre,weight=3)
        right = ttk.LabelFrame(panes,text='Allocated textures',padding=6,width=500);panes.add(right,weight=2)
        self.search = tk.StringVar(self.window,'')
        ttk.Label(left,text='Search edit parts').pack(anchor='w')
        search = ttk.Entry(left,textvariable=self.search);search.pack(fill='x',pady=(3,5))
        self.search.trace_add('write',lambda *args:self._populate_tree())
        navigation = ttk.Frame(left);navigation.pack(fill='both',expand=True)
        self.tree = ttk.Treeview(navigation,columns=('count',),show='tree',selectmode='browse',height=18)
        scroll = ttk.Scrollbar(navigation,command=self.tree.yview)
        scroll.pack(side='right',fill='y');self.tree.pack(fill='both',expand=True)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.column('#0',width=235,minwidth=130)
        self.tree.column('count',width=40,minwidth=40,stretch=False,anchor='e')
        self.tree.bind('<<TreeviewSelect>>',self._tree_selected)
        self.tree.bind('<F2>',self._edit_name)
        self.tree.bind('<Double-1>',self._edit_name)
        self.name_button = ttk.Button(left,text='Edit name…',command=self._edit_name)
        self.name_button.pack(fill='x',pady=(4,0))
        layers = ttk.Frame(left,height=230);layers.pack(fill='x',pady=(8,0));layers.pack_propagate(False)
        self.title = tk.StringVar(self.window,'Select an edit part')
        ttk.Label(centre,textvariable=self.title,font=('Segoe UI',11,'bold'),wraplength=540).pack(fill='x',pady=(0,6))
        self.configuration = tk.StringVar(self.window,'')
        ttk.Label(centre,textvariable=self.configuration,wraplength=540).pack(fill='x',pady=(0,6))
        self.model_host = ttk.Frame(centre);self.model_host.pack(fill='both',expand=True)
        self.viewer = PartViewport(self.model_host,layers)
        transparency = ttk.Frame(right);transparency.pack(fill='x',pady=(0,5))
        self.ignore_alpha = tk.BooleanVar(self.window,False)
        ttk.Checkbutton(transparency,text='PS2 alpha transparency',variable=self.viewer.texture_ps2_alpha,
            command=self._transparency_changed).pack(side='left')
        ttk.Checkbutton(transparency,text='Ignore transparency',variable=self.ignore_alpha,
            command=self._transparency_changed).pack(side='left',padx=6)
        self.files_box = ttk.LabelFrame(centre,text='Model files',height=115,padding=5)
        self.files_box.pack(fill='x',pady=(7,0));self.files_box.pack_propagate(False)
        self.files_scroll = ScrollFrame(self.files_box);self.files_scroll.pack(fill='both',expand=True)
        self.textures = ScrollFrame(right);self.textures.pack(fill='both',expand=True)
        exports = ttk.Frame(centre);exports.pack(fill='x',pady=(4,0))
        ttk.Button(exports,text='Extract models…',command=lambda:self.extract_all('model')).pack(side='left')
        ttk.Button(exports,text='Extract textures…',command=lambda:self.extract_all('texture')).pack(side='left',padx=6)

    def _project_token(self):
        # Audio lives outside the model/text archives. Include its project
        # references too, so row imports/reset cannot use a stale snapshot.
        return (self.app.current_iso_path,
                tuple(sorted((key,id(value)) for key,value in self.app.archive_edits.items())),
                tuple(sorted((key,id(value)) for key,value in self.app.replaced_files.items())))

    def reset(self):
        if hasattr(self,'part_layout'):return self.part_layout.reset()
        if self.busy:return
        self.selection = EditSelection()
        self.search.set('');self.whole.set(True)
        self.viewer.texture_ps2_alpha.set(False);self.ignore_alpha.set(False)
        self.viewer.texture_ignore_all = False
        self.viewer._scope = None
        self._last_click = None
        self._reset_selection = True
        self.reload()

    def reload(self):
        if self.closed or self.busy:
            return
        if self.app.current_iso_path != self.project_iso:
            self.close();return
        self.busy = True
        loading=self._start_loading_progress('Edit Mode Editor')
        self.cancelled.set();self.serial += 1
        token=self._project_token()
        edits,files = dict(self.app.archive_edits),dict(self.app.replaced_files)
        def loaded(assets):
            self.busy = False
            if self._project_token()!=token:
                self._failed(ValueError('Project assets changed while opening the viewer. Press Reset to use the latest files.'))
                return
            first_load = self.assets is None
            self.assets = assets
            loading.report('Preparing editor…',97)
            self.preset_group.configure(values=list(dict.fromkeys(r.group for r in assets.presets)))
            if assets.presets:self.preset_group.current(0)
            self._preset_group_changed()
            self.snapshot = self._project_token()
            self.game_name.set({'SLPM_656.02':'King of Colosseum II','SLPM_651.76':'King of Colosseum · Red','SLPM_652.06':'King of Colosseum · Green'}[assets.profile])
            if first_load or getattr(self,'_reset_selection',False):
                self._reset_selection = False
                cat,index = self._initial_part()
                self.selection.entrance_head = assets.category(0)[index if cat==0 else 0]['source']
                self.tree.delete(*self.tree.get_children())
                self.select_part(cat,index,reveal=False)
            else:
                self._populate_tree()
                self._request_frame()
        self.jobs.submit(lambda:EditModeAssets.open(self.project_iso,edits,files,
            include_presets=not hasattr(self,'part_layout'),progress=loading.report),loaded,self._failed)

    def _initial_part(self):
        return 0,self.assets.allowed(0,self.selection)[0][0]

    def _populate_tree(self, *, preserve_selection=True):
        if hasattr(self,'part_layout'):return self.part_layout.refresh()
        if not self.assets or self.closed:
            return
        old = self.tree.selection() if preserve_selection else ()
        expanded = set()
        def remember(parent=''):
            for iid in self.tree.get_children(parent):
                if self.tree.item(iid,'open'):expanded.add(iid)
                remember(iid)
        remember()
        self._building_tree = True
        self.tree.delete(*self.tree.get_children())
        text = self.search.get().strip().casefold()
        # Native appearance order: right hand precedes left hand.
        order = tuple(range(15))
        entrance=(15,16,17,19,20) if self.assets.profile=='SLPM_656.02' else (15,16,17,18)
        for group,label,cats in [('attire','Attire',order),('entrance','Entrance',entrance)]:
            self.tree.insert('','end',iid=group,text=label,open=bool(text) or group in expanded)
            for cat in cats:
                title = self.assets.text.title(cat)
                rows = self.assets.allowed(cat,self.selection)
                grouped_rows = {i:self.assets.text.browse_group(cat,i,r) for i,r in rows}
                matches = [(i,r) for i,r in rows if not text or text in r['name'].casefold()
                           or text in title.casefold() or text in category_title(cat).casefold()
                           or text in (grouped_rows[i][1] if grouped_rows[i] else '').casefold()]
                if text and not matches:
                    continue
                iid = f'cat:{cat}'
                self.tree.insert(group,'end',iid=iid,text=title,values=(len(matches),),
                                 open=bool(text) or iid in expanded)
                # Preserve source order inside each group, with groups appearing
                # in their native catalogue order. II's subgroup order is explicit.
                if self.assets.profile=='SLPM_656.02':matches=sorted(matches,key=lambda pair:(pair[1]['subgroup'],pair[0]))
                else:
                    def group_order(pair):
                        group=grouped_rows[pair[0]]
                        key=group[0] if group else ''
                        if key.startswith(('attire-','faction-')):return (0,int(key.split('-')[1]),pair[0])
                        return (1 if key=='samples' else 2,0,pair[0])
                    matches=sorted(matches,key=group_order)
                for index,row in matches:
                    group_info = grouped_rows[index]
                    parent = iid
                    if group_info:
                        group_id,group_name = group_info
                        parent = f'group:{cat}:{group_id}'
                        if not self.tree.exists(parent):
                            self.tree.insert(iid,'end',iid=parent,text=group_name,
                                             values=(sum(grouped_rows[i]==group_info for i,_ in matches),),
                                             open=bool(text) or parent in expanded)
                    self.tree.insert(parent,'end',iid=f'part:{cat}:{index}',text=row['name'])
        if old and self.tree.exists(old[0]):
            self.tree.selection_set(old[0])
        self._building_tree = False

    def _tree_selected(self,event=None):
        if getattr(self,'_building_tree',False) or not self.assets or self.busy:
            return
        items = self.tree.selection()
        if not items:
            return
        bits = items[0].split(':')
        if bits[0] == 'part':
            cat,index = map(int,bits[1:])
            # Tk may deliver a queued selection event after a tree rebuild.
            key = (cat,index,self.selection.body_type,self.selection.body_size,self.selection.body_shape,self.selection.outfit_shape)
            if (key == getattr(self,'_last_click',None) and self.selection.active == cat
                    and self.selection.choices.get(cat) == index):
                return
            self.assets.select(self.selection,cat,index)
            self._last_click = (cat,index,self.selection.body_type,self.selection.body_size,self.selection.body_shape,self.selection.outfit_shape)
            if cat in (2,3,4,16):
                self._populate_tree()
        elif bits[0] in ('cat','group'):
            cat = int(bits[1]);self.selection.active = cat
            if bits[0] == 'group':
                candidates = [int(i.split(':')[2]) for i in self.tree.get_children(items[0])]
                current = self.selection.choices.get(cat)
                if candidates:self.assets.select(self.selection,cat,current if current in candidates else candidates[0])
        else:
            self.selection.active = 4 if bits[0] == 'attire' else 16
        self._request_frame()

    def select_part(self,cat,index,*,reveal=True):
        """Also used by real-file GUI verification."""
        self.assets.select(self.selection,cat,index)
        self._last_click = (cat,index,self.selection.body_type,self.selection.body_size,self.selection.body_shape,self.selection.outfit_shape)
        self._populate_tree()
        iid = f'part:{cat}:{index}'
        if self.tree.exists(iid):
            self.tree.selection_set(iid)
            if reveal:self.tree.see(iid)
        self._request_frame()

    def _request_frame(self, *, notice=''):
        from koctool.viewers.stance_preview import stop_stance
        stop_stance(self)
        motion=getattr(self,'move_preview',None)
        if motion:motion.close(restore=False)
        self.cancelled.set();self.cancelled = Event();self.serial += 1
        self.frame_pending = True
        self.import_button.configure(state='disabled')
        serial,cancelled,state,assets = self.serial,self.cancelled,copy.deepcopy(self.selection),self.assets
        if getattr(self,'part_layout',None) is not None:
            assets=self.part_layout.preview_assets()
        complete = self.whole.get()
        self._start_frame_loading_progress()
        def loaded(result):
            if serial != self.serial or result is None:
                return
            self.frame_pending = False
            self.import_button.configure(state='normal')
            self.result = result
            display=result
            if result.get('_stance'):
                display=dict(result,scene=dict(result['scene'],geometry_cache=result['_stance'][3]))
            self.viewer.show_result(display,complete)
            row = assets.category(state.active)
            index = state.choices.get(state.active)
            part = row[index]['name'] if index is not None and index < len(row) else category_title(state.active)
            self.title.set(f'{assets.text.title(state.active)} · {part}')
            descriptions = []
            for cat,value in ((2,state.body_type),(3,state.body_size),(4,state.body_shape)):
                name = next(r['name'] for r in assets.category(cat) if r['source']==value)
                descriptions.append(f'{assets.text.title(cat)}: {name}')
            self.configuration.set(' · '.join(descriptions))
            self._show_files(result)
            self.status.set(f'{filename(result["entry"])} · {len(result["cards"])} texture pictures · {assets.archive}'
                + (f' · {notice}' if notice else ''))
            if hasattr(self,'part_layout'):self.part_layout.frame_ready(result)
            self._finish_loading_progress()
            self._frame_animation_ready(result,assets)
        def failed(exc):
            if serial == self.serial:
                self._frame_failed(exc)
        animate=self._wants_stance(state) and getattr(self,'animate_stance',True)
        cached=getattr(self,'_stance_motion_cache',{})
        def work():
            result=assets.prepare(state,cancelled,complete=complete)
            if result is not None and animate and not cancelled.is_set():
                from koctool.viewers.stance_preview import prepare_stance
                result['_stance']=prepare_stance(self,assets,result,cancelled,cached)
            return result
        self.jobs.submit(work,loaded,failed)

    def _wants_stance(self,state):
        return state.active==1

    def _frame_animation_ready(self,result,assets):
        available=self._wants_stance(result['state'])
        animated=getattr(self,'animate_stance',True)
        self.viewer.pose_control(self._toggle_stance,animated,available)
        if available and animated:
            from koctool.viewers.stance_preview import StancePreview
            StancePreview(self,result,assets,prepared=result.get('_stance'))

    def _toggle_stance(self):
        self.animate_stance=not getattr(self,'animate_stance',True)
        self.viewer.pose_control(self._toggle_stance,self.animate_stance)
        if self.frame_pending:
            self._request_frame();return
        if not self.result:return
        from koctool.viewers.stance_preview import stop_stance
        stop_stance(self,restore=True)
        if self.animate_stance:self._frame_animation_ready(self.result,self.assets)

    def _frame_failed(self,exc):
        self.frame_pending=False
        self._failed(exc)

    def _scope_changed(self):
        if self.result:
            self._request_frame()

    def _transparency_changed(self):
        self.viewer.texture_ignore_all = self.ignore_alpha.get()
        self.viewer._texture_changed()
        if self.result:self._show_files(self.result)

    def _file_row(self,parent,number,*,picture=None,part=''):
        entry = self.assets.files[number-1]
        row = ttk.Frame(parent);row.pack(fill='x',pady=3)
        ttk.Label(row,text=part,width=17,anchor='w').pack(side='left',padx=(0,5))
        replacement = self.assets.replacements.get(number-1)
        label = filename(entry) + (f' · Picture {picture+1}' if picture is not None else '')
        if replacement:
            label += ' ← ' + (Path(replacement.path).name or 'Project replacement')
        field = ttk.Entry(row,width=1)
        field.insert(0,label);field.configure(state='readonly')
        field.pack(side='left',fill='x',expand=True)
        reset = ttk.Button(row,text='Reset',width=6,command=lambda:self.replace_file(number,None))
        reset.pack(side='right',padx=(4,0))
        reset.configure(state='normal' if replacement else 'disabled')
        button = ttk.Button(row,text='Import',width=9,command=lambda:self.file_import_dialog(number,picture))
        button.pack(side='right',padx=(4,0))
        extract = ttk.Button(row,text='Extract…',width=8,command=lambda:self.extract_file(number,picture))
        extract.pack(side='right',padx=(4,0))
        (self.files_scroll if picture is None else self.textures).bind_wheel(field)
        controls = dict(field=field,replace=button,reset=reset,extract=extract)
        if picture is None:self.file_controls[number] = controls
        else:self.picture_controls[number,picture] = controls
        return row

    def _show_files(self,result):
        if hasattr(self,'part_layout'):return
        card_ids = tuple((c['file_id'],c['picture'],c['slot']) for c in result['cards'])
        scroll = self.textures.canvas.yview()[0] if getattr(self,'_card_ids',None)==card_ids else 0
        self._card_ids = card_ids
        # File controls are retained when an appearance only changes palettes.
        model_signature=tuple((name,e.index,id(self.assets.replacements.get(e.index-1))) for name,e in result.get('component_entries',{}).items())
        keep_files=bool(model_signature) and getattr(self,'_model_file_signature',None)==model_signature
        self._model_file_signature=model_signature
        if not keep_files:
            for child in self.files_scroll.content.winfo_children():child.destroy()
        previous_cards=getattr(self,'_texture_cards',{})
        self._texture_cards={}
        self.photo_refs.clear();self.picture_controls.clear()
        if not keep_files:self.file_controls.clear()
        self.palette_controls = {};self.card_palette_controls = {}
        if not keep_files:self.files_scroll.canvas.yview_moveto(0)
        cards = result['cards']
        keys = getattr(self.viewer,'_category_keys',None)
        if keys:
            slots = {self.viewer.texture_metadata[label].get('assembly_slot')
                     for key,label in self.viewer.texture_assignments.items() if key in keys}
            cards = [c for c in cards if c['slot'] in slots]
        state = result['state']
        component = 'Head' if state.active in (0,5,15) else 'Outfit' if state.active in (16,17) and state.outfit_shape>=3 else 'Body'
        entries = result.get('component_entries',{component:result['entry']})
        if not keep_files:
            for component,entry in entries.items():
                self._file_row(self.files_scroll.content,entry.index,part=self._part_label(component,None))
        for card in cards:
            identity=(card['file_id'],card['picture'],card['slot'],card.get('component'))
            palette_id=identity[:3]
            part=self._part_label(card.get('component'),card['slot'])
            signature=(id(self.assets),id(card['image']),part,
                tuple(card.get('palette_controls',())),
                tuple(self.selection.palettes.get(key) for key,_,_ in card.get('palette_controls',())),
                not self.viewer.texture_ps2_alpha.get(),self.ignore_alpha.get())
            cached=previous_cards.pop(identity,None)
            if cached and cached['signature']==signature:
                self._texture_cards[identity]=cached
                self.photo_refs.append(cached['photo'])
                self.picture_controls[identity[:2]]=cached['files']
                controls=cached['palettes']
                if controls:self.card_palette_controls[palette_id]=controls
                for key,widgets in controls.items():self.palette_controls.setdefault(key,widgets)
                continue
            if cached:cached['holder'].destroy()
            holder = ttk.Frame(self.textures.content,padding=(2,4))
            from koctool.ui.texture_display import display_rgba
            image = display_rgba(card['image'],ignore_ps2=not self.viewer.texture_ps2_alpha.get(),
                ignore_all=self.ignore_alpha.get())
            image.thumbnail((340,220),Image.Resampling.NEAREST)
            # Checkerboard makes alpha visible without changing the source image.
            from PIL import ImageDraw
            background = Image.new('RGBA',image.size,'#dedede');draw = ImageDraw.Draw(background)
            for y in range(0,image.height,12):
                for x in range(0,image.width,12):
                    if (x//12+y//12)%2:draw.rectangle((x,y,x+11,y+11),fill='#b8b8b8')
            background.alpha_composite(image.convert('RGBA'))
            photo = ImageTk.PhotoImage(background,master=self.window);self.photo_refs.append(photo)
            view = ttk.Label(holder,image=photo,anchor='center');view.pack(fill='x')
            self.textures.bind_wheel(view)
            ttk.Label(holder,text=f'{card["image"].width} × {card["image"].height}',anchor='center').pack(fill='x')
            self._file_row(holder,card['file_id'],picture=card['picture'],part=part)
            self._picture_palettes(holder,card)
            self._texture_cards[identity]=dict(holder=holder,signature=signature,photo=photo,image=card['image'],
                files=self.picture_controls[identity[:2]],palettes=self.card_palette_controls.get(palette_id,{}))
        for cached in previous_cards.values():cached['holder'].destroy()
        # Retain unchanged pictures and controls; only changed garment cards
        # are rebuilt. Keep the head/body/outfit order when files are replaced.
        following=None
        for cached in reversed(list(self._texture_cards.values())):
            options=dict(fill='x',pady=(0,8))
            if following is not None:options['before']=following
            cached['holder'].pack(**options)
            following=cached['holder']
        self.textures.content.update_idletasks()
        self.textures.canvas.yview_moveto(scroll)

    def _part_label(self,component,slot):
        from koctool.model.edit_palettes import SLOT_CATEGORY
        if component=='Body' and slot is None:return self.assets.text.title(2)
        if component=='Outfit':return self.assets.text.title(17)
        if component=='Head' or slot is None:return self.assets.text.title(0)
        return self.assets.text.title(SLOT_CATEGORY.get(slot,17))

    def _preset_group_changed(self,event=None):
        if not self.assets:return
        self._preset_rows=[r for r in self.assets.presets if r.group==self.preset_group.get()]
        self.preset_choice.configure(values=[r.label for r in self._preset_rows]);self.preset_choice.set('')

    def _preset_selected(self,event=None):
        i=self.preset_choice.current()
        if self.busy or i<0:return
        r=self._preset_rows[i]
        self.selection=r.selection(self.assets)
        self.whole.set(True);self._last_click=None
        self.preset_source.set(f'{self.assets.text.archive} · file{r.file} · 0x{r.offset:X}')
        # Restoring the previously highlighted part queues TreeviewSelect.
        # That event would overwrite the preset's head or linked garment.
        self._populate_tree(preserve_selection=False);self._request_frame()

    def _picture_palettes(self,parent,card):
        if hasattr(self,'part_layout'):return
        if not card.get('palette_controls'):
            return
        box=ttk.LabelFrame(parent,text='Palettes',padding=5);box.pack(fill='x',pady=(4,0))
        identity=(card['file_id'],card['picture'],card['slot'])
        controls=self.card_palette_controls[identity]={}
        for key,kind,label in card.get('palette_controls',()):
            colours,shades=self.assets.palette_engine.dimensions(kind)
            row=ttk.Frame(box);row.pack(fill='x',pady=2)
            ttk.Label(row,text=label,width=12).pack(side='left')
            colour=ttk.Combobox(row,state='readonly',width=13,values=['File palette']+[f'{n+1:02}' for n in range(colours)])
            colour.pack(side='left',fill='x',expand=True)
            shade=ttk.Combobox(row,state='readonly',width=8,values=[f'Shade {n+1}' for n in range(shades)])
            shade.pack(side='left',padx=(4,0))
            value=self.selection.palettes.get(key)
            colour.current(0 if value is None else (value&255)+1)
            shade.current(0 if value is None else value>>8)
            shade.configure(state='disabled' if value is None or shades==1 else 'readonly')
            def changed(event=None,key=key,c=colour,s=shade):
                value=None if c.current()==0 else c.current()-1 | max(0,s.current())<<8
                with self.assets.catalogue():
                    self.selection.select_palette(self.assets.profile,key,value)
                self._request_frame()
            colour.bind('<<ComboboxSelected>>',changed);shade.bind('<<ComboboxSelected>>',changed)
            self.palette_controls.setdefault(key,(colour,shade))
            controls[key]=(colour,shade)
            self.textures.bind_wheel(colour);self.textures.bind_wheel(shade)

    def _choose_file(self,number,picture):
        model = self.assets.files[number-1].asset_type.family == 'model'
        types = [('Model','*.mdl *.comp *.obj *.fbx')] if model else [('Texture / image','*.tm2 *.comp *.png *.bmp *.tga *.jpg *.jpeg')]
        path = filedialog.askopenfilename(parent=self.window,title=f'Replace {filename(self.assets.files[number-1])}',filetypes=types+[('All files','*.*')])
        if path:self.replace_file(number,path,picture=picture)

    def extract_file(self,number,picture=None):
        if self.busy or not self.result:return
        name = filename(self.assets.files[number-1])
        types = [('Native model','*.mdl')] if picture is None else [('Native texture (all pictures)','*.tm2'),('PNG picture','*.png')]
        path = filedialog.asksaveasfilename(parent=self.window,title='Extract '+name,initialfile=name,
            defaultextension=Path(name).suffix,filetypes=types)
        if not path:return
        try:
            if picture is not None and Path(path).suffix.lower()=='.png':
                from koctool.ui.texture_display import display_rgba
                card=next(c for c in self.result['cards'] if (c['file_id'],c['picture'])==(number,picture))
                display_rgba(card['image'],ignore_ps2=not self.viewer.texture_ps2_alpha.get(),
                             ignore_all=self.ignore_alpha.get()).save(path)
            else:Path(path).write_bytes(self.assets.read_file(number))
            self.status.set(f'Extracted {Path(path).name}')
        except (OSError,ValueError) as exc:self._failed(exc)

    def extract_all(self,family):
        if self.busy or not self.result:return
        folder = filedialog.askdirectory(parent=self.window,title=f'Extract {family}s')
        if not folder:return
        from koctool.model.edit_transfer import extraction_files
        try:
            files = extraction_files(self.assets,self.result,family)
            existing = [name for name in files if (Path(folder)/name).exists()]
            if existing and not messagebox.askyesno('Replace extracted files',
                'Replace these files?\n'+'\n'.join(existing),parent=self.window):return
            for name,data in files.items():(Path(folder)/name).write_bytes(data)
            self.status.set(f'Extracted {len(files)} files to {folder}')
        except (OSError,ValueError) as exc:self._failed(exc)

    def file_import_dialog(self,number,picture=None):
        if self.busy or not self.result or getattr(self,'frame_pending',False):return
        controls=self.file_controls[number] if picture is None else self.picture_controls[number,picture]
        snapshot=self.result
        def choose(game):
            if self.busy or self.result is not snapshot or getattr(self,'frame_pending',False):return
            if not game:return self._choose_file(number,picture)
            flush=getattr(self,'flush_to_memory',None)
            if flush is not None and not flush():return
            from koctool.viewers.EditModeImport import EditModeImport
            existing=getattr(self,'import_window',None)
            if existing and not existing.closed:existing.close()
            self.import_window=EditModeImport(self,destination_file=(number,picture))
        from koctool.ui.import_menu import show_asset_import
        return show_asset_import(self.window,controls['replace'],lambda:choose(False),lambda:choose(True))

    def import_options(self):
        if self.busy or not self.result or getattr(self,'frame_pending',False):return
        from koctool.ui.import_menu import show_asset_import
        from koctool.viewers.part_option_import import import_part_file
        return show_asset_import(self.window,self.import_button,lambda:import_part_file(self),self.open_import)

    def open_import(self):
        if self.busy or not self.result or getattr(self,'frame_pending',False):return
        from koctool.viewers.EditModeImport import EditModeImport
        existing = getattr(self,'import_window',None)
        if existing and not existing.closed:existing.window.lift();return existing
        self.import_window = EditModeImport(self)
        return self.import_window

    def _edit_name(self,event=None):
        if self.busy or not self.assets:return 'break'
        selected = self.tree.selection()
        if not selected or not selected[0].startswith('part:'):return
        _,cat,index = selected[0].split(':');cat,index=int(cat),int(index)
        current = self.assets.category(cat)[index]['name']
        if getattr(self,'name_editor',None):self.name_editor.destroy()
        box=self.tree.bbox(selected[0],'#0')
        if not box:return 'break'
        x,y,w,h=box
        editor=ttk.Entry(self.tree);self.name_editor=editor
        editor.insert(0,current);editor.select_range(0,'end')
        editor.place(x=x+18,y=y,width=max(80,w-18),height=h);editor.focus_set()
        def done(save):
            if not editor.winfo_exists():return 'break'
            name=editor.get();editor.destroy();self.name_editor=None
            if save and name!=current:self.rename_part(cat,index,name)
            return 'break'
        editor.bind('<Return>',lambda e:done(True));editor.bind('<Escape>',lambda e:done(False))
        editor.bind('<FocusOut>',lambda e:done(False))
        return 'break'

    def rename_part(self,cat,index,name):
        if hasattr(self,'part_layout'):
            return self.part_layout.rename(self.part_layout.catalogue.part(cat,index),name)
        if self.busy or not self.assets:return
        if self.app.current_iso_path != self.project_iso or self._project_token() != self.snapshot:
            self._failed(ValueError('Project files changed in another window. Press Reset before editing names.'));return
        self.busy = True;self._pending_change = True;self.cancelled.set();self.serial += 1
        self.status.set('Updating the edit-menu text file…')
        assets,token = self.assets,self.snapshot
        source = assets.text
        def prepared(result):
            self.busy = False;self._pending_change = False
            if self.app.current_iso_path != self.project_iso or self._project_token() != token:
                self._failed(ValueError('Project changed while updating the name. Press Reset and try again.'));return
            changes,plan = result
            self.memory_session.begin(source.iso_key)
            self.app.archive_edits[source.iso_key] = ArchiveEdit(source.document,changes,source.game,None,source.baseline)
            self.app.replaced_files[source.iso_key] = plan
            source.install(changes)
            assets._scenes.clear()
            self.snapshot = self._project_token()
            self.memory_session.changed(source.iso_key)
            explorer = getattr(self.app,'iso_tool_window',None)
            if explorer and explorer.window.winfo_exists():
                explorer.refresh_highlighting();explorer._update_replacement_status()
            self._populate_tree();self._request_frame()
        self.jobs.submit(lambda:source.stage_name(cat,index,name),prepared,self._failed)

    def replace_file(self,number,path,*,picture=None):
        if self.busy or not self.assets:return
        if self.app.current_iso_path != self.project_iso or self._project_token() != self.snapshot:
            self._failed(ValueError('Project assets changed in another window. Press Reset before replacing files.'));return
        self.busy = True;self._pending_change = True
        self.cancelled.set();self.serial += 1
        self.status.set(f'{"Replacing" if path else "Resetting"} {filename(self.assets.files[number-1])}…')
        if path:self._start_import_progress('Converting and validating the replacement file…')
        assets,token = self.assets,self.snapshot
        row_key=('part',self.selection.active,self.selection.choices.get(self.selection.active))
        def prepared(result):
            self._finish_import_progress()
            self.busy = False;self._pending_change = False
            if self.app.current_iso_path != self.project_iso or self._project_token() != token:
                self._failed(ValueError('Project changed while preparing this replacement. Reload and try again.'));return
            changes,plan = result
            key = assets.iso_key
            self.memory_session.begin(key)
            if changes:
                self.app.archive_edits[key] = ArchiveEdit(assets.document,changes,assets.game,None,assets.baseline)
                self.app.replaced_files[key] = plan
            else:
                self.app.archive_edits.pop(key,None)
                if assets.baseline:self.app.replaced_files[key] = assets.baseline
                else:self.app.replaced_files.pop(key,None)
            if hasattr(self,'part_layout'):self.part_layout.record_assets(row_key,key,assets.replacements,changes)
            assets.install(changes)
            self.snapshot = self._project_token()
            self.memory_session.changed(key)
            explorer = getattr(self.app,'iso_tool_window',None)
            if explorer and explorer.window.winfo_exists():
                explorer.refresh_highlighting();explorer._update_replacement_status()
            self._request_frame()
        self.jobs.submit(lambda:assets.stage(number,path,picture=picture),prepared,self._failed)

    def _start_import_progress(self,message):
        from koctool.ui.progress import ProgressDialog
        from koctool.ui.windows import raise_owned
        self._finish_import_progress()
        self.import_progress=ProgressDialog(self.window,title='Importing',message=message,mode='indeterminate')
        self.import_progress.label.configure(wraplength=350)
        raise_owned(self.import_progress.top,self.window)

    def _finish_import_progress(self):
        dialog=getattr(self,'import_progress',None)
        if dialog:dialog.close();self.import_progress=None

    def _failed(self,exc):
        self._finish_loading_progress()
        self._finish_import_progress()
        self.busy = False;self._pending_change = False
        if hasattr(self,'part_layout'):self.part_layout.pending_import=None
        self.status.set(str(exc))
        messagebox.showerror(getattr(self,'editor_name','Edit Mode Editor'),str(exc),parent=self.window)

    def request_close(self):
        """User close; project shutdown already has its own save decision."""
        if self.closed:return True
        if self._pending_change:
            messagebox.showinfo('Save changes',
                'Your changes are still being prepared. Please wait before closing the editor.',parent=self.window)
            return False
        text_dirty=hasattr(self,'part_layout') and self.part_layout.dirty
        if self.app.current_iso_path == self.project_iso and (self.memory_session.dirty or text_dirty):
            save = messagebox.askyesnocancel('Save changes',
                f'Keep your {getattr(self,"editor_name","Edit Mode")} changes in memory?\n\n'
                'Yes keeps the changes in the application. No discards this editor’s changes. '
                'Cancel returns to editing. No project file is saved.',parent=self.window)
            if save is None:return False
            if save:
                if not self.flush_to_memory():return False
                from koctool.ui.editor_feedback import confirm_session_save
                confirm_session_save(self.window)
            if not save:
                try:
                    if self.memory_session.dirty:self.memory_session.discard()
                except ValueError as exc:
                    self._failed(exc);return False
                explorer=getattr(self.app,'iso_tool_window',None)
                if explorer and explorer.window.winfo_exists():
                    explorer.refresh_highlighting();explorer._update_replacement_status()
        self.close()
        return True

    def flush_to_memory(self):
        if self._pending_change:
            self.status.set('Wait for the current text or file edit to finish.')
            return False
        if hasattr(self,'part_layout'):return self.part_layout.flush()
        return True

    def project_saved(self):
        """Adopt the project's saved asset paths and its new reset baseline."""
        if not self.assets:return
        from koctool.ui.editor_sync import refresh_project_patches
        refresh_project_patches(self)
        for source in (self.assets,self.assets.text):
            edit=self.app.archive_edits.get(source.iso_key)
            source.install(edit.replacements if edit else {})
        from koctool.model.edit_session import EditMemorySession
        self.snapshot=self._project_token();self.memory_session=EditMemorySession(self.app)
        if hasattr(self,'part_layout'):
            for change in self.part_layout.row_changes.assets.values():
                for path,index in change.after:
                    edit=self.app.archive_edits.get(path)
                    change.after[path,index]=edit.replacements.get(index) if edit else None
            self.part_layout.refresh();self.part_layout.restore_asset_rows();self.part_layout.accept_rows()

    def close(self):
        """Dispose after a close decision or parent/project shutdown."""
        if self.closed:return
        from koctool.viewers.stance_preview import stop_stance
        stop_stance(self)
        self._finish_loading_progress()
        self._finish_import_progress()
        if hasattr(self,'part_layout') and hasattr(self,'audio_preview'):self.audio_preview.close()
        importer=getattr(self,'import_window',None)
        if importer and not importer.closed:importer.close()
        motion=getattr(self,'move_preview',None)
        if motion:motion.close(restore=False)
        self.closed = True;self.cancelled.set();self.jobs.close()
        self.window.withdraw()
        if hasattr(self,'viewer'):self.viewer.dispose()
        self.window.destroy()
        self._release_variables()

    def _destroyed(self,event):
        if event.widget is self.window:
            self._finish_loading_progress()
            self.closed = True
            self.cancelled.set()
            self._release_variables()

    def _release_variables(self):
        if hasattr(self,'part_layout'):self.part_layout.dispose()
        self.photo_refs.clear()
        getattr(self,'_texture_cards',{}).clear()
        for name,value in list(vars(self).items()):
            if isinstance(value,tk.Variable):setattr(self,name,None)
