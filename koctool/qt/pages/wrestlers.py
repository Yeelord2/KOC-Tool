"""Wrestler Editor: profiles, appearance, skills, parameters, moves, COM logic,
voices and availability for King of Colosseum II, Red and Green.

Drafts are field-level changes keyed by a stable identity
``(file, roster, costume, duplicate)``; Apply re-opens the records and replays them
(see ``wrestler_data``). Roster changes (create, copy, attire, import, delete) are
immediate project operations that run on a clean model.
"""
import copy

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget

from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages import wrestler_data as data
from koctool.qt.pages.wrestler_preview import PreviewPanel
from koctool.qt.pages.wrestler_roster import RosterPanel
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING, TAB_MARGINS, SlotButtons, TabStrip
from koctool.qt.tasks import run_task
from koctool.qt.widgets import AVAILABILITY_TEXT, Card, EmptyState, IconBadge, button, label, set_icon, tool_button

GAME_NAMES = {'SLPM_656.02': 'King of Colosseum II', 'SLPM_651.76': 'King of Colosseum · Red',
              'SLPM_652.06': 'King of Colosseum · Green'}
_MISSING = object()


class WrestlersPage(EditorPage):
    unsupported_text = 'The Wrestler Editor supports King of Colosseum II, Red and Green.'

    def __init__(self, window):
        self.drafts = {}
        self.current = None           # identity (file, roster, costume, duplicate)
        self.row = None
        self.work = None              # wrestler_data.Working for the current identity
        self.base_profile = {}
        self.base_details = {}
        self.base_fields = ()
        self.fields_by_key = {}
        self.base_selection = None
        self.selection_error = ''
        self.defaults = None          # (profile, details, selection) ISO defaults
        self.pending_select = None
        self.pending_field = None
        self.after_populate = []
        self.asset_cache = data.AssetCache()
        self.tab_dirty = set()
        self._populating = False
        self.availability_flags = {}  # (file, roster) -> (flag ref, stored value), for the roster badges
        self._availability_task = None
        self._name_clipboard = None
        super().__init__(window)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(90)
        self.preview_timer.timeout.connect(self._preview_now)

    # ------------------------------------------------------------------ layout
    def build(self, body):
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(FRAME_GAP)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split)
        self.roster = RosterPanel(self)
        self.roster.setMinimumWidth(330)        # name, ID and availability badge
        self.roster.selected.connect(self.select_wrestler)
        self.new_button = button('New wrestler', 'user-plus', clicked=lambda: self.open_add('create'),
                                 tooltip='Create a separate normal-roster wrestler from a starter wrestler')
        self.roster.actions.addWidget(self.new_button, 1)
        from koctool.qt.pages.duplicate_audio import open_duplicates
        self.duplicates_button = button('Duplicate audio…', clicked=lambda: open_duplicates(self))
        self.toolbar_left.addWidget(self.duplicates_button)
        self.toolbar_left.addWidget(button('Project health check…', clicked=self.window.check_project_health))
        self.split.addWidget(self.roster)

        detail = QWidget()
        column = QVBoxLayout(detail)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(self._build_header())
        self.error_banner = label('', 'error', wrap=True)
        self.error_banner.setVisible(False)
        column.addWidget(self.error_banner)
        self.tabs = TabStrip(self)
        self.tabs.currentChanged.connect(self._tab_changed)
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        tab_row.addWidget(self.tabs.bar)
        from koctool.qt.pages.wrestler_borrow_dialog import open_from_wrestler
        self.from_wrestler = button('From other wrestler…', 'copy', clicked=lambda: open_from_wrestler(self),
                                    tooltip='Use selected data from any KOC2 wrestler or sample in this attire')
        tab_row.addWidget(self.from_wrestler)
        tab_row.addStretch(1)
        # Keep availability at the right edge, separate from data-copy actions.
        from koctool.qt.pages.wrestler_widgets import AvailabilityButton
        self.availability = AvailabilityButton()
        self.availability.clicked.connect(self.open_availability)
        tab_row.addWidget(self.availability)
        self.availability_popup = None
        # (the preview shows on every tab that has one: no show / hide button, the user, 2026-10-20)
        column.addLayout(tab_row)
        self.inner = QSplitter(Qt.Orientation.Horizontal)
        self.inner.setHandleWidth(FRAME_GAP)
        self.inner.setChildrenCollapsible(False)
        self.inner.addWidget(self.tabs.stack)
        self.preview_card = Card(padding=FRAME_PADDING, spacing=8)
        self.preview = PreviewPanel(self)
        self.preview_card.add(self.preview)
        self.preview_card.setMinimumWidth(280)
        # Same top / bottom margins as the tabs' own content, so the preview's top lines up with their first card.
        self.preview_holder = QWidget()
        holder = QVBoxLayout(self.preview_holder)
        holder.setContentsMargins(0, TAB_MARGINS[1], 0, TAB_MARGINS[3])
        holder.addWidget(self.preview_card)
        self.inner.addWidget(self.preview_holder)
        self.inner.setStretchFactor(0, 3)
        self.inner.setStretchFactor(1, 2)
        self.inner.setSizes([700, 380])
        self.detail_stack = QStackedWidget()
        self.detail_stack.addWidget(self.inner)
        self.no_selection = EmptyState('users', 'Select a Wrestler', 'Choose a wrestler from the roster.')
        self.detail_stack.addWidget(self.no_selection)
        column.addWidget(self.detail_stack, 1)
        self.split.addWidget(detail)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([340, 1100])
        self.tab_pages = []

        self.import_moveset_button = button('Import moveset…', clicked=lambda: self.current_tab().import_moveset())
        self.export_moveset_button = button('Export moveset…', clicked=lambda: self.current_tab().export_moveset())
        index = self.toolbar.indexOf(self.revert_button)
        self.toolbar.insertWidget(index, self.import_moveset_button)
        self.toolbar.insertWidget(index + 1, self.export_moveset_button)
        from koctool.qt.pages.wrestler_file_dialog import import_edit, export_edit
        self.import_edit_button = button('Import wrestler…', clicked=lambda: import_edit(self),
                                         tooltip='Import a complete .kocedit file into a new or existing roster slot')
        self.export_edit_button = button('Export wrestler…', clicked=lambda: export_edit(self),
                                         tooltip='Export this wrestler with all attires to a .kocedit file')
        self.toolbar.insertWidget(index + 2, self.import_edit_button)
        self.toolbar.insertWidget(index + 3, self.export_edit_button)
        self.stack.currentChanged.connect(self._update_moveset_buttons)
        self._update_moveset_buttons()

    def _build_header(self):
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.roster_toggle = tool_button('chevron-left', 'Hide the roster (more room for the editor)',
                                         self._toggle_roster)
        row.addWidget(self.roster_toggle)
        self.badge = IconBadge('user', None, 42)
        row.addWidget(self.badge)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        from koctool.qt.preview import ElidedLabel
        self.name_label = ElidedLabel('', 'h2')
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.subtitle = ElidedLabel('', 'muted')
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        titles.addWidget(self.name_label)
        sub_row = QHBoxLayout()
        sub_row.setSpacing(8)
        sub_row.addWidget(self.subtitle, 1)
        titles.addLayout(sub_row)
        row.addLayout(titles, 1)
        # (this wrestler's Edited badge is the page's, left of Apply Changes: edited_state)
        self.attire_label = label('TYPE', 'section')
        self.attire_label.setToolTip('Each attire has its own appearance, profile and moves. Use + to add one.')
        row.addWidget(self.attire_label)
        self.attires = SlotButtons(8)
        self.attires.changed.connect(self._attire_changed)
        self.attires.add.connect(lambda: self.open_add('attire'))
        row.addWidget(self.attires)
        self.copy_button = button('Copy To', 'copy', clicked=lambda: self.open_add('copy'),
                                  tooltip='Add a copy of this wrestler (all attires) to the normal roster')
        self.copy_button.setFixedWidth(max(98, self.copy_button.fontMetrics().horizontalAdvance('Copy To') + 54))
        row.addWidget(self.copy_button)
        self.more = button('More…', tooltip='More actions')   # (a menu button as the others; the user: "More...")
        self.more_menu = QMenu(self.more)
        from koctool.qt.pages.wrestler_names import copy_names, paste_names
        self.action_copy_names = self.more_menu.addAction('Copy names, nicknames and finisher name', lambda: copy_names(self))
        self.action_paste_names = self.more_menu.addAction('Paste names, nicknames and finisher name to this attire',
                                                         lambda: paste_names(self))
        self.action_paste_attires = self.more_menu.addAction('Paste names, nicknames and finisher names to attires…',
                                                          lambda: paste_names(self, multiple=True))
        from koctool.qt.pages.entrance_soundcheck import open_soundcheck
        self.action_soundcheck = self.more_menu.addAction('Entrance soundcheck…', lambda: open_soundcheck(self))
        from koctool.qt.pages.wrestler_swap_dialog import open_swap
        self.action_swap_attires = self.more_menu.addAction('Swap attires…', lambda: open_swap(self))
        self.more_menu.addSeparator()
        from koctool.qt.pages.wrestler_file_dialog import import_edit, export_edit
        self.action_import_edit = self.more_menu.addAction('Import wrestler…', lambda: import_edit(self))
        self.action_export_edit = self.more_menu.addAction('Export wrestler…', lambda: export_edit(self))
        self.more_menu.addSeparator()
        from koctool.qt.pages.moveset_import_dialog import open_import
        self.action_import_moveset = self.more_menu.addAction('Import KOC1 moveset…', lambda: open_import(self))
        from koctool.qt.pages.wrestler_data_import_dialog import open_import as import_full_data
        self.action_import_wrestler_data = self.more_menu.addAction('Import KOC1 wrestler data…', lambda: import_full_data(self))
        from koctool.qt.pages.wrestler_import_update import open_update
        self.action_update_import = self.more_menu.addAction('Update existing import…', lambda: open_update(self))
        self.more_menu.addSeparator()
        # Moves tab: add a move to the selected slot's native move list (when the list can grow).
        self.action_move_group = self.more_menu.addAction('Add move to this move list…', self._add_to_move_group)
        self.action_move_group.setVisible(False)
        self.more_menu.addSeparator()
        self.action_reset_tab = self.more_menu.addAction('Reset this tab to game defaults', self.reset_tab)
        self.action_reset = self.more_menu.addAction('Reset this attire to game defaults', self.reset_all)
        self.action_files = self.more_menu.addAction('Show record in Hex Editor', self.open_hex)
        self.more_menu.addSeparator()
        self.action_delete_attire = self.more_menu.addAction('Delete attire…', self.delete_attire)
        self.action_delete = self.more_menu.addAction('Delete wrestler…', self.delete_wrestler)
        self.more.setMenu(self.more_menu)
        self.more_menu.aboutToShow.connect(self._update_actions)
        row.addWidget(self.more)
        card.body.addLayout(row)
        self.header_card = card
        return card

    # Red / Green follow their own edit menu: ネームエントリー, レスラーメイク, スキルエディット (profile and skills in
    # one list, in the game's order), パラメータエディット, 技装備エディット, COMロジック. Tab title -> caption key.
    LEGACY_TAB_KEYS = {'Name Entry': 'Name Entry', 'Appearance': 'Wrestler Make', 'Skill Edit': 'Skill Edit',
                       'Parameters': 'Parameter Edit', 'Moves': 'Move Edit', 'COM Logic': 'COM Logic'}

    def _ensure_tabs(self):
        layout = 'legacy' if self.model is not None and not self.model.modern else 'modern'
        if self.tab_pages and getattr(self, 'tab_layout', None) == layout:
            return
        from koctool.qt.pages.wrestler_appearance_tab import AppearanceTab
        from koctool.qt.pages.wrestler_forms import (LegacySkillTab, NameEntryTab, ParametersTab, ProfileTab,
                                                     SkillsTab)
        from koctool.qt.pages.wrestler_logic_tab import LegacyLogicTab, LogicTab
        from koctool.qt.pages.wrestler_moves_tab import MovesTab
        if self.tab_pages:
            for tab in self.tab_pages:
                if hasattr(tab, 'shutdown'):
                    tab.shutdown()
            self.tabs.clear()
            self.tab_pages = []
        self.tab_layout = layout
        # KOC II: voices on Profile, the entrance sounds on Appearance › Entrance. Availability opens from the
        # badge after the tabs (every game).
        classes = ((NameEntryTab, AppearanceTab, LegacySkillTab, ParametersTab, MovesTab, LegacyLogicTab)
                   if layout == 'legacy' else (ProfileTab, AppearanceTab, SkillsTab, ParametersTab, MovesTab, LogicTab))
        for cls in classes:
            tab = cls(self)
            self.tab_pages.append(tab)
            self.tabs.addTab(tab, tab.title.replace('&', '&&'))
        self.tab_dirty = set(range(len(self.tab_pages)))
        self._update_availability_badge()

    def header_subtitle(self):
        s = self.session
        if not s.is_open:
            return self.subtitle_text()
        return f'{GAME_NAMES.get(s.serial, s.game_title)} · profiles, appearance, moves, COM logic and availability'

    @staticmethod
    def subtitle_text():
        return 'Profiles, moves, logic, appearance and availability'

    # ------------------------------------------------------------ lifecycle
    def on_show(self, **kwargs):
        target = kwargs.get('wrestler')
        if target is not None:
            self.pending_select = tuple(target)
            self.pending_field = kwargs.get('wrestler_field')
        super().on_show(**kwargs)
        if target is not None and self.model is not None and not self.busy:
            self._apply_pending_select()

    def on_hide(self):
        self.preview.pause()
        from koctool.qt.audio import stop_all
        sounds = getattr(self, '_sounds', None)
        if sounds is not None:
            sounds.stop()
        stop_all()

    def refresh_buttons(self):
        super().refresh_buttons()
        if getattr(self, 'more_menu', None) is not None:
            self._update_actions()      # New wrestler / Import follow the busy state too

    def on_project_opened(self):
        super().on_project_opened()
        self.asset_cache.clear()
        self.current = None
        self.preview.reset_caches()
        self._update_moveset_buttons()

    def on_project_closed(self):
        super().on_project_closed()
        self.asset_cache.clear()
        self.preview.cancel()
        self.preview.reset_caches()
        self.current = None
        self.row = None
        self._update_moveset_buttons()

    def shutdown(self):
        super().shutdown()
        self.preview.shutdown()
        for tab in self.tab_pages:
            if hasattr(tab, 'shutdown'):
                tab.shutdown()
        dialog = getattr(self, '_move_group_dialog', None)
        if dialog is not None:
            dialog.dispose()

    # ------------------------------------------------------- EditorPage API
    def load(self, context):
        return data.open_model(context, self.asset_cache)

    def populate(self, model):
        self._ensure_tabs()
        self._load_captions(model)
        self._populating = True
        try:
            self.preview.reset_caches()
            target = self.pending_select or self.current
            self.pending_select = None
            self.roster.load(model)
            identity = self._resolve(model, target)
            if identity is None:
                first = next((m for g in model.groups for m in g.members if m.rows), None)
                identity = model.identity(first.rows[0]) if first else None
            self.current = None
            if identity is not None:
                self._select(identity, force=True)
                if self.pending_field:
                    self.roster.select(identity[:2], emit=False)
                    self._show_pending_field()
            else:
                self.pending_field = None
                self.detail_stack.setCurrentWidget(self.no_selection)
        finally:
            self._populating = False
        self._load_availability(model)
        callbacks, self.after_populate = self.after_populate, []
        for callback in callbacks:
            QTimer.singleShot(0, callback)

    # ------------------------------------------------------------ captions
    def _load_captions(self, model):
        """The game's own captions (KOC II's, or Red / Green's edit screens'), read from its caption textures
        (model.game_captions): at once for the original textures or content read before, else in the background
        (the original game's captions are shown meanwhile)."""
        from koctool.model import game_captions
        from koctool.qt.pages import game_labels
        serial = self.session.serial if model.modern is False else None
        args = (model.iso, model.edits, model.files)
        try:
            known = game_captions.cached(*args, serial)
        except Exception:                       # unreadable textures: keep the original captions
            known = None
        game_labels.set_captions(known, serial)
        self._label_tabs()
        if known is not None:
            return

        def work(context):
            return game_captions.read(*args, cancelled=context.cancelled, progress=context.progress, serial=serial)

        def done(groups):
            if self.model is not model or not groups:
                return
            before = game_labels.generation
            game_labels.set_captions(groups, serial)
            self._label_tabs()
            if game_labels.generation != before and self.tab_pages:
                self.tab_dirty = set(range(len(self.tab_pages)))
                if self.row is not None:
                    self._load_tab(self.tabs.currentIndex())

        # The reading shows in the status bar (it can take a while for a translated disc).
        def progress(message, percent):
            if self.model is model:
                self.window.show_task(message, percent)
        run_task(work, done=done, failed=lambda exc: None, progress=progress,
                 finished=lambda: self.window.show_task(None))

    def _label_tabs(self):
        """The tabs: the game's edit-menu captions (read from the game) with the English on hover. Letters
        show full width in every game, as KOC II's captions are (ＣＯＭロジック, not COMロジック)."""
        from koctool.model.edit_text import fullwidth_name
        from koctool.qt.pages import game_labels
        modern = self.model is not None and self.model.modern
        for index, tab in enumerate(self.tab_pages):
            key = tab.title if modern else self.LEGACY_TAB_KEYS.get(tab.title, tab.title)
            text, tip = game_labels.tab(key, modern)
            if not text.isascii():
                text = fullwidth_name(text)
            self.tabs.bar.setTabText(index, text.replace('&', '&&'))
            self.tabs.bar.setTabToolTip(index, tip or '')
        self.tabs.fix_widths()

    # ------------------------------------------------------------ availability
    def _load_availability(self, model):
        """Read every wrestler's availability flag in the background for the roster badges."""
        if self._availability_task is not None:
            self._availability_task.cancel()
        self.availability_flags = {}
        self.roster.set_availability({})
        self._update_availability_badge()

        def work(context):
            return data.availability_map(model, context.cancelled)

        def done(flags):
            if self.model is model:
                self.availability_flags = flags
                self.refresh_availability()
        self._availability_task = run_task(work, done=done, failed=lambda exc: None)

    def availability_state(self, key):
        """Availability of wrestler ``key`` including drafts: 1 available, -1 unlockable, 0 hidden (or None)."""
        flag = self.availability_flags.get(tuple(key))
        if flag is None or self.model is None:
            return None
        ref, stored = flag
        value = self.drafts.get(((key[0], key[1], 0, 0), 'availability', ref), stored)
        return data.availability_state(value, self.model.modern)

    def refresh_availability(self):
        if self.model is None:
            return
        self.roster.set_availability({key: self.availability_state(key) for key in self.availability_flags})
        self._update_availability_badge()

    def _update_availability_badge(self):
        key = self.wrestler_key()
        state = self.availability_state(key) if key is not None else None
        self.availability.set_state(state)
        self.availability.setToolTip('Roster availability' + (
            f': {AVAILABILITY_TEXT[state]}' if state in AVAILABILITY_TEXT else '') + ' (click to change it)')
        self.availability.setEnabled(key is not None)
        if self.availability_popup is not None:
            self.availability_popup.refresh()

    def open_availability(self):
        """The availability popup under the badge."""
        if self.current is None or self.model is None:
            return
        from koctool.qt.pages.wrestler_forms import AvailabilityPopup
        if self.availability_popup is None:
            self.availability_popup = AvailabilityPopup(self, self.availability)
        self.availability_popup.open_at(self.availability)

    def pending(self):
        return dict(self.drafts)

    def commit_editors(self):
        """Names and numbers still being typed become drafts before Apply / Save / Build."""
        from PyQt6.QtWidgets import QAbstractSpinBox, QApplication, QLineEdit
        widget = QApplication.focusWidget()
        if widget is None or not self.isAncestorOf(widget):
            return True
        spin = widget
        while spin is not None and not isinstance(spin, QAbstractSpinBox) and spin is not self:
            spin = spin.parentWidget()
        if isinstance(spin, QAbstractSpinBox):
            spin.interpretText()
        elif isinstance(widget, QLineEdit) and not widget.isReadOnly() and widget.isModified():
            widget.editingFinished.emit()
            widget.setModified(False)
        return True

    def stage(self, model, drafts):
        return data.stage(model, drafts)

    def discard(self):
        self.drafts.clear()
        self.roster.set_marked(())
        self._update_edited_mark()

    # --------------------------------------------------------- selection
    def _resolve(self, model, target):
        """Accept (file, roster), (file, roster, costume) or a full identity."""
        if target is None:
            return None
        target = tuple(target)
        if len(target) == 4 and model.row(target) is not None:
            return target
        if len(target) >= 2:
            rows = model.attires(target[:2])
            if not rows and len(target) == 2 and isinstance(target[1], int) and target[1] > 0:
                # A deleted wrestler: select the one before it.
                return self._resolve(model, (target[0], target[1] - 1))
            if not rows:
                return None
            costume = target[2] if len(target) >= 3 else None
            row = next((r for r in rows if r.appearance.costume == costume), rows[0])
            return model.identity(row)
        return None

    def _apply_pending_select(self):
        target, self.pending_select = self.pending_select, None
        identity = self._resolve(self.model, target)
        if identity is None:
            if target is not None:
                self.toast('This wrestler has no editable appearance on the loaded disc.', 'warning')
            self.pending_field = None
            return
        self._select(identity)
        # Asked for from another page: shown in the roster even if they were already open and the roster was
        # on another database.
        self.roster.select(identity[:2], emit=False)
        self._show_pending_field()

    def _show_pending_field(self):
        field, self.pending_field = self.pending_field, None
        entrance = bool(field and field.startswith('entrance.'))
        self.tabs.setCurrentIndex(1 if entrance else 0)
        tab = self.current_tab()
        if entrance:
            index = len(tab.page_specs()) - 1
            tab.pages.set_current(index)
            tab._page_changed(index)
            target = tab.detail_rows.get(field)
            if target:
                self._scroll_to_field(tab.stack.currentWidget(), target['row'])
        elif field:
            for binding in getattr(tab, 'bindings', ()):
                if any(key == field for _, key, _, _ in binding.entries):
                    self._scroll_to_field(tab.scroll, binding.row)
                    break

    @staticmethod
    def _scroll_to_field(scroll, row):
        QTimer.singleShot(0, lambda: scroll.ensureWidgetVisible(row, 10, 20))

    def wrestler_key(self):
        return self.current[:2] if self.current else None

    def select_wrestler(self, key):
        if self.model is None:
            return
        identity = self._resolve(self.model, key)
        if identity is not None and identity[:2] != (self.current or ())[:2]:
            self._select(identity)

    def _attire_changed(self, index):
        if self.model is None or self.current is None:
            return
        rows = self.model.attires(self.current[:2])
        if 0 <= index < len(rows):
            identity = self.model.identity(rows[index])
            if identity != self.current:
                self._select(identity)

    def _select(self, identity, *, force=False):
        model = self.model
        row = model.row(identity) if model else None
        if row is None:
            return
        if identity == self.current and not force:
            return
        self.preview.cancel()
        from koctool.qt.audio import stop_all
        stop_all()
        self.current, self.row = identity, row
        records = model.records
        self.base_profile = records.profile(row)
        self.base_details = records.details.read(row)
        self.base_fields = records.details.fields(row)
        try:
            self.base_selection = records.selection(row)
            self.selection_error = ''
        except (ValueError, IndexError, StopIteration, KeyError) as exc:
            self.base_selection = None
            self.selection_error = ('This appearance uses parts unavailable on the loaded disc: ' + str(exc))
        self.defaults = data.default_values(model, identity)
        self._recompute()
        self.detail_stack.setCurrentWidget(self.inner)
        self._update_header()
        # A reload (force) leaves the roster on the database the user is browsing.
        self.roster.select(identity[:2], emit=False, switch=not force)
        self.tab_dirty = set(range(len(self.tab_pages)))
        self._load_tab(self.tabs.currentIndex())
        self._update_preview_visibility()
        self.request_preview()

    def _recompute(self):
        self.work = data.working(self.model, self.current, self.drafts, base_fields=self.base_fields)
        self.fields_by_key = {f.key: f for f in self.work.fields}
        message = self.work.error or ''
        self.error_banner.setText(('⚠  ' + message + '  — fix this before applying.') if message else '')
        self.error_banner.setVisible(bool(message))

    def _update_header(self):
        if self.row is None:
            return
        model, row = self.model, self.row
        records = model.records
        profile = self.work.profile
        name = self.display_name()
        self.name_label.setText(name)
        stables = records.stable_names(row)
        try:
            stable = int(profile.get('stable', row.stable))
        except (TypeError, ValueError):
            stable = row.stable
        promotion = stables[stable] if 0 <= stable < len(stables) else f'Promotion {stable}'
        nickname = str(profile.get('nickname', '')).strip()
        bits = [b for b in (nickname, promotion, f'ID {row.appearance.roster:04X}') if b]
        self.subtitle.setText('  ·  '.join(bits))
        # The name, the nickname and the promotion with their English on hover, then where the record is (the user,
        # 2026-10-24: "Need hovers all working here").
        from koctool.model.caption_english import describe, with_english
        self.name_label.setToolTip(with_english(name))
        self.badge.setToolTip(self.name_label.toolTip())
        english = [f'{b} — {describe(b)}' if describe(b) and describe(b) != b else b for b in bits]
        self.subtitle.setToolTip('\n'.join(english) + f'\n{row.section} · {model.assets.text.archive} · '
                                 f'file{row.appearance.file} · record offset 0x{row.name_offset:X}')
        self._update_availability_badge()
        self.roster.rename(self.current[:2], self._roster_name())
        self._update_edited_mark()
        self._update_actions()

    def can_add_attire(self):
        """(allowed, why not). KOC II normal-roster wrestlers hold up to eight attires; every other record's attire
        count is fixed (samples, mode rosters and templates; Red / Green always store four)."""
        model, row = self.model, self.row
        if model is None or row is None:
            return False, ''
        if not model.modern:
            return False, 'Red and Green store a fixed set of attires per wrestler.'
        if row.appearance.file != 2000:
            return False, ('Only normal-roster wrestlers can get another attire. Copy this one to the normal '
                           'roster first.')
        from koctool.model.attire_slots import count
        roster = model.assets.text.read(2000)
        n = count(roster[row.descriptor:row.descriptor+64])
        if n >= 8:
            return False, 'This wrestler already has eight attires.'
        return True, ''

    def _update_attires(self):
        model = self.model
        rows = model.attires(self.current[:2])
        labels = [f'{r.appearance.costume}' for r in rows]
        index = next((i for i, r in enumerate(rows) if model.identity(r) == self.current), 0)
        extended = model.modern and self.current[0] == 2000
        for i, widget in enumerate(self.attires.buttons):
            widget.setVisible(i < 4 or extended or i < len(rows))
        allowed, reason = self.can_add_attire()
        # Highlights, like every other edit: yellow for an attire with edits not applied yet, the applied tint
        # for one this project added (it is not on the disc).
        own = len(rows)
        if model.modern and rows:
            from koctool.model.wrestler_deletions import original_attires
            own = original_attires(model.assets, rows[0].appearance.file, rows[0].appearance.roster)
        edited = {key[0] for key in self.drafts}
        states = ['changed' if model.identity(r) in edited else 'applied' if n >= own else ''
                  for n, r in enumerate(rows)]
        self.attires.set_slots(labels, index, can_add=allowed and not self.busy, states=states, tips=(
            'A type (attire record) of this wrestler. Each type stores its own profile, appearance, moves and '
            'COM logic.', 'Add an attire, copied from the one shown', reason or 'No attire can be added here.'))

    def _update_edited_mark(self):
        self.refresh_badge()

    EDITED_ITEM = 'This wrestler'

    def edited_state(self):
        """The wrestler shown: yellow while it has edits not applied (as its roster row), green once the project has
        it changed from the disc (an attire or wrestler the project added, or any profile / detail value)."""
        if not self.current or self.row is None:
            return super().edited_state()
        if self.current[:2] in self.roster.marked:
            return 'changed'
        if self.defaults is None:
            original = self.model.ensure_original()
            return 'applied' if original is not None and self.model.original_row(self.current) is None else ''
        profile, details, _ = self.defaults
        differs = (any(str(self.base_profile.get(k)) != str(v) for k, v in profile.items()) or
                   any(str(self.base_details.get(k)) != str(v) for k, v in details.items()))
        return 'applied' if differs else ''

    def display_name(self):
        if self.row is None:
            return ''
        from koctool.model.edit_presets import wrestler_name
        profile = self.work.profile
        details = self.work.details
        if self.row.appearance.menu_index is not None:
            try:
                flags = {k: details[k] for k in ('profile.flip_name', 'profile.separator') if k in details}
                return self.model.records.template_name(self.row, profile, flags)
            except (ValueError, KeyError):
                pass
        try:
            flip = int(details.get('profile.flip_name', 0))
            separator = int(details.get('profile.separator', 0))
        except (TypeError, ValueError):
            flip, separator = 0, 0
        return wrestler_name(str(profile.get('first', '')).strip(), str(profile.get('last', '')).strip(),
                             flip, separator) or self.row.appearance.name

    def _roster_name(self):
        rows = self.model.attires(self.current[:2])
        if rows and self.model.identity(rows[0]) == self.current:
            return self.display_name()
        member = self.model.wrestlers.get(self.current[:2])
        return member.name if member else self.display_name()

    # ------------------------------------------------------------- tabs
    def _update_moveset_buttons(self, *_):
        tab = self.current_tab()
        visible = (self.model is not None and self.current is not None and self.work is not None
                   and self.stack.currentWidget() is self.body and getattr(tab, 'preview', None) == 'move')
        for action in (self.import_moveset_button, self.export_moveset_button):
            action.setVisible(visible)
            action.setEnabled(visible and not self.busy)

        # Reuse the same toolbar space as the two moveset-only actions.
        show_edit = (self.model is not None and self.stack.currentWidget() is self.body and not visible)
        for action in (self.import_edit_button, self.export_edit_button):
            action.setVisible(show_edit)
            action.setEnabled(show_edit and not self.busy and
                              (action is self.import_edit_button or self.current is not None))

    def _tab_changed(self, index):
        self._load_tab(index)
        self._update_moveset_buttons()
        self._update_preview_visibility()
        if self.current is not None:
            tab = self.tab_pages[index] if 0 <= index < len(self.tab_pages) else None
            if tab is not None and getattr(tab, 'preview', False) and tab.preview != 'move':
                self.request_preview()
            elif tab is not None and tab.preview == 'move':
                tab.preview_focused()

    def _load_tab(self, index):
        if self.current is None or not 0 <= index < len(self.tab_pages):
            return
        tab = self.tab_pages[index]
        if index in self.tab_dirty:
            self.tab_dirty.discard(index)
            tab.load()
        else:
            tab.refresh()

    def _update_preview_visibility(self):
        index = self.tabs.currentIndex()
        tab = self.tab_pages[index] if 0 <= index < len(self.tab_pages) else None
        visible = bool(tab is not None and getattr(tab, 'preview', False))
        self.preview_holder.setVisible(visible)
        if not visible:
            self.preview.pause()

    def preview_visible(self):
        return self.preview_holder.isVisibleTo(self) and not self.preview_holder.isHidden()

    def _toggle_roster(self):
        visible = not self.roster.isVisible()
        self.roster.setVisible(visible)
        set_icon(self.roster_toggle, 'chevron-left' if visible else 'chevron-right')
        self.roster_toggle.setToolTip('Hide the roster (more room for the editor)' if visible else 'Show the roster')

    def current_tab(self):
        index = self.tabs.currentIndex()
        return self.tab_pages[index] if 0 <= index < len(self.tab_pages) else None

    def refresh_tabs(self):
        """Other tabs refresh when they are shown (``_load_tab``)."""
        tab = self.current_tab()
        if tab is not None and self.tabs.currentIndex() not in self.tab_dirty:
            tab.refresh()
        self._update_header()

    # ---------------------------------------------------------- values
    @property
    def records(self):
        return self.model.records

    @property
    def details(self):
        return self.model.records.details

    @property
    def modern(self):
        return self.model is not None and self.model.modern

    def field(self, key):
        return self.fields_by_key.get(key)

    def value(self, kind, key):
        if kind == 'profile':
            return self.work.profile.get(key)
        if kind == 'detail':
            return self.work.details.get(key)
        if kind == 'availability':
            return self.drafts.get((self.availability_identity(), 'availability', key))
        raise KeyError(kind)

    def base_value(self, kind, key):
        if kind == 'profile':
            return self.base_profile.get(key)
        return self.base_details.get(key)

    def default_value(self, kind, key):
        if self.defaults is None:
            return None
        profile, details, _ = self.defaults
        return (profile if kind == 'profile' else details).get(key)

    def state_of(self, kind, key):
        """(paint state, resettable) of a field for FieldRow.set_state."""
        if self.work is None:
            return '', False
        current, base, default = self.value(kind, key), self.base_value(kind, key), self.default_value(kind, key)
        changed = str(current) != str(base)
        applied = default is not None and str(base) != str(default)
        resettable = default is not None and str(current) != str(default)
        return ('changed' if changed else 'applied' if applied else ''), resettable

    def set_values(self, kind, values, *, strict=True):
        """Record drafts for the current wrestler. Returns False when rejected (reverted)."""
        if self.current is None or self.model is None or self._populating:
            return False
        identity = self.current
        previous = {}
        for key, value in values.items():
            draft_key = (identity, kind, key)
            previous[draft_key] = self.drafts.get(draft_key, _MISSING)
            if str(value) == str(self.base_value(kind, key)):
                self.drafts.pop(draft_key, None)
            else:
                self.drafts[draft_key] = value
            if kind == 'profile':
                self.drafts.pop((identity, 'restore', key), None)
        self._recompute()
        if strict and kind == 'detail' and self.work.detail_error:
            detail_error = self.work.detail_error
            for draft_key, value in previous.items():
                if value is _MISSING:
                    self.drafts.pop(draft_key, None)
                else:
                    self.drafts[draft_key] = value
            self._recompute()
            self.window.toast(detail_error, 'warning')
            self._after_change()
            return False
        self._after_change()
        return True

    def _after_change(self):
        self.roster.set_marked({ident[:2] for (ident, _, _) in self.drafts})
        self._update_edited_mark()
        self.changed()
        self.refresh_tabs()
        self.refresh_availability()

    def restore_profile(self, key, value):
        """Reset a profile text field to its default bytes (no full-width conversion)."""
        identity = self.current
        self.set_values('profile', {key: value}, strict=False)
        if (identity, 'profile', key) in self.drafts:
            self.drafts[(identity, 'restore', key)] = True
            self._recompute()

    def reset_field(self, kind, key):
        default = self.default_value(kind, key)
        if default is None:
            return
        if kind == 'profile' and key in ('first', 'last', 'nickname', 'nickname2', 'finisher'):
            self.restore_profile(key, default)
        else:
            self.set_values(kind, {key: default}, strict=False)

    # ----------------------------------------------------- appearance state
    def selection(self):
        if self.work is not None and self.work.selection is not None:
            return self.work.selection
        return self.base_selection

    def set_selection(self, state):
        identity = self.current
        key = (identity, 'appearance', None)
        if data.selection_equal(state, self.base_selection):
            self.drafts.pop(key, None)
        else:
            self.drafts[key] = copy.deepcopy(state)
        self._recompute()
        self._after_change()
        self.request_preview()

    def default_selection(self):
        return self.defaults[2] if self.defaults else None

    # ------------------------------------------------------------ preview
    def request_preview(self, force=False):
        if self.current is None:
            return
        tab = self.current_tab()
        if tab is None or not getattr(tab, 'preview', False) or tab.preview == 'move':
            return
        self.preview_timer.start()

    def entrance_preview(self):
        tab = self.current_tab()
        return bool(tab is not None and getattr(tab, 'entrance_active', lambda: False)())

    def _preview_now(self):
        if self.current is None or self.model is None:
            return
        tab = self.current_tab()
        if tab is None or not getattr(tab, 'preview', False) or tab.preview == 'move':
            return
        selection = self.selection()
        if selection is None:
            self.preview.show_message('Preview Unavailable', self.selection_error)
            return
        entrance = self.entrance_preview()
        state = data.preview_state(self.model, selection, self.work.details, entrance=entrance)
        from koctool.model.expanded_assets import head_sources
        head = state.entrance_head if entrance else state.head
        if head not in head_sources(self.model.assets):
            self.preview.show_message('Head Unavailable', 'The saved head is unavailable on this disc. '
                                                          'Choose a head in Appearance.')
            return
        self.preview.show_appearance(self.model, state, self.display_name(), entrance=entrance)

    def preview_move(self, index, value, name, *, autoplay=False):
        if self.current is None or self.selection() is None:
            self.preview.show_message('Move Preview Unavailable', self.selection_error or 'No appearance.')
            return
        state = data.preview_state(self.model, self.selection(), self.work.details)
        self.preview.show_move(self.model, state, index, value, self.work.details, name, autoplay=autoplay)

    # ------------------------------------------------------------- actions
    def _commit(self, edits, files):
        # Learn only after the game/project commit succeeds; cancelled drafts
        # and structural copies never become importer preferences.
        model,drafts=self.model,dict(self.drafts)
        super()._commit(edits,files)
        try:
            from koctool.model.koc1_appearance_memory import learn
            count=learn(self.session,model,drafts,edits)
            if count:self.window.toast(f'Remembered KOC1 appearance corrections for {count} attire(s).','success')
            from koctool.model.koc1_move_memory import learn as learn_moves
            count=learn_moves(self.session,model,drafts,edits)
            if count:self.window.toast(f'Remembered KOC1 moveset corrections for {count} attire(s).','success')
        except (OSError,ValueError,KeyError,TypeError) as exc:
            self.window.toast(f'Your game edits were applied, but KOC1 corrections could not be saved: {exc}','warning')

    def _update_actions(self):
        self._update_moveset_buttons()
        model, row = self.model, self.row
        ready = model is not None and row is not None and not self.busy
        self.action_soundcheck.setVisible(bool(model and model.modern))
        self.action_soundcheck.setEnabled(bool(ready and self.work is not None))
        self.action_import_edit.setEnabled(bool(model and not self.busy))
        self.action_export_edit.setEnabled(ready)
        self.action_copy_names.setEnabled(ready)
        self.action_paste_names.setEnabled(ready and self._name_clipboard is not None)
        self.action_paste_attires.setEnabled(ready and self._name_clipboard is not None)
        swap_ok, swap_reason = False, 'Choose a KOC2 normal-roster wrestler with at least two attires.'
        if ready:
            from koctool.model.wrestler_attire_swap import slots
            try:
                count = len(slots(model.assets, row.appearance.file, row.appearance.roster))
                swap_ok = count >= 2
                if not swap_ok: swap_reason = 'This wrestler needs at least two attires to swap.'
            except (ValueError, IndexError, KeyError) as exc:
                swap_reason = str(exc)
        self.action_swap_attires.setEnabled(swap_ok)
        self.action_swap_attires.setToolTip('Exchange two complete attire slots.' if swap_ok else swap_reason)
        self.action_import_moveset.setEnabled(ready and model.modern and row.appearance.file == 2000)
        self.action_import_moveset.setToolTip('Review and preview a Red/Green moveset for this KOC2 normal-roster attire.')
        self.action_import_wrestler_data.setEnabled(ready and model.modern and row.appearance.file == 2000)
        self.action_update_import.setEnabled(self.action_import_wrestler_data.isEnabled())
        self.action_import_wrestler_data.setToolTip('Import profiles, skills, parameters, COM logic and sounds; reuse existing KOC2 parts and flag missing ones.')
        self.from_wrestler.setEnabled(ready and model.modern and row.appearance.file == 2000)
        self.from_wrestler.setToolTip('Copy selected data from any wrestler, including samples, into this attire.'
                                     if ready and model.modern and row.appearance.file == 2000 else
                                     'Choose a KOC2 normal-roster attire as the destination.')
        if model is not None and row is not None and self.current is not None:
            self._update_attires()
        delete_ok, delete_tip = self.can_delete()
        attire, attire_tip = self.deletable_attire() if ready else (0, '')
        self.action_delete_attire.setText(f'Delete attire {attire}…' if attire else 'Delete attire…')
        self.action_delete_attire.setEnabled(bool(attire))
        self.action_delete_attire.setToolTip(attire_tip or f'Delete attire {attire}, which this project added. '
                                             'The game\'s own attires stay.')
        self.copy_button.setEnabled(ready)
        self.action_delete.setEnabled(delete_ok)
        self.action_delete.setToolTip(delete_tip)
        self.action_reset.setEnabled(ready and self.defaults is not None)
        tab = self.current_tab()
        self.action_reset_tab.setEnabled(ready and self.defaults is not None and tab is not None)
        self.action_reset_tab.setText(f'Reset {tab.title} to game defaults' if tab is not None else
                                      'Reset this tab to game defaults')
        group = getattr(tab, 'move_group', None) if ready else None
        self.action_move_group.setVisible(group is not None)
        if group is not None:
            self.action_move_group.setText(f'Add move to {group.label}…')
            self.action_move_group.setEnabled(group.capacity > 0)
            self.action_move_group.setToolTip(
                f'{group.count} moves · {group.capacity:,} more can be added' if group.capacity > 0 else
                group.note or 'Moves cannot be added to this list.')
        self.more_menu.setToolTipsVisible(True)
        self.new_button.setEnabled(model is not None and not self.busy)
        self.duplicates_button.setVisible(self.session.is_koc2)
        self.duplicates_button.setEnabled(model is not None and not self.busy)

    def _add_to_move_group(self):
        tab = self.current_tab()
        if hasattr(tab, 'add_to_group'):
            tab.add_to_group()

    def can_delete(self):
        model, row = self.model, self.row
        if model is None or row is None:
            return False, ''
        from koctool.model.wrestler_deletions import can_delete
        try:
            allowed = can_delete(model.assets, row.appearance.file, row.appearance.roster)
        except (ValueError, IndexError, KeyError):
            allowed = False
        if not allowed:
            return False, ('Only wrestlers added in this project can be deleted. Default wrestlers and '
                           'created-wrestler slots are protected.')
        if not model.modern:
            last = self._last_legacy_id()
            if last is not None and row.appearance.roster != last:
                return False, ('Red/Green: only the most recently added wrestler can be deleted; deleting another '
                               'one would shift the IDs of later added and created wrestlers.')
        return True, 'Delete this added wrestler and all of its attires from the normal roster.'

    def _last_legacy_id(self):
        try:
            from koctool.model.edit_presets import SPECS
            from koctool.model.legacy_wrestler_additions import split
            number = SPECS[self.model.profile][0]
            text = self.model.assets.text
            return len(split(text.read(number), text.read(number + 1))[14]) - 1
        except (ValueError, IndexError, KeyError):
            return None

    def ensure_clean(self, callback, action):
        """Run ``callback`` on a clean, freshly loaded model (applying drafts first if asked)."""
        if self.busy or self.model is None:
            self.toast('Wait for the Wrestler Editor to finish loading.', 'warning')
            return
        self.commit_editors()
        if not self.has_pending():
            callback()
            return
        choice = self.window.ask('Apply Edits First', f'Your wrestler edits must be applied before {action}.\n\n'
                                 'Apply them now and continue?', ('Apply and continue', 'Cancel'))
        if choice != 0:
            return
        self.after_populate.append(callback)

        def applied(ok):
            if not ok and callback in self.after_populate:
                self.after_populate.remove(callback)
        self.apply_async(applied)

    def open_add(self, operation):
        def go():
            from koctool.qt.pages.wrestler_dialogs import AddWrestlerDialog
            AddWrestlerDialog(self, operation).exec()
        self.ensure_clean(go, {'create': 'creating a wrestler', 'copy': 'copying a wrestler',
                               'attire': 'adding an attire'}[operation])

    def deletable_attire(self):
        """(the attire that can be deleted, '') or (0, why not): the last one, when this project added it."""
        model, row = self.model, self.row
        if model is None or row is None:
            return 0, ''
        from koctool.model.wrestler_deletions import deletable_attire
        try:
            return deletable_attire(model.assets, row.appearance.file, row.appearance.roster)
        except (ValueError, IndexError, KeyError) as exc:
            return 0, str(exc)

    def delete_attire(self):
        attire, reason = self.deletable_attire()
        if not attire:
            self.window.error('Delete Attire', reason or 'This attire cannot be deleted.')
            return

        def go():
            from koctool.qt.pages.wrestler_dialogs import confirm_delete_attire
            confirm_delete_attire(self)
        self.ensure_clean(go, 'deleting an attire')

    def delete_wrestler(self):
        allowed, reason = self.can_delete()
        if not allowed:
            self.window.error('Delete Wrestler', reason)
            return

        def go():
            from koctool.qt.pages.wrestler_dialogs import confirm_delete
            confirm_delete(self)
        self.ensure_clean(go, 'deleting a wrestler')

    def run_structural(self, title, operation, message, *, failed=None, progress=None):
        """Run ``operation(model, context) -> (edits, files, target)`` on a clean copy and commit it."""
        if self.busy:
            self.toast('Wait for the current operation to finish.', 'warning')
            return
        snapshot = self.snapshot_session()
        self.busy = True
        self.refresh_buttons()
        self.window.show_task(title)

        def work(context):
            model = self.load(snapshot.bind(context))
            return operation(model, context)

        def done(result):
            edits, files, target = result
            self.pending_select = target
            self.busy = False
            self._commit(edits, files)
            self.window.toast(message(target) if callable(message) else message, 'success')

        def on_failed(exc):
            from concurrent.futures import CancelledError
            if isinstance(exc, CancelledError):
                return
            if failed:
                failed(exc)
            else:
                self.window.error(title, str(exc))

        def finished():
            self.window.show_task(None)
            if self._task is None or self._task.finished:
                self.busy = False
            self.refresh_buttons()
        run_task(work, done=done, failed=on_failed, finished=finished, progress=progress)

    def reset_all(self):
        """Reset the current attire's profile, details and appearance to the game defaults."""
        if self.defaults is None or self.current is None:
            return
        if self.window.ask('Reset Attire', 'Reset every field of this attire (profile, appearance, skills, '
                           'parameters, moves and COM logic) to the game defaults?\n\nThe reset is a draft until '
                           'you apply it.', ('Reset', 'Cancel')) != 0:
            return
        profile, details, selection = self.defaults
        self._reset_keys([k for k in profile if k != 'template'], list(details), selection=True)

    TAB_SECTIONS = {'Skills': ('SKILL',), 'Parameters': ('PARAMETER',), 'Moves': ('MOVES',),
                    'COM Logic': ('COM LOGIC',)}

    def reset_tab(self):
        """The legacy Reset: restore only the fields shown on the current tab."""
        tab = self.current_tab()
        if tab is None or self.defaults is None:
            return
        if tab.title == 'Appearance':
            tab.reset_appearance()
            return
        profile, details = [], []
        names = ('first', 'last', 'nickname', 'nickname2')
        name_details = ('profile.flip_name', 'profile.separator')
        if tab.title == 'Profile':
            profile = [k for k in self.defaults[0] if k not in ('template', 'finisher')]
            details = [f.key for f in self.work.fields if f.section == 'PROFILE']    # includes the voices
        elif tab.title == 'Name Entry':                 # Red / Green: the names and how they are joined
            profile = [k for k in names if k in self.defaults[0]]
            details = [k for k in name_details if self.field(k) is not None]
        elif tab.title == 'Skill Edit':                 # Red / Green: the profile values and the skills
            profile = [k for k in self.defaults[0] if k not in ('template', 'finisher', *names)]
            details = [f.key for f in self.work.fields
                       if f.section in ('PROFILE', 'SKILL') and f.key not in name_details]
        else:
            sections = self.TAB_SECTIONS.get(tab.title, ())
            details = [f.key for f in self.work.fields if f.section in sections]
            if tab.title == 'Moves':
                profile = ['finisher']
        self._reset_keys(profile, details)

    def _reset_keys(self, profile_keys, detail_keys, *, selection=False):
        defaults_profile, defaults_details, default_state = self.defaults
        identity = self.current
        for key in profile_keys:
            if key not in defaults_profile:
                continue
            value = defaults_profile[key]
            if str(value) != str(self.base_profile.get(key)):
                self.drafts[(identity, 'profile', key)] = value
                if key in ('first', 'last', 'nickname', 'nickname2', 'finisher'):
                    self.drafts[(identity, 'restore', key)] = True
            else:
                self.drafts.pop((identity, 'profile', key), None)
                self.drafts.pop((identity, 'restore', key), None)
        for key in detail_keys:
            if key not in defaults_details:
                continue
            value = defaults_details[key]
            if str(value) != str(self.base_details.get(key)):
                self.drafts[(identity, 'detail', key)] = value
            else:
                self.drafts.pop((identity, 'detail', key), None)
        if selection and default_state is not None and self.base_selection is not None:
            state = copy.deepcopy(default_state)
            if data.selection_equal(state, self.base_selection):
                self.drafts.pop((identity, 'appearance', None), None)
            else:
                self.drafts[(identity, 'appearance', None)] = state
        self._recompute()
        self.tab_dirty = set(range(len(self.tab_pages)))
        self._load_tab(self.tabs.currentIndex())
        self._after_change()
        self.request_preview()

    def open_hex(self):
        if self.row is None:
            return
        number = self.row.appearance.file
        try:
            payload = self.model.records.data(self.row)
        except Exception:
            payload = self.model.assets.text.read(number)
        self.window.show_page('hex', data=bytes(payload), name=f'{self.model.assets.text.archive} file{number}',
                              readonly=True, offset=self.row.name_offset)

    def availability_identity(self):
        return (self.current[0], self.current[1], 0, 0) if self.current else None
