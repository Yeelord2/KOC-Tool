"""Arenas: the ring designs and venues of the game's settings screens.

The page is the Referees page's own parts (roster with ID and availability badges, header frame, the tab's one
frame of rows, the availability badge and its popup, the preview frame) fitted to arenas. A ring design
shows, as the game's settings screen shows them, the picture of its name and its menu picture (model.arena_art;
both can be changed, like a referee's name and portrait), then the parts it is made of: its models and its
texture pictures (model.arena_parts). The preview is the ring assembled as the game assembles it
(model.arena_preview), whole or one part alone.

A venue (they were on Edit Mode Parts with the rings until 2026-10-13) shows its name and its menu picture the
same way; it has no preview. KOC II's Spike Dome and Nippon Butokan are two and three of the game's twelve venue
choices (one per promotion that dresses the hall): each has its own name and picture rows.
"""
import copy
from threading import Event
from types import SimpleNamespace

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QStandardItem
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QMenu, QSizePolicy, QSplitter, QStackedWidget, QToolButton,
                             QVBoxLayout, QWidget)

from koctool.model.arena_records import BANKS, RINGS, TITLES, VENUES, ArenaRecords
from koctool.qt import theme
from koctool.qt.imageview import pil_to_qimage
from koctool.qt.pages.edit_mode_preview import PartPreview
from koctool.qt.pages.editor_base import EditorPage
from koctool.qt.pages.referee_widgets import (IMAGES, ExistingDialog, NameDialog, NamePicture, PortraitPlate,
                                              RefereeAppearanceTab)
from koctool.qt.pages.referees import RefereesPage
from koctool.qt.pages.wrestler_forms import AVAILABILITY_STATES
from koctool.qt.pages.wrestler_roster import KEY_ROLE, SEARCH_ROLE, SECTION_ROLE, RosterPanel
from koctool.qt.pages.wrestler_widgets import (EXTRAS_WIDTH, FRAME_GAP, FRAME_PADDING, LABEL_WIDTH, POPUP_WIDTH,
                                               TAB_MARGINS, AvailabilityButton, FieldRow, OptionCombo,
                                               OverlayScrollArea, TabStrip)
from koctool.qt.tasks import run_task
from koctool.qt.widgets import (AVAILABILITY_TEXT, Card, EmptyState, IconBadge, Segmented, button, label, set_icon,
                                tool_button)

GAME_NAMES = {'SLPM_656.02': 'King of Colosseum II', 'SLPM_651.76': 'King of Colosseum · Red',
              'SLPM_652.06': 'King of Colosseum · Green'}
PICTURE = 96            # the menu picture's plate: its height (the game's crop of it, whatever its size)
TEXTURE_HEIGHT = 120    # the ring's texture under the preview: a strip of this height (the view keeps the rest)
TEXTURE_LABEL = 76      # its row's caption
RING_NAME_AREA = (1, 1, 205, 23)


def referee_ring_name(captions, reference, value, size):
    """Use the referee screen lettering within the ring selector's name bar."""
    from PIL import Image
    image = captions.render(reference, value, RING_NAME_AREA)
    band = Image.new('RGBA', size)
    bounds = image.getchannel('A').getbbox()
    if bounds:
        left, top, right, bottom = RING_NAME_AREA
        ink = image.crop(bounds)
        fitted = min(ink.width, right - left), min(ink.height, bottom - top)
        if ink.size != fitted:
            ink = ink.resize(fitted, Image.Resampling.LANCZOS)
        band.paste(ink, (left, max(top, min(bounds[1], bottom - ink.height))))
    return band


ARENA_EXTRAS = 30       # a row's button beside its list: the link of the pieces the game draws from one file
ORIGIN = 'Arenas: a copy of the game\'s model file{:04X}'    # a piece's model file's note (model_value)
PIECE_WORDS = {'pad': ('corner pad', 'corner pads'), 'turnbuckle': ('turnbuckle', 'turnbuckles'),
               'post': ('corner post', 'corner posts'), 'extra': ('extra pad', 'extra pads')}   # (a kind of piece, said)
DRIFT = 40             # how far a texture's colours move when its 256 are chosen again for a picture put in it:
#                         on average a level or so, a few texels in a hundred up to 50 (a ring's mat when another
#                         ring's apron, all other colours, comes in)


def _differs(now, disc):
    """Whether two texture pictures (or the same texels of two) differ by more than choosing the texture's
    256 colours again moves them."""
    import numpy as np
    gap = np.abs(np.asarray(now, np.float32)[..., :3] - np.asarray(disc, np.float32)[..., :3]).max(-1)
    return bool(gap.size) and (float(gap.mean()) > 3.0 or float((gap > DRIFT).mean()) > 0.02)
TAB_TITLES = {RINGS: ('リング', 'Ring'), VENUES: ('試合会場', 'Venue')}      # the settings screen's own captions
NAME_TIP = ('The picture of this ring\'s name on the game\'s settings screens, at the game\'s crop. Change name… '
            'writes a new one in the game\'s lettering.')
PICTURE_TIP = ('This ring\'s picture on the game\'s settings screens, at the game\'s crop. Change picture… puts a '
               'picture of yours in its place, makes it from the ring\'s own mat and apron, or brings another ring\'s.')
AVAILABILITY_TIP = ('Whether this choice is offered on the settings screens: always, by the game\'s own rule '
                    '(its unlock, its mode limits), or never.')


def arena_key(bank, index):
    """The roster key of a ring design or venue (rosters are keyed by pairs)."""
    return (bank, index)


# ------------------------------------------------------------------- roster
class ArenaRoster(RosterPanel):
    """The Wrestlers roster as two plain lists (the box over the search chooses ring designs or venues):
    name, ID and availability badge."""

    def __init__(self, page, parent=None):
        super().__init__(page, parent)
        self.title.setText('ARENAS')
        self.database.setToolTip('Ring designs or venues')
        self.tree.flat = True
        self.tree.setRootIsDecorated(False)

    def load(self, model, current=None):
        self._loading = True
        scroll = self.tree.verticalScrollBar().value()
        shown = self.database.currentData()
        try:
            self.model.clear()
            self.model.setHorizontalHeaderLabels(['Arena', 'ID', ''])
            self._size_columns()
            self.items, self.status_items, self.id_items, self.group_items, self.states = {}, {}, {}, [], {}
            for bank in BANKS:
                for index, name in enumerate(model.titles[bank]):
                    key = arena_key(bank, index)
                    # (the ring's own English, which tells apart rings of one name — Green's three 新日本 — and the
                    # game text's English where a ring has none)
                    from koctool.model.caption_english import describe
                    own = model.english[bank][index]
                    english = own if own and own != name else (describe(name.strip()) or own)
                    item = QStandardItem(name)
                    item.setToolTip(f'{name}' + (f'\n{english}' if english != name else '') + f'\nID {index:04X}')
                    ident = QStandardItem(f'{index:04X}')
                    badge = QStandardItem('')
                    for cell in (item, ident, badge):
                        cell.setData(key, KEY_ROLE)
                        cell.setData(TITLES[bank], SECTION_ROLE)
                    item.setData(f'{name} {english} {index:04x} {index}'.casefold(), SEARCH_ROLE)
                    self.model.appendRow([item, ident, badge])
                    self.items[key], self.id_items[key], self.status_items[key] = [item], [ident], [badge]
            self.database.blockSignals(True)
            self.database.clear()
            for bank in BANKS:
                self.database.addItem(f'{TITLES[bank]} ({model.count(bank)})', TITLES[bank])
            self.database.setCurrentIndex(max(0, self.database.findData(shown)))
            self.database.blockSignals(False)
            self._apply_filter()
            self._count(model)
            self._restyle()
            self._repaint_marks()
        finally:
            self._loading = False
        if current is not None:
            self.select(current, emit=False)
        self.tree.doItemsLayout()
        self.tree.verticalScrollBar().setValue(scroll)

    def _count(self, model):
        bank = next((b for b in BANKS if TITLES[b] == self.database.currentData()), RINGS)
        count = model.count(bank)
        what = 'ring design' if bank == RINGS else 'venue'
        self.count.setText(f'{count} {what}{"s" if count != 1 else ""}')

    def _filter_changed(self, *args):
        super()._filter_changed(*args)
        if self.page.model is not None and not self._loading:
            self._count(self.page.model)
            self.page._refresh_new_ring()


# -------------------------------------------------------------- availability
class ArenaAvailabilityPopup(QFrame):
    """The availability popup for a ring design or venue, under the availability badge: always available, by
    the game's own rule, or hidden. Edits are drafts like any other."""

    def __init__(self, page, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setProperty('card', True)
        self.page = page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(FRAME_PADDING, FRAME_PADDING, FRAME_PADDING, FRAME_PADDING)
        layout.setSpacing(6)
        self.avail_state = OptionCombo(AVAILABILITY_STATES, None, minimum_width=120)
        self.avail_state.value_changed.connect(self._state_changed)
        self.avail_row = FieldRow('Availability', self.avail_state, tooltip=AVAILABILITY_TIP, extras_width=0)
        self.avail_row.reset_requested.connect(page.reset_availability)
        layout.addWidget(self.avail_row)
        self.setFixedWidth(POPUP_WIDTH)

    def open_at(self, anchor):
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
            return
        bank = r.bank
        codes, state = r.codes(bank, i), r.state(bank, i)
        self.avail_state.set_options([(s, text) for s, text in AVAILABILITY_STATES if s in codes or s == state], state)
        value, saved, native = r.flag(bank, i), r.saved_flags[bank][i], r.native[bank][i]
        self.avail_row.set_state('changed' if value != saved else 'applied' if saved != native else '',
                                 value != native)

    def _state_changed(self, state):
        page = self.page
        r, i = page.model, page.identity
        if r is None or i is None or r.state(r.bank, i) == state:
            return
        value = r.codes(r.bank, i).get(state)
        if value is not None:
            page.set_availability(value)


# ------------------------------------------------------------------ preview
class RingView(PartPreview):
    """The part preview showing a ring, or one piece of it alone."""

    def __init__(self, parent=None):
        # (no layer list and no texture strip: the ring's texture stands under the view, with its Change button)
        super().__init__(parent, layers=False, textures=False, compact=True)
        self._subject = None                    # (ring, piece or None) shown last

    def show_ring(self, result, alone=False, subject=None):
        """``subject``: (ring, the piece shown alone or None). The camera fits another ring or piece; the same
        one keeps the view the user has (a model changed or tried in its list: the user did not want the
        camera put back each time, 2026-10-15)."""
        if subject is None or subject != self._subject:
            self._scope = None
        self._subject = subject
        self.show_result(result, False, isolated=alone)


class TexturePlate(QWidget):
    """A ring's texture picture under the preview, in its own shape, in a strip of one height whatever the
    picture (the view above keeps its size: the user, 2026-10-18)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image, self.ratio = None, 0.5
        self.marks = ()                         # (left, top, right, bottom) in parts of the picture: the piece chosen
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        policy.setRetainSizeWhenHidden(True)
        self.setSizePolicy(policy)
        self.setFixedHeight(TEXTURE_HEIGHT)
        theme.follow(self, self.update)

    def set_image(self, image):
        """``image``: PIL image, or None."""
        self.image = pil_to_qimage(image) if image is not None else None
        self.ratio = image.height / image.width if image is not None else 0.5
        self.update()

    def set_marks(self, marks):
        """Boxes to outline on the picture (the part of it the piece chosen is painted from)."""
        marks = tuple(marks or ())
        if marks != self.marks:
            self.marks = marks
            self.update()

    def sizeHint(self):
        return QSize(320, TEXTURE_HEIGHT)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        wide = min(self.width(), round(self.height() / self.ratio))          # the picture's shape, in the middle
        box = QRectF((self.width() - wide) / 2, 0, wide, self.height())
        path = QPainterPath()
        path.addRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.fillPath(path, QColor(theme.tokens().text_faint))
        if self.image is not None:
            painter.setClipPath(path)
            painter.drawImage(box, self.image)
            if self.marks:
                pen = QPen(QColor(theme.tokens().accent), 2)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                for left, top, right, bottom in self.marks:
                    painter.drawRoundedRect(QRectF(box.left() + left * box.width(), box.top() + top * box.height(),
                                                   (right - left) * box.width(), (bottom - top) * box.height()), 3, 3)
        painter.end()


class TextureRow(FieldRow):
    """A texture picture of the ring under the preview: what it is, and its Change button (a picture file,
    another ring's mat and apron, or this one saved as a file to paint over)."""

    def __init__(self, page, index):
        host = QWidget()
        line = QHBoxLayout(host)
        line.setContentsMargins(0, 1, 0, 1)
        line.setSpacing(8)
        self.text = label('', 'muted')
        line.addWidget(self.text, 1)
        self.change = RefereeAppearanceTab._change_button('Change texture', 'image', (
            ('Use a picture file…', lambda: page.change_part(self.key)),
            ('Use another ring\'s…', lambda: page.another_rings(self.key)),
            ('Save this picture as a file…', lambda: page.save_part(self.key))),
            'Put a picture of yours in this texture\'s place, bring the mat and apron of another ring (of this '
            'project or of another King of Colosseum game), or save it as a file to work on; or the same for the '
            'piece chosen in the list alone')
        # (the piece chosen in the list: its own part of the texture, under the texture's own choices)
        menu = self.change.menu()
        self.piece_line = menu.addSeparator()
        self.piece_actions = [menu.addAction('', lambda n=n: page.piece_action(n)) for n in range(3)]
        menu.aboutToShow.connect(self._piece_menu)
        line.addWidget(self.change)
        super().__init__('Texture', host, label_width=TEXTURE_LABEL, extras_width=0,
                         tooltip='The picture the ring\'s mat, apron and corner pieces are painted from')
        self.page, self.index, self.key = page, index, None
        self.reset_requested.connect(lambda: page.reset_part(self.key))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        policy = self.sizePolicy()
        policy.setRetainSizeWhenHidden(True)        # (a ring with one texture keeps the second row's room)
        self.setSizePolicy(policy)

    def _piece_menu(self):
        titles = self.page.piece_actions()
        self.piece_line.setVisible(bool(titles))
        for n, action in enumerate(self.piece_actions):
            action.setVisible(n < len(titles))
            if n < len(titles):
                action.setText(titles[n])

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.page.show_texture(self.index)
        super().mousePressEvent(event)


class RingPreview(QWidget):
    """The preview frame's content: the Ring / Part switch, the 3D view (with the open-in-the-Model-viewer icon in
    its corner), and under it the ring's texture with its Change button. (No ring name: it is in the page's bar, the
    user, 2026-10-20.)"""

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addStretch(1)
        self.scope = Segmented((('ring', 'Ring', 'The whole ring, as the game puts it together'),
                                ('part', 'Part', 'The piece chosen in the list, alone; a model picked in its list '
                                                 'shows here while the list is open')), 'ring')
        self.scope.changed.connect(lambda *_: page.request_preview())
        head.addWidget(self.scope)
        layout.addLayout(head)
        self.view = RingView()
        layout.addWidget(self.view, 1)
        from koctool.qt.parts_overlay import models_button
        self.model_button = models_button(page.window, self.view.view, lambda: page.name_label.text())
        self.plate = TexturePlate()
        self.plate.setToolTip('The ring\'s texture picture')
        layout.addWidget(self.plate)
        self.rows = [TextureRow(page, index) for index in range(2)]       # (a ring with extra pads has two)
        for row in self.rows:
            layout.addWidget(row)

    def set_part_available(self, available):
        self.scope.buttons['part'].setEnabled(available)
        if not available and self.scope.value() == 'part':
            self.scope.set_value('ring')

    def refresh_textures(self):
        """The ring's texture pictures under the view, as the drafts have them."""
        page = self.page
        pictures = page.pictures()
        shown = min(page.texture_shown, len(pictures) - 1) if pictures else None
        self.plate.setVisible(bool(pictures))
        if pictures:
            from koctool.ui.texture_display import display_rgba
            self.plate.set_image(display_rgba(pictures[shown].image, ignore_ps2=True))
            self.plate.set_marks(page.texture_marks(pictures[shown]))
        for index, row in enumerate(self.rows):
            picture = pictures[index] if index < len(pictures) else None
            row.setVisible(picture is not None)
            if picture is None:
                continue
            row.key = ('texture', picture.number, picture.index)
            row.caption.setText('Texture' if len(pictures) == 1 else f'Texture {index + 1}')
            row.text.setText(f'{picture.file}  ·  {picture.size[0]} × {picture.size[1]}')
            row.text.setToolTip(f'{picture.file}: {picture.size[0]} × {picture.size[1]}, {1 << picture.bits} colours')
            row.set_state(*page.part_state(row.key))
            row.change.setEnabled(not page.busy)
            font = row.caption.font()
            font.setBold(len(pictures) > 1 and index == shown)
            row.caption.setFont(font)

    def dispose(self):
        self.view.dispose()


# --------------------------------------------------------------------- tab
class PicturePlate(PortraitPlate):
    """The portrait plate for pictures that are not square (a venue's menu picture, a ring's texture): the
    plate takes the picture's shape."""

    def __init__(self, size, radius=8, icon='image'):
        super().__init__(size[1], radius, None, icon)
        self.set_shape(size)

    def set_shape(self, size):
        if (self.width(), self.height()) != tuple(size):
            self.setFixedSize(*size)
            self._scaled = None
            self.update()


class _Rows(QWidget):
    def __init__(self):
        super().__init__()
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(2)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)


class ModelCombo(OptionCombo):
    """The list of the game's models for a piece of the ring: it says when it opens and closes, and which
    model the pointer is on, so that the preview can show it."""
    opened = pyqtSignal()
    closed = pyqtSignal()
    hovered = pyqtSignal(object)
    focused = pyqtSignal()                      # (a first click: the piece chosen, the list not opened)

    WHEEL_SETTLE = 450  # ms: a model stepped to with the wheel is chosen when the wheel has stopped this long

    def __init__(self, parent=None):
        super().__init__(parent=parent, minimum_width=200)
        self.highlighted.connect(self._highlighted)
        from PyQt6.QtCore import QTimer
        self._wheel = 0
        self._settle = QTimer(self)
        self._settle.setSingleShot(True)
        self._settle.setInterval(self.WHEEL_SETTLE)
        self._settle.timeout.connect(self._wheel_chosen)

    def wheelEvent(self, event):
        """The wheel steps the list's model as the box shows it, the Part view showing it; it is put in the ring
        when the wheel stops (each choice is a model put in the ring: not one per notch)."""
        if self.view().isVisible() or not self.isEnabled() or not self.options:
            super().wheelEvent(event)
            return
        event.accept()
        self._wheel += event.angleDelta().y()
        if abs(self._wheel) < 120:
            return
        steps, self._wheel = int(self._wheel / 120), self._wheel % 120 if self._wheel > 0 else -(-self._wheel % 120)
        index = max(0, min(len(self.options) - 1, self.currentIndex() - steps))
        if index == self.currentIndex():
            return
        self.focused.emit()                     # (the piece chosen, as a click on its list would)
        self.blockSignals(True)
        self.setCurrentIndex(index)
        self.blockSignals(False)
        self.hovered.emit(self.options[index][0])
        self._settle.start()

    def _wheel_chosen(self):
        index = self.currentIndex()
        if 0 <= index < len(self.options) and self.isEnabled():
            self._activated(index)
        self.closed.emit()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit()

    def _highlighted(self, index):
        if 0 <= index < len(self.options):
            self.hovered.emit(self.options[index][0])

    def showPopup(self):
        self.opened.emit()
        super().showPopup()

    def hidePopup(self):
        super().hidePopup()
        self.closed.emit()


class ModelRow(FieldRow):
    """One piece of the ring: the model it is drawn from, chosen from the game's models of that kind (KOC II: with
    its texels, into the ring's second texture; Red / Green: with its own files). A first click on its list
    chooses the piece: the list is outlined, the Part view shows it and its part of the texture is marked; a click
    on the outlined list (or on its arrow) opens it. The pieces the game draws from one file have a link
    button."""

    def __init__(self, page, part):
        self.combo = ModelCombo()
        super().__init__(part.title, self.combo, label_width=LABEL_WIDTH, extras_width=ARENA_EXTRAS)
        self.page, self.part = page, part
        self.link_button = self.add_extra(tool_button('link', '', lambda: page.toggle_link(self.part)))
        self.link_button.hide()
        # (the default tool-button padding left the icon a few pixels across, like the reset button's)
        self.link_button.setProperty('compact', True)
        self.link_button.setFixedSize(26, 26)
        self.combo.value_changed.connect(lambda value: page.choose_model(self.part, value))
        self.combo.focused.connect(lambda: page.select_part(self.part.key))
        self.combo.opened.connect(lambda: page.select_part(self.part.key))
        self.combo.hovered.connect(lambda value: page.preview_model(self.part, value))
        self.combo.closed.connect(lambda: page.preview_model(self.part, None))
        self.reset_requested.connect(lambda: page.reset_piece(self.part))
        # (only the list chooses the piece: the row around it is not clickable, the user, 2026-10-18)

    def set_chosen(self, chosen):
        """The piece chosen: its list outlined as a selected box is (not its caption made bold)."""
        if (self.combo.property('selected') is True) != chosen:
            self.combo.setProperty('selected', chosen)
            style = self.combo.style()
            style.unpolish(self.combo)
            style.polish(self.combo)
            self.combo.update()


class ArenaPicker(ExistingDialog):
    """The Referees page's chooser of an existing picture, for the Arenas page: the names or the menu pictures
    of this project's rings (or venues), or of another King of Colosseum disc; or the rings themselves, whose
    mat and apron are brought into the ring shown."""
    ICON = 'image'
    OWNER = 'Arenas'

    def __init__(self, page, kind, choices, current=None, *, bank=RINGS, tile=None, parts=('mat', 'apron'), piece=None,
                 pieces=()):
        """``piece``: the Part whose texture is chosen ('piece'); ``pieces``: [(key, title)] of the pieces whose
        textures it can take (every corner's of its kind), the Piece box beside the game's."""
        self.bank, self.parts, self.piece = bank, tuple(parts), piece
        self.piece_key = piece.key if piece is not None else None      # (the piece the list shows the rings')
        self.piece_titles = dict(pieces) or ({piece.key: piece.title} if piece is not None else {})
        self.piece_box = None
        self._keep = None
        if tile is not None:
            self.TILE = tile
        super().__init__(page, kind, choices, current)
        if kind == 'piece' and pieces:
            from PyQt6.QtWidgets import QComboBox, QLabel
            self.piece_box = QComboBox()
            for key, title in pieces:
                self.piece_box.addItem(title, key)
            self.piece_box.setCurrentIndex(max(0, self.piece_box.findData(self.piece_key)))
            self.piece_box.setToolTip(f'Whose texture to take: any corner\'s {PIECE_WORDS.get(piece.kind, ("piece",))[0]}, '
                                      f'not only {piece.title}\'s')
            self.piece_box.setMinimumWidth(150)
            self.game_row.insertWidget(1, QLabel('Piece'))
            self.game_row.insertWidget(2, self.piece_box)
            self.piece_box.currentIndexChanged.connect(self._piece_chosen)

    def _words(self):
        what = 'ring' if self.bank == RINGS else 'venue'
        if self.kind == 'piece':
            noun, plural = PIECE_WORDS.get(self.piece.kind, ('piece', 'pieces'))
            article = 'an' if noun[0] in 'aeiou' else 'a'
            return (f'Choose {article} {noun.title()}',
                    f'Every ring\'s {plural}, any corner\'s (the Piece box), of this project or of another King of '
                    f'Colosseum disc. The texture of the one you pick is put in this ring\'s {self.piece.title}, in '
                    'this game\'s colours; the rest of the ring stays this ring\'s.', 'Use this texture')
        if self.kind == 'texture':
            what = {('mat',): 'mat', ('apron',): 'apron'}.get(self.parts, 'mat and the apron')
            return ('Choose a Ring', f'The rings of this project or of another King of Colosseum disc. The {what} of the '
                    'one you pick is painted into this ring\'s texture, in this game\'s colours; the rest of the ring '
                    'stays this ring\'s.', 'Use this ring\'s')
        if self.kind == 'name':
            return ('Choose a Name', f'The {what} names of this project, the empty lines too, or of another King of '
                    'Colosseum disc. The one you pick is set as this game sets its names.', 'Use this name')
        return ('Choose a Picture', f'The {what} pictures of this project, the empty ones too, or of another King of '
                'Colosseum disc. The one you pick is laid out and toned as this game\'s own.', 'Use this picture')

    def _tip(self, entry, name, picture, own, serial):
        from koctool.qt.session import GAME_TITLES
        english = self.page.picker_english(serial, self.kind, self.bank, entry)
        piece = f' · {self.piece_titles.get(self.piece_key, "")}' if self.kind == 'piece' else ''
        shown = own and entry == self.current and (self.kind != 'piece' or self.piece_key == self.piece.key)
        return (name + piece + (' · empty' if picture is None else '') + (' · the one shown' if shown else '')
                + ('' if own else f' · {GAME_TITLES[serial]}') + (f'\n{english}' if english and english != name else ''))

    def _usable(self, entry, picture, own):
        if self.kind != 'piece':
            return super()._usable(entry, picture, own)
        # (a piece: one with a texture; this ring's own other corners too, not the piece itself)
        return picture is not None and not (own and entry == self.current and self.piece_key == self.piece.key)

    def _piece_chosen(self, index):
        """Another corner's piece in the Piece box: the list shows the rings' textures of it, the ring picked
        kept picked."""
        key = self.piece_box.itemData(index)
        if key is None or key == self.piece_key:
            return
        item = self.list.currentItem()
        self._keep = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        self.piece_key = key
        self._show(self.game)

    def _read_pieces(self, serial):
        """The rings' pictures of the corner in the Piece box read first (off the UI thread), then shown."""
        key = self.piece_key
        self.game = serial
        self._wait('Reading the rings\' textures…')

        def done(_):
            if not self._closed:
                self._wait(None)
                if self.piece_key == key and self.game == serial:
                    self._show(serial)

        def failed(exc):
            if not self._closed:
                self._wait(None)
                self.page.window.error(self.OWNER, f'The rings\' textures could not be read:\n{exc}')
        self.page.read_pieces(serial, key, done, failed)

    def _wait(self, text):
        super()._wait(text)
        if self.piece_box is not None:
            self.piece_box.setEnabled(text is None)

    RING_CHOICES = 27       # KOC II's ring designs: every ring chooser is the size KOC II's needs, whatever the
    #                         game shown (the user, 2026-10-18: "all windows for the ring textures to be the same
    #                         size as the KOC2 version")

    def _columns(self, count):
        if self.bank == RINGS:
            count = self.RING_CHOICES
        return min(7, max(3, count)) if count > 15 else min(5, max(3, count))

    def _show(self, serial):
        if self.kind == 'piece' and not self.page.pieces_read(serial, self.piece_key):
            self._read_pieces(serial)           # (another corner's, or another disc's: read first)
            return
        super()._show(serial)
        keep, self._keep = self._keep, None     # (the ring picked before another corner was chosen)
        for n in range(self.list.count() if keep is not None else 0):
            found = self.list.item(n)
            if found.data(Qt.ItemDataRole.UserRole) == keep and found.data(Qt.ItemDataRole.UserRole + 1):
                self.list.setCurrentRow(n)
                break
        if self.bank != RINGS:
            return
        count = self.RING_CHOICES
        if self.portrait:
            columns = self._columns(count)
            width = (self.TILE[0] + 34) * columns + 70
            height = self.CHROME + (self.TILE[1] + 40) * ((count + columns - 1) // columns)
        else:                                   # (KOC II's name lines: 256 wide)
            from koctool.model.arena_art import LINE
            from koctool.qt.pages.referee_widgets import NamePicture
            self.list.ensurePolished()
            pitch = self.list.sizeHintForRow(0) + 2 * self.list.spacing() if self.list.count() else 0
            width = max(532, LINE[0] + 2 * NamePicture.PAD[0] + 260)
            height = self.CHROME - 10 + pitch * count
        self.resize(max(width, self.minimumWidth()), min(900, height))

    def _unreadable(self, exc):
        return f'The arenas of this disc could not be read:\n{exc}'

    def _choices(self, serial):
        page, kind = self.page, self.kind
        if kind == 'piece':                     # (this project's too: of the corner in the Piece box)
            rows = page.piece_entries(serial, self.piece_key)
        elif serial == self.own:
            rows = self.own_choices
        else:
            rows = page.picker_entries(serial, kind, self.bank)
        sizes = {entry: picture.size if picture is not None else page.picker_size(kind, self.bank) for entry, _, picture in rows}
        return rows, sizes

    def _art_of(self, serial):
        if serial == self.own:
            return self.page.model.art, False
        source = self.page.other_art.get(serial)
        return (source.art.get(self.bank) if source is not None else None), True

    def _sheets(self, serial):
        if self.kind not in ('texture', 'piece'):
            return super()._sheets(serial)
        item = self.list.currentItem()
        ring = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        if ring is None:
            return []
        return self.page.ring_texture_sheets(serial, ring, self.piece_key if self.kind == 'piece' else None)


class ArenaTab(QWidget):
    """Everything about a ring design or a venue in one frame: the name picture and the menu picture of the
    game's settings screens (each at the game's crop, with its Change button), then a ring's models and its
    texture pictures. A venue the game dresses for its promotions (KOC II's Spike Dome, Nippon Butokan) is
    several of the game's venue choices: each has its name and its picture."""
    title = 'Ring'
    preview = True
    PAIRS = 3           # name and menu picture rows kept: a venue is at most three of the game's choices
    _change_button = staticmethod(RefereeAppearanceTab._change_button)
    _beside = staticmethod(RefereeAppearanceTab._beside)

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.shown = None               # (bank, index) the part rows were built for
        self.part_rows = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(*TAB_MARGINS)
        outer.setSpacing(FRAME_GAP)
        self.scroll = OverlayScrollArea()
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(FRAME_GAP)
        self.frame = Card(padding=FRAME_PADDING, spacing=2)
        column.addWidget(self.frame, 1)         # (down to the bottom, like the list and the preview beside it)
        self.scroll.setWidget(holder)
        outer.addWidget(self.scroll, 1)
        self.pairs = [self._pair(which) for which in range(self.PAIRS)]
        first = self.pairs[0]
        self.name_picture, self.name_change, self.name_row = first.name_picture, first.name_change, first.name_row
        self.picture, self.picture_change, self.picture_row = first.picture, first.picture_change, first.picture_row
        self.rows = _Rows()
        self.frame.add(self.rows)
        self.has_rows = False           # whether the arena shown has anything in the frame
        self.empty = EmptyState('map', '', '')          # ... else this (Red / Green: nothing more is read)
        self.empty.body.setWordWrap(False)              # (one line, whole: a wrapped one is cut to its first)
        self.empty.body.setMaximumWidth(16777215)
        self.empty.hide()
        self.frame.body.addWidget(self.empty, 1)
        self.frame.body.addStretch(1)

    def _pair(self, which):
        """The name row and the menu picture row of the arena's picture ``which`` (0: a ring's, a venue's
        first)."""
        page = self.page
        pair = SimpleNamespace()
        pair.name_picture = NamePicture()
        pair.name_change = self._change_button('Change name', 'type', (
            ('Write a name…', lambda: page.change_name(which)),
            ('Use another ring\'s name…', lambda: page.choose_existing('name', which))),
            'Write a new name in the game\'s name picture, or bring one from another ring or another King of '
            'Colosseum game')
        pair.name_other = pair.name_change.menu().actions()[1]
        pair.name_row = self._row('Name', self._beside(pair.name_picture, pair.name_change), NAME_TIP)
        pair.name_row.reset_requested.connect(lambda: page.reset_art('name', which))
        pair.picture = PicturePlate((PICTURE, PICTURE))
        pair.picture_change = self._change_button('Change picture', 'image', (
            ('Use a picture file…', lambda: page.change_picture(which)),
            ('Make it from the ring\'s texture', lambda: page.picture_from_texture()),
            ('Use another ring\'s picture…', lambda: page.choose_existing('portrait', which))),
            'Use a picture of yours as the menu picture, make it from the ring\'s own mat and apron, or bring one '
            'from another ring or another King of Colosseum game')
        pair.picture_made, pair.picture_other = pair.picture_change.menu().actions()[1:3]
        pair.picture_row = self._row('Menu Picture', self._beside(pair.picture, pair.picture_change), PICTURE_TIP)
        pair.picture_row.reset_requested.connect(lambda: page.reset_art('portrait', which))
        return pair

    def _row(self, title, control, tooltip):
        row = FieldRow(title, control, label_width=LABEL_WIDTH, extras_width=ARENA_EXTRAS, tooltip=tooltip)
        self.frame.add(row)
        return row

    def load(self):
        self.refresh()

    def refresh(self):
        page = self.page
        r, i = page.model, page.identity
        art = r.art if r is not None else None
        slots = page.slots() if art is not None else ()
        names = r.picture_names.get(r.bank) if r is not None else None
        self.frame.setVisible(r is not None and i is not None)
        pictures = 0
        for which, pair in enumerate(self.pairs):
            slot = slots[which] if which < len(slots) else None
            for kind, picture, change, row, caption in (
                    ('name', pair.name_picture, pair.name_change, pair.name_row, 'Name'),
                    ('portrait', pair.picture, pair.picture_change, pair.picture_row, 'Menu Picture')):
                crop = art.crop(kind, slot) if slot is not None else None
                row.setVisible(crop is not None)
                if crop is None:
                    continue
                pictures += 1
                row.caption.setText(f'{caption} {which + 1}' if len(slots) > 1 else caption)
                ring = r.bank == RINGS
                pair.name_other.setText('Use another ring\'s name…' if ring else 'Use another venue\'s name…')
                pair.picture_other.setText('Use another ring\'s picture…' if ring else 'Use another venue\'s picture…')
                pair.picture_made.setVisible(ring)
                change.setEnabled(not page.busy)
                image = page.art_picture(kind, which)
                if kind == 'name':
                    picture.set_image(image, crop.size)
                else:
                    picture.set_shape((round(PICTURE * crop.size[0] / crop.size[1]), PICTURE))
                    picture.set_image(image)
                row.set_state(*page.art_state(kind, which))
                # (Red / Green's three New Japan designs show one name line: a new name is the three's)
                english = r.english[r.bank]
                shared = [english[n] for n in art.sharing(kind, slot) if ring and n < len(english)]
                said = names[slot] if names else r.names[i]
                picture.setToolTip(said + (f'\n{english[i]}' if ring and english[i] != said else '') + (
                    f'\nThe game shows this {"name" if kind == "name" else "picture"} for {", ".join(shared)} too: '
                    'a change here is theirs as well.' if shared else ''))
        self._parts()
        self.has_rows = bool(pictures or self.part_rows)
        self.empty.setVisible(not self.has_rows)
        if not self.has_rows and r is not None and i is not None:
            self.empty.set_text(r.names[i], 'The tool reads only the availability and the model of this game\'s rings.'
                                if r.bank == RINGS else 'The tool reads only the availability of this game\'s venues.')

    def set_busy(self, busy):
        """The Change buttons and the model lists follow the page (off while it loads or applies)."""
        for pair in self.pairs:
            pair.name_change.setEnabled(not busy)
            pair.picture_change.setEnabled(not busy)
        for row in self.part_rows.values():
            row.combo.setEnabled(not busy)
            row.link_button.setEnabled(not busy and row.property('linkable') is True)

    def _parts(self):
        """The rows of the ring's pieces: built when another ring is shown (or its pieces are others), kept up
        to date otherwise (a row is not rebuilt under its own open list)."""
        page = self.page
        r, i = page.model, page.identity
        parts = page.parts()[0] if r is not None and i is not None else []
        key = (r.bank, i, tuple(part.key for part in parts)) if parts else None
        if key != self.shown:
            self.shown = key
            while self.rows.body.count():
                widget = self.rows.body.takeAt(0).widget()
                if widget is not None:
                    widget.hide()               # (gone at once: the new rows take their places)
                    widget.setParent(None)
                    widget.deleteLater()
            self.part_rows = {}
            for part in parts:
                row = ModelRow(page, part)
                self.rows.body.addWidget(row)
                self.part_rows[part.key] = row
        for part in parts:
            row = self.part_rows[part.key]
            row.part = part
            options, tips = page.model_options(part)
            value = page.model_value(part)
            mine = 'Its own copy' if page.has_own_file(part) else 'A model file of yours'
            row.combo.set_options(options if value else [*options, (0, mine)], value)
            row.combo.set_tips(tips)
            shared = f' The game draws {" and ".join(part.shared)} from the same file: they change with it.' if part.shared else ''
            if len(part.rings) > 1:             # (Red / Green: the bank's model; its pictures are this ring's)
                others = [r.titles[RINGS][n] for n in part.rings if n != i]
                shared += (f' The file is in the models {", ".join(others)} share with this ring: a model chosen here '
                           'is theirs too. Its texture is this ring\'s own.')
            tip = f'{part.title}: the model the game draws it from ({part.file}).{shared}'
            row.caption.setToolTip(tip)
            row.setToolTip(tip)
            row.set_chosen(part.key == page.part)
            row.set_state(*page.piece_state(part))
            row.combo.setEnabled(not page.busy)
            link = page.link_state(part)
            row.link_button.setVisible(link is not None)
            if link is not None:
                icon, tip, enabled, _ = link
                if row.link_button.property('koc_icon') != icon:
                    set_icon(row.link_button, icon)
                row.link_button.setToolTip(tip)
                row.setProperty('linkable', enabled)
                row.link_button.setEnabled(enabled and not page.busy)


# ------------------------------------------------------------------ drafts
class _DraftText:
    """The project's text archive with drafted files in the place of their entries."""

    def __init__(self, text, drafts):
        self._text, self._drafts = text, drafts

    def read(self, number):
        draft = self._drafts.get(number)
        return draft if draft is not None else self._text.read(number)

    def __getattr__(self, name):
        return getattr(self._text, name)


class _DraftAssets:
    """The project's assets reading ring parts through their drafts (and the executable with the drafted corner
    bytes, model.ring_corners)."""

    def __init__(self, assets, drafts, executable=None):
        self._assets = assets
        self.text = _DraftText(assets.text, drafts)
        if executable is not None:
            self.executable = executable

    def __getattr__(self, name):
        return getattr(self._assets, name)


# -------------------------------------------------------------------- page
class ArenasPage(EditorPage):
    # The page's frame of tabs, list and preview is worked as the Referees page's.
    _toggle_roster = RefereesPage._toggle_roster
    _load_tab = RefereesPage._load_tab
    current_tab = RefereesPage.current_tab

    def __init__(self, window):
        self.identity = None            # the ring design / venue shown: its index in the model's bank
        self.part = None                # the part of the ring chosen in the list
        self.tab_pages = []
        self.tab_dirty = set()
        self.ring_import = None
        self.art_drafts = {}            # (texture entry, box) -> the new name / menu picture there
        self.name_styles = {}
        self.ring_parts = {}            # ring -> (models, pictures)
        self.part_drafts = {}           # archive entry (1-based) -> the new file of a ring part (bytes)
        self.part_rings = {}            # archive entry -> the ring it was changed for
        self.part_origins = {}          # archive entry -> the game's model (entry) a drafted model file is a copy of
        self.parts_version = 0          # moves when a part's file changes
        self.candidate = None           # (part key, entry of a model of the game) shown while a model list is open
        self.texture_shown = 0          # the texture picture on the plate under the preview
        self._model_options = {}        # kind of piece -> ([(entry, label)], {entry: hover text})
        self._model_bytes = {}          # entry -> the disc's model there
        self._part_result = None        # (key, the piece alone, prepared) shown last
        self.other_art = {}             # serial -> arena_sources.ArenaSource of another game's disc
        self.other_discs = {}           # serial -> the disc image chosen for it in this session
        self.beside = {}                # folder -> {serial: a disc image lying there}
        self.picker_game = None         # the game the chooser showed last
        self.own_source = None          # (model, ArenaSource of this project: its rings drawn small)
        self.name_measures = {}
        self._pending = None
        self._populating = False
        self._preview_serial = 0
        self._preview_cancel = Event()
        self._preview_task = None
        self._ring_result = None        # (ring, the assembled ring) shown last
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
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(FRAME_GAP)
        self.split.setChildrenCollapsible(False)
        layout.addWidget(self.split)
        self.roster = ArenaRoster(self)
        self.roster.setMinimumWidth(330)
        self.roster.selected.connect(self.select_arena)
        self.new_ring_button = button('New Ring', 'plus', clicked=self.import_ring)
        self.new_ring_button.hide()
        self.roster.actions.addWidget(self.new_ring_button, 1)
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
        self.availability = AvailabilityButton()
        self.availability.clicked.connect(self.open_availability)
        tab_row.addWidget(self.availability)
        tab_row.addStretch(1)
        # (a ring's preview always shows: no show / hide button, the user, 2026-10-20)
        column.addLayout(tab_row)
        self.inner = QSplitter(Qt.Orientation.Horizontal)
        self.inner.setHandleWidth(FRAME_GAP)
        self.inner.setChildrenCollapsible(False)
        self.inner.addWidget(self.tabs.stack)
        self.preview_card = Card(padding=FRAME_PADDING, spacing=8)
        self.preview = RingPreview(self)
        self.preview_card.add(self.preview)
        self.preview_card.setMinimumWidth(280)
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
        self.no_selection = EmptyState('map', 'Select an Arena', 'Choose a ring design or a venue from the list.')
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
        self.badge = IconBadge('map', None, 42)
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
        # (this arena's Edited badge is the page's, left of Apply Changes: edited_state)
        self.more = button('More…', tooltip='More actions')   # (a menu button as the others; the user: "More...")
        self.more_menu = QMenu(self.more)
        self.action_align_names = self.more_menu.addAction('Align All Names to Left', self.align_all_names_left)
        self.action_align_names.setToolTip('Align ring and venue name pictures in both selectors.')
        self.action_reset = self.more_menu.addAction('Reset this arena to game defaults', self.reset_arena)
        self.more.setMenu(self.more_menu)
        self.more_menu.aboutToShow.connect(self._update_actions)
        row.addWidget(self.more)
        card.body.addLayout(row)
        self.header_card = card
        return card

    def _ensure_tabs(self):
        if self.tab_pages:
            return
        tab = ArenaTab(self)
        self.tab_pages.append(tab)
        self.tabs.addTab(tab, tab.title)
        self.tab_dirty = {0}

    def header_subtitle(self):
        s = self.session
        if not s.is_open:
            return 'Ring designs and venues: names, menu pictures, parts and availability'
        return f'{GAME_NAMES.get(s.serial, s.game_title)} · ring designs and venues'

    # ------------------------------------------------------------ lifecycle
    def on_show(self, arena=None, **kwargs):
        if arena is not None:
            self._pending = arena
        super().on_show(**kwargs)

    def on_project_opened(self):
        super().on_project_opened()
        self.identity = None
        self._forget()

    def on_project_closed(self):
        super().on_project_closed()
        self._preview_cancel.set()
        self.identity = None
        self._forget()

    def _forget(self):
        self.ring_parts, self.name_styles, self._ring_result, self.part = {}, {}, None, None
        self.candidate, self.texture_shown, self._part_result, self.own_source = None, 0, None, None
        self._model_options, self._model_bytes, self.name_measures = {}, {}, {}
        self.parts_version += 1

    def shutdown(self):
        super().shutdown()
        self._preview_cancel.set()
        self.preview.dispose()

    # ------------------------------------------------------- EditorPage API
    def load(self, context):
        records = ArenaRecords.open(context.iso, context.edits, context.files, progress=context.progress)
        from koctool.model import arena_art, referee_art
        for bank in BANKS:
            try:
                records.arts[bank] = arena_art.read_art(records.text, records.profile, bank == VENUES)
            except Exception:                       # unreadable textures: no pictures to show or change
                records.arts[bank] = None
        try:                                        # the referee names say how the game letters these lines
            records.referee_art = referee_art.read_art(records.text, records.profile)
        except Exception:
            records.referee_art = None
        return records

    def populate(self, model):
        self._ensure_tabs()
        self._populating = True
        try:
            self._forget()
            target = self._pending if self._pending is not None else (
                arena_key(model.bank, self.identity) if self.identity is not None else None)
            self._pending = None
            self.roster.load(model)
            if target is None or target[0] not in BANKS or not 0 <= target[1] < model.count(target[0]):
                target = arena_key(RINGS, 0) if model.count(RINGS) else None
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
        if r is None or not (r.dirty or self.art_drafts or self.part_drafts or self.ring_import):
            return {}
        drafts = {('art', entry, box): picture for (entry, box), picture in self.art_drafts.items()}
        if self.ring_import is not None:
            drafts[("new_ring",)] = self.ring_import
        drafts.update({('file', number): data for number, data in self.part_drafts.items()})
        for bank in BANKS:
            for i, (old, new) in enumerate(zip(r.saved_flags[bank], r.flags[bank])):
                if old != new:
                    drafts['flag', bank, i] = (old, new)
        for i, (old, new) in enumerate(zip(r.saved_corners, r.corners)):
            if old != new:
                drafts['corners', i] = (old, new)
        return drafts

    def stage(self, model, drafts):
        draft = copy.copy(model)
        draft.flags = {bank: list(values) for bank, values in model.flags.items()}
        draft.saved_flags, draft.history = dict(model.saved_flags), []
        draft.corners, draft.saved_corners = list(model.corners), tuple(model.saved_corners)
        pictures, parts = {}, {}
        for key, change in drafts.items():
            if key == ("new_ring",):
                continue
            if key[0] == 'art':
                pictures[key[1], key[2]] = change
                continue
            if key[0] == 'file':
                parts[key[1]] = change
                continue
            if key[0] == 'corners':
                old, new = change
                draft.saved_corners = tuple(old if n == key[1] else v for n, v in enumerate(draft.saved_corners))
                draft.corners[key[1]] = new
                continue
            _, bank, i = key
            old, new = change
            if draft.flags[bank][i] not in (old, new):
                raise ValueError(f'{model.english[bank][i]}’s availability changed in another editor. Reload Arenas.')
            draft.saved_flags[bank] = tuple(old if n == i else v for n, v in enumerate(draft.saved_flags[bank]))
            draft.flags[bank][i] = new
        edits, files = draft.stage(model)
        if parts:
            origins = {number: self.part_origins[number] for number in parts if number in self.part_origins}
            self._stage_parts(model.text, parts, edits, files, origins)
        if pictures:
            from koctool.model import referee_art
            for bank in BANKS:                      # (the rings' sheets and the venues' are different textures)
                art = model.arts.get(bank)
                mine = {key: pictures.pop(key) for key in list(pictures) if art is not None and key[0] in art.sheets}
                if mine:
                    referee_art.stage(model.text, art, mine, edits, files)
            if pictures:
                raise ValueError('The settings screens\' pictures could not be read from this project.')
        if ("new_ring",) in drafts:
            from koctool.model.arena_additions import stage
            stage(model, drafts["new_ring",], edits, files)
        return edits, files

    @staticmethod
    def _stage_parts(text, parts, edits, files, origins=None):
        """Add the ring parts' new files ({archive entry (1-based): bytes}) to a staging result (a file the
        disc holds more than once is written to every place, model.stored_copies). ``origins``: {entry: the
        game's model it is a copy of}, kept with the project in the file's note (``ORIGIN``: what the model lists
        name it by, ``model_value``)."""
        from dataclasses import replace as updated
        from koctool.archive.archive_injection import build_archive, prepare_replacement
        from koctool.model.stored_copies import copies
        from koctool.projects.project_replacements import ArchiveEdit
        changes = dict(edits[text.iso_key].replacements) if text.iso_key in edits else dict(text.replacements)
        for number, data in sorted(parts.items()):
            for entry in (number - 1, *copies(text.document, number - 1)):
                item = prepare_replacement(text.document, entry, data, 'Match original', 'Arena Editor', text.game)
                if entry in changes:
                    item = updated(changes[entry], data=item.data, uncomp_size=item.uncomp_size,
                                   comp_flag=item.comp_flag, asset_data=item.asset_data, path=item.path)
                if origins and number in origins:
                    item = updated(item, conversion=ORIGIN.format(origins[number] - 1))
                changes[entry] = item
        edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
        files[text.iso_key] = build_archive(text.document, changes, text.game)

    def discard(self):
        self.ring_import = None
        self.art_drafts.clear()
        self.part_drafts.clear()
        self.part_rings.clear()
        self.part_origins.clear()
        self.parts_version += 1
        self.ring_parts, self._ring_result, self._part_result, self.candidate = {}, None, None, None
        if self.model is not None:
            self.model.reset()
        if hasattr(self, 'roster'):
            self.roster.set_marked(())
            self._update_edited_mark()

    def refresh_buttons(self):
        super().refresh_buttons()
        self._refresh_new_ring()
        if hasattr(self, 'undo_button'):
            self.undo_button.setEnabled(bool(self.model is not None and self.model.history) and not self.busy)
        for tab in self.tab_pages:              # (the rows are built while the page still loads)
            tab.set_busy(self.busy)
        if hasattr(self, 'preview'):
            for row in self.preview.rows:
                row.change.setEnabled(not self.busy)

    # --------------------------------------------------------- selection
    def wrestler_key(self):
        """The roster's key of the arena shown (the roster is the Wrestlers page's)."""
        r = self.model
        return arena_key(r.bank, self.identity) if r is not None and self.identity is not None else None

    def select_arena(self, key):
        r = self.model
        if r is not None and key is not None and key != arena_key(r.bank, self.identity):
            self._select(key)

    def _select(self, key, *, force=False):
        r = self.model
        bank, index = key
        if r is None or bank not in BANKS or not 0 <= index < r.count(bank):
            return
        if (bank, index) == (r.bank, self.identity) and not force:
            return
        self._preview_cancel.set()
        r.bank, self.identity, self.part = bank, index, None
        self.candidate, self.texture_shown = None, 0
        self.detail_stack.setCurrentWidget(self.inner)
        self._label_tab()
        self._update_header()
        self.roster.select(key, emit=False)
        self.roster._count(r)                   # (the list may have changed to the other bank)
        self.tab_dirty = set(range(len(self.tab_pages)))
        self._load_tab(self.tabs.currentIndex())
        self._update_preview_visibility()
        self._update_availability_badge()
        self.request_preview()

    def _label_tab(self):
        r = self.model
        shown, english = TAB_TITLES[r.bank if r is not None else RINGS]
        if r is not None and not r.modern:
            shown = english                     # (Red / Green: their own caption is not read yet)
        self.tabs.bar.setTabText(0, shown)
        self.tabs.bar.setTabToolTip(0, english if shown != english else '')
        self.tabs.fix_widths()

    def _update_header(self):
        r, i = self.model, self.identity
        if r is None or i is None:
            return
        name, english = r.names[i], r.english[r.bank][i]
        self.name_label.setText(name)
        what = 'Ring design' if r.bank == RINGS else 'Venue'
        self.subtitle.setText(f'ID {i:04X}  ·  {what}' + (f'  ·  {english}' if english != name else ''))
        self._update_edited_mark()
        self._update_actions()

    def _edited(self, bank, i):
        r = self.model
        if r.flags[bank][i] != r.saved_flags[bank][i]:
            return True
        if bank == RINGS and i in self.part_rings.values():
            return True
        art = r.arts.get(bank)
        return art is not None and any(
            (crop.entry, crop.box) in self.art_drafts for slot in r.pictures[bank][i]
            for crop in (art.crop('portrait', slot), art.crop('name', slot)) if crop is not None)

    def _mark_roster(self):
        r = self.model
        self.roster.set_marked({arena_key(bank, i) for bank in BANKS for i in range(r.count(bank))
                                if self._edited(bank, i)} if r else ())
        self._update_edited_mark()

    def _update_edited_mark(self):
        self.refresh_badge()

    EDITED_ITEM = 'This arena'

    def edited_state(self):
        """The arena shown: yellow while it has edits not applied (as its list row), green once the project has it
        changed from the disc (what Reset this arena would put back)."""
        r, i = self.model, self.identity
        if r is None or i is None:
            return super().edited_state()
        if self.ring_import is not None or self._edited(r.bank, i):
            return 'changed'
        return 'applied' if self._differs() else ''

    def _tab_changed(self, index):
        self._load_tab(index)
        self._update_preview_visibility()

    def _update_preview_visibility(self):
        """The preview frame shows a ring: a venue has none (its pictures take the room)."""
        tab, r = self.current_tab(), self.model
        visible = bool(tab is not None and r is not None and r.bank == RINGS)
        self.preview_holder.setVisible(visible)
        # (a ring the frame has nothing to say about, Red's and Green's: the preview takes its room)
        self.tabs.stack.setVisible(not visible or bool(getattr(tab, 'has_rows', True)))

    def refresh_tabs(self):
        tab = self.current_tab()
        if tab is not None and self.tabs.currentIndex() not in self.tab_dirty:
            tab.refresh()
        self._update_header()

    # ---------------------------------------------------------- editing
    def act(self, change):
        if self.busy or self.model is None or self._populating:
            return False
        ok = True
        try:
            change()
        except (ValueError, IndexError, KeyError) as exc:
            self.window.toast(str(exc), 'warning')
            ok = False
        self._after_change()
        return ok

    def _after_change(self):
        self._mark_roster()
        self.changed()
        self.refresh_tabs()
        self.refresh_availability()

    def undo(self):
        if self.model is not None and self.model.history:
            self.model.undo()
            self._after_change()

    # Name and menu picture -------------------------------------------------------
    # Drafted, shown and reset as the Referees page's name and portrait (model.referee_art's sheets), on the
    # art of the bank shown. ``which``: the picture of the arena shown (0, but for a venue that is several of
    # the game's venue choices).
    def slots(self):
        """The entries of the shown bank's art that are the shown arena's pictures."""
        r, i = self.model, self.identity
        return r.pictures[r.bank][i] if r is not None and i is not None else ()

    def _slot(self, which=0):
        slots = self.slots()
        return slots[which] if which < len(slots) else None

    def _art_key(self, kind, which=0):
        """The texture cell a new name / menu picture goes in."""
        art, slot = getattr(self.model, 'art', None), self._slot(which)
        crop = art.crop(kind, slot) if art is not None and slot is not None else None
        return (crop.entry, crop.box) if crop is not None else None

    def art_picture(self, kind, which=0):
        """The name / menu picture with drafts (PIL image), or None when nothing is drawn."""
        from koctool.model.referee_art import drawn
        draft = self.art_drafts.get(self._art_key(kind, which))
        return drawn(draft) if draft is not None else self.model.art.picture(kind, self._slot(which))

    def art_state(self, kind, which=0):
        """(paint state, resettable) of the picture's row, like every other field."""
        from koctool.model.referee_art import same_picture
        art, slot = self.model.art, self._slot(which)
        base, original = art.raw(kind, slot), art.raw(kind, slot, original=True)
        draft = self.art_drafts.get(self._art_key(kind, which))
        current = draft if draft is not None else base
        return ('changed' if draft is not None else 'applied' if not same_picture(base, original) else '',
                not same_picture(current, original))

    def set_art(self, kind, picture, which=0):
        """Draft ``picture`` (as the game will show it) as the shown arena's name / menu picture."""
        from koctool.model.referee_art import same_picture
        key = self._art_key(kind, which)
        if key is None or self.busy:
            return
        if same_picture(picture, self.model.art.raw(kind, self._slot(which))):
            self.art_drafts.pop(key, None)
        else:
            self.art_drafts[key] = picture
        self._after_change()

    def reset_art(self, kind, which=0):
        """The game's own picture again."""
        slot = self._slot(which)
        original = self.model.art.raw(kind, slot, original=True) if slot is not None else None
        if original is not None:
            self.set_art(kind, original, which)

    def _name_style(self, crop):
        """How the game writes the names of the bank shown (arena_art.name_style): measured once per project
        from the referee names (the lettering) and the bank's own names (their place and spacing)."""
        from koctool.model import arena_art, referee_art, referees
        r = self.model
        key = (r.profile, r.bank, tuple(crop.size))
        if key not in self.name_styles and not r.modern:
            # Red / Green: their ring names are the screen's own lines (128 x 24; the plain ring's 40 x 24),
            # unlike its referees' (176 x 24): the style is measured on the ring names themselves.
            own, words = r.arts.get(r.bank), r.picture_names.get(r.bank, ())
            samples = [(words[n], own.picture('name', n, original=True)) for n in range(min(len(words), len(own.names)))
                       if own.crop('name', n).size == tuple(crop.size)] if own is not None else []
            self.name_styles[key] = referee_art.name_style(crop.size, samples)
        if key not in self.name_styles:
            art, own = r.referee_art, r.arts.get(r.bank)
            names = referees.for_profile(r.profile).names(r.assets.executable)
            style = referee_art.name_style(crop.size, [
                (names[n], art.picture('name', n, original=True)) for n in range(len(names))] if art else [],
                referee_art.name_glyphs(r.profile, crop.size, art.disc) if art else None)
            # (the ring names sit a row higher than the referees'; the venues' are measured both ways, and
            # their brackets are narrow)
            self.name_styles[key] = arena_art.name_style(style, own, r.picture_names.get(r.bank, ()),
                                                         (1,) if r.bank == RINGS else (0, 1), r.bank == VENUES)
        return self.name_styles[key]

    def align_all_names_left(self):
        from koctool.model import referee_art
        if self.busy or self.model is None:
            return
        changes = {}
        for art in self.model.arts.values():
            if art is None:
                continue
            for slot, crop in enumerate(art.names):
                key = crop.entry, crop.box
                if key in changes:
                    continue
                base = art.raw('name', slot)
                current = self.art_drafts.get(key, base)
                if referee_art.drawn(current) is None:
                    continue
                shifted = referee_art.left_align_referee_name(current)
                if shifted is not current:
                    changes[key] = None if referee_art.same_picture(shifted, base) else shifted
        for key, picture in changes.items():
            if picture is None:
                self.art_drafts.pop(key, None)
            else:
                self.art_drafts[key] = picture
        if changes:
            self._after_change()
            self.window.toast(f'Left-aligned {len(changes)} name pictures. Apply Changes to keep them.')
        else:
            self.window.toast('All visible name artwork is already left-aligned.')

    def change_name(self, which=0):
        r, i, slot = self.model, self.identity, self._slot(which)
        art = r.art if r is not None else None
        crop = art.crop('name', slot) if art is not None and slot is not None else None
        if crop is None or self.busy:
            return
        names = r.picture_names.get(r.bank)
        bank=r.bank;style=self._name_style(crop)
        def opened(captions=None):
            if self.model is not r or self.identity!=i or r.bank!=bank or self._slot(which)!=slot:return
            reference=None;area=None
            if r.modern:
                group='screen_1517' if bank==RINGS else 'screen_1518'
                reference=next((c for (g,_),c in captions.crops.items() if g==group and c.box==crop.box),None) if captions else None
                if reference is None and captions:reference=captions.crop(group,0)
                if reference is None:
                    self.window.error('Arena name','The Screens editor lettering for this selector could not be read.');return
                # Native Configuration selector: a 256px text sprite over a
                # 208px background. Inset to the actual row, not the texture cell.
                area=RING_NAME_AREA
            render=(lambda value:captions.render(reference,value,area)) if reference else None
            missing=(lambda value:captions.unwritten(value,reference)) if reference else None
            referee = captions.crop('screen_1518', 16) if r.modern and bank == RINGS and captions else None
            extra = ('Referee name lettering', lambda value: referee_ring_name(captions, referee, value, crop.size),
                     lambda value: captions.unwritten(value, referee)) if referee else None
            dialog = NameDialog(self, crop, art.sheets[crop.entry], style,
                                (names[slot] if names else r.names[i]).strip(),
                                self.art_picture('name', which), art.images.get(crop.entry),lettering=r.modern,
                                screen_render=render,screen_missing=missing,fit_area=area, extra_lettering=extra)
            dialog.edit.setPlaceholderText('Ring name' if bank==RINGS else 'Venue name')
            if dialog.exec() and dialog.picture is not None:self.set_art('name',dialog.picture,which)
        if r.modern:
            from koctool.model import caption_art
            run_task(lambda context:caption_art.load(r.assets.text,r.iso),done=opened,
                     failed=lambda exc:self.window.error('Arena name',str(exc)))
        else:opened()

    def change_picture(self, which=0):
        from PyQt6.QtWidgets import QFileDialog
        from koctool.model import referee_art
        r, i, slot = self.model, self.identity, self._slot(which)
        art = r.art if r is not None else None
        crop = art.crop('portrait', slot) if art is not None and slot is not None else None
        if crop is None or self.busy:
            return
        bank = r.bank
        path, _ = QFileDialog.getOpenFileName(self, 'Ring Picture' if bank == RINGS else 'Venue Picture', '', IMAGES)
        if not path:
            return
        model = r

        def work(context):
            from PIL import Image, ImageOps
            with Image.open(path) as image:
                image.load()
                picture = ImageOps.fit(ImageOps.exif_transpose(image).convert('RGBA'), crop.size, Image.Resampling.LANCZOS)
            return referee_art.fitter(art, 'portrait', slot).fit(picture)

        def done(picture):
            if self.model is model and self.identity == i and model.bank == bank:
                self.set_art('portrait', picture, which)
        self.window.show_task('Fitting the picture…')
        run_task(work, done=done, failed=lambda exc: self.window.error('Arenas', f'This file could not be used as a '
                                                                       f'menu picture:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    # Parts -----------------------------------------------------------------------
    def parts(self):
        """(pieces, texture pictures) of the ring shown (model.arena_parts), as the drafts have them."""
        r, i = self.model, self.identity
        if r is None or i is None or r.bank != RINGS or r.reserved(RINGS, i):
            return [], []
        if i not in self.ring_parts:
            from koctool.model.arena_parts import ring_parts
            try:
                self.ring_parts[i] = ring_parts(self._assets(), i)
            except Exception:
                self.ring_parts[i] = ([], [])
        return self.ring_parts[i]

    def pictures(self):
        """The texture pictures under the preview: KOC II's ring texture(s); in Red and Green, the piece chosen's
        own files (the mat's, until one is chosen)."""
        parts, pictures = self.parts()
        if self.model is None or self.model.modern or not parts:
            return pictures
        part = next((p for p in parts if p.key == self.part), parts[0])
        return [p for p in pictures if p.number in part.textures]

    def texture_marks(self, picture):
        """Boxes (in parts of the picture) of the piece chosen on a KOC II texture picture: its part of it."""
        parts = self.parts()[0]
        part = next((p for p in parts if p.key == self.part), None)
        if part is None or part.kind == 'mat' or self.model is None or not self.model.modern:
            return ()
        if picture.number != self._texture_of(part) or picture.index != 0:
            return ()
        try:
            box = self._piece_area(part, picture.size)[1]
        except Exception:
            return ()
        if box is None:
            return ()
        wide, high = picture.size
        left, top, right, bottom = box
        return ((left / wide, top / high, right / wide, bottom / high),)

    def _assets(self, more=None):
        """The project's assets with the part drafts in the place of their files (for the list and the
        preview). ``more``: {entry: bytes} on top of them (a model tried in the Part view)."""
        assets = self.model.assets
        drafts = {**self.part_drafts, **(more or {})}
        exe = self._executable()
        if exe is not assets.executable:
            return _DraftAssets(assets, drafts, exe)
        return _DraftAssets(assets, drafts) if drafts else assets

    def _executable(self):
        """The executable as the drafts have it (KOC II: the corner bytes, model.ring_corners)."""
        r = self.model
        return r.executable() if r is not None and r.modern else r.assets.executable

    def _disc_part(self, number):
        """A part's file as the disc has it."""
        from koctool.archive.file_types import decoded_entry
        if number > len(self.model.text.original_document.entries):
            return bytes(self.model.text.read(number))
        return bytes(decoded_entry(self.model.text.original_document, number - 1))

    def _part_now(self, number):
        """A part's file as the drafts have it."""
        draft = self.part_drafts.get(number)
        return draft if draft is not None else bytes(self.model.text.read(number))

    def part_state(self, key):
        """(paint state, resettable) of a part's row, like every other field."""
        number = key[1]
        base, draft = bytes(self.model.text.read(number)), self.part_drafts.get(number)
        try:
            original = self._disc_part(number)
        except Exception:
            original = base
        current = draft if draft is not None else base
        return 'changed' if draft is not None else 'applied' if base != original else '', current != original

    def set_parts(self, files):
        """Draft ``files`` ({entry: bytes}) as files of the ring shown."""
        if self.busy or self.model is None:
            return
        for number, data in files.items():
            if bytes(data) == bytes(self.model.text.read(number)):
                self.part_drafts.pop(number, None)
                self.part_rings.pop(number, None)
            else:
                self.part_drafts[number] = bytes(data)
                self.part_rings[number] = self.identity
        self.ring_parts, self._ring_result, self._part_result = {}, None, None
        self.parts_version += 1
        self._after_change()
        self.request_preview()

    def set_part(self, number, data):
        """Draft ``data`` as the file of a ring part of the ring shown."""
        self.set_parts({number: data})

    def reset_part(self, key):
        """The game's own file again."""
        if key is None:
            return
        try:
            self.set_part(key[1], self._disc_part(key[1]))
        except Exception as exc:
            self.window.toast(str(exc), 'warning')

    def change_part(self, key):
        """A file of the user's in the place of a ring part: a picture for a texture (made the texture's size
        and colours), a model file for a model."""
        from PyQt6.QtWidgets import QFileDialog
        r, i = self.model, self.identity
        if r is None or i is None or self.busy or key is None:
            return
        number = key[1]
        current = self._part_now(number)
        limit = 256                             # the colours the texture picture holds
        if key[0] == 'texture':
            limit = 1 << next((p.bits for p in self.pictures() if (p.number, p.index) == tuple(key[1:])), 8)
            path, _ = QFileDialog.getOpenFileName(self, 'Ring Texture', '', IMAGES)
        else:
            path, _ = QFileDialog.getOpenFileName(self, 'Ring Model', '', 'KOC models (*.mdl);;All files (*.*)')
        if not path:
            return
        model = r

        def work(context):
            if key[0] == 'texture':
                from PIL import Image, ImageOps
                from koctool.conversion.image_conversion import image_to_texture, texture_image
                size = texture_image(current, key[2]).size
                with Image.open(path) as image:
                    image.load()
                    picture = ImageOps.exif_transpose(image).convert('RGBA')
                if picture.size != size:
                    picture = picture.resize(size, Image.Resampling.LANCZOS)
                # (the texture's 256 colours chosen for the picture: the writer's own quick choice uses far fewer)
                import numpy as np
                from koctool.model.arena_picture import in_colours
                picture = Image.fromarray(in_colours(np.asarray(picture), limit), 'RGBA')
                return image_to_texture(picture, 'koc2' if model.modern else 'koc1', template=current, picture_index=key[2])
            with open(path, 'rb') as source:
                data = source.read()
            from koctool.viewers.ModelViewer import prepare_preview_scene
            scene = prepare_preview_scene(data)                 # (a file that is no model of the game's is refused)
            if not scene.get('blocks'):
                raise ValueError('This file has no model the game can draw.')
            return data

        def done(data):
            if self.model is not model or self.identity != i:
                return
            own = next((p for p in self.parts()[0] if p.number == number and self.has_own_file(p)), None)
            if key[0] == 'model' and own is not None:   # (laid into the second texture, as the game's own would be)
                from koctool.model import ring_corners
                from koctool.model.arena_parts import ring_files
                self._lay_out_own(self._own_set(), {ring_corners.SLOTS[own.key]:
                                                    (data, self._pixels(ring_files(model.assets, i)[1]))})
                return
            self.set_part(number, data)
        what = 'texture' if key[0] == 'texture' else 'model'
        self.window.show_task(f'Reading the {what}…')
        run_task(work, done=done,
                 failed=lambda exc: self.window.error('Arenas', f'This file could not be used as the ring\'s {what}:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def save_part(self, key):
        """A ring part saved as a file: a texture picture as a PNG (to paint over and bring back), a model as
        the game's .mdl."""
        from PyQt6.QtWidgets import QFileDialog
        r = self.model
        if r is None or key is None:
            return
        number = key[1]
        data = self._part_now(number)
        try:
            if key[0] == 'texture':
                from koctool.conversion.image_conversion import texture_image
                path, _ = QFileDialog.getSaveFileName(self, 'Save Ring Texture', f'file{number - 1:04X}_{key[2] + 1}.png',
                                                      'PNG picture (*.png)')
                if path:
                    texture_image(data, key[2]).save(path)
            else:
                path, _ = QFileDialog.getSaveFileName(self, 'Save Ring Model', f'file{number - 1:04X}.mdl',
                                                      'KOC models (*.mdl)')
                if path:
                    with open(path, 'wb') as out:
                        out.write(data)
        except (OSError, ValueError) as exc:
            self.window.error('Arenas', f'The file could not be saved:\n{exc}')

    # A piece's texture ------------------------------------------------------------
    def _texture_of(self, part):
        """KOC II: the texture entry (1-based) a piece is painted from: the ring's, or its second (the extra pads'
        and the corner pieces' own files: slots 8-10)."""
        from koctool.model.arena_parts import ring_files
        base, texture = ring_files(self.model.assets, self.identity)
        return texture + 1 if part.number - base >= 7 else texture

    def _pixels(self, number, original=False):
        """A texture file's picture as arena_picture.texture_array shows it (drafts, or the disc's own)."""
        from koctool.model import arena_picture
        data = self._disc_part(number) if original else self._part_now(number)
        cache = self.__dict__.setdefault('_pixel_cache', {})
        key = (number, original)
        if cache.get(key, (None,))[0] != data:
            if len(cache) > 24:
                cache.clear()
            cache[key] = (data, arena_picture.texture_array(data))
        return cache[key][1]

    @staticmethod
    def _which(part):
        """A mat model's mat or apron alone, for a Mat or an Apron row (else None: the whole model)."""
        return part.kind if part.kind in ('mat', 'apron') else None

    def _piece_area(self, part, size, raw=None):
        """(texels, box) of a piece's model in a texture of ``size`` (arena_textures.area; the mat's or the
        apron's alone for those rows), kept for the model as it stands."""
        from koctool.model import arena_textures
        raw = self._part_now(part.number) if raw is None else raw
        which = self._which(part)
        cache = self.__dict__.setdefault('_area_cache', {})
        key = (raw, tuple(size), which)
        if key not in cache:
            if len(cache) > 32:
                cache.clear()
            cache[key] = arena_textures.area(raw, size, which)
        return cache[key]

    def _others(self, part):
        """The ring's other models (bytes) drawn from the same texture as ``part``, whose texels a piece's picture
        must leave alone (KOC II; Red's and Green's pieces have files of their own)."""
        if not self.model.modern:
            return []
        from koctool.model.arena_parts import ring_files
        base, _ = ring_files(self.model.assets, self.identity)
        second = part.number - base >= 7
        return list({p.number: self._part_now(p.number) for p in self.parts()[0]
                     if p.number != part.number and (p.number - base >= 7) == second}.values())

    def _piece_texture(self, part):
        """The texture entry a piece's own area is in, for the row's state and reset: KOC II any piece; Red /
        Green the mat's and the apron's (their pieces' files are their own); else None."""
        if self.model.modern:
            return self._texture_of(part)
        return self._mat_texture(part) if self._which(part) else None

    def piece_state(self, part):
        """(paint state, resettable) of a piece's row: its model, and its texture (its part of the ring's
        texture; the mat's or the apron's texels for those rows; Red / Green pieces: their own files)."""
        states = [self.part_state(('model', part.number))]
        try:
            number = self._piece_texture(part)
            if number is not None:
                state, _ = self.part_state(('texture', number, 0))
                if state:
                    now, disc = self._pixels(number), self._pixels(number, original=True)
                    mine = self._piece_area(part, (now.shape[1], now.shape[0]))[0]
                    if now.shape != disc.shape or mine.any() and _differs(now[mine], disc[mine]):
                        states.append((state, True))
            else:
                states += [self.part_state(('texture', number, 0)) for number in part.textures]
        except Exception:
            pass
        state = 'changed' if any(s == 'changed' for s, _ in states) else 'applied' if any(s for s, _ in states) else ''
        return state, any(r for _, r in states)

    def reset_piece(self, part):
        """A piece as the disc has it: its model, and its texture (its part of the ring's texture, the rest as it
        stands). A corner piece with a file of its own is drawn from the shared one again."""
        import numpy as np
        if part is None or self.busy or self.model is None:
            return
        if self.has_own_file(part):
            self.rejoin(part.key)
            return
        files = {}
        try:
            files[part.number] = self._disc_part(part.number)
            number = self._piece_texture(part)
            if number is not None and (self.part_drafts.get(number) is not None
                                       or bytes(self.model.text.read(number)) != self._disc_part(number)):
                from PIL import Image
                from koctool.model import arena_picture, arena_textures
                from koctool.conversion.image_conversion import image_to_texture
                now, disc = self._pixels(number), self._pixels(number, original=True)
                raw, which = self._disc_part(part.number), self._which(part)
                size = (now.shape[1], now.shape[0])
                if which == 'apron':
                    put = arena_textures.piece_painted(now, raw, arena_textures.piece_picture(disc, raw, which),
                                                       self._others(part), which)
                else:                               # every texel the other pieces (and their edges) are not drawn
                    from koctool.model.arena_picture import _wider       # from: the mat's painting fills between
                    keep = arena_textures.taken(raw, size, 'apron') if which == 'mat' else np.zeros(size[::-1], bool)
                    for other in self._others(part):     # its patches, a model brought with its texels may have
                        keep |= arena_textures.taken(other, size)        # put them in any free room
                    if which != 'mat':
                        for _ in range(arena_textures.PADDING):
                            keep = _wider(keep)
                    put = np.clip(np.rint(np.where(keep[..., None], now, disc)), 0, 255).astype(np.uint8)
                # Nothing else changed but the colours the picture's own were chosen with (the texture's 256
                # chosen again shift the rest by a few levels): the disc's texture as it was.
                if not _differs(put, disc):
                    files[number] = self._disc_part(number)
                else:
                    put = arena_picture.in_colours(put)
                    files[number] = image_to_texture(Image.fromarray(put, 'RGBA'), 'koc2' if self.model.modern else 'koc1',
                                                     template=self._part_now(number), picture_index=0)
            if number is None:
                for entry in part.textures:
                    files[entry] = self._disc_part(entry)
        except Exception as exc:
            self.window.toast(str(exc), 'warning')
            return
        self.set_parts(files)

    # Corner pieces drawn from the ring's second texture (model.ring_corners) -----------------
    # (each piece can be: the pads from slot 10, the turnbuckles of corners 1, 3 from slot 8, of 2, 4 from 9; the
    # pieces drawn from one of those slots share its file)
    SECOND_FILES = {10: 'the corner pads', 8: 'turnbuckles 1 and 3', 9: 'turnbuckles 2 and 4'}

    def has_own_file(self, part):
        """Whether a KOC II corner piece is drawn from a file in the ring's second texture (its corner byte)."""
        from koctool.model import ring_corners
        r = self.model
        return bool(r is not None and r.modern and self.identity is not None and part.key in ring_corners.PIECES
                    and part.key in ring_corners.own(self._executable(), self.identity))

    def _own_set(self):
        from koctool.model import ring_corners
        return ring_corners.own(self._executable(), self.identity)

    def _with_file(self, key):
        """The corner pieces drawn from the second texture's file ``key`` is drawn from (it among them)."""
        from koctool.model import ring_corners
        return {k for k in self._own_set() if ring_corners.SLOTS[k] == ring_corners.SLOTS[key]}

    def link_state(self, part):
        """None (no link button on the row), or (icon, tooltip, enabled, the piece it acts on) for a corner piece
        the game draws from one file with another, or one with a file of its own in the second texture."""
        from koctool.model import ring_corners
        r, i = self.model, self.identity
        if r is None or i is None or not r.modern or i >= 27 or part.kind not in ('pad', 'turnbuckle'):
            return None
        exe = self._executable()
        parts = self.parts()[0]
        titles = {p.key: p.title for p in parts}
        own = ring_corners.own(exe, i)
        if part.key in own:
            slot = ring_corners.SLOTS[part.key]
            together = [k for k in titles if k in own and ring_corners.SLOTS[k] == slot]
            if len(together) > 1:
                names = ' and '.join(titles[k] for k in together)
                return ('link', f'{names} are drawn from one file of their own in the ring\'s second texture, which has one '
                        f'file for {self.SECOND_FILES[slot]}, so they change together. Reset them to draw them from the '
                        'ring\'s texture again, where one can be given a file of its own.', False, part.key)
            game = ring_corners.game_slot(exe, i, part.key)
            if not any(k != part.key and ring_corners.game_slot(exe, i, k) == game
                       for k in titles if k in ring_corners.PIECES):
                return None                     # (a piece the game draws alone, its model's picture in the second texture)
            return ('unlink', f'{part.title} has a model and a texture of its own (in the ring\'s second texture). Click to '
                    'draw it from the file it shared again (its own model and picture are dropped).', True, part.key)
        if not part.shared:
            return None
        group = [part.key, *(p.key for p in parts if p.title in part.shared and p.key in ring_corners.PIECES)]
        together = ' and '.join([part.title, *part.shared])
        if not ring_corners.separable(exe, i):
            return ('link', f'{together} are drawn from one file. This ring keeps its extra pads in the model slots a '
                    'file of their own would need, so they stay together.', False, part.key)
        used = {ring_corners.SLOTS[k] for k in own}
        order = [k for k in ring_corners.SEPARATE if k in group] + [k for k in group if k not in ring_corners.SEPARATE]
        piece = next((k for k in order if ring_corners.SLOTS[k] not in used), None)
        if piece is None:
            holders = ' and '.join(titles[k] for k in titles if k in own and ring_corners.SLOTS[k] in
                                   {ring_corners.SLOTS[g] for g in group})
            return ('link', f'{together} are drawn from one file. The ring\'s second texture has one file for '
                    f'{self.SECOND_FILES[ring_corners.SLOTS[order[0]]]}, and {holders} {"is" if " and " not in holders else "are"} '
                    'drawn from it now (reset to free it).', False, part.key)
        return ('link', f'{together} are drawn from one file and one part of the texture. Click to give {titles[piece]} '
                'a model and a texture of its own (a copy, drawn from the ring\'s second texture, to change by itself).',
                True, piece)

    def toggle_link(self, part):
        state = self.link_state(part) if part is not None else None
        if state is None or not state[2] or self.busy:
            return
        (self.rejoin if state[0] == 'unlink' else self.separate)(state[3])

    def separate(self, key):
        """Give a corner piece a file of its own in the ring's second texture (a copy of the one it is drawn
        from now)."""
        from koctool.model import ring_corners
        r, i = self.model, self.identity
        if r is None or i is None or not r.modern or self.busy or not ring_corners.separable(self._executable(), i):
            return
        if ring_corners.SLOTS[key] in {ring_corners.SLOTS[k] for k in self._own_set()}:
            return
        self._lay_out_own(self._own_set() | {key})

    def rejoin(self, key):
        """A corner piece drawn from the ring's texture again, with the pieces that share its file in the second
        texture: from the file the game draws them from."""
        r, i = self.model, self.identity
        if r is None or i is None or not r.modern or self.busy:
            return
        self._lay_out_own(self._own_set() - self._with_file(key))

    def _own_maker(self, pieces, sources=None, quick=False):
        """(a function giving the result {files: {entry: bytes}, scale, value: the corner byte, origins}, the
        ring's corner byte) for the ring's corner pieces drawn from its second texture as ``pieces`` says: each
        slot's model laid into it (ring_corners.lay_out; ``sources``: {slot: (model bytes, the picture its
        texels are read from)} for a slot given another model; a piece newly there a copy of the file it is
        drawn from now), the slots no piece uses back to the disc's empty files. ``quick``: the texture written
        with the general writer's colours (a model tried in the list)."""
        from koctool.model import ring_corners
        from koctool.model.arena_parts import ring_files
        r, i = self.model, self.identity
        exe = self._executable()
        base, texture = ring_files(r.assets, i)
        first, second_now = self._pixels(texture), self._pixels(texture + 1)
        used_now = {ring_corners.SLOTS[k] for k in ring_corners.own(exe, i)}
        slots = sorted({ring_corners.SLOTS[k] for k in pieces})
        # (what the second texture's files were last laid out from, while it and they stand as laid out: laid
        # out again from that, not from their copies, so a picture made smaller is not made smaller twice)
        origins = self.__dict__.setdefault('_own_origins', {}).get(i)
        if origins is not None and origins[0] != self._part_now(texture + 1):
            origins = None
        items = {}
        for slot in slots:
            if sources and slot in sources:
                items[slot] = sources[slot]
            elif slot in used_now:
                now = self._part_now(base + slot - 1)
                if origins is not None and slot in origins[1] and origins[1][slot][0] == now:
                    items[slot] = origins[1][slot][1]
                else:
                    items[slot] = (now, second_now)
            else:
                key = next(k for k in sorted(pieces) if ring_corners.SLOTS[k] == slot)
                items[slot] = (self._part_now(base + ring_corners.slot_of(exe, i, key) - 1), first)
        template = self._disc_part(ring_files(r.assets, 6)[1] + 1)      # (the game's own 128 x 128 second texture)
        disc_second = self._disc_part(texture + 1)
        empty = {slot: self._disc_part(base + slot - 1) for slot in (8, 9, 10)}
        value = ring_corners.value(pieces)

        def make():
            files, scale, laid = {}, 1.0, {}
            if slots:
                picture, models, scale = ring_corners.lay_out([items[slot] for slot in slots])
                if quick:
                    from PIL import Image
                    from koctool.conversion.image_conversion import image_to_texture
                    files[texture + 1] = image_to_texture(Image.fromarray(picture, 'RGBA'), 'koc2', template=template,
                                                          picture_index=0)
                else:
                    files[texture + 1] = self._encoded(picture, template, True)
                for slot, model in zip(slots, models):
                    files[base + slot - 1] = model
                    laid[slot] = (model, items[slot])
            else:
                files[texture + 1] = disc_second
            for slot in (8, 9, 10):
                if slot not in slots:
                    files[base + slot - 1] = empty[slot]
            return {'files': files, 'scale': scale, 'value': value,
                    'origins': (files[texture + 1], laid) if slots else None}
        return make, value

    def _apply(self, result):
        """Draft a maker's result: its files, and the ring's corner byte (and what the second texture was laid
        out from) when it lays out the second texture."""
        r, i = self.model, self.identity
        if result.get('value') is not None:
            r.corners[i] = result['value']
            self.__dict__.setdefault('_own_origins', {})[i] = result.get('origins')
        self.set_parts(result['files'])

    def _lay_out_own(self, pieces, sources=None):
        """Draft the ring's corner pieces drawn from its second texture as ``pieces`` says (``_own_maker``)."""
        r, i = self.model, self.identity
        make, _ = self._own_maker(pieces, sources)

        def done(result):
            if self.model is not r or self.identity != i:
                return
            self._apply(result)
            if result['origins'] and result['scale'] < 1.0:
                self.window.toast(f'The pieces\' own pictures are kept at {round(result["scale"] * 100)}% of their size in '
                                  'the second texture (128 × 128, the size the game\'s own extra pads use).', 'info')
        self.window.show_task('Laying out the pieces\' own pictures…')
        run_task(lambda context: make(), done=done,
                 failed=lambda exc: self.window.error('Arenas', f'The pieces could not be given files of their own:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def _picture_file(self, title):
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, title, '', IMAGES)
        return path

    @staticmethod
    def _opened(path):
        from PIL import Image, ImageOps
        with Image.open(path) as image:
            image.load()
            return ImageOps.exif_transpose(image).convert('RGBA')

    @staticmethod
    def _encoded(pixels, current, modern):
        """RGBA pixels made a texture file like ``current`` (bytes): its size and kind, its own colours chosen
        for them (model.arena_picture.in_colours: all of a 4-bit picture's 16, an 8-bit one's 256)."""
        from PIL import Image
        from koctool.conversion.image_conversion import image_to_texture
        from koctool.model.arena_picture import in_colours
        from koctool.model.textures import load_texture_data
        try:
            limit = 16 if load_texture_data(current, 'Texture')[0][3]['signature'][4] == 20 else 256
        except Exception:
            limit = 256
        return image_to_texture(Image.fromarray(in_colours(pixels, limit), 'RGBA'), 'koc2' if modern else 'koc1',
                                template=current, picture_index=0)

    def _draft_files(self, work, what):
        """Run ``work`` (-> {entry: bytes}) in the background and draft its files for the ring shown."""
        r, i = self.model, self.identity

        def done(files):
            if self.model is r and self.identity == i and files:
                self.set_parts(files)
        self.window.show_task(f'Painting the {what}…')
        run_task(work, done=done,
                 failed=lambda exc: self.window.error('Arenas', f'This picture could not be used for the {what}:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def piece_texture(self, part):
        """A picture of the user's as a piece's texture: KOC II, written where the piece takes its texels in the
        ring's texture (arena_textures.piece_painted); Red / Green, its own files (side by side in the picture,
        as Save its texture lays them out)."""
        if part is None or self.busy or self.model is None or self.identity is None:
            return
        path = self._picture_file(f'{part.title} Texture')
        if not path:
            return
        modern = self.model.modern
        raw, others = self._part_now(part.number), self._others(part)
        number = self._texture_of(part) if modern else None
        pixels = self._pixels(number) if modern else None
        sizes = [p.size for p in self.parts()[1] if p.number in part.textures] if not modern else []
        numbers = [p.number for p in self.parts()[1] if p.number in part.textures] if not modern else []
        currents = {entry: self._part_now(entry) for entry in ([number] if modern else numbers)}

        def work(context):
            import numpy as np
            from koctool.model import arena_textures
            picture = self._opened(path)
            if modern:
                return {number: self._encoded(arena_textures.piece_painted(pixels, raw, picture, others),
                                              currents[number], True)}
            files = {}
            for entry, piece in zip(numbers, arena_textures.pictures_apart(picture, sizes)):
                files[entry] = self._encoded(np.asarray(piece), currents[entry], False)
            return files
        self._draft_files(work, f'{part.title.lower()}\'s texture')

    def save_piece_texture(self, part):
        """A piece's texture saved as a picture to paint over: KOC II, the box of the ring's texture its faces
        take; Red / Green, its own files side by side."""
        from PyQt6.QtWidgets import QFileDialog
        from PIL import Image
        if part is None or self.model is None:
            return
        try:
            if self.model.modern:
                from koctool.model import arena_textures
                picture = arena_textures.piece_picture(self._pixels(self._texture_of(part)), self._part_now(part.number))
            else:
                from koctool.model import arena_textures
                picture = arena_textures.pictures_side_by_side([
                    Image.fromarray(self._pixels(number).astype('uint8'), 'RGBA') for number in part.textures])
            if picture is None:
                self.window.toast('This piece is drawn from no part of the texture.', 'warning')
                return
            name = f'{self.model.names[self.identity]} {part.title}.png'.replace('/', ' ')
            path, _ = QFileDialog.getSaveFileName(self, f'Save {part.title} Texture', name, 'PNG picture (*.png)')
            if path:
                picture.save(path)
        except (OSError, ValueError) as exc:
            self.window.error('Arenas', f'The picture could not be saved:\n{exc}')

    def _mat_texture(self, part):
        return self._texture_of(part) if self.model.modern else part.textures[0]

    def mat_picture(self, part, which):
        """A picture of the user's as the ring's mat (seen from above, as Save the mat lays it out) or its apron
        (from the front), painted where the mat model takes it from (model.arena_picture.repainted); the other
        as it is."""
        if part is None or self.busy or self.model is None or self.identity is None or not part.textures and not self.model.modern:
            return
        path = self._picture_file('Ring Mat' if which == 'mat' else 'Ring Apron')
        if not path:
            return
        number = self._mat_texture(part)
        model, pixels, others = self._part_now(part.number), self._pixels(number), self._others(part)
        current, modern = self._part_now(number), self.model.modern

        def work(context):
            import numpy as np
            from PIL import Image
            from koctool.model import arena_picture as ap
            picture = self._opened(path)
            if which == 'mat':
                seen = ap.Look(np.asarray(picture.resize((ap.FINE, ap.FINE), Image.Resampling.LANCZOS)), None)
            else:
                rows = ap.FINE * ap.FRONT // ap.SIZE
                seen = ap.Look(None, np.asarray(picture.resize((ap.FINE, rows), Image.Resampling.LANCZOS)))
            return {number: self._encoded(ap.repainted(pixels, model, seen, others, (which,)), current, modern)}
        self._draft_files(work, 'mat' if which == 'mat' else 'apron')

    def save_mat_picture(self, part, which):
        """The ring's mat seen from above, or its apron from the front, as the model draws them (to paint over
        and bring back with Mat / Apron from a picture file)."""
        from PyQt6.QtWidgets import QFileDialog
        from PIL import Image
        from koctool.model import arena_picture as ap
        if part is None or self.model is None:
            return
        try:
            seen = ap.look(self._part_now(part.number), self._pixels(self._mat_texture(part)), ap.FINE)
            picture = Image.fromarray(seen.top if which == 'mat' else seen.front, 'RGBA')
            name = f'{self.model.names[self.identity]} {"mat" if which == "mat" else "apron"}.png'.replace('/', ' ')
            path, _ = QFileDialog.getSaveFileName(self, 'Save Ring Mat' if which == 'mat' else 'Save Ring Apron', name,
                                                  'PNG picture (*.png)')
            if path:
                picture.save(path)
        except (OSError, ValueError) as exc:
            self.window.error('Arenas', f'The picture could not be saved:\n{exc}')

    def _piece_choices(self):
        """[(title, handler)] of the texture actions of the piece chosen in the list, for the Change texture menu
        (the mat's and the apron's: a picture, another ring's, saved as a picture; another piece's: a picture,
        another ring's or corner's of its kind, saved as a picture)."""
        r = self.model
        part = next((p for p in self.parts()[0] if p.key == self.part), None) if r is not None else None
        if part is None or self.busy:
            return []
        if part.kind in ('mat', 'apron'):
            what = 'Mat' if part.kind == 'mat' else 'Apron'
            return [(f'{what} from a picture file…', lambda: self.mat_picture(part, part.kind)),
                    (f'Another ring\'s {what.lower()}…', lambda: self.bring_into(part)),
                    (f'Save the {what.lower()} as a picture…', lambda: self.save_mat_picture(part, part.kind))]
        noun = PIECE_WORDS.get(part.kind, ('piece',))[0]
        return [(f'{part.title} from a picture file…', lambda: self.piece_texture(part)),
                (f'Another {noun}\'s texture…', lambda: self.choose_piece_texture(part)),
                (f'Save {part.title}\'s texture as a picture…', lambda: self.save_piece_texture(part))]

    def piece_actions(self):
        """The titles of ``_piece_choices`` (the menu's own entries are named as it opens)."""
        self._piece_menu = self._piece_choices()
        return [title for title, _ in self._piece_menu]

    def piece_action(self, n):
        choices = getattr(self, '_piece_menu', None) or []
        if 0 <= n < len(choices):
            choices[n][1]()

    def bring_into(self, part):
        """Another ring's mat (the Mat row) or apron (the Apron row) into this one (the ring chooser)."""
        if part is not None and self.model is not None:
            self.choose_texture(('texture', self._mat_texture(part), 0), (part.kind,))

    # The game's models -------------------------------------------------------------
    def model_options(self, part):
        """([(entry, label)], {entry: hover text}) of the different models the game has for a piece (a Part, or
        a kind of piece): model.arena_parts.models, each file once, named by the first ring that has it. Red /
        Green: the corner's own models alone (Corner Pad 1 the banks' corner pad 1s: the user, 2026-10-18)."""
        from koctool.model.arena_parts import LEGACY_SLOTS
        r = self.model
        kind = getattr(part, 'kind', part)
        slot = None
        key = getattr(part, 'key', '')
        if not r.modern and key[-1:].isdigit() and kind in LEGACY_SLOTS:
            corner = int(key[-1]) - 1
            slots = LEGACY_SLOTS[kind]
            slot = slots[corner] if 0 <= corner < len(slots) else None
        if (kind, slot) not in self._model_options:
            from koctool.model.arena_parts import models
            try:
                found = models(r.assets, kind, r.titles[RINGS], r.english[RINGS], slot)
            except Exception:
                found = []
            self._model_options[kind, slot] = ([(number, shown) for number, shown, _ in found],
                                               {number: tip for number, _, tip in found})
        return self._model_options[kind, slot]

    def model_bytes(self, number):
        """A model of the game as the disc has it."""
        if number not in self._model_bytes:
            self._model_bytes[number] = self._disc_part(number)
        return self._model_bytes[number]

    def model_value(self, part):
        """The entry of the game's model the piece is drawn from now (0: a model file of the user's). A corner
        piece with a file of its own is a copy whose texture coordinates point into the second texture, and a
        model brought with its texels may have them moved to free room: either is named by the model it was
        copied from (the user: "When you unlink, you're not able to change the selections", 2026-10-15: the
        list fell back to "Its own copy" whatever was chosen). Several of the game's models are one shape with
        other texels (a ring's Corner Pad 1 and 2, EWF's pads and Noah's; the user, 2026-10-18: "Selecting some
        options revert to another option"): the one chosen is named (``_chosen``), else the one whose own picture
        is most like the piece's (``_likest``: its texels came with it), not the first of the list."""
        import hashlib
        current = self._part_now(part.number)
        options = self.model_options(part)[0]
        for number, _ in options:
            if self.model_bytes(number) == current:
                return number
        chosen = self.__dict__.get('_chosen', {}).get((self.model.bank, self.identity, part.key))
        if chosen is not None and hashlib.sha1(current).digest() in chosen[1] and any(n == chosen[0] for n, _ in options):
            return chosen[0]
        if part.kind not in ('mat', 'apron'):  # (a model brought with its texels may have them moved: the same
            from koctool.model import ring_corners  # model with other texture coordinates)
            shapes = self.__dict__.setdefault('_model_shapes', {})
            mine = ring_corners.shape(current)
            origin = self._origin(part.number, current)         # (the model the file was made from, kept with it)
            if origin is not None and any(n == origin for n, _ in options):
                if origin not in shapes:
                    shapes[origin] = ring_corners.shape(self.model_bytes(origin))
                if shapes[origin] == mine:
                    return origin
            candidates = []
            for number, _ in options:
                if number not in shapes:
                    shapes[number] = ring_corners.shape(self.model_bytes(number))
                if shapes[number] == mine:
                    candidates.append(number)
            if len(candidates) == 1:
                return candidates[0]
            if candidates:
                return self._likest(part, current, candidates)
        return 0

    def _origin(self, number, current):
        """The game's model (entry) the piece file ``number`` (its bytes now: ``current``) was made from: the
        draft's, or the project's note of it (``ORIGIN``); None."""
        import re
        if number in self.part_drafts:
            return self.part_origins.get(number)
        replacement = self.model.text.replacements.get(number - 1)
        note = getattr(replacement, 'conversion', '') or ''
        found = re.search(r'file([0-9A-F]{4})', note) if note.startswith(ORIGIN[:16]) else None
        return int(found.group(1), 16) + 1 if found else None

    def _likest(self, part, current, candidates):
        """Of the game's models ``candidates`` (one shape), the one whose texels on its own ring's texture are most
        like the piece's on this ring's (remembered per piece, model and texture)."""
        import hashlib
        import numpy as np
        from PIL import Image
        from koctool.model import arena_textures
        from koctool.model.arena_parts import ring_files
        texture = self._texture_of(part)
        key = (self.identity, part.key, hashlib.sha1(current).digest(), hashlib.sha1(self._part_now(texture)).digest())
        cache = self.__dict__.setdefault('_likest_cache', {})
        if key not in cache:
            best = (float('inf'), candidates[0])
            try:
                mine = arena_textures.piece_picture(self._pixels(texture), current)
            except Exception:
                mine = None
            for number in candidates if mine is not None else ():
                ring, slot = self._source_of(number)
                if ring is None:
                    continue
                _, their_texture = ring_files(self.model.assets, ring)
                try:
                    theirs = arena_textures.piece_picture(
                        self._pixels(their_texture + 1 if slot >= 8 else their_texture, original=True), self.model_bytes(number))
                except Exception:
                    theirs = None
                if theirs is None:
                    continue
                theirs = theirs.convert('RGBA').resize(mine.size, Image.Resampling.BILINEAR)
                gap = float(np.abs(np.asarray(theirs, np.float32)[..., :3] - np.asarray(mine.convert('RGBA'), np.float32)[..., :3]).mean())
                best = min(best, (gap, number))
            if len(cache) > 256:
                cache.clear()
            cache[key] = best[1]
        return cache[key]

    def choose_model(self, part, value):
        """Draw the piece from the model of the game's at ``value`` (a draft), with its texels: a pad, turnbuckle
        or extra pad brings its own ring's (``_model_maker``)."""
        if not value or self.busy or self.model is None:
            return
        from koctool.model import ring_corners as r_corners
        from koctool.model.arena_parts import ring_files
        model, i = self.model, self.identity

        def apply():                            # (once the list has closed)
            if self.model is not model or self.identity != i or self.busy:
                return
            make = self._model_maker(part, value)

            def done(result):
                if self.model is model and self.identity == i:
                    # (the model chosen, named by the list while the piece is drawn from these files: recorded
                    # before the drafts go in, which shows the rows again)
                    import hashlib
                    self.__dict__.setdefault('_chosen', {})[(model.bank, i, part.key)] = (
                        value, frozenset(hashlib.sha1(bytes(data)).digest() for data in result['files'].values()))
                    # (the file the piece is drawn from after it: its own slot of the second texture when the
                    # corner byte routes it there; the pieces drawn from that file are named by it too, and it is
                    # kept with the project: _stage_parts)
                    target = part.number
                    if result.get('value') is not None and r_corners.BITS.get(part.key, 0) & result['value']:
                        target = ring_files(model.assets, i)[0] + r_corners.SLOTS[part.key] - 1
                    if target in result['files']:
                        self.part_origins[target] = value
                    self._apply(result)
                    scale = result['scale']
                    if scale < 1.0:
                        where = ('The ring\'s second texture (128 × 128)' if result.get('value') is not None
                                 else 'This ring\'s texture')
                        self.window.toast(f'{where} had room for the model\'s picture only at {round(scale * 100)}% of its '
                                          'size.', 'info')
            self.window.show_task('Bringing the model\'s texture…')
            run_task(lambda context: make(), done=done,
                     failed=lambda exc: self.window.error('Arenas', f'This model could not be used here:\n{exc}'),
                     finished=lambda: self.window.show_task(None))
        QTimer.singleShot(0, apply)

    def _source_of(self, number):
        """(ring, slot) of the game's model entry ``number``: the ring the list names it by (its first), and the
        model's slot there (KOC II 1-10; Red / Green the bank's 0-17); (None, None) if no ring has it."""
        from koctool.model.arena_parts import ring_files
        r = self.model
        span = 10 if r.modern else 18
        for ring in range(r.count(RINGS)):
            try:
                base, _ = ring_files(r.assets, ring)
            except Exception:
                continue
            if base <= number < base + span:
                return ring, number - base + (1 if r.modern else 0)
        return None, None

    def _model_maker(self, part, number, quick=False):
        """A function giving the result ({files: {entry: bytes} that draw ``part`` from the game's model
        ``number`` with its texels, scale: the scale its texels were kept at, value: the ring's corner byte when
        it changes}). KOC II: a pad or turnbuckle brings the texels it reads in the ring it is named by: into the
        ring's second texture (the user: "For the importing of the texture with the model, perhaps make use of the
        texture after the ring texture. That I believe is unused", 2026-10-15; "If you change a model, the
        texture to be used should be on the 2nd texture", 2026-10-18) whenever its pieces' slots there are free;
        else into the ring's texture (model.ring_corners.brought: where it reads them, or free room); a piece
        already there is laid out there again. Red / Green:
        that ring's texture files of the piece copied into this ring's. The mat and the apron: the model alone.
        ``quick``: the texture written with the general writer's colours (the preview of a model tried in the
        list)."""
        from koctool.model.arena_parts import ring_files
        r = self.model
        raw = self.model_bytes(number)
        ring, slot = self._source_of(number)
        plain = lambda: {'files': {part.number: raw}, 'scale': 1.0}     # noqa: E731
        if ring is None or part.kind in ('mat', 'apron'):
            return plain
        if not r.modern:                        # (Red / Green: the piece's own files, the named ring's)
            from koctool.model.arena_parts import legacy_bank
            try:
                theirs = legacy_bank(r.assets, ring)[2][slot]
            except Exception:
                return plain
            files = {part.number: raw}
            for mine, other in zip(part.textures, theirs):
                files[mine] = self._part_now(other)
            return lambda: {'files': files, 'scale': 1.0}
        from koctool.model import ring_corners
        sbase, stex = ring_files(r.assets, ring)
        source = self._pixels(stex + 1 if slot >= 8 else stex)
        if self.has_own_file(part):
            make, _ = self._own_maker(self._own_set(), {ring_corners.SLOTS[part.key]: (raw, source)}, quick)
            return make
        number_ = self._texture_of(part)
        target, current, others = self._pixels(number_), self._part_now(number_), self._others(part)
        group = self._routable(part)
        second = None
        if group:
            second, _ = self._own_maker(self._own_set() | group, {ring_corners.SLOTS[k]: (raw, source) for k in group},
                                        quick)

        def here():
            from PIL import Image
            from koctool.conversion.image_conversion import image_to_texture
            model, painted, moved, scale = ring_corners.brought(raw, source, target, others)
            if quick:
                data = image_to_texture(Image.fromarray(painted, 'RGBA'), 'koc2', template=current, picture_index=0)
            else:
                data = self._encoded(painted, current, True)
            return {'files': {part.number: model, number_: data}, 'scale': scale if moved else 1.0}

        def make():
            if second is None:
                return here()
            try:
                return second()
            except ValueError:                  # (it does not fit there at all)
                return here()
        return make

    def _routable(self, part):
        """The corner pieces drawn from ``part``'s file (it among them) when a model chosen for them can be drawn
        from the ring's second texture: their slots there free (and the ring's, rings 6 and 15 keep their extra
        pads there); not the turnbuckles of a ring with corner accessories, which the game draws from the
        turnbuckles' files. Else None."""
        from koctool.model import ring_corners
        r, i = self.model, self.identity
        exe = self._executable()
        if i >= 27 or part.key not in ring_corners.PIECES or not ring_corners.separable(exe, i):
            return None
        if part.kind == 'turnbuckle' and ring_corners.accessories(exe, i) and \
                ring_corners.game_slot(exe, i, part.key) in (5, 6):
            return None
        group = {p.key for p in self.parts()[0] if p.number == part.number and p.key in ring_corners.PIECES}
        used = {ring_corners.SLOTS[k] for k in self._own_set()}
        if not group or {ring_corners.SLOTS[k] for k in group} & used:
            return None
        return group

    def preview_model(self, part, value):
        """While a piece's model list is open, the Part view shows the model the pointer is on."""
        candidate = (part.key, value) if value else None
        if candidate != self.candidate:
            self.candidate = candidate
            if self.preview.scope.value() == 'part':
                self.request_preview()

    def select_part(self, key):
        """The piece the Part view shows (and the texture under it marks, or shows: Red / Green)."""
        if key == self.part:
            return
        self.part = key
        tab = self.current_tab()
        if tab is not None:
            tab.refresh()
        self.preview.refresh_textures()
        if self.preview.scope.value() == 'part':
            self.request_preview()

    def show_texture(self, index):
        """The texture picture on the plate under the preview (a ring with extra pads has two)."""
        if index != self.texture_shown:
            self.texture_shown = index
            self.preview.refresh_textures()

    # Brought from another ring or game ---------------------------------------------
    known_disc = RefereesPage.known_disc
    other_disc = RefereesPage.other_disc

    def read_other(self, serial, path, done, failed):
        """Read another game's arenas from its disc (off the UI thread), then ``done(serial)``."""
        from koctool.model import arena_sources

        def work(context):
            return arena_sources.read_disc(path)

        def finished(result):
            found, source = result
            self.other_art[found] = source
            done(found)
        run_task(work, done=finished, failed=failed)

    def picker_entries(self, serial, kind, bank):
        """[(entry, label, picture or None)] another game offers the chooser (model.arena_sources)."""
        source = self.other_art[serial]
        if kind == 'texture':
            return [(ring, title, source.thumbs.get(ring)) for ring, title in source.rings]
        return source.entries(kind, bank)

    @staticmethod
    def _thumb(picture, side=PICTURE):
        """A picture fitted into a square plate (a piece's texture is seldom square)."""
        if picture is None:
            return None
        from PIL import Image, ImageOps
        fitted = ImageOps.contain(picture.convert('RGBA'), (side, side), Image.Resampling.LANCZOS)
        plate = Image.new('RGBA', (side, side), (0, 0, 0, 0))
        plate.paste(fitted, ((side - fitted.width) // 2, (side - fitted.height) // 2))
        return plate

    def _arena_source(self, serial):
        """The ``ArenaSource`` of a game: this project's own, or another disc's read; None."""
        r = self.model
        return self.own_source[1] if serial == r.profile and self.own_source else self.other_art.get(serial)

    def piece_entries(self, serial, key):
        """[(ring, label, picture or None)] of the rings of a game (this project: its own source) with their
        texture of the piece ``key`` (the user, 2026-10-18: for a corner pad "the texture for the associated
        arenas ... instead of the ring texture"; the chooser's Piece box picks the corner, any corner's)."""
        source = self._arena_source(serial)
        if source is None:
            return []
        return [(ring, title, self._thumb(source.piece_picture(ring, key))) for ring, title in source.rings]

    def pieces_read(self, serial, key):
        """Whether a game's rings' pictures of the piece ``key`` are read (``piece_entries`` shows them at once)."""
        source = self._arena_source(serial)
        return source is None or source.pieces_read(key)

    def read_pieces(self, serial, key, done, failed):
        """Read a game's rings' pictures of the piece ``key`` off the UI thread, then ``done(key)``."""
        source = self._arena_source(serial)

        def work(context):
            source.read_pieces(key)
            return key
        run_task(work, done=done, failed=failed)

    def ring_texture_sheets(self, serial, ring, key=None):
        """``TextureSheetDialog`` sheets of a ring of a game: the texture files its piece ``key`` is drawn from
        (KOC II: the ring's texture, the piece's box marked), or, without a piece, the ring's texture (Red /
        Green: its mat's files)."""
        r = self.model
        source = self.own_source[1] if serial == r.profile and self.own_source else self.other_art.get(serial)
        if source is None:
            return []
        part, textures = source.piece(ring, key or 'mat')
        sheets = []
        for number, image in textures:
            boxes = []
            if part is not None and not source.legacy and key:
                from koctool.model import arena_textures
                _, box = arena_textures.area(bytes(source.assets.text.read(part.number)), image.size)
                if box is not None:
                    boxes = [tuple(int(v) for v in box)]
            sheets.append((f'file{number - 1:04X}', image, boxes, boxes))
        return sheets

    def another_rings(self, key):
        """Change texture › Use another ring's…: a Red / Green piece's own files (the texture shown is a
        corner pad's, a post's ...) from that piece of another ring; else the ring's mat and apron."""
        r = self.model
        part = next((p for p in self.parts()[0] if p.key == self.part), None) if r is not None else None
        if (r is not None and not r.modern and part is not None and part.kind not in ('mat', 'apron') and key is not None
                and key[1] in part.textures):
            self.choose_piece_texture(part)
            return
        self.choose_texture(key)

    def piece_siblings(self, part):
        """[(key, title)] of the ring shown's pieces of the kind of ``part``, every corner's: the textures it can
        take (the user, 2026-10-18: "Corner Pad 4 can have Corner Pad 1's texture etc")."""
        found = [(p.key, p.title) for p in self.parts()[0] if p.kind == part.kind]
        return found if any(key == part.key for key, _ in found) else [(part.key, part.title), *found]

    def choose_piece_texture(self, part):
        """The chooser of the rings' textures of one kind of piece, any corner's (this project's, or another
        game's); the one picked is brought into this ring's piece (``bring_piece``)."""
        from koctool.model import arena_sources
        r, i = self.model, self.identity
        if r is None or i is None or self.busy or part is None:
            return
        model = r
        pieces = self.piece_siblings(part)

        def open_chooser(source):
            if self.model is not model or self.identity != i:
                return
            self.own_source = (model, source)
            dialog = ArenaPicker(self, 'piece', [], i, bank=RINGS, tile=(PICTURE, PICTURE), piece=part, pieces=pieces)
            if dialog.exec() and dialog.chosen is not None:
                self.bring_piece(dialog.game, dialog.chosen, part, dialog.piece_key)
        # (each ring's texture of the piece, read once; another corner's as the Piece box picks it: KOC II's
        # four corners took 12 s together)
        if self.own_source is not None and self.own_source[0] is r:
            source = self.own_source[1]

            def work(context):
                source.read_pieces(part.key)
                return source
        else:
            def work(context):
                source = arena_sources.source(model.assets, model.titles[RINGS])
                source.read_pieces(part.key)
                return source
        self.window.show_task('Reading the rings\' textures…')
        run_task(work, done=open_chooser, failed=lambda exc: self.window.error('Arenas', f'The rings could not be read:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def bring_piece(self, serial, ring, part, key=None):
        """Draft the texture of the piece ``key`` (another corner's too; else ``part``'s own) of ``ring`` of the
        game ``serial`` (this project's own game: of this project) as the shown ring's piece ``part``'s: Red /
        Green the files themselves where the game and the sizes are the same, else the picture cut into them;
        KOC II painted where the piece takes its texels."""
        import numpy as np
        r, i = self.model, self.identity
        key = key or part.key
        source = self.own_source[1] if serial == r.profile and self.own_source else self.other_art.get(serial)
        if source is None or self.busy or (serial == r.profile and ring == i and key == part.key):
            return
        theirs, textures = source.piece(ring, key)
        picture = source.piece_picture(ring, key)
        if theirs is None or picture is None:
            self.window.toast('That ring has no such piece to bring.', 'warning')
            return
        modern = r.modern
        if not modern:
            sizes = [p.size for p in self.parts()[1] if p.number in part.textures]
            numbers = [p.number for p in self.parts()[1] if p.number in part.textures]
            currents = {entry: self._part_now(entry) for entry in numbers}
            same = (serial == r.profile and len(textures) == len(numbers)
                    and [image.size for _, image in textures] == sizes)
            files_theirs = [bytes(source.assets.text.read(number)) for number, _ in textures] if same else []
        else:
            number = self._texture_of(part)
            pixels, raw, others, current = self._pixels(number), self._part_now(part.number), self._others(part), self._part_now(number)

        def work(context):
            from koctool.model import arena_textures
            if not modern:
                if same:
                    return dict(zip(numbers, files_theirs))
                return {entry: self._encoded(np.asarray(piece), currents[entry], False)
                        for entry, piece in zip(numbers, arena_textures.pictures_apart(picture, sizes))}
            return {number: self._encoded(arena_textures.piece_painted(pixels, raw, picture, others), current, True)}
        self._draft_files(work, f'{part.title.lower()}\'s texture')

    def picker_english(self, serial, kind, bank, entry):
        """The English of a chooser's entry (its hover text: the labels are the games' own names): the ring
        it is the name or picture of; None when unknown (a venue choice, a line no ring shows)."""
        r = self.model
        if r is None or bank != RINGS:
            return None
        if serial == r.profile:
            names = r.english.get(bank, ())
            return names[entry] if 0 <= entry < len(names) else None
        source = self.other_art.get(serial)
        return source.english_of(kind, bank, entry) if source is not None else None

    def picker_size(self, kind, bank):
        """The size of an empty slot's plate in the chooser."""
        art = self.model.arts.get(bank)
        crop = art.crop('name' if kind == 'name' else 'portrait', 0) if art is not None else None
        return crop.size if crop is not None else (126, 126)

    def existing_art(self, kind):
        """[(entry, label, picture)]: every name line / menu picture of the bank shown as the project has it
        now (with drafts), in the game's order; the picture is None for one the game leaves empty."""
        from koctool.model.referee_art import drawn
        r = self.model
        art = r.art if r is not None else None
        if art is None:
            return []
        words = r.picture_names.get(r.bank) or ()
        # (Red / Green's rings: by the names the list shows, as KOC II's are: their name lines say 新日本 for
        # three of them; the user, 2026-10-18: the arena names "instead of ID's or Picture 1")
        named = r.names if not r.modern and r.bank == RINGS else words
        crops = art.names if kind == 'name' else art.portraits
        found = []
        for n, crop in enumerate(crops):
            draft = self.art_drafts.get((crop.entry, crop.box))
            picture = drawn(draft) if draft is not None else art.picture(kind, n)
            found.append((n, named[n] if n < len(named) else f'{n:04X}', picture))
        return found

    def choose_existing(self, kind, which=0):
        """Give the arena shown another one's name or menu picture: of this project, or of another King of
        Colosseum disc (set, laid out and toned as this game's own)."""
        r, slot = self.model, self._slot(which)
        if r is None or slot is None or self.busy or self._art_key(kind, which) is None:
            return
        crop = r.art.crop(kind, slot)
        tile = None
        if kind == 'portrait':
            tile = (round(PICTURE * crop.size[0] / crop.size[1]), PICTURE)
        dialog = ArenaPicker(self, kind, self.existing_art(kind), slot, bank=r.bank, tile=tile)
        if dialog.exec() and dialog.chosen is not None:
            if dialog.game == r.profile:
                self.copy_art(kind, dialog.chosen, which)
            else:
                self.import_art(kind, dialog.game, dialog.chosen, which)

    def _fit_art(self, kind, which, make, trouble):
        """Draft the picture ``make()`` returns (off the UI thread) as the name / menu picture ``which`` of the
        arena shown, as the sheet texture can hold it."""
        from koctool.model import referee_art
        r, i, slot = self.model, self.identity, self._slot(which)
        art, bank = r.art, r.bank

        def work(context):
            return referee_art.fitter(art, kind, slot).fit(make())

        def done(picture):
            if self.model is r and self.identity == i and r.bank == bank:
                self.set_art(kind, picture, which)
        self.window.show_task('Fitting the picture…')
        run_task(work, done=done, failed=lambda exc: self.window.error('Arenas', f'{trouble}:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def copy_art(self, kind, source, which=0):
        """Draft the name / menu picture of this project's entry ``source`` as the shown arena's (an empty
        one's: the shown one's becomes empty)."""
        from koctool.model import referee_art
        r, slot = self.model, self._slot(which)
        crop = r.art.crop(kind, slot)
        if source == slot or r.art.crop(kind, source) is None:
            return
        theirs = r.art.crop(kind, source)
        draft = self.art_drafts.get((theirs.entry, theirs.box))
        raw = draft if draft is not None else r.art.raw(kind, source)
        picture = referee_art.drawn(raw)
        size = crop.size

        def make():
            if picture is None:
                return referee_art.empty_picture(raw, size)
            if picture.size != size:
                from PIL import Image
                return picture.resize(size, Image.Resampling.LANCZOS)
            return picture
        self._fit_art(kind, which, make, 'This picture could not be used')

    def import_art(self, kind, serial, entry, which=0):
        """Draft another game's name / menu picture as the shown arena's, in this game's format: a name set
        again as this game sets its names (referee_art.name_between); a ring picture laid out as this game's
        (the mat over the apron) and in its colours (model.arena_picture)."""
        from koctool.model import arena_picture, referee_art
        r, slot = self.model, self._slot(which)
        source = self.other_art.get(serial)
        crop = r.art.crop(kind, slot) if slot is not None else None
        if source is None or crop is None or self.busy:
            return
        art = source.art.get(r.bank)
        picture = art.picture(kind, entry, original=True) if art is not None else None
        if picture is None:
            return
        size, bank, profile = crop.size, r.bank, r.profile
        legacy = not r.modern
        line = arena_picture.menu_line(r.art.raw(kind, slot, original=True)) if legacy and kind == 'portrait' else None
        if kind == 'name':
            style = self._name_style(crop)
            words = source.words.get(bank) or ()
            text = words[entry] if entry < len(words) else ''
            theirs = referee_art.name_measure([(words[n], art.picture('name', n, original=True))
                                               for n in range(min(len(words), len(art.names)))])
            names = r.picture_names.get(bank) or ()
            mine = referee_art.name_measure([(names[n], r.art.picture('name', n, original=True))
                                             for n in range(min(len(names), len(r.art.names)))], style.glyphs)

        def make():
            if kind == 'name':
                if theirs is None or mine is None:
                    return referee_art.render_name(text, size, style)
                return referee_art.name_between(picture, text, size, theirs, mine, style)
            if bank != RINGS:
                from PIL import Image
                return picture.convert('RGBA').resize(size, Image.Resampling.LANCZOS)
            seen = arena_picture.cell_look(picture, source.legacy)
            return arena_picture.menu_picture(arena_picture.converted(seen, serial, profile), size, legacy, line)
        self._fit_art(kind, which, make, 'This picture could not be used')

    def picture_from_texture(self):
        """The ring's menu picture made from its own mat and apron, as the game's own menu pictures are laid
        out (model.arena_picture: the mat from above over the apron's front), with the drafts."""
        from koctool.model import arena_picture
        from koctool.model.arena_parts import ring_files
        r, i = self.model, self.identity
        if r is None or i is None or r.bank != RINGS or self.busy or self._art_key('portrait') is None:
            return
        crop = r.art.crop('portrait', self._slot())
        base, texture = ring_files(r.assets, i)
        mat = next((part for part in self.parts()[0] if part.kind == 'mat'), None)
        if not r.modern:                        # (Red / Green: the mat model's own texture file)
            if mat is None or not mat.textures:
                return
            base, texture = mat.number, mat.textures[0]
        model, picture = self._part_now(base), self._part_now(texture)
        size, legacy = crop.size, not r.modern
        line = arena_picture.menu_line(r.art.raw('portrait', self._slot(), original=True)) if legacy else None

        def make():
            return arena_picture.menu_picture(arena_picture.look(model, picture, 256), size, legacy, line)
        self._fit_art('portrait', 0, make, 'The picture could not be made from this ring\'s texture')

    def choose_texture(self, key, parts=('mat', 'apron')):
        """Bring another ring's mat and apron (or ``parts``: the mat or the apron alone) into the ring shown: a
        ring of this project, or of another King of Colosseum disc (model.arena_picture: painted where this
        ring's mat model takes its mat and aprons from, in this game's colours; the corner pads and turnbuckles
        stay this ring's)."""
        from koctool.model import arena_sources
        r, i = self.model, self.identity
        if r is None or i is None or self.busy or key is None or key[2] != 0:
            return
        model = r

        def open_chooser(source):
            if self.model is not model or self.identity != i:
                return
            self.own_source = (model, source)
            choices = [(ring, title, source.thumbs.get(ring)) for ring, title in source.rings]
            dialog = ArenaPicker(self, 'texture', choices, i, bank=RINGS, tile=(PICTURE, PICTURE), parts=parts)
            if dialog.exec() and dialog.chosen is not None:
                self.bring_ring(dialog.game, dialog.chosen, parts)
        known = self.own_source[1] if self.own_source is not None and self.own_source[0] is r else None
        if known is not None and all(ring in known.thumbs for ring, _ in known.rings):
            open_chooser(known)
            return

        def work(context):                      # this project's rings, drawn small for the chooser (the piece
            source = known or arena_sources.source(model.assets, model.titles[RINGS])      # chooser draws none)
            for ring, _ in source.rings:
                source.thumb(ring)
            return source
        self.window.show_task('Drawing the rings…')
        run_task(work, done=open_chooser, failed=lambda exc: self.window.error('Arenas', f'The rings could not be drawn:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    def bring_ring(self, serial, ring, parts=('mat', 'apron')):
        """Draft the look of ``ring`` of the game ``serial`` (this project's own game: of this project) as the
        shown ring's mat and apron (``parts``: or one of them)."""
        from koctool.model import arena_picture
        from koctool.model.arena_parts import ring_files
        r, i = self.model, self.identity
        source = self.own_source[1] if serial == r.profile else self.other_art.get(serial)
        if source is None or self.busy or (serial == r.profile and ring == i):
            return
        base, texture = ring_files(r.assets, i)
        model, current, profile = self._part_now(base), self._part_now(texture), r.profile
        # (the ring's other pieces: what they are drawn from in the texture is left alone; Red's and Green's
        # have texture files of their own)
        mat = next((part for part in self.parts()[0] if part.kind == 'mat'), None)
        others = self._others(mat) if r.modern and mat is not None else []

        def work(context):
            from PIL import Image
            from koctool.conversion.image_conversion import image_to_texture
            # The look is drawn finer than any game keeps a mat, the patches are cut from it in one step, and the
            # texture's 256 colours are chosen for the result (arena_picture.FINE, in_colours).
            seen = arena_picture.converted(source.look(ring, arena_picture.FINE), serial, profile)
            painted = arena_picture.repainted(arena_picture.texture_array(current), model, seen, others, parts)
            painted = arena_picture.in_colours(painted)
            return image_to_texture(Image.fromarray(painted, 'RGBA'), 'koc2' if profile == 'SLPM_656.02' else 'koc1',
                                    template=current, picture_index=0)

        def done(data):
            if self.model is r and self.identity == i:
                self.set_part(texture, data)
        self.window.show_task('Painting the ring\'s texture…')
        run_task(work, done=done, failed=lambda exc: self.window.error('Arenas', f'This ring could not be brought:\n{exc}'),
                 finished=lambda: self.window.show_task(None))

    # Availability ----------------------------------------------------------------
    def set_availability(self, value):
        r, i = self.model, self.identity
        if r is not None and i is not None:
            self.act(lambda: r.availability(r.bank, i, value))

    def reset_availability(self):
        r, i = self.model, self.identity
        if r is not None and i is not None:
            self.act(lambda: r.availability(r.bank, i, r.native[r.bank][i]))

    def refresh_availability(self):
        r = self.model
        if r is None:
            return
        self.roster.set_availability({arena_key(bank, i): r.state(bank, i) for bank in BANKS
                                      for i in range(r.count(bank))})
        self._update_availability_badge()

    def _update_availability_badge(self):
        r, i = self.model, self.identity
        state = r.state(r.bank, i) if r is not None and i is not None else None
        self.availability.set_state(state)
        self.availability.setToolTip('Availability on the settings screens' + (
            f': {AVAILABILITY_TEXT[state]}' if state in AVAILABILITY_TEXT else '') + ' (click to change it)')
        self.availability.setEnabled(state is not None)
        if self.availability_popup is not None:
            self.availability_popup.refresh()

    def open_availability(self):
        if self.identity is None or self.model is None:
            return
        if self.availability_popup is None:
            self.availability_popup = ArenaAvailabilityPopup(self, self.availability)
        self.availability_popup.open_at(self.availability)

    # ------------------------------------------------------------- actions
    def _differs(self):
        r, i = self.model, self.identity
        if r is None or i is None:
            return False
        if r.flag(r.bank, i) != r.native[r.bank][i]:
            return True
        if any(self.part_state(('file', number))[1] for number in self._ring_numbers()):
            return True
        if r.modern and r.bank == RINGS and r.corners[i]:
            return True
        return r.art is not None and any(self.art_state(kind, which)[1] for which, slot in enumerate(self.slots())
                                         for kind in ('name', 'portrait') if r.art.crop(kind, slot) is not None)


    def import_ring(self):
        from PyQt6.QtWidgets import QInputDialog
        from koctool.model import arena_additions, arena_art, arena_sources, referee_art
        model, selected_ring = self.model, self.identity
        if (model is None or not model.modern or model.bank != RINGS or selected_ring is None
                or self.ring_import is not None or self.busy):
            return
        template = arena_additions.layout_id(model.assets.executable, selected_ring)
        slot = model.count(RINGS)
        if slot >= arena_additions.LIMIT:
            self.window.toast('All three additional ring slots are in use.', 'warning')
            return
        disc, ok = QInputDialog.getItem(self, 'Import KOC1 Ring',
                                        f'Use {model.english[RINGS][template]} for the ring layout. Source disc',
                                        ['KOC1 Red', 'KOC1 Green'], 0, False)
        if not ok:
            return
        serial = arena_art.RED if disc == 'KOC1 Red' else arena_art.GREEN
        path = self.other_disc(serial, self)
        if not path:
            return

        def selected(result):
            if self.model is not model or self.identity != selected_ring or model.bank != RINGS:
                return
            actual, source = result
            if actual != serial:
                self.window.error('Arenas', 'The chosen disc has a different serial.')
                return
            choices = [f'{n:04X}  {source.english[n]}' for n, _ in source.rings]
            if not choices:
                self.window.error('Arenas', 'This disc has no readable rings.')
                return
            chosen, ok = QInputDialog.getItem(self, 'Import KOC1 Ring', 'Source ring', choices, 0, False)
            if not ok:
                return
            n = source.rings[choices.index(chosen)][0]
            name, ok = QInputDialog.getText(self, 'Import KOC1 Ring', 'Name in the ring selection menu',
                                            text=source.english[n])
            if not ok:
                return
            name = name.strip()
            try:
                if not 0 < len(name.encode('cp932')) < arena_additions.NAME_BYTES or '\0' in name:
                    raise ValueError('Use a ring name between 1 and 31 encoded bytes.')
                if name in arena_art.ring_names(model.assets.executable):
                    raise ValueError('There is already a ring with this name.')
                crop = model.arts[RINGS].crop('name', template)
                style = self._name_style(crop)
            except (ValueError, UnicodeError) as exc:
                self.window.error('Arenas', str(exc))
                return
            def ready(draft):
                if self.model is model and self.ring_import is None:
                    self.ring_import = draft
                    self.changed()
                    self._update_actions()
                    self.window.toast(f'{name} is ready for slot {slot:04X}. Apply Changes to add it.')
            def prepare(ctx):
                from koctool.model import caption_art
                captions = caption_art.load(model.assets.text, model.iso)
                reference = captions.crop('screen_1518', 16) if captions else None
                label = (referee_ring_name(captions, reference, name, crop.size) if reference else
                         referee_art.left_align_referee_name(referee_art.render_name(name, crop.size, style)))
                return arena_additions.prepare(source, n, template, slot, name, label)
            run_task(prepare,
                     done=ready, failed=lambda exc: self.window.error('Import KOC1 Ring', str(exc)))
        self.window.show_task('Reading KOC1 rings…')
        run_task(lambda ctx: arena_sources.read_disc(path), done=selected,
                 failed=lambda exc: self.window.error('Import KOC1 Ring', str(exc)),
                 finished=lambda: self.window.show_task(None))

    def _commit(self, edits, files):
        if self.ring_import is not None:
            self._pending = arena_key(RINGS, self.ring_import.slot)
        super()._commit(edits, files)

    def _refresh_new_ring(self):
        from koctool.model.arena_additions import LIMIT
        model = self.model
        shown = bool(model and model.modern and self.roster.database.currentData() == TITLES[RINGS])
        self.new_ring_button.setVisible(shown)
        if not shown:
            return
        left = LIMIT - model.count(RINGS)
        selected = model.bank == RINGS and self.identity is not None
        self.new_ring_button.setEnabled(selected and left > 0 and self.ring_import is None and not self.busy)
        if not left:
            tip = 'All additional ring slots are in use.'
        elif self.ring_import is not None:
            tip = 'Apply or revert the pending ring import first.'
        elif not selected:
            tip = 'Select a ring to use its layout for the import.'
        else:
            tip = f'Import a KOC1 ring using the selected layout. {left} open slot{"s" if left != 1 else ""}.'
        self.new_ring_button.setToolTip(tip)

    def _update_actions(self):
        self._refresh_new_ring()
        self.action_align_names.setEnabled(bool(self.model and any(self.model.arts.values())) and not self.busy)
        self.action_reset.setEnabled(not self.busy and self._differs())

    def reset_arena(self):
        """Everything of this arena as the game has it: its pictures and its availability."""
        r, i = self.model, self.identity
        if r is None or i is None:
            return
        self.reset_availability()
        if r.art is not None:
            for which, slot in enumerate(self.slots()):
                for kind in ('name', 'portrait'):
                    if r.art.crop(kind, slot) is not None:
                        self.reset_art(kind, which)
        files = {}
        try:
            files = {number: self._disc_part(number) for number in self._ring_numbers()
                     if self.part_state(('file', number))[1]}
        except Exception as exc:
            self.window.toast(str(exc), 'warning')
        changed = bool(files)
        if r.modern and r.bank == RINGS and r.corners[i]:
            r.corners[i] = 0                    # (every corner piece drawn from the ring's texture again)
            self.__dict__.get('_own_origins', {}).pop(i, None)
            changed = True
        if changed:
            self.set_parts(files)

    def _ring_numbers(self):
        """The entries of the ring shown: its pieces' files and its pictures (KOC II: all ten model slots and
        both textures, the ones no piece is drawn from now too)."""
        r, i = self.model, self.identity
        models, pictures = self.parts()
        numbers = {m.number for m in models} | {p.number for p in pictures}
        if r.modern and r.bank == RINGS and not r.reserved(RINGS, i):
            from koctool.model.arena_parts import ring_files
            try:
                base, texture = ring_files(r.assets, i)
                numbers |= set(range(base, base + 10)) | {texture, texture + 1}
            except Exception:
                pass
        return sorted(numbers)

    # ------------------------------------------------------------ preview
    def request_preview(self, force=False):
        tab = self.current_tab()
        if self.identity is None or tab is None:
            return
        self.preview_timer.start()

    def _preview_now(self):
        r, i = self.model, self.identity
        if r is None or i is None:
            return
        view = self.preview.view
        if r.bank != RINGS:                     # (a venue has no preview: its frame is not shown)
            return
        self.preview.refresh_textures()
        if r.reserved(RINGS, i):
            self.preview.set_part_available(False)
            view.show_message('No Texture Set', 'This ring has no texture set on the disc.')
            return
        parts, _ = self.parts()
        self.preview.set_part_available(bool(parts))
        alone = None
        if self.preview.scope.value() == 'part' and parts:
            alone = next((part for part in parts if part.key == self.part), None)
            if alone is None:                   # the first piece, until one is chosen
                alone = parts[0]
                self.part = alone.key
                tab = self.current_tab()
                if tab is not None:
                    tab.refresh()
        maker, tried = None, None
        if alone is not None and self.candidate is not None and self.candidate[0] == alone.key:
            tried = self.candidate[1]
            maker = self._model_maker(alone, tried, quick=True)     # (the model tried, with its texels)
        key = (i, alone.key if alone is not None else None, tried, self.parts_version)
        subject = (i, alone.key if alone is not None else None)
        if alone is None and self._ring_result is not None and self._ring_result[0] == key:
            view.show_ring(self._ring_result[1], False, subject)
            return
        if alone is not None and self._part_result is not None and self._part_result[0] == key:
            view.show_ring(self._part_result[1], True, subject)
            return
        self._preview_cancel.set()
        self._preview_cancel = cancelled = Event()
        self._preview_serial += 1
        serial, model = self._preview_serial, r
        view.show_loading()
        drafts, exe, project = dict(self.part_drafts), self._executable(), r.assets
        only = set(alone.components) if alone is not None else None

        def work(context):
            from koctool.model.arena_preview import prepare_ring
            tried = maker() if maker is not None else None
            files = {**drafts, **(tried['files'] if tried else {})}
            shown = exe
            if tried and tried.get('value') is not None:        # (drawn from the second texture)
                from koctool.model import ring_corners
                shown = ring_corners.write(exe, project.original_executable, {i: tried['value']})
            moved = shown is not project.executable
            assets = _DraftAssets(project, files, shown if moved else None) if files or moved else project
            return prepare_ring(assets, i, cancelled, only) if only is not None else prepare_ring(assets, i, cancelled)

        def done(result):
            if serial != self._preview_serial or cancelled.is_set() or self.model is not model:
                return
            if result is None:
                view.show_message('No Preview', 'This ring has no model to preview.')
                return
            if alone is None:
                self._ring_result = (key, result)
            else:
                self._part_result = (key, result)
            view.show_ring(result, alone is not None, subject)

        def failed(exc):
            from concurrent.futures import CancelledError
            if serial == self._preview_serial and not isinstance(exc, CancelledError):
                view.show_message('Preview Unavailable', str(exc))
        self._preview_task = run_task(work, done=done, failed=failed)
