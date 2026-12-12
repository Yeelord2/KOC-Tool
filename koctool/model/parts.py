"""Shared model layer tree for the archive preview and standalone viewer."""
from tkinter import ttk


def build_parts_panel(viewer, parent):
    panel = ttk.LabelFrame(parent, text='Parts', padding=4)
    buttons = ttk.Frame(panel)
    buttons.pack(fill='x', pady=(0, 4))
    ttk.Button(buttons, text='Show all', width=8,
               command=viewer.reset_model_visibility).pack(side='left')
    ttk.Button(buttons, text='Hide all', width=8,
               command=lambda: set_all(viewer, False)).pack(side='left', padx=(4, 0))
    tree = viewer.model_tree = ttk.Treeview(panel, columns=('show',), show='tree headings', selectmode='browse')
    tree.heading('#0', text='Part / surface', anchor='w')
    tree.heading('show', text='Show')
    tree.column('#0', width=180, minwidth=100, stretch=True)
    tree.column('show', width=42, stretch=False, anchor='center')
    from koctool.ui.tree_checks import TreeChecks
    viewer.tree_checks = TreeChecks(tree,'show',viewer._toggle_item)
    scroll = ttk.Scrollbar(panel, command=tree.yview)
    def scrolled(first,last):
        scroll.set(first,last)
        viewer.tree_checks.schedule()
    tree.configure(yscrollcommand=scrolled)
    scroll.pack(side='right', fill='y')
    tree.pack(fill='both', expand=True)
    tree.bind('<Button-1>', viewer._on_tree_click)
    tree.bind('<space>', viewer._on_tree_space)
    tree.bind('<<TreeviewSelect>>', viewer._on_tree_select)
    viewer.parts_panel = panel
    return panel


def set_all(viewer, visible):
    if not getattr(viewer, 'blocks', None):
        return
    for role in set(viewer.block_roles.values()):
        viewer.layer_visibility.set_role(role, visible)
    viewer.layer_visibility.set_blocks(viewer.visibility_model,
        [(b['index'], viewer.block_roles.get(b['index'])) for b in viewer.blocks], visible)
    viewer.visibility = dict.fromkeys(viewer.item_meta, visible)
    viewer._sync_visibility_to_tree()
    viewer.queue_redraw()


def populate_parts(viewer):
    from koctool.model.part_names import model_part_names, fallback_part_name
    from koctool.model.layer_visibility import session_visibility
    viewer.layer_visibility = session_visibility(viewer.root)
    viewer.visibility_model = viewer.layer_visibility.model_key(viewer.model_data)
    viewer.block_roles, details, panel_title = getattr(viewer,'prepared_part_names',None) or model_part_names(
        viewer.materials, viewer.blocks, viewer.chunks, viewer.geometry_cache, viewer.current_archive_file)
    tree = viewer.model_tree
    tree.delete(*tree.get_children())
    viewer.tree_checks.states.clear()
    viewer.item_meta, viewer.visibility = {}, {}
    viewer.block_iids, viewer.block_chunk_index, viewer.block_local_index = {}, {}, {}
    groups = {}
    for block in viewer.blocks:
        key = block.get('render_key') or b''
        role = viewer.block_roles.get(block['index'])
        groups.setdefault((role, None if role else key), []).append(block)
    from koctool.model.body_textures import BODY_COMPONENTS
    def group_order(pair):
        role = pair[0][0]
        component = pair[1][0].get('component')
        layer = {'Head':0,'Body':1,'Outfit':2}.get(component,3) if getattr(viewer,'composite',False) else 0
        return layer, BODY_COMPONENTS.index(role) if role in BODY_COMPONENTS else len(BODY_COMPONENTS)
    ordered = sorted(groups.items(),key=group_order)
    for number, ((role, key), blocks) in enumerate(ordered, 1):
        keys = {block.get('render_key') or b'' for block in blocks}
        key = next(iter(keys)) if len(keys) == 1 else None
        part = f'part_{number}'
        label = role or fallback_part_name(viewer.current_archive_file,number,len(groups))
        tree.insert('', 'end', iid=part, text=f'{label} ({len(blocks)})')
        viewer.item_meta[part] = dict(type='part', key=key, count=len(blocks), role=role)
        viewer.visibility[part] = True
        for local, block in enumerate(blocks):
            chunk = next((ch for ch in viewer.chunks if ch['offset'] <= block['sig_offset'] < ch['end']), None)
            chunk_index = chunk['index'] if chunk else None
            parent = part
            detail = details.get(block['index'])
            if detail or (chunk is not None and len(viewer.chunks) > 1):
                parent = f'{part}_{detail}' if detail else f'{part}_chunk_{chunk_index}'
                if not tree.exists(parent):
                    name = detail or f'{label} section {sum(tree.parent(i)==part for i in tree.get_children(part))+1}'
                    tree.insert(part, 'end', iid=parent, text=name)
                    viewer.item_meta[parent] = dict(type='section', index=chunk_index, name=name)
                    viewer.visibility[parent] = True
            iid = f"block_{block['index']}"
            tree.insert(parent, 'end', iid=iid, text=f"Surface {len(tree.get_children(parent)) + 1}")
            viewer.item_meta[iid] = dict(type='block', index=block['index'], chunk_index=chunk_index, local_index=local)
            viewer.visibility[iid] = viewer.layer_visibility.visible(viewer.visibility_model, block['index'], role)
            viewer.block_iids[block['index']] = iid
            viewer.block_chunk_index[block['index']] = chunk_index
            viewer.block_local_index[block['index']] = local
    for item in reversed(viewer.item_meta):
        children = tree.get_children(item)
        if children:
            viewer.visibility[item] = any(viewer.visibility[c] for c in children)
    viewer._sync_visibility_to_tree()
    viewer.parts_panel.configure(text=panel_title)
    # Use the same names in the manual picture target selector. Raw TEX0
    # addresses belong in research reports rather than the browsing controls.
    targets = {'All parts':None}
    for (role,key),blocks in groups.items():
        by_key = {}
        for b in blocks:
            by_key.setdefault(b.get('render_key') or b'',set()).add(details.get(b['index']) or role or
                fallback_part_name(viewer.current_archive_file,1,1))
        for key,names in by_key.items():
            label = ' / '.join(sorted(names))
            unique = label
            suffix = 2
            while unique in targets and targets[unique]!=key:
                unique=f'{label} ({suffix})';suffix+=1
            targets[unique]=key
    viewer._texture_keys=targets
    if hasattr(viewer, 'texture_targets'):
        viewer.texture_targets.configure(values=list(targets))
    viewer.texture_target.set('All parts')
    viewer._texture_target_changed()


def toggle_part(viewer, item):
    visible = viewer.tree_checks.states.get(item,1) != 1
    role = viewer.item_meta[item].get('role')
    if role:
        viewer.layer_visibility.set_role(role, visible)
    changed_blocks = []
    def descend(node):
        viewer.visibility[node] = visible
        meta = viewer.item_meta[node]
        if meta['type'] == 'block':
            changed_blocks.append((meta['index'], viewer.block_roles.get(meta['index'])))
        for child in viewer.model_tree.get_children(node):
            descend(child)
        viewer._refresh_item_text(node)
    descend(item)
    if not role:
        viewer.layer_visibility.set_blocks(viewer.visibility_model, changed_blocks, visible)
    parent = viewer.model_tree.parent(item)
    while parent:
        viewer.visibility[parent] = any(viewer.visibility[c] for c in viewer.model_tree.get_children(parent))
        viewer._refresh_item_text(parent)
        parent = viewer.model_tree.parent(parent)
    viewer.queue_redraw()
