"""Project creation and settings dialogs."""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QSizePolicy, QVBoxLayout,
                             QWidget)

from koctool.projects import app_settings
from koctool.projects.output_iso import default_output_iso, resolve_output_iso
from koctool.qt import theme
from koctool.qt.session import GAME_SUBTITLES, GAME_TITLES
from koctool.qt.theme import GAME_ORDER, game_colour  # noqa: F401  (re-exported for pages)
from koctool.qt.widgets import Card, IconBadge, button, label, set_role


class PathField(QWidget):
    def __init__(self, placeholder, browse, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(placeholder)
        layout.addWidget(self.edit, 1)
        layout.addWidget(button('Browse…', 'folder-open', clicked=browse))

    def text(self):
        return self.edit.text().strip()

    def setText(self, value):
        self.edit.setText(value)


class GameBanner(Card):
    """The game this project is for (chosen on Home, or detected from the source disc). Not a button."""

    def __init__(self, parent=None):
        super().__init__(parent, padding=14, spacing=4)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.icon = IconBadge('disc', theme.tokens().text_faint, 42)
        row.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        heading = QHBoxLayout()
        heading.setSpacing(10)
        self.title = label('', 'h2')
        heading.addWidget(self.title)
        self.serial_badge = label('', 'badge')
        heading.addWidget(self.serial_badge, 0, Qt.AlignmentFlag.AlignVCenter)
        heading.addStretch(1)
        text.addLayout(heading)
        self.subtitle = label('', 'muted')
        text.addWidget(self.subtitle)
        row.addLayout(text, 1)
        self.body.addLayout(row)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.serial = None
        self.show_game(None)
        theme.follow(self, lambda: self.show_game(self.serial))

    def show_game(self, serial):
        self.serial = serial
        t = theme.tokens()
        if serial in GAME_TITLES:
            self.title.setText(GAME_TITLES[serial])
            self.serial_badge.setText(serial)
            self.serial_badge.setVisible(True)
            from koctool.qt.theme import game_role
            self.serial_badge.setProperty('role', game_role(serial))
            theme.repolish(self.serial_badge)
            self.subtitle.setText(GAME_SUBTITLES.get(serial) or 'The game is identified from the source disc.')
            self.icon.set_icon('disc', game_colour(serial))
            colour = game_colour(serial)
        else:
            self.title.setText('Choose the source disc')
            self.serial_badge.setVisible(False)
            self.subtitle.setText('The game is identified automatically from the disc you select below.')
            self.icon.set_icon('disc', t.text_faint)
            colour = t.border
        self.setStyleSheet(f'QFrame[card] {{ border: 1px solid {colour}; }}')


class NewProjectDialog(QDialog):
    def __init__(self, window, serial=None):
        super().__init__(window)
        self.setWindowTitle('New Project')
        self.setModal(True)
        self.result_values = None
        self.defaults = app_settings.load_default_isos()
        self._suggested_output = ''
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        layout.addWidget(label('New Project', 'title'))
        layout.addWidget(label('The source disc is never modified; changes are built into a separate output ISO.',
                               'muted', wrap=True))
        self.banner = GameBanner()
        layout.addWidget(self.banner)
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.name = QLineEdit()
        self.name.setPlaceholderText('My mod')
        self.iso = PathField('Path to the original game disc (.iso)', self.browse_iso)
        self.iso.edit.textChanged.connect(self.iso_changed)
        self.iso_status = label('', 'muted')
        self.output = PathField('Where the modded ISO will be written', self.browse_output)
        form.addRow('Project name', self.name)
        form.addRow('Source ISO', self.iso)
        form.addRow('', self.iso_status)
        form.addRow('Output ISO', self.output)
        layout.addLayout(form)
        self.error = label('', 'error', wrap=True)
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.create = button('Create project', 'plus', variant='primary', clicked=self.accept_values, intent=False)
        self.create.setDefault(True)
        actions.addWidget(self.create)
        actions.addWidget(button('Cancel', clicked=self.reject))     # (Cancel last, in every dialog: the user)
        layout.addLayout(actions)
        self.serial = None
        # The game comes from the Home card that was clicked, else from the disc (or the only default disc).
        if serial is None:
            with_disc = [s for s in GAME_ORDER if self.defaults.get(s)]
            serial = with_disc[0] if len(with_disc) == 1 else None
        if serial is not None:
            self.choose(serial, from_card=True)
        self.resize(760, self.sizeHint().height())

    def choose(self, serial, from_card=False):
        self.serial = serial
        self.banner.show_game(serial)
        if from_card:
            default = self.defaults.get(serial, '')
            if default and (not self.iso.text() or self._detected() != serial):
                self.iso.setText(default)
            elif not default and self._detected() not in (None, serial):
                self.iso.setText('')
        if not self.name.text().strip() or getattr(self, '_auto_name', '') == self.name.text():
            self._auto_name = f'{GAME_TITLES[serial]} mod'
            self.name.setText(self._auto_name)

    def _detected(self):
        return getattr(self, '_detected_serial', None)

    def iso_changed(self, *_):
        path = self.iso.text()
        self._detected_serial = None
        if not path:
            self.iso_status.setText('')
            return
        try:
            serial, title = app_settings.identify_iso(path)
        except Exception as exc:
            self.iso_status.setText(f'✕ {exc}')
            set_role(self.iso_status, 'error')
            return
        self._detected_serial = serial
        self.iso_status.setText(f'✓ {GAME_TITLES[serial]} ({serial}) detected')
        set_role(self.iso_status, 'success')
        if serial != self.serial:
            self.choose(serial)
        try:
            suggested = default_output_iso(path)
        except (OSError, ValueError):
            return
        if self.output.text() in ('', self._suggested_output):
            self.output.setText(suggested)
        self._suggested_output = suggested

    def browse_iso(self):
        start = self.iso.text() or self.defaults.get(self.serial, '')
        path, _ = QFileDialog.getOpenFileName(self, 'Select the Game Disc', str(Path(start).parent) if start else '',
                                              'ISO images (*.iso);;All files (*.*)')
        if path:
            self.iso.setText(path)

    def browse_output(self):
        current = self.output.text()
        path, _ = QFileDialog.getSaveFileName(self, 'Output ISO', current or 'output.iso', 'ISO images (*.iso)',
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.output.setText(path)

    def accept_values(self):
        name = self.name.text().strip()
        if not name:
            self.error.setText('Enter a project name.')
            return
        if not self._detected():
            self.error.setText('Select a supported King of Colosseum disc.')
            return
        try:
            output = resolve_output_iso(self.output.text(), self.iso.text(), None)
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc))
            return
        if Path(output).resolve() == Path(self.iso.text()).resolve():
            self.error.setText('Choose an output ISO that differs from the source disc.')
            return
        self.result_values = {'name': name, 'iso': self.iso.text(), 'output': output}
        self.accept()


class ProjectSettingsDialog(QDialog):
    """Name, output disc and text width for the open project."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        s = window.session
        self.setWindowTitle('Project Settings')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(14)
        layout.addWidget(label('Project Settings', 'title'))
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.name = QLineEdit(s.display_name)
        source = QLineEdit(s.current_iso_path or '')
        source.setReadOnly(True)
        self.output = PathField('Output ISO', self.browse_output)
        self.output.setText(s.output_iso_path or default_output_iso(s.current_iso_path))
        form.addRow('Project name', self.name)
        form.addRow('Source ISO', source)
        form.addRow('Output ISO', self.output)
        if s.current_project_path:
            path = QLineEdit(s.current_project_path)
            path.setReadOnly(True)
            form.addRow('Project file', path)
        layout.addLayout(form)
        self.error = label('', 'error', wrap=True)
        layout.addWidget(self.error)
        actions = QHBoxLayout()
        actions.addStretch(1)
        ok = button('Apply', 'check', variant='primary', clicked=self.apply)
        ok.setDefault(True)
        actions.addWidget(ok)
        actions.addWidget(button('Cancel', clicked=self.reject))
        layout.addLayout(actions)
        self.resize(720, self.sizeHint().height())

    def browse_output(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Output ISO', self.output.text(), 'ISO images (*.iso)',
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if path:
            self.output.setText(path)

    def apply(self):
        s = self.window.session
        try:
            output = resolve_output_iso(self.output.text(), s.current_iso_path, s.current_project_path)
        except (OSError, ValueError) as exc:
            self.error.setText(str(exc))
            return
        if Path(output).resolve() == Path(s.current_iso_path).resolve():
            self.error.setText('The output ISO must differ from the source disc.')
            return
        name = self.name.text().strip() or s.display_name
        if (name, output) != (s.project_name, s.output_iso_path):
            s.project_name, s.output_iso_path = name, output
            s._mark_unsaved()
            s.details_changed.emit()
        self.accept()
