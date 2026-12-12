"""Game Text's caption windows (option_text): Change Caption with the area of the band its letters stand inside, and
the game's own mapping of the Appearance screen's captions (model.caption_mapping; the user, 2026-10-25: "Is there a
way to make the font fit within the space. Also I'd like to allow the user to edit the mapping area of the text from
the texture")."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QFormLayout, QHBoxLayout, QSizePolicy, QSpinBox, QWidget

from koctool.qt import theme
from koctool.qt.imageview import pil_to_qimage
from koctool.qt.pages.referee_widgets import NameDialog
from koctool.qt.pages.wrestler_dialogs import DialogBase
from koctool.qt.widgets import Alert, button, edited_badge, label, set_edited, tool_button

AREA_TIP = ('The area of the caption\'s band its letters stand inside (their outline two pixels round them): a caption '
            'wider or taller is narrowed to it. It starts as the face of the bar the game draws the caption on.')


class CaptionPicture(QWidget):
    """A caption as its screen shows it: the band (the texture's picture of it) over what the game draws under it
    (its bar), at twice its size pixel for pixel, the area its letters stand inside dashed round."""
    SCALE = 2
    PAD = (8, 6)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.band = self.under = self.area = None
        self.box = (0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_image(self, image, size=None):
        """The caption's picture (NameDialog's preview protocol); ``size``: its band's."""
        self.band = pil_to_qimage(image) if image is not None else None
        if size is not None:
            self.box = size
            self.setFixedSize(size[0] * self.SCALE + 2 * self.PAD[0], size[1] * self.SCALE + 2 * self.PAD[1])
        self.update()

    def set_under(self, image, area):
        """What the game draws under the band (None: nothing known), and the letters' area (left, top, right,
        bottom)."""
        self.under = pil_to_qimage(image) if image is not None else None
        self.area = area
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.fillPath(path, QColor(theme.DARK.viewport))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        target = QRectF(self.PAD[0], self.PAD[1], self.box[0] * self.SCALE, self.box[1] * self.SCALE)
        for image in (self.under, self.band):
            if image is not None:
                painter.drawImage(target, image)
        if self.area is not None:
            left, top, right, bottom = self.area
            painter.setPen(QPen(QColor(theme.tokens().accent), 1, Qt.PenStyle.DashLine))
            painter.drawRect(QRectF(self.PAD[0] + left * self.SCALE, self.PAD[1] + top * self.SCALE,
                                    (right - left) * self.SCALE - 1, (bottom - top) * self.SCALE - 1))
        painter.end()


class CaptionDialog(NameDialog):
    """Change Caption: the Referees name window's, the caption shown as its screen shows it (over its bar), with the
    area of the band its letters stand inside — the bar's face to start with — and, for a screen whose mapping can be
    changed, the game's own mapping of its captions (``GameMappingDialog``)."""

    def __init__(self, page, crop, template, text, current, sheet, *, render, unwritten, area, default, backdrop,
                 mapping_note=None, edit_mapping=None, **options):
        """``render(text, area)``: the caption's picture; ``area``: the caption's own (None: ``default()``);
        ``default()`` / ``backdrop()``: the bar's area and the picture under the band as the game now maps the
        captions — they follow ``edit_mapping()``, which opens the mapping window and says whether it changed;
        ``mapping_note()``: how the game maps them, in words."""
        state = {'area': area or default()}
        super().__init__(page, crop, template, None, text, current, sheet,
                         render=lambda typed: render(typed, state['area']), unwritten=unwritten, **options)
        self.state, self.default, self.backdrop = state, default, backdrop
        self.mapping_note, self.edit_mapping = mapping_note, edit_mapping
        self.setMinimumWidth(max(520, crop.size[0] * CaptionPicture.SCALE + 64))
        # (NameDialog's plate: this window's own in its place)
        old = self.preview
        at = self.layout_.indexOf(old)
        self.layout_.removeWidget(old)
        old.deleteLater()
        self.preview = CaptionPicture()
        self.layout_.insertWidget(at, self.preview)
        width, height = crop.size
        row = QHBoxLayout()
        row.setSpacing(6)
        heading = label('Text Area', 'section')
        heading.setToolTip(AREA_TIP)
        row.addWidget(heading)
        self.spins = {}
        for key, name, low, high, tip in (
                ('left', 'Left', 0, width - 1, 'The area\'s left: band columns from the band\'s left'),
                ('top', 'Top', 0, height - 1, 'The area\'s top: band rows from the band\'s top'),
                ('width', 'Width', 1, width, 'The area\'s width, in texels: a caption wider is narrowed to it'),
                ('height', 'Height', 1, height, 'The area\'s height, in texels: a caption taller is narrowed to it')):
            box = QSpinBox()
            box.setRange(low, high)
            box.setToolTip(f'{tip}. {AREA_TIP}')
            box.valueChanged.connect(self._area_typed)
            caption = label(name)
            caption.setToolTip(box.toolTip())
            row.addWidget(caption)
            row.addWidget(box)
            self.spins[key] = box
        self.area_reset = tool_button('undo', 'Back to the bar\'s face (the area the game shows inside the caption\'s '
                                              'bar)', self.reset_area)
        row.addWidget(self.area_reset)
        row.addStretch(1)
        self.layout_.insertLayout(at + 1, row)
        self.mapping_label = None
        if mapping_note is not None:
            line = QHBoxLayout()
            self.mapping_label = label(mapping_note(), 'muted', wrap=True)
            line.addWidget(self.mapping_label, 1)
            if edit_mapping is not None:
                line.addWidget(button('Game Mapping…', 'map', clicked=self._mapping,
                                      tooltip='How the game draws this screen\'s captions: which strip of their '
                                              'texture, where and how wide on the screen'))
            self.layout_.insertLayout(at + 2, line)
        self._show_area(state['area'])
        self._render()
        self.adjustSize()

    def adjustSize(self):
        """As tall as what it shows at its width, its wrapped lines whole (NameDialog's own call too, when its line
        about the font comes or goes)."""
        self.layout_.activate()
        width = max(self.width(), self.minimumWidth(), self.sizeHint().width())
        height = self.heightForWidth(width)
        self.resize(width, height if height > 0 else self.sizeHint().height())

    @property
    def area(self):
        """The area the caption was written in: None when it is the bar's (it follows the game's mapping)."""
        return None if self.state['area'] == self.default() else self.state['area']

    def _show_area(self, area):
        left, top, right, bottom = area
        for key, value in (('left', left), ('top', top), ('width', right - left), ('height', bottom - top)):
            box = self.spins[key]
            box.blockSignals(True)
            box.setValue(value)
            box.blockSignals(False)
        self.preview.set_under(self.backdrop(), area)
        self.area_reset.setEnabled(area != self.default())

    def _area_typed(self, *_):
        width, height = self.crop.size
        left, top = self.spins['left'].value(), self.spins['top'].value()
        area = (left, top, min(width, left + self.spins['width'].value()),
                min(height, top + self.spins['height'].value()))
        self.state['area'] = area
        self.preview.set_under(self.backdrop(), area)
        self.area_reset.setEnabled(area != self.default())
        self.timer.start()

    def reset_area(self):
        self.state['area'] = self.default()
        self._show_area(self.state['area'])
        self._render()

    def _mapping(self):
        following = self.state['area'] == self.default()
        if not self.edit_mapping():
            return
        if following:                       # (the bar's area as the game now maps the captions)
            self.state['area'] = self.default()
        self._show_area(self.state['area'])
        if self.mapping_label is not None:
            self.mapping_label.setText(self.mapping_note())
        self._render()


class ScreenRow(QWidget):
    """A row of the screen as the game draws it (model.caption_mapping.on_screen): the part of it round the caption and
    its bar, twice its size pixel for pixel (as it is, when that would be wider than ``WIDEST``)."""
    WIDEST = 680

    def __init__(self, parent=None):
        super().__init__(parent)
        self.image = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_image(self, image, left=0):
        """``image``: the row from screen x ``left``."""
        self.image = pil_to_qimage(image) if image is not None else None
        if image is not None:
            scale = 2 if image.width * 2 <= self.WIDEST else 1
            self.setFixedSize(image.width * scale, image.height * scale)
            self.setToolTip(f'The screen from x {left} to {left + image.width}, as the game will draw this caption '
                            f'over its bar')
        self.update()

    def paintEvent(self, event):
        if self.image is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawImage(QRectF(self.rect()), self.image)
        painter.end()


class GameMappingDialog(DialogBase):
    """The game's own mapping of a screen's caption sprites (model.caption_mapping), one setting for every list the
    screen shows: which strip of their texture it draws, from where and how wide on the screen — written into the
    game's code when the page's changes are applied. The preview is the screen's row as the game will draw it."""
    FIELDS = (('start', 'Strip Start', 'Texels from the left of the list\'s column the game draws from (the disc: '
                                       '{start})'),
              ('span', 'Strip Width', 'How many texels wide a strip of the texture the game draws (the disc: {span})'),
              ('x', 'Screen X', 'Where on the screen the strip\'s left is drawn (the disc: {x})'),
              ('width', 'Screen Width', 'How wide on the screen the strip is drawn (the disc: {width}; the strip\'s '
                                        'own width draws a pixel to a texel)'))

    def __init__(self, page, screen, crop, band, sheet, mapping, project, disc):
        """``band``: the caption's picture shown in the preview; ``sheet``: the bars' texture; ``mapping``: as drafted;
        ``project`` / ``disc``: as the project's and the disc's executables draw the captions."""
        from koctool.model import caption_mapping
        info = caption_mapping.SCREENS[screen]
        lists = len(info.groups)
        shared = caption_mapping.shared(screen, crop.slot)
        names = {'x': 'screen x', 'width': 'width on the screen', 'start': 'strip', 'span': 'strip', 'end': 'strip'}
        if caption_mapping.unit(screen, crop.slot) is not None:     # (captions with numbers of their own)
            common = sorted({names[field] for field in shared})
            scope = ('This caption\'s own numbers' + (f'; its {" and ".join(common)} every caption\'s of the screen.'
                                                      if common else '.'))
        else:
            scope = (f'One setting for its {lists} lists, every caption of them.' if lists > 1 else
                     'One setting for every caption of the list.')
        super().__init__(page, 'Game Mapping', f'How the game draws the {info.title} screen\'s captions: which strip '
                                               f'of their texture, where and how wide on the screen. {scope}')
        self.screen, self.crop, self.band, self.sheet = screen, crop, band, sheet
        self.fields = caption_mapping.editable(screen, crop.slot)
        self.project, self.disc = project, disc
        self.mapping = None             # the mapping chosen, once accepted
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(8)
        self.spins = {}
        ranges = {'start': (0, info.column - 1), 'span': (1, info.column),
                  'x': (-caption_mapping.SCREEN_WIDTH, 2 * caption_mapping.SCREEN_WIDTH),
                  'width': (1, caption_mapping.SCREEN_WIDTH)}
        for key, name, tip in self.FIELDS:
            tip = tip.format(**vars(disc))
            if key not in self.fields:
                tip += '. The game\'s code here cannot change it.'
            box = QSpinBox()
            box.setRange(*ranges[key])
            box.setValue(getattr(mapping, key))
            box.setEnabled(key in self.fields)
            box.setToolTip(tip)
            box.valueChanged.connect(self._changed)
            caption = label(name)
            caption.setToolTip(tip)
            form.addRow(caption, box)
            self.spins[key] = box
        self.layout_.addLayout(form)
        self.layout_.addWidget(label('ON THE SCREEN', 'section'))
        self.row = ScreenRow()
        self.layout_.addWidget(self.row)
        self.scaled = Alert('warning')
        self.scaled.setText('The game draws these captions without smoothing: at another width than the strip\'s, '
                            'texel columns are dropped or doubled, as the preview shows.')
        self.layout_.addWidget(self.scaled)
        self.error = label('', 'error', wrap=True)
        self.layout_.addWidget(self.error)
        self.layout_.addWidget(label('Captions written already keep their pictures: write them again to fit them to a '
                                     'new mapping.', 'muted', wrap=True))
        self.actions('Set Mapping', self.accept, secondary=(('Game\'s Own', 'undo', self.reset),))
        self.badge = edited_badge()
        buttons = self.layout_.itemAt(self.layout_.count() - 1).layout()
        buttons.insertWidget(buttons.indexOf(self.primary), self.badge)
        self._caption_mapping = caption_mapping
        self._changed()

    def chosen(self):
        return self._caption_mapping.Mapping(**{key: box.value() for key, box in self.spins.items()})

    def _changed(self, *_):
        mapping = self.chosen()
        try:
            self._caption_mapping.check(mapping, self.screen, self.crop.slot, self.project)
            message = ''
        except ValueError as exc:
            message = str(exc)
        self.error.setText(message)
        self.primary.setEnabled(not message)
        if not message:
            cm = self._caption_mapping
            row = cm.on_screen(self.crop, self.band, self.sheet, mapping, cm.SCREEN_WIDTH)
            bar = cm.SCREENS[self.screen].bar
            left = max(0, min(mapping.x, bar[1] if bar else mapping.x) - 8)
            right = min(row.width, max(mapping.x + mapping.width, bar[1] + bar[2] if bar else 0) + 8)
            self.row.set_image(row.crop((left, 0, max(left + 1, right), row.height)), left)
        shown = (mapping.scaled and not message, bool(message))
        if shown != (not self.scaled.isHidden(), not self.error.isHidden()):
            self.scaled.setVisible(shown[0])
            self.error.setVisible(shown[1])
            self.layout_.activate()
            self.adjustSize()           # (as tall as what it shows: no gap when a line goes)
        set_edited(self.badge, 'changed' if mapping != self.project else 'applied' if mapping != self.disc else '',
                   'The game\'s mapping of these captions')

    def reset(self):
        for key, box in self.spins.items():
            box.blockSignals(True)
            box.setValue(getattr(self.disc, key))
            box.blockSignals(False)
        self._changed()

    def accept(self):
        mapping = self.chosen()
        try:
            self._caption_mapping.check(mapping, self.screen, self.crop.slot, self.project)
        except ValueError:
            return
        self.mapping = mapping
        super().accept()
