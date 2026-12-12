"""Appearance and default discs (the Text Entry card was removed at the user's request, 2026-10-19: text width is
switched in each text editor, F8)."""
from pathlib import Path

from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QFileDialog, QGridLayout, QRadioButton, QScrollArea, QVBoxLayout,
                             QWidget)

from koctool.iso.inventory_reader import GAMES
from koctool.projects import app_settings
from koctool.qt import theme
from koctool.qt.dialogs import GAME_ORDER, PathField
from koctool.qt.pages import Page
from koctool.qt.session import GAME_TITLES
from koctool.qt.widgets import Card, button, hbox, label, set_role


class SettingsPage(Page):
    def __init__(self, window):
        super().__init__(window)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(28, 22, 28, 28)
        layout.setSpacing(16)
        scroll.setWidget(holder)
        holder.setMaximumWidth(980)

        appearance = Card(padding=18)
        appearance.add(label('Appearance', 'h2'))
        self.theme_group = QButtonGroup(self)
        row = hbox()
        for name, text in (('dark', 'Dark'), ('light', 'Light')):
            option = QRadioButton(text)
            option.setChecked(theme.tokens().name == name)
            option.toggled.connect(lambda on, n=name: on and self.set_theme(n))
            self.theme_group.addButton(option)
            row.addWidget(option)
        row.addStretch(1)
        appearance.add(row)
        self.pin_sidebar = QCheckBox('Keep the sidebar expanded')
        self.pin_sidebar.setToolTip('Off: the sidebar is a narrow icon rail that opens while the mouse is over it, '
                                    'leaving more room for pages.')
        self.pin_sidebar.setChecked(app_settings.preference('sidebar_pinned', '0') == '1')
        self.pin_sidebar.toggled.connect(self.set_sidebar_pinned)
        appearance.add(self.pin_sidebar)
        layout.addWidget(appearance)

        discs = Card(padding=18)
        discs.add(label('Default Discs', 'h2'))
        discs.add(label('Used to start new projects in one click and as sources for the KOC Porter, sound and part '
                        'imports. Each disc is checked against its serial.', 'muted', wrap=True))
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.fields = {}
        self.notes = {}
        for row_index, serial in enumerate(GAME_ORDER):
            grid.addWidget(label(f'{GAME_TITLES[serial]}'), row_index * 2, 0)
            # (the button's clicked passes its checked state: it must not land in the serial)
            field = PathField(f'{serial} disc image', lambda _=False, s=serial: self.browse(s))
            field.edit.textChanged.connect(lambda _=None, s=serial: self.check(s))
            grid.addWidget(field, row_index * 2, 1)
            note = label('', 'faint')
            grid.addWidget(note, row_index * 2 + 1, 1)
            self.fields[serial], self.notes[serial] = field, note
        grid.setColumnStretch(1, 1)
        discs.add(grid)
        self.disc_error = label('', 'error', wrap=True)
        discs.add(self.disc_error)
        discs.add(hbox('stretch', button('Save default discs', 'save', variant='primary', clicked=self.save_discs)))
        layout.addWidget(discs)

        about = Card(padding=18)
        about.add(label('About', 'h2'))
        about.add(label('King of Colosseum Tool by S.K. Stylez — a modding tool for King of Colosseum Red '
                        '(SLPM_651.76), King of Colosseum Green (SLPM_652.06) and King of Colosseum II (SLPM_656.02).\n'
                        'Decompression algorithm: Bartłomiej Duda · Compression algorithm: Rabatini', 'muted', wrap=True))
        layout.addWidget(about)
        layout.addStretch(1)

    def on_show(self, **kwargs):
        values = app_settings.load_default_isos()
        for serial, field in self.fields.items():
            field.setText(values.get(serial, ''))
            self.check(serial)

    def set_sidebar_pinned(self, pinned):
        app_settings.set_preference('sidebar_pinned', '1' if pinned else '0')
        self.window.set_sidebar_pinned(pinned)

    def set_theme(self, name):
        if theme.tokens().name != name:
            theme.apply_theme(name)
            app_settings.set_preference('theme', name)

    def browse(self, serial):
        start = self.fields[serial].text()
        path, _ = QFileDialog.getOpenFileName(self, GAMES[serial][1], str(Path(start).parent) if start else '',
                                              'ISO images (*.iso);;All files (*.*)')
        if path:
            self.fields[serial].setText(path)

    def check(self, serial):
        path, note = self.fields[serial].text(), self.notes[serial]
        if not path:
            note.setText('Not set')
            set_role(note, 'faint')
            return
        try:
            app_settings.validate_iso(path, serial)
        except Exception as exc:
            note.setText(f'✕ {exc}')
            set_role(note, 'error')
        else:
            note.setText(f'✓ {serial} verified')
            set_role(note, 'success')

    def save_discs(self):
        try:
            app_settings.save_default_isos(app_settings.CONFIG_FILE, {s: f.text() for s, f in self.fields.items()})
        except Exception as exc:
            self.disc_error.setText(str(exc))
            return
        self.disc_error.setText('')
        self.window.toast('Default discs saved.', 'success')
