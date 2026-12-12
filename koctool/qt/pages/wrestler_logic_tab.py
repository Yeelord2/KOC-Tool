"""COM Logic tab, laid out like the game's COMPUTER LOGIC screen. KOC II: the situations and the situation's
variants in two frames across the top; then the opponent-damage column (相手ダメージ), the actions (with their
buttons and NEXT for actions that open another menu; Back in the frame's corner) and their percentages side
by side; and at the bottom the 技名 bar: the selected action's move and the total. Red / Green
(LegacyLogicTab) follow their own screen. Every frame has the page's padding, and list rows look like the
action rows. Captions come from the games' textures (game_labels), with the direct English on hover."""
from PyQt6.QtCore import QEvent, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QScrollArea, QSizePolicy,
                             QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from koctool.model.caption_english import describe
from koctool.qt import theme
from koctool.qt.pages import game_labels, move_badges
from koctool.qt.pages.wrestler_moves_tab import InputCell, with_english
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING, TAB_MARGINS, NumberBox, Segmented, _reset_icon
from koctool.qt.preview import ElidedLabel
from koctool.qt.widgets import Card, button, clear_layout, label, set_role, tool_button

ROW_HEIGHT = 34
ROW_GAP = 2             # between rows (the action and percentage columns' layout spacing)
DAMAGE_WIDTH = 150      # the damage column (every game)
PERCENT_WIDTH = 170     # the percentages column; the 技名 bar's total sits over it
VALUE_HEIGHT = 26       # the move name box in the bottom bars
BAR_HEIGHT = VALUE_HEIGHT + 2 * FRAME_PADDING   # 技名, NAME OF MOVE and RATE: one height in every game
# The caption font of the bottom bars (技名, RATE, NAME OF MOVE) and the 相手ダメージ label: the app's section
# captions (theme.py role "section"); totals use its h2.
CAPTION_FONT = 'font-size: 8pt; font-weight: 700; letter-spacing: 1px;'
TOTAL_FONT = 'font-size: 13pt; font-weight: 600;'


class ListRowDelegate(QStyledItemDelegate):
    """A list row painted like the action rows (LogicRow): the same height, gap, font and text colour; the
    selection (and hover) a rounded band; the text centred, like the game's lists."""

    def sizeHint(self, option, index):
        return QSize(0, ROW_HEIGHT + ROW_GAP)

    def paint(self, painter, option, index):
        t = theme.tokens()
        band = QRectF(option.rect).adjusted(0.5, ROW_GAP / 2 + 0.5, -0.5, -ROW_GAP / 2 - 0.5)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if selected or hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft if selected else t.hover))
            painter.drawRoundedRect(band, 6, 6)
        painter.setPen(QColor(t.text_muted))
        text = option.fontMetrics.elidedText(str(index.data() or ''), Qt.TextElideMode.ElideRight,
                                             max(0, int(band.width()) - 16))
        painter.drawText(band, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class LogicRow(QWidget):
    """One row of the action or percentage column: paints its edit state, and the selection like a
    selected table row; under the mouse, it and its ``partner`` (the same action's row in the other column) take
    the lists' hover band, as one table row (the user, 2026-10-24: "I need hover highlights for these")."""

    def __init__(self, key, parent=None):
        super().__init__(parent)
        self.key = key
        self.state = ''
        self.selected = False
        self.hovered = False
        self.partner = None
        self.setFixedHeight(ROW_HEIGHT)
        self.layout_ = QHBoxLayout(self)
        self.layout_.setContentsMargins(8, 2, 6, 2)
        self.layout_.setSpacing(8)

    def set_look(self, state, selected):
        if (state, selected) != (self.state, self.selected):
            self.state, self.selected = state, selected
            self.update()

    def set_hovered(self, hovered):
        for row in (self, self.partner):
            if row is not None and row.hovered != hovered:
                row.hovered = hovered
                row.update()

    def enterEvent(self, event):
        self.set_hovered(True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.set_hovered(False)
        super().leaveEvent(event)

    def paintEvent(self, event):
        t = theme.tokens()
        colour = t.changed if self.state == 'changed' else t.applied if self.state == 'applied' else (
            t.accent_soft if self.selected else None)
        if colour is None and not self.hovered:
            return
        if self.hovered and not self.selected:  # (the hover band; a tinted row's tint a shade toward the text)
            colour = QColor(t.hover) if colour is None else (
                QColor(colour).lighter(125) if t.name == 'dark' else QColor(colour).darker(108))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colour))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        if self.selected and self.state:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor(t.accent))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 6, 6)
        painter.end()


class LogicTab(QWidget):
    title = 'COM Logic'
    preview = False
    TOTAL_ROLES = ('logic-total', 'logic-total-over')
    BACK_NOTE = True                            # name the open NEXT menu's action beside Back
    VISIBLE_SITUATIONS = 6                      # rows the top frames show (every game: one top-frame height)

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.active = 0
        self.variant = 0
        self.damage = 0
        self.path = []
        self.rows = {}
        self.selected = None
        self.slot_keys = []
        self.situations = ()
        self.groups = {}
        self.fields_by_key = {}
        self._input_column = 0
        self._build()
        game_labels.signals.changed.connect(self._captions_changed)

    def _build(self):
        """KOC II's COMPUTER LOGIC screen: situations | variants across the top (as tall as Red / Green's top
        frame; shown inside NEXT menus too, as in the game); damage, actions (Back in the frame's bottom-left
        corner) and percentages side by side; and across the bottom, where Red / Green have RATE, the 技名 bar
        (the selected action's move and the total). The bar takes the Moves tab's Attack Type red, the
        相手ダメージ label the Available badge's green (_tint)."""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*TAB_MARGINS)
        outer.setSpacing(FRAME_GAP)
        # 1 · the situations | the situation's variants (one height for every situation: load).
        top = QHBoxLayout()
        top.setSpacing(FRAME_GAP)
        self.rail = self._centred_list()
        self.rail.currentRowChanged.connect(self.choose)
        self.variant_list = self._centred_list()
        self.variant_list.currentRowChanged.connect(self.choose_variant)
        # Clicking the current variant inside a NEXT menu goes back to its first menu.
        self.variant_list.clicked.connect(lambda index: self.choose_variant(index.row()))
        for view in (self.rail, self.variant_list):
            frame = Card(padding=FRAME_PADDING, spacing=0)
            frame.add(view)
            top.addWidget(frame, 1)
        outer.addLayout(top)
        # 2 · damage | actions | percentages.
        body = QHBoxLayout()
        body.setSpacing(FRAME_GAP)
        damage_card = Card(padding=FRAME_PADDING, spacing=6)
        self.damage_caption = label('')
        self.damage_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        damage_card.add(self.damage_caption)
        self.damage_choice = Segmented(vertical=True)
        self.damage_choice.changed.connect(self.choose_damage)
        damage_card.add(self.damage_choice)
        damage_card.body.addStretch(1)
        damage_card.setFixedWidth(DAMAGE_WIDTH)
        body.addWidget(damage_card)
        body.addWidget(self._actions_area(), 1)
        outer.addLayout(body, 1)
        # 3 · 技名 across the bottom: the selected action's move (shown only, like the game: moves are set on
        # the Moves tab) and the total, over the percentages column.
        self.bar_frame = QFrame()
        self.bar_frame.setObjectName('LogicMoveBar')
        self.bar_frame.setFixedHeight(BAR_HEIGHT)
        bar = QHBoxLayout(self.bar_frame)
        bar.setContentsMargins(FRAME_PADDING, FRAME_PADDING, FRAME_PADDING, FRAME_PADDING)
        bar.setSpacing(10)
        self.move_caption = label('')
        self.move_caption.setObjectName('LogicMoveCaption')
        bar.addWidget(self.move_caption)
        self.move = ElidedLabel('')
        self.move.setObjectName('LogicMoveName')
        self.move.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.move.setFixedHeight(VALUE_HEIGHT)
        bar.addWidget(self.move, 1)
        self.no_move = label('This action has no move.')
        self.no_move.setObjectName('LogicMoveNone')
        self.no_move.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.no_move.setFixedHeight(VALUE_HEIGHT)
        bar.addWidget(self.no_move, 1)
        self.total = label('', self.TOTAL_ROLES[0])
        self.total.setObjectName('LogicTotal')
        self.total.setFixedWidth(PERCENT_WIDTH - 2 * FRAME_PADDING)
        self.total.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.total.setToolTip('Percentages choose how often the COM picks each action in this situation and '
                              'damage level. A menu may total at most 100%.')
        bar.addWidget(self.total)
        outer.addWidget(self.bar_frame)
        # The situation is shown by the list above: no heading line.
        self.heading = label('', 'h3')
        self.heading.setParent(self)
        self.heading.setVisible(False)
        theme.follow(self, self._tint)
        move_badges.signals.changed.connect(self._tint)
        self._tint()

    def _tint(self, *_):
        """Like the app's badges (a light tint, a stronger edge and the text in the colour itself): the 技名 bar in
        the Moves tab's Attack Type rating red (the game's, KC2FIRE.000 068E), the 相手ダメージ label in the
        Available badge's green. Fonts as Red / Green's RATE bar: captions the section font, the total h2."""
        dark = theme.tokens().name == 'dark'

        def look(colour, ink):
            rgb = f'{colour.red()}, {colour.green()}, {colour.blue()}'
            return f'rgba({rgb}, 0.16)', f'rgba({rgb}, 0.55)', f'rgba({rgb}, 0.12)', ink
        rating = move_badges.colours('attack_rating')[0]
        fill, edge, inner, ink = look(rating, move_badges.ink(rating, dark))
        faint = f'rgba({ink.red()}, {ink.green()}, {ink.blue()}, 0.65)'
        self.bar_frame.setStyleSheet(
            f'QFrame#LogicMoveBar {{ background: {fill}; border: 1px solid {edge}; border-radius: 9px; }}'
            f'QFrame#LogicMoveBar QLabel {{ background: transparent; border: none; color: {ink.name()}; }}'
            f'QFrame#LogicMoveBar QLabel#LogicMoveCaption {{ {CAPTION_FONT} }}'
            f'QFrame#LogicMoveBar QLabel#LogicMoveName, QFrame#LogicMoveBar QLabel#LogicMoveNone {{ '
            f'background: {inner}; border: 1px solid {edge}; border-radius: 6px; padding: 1px 8px; '
            f'font-weight: 600; }}'
            f'QFrame#LogicMoveBar QLabel#LogicMoveNone {{ color: {faint}; }}'
            f'QFrame#LogicMoveBar QLabel#LogicTotal {{ {TOTAL_FONT} }}'
            f'QFrame#LogicMoveBar QLabel#LogicTotal[role="logic-total-over"] {{ color: {theme.tokens().danger}; }}')
        success = QColor(theme.tokens().success)
        fill, edge, _, ink = look(success, success)
        self.damage_caption.setStyleSheet(
            f'QLabel {{ background: {fill}; border: 1px solid {edge}; border-radius: 9px; padding: 5px 6px; '
            f'color: {ink.name()}; {CAPTION_FONT} }}')

    def _centred_list(self):
        """A top frame's list: no border of its own (its card is the frame), rows like the action rows."""
        view = QListWidget()
        view.setProperty('plain', True)
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setItemDelegate(ListRowDelegate(view))
        view.setMouseTracking(True)
        view.setUniformItemSizes(True)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return view

    def _list_item(self, text, tip):
        item = QListWidgetItem(text)
        item.setToolTip(tip)
        return item

    def _actions_area(self):
        """The actions card and the percentages card side by side, both reaching the bottom. Each scrolls its
        rows (self.action_rows / self.percent_rows), kept in step; the actions card keeps Back in its bottom-left
        corner (every game), enabled inside a NEXT menu, with (KOC II) the action the menu belongs to."""
        host = QWidget()
        columns = QHBoxLayout(host)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(FRAME_GAP)
        self.actions_card = Card(padding=FRAME_PADDING, spacing=6)
        self.action_scroll, self.action_rows = self._rows_scroll(self.actions_card)
        corner = QHBoxLayout()
        corner.setSpacing(8)
        self.back_button = button('Back', 'chevron-left', variant='ghost', clicked=self.back,
                                  tooltip='Back to the menu this NEXT menu was opened from')
        self.back_button.setEnabled(False)
        corner.addWidget(self.back_button)
        self.back_note = label('', 'muted')
        corner.addWidget(self.back_note, 1)
        self.actions_card.body.addLayout(corner)
        columns.addWidget(self.actions_card, 1)
        self.percent_card = Card(padding=FRAME_PADDING, spacing=6)
        self.percent_card.setFixedWidth(PERCENT_WIDTH)
        self.percent_scroll, self.percent_rows = self._rows_scroll(self.percent_card)
        self.percent_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The same height as the Back line, so both columns show the same rows.
        spacer = QWidget()
        spacer.setFixedHeight(self.back_button.sizeHint().height())
        self.percent_card.body.addWidget(spacer)
        columns.addWidget(self.percent_card, 0)
        bars = (self.action_scroll.verticalScrollBar(), self.percent_scroll.verticalScrollBar())
        bars[0].valueChanged.connect(bars[1].setValue)
        bars[1].valueChanged.connect(bars[0].setValue)
        return host

    def _rows_scroll(self, card):
        """A scroll area filling ``card`` above its corner line; returns it and its rows' layout."""
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        rows = QVBoxLayout(holder)
        rows.setContentsMargins(0, 0, 0, 0)
        rows.setSpacing(ROW_GAP)
        scroll.setWidget(holder)
        card.body.addWidget(scroll, 1)
        return scroll, rows

    def _captions_changed(self, *_):
        # A tab of the previous game's layout (being replaced) or of a closed project has nothing to reload.
        page = self.page
        if not self.situations or page.work is None or page.model is None or self not in page.tab_pages:
            return
        self.load()

    # ----------------------------------------------------------------- data
    @property
    def modern(self):
        return bool(self.page.modern)

    def load(self):
        from koctool.model.wrestler_logic import menus
        page = self.page
        self.situations, self.groups = menus(page.details, page.work.fields)
        self.fields_by_key = {f.key: f for f in page.work.fields}
        self.rail.blockSignals(True)
        self.rail.clear()
        for situation in self.situations:
            english = situation.label.replace('\n', ' ')
            text, tip = game_labels.logic_situation(situation.root, english, self.modern)
            self.rail.addItem(self._list_item(text, tip or english))
        self.active = min(self.active, max(0, len(self.situations) - 1))
        self.rail.setCurrentRow(self.active)
        self.rail.blockSignals(False)
        self._size_variants()
        caption = game_labels.lookup(('logic_damage',), 'Damage') if self.modern else None
        self.damage_caption.setText(caption or 'OPPONENT DAMAGE')
        self.damage_caption.setToolTip(game_labels.hover(caption, 'Opponent Damage') if caption else '')
        move_caption = game_labels.lookup(('moves_screen',), 'Move Name') if self.modern else None
        self.move_caption.setText(move_caption or 'MOVE')
        self.move_caption.setToolTip(game_labels.hover(move_caption, 'Move Name') if move_caption else '')
        if not self.situations:
            self._fill_variants([])
            clear_layout(self.action_rows)
            clear_layout(self.percent_rows)
            self.action_rows.addWidget(label('No COM logic is stored for this record.', 'faint'))
            self.action_rows.addStretch(1)
            self.rows, self.slot_keys, self.path = {}, [], []
            self.back_button.setEnabled(False)
            self.back_note.setText('')
            self.refresh()
            return
        self._input_column = self._widest_action()
        self._show_situation(keep=True)

    def _size_variants(self):
        """Both top frames show VISIBLE_SITUATIONS rows, as tall as Red / Green's top frame (so every frame
        below sits where theirs do); longer lists scroll."""
        for view in (self.rail, self.variant_list):
            view.setFixedHeight(self.VISIBLE_SITUATIONS * (ROW_HEIGHT + ROW_GAP))

    def _fill_variants(self, captions):
        """The situation's variants in the right-hand frame (empty when it has none)."""
        view = self.variant_list
        view.blockSignals(True)
        view.clear()
        for text, tip in captions:
            view.addItem(self._list_item(text, tip or ''))
        view.setCurrentRow(self.variant if captions else -1)
        view.blockSignals(False)

    def _widest_action(self):
        """The longest action caption with buttons in any menu: every row's buttons start after it."""
        from koctool.model.wrestler_moves import button_parts
        metrics = self.fontMetrics()
        widest = 0
        for group in self.groups.values():
            for action in group.actions:
                if button_parts(self.page.details, action.button):
                    widest = max(widest, metrics.horizontalAdvance(self._action_text(action)))
        return widest

    def _action_text(self, action):
        from koctool.model.wrestler_moves import logic_action_label
        field = self.fields_by_key.get(f'move.{action.move}')
        return logic_action_label(self.page.details, field, action.label) if field is not None else action.label

    @property
    def group(self):
        situation = self.situations[self.active]
        if self.path:
            return self.groups[self.path[-1][0]]
        return self.groups[situation.groups[min(self.variant, len(situation.groups) - 1)]]

    def choose(self, index):
        if index < 0 or index == self.active and self.rail.count():
            return
        self.active, self.variant, self.path = index, 0, []
        self._show_situation()

    def _show_situation(self, keep=False):
        situation = self.situations[self.active]
        english = situation.label.replace('\n', ' ')
        text, tip = game_labels.logic_situation(situation.root, english, self.modern)
        self.heading.setText(text)
        self.heading.setToolTip(tip or '')
        if not keep:
            self.variant = 0
            self.path = []
        self.variant = min(self.variant, max(0, len(situation.groups) - 1))
        captions = [game_labels.logic_variant(situation.root, index, name, self.modern)
                    for index, name in zip(situation.variant_ids or range(len(situation.variants)),
                                           situation.variants)]
        self._fill_variants(captions)
        self._show()

    def choose_variant(self, index):
        if index < 0 or index == self.variant and not self.path:
            return
        self.variant, self.path = index, []
        self._show()

    def choose_damage(self, index):
        if index == self.damage:
            return
        self.damage = index
        self._show()

    def next(self, action):
        if action.next_group not in self.groups:
            return
        self.path.append((action.next_group, self._action_text(action)))
        self._show()

    def back(self):
        if self.path:
            self.path.pop()
            self._show()

    def _show(self):
        from koctool.model.wrestler_moves import button_parts
        page = self.page
        group = self.group
        self.damage = min(self.damage, len(group.conditions) - 1)
        captions = [game_labels.damage(condition, self.modern) for condition in group.conditions]
        self.damage_choice.set_labels([text for text, _ in captions], self.damage)
        for widget, (_, tip) in zip(self.damage_choice.buttons, captions):
            widget.setToolTip(tip or '')
        # Back (the actions frame's corner) works inside a NEXT menu; beside it, the action the menu belongs to.
        inside = bool(self.path)
        self.back_button.setEnabled(inside)
        self.back_note.setText(self.path[-1][1] if inside and self.BACK_NOTE else '')
        self.back_note.setToolTip(' › '.join(with_english(title) for _, title in self.path))
        for card, rows in ((self.actions_card, self.action_rows), (self.percent_card, self.percent_rows)):
            card.setUpdatesEnabled(False)
            clear_layout(rows)
        self.rows = {}
        fields = group.fields[self.damage]
        self.slot_keys = [f.key for f in fields]
        next_text, next_tip = game_labels.screen('NEXT')
        for position, (action, field) in enumerate(zip(group.actions, fields)):
            key = field.key
            # Action column: caption and buttons on one line, NEXT for an action that opens another menu.
            action_row = LogicRow(key)
            self._decorate_action(action_row, position)
            tokens = button_parts(page.details, action.button)
            name = InputCell(self._action_text(action), tokens)
            name.set_text_column(self._input_column)
            action_row.layout_.addWidget(name, 1)
            if action.next_group is not None:
                follow = button(next_text, 'chevron-right', variant='ghost',
                                clicked=lambda _=False, a=action: self.next(a),
                                tooltip=(next_tip + '\n' if next_tip else '') + 'Open the menu that follows this action')
                action_row.layout_.addWidget(follow)
            self.action_rows.addWidget(action_row)
            # Percentage column, on the same line.
            percent_row = LogicRow(key)
            box = NumberBox(0, 100, page.work.details.get(key, 0), suffix=' %')
            box.setFixedWidth(96)
            box.value_committed.connect(lambda v, k=key: self.changed(k, v))
            percent_row.layout_.addWidget(box)
            reset = tool_button('undo', 'Reset to the game default', lambda _=False, k=key: self.reset(k))
            reset.setProperty('reset', 'true')          # (a row's reset arrow: flat, theme)
            reset.setProperty('koc_icon', None)
            reset.setIcon(_reset_icon())
            reset.setProperty('compact', True)
            reset.setFixedSize(26, 26)
            size = reset.sizePolicy()
            size.setRetainSizeWhenHidden(True)
            reset.setSizePolicy(size)
            reset.setVisible(False)
            percent_row.layout_.addWidget(reset)
            self.percent_rows.addWidget(percent_row)
            action_row.partner, percent_row.partner = percent_row, action_row   # (hovered together, as one row)
            for widget in (action_row, percent_row, name, box):
                widget.setProperty('logic_key', key)
                widget.installEventFilter(self)
            self.rows[key] = dict(action_row=action_row, percent_row=percent_row, name=name, box=box,
                                  reset=reset, action=action, tokens=tokens, move_key=f'move.{action.move}')
        for card, rows in ((self.actions_card, self.action_rows), (self.percent_card, self.percent_rows)):
            rows.addStretch(1)
            card.setUpdatesEnabled(True)
        if self.selected not in self.rows:
            self.selected = next(iter(self.rows), None)
        self.refresh()

    def _decorate_action(self, row, position):
        """Hook: Red / Green put each action's colour dot in front of it."""

    # ----------------------------------------------------------- selection
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            key = obj.property('logic_key')
            if key and key != self.selected:
                self.selected = key
                self.refresh()
        return False

    # -------------------------------------------------------------- values
    def changed(self, key, value):
        page = self.page
        values = page.work.details
        other = sum(int(values.get(k, 0)) for k in self.slot_keys if k != key)
        value = max(0, min(int(value), max(0, 100 - other)))
        page.set_values('detail', {key: value})
        self.refresh()

    def reset(self, key):
        page = self.page
        if page.defaults is None:
            return
        page.set_values('detail', {key: page.defaults[1].get(key, 0)}, strict=False)

    def refresh(self):
        from koctool.model.wrestler_moves import inactive_clutch
        page = self.page
        if page.work is None or not self.rows:
            self.total.setText('')
            self.move.setVisible(False)
            self.no_move.setVisible(True)
            return
        values = page.work.details
        base = page.base_details
        defaults = page.defaults[1] if page.defaults else None
        for key, widgets in self.rows.items():
            widgets['box'].set_value(values.get(key, 0))
            state = 'changed' if str(values.get(key)) != str(base.get(key)) else (
                'applied' if defaults is not None and str(base.get(key)) != str(defaults.get(key)) else '')
            for row in (widgets['action_row'], widgets['percent_row']):
                row.set_look(state, key == self.selected)
            widgets['reset'].setVisible(defaults is not None and str(values.get(key)) != str(defaults.get(key)))
            widgets['name'].set_content(self._action_text(widgets['action']), widgets['tokens'])
        # 技名: the selected action's move.
        widgets = self.rows.get(self.selected)
        field = self.fields_by_key.get(widgets['move_key']) if widgets else None
        self.move.setVisible(field is not None)
        self.no_move.setVisible(field is None)
        if field is not None:
            move_key = widgets['move_key']
            value = int(values.get(move_key, 0))
            if inactive_clutch(page.details, move_key, values):
                name = field.group.rsplit(' · ', 1)[-1]
            else:
                name = next((str(text) for option, text in field.options if option == value),
                            f'Stored value {value}')
            self.move.setText(name)
            self.move.setToolTip(describe(name) or '')
        try:
            total = sum(int(values.get(k, 0)) for k in self.slot_keys)
            self.total.setText(f'{total}%')
            set_role(self.total, self.TOTAL_ROLES[total > 100])
        except (TypeError, ValueError):
            self.total.setText('—')


class ColourDot(QWidget):
    """An action's colour dot (Red / Green COM screen)."""

    def __init__(self, colour, parent=None):
        super().__init__(parent)
        self.colour = QColor(colour)
        self.setFixedSize(16, 16)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(self.colour.darker(150))
        painter.setBrush(self.colour)
        painter.drawEllipse(QRectF(2.5, 2.5, 11, 11))
        painter.end()


class RateBar(QWidget):
    """The RATE bar: each action's share of the menu in its colour, side by side (like the game's)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.parts = []             # [(percent, colour)]
        self.setFixedHeight(12)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_parts(self, parts):
        if parts != self.parts:
            self.parts = list(parts)
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        track = QPainterPath()
        track.addRoundedRect(rect, 5, 5)
        painter.fillPath(track, QColor(theme.tokens().surface_alt))
        painter.setClipPath(track)
        x = rect.left()
        for percent, colour in self.parts:
            width = rect.width() * max(0, min(100, percent)) / 100
            if width > 0:
                painter.fillRect(QRectF(x, rect.top(), width, rect.height()), QColor(colour))
                x += width
        painter.setClipping(False)
        painter.setPen(QColor(theme.tokens().border))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(track)
        painter.end()


# The Red / Green COM screen's action colours, top to bottom (red, magenta, violet, cyan, green, yellow, orange,
# grey); the RATE bar uses the same colours.
LEGACY_ACTION_COLOURS = ('#c84a4a', '#c44ac4', '#7a74cc', '#3fbcc0', '#4cba4c', '#c9c043', '#d0843a', '#c4c4c4')


class LegacyLogicTab(LogicTab):
    """Red / Green's COM logic screen: 1 · the situations in a list across the top (inside a NEXT menu, the
    action it came from); 2 · the damage column (小 / 中 / 大 / 瀕死 over 相手のダメージ); 3 · the actions, each
    with its colour dot, their buttons and NEXT, beside their percentages (Back in the actions frame's corner),
    and NAME OF MOVE ▶ the selected action's move; then the RATE bar in the actions' colours and the total.
    Captions come from the edit screen's texture."""

    TOTAL_ROLES = ('h2', 'error')
    BACK_NOTE = False                           # the top frame names the action instead

    def _build(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*TAB_MARGINS)
        outer.setSpacing(FRAME_GAP)
        # 1 · the situations, or (inside a NEXT menu) the action the menu belongs to.
        top = Card(padding=FRAME_PADDING, spacing=6)
        self.top_stack = QStackedWidget()
        self.rail = self._centred_list()
        self.rail.currentRowChanged.connect(self.choose)
        self.top_stack.addWidget(self.rail)
        submenu = QWidget()
        column = QVBoxLayout(submenu)
        column.setContentsMargins(0, 0, 0, 0)
        column.addStretch(1)
        self.breadcrumb = label('', 'h2')
        self.breadcrumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.band = QFrame()
        band_line = QHBoxLayout(self.band)
        band_line.setContentsMargins(8, 6, 8, 6)
        band_line.addWidget(self.breadcrumb, 1)
        column.addWidget(self.band)
        column.addStretch(1)
        self.top_stack.addWidget(submenu)
        self.top_stack.setFixedHeight(self.VISIBLE_SITUATIONS * (ROW_HEIGHT + ROW_GAP))
        top.add(self.top_stack)
        self.variants_area = QWidget()
        area = QVBoxLayout(self.variants_area)
        area.setContentsMargins(0, 0, 0, 0)
        self.variants = Segmented(columns=3)
        self.variants.changed.connect(self.choose_variant)
        area.addWidget(self.variants)
        area.addStretch(1)
        top.add(self.variants_area)
        outer.addWidget(top)
        # 2 · damage | 3 · actions, percentages and NAME OF MOVE; every frame reaches the bottom.
        body = QHBoxLayout()
        body.setSpacing(FRAME_GAP)
        damage_card = Card(padding=FRAME_PADDING, spacing=6)
        self.damage_choice = Segmented(vertical=True)
        self.damage_choice.changed.connect(self.choose_damage)
        damage_card.add(self.damage_choice)
        damage_card.body.addStretch(1)
        self.damage_caption = label('', 'section')
        self.damage_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.damage_caption.setWordWrap(True)
        damage_card.add(self.damage_caption)
        damage_card.setFixedWidth(DAMAGE_WIDTH)
        body.addWidget(damage_card)
        right = QVBoxLayout()
        right.setSpacing(FRAME_GAP)
        right.addWidget(self._actions_area(), 1)
        move_card = Card(padding=FRAME_PADDING, spacing=0)
        move_card.setFixedHeight(BAR_HEIGHT)
        line = QHBoxLayout()
        line.setSpacing(10)
        self.move_caption = label('', 'section')
        line.addWidget(self.move_caption)
        self.move = ElidedLabel('', 'value-cell')
        self.move.setFixedHeight(VALUE_HEIGHT)
        line.addWidget(self.move, 1)
        self.no_move = label('—', 'faint')
        line.addWidget(self.no_move, 1)
        move_card.add(line)
        right.addWidget(move_card)
        body.addLayout(right, 1)
        outer.addLayout(body, 1)
        # RATE · the actions' shares in their colours, and the total.
        bottom = Card(padding=FRAME_PADDING, spacing=0)
        bottom.setFixedHeight(BAR_HEIGHT)                # as tall as KOC II's 技名 bar
        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.rate_caption = label('', 'section')
        bar.addWidget(self.rate_caption)
        self.rate = RateBar()
        bar.addWidget(self.rate, 1)
        self.total = label('', 'h2')
        self.total.setMinimumWidth(64)
        self.total.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        bar.addWidget(self.total)
        bottom.add(bar)
        outer.addWidget(bottom)
        # The heading line is not used: the list above shows the situation.
        self.heading = label('', 'h3')
        self.heading.setParent(self)
        self.heading.setVisible(False)
        theme.follow(self, self._tint_band)
        self._tint_band()

    def _tint_band(self):
        """The NEXT menu's title band looks like the list's selected row."""
        t = theme.tokens()
        self.band.setStyleSheet(f'QFrame {{ background: {t.accent_soft}; border-radius: 6px; }}')

    def _show(self):
        super()._show()
        # Inside a NEXT menu the top frame names the action it belongs to.
        inside = bool(self.path)
        self.top_stack.setCurrentIndex(1 if inside else 0)
        self.breadcrumb.setText(self.path[-1][1] if inside else '')
        self.breadcrumb.setToolTip(' › '.join(with_english(title) for _, title in self.path))

    def _decorate_action(self, row, position):
        row.layout_.addWidget(ColourDot(LEGACY_ACTION_COLOURS[position % len(LEGACY_ACTION_COLOURS)]))

    def _size_variants(self):
        """The variant buttons' area is as tall as the most variant rows of any situation."""
        rows = max(((len(s.variants) + 2) // 3 for s in self.situations), default=0)
        if rows:
            probe = button('相手', checkable=True)
            height = probe.sizeHint().height()
            probe.deleteLater()
            self.variants_area.setFixedHeight(rows * height + (rows - 1) * self.variants.grid.spacing())
        self.variants_area.setVisible(bool(rows))

    def _fill_variants(self, captions):
        self.variants.set_labels([text for text, _ in captions], self.variant)
        for widget, (_, tip) in zip(self.variants.buttons, captions):
            widget.setToolTip(tip or '')
        self.variants.setVisible(bool(captions))

    def load(self):
        super().load()
        first, _ = game_labels.screen('Opponent Damage.1', 'Opponent')
        second, _ = game_labels.screen('Opponent Damage.2', 'Damage')
        self.damage_caption.setText(first + ('\n' if not first.isascii() else ' ') + second)
        self.damage_caption.setToolTip(game_labels.hover(first + second, 'Opponent Damage') or 'Opponent Damage')
        rate, tip = game_labels.screen('RATE', 'Rate')
        self.rate_caption.setText(rate + ' ▶')
        self.rate_caption.setToolTip((tip + '\n' if tip and tip != rate else '') + 'How often the COM picks these '
                                     'actions in this situation and damage level, in total (at most 100%).')
        name, tip = game_labels.screen('NAME OF MOVE', 'Name of Move')
        self.move_caption.setText(name + ' ▶')
        self.move_caption.setToolTip((tip + '\n' if tip and tip != name else '') + 'The selected action\'s move '
                                     '(set on the Move Edit tab).')

    def refresh(self):
        super().refresh()
        values = self.page.work.details if self.page.work is not None else {}
        parts = []
        for position, key in enumerate(self.slot_keys):
            try:
                parts.append((int(values.get(key, 0)), LEGACY_ACTION_COLOURS[position % len(LEGACY_ACTION_COLOURS)]))
            except (TypeError, ValueError):
                pass
        self.rate.set_parts(parts)
