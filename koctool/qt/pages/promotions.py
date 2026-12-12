"""Promotions: names, logos, availability, menu order and member slots for every roster.

Port of the legacy StableEditor (+ promotion_changes / promotion_preview /
promotion_availability_panel / PromotionLogoImport). Drafts are field-level
intents (see ``promotion_model``) that are re-applied to the current session on
Apply, so other editors applying first never block these edits.
"""
from PyQt6.QtCore import QPoint, QSize, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                             QLabel, QScrollArea, QSplitter, QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.model.caption_english import with_english
from koctool.qt import theme
from koctool.qt.pages import promotion_model as pm
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.promotion_widgets import (ID_ROLE, AvailabilityEditor, CallEditor, LogoChooserDialog, LogoPlate,
                                                ReorderTree, WrestlerPreview, logo_pixmap, normalized, state_brush)
from koctool.qt.pages.wrestler_roster import AvailabilityDelegate, AVAIL_ROLE, badge_column_width
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING, POPUP_WIDTH, TAB_MARGINS, FieldRow
from koctool.qt.widgets import (Card, SearchField, button, fit_columns, hbox, hide_when_disabled, label,
                                overlay_scrollbar, tool_button)

LABELS, MARKS = pm.AVAILABILITY_LABELS, pm.AVAILABILITY_MARKS
LIST_LOGO = (42, 30)        # a promotion's logo in the list
HEADER_LOGO = (56, 42)      # in the header frame (where the Wrestlers page shows its badge)
PROFILE_LOGO = (150, 110)   # the promotion's logo above its members (Change logo… picks another)
TRADE_LOGO = (164, 120)     # FROM ▶ TO beside the 3D preview
PREVIEW_HEAD = 22           # the preview frame's head row (the wrestler's name)


class AvailabilityPopup(QFrame):
    """The promotion's availability (Available / Unlockable / Hidden and the stored value) in a small
    window under its badge, like the Wrestlers page's; it closes on a click outside it or Escape. Edits are
    drafts like any other."""

    def __init__(self, page):
        super().__init__(page.availability_button, Qt.WindowType.Popup)
        self.setProperty('card', True)
        self.page = page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(FRAME_PADDING, FRAME_PADDING, FRAME_PADDING, FRAME_PADDING)
        layout.setSpacing(6)
        layout.addWidget(page.availability_row)
        layout.addWidget(page.availability_error)
        self.setFixedWidth(POPUP_WIDTH)          # the Wrestlers page's availability popup size

    def open_at(self, anchor):
        """Show under ``anchor`` (kept on its screen)."""
        self.adjustSize()
        position = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen().availableGeometry()
        position.setX(max(screen.left(), min(position.x(), screen.right() - self.width())))
        position.setY(max(screen.top(), min(position.y(), screen.bottom() - self.height())))
        self.move(position)
        self.show()
        self.page.availability.kind.setFocus()


class PromotionsPage(EditorPage):
    title = 'Promotions'
    unsupported_text = 'Promotions are not available for the open game.'

    def __init__(self, window):
        self.drafts = {}
        self.history = []
        self.bank_key = None
        self.stable = None
        self.member = None
        self.requested = None
        self._pixmaps = {}
        self._filling = False
        self._stables = ()
        self._groups = {}
        self._assignable = ()
        self._labels = []
        self._wrestler_states = {}      # wrestler id -> availability state (the member / order badges)
        self._name_width_context = None
        self.call_announcer = 0         # the ring announcer whose calls the Call row plays (kept between promotions)
        self._call_sounds = {}          # (KC2FIRE.AFS entry, its draft or None) -> (pcm, rate)
        self._call_serial = 0
        super().__init__(window)
        theme.signals.changed.connect(self._theme_changed)
        undo = QShortcut(QKeySequence.StandardKey.Undo, self)
        undo.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        undo.activated.connect(self.undo)

    # ================================================================== build
    # Like the Wrestlers page: the promotions on the left (every slot, with its logo, ID and availability
    # badge; drag to reorder them); a header frame; one tab in the game's own words (団体エディット) with the
    # availability badge beside it: the promotion's name and logo over its members (drag to reorder them), and
    # the trade frame (FROM ▶ TO beside the 3D preview, the stance playing). The logo pictures themselves are
    # edited in the logo chooser (Change logo…: imported, restored, added, deleted — logo_edit).
    TABS = ('Profile',)
    PROFILE = 0

    def build(self, body):
        from koctool.qt.pages.wrestler_widgets import AvailabilityButton, TabStrip
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(FRAME_GAP)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split)
        self.split.addWidget(self._build_list())
        detail = QWidget()
        column = QVBoxLayout(detail)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(8)
        column.addWidget(self._build_header())
        self.tabs = TabStrip(self)
        tab_row = QHBoxLayout()
        tab_row.setSpacing(6)
        tab_row.addWidget(self.tabs.bar)
        # The promotion's availability badge, right after the last tab: it opens the availability popup.
        self.availability_button = AvailabilityButton()
        self.availability_button.clicked.connect(self.open_availability)
        tab_row.addWidget(self.availability_button)
        tab_row.addStretch(1)
        # (the 3D preview always shows: no show / hide button, as on the Wrestlers page; the user, 2026-10-20)
        column.addLayout(tab_row)
        self.inner = QSplitter(Qt.Orientation.Horizontal)
        self.inner.setHandleWidth(FRAME_GAP)
        self.inner.setChildrenCollapsible(False)
        self.inner.addWidget(self.tabs.stack)
        # One frame: the wrestler's name over the FROM ▶ TO column (Trade tab only) and the 3D view with the 3D views'
        # row of controls under it; the logos' top lines up with the view's.
        self.preview_card = Card(padding=FRAME_PADDING, spacing=8)
        self.preview = WrestlerPreview(self, head=False)
        self.preview_card.add(self._preview_head(self.preview.caption))
        content = QHBoxLayout()
        content.setSpacing(FRAME_PADDING)
        content.addWidget(self._build_trade_panel())
        content.addWidget(self.preview, 1)
        self.preview_card.body.addLayout(content, 1)
        self.preview_holder = QWidget()
        holder = QVBoxLayout(self.preview_holder)
        holder.setContentsMargins(0, TAB_MARGINS[1], 0, TAB_MARGINS[3])
        holder.setSpacing(FRAME_GAP)
        holder.addWidget(self.preview_card, 1)
        self.preview_holder.setMinimumWidth(self.preview_holder.minimumSizeHint().width())
        self.inner.setStretchFactor(0, 1)
        self.inner.setStretchFactor(1, 1)
        self.inner.setSizes([700, 760])
        column.addWidget(self.inner, 1)
        self.split.addWidget(detail)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([340, 1100])
        self.tabs.addTab(self._build_edit(), self.TABS[0])
        self.tabs.addTab(self.preview_holder, 'Trade / Preview')
        self._compact = True
        self.split.splitterMoved.connect(lambda *_: self._adapt_layout())
        self.tabs.currentChanged.connect(self._tab_changed)
        self.availability_popup = None
        self._build_availability()
        self._label_captions()
        self._sync_preview()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_compact'):
            QTimer.singleShot(0, self._adapt_layout)

    def _adapt_layout(self):
        """Keep both panels beside each other only when their controls fit."""
        compact = self.inner.width() < 1350
        if compact == self._compact:
            return
        self._compact = compact
        self.tabs.bar.blockSignals(True)
        if compact:
            self.tabs.addTab(self.preview_holder, 'Trade / Preview')
        else:
            self.tabs.stack.setCurrentIndex(0)
            self.tabs.stack.removeWidget(self.preview_holder)
            self.tabs.bar.removeTab(1)
            self.inner.addWidget(self.preview_holder)
            self.preview_holder.show()
            self.inner.setSizes([700, 760])
        self.tabs.bar.setCurrentIndex(0)
        self.tabs.stack.setCurrentIndex(0)
        self.tabs.bar.blockSignals(False)
        self.tabs.fix_widths()

    @staticmethod
    def _preview_head(title, extra=None):
        """A preview frame's head row: the title, and a small extra on the right. One height for every preview
        frame, so the views below start at the same place."""
        head = QWidget()
        head.setFixedHeight(PREVIEW_HEAD)
        row = QHBoxLayout(head)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(title, 1)
        if extra is not None:
            row.addWidget(extra)
        return head

    @staticmethod
    def _tab_page():
        """A tab's page: the Wrestlers tabs' margins, its frames stacked."""
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(*TAB_MARGINS)
        column.setSpacing(FRAME_GAP)
        return page, column

    def _build_list(self):
        """Every promotion of the roster (hidden and reserved ones too), in menu order: logo, name, ID and the
        availability badge, like the Wrestlers roster."""
        panel = QWidget()
        panel.setMinimumWidth(330)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label('PROMOTIONS', 'section'))
        head.addStretch(1)
        self.rail_count = label('', 'faint')
        head.addWidget(self.rail_count)
        # The menu order of the promotions: drag a row (or Ctrl+Up / Ctrl+Down); this restores the disc's order.
        self.promo_restore = tool_button('undo', 'Restore the original promotion order', self.restore_promotion_order)
        head.addWidget(self.promo_restore)
        layout.addLayout(head)
        hide_when_disabled(self.promo_restore)
        self.bank_box = QComboBox()
        self.bank_box.setToolTip('Roster or mode whose promotion table and memberships you are editing')
        self.bank_box.activated.connect(self._bank_chosen)
        layout.addWidget(self.bank_box)
        self.promo_search = SearchField('Search name or ID')
        self.promo_search.textChanged.connect(lambda *_: self._fill_promotions())
        layout.addWidget(self.promo_search)
        self.promo_list = ReorderTree(['', '', ''])
        self.promo_list.setHeaderHidden(True)
        self.promo_list.setIconSize(QSize(LIST_LOGO[0], LIST_LOGO[1]))
        self.promo_list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.promo_list.can_drag = lambda: self.model is not None and not self.busy
        self.promo_list.moved.connect(self._drag_promotion)
        self.promo_list.setToolTip('Drag a promotion to change the menu order (or Ctrl+Up / Ctrl+Down)')
        for keys, delta in (('Ctrl+Up', -1), ('Ctrl+Down', 1)):
            shortcut = QShortcut(QKeySequence(keys), self.promo_list)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(lambda d=delta: self.reorder_promotion(d))
        self.promo_list.setItemDelegateForColumn(2, AvailabilityDelegate(self.promo_list))
        overlay_scrollbar(self.promo_list)   # the ID and badge columns stay put whether or not the list scrolls
        header = self.promo_list.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in ((1, self.promo_list.fontMetrics().horizontalAdvance('DDDD') + 18),
                              (2, badge_column_width(self.promo_list))):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            header.resizeSection(column, width)
        self.promo_list.currentItemChanged.connect(self._promotion_chosen)
        layout.addWidget(self.promo_list, 1)
        # Like the Wrestlers roster's New wrestler: a promotion with a new ID, after the existing ones.
        self.new_promo_button = button('New promotion', 'plus', clicked=self.add_promotion,
                                       tooltip='Add a promotion with a new ID after the existing ones (the existing '
                                               'promotions keep theirs), set up like a promotion created in the game')
        layout.addWidget(self.new_promo_button)
        return panel

    def _build_header(self):
        """The promotion's identity, like the Wrestlers header: its logo, name and IDs, with Undo and Restore."""
        card = Card(padding=FRAME_PADDING, spacing=6)
        row = QHBoxLayout()
        row.setSpacing(12)
        self.list_toggle = tool_button('chevron-left', 'Hide the promotion list (more room for the editor)',
                                       self._toggle_list)
        row.addWidget(self.list_toggle)
        self.header_logo = QLabel()
        self.header_logo.setFixedSize(*HEADER_LOGO)
        row.addWidget(self.header_logo)
        titles = QVBoxLayout()
        titles.setSpacing(1)
        self.promo_title = label('', 'h2')
        self.promo_title.setMinimumWidth(1)
        self.promo_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        titles.addWidget(self.promo_title)
        self.promo_subtitle = label('', 'muted')
        self.promo_subtitle.setMinimumWidth(1)
        self.promo_subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        titles.addWidget(self.promo_subtitle)
        row.addLayout(titles, 1)
        # (this promotion's Edited badge — yellow, green once applied — is the page's, left of Apply Changes:
        # edited_state); Undo only while it can.
        self.undo_button = button('Undo', 'undo', variant='ghost', clicked=self.undo, tooltip='Undo the last promotion edit (Ctrl+Z)')
        row.addWidget(self.undo_button)
        # More… as the Referees page has it (the user, 2026-10-23: "there's no "More..." button on the promotion
        # page, so that users can remove a newly added promotion or reset, like the referee page")
        from PyQt6.QtWidgets import QMenu
        self.more = button('More…', tooltip='More actions')
        self.more_menu = QMenu(self.more)
        self.more_menu.setToolTipsVisible(True)
        self.action_reset = self.more_menu.addAction('Reset this promotion to game defaults', self.reset_promotion)
        self.more_menu.addSeparator()
        self.action_remove = self.more_menu.addAction('Remove this promotion…', self.remove_promotion)
        self.action_remove.setVisible(False)
        self.more.setMenu(self.more_menu)
        self.more_menu.aboutToShow.connect(self._update_actions)
        row.addWidget(self.more)
        card.add(row)
        return card

    def _build_edit(self):
        """The one tab (the game's 団体エディット): the promotion's own settings above its members — 団体名 /
        ネームエントリー and 団体ロゴ — then the member list (drag to reorder; pick one to trade it in the
        FROM ▶ TO column of the preview frame)."""
        page, column = self._tab_page()
        column.addWidget(self._build_profile())
        column.addWidget(self._build_members(), 1)
        # A short screen may need vertical scrolling; never compress field rows
        # below the space required by their labels and playback controls.
        from PyQt6.QtWidgets import QLayout
        column.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(page)
        return scroll

    def _build_profile(self):
        """The promotion's name (団体名 / ネームエントリー) and logo (団体ロゴ)."""
        from koctool.qt.pages.catalogue_text import WidthLineEdit, WidthState, WidthToggle
        card = Card(padding=FRAME_PADDING, spacing=4)
        self.name_width = WidthState(self, install=lambda done: self.window.toast(
            'Install Half-Width Text Support in Game Text, then reopen Promotions.', 'info'))
        self.name_edit = WidthLineEdit(self.name_width)
        self.name_edit.setPlaceholderText('Promotion name')
        self.name_edit.setToolTip(self.NAME_TIP)
        self.name_edit.textEdited.connect(lambda *_: self._name_feedback())
        self.name_edit.editingFinished.connect(self._commit_name)
        # (the bytes used are on the box's hover, not beside it: the user, 2026-10-20, as in Edit Mode)
        self.name_row = FieldRow('Name', self.name_edit, extras_width=0)
        self.name_row.reset_requested.connect(self.reset_name)
        card.add(self.name_row)
        self.name_width_toggle = WidthToggle(self.name_width)
        self.convert_name_button = button('Convert existing name', clicked=self._convert_name,
                                          tooltip='Convert this name’s Latin letters to the selected Full / Half width')
        card.add(hbox(label('Name lettering', 'muted'), self.name_width_toggle,
                      self.convert_name_button, 'stretch'))
        # The logo is a picture, not a button (Change logo… chooses another); it starts where the name box does.
        self.logo_plate = LogoPlate(padding=10, radius=8)
        self.logo_plate.setFixedSize(*PROFILE_LOGO)
        self.logo_change = button('Change logo…', 'image', clicked=self.choose_logo,
                                  tooltip='Choose which logo picture this promotion shows')
        self.logo_caption = label('', 'muted', wrap=True)
        logo = QWidget()
        logo_line = QHBoxLayout(logo)
        logo_line.setContentsMargins(0, 0, 0, 0)
        logo_line.setSpacing(12)
        logo_line.addWidget(self.logo_plate)
        side = QVBoxLayout()
        side.setSpacing(6)
        side.addStretch(1)
        side.addWidget(self.logo_change, 0, Qt.AlignmentFlag.AlignLeft)
        side.addWidget(self.logo_caption)
        side.addStretch(1)
        logo_line.addLayout(side, 1)
        self.logo_row = FieldRow('Logo', logo, extras_width=0)     # (as the name row: no counter column now)
        self.logo_row.reset_requested.connect(self.reset_logo)
        card.add(self.logo_row)
        # KOC II: the ring announcer's call of the promotion as the wrestlers are introduced, under its logo (the
        # user, 2026-10-22: "I want this to appear under the promotion logo. This to be editable too").
        self.call_editor = CallEditor()
        self.call_editor.announcer_chosen.connect(self._call_announcer_chosen)
        self.call_editor.call_chosen.connect(self.choose_call)
        self.call_editor.import_requested.connect(self.import_call)
        self.call_editor.play_requested.connect(self.play_call)
        self.call_row = FieldRow('Call', self.call_editor, extras_width=0, tooltip=self.CALL_TIP)
        self.call_row.reset_requested.connect(self.reset_call)
        card.add(self.call_row)
        self.name_error = label('', 'error', wrap=True)
        self.name_error.hide()
        card.add(self.name_error)
        return card

    def _build_availability(self):
        """The availability popup's controls (opened from the badge beside the tabs)."""
        self.availability = AvailabilityEditor()
        self.availability.edited.connect(self._availability_edited)
        self.availability.invalid.connect(self._availability_invalid)
        self.availability.setToolTip('Availability controls this promotion in the selected roster. Project unlock '
                                     'overrides (Unlocks & Hidden) apply separately.')
        self.availability_row = FieldRow('Availability', self.availability, extras_width=0,
                                         tooltip='Whether this promotion is available, unlocked by the game, or '
                                                 'hidden in this roster; the second box is the stored value.')
        self.availability_row.reset_requested.connect(self.reset_availability)
        self.availability_error = label('', 'error', wrap=True)
        self.availability_error.hide()

    @staticmethod
    def _badge_table(columns, badge_column):
        """A table with an availability badge column (as the promotion list and the Wrestlers roster draw it)."""
        tree = ReorderTree(columns)
        overlay_scrollbar(tree)              # ID and Availability stay put whether or not the table scrolls
        tree.setItemDelegateForColumn(badge_column, AvailabilityDelegate(tree))
        header = tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(badge_column, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(badge_column, badge_column_width(tree))
        # '#' fits three digits whatever the row count, so no column moves between promotions; the columns
        # cannot be resized or dragged by hand.
        fit_columns(tree, natural=lambda: {0: tree.fontMetrics().horizontalAdvance('000') + 16}, fixed=True)
        return tree

    def _build_members(self):
        """The promotion's wrestlers in their order (the game's 順番入れ替え: drag a row, or Move up / down); pick
        one to trade it (団体移籍) in the FROM ▶ TO column of the preview frame."""
        card = Card(padding=FRAME_PADDING, spacing=8)
        self.members_heading = label('PROMOTION MEMBERS', 'section')
        self.members_count = label('', 'badge')
        self.member_search = SearchField('Filter wrestlers')
        self.member_search.setMaximumWidth(260)
        self.member_search.textChanged.connect(lambda *_: self._fill_members())
        self.show_blank = QCheckBox('Show blank records')
        self.show_blank.setToolTip('Include member records without a name (unused or created-wrestler slots)')
        self.show_blank.toggled.connect(lambda *_: self._fill_members())
        card.add(hbox(self.members_heading, self.members_count, 'stretch'))
        card.add(hbox(self.member_search, 'stretch', self.show_blank))
        self.scenario_note = label(pm.SCENARIO_NOTE, 'muted', wrap=True)
        card.add(self.scenario_note)
        self.member_tree = self._badge_table(['#', 'Wrestler', 'Parent promotion', 'ID', 'Availability'], 4)
        self.member_tree.headerItem().setToolTip(2, 'Match Maker parent promotion (the subgroup is the promotion '
                                                    'the wrestler is listed under)')
        self.member_tree.can_drag = lambda: self.model is not None and not self.busy
        self.member_tree.moved.connect(self._drag_member)
        self.member_tree.currentItemChanged.connect(lambda *_: self._member_chosen())
        self.member_tree.itemDoubleClicked.connect(lambda *_: self.open_member())
        self.member_tree.setToolTip('Drag a wrestler to change the order (or Move up / down, Ctrl+Up / Ctrl+Down). '
                                    'Choose one, then where to trade them. Double-click to open them in Wrestlers.')
        for keys, delta in (('Ctrl+Up', -1), ('Ctrl+Down', 1)):
            shortcut = QShortcut(QKeySequence(keys), self.member_tree)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(lambda d=delta: self.reorder(d))
        card.body.addWidget(self.member_tree, 1)
        self.order_up = button('Move up', 'chevron-up', clicked=lambda: self.reorder(-1), tooltip='Move up (Ctrl+Up)')
        self.order_down = button('Move down', 'chevron-down', clicked=lambda: self.reorder(1), tooltip='Move down (Ctrl+Down)')
        self.member_restore = button('Restore original order', 'undo', variant='ghost', clicked=self.restore_members,
                                     tooltip='Return this promotion’s wrestlers and their order to the original disc')
        self.open_button = button('Open in Wrestlers', 'external', variant='ghost', clicked=self.open_member,
                                  tooltip='Edit this wrestler’s profile in the Wrestlers page')
        card.add(hbox(self.order_up, self.order_down, self.member_restore, 'stretch', self.open_button))
        hide_when_disabled(self.member_restore)
        return card

    TRADE_WIDTH = 2 * TRADE_LOGO[0] + 40

    def _build_trade_panel(self):
        """The Trade tab's column in the preview frame, left of the 3D view (like the game's transfer screen):
        FROM (the wrestler's promotion's logo) ▶ TO (where they go), the destination's name, and every
        promotion to choose from."""
        self.trade_panel = QWidget()
        panel = QVBoxLayout(self.trade_panel)
        panel.setContentsMargins(0, 0, 0, 0)
        panel.setSpacing(8)
        from koctool.qt.pages.wrestler_dialogs import searchable
        panel.addWidget(label('WRESTLER TO TRADE', 'section'))
        self.trade_member = searchable(QComboBox())
        self.trade_member.setMinimumWidth(1)
        self.trade_member.setMinimumContentsLength(18)
        self.trade_member.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.trade_member.setToolTip('Choose a wrestler from the selected promotion. Type a name or ID to search.')
        self.trade_member.activated.connect(self._trade_member_chosen)
        panel.addWidget(self.trade_member)
        self.from_logo, self.to_logo = LogoPlate(padding=8, radius=8), LogoPlate(padding=8, radius=8)
        # The logos on top (level with the 3D view), each caption centred under its own logo. The logos share
        # the column's width, so they line up with the name, the list and the frame's padding on both sides.
        logos = QGridLayout()
        logos.setContentsMargins(0, 0, 0, 0)
        logos.setHorizontalSpacing(8)
        logos.setVerticalSpacing(4)
        for column, (text, logo) in ((0, ('FROM', self.from_logo)), (2, ('TO', self.to_logo))):
            logo.setFixedHeight(TRADE_LOGO[1])
            logo.setMinimumWidth(TRADE_LOGO[0] // 2)
            logos.addWidget(logo, 0, column)
            logos.setColumnStretch(column, 1)
            caption = label(text, 'section')
            caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            logos.addWidget(caption, 1, column)
        arrow = label('▶', 'h2')
        arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logos.addWidget(arrow, 0, 1)
        panel.addLayout(logos)
        self.trade_panel.setMinimumWidth(self.TRADE_WIDTH)
        self.to_name = label('', 'value-cell')
        self.to_name.setMinimumWidth(1)
        self.to_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        panel.addWidget(self.to_name)
        # The promotions in menu order; drag a row to reorder them here too (as in the list on the left).
        self.target_list = ReorderTree(['', ''])
        self.target_list.setHeaderHidden(True)
        self.target_list.header().setStretchLastSection(True)
        self.target_list.header().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.target_list.can_drag = lambda: self.model is not None and not self.busy
        self.target_list.moved.connect(lambda identity, target, after:
                                       self._drag_promotion(identity, target, after, select=False))
        self.target_list.setToolTip('The promotion to trade the wrestler to (double-click to trade them). Drag a '
                                    'row to change the menu order.')
        self.target_list.currentItemChanged.connect(lambda *_: self._target_chosen())
        self.target_list.itemDoubleClicked.connect(lambda *_: self.move_member())
        panel.addWidget(self.target_list, 1)
        self.parent_label = label('Parent', 'muted')
        self.parent_box = QComboBox()
        self.parent_box.setToolTip('Match Maker parent promotion for this entry')
        self.move_button = button('Trade', 'arrow-right', clicked=self.move_member,
                                  tooltip='Trade the wrestler to the TO promotion (added at the bottom of its roster)')
        line = QHBoxLayout()
        line.addWidget(self.parent_label)
        line.addWidget(self.parent_box, 1)
        line.addStretch(0)
        line.addWidget(self.move_button)
        panel.addLayout(line)
        self.trade_target = None
        return self.trade_panel

    # ----------------------------------------------------------- page layout
    def _label_captions(self):
        """The tabs and the Profile rows in the open game's words (its promotion editor's captions), the
        English on hover."""
        from koctool.model.edit_text import fullwidth_name
        from koctool.qt.pages import game_labels
        for index, key in enumerate(self.TABS):
            text, tip = game_labels.promotion(key)
            self.tabs.bar.setTabText(index, (text if text.isascii() else fullwidth_name(text)).replace('&', '&&'))
            self.tabs.bar.setTabToolTip(index, tip or '')
        self.tabs.fix_widths()
        for key, row in (('Name', self.name_row), ('Logo', self.logo_row), ('Call', self.call_row)):
            text, tip = game_labels.promotion(key)
            row.caption.setText(text)
            row.caption.setToolTip(tip or '')

    def _load_captions(self):
        """The game's captions for this page: at once for the original textures, else read in the background
        (shared with the Wrestlers page)."""
        from koctool.qt.pages import game_labels
        m = self.model
        context = getattr(self, '_caption_source', None)
        if m is None or context is None:
            return
        serial = self.session.serial if not m.modern else None
        game_labels.load(self.window, *context, serial, done=lambda: self.model is m and self._label_captions())

    def _toggle_list(self):
        """Hide or show the promotion list (more room for the editor), like the Wrestlers roster."""
        visible = not self.split.widget(0).isVisible()
        self.split.widget(0).setVisible(visible)
        self.list_toggle.setToolTip('Hide the promotion list (more room for the editor)' if visible
                                    else 'Show the promotion list')
        from koctool.qt import icons
        self.list_toggle.setIcon(icons.icon('chevron-left' if visible else 'chevron-right', theme.tokens().text_muted))

    def _sync_preview(self):
        """The right column: one frame, the wrestler's name over the FROM ▶ TO column and the 3D view."""
        self.trade_panel.setMaximumWidth(self.TRADE_WIDTH)
        if self.model is not None and self.isVisible():
            self.preview.request(self.bank, self._selected_member())

    # ------------------------------------------------------------ availability
    def open_availability(self):
        """The availability popup under the badge (like the Wrestlers page's)."""
        if self.model is None or self.stable is None:
            return
        if self.availability_popup is None:
            self.availability_popup = AvailabilityPopup(self)
        self.availability_popup.open_at(self.availability_button)

    def _availability_invalid(self, text):
        self.availability_error.setText(text)
        self.availability_error.setVisible(bool(text))
        if self.availability_popup is not None:
            self.availability_popup.adjustSize()

    def _update_availability_badge(self):
        stable = self._stables[self.stable] if self.model is not None and self.stable is not None and \
            self.stable < len(self._stables) else None
        state = pm.availability_state(stable.availability, self.model.modern) if stable is not None else None
        self.availability_button.set_state(state)
        self.availability_button.setEnabled(stable is not None and not stable.reserved)
        self.availability_button.setToolTip(
            'Reserved slot' if stable is not None and stable.reserved else
            f'Availability: {LABELS[state]} (click to change it)' if state is not None else '')

    # ========================================================== EditorPage API
    def load(self, context):
        self._caption_source = (context.iso, context.edits, context.files)
        return pm.PromotionData.open(context.iso, context.edits, context.files, progress=context.progress)

    def populate(self, model):
        self.history.clear()
        keys = [bank.key for bank in model.banks]
        if self.bank_key not in keys:
            self.bank_key = keys[0]
            self.stable = self.member = None
        self._filling = True
        try:
            self.bank_box.clear()
            for bank in model.banks:
                self.bank_box.addItem(bank.label, bank.key)
            self.bank_box.setCurrentIndex(keys.index(self.bank_key))
        finally:
            self._filling = False
        self._pixmaps.clear()
        self._sync_name_width()
        self._load_captions()
        self.refresh()
        if self.requested is not None:
            self._select_requested()
        self.status('Choose a promotion. Select a wrestler to change their slot or affiliation.')
        # The editor is shown once the data is in: then 引退 is checked (a table saved with it out of place is
        # put right as an edit) and the preview loads the selected wrestler.
        QTimer.singleShot(0, self._repair_retired)
        QTimer.singleShot(0, self._repair_call_routing)
        QTimer.singleShot(0, self._sync_preview)

    def pending(self):
        return dict(self.drafts)

    def stage(self, model, drafts):
        return pm.stage(model, drafts)

    def discard(self):
        self.drafts.clear()
        self.history.clear()
        if self.model is not None:
            self.model.reset_working()

    def has_pending(self):
        return super().has_pending() or self._typed_name_pending()

    def commit_editors(self):
        return self._commit_name()

    def refresh_buttons(self):
        super().refresh_buttons()
        if hasattr(self, 'order_up'):
            self._buttons()

    def on_show(self, **kwargs):
        """``promotion=`` names-table identity ``(names_file, stable)``, ``(roster_file, names_file, stable)``
        or a stable id in the current roster; ``roster=`` a roster key ``(file, scenario)``."""
        if kwargs.get('promotion') is not None or kwargs.get('roster') is not None:
            self.requested = (kwargs.get('roster'), kwargs.get('promotion'))
        super().on_show(**kwargs)
        if self.requested is not None and self.model is not None and not self.busy:
            self._select_requested()
        QTimer.singleShot(0, self._sync_preview)     # the selected wrestler, if the preview was hidden

    def on_hide(self):
        self._commit_name()
        self.preview.cancel()

    def on_project_opened(self):
        super().on_project_opened()
        self.preview.forget()
        self.bank_key = self.stable = self.member = None

    def on_project_closed(self):
        super().on_project_closed()
        self.preview.forget()

    def shutdown(self):
        super().shutdown()
        self.preview.shutdown()

    # ================================================================ helpers
    @property
    def bank(self):
        if self.model is None or self.bank_key is None:
            return None
        return self.model.bank(self.bank_key)

    def _logo_pixmap(self, identity, width, height):
        m = self.model
        if m is None or not 0 <= identity < m.logos.count:     # (a logo added in the chooser too)
            return logo_pixmap(None, width, height)
        image = m.logo_image(identity)
        cached = self._pixmaps.get((identity, width, height))
        if cached is None or cached[0] is not image:
            padding = 3 if width < 80 else 8
            cached = (image, logo_pixmap(image, width, height, padding=padding, radius=5 if width < 80 else 8))
            self._pixmaps[(identity, width, height)] = cached
        return cached[1]

    def _original_stables(self):
        """The disc's promotion for each current ID (None for an added promotion), or None if unreadable."""
        return self.model.original_stables(self.bank)

    EDITED_ITEM = 'This promotion'

    def edited_state(self):
        """The promotion shown: yellow while it has edits not applied (its name being typed too), green once the
        project has it changed from the disc (added, or its name, logo, availability, wrestlers or calls)."""
        identity = getattr(self, 'stable', None)
        if identity is None or getattr(self, 'bank', None) is None:
            return super().edited_state()
        try:
            state = self._promotion_state(identity, self._original_stables())
        except (IndexError, KeyError, AttributeError, TypeError):
            return super().edited_state()
        return 'changed' if not state and self._typed_name_pending() else state

    def _promotion_state(self, identity, originals):
        bank = self.bank
        names = bank.names_file
        loaded = self.model.base_ids(bank).get(identity)
        if loaded is None:
            return 'changed'                 # added since the project was loaded
        if any(key in self.drafts for key in ((pm.NAME, names, identity), (pm.LOGO, names, identity),
                                              (pm.AVAILABILITY, names, identity), (pm.GROUP, bank.key, identity))):
            return 'changed'
        m = self.model
        from koctool.model import promotion_calls
        call = identity if m.calls is not None and names == self.REGULAR_NAMES and \
            identity < promotion_calls.CAPACITY and identity != promotion_calls.NONE else None
        if call is not None and self._call_drafted(call):
            return 'changed'
        stable = self._stables[identity]
        o = originals[identity] if originals is not None and identity < len(originals) else None
        if o is None:
            return 'applied' if originals is not None else ''        # added in the project
        if (stable.name, stable.logo, stable.availability) != (o.name, o.logo, o.availability):
            return 'applied'
        if self.model.base_groups(bank).get(loaded, ()) != self.model.original_groups(bank).get(identity, ()):
            return 'applied'
        if call is not None:
            base = tuple(m.call_base(call, n) for n in range(4))
            if base != tuple(m.call_disc(call, n) for n in range(4)) or any(e and m.call_replaced(e) for e in base):
                return 'applied'
        return ''

    def _name_capacity(self):
        bank = self.bank
        if self.model.modern:
            return 31 if bank.names_file == 2021 else 36
        return 39

    def _typed_name_pending(self):
        if self.model is None or self.stable is None or not hasattr(self, 'name_edit'):
            return False
        try:
            current = self._stables[self.stable].name
        except IndexError:
            return False
        text = self.name_edit.text()
        return text != current

    def _error(self, exc):
        self.window.error('Promotions', str(exc))

    # ================================================================= editing
    def _edit(self, operation, keys=(), *, groups=False, message='', on_error=None):
        """Run ``operation`` on the working model, record field-level intents and refresh."""
        if self.model is None or self.busy:
            return False
        before = dict(self.drafts)
        revision = self.model.records.revision
        try:
            operation()
        except (ValueError, IndexError, UnicodeError, StopIteration) as exc:
            if self.model.records.revision != revision:
                self._rebuild(before)
            (on_error or self._error)(exc)
            return False
        self.model.capture(self.drafts, keys)
        if groups:
            self.model.capture_groups(self.drafts, self.bank)
        if self.drafts != before:
            self.history.append(before)
            del self.history[:-60]
        self.changed()
        self.refresh()
        if message:
            self.status(message)
        return True

    def _rebuild(self, drafts):
        """Re-create the working state from intents (undo, failed multi-step edits)."""
        self.model.reset_working()
        try:
            pm.replay(self.model, drafts)
        except ValueError as exc:
            self.model.reset_working()
            drafts = {}
            self.status(f'Promotion drafts were reset: {exc}')
        self.drafts = dict(drafts)

    def undo(self):
        if not self.history or self.model is None or self.busy:
            return
        self._rebuild(self.history.pop())
        self.changed()
        self.refresh()
        self.status('Last promotion edit undone.')

    # names --------------------------------------------------------------------
    NAME_TIP = ('Full / Half controls typed and pasted Latin letters. Convert existing name changes the current '
                'name to that width. Japanese text is kept. Press Enter to rename.')

    def _sync_name_width(self):
        from koctool.model.ascii_font import installed
        enabled = installed(self.model.executable, self.model.profile) if self.model.executable else False
        context = self.model.context[0], getattr(self.session, 'current_project_path', None)
        if context != self._name_width_context:
            self._name_width_context = context
            self.name_width.width = 'half' if enabled else 'full'
        self.name_width.set_installed(enabled)

    def _convert_name(self):
        if self.model is None or self.stable is None or self.busy:
            return
        self.name_edit.convert_all(self.name_width.width)
        self._name_feedback()
        self._commit_name()

    def _name_feedback(self):
        if self.model is None or self.stable is None:
            return
        text = self.name_edit.text()
        capacity = self._name_capacity()
        error = ''
        try:
            size = len(text.encode('cp932'))
            count = f'{size} / {capacity} bytes (Shift-JIS)'
            if size > capacity:
                error = f'This name allows {capacity} Shift-JIS bytes; it needs {size}.'
            elif not text.strip():
                error = 'Enter a promotion name on a single line.'
        except UnicodeEncodeError:
            count = f'? / {capacity} bytes (Shift-JIS)'
            error = 'This text contains a character unavailable in the game’s Shift-JIS encoding.'
        self.name_edit.setToolTip(f'{count}\n{self.NAME_TIP}')
        self._show_error(error)

    def _show_error(self, text):
        self.name_error.setText(text)
        self.name_error.setVisible(bool(text))

    def _commit_name(self):
        if self.model is None or self.stable is None or not self._typed_name_pending():
            return True
        bank, identity, text = self.bank, self.stable, self.name_edit.text()
        if self._stables[identity].reserved:
            self.name_edit.setText(self._stables[identity].name)
            return True
        # The field already contains the selected width. Do not apply the global
        # Game Text preference again when capturing the promotion draft.
        return self._edit(lambda: self.model.rename(bank, identity, text, fullwidth=False),
                          [(pm.NAME, bank.names_file, identity)],
                          message='Promotion name changed. Apply changes to keep it in the project.',
                          on_error=lambda exc: self._show_error(str(exc)))

    def _original(self, identity=None):
        """The disc's promotion for a current ID (the selected one by default); None for an added promotion."""
        identity = self.stable if identity is None else identity
        originals = self._original_stables()
        if originals is None or identity is None or not 0 <= identity < len(originals):
            return None
        return originals[identity]

    def reset_name(self):
        original = self._original()
        if original is None:
            return
        bank, identity = self.bank, self.stable
        self._edit(lambda: self.model.rename(bank, identity, original.name, fullwidth=False),
                   [(pm.NAME, bank.names_file, identity)], message='Promotion name reset to the original disc.')

    # logo & availability ------------------------------------------------------
    def choose_logo(self):
        """Change logo…: the logo chooser — a logo for the promotion, and the logos themselves (their pictures
        imported or restored, logos added or deleted: logo_edit)."""
        if self.model is None or self.stable is None or self.busy:
            return
        bank, identity = self.bank, self.stable
        dialog = LogoChooserDialog(self.window, self, self._stables[identity].logo)
        if dialog.exec() and dialog.choice is not None:
            choice, m = dialog.choice, self.model
            self._edit(lambda: m.records.set_logo(bank, identity, choice), [(pm.LOGO, bank.names_file, identity)],
                       message='Promotion logo changed. Apply changes to keep it.')

    def logo_edit(self, drafts, message):
        """The logo chooser's change of the logos themselves (promotion_model's logo drafts: IMAGE / LOGOS): the
        working state rebuilt from ``drafts`` (one Undo); refused, the state as it was, when they cannot be
        replayed. True when taken."""
        if self.model is None or self.busy:
            return False
        before = dict(self.drafts)
        try:
            self.model.reset_working()
            pm.replay(self.model, drafts)
        except (ValueError, IndexError) as exc:
            self._rebuild(before)
            self._error(exc)
            return False
        self.drafts = dict(drafts)
        if self.drafts != before:
            self.history.append(before)
            del self.history[:-60]
        self._pixmaps.clear()
        self.changed()
        self.refresh()
        self.status(message)
        return True

    def reset_logo(self):
        original = self._original()
        if original is None:
            return
        bank, identity = self.bank, self.stable
        self._edit(lambda: self.model.records.set_logo(bank, identity, original.logo),
                   [(pm.LOGO, bank.names_file, identity)], message='Promotion logo reset to the original disc.')

    # calls ----------------------------------------------------------------------
    CALL_TIP = ('The ring announcer\'s call of the promotion, played as its wrestlers are introduced (Match Maker, '
                'when promotions that differ meet)')
    REGULAR_NAMES = 2001                # (the regular roster's promotions: the IDs the game's call table counts)

    def _call_row(self):
        """The selected promotion's own call row (model.promotion_calls: each promotion its own call — the user,
        2026-10-22, "Each stable to have their own unique call. I don't want shared calls"), or None."""
        m = self.model
        if m is None or m.calls is None or self.stable is None or self.bank is None or \
                self.bank.names_file != self.REGULAR_NAMES:
            return None
        return self.stable if self.stable in self._call_ids() else None

    def _call_ids(self):
        """The promotions that can have a call: every regular-roster promotion up to the calls' capacity (an added
        one too: the user, 2026-10-22, "For new promotions, I want to allow for the calls to be edited"), but
        フリー (no promotion to the game) and 引退."""
        from koctool.model import promotion_calls
        m = self.model
        count = min(len(m.records.stables(m.names_bank(self.REGULAR_NAMES))), promotion_calls.CAPACITY)
        return [n for n in range(count) if n != promotion_calls.NONE and n != m.retired_id()]

    def _promotion_name(self, row):
        """The regular roster's promotion ``row`` (its name now)."""
        m = self.model
        stables = m.records.stables(m.names_bank(self.REGULAR_NAMES))
        return (stables[row].name.strip() if row < len(stables) else '') or f'Promotion {row}'

    def _call_drafted(self, row):
        m = self.model
        return any((pm.CALL, row, n) in self.drafts or (pm.CALL_IMPORT, row, n) in self.drafts or
                   (pm.CALL_AUDIO, m.call(self.drafts, row, n)) in self.drafts for n in range(4))

    def _fill_call(self):
        from koctool.model import promotion_calls
        from koctool.model.caption_english import describe
        m = self.model
        editor = self.call_editor
        shown = m is not None and m.calls is not None
        self.call_row.setVisible(shown)         # (Red / Green: no call table known)
        if not shown:
            return
        row = self._call_row()
        a = self.call_announcer
        editor.set_announcer(a)
        if row is None:
            editor.set_enabled(False)
            editor.unload()
            editor.set_choices([], None)
            self._call_key = None
            self.call_row.set_state('', resettable=False)
            self.call_row.setToolTip(self.CALL_TIP + (
                '.\nCalls belong to the Regular roster\'s promotions.' if self.bank.names_file != self.REGULAR_NAMES
                else '.\nThe game counts its wrestlers as without a promotion: no call.'
                if self.stable in (promotion_calls.NONE, m.retired_id()) else
                f'.\nCalls cover promotions 0-{promotion_calls.CAPACITY - 1}.'))
            return
        # (enabled as soon as the page is: it was enabled only when not busy, and the page is busy while it loads,
        # so a call needed another promotion chosen first; the user, 2026-10-22, "when you load the promotion page,
        # the calls are disabled. you have to change promotion for it to enable". Each action checks busy itself.)
        editor.set_enabled(True)
        imported = self.drafts.get((pm.CALL_IMPORT, row, a))
        entry = None if imported is not None else m.call(self.drafts, row, a)
        # Every recording of this announcer that names a promotion, team or gym, each name once (the disc's
        # developer files name them; the user, 2026-10-22: "I want them all listed", "Why are there duplicates?"),
        # whose call it is now on its hover.
        ids = self._call_ids()
        users = {}
        for r in ids:
            if (pm.CALL_IMPORT, r, a) not in self.drafts:
                users.setdefault(m.call(self.drafts, r, a), []).append(self._promotion_name(r))
        # (なし first: no call for this announcer — an added promotion's start)
        choices = [(0, 'なし', 'None: no call' + (f'\nThe call of {" · ".join(users[0])}' if 0 in users else ''), '')]
        for e, text in m.call_names.get(a, ()):
            given = 'changed' if (pm.CALL_AUDIO, e) in self.drafts else 'applied' if m.call_replaced(e) else ''
            lines = [describe(text) or text]
            if e in users:
                lines.append(f'The call of {" · ".join(users[e])}')
            choices.append((e, text, '\n'.join(lines), given))
        own = self._promotion_name(row)
        if imported is not None:                # (a recording of one's own, not applied yet)
            choices.append((-1, own, f'{describe(own) or own}\nA recording of your own, not applied yet', 'changed'))
        elif entry not in {c[0] for c in choices}:
            # (an applied recording of one's own: a file of its own in KC2FIRE.AFS, named after its promotion)
            choices.append((entry, own, f'{describe(own) or own}\nA recording of your own ({m.call_file(entry)})',
                            'applied'))
        editor.set_choices(choices, -1 if imported is not None else entry)
        notes = [self.CALL_TIP + '.']
        # (the same four calls as another promotion: the game counts them as one company, no call when they meet —
        # the same name never heard twice; the user, 2026-10-22, "If groups have the same call name, do they get
        # calls?")
        if imported is None and any(m.call(self.drafts, row, n) for n in range(4)):
            rows = {r: ('import',) if any((pm.CALL_IMPORT, r, n) in self.drafts for n in range(4)) else
                    tuple(m.call(self.drafts, r, n) for n in range(4)) for r in ids}
            same = [self._promotion_name(r) for r in ids if r != row and rows[r] == rows[row]]
            if same:
                notes.append(f'The same call as {" · ".join(same)}: the game counts them as one promotion (no call '
                             'when they meet). A call of its own gives it calls against them.')
        self.call_row.setToolTip('\n'.join(notes))
        drafted = self._call_drafted(row)
        base = tuple(m.call_base(row, n) for n in range(4))
        applied = base != tuple(m.call_disc(row, n) for n in range(4)) or any(e and m.call_replaced(e) for e in base)
        state = 'changed' if drafted else 'applied' if applied else ''
        self.call_row.set_state(state, resettable=bool(state))
        if imported is None and not entry:      # (なし: nothing to play)
            editor.unload()
            self._call_key = None
            return
        self._load_call(entry, payload=imported)

    def _load_call(self, entry, play=False, payload=None):
        """The call in KC2FIRE.AFS entry ``entry`` (a drafted recording of it, else the project's) or the drafted
        recording ``payload`` (an import) in the player: decoded in the background, ready to play the moment it is
        asked for."""
        if payload is None and entry is not None:
            payload = self.drafts.get((pm.CALL_AUDIO, entry))
        key = (entry, hash(payload) if payload is not None else None)
        editor = self.call_editor
        cached = self._call_sounds.get(key)
        if cached is not None:
            if getattr(self, '_call_key', None) != key:
                editor.load(*cached)
                self._call_key = key
            if play:
                editor.toggle()
            return
        editor.unload()
        self._call_key = None
        self._call_serial += 1
        serial = self._call_serial
        iso, edits, files = self.model.context

        def work(context):
            from koctool.codecs.audio_preview import decode_stream
            from koctool.model import promotion_calls
            data = payload if payload is not None else promotion_calls.read_call(iso, edits, files, entry)
            result = decode_stream(data, context.cancelled)
            return result[0], result[1]

        def done(result):
            self._call_sounds[key] = result
            while len(self._call_sounds) > 32:
                self._call_sounds.pop(next(iter(self._call_sounds)))
            if serial != self._call_serial:
                return
            editor.load(*result)
            self._call_key = key
            if play:
                editor.toggle()

        def failed(exc):
            from concurrent.futures import CancelledError
            if serial == self._call_serial and not isinstance(exc, CancelledError):
                editor.time.setToolTip(f'This call could not be read: {exc}')
        from koctool.qt.tasks import run_task
        run_task(work, done=done, failed=failed)

    def _call_announcer_chosen(self, announcer):
        self.call_editor.stop()
        self.call_announcer = announcer
        self._fill_call()

    def play_call(self):
        row = self._call_row()
        if row is None:
            return
        if self.call_editor.loaded():
            self.call_editor.toggle()
        else:
            imported = self.drafts.get((pm.CALL_IMPORT, row, self.call_announcer))
            entry = None if imported is not None else self.model.call(self.drafts, row, self.call_announcer)
            if imported is not None or entry:
                self._load_call(entry, play=True, payload=imported)

    def _call_edit(self, change, message):
        """Run ``change`` on the call drafts; recorded for undo, the page refreshed."""
        before = dict(self.drafts)
        change()
        if self.drafts != before:
            self.history.append(before)
            del self.history[:-60]
            self.changed()
            self.refresh()
            self.status(message)

    def _set_call(self, row, announcer, entry):
        key = (pm.CALL, row, announcer)
        if entry == self.model.call_base(row, announcer):
            self.drafts.pop(key, None)
        else:
            self.drafts[key] = entry

    def choose_call(self, entry):
        """The promotion's call: the recording in KC2FIRE.AFS entry ``entry`` for the announcer shown, and the other
        three announcers' recordings of the same name with it (the user, 2026-10-22: "can all calls be linked.
        Example, Changing 1 promotion's call will change the other 3 calls accordingly"); なし for all four alike.
        A recording that names nothing the others have (an imported one) is this announcer's alone."""
        row = self._call_row()
        if row is None or entry is None or entry < 0 or self.busy:
            return                              # (-1: the drafted recording of one's own, chosen already)
        m, a = self.model, self.call_announcer
        names = [e for e, _ in m.call_names.get(a, ())]
        if entry == 0:
            chosen = {n: 0 for n in range(4)}
        elif entry in names:
            at = names.index(entry)
            chosen = {n: m.call_names[n][at][0] for n in range(4) if at < len(m.call_names.get(n, ()))}
        else:
            chosen = {a: entry}

        def change():
            for n, e in chosen.items():
                self.drafts.pop((pm.CALL_IMPORT, row, n), None)
                self._set_call(row, n, e)
        self._call_edit(change, 'Promotion call changed for every announcer. Apply changes to keep it.'
                        if len(chosen) > 1 else 'Promotion call changed. Apply changes to keep it.')

    def import_call(self):
        """A recording of one's own for this announcer's call, converted as the game streams calls (the rate and
        channels of the one it has now) and drafted: on Apply a KC2FIRE.AFS file of its own, so no other
        promotion's call changes with it (each promotion its own call)."""
        row = self._call_row()
        if row is None or self.busy:
            return
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, 'Import Call', '',
                                              'Audio (*.wav *.mp3 *.flac *.ogg *.adx *.vag);;All files (*.*)')
        if not path:
            return
        m, a = self.model, self.call_announcer
        # (converted like a call the game streams: this one's own, else 新日本プロレス's for a promotion with none)
        model_on = m.call_disc(row, a) or m.call_disc(0, a)
        iso, edits, files = m.context

        def work(context):
            from koctool.conversion.audio_conversion import decode_audio
            from koctool.model import promotion_calls
            pcm, info = decode_audio(path, raw_rate=48000)
            original = promotion_calls.read_call(iso, edits, files, model_on)
            return promotion_calls.encode_call(original, pcm, info.sample_rate)

        def done(adx):
            def change():
                self.drafts[(pm.CALL_IMPORT, row, a)] = adx
                self.drafts.pop((pm.CALL, row, a), None)
            self._call_edit(change, 'Call imported. Apply changes to keep it.')
            self.window.toast('Call imported. Apply changes to keep it.', 'success')
        self.window.run_busy('Importing Call', work, done, message='Converting the recording…')

    def reset_call(self):
        """The promotion's calls as the disc has them (every announcer's): their choice and their recordings."""
        row = self._call_row()
        if row is None or self.busy:
            return
        m = self.model
        own = tuple(m.call_disc(row, n) for n in range(4))
        iso = m.context[0]
        replaced = [entry for entry in own if entry and m.call_replaced(entry)]

        def apply(discs):
            def change():
                for a in range(4):
                    self.drafts.pop((pm.CALL_IMPORT, row, a), None)
                    self._set_call(row, a, own[a])
                for entry in own:
                    self.drafts.pop((pm.CALL_AUDIO, entry), None)
                self.drafts.update({(pm.CALL_AUDIO, entry): data for entry, data in discs.items()})
            self._call_edit(change, 'Promotion call reset to the original disc.')
        if not replaced:
            apply({})
            return

        def work(context):
            from koctool.model.wrestler_audio import read_archive_entries
            from koctool.model import promotion_calls
            return dict(zip(replaced, read_archive_entries(iso, promotion_calls.ARCHIVE, replaced, {}, {})))
        self.window.run_busy('Resetting Call', work, apply, message='Reading the disc\'s recordings…')

    def _availability_edited(self, value):
        if self.model is None or self.stable is None or self._filling:
            return
        bank, identity = self.bank, self.stable
        original = self._original(identity)
        existing = (original.availability,) if original is not None else ()
        if not self._edit(lambda: self.model.set_availability(bank, identity, value, existing=existing),
                          [(pm.AVAILABILITY, bank.names_file, identity)],
                          message='Promotion availability changed. Apply changes to keep it.'):
            self._fill_detail()

    def reset_availability(self):
        original = self._original()
        if original is None:
            return
        bank, identity = self.bank, self.stable
        value = original.availability
        self._edit(lambda: self.model.set_availability(bank, identity, value, existing=(value,)),
                   [(pm.AVAILABILITY, bank.names_file, identity)], message='Availability reset to the original disc.')

    # members -------------------------------------------------------------------
    def _selected_member(self):
        if self.member is None:
            return None
        return next((m for m in self._groups.get(self.stable, ()) if m.id == self.member), None)

    def reorder(self, delta):
        """Move the selected wrestler past the next row shown above (-1) or below (+1): rows the list hides
        (blank records, a filter) are stepped over, so the move is always visible."""
        member = self._selected_member()
        if member is None or self.busy:
            return
        shown = [int(self.member_tree.topLevelItem(i).data(0, ID_ROLE))
                 for i in range(self.member_tree.topLevelItemCount())]
        if member.id not in shown:
            return
        index = shown.index(member.id) + delta
        if not 0 <= index < len(shown):
            return
        self._drag_member(member.id, shown[index], delta > 0)

    def _drag_member(self, identity, target, after):
        if self.model is None or self.busy or identity == target:
            return
        bank, stable = self.bank, self.stable
        rows = self._groups.get(stable, [])
        member = next((m for m in rows if m.id == identity), None)
        if member is None or target not in {m.id for m in rows}:
            return
        order = [m.id for m in rows if m.id != identity]
        position = order.index(target) + int(after)
        self.member = identity
        self._edit(lambda: self.model.records.move(bank, identity, stable, position, parent=member.parent),
                   groups=True, message='Wrestler order changed. Apply changes to keep it.')

    def move_member(self):
        """Move the chosen wrestler to the TO promotion (the bottom of its list)."""
        member = self._selected_member()
        if member is None or self.busy:
            return
        bank = self.bank
        if self.trade_target is None:
            self._error(ValueError('Choose a destination promotion.'))
            return
        target = int(self.trade_target)
        parent = None
        if bank.scenario is not None:
            if self.parent_box.currentIndex() < 0:
                self._error(ValueError('Choose a parent promotion.'))
                return
            parent = int(self.parent_box.currentData())
        group = self.model.records.group(bank, target)
        if target == member.stable:
            position = next(i for i, m in enumerate(group) if m.id == member.id)
        else:
            position = sum(m.id != member.id for m in group)
        moved_away = target != self.stable

        def operation():
            self.model.records.move(bank, member.id, target, position, parent=parent)
        if self._edit(operation, groups=True,
                      message='Wrestler traded to the bottom of the TO promotion. Apply changes to keep it.'
                      if moved_away else 'Parent promotion changed. Apply changes to keep it.'):
            if moved_away:
                self._select_stable(target, member=member.id)

    def open_member(self):
        member = self._selected_member()
        if member is None or not member.name:
            return
        bank = self.bank
        number = 2019 if bank.scenario is not None else bank.file
        self.window.show_page('wrestlers', wrestler=(number, member.id))

    # order ---------------------------------------------------------------------
    # The promotions' menu order (the list on the left) and each promotion's wrestlers (its member list): drag a
    # row, or Move up / down (Ctrl+Up / Ctrl+Down).
    def _ordered_ids(self):
        return [s.id for s in sorted(self._stables, key=lambda s: (s.order, s.id))]

    def _promotion_order_differs(self):
        """Whether the promotions' menu order differs from the disc (Restore original promotion order)."""
        m, bank = self.model, self.bank
        if m is None:
            return False
        original = m.original_order(bank)
        known = set(original)                # added promotions are not part of the disc's order
        return bool(original) and [i for i in self._ordered_ids() if i in known] != original

    def _members_differ(self):
        """Whether the selected promotion's wrestlers (or their order) differ from the disc (Restore original
        order)."""
        m = self.model
        if m is None or self.stable is None:
            return False
        now = tuple((x.id, x.parent) for x in self._groups.get(self.stable, ()))
        return now != tuple(m.original_groups(self.bank).get(self.stable, ()))

    def _can_add(self):
        """New promotions go in the promotion tables the Match Maker scenario files do not define."""
        bank = self.bank
        return bank is not None and bank.scenario is None and not (self.model.modern and bank.names_file == 2021)

    def add_promotion(self):
        """A new promotion, set up like a promotion created in the game (a copy of a 新規団体 slot where the game
        has them): available and last in the menu. The real promotions keep their IDs; KOC II's 引退 must stay
        the table's last row (StableRecords.RETIRED), so the new promotion takes the ID 引退 had and 引退 (with
        the records filed under it) moves down one. Then it is selected, its name ready to type."""
        if self.model is None or self.busy or not self._can_add() or not self._commit_name():
            return
        bank, m = self.bank, self.model
        created = []
        if not self._edit(lambda: created.append(m.records.add_stable(bank)),
                          [(pm.RETIRED, bank.names_file), (pm.ADD, bank.names_file)],
                          message='Promotion added. Name it and choose its logo; Apply changes to keep it.'):
            return
        self._select_stable(created[0])
        self.name_edit.setFocus()
        self.name_edit.selectAll()

    # More… ---------------------------------------------------------------------
    def _update_actions(self):
        """More…'s actions for the promotion shown: Reset while it differs from the disc (not for an added one: it
        has no game defaults), Remove for an added one only (never the game's own promotions or 引退)."""
        m, identity = self.model, self.stable
        ready = m is not None and identity is not None and self.bank is not None and not self.busy
        added = ready and self._original() is None
        self.action_reset.setEnabled(ready and not added and (self._promotion_state(identity, self._original_stables())
                                                              != '' or self._members_differ()))
        self.action_reset.setToolTip(
            'A promotion the project added has no game defaults: remove it instead' if added else
            'Its name, logo, availability, calls and wrestlers as the original disc has them (one Undo)')
        removable = ready and m.removable(self.bank, identity)
        self.action_remove.setVisible(removable)
        self.action_remove.setEnabled(removable)
        self.action_remove.setToolTip('Take this added promotion out again: its wrestlers go back to their promotions '
                                      'on the disc, the promotions after it move up one ID')

    def reset_promotion(self):
        """The promotion as the disc has it — name, logo, availability, its calls (all four announcers) and its
        wrestlers — in one edit (one Undo)."""
        original = self._original()
        if self.model is None or self.stable is None or original is None or self.busy or not self._commit_name():
            return
        m, bank, identity = self.model, self.bank, self.stable
        names = bank.names_file
        row = self._call_row()
        own = tuple(m.call_disc(row, n) for n in range(4)) if row is not None else ()
        replaced = [entry for entry in own if entry and m.call_replaced(entry)]

        def apply(discs):
            def operation():
                stable = m.records.stables(bank)[identity]
                if stable.name != original.name:
                    m.rename(bank, identity, original.name, fullwidth=False)
                if stable.logo != original.logo:
                    m.records.set_logo(bank, identity, original.logo)
                if stable.availability != original.availability:
                    m.set_availability(bank, identity, original.availability, existing=(original.availability,))
                m.restore_members(bank, identity)
                if row is not None:                 # (as reset_call: every announcer's call and recording)
                    for a in range(4):
                        self.drafts.pop((pm.CALL_IMPORT, row, a), None)
                        self._set_call(row, a, own[a])
                    for entry in own:
                        self.drafts.pop((pm.CALL_AUDIO, entry), None)
                    self.drafts.update({(pm.CALL_AUDIO, entry): data for entry, data in discs.items()})
            self._edit(operation, [(pm.NAME, names, identity), (pm.LOGO, names, identity),
                                   (pm.AVAILABILITY, names, identity)], groups=True,
                       message='Promotion reset to the original disc. Apply changes to keep it.')
        if not replaced:
            apply({})
            return
        iso = m.context[0]

        def work(context):
            from koctool.model.wrestler_audio import read_archive_entries
            from koctool.model import promotion_calls
            return dict(zip(replaced, read_archive_entries(iso, promotion_calls.ARCHIVE, replaced, {}, {})))
        self.window.run_busy('Resetting Promotion', work, apply, message='Reading the disc\'s recordings…')

    def remove_promotion(self):
        """Take an added promotion out again (asked first): its wrestlers back to their promotions on the disc, the
        promotions after it one ID up (their names, logos, calls and wrestlers with them). A draft like any other:
        Undo brings it back, Apply changes keeps it."""
        m, bank, identity = self.model, self.bank, self.stable
        if m is None or identity is None or self.busy or not m.removable(bank, identity) or not self._commit_name():
            return
        stable = self._stables[identity]
        name = stable.name.strip() or f'Promotion {identity:04X}'
        count = len(self._groups.get(identity, ()))
        message = (f'Remove {name} (ID {identity:04X})? '
                   + ('Its wrestler goes back to their promotion on the disc. ' if count == 1 else
                      f'Its {count} wrestlers go back to their promotions on the disc. ' if count else '')
                   + 'The promotions after it move up one ID. Undo brings it back; Apply changes keeps it.')
        if self.window.ask('Remove Promotion', message, ('Remove', 'Cancel'), default=1) != 0:
            return
        # (the name box let go first: the IDs move, and text it kept for this promotion must not rename the one that
        # takes its ID)
        self.name_edit.clearFocus()
        # (then the promotion before it in the menu, at its ID now)
        order = self._ordered_ids()
        at = order.index(identity)
        neighbour = order[at - 1] if at > 0 else order[at + 1] if at + 1 < len(order) else None
        names = bank.names_file

        def operation():
            m.remove(bank, identity)
            m.recapture(self.drafts, names)
            if m.calls is not None and names == self.REGULAR_NAMES:
                # (its calls go with it; the later promotions' calls move up one with them)
                for key in sorted((k for k in self.drafts if k[0] in (pm.CALL, pm.CALL_IMPORT) and k[1] >= identity),
                                  key=lambda k: k[1]):
                    value = self.drafts.pop(key)
                    if key[1] > identity:
                        self.drafts[(key[0], key[1] - 1, key[2])] = value
        if self._edit(operation, message=f'{name} removed. Apply changes to keep it.') and neighbour is not None:
            self.name_edit.setText(self._stables[self.stable].name)
            self._select_stable(neighbour - (neighbour > identity))

    def _repair_call_routing(self):
        """Offer an ordinary Apply/Undo draft for inherited silent call routes."""
        m=self.model
        if m is None or m.calls is None or (pm.CALL_ROUTING,2001) in self.drafts:return
        if self.busy:
            QTimer.singleShot(100,self._repair_call_routing)
            return
        from koctool.model import promotion_calls
        bank=m.names_bank(2001)
        rows=m.records.stables(bank)
        if not promotion_calls.routing_repairs(m.executable,len(rows),m.retired_id()):return
        self._edit(lambda:self.drafts.update({(pm.CALL_ROUTING,2001):True}),
                   message='Assigned promotion calls have an old silent route. Apply changes, save and rebuild '
                           'the ISO to repair it. Recordings and wrestler affiliations are kept.')

    def _repair_retired(self):
        """KOC II expects 引退 in the table's last row, last in the menu order (StableRecords.RETIRED); a table
        saved otherwise (a promotion added after it by an earlier version) lists a promotion's wrestlers twice
        in the game. Put it right as an edit (Apply changes keeps it)."""
        m, bank = self.model, self.bank
        if m is None or bank is None or bank.scenario is not None or m.records.retired_last(bank):
            return
        if self.busy:                        # still loading or applying: once that is done
            QTimer.singleShot(100, self._repair_retired)
            return
        retired = m.records._retired(m.records.stables(bank))
        order = [s.id for s in m.records.stables(bank) if s.id != retired.id] + [retired.id]
        mapping = {old: new for new, old in enumerate(order)}
        def operation():
            m.records.repair_retired(bank)
            self.stable = mapping.get(self.stable, self.stable)
            self.trade_target = mapping.get(self.trade_target, self.trade_target)
        if self._edit(operation, [(pm.RETIRED, bank.names_file)]):
            self.status('Retired was moved back to the final row so added promotions stay selectable. '
                        'Its availability was kept. Apply changes, save and rebuild the ISO.')

    def reorder_promotion(self, delta):
        if self.model is None or self.stable is None or self.busy:
            return
        ids = self._ordered_ids()
        index = ids.index(self.stable)
        if not 0 <= index + delta < len(ids):
            return
        bank, identity = self.bank, self.stable
        self._edit(lambda: self.model.records.move_promotion(bank, identity, index + delta),
                   [(pm.ORDER, bank.names_file)], message='Promotion order changed. Apply changes to keep it.')

    def _drag_promotion(self, identity, target, after, select=True):
        """A promotion dragged in the list (its row becomes the selection) or in the TO list (the selection
        stays)."""
        if self.model is None or self.busy or identity == target:
            return
        bank = self.bank
        order = [i for i in self._ordered_ids() if i != identity]
        if target not in order:
            return
        if select:
            self.stable, self.member = identity, None
        self._edit(lambda: self.model.records.move_promotion(bank, identity, order.index(target) + int(after)),
                   [(pm.ORDER, bank.names_file)], message='Promotion order changed. Apply changes to keep it.')

    def restore_promotion_order(self):
        """The promotions' menu order back to the disc's (names and availability are not changed)."""
        if self.model is None:
            return
        bank = self.bank
        order = self.model.original_order(bank)
        retired = self.model.records._retired(self._stables)

        def operation():
            # The disc's promotions back in the disc's order (added ones follow; 引退 stays last anyway).
            for position, identity in enumerate(order):
                if retired is None or identity != retired.id:
                    self.model.records.move_promotion(bank, identity, position)
        self._edit(operation, [(pm.ORDER, bank.names_file)], message='Promotion order restored to the original disc.')

    def restore_members(self):
        """The selected promotion's wrestlers and their order back to the disc's. (Legacy also re-applied original
        availability here on KOC II, which silently undid availability edits; availability has its own reset.)"""
        if self.model is None or self.stable is None:
            return
        bank, identity = self.bank, self.stable
        self._edit(lambda: self.model.restore_members(bank, identity), groups=True,
                   message='This promotion’s wrestlers and their order were restored to the original disc.')

    # ============================================================== selection
    def _bank_chosen(self, index):
        if self._filling or self.model is None:
            return
        if not self._commit_name():
            self.bank_box.setCurrentIndex([b.key for b in self.model.banks].index(self.bank_key))
            return
        self.bank_key = self.bank_box.itemData(index)
        self.stable = self.member = None
        self.promo_search.clear()
        self.member_search.clear()
        self.refresh()
        self._repair_retired()               # the roster just chosen may have 引退 out of place

    def _promotion_chosen(self, current, previous=None):
        if self._filling or current is None:
            return
        self._select_stable(int(current.data(0, ID_ROLE)))

    def _select_stable(self, identity, member=None):
        if self.model is None:
            return
        if identity != self.stable and not self._commit_name():
            self.name_edit.setText(self._stables[self.stable].name)
            self._show_error('')
        self.stable = identity
        self.member = member
        self.member_search.clear()
        # Only the selection moves: rebuilding the list here reset its scroll position.
        self._select_in_list(identity)
        self._fill_detail()
        self._buttons()

    def _select_in_list(self, identity):
        for row in range(self.promo_list.topLevelItemCount()):
            item = self.promo_list.topLevelItem(row)
            if int(item.data(0, ID_ROLE)) == identity:
                if self.promo_list.currentItem() is not item:
                    self._filling = True
                    try:
                        self.promo_list.setCurrentItem(item)
                    finally:
                        self._filling = False
                return

    def _select_requested(self):
        (roster, request), self.requested = self.requested, None
        m = self.model
        bank, identity = None, None
        if roster is not None:
            roster = tuple(roster)
            bank = next((b for b in m.banks if b.key == roster), None)
            if bank is None:
                return
            if request is None:
                stables = m.records.stables(bank)
                usable = [s for s in sorted(stables, key=lambda s: (s.order, s.id)) if not s.reserved]
                request = (usable or list(stables))[0].id
        if isinstance(request, int):
            bank, identity = bank or self.bank, request
        elif isinstance(request, (tuple, list)) and len(request) == 2:
            names, identity = request
            current = self.bank
            bank = current if current is not None and current.names_file == names else next(
                (b for b in m.banks if b.names_file == names), None)
        elif isinstance(request, (tuple, list)) and len(request) == 3:
            file, names, identity = request
            bank = next((b for b in m.banks if b.file == file and b.names_file == names), None)
        if bank is None or identity is None:
            return
        stables = m.records.stables(bank)
        if not 0 <= int(identity) < len(stables):
            return
        self._commit_name()
        self.bank_key = bank.key
        self.bank_box.setCurrentIndex([b.key for b in m.banks].index(bank.key))
        self.stable, self.member = int(identity), None
        self.promo_search.clear()
        self.tabs.setCurrentIndex(self.PROFILE)
        self.refresh()

    def _member_chosen(self):
        if self._filling:
            return
        item = self.member_tree.currentItem()
        self.member = int(item.data(0, ID_ROLE)) if item is not None else None
        self.trade_member.blockSignals(True)
        self.trade_member.setCurrentIndex(self.trade_member.findData(self.member))
        self.trade_member.blockSignals(False)
        member = self._selected_member()
        self._sync_move_boxes(member)
        if self.preview.isVisible():
            self.preview.request(self.bank, member)
        self._buttons()

    def _trade_member_chosen(self, index):
        if self._filling or self.model is None or self.busy:
            return
        identity = self.trade_member.itemData(index)
        if identity is None:
            return
        # The Profile filter must not hide a wrestler chosen in the Trade tab.
        self.member = identity
        self.member_search.clear()
        for row in range(self.member_tree.topLevelItemCount()):
            item = self.member_tree.topLevelItem(row)
            if item.data(0, ID_ROLE) == identity:
                self.member_tree.setCurrentItem(item)
                self._member_chosen()
                return

    def _tab_changed(self, index):
        self._commit_name()
        self._sync_preview()

    def _theme_changed(self, *_):
        self._pixmaps.clear()
        if self.model is not None:
            self.refresh()

    # ================================================================ filling
    def refresh(self):
        m = self.model
        if m is None:
            return
        bank = self.bank
        r = m.records
        self._stables = r.stables(bank)
        self._groups = m.groups(r, bank)
        self._assignable = r.assignable_stables(bank)
        self._labels = m.logo_labels()
        if self.stable is None or not 0 <= self.stable < len(self._stables):
            usable = [s for s in sorted(self._stables, key=lambda s: (s.order, s.id)) if not s.reserved]
            self.stable = (usable or list(self._stables))[0].id if self._stables else None
        self._wrestler_states = self._read_wrestler_states(bank)
        self._fill_promotions()
        self._fill_detail()
        self._buttons()

    def _read_wrestler_states(self, bank):
        """{wrestler id: 1 available / -1 unlockable / 0 hidden} for the roster's wrestlers (their availability
        flags, as the Wrestlers page reads them), for the badges in the member and order tables."""
        import struct
        from koctool.model import wrestler_availability
        m = self.model
        states = {}
        try:
            if m.modern:
                data = m.records.read(2019 if bank.scenario is not None else bank.file)
                count = struct.unpack_from('<I', data)[0]
                for i in range(count):
                    states[i] = wrestler_availability.state(data[16 + i * 64 + 16], True)
            else:
                counts, positions = m.records._legacy_positions(bank)
                data = m.records.read(bank.file)
                for i in range(counts[13]):
                    p = positions[13] + i * 4 + 2
                    states[i] = wrestler_availability.state(int.from_bytes(data[p:p + 2], 'little'), False)
        except (ValueError, IndexError, KeyError, struct.error, AttributeError):
            return {}
        return states

    def _list_states(self):
        """{promotion ID: '' / 'changed' / 'applied'}: any edit of the promotion (name, logo, availability,
        members) or of its place in the menu order — highlighted like edited wrestlers in the Wrestlers roster."""
        m, bank = self.model, self.bank
        names = bank.names_file
        originals = self._original_stables()
        # Places are compared among the promotions both states have (an added promotion shifts no one's place).
        now_of = {loaded: now for now, loaded in m.base_ids(bank).items()}
        base = [now_of[i] for i in m.value(m.base, (pm.ORDER, names)) if i in now_of]
        original = m.original_order(bank) or base
        order = self._ordered_ids()
        loaded, disc = set(base), set(original)
        now = [i for i in order if i in loaded]
        before = [i for i in base if i in disc]
        then = [i for i in original if i in loaded]
        states = {}
        for identity in order:
            moved = identity in loaded and now.index(identity) != base.index(identity)
            placed = identity in before and identity in then and before.index(identity) != then.index(identity)
            edited = self._promotion_state(identity, originals)
            states[identity] = ('changed' if moved or edited == 'changed' else
                                'applied' if placed or edited == 'applied' else '')
        return states

    def _fill_promotions(self):
        """Every promotion slot in menu order (hidden and reserved ones too): logo and name, ID, availability
        badge. Reserved and out-of-scenario slots are greyed; edited ones tinted, as in the Wrestlers roster."""
        if self.model is None:
            return
        bank = self.bank
        scenario = bank.scenario is not None
        assignable = {s.id for s in self._assignable}
        needle = normalized(self.promo_search.text())
        t = theme.tokens()
        faint, muted = QBrush(QColor(t.text_faint)), QBrush(QColor(t.text_muted))
        visible = [s for s in sorted(self._stables, key=lambda s: (s.order, s.id))
                   if not needle or needle in normalized(s.name) or needle in f'{s.id:04x}']
        states = self._list_states()
        tree = self.promo_list
        items = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
        # The same rows (an edit, not a new order or filter): update them in place, so the list never moves.
        rebuild = [int(item.data(0, ID_ROLE)) for item in items] != [s.id for s in visible]
        scroll = tree.verticalScrollBar().value()
        self._filling = True
        try:
            if rebuild:
                tree.clear()
                items = [QTreeWidgetItem(['', '', '']) for _ in visible]
                tree.addTopLevelItems(items)
            current = None
            for s, item in zip(visible, items):
                count = len(self._groups.get(s.id, ()))
                state = pm.availability_state(s.availability, self.model.modern)
                notes = [f'{count} wrestler{"" if count == 1 else "s"}']
                if s.reserved:
                    notes.append('Reserved slot (for promotions created in the game)')
                elif scenario and s.id not in assignable:
                    notes.append('Not in this scenario')
                item.setFlags(ReorderTree.item_flags())        # drag a row to change the menu order
                item.setText(0, s.name or '(reserved)' if s.reserved else s.name or '(unnamed)')
                item.setText(1, f'{s.id:04X}')
                item.setIcon(0, QIcon(self._logo_pixmap(s.logo, *LIST_LOGO)))
                item.setData(0, ID_ROLE, s.id)
                item.setData(2, AVAIL_ROLE, state)
                item.setTextAlignment(1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                # (its English under the name: 2026-10-23, "Hover tooltips to have english translation")
                tip = (f'{with_english(s.name or "(reserved)")}\nID {s.id:04X} · order {s.order + 1} · '
                       f'{LABELS[state]} ({s.availability:04X})\n' + ' · '.join(notes))
                grey = s.reserved or state == 0 or (scenario and s.id not in assignable)
                brush = state_brush(states.get(s.id, ''))
                for column in range(3):
                    item.setToolTip(column, tip)
                    item.setBackground(column, brush)
                item.setForeground(0, faint if grey else QBrush(QColor(t.text)))
                item.setForeground(1, faint if grey else muted)
                if s.id == self.stable:
                    current = item
            if current is not None and tree.currentItem() is not current:
                tree.setCurrentItem(current)
            if rebuild:
                tree.doItemsLayout()             # the scroll range is stale until the rows are laid out
                tree.verticalScrollBar().setValue(scroll)
            total = len(self._stables)
            shown = len(visible)
            self.rail_count.setText(f'{total} promotions' if shown == total else f'{shown} of {total}')
        finally:
            self._filling = False

    def _fill_detail(self):
        m = self.model
        if m is None or self.stable is None:
            return
        bank, identity = self.bank, self.stable
        stable = self._stables[identity]
        originals = self._original_stables()
        original = originals[identity] if originals is not None and identity < len(originals) else None
        names = bank.names_file
        self._filling = True
        try:
            # Header: the logo, the name and the ID.
            self.promo_title.setText(stable.name or ('(reserved)' if stable.reserved else '(unnamed)'))
            self.header_logo.setPixmap(self._logo_pixmap(stable.logo, *HEADER_LOGO))
            self.promo_subtitle.setText(f'ID {identity:04X}')
            # Profile: the name and the logo (rows painted in their edit state, with their reset).
            if not self.name_edit.hasFocus() or not self._typed_name_pending():
                self.name_edit.setText(stable.name)
                self._show_error('')
            self.name_edit.setReadOnly(stable.reserved)
            self._name_feedback()
            name_state = ('changed' if (pm.NAME, names, identity) in self.drafts else
                          'applied' if original is not None and original.name != stable.name else '')
            self.name_row.set_state(name_state, resettable=original is not None and original.name != stable.name
                                    and not stable.reserved)
            logo = stable.logo
            image = m.logo_image(logo) if 0 <= logo < m.logos.count else None
            self.logo_plate.set_image(image)
            logo_state = ('changed' if (pm.LOGO, names, identity) in self.drafts else
                          'applied' if original is not None and original.logo != logo else '')
            self.logo_row.set_state(logo_state, resettable=original is not None and original.logo != logo)
            text = self._labels[logo] if 0 <= logo < len(self._labels) else 'Unknown logo'
            self.logo_caption.setText(f'Logo {logo + 1} · {text}' if logo != m.logos.retired else f'{text} marker')
            self.logo_caption.setToolTip(self.logo_caption.text())
            # Availability: the badge beside the tabs, and its popup.
            self.availability.configure(stable.availability, original.availability if original else None,
                                        m.availability_choices(), m.hidden_flag(),
                                        lambda value: pm.availability_state(value, m.modern),
                                        enabled=not stable.reserved)
            avail_state = ('changed' if (pm.AVAILABILITY, names, identity) in self.drafts else
                           'applied' if original is not None and original.availability != stable.availability else '')
            self.availability_row.set_state(avail_state, resettable=original is not None and not stable.reserved
                                            and original.availability != stable.availability)
            self._update_availability_badge()
            self._fill_call()
        finally:
            self._filling = False
        self._fill_members()
        # (once the promotion is shown — its own name in the box: the previous one's there looked typed, Edited for no
        # edit; the user, 2026-10-25, "the Edited pill badge appears when switching between promotions")
        self.refresh_badge()

    def _fill_members(self):
        m = self.model
        tree = self.member_tree
        if m is None or self.stable is None:
            tree.clear()
            self.trade_member.clear()
            return
        bank = self.bank
        scenario = bank.scenario is not None
        tree.setColumnHidden(2, not scenario)
        rows = self._groups.get(self.stable, [])
        names = {s.id: s.name for s in self._stables}
        base = m.positions(m.base_groups_now(bank))         # (by the promotions' IDs now: one added moves 引退)
        original = m.positions(m.original_groups(bank))
        needle = normalized(self.member_search.text())
        show_blank = self.show_blank.isChecked()
        t = theme.tokens()
        self._filling = True
        chosen = None
        scroll = tree.verticalScrollBar().value()        # kept: an edit elsewhere must not move the table
        try:
            tree.clear()
            for index, member in enumerate(rows):
                if not member.name and not show_blank:
                    continue
                if needle and needle not in normalized(member.name) and needle not in f'{member.id:04x}':
                    continue
                item = QTreeWidgetItem([str(index + 1), member.name or '(blank record)',
                                        names.get(member.parent, '') if member.parent is not None else '',
                                        f'{member.id:04X}', ''])
                item.setFlags(ReorderTree.item_flags())
                item.setData(0, ID_ROLE, member.id)
                item.setData(4, AVAIL_ROLE, self._wrestler_states.get(member.id))
                position = (member.stable, index, member.parent)
                state = ('changed' if position != base.get(member.id) else
                         'applied' if base.get(member.id) != original.get(member.id) else '')
                notes = [with_english(member.name)] if member.name else []
                if member.parent is not None and names.get(member.parent):
                    notes.append('Parent: ' + with_english(names[member.parent]).replace('\n', ' · '))
                if state:
                    brush = state_brush(state)
                    for column in range(5):
                        item.setBackground(column, brush)
                    notes.append('Edited — not applied yet' if state == 'changed'
                                 else 'Slot or affiliation differs from the original disc')
                for column in range(5):
                    item.setToolTip(column, '\n'.join(notes))
                if not member.name:
                    item.setForeground(1, QBrush(QColor(t.text_faint)))
                for column in (0, 3):
                    item.setTextAlignment(column, Qt.AlignmentFlag.AlignCenter)
                tree.addTopLevelItem(item)
                if chosen is None or member.id == self.member:
                    chosen = item
            tree.doItemsLayout()
            tree.verticalScrollBar().setValue(scroll)
            if chosen is not None:
                tree.setCurrentItem(chosen)
                tree.scrollToItem(chosen)        # only scrolls when the chosen wrestler is out of view
        finally:
            self._filling = False
        self.trade_member.blockSignals(True)
        try:
            self.trade_member.clear()
            for member in rows:
                if member.name or show_blank:
                    self.trade_member.addItem(f'{member.id:04X} · {member.name or "(blank record)"}', member.id)
                    self.trade_member.setItemData(self.trade_member.count() - 1, with_english(member.name),
                                                  Qt.ItemDataRole.ToolTipRole)
        finally:
            self.trade_member.blockSignals(False)
        self.members_heading.setText('MATCH MAKER ROSTER POOL' if scenario else 'PROMOTION MEMBERS')
        self.members_count.setText(f'{len(rows)} wrestler{"" if len(rows) == 1 else "s"}'
                                   + (' in scenario pool' if scenario else ''))
        self.scenario_note.setVisible(scenario)
        self.parent_label.setVisible(scenario)
        self.parent_box.setVisible(scenario)
        self._fill_move_targets()
        self._member_chosen()

    def _fill_move_targets(self):
        """The TO list: every promotion a wrestler can move to, numbered in menu order (as the game lists them)."""
        self._filling = True
        scroll = self.target_list.verticalScrollBar().value()
        states = self._list_states()
        try:
            self.target_list.clear()
            for number, s in enumerate(sorted(self._assignable, key=lambda s: (s.order, s.id)), 1):
                item = QTreeWidgetItem([str(number), s.name])
                item.setFlags(ReorderTree.item_flags())
                item.setData(0, ID_ROLE, s.id)
                for column in range(2):
                    item.setToolTip(column, with_english(s.name))
                item.setTextAlignment(0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                brush = state_brush(states.get(s.id, ''))
                for column in range(2):
                    item.setBackground(column, brush)
                self.target_list.addTopLevelItem(item)
            self.target_list.doItemsLayout()
            self.target_list.verticalScrollBar().setValue(scroll)
            self.parent_box.clear()
            for s in self._assignable:
                self.parent_box.addItem(s.name, s.id)
        finally:
            self._filling = False

    def _sync_move_boxes(self, member):
        """FROM: the wrestler's promotion; TO starts there too (choose another in the list)."""
        ids = [s.id for s in self._assignable]
        self.parent_box.setCurrentIndex(ids.index(member.parent) if member is not None and member.parent in ids else -1)
        if member is None:
            self.trade_target = None
        elif self.trade_target is None or self.trade_target not in ids:
            self.trade_target = member.stable
        self._select_target(self.trade_target)
        self._show_trade()

    def _select_target(self, identity):
        self._filling = True
        try:
            for row in range(self.target_list.topLevelItemCount()):
                item = self.target_list.topLevelItem(row)
                if int(item.data(0, ID_ROLE)) == identity:
                    self.target_list.setCurrentItem(item)
                    return
            self.target_list.setCurrentItem(None)
        finally:
            self._filling = False

    def _target_chosen(self):
        if self._filling:
            return
        item = self.target_list.currentItem()
        self.trade_target = int(item.data(0, ID_ROLE)) if item is not None else None
        self._show_trade()
        self._buttons()

    def _show_trade(self):
        """FROM ▼ the wrestler's promotion's logo ▶ TO ▼ the destination's, and the destination's name."""
        member = self._selected_member()
        source = self._stables[member.stable] if member is not None and member.stable < len(self._stables) else None
        target = (self._stables[self.trade_target] if self.trade_target is not None and
                  self.trade_target < len(self._stables) else None)
        m = self.model
        for widget, stable in ((self.from_logo, source), (self.to_logo, target)):
            logo = stable.logo if stable is not None else -1
            widget.set_image(m.logo_image(logo) if m is not None and 0 <= logo < m.logos.count else None)
            widget.setToolTip(with_english(stable.name) if stable is not None else '')
        self.to_name.setText(target.name if target is not None else '')
        if not self.preview.isVisible():         # the 3D view names the wrestler itself while it shows
            self.preview.caption.setText(member.name if member is not None else '')

    def _buttons(self):
        ready = self.model is not None and not self.busy
        member = self._selected_member() if ready else None
        self.undo_button.setEnabled(ready and bool(self.history))
        self.more.setEnabled(ready and self.stable is not None)
        scenario = ready and self.bank.scenario is not None
        moving = member is not None and self.trade_target is not None and (
            self.trade_target != member.stable or scenario)
        self.move_button.setEnabled(ready and moving)
        self.trade_member.setEnabled(ready and self.trade_member.count() > 0)
        self.target_list.setEnabled(ready and member is not None)
        self.parent_box.setEnabled(ready and member is not None)
        self.open_button.setEnabled(ready and member is not None and bool(member.name))
        shown = [int(self.member_tree.topLevelItem(i).data(0, ID_ROLE))
                 for i in range(self.member_tree.topLevelItemCount())]
        row = shown.index(member.id) if member is not None and member.id in shown else -1
        self.order_up.setEnabled(ready and row > 0)
        self.order_down.setEnabled(ready and 0 <= row < len(shown) - 1)
        # Restore buttons show only while there is something to restore (hide_when_disabled).
        self.member_restore.setEnabled(ready and self._members_differ())
        self.promo_restore.setEnabled(ready and self._promotion_order_differs())
        self.new_promo_button.setEnabled(ready and self._can_add())
        self.new_promo_button.setToolTip(
            'Add a promotion with a new ID after the existing ones (the existing promotions keep theirs), set up like '
            'a promotion created in the game' if not ready or self._can_add() else
            'Match Maker’s promotions come from its scenario files; add promotions to the regular roster instead')
        selected = ready and self.stable is not None
        reserved = selected and self.stable < len(self._stables) and self._stables[self.stable].reserved
        for widget in (self.name_edit, self.logo_plate, self.logo_change):
            widget.setEnabled(selected)
        retired = self.model.records._retired(self._stables) if ready else None
        self.logo_change.setEnabled(selected and (retired is None or self.stable != retired.id))
        self.name_width_toggle.setEnabled(selected and not reserved)
        self.convert_name_button.setEnabled(selected and not reserved)
        self.availability.setEnabled(selected and not reserved)
