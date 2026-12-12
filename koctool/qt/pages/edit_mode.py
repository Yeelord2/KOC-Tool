"""Edit Mode Parts: every create-a-wrestler part catalogue and the promotion logos, in all three games (the option
names, its OPTION TEXT sections once, are Game Text's: option_text).

Layout: section list · section content (part lists, logo cards) · preview / details.
Drafts are field-level ``TextRef`` values (``DraftBook``) staged with ``EditTextCatalogue.stage_many``;
structural operations (add/delete records, sounds, imports, created-wrestler slots) are applied to the
project immediately, after any pending drafts, exactly like the legacy editor's flush.
"""
import copy
from collections import OrderedDict
from dataclasses import dataclass, field, replace
from threading import Event

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QMenu, QSizePolicy,
                             QSplitter, QStackedWidget, QVBoxLayout, QWidget)

from koctool.model import part_availability as availability
from koctool.model import text_width
from koctool.qt import theme
from koctool.qt.pages.catalogue_text import (CatalogueHost, DraftBook, WidthState, display, is_text, offer_ascii_install,
                                             width_shortcut)
from koctool.qt.pages.editor_base import EditorPage, project_token
from koctool.qt.pages.edit_mode_tables import AvailabilityPanel, PartListPanel, part_sections, sound_category
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, EmptyState, button, label

# The part viewer takes the side panel's height the frames under it leave (2026-10-21), never less than this (it was
# a fixed 260, then the frames under it squeezed it onto its row of controls: 2026-10-20, "missing the padding").
VIEW_MINIMUM = 200     # (the viewer takes the room the frames leave; below this the frames scroll instead)
GAME_NAMES = {'SLPM_656.02': 'King of Colosseum II', 'SLPM_651.76': 'King of Colosseum · Red',
              'SLPM_652.06': 'King of Colosseum · Green'}


@dataclass
class EditModeModel:
    iso: str
    assets: object
    catalogue: object
    model_values: tuple = ()
    archive_edits: dict = field(default_factory=dict)


def open_model(context, previous=None):
    """EditModeAssets + EditTextCatalogue for a session snapshot.

    When the model archive is unchanged since ``previous``, its classified file
    list is reused and only the text archive and executable are re-read; this
    keeps apply rebases and structural operations fast.
    """
    from koctool.model.edit_mode_assets import EditModeAssets
    from koctool.model.edit_text_catalogue import EditTextCatalogue
    edits, files = context.edits, context.files
    assets = None
    if previous is not None and previous.iso == context.iso:
        key = previous.assets.iso_key
        if (edits.get(key), files.get(key)) == previous.model_values and all(
                a is b for a, b in zip((edits.get(key), files.get(key)), previous.model_values)):
            try:
                assets = _refresh_text(context, previous.assets)
            except Exception:
                assets = None
    if assets is None:
        assets = EditModeAssets.open(context.iso, edits, files, include_presets=False, progress=context.progress)
    context.progress('Reading part names…', 96)
    catalogue = EditTextCatalogue(assets)
    key = assets.iso_key
    return EditModeModel(context.iso, assets, catalogue, (edits.get(key), files.get(key)), dict(edits))


def _refresh_text(context, previous):
    from pathlib import Path
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.edit_palettes import PaletteEngine
    from koctool.model.edit_text import EditText
    from koctool.model.expanded_assets import annotate_heads
    from koctool.projects.file_replacement import FileReplacement
    context.progress('Reading the edit-menu text…', 30)
    with IsoImage(context.iso) as iso:
        text = EditText.open(iso, context.edits, context.files)
        entry = next(e for e in iso.entries if e.name == iso.serial)
        replacement = context.files.get(entry.path)
        executable = (replacement.data if isinstance(replacement, FileReplacement) else
                      Path(replacement).read_bytes() if replacement else iso.read_entry(entry))
        original = iso.read_entry(entry) if replacement else executable
    assets = copy.copy(previous)
    for name in ('_allowed_catalogue', '_allowed_cache', '_default_text_catalogue', '_default_additions',
                 '_arena_scenes'):
        assets.__dict__.pop(name, None)
    assets.text = text
    assets.executable = executable
    assets.original_executable = original
    assets.palette_engine = PaletteEngine(assets.profile, executable)
    assets._scenes = OrderedDict()
    assets._assembly_geometry = {}
    assets._prop_scenes = OrderedDict()
    assets._hand_scenes = OrderedDict()
    annotate_heads(assets)
    return assets


class _PageStack(QStackedWidget):
    """The side panel's tab pages, as tall as the page shown (a stack is as tall as its tallest page): the viewer
    above them takes the rest of the panel."""

    def __init__(self, parent=None, *, measured=None, least=False):
        super().__init__(parent)
        # (``measured``: the page whose size the stack keeps on every page; None: the page shown. The side panel's
        # tabs keep the Preview page's, so the viewer above is one size on both: the Details page, much taller, made
        # it smaller; the user, 2026-10-21, "Why has the model preview become smaller in the Details tab??")
        self.measured = measured
        # (``least``: it asks for no more than its least height — the viewer's stack, which its stretch gives the rest
        # of the panel: asking for more, a panel a few pixels short took them from the frames under it as well as
        # from the viewer, which had them to spare; seen 2026-10-24 with a taller Part frame)
        self.least = least
        self.currentChanged.connect(lambda *_: self.updateGeometry())

    def _page(self):
        if self.measured is not None and self.measured < self.count():
            return self.widget(self.measured)
        return self.currentWidget()

    def sizeHint(self):
        page = self._page()
        hint = page.sizeHint() if page is not None else super().sizeHint()
        if self.least:
            hint.setHeight(self.minimumSizeHint().height())
        return hint

    def minimumSizeHint(self):
        page = self._page()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()


class _ViewerCard(Card):
    """The viewer's frame. No height-for-width: its wrapped title made the side column size it by its width — the view
    at its preferred height, held fixed — so a column a few pixels short took them all from the frames under it
    (seen 2026-10-24 with a taller Part frame). Its stretch gives it the rest of the column."""

    def hasHeightForWidth(self):
        return False


def _laid_out(root):
    """Every layout under ``root`` laid out now, the deepest first, its new frames shown: Qt shows a frame added to a
    shown one an event later, and passes a frame's new size up one level an event later, so the side panel measured
    at once read the rebuilt Part frame as empty and squeezed it for a frame (2026-10-21)."""
    for child in root.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
        if child.isWindow():
            continue
        if child.isHidden() and not child.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
            child.show()                        # (what Qt's queued show of a new child does, now)
        if not child.isHidden():
            _laid_out(child)
    if root.layout() is not None:
        root.layout().activate()


def _fit_scroll():
    """The Preview tab's frames: as tall as they are, scrolling only when the panel is shorter than they are (they
    squeezed the viewer once)."""
    from PyQt6.QtCore import QEvent, QSize
    from koctool.qt.pages.wrestler_widgets import OverlayScrollArea

    class FitScroll(OverlayScrollArea):
        def setWidget(self, widget):
            super().setWidget(widget)
            widget.installEventFilter(self)

        def eventFilter(self, watched, event):
            # Measured again whenever its frames are laid out anew (a scroll area does not tell its own layout when
            # its widget's size changes: the side panel kept the size it had when the Part frame was hidden, and
            # squeezed it under the viewer until a row was clicked; the user, 2026-10-21, "STILL AN ISSUE!").
            # At once, before anything is painted (a pass later, one frame showed it squeezed).
            if watched is self.widget() and event.type() == QEvent.Type.LayoutRequest:
                if watched.layout() is not None:
                    watched.layout().activate()
                self.measured()
            return super().eventFilter(watched, event)

        def measured(self):
            """Its frames' size told up to the side panel, which is laid out again at once."""
            self.updateGeometry()
            parent = self.parentWidget()
            if isinstance(parent, QStackedWidget):
                parent.updateGeometry()
                side = parent.parentWidget()
                if side is not None and side.layout() is not None:
                    side.layout().activate()

        def sizeHint(self):
            widget = self.widget()
            return widget.sizeHint() if widget is not None else super().sizeHint()

        def minimumSizeHint(self):
            return QSize(0, 40)
    return FitScroll()


class SideTabs(QWidget):
    """Preview / Details: a tab bar (both tabs one fixed width) with the part's availability badge right after the
    last tab (as the Wrestlers and Promotions pages have theirs); under it what every tab shows (the viewer, taking
    the room the pages leave), then the tabs' pages, then a row of buttons at the bottom (in line with the list's).
    Offers the QTabWidget calls the page makes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from koctool.qt.pages.edit_mode_tables import part_tab_bar
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.head = QWidget()
        row = QHBoxLayout(self.head)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.bar = part_tab_bar()                   # (one fixed width with every part page's tabs)
        row.addWidget(self.bar)
        self.corner = QHBoxLayout()
        self.corner.setSpacing(6)
        row.addLayout(self.corner)
        row.addStretch(1)
        layout.addWidget(self.head)
        self.row = row
        self.shared = QVBoxLayout()
        self.shared.setContentsMargins(0, 0, 0, 0)
        self.shared.setSpacing(8)
        layout.addLayout(self.shared, 1)
        self.stack = _PageStack(measured=0)         # (every tab the Preview page's height: the viewer one size)
        layout.addWidget(self.stack)
        self.foot = QWidget()
        self.bottom = QHBoxLayout(self.foot)
        self.bottom.setContentsMargins(0, 0, 0, 0)
        self.bottom.setSpacing(6)
        self.bottom.addStretch(1)
        layout.addWidget(self.foot)
        self.bar.currentChanged.connect(self._changed)

    def add_corner(self, widget):
        self.corner.addWidget(widget)

    def add_shared(self, widget, stretch=0):
        """A widget every tab shows, between the tab bar and the tabs' pages."""
        self.shared.addWidget(widget, stretch)

    def add_bottom(self, widget, *, full=False):
        """A button at the right of the bottom row (in line with the list's buttons); ``full``: across the row."""
        if full:
            self.bottom.setStretch(0, 0)            # (the leading stretch gives the row up)
        self.bottom.addWidget(widget, 1 if full else 0)

    def addTab(self, widget, text):
        self.stack.addWidget(widget)
        return self.bar.addTab(text)

    def _changed(self, index):
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)

    def currentIndex(self):
        return self.bar.currentIndex()

    def setCurrentIndex(self, index):
        self.bar.setCurrentIndex(index)

    def currentWidget(self):
        return self.stack.currentWidget()

    def setCurrentWidget(self, widget):
        index = self.stack.indexOf(widget)
        if index >= 0:
            self.bar.setCurrentIndex(index)

    def setTabEnabled(self, index, enabled):
        self.bar.setTabEnabled(index, enabled)


class EditModePage(CatalogueHost, EditorPage):
    title = 'Edit Mode Parts'
    subtitle = 'Create-a-wrestler parts, colours and slots'

    # ================================================================ build
    def build(self, body):
        self.book = DraftBook(self)
        self._part_orders = {}
        self._order_base = None
        self.widths = WidthState(self, install=lambda then: offer_ascii_install(self, then))
        self.part_filters = {}
        self.availability_filters = {}
        self.selection = None
        self.result = None
        self.details_problem = ''
        self.sections = {}
        self.section = None
        self.current_part = None          # (panel, cat, index)
        self._last_model = None
        self._keep_drafts = False
        self._op_running = False
        self._select_after = None
        self._pending_import = None
        self._rename_after = None
        self._defaults_offered = None
        self._preview_request = None
        self._preview_task = None
        self._preview_cancel = Event()
        self._preview_serial = 0
        self._audio_cancel = Event()
        self._audio_cache = OrderedDict()   # (sound, code, project state) -> (pcm, rate): decoded already
        self._play_when_ready = False
        # (no game badge in the page's toolbar: the user, 2026-10-24, "Remove this" — the status bar names the game)
        # Default compatibility for the game's hidden parts: prepared when asked, never on its own (the user,
        # 2026-10-19: "Do not automatically do the default compatibility ... Have a button for this").
        # More… as on the Wrestlers page (the user, 2026-10-20: "Have a 'More...' button where the default
        # compatibility button is. Have the compatibility options here along with the reset options like in the
        # wrestler edit window"): default compatibility, then the resets; at the end of the page's bar.
        self.more = button('More…', tooltip='More actions')
        more_menu = QMenu(self.more)
        more_menu.setToolTipsVisible(True)
        # On the sound lists, an audio file into the chosen sound (the user, 2026-10-24: "Yes, add Import Audio File
        # to More… for sound lists" — the side panel's Import went; the Part frame's Import ports from another game).
        self.action_import_audio = more_menu.addAction('Import audio file…', self.import_audio_current)
        self.action_import_audio.setToolTip('Replace the chosen sound with an audio file (WAV, MP3, FLAC, OGG, ADX, '
                                            'VAG), converted for this slot')
        self.separator_import_audio = more_menu.addSeparator()
        action = more_menu.addAction('Default compatibility for all parts', lambda: self.prepare_defaults())
        action.setToolTip('Give every hidden part of the game its default body-shape compatibility and link the hidden '
                          'attire chains, as edits: Apply changes keeps them, Revert discards them')
        self.action_defaults_selected = more_menu.addAction('Default compatibility for the selected part',
                                                            self.prepare_selected_defaults)
        self.action_defaults_selected.setToolTip('The selected part’s share of the default compatibility')
        more_menu.addSeparator()
        self.action_reset_part = more_menu.addAction('Reset this part to game defaults', self.reset_current_part)
        self.action_reset_selected = more_menu.addAction('Reset the selected parts to game defaults',
                                                         self.reset_selected_parts)
        self.action_reset_list = more_menu.addAction('Reset this list to game defaults', self.reset_current_list)
        more_menu.aboutToShow.connect(self._update_more)
        self.more.setMenu(more_menu)
        self.more_menu = more_menu
        self.defaults_button = self.more            # (where Default compatibility stood)
        self._stance_cache = {}

        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        split = QSplitter(Qt.Orientation.Horizontal)
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
        split.setHandleWidth(FRAME_GAP)             # (the Wrestlers page's gap between its frames)
        split.setChildrenCollapsible(False)
        self.nav = QListWidget()
        self.nav.setObjectName('SectionNav')
        self.nav.setMinimumWidth(205)
        self.nav.setMaximumWidth(260)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.nav.currentItemChanged.connect(self._nav_changed)
        split.addWidget(self.nav)
        # The list chosen, and the side panel, under a bar with the part's name and More… across both, as the
        # Wrestlers page has its bar over its tabs and preview (the user, 2026-10-20: "Also have a bar like image 2
        # for the More buttons").
        detail = QWidget()
        column = QVBoxLayout(detail)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(self._build_header())
        inner = QSplitter(Qt.Orientation.Horizontal)
        inner.setHandleWidth(FRAME_GAP)
        inner.setChildrenCollapsible(False)
        # (not ``self.stack``: that is the page's own stack of body / loading / failed, editor_base)
        self.section_stack = QStackedWidget()
        self.empty = EmptyState('shirt', 'Edit Mode Parts', 'Choose a list on the left.')
        self.section_stack.addWidget(self.empty)
        inner.addWidget(self.section_stack)
        # Preview and Details as tabs with the part's availability badge after them, as the Wrestlers and
        # Promotions pages have theirs (the user, 2026-10-19: "I want the availability button moved from the table
        # to next to the Preview and Details tab above the model viewer ... behave just like the wrestler edit").
        right = SideTabs()
        right.setMinimumWidth(320)
        self.right = right
        from koctool.qt.pages.wrestler_widgets import AvailabilityButton
        self.availability_button = AvailabilityButton()
        self.availability_button.clicked.connect(self.open_availability)
        right.add_corner(self.availability_button)
        self.availability_popup = None
        self._build_availability()
        from koctool.qt.pages.edit_mode_preview import PartPreview
        from koctool.qt.pages.edit_mode_details import PartDetailsPanel
        # The viewer on every tab (the user, 2026-10-19: "I want the viewer to appear for all tabs"), as tall as the
        # frames under it leave (2026-10-21: "Make the model preview taller if needed. All edit part pages to be the
        # same": the frames are one height on every page, so the viewer is too).
        self.preview = PartPreview()
        self.preview.set_view_flexible(VIEW_MINIMUM)
        self.preview.texture_opened.connect(self.open_texture)
        self.preview.shown.connect(lambda _: self._model_shown())
        from koctool.qt.parts_overlay import CornerButton
        self.model_button = CornerButton(self.preview.view, 'external', 'Open in the Model viewer',
                                         self.open_model_page)
        # A sound's player in the viewer's place, as large (2026-10-21: "The sound player to be where the Model
        # preview window is. Same size as it").
        self.sound_card = QWidget()
        sound = QVBoxLayout(self.sound_card)
        sound.setContentsMargins(0, 0, 0, 0)
        sound.setSpacing(8)
        sound.addWidget(label('SOUND', 'section'))
        self.sound_title = label('', 'h2', wrap=True)
        sound.addWidget(self.sound_title)
        from koctool.qt.audio import AudioTransport
        self.audio = AudioTransport()
        sound.addWidget(self.audio, 1)
        # (as tall as the page it shows wants, not its tallest page: a taller page, once made, held the frame tall on
        # every list after it and squeezed the Part frame away under it)
        self.viewer_stack = _PageStack(least=True)
        self.viewer_stack.addWidget(self.preview)
        self.viewer_stack.addWidget(self.sound_card)
        # The viewer in a frame of its own, as the Wrestlers and Referees pages' preview (the user, 2026-10-20: "Put
        # this inside a frame like the wrestler edit, referee edit"); the Part and Textures frames under it.
        self.preview_card = _ViewerCard(padding=FRAME_PADDING, spacing=8)
        self.preview_card.add(self.viewer_stack)
        right.add_shared(self.preview_card, 1)
        self.details = PartDetailsPanel(self)
        preview_holder = self.preview_holder = QWidget()
        side = self.preview_side = QVBoxLayout(preview_holder)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(8)
        # The Part frame (name, texture set, category) above the thumbnails (the user, 2026-10-19).
        side.addWidget(self.details.part_holder)
        self.textures_card = Card(padding=FRAME_PADDING, spacing=6)
        self.textures_panel = self.textures_card
        self.textures_card.add(self.preview.take_textures())
        side.addWidget(self.textures_card)
        side.addStretch(1)
        self.preview_scroll = _fit_scroll()
        self.preview_scroll.setWidget(preview_holder)
        right.addTab(self.preview_scroll, 'Preview')
        # (no Details tab: Manage Part has its frames — the button at the bottom; the user, 2026-10-24, "Add a Manage
        # Part button here and remove the details tab". The panel builds the Part frame, held here)
        self.details.setParent(self)
        self.details.hide()
        # Manage Part at the bottom under the frames, as wide as they are, in line with the list's buttons: the chosen
        # part's models and textures, default colors, body-shape compatibility and attire chain in the KOC Porter's
        # Manage Part window. No Import or Export beside it (the user, 2026-10-24: "Remove the Import and Export
        # button from here. Make the Manage Part button the width of the frame above it": Manage Part replaces and
        # exports the files; the Part frame's Import ports from another game). It keeps its room when hidden, so the
        # two rows stay in line.
        self.manage_button = button('Manage Part', 'layers', clicked=self._manage_clicked,
                                    tooltip='The part’s models and textures, default colors, body-shape '
                                            'compatibility and attire chain')
        policy = self.manage_button.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
        policy.setRetainSizeWhenHidden(True)
        self.manage_button.setSizePolicy(policy)
        right.add_bottom(self.manage_button, full=True)
        inner.addWidget(right)
        # (the table and the side panel share the room 3 : 2, as the Wrestlers page's tabs and preview do)
        inner.setStretchFactor(0, 3)
        inner.setStretchFactor(1, 2)
        column.addWidget(inner, 1)
        split.addWidget(detail)
        split.setStretchFactor(0, 0)                # (the list keeps its width)
        split.setStretchFactor(1, 1)
        self.split, self.inner = split, inner
        self._sized = False
        layout.addWidget(split)
        self._style_nav()
        theme.follow(self, lambda: self._style_nav())
        width_shortcut(self, self.widths)
        self.book.changed.connect(self._drafts_changed)
        self._preview_timer = QTimer(self)
        self._preview_timer.setSingleShot(True)
        self._preview_timer.setInterval(140)
        self._preview_timer.timeout.connect(self._start_preview)

    def _build_header(self):
        """The bar over the list and the side panel, as the Wrestlers page's: the section's icon, the part's name
        and what it is, Edited while it has edits not applied yet, and More…."""
        from koctool.qt.pages.wrestler_widgets import FRAME_PADDING
        from koctool.qt.widgets import IconBadge
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.badge = IconBadge('shirt', None, 42)
        row.addWidget(self.badge)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.name_label = label('', 'h2')
        self.name_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.name_label.setMinimumWidth(1)          # (a long name is cut short rather than widen the page)
        self.subtitle_label = label('', 'muted')
        self.subtitle_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.subtitle_label.setMinimumWidth(1)
        titles.addWidget(self.name_label)
        titles.addWidget(self.subtitle_label)
        row.addLayout(titles, 1)
        # (this part's Edited badge is the page's, left of Apply Changes: edited_state)
        row.addWidget(self.more)
        card.body.addLayout(row)
        self.header_card = card
        return card

    def set_header(self, title, subtitle=''):
        """The bar's name and what it is (the part or entry shown)."""
        self.name_label.setText(title)
        self.name_label.setToolTip(title)
        self.subtitle_label.setText(subtitle)

    def _update_edited_mark(self):
        self.refresh_badge()

    EDITED_ITEM = 'This part'

    def edited_state(self):
        """The part shown (a part list's): yellow while its fields have drafts, green once the project has it changed
        from the disc — a field, or a file imported into it (as its row is tinted); other lists: the page's."""
        part = self._availability_part() if isinstance(self.sections.get(self.section), PartListPanel) else None
        if part is None:
            return super().edited_state()
        from koctool.model.part_details import detail_refs
        try:
            refs = detail_refs(self.catalogue, *part)
        except (IndexError, KeyError, TypeError):
            return ''
        if any(ref in self.book.drafts for ref in refs) or (self.has_pending() and not super().has_pending()):
            return 'changed'            # (a draft, or the PART frame's name being typed: has_pending)
        changed = any(self.book.status(ref) == 'modified' for ref in refs) or self.asset_changed(*part)
        return 'applied' if changed else ''

    def _style_nav(self):
        t = theme.tokens()
        from koctool.qt import icons
        icon_names = {'wrestlers': 'users', 'promotions': 'flag', 'arenas': 'map', 'referees': 'whistle',
                      'part:HEADS': 'user'}
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            key = item.data(Qt.ItemDataRole.UserRole)
            if key is None:
                item.setForeground(t.color('text_faint'))
            else:
                item.setIcon(icons.icon(icon_names.get(key, 'shirt'), t.text_muted))
        self.nav.setStyleSheet(
            f'#SectionNav {{ background: transparent; border: none; }}'
            f'#SectionNav::item {{ padding: 5px 10px; border-radius: 6px; margin: 1px 4px; color: {t.text_muted}; }}'
            f'#SectionNav::item:selected {{ background: {t.accent_soft}; color: {t.text}; font-weight: 600; }}'
            f'#SectionNav::item:hover {{ background: {t.hover}; color: {t.text}; }}')

    def header_subtitle(self):
        return self.subtitle

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._size_split)

    def _size_split(self):
        total = self.split.width()
        if self._sized or total < 700 or self.model is None:      # (the section list sized first: _build_nav)
            return
        self._sized = True
        # The side panel as wide as the Wrestlers page's preview frame at this width (its roster 340 wide, its tabs
        # and preview 700 : 380 of the rest, FRAME_GAP apart), so the resize bar stands where the Wrestlers page has
        # it (the user, 2026-10-20: "Make the edit mode padding and preview frame sizes the same like the wrestler
        # edit").
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP
        nav = self.nav.minimumWidth()
        detail = total - nav - FRAME_GAP
        right = max(320, round((total - 340 - 2 * FRAME_GAP) * 380 / (700 + 380)))
        self.split.setSizes([nav, detail])
        self.inner.setSizes([max(380, detail - right - FRAME_GAP), right])

    def on_project_opened(self):
        super().on_project_opened()
        self._part_orders.clear()
        self._order_base = None
        self._defaults_offered = None
        self._offered_values = {}
        self._last_model = None
        self.result = None
        self.current_part = None
        self._pending_import = None
        self._rename_after = None
        self._select_after = None
        if getattr(self, 'details', None) is not None and self.details.cat is not None:
            self.details.placeholder()      # (another project: the last part's frames are not this one's)

    # ============================================================== loading
    def load(self, context):
        model = open_model(context, self._last_model)
        return model

    def populate(self, model):
        from koctool.model import ascii_font
        self._last_model = model
        self.book.attach(model.catalogue)
        try:
            installed = ascii_font.installed(model.assets.executable, model.assets.profile)
        except Exception:
            installed = False
        self.widths.ascii_installed = installed
        if getattr(self, '_width_project', None) != self.session.current_iso_path:
            self._width_project = self.session.current_iso_path
            self.widths.width = 'half' if installed and self.session.text_width == 'half' else 'full'
        elif self.widths.width == 'half' and not installed:
            self.widths.width = 'full'
        self.widths.changed.emit(self.widths.width)
        if self.selection is None or getattr(self, '_selection_profile', None) != model.assets.profile:
            from koctool.model.edit_mode import EditSelection
            self.selection = EditSelection()
            self._selection_profile = model.assets.profile
        self._build_nav(model)
        # The lists' names as the project's caption textures say (a caption written in Game Text › Edit Mode): read
        # once (the label cache), the list named again when they change (_labels_changed).
        from koctool.qt.pages import game_labels
        if not getattr(self, '_labels_connected', False):
            game_labels.signals.changed.connect(self._labels_changed)
            self._labels_connected = True
        game_labels.load(self.window, self.session.current_iso_path, dict(self.session.archive_edits),
                         dict(self.session.replaced_files), None if model.catalogue.modern else model.assets.profile)
        for key, widget in self.sections.items():
            if key == self.section:
                widget.activate()
        if self._select_after:
            section, cat, index = self._select_after
            self._select_after = None
            self.show_section(section)
            widget = self.sections.get(section)
            if isinstance(widget, PartListPanel):
                for i, (c, _) in enumerate(widget.entries):
                    if c == cat:
                        widget.tabs.setCurrentIndex(i)
                widget.search.clear()
                widget.refresh(index)
        if self.section is None:
            self.show_section('part:HEADS')     # the first section of the list
        self.populate_after()
        QTimer.singleShot(0, self._size_split)
        self.changed()

    def _labels_changed(self):
        """The game's captions read or changed: the lists named again, the one shown still chosen (a method, not a
        lambda: widgets._ColumnFitter says why)."""
        model = getattr(self, '_last_model', None)
        if model is None or self.model is not model:
            return
        self._build_nav(model)
        for row in range(self.nav.count()):
            if self.nav.item(row).data(Qt.ItemDataRole.UserRole) == self.section and self.nav.currentRow() != row:
                self.nav.blockSignals(True)
                self.nav.setCurrentRow(row)
                self.nav.blockSignals(False)

    def _build_nav(self, model):
        modern = model.catalogue.modern
        # Wrestler availability is edited on the Wrestlers page (roster badges, the availability popup), promotion
        # availability on the Promotions page, referee availability on the Referees page and the ring designs'
        # and venues' on the Arenas page (the same). The promotion logo pictures are edited in the Promotions page's
        # logo chooser (Change logo…; the user, 2026-10-23: "Have the option to import and add the promotion logos from
        # this window. Just like how it is on the Edit Mode Parts. Perhaps remove the option from the Edit Mode Parts").
        # The lists named in the game's own words — its wrestler editor's captions (顔, 体型, サングラス, 胸 … コール), the
        # English on hover (the user, 2026-10-24: "Pull these labels from the in game text / texture. THIS NEEDS TO BE
        # FOR EVERYTHING"); Body (its Stance, Body Type, Body Size and Body Shape tabs) by its Body Type's caption.
        from koctool.qt.pages.edit_mode_tables import part_caption
        profile = model.assets.profile
        english_names = [('part:HEADS', 'Heads', 0)] + [
            (f'part:{name}', name.title().replace(' And ', ' and '), 2 if name == 'BODY' else entries[0][0])
            for name, entries in part_sections(modern)]
        self._nav_english = {key: english for key, english, _ in english_names}
        wanted = [('PARTS', None, None)] + [(key, part_caption(profile, cat, english)[0], 'user' if cat == 0 else 'shirt')
                                            for key, english, cat in english_names]
        # (the option names, its OPTION TEXT once, are Game Text's sections: the user, 2026-10-22, "Everything in
        # Edit Mode Parts under OPTION TEXT to be moved to the main text section")
        keys = [w[0] for w in wanted]
        self._nav_info = {key: (title, icon) for key, title, icon in wanted if title}    # (for the bar)
        if getattr(self, '_nav_built', None) == wanted:      # (the same lists in the same game's words)
            return
        from koctool.qt import icons
        self._nav_keys, self._nav_built = keys, wanted
        self.nav.blockSignals(True)
        self.nav.clear()
        t = theme.tokens()
        for key, title, icon in wanted:
            if title is None:
                item = QListWidgetItem(key)
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                from PyQt6.QtGui import QFont
                font = QFont(theme.UI_FONT)
                font.setPointSizeF(7.5)
                font.setBold(True)
                item.setFont(font)
                item.setForeground(theme.tokens().color('text_faint'))
            else:
                item = QListWidgetItem(icons.icon(icon, t.text_muted), title)
                item.setData(Qt.ItemDataRole.UserRole, key)
                english = self._nav_english.get(key)
                if english and english != title:
                    item.setToolTip(english)
            self.nav.addItem(item)
        self.nav.blockSignals(False)
        # As wide as its widest name (with its scroll bar), so no sideways scroll bar appears (the user, 2026-10-19).
        widest = max((self.nav.sizeHintForIndex(self.nav.model().index(r, 0)).width() for r in range(self.nav.count())),
                     default=0)
        width = widest + self.nav.verticalScrollBar().sizeHint().width() + 2 * self.nav.frameWidth() + 6
        if self.nav.minimumWidth() != max(205, min(340, width)):
            self._sized = False                 # (the side panel sized again for the list's new width)
        self.nav.setMinimumWidth(max(205, min(340, width)))
        self.nav.setMaximumWidth(max(260, self.nav.minimumWidth()))
        for key in list(self.sections):
            widget = self.sections.pop(key)
            self.section_stack.removeWidget(widget)
            widget.deleteLater()
        self.section = None

    def _nav_changed(self, current, previous):
        key = current.data(Qt.ItemDataRole.UserRole) if current else None
        if key:
            self.show_section(key)

    def show_section(self, key):
        if self.catalogue is None:
            return
        self._commit_editors()
        self.stop_audio()
        widget = self.sections.get(key)
        if widget is None:
            widget = self._make_section(key)
            self.sections[key] = widget
            self.section_stack.addWidget(widget)
        self.section = key
        self.section_stack.setCurrentWidget(widget)
        if not isinstance(widget, PartListPanel):
            self._arrange_side(None)
        self.availability_button.setVisible(isinstance(widget, PartListPanel))
        # The bar: the section until a part is chosen in it; More… for the part lists.
        title, icon = getattr(self, '_nav_info', {}).get(key, ('', 'shirt'))
        self.badge.set_icon(icon)
        self.set_header(title)
        self.more.setVisible(isinstance(widget, PartListPanel))
        self.manage_button.setVisible(isinstance(widget, PartListPanel))
        self._update_edited_mark()
        for row in range(self.nav.count()):
            item = self.nav.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == key and self.nav.currentRow() != row:
                self.nav.blockSignals(True)
                self.nav.setCurrentRow(row)
                self.nav.blockSignals(False)
        widget.activate()
        self._refit_side()                      # (the list's first entry shown: the panel sized for it at once)

    def _make_section(self, key):
        if key in ('wrestlers', 'promotions', 'arenas', 'referees'):
            return AvailabilityPanel(self, key)
        if key.startswith('part:'):
            name = key[5:]
            if name == 'HEADS':
                return PartListPanel(self, 'Heads', ((0, 'Match'), (15, 'Entrance')))
            entries = dict(part_sections(self.catalogue.modern))[name]
            return PartListPanel(self, name.title().replace(' And ', ' and '), entries)
        raise KeyError(key)

    def _commit_editors(self):
        return self.commit_editors()

    def commit_editors(self):
        """Draft text still being typed (the Details name)."""
        details = getattr(self, 'details', None)
        if details is not None and details.cat is not None and hasattr(details, 'name'):
            try:
                ref = self.catalogue.part(details.cat, details.index)
                if details.name.text() != self.book.value(ref):
                    return self.rename_part(details.cat, details.index, details.name.text(), quiet=False)
            except RuntimeError:
                pass
        return True

    def has_pending(self):
        if super().has_pending() or (self.model is not None and self._part_orders):
            return True
        if self.model is None:
            return False
        details = getattr(self, 'details', None)
        try:
            return bool(details is not None and details.cat is not None and hasattr(details, 'name') and
                        details.name.text() != self.book.value(self.catalogue.part(details.cat, details.index)))
        except RuntimeError:
            return False

    # ============================================================ drafts
    def pending(self):
        if self.book.catalogue is None:
            return {}
        return self.book.pending({'part_orders': dict(self._part_orders), 'order_base': self._order_base})

    def discard(self):
        if self._keep_drafts:
            self._keep_drafts = False
            return
        self._part_orders.clear()
        self._order_base = None
        if hasattr(self, 'book'):
            self.book.clear()

    def stage(self, model, drafts, *, paint_defaults=True):
        c = model.catalogue
        extra = getattr(drafts, 'extra', {})
        orders = extra.get('part_orders')
        if orders and self._order_snapshot(c) != extra.get('order_base'):
            raise ValueError('The part catalogue changed in another editor. Click Revert to reload it, then reorder again.')
        for ref, value in drafts.items():
            if is_text(ref):
                message = text_width.validate(c, ref, value)
                if message:
                    raise ValueError(f'{self.describe_ref_long(c, ref)}: {message}')
        from koctool.qt.pages.text import _staged
        changes, plan, executable = c.stage_many(dict(drafts), restore=set(drafts.restore) & set(drafts),
                                                  part_orders=orders)
        edits, files = _staged(model.assets, changes, plan, executable)
        if orders:
            from koctool.model.head_order import remap_replacement
            maps = {cat: {old: new for new, old in enumerate(order)} for cat, order in orders.items()}
            # Metadata can also live in the model archive. Its payloads and
            # existing build plan are identical after updating row references.
            for key, edit in model.archive_edits.items():
                if key == c.source.iso_key:
                    continue
                mapped = {i: remap_replacement(value, maps) for i, value in edit.replacements.items()}
                if any(value is not edit.replacements[i] for i, value in mapped.items()):
                    edits[key] = replace(edit, replacements=mapped)
        hair_fields = [(ref, value) for ref, value in drafts.items() if ref.kind == 'part_palette'
                       and ref.extra in (0, 15) and ref.size == 1]
        if paint_defaults and c.modern and hair_fields:
            from koctool.model.part_details import preview_assets
            from koctool.model.painted_hair import changed_texture
            from koctool.projects.project_replacements import ArchiveEdit
            # Resolve selectors after field edits and before reordering the rows.
            assets = preview_assets(c, drafts, restore=drafts.restore)
            key = assets.iso_key
            base = edits.get(key) or model.archive_edits.get(key)
            replacements = dict(base.replacements if base else assets.replacements)
            textures = {}
            for ref, value in hair_fields:
                update = changed_texture(assets, ref.extra, ref.index, value)
                if update is None:
                    continue
                number, raw, mapping = update
                row = ('part', ref.extra, maps.get(ref.extra, {}).get(ref.index, ref.index) if orders else ref.index)
                if number in textures and textures[number][0] != value:
                    raise ValueError('These heads share one painted texture. Choose the same default hair colour '
                                     'for both, or set the colours on individual wrestler attires.')
                textures.setdefault(number, (value, raw, mapping, []))[3].append(row)
            for number, (_, raw, mapping, rows) in textures.items():
                previous = replacements[number-1]
                replacements, texture_plan = assets.stage_bytes(number, raw, changes=replacements,
                    path=f'file{number}-head-palette.tm2')
                replacements[number-1] = replace(replacements[number-1], painted_hair=mapping,
                    row_keys=tuple(dict.fromkeys((*previous.row_keys, *rows))))
            if textures:
                edits[key] = (replace(base, replacements=replacements) if base else
                              ArchiveEdit(assets.document, replacements, assets.game, None, assets.baseline))
                files[key] = texture_plan
        return edits, files

    def _commit(self, edits, files):
        defaults = self._defaults_offered
        if self._part_orders:
            if self.current_part is not None:
                _, cat, index = self.current_part
                order = self._part_orders.get(cat, ())
                if index in order:
                    self._select_after = (self.section, cat, order.index(index))
            if self.selection is not None:
                for cat, order in self._part_orders.items():
                    if self.selection.choices.get(cat) in order:
                        self.selection.choices[cat] = order.index(self.selection.choices[cat])
        super()._commit(edits, files)
        if isinstance(defaults, int) and self.session.edit_mode_defaults_version < defaults:
            self.session.edit_mode_defaults_version = defaults
            self.session._mark_unsaved()
            self._defaults_offered = None

    def _drafts_changed(self):
        for widget in self.sections.values():
            widget.refresh_values()
        self._update_availability_badge()
        self._update_edited_mark()
        self.details.refresh_states()
        self.changed()

    def prepare_selected_defaults(self):
        """Default compatibility for the part(s) selected in the list only (the menu's Selected part)."""
        if self.current_part is None:
            return
        panel, cat, index = self.current_part
        parts = set(panel.selected() or [index]) if hasattr(panel, 'selected') else {index}
        self.prepare_defaults(only=(cat, parts))

    def prepare_defaults(self, only=None):
        """The game's hidden parts given their default body-shape compatibility and their hidden attire chains
        linked (the legacy first-open defaults), as drafts: asked for with the Default compatibility menu, never on
        its own (the user, 2026-10-19: "Do not automatically do the default compatibility"). ``only``: (cat, row
        indices) to prepare those parts' share of the defaults alone (Selected part)."""
        model = self.model
        if model is None or self.busy or self._op_running:
            return
        from koctool.model.part_project_defaults import VERSION
        catalogue = model.catalogue
        self.defaults_button.setEnabled(False)

        def work(context):
            from koctool.model.part_project_defaults import first_open_values
            return first_open_values(catalogue)

        def done(result):
            values, chains = result
            if self.model is not model:
                return
            if only is not None:
                cat, parts = only
                values = {ref: value for ref, value in values.items() if ref.extra == cat and ref.index in parts}
            fresh = {ref: value for ref, value in values.items()
                     if ref not in self.book.drafts and self.book.value(ref) != value}
            for ref, value in fresh.items():
                self.book.set(ref, value, emit=False)
            self.book.changed.emit()
            which = 'the selected part' if only is not None and len(only[1]) == 1 else \
                'the selected parts' if only is not None else 'hidden parts'
            if fresh:
                self._defaults_offered = VERSION
                linked = f', {len(chains)} hidden attire chains linked' if only is None else ''
                self.window.toast(f'Default compatibility prepared for {which}: {len(fresh)} fields{linked}. Apply '
                                  'changes to keep them.', 'success')
            else:
                self.window.toast(f'{which[0].upper()}{which[1:]} already '
                                  f'{"has" if which == "the selected part" else "have"} the default compatibility: '
                                  'nothing to prepare.')
            if self.details.cat is not None:
                self.details.reload()
            self.changed()

        def finished():
            self.defaults_button.setEnabled(True)
        run_task(work, done=done, finished=finished)

    def revert(self):
        self._defaults_offered = None
        if self._part_orders and self.snapshot is not None and self.snapshot != project_token(self.session):
            self.discard()
            self.reload(force=True)
            return
        super().revert()

    def refresh_buttons(self):
        super().refresh_buttons()
        panel = self.sections.get(self.section)
        if isinstance(panel, PartListPanel):
            panel.refresh_reorder_button()

    # ======================================================== host protocol
    def describe_ref_long(self, c, ref):
        if ref.kind == 'part':
            return f'Part {ref.index:04X} in {c.assets.text.title(ref.extra)}'
        return {'indexed': f'String {ref.index + 1}', 'fixed': f'Label at 0x{ref.index:X}',
                'move': f'Move name {ref.index + 1}', 'exe': f'Executable label 0x{ref.index:X}'}.get(ref.kind, ref.kind)

    # ================================================================ parts
    @property
    def assets(self):
        return self.catalogue.assets if self.catalogue is not None else None

    def asset_changed(self, cat, index):
        """True when a project replacement records this option (imports)."""
        key = ('part', cat, index)
        for edit in self.session.archive_edits.values():
            for value in edit.replacements.values():
                if key in getattr(value, 'row_keys', ()):
                    return True
        return False

    def _arrange_side(self, cat):
        """The side panel for the list shown. Body › Stance: the viewer taller and playing the stance, only the
        Part frame under it, no textures and no Details tab (the user, 2026-10-19: "For stances under Body, just
        for this page, extend the preview frame and have the correct stance animation playing"). Every other part:
        the fixed viewer, the Part frame and textures in Preview, the rest in Details."""
        stance = cat == 1
        # Nothing of a model shown (an audio entry, a None option): no Textures frame, no Details tab, on every part
        # list (the user, 2026-10-20: "When there is no model do not show the TEXTURES frame or Details tab. Across all
        # of the edit mode parts"); Manage Part shown on every part list, greyed.
        model = self.preview.showing_model()
        extras = not stance and model
        self.textures_panel.setVisible(extras)
        listed = isinstance(self.sections.get(self.section), PartListPanel)
        self.manage_button.setVisible(listed)
        self.manage_button.setEnabled(bool(extras) and self.current_part is not None)
        # The Part frame stays straight under the viewer, which takes the rest of the panel, on the first stance shown
        # and every one after (the user, 2026-10-20: "I want the edit name part to appear under the viewer ... When
        # you click on another stance, it looks like image 2. I don't want that"): the tab's page is as tall as its
        # frames, whatever they are.
        self._refit_side()

    def _refit_side(self):
        """The Preview tab's page measured again after its frames changed (shown, hidden, rebuilt)."""
        _laid_out(self.preview_holder)
        self.preview_scroll.measured()

    def _model_shown(self):
        """The viewer went from a model to a message or back: the side panel follows (_arrange_side)."""
        part = self.current_part if isinstance(self.sections.get(self.section), PartListPanel) else None
        self._arrange_side(part[1] if part else None)

    def part_selected(self, panel, cat, index):
        self.current_part = (panel, cat, index) if index is not None else None
        self._update_availability_badge()
        self._update_edited_mark()
        if index is None:
            self.set_header(getattr(panel, 'title', ''))
            self.preview.show_message('No Part', 'No entries match the current filters.')
            self.details.placeholder()
            self.manage_button.setEnabled(False)
            return
        self.details.load(cat, index)           # (its Part frame is in the Preview tab: always loaded)
        self._arrange_side(cat)
        self.request_part_preview(cat, index)
        self._refit_side()                      # (as the preview left it, before the panel is painted)

    def details_changed(self, cat, index):
        for widget in self.sections.values():
            if isinstance(widget, PartListPanel):
                widget.refresh_values()
        self.refresh_preview()

    def show_details(self, cat, index):
        """A part's details (a double-click on its row): Manage Part, which has them since the Details tab went."""
        if self.manage_button.isEnabled():
            self.import_part(cat, index, 'manage')

    def _manage_clicked(self, _=False):
        if self.current_part is not None:
            _, cat, index = self.current_part
            self.import_part(cat, index, 'manage')

    def refresh_preview(self):
        if self.current_part is not None:
            _, cat, index = self.current_part
            self.request_part_preview(cat, index)

    def rename_part(self, cat, index, value, *, quiet=True):
        ref = self.catalogue.part(cat, index)
        message = text_width.validate(self.catalogue, ref, value)
        if message:
            self.window.toast(f'{self.describe_ref_long(self.catalogue, ref)}: {message}', 'warning')
            return False
        self.book.set(ref, value)
        self.changed()
        if self.current_part is not None and self.current_part[1:] == (cat, index):
            self.set_header(*self.part_titles(cat, index))
        return True

    def convert_name(self, ref, width):
        value = text_width.convert(self.book.value(ref), width)
        self.rename_part(ref.extra, ref.index, value)

    def copy_text(self, text):
        QApplication.clipboard().setText(text)

    # ============================================================ availability
    def _build_availability(self):
        """The availability popup's controls (opened from the badge beside the Preview and Details tabs), as the
        Promotions page's: Available / Unlockable / Hidden and the stored value, with its reset."""
        from koctool.qt.pages.promotion_widgets import AvailabilityEditor
        from koctool.qt.pages.wrestler_widgets import FieldRow
        self.availability = AvailabilityEditor()
        self.availability.edited.connect(self._availability_edited)
        self.availability.invalid.connect(self._availability_invalid)
        self.availability_row = FieldRow('Availability', self.availability, extras_width=0,
                                         tooltip='Whether this part is in the game’s Edit Mode lists, unlocked by the '
                                                 'game, or hidden; the second box is the stored value. Its body-shape '
                                                 'compatibility (Details) is kept either way.')
        self.availability_row.reset_requested.connect(self.reset_availability)
        self.availability_error = label('', 'error', wrap=True)
        self.availability_error.hide()

    def _availability_part(self):
        """(cat, index) of the part the badge stands for, or None."""
        if self.current_part is None or self.catalogue is None:
            return None
        _, cat, index = self.current_part
        return cat, index

    def _update_availability_badge(self):
        part = self._availability_part()
        if part is None:
            self.availability_button.set_state(None)
            self.availability_button.setEnabled(False)
            self.availability_button.setToolTip('')
            return
        cat, index = part
        c = self.catalogue
        maskref, flagref = availability.refs(c, cat, index)
        mask, flag = self.book.value(maskref), self.book.value(flagref)
        state = availability.state(mask, flag, c.modern)
        protected = availability.protected(cat, c.assets.category(cat)[index], c.modern)
        from koctool.qt.pages.edit_mode_tables import LABELS
        self.availability_button.set_state(state)
        self.availability_button.setEnabled(not protected)
        self.availability_button.setToolTip(
            'Entrance calls 0136–014F keep their original availability' if protected else
            f'Availability: {LABELS[state]} (click to change it)'
            + (' · hidden by its empty body-shape compatibility' if not mask and state == 0 else ''))
        if self.availability_popup is not None and self.availability_popup.isVisible():
            self._fill_availability()

    def _fill_availability(self):
        part = self._availability_part()
        if part is None:
            return
        cat, index = part
        c = self.catalogue
        from koctool.model.availability_values import policy
        maskref, flagref = availability.refs(c, cat, index)
        mask, flag = self.book.value(maskref), self.book.value(flagref)
        hidden = availability.hidden_flag(c.modern)

        def classify(value):
            return availability.state(1, value, c.modern)
        shown = flag if mask or classify(flag) == 0 else hidden     # (an empty compatibility hides it whatever the flag)
        original = (self.book.original(flagref), self.book.original(maskref))
        self.availability.configure(shown, original[0], policy(c, flagref), hidden, classify)
        changed = flagref in self.book.drafts or maskref in self.book.drafts
        differs = (flag, mask) != original
        self.availability_row.set_state('changed' if changed else 'applied' if differs else '', resettable=differs)

    def open_availability(self):
        """The availability popup under the badge (as the Wrestlers and Promotions pages)."""
        if self._availability_part() is None:
            return
        self._fill_availability()
        self._availability_invalid('')
        if self.availability_popup is None:
            from koctool.qt.pages.promotions import AvailabilityPopup
            self.availability_popup = AvailabilityPopup(self)
        self.availability_popup.open_at(self.availability_button)

    def _availability_invalid(self, text):
        self.availability_error.setText(text)
        self.availability_error.setVisible(bool(text))
        if self.availability_popup is not None:
            self.availability_popup.adjustSize()

    def _availability_edited(self, value):
        part = self._availability_part()
        if part is None or self.busy or self._op_running:
            return
        cat, index = part
        c = self.catalogue
        maskref, flagref = availability.refs(c, cat, index)
        mask = self.book.value(maskref)
        if availability.state(1, value, c.modern) != 0:
            mask = availability.enabled_mask(c, cat, index, mask)      # (a part shown needs a body shape)
        self.book.set(maskref, mask, restore=False, emit=False)
        self.book.set(flagref, value, restore=False, emit=False)
        self.book.changed.emit()
        self.changed()
        if self.details.cat == cat and self.details.index == index:
            self.details.reload()

    def reset_availability(self):
        """The disc's own availability back: its flag and body-shape compatibility both (a part made available
        was given a body shape; the disc's empty one hides it again)."""
        part = self._availability_part()
        if part is None:
            return
        cat, index = part
        c = self.catalogue
        for ref in availability.refs(c, cat, index):
            self.book.set(ref, self.book.original(ref), restore=True, emit=False)
        self.book.changed.emit()
        self.changed()
        if self.details.cat == cat and self.details.index == index:
            self.details.reload()

    # ================================================================ More…
    def _more_target(self):
        """(cat, the current row, the selected rows) of the part list shown, or None."""
        if self.current_part is None or self.current_part[2] is None:
            return None
        panel, cat, index = self.current_part
        rows = list(dict.fromkeys(panel.selected() or [index])) if hasattr(panel, 'selected') else [index]
        return cat, index, rows

    def _sound_code(self, cat, index):
        """The sound a sound list's entry plays (its catalogue sound ID), or None: not a sound list, or no sound."""
        c = self.catalogue
        if c is None or not sound_category(cat, c.modern):
            return None
        source = c.assets.category(cat)[index]['source']
        if source & 0xFFFF == 0xFFFF:
            return None
        from koctool.model.wrestler_audio import catalogue_sound_id
        return catalogue_sound_id(c.assets.profile, source)

    def import_audio_current(self):
        """More… › Import audio file… : an audio file into the chosen entry's sound."""
        target = self._more_target()
        if target is None or self.busy or self._op_running:
            return
        code = self._sound_code(*target[:2])
        if code is not None:
            self.import_sound_file(f'entrance.{target[0]}', code)

    def _update_more(self):
        target = self._more_target()
        ready = target is not None and not (self.busy or self._op_running)
        many = target is not None and len(target[2]) > 1
        sound = target is not None and bool(sound_category(target[0], self.catalogue.modern))
        self.action_import_audio.setVisible(sound)
        self.separator_import_audio.setVisible(sound)
        self.action_import_audio.setEnabled(sound and ready and self._sound_code(*target[:2]) is not None)
        self.action_defaults_selected.setEnabled(ready)
        self.action_defaults_selected.setText('Default compatibility for the selected parts' if many else
                                              'Default compatibility for the selected part')
        self.action_reset_part.setEnabled(ready)
        self.action_reset_selected.setVisible(many)
        self.action_reset_selected.setEnabled(ready)
        self.action_reset_list.setEnabled(ready)

    def reset_current_part(self):
        target = self._more_target()
        if target is not None:
            self.reset_parts(target[0], [target[1]])

    def reset_selected_parts(self):
        target = self._more_target()
        if target is not None:
            self.reset_parts(target[0], target[2])

    def reset_current_list(self):
        target = self._more_target()
        if target is not None:
            self.reset_parts(target[0], list(range(len(self.assets.category(target[0])))))

    def toggle_part(self, cat, index):
        if self.busy or self._op_running:
            return
        c = self.catalogue
        row = c.assets.category(cat)[index]
        if availability.protected(cat, row, c.modern):
            self.status('Entrance calls 0136–014F retain their original availability.')
            return
        from koctool.model.availability_values import cycle, policy
        maskref, flagref = availability.refs(c, cat, index)
        mask, flag = self.book.value(maskref), self.book.value(flagref)
        state = availability.state(mask, flag, c.modern)
        flag = cycle(self, flagref, flag, self.book.original(flagref), state, policy(c, flagref),
                     availability.hidden_flag(c.modern))
        mask = availability.enabled_mask(c, cat, index, mask)
        self.book.set(maskref, mask, restore=False, emit=False)
        self.book.set(flagref, flag, restore=False, emit=False)
        self.book.changed.emit()
        self.changed()
        if self.details.cat == cat and self.details.index == index:
            self.details.reload()

    def unlock_parts(self, cat, parts):
        c = self.catalogue
        changed = 0
        for index in parts:
            row = c.assets.category(cat)[index]
            if availability.protected(cat, row, c.modern):
                continue
            maskref, flagref = availability.refs(c, cat, index)
            mask = self.book.value(maskref) or availability.enabled_mask(c, cat, index, 0)
            self.book.set(maskref, mask, restore=False, emit=False)
            self.book.set(flagref, 0, restore=False, emit=False)
            changed += 1
        self.book.changed.emit()
        self.changed()
        self.status(f'{changed} selected entries unlocked.')

    def open_part(self, cat, index):
        """Go to a part: its list shown on its tab, the part selected (the list's search and filters cleared when they
        hide it), the side panel's tab kept (from an attire chain: the next part's chain in Details)."""
        key = 'part:HEADS' if cat in (0, 15) else next(
            (f'part:{name}' for name, entries in part_sections(self.catalogue.modern)
             if any(c == cat for c, _ in entries)), None)
        if key is None:
            return
        tab = self.right.currentIndex()
        self.show_section(key)
        panel = self.sections[key]
        page = next((n for n, (c, _) in enumerate(panel.entries) if c == cat), None)
        if page is not None and panel.tabs.currentIndex() != page:
            panel.tabs.setCurrentIndex(page)
        if panel.model.index_of(index) is None:     # (hidden by the list's search or filters: shown again)
            panel.search.blockSignals(True)
            panel.search.clear()
            panel.search.blockSignals(False)
            panel.filters_state.update(category='All', duplicates='All', show='All', unlock='All')
            panel.refresh()
        panel.select(index)
        if self.right.bar.isTabVisible(tab):
            self.right.setCurrentIndex(tab)

    def reset_parts(self, cat, parts):
        """Parts back to the disc's values, every field of them: name, IDs, links, colours, availability and their
        body-shape compatibility (the user, 2026-10-21: "The reset parts buttons to reset body shape compatibility
        too": a hidden part was given the default compatibility, the Default compatibility menu's, not the disc's)."""
        from koctool.model.part_details import detail_refs
        c = self.catalogue
        for index in parts:
            for ref in detail_refs(c, cat, index):
                self.book.set(ref, self.book.original(ref), restore=True, emit=False)
        self.book.changed.emit()
        self.changed()
        if self.current_part and self.details.cat is not None:
            self.details.reload()
        # (the preview as the part is now: its texture set, model and colours the disc's again; the user, 2026-10-21,
        # "When resetting the part, the preview doesn't update accordingly")
        if self.current_part is not None and self.current_part[1] == cat and self.current_part[2] in parts:
            self.set_header(*self.part_titles(cat, self.current_part[2]))
            self.refresh_preview()
        self.status('Selected parts reset to their original values. Imported files are kept; use Changes & '
                               'Build to revert them.')

    # ============================================================== preview
    def request_part_preview(self, cat, index):
        c = self.catalogue
        if sound_category(cat, c.modern) or (cat == 18 and c.modern):
            if sound_category(cat, c.modern):
                # (the sound as the entry has it now: a Sound ID chosen in the Part frame plays at once, before it is
                # applied; the user, 2026-10-21, "Changing Sound ID doesn't do anything")
                self.show_sound_panel(f'entrance.{cat}', self.part_sound(cat, index),
                                      self.book.value(c.part(cat, index)), shown=self.part_source(cat, index))
            else:
                self.viewer_stack.setCurrentWidget(self.preview)
                self.preview.show_message('No Model Preview', 'Entrance sunglasses are drawn with the entrance head.')
            return
        self.viewer_stack.setCurrentWidget(self.preview)
        self.stop_audio()
        self.set_header(*self.part_titles(cat, index))
        self.queue_preview(('part', cat, index))

    def part_titles(self, cat, index):
        """The bar's name and line under it: the part's name; its category, row and ID."""
        c = self.catalogue
        name = self.book.value(c.part(cat, index))
        source = self.part_source(cat, index)       # (as it is now: a texture set chosen shows at once)
        from koctool.qt.pages.edit_mode_tables import part_caption
        kind = part_caption(c.assets.profile, cat, c.assets.text.title(cat))[0]     # (the game's caption: 顔, 胸 …)
        return display(name) or '(unnamed)', f'{kind}  ·  Row {index:04X}  ·  ID {source:04X}'

    def availability_selected(self, panel, row):
        self.stop_audio()
        self.viewer_stack.setCurrentWidget(self.preview)
        self.current_part = None
        self.details.placeholder('Availability lists have no part details. Use Availability… for unlock values.')
        if row is None:
            self.preview.show_message('No Selection', 'No entries match the current filters.')
            return
        self.set_header(row.name, '  ·  '.join(bit for bit in (f'ID {row.id:04X}', row.promotion) if bit))
        kind = panel.kind
        if kind == 'promotions':
            self.queue_preview(('logo', panel.bank_id, row.id))
        elif kind == 'arenas':
            if row.reserved:
                self.preview.show_message('No Texture Set', 'This Red ring has no native texture set.')
            elif panel.bank_id == 0:
                self.preview.show_message('Venue', f'Venue {row.id:04X} – {row.name}. Venues have no model preview.',
                                          'map')
            else:
                self.queue_preview(('ring', row.id))
        elif row.appearance is None:
            self.preview.show_message('No Appearance', 'Empty custom-wrestler slot.' if row.reserved else
                                      'This entry has no stored appearance.')
        else:
            self.queue_preview(('appearance', row.appearance))

    def queue_preview(self, request):
        self._preview_request = request
        self._preview_cancel.set()
        self.preview.show_loading()
        self._preview_timer.start()

    def preview_palette(self, cat, index, channel, kind, value):
        """Live preview of an unconfirmed colour choice (Details or the colour row)."""
        if self.selection is None:
            return
        state = copy.deepcopy(self.result['state']) if self.result else None
        if state is None:
            return
        try:
            with self.assets.catalogue():
                from koctool.model.part_colour_transfer import preview_palette_key
                key = preview_palette_key(self.catalogue.modern, cat, channel)
                state.select_palette(self.assets.profile, key, value)
        except Exception:
            return
        self.queue_preview(('state', state))

    def _start_preview(self):
        if self._preview_task is not None and not self._preview_task.finished:
            self._preview_cancel.set()
            self._preview_timer.start()
            return
        request = self._preview_request
        if request is None or self.model is None:
            return
        self._preview_cancel = cancelled = Event()
        self._preview_serial += 1
        serial = self._preview_serial
        model = self.model
        drafts = dict(self.book.drafts)
        restore = set(self.book.restore)
        previous = copy.deepcopy(self.selection)
        kind = request[0]
        snapshot = self.snapshot_session()
        stance_cache = self._stance_cache

        def work(context):
            from koctool.model.part_details import preview_assets
            assets = model.assets
            note = ''
            if drafts and kind in ('part', 'state'):
                try:
                    assets = preview_assets(model.catalogue, drafts, restore=restore)
                except (ValueError, UnicodeError, KeyError, IndexError) as exc:
                    note = f'Preview without pending changes: {exc}'
            if kind == 'part':
                _, cat, index = request
                state, whole = self._preview_state(assets, previous, cat, index, drafts)
                result = assets.prepare(state, cancelled, complete=whole)
                stance = None
                if cat == 1 and result is not None and not result.get('unavailable'):
                    # (the stance's own animation, as the Wrestlers page plays it)
                    from koctool.qt.pages.wrestler_preview import _prepare_stance
                    try:
                        stance = _prepare_stance(assets, result, state, (snapshot.iso, snapshot.edits, snapshot.files),
                                                 stance_cache, cancelled)
                    except (ValueError, OSError, IndexError, KeyError) as exc:
                        stance = exc
                return result, whole, note, stance
            if kind == 'state':
                return assets.prepare(request[1], cancelled), False, note
            if kind == 'appearance':
                state = request[1].selection(assets)
                return assets.prepare(state, cancelled, complete=True), True, note
            if kind == 'ring':
                from koctool.model.arena_preview import prepare_ring
                return prepare_ring(assets, request[1], cancelled), False, note
            if kind == 'logo':
                from koctool.model.promotion_logos import SPECS, decode_logo, logo_bank
                spec = SPECS[assets.profile]
                source = model.catalogue.source
                data = source.read(request[1])
                p = 16 + request[2] * spec.stride + spec.offset
                logo = int.from_bytes(data[p:p + spec.size], 'little')
                logos = logo_bank(source)               # (KOC II: the logos the project added too)
                if 0 <= logo < logos.count:
                    return ('image', decode_logo(source.read(logos.numbers[logo]))), False, note
                return None, False, 'This promotion has no logo.'
            return None, False, note

        def done(value):
            if serial != self._preview_serial or cancelled.is_set():
                return
            result, whole, note, *rest = value
            stance = rest[0] if rest else None
            if result is None:
                self.preview.show_message('No Preview', note or 'This option has no model preview.')
                return
            if isinstance(result, tuple) and result[0] == 'image':
                self.preview.show_image(result[1], 'Promotion logo')
                return
            if kind in ('part', 'state', 'appearance') and 'state' in result:
                self.result = result
                self.selection = copy.deepcopy(result['state'])
            self.preview.show_result(result, whole)
            if isinstance(stance, tuple):
                # The new stance drawn in its first pose from the start, never the model's T-pose before the animation
                # (the user, 2026-10-20: "The model also goes into the t-pose before updating the animation"); the
                # camera still fitted as before (nothing is drawn until this returns).
                motion, pose, first = stance
                self.preview.view.fit_motion()      # (framed as Reset camera frames it: the opened zoom is Reset's)
                self.preview.view.set_frame_geometry(first)
                self.preview.play_pose(motion, pose)
            if isinstance(stance, Exception):
                note = (note + ' · ' if note else '') + f'Stance unavailable: {stance}'
            if note:
                self.preview.status.setText(note)
            self._preview_ready(result)

        def failed(exc):
            from concurrent.futures import CancelledError
            if serial == self._preview_serial and not isinstance(exc, CancelledError):
                self.preview.show_message('Preview Unavailable', str(exc))

        def finished():
            if self._preview_request is not request and self._preview_request is not None:
                self._preview_timer.start()
        self._preview_task = run_task(work, done=done, failed=failed, finished=finished)

    def _preview_state(self, assets, previous, cat, index, drafts):
        from koctool.model.edit_mode import EditSelection
        previous = previous or EditSelection()
        if cat == 1:
            from koctool.model.move_preview_actors import actor_selection
            from koctool.model.wrestler_records import WrestlerRecords
            state = actor_selection(WrestlerRecords(assets), 0)
            state.choices[1] = index
            state.active = 1
            return state, True
        from koctool.model.part_preview import preview_selection
        state = preview_selection(assets, previous, cat, index)
        if not self.catalogue.modern:
            self._apply_colour_drafts(assets, state, drafts)
        return state, False

    def _apply_colour_drafts(self, assets, state, drafts):
        """Red/Green palettes come from the drafted Default colors (legacy apply_colour_drafts)."""
        from koctool.model.part_preview import apply_garment_colours
        from koctool.model.wrestler_appearance import fabric_default_value
        c = self.catalogue
        for cat, index in state.choices.items():
            if cat not in (*range(6, 15), 17):
                continue
            for channel in (0, 1):
                ref = c.part_palette(cat, index, channel)
                if ref in drafts:
                    state.palettes[f'{cat}.{channel}'] = fabric_default_value(assets, drafts[ref])
        apply_garment_colours(assets, state)
        if state.active in (0, 15):
            from koctool.model.head_defaults import head_default_field, valid_head_default
            from koctool.model.part_colour_transfer import menu_colour
            cat = state.active
            index = state.choices.get(cat)
            if index is None:
                return
            flag_ref = c.part_head_flags(cat, index)
            if flag_ref in drafts:
                flags = list(state.head_flags)
                flags[int(cat == 15)] = drafts[flag_ref]
                state.head_flags = tuple(flags)
            for key, kind, ch in (('skin', 'skin', 0), ('hair', 'hair', 0), (f'{cat}.0', 'fabric', 0),
                                  (f'{cat}.1', 'fabric', 1)):
                field_ = head_default_field(assets, state, cat, kind, ch)
                if field_ is None:
                    continue
                ref = c.part_palette(*field_)
                if ref not in drafts:
                    continue
                raw = drafts[ref]
                if kind == 'skin' or valid_head_default(assets, raw, kind):
                    state.palettes[key] = menu_colour(assets, raw, kind)
                else:
                    state.palettes.pop(key, None)

    def _preview_ready(self, result):
        request = self._pending_import
        if request is None:
            return
        cat, index, from_iso = request
        state = result.get('state')
        if state is None or state.active != cat or state.choices.get(cat) != index:
            return
        self._pending_import = None
        if not self.preview.visible_blocks():
            self.window.toast('This option has no model or texture to import into.', 'warning')
            return
        if from_iso == 'manage':
            self.open_manage_part(result)
        elif from_iso:
            self.open_game_import(result)
        else:
            self.open_variations(result)

    # ================================================================ audio
    def show_sound_panel(self, key, code, name, shown=None):
        """A sound in the player (``code``: its bank's code; ``shown``: the ID the entry shows, its Sound ID box's)."""
        self.stop_audio()
        shown = code if shown is None else shown
        self.set_header(display(name) or 'Sound', f'Sound ID {shown:04X}')
        self.preview.show_message('Audio Entry', 'Audio entries have no model or texture.', 'music')
        self.viewer_stack.setCurrentWidget(self.sound_card)     # (the player in the viewer's place, as large)
        self.sound_title.setText(f'{display(name)} · {shown:04X}' if code != 65535 else 'None')
        self._sound_shown = shown
        self.audio.unload()
        self._sound_key = (key, code)
        # Decoded at once, so it is ready to play the moment it is asked for (the user, 2026-10-21: "When selecting
        # an audio track record in the edit mode part, ensure that it decodes and is ready for playback").
        self._prepare_sound(key, code, name)

    def _prepare_sound(self, key, code, name, play=False):
        """The sound decoded in the background (or taken from those decoded for this project state) and loaded
        into the player; played when ``play`` (or when asked while it decoded)."""
        self._audio_cancel.set()
        self._audio_cancel = cancelled = Event()
        self._play_when_ready = play
        if code == 65535 or self.model is None:
            return
        from koctool.qt.pages.editor_base import project_token
        cache_key = (key, code, project_token(self.session))
        cached = self._audio_cache.get(cache_key)
        if cached is not None:
            self._audio_cache.move_to_end(cache_key)
            self._sound_loaded(cached, name, code)
            return
        details = self.catalogue.details
        iso, edits, files = self.session.current_iso_path, dict(self.session.archive_edits), dict(self.session.replaced_files)
        self.sound_title.setText(f'{display(name)} · {getattr(self, "_sound_shown", code):04X} · decoding…')

        def work(context):
            from koctool.model.wrestler_audio import prepare_audio
            return prepare_audio(details, key, code, iso, edits, files, cancelled)

        def done(result):
            if cancelled.is_set() or result is None:
                return
            self._audio_cache[cache_key] = result
            while len(self._audio_cache) > 24:  # (the last two dozen sounds heard)
                self._audio_cache.popitem(last=False)
            self._sound_loaded(result, name, code)

        def failed(exc):
            if not cancelled.is_set():
                self.sound_title.setText(f'Audio preview: {exc}')
        run_task(work, done=done, failed=failed)

    def _sound_loaded(self, result, name, code):
        pcm, rate = result
        self.sound_title.setText(f'{display(name)} · {getattr(self, "_sound_shown", code):04X}')
        self.audio.load(pcm, rate)
        if self._play_when_ready:
            self._play_when_ready = False
            self.audio.toggle()

    def part_source(self, cat, index):
        """A part's ID (an audio entry's Sound ID) as it is now, drafted or not."""
        from koctool.model import part_details
        return self.book.value(part_details.ref(self.catalogue, cat, index, 'source')) & 0xFFFF

    def part_sound(self, cat, index):
        """An audio entry's sound (its bank's code) as the entry has it now, its Sound ID drafted or not."""
        from koctool.model.wrestler_audio import catalogue_sound_id
        return catalogue_sound_id(self.catalogue.assets.profile, self.part_source(cat, index))

    def play_part(self, cat, index):
        c = self.catalogue
        self.play_sound(f'entrance.{cat}', self.part_sound(cat, index), self.book.value(c.part(cat, index)))

    def play_sound(self, key, code, name=''):
        """Play a sound: at once when it is the one selected and decoded already; else once it is."""
        if code == 65535 or self.model is None:
            return
        if getattr(self, '_sound_key', None) == (key, code) and self.viewer_stack.currentWidget() is self.sound_card:
            player = self.audio.player
            if player is not None:
                if not player.playing:
                    self.audio.toggle()
            else:
                self._play_when_ready = True        # (still decoding: it plays when ready)
            return
        self.show_sound_panel(key, code, name)
        self._play_when_ready = True
        player = self.audio.player
        if player is not None and not player.playing:  # (decoded before: loaded at once)
            self._play_when_ready = False
            self.audio.toggle()

    def stop_audio(self):
        self._audio_cancel.set()
        if hasattr(self, 'audio'):
            self.audio.unload()

    def on_hide(self):
        self.stop_audio()

    # =========================================================== operations
    @staticmethod
    def _order_snapshot(catalogue):
        source = catalogue.source
        current = source.replacements.get(source.number - 1)
        rows = tuple((cat, tuple(row['source'] for row in entries)) for cat, entries in source.categories.items())
        return rows, getattr(current, 'head_row_order', ())

    def _part_index_after_apply(self, cat, index):
        order = self._part_orders.get(cat, ())
        return order.index(index) if index in order else index

    def reorder_parts(self, panel):
        from koctool.model.head_order import PART_ORDER_CATEGORIES
        if (self.catalogue is None or not self.catalogue.modern or self.busy or self._op_running
                or panel.cat not in PART_ORDER_CATEGORIES or not self.commit_editors()):
            return
        from koctool.qt.pages.part_order_dialog import PartOrderDialog
        cat = panel.cat
        base = tuple(range(len(panel.assets.category(cat))))
        dialog = PartOrderDialog(panel, self._part_orders.get(cat, base))
        if not dialog.exec():
            return
        order = tuple(dialog.order)
        if order == base:
            self._part_orders.pop(cat, None)
        else:
            self._part_orders[cat] = order
        if not self._part_orders:
            self._order_base = None
        elif self._order_base is None:
            self._order_base = self._order_snapshot(self.catalogue)
        self.changed()

    def _ready_for_operation(self):
        if self._op_running:
            self.window.toast('Wait for the current operation to finish.', 'warning')
            return False
        if self.has_pending():
            if self.window.ask('Apply Changes First', 'This operation changes the project directly. Your unapplied '
                               'Edit Mode changes will be applied first.', ('Apply and continue', 'Cancel'), 0) != 0:
                return False
            if not self.apply_pending():
                return False
        return True

    def run_operation(self, title, work, done, *, apply_first=True, keep_drafts=False):
        """Run ``work(context, model)`` on a fresh model; ``done(result)`` commits on the UI thread."""
        if apply_first and not self._ready_for_operation():
            return
        if self._op_running:
            return
        session = self.session
        snapshot = self.snapshot_session()
        token = project_token(session)
        previous = self._last_model
        self._op_running = True
        self.window.show_task(f'{title}…')

        def task(context):
            snapshot.bind(context)
            model = open_model(context, previous)
            return work(context, model)

        def on_done(result):
            if project_token(session) != token:
                self.window.error(title, 'The project changed while this operation ran. Nothing was applied; try again.')
                return
            done(result)

        def failed(exc):
            from concurrent.futures import CancelledError
            if not isinstance(exc, CancelledError):
                self.window.error(title, str(exc))

        def finished():
            self._op_running = False
            self.window.show_task(None)
            self.refresh_buttons()
        run_task(task, done=on_done, failed=failed, finished=finished)

    def commit_project(self, edits, files, *, keep_drafts=False, message=''):
        """Stage files in the session and reload (optionally keeping drafts)."""
        self._keep_drafts = keep_drafts and self.has_pending()
        if self._keep_drafts:
            s = self.session
            keys = set(edits) | set(files)
            for key in keys:
                self.memory.begin(key)
            s.archive_edits.update(edits)
            s.replaced_files.update(files)
            for key in keys:
                self.memory.changed(key)
            self.memory.accept()
            self.model = None
            self.stale = True
            s.notify_assets_changed(self)
            self.reload(force=True)
        else:
            EditorPage._commit(self, edits, files)
        if message:
            self.window.toast(message, 'success')

    def add_record(self, cat, index):
        c = self.catalogue
        if sound_category(cat, c.modern):
            from koctool.model.wrestler_audio import catalogue_sound_id
            row = c.assets.category(cat)[index]
            self.add_sound(f'entrance.{cat}', catalogue_sound_id(c.assets.profile, row['source']),
                           self.book.value(c.part(cat, index)), select=(cat,))
            return
        from koctool.qt.pages.edit_mode_dialogs import AddPartDialog, add_part_work
        dialog = AddPartDialog(self, cat, index)
        if not dialog.exec() or not dialog.values:
            return
        values = dialog.values
        destination = self._part_index_after_apply(cat, index)
        identity = None
        if cat in (0, 15):
            from koctool.model.head_order import identities
            identity = identities(c.assets.category(cat))[index]

        def work(context, model):
            target = destination
            if identity is not None:
                from koctool.model.head_order import identities
                target = identities(model.assets.category(cat)).index(identity)
            context.progress('Creating and checking the new part…', None)
            return add_part_work(model.assets, model.catalogue, cat, target, values['name'], values['private'])

        def done(result):
            edits, files, new_index = result
            section = self.section
            self._select_after = (section, cat, new_index)
            # Names pass through the project-wide width when records are created;
            # draft the exact typed name so the editor's width choice is kept.
            self._rename_after = (cat, new_index, values['name'])
            if values['open_import']:
                self._pending_import = (cat, new_index, True)
            self.commit_project(edits, files, message='New part added to the project. Save the project to keep it '
                                                      'on disk.')
        self.run_operation('Adding Part Record', work, done)

    def populate_after(self):
        pending = getattr(self, '_rename_after', None)
        if pending:
            self._rename_after = None
            cat, index, name = pending
            try:
                ref = self.catalogue.part(cat, index)
                if self.book.read(ref) != name and not text_width.validate(self.catalogue, ref, name):
                    self.book.set(ref, name)
            except Exception:
                pass
        request = self._pending_import
        if request is not None:
            cat, index, _ = request
            self.request_part_preview(cat, index)

    def delete_record(self, cat, index):
        c = self.catalogue
        name = self.book.value(c.part(cat, index))
        if self.window.ask('Delete Record', f'Delete the added record “{name}”?\n\nLinks are remapped; asset files '
                           'created for it stay in the archive. This is applied to the project immediately.',
                           ('Delete', 'Cancel'), 1) != 0:
            return
        index = self._part_index_after_apply(cat, index)

        def work(context, model):
            from koctool.model.part_deletions import prepare
            from koctool.projects.project_replacements import ArchiveEdit
            changes, plan, maps = prepare(model.catalogue, cat, index)
            text = model.assets.text
            return {text.iso_key: ArchiveEdit(text.document, changes, text.game, None, text.baseline)}, \
                {text.iso_key: plan}

        def done(result):
            edits, files = result
            self._select_after = (self.section, cat, max(0, index - 1))
            self.commit_project(edits, files, message='Added record deleted. Save the project to keep the deletion.')
        self.run_operation('Deleting Record', work, done)

    def add_sound(self, key, code, name, select=None):
        from koctool.qt.pages.edit_mode_dialogs import AddSoundDialog
        if code == 65535:
            self.window.toast('Select a real sound as the starting point.', 'warning')
            return
        dialog = AddSoundDialog(self, key, code, name)
        if not dialog.exec() or dialog.value is None:
            return
        new_name = dialog.value
        iso = self.session.current_iso_path

        def work(context, model):
            from koctool.model.sound_additions import prepare_add
            from koctool.projects.file_replacement import FileReplacement
            context.progress('Adding and validating sound files…', None)
            proposals, exe, new_code, index = prepare_add(model.catalogue, key, code, new_name, iso,
                                                          dict(context.edits), dict(context.files))
            edits, files = {}, {}
            for path, edit, plan in proposals:
                edits[path], files[path] = edit, plan
            if exe != model.assets.executable:
                files[model.assets.executable_key] = FileReplacement(exe)
            return edits, files, new_code, index

        def done(result):
            edits, files, new_code, index = result
            if select:
                self._select_after = (self.section, select[0], index)
            self.commit_project(edits, files, message=f'Added sound {new_code:04X}. Import audio into the new entry, '
                                                      'then save the project.')
        self.run_operation('Adding Sound', work, done)

    # -------------------------------------------------------------- imports
    def import_menu(self, cat, index, anchor):
        c = self.catalogue
        menu = QMenu(self)
        if sound_category(cat, c.modern):
            from koctool.model.wrestler_audio import catalogue_sound_id
            code = catalogue_sound_id(c.assets.profile, c.assets.category(cat)[index]['source'])
            ref = c.part(cat, index)
            menu.addAction('From audio file…', lambda: self.import_sound_file(f'entrance.{cat}', code))
            menu.addAction('From another game…', lambda: self.import_sound_source(f'entrance.{cat}', code, ref))
        else:
            menu.addAction('From file (models and textures)…', lambda: self.import_part(cat, index, False))
            menu.addAction('From another game…', lambda: self.import_part(cat, index, True))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def import_part(self, cat, index, from_iso):
        if self._op_running:
            return
        index = self._part_index_after_apply(cat, index)
        if not self._ready_for_operation():
            return
        self._pending_import = (cat, index, from_iso)
        if self.busy:
            return  # The pending import opens from populate_after on the fresh catalogue.
        result = self.result
        state = result.get('state') if result else None
        if (state is not None and state.active == cat and state.choices.get(cat) == index and self.model is not None
                and not self.busy):
            self._preview_ready(result)
        else:
            self.request_part_preview(cat, index)

    def _import_target(self):
        return self.model.assets if self.model is not None else None

    def open_manage_part(self, result):
        """The KOC Porter's Manage Part window for the chosen part (edit_mode_manage)."""
        from koctool.qt.pages.edit_mode_manage import ManageHost
        from koctool.qt.pages.porter_variations import VariationsDialog
        assets = self._import_target()
        if assets is None:
            return
        dialog = VariationsDialog(self, assets, result, page=ManageHost(self))
        try:
            dialog.exec()
        finally:
            # (gone once closed — its 3D views with it — its job stopped first)
            if dialog.job is not None:
                dialog.job.cancel()
            dialog.deleteLater()

    def apply_managed_part(self, cat, index, values, file_changes, name, count):
        """Manage Part's Apply Changes: its fields and its files straight into the project, in one step (the user,
        2026-10-25: "Issue with Apply Changes, not saving the changes on that window. The correct parts don't load up
        when you press Import because of it not being saved properly" — its fields had only become Edit Mode drafts,
        left for this page's Apply Changes). Edit Mode's own drafts of those fields are dropped — they are the
        project's now — its other drafts kept."""
        if not values and not file_changes:
            return
        snapshot = self.snapshot_session()
        session_token = project_token(self.session)
        assets = self._import_target()
        key = ('part', cat, index)

        def work(context):
            from dataclasses import replace
            from koctool.archive.archive_injection import build_archive
            from koctool.projects.project_replacements import ArchiveEdit
            edits, files = {}, {}
            if values:
                # (staged on the project as it is now, as this page's Apply Changes stages its drafts)
                current = self.load(snapshot.bind(context))
                staged_edits, staged_files = self.stage(current, values, paint_defaults=not file_changes)
                edits.update(staged_edits)
                files.update(staged_files)
            if file_changes:
                changes = dict(assets.replacements)
                changes.update(file_changes)
                plan = build_archive(assets.document, changes, assets.game)
                tracked = {i: (replace(v, row_keys=tuple(dict.fromkeys((*v.row_keys, key))))
                               if v is not assets.replacements.get(i) else v) for i, v in changes.items()}
                edits[assets.iso_key] = ArchiveEdit(assets.document, tracked, assets.game, None, assets.baseline)
                files[assets.iso_key] = plan
            return edits, files

        def done(result):
            if project_token(self.session) != session_token:
                self.window.toast(f'Manage Part: the project changed meanwhile — {name} was not applied. Apply '
                                  f'Changes again.', 'error')
                return
            edits, files = result
            for ref in values:                  # (the project's now: no longer Edit Mode drafts)
                self.book.drafts.pop(ref, None)
                self.book.restore.discard(ref)
            self.book.changed.emit()
            parts = ['its details' if values else '', f'{count} model/texture file(s)' if file_changes else '']
            self.commit_project(edits, files, keep_drafts=True,
                                message=f'{name}: {" and ".join(p for p in parts if p)} applied to the project.')

        def failed(exc):
            self.window.toast(f'Manage Part: {name} could not be applied — {exc}', 'error')
        self.window.run_busy('Applying Changes', work, done, message=f'Applying {name} to the project…',
                             failed=failed)

    def open_variations(self, result):
        from koctool.qt.pages.edit_mode_dialogs import VariationsDialog
        assets = self._import_target()
        if assets is None:
            return
        dialog = VariationsDialog(self, assets, result)
        if not dialog.exec() or not dialog.pending:
            return
        state = result['state']
        self._commit_part_files(assets, dict(dialog.candidate.replacements),
                                ('part', state.active, state.choices.get(state.active)),
                                'Models and textures imported into the project.')

    def _commit_part_files(self, assets, changes, key, message):
        """``changes`` (the part archive's replacements) built and put into the project, tracked by row ``key``."""
        session_token = project_token(self.session)

        def work(context):
            from koctool.archive.archive_injection import build_archive
            return build_archive(assets.document, changes, assets.game)

        def done(plan):
            from dataclasses import replace
            from koctool.projects.project_replacements import ArchiveEdit
            if project_token(self.session) != session_token:
                self.window.error('Import', 'The project changed. No replacements were applied.')
                return
            tracked = {i: (replace(v, row_keys=tuple(dict.fromkeys((*v.row_keys, key))))
                           if v is not assets.replacements.get(i) else v) for i, v in changes.items()}
            built = plan
            edits = {assets.iso_key: ArchiveEdit(assets.document, tracked, assets.game, None, assets.baseline)}
            self.commit_project(edits, {assets.iso_key: built}, keep_drafts=True, message=message)
        self.window.run_busy('Applying Imported Files', work, done, message='Building the part archive…')

    def _drafted_mask(self, cat, index):
        """The part's body-shape compatibility as drafted here (None: not a part with one)."""
        from koctool.model import part_availability
        try:
            return self.book.value(part_availability.refs(self.catalogue, cat, index)[0])
        except (IndexError, KeyError, TypeError, ValueError):
            return None

    def open_game_import(self, result):
        from koctool.qt.pages.edit_mode_dialogs import ImportGameDialog
        assets = self._import_target()
        if assets is None:
            return
        state = result['state']
        dialog = ImportGameDialog(self, assets, result,
                                  mask=self._drafted_mask(state.active, state.choices.get(state.active)))
        if not dialog.exec() or dialog.result is None:
            return
        source, source_result = dialog.assets, dialog.result
        options = dialog.proposal_options
        session_token = project_token(self.session)
        target_result = result

        def work(context):
            from koctool.model.edit_transfer import prepare_import
            return prepare_import(assets, target_result, source, source_result, models=options['models'],
                                  textures=options['textures'], name=options['names'], colours=options['colours'],
                                  progress=lambda message: context.progress(message, None))

        def done(proposal):
            from dataclasses import replace
            from koctool.projects.project_replacements import ArchiveEdit
            if project_token(self.session) != session_token:
                self.window.error('Import', 'The project changed while importing. Nothing was applied.')
                return
            state = target_result['state']
            key = ('part', state.active, state.choices.get(state.active))
            edits, files = {}, {}
            if proposal.text_plan is not None:
                text = assets.text
                edits[text.iso_key] = ArchiveEdit(text.document, proposal.text_changes, text.game, None, text.baseline)
                files[text.iso_key] = proposal.text_plan
            executable = getattr(proposal, 'executable', None)
            if executable is not None and executable != assets.executable:
                from koctool.projects.file_replacement import FileReplacement
                files[assets.executable_key] = FileReplacement(executable)
            if proposal.numbers:
                changes = {i: (replace(v, row_keys=tuple(dict.fromkeys((*v.row_keys, key))))
                               if v is not assets.replacements.get(i) else v) for i, v in proposal.changes.items()}
                from koctool.archive.archive_injection import build_archive
                edits[assets.iso_key] = ArchiveEdit(assets.document, changes, assets.game, None, assets.baseline)
                files[assets.iso_key] = build_archive(assets.document, changes, assets.game)
            models = sum(assets.files[n - 1].asset_type.family == 'model' for n in proposal.numbers)
            textures = sum(assets.files[n - 1].asset_type.family == 'texture' for n in proposal.numbers)
            notice = f'Imported {models} model(s) and {textures} texture file(s)'
            if proposal.colours:
                notice += ' with Default color presets'
            if proposal.names:
                notice += ' and part name'
            if proposal.normalized_vertex_colours:
                notice += '; near-white vertex tints normalized (at most 2/255 RGB)'
            self.commit_project(edits, files, keep_drafts=True, message=notice + '.')
        self.window.run_busy('Importing Parts', work, done, message='Converting and validating imported parts…')

    def import_sound_file(self, key, code):
        path, _ = QFileDialog.getOpenFileName(self, 'Import Sound', '',
                                              'Audio (*.wav *.mp3 *.flac *.ogg *.adx *.vag *.adpcm);;All files (*.*)')
        if not path:
            return

        def read():
            from koctool.conversion.audio_conversion import decode_audio
            pcm, info = decode_audio(path, raw_rate=48000)
            return pcm, info.sample_rate
        self.import_sound(key, code, read, path)

    def import_sound_source(self, key, code, ref):
        from koctool.qt.pages.edit_mode_dialogs import SoundSourceDialog
        dialog = SoundSourceDialog(self, key, code, ref)
        if not dialog.exec() or dialog.result_value is None:
            return
        reader, path, name = dialog.result_value
        if name is not None:
            name = text_width.convert(name, self.widths.width)
        self.import_sound(key, code, reader, path, name_ref=ref if name is not None else None, name=name)

    def import_sound(self, key, code, read, source_label, *, name_ref=None, name=None):
        iso = self.session.current_iso_path

        def work(context, model):
            from koctool.model.part_sound_import import prepare_sound_import, sound_target
            from koctool.projects.file_replacement import FileReplacement
            context.progress('Converting and validating the imported sound…', None)
            pcm, rate = read()
            proposals, executable, imported = prepare_sound_import(model.assets, key, code, iso, dict(context.edits),
                                                                   dict(context.files), pcm, rate, source_label,
                                                                   name_ref=name_ref, name=name)
            archive, indices, _ = sound_target(model.catalogue.details, key, code)
            edits, files = {}, {}
            from dataclasses import replace
            for path, edit, plan in proposals:
                if plan is None:
                    continue
                if path == '/DATA/' + archive:
                    previous = dict(context.edits).get(path)
                    before = previous.replacements if previous else {}
                    for i in indices:
                        value = edit.replacements.get(i)
                        if value is not None and value is not before.get(i):
                            edit.replacements[i] = replace(value, row_keys=tuple(dict.fromkeys(
                                (*value.row_keys, ('sound', key, code)))))
                edits[path], files[path] = edit, plan
            if executable is not None:
                files[model.assets.executable_key] = FileReplacement(executable)
            return edits, files, imported

        def done(result):
            edits, files, imported = result
            self.commit_project(edits, files, message='Sound imported' + (' with its name' if imported is not None else '')
                                                      + '. Save the project to keep it.')
        self.run_operation('Importing Sound', work, done)

    # ------------------------------------------------------- capacity
    def capacity_dialog(self):
        if self.model is None or self._op_running:
            return
        from koctool.qt.pages.edit_mode_dialogs import CapacityDialog
        dialog = CapacityDialog(self)
        if not dialog.exec() or dialog.result_value is None:
            return
        n = dialog.result_value

        def work(context, model):
            from koctool.model import created_wrestler_capacity as capacity
            from koctool.projects.file_replacement import FileReplacement
            from koctool.projects.project_replacements import ArchiveEdit
            context.progress('Expanding and checking created-wrestler slots…', None)
            changes, plan, exe = capacity.prepare(model.assets, n)
            text = model.assets.text
            edits, files = {}, {model.assets.executable_key: FileReplacement(exe)}
            if changes is not None:
                edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
                files[text.iso_key] = plan
            return edits, files

        def done(result):
            edits, files = result
            self.commit_project(edits, files, message=f'Created-wrestler capacity: {n} slots. Save the project and '
                                                      'build the ISO to use them; convert existing saves first.')
        self.run_operation('Expanding Created-Wrestler Slots', work, done)

    # --------------------------------------------------------- navigation
    def open_record(self, kind, bank, row):
        if kind == 'wrestlers' and row.appearance is not None:
            self.window.show_page('wrestlers', wrestler=(row.appearance.file, row.appearance.roster))
        elif kind == 'promotions':
            self.window.show_page('promotions', promotion=(bank, row.id))
        elif kind == 'referees':
            self.window.show_page('referees', referee=row.id)

    def open_texture(self, card):
        assets = self.assets
        if assets is None:
            return
        try:
            data = assets.read_file(card['file_id'])
        except Exception as exc:
            self.window.toast(str(exc), 'warning')
            return
        from koctool.model.edit_mode_assets import filename
        self.window.show_page('textures', data=data, name=filename(assets.files[card['file_id'] - 1]))

    def open_model_page(self):
        if self.result is None or self.preview.result is None:
            return
        from koctool.qt.pages.edit_mode_preview import result_binding
        result = self.preview.result
        self.window.show_page('models', scene=result['scene'], binding=result_binding(result),
                              name=self.name_label.text())

    def import_from_game(self, cat, index):
        """The Part frame's Import: this part from another KOC game in the window with the other game's parts at the
        left and this one at the right — Import from Another Game; a sound's Import Sound from a Disc (the user,
        2026-10-24: "open up another window with just that part on the right")."""
        c = self.catalogue
        if c is None:
            return
        if sound_category(cat, c.modern):
            from koctool.model.wrestler_audio import catalogue_sound_id
            code = catalogue_sound_id(c.assets.profile, c.assets.category(cat)[index]['source'])
            self.import_sound_source(f'entrance.{cat}', code, c.part(cat, index))
        else:
            self.import_part(cat, index, True)

    def ascii_installed_changed(self, installed):
        self.widths.set_installed(installed)
        if not self.has_pending():
            self.reload(force=True)

    def shutdown(self):
        self._preview_cancel.set()
        self.stop_audio()
        try:
            self.preview.dispose()
        except Exception:
            pass
        super().shutdown()
