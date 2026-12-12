"""Stage existing caption pictures fitted to the bars known by the Screens editor."""
def fit_caption_boxes(page):
    from koctool.qt.pages.editor_base import project_token
    session,window=page.session,page.window
    if page.model is None or page.busy:return
    if page.has_pending():
        window.toast('Apply or revert pending text edits before fitting caption boxes.', 'warning')
        return
    token=project_token(session)
    iso_path=session.current_iso_path
    edits,files=dict(session.archive_edits),dict(session.replaced_files)
    def work(context):
        from koctool.iso.inventory_reader import IsoImage
        from koctool.model.edit_text import EditText
        from koctool.model import caption_bounds,game_screens
        with IsoImage(iso_path) as iso:
            text=EditText.open(iso,edits,files)
            pictures,report=caption_bounds.project_pictures(text,iso.serial,context.progress)
            if not pictures:return {},{},report
            context.progress('Fitting text to its screen boxes…',None)
            new_edits,new_files=game_screens.stage(text,iso.serial,pictures,{}, {},{},'Fit caption boxes')
            after=EditText.open(iso,{**edits,**new_edits},{**files,**new_files})
            caption_bounds.preserve_readings(text,after,iso.serial,report)
            return new_edits,new_files,report
    def done(result):
        if project_token(session)!=token:
            window.error('Fit caption boxes','The project changed. Run Fit captions to boxes again.')
            return
        new_edits,new_files,report=result
        if not report:
            window.toast('The modified captions with known backing boxes already fit.', 'success')
            return
        for key in set(new_edits)|set(new_files):page.memory.begin(key)
        session.archive_edits.update(new_edits)
        session.replaced_files.update(new_files)
        for key in set(new_edits)|set(new_files):page.memory.changed(key)
        page.memory.accept()
        session.notify_assets_changed(page)
        page.reload(force=True)
        window.toast(f'Fitted {len(report)} captions to their boxes. Save and rebuild the ISO.', 'success')
    window.run_busy('Fit captions to boxes',work,done)
