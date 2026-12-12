"""Zoomable picture view with scroll bars, a checkerboard or a chosen colour behind transparency, and pixel
readout."""
import math

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QAbstractScrollArea, QFrame, QMenu, QToolButton

from koctool.qt import theme

# What shows behind a picture's transparent parts: the checkerboard (None) or a colour that sets the picture off.
BACKGROUNDS = (('Checkerboard', None), ('Black', '#000000'), ('White', '#ffffff'), ('Grey', '#808080'),
               ('Magenta', '#ff00ff'), ('Green', '#00a651'), ('Blue', '#1e50c8'))


class _Background(QObject):
    """The background of every picture view (one choice for the app, kept in KOCTool.ini)."""
    changed = pyqtSignal()
    KEY = 'picture_background'

    def __init__(self):
        super().__init__()
        self._value = False             # not read yet

    @property
    def value(self):
        """'#rrggbb', or None for the checkerboard."""
        if self._value is False:
            from koctool.projects.app_settings import preference
            try:
                text = preference(self.KEY, '')
            except (OSError, ValueError):
                text = ''
            self._value = QColor(text).name() if text and QColor(text).isValid() else None
        return self._value

    def set(self, value):
        value = QColor(value).name() if value and QColor(value).isValid() else None
        if value == self.value:
            return
        self._value = value
        try:
            from koctool.projects.app_settings import set_preference
            set_preference(self.KEY, value or '')
        except OSError:
            pass                        # the choice still holds for this session
        self.changed.emit()


background = _Background()


def _checker_tile(first, second, cell=8):
    tile = QPixmap(cell * 2, cell * 2)
    tile.fill(QColor(first))
    painter = QPainter(tile)
    painter.fillRect(0, 0, cell, cell, QColor(second))
    painter.fillRect(cell, cell, cell, cell, QColor(second))
    painter.end()
    return tile


class BackgroundButton(QToolButton):
    """Chooses what shows behind pictures with transparency: the checkerboard, a ready colour or one of your
    own. Every picture view follows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setText('Background')
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.setToolTip('What shows behind the transparent parts of a picture')
        self.choices = QMenu(self)
        self.choices.aboutToShow.connect(self._fill)
        self.setMenu(self.choices)
        background.changed.connect(self._restyle)
        theme.follow(self, self._restyle)
        self._restyle()

    @staticmethod
    def swatch(value, size=14):
        t = theme.tokens()
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(0.5, 0.5, size - 1, size - 1)
        painter.setBrush(QBrush(QColor(value)) if value else QBrush(_checker_tile(t.checker_a, t.checker_b, 4)))
        painter.setPen(QColor(t.border_strong))
        painter.drawRoundedRect(box, 3, 3)
        painter.end()
        return QIcon(pixmap)

    def _restyle(self):
        self.setIcon(self.swatch(background.value))

    def _fill(self):
        self.choices.clear()
        current = background.value
        for name, value in BACKGROUNDS:
            action = self.choices.addAction(self.swatch(value), name)
            action.setCheckable(True)
            action.setChecked(value == current)
            action.triggered.connect(lambda _=False, v=value: background.set(v))
        self.choices.addSeparator()
        known = {value for _, value in BACKGROUNDS}
        custom = self.choices.addAction(self.swatch(current) if current not in known else QIcon(),
                                        f'Custom colour ({current})…' if current not in known else 'Custom colour…')
        custom.setCheckable(True)
        custom.setChecked(current not in known)
        custom.triggered.connect(self._custom)

    def _custom(self):
        from PyQt6.QtWidgets import QColorDialog
        colour = QColorDialog.getColor(QColor(background.value or '#808080'), self, 'Picture Background')
        if colour.isValid():
            background.set(colour.name())


def pil_to_qimage(image):
    rgba = image.convert('RGBA')
    data = rgba.tobytes('raw', 'RGBA')
    qimage = QImage(data, rgba.width, rgba.height, rgba.width * 4, QImage.Format.Format_RGBA8888)
    return qimage.copy()  # own the pixels; ``data`` is temporary


def display_image(image, *, ps2_alpha=False, ignore_alpha=False, ps2=True):
    """Apply the same alpha handling as the 3D viewer, return a QImage."""
    from koctool.ui.texture_display import display_rgba
    return pil_to_qimage(display_rgba(image, ignore_ps2=ps2 and not ps2_alpha, ignore_all=ignore_alpha))


class ImageView(QAbstractScrollArea):
    """The picture is centred while it fits; zoomed in past the frame, scroll bars (horizontal and vertical)
    move it. The wheel zooms at the cursor; double-click toggles fit / 1:1."""
    pixel_hovered = pyqtSignal(str)
    zoom_changed = pyqtSignal(float)
    MARGIN = 12                 # space kept around the picture

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.viewport().setMouseTracking(True)
        self.setMinimumSize(120, 120)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.image = None
        self.source = None          # PIL image, for pixel readout
        self.palette_indices = None
        self.zoom = 1.0
        self.fit_mode = True
        self._checker = None
        self.marks, self.marked = (), ()   # boxes (left, top, right, bottom) outlined on the picture; the chosen ones
        for bar in (self.horizontalScrollBar(), self.verticalScrollBar()):
            bar.valueChanged.connect(self.viewport().update)
        theme.follow(self, lambda: (setattr(self, '_checker', None), self.viewport().update()))
        background.changed.connect(self.viewport().update)

    def set_image(self, qimage, source=None, *, keep_view=False):
        same_size = self.image is not None and qimage is not None and self.image.size() == qimage.size()
        self.image, self.source = qimage, source
        if not (keep_view and same_size):
            self.fit_mode = True
        self._update_bars()
        self.viewport().update()

    def clear(self):
        self.image = self.source = None
        self._update_bars()
        self.viewport().update()

    def set_marks(self, boxes=(), chosen=()):
        """Outline ``boxes`` of the picture faintly (the slots of a texture sheet), ``chosen`` in the accent."""
        self.marks, self.marked = tuple(tuple(b) for b in boxes), tuple(tuple(b) for b in chosen)
        self.viewport().update()

    def fit(self):
        self.fit_mode = True
        self._update_bars()
        self.viewport().update()

    def actual_size(self):
        self.set_zoom(1.0)

    def set_zoom(self, value, anchor=None):
        """Zoom to ``value``, keeping the picture point under ``anchor`` (viewport position) in place."""
        if self.image is None:
            return
        old = self.effective_zoom()
        value = max(0.05, min(64.0, value))
        viewport = self.viewport()
        anchor = anchor or QPointF(viewport.width() / 2, viewport.height() / 2)
        image_point = (anchor - self._origin(old)) / old
        self.fit_mode = False
        self.zoom = value
        self._update_bars()
        # Scroll so that origin + image_point × zoom lands on the anchor again (where the picture scrolls).
        self.horizontalScrollBar().setValue(round(self.MARGIN - anchor.x() + image_point.x() * value))
        self.verticalScrollBar().setValue(round(self.MARGIN - anchor.y() + image_point.y() * value))
        self.zoom_changed.emit(value)
        viewport.update()

    def effective_zoom(self):
        if self.image is None:
            return 1.0
        if self.fit_mode:
            # 100% when the picture fits, otherwise scaled down to fit; never enlarged automatically.
            w, h = self.image.width(), self.image.height()
            viewport = self.viewport()
            scale = min((viewport.width() - 2 * self.MARGIN) / max(1, w),
                        (viewport.height() - 2 * self.MARGIN) / max(1, h))
            return max(0.05, min(scale, 1.0))
        return self.zoom

    def _update_bars(self):
        """Scroll ranges: how far the zoomed picture (and its margin) overhangs the frame."""
        viewport = self.viewport()
        for bar, extent, view in ((self.horizontalScrollBar(), 'width', viewport.width()),
                                  (self.verticalScrollBar(), 'height', viewport.height())):
            size = 0 if self.image is None or self.fit_mode else \
                getattr(self.image, extent)() * self.zoom + 2 * self.MARGIN
            bar.setRange(0, max(0, math.ceil(size - view)))
            bar.setPageStep(max(1, view))
            bar.setSingleStep(max(1, round(view / 20)))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_bars()

    def _origin(self, zoom):
        """Top-left of the picture in the viewport: centred where it fits, scrolled where it does not."""
        viewport = self.viewport()
        w, h = self.image.width() * zoom, self.image.height() * zoom
        hbar, vbar = self.horizontalScrollBar(), self.verticalScrollBar()
        x = (viewport.width() - w) / 2 if self.fit_mode or hbar.maximum() == 0 else self.MARGIN - hbar.value()
        y = (viewport.height() - h) / 2 if self.fit_mode or vbar.maximum() == 0 else self.MARGIN - vbar.value()
        return QPointF(x, y)

    def _checkerboard(self):
        if self._checker is None:
            t = theme.tokens()
            self._checker = _checker_tile(t.checker_a, t.checker_b)
        return self._checker

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.fillRect(self.viewport().rect(), QColor(theme.tokens().viewport))
        if self.image is None:
            painter.end()
            return
        zoom = self.effective_zoom()
        origin = self._origin(zoom)
        target = QRectF(origin.x(), origin.y(), self.image.width() * zoom, self.image.height() * zoom)
        if background.value:                    # the chosen colour behind the picture, else the checkerboard
            painter.fillRect(target, QColor(background.value))
        else:
            painter.drawTiledPixmap(target, self._checkerboard())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, zoom < 1)
        painter.drawImage(target, self.image)
        if zoom >= 12:
            grid = QColor(0, 0, 0, 60)
            painter.setPen(grid)
            for x in range(self.image.width() + 1):
                painter.drawLine(QPointF(target.left() + x * zoom, target.top()), QPointF(target.left() + x * zoom, target.bottom()))
            for y in range(self.image.height() + 1):
                painter.drawLine(QPointF(target.left(), target.top() + y * zoom), QPointF(target.right(), target.top() + y * zoom))
        painter.setPen(QColor(theme.tokens().border_strong))
        painter.drawRect(target.adjusted(-0.5, -0.5, 0.5, 0.5))
        if self.marks or self.marked:
            from PyQt6.QtGui import QPen
            faint = QColor(theme.tokens().accent)
            faint.setAlpha(90)
            for boxes, pen in ((self.marks, QPen(faint, 1)), (self.marked, QPen(QColor(theme.tokens().accent), 2))):
                painter.setPen(pen)
                for left, top, right, bottom in boxes:
                    painter.drawRect(QRectF(target.left() + left * zoom, target.top() + top * zoom,
                                            (right - left) * zoom, (bottom - top) * zoom))
        painter.end()

    def wheelEvent(self, event):
        if self.image is None:
            return
        factor = 1.25 if event.angleDelta().y() > 0 else 0.8
        self.set_zoom(self.effective_zoom() * factor, event.position())
        event.accept()

    # The picture stays where it is: no dragging inside the frame (wheel zoom anchors at the cursor; the
    # scroll bars move a zoomed picture).
    def mouseMoveEvent(self, event):
        self._report(QPointF(event.position()))

    def mouseDoubleClickEvent(self, event):
        if self.fit_mode:
            self.set_zoom(1.0, QPointF(event.position()))
        else:
            self.fit()

    def _report(self, position):
        if self.image is None:
            return
        zoom = self.effective_zoom()
        origin = self._origin(zoom)
        x, y = int((position.x() - origin.x()) / zoom), int((position.y() - origin.y()) / zoom)
        if 0 <= x < self.image.width() and 0 <= y < self.image.height():
            text = f'x {x}, y {y}'
            if self.source is not None:
                try:
                    pixel = self.source.getpixel((x, y))
                    if isinstance(pixel, int):
                        text += f' · index {pixel}'
                        rgba = self.source.convert('RGBA').getpixel((x, y))
                    else:
                        rgba = pixel
                    text += ' · RGBA ' + ' '.join(str(v) for v in tuple(rgba)[:4])
                except Exception:
                    pass
            self.pixel_hovered.emit(text)
