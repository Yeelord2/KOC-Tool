"""Game Text's screens: every text the games draw from textures, by screen and mode (model.game_screens), each screen
drawn as the game draws it with the project's textures — its parts chosen on the render and edited in the frame beside
it (the user, 2026-10-26: "The whole idea with the above is to be able to click on each part and then be able to edit
it, with the selected part detail on the right frame, screen render in the middle frame"; "On the right have those
options available without having to bring up another window. Change other textures like the background image, the text
background etc. ... when you click on the text, show the background texture too"; "have an option to view the whole
texture sheet of the selected option in a new window which shows the filename").

``ScreensPanel`` is a mode's section (its screens in the rail, the render beside it), ``ScreenView`` the render,
``PartEditor`` the side panel's frame for the part chosen — the parts under the click, the text written in place, a
picture replaced, the part's mapping — and ``TextureSheetWindow`` a texture's whole sheet. ``ScreenTextHost`` is the
page's share (mixed into the Game Text page before OptionTextHost): a lettering part is a caption (model.game_captions'
group and slot), drafted as every caption is; a picture and a Red / Green layout sprite are drafts of their own
(``picture_drafts``, ``sprite_drafts``), all applied with the page's Apply Changes.
"""
from dataclasses import dataclass

from PyQt6.QtCore import QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QDialog, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                             QListWidgetItem, QScrollArea, QSizePolicy, QSpinBox, QToolTip, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.imageview import pil_to_qimage
from koctool.qt.pages.catalogue_text import GroupRail
from koctool.qt.pages.option_text import ListPanel
from koctool.qt.widgets import Alert, Card, button, label, tool_button

SCREEN_SECTION = 'screen:'          # (a section key: 'screen:' + the mode)
IMAGES = 'Images (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp *.gif);;All files (*.*)'


@dataclass(frozen=True)
class PictureKey:
    """A texture's area drawn anew among the page's drafts (a screen's picture part)."""
    entry: int
    box: tuple


@dataclass(frozen=True)
class SpriteKey:
    """A Red / Green layout sprite drawing another area among the page's drafts."""
    layout: int
    offset: int


class ScreenView(QWidget):
    """A screen as the game draws it, as large as the frame allows (pixel for pixel where it is enlarged); the part
    under the pointer outlined and named, the part chosen outlined blue, a part drafted yellow and one the project has
    changed green, as every change is shown."""
    part_chosen = pyqtSignal(object, list)      # the part, every part under the click (the topmost first)
    part_activated = pyqtSignal(object)         # a part double-clicked (an entry: chosen as the game's ○ chooses it)
    back_requested = pyqtSignal()               # a right click: the game's ✕

    def __init__(self, parent=None):
        super().__init__(parent)
        self.screen = self.image = None
        self.selected = self.hovered = None
        self.states = {}                # part key -> 'changed' / 'applied'
        self.setMouseTracking(True)
        self.setMinimumSize(320, 224)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        theme.follow(self, self.update)

    def set_screen(self, screen, picture, states=None):
        self.screen = screen
        self.image = pil_to_qimage(picture) if picture is not None else None
        self.states = dict(states or {})
        if screen is None or self.selected is None or all(p.key != self.selected.key for p in screen.parts):
            self.selected = None
        else:                           # (the part as drawn now: drafted elsewhere)
            self.selected = next(p for p in screen.parts if p.key == self.selected.key)
        self.hovered = None
        self.update()

    def select(self, part):
        self.selected = part
        self.update()

    def _frame(self):
        """(scale, left, top) of the screen in the widget."""
        if self.screen is None:
            return 1.0, 0, 0
        width, height = self.screen.size
        scale = min(self.width() / width, self.height() / height)
        return scale, (self.width() - width * scale) / 2, (self.height() - height * scale) / 2

    def _point(self, position):
        scale, left, top = self._frame()
        return (position.x() - left) / scale, (position.y() - top) / scale

    def _rect(self, part):
        scale, left, top = self._frame()
        x0, y0, x1, y1 = part.screen
        return QRectF(left + min(x0, x1) * scale, top + min(y0, y1) * scale, abs(x1 - x0) * scale,
                      abs(y1 - y0) * scale)

    def paintEvent(self, event):
        t = theme.tokens()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(theme.DARK.viewport))
        if self.image is not None:
            scale, left, top = self._frame()
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, scale < 1)
            painter.drawImage(QRectF(left, top, self.image.width() * scale, self.image.height() * scale), self.image)
            for part in self.screen.parts:
                state = self.states.get(part.key)
                if state in ('changed', 'applied'):
                    painter.setPen(QPen(QColor(t.changed_mark if state == 'changed' else t.success), 1))
                    painter.drawRect(self._rect(part).adjusted(0.5, 0.5, -0.5, -0.5))
            if self.hovered is not None and (self.selected is None or self.hovered.key != self.selected.key):
                painter.setPen(QPen(QColor(255, 255, 255, 200), 1, Qt.PenStyle.DashLine))
                painter.drawRect(self._rect(self.hovered).adjusted(0.5, 0.5, -0.5, -0.5))
            if self.selected is not None:
                painter.setPen(QPen(QColor(t.accent), 2))
                painter.drawRect(self._rect(self.selected).adjusted(1, 1, -1, -1))
        painter.end()

    def mouseMoveEvent(self, event):
        from koctool.model.game_screens import part_at
        part = part_at(self.screen, *self._point(event.position())) if self.screen is not None else None
        if part is not self.hovered:
            self.hovered = part
            self.update()
            if part is not None:
                QToolTip.showText(event.globalPosition().toPoint(), part_tip(part), self)
            else:
                QToolTip.hideText()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.hovered = None
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        import time
        from PyQt6.QtWidgets import QApplication
        from koctool.model.game_screens import part_at, parts_at
        if event.button() == Qt.MouseButton.LeftButton and self.screen is not None:
            now, spot = time.monotonic(), event.position()
            last = getattr(self, '_last_press', None)
            self._last_press = (now, spot)
            if last is not None and (now - last[0]) * 1000 < QApplication.doubleClickInterval() \
                    and abs(spot.x() - last[1].x()) <= 4 and abs(spot.y() - last[1].y()) <= 4:
                return                  # (a double click's own second press: the list may have scrolled under the
            x, y = self._point(spot)    # pointer since the first — the double click chooses what the first chose)
            part = part_at(self.screen, x, y)
            if part is not None:
                self.selected = part
                self.update()
                self.part_chosen.emit(part, parts_at(self.screen, x, y))
        elif event.button() == Qt.MouseButton.RightButton and self.screen is not None:
            self.back_requested.emit()
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        """A double click: an entry chosen as the game's ○ chooses it (the first click moved the cursor there); on
        one of the screen's buttons (an arrow …), pressed a second time."""
        import time
        from PyQt6.QtWidgets import QApplication
        from koctool.model.game_screens import button_of, part_at, parts_at
        if event.button() == Qt.MouseButton.LeftButton and self.screen is not None:
            x, y = self._point(event.position())
            part = part_at(self.screen, x, y)
            last = getattr(self, '_last_press', None)
            pressed = last is not None and (time.monotonic() - last[0]) * 1000 < QApplication.doubleClickInterval() \
                and abs(event.position().x() - last[1].x()) <= 4 and abs(event.position().y() - last[1].y()) <= 4
            if not pressed and part is not None and button_of(self.screen, part) is None:
                self._last_press = (time.monotonic(), event.position())     # (no first press came before it:
                self.selected = part                                        # the entry under the pointer chosen
                self.part_chosen.emit(part, parts_at(self.screen, x, y))    # first, as a first press chooses it)
                part = None
            chosen = self.selected      # (the entry the first click chose — the list may have scrolled since)
            if part is not None and self.screen is not None and button_of(self.screen, part) is not None:
                self.part_chosen.emit(part, parts_at(self.screen, x, y))
            elif chosen is not None and chosen.kind in ('text', 'font'):
                self.part_activated.emit(chosen)
            elif part is not None and part.kind in ('text', 'font'):
                self.part_activated.emit(part)
            return
        super().mouseDoubleClickEvent(event)


def _fit_scale(size, room, most):
    """How large a picture of ``size`` is drawn in ``room``: whole times up to ``most`` where it fits, else smaller."""
    import math
    w, h = size
    if not w or not h:
        return 1.0
    scale = min(room[0] / w, room[1] / h)
    return float(min(most, math.floor(scale))) if scale >= 1 else max(0.02, scale)


class FittedImage(QWidget):
    """A picture in a frame of one fixed size whatever it shows (the user, 2026-10-28: "All frames on the right to be
    in a fixed frame ... No redrawing to smaller sizes etc. Any images that do not fit in the frame, resize the preview
    accordingly"): as large as the frame allows — whole pixels where it is enlarged, at most four times; smoothly
    made smaller where it does not fit — centred on the viewport's colour. At least ``height`` tall, it takes the
    room its frame leaves (the user: "Wasted frame space. Make every frame fit")."""
    PAD = 6

    def __init__(self, height, parent=None):
        super().__init__(parent)
        self.image = None
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def set_image(self, image):
        """A PIL picture, or None."""
        self.image = pil_to_qimage(image) if image is not None else None
        self.update()

    def paintEvent(self, event):
        from PyQt6.QtGui import QPainterPath
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.fillPath(path, QColor(theme.DARK.viewport))
        if self.image is not None and not self.image.isNull():
            w, h = self.image.width(), self.image.height()
            scale = _fit_scale((w, h), (self.width() - 2 * self.PAD, self.height() - 2 * self.PAD), 4)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, scale < 1)
            painter.drawImage(QRectF((self.width() - w * scale) / 2, (self.height() - h * scale) / 2, w * scale,
                                     h * scale), self.image)
        painter.end()


class FittedCaption(QWidget):
    """A caption as its screen shows it (caption_dialogs.CaptionPicture's drawing) in a frame of one fixed size: its
    band over what the game draws under it, as large as the frame allows — whole pixels up to twice its size, smaller
    where it does not fit —, the area its letters stand inside dashed round."""
    PAD = (8, 6)

    def __init__(self, height, parent=None):
        super().__init__(parent)
        self.band = self.under = self.area = None
        self.box = (0, 0)
        self.setMinimumHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)

    def set_image(self, image, size=None):
        self.band = pil_to_qimage(image) if image is not None else None
        if size is not None:
            self.box = size
        self.update()

    def set_under(self, image, area):
        self.under = pil_to_qimage(image) if image is not None else None
        self.area = area
        self.update()

    def paintEvent(self, event):
        from PyQt6.QtGui import QPainterPath
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.fillPath(path, QColor(theme.DARK.viewport))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w, h = self.box
        scale = _fit_scale(self.box, (self.width() - 2 * self.PAD[0], self.height() - 2 * self.PAD[1]), 2)
        left, top = (self.width() - w * scale) / 2, (self.height() - h * scale) / 2
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, scale < 1)
        target = QRectF(left, top, w * scale, h * scale)
        for image in (self.under, self.band):
            if image is not None:
                painter.drawImage(target, image)
        if self.area is not None and w and h:
            x0, y0, x1, y1 = self.area
            painter.setPen(QPen(QColor(theme.tokens().accent), 1, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(left + x0 * scale, top + y0 * scale, (x1 - x0) * scale - 1, (y1 - y0) * scale - 1))
        painter.end()


class _Line(QLabel):
    """One line that never sizes its frame: elided to its width, the whole text (or ``tip``) on hover."""

    def __init__(self, text='', role=None):
        super().__init__()
        if role:
            self.setProperty('role', role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.full = ''
        self.setText(text)

    def setText(self, text, tip=None):
        self.full = text or ''
        self.setToolTip(tip if tip is not None else self.full)
        self._elide()

    def text(self):
        return self.full

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        super().setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, max(20, self.width())))


_OPENERS = ('「', '○', '△', '□', '×', 'Ｒ１', 'Ｒ２', 'Ｌ１', 'Ｌ２')    # (EE 003ABDB0; their closers 003ABE00)
_WIDE = str.maketrans('0123456789', '０１２３４５６７８９')     # (a number the game prints: its digits full width)
_LIMITS = {'height': (150, 250), 'weight': (50, 400), 'year': (1900, 2154), 'month': (0, 12), 'day': (0, 31)}
_FIELDS = {'height': 'height (cm)', 'weight': 'weight (kg)', 'year': 'birth year', 'month': 'birth month',
           'day': 'birth day'}             # (as the Wrestlers page checks them: wrestler_records)


def _pieces(words):
    """A row's words where KOC II's printer splits them (00191290, the Dojo's and the mode engines' message window):
    a plain piece ends before an opener, a phrase in 「」 runs to its 」 (lit), a button's name — ○ △ □ × Ｒ１ Ｒ２ Ｌ１
    Ｌ２ — is a piece of its own (an icon's slot): the Dojo master's トレーナーの「山本　小鉄」だ！ printed トレーナーの
    · 「山本　小鉄」 · だ！."""
    text, found, start, at = words or '', [], 0, 0
    while at < len(text):
        token = next((t for t in _OPENERS if text.startswith(t, at)), None)
        if token is None:
            at += 1
            continue
        if at > start:
            found.append(text[start:at])
        end = (text.find('」', at + 1) + 1 or len(text)) if token == '「' else at + len(token)
        found.append(text[at:end])
        start = at = end
    if start < len(text):
        found.append(text[start:])
    return found


def _line_alert():
    """A warning (widgets.Alert, yellow with "!") of one line, its room kept when hidden: a fixed frame's."""
    alert = Alert('warning')
    layout = alert.layout()
    layout.removeWidget(alert.text)
    alert.text.deleteLater()
    alert.text = _Line()
    alert.text.setObjectName('AlertText')
    layout.addWidget(alert.text, 1)
    policy = alert.sizePolicy()
    policy.setRetainSizeWhenHidden(True)
    alert.setSizePolicy(policy)
    return alert


def _narrow(box):
    """A number box that may be narrower than its widest number would make it (a side panel's four across)."""
    box.setMinimumWidth(52)
    box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return box


def part_kind(part):
    return {'text': 'Text', 'picture': 'Picture', 'fill': 'Colour', 'runtime': 'Run-time text',
            'font': 'Game text', 'movie': 'Movie'}.get(part.kind, '')


def part_title(part):
    if part.key == 'background':
        return 'Background picture'
    if part.kind == 'movie':
        return 'Menu movie'
    if part.kind in ('text', 'font') and part.text:
        return part.text
    if part.english:
        return part.english
    if part.uv is not None:                 # (a picture without a name: its size)
        return f'{part_kind(part)} {round(abs(part.uv[2] - part.uv[0]))} × {round(abs(part.uv[3] - part.uv[1]))}'
    return part_kind(part)


def part_tip(part):
    """A part's hover: what it says (in English), else what it is."""
    if part.kind == 'text':
        return f'{part.text} — {part.english}' if part.english and part.english != part.text else part.text or 'Text'
    return part.english or part_title(part)


class ScreensPanel(ListPanel):
    """A mode's screens: their names in the rail, the screen chosen drawn beside it."""
    HINT = ('Click an entry to move the game\'s cursor there, double-click it to choose it (○). The screen\'s arrows, '
            'L1 / R1 and its button legend (○ 決定, ✕ 戻る …) press those buttons; a right click goes back (✕). '
            'Every part clicked is listed on the right for editing.')

    def say(self, text):
        """A note on a press the game's capture does not hold yet: a notification over the page (no line under the
        screen — the user, 2026-10-28: "I don't want helper text like this")."""
        self.said = text
        window = getattr(self.page, 'window', None)
        if window is not None and hasattr(window, 'toast'):
            window.toast(text, 'info')

    def __init__(self, page, mode):
        from koctool.qt.pages.wrestler_widgets import FRAME_PADDING
        self.mode = mode
        self.rail = GroupRail()
        self.view = ScreenView()
        from PyQt6.QtWidgets import QPushButton
        from koctool.model.game_screens import BUTTON_NAMES
        card = Card(padding=FRAME_PADDING, spacing=8)
        card.add(self.view)
        card.setToolTip(self.HINT)              # (how the screen is walked: on the hover, no line under it)
        # (the pad: every button the game reads, pressed with a click — the presses a screen draws nothing for, its
        # promotions changed with ← → / L1 R1 on SELECT WRESTLER (the user, 2026-10-28: "Changing between promotions
        # needs to occur too"); each lit where the game's capture holds that press)
        pad = QHBoxLayout()
        pad.setSpacing(4)
        pad.addStretch(1)
        self.pad = {}
        for name in ('left', 'right', 'up', 'down', 'l1', 'r1', 'confirm', 'back', 'triangle', 'square', 'start'):
            key = QPushButton(BUTTON_NAMES[name])
            key.setFixedSize(56 if name == 'start' else 40, 28)
            key.setToolTip(f'Press {BUTTON_NAMES[name]} as on the pad')
            key.clicked.connect(lambda _=False, name=name: page.screen_press(self, name))
            pad.addWidget(key)
            self.pad[name] = key
        # (no press — what the game goes on to by itself: a message ending on its own, the save done — and the memory
        # card in slot 1, its card dialogs captured with each card: shown on the pages whose capture holds them)
        from koctool.qt.pages.modes_common import NoWheelCombo
        wait = QPushButton('Wait')
        wait.setFixedHeight(28)
        wait.setToolTip('Let time pass with no button pressed: what the game goes on to by itself (a message that '
                        'ends on its own — saving, then the save done; the boot\'s logos, one after another)')
        wait.clicked.connect(lambda _=False: page.screen_press(self, 'wait'))
        pad.addWidget(wait)
        self.pad['wait'] = wait
        self.card = NoWheelCombo()
        self.card.setFixedHeight(28)
        self.card.setMinimumContentsLength(len('Slot 1: game data damaged'))   # (the longest card: one width)
        self.card.setToolTip('The memory card in slot 1: the game checks it and shows its own message for it')
        self.card.activated.connect(lambda index: page.screen_card(self, index))
        pad.addWidget(self.card)
        pad.addStretch(1)
        card.body.addLayout(pad)
        self.said = ''
        self.shown = None               # (the page shown: the rail's entry, or one of its screen's pages walked to)
        super().__init__(page, self.rail, card)
        self.rail.group_chosen.connect(lambda screen: page.screen_chosen(self, screen))
        self.view.part_chosen.connect(lambda part, under: page.screen_part_chosen(self, part, under))
        self.view.part_activated.connect(lambda part: page.screen_part_activated(self, part))
        self.view.back_requested.connect(lambda: page.screen_press(self, 'back'))
        self.part, self.under = None, []
        self.state = ''                 # (the state of the page shown: '' at rest, else the entry chosen — the
        #                                 game's cursor there: the entry lit, the helper line its own)
        self.entry = ''                 # (the words of the entry a click chose: the header names it)
        self.kept = {}                  # (the values the arrows set: {a row's place: the state with its value})
        self.rows = {}                  # (the values set on the screen's rows, by their labels: game_screens.with_rows)
        self.history = []               # (the (page, state)s walked, the latest last: where ○ / ✕ on a list's page
        #                                 returns to)

    def activate(self):
        """The rail: one entry a screen (game_screens.rail_entries — the user, 2026-10-28: "Keep the number of screens
        clean. Make it like how the Main Menu screen works"); its other pages shown as the clicks walk to them."""
        from koctool.model import game_screens
        serial = self.page.screen_serial()
        entries = game_screens.rail_entries(serial, self.mode) if serial else []
        if self.shown is not None and self.shown not in self.mode_pages():
            self.shown = None           # (the screens read again: their pages are new)
        self.rail.set_groups([e[0] for e in entries], [e[1] for e in entries], keep=True,
                             tips=[e[2] for e in entries])

    def mode_pages(self):
        """Every page of the mode's screens (the rail lists one a screen)."""
        return self.page.screens_of(self.mode)

    def refresh_pad(self):
        """The pad's buttons lit where the state shown has that press captured (✕ also where the page at rest has
        it: it leaves the page from anywhere)."""
        page = self.page_screen()
        every = (page.keys or {}) if page is not None and page.runtime else {}
        keys, rest = every.get(self.state) or {}, every.get('') or {}
        for name, key in self.pad.items():
            key.setEnabled(name in keys or (name == 'back' and 'back' in rest) or (name == 'wait' and 'auto' in keys))
        self.pad['wait'].setVisible(any('wait' in found or 'auto' in found for found in every.values() if found))
        cards = self.cards()
        self.card.setVisible(bool(cards))
        if cards:                       # (the card of the state shown: its name begins with it; at rest the slot is
            now = next((c for c in sorted(cards, key=len, reverse=True)     # empty, as the capture starts the dialogs)
                        if self.state == c or self.state.startswith(c + ',')), '')
            items = ['Slot 1: no card'] + [f'Slot 1: {c[len("card: "):]}' for c in cards]
            self.card.set_items(items, items[cards.index(now) + 1 if now else 0])

    def cards(self):
        """The memory cards the page shown was captured with in slot 1 besides none (its rest's 'card: …' presses)."""
        page = self.page_screen()
        rest = ((page.keys or {}).get('') or {}) if page is not None and page.runtime else {}
        return [press for press in rest if press.startswith('card: ')]

    def page_screen(self):
        """The page shown, at rest: the rail entry's, or the page of its screen the clicks walked to."""
        if self.shown is not None:
            return self.shown
        row = self.rail.currentRow()
        return self.rail.groups[row] if 0 <= row < len(self.rail.groups) else None

    def show_page(self, page):
        """``page`` shown: its screen's entry chosen in the rail (the page's own when it has one)."""
        self.shown = page
        groups = self.rail.groups
        base = page.key.rsplit('.', 1)[0]
        row = groups.index(page) if page in groups else next(
            (n for n, g in enumerate(groups) if g.key.rsplit('.', 1)[0] == base), None)
        if row is not None and row != self.rail.currentRow():
            self.rail.blockSignals(True)
            self.rail.setCurrentRow(row)
            self.rail.blockSignals(False)
            self.rail.scrollToItem(self.rail.item(row))

    def current_screen(self):
        """The page chosen, in the state the clicks have walked it to — the values the arrows set on its other rows
        kept."""
        from koctool.model import game_screens
        screen = self.page_screen()
        if screen is None:
            return None
        shown = game_screens.composed(screen, self.state, self.kept) if self.kept else screen.at(self.state)
        return game_screens.with_rows(shown, self.rows) if self.rows else shown

    def refresh_titles(self):
        """A caption or a run-time line drafted or applied: the screen drawn with it — when shown (a hidden mode's
        when it is shown again: every draft of the page redraws every mode's screen otherwise)."""
        if self.isVisible():
            self.page.render_screen(self)
        else:
            self.stale = True

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, 'stale', False):
            self.stale = False
            self.page.render_screen(self)


class TextureSheetWindow(QDialog):
    """A texture's whole sheet in a window of its own (not modal: the page goes on being edited): its file's name, the
    picture at its own size (wheel zoom, double-click 1:1 / fit), the part's area outlined in the accent."""

    def __init__(self, page, name, picture, box=None):
        from koctool.qt.imageview import ImageView
        super().__init__(page.window)
        self.setWindowTitle(f'Texture Sheet — {name}')
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        layout.addWidget(label(name, 'title'))
        layout.addWidget(label(f'{picture.width} × {picture.height}' + (
            '  ·  the part\'s area outlined: {} , {}  –  {} , {}'.format(*(round(v) for v in box)) if box else ''),
            'muted'))
        self.view = ImageView()
        self.view.setMinimumSize(560, 460)
        self.view.set_image(pil_to_qimage(picture.convert('RGBA')), picture)
        if box is not None:
            self.view.set_marks((), [tuple(round(v) for v in box)])
        layout.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button('Close', clicked=self.close))
        layout.addLayout(row)
        self.resize(900, 760)
        if picture.width <= 128 and picture.height <= 128:
            QTimer.singleShot(0, lambda: self.view.set_zoom(4.0))


def _choosing_view():
    """A texture's view one of its pieces is chosen on: its pieces outlined, a click inside one chooses it (the
    smallest there) — each piece the size the game made it, no area drawn by hand —; ``chosen(box)`` with it (left,
    top, right, bottom, in the texture's pixels)."""
    from PyQt6.QtCore import QPointF
    from koctool.qt.imageview import ImageView

    class ChoosingView(ImageView):
        chosen = pyqtSignal(tuple)

        def __init__(self):
            super().__init__()
            self.areas, self.picked = (), None
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)

        def piece_at(self, position):
            if self.image is None:
                return None
            zoom = self.effective_zoom()
            origin = self._origin(zoom)
            x, y = (position.x() - origin.x()) / zoom, (position.y() - origin.y()) / zoom
            inside = [a for a in self.areas if a[0] <= x < a[2] and a[1] <= y < a[3]]
            return min(inside, key=lambda a: (a[2] - a[0]) * (a[3] - a[1])) if inside else None

        def show_choice(self, box):
            self.picked = tuple(box) if box else None
            self.set_marks(self.areas, [self.picked] if self.picked else [])

        def mouseReleaseEvent(self, event):
            if event.button() == Qt.MouseButton.LeftButton:
                box = self.piece_at(QPointF(event.position()))
                if box is not None:
                    self.show_choice(box)
                    self.chosen.emit(tuple(box))
            super().mouseReleaseEvent(event)
    return ChoosingView()


class PictureChooser(QDialog):
    """A picture of the game's own chosen for a part (the user, 2026-10-28: "When I mean select from sheet, I mean
    select another text area which has the size fixed. I don't want to select an area"; "For images, also have the
    option to select an image from the file archives too"): a texture — the part's own sheet to start with, any of
    the archive's from the list beside it (searched by name) — its pieces outlined (the areas the game's screens draw
    from it, its captions; a texture no screen draws from: its whole picture), one clicked. Use This Picture:
    ``entry``, ``box``."""

    def __init__(self, page, entry, current, textures):
        from koctool.qt.widgets import SearchField
        super().__init__(page.window)
        self.page = page
        self.setWindowTitle('Choose Picture')
        self.entry, self.box = entry, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)
        self.heading = label('', 'title')
        layout.addWidget(self.heading)
        body = QHBoxLayout()
        body.setSpacing(10)
        column = QVBoxLayout()
        column.setSpacing(6)
        self.search = SearchField('Search textures')
        self.search.textChanged.connect(self._filter)
        column.addWidget(self.search)
        self.list = QListWidget()
        self.list.setFixedWidth(260)
        own = None
        for number, name in textures:
            item = QListWidgetItem(name)
            item.setData(Qt.ItemDataRole.UserRole, number)
            self.list.addItem(item)
            if number == entry:
                own = item
        self.list.currentItemChanged.connect(self._listed)
        column.addWidget(self.list, 1)
        body.addLayout(column)
        self.view = _choosing_view()
        self.view.setMinimumSize(600, 480)
        self.view.chosen.connect(self._chosen)
        body.addWidget(self.view, 1)
        layout.addLayout(body, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.use = button('Use This Picture', 'check', variant='primary', clicked=self.accept,
                          tooltip='Draw the piece chosen in the part\'s place')
        row.addWidget(self.use)
        row.addWidget(button('Cancel', clicked=self.reject))
        layout.addLayout(row)
        self._show(entry, current)
        if own is not None:
            self.list.blockSignals(True)
            self.list.setCurrentItem(own)
            self.list.blockSignals(False)
            self.list.scrollToItem(own)
        self.resize(1160, 820)

    def _filter(self, text):
        wanted = text.strip().lower()
        for n in range(self.list.count()):
            item = self.list.item(n)
            item.setHidden(bool(wanted) and wanted not in item.text().lower())

    def _listed(self, item, _previous=None):
        if item is not None:
            self._show(item.data(Qt.ItemDataRole.UserRole))

    def _show(self, entry, current=None):
        """Texture ``entry`` shown with its pieces (``current``: the part's own, chosen to start with)."""
        self.entry, self.box = entry, None
        self.use.setEnabled(False)
        page = self.page
        picture = page._screen_texture((page.model.assets.text.archive, entry))
        self.heading.setText(page.texture_name(entry))
        if picture is None:
            self.view.clear()
            self.view.areas = ()
            return
        self.view.set_image(pil_to_qimage(picture.convert('RGBA')), picture)
        self.view.areas = tuple(page._sheet_areas(entry) or [(0, 0, picture.width, picture.height)])
        self.view.show_choice(current)
        if picture.width <= 128 and picture.height <= 128:
            QTimer.singleShot(0, lambda: self.view.set_zoom(4.0))

    def _chosen(self, box):
        self.box = tuple(box)
        self.use.setEnabled(True)


class PartEditor(QScrollArea):
    """The side panel's frames for the part of a screen chosen, each of one fixed size whatever is chosen (the user,
    2026-10-28: "All frames on the right to be in a fixed frame like in the image attached. No redrawing to smaller
    sizes etc. Any images that do not fit in the frame, resize the preview accordingly"): the parts under the click
    (the text, what it is drawn on, down to the background); the part — its file, its whole texture sheet, another
    area of that sheet chosen for it (the user: "have the ability to select another "texture" from the texture
    sheet") —; its text written in place (a lettering part), its words (a line the game writes) or its picture
    replaced, one frame showing whichever it is; its mapping (the texture area drawn, where on the screen). No helper
    lines under them (the user: "I don't want helper text like this"): what a part is and how the game draws it is on
    the hover."""
    LIST_ROWS = 4                       # (the parts list: rows shown, the rest scrolled)
    ROW = 30
    PICTURE = 110                       # (a picture's frame at least: the part's picture fitted into it)
    BAND = 44                           # (a caption's band as it will be drawn, fitted into it, at least)

    def __init__(self, host):
        from PyQt6.QtWidgets import QStackedWidget
        from koctool.qt.pages.caption_dialogs import AREA_TIP
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING
        super().__init__()
        self.host = host
        self.part = None
        self.under = []
        self.padding = FRAME_PADDING
        self.setWidgetResizable(True)
        self.setFrameShape(QScrollArea.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(FRAME_GAP)
        # (every part under the click: one of them chosen)
        self.here = Card(padding=FRAME_PADDING, spacing=6)
        self.here.add(label('PARTS HERE', 'section'))
        self.stack = QListWidget()
        self.stack.setIconSize(QSize(72, 24))
        self.stack.setUniformItemSizes(True)
        self.stack.setFixedHeight(self.LIST_ROWS * self.ROW + 8)
        self.stack.setToolTip('Every part of the screen under the click, the one drawn last first: choose one to edit it')
        self.stack.currentRowChanged.connect(self._picked)
        self.here.add(self.stack)
        column.addWidget(self.here)
        # (the part: what it is, its file, its sheet)
        self.head = Card(padding=FRAME_PADDING, spacing=6)
        self.title = _Line('', 'h2')
        self.head.add(self.title)
        self.where = _Line('', 'muted')
        self.head.add(self.where)
        line = QHBoxLayout()
        self.sheet_button = button('View Texture Sheet…', 'image', clicked=lambda _=False: host.view_texture_sheet(),
                                   tooltip='The whole texture this part is drawn from, in a window of its own')
        self.choose_button = button('Choose Picture…', 'grid', clicked=lambda _=False: host.choose_picture(),
                                    tooltip='Another piece of this texture sheet, or a picture from the game\'s '
                                            'archive, drawn in this part\'s place')
        line.addWidget(self.sheet_button)
        line.addWidget(self.choose_button)
        line.addStretch(1)
        self.head.body.addLayout(line)
        column.addWidget(self.head)
        # (what the part shows, one frame: its picture, its lettering's text, or its words)
        self.middle = Card(padding=FRAME_PADDING, spacing=0)
        self.pages = QStackedWidget()
        self.middle.add(self.pages)
        self.blank = FittedImage(self.BAND)     # (nothing chosen: the frame's room, empty)
        self.pages.addWidget(self.blank)

        def page(title):
            widget = QWidget()
            box = QVBoxLayout(widget)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(8)
            heading = label(title, 'section')
            box.addWidget(heading)
            self.pages.addWidget(widget)
            return widget, box, heading
        # (a picture part: replaced)
        self.picture_page, box, _ = page('PICTURE')
        self.picture = FittedImage(self.PICTURE)
        box.addWidget(self.picture, 1)          # (the room the frame leaves: the picture's)
        row = QHBoxLayout()
        row.addWidget(button('Replace Picture…', 'image', clicked=lambda _=False: host.screen_replace_picture(),
                             tooltip='A picture of yours in this part\'s area of its texture (resized to it, in the '
                                     'texture\'s colours)'))
        row.addWidget(button('Export Picture…', 'download', clicked=lambda _=False: host.screen_export(),
                             tooltip='Save this part\'s area of its texture as a picture'))
        row.addStretch(1)
        row.addWidget(button('Reset', 'undo', clicked=lambda _=False: host.screen_reset(),
                             tooltip='Back to the game\'s own'))
        box.addLayout(row)
        # (a lettering part: its text written in place)
        self.text_page, box, _ = page('TEXT')
        self.edit = QLineEdit()
        self.edit.setPlaceholderText('Text')
        self.edit.setToolTip('What this part says: written into the game\'s picture of it, in its lettering')
        self.edit.textEdited.connect(lambda *_: self.text_timer.start())
        box.addWidget(self.edit)
        self.preview = FittedCaption(self.BAND)
        box.addWidget(self.preview, 1)          # (the room the frame leaves: the band's)
        area = QGridLayout()                # (names over their boxes: the frame as narrow as the side panel may be)
        area.setHorizontalSpacing(6)
        area.setVerticalSpacing(2)
        self.area = {}
        for n, (key, name) in enumerate((('left', 'Left'), ('top', 'Top'), ('width', 'Width'), ('height', 'Height'))):
            spin = _narrow(QSpinBox())
            spin.setRange(0, 1024)
            spin.setToolTip(AREA_TIP)
            spin.valueChanged.connect(lambda *_: self.text_timer.start())
            caption = label(name, 'muted')
            caption.setToolTip(AREA_TIP)
            area.addWidget(caption, 0, n)
            area.addWidget(spin, 1, n)
            area.setColumnStretch(n, 1)
            self.area[key] = spin
        self.area_reset = tool_button('undo', 'Back to the area the game shows', self._area_reset)
        area.addWidget(self.area_reset, 1, 4)
        box.addLayout(area)
        self.unwritten = _line_alert()
        box.addWidget(self.unwritten)
        row = QHBoxLayout()
        row.addWidget(button('Use a Picture…', 'image', clicked=lambda _=False: host.screen_use_picture(),
                             tooltip='A picture of yours in this text\'s place'))
        row.addWidget(button('Export Picture…', 'download', clicked=lambda _=False: host.screen_export(),
                             tooltip='Save this part as the game will draw it, as a picture'))
        row.addStretch(1)
        row.addWidget(button('Reset', 'undo', clicked=lambda _=False: host.screen_reset(),
                             tooltip='Back to the game\'s own'))
        box.addLayout(row)
        self.text_timer = QTimer(self)
        self.text_timer.setSingleShot(True)
        self.text_timer.setInterval(250)
        self.text_timer.timeout.connect(lambda: host.screen_text_written(self.edit.text(), self.chosen_area()))
        # (a line the game writes with its run-time font: its words, the text file's row they are)
        self.words_page, box, _ = page('GAME TEXT')
        self.words = QLineEdit()
        self.words.setPlaceholderText('Text')
        self.words_tip = ('What the game writes here with its font: its text file\'s row, drafted as on Text Files '
                          'and drawn here as the game draws it')
        self.words.setToolTip(self.words_tip)
        self.words.textEdited.connect(lambda *_: self.words_timer.start())
        box.addWidget(self.words)
        self.words_picture = FittedImage(self.BAND)     # (the line as the game draws it: the room the frame leaves)
        box.addWidget(self.words_picture, 1)
        self.words_alert = _line_alert()
        box.addWidget(self.words_alert)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button('Reset', 'undo', clicked=lambda _=False: host.screen_reset(),
                             tooltip='Back to the game\'s own words'))
        box.addLayout(row)
        self.words_timer = QTimer(self)
        self.words_timer.setSingleShot(True)
        self.words_timer.setInterval(250)
        self.words_timer.timeout.connect(lambda: host.screen_words_written(self.words.text()))
        column.addWidget(self.middle, 1)        # (the room the side panel leaves: no gap under the frames)
        # (its mapping: the texture area drawn, where on the screen)
        self.mapping_card = Card(padding=FRAME_PADDING, spacing=8)
        heading = QHBoxLayout()             # (its title, the reset on its right: no row of its own for either)
        heading.addWidget(label('MAPPING', 'section'))
        heading.addStretch(1)
        self.mapping_reset = button('Game\'s Own', 'undo', clicked=lambda _=False: host.screen_mapping_reset(),
                                    tooltip='The mapping as the disc has it')
        heading.addWidget(self.mapping_reset)
        self.mapping_card.body.addLayout(heading)
        grid = QGridLayout()                # (each name over its four boxes: as narrow as the side panel may be)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        self.mapping = {}
        self.mapping_names = {}
        # (drawn at another size than its area: a short warning beside the screen area's name, the rest on hover)
        self.scaled = _Line('Drawn scaled', 'warning')
        self.scaled.setText('Drawn scaled', 'Drawn at another size than its texture area: the game drops or doubles '
                                            'texel rows and columns.')
        policy = self.scaled.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        self.scaled.setSizePolicy(policy)
        grid.addWidget(self.scaled, 2, 2, 1, 2)
        for row_index, key in enumerate(('uv', 'screen')):
            name = label('', 'muted')
            grid.addWidget(name, row_index * 2, 0, 1, 2 if key == 'screen' else 4)
            self.mapping_names[key] = name
            boxes = []
            for c in range(4):
                spin = _narrow(QSpinBox())
                spin.setRange(-2049, 2048)
                spin.setSpecialValueText(' ')       # (no number there: its lowest value, shown blank)
                spin.valueChanged.connect(lambda *_: self.mapping_timer.start())
                grid.addWidget(spin, row_index * 2 + 1, c)
                grid.setColumnStretch(c, 1)
                boxes.append(spin)
            self.mapping[key] = boxes
        self.mapping_card.body.addLayout(grid)
        column.addWidget(self.mapping_card)
        self.mapping_timer = QTimer(self)
        self.mapping_timer.setSingleShot(True)
        self.mapping_timer.setInterval(250)
        self.mapping_timer.timeout.connect(lambda: host.screen_mapping_written(self.chosen_mapping()))
        self.setWidget(content)
        for card in (self.here, self.head, self.mapping_card):     # (each one size from now on, whatever is chosen:
            card.ensurePolished()                                   # its content's; the middle frame the room left,
            card.setFixedHeight(card.sizeHint().height())           # at least its tallest page's)
        self.middle.ensurePolished()
        self.middle.setMinimumHeight(self.middle.sizeHint().height())
        self.middle.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.show_part(None, [])

    # --------------------------------------------------------------- shown
    def show_part(self, part, under, *, texels=None, text=None, band=None, backdrop=None, area=None, whole=None,
                  missing='', mapping=None, where='', note='', editable=False, mapping_kind=None, mapping_note='',
                  scaled=False, words=None, words_editable=False, words_note='', words_alert='', reading=False,
                  reading_failed=''):
        """``part`` (None: none chosen) among ``under`` (every part under the click). ``texels``: its area of its
        texture as drawn; a lettering part's ``text``, ``band`` (its caption's picture as it will be), ``backdrop``,
        ``area`` / ``whole`` (its text area, its band's size), ``missing`` (characters a font writes); ``mapping``:
        its numbers ({'uv': 4, 'screen': 4}), ``mapping_kind`` 'sprite' (Red / Green layout: texture and screen areas),
        'code' (KOC II: strip and screen x / width) or None (shown, not changed); ``editable``: its text can be
        written; a run-time line's ``words`` (the text file's row, drafts in), ``words_editable``, ``words_note``
        (the row, its rule) and ``words_alert`` (what cannot be stored or drawn); ``reading``: a lettering part whose
        text cannot be written yet (the game's lettering being read: a toast says so — the user, 2026-10-30: "Keep
        this as a toast in the bottom right"), its text frame shown; ``reading_failed``: why it could not be read."""
        self.part = part
        self.stack.blockSignals(True)
        self.stack.clear()
        for item in under:
            entry = QListWidgetItem(f'{part_title(item)}   ·   {part_kind(item)}')
            entry.setToolTip(part_tip(item))
            icon = self.host.part_icon(item)
            if icon is not None:
                entry.setIcon(QIcon(QPixmap.fromImage(pil_to_qimage(icon))))
            self.stack.addItem(entry)
        self.under = list(under)
        if part is not None and under:
            self.stack.setCurrentRow(next((n for n, p in enumerate(under) if p.key == part.key), 0))
        self.stack.blockSignals(False)
        for alert in (self.unwritten, self.words_alert):
            alert.hide()
        if part is None:
            self.title.setText('No Part Chosen', 'Click a part of the screen to see it here and edit it')
            self.where.setText('')
            self.sheet_button.setEnabled(False)
            self.choose_button.setEnabled(False)
            self.pages.setCurrentWidget(self.blank)
            self._show_mapping(None, None, '', False)
            return
        # (what it is and how the game draws it: on the hover, no line under it)
        self.title.setText(part_title(part), '\n'.join(t for t in (part_tip(part), note) if t))
        self.where.setText(where, '\n'.join(t for t in (where, note) if t))
        sheet = part.texture is not None and part.kind != 'movie'
        self.sheet_button.setEnabled(sheet)
        self.choose_button.setEnabled(sheet and self.host.can_choose_from_sheet(part))
        if part.kind == 'text' and (editable or reading):
            self.pages.setCurrentWidget(self.text_page)
            self.edit.setReadOnly(not editable)
            for spin in self.area.values():
                spin.setEnabled(editable)
            self.area_reset.setEnabled(editable)
            if self.edit.text() != (text or '') and not self.edit.hasFocus():
                self.edit.setText(text or '')
            if band is not None:
                self.preview.set_image(band, band.size)
            elif texels is not None:            # (not written yet: the game's picture of it)
                self.preview.set_image(texels, texels.size)
            if reading_failed:
                self.unwritten.setText(reading_failed)
                self.unwritten.show()
            self.preview.set_under(backdrop, area)
            if area is not None and whole is not None:
                for key, value, top in (('left', area[0], whole[0]), ('top', area[1], whole[1]),
                                        ('width', area[2] - area[0], whole[0]), ('height', area[3] - area[1], whole[1])):
                    spin = self.area[key]
                    spin.blockSignals(True)
                    spin.setRange(0 if key in ('left', 'top') else 1, top)
                    spin.setValue(value)
                    spin.blockSignals(False)
            if missing:
                self.unwritten.setText(f'The game has no drawing of {" ".join(missing)} in this lettering: '
                                       f'{"they are" if len(missing) > 1 else "it is"} written with a font instead.')
                self.unwritten.show()
        elif part.kind == 'font' and words is not None:
            self.pages.setCurrentWidget(self.words_page)
            if self.words.text() != words and not self.words.hasFocus():
                self.words.setText(words)
            self.words.setReadOnly(not words_editable)
            self.words.setToolTip('\n'.join(t for t in (self.words_tip, words_note) if t))
            self.words_picture.set_image(texels)
            if words_alert:
                self.words_alert.text.setText(words_alert.replace('\n', '  '), words_alert)    # (one line, all of
                #                                                                                 it on the hover)
                self.words_alert.show()
        elif texels is not None or part.kind in ('picture', 'text', 'movie'):
            self.pages.setCurrentWidget(self.picture_page)
            self.picture.set_image(texels)
        else:
            self.pages.setCurrentWidget(self.blank)
        self._show_mapping(mapping, mapping_kind, mapping_note, scaled)

    def _show_mapping(self, mapping, kind, note, scaled):
        """The mapping frame (always shown): the part's numbers — blank where it has none —, changed only where the
        tool can change them; how the game sets them on the hover."""
        names = {'sprite': ('Texture Area', 'Screen Area'), 'code': ('Strip', 'Screen X / Width')}.get(
            kind, ('Texture Area', 'Screen Area'))
        for key, name in zip(('uv', 'screen'), names):
            self.mapping_names[key].setText(name)
            self.mapping_names[key].setToolTip(note)
            values = tuple(mapping[key]) if mapping else ()
            for n, spin in enumerate(self.mapping[key]):
                spin.blockSignals(True)
                spin.setValue(round(values[n]) if n < len(values) else spin.minimum())
                spin.setEnabled(kind is not None and n < len(values))
                spin.setToolTip(note)
                spin.blockSignals(False)
        self.mapping_reset.setEnabled(kind is not None)
        self.scaled.setVisible(bool(scaled))

    def chosen_area(self):
        a = self.area
        return (a['left'].value(), a['top'].value(), a['left'].value() + a['width'].value(),
                a['top'].value() + a['height'].value())

    def chosen_mapping(self):
        return {key: [spin.value() for spin in boxes if spin.isEnabled()] for key, boxes in self.mapping.items()}

    def _area_reset(self):
        self.host.screen_area_reset()

    def _picked(self, row):
        if 0 <= row < len(self.under):
            self.host.screen_part_picked(self.under[row])


class ScreenTextHost:
    """The Game Text page's share of its screens (with OptionTextHost's captions: a lettering part is one)."""

    def _build_screen_text(self):
        self.part_frame = PartEditor(self)
        self.part_frame.hide()
        self._screen_textures = {}          # (archive, entry, index) -> the project's picture of it (drafts not in)
        self.picture_drafts = {}            # (entry, box) -> a picture part drawn anew: not applied
        self.sprite_drafts = {}             # (layout, offset) -> (part, uv, screen): a layout sprite moved, not applied

    def on_project_opened(self):
        self._screen_textures = {}
        self.picture_drafts, self.sprite_drafts = {}, {}
        super().on_project_opened()

    def _commit(self, edits, files):
        self._screen_textures = {}          # (the project's textures as they now are: read again)
        super()._commit(edits, files)

    def load_captions(self):
        self._screen_textures = {}          # (the project read again — after an Apply: its textures and layouts)
        super().load_captions()
        for widget in self.sections.values():
            if isinstance(widget, ScreensPanel):
                self.render_screen(widget)

    def discard_captions(self):
        changed = bool(self.picture_drafts or self.sprite_drafts)
        self.picture_drafts, self.sprite_drafts = {}, {}
        super().discard_captions()
        if changed:
            self._captions_changed()

    # ----------------------------------------------------------- the screens
    def screen_serial(self):
        model = getattr(self, 'model', None)
        return model.assets.profile if model is not None else None

    def screen_modes(self):
        from koctool.model import game_screens
        serial = self.screen_serial()
        return game_screens.modes(serial) if serial else ()

    def screens_of(self, mode):
        from koctool.model import game_screens
        return tuple(s for s in game_screens.screens(self.screen_serial()) if s.mode == mode)

    def _screen_panel(self):
        widget = self.sections.get(self.section) if getattr(self, 'section', None) else None
        return widget if isinstance(widget, ScreensPanel) else None

    def screen_chosen(self, panel, screen):
        panel.shown = screen
        panel.part, panel.under = None, []
        panel.state, panel.entry, panel.kept, panel.rows = '', '', {}, {}
        panel.history = [(screen, '')] if screen is not None else []
        self.render_screen(panel)
        if panel is self._screen_panel():
            self._screen_header(panel)
            self.screen_side()

    def _screen_header(self, panel):
        screen = panel.current_screen()
        chosen = ''
        if screen is not None and getattr(panel, 'entry', ''):  # (the entry chosen: the game's cursor there)
            chosen = f'  ·  {panel.entry}'
        elif screen is not None and screen.state:
            lit = self._lit_entry(screen)
            chosen = f'  ·  {lit.text}' if lit is not None else f'  ·  {screen.state}'
        title = screen.label() if screen else self.section_title()
        if screen is not None and screen.runtime and (screen.page or (1,))[0] == 1:
            from koctool.model import game_screens      # (a screen's first page: named as its rail entry is — two
            base = screen.key.rsplit('.', 1)[0]         # SELECT WRESTLERs · 1 / · 2, not by a wrestler's name
            title = next((label for page, label, _ in game_screens.rail_entries(self.screen_serial(), panel.mode)
                          if page.key.rsplit('.', 1)[0] == base), title)    # one draws and the other doesn't)
        self.set_header(title,
                        f'{self.section_title()}  ·  {screen.tip()}{chosen}' if screen else '')

    @staticmethod
    def _brightness(part):
        return sum(part.colours[0][:3])

    def _lit_entry(self, screen):
        """The list entry the game's cursor is on in ``screen``'s state: the brightest lettering of the list (the
        game lights the chosen row and dims the rest), or None."""
        from koctool.model.game_screens import shown
        rows = [p for p in screen.parts if p.kind == 'text' and p.text and shown(p) and 64 <= p.screen[1] < 400]
        return max(rows, key=self._brightness) if rows else None

    def _drafted_screen(self, screen):
        """``screen`` with its layout sprites as the project has them and as drafted (moved parts drawn where they
        now go)."""
        from dataclasses import replace
        parts = []
        for part in screen.parts:
            if part.kind == 'font':     # (a run-time line: its words as the project has them, drafted or applied)
                words = self._screen_words(part)
                parts.append(self._placed(part, words) if words is not None and words != part.text else part)
                continue
            if part.kind == 'picture' and (logo := self._promotion_logo(screen, part)) is not None:
                parts.append(logo)
                continue
            if part.coded:              # (drawn as the game's code sets it while it runs, whatever the layout says)
                parts.append(part)
                continue
            drafted = self.sprite_drafts.get(tuple(part.layout[:2])) if part.layout else None
            if drafted:
                parts.append(replace(part, uv=tuple(drafted[1]), screen=tuple(drafted[2])))
            elif part.layout and self._sprite_changed(part):
                from koctool.model.game_screens import sprite_areas
                uv, where = sprite_areas(self._layout_bytes(part.layout[0]), part)
                parts.append(replace(part, uv=uv if part.uv is not None else None, screen=where))
            else:
                parts.append(part)
        return replace(screen, parts=tuple(parts))

    def _placed(self, part, words):
        """A run-time line with other words, where the game would put them: moved as its print's width moves it (its
        ``align``, read from the game's own placements — a name right-aligned to its panel, a list's name centred on
        its bar), else where it was."""
        from dataclasses import replace
        font = self._game_font() if part.align and part.uv else None
        if font is None:
            return replace(part, text=words)
        proportional = bool((tuple(part.line or ()) + (0, 0, 0, 1))[3])

        def width(text):
            return max((sum(font.metric(c, proportional)[1] for c in line) for line in text.split('\n')), default=0)
        rule, anchor = part.align[:2]
        if len(part.align) >= 6 and sum(font.metric(c, False)[1] for c in words) >= part.align[4]:
            anchor += part.align[5]     # (the game's code moves a wide one along: its fixed-width estimate this
            #                             much or more — SELECT WRESTLER's long special moves, 600 → 620)
        x0, y0, x1, y1 = part.screen
        scale = (x1 - x0) / max(1e-6, abs(part.uv[2] - part.uv[0]))
        if rule == 'right':
            left = anchor - width(words) * scale
        elif rule == 'centre':
            left = anchor - width(words) * scale / 2
        else:
            left = x0
        return replace(part, text=words, screen=(left, y0, left + (x1 - x0), y1))

    def _promotion_logo(self, screen, part):
        """A KOC II logo picture drawn as the promotion the screen names has it (the user, 2026-10-30: "Promotion
        logos to update here"): SELECT WRESTLER reads the promotion's logo from the disc as the promotion changes
        (0x701 + its logo, one file: 00173EC8) — a read the capture's emulator does not run, so every promotion's
        state holds the first's. ``part`` with the project's logo of the promotion whose name line the screen draws
        (the promotions table, Text Files file 2001: its logo at +37), else None (not a logo, no promotion named)."""
        if part.texture is None or self.screen_serial() != 'SLPM_656.02':
            return None
        try:
            if ('logos',) not in self._screen_textures:
                from koctool.model.promotion_logos import logo_bank
                bank = logo_bank(self.model.assets.text)
                self._screen_textures[('logos',)] = (bank, {number - 1 for number in bank.numbers},
                                                     bytes(self.model.assets.text.read(2001)))
            bank, singles, table = self._screen_textures[('logos',)]
        except Exception:
            return None
        if part.texture[1] not in singles:
            return None
        line = next((p for p in screen.parts if p.kind == 'font' and len(p.source or ()) > 2
                     and p.source[0] == 'file' and int(p.source[1]) == 2000), None)
        if line is None:
            return None
        at = 16 + (int(line.source[2]) - 16) // 40 * 40 + 37
        if not 16 <= at < len(table) or table[at] >= bank.count:
            return None
        from dataclasses import replace
        entry = bank.numbers[table[at]] - 1
        return part if entry == part.texture[1] else replace(part, texture=(part.texture[0], entry, *part.texture[2:]))

    def _layout_bytes(self, entry, disc=False):
        """A Red / Green screen layout as the project (or the disc) has it."""
        key = ('layout', entry, disc)
        if key not in self._screen_textures:
            from koctool.archive.file_types import decoded_entry
            text = self.model.assets.text
            self._screen_textures[key] = bytes(decoded_entry(text.original_document, entry)) if disc else \
                bytes(text.read(entry + 1))
        return self._screen_textures[key]

    def _sprite_changed(self, part):
        """Whether the project's layout gives ``part``'s sprite other vertices than the disc's."""
        _, offset, _, _ = part.layout
        project, disc = self._layout_bytes(part.layout[0]), self._layout_bytes(part.layout[0], disc=True)
        return project[offset:offset + 128] != disc[offset:offset + 128]

    def _picture_changed(self, part):
        """Whether the project's texture shows ``part``'s area otherwise than the disc's."""
        box = self._part_box(part)
        if box is None:
            return False
        key = ('changed', part.texture[1], box)
        if key not in self._screen_textures:
            from koctool.model.referee_art import same_picture
            project, disc = self._project_texture(part.texture[1]), self._disc_texture(part.texture[1])
            self._screen_textures[key] = (project is not None and disc is not None and project is not disc and
                                          not same_picture(project.crop(box), disc.crop(box)))
        return self._screen_textures[key]

    def _disc_texture(self, entry):
        """A texture's picture as the disc has it (the project's own object while the project has not changed it)."""
        key = ('disc', entry)
        if key not in self._screen_textures:
            from koctool.archive.file_types import decoded_entry
            from koctool.model.game_screens import picture_of
            text = self.model.assets.text
            try:
                disc = bytes(decoded_entry(text.original_document, entry))
                self._screen_textures[key] = self._project_texture(entry) if disc == bytes(text.read(entry + 1)) \
                    else picture_of(disc)
            except Exception:
                self._screen_textures[key] = None
        return self._screen_textures[key]

    def _movie_frame(self, name, index):
        """A frame of the menu movie the game plays behind a screen (model.game_movie), from the project's disc."""
        key = ('movie', name, index)
        if key not in self._screen_textures:
            from koctool.model import game_movie
            try:
                self._screen_textures[key] = game_movie.frame(self.session.current_iso_path, name, index)
            except Exception:
                self._screen_textures[key] = None
        return self._screen_textures[key]

    def _pool_offsets(self, catalogue, number):
        """(header, {offset in the pool: string index}) of a pointer-table text pool — Red / Green's shared menu
        text (the disc's table in the file after it: the project's pool is rebuilt with its table, so an edited
        string moves), KOC II's 1442 / 1444 / 1446 — or None for another file."""
        pools = (1442, 1444, 1446) if catalogue.modern else (getattr(catalogue, 'pool_file', None),)
        if number not in pools:
            return None
        key = ('pool', number)
        if key not in self._screen_textures:
            import struct
            from koctool.archive.file_types import decoded_entry
            header = 0 if catalogue.modern else 16
            try:
                table = bytes(decoded_entry(self.model.assets.text.original_document, number))
                found = {header + struct.unpack_from('<I', table, header + i * 4)[0]: i
                         for i in range((len(table) - header) // 4)}
            except Exception:
                found = {}
            self._screen_textures[key] = (header, found)
        return self._screen_textures[key]

    def _pool_start(self, number, offsets, offset):
        """Where the pool string a line is printed from inside of begins (a message's later line, printed by itself:
        KOC II's memory card messages), else None."""
        import bisect
        from koctool.archive.file_types import decoded_entry
        starts = sorted(offsets)
        at = bisect.bisect_right(starts, offset) - 1
        if at < 0:
            return None
        try:
            data = bytes(decoded_entry(self.model.assets.text.original_document, number - 1))
        except Exception:
            return None
        start = starts[at]
        return start if offset < len(data) and b'\0' not in data[start:offset] else None

    def _screen_ref(self, part):
        """The text row a line the game writes with its font comes from — the entry and offset the capture names: a
        string of the shared menu text's pool (as Menu Text and Text Files edit it), else a Text Files row found
        among the disc's rows (an edit may move the project's) — or None (not a row the tool lists)."""
        source = part.source or ()
        catalogue = getattr(self, 'catalogue', None)
        if len(source) == 4 and source[0] == 'field' and catalogue is not None:
            from koctool.model.record_bits import text_field   # (a string in a record's own room: a wrestler's name,
            return text_field(int(source[1]) + 1, int(source[2]), int(source[3]))  # its full size, not the row's)
        if len(source) == 2 and source[0] == 'exe':             # (a string of the executable printed as it is —
            return self._exe_string(int(source[1]), part.text)   # ＮＯ　ＤＡＴＡ — its bytes there checked)
        if len(source) < 3 or source[0] not in ('file', 'indexed') or catalogue is None:
            return None
        key = ('ref', source[0], int(source[1]), int(source[2]))
        if key not in self._screen_textures:    # (kept once found: the rows are read again before indexing is done)
            from koctool.model.edit_text_catalogue import TextRef
            number, offset = key[2] + 1, key[3]
            found = None
            if source[0] == 'indexed':      # (KOC II: a string of a menu-text pool, named by its index)
                number, index = key[2], key[3]
                pool = self._pool_offsets(catalogue, number)
                if pool is not None and index in pool[1].values():
                    found = TextRef('indexed', number, index, pool[0])
            elif (pool := self._pool_offsets(catalogue, number)) is not None:
                header, offsets = pool
                start = offset if offset in offsets else self._pool_start(number, offsets, offset)
                if start is not None:
                    found = TextRef('indexed', number, offsets[start], header)
            elif hasattr(catalogue, 'records'):
                try:
                    rows = catalogue.records(number, True)[1]
                    row = next((r for r in rows if r['offset'] == offset), None) or \
                        next((r for r in rows if r['offset'] < offset < r['offset'] + r['length']), None)
                except Exception:
                    row = None
                if row is not None:
                    found = TextRef('archive_text', number, row['index'])
            if found is None:
                return None
            self._screen_textures[key] = found
        return self._screen_textures[key]

    def _piece_refs(self, part):
        """A composed line's pieces (``Part.pieces``: a wrestler's name, first · separator · second): [(its text as
        drawn, the row it is — None: the game's own separator)]."""
        from dataclasses import replace
        return [(text, self._screen_ref(replace(part, text=text, source=source, pieces=None)) if source else None)
                for text, source in part.pieces]

    def _number_refs(self, part):
        """A numbers line's (format as the project has it, [(name, its record bits' ref, what the game adds)])
        (``Part.numbers``: a wrestler's height and weight, birthday — record_bits)."""
        from koctool.model.record_bits import field
        form, _, fields = part.numbers
        ref = self._format_ref(part)
        if ref is not None:
            try:
                form = self.book.value(ref).rstrip('\n')   # (the line's end the string holds: not drawn here)
            except Exception:
                pass
        found = []
        for name, source, bit, width, added in fields:
            ref = self._number_ref(source, bit, width)
            if ref is None and source and source[0] == 'exe':
                added = source[4]       # (set while the game runs: drawn as printed)
            found.append((name, ref, int(added)))
        return form, found

    def _number_ref(self, source, bit, width):
        """A numbers line's field as a ref: a record's packed bits (('file', entry, the word), bit, width), a number
        kept as it is in the executable's data (('exe', address, bytes, signed, the value printed): the disc's
        executable must hold that value there — else it is set while the game runs) — or None (the player's own
        value, drawn as captured: ``added`` holds it)."""
        from koctool.model.record_bits import field, exe_number, read_exe_number
        if not source:
            return None
        if source[0] != 'exe':
            return field(int(source[1]) + 1, int(source[2]), int(bit), int(width))
        key = ('exe number', tuple(source))
        if key not in self._screen_textures:
            found = None
            try:
                from koctool.model.edit_text_catalogue import executable_offset
                exe = getattr(self.catalogue.assets, 'original_executable', None) or self.catalogue.assets.executable
                ref = exe_number(executable_offset(exe, int(source[1]), int(source[2])), int(source[2]),
                                 bool(source[3]))
                found = ref if read_exe_number(exe, ref) == int(source[4]) else None
            except (ValueError, AttributeError, IndexError):
                found = None
            self._screen_textures[key] = found
        return self._screen_textures[key]

    def _format_ref(self, part):
        """A numbers line's format as a string of the game's executable (``Part.numbers``' source: ('exe', its EE
        address)) — its bytes checked to be the format there, its room the string and the zeros after it to the next
        word — else None (shown as the game's, not written)."""
        form, source, _ = part.numbers
        if not source:
            return None
        if source[0] == 'exe':
            return self._exe_string(int(source[1]), form)
        from dataclasses import replace         # (a format of the game's text files: the title match's
        return self._screen_ref(replace(part, text=form, source=tuple(source), numbers=None))   # 防衛回数　%d回)

    def _exe_string(self, address, text):
        """A string of the game's executable at EE ``address`` that is ``text`` — its bytes and a NUL there on the
        disc's executable — as a fixed-size Text ref, its room the string and the zeros after it to the next word;
        else None (the name-composing buffer 0032FF38 and the like: filled while the game runs)."""
        if getattr(self, 'catalogue', None) is None or not text:
            return None
        key = ('exe string', address, text)
        if key not in self._screen_textures:
            from koctool.model.edit_text_catalogue import TextRef, executable_offset
            found = None
            try:
                exe = getattr(self.catalogue.assets, 'original_executable', None) or self.catalogue.assets.executable
                raw = text.encode('cp932')
                at = executable_offset(exe, address, len(raw) + 1)
                stored = exe[at:at + len(raw) + 2]
                ended = stored == raw + b'\n\0'     # (printed with the line's end the string holds: a format
                if stored[:len(raw) + 1] == raw + b'\0' or ended:   # '%dｃｍ　%dｋｇ\n' — kept when written)
                    size = len(raw) + 1 + ended
                    while (at + size) % 4 and at + size < len(exe) and exe[at + size] == 0:
                        size += 1
                    found = TextRef('exe', 0, at, size)
                elif stored[:len(raw)] == raw:      # (characters inside a table, no end of their own — the name
                    from koctool.model.record_bits import exe_chars    # entry's: 2 bytes each — as many bytes)
                    found = exe_chars(at, len(raw))
            except (ValueError, UnicodeError, AttributeError):
                found = None
            self._screen_textures[key] = found
        return self._screen_textures[key]

    def _compound_words(self, part):
        """A composed or numbers line's words as the project has its fields (drafts in); None: as captured."""
        try:
            if part.pieces:
                return ''.join(text if ref is None else self.book.value(ref) or ''
                               for text, ref in self._piece_refs(part))
            form, refs = self._number_refs(part)
            return (form % tuple(int(self.book.value(ref)) + added if ref is not None else added
                                 for _, ref, added in refs)).translate(_WIDE)
        except Exception:
            return None

    def _screen_words(self, part):
        """The words of a line the game writes with its font, as the project has them: its Text Files row (drafted
        or applied), else the project's bytes at the entry and offset the capture names; None: as captured."""
        if part.pieces or part.numbers:
            return self._compound_words(part)
        ref = self._screen_ref(part)
        if ref is not None:
            try:
                return self._row_piece(part, ref, self.book.value(ref))
            except Exception:
                pass
        source = part.source or ()
        if len(source) < 3 or source[0] != 'file':
            return None
        key = ('words', source[1], source[2])
        if key not in self._screen_textures:
            found = None
            try:
                data = bytes(self.model.assets.text.read(int(source[1]) + 1))
                start = int(source[2])
                end = data.index(b'\0', start)
                found = data[start:end].decode('cp932', errors='replace')
            except Exception:
                found = None
            self._screen_textures[key] = found
        return self._screen_textures[key]

    def _row_piece(self, part, ref, words):
        """What a line shows of its row's ``words``: the row — or, a line the game prints in pieces from one row (a
        phrase in 「」 a print of its own, lit: the Dojo master's トレーナーの · 「山本　小鉄」 · だ！), the piece where the
        captured one stood, of the row as it is now."""
        disc = (self.book.original(ref) or '').rstrip('\n')
        if not part.text or part.text == disc:
            return words.rstrip('\n') if isinstance(words, str) else words  # (the line's end its string holds:
            #                                                                   not drawn)
        line = self._row_line(part, ref)
        if line is None:                # (neither its row, a line of it nor a piece the printer makes of it: a
            cut = self._row_slice(part, ref)    # character of a table's row — the name entry's grid —, else a print
            if cut is None:                     # caught part-way, 「には」 of the Dojo's row —: drawn as captured)
                return None
            raw = (words or '').encode('cp932', errors='replace')
            return raw[cut[0]:cut[0] + cut[1]].decode('cp932', errors='replace')
        old = disc.split('\n')[line]
        lines = (words or '').rstrip('\n').split('\n')
        new = lines[line] if line < len(lines) else ''
        if part.text == old:            # (a message's line printed by itself)
            return new
        pieces, now = _pieces(old), _pieces(new)
        at = pieces.index(part.text)
        return now[at] if at < len(now) else ''

    def _row_slice(self, part, ref):
        """(byte offset, byte length) of a line the game prints from inside a row of a table — one character of the
        name entry's grid, its source the character's own byte in the row (07DF + 0x10 + 2 × column) — or None."""
        source = part.source or ()
        if ref.kind != 'archive_text' or len(source) < 3 or source[0] != 'file' or not part.text:
            return None
        try:
            row = self.catalogue.records(ref.file, True)[1][ref.index]
            disc = (self.book.original(ref) or '').encode('cp932')
            want = part.text.encode('cp932')
        except Exception:
            return None
        at = int(source[2]) - row['offset']
        return (at, len(want)) if 0 <= at and disc[at:at + len(want)] == want and len(want) < len(disc) else None

    def _row_line(self, part, ref):
        """Which of its row's lines a line the game prints holds (0 for a row of one), the disc's row: the line it is,
        or the line it is a piece of — None if it is neither."""
        lines = (self.book.original(ref) or '').rstrip('\n').split('\n')
        return next((n for n, line in enumerate(lines) if part.text == line or part.text in _pieces(line)), None)

    def _row_lines(self, part, ref):
        """(the line it is, how many) of a line the game prints by itself from a row of several (a memory card
        message: each of its lines a print of its own), else None (a row of one line: the row is what is written)."""
        disc = (self.book.original(ref) or '').rstrip('\n')
        line = self._row_line(part, ref) if '\n' in disc else None
        return None if line is None else (line, disc.count('\n') + 1)

    def _game_font(self):
        """The game's run-time font as the project has it (its lines drawn as the game writes them)."""
        key = ('font',)
        if key not in self._screen_textures:
            from koctool.model.game_font import GameFont
            try:
                self._screen_textures[key] = GameFont.read(self.model.assets.text)
            except Exception:
                self._screen_textures[key] = None
        return self._screen_textures[key]

    def render_screen(self, panel):
        """``panel``'s screen drawn with the project's textures, the drafts in."""
        from koctool.model import game_screens
        screen = panel.current_screen()
        panel.refresh_pad()
        if screen is None or self.model is None:
            panel.view.set_screen(None, None)
            return
        if self.captions is None:
            self._read_captions()               # (the lettering read: its parts are captions; drawn again then)
        shown = self._drafted_screen(screen)    # (its run-time lines' words in already: a piece of a row looked up
        picture = game_screens.render(shown, self._screen_texture, font=self._game_font())  # once, not twice)
        states = {part.key: self._part_state(part) for part in shown.parts}
        panel.view.set_screen(shown, picture, states)
        if panel.part is not None:
            panel.part = next((p for p in shown.parts if p.key == panel.part.key), panel.part)
            panel.view.select(panel.part)

    def _part_state(self, part):
        """'changed' (drafted), 'applied' (the project's is not the disc's) or ''."""
        if part.kind == 'font':         # (its words: the row drafted, or the project's not the disc's)
            return {'draft': 'changed', 'modified': 'applied'}.get(self.book.status(self._screen_ref(part)), '')
        if part.layout and tuple(part.layout[:2]) in self.sprite_drafts:
            return 'changed'
        box = self._part_box(part)
        if box is not None and (part.texture[1], box) in self.picture_drafts:
            return 'changed'
        if part.caption is not None and self.captions is not None and self.captions.crop(*part.caption):
            return self._caption_state(part.caption)
        if (part.layout and self._sprite_changed(part)) or (part.kind == 'picture' and self._picture_changed(part)):
            return 'applied'
        return ''

    def _part_box(self, part):
        """A part's area of its texture (whole texels, left / top first), or None."""
        if part.texture is None or part.uv is None:
            return None
        u0, v0, u1, v1 = part.uv
        return (int(min(u0, u1)), int(min(v0, v1)), int(round(max(u0, u1))), int(round(max(v0, v1))))

    def _project_texture(self, entry, index=0):
        """A texture's picture as the project has it (no drafts), or None for one the tool cannot read."""
        archive = self.model.assets.text.archive
        key = (archive, entry, index)
        if key not in self._screen_textures:
            picture = None
            try:
                payload = bytes(self.model.assets.text.read(entry + 1))
                if index:
                    from koctool.archive.catalog import classify
                    from koctool.viewers.ArchivePreview import decode_pictures
                    decoded = decode_pictures(payload, classify(payload, alignment=128))
                    picture = decoded[index]['pil_image'].convert('RGBA') if index < len(decoded) else None
                else:
                    from koctool.model.game_screens import picture_of
                    picture = picture_of(payload)
            except Exception:
                picture = None
            self._screen_textures[key] = picture
        return self._screen_textures[key]

    def _screen_texture(self, key):
        """The picture of a screen's texture (archive, entry[, index]) as the project has it, its captions and
        pictures as drafted; None for one the tool cannot read."""
        archive, entry = key[0], key[1]
        index = key[2] if len(key) > 2 else 0
        if archive == 'MOVIE':                  # (a frame of the menu movie behind the screen)
            return self._movie_frame(entry, index)
        if archive != getattr(self.model.assets.text, 'archive', None):
            return None                         # (only the text archive's textures for now)
        picture = self._project_texture(entry, index)
        if picture is None or index:
            return picture
        drafted = [(crop.box, drawn) for slot, (_, drawn) in self.caption_drafts.items()
                   for crop in [self.captions.crop(*slot) if self.captions is not None else None]
                   if crop is not None and crop.entry == entry and drawn is not None]
        drafted += [(box, drawn) for (e, box), drawn in self.picture_drafts.items() if e == entry]
        if drafted:
            picture = picture.copy()
            for box, drawn in drafted:
                picture.paste(drawn, box[:2])
        return picture

    def part_icon(self, part):
        """A part's texels as an icon for the parts list (72 × 24), or None."""
        texels = self._part_texels(part)
        if texels is None:
            return None
        from PIL import Image
        icon = Image.new('RGBA', (72, 24), (20, 22, 28, 255))
        texels = texels.copy()
        texels.thumbnail((72, 24))
        icon.alpha_composite(texels.convert('RGBA'), ((72 - texels.width) // 2, (24 - texels.height) // 2))
        return icon

    def _part_texels(self, part):
        box = self._part_box(part)
        if box is None:
            return None
        sheet = self._screen_texture(part.texture)
        if sheet is None or box[2] <= box[0] or box[3] <= box[1]:
            return None
        return sheet.crop(box)

    # ------------------------------------------------------------ a part
    def screen_part_chosen(self, panel, part, under=None):
        """A part clicked on the render: shown in the frame beside it; a list entry also chosen as the game chooses
        it — the page drawn in the state where the game's cursor is on that entry (its text lit, the highlight bar
        under it, the helper line its own; a list scrolled as the game scrolls it; the page the capture made of
        that place of the cursor chosen in the rail) — as KOC II's MODE SELECT does (the user, 2026-10-27: "I want
        screens to work exactly like the KOC2 Main Menu with the mouse clicks")."""
        from koctool.model import game_screens
        panel.part, panel.under = part, list(under or [part])
        page = panel.page_screen()
        shown = panel.view.screen
        button = game_screens.button_of(shown, part) if shown is not None and page is not None and page.runtime \
            else None
        if button is not None:          # (an arrow, L1 / R1, a legend: the game's button pressed)
            self.screen_press(panel, button, keep=part)
            return
        found = game_screens.cursor_place(page, part, panel.state, panel.mode_pages()) \
            if page is not None and page.runtime else None
        if found is not None:
            target, state = found
            if target is not page:      # (another page of the list: shown, kept in this state)
                panel.show_page(target)
                panel.kept = {}
            elif state in panel.kept:   # (a row an arrow changed: drawn with its value again)
                state = panel.kept[state]
            panel.state = state
            panel.history = panel.history[-24:] + [(target, state)]
            panel.entry = part.text or part.english or ''
            self.render_screen(panel)
            now = panel.view.screen     # (the entry as drawn now — its list may have scrolled: its words nearest)
            if now is not None:
                same = [p for p in now.parts if p.kind == part.kind and p.text == part.text
                        and abs(p.screen[0] - part.screen[0]) <= 4 and game_screens.shown(p)]
                if same:
                    chosen = min(same, key=lambda p: abs(p.screen[1] - part.screen[1]) + (p.key != part.key))
                    x, y = (chosen.screen[0] + chosen.screen[2]) / 2, (chosen.screen[1] + chosen.screen[3]) / 2
                    panel.part, panel.under = chosen, game_screens.parts_at(now, x, y) or [chosen]
                    panel.view.select(chosen)
                else:
                    panel.under = [p for p in now.parts if any(p.key == u.key for u in panel.under)] or [part]
            self._screen_header(panel)
        self.screen_side()

    def screen_part_activated(self, panel, part):
        """An entry double-clicked: the game's cursor on it (the first click), then ○ pressed — the list it opens, the
        page it leads to — as the game does (the user, 2026-10-27: "ALL to be functional on click")."""
        from koctool.model import game_screens
        page = panel.page_screen()
        if page is None or not page.runtime:
            return
        found = game_screens.cursor_place(page, part, panel.state, panel.mode_pages())
        if found is not None:
            self.screen_part_chosen(panel, part, panel.under)
        self.screen_press(panel, 'confirm')

    def screen_press(self, panel, button, keep=None):
        """The game's ``button`` pressed on the screen shown: the state, page or screen the game goes to as its code
        was captured going there — a page of another of the screen's lists in the rail, another mode's in its
        section —, or a note when the capture does not hold that press yet (the user, 2026-10-27: "Arrows to work
        like arrows changing and updating what's on screen")."""
        from koctool.model import game_screens
        page = panel.page_screen()
        if page is None or not page.runtime:
            return
        keys = (page.keys or {}).get(panel.state) or {}
        target = keys.get(button)
        if target is None and button == 'back' and panel.state:     # (✕ leaves the page wherever its cursor is: as
            target = ((page.keys or {}).get('') or {}).get('back')   # captured from the page at rest)
        if target is None and button == 'wait':     # (a page the game leaves by itself: the boot's logos)
            target = keys.get('auto')
        where = game_screens.resolve(target, page, game_screens.screens(self.screen_serial()))
        name = game_screens.BUTTON_NAMES.get(button, button)
        if where is None:
            if isinstance(target, str) and target.startswith('exit'):
                panel.say(f'{name}: the game leaves the menus here ({target[5:].strip() or "a match"}), which the '
                          f'tool does not show.')
            else:
                panel.say(f'{name}: what the game shows after this press here is not captured yet.')
            if keep is not None:
                self.screen_side()
            return
        import re
        target_page, state = where
        before = panel.current_screen()
        after = target_page.at(state)
        returning = re.fullmatch(r'\w+ from .+', state or '') and target_page is page   # (KOC II: a list's page left)
        compare = None                  # (the list as it was before the value was set: what the press changed on it)
        if button in ('left', 'right'):
            compare = before
        elif button == 'confirm' and returning:
            compare = next((p.at(s) for p, s in reversed(panel.history) if p is not page
                            and p.key.rsplit('.', 1)[0] == page.key.rsplit('.', 1)[0]), None)
        elif button == 'confirm' and game_screens._press_path(panel.state)[0] and target_page is page:
            compare = next((p.at(s) for p, s in reversed(panel.history) if p is page
                            and not game_screens._press_path(s)[0]), None)  # (Red / Green: a list opened over it)
        if compare is not None:         # (a value set: kept on its row from now on)
            changes = game_screens.changed_rows(compare.parts, after.parts)
            if changes:
                panel.rows.update(changes)
        if button in ('confirm', 'back') and returning:
            parent = next(((p, s) for p, s in reversed(panel.history) if p is not page
                           and p.key.rsplit('.', 1)[0] == page.key.rsplit('.', 1)[0]), None)
            if parent is not None:      # (a list's own page left: back on the list it was opened from, as the
                target_page, state = parent     # game's own capture shows it — the value chosen kept on its row)
        self.screen_go(panel, target_page, state, keep=keep, button=button)

    def screen_card(self, panel, index):
        """Another memory card in slot 1 (the pad's chooser, ``index`` 0: none): the dialog from its start with that
        card, as the game's card check was captured with each — the slot empty at rest, each card a state of its own."""
        page = panel.page_screen()
        cards = panel.cards()
        if page is None or not page.runtime:
            return
        state = ((page.keys or {}).get('') or {}).get(cards[index - 1], '') if 0 < index <= len(cards) else ''
        self.screen_go(panel, page, state)

    def screen_go(self, panel, target, state, keep=None, button=None):
        """Page ``target`` in ``state`` shown: on ``panel`` (another of its pages chosen in the rail), or in the section
        of ``target``'s mode; the part ``keep`` (the arrow pressed) kept chosen where it is still drawn. A value an
        arrow (← / →) set on the cursor's row is kept as the cursor moves on, and drawn again when it comes back."""
        from koctool.model import game_screens
        if target is panel.page_screen() and target.mode == panel.mode:
            place, values = game_screens.value_path(state)
            if button in ('left', 'right') and values:
                panel.kept[place] = state
            elif button in ('left', 'right'):   # (the arrow back on the row's first value: SELECT WRESTLER's → from
                panel.kept.pop(state, None)     # its last promotion, round to its first)
            elif not values and state in panel.kept:
                state = panel.kept[state]
        else:
            panel.kept = {}
        rows, history = panel.rows, panel.history
        same_screen = panel.page_screen() is not None and \
            target.key.rsplit('.', 1)[0] == panel.page_screen().key.rsplit('.', 1)[0]
        if target.mode != panel.mode:
            self.show_section(SCREEN_SECTION + target.mode)
            panel = self.sections.get(SCREEN_SECTION + target.mode)
            if not isinstance(panel, ScreensPanel):
                return
        if target is not panel.page_screen():
            if target not in panel.mode_pages():
                return
            panel.show_page(target)
            panel.part, panel.under = None, []
        panel.rows = rows if same_screen else {}        # (the values set stay with their screen; another screen
        panel.history = (history if same_screen else [])[-24:] + [(target, state)]   # starts afresh)
        panel.state, panel.entry = state, ''
        self.render_screen(panel)
        now = panel.view.screen
        if keep is not None and now is not None:
            same = next((p for p in now.parts if p.key == keep.key and abs(p.screen[0] - keep.screen[0]) <= 4
                         and abs(p.screen[1] - keep.screen[1]) <= 4), None)
            panel.part, panel.under = (same, [same]) if same is not None else (None, [])
            panel.view.select(same)
        self._screen_header(panel)
        self.screen_side()

    def screen_part_picked(self, part):
        """One of the parts under the click chosen in the parts list."""
        panel = self._screen_panel()
        if panel is None:
            return
        panel.part = part
        panel.view.select(part)
        self.screen_side()

    def screen_part(self):
        panel = self._screen_panel()
        return panel.part if panel is not None else None

    def _part_crop(self, part):
        slot = part.caption if part is not None else None
        return self.captions.crop(*slot) if slot is not None and self.captions is not None else None

    def _default_area(self, part, crop):
        """Where a lettering part's letters fit: its caption's bar (KOC II's edit screens: caption_mapping), else the
        part's texture area within the caption's band (a Red / Green sprite shows that much of it)."""
        from koctool.model import caption_mapping
        whole = (0, 0, *crop.size)
        screen = caption_mapping.screen_of(crop.group, crop.slot)
        if screen is not None:
            return caption_mapping.area(crop, self.caption_mapping_now(screen, crop.slot)) or whole
        panel=self._screen_panel()
        if panel is not None and panel.shown is not None:
            from koctool.model.caption_bounds import bar_area
            bounded=bar_area(part,crop,panel.shown.parts)
            if bounded is not None:return bounded
        box = self._part_box(part)
        if box is None:
            return whole
        left, top = max(0, box[0] - crop.box[0]), max(0, box[1] - crop.box[1])
        right, bottom = min(crop.size[0], box[2] - crop.box[0]), min(crop.size[1], box[3] - crop.box[1])
        return (left, top, right, bottom) if right > left and bottom > top else whole

    def screen_side(self):
        """The side panel for a screen: the part chosen in its frame — every part under the click, the part's text
        written in place or its picture, its mapping."""
        from koctool.archive.auto_replace import entry_filename
        panel = self._screen_panel()
        part = panel.part if panel is not None else None
        under = panel.under if panel is not None else []
        for widget in (self.caption_card, self.preview_card, self.fields_frame, self.row_caption):
            widget.hide()
        for editor in self._text_editors:
            editor.hide()
        self.part_frame.show()
        self.side_filler.hide()
        if part is None:
            self.part_frame.show_part(None, [])
            return
        where, note = '', part.note or ''
        if part.texture is not None:
            text = self.model.assets.text
            try:
                name = entry_filename(text.original_document, part.texture[1])
            except Exception:
                name = f'entry {part.texture[1]}'
            where = f'{text.archive} · {name} (entry {part.texture[1]})'
        if part.kind == 'movie':        # (the menu movie behind the screen: a frame of it)
            where = f'\\DATA\\{part.texture[1]} on the disc, frame {part.texture[2]}' if part.texture else ''
        words = {}
        if part.kind == 'font':         # (a line the game writes with its font: its words a text file's row)
            source = part.source or ()
            ref = self._screen_ref(part)
            kept = (self._words_row(ref) if ref is not None else
                    f'Text Files entry {source[1]} (at +0x{source[2]:X})' if source and source[0] == 'file' else
                    f'Menu Text string {source[2]} (file {source[1]})' if source and source[0] == 'indexed' else
                    f'the game\'s executable (at {source[1]:08X})' if source and source[0] == 'exe' else
                    'the game\'s text tables')
            note = f'Written by the game with its font while it runs, from {kept}.' + (
                ' Its words are written here: the screen shows them.' if ref is not None and
                ref.kind in ('exe', 'exe_chars') else
                ' Its words are written here or on Text Files: the screen shows them.' if ref is not None else
                ' Its words are not yet a row the tool edits: shown as captured.')
            if part.pieces or part.numbers:
                note = ('Written by the game with its font while it runs, from the wrestler\'s record (the roster, '
                        'Text Files file 2000). Written here, or on the Wrestlers page: the screen shows it.')
            where = where or f'The game\'s run-time font (text buffer {round(part.line[0])} × {round(part.line[1])})' \
                if part.line else where
            words = self._words_options(part, ref)
        if part.animated:
            note = ' '.join(n for n in (note, 'Drawn where it comes to rest: the game moves or switches it.') if n)
        if part.already:
            note = ' '.join(n for n in (note, f'Also edited on {part.already}.') if n)
        crop = self._part_crop(part)
        options = dict(texels=self._part_texels(part), where=where, note=note, **words)
        if part.kind == 'text' and crop is None and self.captions is None:
            self._read_captions()               # (its text frame all the same, written once the lettering is read —
            options['text'] = part.text         # the user, 2026-10-29: "Why has the ability to write text gone???")
            options['reading'] = True           # (the reading's own toast says so: the user, 2026-10-30)
            if self.captions_error:
                options['reading_failed'] = (f'The game\'s lettering could not be read ({self.captions_error}): these '
                                             f'words cannot be written until it is (open the project again to read '
                                             f'it again).')
        elif part.kind == 'text' and crop is None:
            options['note'] = ' '.join(n for n in (note, 'Its lettering is not read yet: its picture can be replaced.')
                                       if n)
        if crop is not None:
            area = self._screen_area(part, crop)
            from koctool.model import caption_mapping
            screen = caption_mapping.screen_of(crop.group, crop.slot)
            band = self._caption_now(part.caption, crop)
            options.update(editable=True, text=self.slot_text(part.caption) or crop.text, band=band,
                           backdrop=caption_mapping.backdrop(crop, self._bars(screen),
                                                             self.caption_mapping_now(screen, crop.slot))
                           if screen else None,
                           area=area, whole=crop.size,
                           missing=self.captions.unwritten(self.slot_text(part.caption) or crop.text, crop))
        options.update(self._screen_mapping(part, crop))
        self.part_frame.show_part(part, under, **options)

    def _words_row(self, ref):
        """A run-time line's text row named: Menu Text's string (the shared pool, Text Files' file too), else its
        Text Files row."""
        item = getattr(self.catalogue, 'by_file', {}).get(ref.file)
        name = item.name if item is not None else f'file{ref.file}'
        if ref.kind == 'record_text':
            return f'the roster\'s record ({name}, file {ref.file}) at 0x{ref.index:X}, up to {ref.size - 1} bytes'
        if ref.kind == 'exe':
            return f'the game\'s executable (at file offset 0x{ref.index:X}), up to {ref.size - 1} bytes'
        if ref.kind == 'exe_chars':
            return f'a table in the game\'s executable (at file offset 0x{ref.index:X}), exactly {ref.size} bytes'
        if ref.kind == 'indexed':
            return f'Menu Text string {ref.index + 1} ({name} on Text Files, row {ref.index + 1})'
        return f'Text Files · {name} (file {ref.file}), row {ref.index + 1}'

    def _words_options(self, part, ref):
        """The frame of a run-time line's words: the words as the project has them (drafts in), whether the row is
        edited, its rule (its bytes, the text buffer it is drawn into), what cannot be stored, what the font has no
        drawing of, what runs past the buffer."""
        from koctool.model import text_width
        words = self._screen_words(part)
        if words is None:
            words = part.text
        if part.pieces or part.numbers:
            return self._compound_options(part, words)
        if ref is None:
            return dict(words=words)
        drawn_words = words             # (what this part draws: a piece of its row, for one printed in pieces)
        try:
            words = self.book.value(ref)    # (the frame: the row's words whole — typed, the row is drafted)
        except Exception:
            pass
        whole, lines = words, self._row_lines(part, ref)
        if lines is not None:           # (a message's line: that line, the row's others kept as they are)
            written = (whole or '').rstrip('\n').split('\n')
            words = written[lines[0]] if lines[0] < len(written) else ''
        elif isinstance(words, str):    # (the line's end the row holds: kept when written, not shown)
            words = words.rstrip('\n')
        cut = self._row_slice(part, ref) if lines is None and self._row_line(part, ref) is None else None
        if cut is not None:             # (a character of a table's row: that character, the row's others kept)
            words = (whole or '').encode('cp932', errors='replace')[cut[0]:cut[0] + cut[1]].decode(
                'cp932', errors='replace')
        editable = self.editable(ref)
        notes, alerts = [], []
        if lines is not None:
            notes.append(f'Line {lines[0] + 1} of the row\'s {lines[1]}: its other lines kept as they are.')
        if cut is not None:
            notes.append(f'Bytes {cut[0] + 1}-{cut[0] + cut[1]} of its row ({self._words_row(ref)}): written in their '
                         f'place, as many bytes, the row\'s other characters kept.')
        try:
            field = text_width.limit(self.catalogue, ref)
            if field.size is not None and (field.exact or field.size <= 256):
                rule = f'{"Exactly" if field.exact else "Up to"} {field.size} Shift-JIS bytes'
                notes.append(f'{rule}: {field.note[0].lower()}{field.note[1:]}.' if field.note else f'{rule}.')
        except (ValueError, KeyError, IndexError):
            pass
        width, height, centre, proportional = (tuple(part.line or ()) + (0, 0, 0, 1))[:4]
        if width:
            notes.append(f'Drawn into the game\'s {round(width)} × {round(height)} text buffer'
                         + (f', centred in {round(centre)}' if centre else '') + ': what runs past its edge is cut.')
        if not editable:
            notes.append(self.readonly_reason(ref))
        else:
            try:
                stored = self.catalogue.read(ref)
            except Exception:
                stored = whole
            if whole != stored:
                message = text_width.validate(self.catalogue, ref, whole)
                if message:
                    alerts.append(message)
        alerts += self._drawn_alerts(part, words, drawn_words)
        return dict(words=words, words_editable=editable, words_note=' '.join(notes), words_alert='\n'.join(alerts))

    def _drawn_alerts(self, part, words, drawn_words):
        """What the game's font cannot draw of a line's words, and what runs past its text buffer."""
        width, _, centre, proportional = (tuple(part.line or ()) + (0, 0, 0, 1))[:4]
        alerts, font = [], self._game_font()
        missing = font.missing(words) if font is not None else ''
        if missing:
            alerts.append(f'The game\'s font has no drawing of {" ".join(missing)}: '
                          f'{"they are" if len(missing) > 1 else "it is"} left blank.')
        if font is not None and width:
            drawn = max((sum(font.metric(c, bool(proportional))[1] for c in line)
                         for line in drawn_words.split('\n')), default=0)
            room = round(centre or width)
            if drawn > room:
                alerts.append(f'{drawn} pixels wide, {room} fit: the line is cut at the buffer\'s edge.')
        return alerts

    def _compound_options(self, part, words):
        """The frame of a line the game builds from a wrestler's record: a name of two fields and the game's
        separator (each field a Text Files row of the roster, file 2000, as the Wrestlers page names it), or numbers
        printed into the game's format (height and weight, birthday: the record's packed bits) — written whole here,
        each field drafted."""
        notes, alerts = [], []
        if part.pieces:
            pieces = self._piece_refs(part)
            fields = [ref for _, ref in pieces if ref is not None]
            editable = bool(fields) and all(self.editable(ref) for ref in fields)
            between = [text for text, ref in pieces if ref is None]
            notes.append('The game composes it from the wrestler\'s record: ' + ' + '.join(
                f'「{text}」 (the game\'s own)' if ref is None else self._words_row(ref) for text, ref in pieces)
                + '. Written here whole' + (f', split where 「{between[0]}」 stands.' if between and between[0]
                                           else '.'))
        else:
            form, refs = self._number_refs(part)
            shared = self._format_ref(part) is not None
            mine = [ref for _, ref, _ in refs if ref is not None]
            editable = (bool(mine) and all(self.editable(ref) for ref in mine)) or shared
            if len(mine) < len(refs):
                named = [_FIELDS.get(n, n) for n, ref, _ in refs if ref is None and n != 'value']
                notes.append(('Its ' + ', '.join(named) if named and len(named) == len(refs) - len(mine) else
                              'Its numbers') + ' the player\'s own (set in the game, not on the disc): drawn as '
                                               'captured.')
            notes.append(f'The game prints the wrestler\'s ' + ', '.join(_FIELDS.get(n, n) for n, _, _ in refs)
                         + f' into its 「{form}」: the numbers are the wrestler\'s' + (
                             '; the words round them the game\'s format (the executable), written here for every '
                             'wrestler\'s line.' if shared else ', the rest is the game\'s.'))
        problem = getattr(self, '_compound_problem', None)
        if problem and problem[0] == part.key:
            alerts.append(problem[1])
        alerts += self._drawn_alerts(part, words, words)
        return dict(words=words, words_editable=editable, words_note=' '.join(notes), words_alert='\n'.join(alerts))

    def _compound_written(self, part, text):
        """``text`` typed for a composed or numbers line: each field drafted (a name split where the game's separator
        stands; the numbers read in order, the format's other words kept) — or why it cannot be (said in the frame)."""
        import re
        self._compound_problem = None
        if part.pieces:
            pieces = self._piece_refs(part)
            pattern = ''.join('(.*)' if ref is not None and n == len(pieces) - 1 else '(.*?)' if ref is not None
                              else re.escape(piece) for n, (piece, ref) in enumerate(pieces))
            found = re.fullmatch(pattern, text, re.S)
            if found is None:
                between = '」「'.join(piece for piece, ref in pieces if ref is None)
                self._compound_problem = (part.key, f'Keep 「{between}」 between the names: the game puts it there.')
                return
            for ref, value in zip([ref for _, ref in pieces if ref is not None], found.groups()):
                self.book.set(ref, value)
            return
        form, refs = self._number_refs(part)
        numbers = re.findall(r'[0-9０-９]+', text)
        rest = re.sub(r'[0-9０-９]+', '#', text)
        specifiers = re.findall(r'%[-+ 0#]*\d*d', form)
        if len(numbers) != len(refs) or len(specifiers) != len(refs):
            self._compound_problem = (part.key, f'Write {len(refs)} numbers, the game\'s 「{form}」 round them.')
            return
        new_form = None
        if rest != re.sub(r'%[-+ 0#]*\d*d', '#', form).translate(_WIDE):
            # (the words round the numbers changed: the game's format, every wrestler's line printed by it)
            format_ref = self._format_ref(part)
            if format_ref is None or not self.editable(format_ref):
                self._compound_problem = (part.key, f'Only the numbers are written here: the game\'s 「{form}」 is '
                                                    f'not one the tool can write.')
                return
            words = re.split(r'[0-9０-９]+', text)
            new_form = words[0] + ''.join(spec + word for spec, word in zip(specifiers, words[1:]))
            from koctool.model import text_width
            stored = self.book.value(format_ref) or ''
            message = text_width.validate(self.catalogue, format_ref, new_form + stored[len(stored.rstrip('\n')):])
            if message:
                self._compound_problem = (part.key, message)
                return
        values = [int(number.translate(str.maketrans('０１２３４５６７８９', '0123456789'))) for number in numbers]
        for (name, ref, added), value in zip(refs, values):
            if ref is None:
                if value != added:      # (the player's own value: not on the disc)
                    self._compound_problem = (part.key, f'The {_FIELDS.get(name, name)} here is the player\'s own '
                                                        f'(set in the game): only the words round it are written.')
                    return
                continue
            if ref.kind == 'exe_number':    # (as the executable holds it: its bytes, signed or not)
                bits = 8 * ref.size
                low, high = (-(1 << (bits - 1)), (1 << (bits - 1)) - 1) if ref.extra else (0, (1 << bits) - 1)
            else:
                low, high = _LIMITS.get(name, (added, added + (1 << ref.extra) - 1))
            if not low <= value <= high:
                self._compound_problem = (part.key, f'The {_FIELDS.get(name, name)} must be between {low} and '
                                                    f'{high}.')
                return
        for (_, ref, added), value in zip(refs, values):
            if ref is not None:
                self.book.set(ref, value - added)
        if new_form is not None:
            format_ref = self._format_ref(part)
            stored = self.book.value(format_ref) or ''
            self.book.set(format_ref, new_form + stored[len(stored.rstrip('\n')):])    # (its line's end kept)

    def _screen_area(self, part, crop):
        slot = part.caption
        from koctool.model.caption_bounds import intersect
        default=self._default_area(part,crop)
        if slot in self._caption_area_drafts and self._caption_area_drafts[slot] is not None:
            return intersect(self._caption_area_drafts[slot],default) or default
        return intersect(self._caption_areas.get(slot) or default,default) or default

    def _screen_mapping(self, part, crop):
        """A part's mapping for its frame: a Red / Green layout sprite's texture and screen areas (changed in its
        layout), a KOC II edit caption's strip and screen x (its screen's code: caption_mapping), else shown only."""
        from koctool.model import caption_mapping
        if part.coded and part.uv is not None:
            return dict(mapping={'uv': part.uv, 'screen': part.screen}, mapping_kind=None,
                        mapping_note='Set by the game\'s code while the screen runs (as the game shows it here): its '
                                     'layout\'s own numbers are not what shows, so they are not changed here. The '
                                     'texture it draws can be.')
        if part.layout is not None:
            drafted = self.sprite_drafts.get(tuple(part.layout[:2]))
            uv, screen = (drafted[1], drafted[2]) if drafted else (part.uv or (0, 0, 0, 0), part.screen)
            scaled = part.uv is not None and (round(abs(uv[2] - uv[0])) != round(abs(screen[2] - screen[0])) or
                                              round(abs(uv[3] - uv[1])) != round(abs(screen[3] - screen[1])))
            return dict(mapping={'uv': uv, 'screen': screen}, mapping_kind='sprite' if part.uv else None,
                        mapping_note=f'Layout entry {part.layout[0]}, sprite at byte {part.layout[1]}: the area of its '
                                     f'texture it draws (left, top, right, bottom), where on the screen.',
                        scaled=scaled)
        screen = caption_mapping.screen_of(crop.group, crop.slot) if crop is not None else None
        now = self._project_mapping(screen, crop.slot) if screen else None
        if now is not None:
            m = self.caption_mapping_now(screen, crop.slot)
            return dict(mapping={'uv': (m.start, m.span), 'screen': (m.x, m.width)}, mapping_kind='code',
                        mapping_note=self._mapping_words(screen, crop.slot) + ' Set by the game\'s code: '
                                     + ('one setting for every caption the screen draws.'
                                        if caption_mapping.unit(screen, crop.slot) is None else
                                        'this caption\'s own numbers.'),
                        scaled=m.scaled)
        if part.uv is not None:
            return dict(mapping={'uv': part.uv, 'screen': part.screen}, mapping_kind=None,
                        mapping_note='Set by the game\'s code: not yet one the tool changes.')
        return {}

    # --------------------------------------------------------- its editing
    def screen_text_written(self, text, area):
        """The text typed (or the area set): the lettering part's caption written anew, drafted, the screen drawn
        with it."""
        from koctool.model import referee_art
        part = self.screen_part()
        crop = self._part_crop(part)
        if crop is None:
            return
        whole = (0, 0, *crop.size)
        default = self._default_area(part, crop)
        from koctool.model.caption_bounds import intersect
        area=intersect(area or default,default) or default
        try:
            image = self.captions.render(crop, text, area)
            picture = referee_art.Fitter(bytes(self.model.assets.text.read(crop.entry + 1)), crop.box,
                                         self._caption_sheet(crop.entry)).fit(image)
        except (ValueError, OSError) as exc:
            self.window.toast(f'This text cannot be written there: {exc}', 'error')
            return
        self._set_caption(part.caption, crop, text, picture, None if area == default else area)

    def screen_area_reset(self):
        part = self.screen_part()
        crop = self._part_crop(part)
        if crop is not None:
            self._caption_area_drafts.pop(part.caption, None)
            self.screen_text_written(self.part_frame.edit.text(), self._default_area(part, crop))

    def screen_use_picture(self):
        from PIL import Image, UnidentifiedImageError
        from koctool.model import referee_art
        part = self.screen_part()
        crop = self._part_crop(part)
        if crop is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Picture', '', IMAGES)
        if not path:
            return
        try:
            with Image.open(path) as image:
                image.load()
                fitted = referee_art.Fitter(bytes(self.model.assets.text.read(crop.entry + 1)), crop.box,
                                            self._caption_sheet(crop.entry)).fit(
                    referee_art.picture_from(image, crop.size))
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            self.window.toast(f'This file is not a picture: {exc}', 'error')
            return
        self._set_caption(part.caption, crop, self.slot_text(part.caption) or crop.text, fitted)

    def screen_replace_picture(self):
        """A picture of the user's in the part's area of its texture: resized to it, fitted to the texture's colours,
        drafted."""
        from PIL import Image, UnidentifiedImageError
        from koctool.model import referee_art
        part = self.screen_part()
        box = self._part_box(part) if part is not None else None
        if box is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Replace Picture', '', IMAGES)
        if not path:
            return
        entry = part.texture[1]
        try:
            with Image.open(path) as image:
                image = image.convert('RGBA').resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.LANCZOS)
            template = self._plain_texture(entry)
            fitted = referee_art.Fitter(template, box, self._project_texture(entry)).fit(image)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            self.window.toast(f'This picture cannot go there: {exc}', 'error')
            return
        self.picture_drafts[(entry, box)] = fitted
        self._screens_changed()

    def _plain_texture(self, entry):
        """A texture's payload as the project has it, its CMP1 wrapping undone."""
        payload = bytes(self.model.assets.text.read(entry + 1))
        if payload[:4] == b'CMP1':
            from koctool.codecs.cmp1 import decode_members
            payload = b''.join(member.data for member in decode_members(payload))
        return payload

    def screen_export(self):
        part = self.screen_part()
        if part is None:
            return
        crop = self._part_crop(part)
        picture = self._caption_now(part.caption, crop) if crop is not None else self._part_texels(part)
        if picture is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export Picture', f'{part_title(part)}.png', 'PNG (*.png)')
        if path:
            picture.save(path)
            self.window.toast(f'Saved {path}', 'success')

    def screen_words_written(self, text):
        """The words typed for a line the game writes with its font: its text file's row drafted (as on Text
        Files); the book's change draws the screen with them and refreshes the frame."""
        part = self.screen_part()
        if part is not None and part.kind == 'font' and (part.pieces or part.numbers):
            self._compound_written(part, text)  # (a wrestler's name or numbers: each field drafted)
            self.screen_side()
            return
        ref = self._screen_ref(part) if part is not None and part.kind == 'font' else None
        if ref is None or not self.editable(ref):
            return
        lines = self._row_lines(part, ref)
        if lines is not None:           # (a message's line typed: put in its place, the row's other lines kept)
            value = self.book.value(ref) or ''
            body = value.rstrip('\n')
            written = body.split('\n')
            written += [''] * (lines[0] + 1 - len(written))
            written[lines[0]] = text
            text = '\n'.join(written) + value[len(body):]
        elif self._row_line(part, ref) is None and (cut := self._row_slice(part, ref)) is not None:
            raw = (self.book.value(ref) or '').encode('cp932', errors='replace')   # (a character of a table's row:
            try:                                                                    # its bytes replaced, as many)
                typed = text.encode('cp932')
            except UnicodeError:
                return
            if len(typed) != cut[1]:
                self.part_frame.words_alert.text.setText(f'Write {cut[1]} bytes here (the table keeps each row\'s '
                                                         f'size): {len(typed)} written.')
                self.part_frame.words_alert.show()
                return
            text = (raw[:cut[0]] + typed + raw[cut[0] + cut[1]:]).decode('cp932')
        else:                           # (the row's own line end kept: '%s\n' strings, the executable's)
            value = self.book.value(ref) or ''
            if isinstance(value, str) and not text.endswith('\n'):
                text += value[len(value.rstrip('\n')):]
        self.book.set(ref, text)

    def screen_reset(self):
        """The part back to the game's own: its drafts dropped, or the disc's own drafted over the project's."""
        part = self.screen_part()
        if part is None:
            return
        if part.kind == 'font':         # (its words back to the disc's row — a name's or numbers' fields, each)
            self._compound_problem = None
            refs = ([ref for _, ref in self._piece_refs(part)] if part.pieces else
                    [ref for _, ref, _ in self._number_refs(part)[1]] + [self._format_ref(part)] if part.numbers else
                    [self._screen_ref(part)])
            for ref in refs:
                if ref is not None and self.book.can_reset(ref):
                    self.book.reset(ref)
            if part.pieces or part.numbers:
                self.screen_side()
            return
        crop = self._part_crop(part)
        if crop is not None:
            self.reset_caption(part.caption)
            return
        # (every change to the picture undone — the user, 2026-10-28: "The reset Picture button should reset all
        # changes to that image, even if an image was chosen from the texture sheet": the sprite's mapping, drafted
        # or applied, back to the disc's; the pixels drafted or applied in its area — the one it draws now and the
        # disc's — back to the disc's)
        from dataclasses import replace
        changed = False
        if part.layout is not None and part.uv is not None and not part.coded:
            key = tuple(part.layout[:2])
            changed = self.sprite_drafts.pop(key, None) is not None
            if self._sprite_changed(part):
                from koctool.model.game_screens import sprite_areas
                uv, where = sprite_areas(self._layout_bytes(part.layout[0], disc=True), part)
                self.sprite_drafts[key] = (self._original_part(part), tuple(round(v) for v in uv),
                                           tuple(round(v) for v in where))
                changed = True
        if part.texture is not None:
            for box in {b for b in (self._part_box(part), self._part_box(self._original_part(part))) if b}:
                key = (part.texture[1], box)
                changed = self.picture_drafts.pop(key, None) is not None or changed
                if self._picture_changed(replace(part, uv=box)):
                    disc = self._disc_texture(part.texture[1])
                    if disc is not None:
                        self.picture_drafts[key] = disc.crop(box)
                        changed = True
        if changed:
            self._screens_changed()

    def screen_mapping_written(self, values):
        """The part's mapping set in its frame: a layout sprite's areas, or KOC II's code mapping, drafted."""
        from koctool.model import caption_mapping
        part = self.screen_part()
        if part is None:
            return
        if part.layout is not None and part.uv is not None:
            uv, screen = tuple(values['uv'][:4]), tuple(values['screen'][:4])
            key = tuple(part.layout[:2])
            if uv == tuple(round(v) for v in part.uv) and screen == tuple(round(v) for v in part.screen):
                self.sprite_drafts.pop(key, None)
            else:
                original = self._original_part(part)
                self.sprite_drafts[key] = (original, uv, screen)
            self._screens_changed()
            return
        crop = self._part_crop(part)
        screen = caption_mapping.screen_of(crop.group, crop.slot) if crop is not None else None
        if screen is None or self._project_mapping(screen, crop.slot) is None:
            return
        start, span = values['uv'][:2]
        x, width = values['screen'][:2]
        mapping = caption_mapping.Mapping(x, width, start, span)
        try:
            caption_mapping.check(mapping, screen, crop.slot, self._project_mapping(screen, crop.slot))
        except ValueError as exc:
            self.window.toast(str(exc), 'error')
            return
        self._set_mapping(screen, crop.slot, mapping)

    def screen_mapping_reset(self):
        from koctool.model import caption_mapping
        part = self.screen_part()
        if part is None:
            return
        if part.layout is not None:
            self.sprite_drafts.pop(tuple(part.layout[:2]), None)
            self._screens_changed()
            return
        crop = self._part_crop(part)
        screen = caption_mapping.screen_of(crop.group, crop.slot) if crop is not None else None
        disc = caption_mapping.read(self._disc_executable(), screen, crop.slot) if screen else None
        if disc is not None:
            self._set_mapping(screen, crop.slot, disc)

    def _original_part(self, part):
        """The part as the screen data has it (not moved by a draft)."""
        panel = self._screen_panel()
        screen = panel.current_screen() if panel is not None else None
        return next((p for p in (screen.parts if screen else ()) if p.key == part.key), part)

    def _screens_changed(self):
        self._captions_changed()
        self.changed()

    def view_texture_sheet(self):
        """The part's whole texture in a window of its own, the window naming its file."""
        from koctool.archive.auto_replace import entry_filename
        part = self.screen_part()
        if part is None or part.texture is None:
            return
        sheet = self._screen_texture(part.texture)
        if sheet is None:
            self.window.toast('This texture cannot be shown.', 'warning')
            return
        text = self.model.assets.text
        try:
            name = entry_filename(text.original_document, part.texture[1])
        except Exception:
            name = f'entry {part.texture[1]}'
        window = TextureSheetWindow(self, f'{text.archive} · {name}', sheet, self._part_box(part))
        window.show()
        self._sheet_window = window

    def can_choose_from_sheet(self, part):
        """Whether another area of ``part``'s sheet can be drawn in its place: a Red / Green layout sprite drawing
        another area, or the area chosen copied into the part's own (a picture, a caption)."""
        if part is None or part.texture is None or part.kind == 'movie':
            return False
        return self._sprite_mapped(part) or self._part_box(part) is not None

    @staticmethod
    def _sprite_mapped(part):
        """A layout sprite whose texture area the tool changes (Red / Green, not set by the game's code)."""
        return part.layout is not None and part.uv is not None and not part.coded

    def _sheet_areas(self, entry):
        """The areas of texture ``entry`` the game's screens draw (every part drawing from it), and its captions'."""
        from koctool.model import game_screens
        found = set()
        for screen in game_screens.screens(self.screen_serial()):
            for p in screen.parts:
                if p.texture is not None and p.texture[1] == entry and p.uv is not None:
                    x0, y0, x1, y1 = p.uv
                    found.add((round(min(x0, x1)), round(min(y0, y1)), round(max(x0, x1)), round(max(y0, y1))))
        for crop in (self.captions.crops.values() if self.captions is not None else ()):
            if crop.entry == entry:
                found.add(tuple(round(v) for v in crop.box))
        return sorted(b for b in found if b[2] > b[0] and b[3] > b[1])

    def texture_name(self, entry):
        """A texture's name as the Files page shows it: its archive, its file, its entry."""
        from koctool.archive.auto_replace import entry_filename
        text = self.model.assets.text
        try:
            name = entry_filename(text.original_document, entry)
        except Exception:
            name = f'file{entry + 1:04X}'
        return f'{text.archive} · {name} (entry {entry})'

    def archive_textures(self):
        """[(entry, its file name)] of the open archive's pictures — every texture (TIM2, PIW, Red / Green's own
        textures) and picture file its type detection names, the CMP1-wrapped sheets too —, read once per disc."""
        from koctool.archive.auto_replace import entry_filename
        from koctool.archive.file_types import decoded_entry, detect_asset
        document = self.model.assets.text.original_document
        cached = getattr(self, '_archive_textures', None)
        if cached is not None and cached[0] is document:
            return cached[1]
        from PyQt6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        found = []
        try:
            for index in range(len(document.entries)):
                try:
                    data = decoded_entry(document, index)
                    info = detect_asset(data)
                except Exception:
                    continue
                if bytes(data[:4]) == b'CMP1':      # (CMP1 wraps pictures and other things alike: a picture only)
                    from koctool.model.game_screens import picture_of
                    picture = info.family in ('texture', 'image') or picture_of(data) is not None
                else:
                    picture = info.family in ('texture', 'image')
                if picture:
                    try:
                        name = entry_filename(document, index, info)
                    except Exception:
                        name = f'file{index + 1:04X}{info.extension}'
                    found.append((index, name))
        finally:
            QApplication.restoreOverrideCursor()
        self._archive_textures = (document, found)
        return found

    def choose_picture(self):
        """Another piece of the part's texture sheet, or a picture of the archive's, chosen (PictureChooser) and
        drawn in the part's place."""
        part = self.screen_part()
        if not self.can_choose_from_sheet(part):
            return
        drafted = self.sprite_drafts.get(tuple(part.layout[:2])) if part.layout else None
        current = tuple(drafted[1]) if drafted else self._part_box(part)
        textures = self.archive_textures()
        if part.texture[1] not in {e for e, _ in textures}:
            textures = [(part.texture[1], self.texture_name(part.texture[1]).split(' · ', 1)[-1])] + list(textures)
        dialog = PictureChooser(self, part.texture[1], current, textures)
        if dialog.exec() and dialog.box is not None:
            sheet = self._screen_texture((self.model.assets.text.archive, dialog.entry))
            if sheet is not None:
                self._use_picture(part, dialog.entry, sheet, dialog.box)

    def _use_picture(self, part, entry, sheet, box):
        """Piece ``box`` of texture ``entry`` (``sheet``) in the part's place: of its own sheet, a layout sprite
        drawing it (its screen area the size the piece makes at the sprite's own scale); else the piece's pixels
        copied into the part's area — its caption's picture, or its picture — resized to it, in the texture's
        colours, drafted."""
        from PIL import Image
        from koctool.model import referee_art
        box = tuple(int(v) for v in box)
        if self._sprite_mapped(part) and entry == part.texture[1]:
            drafted = self.sprite_drafts.get(tuple(part.layout[:2]))
            uv, screen = (drafted[1], drafted[2]) if drafted else (part.uv, part.screen)
            sx = (screen[2] - screen[0]) / ((uv[2] - uv[0]) or 1)
            sy = (screen[3] - screen[1]) / ((uv[3] - uv[1]) or 1)
            x0, y0 = screen[0], screen[1]
            self.screen_mapping_written({'uv': list(box), 'screen': [round(x0), round(y0),
                                                                     round(x0 + (box[2] - box[0]) * sx),
                                                                     round(y0 + (box[3] - box[1]) * sy)]})
            self.screen_side()
            return
        chosen = sheet.convert('RGBA').crop(box)
        crop = self._part_crop(part)
        try:
            if crop is not None:
                fitted = referee_art.Fitter(bytes(self.model.assets.text.read(crop.entry + 1)), crop.box,
                                            self._caption_sheet(crop.entry)).fit(
                    referee_art.picture_from(chosen, crop.size))
                self._set_caption(part.caption, crop, self.slot_text(part.caption) or crop.text, fitted)
                return
            target = self._part_box(part)
            size = (target[2] - target[0], target[3] - target[1])
            if chosen.size != size:
                chosen = chosen.resize(size, Image.Resampling.LANCZOS)
            own = part.texture[1]
            fitted = referee_art.Fitter(self._plain_texture(own), target, self._project_texture(own)).fit(chosen)
        except (OSError, ValueError) as exc:
            self.window.toast(f'This picture cannot go there: {exc}', 'error')
            return
        self.picture_drafts[(own, target)] = fitted
        self._screens_changed()

    def screen_caption_slot(self):
        """The caption of the lettering part chosen on a screen (None: none, or not a screen section)."""
        part = self.screen_part()
        return part.caption if part is not None else None

    # ---------------------------------------------------------- drafts
    def screen_pending(self, drafts):
        """``drafts`` with the screens' own: pictures drawn anew, layout sprites moved."""
        for (entry, box), picture in self.picture_drafts.items():
            drafts[PictureKey(entry, box)] = picture
        for (layout, offset), value in self.sprite_drafts.items():
            drafts[SpriteKey(layout, offset)] = value
        return drafts

    def stage_screens(self, model, pictures, sprites, edits, files):
        from koctool.model import game_screens
        return game_screens.stage(model.assets.text, model.assets.profile, pictures, sprites, edits, files)
