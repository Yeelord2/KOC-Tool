"""Adopt saved changes in other idle editor windows without discarding drafts."""
def notify_editors(source):
    app=getattr(source,'app',None)
    if app is None:return
    for name in ('wrestler_window','stable_window','edit_mode_window','text_window','model_import_window','survival_window','referee_window','title_match_window','match_rules_window','restore_window','unlock_window'):
        editor=getattr(app,name,None)
        if editor is None or editor is source or editor.closed or editor.busy:continue
        pending=bool(getattr(editor,'profile_dirty',False))
        layout=getattr(editor,'part_layout',None)
        if layout:pending|=layout.dirty
        records=getattr(editor,'records',None)
        pending|=bool(getattr(records,'dirty',False)) or bool(getattr(editor,'pending_name',False))
        pending|=bool(getattr(editor,'pending',False))
        pending|=editor.memory_session.dirty
        if pending and type(source).__name__=='UnlockWindow' and adopt_unlock_executable(editor,source):continue
        if pending:
            editor.status.set('Another editor saved changes. Keep or discard your pending edits before reloading.')
            continue
        editor.project_saved()


def refresh_project_patches(editor):
    """Adopt executable patches and retain feedback identities across category moves."""
    from pathlib import Path
    from koctool.projects.file_replacement import FileReplacement
    assets = editor.assets
    value = editor.app.replaced_files.get(assets.executable_key)
    assets.executable = (value.data if isinstance(value, FileReplacement) else
                         Path(value).read_bytes() if value else assets.original_executable)

    layout = getattr(editor, 'part_layout', None)
    if assets.profile != 'SLPM_656.02' or layout is None:return
    from koctool.model.head_order import category_identities, category_ref_map, remap_feedback
    old_ids = category_identities(assets)
    edit = editor.app.archive_edits.get(assets.text.iso_key)
    value = edit.replacements.get(1448) if edit else None
    new_ids = tuple(getattr(value, 'face_category_order', ())) or tuple(range(8))
    if old_ids != new_ids:
        order = [old_ids.index(identity) for identity in new_ids]
        remap_feedback(layout.row_changes, {'face_categories':category_ref_map(assets, order)}, {})


def adopt_unlock_executable(editor,source=None):
    """Rebase drafts on saved unlock patches and compatibility repairs."""
    assets=getattr(editor,'assets',None)
    old=getattr(editor,'snapshot',None)
    if assets is None or old is None or not hasattr(editor,'_project_token'):return False
    key=assets.executable_key;new=editor._project_token()
    if key in editor.memory_session.after:return False
    if old[0]!=new[0]:return False
    textkey=assets.text.iso_key
    others=lambda token:tuple((k,v) for k,v in token[2] if k not in (key,textkey))
    if others(old)!=others(new):return False
    archives_changed=old[1]!=new[1]
    if archives_changed:
        if source is None or not getattr(source,'saved_part_masks',None) or textkey in editor.memory_session.after:return False
        others_archives=lambda token:tuple((k,v) for k,v in token[1] if k!=textkey)
        if others_archives(old)!=others_archives(new):return False
        edit=editor.app.archive_edits.get(textkey)
        if edit is None or edit.base.data!=assets.text.document.data:return False
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        before=assets.text.data;after=edit.replacements.get(assets.text.number-1)
        if after is None:return False
        from koctool.viewers.ArchivePreview import preview_payload
        payload=after.asset_data if after.asset_data is not None else preview_payload(after.data,len(after.data),after.uncomp_size,bool(after.comp_flag))
        if len(before)!=len(payload):return False
        other_entries=lambda changes:{i:r for i,r in changes.items() if i!=assets.text.number-1}
        if other_entries(edit.replacements)!=other_entries(assets.text.replacements):return False
        allowed=set()
        offsets={'part_mask':8,'part_availability':26} if assets.profile=='SLPM_656.02' else {'part_mask':52,'part_availability':50}
        for ref in source.saved_part_masks:
            if ref.kind not in offsets:return False
            p=assets.category(ref.extra)[ref.index]['offset']+offsets[ref.kind]
            allowed.update((p,p+1))
        if any(a!=b and i not in allowed for i,(a,b) in enumerate(zip(before,payload))):return False
        assets.text.install(edit.replacements)
        layout=getattr(editor,'part_layout',None)
        if layout:
            layout.catalogue=EditTextCatalogue(assets)
            for ref in source.saved_part_masks:
                if layout.drafts.get(ref)==layout.catalogue.read(ref):layout.drafts.pop(ref,None)
    refresh_project_patches(editor);editor.snapshot=new
    from koctool.viewers.availability_status import refresh_editor
    refresh_editor(editor)
    editor.status.set('Unlock availability updated. Your pending edits have been kept.')
    return True
