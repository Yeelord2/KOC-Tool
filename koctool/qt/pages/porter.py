"""KOC Porter: port parts, animations and sounds between the three games.

The source is any of the three discs (Settings → Default discs) or another project;
the target is always the open project. Every port is converted and validated off the
UI thread and kept as a DRAFT of the page (painted as an edit), on top of which the next
port is made; Apply changes writes the drafts into the project, as every editor page's
Apply does (the user, 2026-10-23: "I want the Apply Changes button from the wrestler edit
to be on the screen, same location"), Revert drops them. A port computed against a state
that changed meanwhile is recomputed (rebased); drafts made before another page applied
its changes are made again on top of the project at Apply. The Wrestlers and Moves tabs
are gone ("Remove the Wrestler tab", "Remove the Moves tab"); the Wrestlers tab's code
stays in porter_wrestlers.py, unused. Background loads show in the window's task
indicator, never as text on the page (the user: "I don't want this text").
"""
from collections import OrderedDict
from concurrent.futures import CancelledError
from dataclasses import dataclass, field
from importlib import import_module
import json
from pathlib import Path
import time

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QMenu, QStackedWidget, QToolButton, QVBoxLayout,
                             QWidget)

from koctool.projects import app_settings
from koctool.qt import theme
from koctool.qt.dialogs import GAME_ORDER, game_colour
from koctool.qt.pages import Page
from koctool.qt.pages.editor_base import project_token
from koctool.qt.pages.porter_common import GAME_SHORT, locked
from koctool.qt.pages.wrestler_widgets import FRAME_PADDING, TAB_MARGINS, TabStrip
from koctool.qt.session import GAME_TITLES
from koctool.qt.tasks import run_task
from koctool.qt.widgets import (Card, EmptyState, IconBadge, button, edited_badge, hide_when_disabled, label,
                                polish_views, set_edited, set_icon)

def _preload():
    """Import the model layers on the UI thread first.

    Two worker threads importing numpy-based modules for the first time at once can
    observe a half-initialised module; the porter starts several loads together.
    """
    for name in ('numpy', 'koctool.model.edit_mode_assets', 'koctool.model.part_preview', 'koctool.model.edit_transfer',
                 'koctool.model.import_part_changes', 'koctool.model.porter_sounds', 'koctool.model.wrestler_audio',
                 'koctool.model.animation_library', 'koctool.model.animation_changes', 'koctool.model.move_sequence',
                 'koctool.model.prop_animation', 'koctool.model.wrestler_import', 'koctool.model.wrestler_records',
                 'koctool.model.texture_binding', 'koctool.model.part_names', 'koctool.model.edit_assembly',
                 'koctool.model.part_colour_transfer', 'koctool.model.edit_text_catalogue', 'koctool.codecs.motion',
                 'koctool.projects.project_replacements', 'koctool.ui.texture_display'):
        try:
            import_module(name)
        except Exception:   # a broken optional layer only disables the tab that needs it
            pass


_preload()

# (no Wrestlers or Moves tab: the user, 2026-10-23, "Remove the Wrestler tab", "Remove the Moves tab")
TABS = (
    ('parts', 'Parts && Models', 'koctool.qt.pages.porter_parts:PartsTab'),
    ('animations', 'Animations', 'koctool.qt.pages.porter_animations:AnimationsTab'),
    ('sounds', 'Sounds && Voices', 'koctool.qt.pages.porter_sounds:SoundsTab'),
)


@dataclass
class SourceState:
    serial: str
    path: str                      # disc image the assets were read from
    assets: object
    project: str | None = None     # .kocproj when the source is another project
    edits: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)

    @property
    def title(self):
        name = GAME_TITLES.get(self.serial, self.serial)
        return f'{Path(self.project).stem} · {name}' if self.project else name


@dataclass
class TargetState:
    assets: object
    token: tuple

    @property
    def serial(self):
        return self.assets.profile


@dataclass
class _Undo:
    label: str
    before: dict                    # key -> (draft edit, draft file) before the port (MISSING: none)
    after: dict
    drafts: int = 0                 # how many drafts there were before it


MISSING = object()                  # (a key the drafts did not hold)


@dataclass
class _Draft:
    """A port made but not applied: what it changed, and how to make it again on top of another project state."""
    label: str
    job: object
    owners: tuple = ()


class WorkingState:
    """The project as the Porter's drafts make it: the session's archive edits and replaced files with the ports not
    applied yet (for the tabs that read the project's files themselves: animation libraries, sound trackers)."""

    def __init__(self, page):
        self.page = page

    @property
    def current_iso_path(self):
        return self.page.session.current_iso_path

    @property
    def archive_edits(self):
        return self.page.working_edits()

    @property
    def replaced_files(self):
        return self.page.working_files()


class PorterTab(QWidget):
    """Base for the porter's category tabs; the page keeps source/target state."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.window = page.window
        self.session = page.session

    def sync(self):
        """Source, target or busy state changed (or the tab became current)."""

    def on_saved(self):
        """The drafts were applied (or the project saved): ported rows become the project's ('saved', green)."""

    def on_hidden(self):
        pass

    def shutdown(self):
        pass


class PorterPage(Page):
    source_changed = pyqtSignal()
    target_changed = pyqtSignal()

    def __init__(self, window):
        super().__init__(window)
        self.source = None
        self.target = None
        self.cache = OrderedDict()          # (path, project) -> SourceState
        self.history = []
        self.porting = False
        self.generation = 0
        self.paths = {}
        self._source_task = None
        self._target_task = None
        self._target_token = None
        self._waiters = []
        self._flush_waiters = []            # Save / Build waiting for a port being converted
        self._apply_waiters = []            # … or for the drafts being made again on top of the project
        self._source_key = None
        self._loading_source = ''
        self._loading_target = ''
        self.tabs = {}
        # the ports made and not applied (Apply changes writes them into the project)
        self.draft_edits, self.draft_files = {}, {}
        self.drafts = []
        self.draft_base = None              # the project state the first draft was made on
        self.applying = False
        self.working = WorkingState(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 14, 20, 16)        # (EditorPage's)
        outer.setSpacing(10)
        # The editors' toolbar, in the same place: Revert, Edited and Apply changes at the right (editor_base) — the
        # badge just left of Apply (the user, 2026-10-24: "All "Edited" pill badges to be to the left of the Apply
        # Changes buttons").
        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        toolbar.addStretch(1)
        self.edited_badge = edited_badge()
        self.revert_button = button('Revert', 'undo', variant='ghost', clicked=self.guard(self.revert),
                                    tooltip='Discard the ports that have not been applied')
        self.apply_button = button('Apply changes', 'check', variant='primary', clicked=self.guard(self.apply),
                                   tooltip='Stage the ports in the project (saved with Save project)')
        toolbar.addWidget(self.revert_button)
        toolbar.addWidget(self.edited_badge)
        toolbar.addWidget(self.apply_button)
        outer.addLayout(toolbar)
        hide_when_disabled(self.revert_button)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.closed_state = EmptyState('transfer', 'Open a Project to Port Content',
                                       'The KOC Porter copies parts, animations and sounds from any of the three '
                                       'games (or another project) into the open project.',
                                       actions=[button('Open project…', 'folder-open',
                                                       clicked=lambda: window.open_project())])
        self.pages.addWidget(self.closed_state)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)                    # (the Wrestlers page's: its bar, its tabs, their content)
        layout.addWidget(self._build_route())
        # The tabs as the Wrestlers page's: one fixed width each ("Make the tabs ... all the same fixed size, like
        # in the wrestlers tab"), their content TAB_MARGINS under the bar.
        self.tab_widget = TabStrip(self)
        self.placeholders = {}
        for key, title, _ in TABS:
            holder = QWidget()
            QVBoxLayout(holder).setContentsMargins(*TAB_MARGINS)
            self.placeholders[key] = holder
            self.tab_widget.addTab(holder, title)
        self.tab_widget.fix_widths()
        self._fit_tabs()
        self.tab_widget.currentChanged.connect(self.guard(self._tab_changed))
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        tab_row.addWidget(self.tab_widget.bar)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)
        layout.addWidget(self.tab_widget.stack, 1)
        self.pages.addWidget(body)
        self.body = body
        self.session.saved.connect(self.guard(self._project_saved))
        theme.follow(self, lambda: self._refresh_route())
        self.refresh_buttons()

    def _fit_tabs(self):
        """The Wrestlers page's tab width (EqualTabBar's, from its stock caption): the Porter's labels fit in it with
        a little less air than EqualTabBar leaves, so the two pages' tabs are one size."""
        from PyQt6.QtGui import QFont, QFontMetrics
        bar = self.tab_widget.bar
        font = QFont(bar.font())
        font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        widest = max(metrics.horizontalAdvance(bar.tabText(i).replace('&&', '&')) for i in range(bar.count()))
        bar.fixed = max(metrics.horizontalAdvance(bar.REFERENCE) + 2 * 14 + 12, widest + 2 * 14 + 4)
        bar.updateGeometry()

    # --------------------------------------------------------------- header
    @staticmethod
    def header_height():
        """The Wrestlers page's header bar's height (its frame's padding round an icon and a name over a line), for
        the route frame ("Top frame to be smaller. Same size as the wrestler one")."""
        probe = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(IconBadge('user', None, 42))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        titles.addWidget(label('Name', 'h2'))
        titles.addWidget(label('Line', 'muted'))
        row.addLayout(titles, 1)
        probe.body.addLayout(row)
        for widget in (probe, *probe.findChildren(QWidget)):
            widget.ensurePolished()
        height = probe.sizeHint().height()
        probe.deleteLater()
        return height

    def _build_route(self):
        """The source → target bar, as tall as the Wrestlers page's header bar: each side's caption beside what it
        names (as that bar's TYPE beside its slots), all on one line."""
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.source_badge = IconBadge('disc', None, 42)
        row.addWidget(self.source_badge)
        pick = QHBoxLayout()
        pick.setSpacing(6)
        pick.addWidget(label('SOURCE', 'section'))
        pick.addSpacing(2)
        self.source_combo = QComboBox()
        self.source_combo.setMinimumWidth(290)
        self.source_combo.setToolTip('The game (default disc) or project to port from. Set default discs in Settings.')
        self.source_combo.activated.connect(self.guard(self._combo_chosen))
        pick.addWidget(self.source_combo)
        self.source_menu_button = QToolButton()
        set_icon(self.source_menu_button, 'folder-open')
        self.source_menu_button.setToolTip('Choose another disc image or project as the source')
        self.source_menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.source_menu_button)
        for text, slot in (('Choose disc image…', lambda: self.choose_game(self._combo_serial(), browse=True)),
                           ('Use another project (.kocproj)…', self.choose_project),
                           (None, None),
                           ('Default discs…', lambda: self.window.show_page('settings')),
                           ('Reload source', self.reload_source)):
            if text is None:
                menu.addSeparator()
                continue
            action = QAction(text, menu)
            action.triggered.connect(self.guard(slot))
            menu.addAction(action)
        self.source_menu_button.setMenu(menu)
        pick.addWidget(self.source_menu_button)
        row.addLayout(pick)
        arrow = IconBadge('arrow-right', None, 30)
        self.arrow = arrow
        row.addWidget(arrow, 0, Qt.AlignmentFlag.AlignVCenter)
        self.target_badge = IconBadge('disc', None, 42)
        row.addWidget(self.target_badge)
        target = QHBoxLayout()
        target.setSpacing(8)
        caption = label('TARGET', 'section')
        caption.setToolTip('The open project: ports are made into it')
        target.addWidget(caption)
        self.target_title = label('', 'h2')
        target.addWidget(self.target_title)
        row.addLayout(target)
        row.addStretch(1)
        # More… at the bar's right end, as on the Wrestlers / Referees / Promotions bars (the user, 2026-10-23: "Ensure
        # the "More..." button is there"): the page's actions that are not buttons elsewhere. No text line in the bar:
        # loads and ports show in the window's task indicator ("I don't want this text").
        self.more = button('More…', tooltip='More actions')
        self.more_menu = QMenu(self.more)
        self.action_undo = self.more_menu.addAction('Undo last port', self.guard(self.undo_last))
        self.more_menu.addSeparator()
        self.action_reset = self.more_menu.addAction('Reset this slot to the original', self.guard(self.reset_slot))
        self.action_remove = self.more_menu.addAction('Remove this part…', self.guard(self.remove_part))
        # (Animations, Red / Green: relocate the native animation buffers so longer animations fit)
        self.action_buffers = self.more_menu.addAction('Use 64 KB animation buffers', self.guard(self.expand_buffers))
        self.action_buffers.setToolTip('Relocate both native animation buffers to 64 KB so longer animations fit. '
                                       'Patches the game executable.')
        self.more_menu.setToolTipsVisible(True)
        self.more.setMenu(self.more_menu)
        self.more_menu.aboutToShow.connect(self.guard(self._update_actions))
        row.addWidget(self.more, 0, Qt.AlignmentFlag.AlignVCenter)
        card.body.addLayout(row)
        card.setFixedHeight(self.header_height())
        self.route_card = card
        return card

    # ---------------------------------------------------------------- More…
    def _update_actions(self):
        """Only what applies is enabled; Remove this part only for a slot the project added (as Referees' Remove)."""
        busy = self.porting or self.applying
        self.action_undo.setEnabled(bool(self.history) and not busy)
        self.action_undo.setText(f'Undo “{self.history[-1].label}”' if self.history else 'Undo last port')
        tab = self.current_tab()
        resets = callable(getattr(tab, 'can_reset', None))
        self.action_reset.setVisible(resets)
        self.action_reset.setEnabled(resets and not busy and self.target_ready() and tab.can_reset())
        removable = tab is not None and callable(getattr(tab, 'removable', None)) and tab.removable()
        self.action_remove.setVisible(bool(removable))
        self.action_remove.setEnabled(bool(removable) and not busy and self.target_ready())
        shown, enabled, text = tab.buffer_state() if callable(getattr(tab, 'buffer_state', None)) else (False, False, '')
        self.action_buffers.setVisible(shown)
        self.action_buffers.setEnabled(enabled and not busy)
        self.action_buffers.setText(text or 'Use 64 KB animation buffers')
        from koctool.qt import icons
        # (the normal colour, red only while the item is highlighted: the app's Delete / Remove rule)
        self.action_remove.setIcon(icons.icon('trash', None, active=theme.tokens().delete_hover))

    def reset_slot(self):
        tab = self.current_tab()
        if tab is not None and callable(getattr(tab, 'can_reset', None)) and tab.can_reset():
            tab.reset()

    def expand_buffers(self):
        tab = self.current_tab()
        if tab is not None and callable(getattr(tab, 'buffer_state', None)) and tab.buffer_state()[1]:
            tab.expand_buffers()

    def remove_part(self):
        tab = self.current_tab()
        if tab is not None and callable(getattr(tab, 'remove_part', None)):
            tab.remove_part()

    def _populate_combo(self):
        self.paths = app_settings.load_default_isos()
        combo = self.source_combo
        combo.blockSignals(True)
        combo.clear()
        for serial in GAME_ORDER:
            disc = self.paths.get(serial)
            same = serial == self.session.serial
            note = '' if disc else ' — this project’s disc' if same else ' — no default disc'
            combo.addItem(f'{GAME_TITLES[serial]}{note}', serial)
            combo.setItemData(combo.count() - 1, disc or ('Uses the project’s source disc (without its edits)' if same
                                                          else 'Choose a disc image when selected'),
                              Qt.ItemDataRole.ToolTipRole)
        if self.source is not None and self.source.project:
            combo.addItem(f'Project · {Path(self.source.project).stem}', 'project')
        combo.blockSignals(False)
        self._select_combo()

    def _select_combo(self):
        combo = self.source_combo
        wanted = 'project' if self.source is not None and self.source.project else (
            self.source.serial if self.source is not None else self._pending_serial())
        index = combo.findData(wanted)
        if index >= 0:
            combo.blockSignals(True)
            combo.setCurrentIndex(index)
            combo.blockSignals(False)

    def _pending_serial(self):
        return (self._source_key or (None, None, None))[2]

    def _combo_serial(self):
        data = self.source_combo.currentData()
        return data if data in GAME_TITLES else (self.source.serial if self.source else self.session.serial)

    def _combo_chosen(self, index):
        data = self.source_combo.itemData(index)
        if data == 'project':
            return
        self.choose_game(data)

    def _refresh_route(self):
        s = self.session
        if not s.is_open:
            return
        serial = self.source.serial if self.source else self._pending_serial()
        self.source_badge.set_icon('disc', game_colour(serial) if serial else theme.tokens().text_faint)
        self.target_badge.set_icon('disc', game_colour(s.serial))
        self.arrow.set_icon('arrow-right', theme.tokens().text_muted)
        # (the disc's file and the project's game on the names' hover, not on lines of their own: the user, 2026-10-23,
        # "Remove the labels")
        tip = 'The game (default disc) or project to port from. Set default discs in Settings.'
        if self.source is not None and not self._loading_source:
            where = self.source.project or self.source.path
            same = self.source.serial == s.serial and not self.source.project
            tip = f'{where}' + ('\nThe original disc, without the project\'s edits' if same else '') + f'\n{tip}'
        self.source_combo.setToolTip(tip)
        self.target_title.setText(s.display_name)
        self.target_title.setToolTip(f'{s.game_title} · {s.serial}')
        self.refresh_buttons()

    # ------------------------------------------------------------ lifecycle
    def header_subtitle(self):
        if self.session.is_open and self.source is not None:
            return f'{GAME_SHORT.get(self.source.serial, "")} → {GAME_SHORT.get(self.session.serial, "")} · ' \
                   'parts, animations and sounds'
        return 'Port parts, animations and sounds between the three games'

    def on_show(self, **kwargs):
        if not self.session.is_open:
            self.pages.setCurrentWidget(self.closed_state)
            return
        self.pages.setCurrentWidget(self.body)
        if self.stale:
            self.stale = False
            self._start()
        else:
            self.ensure_target()
        self._populate_combo()
        self._refresh_route()
        self._tab_changed(self.tab_widget.currentIndex())

    def on_hide(self):
        for tab in self.tabs.values():
            tab.on_hidden()

    def on_project_opened(self):
        self._reset()
        self.stale = True

    def on_project_closed(self):
        self._reset()
        self.stale = True
        self.pages.setCurrentWidget(self.closed_state)

    def on_assets_changed(self, source):
        if source is self or not self.session.is_open:
            return
        # (another page applied its edits: the drafts are made again on top of them at Apply)
        if self.target is not None and self.target.token != self.working_token() and self.isVisible():
            self.ensure_target()

    def shutdown(self):
        for task in (self._source_task, self._target_task):
            if task is not None:
                task.cancel()
        for tab in self.tabs.values():
            tab.shutdown()

    def _reset(self):
        for task in (self._source_task, self._target_task):
            if task is not None:
                task.cancel()
        self._source_task = self._target_task = None
        self.generation += 1    # results of jobs started for the previous project are dropped
        self.source = self.target = None
        self.cache.clear()
        self._source_key = None
        self._waiters.clear()
        self.history.clear()
        self._drop_drafts()
        self.porting = self.applying = False
        waiters, self._flush_waiters, self._apply_waiters = self._flush_waiters + self._apply_waiters, [], []
        for waiter in waiters:
            waiter(True)
        self._loading_source = self._loading_target = ''
        for tab in self.tabs.values():
            tab.sync()

    def _start(self):
        """First show for this project: preferred source game and the target snapshot."""
        self.paths = app_settings.load_default_isos()
        profile = self.session.serial
        preference = app_settings.preference(f'porter_source_{profile}', '')
        serial = preference if preference in GAME_TITLES and (self.paths.get(preference) or preference == profile) else None
        if serial is None:
            serial = next((s for s in app_settings.import_sources(profile) if s != profile and self.paths.get(s)), profile)
        self.ensure_target()
        self.choose_game(serial, quiet=True)
        tab = app_settings.preference('porter_tab', 'parts')
        index = next((i for i, (key, _, _) in enumerate(TABS) if key == tab), 0)
        self.tab_widget.setCurrentIndex(index)
        self._tab_changed(index)                # (the tab built even when it was already the current one)

    # ------------------------------------------------------------------ tabs
    def tab(self, key):
        tab = self.tabs.get(key)
        if tab is None:
            spec = next(t for t in TABS if t[0] == key)
            module, _, name = spec[2].partition(':')
            tab = getattr(import_module(module), name)(self)
            self.tabs[key] = tab
            self.placeholders[key].layout().addWidget(tab)
            polish_views(tab)
            targets = getattr(tab, 'target_list', None)
            if targets is not None:     # (the Edited badge follows the target slot shown and its row's state)
                targets.current_changed.connect(self._target_shown)
                targets.status_changed.connect(self.refresh_buttons)
        return tab

    def _target_shown(self, _key):
        self.refresh_buttons()

    def _tab_changed(self, index):
        if not self.session.is_open or index < 0:
            return
        key = TABS[index][0]
        for other_key, other in self.tabs.items():
            if other_key != key:
                other.on_hidden()
        try:
            self.tab(key).sync()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            self.window.error('KOC Porter', f'{TABS[index][1].replace("&&", "&")} could not be opened:\n{exc}')
        if self.isVisible():
            app_settings.set_preference('porter_tab', key)
        self.refresh_buttons()

    def current_tab(self):
        return self.tabs.get(TABS[self.tab_widget.currentIndex()][0])

    def open_slot(self, cat, index):
        """Edit Mode's Import (its Part frame's): the tab that ports Edit Mode's list ``cat``, on that category with
        slot ``index`` the target — the part to bring then chosen from the source game (the user, 2026-10-24: "This
        is to open the KOC porter so users can import from other KOC games")."""
        from koctool.qt.pages.porter_common import porter_slot
        where = porter_slot(self.session.serial, cat) if self.session.is_open else None
        if where is None:
            return
        key, category = where
        number = next(i for i, (k, _, _) in enumerate(TABS) if k == key)
        if self.tab_widget.currentIndex() != number:
            self.tab_widget.setCurrentIndex(number)     # (_tab_changed builds and syncs it)
        self.tab(key).show_slot(category, index)

    def _notify(self):
        tab = self.current_tab()
        if tab is not None:
            tab.sync()
        self._refresh_route()
        self.window.refresh_header()

    # ---------------------------------------------------------------- source
    def choose_game(self, serial, *, browse=False, quiet=False):
        if serial not in GAME_TITLES:
            return
        path = self.paths.get(serial, '')
        if not path and serial == self.session.serial:
            path = self.session.current_iso_path
        if browse or not path:
            start = path or self.session.current_iso_path or ''
            path, _ = QFileDialog.getOpenFileName(self, f'{GAME_TITLES[serial]} Disc Image',
                                                  str(Path(start).parent) if start else '',
                                                  'ISO images (*.iso);;All files (*.*)')
            if not path:
                self._select_combo()
                return
        try:
            path = app_settings.validate_iso(path, serial)
        except Exception as exc:
            if not quiet:
                self.window.error('Source Disc', str(exc))
            self._select_combo()
            return
        self.paths[serial] = path
        if browse is False and not quiet:
            app_settings.set_preference(f'porter_source_{self.session.serial}', serial)
        self.load_source(serial, path)

    def choose_project(self):
        start = str(Path(self.session.current_project_path).parent) if self.session.current_project_path else ''
        path, _ = QFileDialog.getOpenFileName(self, 'Port from Another KOC Project', start, 'KOC projects (*.kocproj)')
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding='utf-8'))
            iso = Path(data['source_iso'])
            if not iso.is_absolute():
                iso = Path(path).parent / iso
            if not iso.is_file():
                chosen, _ = QFileDialog.getOpenFileName(self, 'Locate This Project’s Source ISO', '',
                                                        'ISO images (*.iso)')
                if not chosen:
                    return
                iso = Path(chosen)
            serial, _ = app_settings.identify_iso(str(iso))
        except (OSError, ValueError, KeyError) as exc:
            self.window.error('Source Project', f'This project cannot be used as a source:\n{exc}')
            return
        self.load_source(serial, str(iso), project=(path, data))

    def reload_source(self):
        if self.source is None:
            return
        self.cache.pop((self.source.path, self.source.project), None)
        project = (self.source.project, json.loads(Path(self.source.project).read_text(encoding='utf-8'))) \
            if self.source.project else None
        self.load_source(self.source.serial, self.source.path, project=project)

    def load_source(self, serial, path, *, project=None):
        key = (path, project[0] if project else None)
        cached = self.cache.get(key)
        if cached is not None:
            self.cache.move_to_end(key)
            self._set_source(cached)
            return
        if self._source_task is not None:
            self._source_task.cancel()
        self._source_key = (path, key[1], serial)
        self._loading_source = f'Loading {GAME_TITLES.get(serial, serial)}…'
        self.source = None
        self._populate_combo()
        self._notify()

        def work(context):
            from koctool.model.edit_mode_assets import EditModeAssets
            edits, files = {}, {}
            if project:
                from koctool.projects.project_replacements import load_project_assets
                files, edits, _ = load_project_assets(project[0], project[1], source_iso=path,
                                                      progress=lambda m, p=None: context.progress(m, (p or 0) * .2),
                                                      cancelled=context.cancelled)
            assets = EditModeAssets.open(path, edits, files, include_presets=False,
                                         progress=lambda m, p=None: context.progress(m, 20 + (p or 0) * .8 if project
                                                                                     else p))
            return SourceState(assets.profile, path, assets, key[1], edits, files)

        def progress(message, percent):
            # (the window's task indicator, as the other pages' loads: no progress text on the page)
            self.window.show_task(f'KOC Porter: {GAME_SHORT.get(serial, serial)}: {message}',
                                  percent if percent >= 0 else None)

        def done(state):
            if self._source_key != (path, key[1], serial):
                return
            self.cache[key] = state
            while len(self.cache) > 3:
                self.cache.popitem(last=False)
            self._set_source(state)

        def failed(exc):
            if isinstance(exc, CancelledError) or self._source_key != (path, key[1], serial):
                return
            self._loading_source = ''
            self._source_key = None
            self._notify()
            self.window.error('Source', f'The source could not be loaded:\n{exc}')

        def finished():
            if self._source_task is handle:
                self._source_task = None
                if self._target_task is None and not self.porting:
                    self.window.show_task(None)

        self.window.show_task(f'KOC Porter: loading {GAME_SHORT.get(serial, serial)}…')
        handle = run_task(work, done=self.guard(done), failed=self.guard(failed), progress=self.guard(progress),
                          finished=self.guard(finished))
        self._source_task = handle

    def _set_source(self, state):
        self.source = state
        self._source_key = (state.path, state.project, state.serial)
        self._loading_source = ''
        self._populate_combo()
        self.source_changed.emit()
        self._notify()

    # ---------------------------------------------------------------- drafts
    def working_edits(self):
        """The session's archive edits with the drafts (ports not applied yet) on top."""
        edits = dict(self.session.archive_edits)
        for key, edit in self.draft_edits.items():
            if edit is None:
                edits.pop(key, None)
            else:
                edits[key] = edit
        return edits

    def working_files(self):
        files = dict(self.session.replaced_files)
        for key, value in self.draft_files.items():
            if value is None:
                files.pop(key, None)
            else:
                files[key] = value
        return files

    def working_token(self):
        """project_token of the project as the drafts make it."""
        return (self.session.current_iso_path,
                tuple(sorted((key, id(value)) for key, value in self.working_edits().items())),
                tuple(sorted((key, id(value)) for key, value in self.working_files().items())))

    def has_drafts(self):
        return bool(self.drafts)

    def _drop_drafts(self):
        self.draft_edits, self.draft_files = {}, {}
        self.drafts = []
        self.draft_base = None
        self.history.clear()

    def refresh_buttons(self):
        """Apply changes and Revert while there are drafts (Revert hidden otherwise), the Edited badge with them."""
        if not hasattr(self, 'apply_button'):
            return
        drafts = self.has_drafts()
        busy = self.porting or self.applying
        self.apply_button.setEnabled(drafts and not busy)
        self.revert_button.setEnabled(drafts and not busy)
        # Edited: yellow with ports not applied yet (what they are on its hover); green once the target slot shown is
        # changed in the project, as its row is tinted ("when saved, anything edited the Edited pill badge to turn
        # green")
        tab = self.current_tab() if self.session.is_open else None
        targets = getattr(tab, 'target_list', None)
        row = targets.current_row() if targets is not None else None
        set_edited(self.edited_badge, 'changed' if drafts else 'applied' if row is not None and row.status == 'saved'
                   else '', 'This slot')
        if drafts:
            labels = [d.label for d in self.drafts]
            self.edited_badge.setToolTip('Not applied yet:\n' + '\n'.join(labels[-12:]) +
                                         (f'\n… and {len(labels) - 12} more' if len(labels) > 12 else ''))

    # ---------------------------------------------------------------- target
    def target_ready(self):
        return self.target is not None and self.target.token == self.working_token()

    def ensure_target(self, then=None):
        """Make ``self.target`` match the project as the drafts make it, then call ``then`` (on the UI thread)."""
        s = self.session
        if not s.is_open:
            return
        token = self.working_token()
        if self.target is not None and self.target.token == token:
            if then:
                then()
            return
        if then:
            self._waiters.append(then)
        if self._target_task is not None and self._target_token == token:
            return
        if self._target_task is not None:
            self._target_task.cancel()
        self._target_token = token
        iso, edits, files = s.current_iso_path, self.working_edits(), self.working_files()
        self._loading_target = 'reading the project'
        self._refresh_route()

        def work(context):
            from koctool.model.edit_mode_assets import EditModeAssets
            return EditModeAssets.open(iso, edits, files, include_presets=False, progress=context.progress)

        def progress(message, percent):
            # (the window's task indicator, as the other pages' loads: no progress text on the page)
            self.window.show_task('KOC Porter: reading the project…', percent if percent >= 0 else None)

        def done(assets):
            if token != self.working_token():
                self._target_task = None
                self.ensure_target()
                return
            self.target = TargetState(assets, token)
            self._loading_target = ''
            self.target_changed.emit()
            self._notify()
            waiters, self._waiters = self._waiters, []
            for waiter in waiters:
                waiter()

        def failed(exc):
            if isinstance(exc, CancelledError):
                return
            self._loading_target = ''
            self._waiters.clear()
            self._refresh_route()
            self.window.error('KOC Porter', f'The project could not be read:\n{exc}')

        def finished():
            if self._target_task is handle:
                self._target_task = None
            if self._source_task is None and not self.porting:
                self.window.show_task(None)

        self.window.show_task('KOC Porter: reading the project…')
        handle = run_task(work, done=self.guard(done), failed=self.guard(failed), progress=self.guard(progress),
                          finished=self.guard(finished))
        self._target_task = handle

    # ------------------------------------------------------------------ jobs
    def guard(self, callback):
        """UI callbacks must never raise: an exception escaping a Qt slot aborts the application."""
        if callback is None:
            return None
        import inspect
        try:
            parameters = inspect.signature(callback).parameters.values()
            if any(p.kind == p.VAR_POSITIONAL for p in parameters):
                limit = None
            else:   # Qt passes signal arguments the slot does not take (e.g. ``checked``)
                limit = sum(p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty
                            for p in parameters)
        except (TypeError, ValueError):
            limit = None

        def wrapper(*args):
            try:
                return callback(*(args if limit is None else args[:limit]))
            except Exception as exc:
                import traceback
                traceback.print_exc()
                self.window.toast(f'KOC Porter: {exc}', 'error')
        return wrapper

    def run(self, work, done=None, failed=None, *, owners=(), progress=None, finished=None):
        """Background work that uses model caches: serialised per assets snapshot."""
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
                import sys
                sys.stderr.write(getattr(exc, '__koc_traceback__', repr(exc)))
                self.window.toast(str(exc), 'error')
        return run_task(locked_work, done=self.guard(done), failed=self.guard(on_failed),
                        progress=self.guard(progress), finished=self.guard(finished))

    def port(self, label_text, job, *, owners=(), done=None, attempt=0):
        """Run ``job(context, target_assets) -> PortResult`` and keep it as a draft (with a rebase check)."""
        if (self.porting and attempt == 0) or self.applying:
            self.window.toast('Wait for the KOC Porter to finish applying.' if self.applying else
                              'Another port is still running.', 'warning')
            return
        self.porting = True
        self._notify()
        self.window.show_task(f'{label_text}…')
        generation = self.generation

        def start():
            if self.target is None:
                self._port_finished(None)
                return
            target = self.target
            start_token = self.working_token()
            iso = self.session.current_iso_path
            edits, files = self.working_edits(), self.working_files()
            started = time.perf_counter()

            def work(context):
                # The job sees the same project snapshot the target assets were read from.
                context.iso, context.edits, context.files = iso, dict(edits), dict(files)
                with locked(target.assets, *owners):
                    context.check()
                    return job(context, target.assets)

            def progress(message, percent):
                self.window.show_task(f'{label_text}: {message}', percent if percent >= 0 else None)

            def on_done(result):
                if generation != self.generation:
                    return   # computed for a project that has since been closed
                if result is None:
                    self._port_finished(None)
                    return
                if not self._unchanged(result.keys, edits, files):
                    if attempt < 2:
                        self.porting = False
                        self.window.show_task(f'{label_text}: the project changed meanwhile, porting again…')
                        self.port(label_text, job, owners=owners, done=done, attempt=attempt + 1)
                        return
                    self.window.error('KOC Porter', 'The project kept changing while porting. Nothing was staged.')
                    self._port_finished(None)
                    return
                self._stage(result, start_token, _Draft(result.label, job, tuple(owners)))
                elapsed = time.perf_counter() - started
                self._port_finished(result, elapsed)
                if done:
                    done(result)

            def on_failed(exc):
                if generation != self.generation:
                    return
                if isinstance(exc, CancelledError):
                    self._port_finished(None)
                    return
                import sys
                sys.stderr.write(getattr(exc, '__koc_traceback__', repr(exc)))
                self._port_finished(None)
                self.window.error(label_text, f'Nothing was staged:\n{exc}')

            def on_done_safe(result):
                try:
                    on_done(result)
                except Exception as exc:
                    import traceback
                    traceback.print_exc()
                    self._port_finished(None)
                    self.window.error(label_text, f'The port could not be staged:\n{exc}')

            self.window.show_task(f'{label_text}…')
            run_task(work, done=on_done_safe, failed=self.guard(on_failed), progress=self.guard(progress))

        self.ensure_target(self.guard(start))

    # ------------------------------------------------------- drafts: applying
    # Save / Build / closing apply the drafts first (main_window.flush_pages), waiting for a port that is still being
    # converted, so it is never left out.
    def has_pending(self):
        return self.porting or self.applying or self.has_drafts()

    def apply(self):
        self.apply_async(lambda ok: ok and self.window.toast(f'{self.title}: changes applied to the project.',
                                                             'success'))

    def apply_async(self, callback):
        """Write the drafts into the project, then ``callback(ok)``: as they are when the project is where they were
        made, else made again on top of it (another page applied changes since) in the background."""
        if self.porting:
            self._flush_waiters.append(lambda ok: self.apply_async(callback) if ok else callback(False))
            return
        if self.applying:
            self._apply_waiters.append(callback)
            return
        if not self.has_drafts():
            callback(True)
            return
        if self.draft_base == project_token(self.session):
            self._apply_drafts(self.draft_edits, self.draft_files, rebased=False)
            callback(True)
            return
        s = self.session
        drafts, base = list(self.drafts), project_token(s)
        iso, edits, files = s.current_iso_path, dict(s.archive_edits), dict(s.replaced_files)
        generation = self.generation
        self.applying = True
        self.refresh_buttons()
        self._refresh_route()
        self.window.show_task('KOC Porter: making the ports again on top of the project…')

        def waiting(ok):
            waiters, self._apply_waiters = self._apply_waiters, []
            for waiter in waiters:
                waiter(ok)

        def done(result):
            self.applying = False
            if generation != self.generation:
                return
            if project_token(self.session) != base:
                self.apply_async(callback)         # (changed again meanwhile: once more)
                return
            self._apply_drafts(*result, rebased=True)
            callback(True)
            waiting(True)

        def failed(exc):
            self.applying = False
            self.refresh_buttons()
            self._refresh_route()
            if not isinstance(exc, CancelledError):
                self.window.error('KOC Porter', f'The ports could not be applied (they are kept as drafts):\n{exc}')
            callback(False)
            waiting(False)

        def finished():
            self.window.show_task(None)
        run_task(lambda context: self._replay(context, drafts, iso, edits, files), done=self.guard(done),
                 failed=self.guard(failed), finished=self.guard(finished))

    def apply_pending(self):
        """Synchronous apply (a rebase runs on the UI thread); prefer ``apply_async``."""
        if self.porting or self.applying:
            self.window.toast('Wait for the KOC Porter to finish the current port.', 'warning')
            return False
        if not self.has_drafts():
            return True
        if self.draft_base == project_token(self.session):
            self._apply_drafts(self.draft_edits, self.draft_files, rebased=False)
            return True
        from koctool.qt.pages.editor_base import _InlineContext
        s = self.session
        try:
            result = self._replay(_InlineContext(), list(self.drafts), s.current_iso_path, dict(s.archive_edits),
                                  dict(s.replaced_files))
        except (ValueError, OSError, AssertionError) as exc:
            self.window.error('KOC Porter', f'The ports could not be applied (they are kept as drafts):\n{exc}')
            return False
        self._apply_drafts(*result, rebased=True)
        return True

    @staticmethod
    def _replay(context, drafts, iso, edits, files):
        """Make every draft again, in order, on top of the project as it is now: (draft edits, draft files)."""
        from koctool.model.edit_mode_assets import EditModeAssets
        working_edits, working_files = dict(edits), dict(files)
        draft_edits, draft_files = {}, {}
        assets = EditModeAssets.open(iso, dict(working_edits), dict(working_files), include_presets=False)
        for draft in drafts:
            context.iso, context.edits, context.files = iso, dict(working_edits), dict(working_files)
            with locked(assets, *draft.owners):
                result = draft.job(context, assets)
            if result is None:
                continue
            for key, edit in result.edits.items():
                draft_edits[key] = edit
                if edit is None:
                    working_edits.pop(key, None)
                else:
                    working_edits[key] = edit
            for key, value in result.files.items():
                draft_files[key] = value
                if value is None:
                    working_files.pop(key, None)
                else:
                    working_files[key] = value
            assets = result.assets if result.assets is not None else EditModeAssets.open(
                iso, dict(working_edits), dict(working_files), include_presets=False)
        return draft_edits, draft_files

    def _apply_drafts(self, draft_edits, draft_files, *, rebased):
        """The drafts into the session (one memory step per file), then the rows painted as the project's."""
        s = self.session
        keys = sorted(set(draft_edits) | set(draft_files))
        from koctool.model.edit_session import EditMemorySession
        memory = EditMemorySession(s)
        for key in keys:
            memory.begin(key)
        for key, edit in draft_edits.items():
            if edit is None:
                s.archive_edits.pop(key, None)
            else:
                s.archive_edits[key] = edit
        for key, value in draft_files.items():
            if value is None:
                s.replaced_files.pop(key, None)
            else:
                s.replaced_files[key] = value
        for key in keys:
            memory.changed(key)
        memory.accept()
        count = len(self.drafts)
        self._drop_drafts()
        if self.target is not None and not rebased:
            self.target = TargetState(self.target.assets, project_token(s))   # (the same project, now applied)
        else:
            self.target = None
        s.notify_assets_changed(self)
        self.target_changed.emit()
        for tab in self.tabs.values():
            tab.on_saved()                   # (the ported rows: the project's now, green)
        self.status(f'KOC Porter: {count} port{"s" if count != 1 else ""} applied to the project.')
        if self.target is None:
            self.ensure_target()
        self._notify()

    def revert(self):
        """Drop the drafts: the project as it was."""
        if not self.has_drafts() or self.porting or self.applying:
            return
        self._drop_drafts()
        self.target = None
        self.target_changed.emit()
        self.ensure_target()
        self._notify()

    def discard_pending(self):
        if self.has_drafts():
            self._drop_drafts()
            self.target = None          # (read again from the project when the page is shown)
            self.refresh_buttons()

    def _port_finished(self, result, elapsed=None):
        self.porting = False
        self.window.show_task(None)
        if result is not None:
            text = result.notice or f'{result.label} ready.'
            self.window.toast(f'{text} Apply changes to keep it in the project.', 'success')
        self._notify()
        waiters, self._flush_waiters = self._flush_waiters, []
        for waiter in waiters:          # (Save / Build waiting for this port: they apply it now)
            waiter(True)

    def _unchanged(self, keys, edits, files):
        working_edits, working_files = self.working_edits(), self.working_files()
        return all(working_edits.get(k) is edits.get(k) and working_files.get(k) is files.get(k) for k in keys)

    def _stage(self, result, start_token, draft):
        """A port's result kept as a draft (the project untouched until Apply changes)."""
        if result.before_commit:
            result.before_commit()
        same_state = self.working_token() == start_token
        if not self.drafts:
            self.draft_base = project_token(self.session)
        keys = sorted(result.keys)
        before = {k: (self.draft_edits.get(k, MISSING), self.draft_files.get(k, MISSING)) for k in keys}
        for key, edit in result.edits.items():
            self.draft_edits[key] = edit
        for key, value in result.files.items():
            self.draft_files[key] = value
        after = {k: (self.draft_edits.get(k, MISSING), self.draft_files.get(k, MISSING)) for k in keys}
        self.history.append(_Undo(result.label, before, after, len(self.drafts)))
        self.drafts.append(draft)
        if result.assets is not None and same_state:
            self.target = TargetState(result.assets, self.working_token())
        else:
            self.target = None
        self.target_changed.emit()
        if self.target is None:
            self.ensure_target()
        if result.after_commit:
            result.after_commit()

    def undo_last(self):
        """Take back the most recent draft (a port not applied yet)."""
        if not self.history or self.porting or self.applying:
            return
        entry = self.history[-1]
        if self.window.ask('Undo Last Port', f'Undo “{entry.label}”? It has not been applied to the project yet.',
                           ('Undo', 'Cancel'), 0) != 0:
            return
        for key, (edit, value) in entry.before.items():
            for store, old in ((self.draft_edits, edit), (self.draft_files, value)):
                if old is MISSING:
                    store.pop(key, None)
                else:
                    store[key] = old
        del self.drafts[entry.drafts:]
        self.history.pop()
        if not self.drafts:
            self._drop_drafts()
        self.target = None
        self.target_changed.emit()
        self.window.toast(f'Undid “{entry.label}”.', 'info')
        self.ensure_target()
        self._notify()

    def _project_saved(self, _path):
        if self.has_drafts():       # (Save applies them first: main_window.flush_pages)
            return
        for tab in self.tabs.values():
            tab.on_saved()
