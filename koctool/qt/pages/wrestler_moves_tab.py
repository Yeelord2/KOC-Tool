"""Moves tab, laid out like the game's move editor: the 攻撃属性 (Attack Type) box above the category
list; the finisher name and the moves holding the Finisher / Skill markers above the move rows. Each
row has its Skill and Voice badges (click or scroll to change), the situation and its input on one line
(inputs in one column, as in the game), and the move. KOC II captions come from the game's artwork
(game_labels), with the English on hover."""
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QListView, QListWidget, QMenu,
                             QListWidgetItem, QScrollArea, QSizePolicy, QSplitter, QStyle, QStyledItemDelegate,
                             QStyleOptionViewItem, QToolButton, QToolTip, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.pages import game_labels, move_badges
from koctool.qt.pages.move_badges import BadgeLabel, CycleBadge
from koctool.qt.pages.wrestler_widgets import (FRAME_GAP, FRAME_PADDING, TAB_MARGINS, FieldRow, OptionCombo, StateCell, _reset_icon,
                                               controller_pixmap)
from koctool.qt.preview import ElidedLabel
from koctool.qt.widgets import Card, button, clear_layout, label, set_role, tool_button

ICON_SIZE = 18                     # every controller button is drawn at this size (never scaled)
ICON_STEP = ICON_SIZE + 3
ICON_GAP = 10                      # between a caption and its buttons
TOKENS_ROLE = Qt.ItemDataRole.UserRole + 1
SKILL_NAMES = {1: ('必', ''), 2: ('得', '1'), 3: ('得', '2'), 4: ('得', '3'), 5: ('得', '4')}


def icons_width(tokens):
    return len(tokens) * ICON_STEP - 3 if tokens else 0


def input_words(tokens):
    """'R1 + □' in words; 魂 is explained in English."""
    from koctool.model.wrestler_moves import BUTTON_TEXT
    return ' '.join(move_badges.english(move_badges.SPIRIT) if t == 'spirit' else BUTTON_TEXT.get(t, t)
                    for t in tokens)


def with_english(text):
    """'パワーボム — Powerbomb': Japanese text with its direct English translation (when known)."""
    english = game_labels.translate(text)
    return f'{text} — {english}' if english else text


def input_tooltip(text, tokens):
    """The situation (with its direct English) and its input in words."""
    words = input_words(tokens)
    return f'{with_english(text)}\nInput: {words}' if words else with_english(text)


class MoveRowCell(StateCell):
    """The row's edit state; the selected row (the one the Attack Type box and preview follow) is tinted
    like a selected table row."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.focused = False

    def set_focus(self, focused):
        if focused != self.focused:
            self.focused = focused
            self.update()

    def paintEvent(self, event):
        if self.state or not self.focused:
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.tokens().accent_soft))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.end()


class InputCell(QWidget):
    """The situation, then its controller buttons, on one line. Every cell of a category puts its buttons
    at the same x (``text_column``), like the game's move list."""

    def __init__(self, text='', tokens=(), parent=None):
        super().__init__(parent)
        self.text_ = None
        self.tokens = ()
        self.text_column = 0
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        theme.signals.changed.connect(self._restyle)
        move_badges.signals.changed.connect(self._restyle)
        self.set_content(text, tokens)

    def _restyle(self, *_):
        self.update()

    def set_content(self, text, tokens):
        tokens = tuple(tokens)
        if (text, tokens) == (self.text_, self.tokens):
            return
        self.text_, self.tokens = text, tokens
        self.setToolTip(input_tooltip(text, tokens))
        self.updateGeometry()
        self.update()

    def set_text_column(self, width):
        if width != self.text_column:
            self.text_column = width
            self.updateGeometry()
            self.update()

    def text(self):
        return self.text_

    def text_width(self):
        return self.fontMetrics().horizontalAdvance(self.text_)

    def sizeHint(self):
        text = max(self.text_column, self.text_width())
        return QSize(text + (ICON_GAP if self.tokens else 0) + icons_width(self.tokens) + 4, 28)

    def minimumSizeHint(self):
        return QSize(min(56, self.text_width()) + ICON_GAP + icons_width(self.tokens), 28)

    def paintEvent(self, event):
        p = QPainter(self)
        icons = icons_width(self.tokens)
        gap = ICON_GAP if icons else 0
        metrics = self.fontMetrics()
        room = max(0, self.width() - icons - gap)
        column = min(room, max(self.text_column, self.text_width()))
        text = metrics.elidedText(self.text_, Qt.TextElideMode.ElideRight, column)
        p.setPen(QColor(theme.tokens().text_muted))
        p.drawText(QRect(0, 0, column + 4, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                   text)
        if icons:
            pixmap = controller_pixmap(self.tokens, ICON_SIZE, self.devicePixelRatioF())
            p.drawPixmap(QPoint(column + gap, (self.height() - ICON_SIZE) // 2), pixmap)
        p.end()


class RailDelegate(QStyledItemDelegate):
    """Category caption, then its buttons at their own size. Every row's buttons start at one x towards
    the right (room for the widest button group), like the game's category list ('背面クラッチ技  R1+□')."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text_column = 0           # the widest caption that has buttons
        self.icons_column = 0          # the widest button group

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text = opt.text
        widget = opt.widget
        # The selection (and hover) is a rounded band, like the Wrestlers page's other lists and rows.
        selected = bool(opt.state & QStyle.StateFlag.State_Selected)
        if selected or opt.state & QStyle.StateFlag.State_MouseOver:
            t = theme.tokens()
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft if selected else t.hover))
            painter.drawRoundedRect(QRectF(opt.rect).adjusted(0.5, 1.5, -0.5, -1.5), 6, 6)
            painter.restore()
        tokens = index.data(TOKENS_ROLE) or ()
        rect = opt.rect.adjusted(10, 0, -8, 0)
        # The buttons' x: as far right as the widest group allows, never over the captions.
        start = max(self.text_column + ICON_GAP * 2, rect.width() - max(self.icons_column, icons_width(tokens)))
        column = min(rect.width(), start - ICON_GAP) if tokens else rect.width()
        shown = opt.fontMetrics.elidedText(text, Qt.TextElideMode.ElideRight, max(0, column))
        painter.save()
        painter.setPen(QColor(theme.tokens().text))
        painter.drawText(QRect(rect.left(), rect.top(), max(0, column) + 4, rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, shown)
        if tokens:
            ratio = widget.devicePixelRatioF() if widget is not None else 1.0
            painter.drawPixmap(QPoint(rect.left() + start, rect.top() + (rect.height() - ICON_SIZE) // 2),
                               controller_pixmap(tokens, ICON_SIZE, ratio))
        painter.restore()

    def sizeHint(self, option, index):
        hint = super().sizeHint(option, index)
        return QSize(hint.width() + icons_width(index.data(TOKENS_ROLE) or ()) + 8, max(hint.height(), 30))


class AttackTypeBox(QWidget):
    """The game's 攻撃属性 (Attack Type) box: a header bar, then メイン / サブ (caption tab · attack type ·
    the wrestler's rating) and 呼吸との相性 (caption · grade). Bars and colours follow KC2FIRE.000 068E,
    captions 0693; every text is the same size, centred in its segment."""
    ROW, GAP, RADIUS = 26, 6, 9
    # key: (Moves-screen caption slot, English caption, tooltip)
    CAPTIONS = {
        'header': ('Attack Type', 'Attack Type', 'Attack Type: follows the selected move. Clutch setups, taunts and '
                                                 'empty moves have none.'),
        'main': ('Main', 'Main', 'Main: the move\'s main attack type'),
        'sub': ('Sub', 'Sub', 'Sub: the move\'s secondary attack type'),
        'grade': ('Breathing', 'Compatibility', 'Breathing compatibility: how well the move\'s main type suits the '
                                                'wrestler\'s fighting style (A best, E worst)'),
    }

    def caption(self, key):
        """(text, hover): KOC II's own caption (read from the game) with its direct English, else English."""
        slot, english, tip = self.CAPTIONS[key]
        text = game_labels.moves_screen(slot, english, not self.legacy)
        return text, game_labels.hover(text, english, tip.split(': ', 1)[1] if text != english else tip)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.values = {}          # key -> (text, tooltip)
        self.legacy = False
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(self.box_height())
        self.setMinimumWidth(190)
        theme.signals.changed.connect(self._restyle)
        move_badges.signals.changed.connect(self._restyle)
        game_labels.signals.changed.connect(self._restyle)
        self.show_info(None)

    def _restyle(self, *_):
        self.update()

    @classmethod
    def box_height(cls):
        """The four bars and the gaps between them (the Moves tab's top row is this tall plus padding)."""
        return 4 * cls.ROW + 3 * cls.GAP

    def sizeHint(self):
        return QSize(230, self.box_height())

    def set_legacy(self, legacy):
        self.legacy = legacy

    def show_info(self, result):
        """result: attack_info's (main, rating, sub, rating, grade, main type, sub type) or None."""
        from koctool.model.editor_labels import LEGACY_PARAMETERS, OFFENCE
        english = LEGACY_PARAMETERS[0] if self.legacy else OFFENCE
        none = 'No attack type for this move'
        values = {key: ('—', none) for key in ('main', 'main_rating', 'sub', 'sub_rating', 'grade')}
        if result:
            main, main_rating, sub, sub_rating, grade, *types = result
            for key, name, rating, kind in (('main', main, main_rating, types[0] if types else None),
                                            ('sub', sub, sub_rating, types[1] if len(types) > 1 else None)):
                valid = isinstance(kind, int) and 0 <= kind < len(english)
                shown = (game_labels.attack_type(kind, not self.legacy) if valid else None) or str(name)
                # Hover: the direct English of the game's word (打撃技 → Striking Moves).
                direct = game_labels.translate(shown, english[kind] if valid else None) or str(name)
                values[key] = (shown, direct)
                values[f'{key}_rating'] = (str(rating), f'The wrestler\'s Offense rating for {shown} ({direct}), '
                                                        f'on the Parameters tab')
            values['grade'] = (str(grade), self.caption('grade')[1])
        if values != self.values:
            self.values = values
            self.update()

    # ------------------------------------------------------------ geometry
    def _segments(self):
        """[(rect, colour key, text, tooltip, row rect)] for every painted segment."""
        width = self.width()
        label_width = max(56, round(width * 0.29))
        rating_width = max(30, round(width * 0.16))
        segments = []
        for row in range(4):
            y = row * (self.ROW + self.GAP)
            whole = QRectF(0, y, width, self.ROW)
            if row == 0:
                segments.append((whole, 'attack_header', *self.caption('header'), whole))
                continue
            rating = QRectF(width - rating_width, y, rating_width, self.ROW)
            if row == 3:
                caption = QRectF(0, y, width - rating_width, self.ROW)
                segments.append((caption, 'attack_value', *self.caption('grade'), whole))
                segments.append((rating, 'attack_rating', *self.values['grade'], whole))
                continue
            key = ('main', 'sub')[row - 1]
            caption = QRectF(0, y, label_width, self.ROW)
            value = QRectF(label_width, y, width - label_width - rating_width, self.ROW)
            segments.append((caption, 'attack_label', *self.caption(key), whole))
            segments.append((value, 'attack_value', *self.values[key], whole))
            segments.append((rating, 'attack_rating', *self.values[f'{key}_rating'], whole))
        return segments

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = move_badges.badge_font(13)
        p.setFont(font)
        metrics = QFontMetrics(font)
        dark = theme.tokens().name == 'dark'
        # The app's badge look (like Available / Unlockable): a light tint of each segment's colour, a
        # stronger edge, and the text in the colour itself. The colours are the game's (068E).
        for rect, key, text, _, whole in self._segments():
            colour = move_badges.colours(key)[0]
            pill = QPainterPath()
            pill.addRoundedRect(whole.adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)
            fill, edge = QColor(colour), QColor(colour)
            fill.setAlphaF(0.16)
            edge.setAlphaF(0.55)
            p.save()
            # This segment's part of the bar: its tint, the bar's edge in its colour, a divider on its left.
            p.setClipPath(pill)
            p.setClipRect(rect, Qt.ClipOperation.IntersectClip)
            p.fillRect(rect, fill)
            p.setPen(QPen(edge, 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(pill)
            if rect.left() > whole.left():
                p.drawLine(QPointF(rect.left() + 0.5, rect.top()), QPointF(rect.left() + 0.5, rect.bottom()))
            p.restore()
            shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()) - 8)
            p.setPen(move_badges.ink(colour, dark))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, shown)
        p.end()

    def event(self, event):
        if event.type() == QEvent.Type.ToolTip:
            position = QPointF(event.pos())
            tip = next((tip for rect, _, _, tip, _ in self._segments() if rect.contains(position)), '')
            if tip:
                QToolTip.showText(event.globalPos(), tip, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(event)


class LegacyAttackBox(QWidget):
    """Red / Green's Edit Moves block: ▼MAIN PARAMETER (type : rating), ▼SUB PARAMETER, ▼COMPATIBILITY
    (呼吸との相性 : grade), the captions from the edit screen's texture with their English on hover."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.legacy = True
        # (between its lines too: the user, 2026-10-24, "Need hovers all working here")
        self.setToolTip('The selected move\'s attack type: its main and sub parameters (the wrestler\'s rating for '
                        'each) and its breathing compatibility')
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)          # the frame's padding is the only inset
        column.setSpacing(2)
        self.headings, self.lines = {}, {}
        for key in ('main', 'sub', 'grade'):
            heading = label('', 'section')
            line = label('—', 'h3')
            line.setContentsMargins(16, 0, 0, 6)
            column.addWidget(heading)
            column.addWidget(line)
            self.headings[key], self.lines[key] = heading, line
        game_labels.signals.changed.connect(self._captions)
        self._captions()
        self.show_info(None)

    def _captions(self, *_):
        parameter = game_labels.screen('PARAMETER')[0]
        for key, words, english in (('main', ('MAIN', parameter), 'Main Parameter'),
                                    ('sub', ('SUB', parameter), 'Sub Parameter'),
                                    ('grade', ('COMPATIBILITY',), 'Compatibility')):
            text = ' '.join([game_labels.screen(words[0])[0], *words[1:]])
            self.headings[key].setText('▼' + text)
            self.headings[key].setToolTip(game_labels.hover(text, english) or english)

    def set_legacy(self, legacy):
        self.legacy = legacy

    def show_info(self, result):
        """result: attack_info's (main, rating, sub, rating, grade, main type, sub type) or None."""
        from koctool.model.editor_labels import LEGACY_PARAMETERS
        breathing, breathing_tip = game_labels.screen('Breathing Compatibility', 'Breathing Compatibility')
        if not result:
            for key, line in self.lines.items():
                line.setText('—' if key != 'grade' else f'{breathing} :  —')
                line.setToolTip('No attack type for this move')
            return
        main, main_rating, sub, sub_rating, grade, *types = result
        for key, name, rating, kind in (('main', main, main_rating, types[0] if types else None),
                                        ('sub', sub, sub_rating, types[1] if len(types) > 1 else None)):
            names = LEGACY_PARAMETERS[0]
            english = names[kind] if isinstance(kind, int) and 0 <= kind < len(names) else None
            self.lines[key].setText(f'{name}  :  {rating}')
            self.lines[key].setToolTip(f'{game_labels.translate(str(name), english) or name} · the wrestler\'s '
                                       f'Offense rating {rating} (Parameter Edit)')
        self.lines['grade'].setText(f'{breathing}  :  {grade}')
        self.lines['grade'].setToolTip((breathing_tip or 'Breathing Compatibility') + ': how well the move\'s main '
                                       'type suits the wrestler\'s fighting style (A best, E worst)')


class SkillEntry(QWidget):
    """One marker in the Finisher / Skills summary: its badge and the move holding it (click to go there)."""

    def __init__(self, skill, on_click, parent=None):
        super().__init__(parent)
        self.skill = skill
        self.index = None
        self.on_click = on_click
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.badge = BadgeLabel('skill', skill, size=(40, 22))
        row.addWidget(self.badge)
        self.text = ElidedLabel('—', 'faint')
        row.addWidget(self.text, 1)

    def set_move(self, index, text, tooltip):
        self.index = index
        self.text.setText(text)
        self.text.setProperty('role', None if index is not None else 'faint')
        theme.repolish(self.text)
        glyph, suffix = SKILL_NAMES[self.skill]
        tip = move_badges.english(glyph, suffix) + '\n' + (tooltip or 'Not assigned')
        self.setToolTip(tip + ('\nClick to show this move.' if index is not None else ''))
        self.text.setToolTip(self.toolTip())
        self.setCursor(Qt.CursorShape.PointingHandCursor if index is not None else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.index is not None:
            self.on_click(self.index)
        super().mousePressEvent(event)


class MoveCombo(OptionCombo):
    """Keep the move field compact and size the open list to its labels."""
    def __init__(self, parent=None):
        super().__init__(parent=parent, minimum_width=150)
        view = QListView(self)
        view.setTextElideMode(Qt.TextElideMode.ElideNone)
        view.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setView(view)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

    def showPopup(self):
        view = self.view()
        view.ensurePolished()
        screen = self.screen().availableGeometry().adjusted(4, 0, -4, 0)
        # The row hint includes item padding. Leave room for the view frame and scroll bar.
        padding = 2 * view.frameWidth() + view.verticalScrollBar().sizeHint().width() + 8
        width = max(self.width(), view.sizeHintForColumn(self.modelColumn()) + padding)
        view.setMinimumWidth(min(width, screen.width()))
        super().showPopup()

        popup = view.window()
        if view.isVisible() and popup.windowType() == Qt.WindowType.Popup:
            # A wider list can extend left of its combo if it is near the monitor's right edge.
            left = min(popup.x(), screen.right() - popup.width() + 1)
            popup.move(max(screen.left(), left), popup.y())


class MovesTab(QWidget):
    title = 'Moves'
    preview = 'move'

    def __init__(self, page):
        super().__init__()
        self.page = page
        self._finisher_context = None
        self.active = None
        self.focus_key = None
        self.move_group = None
        self.rows = {}               # move key -> dict(widgets)
        self.signature = None
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.setInterval(160)
        self.preview_timer.timeout.connect(self._preview)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*TAB_MARGINS)
        outer.setSpacing(0)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(FRAME_GAP)
        split.setChildrenCollapsible(False)
        # Left: the Attack Type box, then the move categories.
        left = QWidget()
        left_column = QVBoxLayout(left)
        left_column.setContentsMargins(0, 0, 0, 0)
        left_column.setSpacing(FRAME_GAP)
        # The top row's two frames (the attack type and the finisher) are one height in every game: KOC II's
        # 攻撃属性 frame (its four bars and the frame's padding).
        top_height = AttackTypeBox.box_height() + 2 * FRAME_PADDING + 36
        attack_card = Card(padding=FRAME_PADDING, spacing=0)
        attack_card.setFixedHeight(top_height)
        # KOC II: the 攻撃属性 bars; Red / Green: their MAIN / SUB PARAMETER and COMPATIBILITY block.
        self.legacy = page.model is not None and not page.model.modern
        self.attack = LegacyAttackBox() if self.legacy else AttackTypeBox()
        attack_card.add(self.attack)
        left_column.addWidget(attack_card)
        self.rail = QListWidget()
        self.rail_delegate = RailDelegate(self.rail)
        self.rail.setItemDelegate(self.rail_delegate)
        # In a frame like the rest of the tab (the list draws no border of its own).
        self.rail.setProperty('plain', True)
        self.rail.setFrameShape(QFrame.Shape.NoFrame)
        self.rail.setMouseTracking(True)
        self.rail.setUniformItemSizes(True)
        self.rail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.rail.currentRowChanged.connect(self._category_selected)
        rail_card = Card(padding=FRAME_PADDING, spacing=0)
        rail_card.body.addWidget(self.rail, 1)
        left_column.addWidget(rail_card, 1)
        left.setMinimumWidth(230)
        split.addWidget(left)
        # Right: the finisher name and the Finisher / Skill holders, then the move rows.
        right = QWidget()
        right_column = QVBoxLayout(right)
        right_column.setContentsMargins(0, 0, 0, 0)
        right_column.setSpacing(FRAME_GAP)
        top = Card(padding=FRAME_PADDING, spacing=6)
        top.setFixedHeight(top_height)
        from koctool.qt.pages.catalogue_text import WidthState, WidthLineEdit, WidthToggle, width_shortcut
        self.finisher_width = WidthState(self, install=lambda then: page.window.toast(
            'Install Half-Width Text Support in Game Text first, then reopen the Wrestlers page.', 'warning'))
        self.finisher_width.ascii_installed = bool(getattr(getattr(page, 'records', None), 'halfwidth_names', False))
        self.finisher_width.width = 'half' if self.finisher_width.ascii_installed else 'full'
        self.finisher = WidthLineEdit(self.finisher_width)
        self.finisher.setMaxLength(48 if page.modern else 51)
        self.finisher.editingFinished.connect(
            lambda: page.set_values('profile', {'finisher': self.finisher.text()}, strict=False))
        self.finisher_row = FieldRow('Finisher Name', self.finisher,
                                     tooltip='The finisher name announced by the commentary.', label_width=102)
        self.copy_finisher_button = tool_button('copy', 'Copy the entire finisher name', self._copy_finisher)
        self.paste_finisher_button = tool_button('paste', 'Paste clipboard text as the finisher name', self._paste_finisher)
        for control, title in ((self.copy_finisher_button, 'Copy finisher name'),
                               (self.paste_finisher_button, 'Paste finisher name')):
            control.setProperty('compact', True)
            control.setFixedSize(26, 24)
            control.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            control.setAccessibleName(title)
            self.finisher_row.add_extra(control)
        self.finisher_row.reset_requested.connect(lambda: page.reset_field('profile', 'finisher'))
        top.add(self.finisher_row)
        width_row = QHBoxLayout()
        width_row.setContentsMargins(8, 0, 4, 0)
        width_row.setSpacing(6)
        self.finisher_width_toggle = WidthToggle(self.finisher_width)
        width_row.addWidget(self.finisher_width_toggle)
        self.convert_finisher_button = button('Convert', 'repeat', clicked=self._convert_finisher)
        self.convert_finisher_button.setToolTip('Convert the existing finisher name to the selected Full / Half width')
        width_row.addWidget(self.convert_finisher_button)
        self.bulk_finisher_button = tool_button('chevron-down', 'Convert existing finisher names')
        self.bulk_finisher_button.setProperty('compact', True)
        self.bulk_finisher_button.setFixedSize(26, 24)
        self.bulk_finisher_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.bulk_finisher_button)
        menu.addAction('This wrestler — all attires', lambda: self._convert_finisher_batch(False))
        menu.addAction('All edited finisher names', lambda: self._convert_finisher_batch(True))
        self.bulk_finisher_button.setMenu(menu)
        width_row.addWidget(self.bulk_finisher_button)
        width_row.addStretch(1)
        self.finisher_bytes = label('', 'faint')
        width_row.addWidget(self.finisher_bytes)
        top.body.addLayout(width_row)
        self.finisher.textChanged.connect(self._update_finisher_bytes)
        self.finisher_width.changed.connect(self._update_finisher_bytes)
        width_shortcut(self.finisher, self.finisher_width)
        self._update_finisher_bytes()
        summary = QGridLayout()
        summary.setContentsMargins(8, 2, 8, 2)
        summary.setHorizontalSpacing(18)
        summary.setVerticalSpacing(4)
        self.skill_entries = {}
        # 必 on the first line; 得1 / 得2 under it, with 得3 / 得4 beside them on the same lines.
        places = {1: (0, 0), 2: (1, 0), 3: (2, 0), 4: (1, 1), 5: (2, 1)}
        for skill in range(1, 6):
            entry = SkillEntry(skill, self.reveal)
            summary.addWidget(entry, *places[skill])
            self.skill_entries[skill] = entry
        summary.setColumnStretch(0, 1)
        summary.setColumnStretch(1, 1)
        top.add(summary)
        right_column.addWidget(top)
        # Red / Green name the chosen category over the move list (as the game's Edit Moves screen does).
        self.category_card = Card(padding=FRAME_PADDING, spacing=0)
        self.category_label = label('', 'h3')
        self.category_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.category_card.add(self.category_label)
        self.category_card.setVisible(self.legacy)
        right_column.addWidget(self.category_card)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table_host = QWidget()
        self.grid = QGridLayout(self.table_host)
        self.grid.setContentsMargins(0, 0, 0, 0)       # the frame's padding is the only inset
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(2)
        self.scroll.setWidget(self.table_host)
        # The move rows sit in a frame like the rest of the screen.
        table_card = Card(padding=FRAME_PADDING, spacing=0)
        table_card.body.addWidget(self.scroll, 1)
        right_column.addWidget(table_card, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setSizes([250, 700])
        outer.addWidget(split, 1)
        theme.signals.changed.connect(self._retint)
        move_badges.signals.changed.connect(self._retint)

    def export_moveset(self):
        import re
        from pathlib import Path
        from PyQt6.QtCore import QIODevice, QSaveFile
        from PyQt6.QtWidgets import QFileDialog
        from koctool.model import moveset_file

        page = self.page
        if page.busy or page.work is None:
            return
        page.commit_editors()
        if page.work.detail_error:
            page.window.error('Export moveset', page.work.detail_error)
            return
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', page.display_name()).strip(' .')
        suggested = Path(page.model.iso).parent / f'{name} - attire {page.row.appearance.costume}.kocmoves'
        picker = QFileDialog(self, 'Export moveset', str(suggested.parent), moveset_file.FILTER)
        picker.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        picker.setDefaultSuffix('kocmoves')
        picker.selectFile(suggested.name)
        if not picker.exec():
            return
        path = picker.selectedFiles()[0]
        if Path(path).suffix.lower() != '.kocmoves':
            page.window.error('Export moveset', 'Choose a filename ending in .kocmoves.')
            return
        try:
            payload = moveset_file.export_bytes(page.model, page.work.details, page.work.fields)
            output = QSaveFile(path)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly) or output.write(payload) != len(payload) or not output.commit():
                raise OSError(output.errorString())
        except (OSError, ValueError, KeyError, IndexError) as exc:
            page.window.error('Export moveset', str(exc))
            return
        page.window.toast(f'Exported {Path(path).name}.', 'success')

    def import_moveset(self):
        from pathlib import Path
        from PyQt6.QtWidgets import QFileDialog
        from koctool.model import moveset_file

        page = self.page
        if page.busy or page.work is None:
            return
        target = tuple(page.current)
        path, _ = QFileDialog.getOpenFileName(self, 'Import moveset', str(Path(page.model.iso).parent),
                                               moveset_file.FILTER)
        if not path:
            return
        try:
            document = moveset_file.read_file(path, page.model.profile)
        except (OSError, ValueError, RecursionError) as exc:
            page.window.error('Import moveset', str(exc))
            return

        def apply():
            page.run_structural('Importing moveset',
                                lambda model, context: moveset_file.import_file(model, target, document, context),
                                f'Imported moves, voices and tags into attire {target[2]}. Save the project to keep them.')
        page.ensure_clean(apply, 'importing a moveset')

    def _copy_finisher(self):
        QApplication.clipboard().setText(self.finisher.text())

    def _paste_finisher(self):
        clipboard = QApplication.clipboard()
        data = clipboard.mimeData()
        if data is None or not data.hasText():
            self.page.window.toast('The clipboard has no text to paste.', 'info')
            return
        from koctool.model import text_width
        value = text_width.convert(clipboard.text(), self.finisher_width.width)
        self._set_finisher(value)

    def _set_finisher(self, value):
        try:
            from koctool.model.wrestler_records import encoded_name
            encoded_name(value, 49 if self.page.modern else 52,
                         fullwidth=not self.finisher_width.ascii_installed)
            if len(value) > self.finisher.maxLength():
                raise ValueError('The finisher name is too long for this field.')
        except ValueError as exc:
            self.page.window.toast(str(exc), 'warning')
            return
        self.finisher.setText(value)
        self.page.set_values('profile', {'finisher': value}, strict=False)

    def _convert_finisher(self):
        from koctool.model import text_width
        self._set_finisher(text_width.convert(self.finisher.text(), self.finisher_width.width))

    def _update_finisher_bytes(self, *_):
        from koctool.model import text_width
        size, bad = text_width.byte_length(self.finisher.text())
        limit = 48 if self.page.modern else 51
        self.finisher_bytes.setText(f'{size} / {limit} bytes')
        set_role(self.finisher_bytes, 'error' if bad or size > limit else 'faint')
        self.finisher_bytes.setToolTip('English uses one byte in Half width and two in Full width. Japanese is kept.')

    def _sync_finisher_width(self):
        page = self.page
        installed = page.records.halfwidth_names
        context = page.model.iso, getattr(getattr(page, 'session', None), 'current_project_path', None)
        if self._finisher_context != context:
            self._finisher_context = context
            self.finisher_width.width = 'half' if installed else 'full'
        self.finisher_width.set_installed(installed)
        if not installed:
            self.finisher_width_toggle.setToolTip('Full-width lettering is available. Install Half-Width Text '
                                                  'Support in Game Text to enable half-width finisher names.')

    def _convert_finisher_batch(self, edited_only):
        from koctool.qt.pages.finisher_width import convert_existing
        page = self.page
        if page.model is None or page.busy: return
        if not page.commit_editors(): return
        identities = None if edited_only else [page.model.identity(row) for row in page.model.attires(page.current[:2])]
        try:
            converted = convert_existing(page.model, page.drafts, self.finisher_width.width,
                                          identities=identities, edited_only=edited_only)
        except ValueError as exc:
            page.window.toast(str(exc), 'warning')
            return
        page.drafts = converted.drafts
        page._recompute()
        self.finisher.setText(str(page.value('profile', 'finisher') or ''))
        page._after_change()
        note = f' {len(converted.skipped)} names did not fit and were kept unchanged.' if converted.skipped else ''
        page.window.toast(f'Converted {converted.changed} finisher names to {self.finisher_width.width} width.{note} '
                           'Review and Apply changes.', 'warning' if converted.skipped else 'success')

    def _retint(self, *_):
        """Controller icons follow the theme and the game's artwork colours."""
        self.rail.viewport().update()

    # ---------------------------------------------------------------- data
    def fields(self):
        return [f for f in self.page.work.fields if f.section == 'MOVES' and not f.key.startswith('finisher.')]

    def load(self):
        from koctool.model.wrestler_moves import categories
        page = self.page
        details = page.details
        move_badges.load(page.model, page.modern)
        self.attack.set_legacy(not page.modern)
        fields = self.fields()
        groups = categories(details, fields, page.work.details)
        self.categories = groups
        self.rail.blockSignals(True)
        self.rail.clear()
        for cat, text in groups.items():
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, cat)
            self._label_category(item, cat, text)
            self.rail.addItem(item)
        self._align_rail()
        if self.active not in groups:
            self.active = next(iter(groups), None)
        index = list(groups).index(self.active) if self.active in groups else -1
        self.rail.setCurrentRow(index)
        self.rail.blockSignals(False)
        self.focus_key = None
        self._build_rows()
        self.refresh()

    def _label_category(self, item, cat, text):
        """KOC II shows the game's category caption (read from 0692); Red / Green show their own (game text)
        captions. Hover: the caption's direct English, the selected clutch (II) and the input."""
        from koctool.model.wrestler_moves import category_buttons
        page = self.page
        english = self._category_text(cat, text)
        tokens = tuple(category_buttons(page.details, cat))
        shown = game_labels.category(cat, page.modern) or text
        lines = [game_labels.translate(shown, english if shown != english else None) or shown]
        clutch = self._clutch_name(cat)
        if clutch:
            lines.append(f'Clutch: {with_english(clutch)}')
        words = input_words(tokens)
        if words:
            lines.append(f'Input: {words}')
        if item.text() != shown:
            item.setText(shown)
        item.setData(TOKENS_ROLE, tokens)
        item.setToolTip('\n'.join(lines))

    def _clutch_name(self, cat):
        """The clutch selected for a II clutch family (5..16), e.g. パワーボム; else None."""
        page = self.page
        if not (page.modern and isinstance(cat, int) and 5 <= cat <= 16):
            return None
        from koctool.model.wrestler_moves import category_id
        field = next((f for f in self.fields() if f.key.startswith('move.') and category_id(page.details, f) == cat),
                     None)
        return field.group.rsplit(' · ', 1)[-1] if field is not None and ' · ' in field.group else None

    def _align_rail(self):
        metrics = self.rail.fontMetrics()
        items = [self.rail.item(i) for i in range(self.rail.count())]
        with_buttons = [item for item in items if item.data(TOKENS_ROLE)]
        self.rail_delegate.text_column = max((metrics.horizontalAdvance(item.text()) for item in with_buttons),
                                             default=0)
        self.rail_delegate.icons_column = max((icons_width(item.data(TOKENS_ROLE)) for item in with_buttons),
                                              default=0)
        self.rail.viewport().update()

    def _category_text(self, cat, text):
        """II clutch families also show the selected clutch (e.g. Front Clutch · 足掴み)."""
        page = self.page
        if page.modern and isinstance(cat, int) and 5 <= cat <= 16:
            from koctool.model.wrestler_moves import category_id
            field = next((f for f in self.fields() if f.key.startswith('move.') and category_id(page.details, f) == cat), None)
            if field is not None and ' · ' in field.group:
                return f'{text} {(cat - 5) % 6 + 1} · {field.group.rsplit(" · ", 1)[-1]}'
        return text

    def _category_selected(self, row):
        item = self.rail.item(row)
        if item is None:
            return
        cat = item.data(Qt.ItemDataRole.UserRole)
        if cat == self.active:
            return
        self.active = cat
        self.focus_key = None
        self._build_rows()
        self.refresh()
        self.preview_focused()

    def _active_fields(self):
        from koctool.model.wrestler_moves import category_id
        details = self.page.details
        return [f for f in self.fields() if category_id(details, f) == self.active]

    # Grid columns: an empty edge column on each side, so a row's highlight reaches past the badges and
    # the reset button by the same margin as the gap between columns.
    EDGE_LEFT, SKILL, VOICE, INPUT, MOVE, RESET, EDGE_RIGHT = range(7)

    def _build_rows(self):
        from koctool.model.wrestler_moves import input_parts
        page = self.page
        details = page.details
        self.table_host.setUpdatesEnabled(False)
        clear_layout(self.grid)
        for row in range(self.grid.rowCount()):
            self.grid.setRowStretch(row, 0)
        self.rows = {}
        fields = self._active_fields()
        by_key = {f.key: f for f in fields}
        # Every game heads the input and move columns SETTING and NAME OF MOVE (Red / Green: their screen's own
        # captions, read from its texture). Each heading says what its column holds on hover (the user, 2026-10-24:
        # "Need hovers all working here").
        about = {self.SKILL: 'Skill: the move\'s finisher or special-skill marker (必, 得1-得4). Click a badge for '
                             'the next, right-click for the previous, or scroll.',
                 self.VOICE: 'Voice: the wrestler\'s shout with the move (声1 / 声2). Click a badge for the next, '
                             'right-click for the previous, or scroll.',
                 self.INPUT: 'Setting: the situation the move is done from and its buttons',
                 self.MOVE: 'Name of Move: the move in this slot (its English on its hover)'}
        headings = ((self.SKILL, 'SKILL', None), (self.VOICE, 'VOICE', None),
                    (self.INPUT, *(game_labels.screen('SETTING', 'Setting') if self.legacy else ('SETTING', None))),
                    (self.MOVE, *(game_labels.screen('NAME OF MOVE', 'Name of Move') if self.legacy
                                  else ('NAME OF MOVE', None))))
        for column, text, tip in headings:
            header = label(text.upper(), 'section')
            header.setToolTip(f'{tip}\n{about[column]}' if tip and tip not in about[column] else about[column])
            if column in (self.SKILL, self.VOICE):
                header.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.grid.addWidget(header, 0, column)
        if self.legacy:
            item = self.rail.currentItem()
            self.category_label.setText(item.text() if item is not None else '')
            self.category_label.setToolTip(item.toolTip() if item is not None else '')
        row_number = 1
        for field in fields:
            if field.key.startswith(('move_modifier.', 'move_skill.')):
                continue
            widgets = dict(field=field)
            cell = MoveRowCell()
            self.grid.addWidget(cell, row_number, self.EDGE_LEFT, 1, self.EDGE_RIGHT + 1)
            widgets['cell'] = cell
            modifier = by_key.get(field.key.replace('move.', 'move_modifier.')) if field.key.startswith('move.') else None
            if modifier is not None:
                skill = CycleBadge('skill')
                skill.step_requested.connect(lambda step, k=field.key: self.step_skill(k, step))
                voice = CycleBadge('voice')
                voice.step_requested.connect(lambda step, k=field.key: self.step_voice(k, step))
                for column, badge in ((self.SKILL, skill), (self.VOICE, voice)):
                    badge.setProperty('move_key', field.key)
                    badge.installEventFilter(self)
                    self.grid.addWidget(badge, row_number, column, Qt.AlignmentFlag.AlignCenter)
                widgets.update(skill=skill, voice=voice, modifier=modifier)
            text, buttons = input_parts(details, field)
            situation = InputCell(text, buttons)
            situation.setProperty('move_key', field.key)
            situation.installEventFilter(self)
            self.grid.addWidget(situation, row_number, self.INPUT)
            move = MoveCombo()
            move.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            move.setMaximumWidth(320)
            move.value_changed.connect(lambda v, k=field.key: self.choose_move(k, v))
            move.installEventFilter(self)
            move.setProperty('move_key', field.key)
            self.grid.addWidget(move, row_number, self.MOVE)
            reset = tool_button('undo', 'Reset this move to the game default',
                                lambda _=False, k=field.key: self.reset_row(k))
            reset.setProperty('reset', 'true')          # (a row's reset arrow: flat, theme)
            reset.setProperty('koc_icon', None)
            reset.setIcon(_reset_icon())
            reset.setProperty('compact', True)
            reset.setFixedSize(26, 26)
            size = reset.sizePolicy()
            size.setRetainSizeWhenHidden(True)
            reset.setSizePolicy(size)
            reset.setVisible(False)
            self.grid.addWidget(reset, row_number, self.RESET)
            widgets.update(situation=situation, move=move, reset=reset)
            self.rows[field.key] = widgets
            row_number += 1
        for column in range(self.EDGE_RIGHT + 1):
            self.grid.setColumnStretch(column, 0)
            self.grid.setColumnMinimumWidth(column, 0)
        self.grid.setColumnStretch(self.INPUT, 1)
        self.grid.setColumnStretch(self.MOVE, 1)
        self.grid.setColumnMinimumWidth(self.EDGE_LEFT, 1)
        self.grid.setColumnMinimumWidth(self.EDGE_RIGHT, 1)
        self.grid.setColumnMinimumWidth(self.SKILL, CycleBadge.WIDTH)
        self.grid.setColumnMinimumWidth(self.VOICE, CycleBadge.WIDTH)
        self.grid.setRowStretch(row_number, 1)
        if not self.rows:
            self.grid.addWidget(label('No move slots are stored for this category.', 'faint'), 1, self.SKILL, 1, 4)
        self._align_inputs()
        self.signature = self._signature()
        if self.focus_key not in self.rows:
            self.focus_key = next(iter(self.rows), None)
        self.table_host.setUpdatesEnabled(True)

    def _align_inputs(self):
        """Every input starts at the same x in every category: just after the longest situation text of
        all the wrestler's move slots (so switching categories never moves the buttons)."""
        from koctool.model.wrestler_moves import input_parts
        cells = [widgets['situation'] for widgets in self.rows.values()]
        if not cells:
            return
        metrics = cells[0].fontMetrics()
        details = self.page.details
        column = 0
        for field in self.fields():
            if field.key.startswith('move.'):
                text, tokens = input_parts(details, field)
                if tokens:
                    column = max(column, metrics.horizontalAdvance(text))
        for cell in cells:
            cell.set_text_column(column)

    def _signature(self):
        return tuple((f.key, f.options, f.group) for f in self._active_fields())

    # ------------------------------------------------------------- refresh
    def refresh(self):
        from koctool.model.wrestler_moves import (available_move_skills, can_assign_move_skill, categories,
                                                  inactive_clutch, input_parts, move_skill)
        page = self.page
        if page.work is None:
            return
        details = page.details
        values = page.work.details
        self._sync_finisher_width()
        self.finisher.blockSignals(True)
        if not self.finisher.hasFocus():
            self.finisher.setText(str(page.value('profile', 'finisher') or ''))
        self.finisher.blockSignals(False)
        self._update_finisher_bytes()
        self.finisher_row.set_state(*page.state_of('profile', 'finisher'))
        if self._signature() != self.signature:
            self._build_rows()
        # Category captions follow the selected clutches (Red/Green) and clutch names (II).
        groups = categories(details, self.fields(), values)
        for i in range(self.rail.count()):
            item = self.rail.item(i)
            cat = item.data(Qt.ItemDataRole.UserRole)
            if cat in groups:
                self._label_category(item, cat, groups[cat])
        self._align_rail()
        defaults = page.defaults[1] if page.defaults else None
        base = page.base_details
        for key, widgets in self.rows.items():
            field = widgets['field']
            value = int(values.get(key, 0))
            inactive = inactive_clutch(details, key, values)
            options = [(value, field.group.rsplit(' · ', 1)[-1])] if inactive else list(field.options)
            move = widgets['move']
            move.set_options(options, value)
            move.setEnabled(not inactive)
            # (KOC II: moves the game's own Move Edit hides, greyed and said so; still assignable here — the user,
            # 2026-10-22, "Show all the hidden moves in the move lists and have the availability flag")
            gates = details.move_gates(field.options) if not inactive else {}
            hidden = {v for v, gate in gates.items() if gate not in (0, 1)}
            if hidden or getattr(move, '_had_hidden', False):
                from koctool.model.caption_english import describe
                move.set_muted(hidden)
                move.set_tips({v: '\n'.join(bit for bit in (describe(str(dict(options).get(v, ''))) or '', (
                    'Hidden in the game\'s Move Edit (unlock 0002, never earned)' if gates[v] == 2 else
                    f'Offered by the game\'s Move Edit once unlock {gates[v]:04X} is earned') +
                    ': make it available in Game Text › Moves') if bit) for v in hidden})
                move._had_hidden = bool(hidden)
            widgets['situation'].set_content(*input_parts(details, field))
            keys = [key]
            if 'skill' in widgets:
                index = int(key.split('.')[1])
                skill = move_skill(values, index, details)
                assignable = can_assign_move_skill(details, key, values)
                free = assignable and any(s != skill for s in available_move_skills(details, values, index))
                note = None
                if not skill and assignable and not free:
                    note = 'All five markers (必, 得1-得4) are on other moves; clear one there first.'
                widgets['skill'].set_value(skill, note)
                widgets['skill'].setEnabled(not inactive and bool(skill or free))
                voice = widgets['voice']
                voice.set_value(int(values.get(widgets['modifier'].key, 0)))
                voice.setEnabled(not inactive and value != 0)
                keys.append(widgets['modifier'].key)
            changed = any(str(values.get(k)) != str(base.get(k)) for k in keys)
            skill_changed = applied = resettable = False
            if 'skill' in widgets:
                index = int(key.split('.')[1])
                skill_changed = move_skill(values, index, details) != move_skill(base, index, details)
            if defaults is not None:
                applied = any(str(base.get(k)) != str(defaults.get(k)) for k in keys)
                resettable = any(str(values.get(k)) != str(defaults.get(k)) for k in keys)
                if 'skill' in widgets:
                    index = int(key.split('.')[1])
                    default_skill = move_skill(defaults, index, details)
                    applied = applied or move_skill(base, index, details) != default_skill
                    resettable = resettable or move_skill(values, index, details) != default_skill
            widgets['cell'].set_state('changed' if changed or skill_changed else 'applied' if applied else '')
            widgets['cell'].set_focus(key == self.focus_key)
            widgets['reset'].setVisible(resettable)
        self._align_inputs()
        self.update_summary()
        self.update_info()
        self.update_groups()

    def update_summary(self):
        """Which moves hold the Finisher and Skill markers."""
        from koctool.model.wrestler_moves import category_id, input_parts, skill_holders
        page = self.page
        details = page.details
        values = page.work.details
        holders = skill_holders(details, values)
        for skill, entry in self.skill_entries.items():
            index = holders.get(skill)
            field = page.field(f'move.{index}') if index is not None else None
            if field is None:
                entry.set_move(None, '—', None)
                continue
            value = int(values.get(field.key, 0))
            name = dict(field.options).get(value, f'Move {value:04X}')
            cat = category_id(details, field)
            situation = input_parts(details, field)[0]
            where = game_labels.category(cat, page.modern) or (
                self.categories.get(cat, '') if hasattr(self, 'categories') else '')
            hover = f'{with_english(name)}\nCategory: {with_english(where)}\nSituation: {with_english(situation)}'
            entry.set_move(index, f'{name}  ·  {where} · {situation}', hover)

    # ------------------------------------------------------------- editing
    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.MouseButtonPress):
            key = obj.property('move_key')
            if key and key != self.focus_key:
                self.focus(key)
        return False

    def focus(self, key):
        self.focus_key = key
        for move_key, widgets in self.rows.items():
            widgets['cell'].set_focus(move_key == key)
        self.update_info()
        self.update_groups()
        self.preview_timer.start()

    def reveal(self, index):
        """Show move slot ``index``: select its category, then the row."""
        from koctool.model.wrestler_moves import category_id
        key = f'move.{index}'
        field = self.page.field(key)
        if field is None:
            return
        cat = category_id(self.page.details, field)
        for row in range(self.rail.count()):
            if self.rail.item(row).data(Qt.ItemDataRole.UserRole) == cat:
                self.rail.setCurrentRow(row)
                break
        widgets = self.rows.get(key)
        if widgets is None:
            return
        self.focus(key)
        QTimer.singleShot(0, lambda w=widgets['move']: self.scroll.ensureWidgetVisible(w, 0, 40))

    def choose_move(self, key, value):
        self.focus_key = key
        if self.page.set_values('detail', {key: value}):
            self.preview_timer.start()

    def choose_voice(self, key, value):
        from koctool.model.wrestler_moves import matching_moves
        page = self.page
        values = page.work.details
        index = int(key.split('.')[1])
        linked = matching_moves(page.details, values, index)
        self.focus_key = key
        page.set_values('detail', {f'move_modifier.{i}': value for i in linked})
        self.preview_timer.start()

    def step_voice(self, key, step):
        """Next / previous voice (None, 声1, 声2)."""
        widgets = self.rows.get(key)
        if widgets is None or 'modifier' not in widgets:
            return
        options = [v for v, _ in widgets['modifier'].options]
        current = int(self.page.work.details.get(widgets['modifier'].key, 0))
        position = options.index(current) if current in options else -1 if step > 0 else 0
        self.choose_voice(key, options[(position + step) % len(options)])

    def step_skill(self, key, step):
        """Next / previous marker among None, this move's own and the free ones (必, 得1-得4). A marker held
        by another move is never taken from it."""
        from koctool.model.wrestler_moves import (assign_move_skill, available_move_skills, can_assign_move_skill,
                                                  move_skill)
        page = self.page
        values = page.work.details
        index = int(key.split('.')[1])
        current = move_skill(values, index, page.details)
        choices = {0, current}
        if can_assign_move_skill(page.details, key, values):
            choices.update(available_move_skills(page.details, values, index))
        choices = sorted(choices)
        position = choices.index(current)
        for offset in range(1, len(choices) + 1):
            candidate = choices[(position + step * offset) % len(choices)]
            if candidate == current:
                return
            try:
                changes = assign_move_skill(values, index, candidate, page.details)
            except ValueError:
                continue
            self.focus_key = key
            page.set_values('detail', changes)
            return

    def reset_row(self, key):
        from koctool.model.wrestler_moves import assign_move_skill, matching_moves, move_skill
        page = self.page
        if page.defaults is None:
            return
        defaults = page.defaults[1]
        widgets = self.rows.get(key)
        changes = {key: defaults.get(key)}
        page.set_values('detail', {k: v for k, v in changes.items() if v is not None}, strict=False)
        if widgets and 'modifier' in widgets:
            # A voice is shared by matching moves (choose_voice), so its reset is too.
            index = int(key.split('.')[1])
            wanted = defaults.get(widgets['modifier'].key)
            if wanted is not None:
                linked = matching_moves(page.details, page.work.details, index)
                page.set_values('detail', {f'move_modifier.{i}': wanted for i in linked}, strict=False)
        if widgets and 'skill' in widgets:
            index = int(key.split('.')[1])
            values = page.work.details
            wanted = move_skill(defaults, index, page.details)
            if move_skill(values, index, page.details) != wanted:
                try:
                    page.set_values('detail', assign_move_skill(values, index, wanted, page.details), strict=False)
                except ValueError:
                    pass

    # --------------------------------------------------------- info / preview
    def update_info(self):
        from koctool.model.wrestler_moves import attack_info
        page = self.page
        result = None
        if self.focus_key and self.focus_key.startswith('move.'):
            values = page.work.details
            try:
                result = attack_info(page.details, self.focus_key, int(values[self.focus_key]), values)
            except (ValueError, KeyError, IndexError):
                result = None
        self.attack.show_info(result)

    def preview_focused(self):
        if self.focus_key:
            self.preview_timer.start()
        elif self.page.preview.mode != 'move' or self.page.preview.sequence is None or \
                self.page.preview.owner != self.page.current:
            # Nothing shown yet; once a move is, it stays until another is chosen (switching categories
            # leaves the preview as it is).
            self.page.preview.show_message('Move Preview', 'Select a move slot to preview its animation.')

    def _preview(self):
        page = self.page
        if page.current_tab() is not self or not self.focus_key or not self.focus_key.startswith('move.'):
            return
        values = page.work.details
        key = self.focus_key
        value = int(values.get(key, 0))
        widgets = self.rows.get(key)
        name = None
        if widgets is not None:
            name = dict(widgets['move'].options).get(value)
        page.preview_move(int(key.split('.')[1]), value, name or f'Move {value:04X}')

    # ------------------------------------------------------------ move groups
    def move_groups(self):
        """koctool.model.move_groups.list_groups for the loaded model (cached), or None."""
        from koctool.qt.pages.wrestler_data import move_groups_module
        module = move_groups_module()
        if module is None:
            return None
        model = self.page.model
        cached = getattr(self, '_groups_cache', None)
        if cached is not None and cached[0] is model:
            return cached[1]
        try:
            groups = tuple(module.list_groups(self.page.records.details))
        except Exception:                  # optional feature: never break the Moves tab
            groups = ()
        self._groups_cache = (model, groups)
        return groups

    def update_groups(self):
        """The native move list of the selected slot, offered in the page's More menu."""
        self.move_group = None
        groups = self.move_groups()
        if not groups:
            return
        focus = int(self.focus_key.split('.')[1]) if self.focus_key and self.focus_key.startswith('move.') else None
        slots = {int(f.key.split('.')[1]) for f in self._active_fields() if f.key.startswith('move.')}
        family = None
        if focus is not None and self.page.modern:
            try:
                from koctool.model.wrestler_import_modern import group_for
                family = group_for(self.page.details, self.page.work.details, focus)
            except (ValueError, KeyError, IndexError):
                family = None
        mine = [g for g in groups if family is not None and g.key == family]
        mine = mine or [g for g in groups if focus is not None and focus in set(g.slots)]
        mine = mine or [g for g in groups if slots & set(g.slots)]
        self.move_group = mine[0] if mine else None

    def add_to_group(self):
        group = self.move_group
        if group is None:
            return
        if group.capacity <= 0:
            self.page.window.error('Add Move to Group', group.note or 'Moves cannot be added to this list.')
            return
        from koctool.qt.pages.wrestler_dialogs import open_move_group
        open_move_group(self.page, group)
