"""Preview and stage the native single-byte font's horizontal proportions."""
import struct

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QFrame, QLabel, QLineEdit, QScrollArea, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from koctool.model import ascii_font
from koctool.codecs.cmp1 import decode_member


class FontDialog(QDialog):
    def __init__(self, parent, fonts, current, current_spacing=0, current_native_space=False):
        super().__init__(parent)
        self.fonts, self.current = fonts, current
        self.current_spacing, self.current_native_space = current_spacing, current_native_space
        self.setWindowTitle('Half-width text lettering')
        self.resize(750, 740)
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = QVBoxLayout(body)
        scroll.setWidget(body)
        outer.addWidget(scroll,1)
        note = QLabel('Widen single-byte lettering using the game’s original letter shapes. '
                      'This setting affects all half-width text in this project. '
                      'The game chooses its font on each screen; compare its four existing fonts below.')
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.sample = QLineEdit('New Japan Pro Wrestling')
        self.sample.setMaxLength(100)
        self.width_box = QSpinBox()
        self.width_box.setRange(8, 16)
        self.width_box.setSingleStep(2)
        self.width_box.setSuffix(' px')
        self.width_box.setValue(12 if current == 8 else current)
        self.spacing_box = QSpinBox()
        self.spacing_box.setRange(-2,8)
        self.spacing_box.setSingleStep(2)
        self.spacing_box.setSuffix(' px')
        self.spacing_box.setValue(current_spacing)
        self.spacing_box.setToolTip('Extra advance after English letters. Negative spacing brings letters closer. '
                                   'Blank spaces keep their original width so the naming keyboard stays aligned.')
        self.font_box = QComboBox()
        self.font_box.addItems([f'Game font {i + 1}' for i in range(len(fonts))])
        self.panel = QSpinBox()
        self.panel.setRange(80, 320)
        self.panel.setValue(320)
        self.panel.setSuffix(' px')
        form.addRow('Preview text', self.sample)
        form.addRow('Letter width', self.width_box)
        form.addRow('Letter spacing', self.spacing_box)
        form.addRow('Inspect font (preview only)', self.font_box)
        form.addRow('Preview panel width', self.panel)
        layout.addLayout(form)
        self.fit_preview = QCheckBox('Shrink preview text to the panel width')
        self.fit_preview.setToolTip('Preview only. Leave off to see the actual letter width and spacing.')
        layout.addWidget(self.fit_preview)
        tabs = QTabWidget()
        compare, selected = QWidget(), QWidget()
        comparison, inspected = QVBoxLayout(compare), QVBoxLayout(selected)
        self.comparisons = []
        for i in range(len(fonts)):
            comparison.addWidget(QLabel(f'Game font {i+1} — adjusted lettering'))
            picture=QLabel()
            comparison.addWidget(self._picture_view(picture,76))
            self.comparisons.append(picture)
        tabs.addTab(compare,'Compare all four fonts')
        tabs.addTab(selected,'Current / adjusted')
        layout.addWidget(tabs)
        inspected.addWidget(QLabel(f'Current lettering ({current} px, spacing {current_spacing:+} px)'))
        self.before = QLabel()
        inspected.addWidget(self._picture_view(self.before,94))
        inspected.addWidget(QLabel('Adjusted lettering'))
        self.after = QLabel()
        inspected.addWidget(self._picture_view(self.after,94))
        self.info = QLabel()
        self.info.setWordWrap(True)
        layout.addWidget(self.info)
        layout.addStretch(1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Apply)
        self.sample.textChanged.connect(self.refresh)
        self.width_box.valueChanged.connect(self.refresh)
        self.spacing_box.valueChanged.connect(self.refresh)
        self.fit_preview.toggled.connect(self.refresh)
        self.panel.valueChanged.connect(self.refresh)
        self.font_box.currentIndexChanged.connect(self.refresh)
        self.refresh()

    @staticmethod
    def _picture_view(picture,height):
        view=QScrollArea()
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setFixedHeight(height)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        view.setWidget(picture)
        return view

    def refresh(self):
        from PIL import Image
        from koctool.model.edit_text import _FULLWIDTH_NAME
        width, panel, spacing = self.width_box.value(), self.panel.value(), self.spacing_box.value()
        valid = width % 2 == 0 and spacing % 2 == 0 and all(32 <= ord(c) <= 126 for c in self.sample.text())
        self.apply_button.setEnabled(valid)
        if not valid:
            self.info.setText('Use even letter width/spacing values and printable English characters for the preview.')
            return
        def row(index,cell,tracking,native_space,selected,scale=2):
            table,font=self.fonts[index]
            word = self.sample.text()
            advance=lambda char:8 if native_space and char==' ' else cell+(tracking if char!=' ' else 0)
            pen=0
            extent=max(1,sum(advance(char) for char in word),
                       sum(advance(char) for char in word[:-1])+cell if word else 1)
            ink = Image.new('L', (extent, 32))
            for n, char in enumerate(word):
                if char == ' ':
                    pen+=advance(char)
                    continue
                sjis = int.from_bytes(char.translate(_FULLWIDTH_NAME).encode('cp932'), 'big')
                index = sjis - 0x8140 + 0x30
                pos = struct.unpack_from('<I', table, index * 4)[0]
                if pos == 0xFFFFFFFF:
                    fallback_table, fallback_font = self.fonts[0]
                    pos = struct.unpack_from('<I', fallback_table, index * 4)[0]
                    source = fallback_font
                else: source = font
                raw = decode_member(source, pos).data
                # Match the installed glyphs' stroke-preserving reduction.
                pixels = bytes(max(((raw[y*16+sx//2] >> (4*(sx%2))) & 15)
                                   for sx in range(x*16//cell, ((x+1)*16+cell-1)//cell)) * 17
                               for y in range(32) for x in range(cell))
                ink.paste(Image.frombytes('L', (cell,32), pixels), (pen,0))
                pen+=advance(char)
            if self.fit_preview.isChecked() and ink.width > panel - 8:
                ink = ink.resize((panel - 8, 32), Image.Resampling.BOX)
            canvas=max(panel,ink.width+8)
            bg = Image.new('RGB', (canvas, 38))
            for y in range(38):
                colour = (155 + y, 76 + y, 4) if selected else (35 + y//2, 60 + y//2, 115 + y)
                bg.paste(colour, (0,y,canvas,y+1))
            from PIL import ImageFilter
            edge = ink.filter(ImageFilter.MaxFilter(3))
            at = ((canvas - ink.width)//2, 3)
            bg.paste((12,12,18), at, edge)
            bg.paste((245,245,235), at, ink)
            bg = bg.resize((round(canvas*scale),round(38*scale)), Image.Resampling.NEAREST).convert('RGBA')
            q = QImage(bg.tobytes(),bg.width,bg.height,QImage.Format.Format_RGBA8888).copy()
            return QPixmap.fromImage(q)
        index=self.font_box.currentIndex()
        for picture,pixmap in [(self.before,row(index,self.current,self.current_spacing,self.current_native_space,False)),
                              (self.after,row(index,width,spacing,True,True))]+[
                (picture,row(i,width,spacing,True,False,1.5)) for i,picture in enumerate(self.comparisons)]:
            picture.setPixmap(pixmap)
            picture.setFixedSize(pixmap.size())
        self.info.setText('Width and spacing apply to all four game fonts. Spaces retain the original 8 px width '
                          'to fix keyboard positioning. Preview font, panel width and shrink-to-fit are preview controls. '
                          'Save and build the ISO after Apply; boot the game fresh to test.')


def open_font_editor(page):
    from koctool.qt.pages.editor_base import project_token
    session, window = page.session, page.window
    if page.model is None or page.busy: return
    if page.has_pending():
        window.toast('Apply or revert pending edits before adjusting the font.', 'warning')
        return
    token = project_token(session)
    iso_path = session.current_iso_path
    edits, files = dict(session.archive_edits), dict(session.replaced_files)
    def load(context):
        from koctool.iso.inventory_reader import IsoImage
        from koctool.model.edit_text import EditText
        with IsoImage(iso_path) as iso:
            if iso.serial not in ascii_font.SPECS:
                raise ValueError('This game has no supported half-width font.')
            text = EditText.open(iso, edits, files)
            ascii_font.patch_executable(text.executable, iso.serial)
            return ([(text.read(t),text.read(g)) for t,g in ascii_font.SPECS[iso.serial][1]],
                    *ascii_font.font_settings(text.executable,iso.serial))
    def ready(result):
        if project_token(session) != token: return
        dialog = FontDialog(window, *result)
        if not dialog.exec(): return
        width = dialog.width_box.value()
        spacing = dialog.spacing_box.value()
        def work(context):
            context.progress('Preparing game lettering…', None)
            return ascii_font.prepare_project(iso_path, edits, files, width, spacing)
        def done(result):
            if project_token(session) != token:
                window.error('Half-width lettering', 'The project changed; reopen the font editor.')
                return
            new_edits, new_files = result
            keys = set(new_edits) | set(new_files)
            for key in keys: page.memory.begin(key)
            session.archive_edits.update(new_edits)
            session.replaced_files.update(new_files)
            for key in keys: page.memory.changed(key)
            page.memory.accept()
            session.notify_assets_changed(page)
            page.reload(force=True)
            window.toast('Lettering applied. Save the project and build the ISO to use it in game.', 'success')
        window.run_busy('Applying half-width lettering', work, done)
    # run_busy releases its overlay after its done callback returns. Open the
    # modal editor on the next event, so Apply can start its own background task.
    window.run_busy('Reading game lettering', load,
                    lambda result: QTimer.singleShot(0, lambda: ready(result)))
