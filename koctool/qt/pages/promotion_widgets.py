"""Widgets for the Promotions page: logo plates, availability, reorderable lists,
the logo chooser / import dialogs and the wrestler preview panel."""
from concurrent.futures import CancelledError
import unicodedata

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPixmap
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QGridLayout, QHBoxLayout, QListWidget,
                             QListWidgetItem, QProgressBar, QPushButton, QSplitter, QStackedWidget,
                             QStyle, QStyledItemDelegate, QTreeWidget, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.imageview import pil_to_qimage
from koctool.qt.pages.wrestler_widgets import FRAME_GAP, FRAME_PADDING, OverlayScrollArea
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, EmptyState, SearchField, button, hbox, label, set_role

STATE_ROLE = Qt.ItemDataRole.UserRole + 20     # '', 'changed' or 'applied'
SUBTITLE_ROLE = Qt.ItemDataRole.UserRole + 21
MUTED_ROLE = Qt.ItemDataRole.UserRole + 22
ID_ROLE = Qt.ItemDataRole.UserRole


def normalized(text):
    """Case/width-insensitive search key (ASCII queries match full-width game names)."""
    return unicodedata.normalize('NFKC', text or '').casefold()


def state_brush(state):
    t = theme.tokens()
    if state == 'changed':
        return QBrush(QColor(t.changed))
    if state == 'applied':
        return QBrush(QColor(t.applied))
    return QBrush()


def logo_pixmap(image, width, height, padding=6, radius=7, limit=2):
    """A logo contained in a neutral rounded plate so dark and light artwork both read (enlarged at most
    ``limit`` times, so small artwork is not blurred)."""
    t = theme.tokens()
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0.5, 0.5, width - 1, height - 1), radius, radius)
    painter.fillPath(path, QColor(t.text_faint))
    if image is not None:
        qimage = pil_to_qimage(image)
        scaled = qimage.scaled(max(1, width - padding * 2), max(1, height - padding * 2),
                               Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        if scaled.width() > qimage.width() * limit:
            scaled = qimage.scaled(int(qimage.width() * limit), int(qimage.height() * limit),
                                   Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        painter.drawImage(QPointF((width - scaled.width()) / 2, (height - scaled.height()) / 2), scaled)
    painter.end()
    return pixmap


class LogoPlate(QWidget):
    """A logo on its neutral rounded plate, filling the widget (re-rendered when it resizes or the theme
    changes): the Logo Library cards, the logo chooser and the Order tab's logo preview."""

    def __init__(self, padding=8, radius=8, limit=2, parent=None):
        super().__init__(parent)
        self.image = None
        self.padding, self.radius, self.limit = padding, radius, limit
        self._cache = None
        theme.follow(self, self._restyle)

    def _restyle(self):
        self._cache = None
        self.update()

    def set_image(self, image):
        if image is not self.image:
            self.image = image
            self._restyle()

    def paintEvent(self, event):
        ratio = self.devicePixelRatioF()
        size = (round(self.width() * ratio), round(self.height() * ratio))
        if self._cache is None or self._cache[0] != size:
            pixmap = logo_pixmap(self.image, *size, padding=round(self.padding * ratio),
                                 radius=self.radius * ratio, limit=self.limit * ratio)
            pixmap.setDevicePixelRatio(ratio)
            self._cache = (size, pixmap)
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self._cache[1])
        painter.end()


class LogoCanvas(QWidget):
    """Shows a logo at 100% (reduced only to fit) on the checkerboard."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.setMinimumSize(220, 180)
        theme.follow(self, lambda: self.update())

    def set_image(self, image):
        self.image = pil_to_qimage(image) if image is not None else None
        self.update()

    def paintEvent(self, event):
        t = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
        painter.fillPath(path, QColor(t.viewport))
        painter.setPen(QColor(t.border))
        painter.drawPath(path)
        if self.image is not None:
            area = self.rect().adjusted(12, 12, -12, -12)
            image = self.image
            if image.width() > area.width() or image.height() > area.height():
                image = image.scaled(area.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
            x = area.left() + (area.width() - image.width()) // 2
            y = area.top() + (area.height() - image.height()) // 2
            tile = QPixmap(16, 16)
            tile.fill(QColor(t.checker_a))
            tiles = QPainter(tile)
            tiles.fillRect(0, 0, 8, 8, QColor(t.checker_b))
            tiles.fillRect(8, 8, 8, 8, QColor(t.checker_b))
            tiles.end()
            painter.drawTiledPixmap(x, y, image.width(), image.height(), tile)
            painter.drawImage(x, y, image)
        painter.end()


# ----------------------------------------------------------------- list views
class PromotionDelegate(QStyledItemDelegate):
    """Logo plate, name and a faint meta line; tinted for drafts / applied edits."""
    HEIGHT = 50

    def sizeHint(self, option, index):
        return QSize(200, self.HEIGHT)

    def paint(self, painter, option, index):
        t = theme.tokens()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(2, 2, -2, -2)
        state = index.data(STATE_ROLE) or ''
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        fill = (QColor(t.accent_soft) if selected else QColor(t.changed) if state == 'changed'
                else QColor(t.applied) if state == 'applied' else QColor(t.hover) if hover else None)
        if fill is not None:
            path = QPainterPath()
            path.addRoundedRect(QRectF(rect), 7, 7)
            painter.fillPath(path, fill)
        if selected:
            painter.fillRect(QRectF(rect.left(), rect.top() + 8, 3, rect.height() - 16), QColor(t.accent))
        pixmap = index.data(Qt.ItemDataRole.DecorationRole)
        x = rect.left() + 10
        if isinstance(pixmap, QPixmap):
            painter.drawPixmap(x, rect.top() + (rect.height() - pixmap.height()) // 2, pixmap)
            x += pixmap.width() + 10
        muted = bool(index.data(MUTED_ROLE))
        title = index.data(Qt.ItemDataRole.DisplayRole) or ''
        subtitle = index.data(SUBTITLE_ROLE) or ''
        font = QFont(option.font)
        font.setWeight(QFont.Weight.DemiBold if selected else QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(t.text_faint if muted else t.text))
        width = rect.right() - x - 8
        metrics = painter.fontMetrics()
        painter.drawText(QRectF(x, rect.top() + 6, width, 20), Qt.AlignmentFlag.AlignVCenter,
                         metrics.elidedText(title, Qt.TextElideMode.ElideRight, int(width)))
        small = QFont(option.font)
        small.setPointSizeF(max(7.5, option.font.pointSizeF() - 1.5))
        painter.setFont(small)
        painter.setPen(QColor(t.text_faint))
        painter.drawText(QRectF(x, rect.top() + 25, width, 18), Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideRight, int(width)))
        if state:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.warning if state == 'changed' else t.success))
            painter.drawEllipse(QPointF(rect.right() - 10, rect.top() + 14), 3.5, 3.5)
        painter.restore()


class ReorderTree(QTreeWidget):
    """QTreeWidget whose internal drag & drop reports (dragged id, target id, after)
    instead of moving items itself; the page applies the move to the model."""
    moved = pyqtSignal(int, int, bool)

    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.setColumnCount(len(columns))
        self.setHeaderLabels(columns)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setAlternatingRowColors(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDropIndicatorShown(True)
        self.can_drag = lambda: True

    def startDrag(self, actions):
        if self.can_drag():
            super().startDrag(actions)

    def dropEvent(self, event):
        source = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        position = self.dropIndicatorPosition()
        # Never let Qt move or delete the rows; the model decides.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        if source is None:
            return
        if target is None or position == QAbstractItemView.DropIndicatorPosition.OnViewport:
            target = self.topLevelItem(self.topLevelItemCount() - 1)
            after = True
        else:
            after = position == QAbstractItemView.DropIndicatorPosition.BelowItem
        if target is None or target is source:
            return
        identity, other = source.data(0, ID_ROLE), target.data(0, ID_ROLE)
        QTimer.singleShot(0, lambda: self.moved.emit(int(identity), int(other), bool(after)))

    @staticmethod
    def item_flags():
        return (Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDragEnabled)


# --------------------------------------------------------------- availability
class AvailabilityEditor(QWidget):
    """Availability (Available / Unlockable / Hidden, as the badges say) with the stored value beside it, like the
    Wrestlers page's availability popup (legacy AvailabilityChoice)."""
    edited = pyqtSignal(int)
    invalid = pyqtSignal(str)

    KINDS = ('Available', 'Unlockable', 'Hidden')

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.kind = QComboBox()
        self.kind.setMinimumWidth(120)
        self.unlock = QComboBox()
        self.unlock.setMinimumWidth(90)
        self.unlock.setToolTip('The stored value: 0000 when available, the hidden value, or one of the game’s unlock '
                               'IDs (the game shows the promotion once that unlock condition is met; Unlocks & Hidden '
                               'can force unlock IDs on).')
        layout.addWidget(self.kind, 3)          # the Wrestlers popup's proportions
        layout.addWidget(self.unlock, 2)
        self.value = None
        self.initial = None
        self.original = None
        self.hidden = 2
        self.allowed = ()
        self.classify = lambda v: 1
        self.enabled = True
        self._quiet = False
        self.kind.activated.connect(lambda *_: self._kind_changed())
        self.unlock.activated.connect(lambda *_: self._changed())

    def configure(self, value, original, unlocks, hidden, classify, enabled=True):
        self._quiet = True
        try:
            self.value = self.initial = value
            self.original = original
            self.hidden, self.classify = hidden, classify
            self.allowed = tuple(dict.fromkeys((*unlocks, *(v for v in (value, original)
                                                            if v is not None and classify(v) == -1))))
            self.enabled = enabled
            self.kind.clear()
            self.kind.addItems(self.KINDS if self.allowed else (self.KINDS[0], self.KINDS[2]))
            self.kind.setCurrentText(self._kind_of(value))
            self.kind.setEnabled(enabled)
            self._fill_codes(value)
        finally:
            self._quiet = False

    def _kind_of(self, value):
        return {1: self.KINDS[0], -1: self.KINDS[1], 0: self.KINDS[2]}[self.classify(value)]

    def _codes(self, kind):
        """The values ``kind`` can store: the current and original values of that kind first."""
        if kind == self.KINDS[1]:
            return list(self.allowed)
        own = [v for v in (self.initial, self.original) if v is not None and self._kind_of(v) == kind]
        return list(dict.fromkeys((*own, self.hidden if kind == self.KINDS[2] else 0)))

    def _fill_codes(self, value):
        codes = self._codes(self.kind.currentText())
        self.unlock.clear()
        for code in codes:
            self.unlock.addItem(f'{code:04X}', code)
        self.unlock.setCurrentIndex(max(0, self.unlock.findData(value)))
        self.unlock.setEnabled(self.enabled and len(codes) > 1)

    def _kind_changed(self):
        if self._quiet:
            return
        kind = self.kind.currentText()
        preferred = next((v for v in (self.value, self.initial, self.original)
                          if v is not None and self._kind_of(v) == kind), None)
        self._quiet = True
        try:
            self._fill_codes(preferred)
        finally:
            self._quiet = False
        self._changed()

    def chosen(self):
        value = self.unlock.currentData()
        if value is None:
            raise ValueError('Choose a value for this availability.')
        if self.kind.currentText() == self.KINDS[1] and value not in self.allowed:
            raise ValueError('Choose an unlock value supported by this field.')
        return int(value)

    def _changed(self):
        if self._quiet:
            return
        try:
            value = self.chosen()
        except ValueError as exc:
            self.invalid.emit(str(exc))
            return
        self.invalid.emit('')
        if value != self.value:
            self.value = value
            self.edited.emit(value)


# ------------------------------------------------------------------ tile grids
class TileGrid(QWidget):
    """Tiles flowed into as many columns as fit, each at least ``minimum`` wide. The tiles widen so the columns
    fill the row exactly, FRAME_GAP apart (no ragged space on the right). Tiles implement ``set_width(width)``
    and carry ``matches`` (the filter)."""

    def __init__(self, minimum, parent=None):
        super().__init__(parent)
        self.minimum = minimum
        self.grid = QGridLayout(self)
        # Right: the frame's padding, where the floating scroll bar sits (TileFrame).
        self.grid.setContentsMargins(0, 0, FRAME_PADDING, 0)
        self.grid.setSpacing(FRAME_GAP)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.cards = []
        self.columns = 0
        self.tile = None

    def minimumSizeHint(self):
        # The tiles re-flow when the grid narrows; a layout minimum (the current row) would hold the width.
        return QSize(self.minimum, super().minimumSizeHint().height())

    def set_cards(self, cards):
        for card in self.cards:
            self.grid.removeWidget(card)
            card.deleteLater()
        self.cards = list(cards)
        for card in self.cards:
            # Parent first: showing a parentless card would open it as its own window for a moment.
            card.setParent(self)
            card.matches = True
        self.columns = 0
        self.relayout(force=True)

    def set_filter(self, predicate):
        for card in self.cards:
            card.matches = predicate(card)
        self.relayout(force=True)

    def visible_cards(self):
        return [card for card in self.cards if card.matches]

    def relayout(self, force=False):
        width = max(1, self.width() - FRAME_PADDING)
        columns = max(1, (width + FRAME_GAP) // (self.minimum + FRAME_GAP))
        # The leftover pixels go one each to the first columns, so the row ends exactly at the padding.
        tile, spare = divmod(max(columns, width - FRAME_GAP * (columns - 1)), columns)
        if (tile, spare) != self.tile or columns != self.columns or force:
            self.tile = (tile, spare)
            for index, card in enumerate(self.visible_cards()):
                card.set_width(tile + (1 if index % columns < spare else 0))
        if columns == self.columns and not force:
            return
        self.columns = columns
        for card in self.cards:
            self.grid.removeWidget(card)
            card.setVisible(card.matches)
        for index, card in enumerate(self.visible_cards()):
            self.grid.addWidget(card, index // columns, index % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout()


class TileFrame(Card):
    """A frame of tiles under optional header rows, with the same padding on all four sides: the grid's scroll
    bar floats in the right padding, so the tiles never move whether or not the grid scrolls."""

    def __init__(self, minimum, spacing=8):
        super().__init__(padding=FRAME_PADDING, spacing=spacing)
        self.body.setContentsMargins(FRAME_PADDING, FRAME_PADDING, 0, FRAME_PADDING)
        self.grid = TileGrid(minimum)
        self.scroll = OverlayScrollArea()
        self.scroll.setWidget(self.grid)
        self.body.addWidget(self.scroll, 1)
        self._rows = 0

    def add_row(self, item):
        """A row above the tiles, inset by the right padding like the tiles."""
        holder = QWidget()
        layout = QVBoxLayout(holder)
        layout.setContentsMargins(0, 0, FRAME_PADDING, 0)
        if isinstance(item, QWidget):
            layout.addWidget(item)
        else:
            layout.addLayout(item)
        self.body.insertWidget(self._rows, holder)
        self._rows += 1
        return item


class LogoTile(Card):
    """One logo of the chooser: its plate and name (the number on hover), and under them its picture's actions —
    Import ▾, Export PNG, and Restore the original picture, or Delete for a logo the
    project added (2026-10-23: Edit Mode's Promotion Logos cards moved here, the user: "Have the option to import and
    add the promotion logos from this window"). A click selects it (blue outline); a double-click uses it. Tinted by
    its state as every edited thing is: yellow edited (a draft), green the project's."""
    RATIO = 0.6          # plate height : width
    activated = pyqtSignal()

    def __init__(self, identity, image, text, *, added=False, actions=None, tip=''):
        from PyQt6.QtWidgets import QMenu
        from koctool.qt.widgets import hide_when_disabled, tool_button
        super().__init__(hover=True, padding=FRAME_PADDING, spacing=6)
        self.identity, self.text, self.added = identity, text, added
        self.matches = True
        self.selected = False
        self.state = ''
        self.plate = LogoPlate(padding=8, radius=8)
        self.plate.set_image(image)
        self.add(self.plate)
        self.title = label(text)
        self.add(self.title)
        self.setToolTip(tip or f'Logo {identity + 1}: {text}')
        self.import_button = self.export_button = self.reset_button = self.delete_button = None
        if actions is not None:
            self.import_button = button('Import', 'upload', tooltip='Replace this picture')
            menu = QMenu(self.import_button)
            menu.addAction('From image file…', lambda: actions.import_file(identity))
            menu.addAction('From another game…', lambda: actions.import_game(identity))
            self.import_button.setMenu(menu)
            self.export_button = tool_button('download', 'Export logo as PNG…', lambda: actions.export_file(self))
            self.export_button.setAccessibleName('Export logo as PNG')
            if added:
                self.delete_button = tool_button('trash', 'Delete this logo (only logos added to this project)',
                                                 lambda: actions.delete(identity))
                self.add(hbox(self.import_button, self.export_button, 'stretch', self.delete_button))
            else:
                self.reset_button = tool_button('undo', 'Restore the original picture', lambda: actions.restore(identity))
                hide_when_disabled(self.reset_button)      # (only while the picture differs from the disc)
                self.add(hbox(self.import_button, self.export_button, 'stretch', self.reset_button))

    def set_width(self, width):
        self.setFixedWidth(width)
        inner = width - 2 * FRAME_PADDING
        self.plate.setFixedHeight(round(inner * self.RATIO))
        self.title.setText(self.title.fontMetrics().elidedText(self.text, Qt.TextElideMode.ElideRight, inner))

    def set_selected(self, on):
        self.selected = on
        self._style()

    def set_state(self, state):
        self.state = state
        self._style()

    def _style(self):
        t = theme.tokens()
        tint = {'changed': (t.warning, t.changed), 'applied': (t.success, t.applied)}.get(self.state)
        border = t.accent if self.selected else tint[0] if tint else None
        back = tint[1] if tint else t.accent_soft if self.selected else None
        self.setStyleSheet(f'QFrame[card] {{ border: 1px solid {border}; background: {back}; }}' if border else '')

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit()
        super().mouseDoubleClickEvent(event)


class AddLogoTile(QPushButton):
    """The tile after the last logo: a box of broken lines with a + (as the app's empty "add" slots), a new logo from
    an image file or another game. Faint where none can be added (the game's most)."""

    def __init__(self, add_file, add_game):
        from PyQt6.QtWidgets import QMenu
        super().__init__()
        self.identity = None
        self.matches = True
        self.reference = None               # (a logo tile: the add tile is its height)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.menu = QMenu(self)
        self.menu.addAction('From image file…', add_file)
        self.menu.addAction('From another game…', add_game)
        self.clicked.connect(lambda _=False: self.menu.exec(self.mapToGlobal(self.rect().center())))

    def set_width(self, width):
        self.setFixedWidth(width)
        if self.reference is not None:
            self.setFixedHeight(self.reference.sizeHint().height())

    def paintEvent(self, event):
        from PyQt6.QtGui import QPen
        t = theme.tokens()
        active = self.isEnabled() and (self.underMouse() or self.hasFocus())
        colour = QColor(t.accent if active else t.text_muted if self.isEnabled() else t.border_strong)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.isEnabled() and (self.underMouse() or self.isDown()):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.border if self.isDown() else t.hover))
            painter.drawRoundedRect(box, 10, 10)
        pen = QPen(colour, 1.0)
        pen.setDashPattern([3.0, 3.0])
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(box, 10, 10)
        painter.setPen(QPen(colour, 1.4))
        centre, arm = QPointF(box.center().x(), box.center().y() - 10), 9.0
        painter.drawLine(QPointF(centre.x() - arm, centre.y()), QPointF(centre.x() + arm, centre.y()))
        painter.drawLine(QPointF(centre.x(), centre.y() - arm), QPointF(centre.x(), centre.y() + arm))
        painter.setPen(colour)
        painter.drawText(QRectF(box.left(), centre.y() + 16, box.width(), 22), Qt.AlignmentFlag.AlignCenter, 'New Logo')
        painter.end()


# --------------------------------------------------------------- logo dialogs
class LogoChooserDialog(QDialog):
    """Pick a promotion logo — and edit the logos themselves, here since 2026-10-23 (Edit Mode's Promotion Logos moved
    in; the user: "Have the option to import and add the promotion logos from this window. Just like how it is on the
    Edit Mode Parts"): Import a picture from an image file or another game's disc, Restore the disc's, a New logo after
    the last (up to the most the game holds), Delete one the project added (no promotion's), Restore all logos.
    ``host``: the Promotions page — each change one of its drafts (one Undo each, applied by Apply changes with its
    other edits), shown in the tiles at once; a new logo can be chosen at once. The Retired marker's tile is last
    (its picture can be replaced; no promotion chooses it)."""
    TILE = 196           # the narrowest tile: four columns at the dialog's size
    logo_import_note = 'Logo imported. Apply changes to keep it in the project.'
    PICTURES = ('Images and textures (*.png *.tm2 *.piw *.bmp *.tga *.tif *.tiff *.webp *.jpg *.jpeg *.gif);;'
                'All files (*.*)')

    def __init__(self, parent, host, selected):
        from koctool.qt.widgets import hide_when_disabled
        super().__init__(parent)
        self.host = host
        self.setWindowTitle('Choose Promotion Logo')
        self.setModal(True)
        self.resize(980, 720)
        self.choice = None
        self.current = None
        self.busy = False
        self.tiles = []
        self.add_tile = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(FRAME_GAP)
        layout.addWidget(label('Choose Promotion Logo', 'h2'))
        self.frame = TileFrame(self.TILE)
        self.search = SearchField('Filter logos')
        self.search.setMaximumWidth(300)
        self.search.textChanged.connect(self._filter)
        self.restore_all = button('Restore all logos', 'undo', variant='ghost', clicked=self.restore_logos,
                                  tooltip='Return every picture of the game\'s own logos to the original disc (the '
                                          'logos added to the project stay)')
        hide_when_disabled(self.restore_all)
        self.frame.add_row(hbox(self.search, 'stretch', self.restore_all))
        # (what the line over the tiles said, on their hover: no helper paragraph over a list)
        self.frame.grid.setToolTip(
            'The logo pictures are shared by every roster of the game; a promotion chooses one. Import replaces a '
            'picture in place (fitted to its canvas: never cropped, never enlarged); New logo adds one after the last. '
            'These are the Promotions page\'s edits: Apply changes keeps them.')
        layout.addWidget(self.frame, 1)
        self.ok = button('Use logo', 'check', variant='primary', clicked=self.accept_choice)
        self.ok.setDefault(True)
        layout.addLayout(hbox('stretch', self.ok, button('Cancel', clicked=self.reject)))
        self.reload(selected)

    # LogoImportDialog's host (the page it imports for: the window, the working promotion data, busy)
    @property
    def window(self):
        return self.host.window

    @property
    def session(self):
        return self.host.session

    @property
    def model(self):
        return self.host.model

    def reload(self, selected=None):
        """The tiles from the page's working state (its logos and drafts); ``selected`` (a logo) chosen, else the one
        chosen before (where it still is)."""
        m = self.model
        if m is None:
            return
        keep = selected if selected is not None else self.current.identity if self.current is not None else None
        bank, drafts = m.logos, self.host.drafts
        labels = m.logo_labels()
        own = bank.retired + 1
        tiles = []
        for index in (*bank.choices(), bank.retired):
            text = labels[index] if index < len(labels) else f'Logo {index + 1}'
            kind = ('the Retired marker: retired wrestlers\' records show it, no promotion chooses it'
                    if index == bank.retired else 'added to this project' if index >= own else 'the game\'s')
            tile = LogoTile(index, m.logo_image(index), text, added=index >= own, actions=self,
                            tip=f'Logo {index + 1}: {text}\n{kind} · file{m.logo_number(index)}')
            tile.set_state(m.logo_state(drafts, index))
            disc = m.disc_picture(drafts, index)
            tile.differs = disc is not None and m.records.read(m.logo_number(index)) != disc
            tile.clicked.connect(lambda t=tile: self._select(t))
            tile.activated.connect(lambda t=tile: self._use(t))
            tiles.append(tile)
        self.add_tile = AddLogoTile(self.add_file, self.add_game)
        self.add_tile.reference = tiles[-1]
        self.tiles = tiles
        self.current = None
        # (the picker's order, as Edit Mode's cards had it: the logos, New logo, the Retired marker)
        self.frame.grid.set_cards([*tiles[:-1], self.add_tile, tiles[-1]])
        self._filter(self.search.text())
        chosen = next((tile for tile in tiles if tile.identity == keep), None)
        if chosen is not None:
            self._select(chosen)
        self._buttons()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._reveal)

    def _reveal(self):
        if self.current is not None and self.current.matches:
            self.frame.scroll.ensureWidgetVisible(self.current, 0, FRAME_PADDING)

    def _select(self, tile):
        if self.current is not None and self.current is not tile:
            self.current.set_selected(False)
        self.current = tile
        tile.set_selected(True)
        self._buttons()

    def _use(self, tile):
        self._select(tile)
        self.accept_choice()

    def _buttons(self):
        m = self.model
        ready = m is not None and not self.busy and not getattr(self.host, 'busy', False)
        retired = m.logos.retired if m is not None else None
        self.ok.setEnabled(self.current is not None and self.current.matches and self.current.identity != retired
                           and not self.busy)
        for tile in self.tiles:
            tile.import_button.setEnabled(ready)
            tile.export_button.setEnabled(ready and tile.plate.image is not None)
            if tile.reset_button is not None:
                tile.reset_button.setEnabled(ready and tile.differs)
            if tile.delete_button is not None:
                tile.delete_button.setEnabled(ready)
        if self.add_tile is not None and m is not None:
            from koctool.model.promotion_logos import KOC2, most_logos
            most = most_logos(m.profile)
            full = m.logos.count >= most
            self.add_tile.setEnabled(ready and not full)
            self.add_tile.setToolTip(
                f'This game holds {most - 1} logos to choose: this project has them all.' if full else
                'Add a logo: from an image file or from another game. ' +
                ('It comes after the last logo in the game\'s logo picker, and every promotion can choose it.'
                 if m.profile == KOC2 else 'Promotions take it here (the game has no logo picker of its own); the '
                                            'select screens show it.'))
        self.restore_all.setEnabled(ready and any(tile.differs for tile in self.tiles if not tile.added))

    def _filter(self, text):
        needle = normalized(text)
        self.frame.grid.set_filter(
            lambda tile: not needle if isinstance(tile, AddLogoTile) else
            not needle or needle in normalized(f'{tile.identity + 1} {tile.text}'))
        self._buttons()

    # ------------------------------------------------------------- the logos themselves
    def _picture_file(self, title):
        from PyQt6.QtWidgets import QFileDialog
        path, _ = QFileDialog.getOpenFileName(self, title, '', self.PICTURES)
        return path

    def export_file(self, tile):
        import re
        from pathlib import Path
        from PyQt6.QtCore import QIODevice, QSaveFile
        from PyQt6.QtWidgets import QFileDialog
        from koctool.model.promotion_logos import decode_logo

        model = self.model
        if model is None or self.busy or getattr(self.host, 'busy', False) or tile.plate.image is None:
            return
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', tile.text)[:100].strip(' .')
        filename = f'Logo {tile.identity + 1}' + (f' - {name}' if name else '')
        folder = Path(self.session.current_iso_path).parent if self.session.current_iso_path else ''
        dialog = QFileDialog(self, 'Export Promotion Logo', str(folder), 'PNG image (*.png)')
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setDefaultSuffix('png')
        dialog.selectFile(filename + '.png')
        if not dialog.exec():
            return
        path = dialog.selectedFiles()[0]
        if Path(path).suffix.lower() != '.png':
            self.window.error('Export Promotion Logo', 'Choose a filename ending in .png.')
            return
        try:
            image = decode_logo(model.records.read(model.logo_number(tile.identity)), crop=False)
            output = QSaveFile(path)
            if not output.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(output.errorString())
            if not pil_to_qimage(image).save(output, 'PNG'):
                output.cancelWriting()
                raise OSError('Could not write the PNG image.')
            if not output.commit():
                raise OSError(output.errorString())
        except (OSError, ValueError) as exc:
            self.window.error('Export Promotion Logo', str(exc))
            return
        self.window.toast(f'Exported {Path(path).name}.', 'success')

    def import_file(self, identity):
        """Import › From image file… (a logo's; the project's count: New logo)."""
        m = self.model
        if m is None or self.busy:
            return
        from pathlib import Path
        from koctool.model.promotion_logos import SPECS, import_logo, logo_template
        path = self._picture_file('Import Promotion Logo')
        if not path:
            return
        # (an added or a new logo: the canvas of the game's first, as logo_template gives it)
        template = logo_template(m.source, min(identity, SPECS[m.profile].count + 1))
        self.busy = True
        self._buttons()
        self.window.show_task('Importing promotion logo…')

        def finished():
            self.busy = False
            self.window.show_task(None)
            self._buttons()
        run_task(lambda context: import_logo(Path(path).read_bytes(), template),
                 done=lambda data: self.import_logo_data(identity, data),
                 failed=lambda exc: self.window.error('Import Promotion Logo', str(exc)), finished=finished)

    def import_game(self, identity):
        """Import › From another game… (a logo's; the project's count: New logo)."""
        if self.model is not None and not self.busy:
            LogoImportDialog(self, identity).exec()

    def add_file(self):
        """New logo › From image file…"""
        if self.model is not None:
            self.import_file(self.model.logos.count)

    def add_game(self):
        """New logo › From another game…"""
        if self.model is not None:
            self.import_game(self.model.logos.count)

    def import_logo_data(self, identity, data):
        """Imported texture bytes into logo ``identity`` (also LogoImportDialog's call); the project's count adds
        a logo (chosen in the tiles). True when the page took it."""
        m = self.model
        if m is None:
            return False
        try:
            if identity >= m.logos.count:
                drafts, identity = m.with_logo_added(self.host.drafts, data)
                message = f'Logo {identity + 1} added after the last. Apply changes to keep it.'
            else:
                drafts = m.with_logo_picture(self.host.drafts, identity, data)
                message = 'Logo picture imported. Apply changes to keep it.'
        except ValueError as exc:
            self.window.error('Promotion Logos', str(exc))
            return False
        if not self.host.logo_edit(drafts, message):
            return False
        self.reload(identity)
        return True

    def restore(self, identity):
        """A logo's picture the disc's again."""
        self._change(lambda m, drafts: m.with_logo_restored(drafts, identity),
                     'Logo picture restored to the original disc. Apply changes to keep it.', identity)

    def restore_logos(self):
        """Restore all logos: every picture of the game's own logos the disc's again (the added ones stay)."""
        def change(m, drafts):
            for tile in self.tiles:
                if tile.differs and not tile.added:
                    drafts = m.with_logo_restored(drafts, tile.identity)
            return drafts
        self._change(change, 'Every picture of the game\'s own logos was restored to the original disc. Apply changes '
                             'to keep it.')

    def delete(self, identity):
        """Take a logo the project added out (the ones after it move up one: their promotions with them)."""
        m = self.model
        if m is None or self.busy:
            return
        tile = next((t for t in self.tiles if t.identity == identity), None)
        name = tile.text if tile is not None else f'Logo {identity + 1}'
        if self.window.ask('Delete Logo', f'Delete logo {identity + 1} ({name}) from the project? The logos after it '
                                          'move up one place; promotions that have them follow.',
                           ('Delete', 'Cancel')) != 0:
            return
        keep = self.current.identity if self.current is not None and self.current.identity != identity else None
        self._change(lambda m, drafts: m.with_logo_deleted(drafts, identity),
                     f'Logo {identity + 1} deleted. Apply changes to keep it.',
                     keep - (keep > identity) if keep is not None else None)

    def _change(self, change, message, selected=None):
        m = self.model
        if m is None or self.busy:
            return False
        try:
            drafts = change(m, dict(self.host.drafts))
        except ValueError as exc:
            self.window.error('Promotion Logos', str(exc))
            return False
        if drafts == self.host.drafts:
            return False
        if not self.host.logo_edit(drafts, message):
            return False
        self.reload(selected)
        return True

    def keyPressEvent(self, event):
        """Arrow keys move through the shown logos (Up / Down by a row); Enter uses the selected one."""
        shown = self.frame.grid.visible_cards()
        columns = max(1, self.frame.grid.columns)
        steps = {Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -columns, Qt.Key.Key_Down: columns}
        step = steps.get(event.key())
        if step is not None and shown and not (self.search.hasFocus() and abs(step) == 1):
            index = shown.index(self.current) if self.current in shown else -step if step > 0 else len(shown)
            self._select(shown[max(0, min(len(shown) - 1, index + step))])
            self._reveal()
            return
        super().keyPressEvent(event)

    def accept_choice(self):
        if self.current is None or not self.current.matches or self.busy:
            return
        if self.model is not None and self.current.identity == self.model.logos.retired:
            return                                  # (the Retired marker: no promotion's choice)
        self.choice = self.current.identity
        self.accept()


class LogoImportDialog(QDialog):
    """Import a logo from another (or the same) game's original disc into one logo slot."""

    def __init__(self, page, identity):
        from koctool.iso.inventory_reader import GAMES
        from koctool.model.promotion_logos import decode_logo, logo_template
        from koctool.projects import app_settings
        super().__init__(page.window)
        self.page, self.identity = page, identity
        self.setWindowTitle('Import Logo from Another Game')
        self.setModal(True)
        self.resize(1060, 600)
        self.rows = []
        self.busy = False
        self.task = None
        data = page.model
        from koctool.model.promotion_logos import SPECS
        # (an added or a new logo: the canvas of the game's first, as logo_template gives it for one past the game's)
        self.template = logo_template(data.source, min(identity, SPECS[data.profile].count + 1))
        self.canvas = decode_logo(self.template, crop=False).size
        profile = data.profile
        self.paths = app_settings.load_default_isos()
        self.paths[profile] = self.paths.get(profile) or page.session.current_iso_path
        self.serials = app_settings.import_sources(profile)
        self.games = GAMES
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(label('Import Logo from Another Game', 'h2'))
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(label('Source game', 'muted'))
        self.game = QComboBox()
        for serial in self.serials:
            self.game.addItem(GAMES[serial][1], serial)
        self.game.setCurrentIndex(self.serials.index(app_settings.initial_import_source(profile, self.paths)))
        self.game.activated.connect(lambda *_: self.load())
        top.addWidget(self.game)
        self.browse = button('Browse ISO…', 'folder-open', clicked=lambda: self.load(browse=True))
        top.addWidget(self.browse)
        self.view_button = button('View Texture', 'image', clicked=self.view_texture,
                                  tooltip='The selected logo\'s texture as the game shown holds it (KOC II: and the '
                                          'logo picker\'s collage of small logos, its cells outlined)')
        top.addWidget(self.view_button)
        self.collages = {}                      # serial -> the disc's collage of small logos (KOC II)
        top.addStretch(1)
        self.progress = QProgressBar()
        self.progress.setFixedWidth(160)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        top.addWidget(self.progress)
        layout.addLayout(top)

        body = QSplitter(Qt.Orientation.Horizontal)
        rail = QWidget()
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 0, 0, 0)
        rail_layout.setSpacing(6)
        rail_layout.addWidget(label('AVAILABLE LOGOS', 'section'))
        self.search = SearchField('Filter logos')
        self.search.textChanged.connect(self.populate)
        rail_layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setIconSize(QSize(48, 34))
        self.list.currentItemChanged.connect(lambda *_: self.selected())
        self.list.itemDoubleClicked.connect(lambda *_: self.copy())
        rail_layout.addWidget(self.list, 1)
        rail.setMinimumWidth(240)
        body.addWidget(rail)
        source = QWidget()
        source_layout = QVBoxLayout(source)
        source_layout.setContentsMargins(8, 0, 0, 0)
        source_layout.addWidget(label('SOURCE LOGO · 100%', 'section'))
        self.source_view = LogoCanvas()
        source_layout.addWidget(self.source_view, 1)
        self.source_caption = label('', 'muted', wrap=True)
        source_layout.addWidget(self.source_caption)
        body.addWidget(source)
        middle = QWidget()
        middle_layout = QVBoxLayout(middle)
        middle_layout.addStretch(1)
        self.import_button = button('Import logo', 'arrow-right', variant='primary', clicked=self.copy,
                                    tooltip='Fit the selected logo into this slot (no artwork is cropped)')
        middle_layout.addWidget(self.import_button)
        middle_layout.addStretch(1)
        body.addWidget(middle)
        current = QWidget()
        current_layout = QVBoxLayout(current)
        current_layout.setContentsMargins(0, 0, 0, 0)
        current_layout.addWidget(label('CURRENT LOGO · 100%', 'section'))
        self.current_view = LogoCanvas()
        current_layout.addWidget(self.current_view, 1)
        self.current_caption = label('', 'muted', wrap=True)
        current_layout.addWidget(self.current_caption)
        body.addWidget(current)
        body.setStretchFactor(1, 1)
        body.setStretchFactor(3, 1)
        layout.addWidget(body, 1)
        width, height = self.canvas
        self.status = label('', 'faint', wrap=True)
        layout.addWidget(self.status)
        note = label(f'Imports fit the visible logo into a {width} × {height} canvas. Large logos shrink '
                     'proportionally; smaller logos stay at 100%. No artwork is cropped.', 'muted', wrap=True)
        self.close_button = button('Close', clicked=self.reject)
        row = QHBoxLayout()
        row.addWidget(note, 1)
        row.addWidget(self.close_button)
        layout.addLayout(row)
        self.show_current()
        # After an import the page takes the logo into the project in the background: Import logo waits for it.
        self.watch = QTimer(self)
        self.watch.setInterval(150)
        self.watch.timeout.connect(self._watch)
        self._buttons()
        QTimer.singleShot(0, self.load)

    def _watch(self):
        if not getattr(self.page, 'busy', False):
            self.watch.stop()
        self._buttons()

    def show_current(self):
        from koctool.model.promotion_logos import decode_logo, logo_labels
        data = self.page.model
        if data is None:
            return
        if self.identity >= data.logos.count:           # (a new logo: nothing there yet)
            self.current_view.set_image(None)
            self.current_caption.setText(f'{self.games[data.profile][1]} · logo {self.identity + 1}\nA new logo')
            return
        payload = data.records.read(data.logo_number(self.identity))
        self.current_view.set_image(decode_logo(payload, crop=False))
        name = logo_labels(data.records)[self.identity]
        self.current_caption.setText(f'{self.games[data.profile][1]} · logo {self.identity + 1}\n{name}')

    def _buttons(self):
        self.game.setEnabled(not self.busy)
        self.browse.setEnabled(not self.busy)
        self.view_button.setEnabled(not self.busy and self.list.currentItem() is not None)
        self.close_button.setEnabled(not self.busy)
        item = self.list.currentItem()
        self.import_button.setEnabled(not self.busy and item is not None and not item.isHidden()
                                      and self.page.model is not None and not getattr(self.page, 'busy', False))

    def load(self, browse=False):
        from PyQt6.QtWidgets import QFileDialog
        if self.busy:
            return
        serial = self.game.currentData()
        path = self.paths.get(serial)
        if browse or not path:
            path, _ = QFileDialog.getOpenFileName(self, self.games[serial][1], '', 'ISO images (*.iso);;All files (*.*)')
        if not path:
            self.status.setText('Choose the source disc to list its logos.')
            return
        self.busy = True
        self.rows = []
        self.populate()
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText(f'Loading logos from {self.games[serial][1]}…')
        self._buttons()

        def work(context):
            from koctool.iso.inventory_reader import IsoImage
            from koctool.model.edit_text import EditText
            from koctool.model.promotion_logos import SPECS, decode_logo, logo_labels
            from koctool.model.stable_records import StableRecords
            from koctool.projects.app_settings import validate_iso
            resolved = validate_iso(path, serial)
            with IsoImage(resolved) as iso:
                source = EditText.open(iso, {}, {})
            labels = logo_labels(StableRecords(source))
            spec = SPECS[source.profile]
            rows = []
            for index, text in enumerate(labels):
                context.check()
                payload = source.read(spec.first_file + index)
                rows.append((text, payload, decode_logo(payload, crop=False)))
                context.progress(f'Loading logos {index + 1} / {len(labels)}', 10 + 85 * (index + 1) / len(labels))
            from koctool.model.promotion_logos import COLLAGE
            collage = None
            if source.profile in COLLAGE:
                from koctool.model.referee_art import sheet_image
                try:
                    collage = sheet_image(bytes(source.read(COLLAGE[source.profile] + 1)))
                except Exception:               # (its logos still show; the viewer has the logo's own texture)
                    collage = None
            return resolved, rows, collage

        def done(result):
            self.paths[serial], self.rows, self.collages[serial] = result
            self.status.setText('Select a source logo, then Import logo.')
            self.populate()

        def failed(exc):
            if not isinstance(exc, CancelledError):
                self.status.setText(str(exc))
                set_role(self.status, 'error')

        def finished():
            self.busy = False
            self.progress.hide()
            self._buttons()

        def progress(message, percent):
            if percent >= 0:
                self.progress.setRange(0, 100)
                self.progress.setValue(int(percent))
        set_role(self.status, 'faint')
        self.task = run_task(work, done=done, failed=failed, finished=finished, progress=progress)

    def populate(self, *_):
        from PyQt6.QtGui import QIcon
        old = self.list.currentItem()
        old = old.data(ID_ROLE) if old is not None else None
        self.list.clear()
        needle = normalized(self.search.text())
        chosen = None
        for index, (text, _, image) in enumerate(self.rows):
            if needle and needle not in normalized(text):
                continue
            item = QListWidgetItem(QIcon(logo_pixmap(image, 48, 34, padding=3, radius=5)), text)
            item.setData(ID_ROLE, index)
            self.list.addItem(item)
            if chosen is None or index == old:
                chosen = item
        if chosen is not None:
            self.list.setCurrentItem(chosen)
        self.selected()

    def selected(self):
        item = self.list.currentItem()
        if item is None:
            self.source_view.set_image(None)
            self.source_caption.setText('')
        else:
            text, _, image = self.rows[int(item.data(ID_ROLE))]
            self.source_view.set_image(image)
            self.source_caption.setText(f'{text}\n{image.width} × {image.height} pixels')
        self._buttons()

    def view_texture(self):
        """The selected logo's texture (its whole canvas, as the game holds it), and for KOC II the logo picker's
        collage of small logos with the selected one's cells outlined."""
        from koctool.model.promotion_logos import COLLAGE, COLLAGE_CELLS, SPECS, collage_box
        from koctool.qt.pages.referee_widgets import TextureSheetDialog
        item = self.list.currentItem()
        serial = self.game.currentData()
        if item is None or not self.rows:
            return
        index = int(item.data(ID_ROLE))
        text, _, image = self.rows[index]
        spec = SPECS[serial]
        sheets = [(f'file{spec.first_file + index - 1:04X} · {text}', image, [], [])]
        collage = self.collages.get(serial)
        if collage is not None:
            boxes = [collage_box(cell) for cell in COLLAGE_CELLS]
            mine = [collage_box(cell) for cell, logo in COLLAGE_CELLS.items() if logo == index]
            sheets.append((f'file{COLLAGE[serial]:04X} · the logo picker\'s collage', collage, boxes, mine))
        TextureSheetDialog(self.page, 'View Texture', sheets,
                           f'{self.games[serial][1]}: the logo\'s texture as the game holds it.').exec()

    def copy(self):
        from koctool.model.promotion_logos import import_logo
        item = self.list.currentItem()
        if self.busy or item is None or self.page.model is None:
            return
        _, payload, _ = self.rows[int(item.data(ID_ROLE))]
        template = self.template
        self.busy = True
        self.progress.setRange(0, 0)
        self.progress.show()
        self.status.setText('Fitting the full logo to the canvas without cutting it off…')
        self._buttons()

        def done(result):
            from koctool.model.promotion_logos import decode_logo
            if self.page.import_logo_data(self.identity, result):
                # The page puts the logo into the project in the background and reads the project again after
                # that: the slot is shown as it will be, from the picture just made, not from the page's
                # data (still the old logo at this moment: it took a second press to show the new one).
                self.current_view.set_image(decode_logo(result, crop=False))
                self.status.setText(getattr(self.page, 'logo_import_note', 'Logo imported.'))
                self.watch.start()
            else:
                self.status.setText('The project is still taking the last change. Press Import logo again in a moment.')

        def failed(exc):
            self.status.setText(str(exc))
            set_role(self.status, 'error')

        def finished():
            self.busy = False
            self.progress.hide()
            self._buttons()
        set_role(self.status, 'faint')
        self.task = run_task(lambda context: import_logo(payload, template), done=done, failed=failed,
                             finished=finished)

    def reject(self):
        if self.busy:
            if self.task is not None:
                self.task.cancel()
            return
        super().reject()


# ------------------------------------------------------------ wrestler preview
class WrestlerPreview(QWidget):
    """3D preview of the selected member in their default attire with their native stance playing (as the
    Wrestlers page shows them), loaded in the background (legacy PromotionWrestlerPreview)."""

    def __init__(self, page, parent=None, head=True):
        super().__init__(parent)
        self.page = page
        self.view = None
        self.context = None        # (token, assets, records, rows)
        self.key = None
        self.serial = 0
        self.task = None
        self.stance = None         # (pose, last frame) while the stance plays
        self.started = 0.0
        self._stance_cache = {}
        from koctool.qt.modelview import PoseCache
        self.poses = PoseCache()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)                # (the Wrestlers preview's: view and its row of controls 8 apart)
        # The wrestler's name; with head=False the page lays it out itself.
        self.caption = label('', 'h3')
        if head:
            layout.addWidget(self.caption)
        self.stack = QStackedWidget()
        self.empty = EmptyState('user', 'No Preview', 'Select a wrestler to preview their default attire.')
        self.stack.addWidget(self.empty)
        layout.addWidget(self.stack, 1)
        self.setMinimumWidth(240)

    def _ensure_view(self):
        """The 3D view, the 3D views' one row of controls under it (it stays while the next wrestler loads, as on
        the Wrestlers page) and the open-in-the-Model-viewer icon in its corner (the user, 2026-10-20: "Promotions
        preview buttons to match the other viewers too")."""
        if self.view is None:
            from koctool.qt.modelview import ModelPanel, ModelView
            from koctool.qt.parts_overlay import models_button
            self.view = ModelView()
            self.view.set_option('horizontal', True)       # level and facing the camera, like Wrestlers
            self.stack.addWidget(self.view)
            self.layout().addWidget(ModelPanel.toolbar(self.view))
            self.model_button = models_button(self.page.window, self.view, self.caption.text)
        return self.view

    # ------------------------------------------------------------ the stance
    def _play(self, pose, last_frame, keep_phase=False):
        import time
        resume = keep_phase and self.stance is not None      # the same wrestler reloaded: the stance carries on
        self.stance = (pose, max(1.0, float(last_frame)))
        self.poses.reset(pose, self.stance[1])
        if not resume:
            self.started = time.perf_counter()
        if self.isVisible():
            self.timer.start()
            if resume:
                self._tick()                 # straight to the current frame, not a flash of the first one

    def _stop(self):
        self.timer.stop()
        self.stance = None
        self.poses.clear()

    def _tick(self):
        import time
        if self.stance is None or self.view is None or not self.isVisible():
            self.timer.stop()
            return
        pose, last = self.stance
        frame = ((time.perf_counter() - self.started) * 60) % last
        self.view.set_frame_geometry(self.poses.at(pose, frame, last))

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        if self.stance is not None:
            self.timer.start()

    def cancel(self):
        self.serial += 1
        if self.task is not None and not self.task.finished:
            self.task.cancel()
            self.key = None          # never loaded: the next request for this wrestler loads again
        self.task = None

    def clear(self, title='No preview', body='Select a wrestler to preview their default attire.'):
        self.cancel()
        self._stop()
        self.key = None
        self.caption.setText('')
        self.empty.set_text(title, body)
        self.stack.setCurrentWidget(self.empty)

    def forget(self):
        """Drop cached assets (project closed or replaced)."""
        self.clear()
        self.context = None

    def request(self, bank, member):
        from koctool.qt.pages.editor_base import project_token
        session = self.page.session
        if member is None or not member.name or not session.is_open:
            self.clear()
            return
        token = project_token(session)
        number = 2019 if bank.scenario is not None else bank.file
        key = (token, number, member.id)
        if key == self.key:
            return
        # The same wrestler after the project changed (an Apply): they stay on screen, the stance playing, and
        # the fresh model replaces them when it is ready (no Loading Preview… blink, the camera kept).
        same = (self.key is not None and self.key[1:] == key[1:] and self.view is not None
                and self.stack.currentWidget() is self.view)
        self.cancel()
        self.key = key
        serial = self.serial
        path, edits, files = session.current_iso_path, dict(session.archive_edits), dict(session.replaced_files)
        cached = self.context if self.context is not None and self.context[0] == token else None
        if not same:
            self.empty.set_text('Loading Preview…', 'Reading models and textures…' if cached is None else member.name)
            self._stop()
            self.stack.setCurrentWidget(self.empty)
        self.caption.setText(member.name)
        identity = member.id
        stances = self._stance_cache

        def work(context):
            from koctool.model.edit_mode_assets import EditModeAssets
            from koctool.model.wrestler_records import WrestlerRecords
            current = cached
            if current is None:
                assets = EditModeAssets.open(path, edits, files, include_presets=False, progress=context.progress)
                records = WrestlerRecords(assets)
                rows = {}
                for row in sorted(records.rows, key=lambda r: r.appearance.costume):
                    rows.setdefault(row.wrestler_key, row)
                current = (token, assets, records, rows)
            context.check()
            _, assets, records, rows = current
            row = rows.get((number, identity))
            if row is None:
                return current, None, None
            state = records.selection(row)
            state.active = 4
            prepared = assets.prepare(state, context.cancelled, complete=True)
            stance = None
            if prepared and prepared.get('scene') and not prepared.get('unavailable'):
                # The wrestler's native stance, as the Wrestlers page plays it.
                from koctool.qt.pages.wrestler_preview import _prepare_stance
                try:
                    stance = _prepare_stance(assets, prepared, state, (path, edits, files), stances, context.cancelled)
                except (ValueError, OSError, IndexError, KeyError):
                    stance = None
            return current, prepared, stance

        def done(result):
            if serial != self.serial:
                return
            self.context, prepared, stance = result
            if prepared is None or prepared.get('unavailable') or not prepared.get('scene'):
                self.empty.set_text('N/A', 'This record has no previewable appearance.')
                self.stack.setCurrentWidget(self.empty)
                return
            from koctool.model import texture_binding
            scene = prepared['scene']
            view = self._ensure_view()
            hidden = texture_binding.default_hidden(scene) if hasattr(texture_binding, 'default_hidden') else ()
            if stance is not None:
                motion, pose, first = stance
                scene = dict(scene, geometry_cache=first)
            view.set_scene(scene, texture_binding.bind_automatic(scene, scene.get('automatic_result')), hidden=hidden,
                           keep_camera=same)
            self.stack.setCurrentWidget(view)
            if stance is not None:
                self._play(pose, motion.last_frame, keep_phase=same)
            else:
                self._stop()

        def failed(exc):
            if serial != self.serial or isinstance(exc, CancelledError):
                return
            self.key = None
            self.empty.set_text('Preview Unavailable', str(exc))
            self.stack.setCurrentWidget(self.empty)

        def progress(message, percent):
            if serial == self.serial:
                self.empty.set_text('Loading Preview…', message)
        self.task = run_task(work, done=done, failed=failed, progress=progress)

    def shutdown(self):
        self.cancel()
        if self.view is not None:
            self.view.dispose()


class CallEditor(QWidget):
    """A promotion's call (コール, model.promotion_calls): the ring announcer (the game's four, joined), his call as a
    waveform to play (a click on it plays from there), whose call it is (another promotion's can be chosen) and
    Import… for a recording of one's own. One size whatever the promotion; with no call, all of it disabled."""
    announcer_chosen = pyqtSignal(int)
    call_chosen = pyqtSignal(int)          # the KC2FIRE.AFS entry of the recording to use
    import_requested = pyqtSignal()
    play_requested = pyqtSignal()

    WAVE_HEIGHT = 34

    def __init__(self, parent=None):
        from koctool.model import promotion_calls
        from koctool.model.caption_english import describe
        from koctool.qt.audio import Waveform
        from koctool.qt.widgets import Segmented, tool_button
        super().__init__(parent)
        self.player = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.announcers = Segmented([(str(n), name, describe(name) or name)
                                     for n, name in enumerate(promotion_calls.ANNOUNCERS)])
        self.announcers.setToolTip('The ring announcer (the rules\' リングアナ): each has his own call')
        self.announcers.changed.connect(lambda key: self.announcer_chosen.emit(int(key)))
        layout.addWidget(self.announcers, 0, Qt.AlignmentFlag.AlignLeft)
        line = QHBoxLayout()
        line.setSpacing(8)
        self.play_button = tool_button('play', 'Play the call (Space)', lambda *_: self.play_requested.emit())
        line.addWidget(self.play_button)
        self.wave = Waveform()
        self.wave.setMinimumHeight(self.WAVE_HEIGHT)
        self.wave.setFixedHeight(self.WAVE_HEIGHT)
        self.wave.seek_requested.connect(self._seek)
        line.addWidget(self.wave, 1)
        self.time = label('0:00.00', 'mono')
        self.time.ensurePolished()              # (measured in its own font: the style sheet's mono face)
        self.time.setFixedWidth(self.time.fontMetrics().horizontalAdvance('0:00.00') + 8)
        line.addWidget(self.time)
        layout.addLayout(line)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.choice = QComboBox()
        self.choice.setToolTip('Whose call the announcer gives: this promotion\'s own, or another\'s')
        self.choice.activated.connect(lambda index: self.call_chosen.emit(self.choice.itemData(index)))
        actions.addWidget(self.choice, 1)
        self.import_button = button('Import…', 'upload', clicked=lambda *_: self.import_requested.emit(),
                                    tooltip='A recording of your own for this announcer\'s call (converted as the game '
                                            'streams it)')
        actions.addWidget(self.import_button)
        layout.addLayout(actions)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)

    def announcer(self):
        return int(self.announcers.value())

    def set_announcer(self, index):
        self.announcers.blockSignals(True)
        self.announcers.set_value(str(index))
        self.announcers.blockSignals(False)

    def set_enabled(self, enabled):
        for widget in (self.announcers, self.play_button, self.wave, self.choice, self.import_button):
            widget.setEnabled(enabled)

    def set_choices(self, choices, current):
        """``choices``: [(KC2FIRE.AFS entry, text, hover, state)], None for a line between groups (state: '',
        'changed' or 'applied': an imported recording, tinted); ``current``: the entry chosen (None: none)."""
        self.choice.blockSignals(True)
        self.choice.clear()
        for choice in choices:
            if choice is None:
                self.choice.insertSeparator(self.choice.count())
                continue
            entry, text, tip, state = choice
            self.choice.addItem(text, entry)
            self.choice.setItemData(self.choice.count() - 1, tip, Qt.ItemDataRole.ToolTipRole)
            if state:
                self.choice.setItemData(self.choice.count() - 1, state_brush(state), Qt.ItemDataRole.BackgroundRole)
        index = self.choice.findData(current)
        self.choice.setCurrentIndex(index)
        self.choice.blockSignals(False)
        self.choice.setToolTip('\n'.join(bit for bit in (
            self.choice.itemData(index, Qt.ItemDataRole.ToolTipRole),
            'Choosing a name gives it to all four announcers (each in his own recording)') if bit))

    def load(self, pcm, rate):
        from koctool.qt.audio import PCMPlayer, waveform_peaks
        self.unload()
        self.player = PCMPlayer(pcm, rate)
        self.wave.set_peaks(waveform_peaks(pcm))
        self.wave.set_position(0)
        self._tick()

    def unload(self):
        import numpy as np
        if self.player is not None:
            self.player.stop()
        self.player = None
        self.timer.stop()
        self.wave.set_peaks(np.zeros(1))
        self.wave.set_position(0)
        self.time.setText('0:00.00')
        self._icon('play')

    def loaded(self):
        return self.player is not None

    def toggle(self):
        if self.player is None:
            return
        if self.player.playing:
            self.player.pause()
        else:
            try:
                self.player.play()
            except Exception as exc:
                self.time.setToolTip(f'Audio device error: {exc}')
                return
            self.timer.start()
        self._tick()

    def stop(self):
        if self.player is not None:
            self.player.stop()
        self._tick()

    def _seek(self, fraction):
        if self.player is None:
            return
        self.player.seek(fraction * self.player.duration)
        if not self.player.playing:
            self.toggle()
        self._tick()

    def _icon(self, name):
        if getattr(self, '_shown_icon', None) == name:
            return
        self._shown_icon = name
        from koctool.qt.widgets import set_icon
        set_icon(self.play_button, name)

    def _tick(self):
        from koctool.qt.audio import _clock
        player = self.player
        if player is None:
            return
        self.wave.set_position(player.position / player.duration if player.duration else 0)
        self.time.setText(_clock(player.position if player.playing or player.position else player.duration))
        self._icon('pause' if player.playing else 'play')
        if not player.playing:
            self.timer.stop()

    def hideEvent(self, event):
        if self.player is not None and self.player.playing:
            self.player.pause()
            self._tick()
        super().hideEvent(event)
