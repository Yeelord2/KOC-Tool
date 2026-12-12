"""Project health report and explicit, snapshot-checked repair review."""
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QHeaderView, QPlainTextEdit,
                             QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from koctool.model import project_health as health
from koctool.qt.pages.editor_base import project_token
from koctool.qt.widgets import button, label


def snapshot_token(session):
    return (project_token(session), id(session.iso_reader), session.current_project_path, session._change_revision)


class HealthDialog(QDialog):
    def __init__(self, window, report, *, building=False):
        super().__init__(window)
        self.report, self.building, self.action = report, building, None
        self.setWindowTitle('Project Health Check')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)
        layout.addWidget(label('Project health check', 'h2'))
        layout.addWidget(label(f'{report.errors} error(s) · {report.warnings} warning(s)',
                               'error' if report.errors else 'muted'))
        self.split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(['Status', 'Finding'])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.header().setStretchLastSection(True)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for issue in report.issues:
            item = QTreeWidgetItem([issue.severity.title(), issue.title])
            item.setData(0, Qt.ItemDataRole.UserRole, issue)
            item.setToolTip(1, issue.title)
            self.tree.addTopLevelItem(item)
        if not report.issues:
            self.tree.addTopLevelItem(QTreeWidgetItem(['Passed', 'No problems found in the checks performed.']))
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.split.addWidget(self.tree)
        self.split.addWidget(self.detail)
        self.split.setChildrenCollapsible(False)
        self.split.setSizes([270, 130])
        layout.addWidget(self.split, 1)
        actions = QHBoxLayout()
        self.editor = button('Open affected editor', clicked=lambda: self.choose('editor'))
        self.repair = button('Review repair…', clicked=lambda: self.choose('repair'))
        actions.addWidget(self.editor)
        actions.addWidget(self.repair)
        actions.addStretch(1)
        layout.addLayout(actions)
        coverage = '\n'.join('• ' + check for check in report.checks)
        self.coverage = label(f'{len(report.checks)} checks performed. Hover here for the full list.', 'faint', wrap=True)
        self.coverage.setToolTip(coverage)
        layout.addWidget(self.coverage)
        layout.addWidget(label('Game testing is still needed for move matching, animations and text fitting.',
                               'faint', wrap=True))
        self.acknowledge = QCheckBox('I have reviewed the warnings and want to build this project.')
        self.acknowledge.setVisible(building and bool(report.warnings))
        self.acknowledge.toggled.connect(self.sync)
        layout.addWidget(self.acknowledge)
        self.blocked = label('Resolve the errors and run the check again before building.', 'error', wrap=True)
        self.blocked.setVisible(building and bool(report.errors))
        layout.addWidget(self.blocked)
        footer = QHBoxLayout()
        footer.addWidget(button('Check again', clicked=lambda: self.choose('rescan')))
        footer.addStretch(1)
        footer.addWidget(button('Cancel build' if building else 'Close', clicked=self.reject))
        self.build = button('Build ISO', 'hammer', variant='primary', clicked=lambda: self.choose('build'))
        self.build.setVisible(building)
        footer.addWidget(self.build)
        layout.addLayout(footer)
        self.tree.currentItemChanged.connect(self.sync)
        self.tree.setCurrentItem(self.tree.topLevelItem(0))
        self.sync()
        available = window.screen().availableGeometry()
        self.resize(min(920, available.width() - 60), min(700, available.height() - 60))
        self.setMinimumSize(min(640, self.width()), min(480, self.height()))

    def selected(self):
        item = self.tree.currentItem()
        return item.data(0, Qt.ItemDataRole.UserRole) if item is not None else None

    def sync(self, *_):
        issue = self.selected()
        self.detail.setPlainText(issue.detail if issue else 'Checks completed successfully:\n\n' +
                                 '\n'.join('• ' + check for check in self.report.checks))
        self.editor.setEnabled(issue is not None and bool(issue.page))
        self.repair.setEnabled(issue is not None and bool(issue.repair))
        self.build.setEnabled(not self.report.errors and
                              (not self.report.warnings or self.acknowledge.isChecked()))

    def choose(self, action):
        if action == 'build' and not self.build.isEnabled():
            return
        issue = self.selected()
        if action in ('editor', 'repair') and issue is None:
            return
        self.action = action, issue
        self.accept()


def _current(window, token):
    session = window.session
    if not session.is_open or token != snapshot_token(session):
        window.toast('The project changed. Run Project Health Check again to inspect the current version.', 'warning')
        return False
    return True


def show_report(window, report, token, *, building=False):
    if not _current(window, token):
        return
    dialog = HealthDialog(window, report, building=building)
    dialog.exec()
    if dialog.action is None or not _current(window, token):
        return
    action, issue = dialog.action
    if action == 'build':
        window._build_checked()
    elif action == 'editor':
        window.show_page(issue.page, **dict(issue.target))
    elif action == 'repair':
        review_repair(window, issue, token, building=building)
    elif action == 'rescan':
        check_project(window, building=building)


def check_project(window, *, building=False):
    session = window.session
    if not session.is_open or window._busy is not None:
        return
    token = snapshot_token(session)
    iso, edits, files = session.current_iso_path, dict(session.archive_edits), dict(session.replaced_files)
    def done(report):
        # run_busy clears its busy state after its done callback has returned.
        QTimer.singleShot(0, lambda: show_report(window, report, token, building=building))
    window.run_busy('Checking Project Health',
                    lambda context: health.scan(iso, edits, files, context=context, roster_checks=not building),
                    done, message='Checking references and promotion layout…', cancellable=True)


def review_repair(window, issue, token, *, building=False):
    if not _current(window, token):
        return
    session = window.session
    iso, edits, files = session.current_iso_path, dict(session.archive_edits), dict(session.replaced_files)
    def show(plan):
        if not _current(window, token):
            return
        new_edits, new_files, summary = plan
        dialog = QDialog(window)
        dialog.setWindowTitle('Review Project Repair')
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(issue.title, 'h2', wrap=True))
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        preview.setPlainText(summary)
        layout.addWidget(preview, 1)
        layout.addWidget(label('Apply repair stages these changes in your project. Save the project to keep them.',
                               'muted', wrap=True))
        footer = QHBoxLayout()
        footer.addStretch(1)
        footer.addWidget(button('Cancel', clicked=dialog.reject))
        footer.addWidget(button('Apply repair', variant='primary', clicked=dialog.accept))
        layout.addLayout(footer)
        available = window.screen().availableGeometry()
        dialog.resize(min(800, available.width()-60), min(580, available.height()-60))
        if dialog.exec() != QDialog.DialogCode.Accepted or not _current(window, token):
            return
        session.archive_edits.update(new_edits)
        session.replaced_files.update(new_files)
        session._mark_unsaved()
        session.notify_assets_changed(None)
        window.toast('Repair staged. Checking the repaired project…', 'success')
        check_project(window, building=building)
    def done(plan):
        QTimer.singleShot(0, lambda: show(plan))
    window.run_busy('Preparing Repair Review', lambda context: health.prepare_repair(iso, edits, files, issue.repair),
                    done, message='Preparing the exact changes for your review…')
