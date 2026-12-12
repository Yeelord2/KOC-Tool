"""Start screen without a project; project dashboard with one."""
from datetime import datetime
import json
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QScrollArea, QSizePolicy, QVBoxLayout, QWidget

from koctool.projects import app_settings
from koctool.qt.dialogs import ProjectSettingsDialog
from koctool.qt.pages import SPECS, Page
from koctool.qt.session import GAME_SUBTITLES, GAME_TITLES
from koctool.qt.theme import GAME_ORDER, GAME_SHORT, game_colour, game_role
from koctool.qt.widgets import (Card, IconBadge, apply_intent, button, clear_layout, hbox, label, set_icon,
                                tool_button)

RECENT_ROWS = 5
# (tab key on the Converters page, button text, icon)
CONVERTERS = (('image', 'Images & Textures', 'image'), ('model', 'Models', 'cube'), ('audio', 'Audio', 'music'),
              ('animation', 'Animations', 'activity'), ('video', 'Video (PSS)', 'film'),
              ('compression', 'Compression (LZSS)', 'archive'))


def game_badge(serial):
    """Game pill in the game's colour; every game gets the same width."""
    badge = label(GAME_SHORT.get(serial, serial), game_role(serial))
    badge.ensurePolished()
    metrics = badge.fontMetrics()
    badge.setFixedWidth(max(metrics.horizontalAdvance(text) for text in GAME_SHORT.values()) + 24)
    return badge


class HomePage(Page):
    def __init__(self, window):
        super().__init__(window)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)
        holder = QWidget()
        self.content = QVBoxLayout(holder)
        self.content.setContentsMargins(28, 22, 28, 28)
        self.content.setSpacing(18)
        scroll.setWidget(holder)

    def header_subtitle(self):
        s = self.session
        return f'{s.display_name} · {s.game_title}' if s.is_open else 'Start a project or open a recent one'

    def on_show(self, **kwargs):
        clear_layout(self.content)
        if self.session.is_open:
            self._dashboard()
        else:
            self._start()
        self.content.addStretch(1)
        self.stale = False

    # -------------------------------------------------------------- no project
    def _start(self):
        hero = QVBoxLayout()
        hero.setSpacing(4)
        hero.addWidget(label('King of Colosseum Tool', 'title'))
        hero.addWidget(label('Edit rosters, parts, modes and text; preview models, textures, animation and audio; '
                             'port content between games; then build a new ISO. The original discs are never modified.',
                             'muted', wrap=True))
        self.content.addLayout(hero)
        self.content.addWidget(label('START A NEW PROJECT', 'section'))
        defaults = app_settings.load_default_isos()
        row = QHBoxLayout()
        row.setSpacing(12)
        for serial in GAME_ORDER:
            card = Card(hover=True, padding=16, spacing=6)
            top = QHBoxLayout()
            top.addWidget(IconBadge('disc', game_colour(serial), 38))
            top.addStretch(1)
            top.addWidget(label(serial, game_role(serial)), 0, Qt.AlignmentFlag.AlignTop)
            card.body.addLayout(top)
            card.body.addWidget(label(GAME_TITLES[serial], 'h2', wrap=True))
            # A blank subtitle still takes its row so the disc line lines up across the cards.
            card.body.addWidget(label(GAME_SUBTITLES.get(serial) or ' ', 'muted', wrap=True))
            disc = defaults.get(serial)
            note = label(f'Disc: {Path(disc).name}' if disc else 'No default disc — you will be asked to choose one',
                         'faint', wrap=True)
            card.body.addWidget(note)
            card.body.addStretch(1)
            card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            card.setMinimumWidth(180)
            card.clicked.connect(lambda s=serial: self.window.new_project(s))
            row.addWidget(card, 1)
        self.content.addLayout(row)
        self.content.addLayout(hbox(
            button('Open project…', 'folder-open', clicked=lambda: self.window.open_project(), tooltip='Ctrl+O'),
            button('Default discs…', 'disc', variant='ghost', clicked=lambda: self.window.show_page('settings')),
            'stretch'))

        recent = app_settings.recent_projects()[:RECENT_ROWS]
        clear = button('Clear Recent Projects', 'trash', variant='ghost', clicked=self.clear_recent,
                       tooltip='Empty this list (the project files are not deleted)')
        apply_intent(clear, 'delete')
        clear.setEnabled(bool(recent))
        self.content.addLayout(hbox(label('RECENT PROJECTS', 'section'), 'stretch', clear))
        list_card = Card(padding=6, spacing=0)
        for path in recent:
            list_card.add(self._recent_row(path))
        for index in range(len(recent), RECENT_ROWS):  # the list always keeps room for five projects
            list_card.add(self._recent_row(None, 'Projects you save will appear here.' if not recent and not index
                                           else ''))
        self.content.addWidget(list_card)

        self.content.addWidget(label('CONVERTERS', 'section'))
        converters = QGridLayout()
        converters.setHorizontalSpacing(12)
        converters.setVerticalSpacing(12)
        columns = 3
        for index, (kind, text, icon) in enumerate(CONVERTERS):
            widget = button(text.replace('&', '&&'), None,
                            clicked=lambda _=False, k=kind: self.window.show_page('converters', kind=k),
                            tooltip=f'Open the {text} converter')
            widget.setProperty('scale', 'large')
            set_icon(widget, icon, size=22)
            widget.setMinimumHeight(58)
            converters.addWidget(widget, index // columns, index % columns)
        for column in range(columns):
            converters.setColumnStretch(column, 1)
        self.content.addLayout(converters)

    def _recent_row(self, path, placeholder=''):
        """One recent project; ``path=None`` gives an empty row of the same height."""
        info = self._manifest_info(path) if path else {}
        card = Card(hover=bool(path), padding=10, spacing=2)
        card.setStyleSheet('QFrame[card] { border-color: transparent; }')
        row = QHBoxLayout()
        row.setSpacing(12)
        icon = IconBadge('file', game_colour(info.get('serial')), 32)
        if not path:
            policy = icon.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            icon.setSizePolicy(policy)
            icon.hide()
        row.addWidget(icon)
        text = QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(label((info.get('name') or Path(path).stem) if path else placeholder or ' ',
                             None if path else 'faint'))
        text.addWidget(label(str(path) if path else ' ', 'faint'))
        row.addLayout(text, 1)
        if info.get('game'):
            row.addWidget(game_badge(info['serial']))
        if path:
            row.addWidget(label(info.get('modified', ''), 'faint'))
            row.addWidget(tool_button('trash', 'Remove from recent projects (the file is kept)',
                                      lambda _=False, p=path: self.forget_recent(p)))
            card.clicked.connect(lambda p=path: self.window.open_project(p))
            card.setToolTip('Open project')
        else:
            spacer = tool_button('trash', '')
            policy = spacer.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            spacer.setSizePolicy(policy)
            row.addWidget(spacer)
            spacer.hide()
        card.body.addLayout(row)
        return card

    def _manifest_info(self, path):
        info = {}
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            info['name'] = data.get('project_name')
            info['modified'] = datetime.fromtimestamp(Path(path).stat().st_mtime).strftime('%d %b %Y %H:%M')
            serial = data.get('game_serial')
            source = Path(data.get('source_iso', ''))
            if not serial:
                discs = {str(Path(p).resolve()).casefold(): s for s, p in app_settings.load_default_isos().items() if p}
                serial = discs.get(str(source.resolve()).casefold())
            if not serial:
                name = source.name.lower()
                serial = ('SLPM_651.76' if 'pancrase' in name or 'shin nippon' in name else
                          'SLPM_652.06' if 'noah' in name or 'zero-one' in name else
                          'SLPM_656.02' if 'colosseum ii' in name else None)
            if serial:
                info['serial'], info['game'] = serial, GAME_SHORT.get(serial, serial)
        except Exception:
            pass
        return info

    # ------------------------------------------------------------- dashboard
    def _dashboard(self):
        s = self.session
        top = QHBoxLayout()
        top.setSpacing(14)
        overview = Card(padding=18, spacing=8)
        head = QHBoxLayout()
        head.addWidget(IconBadge('disc', game_colour(s.serial), 44))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(label(s.display_name, 'title'))
        titles.addWidget(label('  ·  '.join(filter(None, (s.game_title, s.serial, GAME_SUBTITLES.get(s.serial)))),
                               'muted'))
        head.addLayout(titles, 1)
        overview.body.addLayout(head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(4)
        rows = (('Source ISO', s.current_iso_path), ('Output ISO', s.output_iso_path or '—'),
                ('Project file', s.current_project_path or 'Not saved yet'),
                ('Text entry', 'Half width (ASCII)' if s.text_width == 'half' else 'Full width'))
        for index, (name, value) in enumerate(rows):
            grid.addWidget(label(name, 'faint'), index, 0, Qt.AlignmentFlag.AlignTop)
            grid.addWidget(label(str(value), selectable=True, wrap=True), index, 1)
        grid.setColumnStretch(1, 1)
        overview.body.addLayout(grid)
        overview.body.addLayout(hbox(
            button('Project settings…', 'settings', clicked=self.settings),
            button('Open folder', 'external', variant='ghost',
                   clicked=lambda: self.window.reveal(s.current_project_path or s.current_iso_path)),
            'stretch',
            button('Close Project', 'x', clicked=self.window.close_project)))
        top.addWidget(overview, 3)

        changes = s.pending_changes()
        summary = Card(padding=18, spacing=8)
        summary.body.addWidget(label('PENDING CHANGES', 'section'))
        summary.body.addWidget(label(f'{len(changes)}', 'title'))
        summary.body.addWidget(label('file(s) will be written by the next build' if changes else
                                     'No changes yet — open an editor to start modding.', 'muted', wrap=True))
        for path, kind, detail in changes[:4]:
            summary.body.addWidget(label(f'• {path}  —  {detail}', 'faint', wrap=True))
        if len(changes) > 4:
            summary.body.addWidget(label(f'…and {len(changes) - 4} more', 'faint'))
        summary.body.addStretch(1)
        summary.body.addLayout(hbox(
            button('Review && build', 'hammer', variant='primary', clicked=lambda: self.window.show_page('changes')),
            'stretch'))
        top.addWidget(summary, 2)
        self.content.addLayout(top)

        self.content.addWidget(label('EDITORS & TOOLS', 'section'))
        tiles = QGridLayout()
        tiles.setHorizontalSpacing(12)
        tiles.setVerticalSpacing(12)
        specs = [spec for spec in SPECS if spec.group and spec.page_id not in ('changes',)
                 and spec.supports(s.serial)]
        columns = 4
        for index, spec in enumerate(specs):
            tile = Card(hover=True, padding=14, spacing=4)
            head = QHBoxLayout()
            head.addWidget(IconBadge(spec.icon, None, 34))
            head.addStretch(1)
            head.addWidget(label(spec.group, 'faint'))
            tile.body.addLayout(head)
            tile.body.addWidget(label(spec.title, 'h2'))
            tile.body.addWidget(label(spec.subtitle, 'muted', wrap=True))
            tile.body.addStretch(1)
            tile.clicked.connect(lambda p=spec.page_id: self.window.show_page(p))
            tiles.addWidget(tile, index // columns, index % columns)
        for column in range(columns):
            tiles.setColumnStretch(column, 1)
        self.content.addLayout(tiles)

    def clear_recent(self):
        if self.window.ask('Clear Recent Projects', 'Remove every project from the Recent Projects list? '
                           'The project files themselves are not deleted.', ('Clear list', 'Cancel'), 1) != 0:
            return
        app_settings.clear_recent()
        self.on_show()

    def forget_recent(self, path):
        app_settings.forget_project(path)
        self.on_show()

    def settings(self):
        if ProjectSettingsDialog(self.window).exec():
            self.window.toast('Project settings updated.', 'success')
            self.on_show()
