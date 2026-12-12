"""Standard editor page: background load, local drafts, Apply / Revert, rebasing.

Subclasses implement:
    load(context)          worker thread → returns a model object (records). Use
                           ``context.iso``, ``context.edits`` and ``context.files``
                           (a snapshot of the session taken on the UI thread) and
                           ``context.progress(message, percent)``.
    populate(model)        UI thread → fill widgets from the model
    pending()              → dict of draft changes (empty when clean)
    stage(model, drafts)   → (archive_edits, replaced_files) produced by applying drafts to ``model``
and optionally ``after_apply(model)`` / ``discard()``.

Apply always re-opens the model from the *current* session state in the worker
and re-applies the drafts there (a rebase), so another page applying first never
makes these drafts unsaveable. A draft that no longer applies raises ValueError,
which is shown to the user with the drafts kept.
"""
from concurrent.futures import CancelledError


from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from koctool.model.edit_session import EditMemorySession
from koctool.qt.pages import Page
from koctool.qt.tasks import run_task
from koctool.qt.widgets import EmptyState, button, edited_badge, hide_when_disabled, label, set_edited


def project_token(session):
    return (session.current_iso_path,
            tuple(sorted((key, id(value)) for key, value in session.archive_edits.items())),
            tuple(sorted((key, id(value)) for key, value in session.replaced_files.items())))


class EditorPage(Page):
    unsupported_text = 'This editor is not available for the open game.'
    games = None   # serials supported (None = all)

    def __init__(self, window):
        super().__init__(window)
        self.model = None
        self.snapshot = None
        self.busy = False
        self.memory = EditMemorySession(self.session)
        self._task = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 16)
        outer.setSpacing(10)
        self.toolbar = QHBoxLayout()
        self.toolbar.setSpacing(8)
        self.toolbar_left = QHBoxLayout()
        self.toolbar_left.setSpacing(8)
        self.toolbar.addLayout(self.toolbar_left)
        self.toolbar.addStretch(1)
        self.note = label('', 'faint')
        self.toolbar.addWidget(self.note)
        # Every editor: the Edited badge just left of Apply Changes — yellow while what the page shows has edits not
        # applied yet, green once they are applied (edited_state): the page's only one, its item's on the pages
        # showing one at a time (a wrestler, a part …)
        self.edited_badge = edited_badge()
        self.revert_button = button('Revert', 'undo', variant='ghost', clicked=self.revert,
                                    tooltip='Discard edits that have not been applied')
        self.apply_button = button('Apply changes', 'check', variant='primary', clicked=self.apply,
                                   tooltip='Stage these edits in the project (saved with Save project)')
        self.toolbar.addWidget(self.revert_button)
        self.toolbar.addWidget(self.edited_badge)
        self.toolbar.addWidget(self.apply_button)
        self._applied_here = False      # (this page applied edits in this project: edited_state's fallback)
        outer.addLayout(self.toolbar)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.body = QWidget()
        self.loading = EmptyState('refresh', 'Loading…', '')
        self.unsupported = EmptyState('info', 'Not Available', self.unsupported_text)
        self.failed_state = EmptyState('alert', 'Could Not Load', '',
                                       actions=[button('Try again', 'refresh', clicked=lambda: self.reload(force=True))])
        for widget in (self.body, self.loading, self.unsupported, self.failed_state):
            self.stack.addWidget(widget)
        self.build(self.body)
        # Revert and a page's Undo show only while there is something to revert.
        for name in ('revert_button', 'undo_button'):
            if isinstance(getattr(self, name, None), QWidget):
                hide_when_disabled(getattr(self, name))
        self.refresh_buttons()

    # ------------------------------------------------------------ subclass API
    def build(self, body):
        raise NotImplementedError

    def load(self, context):
        raise NotImplementedError

    def populate(self, model):
        raise NotImplementedError

    def pending(self):
        return {}

    def stage(self, model, drafts):
        raise NotImplementedError

    def discard(self):
        """Forget local drafts (the widgets are repopulated afterwards)."""

    def after_apply(self, model):
        pass

    # --------------------------------------------------------------- lifecycle
    def supported(self):
        return self.games is None or self.session.serial in self.games

    def on_show(self, **kwargs):
        if not self.session.is_open:
            return
        if self.stale or self.model is None:
            self.reload()
        self.refresh_buttons()

    def on_project_opened(self):
        self.model = None
        self.stale = True
        self._applied_here = False
        self.memory = EditMemorySession(self.session)

    def on_project_closed(self):
        self.cancel_task()
        self.model = None
        self.stale = True
        self._applied_here = False
        self.discard()

    def on_assets_changed(self, source):
        if source is self:
            return
        if self.has_pending():
            self.note.setText('Another editor applied changes; yours will be merged when you apply.')
            return
        self.stale = True
        if self.isVisible():
            self.reload()

    def shutdown(self):
        self.cancel_task()

    def cancel_task(self):
        if self._task is not None and not self._task.finished:
            self._task.cancel()
        self._task = None
        if hasattr(self, 'body'):            # a cancelled refresh never reaches its own clean-up
            self.body.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)

    # ----------------------------------------------------------------- loading
    def reload(self, force=False):
        if not self.session.is_open:
            return
        if not self.supported():
            self.stack.setCurrentWidget(self.unsupported)
            self.stale = False
            return
        if self.busy and not force:
            return
        self.cancel_task()
        self.busy = True
        self.loading.set_text('Loading…', self.title)
        if self.model is None:
            self.stack.setCurrentWidget(self.loading)
        else:
            # A refresh of an editor that stays on screen: clicks wait for the fresh data (no greying out).
            self.body.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        token = project_token(self.session)
        self.window.show_task(f'Loading {self.title}…')

        def done(model):
            if token != project_token(self.session):
                self.busy = False
                self.reload(force=True)
                return
            self.model, self.snapshot, self.stale = model, token, False
            self.discard()
            # One repaint for the whole update, not one per list.
            self.body.setUpdatesEnabled(False)
            try:
                self.populate(model)
            except Exception as exc:
                self._show_failure(exc)
                return
            finally:
                self.body.setUpdatesEnabled(True)
            self.stack.setCurrentWidget(self.body)
            self.note.setText('')
            self.refresh_buttons()

        def finished():
            if self._task is not handle:
                return  # superseded by a newer load, which owns ``busy``
            self.busy = False
            self.body.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
            self.window.show_task(None)
            self.refresh_buttons()

        snapshot = self.snapshot_session()
        handle = self._task = run_task(lambda context: self.load(snapshot.bind(context)), done=done,
                                       failed=self._show_failure, finished=finished,
                                       progress=lambda message, percent: self.loading.set_text('Loading…', message))

    def _show_failure(self, exc):
        if isinstance(exc, CancelledError):
            return
        self.failed_state.set_text('Could Not Load', str(exc))
        self.stack.setCurrentWidget(self.failed_state)
        self.status(f'{self.title}: {exc}')

    # ---------------------------------------------------------------- applying
    def has_pending(self):
        try:
            return bool(self.model is not None and self.pending())
        except Exception:
            return False

    def refresh_buttons(self):
        dirty = self.has_pending()
        self.apply_button.setEnabled(dirty and not self.busy)
        self.revert_button.setEnabled(dirty and not self.busy)     # hidden while disabled (hide_when_disabled)
        self.refresh_badge()

    # The Edited badge: what it stands for and its state.
    EDITED_ITEM = 'This page'

    def edited_state(self):
        """'changed' while the page has edits not applied, 'applied' once what it shows is changed in the project
        (changed_in_project), else ''. Pages showing one item at a time give that item's state."""
        if self.has_pending():
            return 'changed'
        return 'applied' if self.changed_in_project() else ''

    def changed_in_project(self):
        """The page's data differs from the disc in this project (pages that can tell override it); by default:
        this page applied edits since the project was opened."""
        return self._applied_here

    def refresh_badge(self):
        try:
            state = self.edited_state() if self.model is not None else ''
        except Exception:               # (never let the badge stop a page: no badge then)
            state = ''
        set_edited(self.edited_badge, state, self.EDITED_ITEM)

    def changed(self):
        """Call from widgets whenever a draft changes."""
        self.refresh_buttons()

    def commit_editors(self):
        """Turn text still being typed into drafts. Return False to stop an apply."""
        return True

    def apply_pending(self):
        """Synchronous apply (runs the rebase on the UI thread); prefer ``apply_async``."""
        if not self.commit_editors():
            return False
        if not self.has_pending():
            return True
        if self.busy:
            self.window.toast(f'Wait for {self.title} to finish loading.', 'warning')
            return False
        try:
            current = self.load(self.snapshot_session().bind(_InlineContext()))
            edits, files = self.stage(current, self.pending())
        except (ValueError, OSError, AssertionError) as exc:
            self.window.error(self.title, f'Your edits could not be applied:\n{exc}')
            return False
        self._commit(edits, files)
        return True

    def apply(self):
        self.apply_async(lambda ok: ok and self.window.toast(f'{self.title}: changes applied to the project.', 'success'))

    def apply_async(self, callback):
        """Rebase and stage the drafts off the UI thread; ``callback(ok)`` runs on the UI thread."""
        if not self.commit_editors():
            callback(False)
            return
        if not self.has_pending():
            callback(True)
            return
        if self.busy:
            self.window.toast(f'Wait for {self.title} to finish loading.', 'warning')
            callback(False)
            return
        drafts = self.pending()
        self.busy = True
        self.refresh_buttons()
        self.window.show_task(f'Applying {self.title}…')
        snapshot = self.snapshot_session()
        outcome = []

        def work(context):
            current = self.load(snapshot.bind(context))
            return self.stage(current, drafts)

        def done(result):
            edits, files = result
            self._commit(edits, files)
            outcome.append(True)

        def failed(exc):
            if not isinstance(exc, CancelledError):
                self.window.error(self.title, f'Your edits could not be applied:\n{exc}')

        def finished():
            if self._task is handle:         # else the refresh started by the commit owns ``busy`` and the task bar
                self.busy = False
                self.window.show_task(None)
            self.refresh_buttons()
            callback(bool(outcome))
        handle = self._task = run_task(work, done=done, failed=failed, finished=finished)

    def _commit(self, edits, files):
        s = self.session
        keys = set(edits) | set(files)
        for key in keys:
            self.memory.begin(key)
        s.archive_edits.update(edits)
        s.replaced_files.update(files)
        for key in keys:
            self.memory.changed(key)
        self.memory.accept()
        self._applied_here = self._applied_here or bool(keys)
        self.discard()
        # The editor stays on screen while the applied project is read back: its widgets already show the
        # applied values, and ``populate`` then updates them in place. (Dropping the model here swapped the
        # whole editor for the Loading… placeholder and rebuilt it: the page blinked on every Apply / Save.)
        self.stale = True
        s.notify_assets_changed(self)
        self.reload(force=True)

    def snapshot_session(self):
        s = self.session
        return _Snapshot(s.current_iso_path, dict(s.archive_edits), dict(s.replaced_files))

    def revert(self):
        if not self.has_pending():
            return
        self.discard()
        if self.model is not None:
            self.populate(self.model)
        self.refresh_buttons()

    def discard_pending(self):
        self.discard()


class _Snapshot:
    def __init__(self, iso, edits, files):
        self.iso, self.edits, self.files = iso, edits, files

    def bind(self, context):
        context.iso, context.edits, context.files = self.iso, self.edits, self.files
        return context


class _InlineContext:
    """TaskContext stand-in for synchronous calls on the UI thread."""

    class _Never:
        def is_set(self):
            return False

    cancelled = _Never()

    def progress(self, message, percent=None):
        pass

    def check(self):
        pass
