"""Widgets of the Referees page. The page is the Wrestlers page's own parts (roster, tabs, field rows, palette
chips, preview, availability popup) fitted to referees, so the two look and behave alike; the portrait and
name are the pictures the game's Configuration screen shows (model.referee_art)."""
from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QStandardItem
from PyQt6.QtWidgets import (QDoubleSpinBox, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QListWidget,
                             QListWidgetItem, QMenu, QSizePolicy, QVBoxLayout, QWidget)

from koctool.model import arena_availability as status
from koctool.qt import theme
from koctool.qt.imageview import pil_to_qimage
from koctool.qt.pages.wrestler_appearance_tab import AppearanceTab
from koctool.qt.pages.wrestler_dialogs import DialogBase
from koctool.qt.pages.wrestler_forms import AVAILABILITY_STATES
from koctool.qt.pages.wrestler_preview import PreviewPanel
from koctool.qt.pages.wrestler_roster import KEY_ROLE, SEARCH_ROLE, SECTION_ROLE, RosterPanel
from koctool.qt.pages.wrestler_widgets import (EXTRAS_WIDTH, FRAME_GAP, FRAME_PADDING, LABEL_WIDTH, POPUP_WIDTH,
                                               FieldRow, OptionCombo, OverlayScrollArea, guard_wheel)
from koctool.qt.widgets import Alert, Card, button, label

SECTION = 'Referees'
PORTRAIT = 96           # the portrait plate (the game's crop of the picture, whatever its size)
IMAGES = 'Images (*.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp *.gif);;All files (*.*)'
NAME_TIP = ('The picture of this referee\'s name on the game\'s Configuration screen, at the game\'s crop. Change '
            'name… writes a new one in the game\'s style.')
PORTRAIT_TIP = ('This referee\'s portrait on the game\'s Configuration screen, at the game\'s crop. Change portrait… '
                'puts a picture of yours in its place.')
RESPONSE_TIP = ('How long this referee takes to respond during a match, in the game’s timing units (0–600). '
                'The match compares its timer with the value of the referee chosen in Configuration.')
AVAILABILITY_TIP = ('Whether this referee can be chosen in Configuration: available, unlocked by the game, or '
                    'hidden; the second box is the stored flag value.')
LEGACY_AVAILABILITY_TIP = ('Whether this referee can be chosen in Configuration. Unlockable keeps the game’s own '
                           'restriction (its mode limits; on Green also the combined-disc state).')


def referee_state(flag):
    """1 available, -1 unlockable, 0 hidden (the roster badges' states)."""
    return status.state(flag, True)


def referee_key(identity):
    """The roster key of referee ``identity`` (rosters are keyed (file, id))."""
    return (0, identity)


# ----------------------------------------------------------------- pictures
class PortraitPlate(QWidget):
    """A referee's portrait, cropped as the Configuration screen crops it, on a rounded plate (an icon for a
    referee the game has no picture of)."""

    def __init__(self, size=64, radius=8, parent=None, icon='whistle'):
        super().__init__(parent)
        self.image = None
        self.icon = icon                # shown on the plate while there is no picture
        self.radius = radius
        self._scaled = None
        self.setFixedSize(size, size)
        theme.follow(self, self.update)

    def set_image(self, image):
        """``image``: PIL image or None."""
        if image is not self.image:
            self.image = image
            self._scaled = None
            self.update()

    def paintEvent(self, event):
        t = theme.tokens()
        ratio = self.devicePixelRatioF()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), self.radius, self.radius)
        painter.fillPath(path, QColor(t.text_faint))
        if self.image is None:
            from koctool.qt import icons
            size = round(self.width() * 0.5)
            painter.drawPixmap((self.width() - size) // 2, (self.height() - size) // 2,
                               icons.pixmap(self.icon, t.surface, size))
        else:
            side = round(self.width() * ratio)
            if self._scaled is None or self._scaled.width() != side:
                self._scaled = pil_to_qimage(self.image).scaled(
                    side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
            painter.setClipPath(path)
            painter.drawImage(QRectF(self.rect()), self._scaled)
        painter.end()


class NamePicture(QWidget):
    """A referee's name as the game shows it: the Configuration screen's picture of it, at the game's crop and
    size. The glyphs are white, so they sit on a dark plate in either theme (an empty plate of the box's size
    for a referee the game writes no name for)."""
    PAD = (8, 4)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.hide()

    def set_image(self, image, size=None):
        """``image``: PIL image or None; ``size``: the box (shown empty when there is no picture)."""
        self.image = pil_to_qimage(image) if image is not None else None
        if self.image is not None:
            size = (self.image.width(), self.image.height())
        if size is not None:
            self.setFixedSize(size[0] + 2 * self.PAD[0], size[1] + 2 * self.PAD[1])
        self.setVisible(size is not None)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.fillPath(path, QColor(theme.DARK.viewport))
        if self.image is not None:
            painter.drawImage(self.PAD[0], self.PAD[1], self.image)
        painter.end()


# ------------------------------------------------------------------- roster
class RefereeRoster(RosterPanel):
    """The Wrestlers roster as a plain list: referee, ID and availability badge."""

    def __init__(self, page, parent=None):
        super().__init__(page, parent)
        self.title.setText('REFEREES')
        self.database.hide()                    # one list: no databases to choose from
        self.tree.flat = True
        self.tree.setRootIsDecorated(False)

    def load(self, model, current=None):
        self._loading = True
        scroll = self.tree.verticalScrollBar().value()
        try:
            self.model.clear()
            self.model.setHorizontalHeaderLabels(['Referee', 'ID', ''])
            self._size_columns()
            self.items, self.status_items, self.id_items, self.group_items, self.states = {}, {}, {}, [], {}
            for identity, name in enumerate(model.names):
                key = referee_key(identity)
                item = QStandardItem(name)
                from koctool.model.caption_english import with_english
                item.setToolTip(f'{with_english(name)}\nID {identity:04X}')     # (its English under the name)
                ident = QStandardItem(f'{identity:04X}')
                badge = QStandardItem('')
                for cell in (item, ident, badge):
                    cell.setData(key, KEY_ROLE)
                    cell.setData(SECTION, SECTION_ROLE)
                item.setData(f'{name} {identity:04x} {identity}'.casefold(), SEARCH_ROLE)
                self.model.appendRow([item, ident, badge])
                self.items[key], self.id_items[key], self.status_items[key] = [item], [ident], [badge]
            self._apply_filter()
            count = len(model.names)
            self.count.setText(f'{count} referee{"s" if count != 1 else ""}')
            self._restyle()
            self._repaint_marks()
        finally:
            self._loading = False
        if current is not None:
            self.select(current, emit=False)
        self.tree.doItemsLayout()
        self.tree.verticalScrollBar().setValue(scroll)


# ------------------------------------------------------------------ preview
class RefereePreview(PreviewPanel):
    """The Wrestlers preview, showing a referee (standing in the stance their appearance record names)."""

    def __init__(self, page, parent=None):
        super().__init__(page, parent)
        self.empty.set_text('No Preview', 'Select a referee to preview their appearance.')
        self.stance_box.setToolTip('Play the referee\'s neutral stance animation')


# --------------------------------------------------------------------- tabs
REFEREE_PARTS = (0, 2, 3, 4, 6, 7, 8, 9, 10, 11, 12, 13, 14)       # a referee's ring appearance (no stance)
REFEREE_PAGES = (('Match', REFEREE_PARTS),)
# Red / Green: the same parts as their own edit menu lists them (its captions, its plain part lists and its
# base-colours row after the costume), on one page.
LEGACY_REFEREE_PAGES = (('Match', ((0, 'Face'), (2, 'Body'), (3, 'Height'), (4, 'Costume'), 'base', (6, 'Chest'),
                                   (7, 'Right Elbow'), (8, 'Left Elbow'), (9, 'Right Hand'), (10, 'Left Hand'),
                                   (11, 'Waist'), (12, 'Right Knee'), (13, 'Left Knee'), (14, 'Feet'))),)
UNSEEN = 'Red and Green never show the referee in the ring: the game loads this model for a match and keeps it hidden.'
UNSEEN_TIP = ('The referee chosen in the game\'s settings is loaded with every match, hidden straight away and never '
              'placed or moved (model.legacy_referees), so the appearance cannot be seen in play.\n'
              'The name and the portrait show on the Configuration screen.')


class Notice(QFrame):
    """One line of notice on the page's top line (the line of Apply changes): an alert icon and the text in a
    thin warning-coloured border. It takes no room of its own (the frame under it fits a 1040-high window
    without scrolling); in a narrow window the text is cut short and the hover text has it whole."""

    def __init__(self, text, tooltip=None):
        super().__init__()
        from koctool.qt import icons
        colour = theme.tokens().warning
        self.setObjectName('notice')
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setStyleSheet(f'QFrame#notice {{ border: 1px solid {colour}; border-radius: 9px; }}')
        line = QHBoxLayout(self)
        line.setContentsMargins(9, 2, 10, 2)
        line.setSpacing(6)
        icon = label()
        icon.setPixmap(icons.pixmap('alert', colour, 14, stroke=2.0))
        line.addWidget(icon)
        self.text = label(text)
        self.text.setMinimumWidth(1)            # (may be cut short rather than widen the window)
        line.addWidget(self.text, 1)
        self.setToolTip((text + '\n' + tooltip) if tooltip else text)


class DecimalBox(QDoubleSpinBox):
    """A number with decimals; ``value_committed`` fires when an edit is confirmed (Enter, focus, the arrows)."""
    value_committed = pyqtSignal(float)

    def __init__(self, minimum=0.0, maximum=600.0, parent=None):
        super().__init__(parent)
        self.setRange(minimum, maximum)
        self.setDecimals(2)
        self.setSingleStep(1.0)
        self.setKeyboardTracking(False)
        guard_wheel(self)
        self.valueChanged.connect(self.value_committed.emit)

    def set_value(self, value):
        if float(value) != self.value():
            self.blockSignals(True)
            self.setValue(float(value))
            self.blockSignals(False)


class _Rows(QWidget):
    """The part rows, without a frame of their own: they sit in the tab's one frame."""

    def __init__(self):
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(2)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)

    def add(self, widget):
        self.body.addWidget(widget)
        return widget


class RefereeAppearanceTab(AppearanceTab):
    """Everything about a referee in one frame: the name picture and the portrait of the game's
    Configuration screen (each at the game's crop, with its Change button), the response time (KOC II),
    and the parts of the ring appearance.

    The parts are the Wrestlers appearance tab's rows on one page (a referee has one attire and no pages to
    switch), as the open game's own edit menu has them, every caption and name read from the disc: KOC II's
    part groups beside the parts and colours on the rows; Red / Green's plain part lists and base-colours
    row (they have no part groups: none are made up for them).

    Red and Green never show a referee (model.legacy_referees): the page's notice on its top line says so."""

    def __init__(self, page):
        super().__init__(page)
        outer = self.layout()
        # The base tab's pieces move into the one frame; its page buttons and hint line are not used (one
        # page; More › Reset resets the tab).
        outer.removeItem(self.top)
        for widget in (self.message, self.stack):
            outer.removeWidget(widget)
        for widget in (self.pages, self.reset_button, self.note):
            widget.hide()
        self.scroll = OverlayScrollArea()
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(FRAME_GAP)
        self.frame = Card(padding=FRAME_PADDING, spacing=2)
        column.addWidget(self.frame)
        column.addStretch(1)
        self.scroll.setWidget(holder)
        outer.insertWidget(0, self.scroll, 1)
        self.name_picture = NamePicture()
        self.name_change = self._change_button('Change name', 'type', (
            ('Write a name…', page.change_name), ('Use another referee\'s name…', lambda: page.choose_existing('name'))),
            'Write a new name in the game\'s name picture, or use another referee\'s')
        self.align_name = self.name_change.menu().addAction('Align name to left', page.align_name_left)
        self.name_row = self._row('Name', self._beside(self.name_picture, self.name_change), NAME_TIP)
        self.name_row.reset_requested.connect(lambda: page.reset_art('name'))
        self.portrait = PortraitPlate(PORTRAIT)
        self.portrait_change = self._change_button('Change portrait', 'image', (
            ('Use a picture file…', page.change_portrait),
            ('Use another referee\'s portrait…', lambda: page.choose_existing('portrait'))),
            'Use a picture of yours, or another referee\'s portrait')
        self.portrait_row = self._row('Portrait', self._beside(self.portrait, self.portrait_change), PORTRAIT_TIP)
        self.portrait_row.reset_requested.connect(lambda: page.reset_art('portrait'))
        self.timing = DecimalBox(0, 600)
        self.timing.value_committed.connect(page.set_response)
        self.timing_row = self._row('Response Time', self.timing, RESPONSE_TIP)
        self.timing_row.reset_requested.connect(page.reset_response)
        self.frame.add(self.message)
        self.frame.add(self.stack)

    @staticmethod
    def _change_button(text, icon, choices, tooltip):
        """A Change button that opens its choices: a new picture, or one the game already has."""
        widget = button(text, icon, tooltip=tooltip)
        menu = QMenu(widget)
        for title, handler in choices:
            menu.addAction(title, handler)
        widget.setMenu(menu)
        return widget

    @staticmethod
    def _beside(picture, change):
        """A picture with its Change button beside it."""
        host = QWidget()
        line = QHBoxLayout(host)
        line.setContentsMargins(0, 4, 0, 4)
        line.setSpacing(12)
        line.addWidget(picture)
        line.addWidget(change, 0, Qt.AlignmentFlag.AlignVCenter)
        line.addStretch(1)
        return host

    def _row(self, title, control, tooltip):
        """A row of the frame, in the part rows' columns."""
        row = FieldRow(title, control, label_width=LABEL_WIDTH, extras_width=EXTRAS_WIDTH, tooltip=tooltip)
        row.english, row.tip = title, tooltip
        self.frame.add(row)
        return row

    def page_specs(self):
        return REFEREE_PAGES if self.page.modern else LEGACY_REFEREE_PAGES

    def _new_page(self):
        rows = _Rows()
        return rows, rows

    def _build(self):
        super()._build()
        from koctool.qt.pages.game_labels import caption
        for row in (self.name_row, self.portrait_row, self.timing_row):
            shown, hover = caption(row.english, self.page.modern, row.tip)       # 名前 where the game has it
            row.caption.setText(shown)
            row.caption.setToolTip(hover or '')
            row.setToolTip(hover or '')
        self.timing_row.setVisible(self.page.modern)        # Red / Green store no response time

    def refresh(self):
        self.refresh_profile()
        super().refresh()

    def refresh_profile(self):
        page = self.page
        r, i = page.model, page.identity
        art = getattr(r, 'art', None) if r is not None else None
        ready = art is not None and i is not None
        for kind, picture, change, row in (('name', self.name_picture, self.name_change, self.name_row),
                                           ('portrait', self.portrait, self.portrait_change, self.portrait_row)):
            crop = art.crop(kind, i) if ready else None
            change.setEnabled(crop is not None)         # (the page refuses while it loads or applies)
            image = page.art_picture(kind) if crop is not None else None
            if kind == 'name':
                self.align_name.setVisible(bool(ready and r.modern))
                self.align_name.setEnabled(image is not None)
                picture.set_image(image, crop.size if crop is not None else (160, 24))
            else:
                picture.set_image(image)
            state, resettable = page.art_state(kind) if crop is not None else ('', False)
            row.set_state(state, resettable)
            shared = [r.names[n] for n in art.sharing(kind, i)] if crop is not None else []
            picture.setToolTip((r.names[i] if ready else '') + (
                f'\nThe game shows the same picture for {", ".join(shared)}.' if shared else ''))
        if r is not None and i is not None and r.modern:
            default = r.default_parameter(i)
            value, saved = r.parameters[i], (r.saved_parameters[i] if r.saved(i) else None)
            self.timing.set_value(value)
            self.timing_row.set_state('changed' if value != saved else 'applied' if saved != default else '',
                                      value != default)


# ---------------------------------------------------------- existing pictures
class TextureSheetDialog(DialogBase):
    """A texture sheet as the game holds it (the user, 2026-10-18: a "View Texture" beside the choosers' game
    box, showing "the texture sheet for the text, image, portraits etc."): the picture at its own size (wheel
    zoom, double-click 1:1 / fit), its slots outlined faintly and the one chosen in the accent. Several sheets:
    a box to switch between them. ``sheets``: [(caption, PIL image, [boxes], [chosen boxes])]."""

    def __init__(self, page, title, sheets, subtitle=''):
        from PyQt6.QtWidgets import QComboBox
        from koctool.qt.imageview import ImageView
        super().__init__(page, title, subtitle)
        self.sheets = list(sheets)
        self.choice = QComboBox()
        for caption, image, _, _ in self.sheets:
            self.choice.addItem(f'{caption}  ·  {image.width} × {image.height}')
        self.choice.setVisible(len(self.sheets) > 1)
        self.choice.currentIndexChanged.connect(self._show)
        self.layout_.addWidget(self.choice)
        self.view = ImageView()
        self.view.setMinimumSize(560, 460)
        self.layout_.addWidget(self.view, 1)
        self.caption = label('', 'faint')
        self.layout_.addWidget(self.caption)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button('Close', clicked=self.accept))
        self.layout_.addLayout(row)
        first = next((n for n, sheet in enumerate(self.sheets) if sheet[3]), 0)
        self.choice.setCurrentIndex(first)
        self._show(first)
        self.resize(900, 760)

    def _show(self, index):
        if not 0 <= index < len(self.sheets):
            return
        caption, image, boxes, chosen = self.sheets[index]
        self.view.set_image(pil_to_qimage(image.convert('RGBA')), image)
        self.view.set_marks(boxes, chosen)
        self.caption.setText(f'{caption} · {image.width} × {image.height}' + (
            f' · {len(boxes)} slots, the one chosen outlined' if boxes else ''))
        if image.width <= 128 and image.height <= 128:       # (a small picture: shown larger to be seen)
            QTimer.singleShot(0, lambda: self.view.set_zoom(4.0))


def sheet_list(art, kind, chosen=None, *, original=False):
    """``TextureSheetDialog`` sheets of a ``referee_art.Art`` (names or portraits / menu pictures): each sheet
    texture its crops of ``kind`` are cut from, with their boxes; ``chosen``: the entry whose box is marked."""
    crops = art.names if kind == 'name' else art.portraits
    images = art.original_images if original else art.images
    mine = art.crop(kind, chosen, original=original) if chosen is not None else None
    found = []
    for entry in sorted({crop.entry for crop in crops if crop is not None}):
        image = images.get(entry)
        if image is None and getattr(art, 'disc', None) is not None:
            try:
                image = art.disc(entry)
            except Exception:
                image = None
        if image is None:
            continue
        boxes = sorted({crop.box for crop in crops if crop is not None and crop.entry == entry})
        found.append((f'file{entry:04X}', image, boxes, [mine.box] if mine is not None and mine.entry == entry else []))
    return found


class ExistingDialog(DialogBase):
    """Pick a referee portrait (or name picture) for the referee shown: every referee's slot in ID order, of
    this project (as it is now) or of another King of Colosseum disc. A slot the game leaves empty shows
    empty; picking this project's empties this referee's. A picture of another game is converted to this
    game's format by the page."""
    CHROME = 232            # the dialog around the list: titles, the game row, the buttons, margins
    TILE = (PORTRAIT, PORTRAIT)     # a picture's plate in the list
    ICON = 'whistle'                # on the plate of an empty slot
    OWNER = 'Referees'              # the page, for its messages

    def __init__(self, page, kind, choices, current=None):
        """``choices``: this project's [(referee, name, PIL picture or None: an empty slot)]; ``current``:
        the referee shown (their own slot is listed, and is not a choice)."""
        from koctool.qt.session import GAME_TITLES
        from koctool.qt.theme import GAME_ORDER
        from PyQt6.QtWidgets import QComboBox, QFormLayout
        portrait = kind != 'name'
        self.kind = kind
        title, subtitle, action = self._words()
        super().__init__(page, title, subtitle)
        self.kind, self.portrait, self.current = kind, portrait, current
        self.own = page.model.profile
        self.own_choices = list(choices)
        self.chosen = None
        self.game = self.own            # the game the list shows
        self._closed = False
        self.source = QComboBox()
        for serial in (self.own, *(s for s in GAME_ORDER if s != self.own)):
            self.source.addItem(GAME_TITLES[serial] + (' · this project' if serial == self.own else ''), serial)
        self.source.setToolTip('The game to take the picture from: this project, or another game\'s disc')
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        games = QHBoxLayout()
        games.setSpacing(8)
        games.addWidget(self.source, 1)
        self.view_button = button('View Texture', 'image', clicked=self._view_texture,
                                  tooltip='The texture sheet the game shown cuts these from, the one chosen outlined')
        games.addWidget(self.view_button)
        self.game_row = games           # (a page's chooser can add its own boxes beside the game's)
        form.addRow('Game', games)
        self.layout_.addLayout(form)
        self.list = QListWidget()           # (rows are measured anew per game: the name boxes differ)
        if portrait:
            from PyQt6.QtCore import QSize
            self.list.setViewMode(QListWidget.ViewMode.IconMode)
            self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
            self.list.setMovement(QListWidget.Movement.Static)
            self.list.setIconSize(QSize(*self.TILE))
            self.list.setGridSize(QSize(self.TILE[0] + 34, self.TILE[1] + 40))
            self.list.setWordWrap(True)
        else:
            self.list.setSpacing(2)
        self.list.itemDoubleClicked.connect(lambda *_: self.accept())
        self.list.currentItemChanged.connect(lambda *_: self.primary.setEnabled(self._choice() is not None))
        self.layout_.addWidget(self.list, 1)
        self.actions(action, self.accept)
        self.primary.setEnabled(False)
        # The game used last, when its disc has been read already (no question on opening).
        last = getattr(page, 'picker_game', None)
        self._show(self.own)
        if last != self.own and last in page.other_art:
            self.source.setCurrentIndex(self.source.findData(last))
            self._show(last)
        self.source.currentIndexChanged.connect(self._game_chosen)

    # ------------------------------------------------------------------ words
    def _words(self):
        """(title, the line under it, the confirming button) of the dialog."""
        portrait = self.kind != 'name'
        what = 'portrait' if portrait else 'name'
        return ('Choose a Portrait' if portrait else 'Choose a Name',
                f'Every referee\'s {what} slot, the empty ones too, of this project or of another King of '
                f'Colosseum disc. The one you pick is copied to this referee in this game\'s format.',
                'Use this portrait' if portrait else 'Use this name')

    def _tip(self, entry, name, picture, own, serial):
        """The hover text of a slot in the list."""
        from koctool.qt.session import GAME_TITLES
        return (f'{name} · ID {entry:04X}' + (' · empty slot' if picture is None else '')
                + (' · this referee' if own and entry == self.current else '')
                + ('' if own else f' · {GAME_TITLES[serial]}'))

    def _columns(self, count):
        """How many pictures to a row: every slot shows without scrolling (seven to eleven referees)."""
        return min(5, max(3, count))

    def _unreadable(self, exc):
        return f'The referee pictures of this disc could not be read:\n{exc}'

    def _art_of(self, serial):
        """(``referee_art.Art`` of the game shown, whether it is a disc's: its own pictures) or (None, False)."""
        if serial == self.own:
            return getattr(self.page.model, 'art', None), False
        found = self.page.other_art.get(serial)
        return (found[1] if isinstance(found, tuple) else getattr(found, 'art', None)), True

    def _sheets(self, serial):
        """The ``TextureSheetDialog`` sheets of the game shown, the slot of the entry chosen marked."""
        art, disc = self._art_of(serial)
        if art is None:
            return []
        item = self.list.currentItem()
        chosen = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        return sheet_list(art, self.kind, chosen, original=disc)

    def _view_texture(self):
        from koctool.qt.session import GAME_TITLES
        try:
            sheets = self._sheets(self.game)
        except Exception as exc:
            self.page.window.error(self.OWNER, f'The texture could not be shown:\n{exc}')
            return
        if not sheets:
            self.page.window.toast('There is no texture sheet to show for this game.', 'info')
            return
        TextureSheetDialog(self.page, 'View Texture', sheets,
                           f'{GAME_TITLES[self.game]}{" · this project" if self.game == self.own else ""}: the texture '
                           'these are cut from, as the game holds it.').exec()

    # ------------------------------------------------------------------ games
    def _game_chosen(self, index):
        serial = self.source.itemData(index)
        page = self.page
        if serial == self.game:
            return
        if serial == self.own or serial in page.other_art:
            self._show(serial)
            return
        path = page.other_disc(serial, self)
        if not path:
            self._back()
            return
        from koctool.qt.session import GAME_TITLES
        self._wait(f'Reading {GAME_TITLES[serial]}…')

        def done(_):
            if not self._closed:
                self._wait(None)
                self._show(serial)

        def failed(exc):
            if not self._closed:
                self._wait(None)
                self._back()
                page.window.error(self.OWNER, self._unreadable(exc))
        page.read_other(serial, path, done, failed)

    def _back(self):
        """The game box back on the game the list shows."""
        self.source.blockSignals(True)
        self.source.setCurrentIndex(self.source.findData(self.game))
        self.source.blockSignals(False)

    def _wait(self, text):
        self.source.setEnabled(text is None)
        self.list.setEnabled(text is None)
        if text is not None:
            self.list.clear()
            self.list.addItem(text)
            self.primary.setEnabled(False)

    def _choices(self, serial):
        """([(referee, name, picture or None)], {referee: box size}) of a game's slots."""
        page, kind = self.page, self.kind
        if serial == self.own:
            art = page.model.art
            return self.own_choices, {n: picture.size if picture is not None else art.crop(kind, n).size
                                      for n, _, picture in self.own_choices}
        names, art = page.other_art[serial]
        rows = [(n, name, art.picture(kind, n, original=True)) for n, name in enumerate(names)
                if art.crop(kind, n, original=True) is not None]
        return rows, {n: art.crop(kind, n, original=True).size for n, _, _ in rows}

    def _show(self, serial):
        """List the slots of game ``serial``."""
        from koctool.qt.session import GAME_TITLES
        from PyQt6.QtCore import QSize
        from PyQt6.QtGui import QIcon
        choices, sizes = self._choices(serial)
        portrait, own = self.portrait, serial == self.own
        self.game = serial
        self.page.picker_game = serial
        self.list.clear()
        if not portrait and sizes:
            self.list.setIconSize(QSize(max(size[0] for size in sizes.values()) + 2 * NamePicture.PAD[0],
                                        max(size[1] for size in sizes.values()) + 2 * NamePicture.PAD[1]))
        first = None
        room = max((size[0] for size in sizes.values()), default=0) + 2 * NamePicture.PAD[0] if not portrait else None
        for referee, name, picture in choices:
            item = QListWidgetItem(QIcon(self._tile(picture, portrait, sizes[referee], room)), name)
            item.setData(Qt.ItemDataRole.UserRole, referee)
            usable = self._usable(referee, picture, own)
            item.setData(Qt.ItemDataRole.UserRole + 1, usable)
            item.setToolTip(self._tip(referee, name, picture, own, serial))
            if portrait:
                item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            self.list.addItem(item)
            if first is None and (referee == self.current if own else usable):
                first = self.list.count() - 1
        columns = self._columns(len(choices))
        if portrait:
            width = (self.TILE[0] + 34) * columns + 70
            height = self.CHROME + (self.TILE[1] + 40) * ((len(choices) + columns - 1) // columns)
        else:
            self.list.ensurePolished()          # (the theme's row padding counts)
            pitch = self.list.sizeHintForRow(0) + 2 * self.list.spacing() if self.list.count() else 0
            width = max(532, self.list.iconSize().width() + 260)     # (the text above stays on two lines)
            height = self.CHROME - 10 + pitch * len(choices)
        self.resize(max(width, self.minimumWidth()), min(900, height))
        if self.list.count():                   # the list opens on the referee shown
            self.list.setCurrentRow(first or 0)
        self.primary.setEnabled(self._choice() is not None)

    def _usable(self, entry, picture, own):
        """Whether a slot of the list can be picked: this project's empty slot empties this referee's (their
        own is not a choice); another game's has nothing to bring."""
        return entry != self.current if own else picture is not None

    def _choice(self):
        """The referee picked, or None (nothing that can be used: this referee's own slot, or another
        game's empty one)."""
        item = self.list.currentItem()
        if item is None or not item.data(Qt.ItemDataRole.UserRole + 1):
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _tile(self, picture, portrait, box, room=None):
        """The picture as the page shows it: a portrait on its rounded plate, a name on its dark plate (at the
        size of its box in the texture, which is how large the game draws it). An empty slot (``picture``
        None; ``box``: its size) is the page's empty plate. ``room``: the width every name's tile takes, its
        plate at the left (the list's names then start in one column whatever their plates' widths)."""
        from PyQt6.QtGui import QPixmap
        image = pil_to_qimage(picture) if picture is not None else None
        if portrait:
            size = self.TILE
        else:
            size = (box[0] + 2 * NamePicture.PAD[0], box[1] + 2 * NamePicture.PAD[1])
        pixmap = QPixmap(max(size[0], room or 0) if not portrait else size[0], size[1])
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, size[0] - 1, size[1] - 1), 8 if portrait else 6, 8 if portrait else 6)
        painter.fillPath(path, QColor(theme.tokens().text_faint if portrait else theme.DARK.viewport))
        if image is None:
            if portrait:                        # the portrait plate's icon for no picture
                from koctool.qt import icons
                side = round(min(size) * 0.5)
                painter.drawPixmap((size[0] - side) // 2, (size[1] - side) // 2,
                                   icons.pixmap(self.ICON, theme.tokens().surface, side))
        elif portrait:
            painter.setClipPath(path)
            painter.drawImage(QRectF(0, 0, *size), image)
        else:
            painter.drawImage(NamePicture.PAD[0], NamePicture.PAD[1], image)
        painter.end()
        return pixmap

    def accept(self):
        referee = self._choice()
        if referee is not None:
            self.chosen = referee
            super().accept()

    def done(self, result):
        self._closed = True             # a disc still being read must not touch the closed dialog
        super().done(result)


# -------------------------------------------------------------- name dialog
class NameDialog(DialogBase):
    """Write a referee's name into the game's name picture: the text is drawn like the game's own names (set
    from the game's own drawings of its characters where the disc has them; a character it never drew is
    written with a font, fitted to the rows of the game's glyphs), and the preview is what the game will
    show. A picture of a name can be used instead."""

    def __init__(self, page, crop, template, style, text, current, sheet=None, *, render=None, unwritten=None,
                 title='Change Name', note='The name is written into the game\'s picture of it, in the game\'s style.',
                 placeholder='Referee name', action='Change name', lettering=False, latin_glyphs=None,
                 screen_render=None,screen_missing=None,fit_area=None, align_written_left=False, extra_lettering=None):
        """``render(text)``: the picture of ``crop``'s size for the text (a name picture by default); ``unwritten(
        text)``: its characters the game has no drawing of (Edit Mode's captions use both)."""
        super().__init__(page, title, note)
        from koctool.model import referee_art
        self.crop, self.style = crop, style
        self.render = render or (lambda text: referee_art.render_name(text, crop.size, style))
        def missing(text):
            if extra_lettering and self.lettering.currentData() == "extra":
                return extra_lettering[2](text)
            if screen_missing and self.lettering is not None and self.lettering.currentIndex()==2:return screen_missing(text)
            return ''.join(c for c in referee_art.unwritten(text,style) if not (latin_glyphs and self.lettering is not None and self.lettering.currentIndex()==1 and c in latin_glyphs))
        self.missing = unwritten or missing
        self.fitter = referee_art.Fitter(template, crop.box, sheet)
        self.align_written_left = align_written_left
        self.fit_area=fit_area
        self.picture = None             # the chosen picture, as the game will show it
        self.imported = None            # a picture used instead of written text
        self.setMinimumWidth(max(460, crop.size[0] + 80))
        self.edit = QLineEdit(text)
        self.edit.setPlaceholderText(placeholder)
        self.edit.textChanged.connect(self._typed)
        self.layout_.addWidget(self.edit)
        self.lettering=self.spacing=None
        if lettering:
            from PyQt6.QtWidgets import QComboBox,QSpinBox
            row=QHBoxLayout();row.addWidget(label('Lettering'))
            self.lettering=QComboBox();self.lettering.addItems(['Original wide cells','Compact Latin lettering'])
            self.lettering.setToolTip('Compact Latin reuses letters from existing English referee name pictures where available. Missing letters use the game-style renderer.')
            if screen_render:self.lettering.addItem('Screens editor lettering')
            if extra_lettering:
                self.lettering.addItem(extra_lettering[0], 'extra')
            self.lettering.setCurrentIndex(self.lettering.count() - 1)
            row.addWidget(self.lettering,1)
            row.addWidget(label('Letter spacing'))
            self.spacing=QSpinBox();self.spacing.setRange(0,8);self.spacing.setSuffix(' px');self.spacing.setValue(1)
            self.spacing.setEnabled(self.lettering.currentIndex()==1)
            row.addWidget(self.spacing);self.layout_.addLayout(row)
            def render_letters(text):
                if extra_lettering and self.lettering.currentData() == "extra":
                    return extra_lettering[1](text)
                if screen_render and self.lettering.currentIndex()==2:return screen_render(text)
                return referee_art.render_name(text,crop.size,style,compact_gap=self.spacing.value() if self.lettering.currentIndex()==1 else None,latin_glyphs=latin_glyphs)
            self.render=render_letters
        self.preview = NamePicture()
        self.preview.set_image(current, crop.size)
        self.layout_.addWidget(self.preview)
        self.unwritten = Alert('warning')               # characters the game has no drawing of
        self.unwritten.hide()
        self.layout_.addWidget(self.unwritten)
        self.written = None                             # the text written, once accepted
        self.error = label('', 'error', wrap=True)
        self.error.hide()
        self.layout_.addWidget(self.error)
        self.actions(action, self.accept, secondary=(('Use a picture…', 'image', self.pick_picture),))
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(120)
        self.timer.timeout.connect(self._render)
        if self.lettering is not None:
            def changed(*_):
                self.spacing.setEnabled(self.lettering.currentIndex()==1);self._typed()
            self.lettering.currentIndexChanged.connect(changed);self.spacing.valueChanged.connect(changed)
        self._render()
        self.edit.selectAll()

    def _typed(self, *_):
        self.imported = None
        self.timer.start()

    def _render(self):
        try:
            image = self.imported if self.imported is not None else self.render(self.edit.text())
            if self.fit_area is not None:
                from koctool.model.caption_bounds import fit_picture
                image=fit_picture(image,self.fit_area) or image
            if self.align_written_left and self.imported is None:
                from koctool.model.referee_art import left_align_referee_name
                image = left_align_referee_name(image)
            self.picture = self.fitter.fit(image)
            self.error.hide()
        except (ValueError, OSError) as exc:
            self.picture = None
            self.error.setText(str(exc))
            self.error.show()
        self.preview.set_image(self.picture, self.crop.size)
        self.primary.setEnabled(self.picture is not None)
        # A character the game never drew in this lettering is written with a font: said, so that its
        # different look is no surprise.
        missing = '' if self.imported is not None else self.missing(self.edit.text())
        if missing:
            several = len(missing) > 1
            self.unwritten.setText(f'The game has no drawing of {" ".join(missing)} in this lettering: '
                                   f'{"they are" if several else "it is"} written with a font instead.')
        if self.unwritten.isHidden() == bool(missing):
            self.unwritten.setVisible(bool(missing))
            self.layout_.activate()
            self.adjustSize()           # (as tall as what it shows: no gap when the line goes)

    def pick_picture(self):
        from PIL import Image, UnidentifiedImageError
        from koctool.model import referee_art
        path, _ = QFileDialog.getOpenFileName(self, 'Name Picture', '', IMAGES)
        if not path:
            return
        try:
            with Image.open(path) as image:
                image.load()
                self.imported = referee_art.picture_from(image, self.crop.size)
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            self.error.setText(f'This file is not a picture: {exc}')
            self.error.show()
            return
        self._render()

    def accept(self):
        self.timer.stop()
        self._render()
        if self.picture is not None:
            self.written = self.edit.text()     # (kept: the dialog's widgets go when it closes)
            super().accept()


class AddRefereeDialog(DialogBase):
    """A referee added to the game's own: his name, and whose appearance he starts with."""

    def __init__(self, page, names, current=0):
        from PyQt6.QtWidgets import QComboBox, QFormLayout
        super().__init__(page, 'Create new referee',
                         'The new referee comes after the game\'s own. He starts as a copy of another referee\'s '
                         'appearance and response time; his name is written into the game\'s name picture, and '
                         'his portrait is yours to choose.')
        self.setMinimumWidth(460)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText('Referee name')
        self.edit.setMaxLength(11)
        self.edit.textChanged.connect(self._typed)
        self.like = QComboBox()
        for n, name in enumerate(names):
            self.like.addItem(f'{name}', n)
        self.like.setCurrentIndex(max(0, min(current, len(names) - 1)))
        self.like.setToolTip('The referee whose appearance and response time the new one starts with')
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.addRow('Name', self.edit)
        form.addRow('Starts as', self.like)
        self.layout_.addLayout(form)
        self.error = label('', 'error', wrap=True)
        self.error.hide()
        self.layout_.addWidget(self.error)
        self.chosen = None              # (name, the referee he starts as), once accepted
        self.actions('Create referee', self.accept)
        self.primary.setEnabled(False)
        self.edit.setFocus()

    def name(self):
        return ''.join(self.edit.text().split())

    def source(self):
        return self.like.currentData()

    def accept(self):
        # The dialog is deleted when it closes (DialogBase): what was entered is kept for the page here.
        self.chosen = (self.name(), self.source())
        super().accept()

    def _typed(self, *_):
        from koctool.model import referees
        name, trouble = self.name(), ''
        try:
            if len(name.encode('cp932')) >= referees.NAME_ROOM:
                trouble = 'This name is too long (up to eleven full-width characters).'
        except UnicodeEncodeError:
            trouble = 'The game\'s text encoding has no such character.'
        self.error.setText(trouble)
        self.error.setVisible(bool(trouble))
        self.primary.setEnabled(bool(name) and not trouble)


# ------------------------------------------------------------- availability
class RefereeAvailabilityPopup(QFrame):
    """The Wrestlers availability popup for a referee: Available / Unlockable / Hidden and the stored flag
    value, in a small window under the availability badge. Edits are drafts like any other."""

    def __init__(self, page, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setProperty('card', True)
        self.page = page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(FRAME_PADDING, FRAME_PADDING, FRAME_PADDING, FRAME_PADDING)
        layout.setSpacing(6)
        self.avail_state = OptionCombo(AVAILABILITY_STATES, None, minimum_width=120)
        self.avail_code = OptionCombo((), None, minimum_width=90)
        self.avail_state.value_changed.connect(self._state_changed)
        self.avail_code.value_changed.connect(self._code_changed)
        self.avail_row = FieldRow('Availability', self.avail_state, self.avail_code, tooltip=AVAILABILITY_TIP,
                                  extras_width=0)
        self.avail_row.body.setStretch(0, 3)
        self.avail_row.body.setStretch(1, 2)
        self.avail_row.reset_requested.connect(page.reset_availability)
        layout.addWidget(self.avail_row)
        self.setFixedWidth(POPUP_WIDTH)

    def open_at(self, anchor):
        """Show under ``anchor`` (kept on its screen)."""
        self.refresh(force=True)
        self.adjustSize()
        position = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen().availableGeometry()
        position.setX(max(screen.left(), min(position.x(), screen.right() - self.width())))
        self.move(position)
        self.show()
        self.avail_state.setFocus()

    def refresh(self, force=False):
        if not (force or self.isVisible()):
            return
        page = self.page
        r, i = page.model, page.identity
        ready = r is not None and i is not None
        self.avail_state.setEnabled(ready)
        if not ready:
            self.avail_code.setEnabled(False)
            return
        codes = page.availability_codes(i)             # {state: [flag values]}
        value = r.flag(i)
        state = referee_state(value)
        self.avail_state.set_options([(s, text) for s, text in AVAILABILITY_STATES if s in codes or s == state], state)
        offered = list(codes.get(state, ()))
        if value not in offered:
            offered.insert(0, value)
        self.avail_code.set_options([(c, f'{c:04X}') for c in offered], value)
        self.avail_code.setEnabled(len(offered) > 1)
        tip = AVAILABILITY_TIP if r.modern else LEGACY_AVAILABILITY_TIP
        self.avail_row.setToolTip(tip)
        self.avail_row.caption.setToolTip(tip)
        stored, saved, native = r.flags[i], (r.saved_flags[i] if r.saved(i) else None), r.native_flag(i)
        self.avail_row.set_state('changed' if stored != saved else 'applied' if saved != native else '', stored != native)

    def _state_changed(self, state):
        page = self.page
        if page.model is None or page.identity is None:
            return
        if referee_state(page.model.flag(page.identity)) == state:
            return
        codes = page.availability_codes(page.identity).get(state)
        if codes:
            page.set_availability(codes[0])

    def _code_changed(self, value):
        if value is not None:
            self.page.set_availability(value)
