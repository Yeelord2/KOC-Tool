"""Review and draft the English translations already provided by hover tooltips."""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QHeaderView, QTableWidget,
                             QTableWidgetItem, QTabWidget, QVBoxLayout)
from koctool.qt.widgets import button, label


def location(ref):
    return f'file{ref.file} · {ref.kind} · {ref.index}'


class TranslationReview(QDialog):
    def __init__(self, parent, batch):
        super().__init__(parent)
        self.setWindowTitle('Use English translations')
        self.resize(920, 620)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.addWidget(label(f'Ready: {len(batch.rows):,} · Skipped: {len(batch.skipped):,}', 'h2'))
        layout.addWidget(label('These are the tool’s existing English tooltip translations. Existing edits are kept. '
                               'Entries that do not fit their stored text fields are skipped. '
                               'Add to drafts lets you review them before Apply changes.', wrap=True))
        tabs = QTabWidget()
        for title, headers, rows in (
                ('Translations', ['Original', 'English', 'Location'],
                 [(old, new, location(ref)) for ref, old, new in batch.rows]),
                ('Skipped', ['Original', 'Suggested English', 'Reason', 'Location'],
                 [(old, new, reason, location(ref)) for ref, old, new, reason in batch.skipped])):
            table = QTableWidget(len(rows), len(headers))
            table.setHorizontalHeaderLabels(headers)
            table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
            table.setAlternatingRowColors(True)
            table.setWordWrap(False)
            table.verticalHeader().setVisible(False)
            for i, row in enumerate(rows):
                for j, text in enumerate(row):
                    item = QTableWidgetItem(str(text)); item.setToolTip(str(text))
                    table.setItem(i, j, item)
            table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
            tabs.addTab(table, f'{title} ({len(rows):,})')
        layout.addWidget(tabs, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(button('Cancel', clicked=self.reject))
        self.add_button = button('Add translations to drafts', variant='primary', clicked=self.accept)
        self.add_button.setEnabled(bool(batch.values))
        actions.addWidget(self.add_button)
        layout.addLayout(actions)


def use_english(page):
    if page.model is None or page.busy: return
    from koctool.qt.pages.catalogue_text import commit_views
    from koctool.qt.pages.editor_base import project_token
    if not commit_views(page, page._all_views()): return
    view = page._text_view()
    group = view.group if view is not None else None
    refs = tuple(row.ref for row in group.items() if row.ref is not None) if group is not None else ()
    dialog = QDialog(page.window)
    dialog.setWindowTitle('Use English translations')
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.addWidget(label('Use the English translations shown in the tooltips.', 'h2'))
    layout.addWidget(label('Choose the current list or all supported text lists (menus, options and identified mode text). '
                           'The next window shows the changes and skipped entries. '
                           'Picture captions and raw script syntax are separate.', wrap=True))
    scope = QComboBox()
    if refs: scope.addItem('Current list: ' + group.title, 'current')
    scope.addItem('All supported text lists', 'all')
    layout.addWidget(scope)
    width = QComboBox()
    if page.widths.ascii_installed: width.addItem('Half-width English', 'half')
    width.addItem('Full-width English', 'full')
    layout.addWidget(width)
    actions = QHBoxLayout()
    actions.addStretch(1)
    actions.addWidget(button('Cancel', clicked=dialog.reject))
    actions.addWidget(button('Find translations', variant='primary', clicked=dialog.accept))
    layout.addLayout(actions)
    dialog.setMinimumWidth(500)
    if not dialog.exec(): return
    chosen_scope, chosen_width = scope.currentData(), width.currentData()
    model, session = page.model, page.session
    token = project_token(session)
    old_drafts = dict(page.book.drafts)
    iso_path = session.current_iso_path
    edits, files = dict(session.archive_edits), dict(session.replaced_files)
    def work(context):
        from koctool.model.text_editor_assets import TextEditorAssets
        from koctool.model.game_text_catalogue import GameTextCatalogue
        from koctool.model import translation_batch
        assets = TextEditorAssets.open(iso_path, edits, files, progress=context.progress)
        catalogue = GameTextCatalogue(assets)
        selected = translation_batch.all_refs(catalogue) if chosen_scope == 'all' else refs
        batch = translation_batch.propose(catalogue, selected, chosen_width, drafted=old_drafts,
                                          progress=context.progress, cancelled=context.cancelled)
        return catalogue, batch
    def review(result):
        if page.model is not model or project_token(session) != token or page.book.drafts != old_drafts:
            page.window.toast('The project changed. Find the translations again.', 'warning')
            return
        catalogue, batch = result
        if not TranslationReview(page.window, batch).exec(): return
        if page.model is not model or project_token(session) != token or page.book.drafts != old_drafts:
            page.window.toast('The project changed. Find the translations again.', 'warning')
            return
        # Stable refs are shared by the fresh catalogue and the page. Installing
        # its complete index enables archive-text drafts even if indexing was
        # still in progress when this action began. Preserve every prior draft.
        model.catalogue = catalogue
        model.assets.text_files = catalogue.assets.text_files
        model.indexed = True
        page.book.catalogue = catalogue
        for ref, value in batch.values.items():
            page.book.set(ref, value, restore=True, emit=False)
        page._fill_indexed(model)
        for widget in page.sections.values(): widget.refresh_values()
        page.book.changed.emit()
        page.window.toast(f'Added {len(batch.values):,} English translations to drafts. Review and Apply changes.', 'success')
    page.window.run_busy('Finding English translations', work,
                         lambda result: QTimer.singleShot(0, lambda: review(result)))
