"""Manage Part from Edit Mode Parts (the user, 2026-10-24: "Add a Manage Part button here and remove the details tab"):
the KOC Porter's Manage Part window (porter_variations.VariationsDialog) for the part chosen in Edit Mode. What that
window asks of its page — background jobs, Apply — this host gives it for Edit Mode: its Apply Changes puts the fields
drafted there and the model and texture files chosen into the project at once (edit_mode.apply_managed_part — the
user, 2026-10-25: "Issue with Apply Changes, not saving the changes on that window")."""
from concurrent.futures import CancelledError


class ManageHost:
    """The page Manage Part runs on, for Edit Mode Parts."""
    porting = False
    applying = False

    def __init__(self, edit):
        from koctool.model.part_details import LINK_CATEGORIES
        self.edit = edit
        self.window = edit.window
        self.session = edit.session
        self.chain_categories = tuple(LINK_CATEGORIES)      # (every chained part: Edit Mode's Details showed them all)

    # ------------------------------------------------------------- jobs
    def guard(self, callback):
        """UI callbacks never raise (an exception escaping a Qt slot aborts the application): the KOC Porter's."""
        if callback is None:
            return None
        import inspect
        try:
            parameters = inspect.signature(callback).parameters.values()
            if any(p.kind == p.VAR_POSITIONAL for p in parameters):
                limit = None
            else:
                limit = sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty
                            for p in parameters)
        except (TypeError, ValueError):
            limit = None
        window = self.window

        def wrapper(*args):
            try:
                return callback(*(args if limit is None else args[:limit]))
            except Exception as exc:
                import traceback
                traceback.print_exc()
                window.toast(f'Manage Part: {exc}', 'error')
        return wrapper

    def run(self, work, done=None, failed=None, *, owners=(), progress=None, finished=None):
        """Background work on model caches, serialised per assets snapshot (as the KOC Porter runs it)."""
        from koctool.qt.pages.porter_common import locked
        from koctool.qt.tasks import run_task

        def locked_work(context):
            with locked(*owners):
                context.check()
                return work(context)

        def on_failed(exc):
            if isinstance(exc, CancelledError):
                return
            if failed:
                failed(exc)
            else:
                self.window.toast(str(exc), 'error')
        return run_task(locked_work, done=self.guard(done), failed=self.guard(on_failed),
                        progress=self.guard(progress), finished=self.guard(finished))

    # ------------------------------------------------------------- Apply
    def manage_apply(self, dialog, values, file_changes, name, count):
        self.edit.apply_managed_part(dialog.cat, dialog.index, values, file_changes, name, count)
