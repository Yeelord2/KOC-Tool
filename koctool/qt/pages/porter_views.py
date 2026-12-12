"""KOC Porter previews: isolated part/wrestler models, texture strips and colour chips."""
from dataclasses import dataclass, field

import numpy as np
from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QButtonGroup, QHBoxLayout, QListView, QListWidget, QListWidgetItem,
                             QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.widgets import EmptyState, label, tool_button


# ------------------------------------------------------------------ display
@dataclass
class Display:
    """Everything ModelView needs, prepared on a worker thread."""
    scene: dict
    binding: object
    hidden: set
    visible: bool
    cards: list = field(default_factory=list)       # (title, thumbnail QImage, card)


def _roles(result):
    scene = result['scene']
    names = scene.get('prepared_part_names')
    if names:
        return names[0]
    try:
        from koctool.model.part_names import model_part_names
        from koctool.model.texture_binding import scene_materials
        return model_part_names(scene_materials(scene), scene['blocks'], scene['chunks'],
                                scene['geometry_cache'], result.get('entry'))[0]
    except Exception:
        return {}


def build_display(result, *, whole=False, isolated=True, center=None, radius=None, thumbnails=True):
    """Mirror the legacy PartViewport.show_result visibility rules for ModelView.

    Isolated part previews show only the part's own texture slots; blood layers stay
    hidden and glasses follow the selection, exactly as in the legacy KOC Porter.
    """
    if result is None or result.get('unavailable'):
        return None
    from koctool.model.edit_catalog import CATEGORY_SLOTS
    from koctool.model.texture_binding import bind
    state, scene = result['state'], result['scene']
    pictures = list((scene.get('automatic_result') or ((),))[0])
    binding = bind(scene, pictures, entry=result.get('entry'))
    blocks = scene['blocks']
    roles = _roles(result)
    prop = bool(result.get('prop_preview'))
    active = state.active
    if active == 5 or prop:
        glasses = bool(getattr(state, 'glasses', False))
    elif isolated and not whole and active in (0, 15):
        glasses = False
    else:
        glasses = bool(getattr(state, 'glasses', False))
    hidden = set()
    for block in blocks:
        index, role = block['index'], roles.get(block['index'])
        if role == 'Blood' or role == 'Glasses' and not glasses:
            hidden.add(index)
        if prop and block.get('component') == 'Head' and role != 'Glasses':
            hidden.add(index)
        if isolated and not whole and active == 5 and role != 'Glasses':
            hidden.add(index)
    if not whole and active in (*CATEGORY_SLOTS, 16):
        slots = set(CATEGORY_SLOTS.get(active, ()))
        choice = result.get('choice')
        if choice is not None and (active in (16, 17) or not isolated and active == choice.edit_category):
            slots.update(choice.component_slots)
        if isolated and result.get('part_slots') is not None:
            slots = set(result['part_slots'])
        keys = {key for key, name in binding.assignments.items()
                if key is not None and binding.metadata.get(name, {}).get('assembly_slot') in slots}
        if keys or isolated:
            hidden |= {b['index'] for b in blocks if (b.get('render_key') or b'') not in keys}
        if isolated and active == 16 and state.outfit_shape == 0:
            hidden = {b['index'] for b in blocks}
    geometry = scene['geometry_cache']
    visible = [geometry[b['index']]['vertices'] for b in blocks
               if b['index'] not in hidden and b['index'] in geometry and len(geometry[b['index']]['vertices'])]
    if visible and (center is None or radius is None):
        stacked = np.concatenate(visible)
        low, high = stacked.min(axis=0), stacked.max(axis=0)
        center = tuple(float(v) for v in (low + high) / 2)
        radius = max(0.001, float(np.linalg.norm(high - low)) / 2)
    shown = dict(scene)
    if center is not None:
        shown['scene_center'], shown['scene_radius'] = center, radius
    slots = result.get('part_slots')
    cards = [c for c in result.get('cards', ()) if whole or slots is None or prop or c.get('slot') in slots]
    return Display(shown, binding, hidden, bool(visible), thumbnail_cards(cards) if thumbnails else [])


def thumbnail_cards(cards, size=84):
    from PIL import Image
    from koctool.qt.imageview import pil_to_qimage
    from koctool.ui.texture_display import display_rgba
    output = []
    for card in cards:
        try:
            picture = display_rgba(card['image'], ignore_ps2=True)
            picture.thumbnail((size, size), Image.Resampling.NEAREST)
            square = Image.new('RGBA', (size, size), (0, 0, 0, 0))
            square.paste(picture, ((size - picture.width) // 2, (size - picture.height) // 2))
            image = pil_to_qimage(square)
        except Exception:
            image = None
        component = card.get('component') or 'Picture'
        output.append((f"{component} {card['picture'] + 1}", image, card))
    return output


# ----------------------------------------------------------- texture strip
STRIP_PAD = 6           # (``files`` strips: the gap round and between the thumbnails, the same on every side)


def file_captions(cards):
    from koctool.qt.pages.edit_mode_preview import file_captions as captions
    return captions(cards)


class TextureStrip(QListWidget):
    """A side's texture pictures. ``files`` (Manage Part): drawn as Edit Mode's TEXTURES strip — each captioned with
    its file name, the same gap round them on every side, a thin scroll bar inside that gap when they do not all fit
    (the user, 2026-10-24: "Ensure consistent padding around the texture previews. Include filename instead of
    "Picture 1"")."""
    picked = pyqtSignal(object)    # card dict

    def __init__(self, parent=None, *, files=False):
        super().__init__(parent)
        self.files = files
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setFlow(QListView.Flow.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QListView.Movement.Static)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if files:
            from PyQt6.QtWidgets import QScrollBar
            from koctool.qt.pages.edit_mode_preview import THUMB_HEIGHT, _ThumbDelegate
            self.setItemDelegate(_ThumbDelegate(self))
            self.setSpacing(STRIP_PAD)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.ensurePolished()
            item = THUMB_HEIGHT + self.fontMetrics().height() + 3 * _ThumbDelegate.PAD
            self.setFixedHeight(item + 2 * STRIP_PAD + 2 * self.frameWidth())
            # (the list's own bar would take room from the bottom gap; this one floats in it)
            self.bar = QScrollBar(Qt.Orientation.Horizontal, self)
            self.bar.setFixedHeight(STRIP_PAD)
            self.bar.hide()
            inner = self.horizontalScrollBar()
            inner.rangeChanged.connect(self._range_changed)      # (methods, never lambdas: widgets._ColumnFitter)
            inner.valueChanged.connect(self.bar.setValue)
            self.bar.valueChanged.connect(inner.setValue)
        else:
            self.setIconSize(QSize(64, 64))
            self.setGridSize(QSize(96, 100))
            self.setWordWrap(True)
            self.setFixedHeight(122)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setToolTip('Allocated texture pictures. Click one to inspect it.')
        self.cards = []
        self.currentRowChanged.connect(self._row_changed)

    def _row_changed(self, row):
        if 0 <= row < len(self.cards):
            self.picked.emit(self.cards[row])

    def _range_changed(self, *_):
        self._sync_bar()

    def _sync_bar(self):
        inner = self.horizontalScrollBar()
        self.bar.setRange(inner.minimum(), inner.maximum())
        self.bar.setPageStep(inner.pageStep())
        self.bar.setSingleStep(inner.singleStep())
        self.bar.setValue(inner.value())
        self.bar.setVisible(inner.maximum() > inner.minimum())
        self._place_bar()

    def _place_bar(self):
        frame = self.frameWidth()
        self.bar.setGeometry(frame + STRIP_PAD, self.height() - frame - STRIP_PAD,
                             max(0, self.width() - 2 * (frame + STRIP_PAD)), STRIP_PAD)
        self.bar.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.files:
            self._place_bar()

    def show_cards(self, items):
        from koctool.qt.pages.edit_mode_preview import THUMB_HEIGHT, THUMB_WIDTH
        self.blockSignals(True)
        self.clear()
        self.cards = [card for _, _, card in items]
        captions = file_captions(self.cards) if self.files else [title for title, _, _ in items]
        for (title, image, card), caption in zip(items, captions):
            item = QListWidgetItem(caption)
            if image is not None:
                item.setIcon(QIcon(QPixmap.fromImage(image)))
            if self.files:
                item.setData(THUMB_WIDTH, THUMB_HEIGHT)
                picture = card.get('image')
                item.setToolTip(f"{caption} · picture {card['picture'] + 1}"     # (as Edit Mode's thumbnails)
                                + (f" · {picture.width} × {picture.height}" if picture is not None else '')
                                + (f" · {card['component']}" if card.get('component') else ''))
            else:
                item.setSizeHint(QSize(92, 96))
                item.setToolTip(f"{title}\nfile {card.get('file_id')} · picture {card['picture'] + 1}"
                                + (f" · slot {card['slot']}" if card.get('slot') is not None else ''))
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.addItem(item)
        self.blockSignals(False)

    def mark(self, states):
        """Each thumbnail's state ({row: 'changed' / 'applied'}; the rest plain): a replaced picture tinted."""
        from koctool.qt.pages.edit_mode_preview import THUMB_STATE
        for row in range(self.count()):
            self.item(row).setData(THUMB_STATE, states.get(row))


# -------------------------------------------------------------- colour chips
def chip_colour(assets, kind, value, base=False):
    from koctool.viewers.palette_picker import chip_rgb
    try:
        r, g, b = chip_rgb(assets, kind, value, base)[:3]
        return QColor(max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))
    except Exception:
        return QColor(theme.tokens().border_strong)


def swatch_icon(colour, size=18):
    """A swatch drawn as the colour window draws its own (wrestler_widgets.Swatch): rounded corners, a thin outline
    (the user, 2026-10-28: "I WANT A ROUNDED CORNER STYLE ON THE KOC PORTER PAGE LIKE IN IMAGE 1")."""
    ratio = 2                                   # (drawn at twice the size: crisp corners on scaled screens)
    pixmap = QPixmap(size * ratio, size * ratio)
    pixmap.setDevicePixelRatio(ratio)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QPen(QColor(theme.tokens().border_strong), 1))
    painter.setBrush(QColor(colour))
    painter.drawRoundedRect(QRectF(0.5, 0.5, size - 1, size - 1), 4, 4)
    painter.end()
    return QIcon(pixmap)


class ColourChips(QWidget):
    """Default Color Preset swatches; ``editable`` chips open the palette picker. One fixed-height row whatever the
    count (the user, 2026-10-23: "I need all frames to be a fixed size"): the chips never set the frame's width or
    height; when their names do not fit, they show their swatches only (the name on hover)."""
    edit_requested = pyqtSignal(object)    # (key, kind, label, value, ref)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(2)
        self.title = label('DEFAULT COLOR PRESET', 'section')
        outer.addWidget(self.title)
        self.row = QWidget()
        self.row.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self.row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(2)
        self.holder = QHBoxLayout()
        self.holder.setSpacing(2)
        row.addLayout(self.holder)
        row.addStretch(1)
        outer.addWidget(self.row)
        self.empty = label('Color N/A', 'faint')
        self.holder.addWidget(self.empty)
        self.row.setFixedHeight(self._chip_height())
        self.buttons = []
        self.enabled = True
        self.editable = False

    @staticmethod
    def _chip(text=''):
        # (a swatch and its name, no frame round them — the user, 2026-10-25: "Do not put these in frames"; theme)
        chip = QToolButton()
        chip.setIconSize(QSize(18, 18))
        chip.setText(text)
        chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        chip.setProperty('chip', 'true')
        chip.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return chip

    def _chip_height(self):
        probe = self._chip('Color 1')
        probe.setIcon(swatch_icon(QColor('black')))
        probe.ensurePolished()
        height = max(26, probe.sizeHint().height())
        probe.deleteLater()
        return height

    def show_fields(self, assets, fields, palettes=None, *, editable=False, tooltip=''):
        for widget in self.buttons:
            widget.deleteLater()
        self.buttons = []
        self.editable = editable
        self.empty.setVisible(not fields)
        for entry in fields:
            key, kind, text, value, ref = entry
            shown = (palettes or {}).get(key, value)
            chip = self._chip(text)
            chip.setIcon(swatch_icon(chip_colour(assets, kind, shown)))
            # (shown as it is — not greyed — when it only shows the colour: a click on it does nothing then)
            chip.setProperty('editable', 'true' if editable else 'false')
            chip.setEnabled(self.enabled)
            chip.setToolTip(f'Default {text}' + (f'\n{tooltip}' if editable and tooltip else ''))
            if editable:
                chip.setCursor(Qt.CursorShape.PointingHandCursor)
                chip.clicked.connect(lambda _=False, e=(key, kind, text, shown, ref): self.edit_requested.emit(e))
            self.holder.addWidget(chip)
            self.buttons.append(chip)
        self._fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        """Names beside the swatches when they all fit in the row, else the swatches only."""
        if not self.buttons:
            return
        for chip in self.buttons:
            chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        needed = sum(chip.sizeHint().width() for chip in self.buttons) + 2 * (len(self.buttons) - 1)
        if needed > self.row.width():
            for chip in self.buttons:
                chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)

    def set_enabled(self, enabled):
        self.enabled = enabled
        for chip in self.buttons:
            chip.setEnabled(enabled)


def palette_window(parent, assets, kind, title, value, *, preview=None, default=None):
    """The colour window every swatch opens: Wrestler / Referee Edit's (wrestler_widgets.PaletteDialog — the user,
    2026-10-28: "I WANT THE ONE IN IMAGE 1 TO BE USED FOR ALL SWATCH WINDOWS"). ``preview(value)`` on each choice;
    ``default()`` the value its Default button puts back. The window's ``pending`` is the choice, ``use_default``
    whether Default made it."""
    from types import SimpleNamespace
    from koctool.qt.pages.wrestler_widgets import PaletteDialog as Window
    chip = SimpleNamespace(assets=assets, kind=kind, text=title, value=value, default=default, opacity_rgb=None,
                           command=lambda v, action: preview(v) if preview is not None and action == 'preview' else None)
    return Window(chip, parent)


class PaletteDialog:
    """The Porter's colour window (palette_window's): ``value`` the choice, ``action`` 'restore' when Default chose
    it, else 'accept'."""

    def __init__(self, parent, assets, kind, title, value, *, preview=None, default=None, default_label=None):
        self.window = palette_window(parent, assets, kind, title, value, preview=preview, default=default)

    def exec(self):
        return self.window.exec()

    @property
    def value(self):
        return self.window.pending

    @property
    def action(self):
        return 'restore' if self.window.use_default else 'accept'


# ----------------------------------------------------------------- model pane
class ModelPane(QWidget):
    """Caption, model/texture views, texture strip and default colours for one side."""

    def __init__(self, caption, parent=None, *, strip=True, colours=True, horizontal=False, files=False,
                 textures_below=False):
        """``textures_below``: the texture picture chosen shown under the model, no switch between them (Manage
        Part's: the user, 2026-10-24, "have the texture preview there underneath instead of a button switcher") — the
        heading row holds the camera's reset."""
        super().__init__(parent)
        from koctool.qt.imageview import ImageView
        from koctool.qt.modelview import ModelView
        self.textures_below = textures_below
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        head = QHBoxLayout()
        head.setSpacing(4)
        self.caption = label(caption, 'section')
        head.addWidget(self.caption)
        head.addStretch(1)
        self.mode = QButtonGroup(self)
        self.model_button = tool_button('cube', '3D model', lambda: self.set_mode(0), checkable=True)
        self.texture_button = tool_button('image', 'Texture pictures', lambda: self.set_mode(1), checkable=True)
        for index, widget in enumerate((self.model_button, self.texture_button)):
            self.mode.addButton(widget, index)
            head.addWidget(widget)
        self.model_button.setChecked(True)
        focus = tool_button('focus', 'Reset camera (R, double-click)', self.reset_camera)
        if not textures_below:
            head.addWidget(focus)
        layout.addLayout(head)
        self.texture_button.setVisible(strip)     # once parented, or it would flash as a window
        if textures_below:
            for widget in (self.caption, self.model_button, self.texture_button):
                widget.hide()
        self.name = label('', 'h2')
        self.name.setWordWrap(False)
        self.name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.name.setMinimumHeight(24)
        # (the model's file at the heading's right end, as the thumbnails are captioned — Manage Part's set_file; the
        # user, 2026-10-24: "Display the model file name")
        self.file = label('')
        self.file.hide()
        heading = QHBoxLayout()
        heading.setSpacing(12)
        heading.addWidget(self.name, 1)
        heading.addWidget(self.file)
        if textures_below:
            heading.addWidget(focus)
        layout.addLayout(heading)
        self.stack = QStackedWidget()
        self.view = ModelView()
        if horizontal:
            self.view.set_option('horizontal', True)
        self.image = ImageView()
        self.empty = EmptyState('cube', 'No Preview', '')
        for widget in ((self.view, self.empty) if textures_below else (self.view, self.image, self.empty)):
            self.stack.addWidget(widget)
        self.stack.setCurrentWidget(self.empty)
        layout.addWidget(self.stack, 3 if textures_below else 1)
        if textures_below:                        # (the texture picture under the model, both always shown)
            layout.addWidget(self.image, 2)
        self.strip = TextureStrip(files=files) if strip else None
        if self.strip is not None:
            self.strip.picked.connect(self._picked)
            layout.addWidget(self.strip)
        self.chips = ColourChips() if colours else None
        if self.chips is not None:
            layout.addWidget(self.chips)
        # (no note line under the preview — e.g. "4 / 4 material slots matched": on the preview's hover, the user,
        # 2026-10-23, "Remove this text")
        self.note = ''
        self.display = None
        self._mode = 0
        self.full_name = ''

    # -------------------------------------------------------------- content
    def set_name(self, text):
        from koctool.qt.pages.porter_common import hover
        self.full_name = text or ''
        self.name.setToolTip(hover(self.full_name))
        self._elide()

    def set_file(self, text, tooltip=''):
        """The model's file name at the heading's right end ('' hides it)."""
        self.file.setText(text or '')
        self.file.setToolTip(tooltip or text or '')
        self.file.setVisible(bool(text))
        self._elide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()

    def _elide(self):
        metrics = self.name.fontMetrics()
        self.name.setText(metrics.elidedText(self.full_name, Qt.TextElideMode.ElideRight, max(40, self.name.width())))

    def show_display(self, display, *, name=None, note='', keep_camera=False):
        self.display = display
        if name is not None:
            self.set_name(name)
        self.set_note(note)
        if display is None or not display.visible:
            self.view.clear()
            self.empty.set_text('No Model', '')      # (the title only; why, on hover)
            self.empty.setToolTip(note or 'This selection has no independent model.')
            self.stack.setCurrentWidget(self.empty if self._mode == 0 else self.image)
        else:
            self.view.set_scene(display.scene, display.binding, keep_camera=keep_camera, hidden=display.hidden)
            self.stack.setCurrentWidget(self.view if self._mode == 0 else self.image)
        if self.strip is not None:
            cards = display.cards if display is not None else []
            self.strip.show_cards(cards)
            self.strip.setVisible(True)
            if cards:
                self.strip.setCurrentRow(0)
            else:
                self.image.clear()

    def show_empty(self, title, body='', *, name=''):
        self.display = None
        self.set_name(name)
        self.view.clear()
        self.empty.set_text(title, body)
        self.empty.setToolTip('')
        self.stack.setCurrentWidget(self.empty)
        self.set_note('')
        if self.textures_below:
            self.image.clear()
        if self.strip is not None:
            self.strip.show_cards([])
        if self.chips is not None:
            self.chips.show_fields(None, ())

    def set_note(self, text):
        """A fact about the preview (material slots matched, Loading…): on its hover, not a line under it."""
        self.note = text or ''
        self.view.setToolTip(self.note)

    def set_mode(self, mode):
        self._mode = mode
        (self.model_button if mode == 0 else self.texture_button).setChecked(True)
        if mode == 1:
            self.stack.setCurrentWidget(self.image)
        else:
            self.stack.setCurrentWidget(self.view if self.display is not None and self.display.visible else self.empty)

    def reset_camera(self):
        if self._mode == 1 or self.textures_below:
            self.image.fit()
        if self._mode == 0:
            self.view.reset_camera()

    def _picked(self, card):
        from koctool.qt.imageview import display_image
        try:
            self.image.set_image(display_image(card['image']), card['image'])
        except Exception:
            self.image.clear()

    def dispose(self):
        try:
            self.view.dispose()
        except Exception:
            pass
