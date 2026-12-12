"""Assign PNG regions to the colour channels of an existing KOC II texture."""
from copy import deepcopy
from functools import lru_cache
from math import floor
from pathlib import Path
from zlib import compress, decompress

import numpy as np
from PIL import Image, ImageDraw
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QShortcut, QUndoCommand, QUndoStack, QKeySequence
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox,
                             QFileDialog, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSlider,
                             QSpinBox, QVBoxLayout)

from koctool.conversion.image_conversion import texture_image
from koctool.model.texture_generator import TextureGenerator
from koctool.qt.imageview import BackgroundButton, ImageView, pil_to_qimage
from koctool.qt.pages.wrestler_widgets import PaletteChip


@lru_cache(maxsize=64)
def brush_stamp(size):
    """One raster mask supplies both the painted pixels and their visible perimeter."""
    mask = Image.new('L', (size, size), 255 if size == 1 else 0)
    if size > 1:
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
    outline = QPainterPath()
    for y, row in enumerate(np.asarray(mask)):
        xs = np.flatnonzero(row)
        if xs.size:
            outline.addRect(QRectF(int(xs[0]), y, int(xs[-1] - xs[0] + 1), 1))
    return mask, outline.simplified()


def paint_stroke(image, xy, last, size, role):
    mask, _ = brush_stamp(size)
    radius = size // 2
    x, y = last or xy
    dx, dy = xy[0] - x, xy[1] - y
    steps = max(abs(dx), abs(dy))
    if not steps:
        image.paste(role, (x - radius, y - radius, x - radius + size, y - radius + size), mask)
        return
    for step in range(1, steps + 1):
        left = x + round(dx * step / steps) - radius
        top = y + round(dy * step / steps) - radius
        image.paste(role, (left, top, left + size, top + size), mask)


def connected_fill(pixels, xy, tolerance):
    """Walk horizontal runs of eligible pixels, crossing only shared edges."""
    x, y = xy
    height, width = pixels.shape[:2]
    difference = np.abs(pixels - pixels[y, x]).max(axis=2)
    remaining = bytearray((difference <= tolerance).tobytes())
    result = np.zeros((height, width), dtype=bool)
    pending = [y * width + x]
    while pending:
        seed = pending.pop()
        if not remaining[seed]:
            continue
        row, _ = divmod(seed, width)
        start = row * width
        left = remaining.rfind(b'\x00', start, seed) + 1
        left = max(start, left)
        right = remaining.find(b'\x00', seed, start + width)
        if right < 0:
            right = start + width
        remaining[left:right] = bytes(right - left)
        result[row, left-start:right-start] = True
        for adjacent in (row - 1, row + 1):
            if not 0 <= adjacent < height:
                continue
            shift = (adjacent - row) * width
            pos, stop = left + shift, right + shift
            while pos < stop:
                hit = remaining.find(b'\x01', pos, stop)
                if hit < 0:
                    break
                pending.append(hit)
                pos = remaining.find(b'\x00', hit, stop)
                if pos < 0:
                    break
    return result


class RegionEdit(QUndoCommand):
    """Store only the changed rectangle. Brush drags and fills each produce one entry."""
    def __init__(self, dialog, before, after, area):
        super().__init__()
        self.dialog = dialog
        self.area = area
        self.before = compress(before[area].tobytes(), 1)
        self.after = compress(after[area].tobytes(), 1)

    def restore(self, data):
        target = self.dialog.model.roles[self.area]
        target[:] = np.frombuffer(decompress(data), dtype=np.uint8).reshape(target.shape)
        self.dialog.mark_changed()

    def undo(self):
        self.restore(self.before)

    def redo(self):
        self.restore(self.after)


class Canvas(ImageView):
    stroke_started = pyqtSignal()
    stroke_finished = pyqtSignal()

    def __init__(self, image, paint=None):
        super().__init__()
        self.paint_region = paint
        self.fill_overlay = None
        self.painting = False
        self.brush_size = 4
        self.hover = None
        self.last = None
        self.set_picture(image)
        if paint:
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)

    def set_picture(self, image):
        self.set_image(pil_to_qimage(image), keep_view=True)

    def effective_zoom(self):
        if self.fit_mode and self.image is not None:
            area = self.viewport().size()
            return max(0.05, min((area.width() - 2 * self.MARGIN) / self.image.width(),
                                 (area.height() - 2 * self.MARGIN) / self.image.height()))
        return super().effective_zoom()

    def pixel_at(self, position):
        zoom = self.effective_zoom()
        point = (position - self._origin(zoom)) / zoom
        x, y = floor(point.x()), floor(point.y())
        if 0 <= x < self.image.width() and 0 <= y < self.image.height():
            return x, y
        return None

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.paint_region or self.image is None:
            return
        xy = self.pixel_at(self.hover) if self.hover is not None else None
        cursor = Qt.CursorShape.BlankCursor if xy is not None else Qt.CursorShape.CrossCursor
        if self.viewport().cursor().shape() != cursor:
            self.viewport().setCursor(cursor)
        if xy is None:
            return
        zoom = self.effective_zoom()
        origin = self._origin(zoom)
        painter = QPainter(self.viewport())
        size = self.brush_size
        if not size and self.fill_overlay:
            overlay = self.fill_overlay(xy)
            painter.drawImage(QRectF(origin.x(), origin.y(), overlay.width() * zoom, overlay.height() * zoom), overlay)
        if size:
            left, top = xy[0] - size // 2, xy[1] - size // 2
            _, stamp = brush_stamp(size)
            path = stamp.translated(left, top)
            texture = QRectF(0, 0, self.image.width(), self.image.height())
            if not texture.contains(path.boundingRect()):
                clip = QPainterPath()
                clip.addRect(texture)
                path = path.intersected(clip)
            painter.translate(origin)
            painter.scale(zoom, zoom)
        # Centre the sight on the seed pixel. Its size on screen stays constant at every zoom.
        centre = origin + QPointF((xy[0] + 0.5) * zoom, (xy[1] + 0.5) * zoom)
        sight = QPainterPath()
        sight.moveTo(centre.x() - 4, centre.y())
        sight.lineTo(centre.x() + 4, centre.y())
        sight.moveTo(centre.x(), centre.y() - 4)
        sight.lineTo(centre.x(), centre.y() + 4)
        for colour, thickness in ((Qt.GlobalColor.black, 3), (Qt.GlobalColor.white, 1)):
            pen = QPen(colour, thickness)
            pen.setCosmetic(True)
            pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
            painter.setPen(pen)
            if size:
                painter.drawPath(path)
            painter.save()
            painter.resetTransform()
            painter.drawPath(sight)
            painter.restore()
        painter.end()

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.Leave:
            self.hover = None
            self.viewport().update()
        elif event.type() == QEvent.Type.UngrabMouse and getattr(self, 'painting', False):
            self.finish_stroke()
        return super().viewportEvent(event)

    def dab(self):
        xy = self.pixel_at(self.hover)
        if xy is not None and xy != self.last:
            self.paint_region(xy, self.last)
        self.last = xy

    def mousePressEvent(self, event):
        if self.paint_region and event.button() == Qt.MouseButton.LeftButton:
            self.hover = event.position()
            self.finish_stroke()
            self.painting = True
            self.stroke_started.emit()
            self.last = None
            self.dab()
            self.viewport().update()
        else:
            super().mousePressEvent(event)

    def finish_stroke(self):
        if self.painting:
            self.painting = False
            self.last = None
            self.stroke_finished.emit()

    def mouseReleaseEvent(self, event):
        if self.painting and event.button() == Qt.MouseButton.LeftButton:
            self.hover = event.position()
            if self.brush_size:
                self.dab()
            self.finish_stroke()
            self.viewport().update()
        else:
            super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self.paint_region:
            self.mousePressEvent(event)
        else:
            super().mouseDoubleClickEvent(event)

    def mouseMoveEvent(self, event):
        if self.paint_region:
            self.hover = event.position()
            if self.painting and self.brush_size and event.buttons() & Qt.MouseButton.LeftButton:
                self.dab()
            self.viewport().update()


HIGHLIGHTS = (
    ('Cyan', '#00efff'), ('Magenta', '#ff00d4'), ('Lime', '#80ff00'), ('Yellow', '#ffff00'),
    ('Orange', '#ff8700'), ('Red', '#ff273d'), ('Pink', '#ff70bb'), ('Violet', '#ae70ff'),
    ('Blue', '#347aff'), ('Mint', '#00ffad'), ('White', '#ffffff'), ('Black', '#000000'),
)


class PaletteDialog(QDialog):
    def __init__(self, parent, model, *, preview_head=None, default_fields=None):
        super().__init__(parent)
        self.model = model
        self.preview_head = preview_head
        self.default_fields = default_fields or {}
        self.raw = None
        self.history = QUndoStack(self)
        self.history.setUndoLimit(100)
        self.before_stroke = None
        self.fill_pixels = np.asarray(model.image, dtype=np.int16)
        self.fill_key = None
        self.fill_mask = self.fill_image = None
        self.preview_state = deepcopy(model.state)
        self.setWindowTitle('Generate Head Palette' if model.head else 'Generate Clothing Palette')
        self.resize(920, 620)
        layout = QVBoxLayout(self)
        intro = QLabel('Paint hair or mask regions on the selected head picture. Painted colours apply to every '
                       'attire using this head. In Manage Part, Default Hair can recolour the painted hair later. Other channels follow the attire’s '
                       'game colours.' if model.head else 'Paint the areas that should follow each game colour. '
                       'Choose Fixed for details such as a printed logo.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        tools = QHBoxLayout()
        layout.addLayout(tools)
        tools.addWidget(QLabel('Paint region'))
        self.channel = QComboBox()
        self.channel.addItems(['Fixed'] + [entry[2] for entry in model.groups])
        if model.head:
            default = next((i for i, (_, kind, _) in enumerate(model.groups, 1) if kind == 'hair'), 1)
            self.channel.setCurrentIndex(default)
        tools.addWidget(self.channel)
        self.mode = QComboBox()
        self.mode.addItems(['Brush', 'Fill touching similar pixels'])
        tools.addWidget(self.mode)
        self.size_label = QLabel('Size')
        tools.addWidget(self.size_label)
        self.width_control = QSpinBox()
        self.width_control.setRange(1, 64)
        self.width_control.setValue(4)
        self.width_control.setSuffix(' px')
        tools.addWidget(self.width_control)
        self.tolerance_label = QLabel('Tolerance')
        tools.addWidget(self.tolerance_label)
        self.tolerance = QSlider(Qt.Orientation.Horizontal)
        self.tolerance.setRange(0, 255)
        self.tolerance.setValue(24)
        self.tolerance.setMaximumWidth(140)
        self.tolerance.setAccessibleName('Fill tolerance')
        self.tolerance.setToolTip('0 matches the exact pixel colour. Higher values include more shades and opacity levels.')
        tools.addWidget(self.tolerance)
        self.tolerance_value = QLabel()
        tools.addWidget(self.tolerance_value)
        tools.addStretch()
        for label, shortcuts, callback, changed in (
            ('Undo', ('Ctrl+Z',), self.undo_edit, self.history.canUndoChanged),
            ('Redo', ('Ctrl+Y', 'Ctrl+Shift+Z'), self.redo_edit, self.history.canRedoChanged),
        ):
            control = QPushButton(label)
            control.setAutoDefault(False)
            control.setToolTip(f"{label} region edit ({', '.join(shortcuts)})")
            control.setEnabled(False)
            control.clicked.connect(callback)
            changed.connect(control.setEnabled)
            tools.addWidget(control)
            for shortcut in shortcuts:
                QShortcut(QKeySequence(shortcut), self, activated=callback)
        reset = QPushButton('Reset regions')
        reset.clicked.connect(self.reset)
        tools.addWidget(reset)

        highlights = QHBoxLayout()
        layout.addLayout(highlights)
        self.overlay = QCheckBox('Highlight selected region')
        self.overlay.setChecked(True)
        highlights.addWidget(self.overlay)
        self.highlight_colour = QComboBox()
        for name, colour in HIGHLIGHTS:
            self.highlight_colour.addItem(BackgroundButton.swatch(colour), name, colour)
        highlights.addWidget(self.highlight_colour)
        custom = QPushButton('Custom colour…')
        custom.clicked.connect(self.choose_highlight)
        highlights.addWidget(custom)
        highlights.addWidget(QLabel('Opacity'))
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setValue(65)
        self.opacity.setMaximumWidth(190)
        highlights.addWidget(self.opacity)
        self.opacity_label = QLabel()
        highlights.addWidget(self.opacity_label)
        highlights.addStretch()

        views = QHBoxLayout()
        layout.addLayout(views, 1)
        self.source = Canvas(model.image, self.paint_region)
        self.source.fill_overlay = self.fill_preview
        self.source.stroke_started.connect(self.begin_edit)
        self.source.stroke_finished.connect(self.finish_edit)
        self.preview = Canvas(texture_image(model.shown, model.number))
        for title, canvas in [('Paint regions', self.source), ('Game palette preview', self.preview)]:
            pane = QVBoxLayout()
            header = QHBoxLayout()
            header.addWidget(QLabel(title))
            header.addStretch()
            for text, tip, action in (
                ('−', 'Zoom out', lambda _, c=canvas: c.set_zoom(c.effective_zoom() / 1.5)),
                ('+', 'Zoom in', lambda _, c=canvas: c.set_zoom(c.effective_zoom() * 1.5)),
                ('Fit', 'Fit the whole texture', canvas.fit),
            ):
                button = QPushButton(text)
                button.setToolTip(tip)
                button.setAutoDefault(False)
                button.setFixedWidth(46)
                button.clicked.connect(action)
                header.addWidget(button)
            pane.addLayout(header)
            pane.addWidget(canvas, 1)
            views.addLayout(pane, 1)

        controls = QHBoxLayout()
        layout.addLayout(controls)
        controls.addWidget(QLabel('Colours' if model.head else 'Preview colours'))
        self.chips = {}
        for key, kind, title in model.groups:
            controls.addWidget(QLabel(title))
            chip = PaletteChip(model.assets, kind, title, self.preview_state.palettes[key],
                               lambda value, action, k=key: self.pick_colour(k, value, action),
                               default=lambda k=key: model.state.palettes[k])
            self.chips[key] = chip
            chip.setAccessibleName(title)
            controls.addWidget(chip)
        controls.addStretch()
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.stage = actions.addButton('Use generated texture', QDialogButtonBox.ButtonRole.AcceptRole)
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setSingleShot(True)
        self.refresh_timer.setInterval(65)
        self.refresh_timer.timeout.connect(self.refresh)
        self.channel.currentIndexChanged.connect(self.highlight)
        self.overlay.toggled.connect(self.highlight)
        self.highlight_colour.currentIndexChanged.connect(self.highlight)
        self.opacity.valueChanged.connect(self.highlight)
        self.mode.currentIndexChanged.connect(self.update_brush)
        self.width_control.valueChanged.connect(self.update_brush)
        self.tolerance.valueChanged.connect(self.update_brush)
        self.update_brush()
        self.highlight()
        self.refresh()

    def update_brush(self):
        brush = self.mode.currentIndex() == 0
        self.size_label.setVisible(brush)
        self.width_control.setVisible(brush)
        self.tolerance_label.setVisible(not brush)
        self.tolerance.setVisible(not brush)
        self.tolerance_value.setVisible(not brush)
        self.tolerance_value.setText(str(self.tolerance.value()))
        self.source.brush_size = self.width_control.value() if brush else 0
        self.source.viewport().update()

    def choose_highlight(self):
        box = self.highlight_colour
        colour = QColorDialog.getColor(QColor(box.currentData()), self, 'Region highlight colour')
        if colour.isValid():
            index = box.findData(colour.name())
            if index < 0:
                index = len(HIGHLIGHTS)
                if box.count() > index:
                    box.removeItem(index)
                box.addItem(BackgroundButton.swatch(colour), 'Custom', colour.name())
            box.setCurrentIndex(index)

    def undo_edit(self):
        self.source.finish_stroke()
        self.history.undo()

    def redo_edit(self):
        self.source.finish_stroke()
        self.history.redo()

    def begin_edit(self):
        self.before_stroke = self.model.roles.copy()

    def finish_edit(self):
        before, self.before_stroke = self.before_stroke, None
        if before is None:
            return
        after = self.model.roles
        changes = before != after
        rows = np.flatnonzero(changes.any(axis=1))
        if rows.size:
            cols = np.flatnonzero(changes.any(axis=0))
            area = np.s_[rows[0]:rows[-1]+1, cols[0]:cols[-1]+1]
            self.history.push(RegionEdit(self, before, after, area))

    def reset(self):
        self.begin_edit()
        self.model.roles[:] = self.model.original_roles
        self.finish_edit()

    def mark_changed(self):
        self.raw = None
        self.stage.setEnabled(False)
        self.highlight()
        if not self.refresh_timer.isActive():
            self.refresh_timer.start()

    def highlight(self):
        image = self.model.image
        opacity = self.opacity.value()
        self.opacity_label.setText(f'{opacity}%')
        if self.overlay.isChecked() and opacity:
            colour = QColor(self.highlight_colour.currentData())
            overlay = Image.new('RGBA', image.size, colour.getRgb())
            mask = self.model.roles == self.channel.currentIndex()
            overlay.putalpha(Image.fromarray(mask.astype(np.uint8) * round(255 * opacity / 100)))
            image = Image.alpha_composite(image, overlay)
        self.source.set_picture(image)

    def fill_at(self, xy):
        x, y = xy
        tolerance = self.tolerance.value()
        key = (tuple(self.fill_pixels[y, x]), tolerance)
        if key != self.fill_key or not self.fill_mask[y, x]:
            self.fill_mask = connected_fill(self.fill_pixels, xy, tolerance)
            self.fill_key = key
            self.fill_image = None
        return self.fill_mask

    def fill_preview(self, xy):
        mask = self.fill_at(xy)
        if self.fill_image is None:
            # Amber with a two-tone edge distinguishes the next fill from the channel highlight.
            padded = np.pad(mask, 1)
            interior = (padded[:-2, 1:-1] & padded[2:, 1:-1] &
                        padded[1:-1, :-2] & padded[1:-1, 2:])
            rgba = np.zeros((*mask.shape, 4), dtype=np.uint8)
            rgba[mask] = (255, 184, 36, 100)
            y, x = np.nonzero(mask & ~interior)
            rgba[y, x] = (255, 217, 107, 225)
            dark = (x + y) % 4 < 2
            rgba[y[dark], x[dark]] = (55, 34, 8, 200)
            self.fill_image = pil_to_qimage(Image.fromarray(rgba))
        return self.fill_image

    def paint_region(self, xy, last):
        role = self.channel.currentIndex()
        if self.mode.currentIndex():
            self.model.roles[self.fill_at(xy)] = role
        else:
            mask = Image.fromarray(self.model.roles.copy())
            paint_stroke(mask, xy, last, self.width_control.value(), role)
            self.model.roles[:] = np.asarray(mask)
        self.mark_changed()

    def pick_colour(self, key, value, action):
        chip = self.chips[key]
        if action == 'begin':
            return
        if action == 'cancel':
            value = chip.value
        if action == 'accept':
            chip.set(value)
        self.preview_state.palettes[key] = value
        linked_hair = key in ('hair', 'paint.hair') and 'hair' in self.chips and 'paint.hair' in self.chips
        if linked_hair:
            partner = 'hair' if key == 'paint.hair' else 'paint.hair'
            self.preview_state.palettes[partner] = self.chips[partner].value if action == 'cancel' else value
            if action == 'accept':
                self.chips[partner].set(value)
        if key.startswith('paint.') or linked_hair:
            self.mark_changed()
        elif self.raw is not None:
            self.show_result()

    def show_result(self):
        result = self.model.recolour(self.raw, self.preview_state)
        self.preview.set_picture(texture_image(result, self.model.number))
        if self.preview_head is not None:
            self.preview_head(self.raw, self.preview_state)

    def refresh(self):
        try:
            self.raw = self.model.generate(self.preview_state.palettes)
            self.show_result()
        except (ValueError, IndexError) as exc:
            self.raw = None
            self.preview.clear()
            self.status.setText(str(exc))
            self.stage.setEnabled(False)
            return
        self.stage.setEnabled(True)
        if self.default_fields:
            titles = ', '.join(title for key, _, title in self.model.groups if key in self.default_fields)
            self.status.setText(f'Use generated texture also stages changed head defaults ({titles}) in Manage Part. '
                                'Painted colours are saved in the texture.')
            return
        self.status.setText('Painted colours are saved with the texture. Native colour swatches preview the attire’s '
                            'colour choices.' if self.model.painted_colours else
                            'Preview colours and region highlights are for display only.')

    def accept(self):
        if self.refresh_timer.isActive():
            self.refresh_timer.stop()
            self.refresh()
        if self.raw is not None:
            super().accept()


def choose_texture(parent, assets, state, card, *, preview_head=None, head_defaults=None, head_paint=None):
    head = card.get('palette_active', state.active) in (0, 15)
    path = None
    if head:
        source = QMessageBox(parent)
        source.setWindowTitle('Generate Head Palette')
        source.setText('Which artwork do you want to paint?')
        current = source.addButton('Current head texture', QMessageBox.ButtonRole.AcceptRole)
        png = source.addButton('Open PNG…', QMessageBox.ButtonRole.ActionRole)
        source.addButton(QMessageBox.StandardButton.Cancel)
        source.setDefaultButton(current)
        source.exec()
        if source.clickedButton() not in (current, png):
            return
    if not head or source.clickedButton() == png:
        path, _ = QFileDialog.getOpenFileName(parent, 'Choose PNG for KOC2 Palette', '', 'PNG image (*.png)')
        if not path:
            return
    try:
        if path:
            with Image.open(path) as image:
                model = TextureGenerator(assets, state, card, image)
        else:
            model = TextureGenerator(assets, state, card)
        fields = {}
        if head and head_defaults is not None:
            from koctool.model.part_colour_transfer import import_colour_fields
            from koctool.model.head_defaults import valid_head_default
            from koctool.model.edit_text_catalogue import EditTextCatalogue
            catalogue = EditTextCatalogue(assets)
            channels = {key for key, _, _ in model.groups}
            for key, kind, _, _, ref in import_colour_fields(assets, state):
                if key in channels and ref is not None and valid_head_default(assets, catalogue.read(ref), kind):
                    fields[key] = ref
        dialog = PaletteDialog(parent, model, preview_head=preview_head, default_fields=fields)
        if dialog.exec() == QDialog.DialogCode.Accepted and dialog.raw is not None:
            for key, ref in fields.items():
                value = dialog.preview_state.palettes[key]
                if value != model.state.palettes[key]:
                    head_defaults[ref] = value
            if head_paint is not None and 'paint.hair' in model.state.palettes:
                mapping = [record for record in model.hair_mapping if record[0] != model.number]
                if model.hair_record:
                    mapping.append(model.hair_record)
                    ref = catalogue.part_palette(model.state.active, model.state.choices[model.state.active], 1)
                    if catalogue.read(ref) != model.hair_record[1]:
                        head_defaults[ref] = model.hair_record[1]
                head_paint['mapping'] = tuple(sorted(mapping))
            name = Path(path).stem if path else f"file{card['file_id']}-head-palette"
            return dialog.raw, name + '.tm2'
    except (OSError, ValueError, IndexError) as exc:
        QMessageBox.warning(parent, 'Generate Head Palette' if head else 'Generate Clothing Palette', str(exc))

