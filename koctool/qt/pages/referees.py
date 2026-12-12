"""Referees: appearance (with the live 3D preview), response time and Configuration availability.

The page is laid out and behaves like the Wrestlers page: the roster with ID and availability badges, the
header frame, the game's own tab caption, the availability badge and its popup, the preview frame. Its one
tab holds everything in one frame: the referee as the game's Configuration screen shows them (the picture
of the name and the portrait, at the game's own crop; model.referee_art; both can be changed), the response
time (KOC II) and the parts of the appearance.
"""
import copy
from types import SimpleNamespace

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QHBoxLayout, QMenu, QSplitter, QStackedWidget, QToolButton, QVBoxLayout, QWidget

from koctool.model.edit_presets import Appearance
from koctool.model.referee_records import RefereeRecords
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.referee_widgets import (IMAGES, UNSEEN, UNSEEN_TIP, NameDialog, Notice, RefereeAppearanceTab,
                                              RefereeAvailabilityPopup, RefereePreview, RefereeRoster, referee_key,
                                              referee_state)
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING, TAB_MARGINS, AvailabilityButton, TabStrip
from koctool.qt.tasks import run_task
from koctool.qt.widgets import AVAILABILITY_TEXT, Card, EmptyState, IconBadge, button, label, set_icon, tool_button

GAME_NAMES = {'SLPM_656.02': 'King of Colosseum II', 'SLPM_651.76': 'King of Colosseum · Red',
              'SLPM_652.06': 'King of Colosseum · Green'}
HIDDEN = 0
# Tab title -> the Red / Green edit menu's caption key (KOC II's keys are the titles).
LEGACY_TAB_KEYS = {'Appearance': 'Wrestler Make'}


class RefereesPage(EditorPage):
    def __init__(self, window):
        self.identity = None            # the referee shown
        self.base_selection = None      # its appearance as applied, as the game's default, and with drafts
        self._default_selection = None
        self._selection = None
        self.selection_error = ''
        # The Wrestlers appearance tab asks its page for these; a referee has no profile / detail fields.
        self.work = SimpleNamespace(details={})
        self.base_details = {}
        self.defaults = None
        self.tab_pages = []
        self.tab_dirty = set()
        self.art_drafts = {}            # (texture entry, box) -> the new portrait / name picture there
        # The pickers also offer the other King of Colosseum games' pictures, read from their discs.
        self.other_art = {}             # serial -> (referee names, referee_art.Art) of that game's disc
        self.other_discs = {}           # serial -> the disc image chosen for it in this session
        self.beside = {}                # folder -> {serial: disc image lying in it}
        self.picker_game = None         # the game the picker showed last
        self.name_styles = {}           # (game, name box size) -> how the game letters its names there
        self.name_measures = {}         # game -> how its name pictures are set (referee_art.Measure)
        self._pending_referee = None
        self._populating = False
        self.availability_popup = None
        super().__init__(window)
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(90)
        self.preview_timer.timeout.connect(self._preview_now)

    # ------------------------------------------------------------------ layout
    def build(self, body):
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last edit')
        self.toolbar_left.addWidget(self.undo_button)
        self.order_button = button('Referee menu order…', 'list', clicked=self.reorder_match_menu)
        self.toolbar_left.addWidget(self.order_button)
        self.order_button.hide()
        # Red / Green never show a referee (model.legacy_referees): said on the line of Apply changes.
        self.unseen = Notice(UNSEEN, UNSEEN_TIP)
        self.unseen.hide()
        self.toolbar_left.addWidget(self.unseen)
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(FRAME_GAP)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split)
        self.roster = RefereeRoster(self)
        self.roster.setMinimumWidth(330)        # name, ID and availability badge
        self.roster.selected.connect(self.select_referee)
        # Keep the creation action under the roster, as on the Wrestlers and Promotions pages.
        self.add_button = button('New referee', 'user-plus', clicked=self.add_referee)
        self.add_button.hide()
        self.roster.actions.addWidget(self.add_button, 1)
        self.split.addWidget(self.roster)

        detail = QWidget()
        column = QVBoxLayout(detail)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(self._build_header())
        self.tabs = TabStrip(self)
        self.tabs.currentChanged.connect(self._tab_changed)
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        tab_row.addWidget(self.tabs.bar)
        # The referee's availability badge, right after the last tab: it opens the availability popup.
        self.availability = AvailabilityButton()
        self.availability.clicked.connect(self.open_availability)
        tab_row.addWidget(self.availability)
        tab_row.addStretch(1)
        # (the preview shows on every tab that has one: no show / hide button, the user, 2026-10-20)
        column.addLayout(tab_row)
        self.inner = QSplitter(Qt.Orientation.Horizontal)
        self.inner.setHandleWidth(FRAME_GAP)
        self.inner.setChildrenCollapsible(False)
        self.inner.addWidget(self.tabs.stack)
        self.preview_card = Card(padding=FRAME_PADDING, spacing=8)
        self.preview = RefereePreview(self)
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
        self.no_selection = EmptyState('whistle', 'Select a Referee', 'Choose a referee from the list.')
        self.detail_stack.addWidget(self.no_selection)
        column.addWidget(self.detail_stack, 1)
        self.split.addWidget(detail)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([340, 1100])

    def _build_header(self):
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.roster_toggle = tool_button('chevron-left', 'Hide the list (more room for the editor)',
                                         self._toggle_roster)
        row.addWidget(self.roster_toggle)
        self.badge = IconBadge('whistle', None, 42)
        row.addWidget(self.badge)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.name_label = label('', 'h2')
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        titles.addWidget(self.name_label)
        self.subtitle = label('', 'muted')
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        titles.addWidget(self.subtitle)
        row.addLayout(titles, 1)
        # (this referee's Edited badge is the page's, left of Apply Changes: edited_state)
        self.more = button('More…', tooltip='More actions')   # (a menu button as the others; the user: "More...")
        self.more_menu = QMenu(self.more)
        self.action_reset_tab = self.more_menu.addAction('Reset this tab to game defaults', self.reset_tab)
        self.action_reset = self.more_menu.addAction('Reset this referee to game defaults', self.reset_referee)
        self.action_remove = self.more_menu.addAction('Remove this referee', self.remove_referee)
        self.action_remove.setVisible(False)
        self.more.setMenu(self.more_menu)
        self.more_menu.aboutToShow.connect(self._update_actions)
        row.addWidget(self.more)
        card.body.addLayout(row)
        self.header_card = card
        return card

    def _ensure_tabs(self):
        if self.tab_pages:
            return
        tab = RefereeAppearanceTab(self)
        self.tab_pages.append(tab)
        self.tabs.addTab(tab, tab.title)
        self.tab_dirty = {0}

    def header_subtitle(self):
        s = self.session
        if not s.is_open:
            return 'Referee appearance, response time and availability'
        return f'{GAME_NAMES.get(s.serial, s.game_title)} · referee appearance, response time and availability'

    # ------------------------------------------------------------ lifecycle
    def on_show(self, referee=None, **kwargs):
        if referee is not None:
            self._pending_referee = referee
        super().on_show(**kwargs)
        if referee is not None and self.model is not None and not self.busy:
            self._apply_pending()

    def _apply_pending(self):
        identity, self._pending_referee = self._pending_referee, None
        if identity is not None and 0 <= identity < len(self.model.names):
            self._select(identity)
            self.tabs.setCurrentIndex(0)

    def on_hide(self):
        self.preview.pause()

    def on_project_opened(self):
        super().on_project_opened()
        self.identity = None
        self.preview.reset_caches()

    def on_project_closed(self):
        super().on_project_closed()
        self.preview.cancel()
        self.preview.reset_caches()
        self.identity = None

    def shutdown(self):
        super().shutdown()
        self.preview.shutdown()

    # ------------------------------------------------------- EditorPage API
    def load(self, context):
        records = RefereeRecords.open(context.iso, context.edits, context.files, progress=context.progress)
        # The Configuration screen's portraits and name pictures, from the project's textures.
        from koctool.model import referee_art
        try:
            records.art = referee_art.read_art(records.text, records.profile)
        except Exception:                           # unreadable textures: no pictures to show or change
            records.art = None
        return records

    def populate(self, model):
        self._ensure_tabs()
        self._load_captions(model)
        self._populating = True
        try:
            self.preview.reset_caches()
            target = self._pending_referee if self._pending_referee is not None else self.identity
            self._pending_referee = None
            self.roster.load(model)
            if target is not None and target >= len(model.names) > 0:
                target = len(model.names) - 1               # (a referee taken away: the last one)
            if target is None or not 0 <= target < len(model.names):
                target = 0 if model.names else None
            self.identity = None
            if target is not None:
                self._select(target, force=True)
            else:
                self.detail_stack.setCurrentWidget(self.no_selection)
        finally:
            self._populating = False
        self.refresh_availability()
        self._mark_roster()

    def pending(self):
        r = self.model
        if r is None or not (r.dirty or self.art_drafts):
            return {}
        drafts = {('art', entry, box): picture for (entry, box), picture in self.art_drafts.items()}
        for i, (old, new) in enumerate(zip(r.saved_designs, r.designs)):
            changed = {j: (a, b) for j, (a, b) in enumerate(zip(old, new)) if a != b}
            if changed:
                drafts['design', i] = changed
        for i, (a, b) in enumerate(zip(r.saved_flags, r.flags)):
            if a != b:
                drafts['flag', i] = (a, b)
        if r.modern:
            for i, (a, b) in enumerate(zip(r.saved_parameters, r.parameters)):
                if a != b:
                    drafts['param', i] = (a, b)
        if r.order != r.saved_order:
            drafts['order', 0] = (r.saved_order, r.order)
        saved = len(r.saved_designs)
        if len(r.designs) != saved or r.names != r.saved_names:        # a referee added, or taken away again
            drafts['referees', saved] = (r.names, tuple(r.designs[saved:]), tuple(r.flags[saved:]),
                                         tuple(r.parameters[saved:]))
        return drafts

    def stage(self, model, drafts):
        draft = copy.copy(model)
        draft.designs, draft.flags = list(model.designs), list(model.flags)
        draft.parameters, draft.history = list(model.parameters), []
        pictures = {}
        for key, change in drafts.items():
            if key[0] == 'referees':
                names, designs, flags, parameters = change
                if len(model.designs) != key[1]:
                    raise ValueError('The referees changed in another editor. Reload Referees.')
                count = len(names)
                del draft.designs[count:], draft.flags[count:], draft.parameters[count:]
                draft.designs += designs
                draft.flags += flags
                draft.parameters += parameters
                draft.names = names
        for key, change in drafts.items():
            if key[0] == 'art':
                pictures[key[1], key[2]] = change
                continue
            kind, i = key
            if kind == 'order':
                old, new = change
                if model.order not in (old, new):
                    raise ValueError('The match menu order changed in another editor. Reload Referees.')
                draft.order = new
                continue
            if kind == 'referees' or i >= len(draft.designs):
                continue
            if kind == 'design':
                data = bytearray(draft.designs[i])
                for j, (old, new) in change.items():
                    if data[j] not in (old, new):
                        raise ValueError(f'{model.names[i]}’s appearance changed in another editor. Reload Referees.')
                    data[j] = new
                draft.designs[i] = bytes(data)
            elif kind == 'flag':
                old, new = change
                if draft.flags[i] not in (old, new):
                    raise ValueError(f'{model.names[i]}’s availability changed in another editor. Reload Referees.')
                draft.flags[i] = new
            elif kind == 'param':
                old, new = change
                if draft.parameters[i] not in (old, new):
                    raise ValueError(f'{model.names[i]}’s response time changed in another editor. Reload Referees.')
                draft.parameters[i] = new
        edits, files = draft.stage(model)
        from koctool.model import referee_sheet
        page_pictures = {box: pictures.pop((entry, box)) for entry, box in tuple(pictures)
                         if model.modern and entry == referee_sheet.ART_PAGE}
        if pictures:
            if getattr(model, 'art', None) is None:
                raise ValueError('The Configuration screen\'s pictures could not be read from this project.')
            from koctool.model import referee_art
            referee_art.stage(model.text, model.art, pictures, edits, files)
        if model.modern:
            referee_sheet.stage(model, edits, files, page_pictures)
        return edits, files

    def discard(self):
        self.art_drafts.clear()
        if self.model is not None:
            self.model.reset()
            if self.identity is not None and self.identity >= len(self.model.names):
                # An added referee who is not in the model as saved: shown again once the project is read
                # back with him (Apply), else the last referee is (Revert).
                self._pending_referee = self.identity
                self.identity = len(self.model.names) - 1
        if hasattr(self, 'roster'):
            self.roster.set_marked(())
            self._update_edited_mark()

    def commit_editors(self):
        """A response time still being typed becomes a draft before Apply / Save / Build."""
        from PyQt6.QtWidgets import QAbstractSpinBox, QApplication
        widget = QApplication.focusWidget()
        while widget is not None and widget is not self and not isinstance(widget, QAbstractSpinBox):
            widget = widget.parentWidget()
        if isinstance(widget, QAbstractSpinBox) and self.isAncestorOf(widget):
            widget.interpretText()
        return True

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(bool(self.model is not None and self.model.history) and not self.busy)
        if hasattr(self, 'add_button'):
            r = self.model
            self.order_button.setVisible(r is not None and r.modern)
            self.order_button.setEnabled(r is not None and r.modern and not self.busy)
            self.add_button.setVisible(r is not None and r.modern)
            self.add_button.setEnabled(r is not None and r.can_add and not self.busy)
            self.add_button.setToolTip(
                'Create a referee with a new ID after the game\'s own' if r is None or r.can_add else
                'All sixteen referee slots are in use.')

    # --------------------------------------------------- an added referee
    def reorder_match_menu(self):
        from PyQt6.QtWidgets import (QAbstractItemView, QDialog, QDialogButtonBox, QLabel,
                                      QListWidget, QListWidgetItem)
        from koctool.model.caption_english import with_english
        r = self.model
        if r is None or not r.modern or self.busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('Referee menu order')
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel('Drag referees into the order you want in Configuration and Match Settings.'))
        rows = QListWidget()
        rows.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        rows.setDefaultDropAction(Qt.DropAction.MoveAction)
        for referee in r.order:
            name = with_english(r.names[referee]).replace('\n', '   ')
            item = QListWidgetItem(f'{referee:04X}   {name}', rows)
            item.setData(Qt.ItemDataRole.UserRole, referee)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsDropEnabled)
        layout.addWidget(rows)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.resize(460, 460)
        if dialog.exec():
            order = tuple(rows.item(i).data(Qt.ItemDataRole.UserRole) for i in range(rows.count()))
            self.act(lambda: r.reorder(order))

    def add_referee(self):
        """A referee added to the game's own (KOC II): named in the dialog, a copy of another's appearance; his
        name is written into his line of the name sheet at once, like Change name › Write a name."""
        from koctool.qt.pages.referee_widgets import AddRefereeDialog
        r = self.model
        if r is None or self.busy or not r.can_add:
            return
        dialog = AddRefereeDialog(self, r.names, self.identity or 0)
        if not dialog.exec() or dialog.chosen is None:
            return
        (name, source), made = dialog.chosen, []
        if not self.act(lambda: made.append(r.add(source, name))) or not made:
            return
        row = made[0]
        self._select(row, force=True)
        art = getattr(r, 'art', None)
        crop = art.crop('name', row) if art is not None else None
        if crop is not None:
            from koctool.model import referee_art
            style = self._name_style(crop)
            def make_name():
                picture = referee_art.render_name(name, crop.size, style)
                return referee_art.left_align_referee_name(picture) if r.modern else picture
            self._fit_art('name', make_name,
                          'The name could not be written into the name picture')

    def remove_referee(self):
        """Take the added referee away again: his portrait cell and his name line are emptied."""
        r, i = self.model, self.identity
        if r is None or i is None or self.busy or not r.added(i) or i != len(r.names)-1:
            return
        if getattr(r, 'art', None) is not None:
            for kind in ('name', 'portrait'):
                self.reset_art(kind)
        if self.act(lambda: r.remove(i)) and self.identity is not None:
            self._select(self.identity, force=True)

    # ------------------------------------------------------------ captions
    def _load_captions(self, model):
        """The tabs carry the game's own edit-menu captions, read from its caption textures as on the
        Wrestlers page (the original game's captions until an edited texture has been read)."""
        from koctool.qt.pages import game_labels
        serial = None if model.modern else model.profile
        self._label_tabs()

        def done():
            if self.model is model and self.tab_pages:
                self._label_tabs()
                self.tab_dirty = set(range(len(self.tab_pages)))
                if self.identity is not None:
                    self._load_tab(self.tabs.currentIndex())
        game_labels.load(self.window, model.iso, model.edits, model.files, serial, done)

    def _label_tabs(self):
        from koctool.model.edit_text import fullwidth_name
        from koctool.qt.pages import game_labels
        modern = self.model is not None and self.model.modern
        for index, tab in enumerate(self.tab_pages):
            key = tab.title if modern else LEGACY_TAB_KEYS.get(tab.title, tab.title)
            text, tip = game_labels.tab(key, modern)
            if not text.isascii():
                text = fullwidth_name(text)
            self.tabs.bar.setTabText(index, text.replace('&', '&&'))
            self.tabs.bar.setTabToolTip(index, tip or '')
        self.tabs.fix_widths()

    # --------------------------------------------------------- selection
    def wrestler_key(self):
        """The roster's key of the referee shown (the roster is the Wrestlers page's)."""
        return referee_key(self.identity) if self.identity is not None else None

    def select_referee(self, key):
        if self.model is not None and key is not None and key[1] != self.identity:
            self._select(key[1])

    def _select(self, identity, *, force=False):
        r = self.model
        if r is None or not 0 <= identity < len(r.names):
            return
        if identity == self.identity and not force:
            return
        self.preview.cancel()
        self.identity = identity
        self._reselect()
        self.detail_stack.setCurrentWidget(self.inner)
        self._update_header()
        self.roster.select(referee_key(identity), emit=False)
        self.tab_dirty = set(range(len(self.tab_pages)))
        self._load_tab(self.tabs.currentIndex())
        self._update_preview_visibility()
        self._update_availability_badge()
        self.request_preview()

    def _reselect(self):
        """The shown referee's appearance: with drafts, as applied and as the game's default."""
        r, i = self.model, self.identity
        self.selection_error = ''
        if i is None:
            self._selection = self.base_selection = self._default_selection = None
            self.defaults = None
            return

        def read(design):
            return Appearance(r.names[i], 1, 0, 0, design, i, 'Referees').selection(r.assets)
        try:
            self._selection = read(r.designs[i])
            # (a referee added and not applied yet: his own appearance is what he was added with)
            self.base_selection = read(r.saved_designs[i] if r.saved(i) else r.defaults[i])
        except (ValueError, IndexError, StopIteration, KeyError) as exc:
            self._selection = self.base_selection = None
            self.selection_error = 'This appearance uses parts unavailable on the loaded disc: ' + str(exc)
        try:
            self._default_selection = read(r.defaults[i])
        except (ValueError, IndexError, StopIteration, KeyError):
            self._default_selection = None
        self.defaults = (None, {}, self._default_selection) if self._default_selection is not None else None

    def _update_header(self):
        r, i = self.model, self.identity
        if r is None or i is None:
            return
        self.name_label.setText(r.names[i])
        self.subtitle.setText(f'ID {i:04X}')
        self.subtitle.setToolTip(f'Referee {i + 1} of {len(r.names)}')
        self._update_edited_mark()
        self._update_actions()

    def _edited(self, i):
        r = self.model
        if not r.saved(i):                      # a referee added and not applied yet
            return True
        return (r.order.index(i) != r.saved_order.index(i) or
                r.designs[i] != r.saved_designs[i] or r.flags[i] != r.saved_flags[i] or
                (r.modern and r.parameters[i] != r.saved_parameters[i]) or
                any(self._art_key(kind, i) in self.art_drafts for kind in ('portrait', 'name')))

    def _mark_roster(self):
        r = self.model
        self.roster.set_marked({referee_key(i) for i in range(len(r.names)) if self._edited(i)} if r else ())
        self._update_edited_mark()

    def _update_edited_mark(self):
        self.refresh_badge()

    EDITED_ITEM = 'This referee'

    def edited_state(self):
        """The referee shown: yellow while it has edits not applied (as its list row), green once the project has it
        changed from the disc — added, or what Reset this referee would put back."""
        r, i = self.model, self.identity
        if r is None or i is None or i >= len(r.names):
            return super().edited_state()
        if self._edited(i):
            return 'changed'
        differs = (r.added(i) or r.designs[i] != r.defaults[i] or r.flags[i] != r.native_flag(i) or
                   self._response_differs() or self._pictures_differ())
        return 'applied' if differs else ''

    # ------------------------------------------------------------- tabs
    def _tab_changed(self, index):
        self._load_tab(index)
        self._update_preview_visibility()
        self._update_actions()
        if self.identity is not None:
            self.request_preview()

    def _load_tab(self, index):
        if self.identity is None or not 0 <= index < len(self.tab_pages):
            return
        tab = self.tab_pages[index]
        if index in self.tab_dirty:
            self.tab_dirty.discard(index)
            tab.load()
        else:
            tab.refresh()

    def current_tab(self):
        index = self.tabs.currentIndex()
        return self.tab_pages[index] if 0 <= index < len(self.tab_pages) else None

    def refresh_tabs(self):
        """Other tabs refresh when they are shown (``_load_tab``)."""
        tab = self.current_tab()
        if tab is not None and self.tabs.currentIndex() not in self.tab_dirty:
            tab.refresh()
        self._update_header()

    def _update_preview_visibility(self):
        tab = self.current_tab()
        visible = bool(tab is not None and getattr(tab, 'preview', False))
        self.preview_holder.setVisible(visible)
        if not visible:
            self.preview.pause()

    def _toggle_roster(self):
        visible = not self.roster.isVisible()
        self.roster.setVisible(visible)
        set_icon(self.roster_toggle, 'chevron-left' if visible else 'chevron-right')
        self.roster_toggle.setToolTip('Hide the list (more room for the editor)' if visible else 'Show the list')

    # ---------------------------------------------------------- editing
    @property
    def modern(self):
        return self.model is not None and self.model.modern

    def act(self, change):
        """Run a model edit on the shown referee, then refresh everything that shows it."""
        if self.busy or self.model is None or self._populating:
            return False
        ok = True
        try:
            change()
        except (ValueError, IndexError, OverflowError, KeyError) as exc:
            self.window.toast(str(exc), 'warning')
            ok = False
        self._after_change()
        return ok

    def _after_change(self):
        r = self.model
        if r is not None and self.roster.model.rowCount() != len(r.names):      # a referee added or taken away
            if self.identity is not None and self.identity >= len(r.names):
                self.identity = len(r.names) - 1
            self.roster.load(r, referee_key(self.identity) if self.identity is not None else None)
            self._update_header()
        self._reselect()
        self._mark_roster()
        self.changed()
        self.refresh_tabs()
        self.refresh_availability()

    def undo(self):
        if self.model is not None and self.model.history:
            self.model.undo()
            self._after_change()
            self.request_preview()

    # Appearance (the Wrestlers appearance tab's page interface) -----------------
    def selection(self):
        return self._selection

    def default_selection(self):
        return self._default_selection

    def set_selection(self, state):
        if self.identity is None or self.model is None:
            return
        state = copy.deepcopy(state)
        state.active = 4
        r, i = self.model, self.identity
        self.act(lambda: r.design(i, state))
        self.request_preview()

    def field(self, key):
        return None                     # no detail fields (sunglasses, entrance): a referee has none

    def value(self, kind, key):
        return None

    def set_values(self, kind, values, *, strict=True):
        return True

    # Portrait and name picture ---------------------------------------------------
    def _art_key(self, kind, i=None):
        """The texture cell a new portrait / name picture of the referee goes in (Green's own referees: the
        spare portrait cell kept for each, referee_art.Spare)."""
        art = getattr(self.model, 'art', None) if self.model is not None else None
        crop = art.target(kind, self.identity if i is None else i) if art is not None else None
        return (crop.entry, crop.box) if crop is not None else None

    def art_picture(self, kind, i=None):
        """The referee's portrait / name picture with drafts (PIL image), or None when nothing is drawn."""
        from koctool.model.referee_art import drawn
        i = self.identity if i is None else i
        draft = self.art_drafts.get(self._art_key(kind, i))
        return drawn(draft) if draft is not None else self.model.art.picture(kind, i)

    def _art_raw(self, kind, i):
        """The referee's box with drafts, drawn in or not."""
        draft = self.art_drafts.get(self._art_key(kind, i))
        return draft if draft is not None else self.model.art.raw(kind, i)

    def art_state(self, kind):
        """(paint state, resettable) of the picture's row, like every other field."""
        from koctool.model.referee_art import same_picture
        art, i = self.model.art, self.identity
        base, original = art.raw(kind, i), art.raw(kind, i, original=True)
        draft = self.art_drafts.get(self._art_key(kind, i))
        current = draft if draft is not None else base
        return ('changed' if draft is not None else 'applied' if not same_picture(base, original) else '',
                not same_picture(current, original))

    def set_art(self, kind, picture):
        """Draft ``picture`` (as the game will show it) as the shown referee's portrait / name picture."""
        from koctool.model.referee_art import same_picture
        key = self._art_key(kind)
        if key is None or self.busy:
            return
        if same_picture(picture, self.model.art.raw(kind, self.identity)):
            self.art_drafts.pop(key, None)
        else:
            self.art_drafts[key] = picture
        self._after_change()

    def reset_art(self, kind):
        """The game's own picture again."""
        art, i = self.model.art, self.identity
        original = art.raw(kind, i, original=True)
        if original is not None:
            self.set_art(kind, original)

    def change_portrait(self):
        from PyQt6.QtWidgets import QFileDialog
        from koctool.model import referee_art
        art, i = getattr(self.model, 'art', None), self.identity
        crop = art.target('portrait', i) if art is not None and i is not None else None
        if crop is None or self.busy:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Referee Portrait', '', IMAGES)
        if not path:
            return

        def make():
            from PIL import Image
            with Image.open(path) as image:
                image.load()
                return referee_art.portrait_from(image, crop.size)
        self._fit_art('portrait', make, 'This file could not be used as a portrait')

    def _fit_art(self, kind, make, trouble):
        """Draft the picture ``make()`` returns (off the UI thread) as the shown referee's portrait / name, as
        the sheet texture can hold it."""
        from koctool.model import referee_art
        art, i, model = self.model.art, self.identity, self.model

        def work(context):
            return referee_art.fitter(art, kind, i).fit(make())

        def done(picture):
            if self.model is model and self.identity == i:
                self.set_art(kind, picture)
        self.window.show_task('Fitting the picture…')
        run_task(work, done=done, failed=lambda exc: self.window.error('Referees', f'{trouble}:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def existing_art(self, kind):
        """[(referee, name, picture)]: every referee's portrait / name picture as the project has it now
        (with drafts), in ID order; the picture is None for a slot the game leaves empty (KOC II's hidden
        Pancrase referee)."""
        r, i = self.model, self.identity
        if getattr(r, 'art', None) is None or i is None:
            return []
        return [(n, name, self.art_picture(kind, n)) for n, name in enumerate(r.names)
                if self._art_key(kind, n) is not None]

    def choose_existing(self, kind):
        """Give the shown referee another referee's portrait or name picture (Hattori → Red Shoes Unno), or
        an empty slot's emptiness."""
        from koctool.qt.pages.referee_widgets import ExistingDialog
        if self.busy or self._art_key(kind) is None:
            return
        dialog = ExistingDialog(self, kind, self.existing_art(kind), self.identity)
        if dialog.exec() and dialog.chosen is not None:
            if dialog.game == self.model.profile:
                self.copy_art(kind, dialog.chosen)
            else:
                self.import_art(kind, dialog.game, dialog.chosen)

    # Other King of Colosseum games -----------------------------------------------
    def known_disc(self, serial):
        """The disc image of another King of Colosseum game where one is known without asking: the game's
        default disc of Settings (the user, 2026-10-18: names "should be pulled directly from the game's
        default ISO"), the one chosen in this session, the one picked for it before, or one lying beside this
        project's own disc, the game's own unchanged disc before a changed one (a translation: KOC II's English
        disc had been taken, its names English pictures). '' when there is none."""
        import os
        from koctool.projects import app_settings
        for path in (app_settings.load_default_isos().get(serial, ''), self.other_discs.get(serial),
                     app_settings.preference(f'other_disc_{serial.lower()}', '')):
            if path and os.path.exists(path):
                return path
        folder = os.path.dirname(self.session.current_iso_path or '')
        if folder not in self.beside:           # (looked through once: each disc image says which game it is)
            found = {}
            try:
                names = sorted(os.listdir(folder)) if folder else []
            except OSError:
                names = []
            for name in names:
                if not name.lower().endswith('.iso'):
                    continue
                path = os.path.join(folder, name)
                try:
                    game = app_settings.identify_iso(path)[0]
                except Exception:
                    continue
                # (the game's own disc first; then one not built by this tool; then any)
                rank = (0 if app_settings.is_stock_iso(path) else 1 if '_modified' not in name.lower() else 2)
                if game not in found or rank < found[game][1]:
                    found[game] = (path, rank)
            self.beside[folder] = {game: path for game, (path, _) in found.items()}
        return self.beside[folder].get(serial, '')

    def other_disc(self, serial, parent=None):
        """The disc image of another King of Colosseum game: one known without asking (``known_disc``), or
        one asked for now (kept, so that it is asked for once). '' when there is none."""
        from PyQt6.QtWidgets import QFileDialog
        from koctool.projects import app_settings
        from koctool.qt.session import GAME_TITLES
        import os
        path = known = self.known_disc(serial)
        if not path:
            start = os.path.dirname(self.session.current_iso_path or '')
            path, _ = QFileDialog.getOpenFileName(parent or self, f'{GAME_TITLES[serial]} Disc Image', start,
                                                  'ISO images (*.iso);;All files (*.*)')
            if not path:
                return ''
        try:
            path = app_settings.validate_iso(path, serial)
        except Exception as exc:
            self.window.error('Referees', str(exc))
            return ''
        self.other_discs[serial] = path
        if not known:
            app_settings.set_preference(f'other_disc_{serial.lower()}', path)
        return path

    def read_other(self, serial, path, done, failed):
        """Read another game's referee pictures from its disc (off the UI thread), then ``done(serial)``."""
        from koctool.model import referee_art

        def work(context):
            return referee_art.read_disc(path)

        def finished(result):
            found, names, art = result
            self.other_art[found] = (names, art)
            done(found)
        run_task(work, done=finished, failed=failed)

    def import_art(self, kind, serial, referee):
        """Draft another game's portrait / name picture of ``referee`` as the shown referee's, in this
        game's format: the cell's size, the backdrop or the cut-out this game's portraits have, its heads'
        size and its colours (referee_art.portrait_between); a name set again as this game sets its names, with the dark outline
        this game's names have or without the one they do not (referee_art.name_between)."""
        from koctool.model import referee_art
        art, found = self.model.art, self.other_art.get(serial)
        crop = art.target(kind, self.identity) if art is not None and self.identity is not None else None
        if found is None or crop is None or self.busy:
            return
        source = found[1]
        picture = source.picture(kind, referee, original=True)
        if picture is None:
            return
        if kind == 'name':
            style = self._name_style(crop)
            text = found[0][referee] if referee < len(found[0]) else ''
            theirs, mine = self._name_measure(serial), self._name_measure()

        def make():
            if kind == 'name':              # set again as this game sets its names (its size, pitch, outline)
                return referee_art.name_between(picture, text, crop.size, theirs, mine, style)
            return referee_art.portrait_between(source.raw(kind, referee, original=True), crop.size, source, art)
        self._fit_art(kind, make, 'This picture could not be used')

    def _name_measure(self, serial=None):
        """How a game's own name pictures are set (referee_art.Measure): this project's game, or another
        game whose disc was read."""
        from koctool.model import referee_art
        key = serial or self.model.profile
        if key not in self.name_measures:
            names, art = (self.model.names, self.model.art) if serial is None else self.other_art[serial]
            box = art.crop('name', 0).box
            glyphs = referee_art.name_glyphs(key, (box[2] - box[0], box[3] - box[1]), art.disc)
            self.name_measures[key] = referee_art.name_measure([
                (names[n], art.picture('name', n, original=True)) for n in range(len(names))], glyphs)
        return self.name_measures[key]

    def _name_style(self, crop):
        """How the game writes its own names in a box of this size (referee_art.NameStyle): measured from
        the disc's names once per game and size, with the game's own drawings of characters where the disc
        has them in this lettering (referee_art.name_glyphs)."""
        from koctool.model import referee_art
        r, art = self.model, self.model.art
        key = (r.profile, tuple(crop.size))
        if key not in self.name_styles:
            self.name_styles[key] = referee_art.name_style(crop.size, [
                (r.names[n], art.picture('name', n, original=True)) for n in range(len(r.names))],
                referee_art.name_glyphs(r.profile, crop.size, art.disc))
        return self.name_styles[key]

    def copy_art(self, kind, source):
        """Draft referee ``source``'s portrait / name picture as the shown referee's (an empty slot's: the
        shown referee's becomes empty)."""
        from koctool.model import referee_art
        crop = self.model.art.target(kind, self.identity)
        if crop is None or self.busy or source == self.identity or self._art_key(kind, source) is None:
            return
        picture = self.art_picture(kind, source)
        empty = referee_art.empty_picture(self._art_raw(kind, source), crop.size) if picture is None else None

        def make():
            if empty is not None:
                return empty
            if kind == 'name':
                return referee_art.name_into(picture, crop.size)
            if picture.size != crop.size:
                from PIL import Image
                return picture.resize(crop.size, Image.Resampling.LANCZOS)
            return picture
        self._fit_art(kind, make, 'This picture could not be used')

    def align_name_left(self):
        from koctool.model import referee_art
        if self.busy or self.model is None or self.identity is None or not self.model.modern:
            return
        picture = self.art_picture('name')
        if picture is not None:
            self.set_art('name', referee_art.left_align_referee_name(picture))

    def change_name(self):
        art, i, r = getattr(self.model, 'art', None), self.identity, self.model
        crop = art.crop('name', i) if art is not None and i is not None else None
        if crop is None or self.busy:
            return
        # The game's own names of this size say where and how big it writes them.
        style = self._name_style(crop)
        from koctool.model import referee_art
        english=('Red Shoes Unno','Masao Tayama','Shuichi Nishinaga','Mighty Inoue','Kyohei Wada',
                 'Shinsuke Abe','Tiger Hattori','Norio Honaga','Soichi Hiroto','Kotetsu Yamamoto')
        letters=referee_art.latin_name_glyphs([(name,self.art_picture('name',n)) for n,name in enumerate(english)],style.glyphs) if r.modern else None
        def opened(captions=None):
            if self.model is not r or self.identity!=i:return
            reference=captions.crop('screen_1518',16) if captions is not None else None
            if r.modern and reference is None:
                self.window.error('Referee name','The Screens editor lettering for Red Shoes Unno could not be read.');return
            render=(lambda text:captions.render(reference,text,(0,0,*crop.size))) if reference is not None else None
            missing=(lambda text:captions.unwritten(text,reference)) if reference is not None else None
            dialog = NameDialog(self, crop, art.sheets[crop.entry], style, ''.join(r.names[i].split()),
                                self.art_picture('name'), art.images.get(crop.entry),lettering=r.modern,latin_glyphs=letters,
                                screen_render=render,screen_missing=missing, align_written_left=r.modern)
            if dialog.exec() and dialog.picture is not None:self.set_art('name', dialog.picture)
        if r.modern:
            from koctool.model import caption_art
            run_task(lambda context:caption_art.load(r.assets.text,r.iso),done=opened,
                     failed=lambda exc:self.window.error('Referee name',str(exc)))
        else:opened()

    # Response time ---------------------------------------------------------------
    def set_response(self, value):
        r, i = self.model, self.identity
        if r is None or i is None or not r.modern or float(value) == float(r.parameters[i]):
            return
        self.act(lambda: r.parameter(i, float(value)))

    def reset_response(self):
        r, i = self.model, self.identity
        if r is not None and i is not None and r.modern:
            self.act(lambda: r.reset_parameters(i))

    # Availability ----------------------------------------------------------------
    def availability_codes(self, i):
        """{state: [flag values]} a referee's availability can be set to (1 available, -1 unlockable, 0 hidden)."""
        r = self.model
        native = r.native_flags[i]
        codes = {1: [0]}
        if r.added(i):                  # a referee added to the game's: no unlock of the game's for him
            codes[HIDDEN] = [2]
            return codes
        if r.modern or native == 1:
            codes[-1] = [1]             # KOC II: the game's own unlock condition; Red / Green: its restriction
        codes[HIDDEN] = [native if referee_state(native) == HIDDEN else 2]
        return codes

    def set_availability(self, value):
        r, i = self.model, self.identity
        if r is None or i is None:
            return
        native = r.native_flags[i]
        stored = 255 if value == native or (not r.modern and value == 1) else value
        if r.added(i):
            stored = value
        self.act(lambda: r.availability([i], stored))

    def reset_availability(self):
        r, i = self.model, self.identity
        if r is not None and i is not None:
            self.act(lambda: r.availability([i], 255))

    def refresh_availability(self):
        r = self.model
        if r is None:
            return
        self.roster.set_availability({referee_key(i): referee_state(r.flag(i)) for i in range(len(r.names))})
        self._update_availability_badge()

    def _update_availability_badge(self):
        r, i = self.model, self.identity
        state = referee_state(r.flag(i)) if r is not None and i is not None else None
        self.availability.set_state(state)
        self.availability.setToolTip('Configuration availability' + (
            f': {AVAILABILITY_TEXT[state]}' if state in AVAILABILITY_TEXT else '') + ' (click to change it)')
        self.availability.setEnabled(state is not None)
        self.unseen.setVisible(r is not None and not self.modern)
        if self.availability_popup is not None:
            self.availability_popup.refresh()

    def open_availability(self):
        """The availability popup under the badge."""
        if self.identity is None or self.model is None:
            return
        if self.availability_popup is None:
            self.availability_popup = RefereeAvailabilityPopup(self, self.availability)
        self.availability_popup.open_at(self.availability)

    # ------------------------------------------------------------- actions
    def _update_actions(self):
        r, i = self.model, self.identity
        ready = r is not None and i is not None and not self.busy
        tab = self.current_tab()
        self.action_reset_tab.setText(f'Reset {tab.title} to game defaults' if tab is not None else
                                      'Reset this tab to game defaults')
        self.action_reset_tab.setEnabled(ready and tab is not None and self._tab_differs(tab))
        self.action_reset.setEnabled(ready and (r.designs[i] != r.defaults[i] or r.flags[i] != r.native_flag(i) or
                                                self._response_differs() or self._pictures_differ()))
        # A referee added to the game's ten can be taken away again (the last one).
        removable = r is not None and i is not None and r.added(i) and i == len(r.names) - 1
        self.action_remove.setVisible(removable)
        self.action_remove.setEnabled(removable and not self.busy)

    def _response_differs(self):
        r, i = self.model, self.identity
        if not r.modern:
            return False
        return r.parameters[i] != r.default_parameter(i)

    def _pictures_differ(self):
        return getattr(self.model, 'art', None) is not None and any(
            self.art_state(kind)[1] for kind in ('name', 'portrait'))

    def _tab_differs(self, tab):
        r, i = self.model, self.identity
        return r.designs[i] != r.defaults[i] or self._pictures_differ() or self._response_differs()

    def reset_tab(self):
        """Everything on the tab as the game has it: the appearance, both pictures and the response time."""
        r, i = self.model, self.identity
        if r is None or i is None:
            return

        def work():
            r.reset_design(i)
            if r.modern:
                r.reset_parameters(i)
        self.act(work)
        for kind in ('name', 'portrait'):
            self.reset_art(kind)
        self.request_preview()

    def reset_referee(self):
        r, i = self.model, self.identity
        if r is None or i is None:
            return

        def work():
            r.reset_selected(i)
            if r.modern:
                r.reset_parameters(i)
        self.act(work)
        if getattr(r, 'art', None) is not None:
            for kind in ('name', 'portrait'):
                self.reset_art(kind)
        self.request_preview()

    # ------------------------------------------------------------ preview
    def request_preview(self, force=False):
        tab = self.current_tab()
        if self.identity is None or tab is None or not getattr(tab, 'preview', False):
            return
        self.preview_timer.start()

    def _preview_now(self):
        r, i = self.model, self.identity
        if r is None or i is None:
            return
        state = self.selection()
        if state is None:
            self.preview.show_message('Preview Unavailable', self.selection_error)
            return
        state = copy.deepcopy(state)
        state.active = 4
        self.preview.show_appearance(r, state, r.names[i])
