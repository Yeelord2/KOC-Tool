"""Owned loading dialogs and stale-result protection for standalone viewers."""
from koctool.ui.jobs import BackgroundJobs
from koctool.ui.loading import ArchiveLoadingProgress


def load_viewer(viewer,name,work,success,failure,*,jobs=None):
    previous=getattr(viewer,'_viewer_loading_progress',None)
    if previous is not None:previous.close()
    generation=getattr(viewer,'_viewer_load_generation',0)+1
    viewer._viewer_load_generation=generation
    loading=viewer._viewer_loading_progress=ArchiveLoadingProgress(viewer.root,name,title='Loading File')
    if jobs is None:
        jobs=getattr(viewer,'_viewer_loading_jobs',None)
        if jobs is None:viewer._viewer_loading_jobs=jobs=BackgroundJobs(viewer.root)
    def finish():
        loading.close()
        if viewer._viewer_loading_progress is loading:viewer._viewer_loading_progress=None
    def failed(exc):
        if generation!=viewer._viewer_load_generation:return
        finish();failure(exc)
    def ready(result):
        if generation!=viewer._viewer_load_generation:return
        try:success(result)
        except Exception as exc:failed(exc)
        finally:finish()
    jobs.submit(work,ready,failed)
    return loading
