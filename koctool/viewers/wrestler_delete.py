"""Stage deletion of an added wrestler through the owning editor's session."""
def delete_wrestler(e,file,identity,*,panel=None):
    from koctool.model.wrestler_deletions import can_delete,prepare
    if e.busy or e._pending_change:return
    if not can_delete(e.assets,file,identity):
        e._failed(ValueError('Default wrestlers and created-wrestler slots cannot be deleted.'));return
    if not (panel.layout.flush() if panel else e.flush_to_memory()):return
    token=e._project_token();e.busy=True;e._pending_change=True
    e._start_import_progress('Deleting and checking added wrestler records...')
    def finish():e.busy=False;e._pending_change=False;e._finish_import_progress()
    def failed(exc):finish();e._failed(exc)
    def ready(proposal):
        finish()
        if e.closed:return
        if token!=e._project_token() or e.project_iso!=e.app.current_iso_path:
            e._failed(ValueError('The project changed during deletion. Retry from the updated roster.'));return
        changes,plan,files=proposal;text=e.assets.text
        from koctool.projects.project_replacements import ArchiveEdit
        e.memory_session.begin(text.iso_key)
        e.app.archive_edits[text.iso_key]=ArchiveEdit(text.document,changes,text.game,None,text.baseline)
        e.app.replaced_files[text.iso_key]=plan;text.install(changes);e.memory_session.changed(text.iso_key)
        e.snapshot=e._project_token()
        if panel:
            l=panel.layout
            for attr in ('original_text','saved_text'):
                values=getattr(l.row_changes,attr)
                setattr(l.row_changes,attr,{ref:value for ref,value in values.items() if ref.file not in files})
            l.catalogue=l.make_catalogue(e.assets);panel.preview_key=None;panel.refresh(max(0,identity-1));l.queue_buttons()
        else:
            from koctool.model.wrestler_records import WrestlerRecords
            e.records=WrestlerRecords(e.assets);e.changes.rebase();e._skill_modes={};e.current_key=None
            rows=[r for r in e.records.visible_rows if r.appearance.file==file and r.appearance.costume==1]
            row=next((r for r in rows if r.appearance.roster>=identity),rows[-1])
            e.select_record(row.key,commit=False)
        e.status.set('Added wrestler deleted. Save Changes keeps the deletion in the project session.')
    e.jobs.submit(lambda:prepare(e.assets,file,identity),ready,failed)
