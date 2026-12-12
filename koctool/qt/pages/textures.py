"""Texture Viewer: browse TM2 / PIW / CMP1 / palette textures from files, folders or archives."""
from dataclasses import dataclass, field
import os
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QSplitter, QVBoxLayout, QWidget)

from koctool.qt import icons
from koctool.qt.imageview import pil_to_qimage
from koctool.qt.pages import Page
from koctool.qt.preview import ElidedLabel, PicturePanel, fixed_lines
from koctool.qt.tasks import run_task
from koctool.qt.widgets import EmptyState, SearchField, button, label

TEXTURE_FILTER = 'Textures (*.tm2 *.piw *.pal *.cmp1 *.comp *.bin *.png *.bmp *.tga *.jpg *.jpeg);;All files (*.*)'


@dataclass
class TextureDoc:
    name: str
    loader: object                       # callable() -> (bytes, AssetType)
    source: str = ''
    pictures: list = field(default_factory=list)
    data: bytes = b''
    info: object = None
    error: str = ''
    origin: object = None                # (archive state, entry) when opened from Files


def decode(doc):
    from koctool.archive.catalog import classify
    from koctool.viewers.ArchivePreview import decode_pictures
    data = doc.loader()
    info = classify(data, name=doc.name)
    if info.family not in ('texture', 'image'):
        raise ValueError(f'{info.description or "This file"} is not a texture or image.')
    return data, info, decode_pictures(data, info)


def save_indexed_png(image, palette, path):
    """Indexed PNG with the texture's real palette length and alpha (tRNS)."""
    from PIL import Image
    rgba = np.asarray(image.convert('RGBA'), dtype=np.uint8)
    colours = np.asarray([tuple(int(v) & 255 for v in c[:4]) for c in palette], dtype=np.uint8)
    keys = rgba.reshape(-1, 4).view('>u4').ravel()
    table = colours.view('>u4').ravel()
    order = {}
    for index, key in enumerate(table.tolist()):
        order.setdefault(key, index)
    lookup = np.vectorize(lambda k: order.get(k, 0), otypes=[np.uint8])
    unique, inverse = np.unique(keys, return_inverse=True)
    indices = lookup(unique)[inverse].reshape(rgba.shape[:2])
    indexed = Image.fromarray(indices, mode='P')
    indexed.putpalette(colours[:, :3].ravel().tolist())
    indexed.save(path, transparency=bytes(colours[:, 3].tolist()))


class TexturePage(Page):
    title = 'Texture Viewer'

    def __init__(self, window):
        super().__init__(window)
        self.docs = []
        self._thumbs_task = None
        self._decode_task = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(button('Open files…', 'folder-open', clicked=self.open_files))
        top.addWidget(button('Open folder…', 'folder', clicked=self.open_folder))
        top.addWidget(button('Open archive…', 'archive', clicked=self.open_archive))
        top.addStretch(1)
        self.export_button = button('Export PNG…', 'download', variant='ghost', clicked=self.export_png)
        self.export_all_button = button('Export all…', 'download', variant='ghost', clicked=self.export_all)
        self.palette_button = button('Export palette…', 'palette', variant='ghost', clicked=self.export_palette)
        self.raw_button = button('Save texture…', 'save', variant='ghost', clicked=self.save_raw)
        self.convert_button = button('Convert…', 'repeat', variant='ghost', clicked=self.convert)
        self.replace_button = button('Replace in project…', 'upload', variant='primary', clicked=self.replace_in_project)
        for widget in (self.export_button, self.export_all_button, self.palette_button, self.raw_button,
                       self.convert_button, self.replace_button):
            top.addWidget(widget)
        layout.addLayout(top)
        split = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        lv.setSpacing(8)
        self.search = SearchField('Filter textures')
        self.search.textChanged.connect(self._filter)
        lv.addWidget(self.search)
        self.list = QListWidget()
        self.list.setIconSize(QSize(56, 56))
        self.list.setUniformItemSizes(True)
        self.list.currentRowChanged.connect(self.show_doc)
        lv.addWidget(self.list, 1)
        self.count = label('', 'faint')
        lv.addWidget(self.count)
        split.addWidget(left)
        self.pictures = PicturePanel()
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(6, 0, 6, 0)
        # Viewport first (fixed size), then the palette and texture controls, then the file details.
        cv.addWidget(self.pictures, 1)
        self.heading = ElidedLabel('', 'h2')
        cv.addWidget(fixed_lines(self.heading, 1))
        self.detail = label('', 'muted', wrap=True, selectable=True)
        cv.addWidget(fixed_lines(self.detail, 2))
        split.addWidget(center)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 4)
        left.setMinimumWidth(240)
        self.empty = EmptyState('image', 'No Textures Open',
                                'Open TM2, PIW, CMP1 or palette files, a folder of them, or a whole archive. '
                                'Textures opened from Files can be replaced in the project from here.',
                                actions=[button('Open files…', 'folder-open', clicked=self.open_files),
                                         button('Open archive…', 'archive', clicked=self.open_archive)])
        layout.addWidget(split, 1)
        layout.addWidget(self.empty, 1)
        self.split = split
        self._sync()

    def _sync(self):
        has = bool(self.docs)
        self.split.setVisible(has)
        self.empty.setVisible(not has)
        doc = self.current()
        ready = bool(doc and doc.pictures)
        for widget in (self.export_button, self.export_all_button, self.raw_button):
            widget.setEnabled(ready)
        self.palette_button.setEnabled(ready and any(p.get('palette') for p in doc.pictures))
        self.convert_button.setEnabled(bool(doc and (doc.source or doc.data)))
        self.replace_button.setVisible(bool(doc and doc.origin))
        self.count.setText(f'{len(self.docs):,} texture file(s)' if self.docs else '')

    def current(self):
        row = self.list.currentRow()
        if 0 <= row < self.list.count():
            return self.docs[self.list.item(row).data(Qt.ItemDataRole.UserRole)]
        return None

    def header_subtitle(self):
        doc = self.current()
        return doc.name if doc else 'TM2, PIW and palette textures'

    # ----------------------------------------------------------------- opening
    def on_show(self, data=None, name='', entry=None, archive=None, **kwargs):
        if data is not None:
            doc = TextureDoc(name, (lambda d=bytes(data): d), origin=(archive, entry) if archive is not None else None)
            self.add_docs([doc], select=True)
        self._sync()

    def add_docs(self, docs, select=False):
        start = len(self.docs)
        self.docs.extend(docs)
        for offset, doc in enumerate(docs):
            item = QListWidgetItem(icons.icon('image'), doc.name)
            item.setData(Qt.ItemDataRole.UserRole, start + offset)
            item.setToolTip(doc.source or doc.name)
            self.list.addItem(item)
        if select or self.list.currentRow() < 0:
            self.list.setCurrentRow(self.list.count() - len(docs) if select else 0)
        self._sync()
        self._start_thumbnails()

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Open Textures', '', TEXTURE_FILTER)
        self.add_docs([TextureDoc(Path(p).name, (lambda p=p: Path(p).read_bytes()), source=p) for p in paths],
                      select=bool(paths))

    def open_folder(self):
        folder = QFileDialog.getExistingDirectory(self, 'Open Folder of Textures')
        if not folder:
            return
        suffixes = {'.tm2', '.piw', '.pal', '.cmp1', '.comp', '.bin', '.png', '.bmp', '.tga'}
        paths = sorted(p for p in Path(folder).rglob('*') if p.is_file() and p.suffix.lower() in suffixes)
        self.add_docs([TextureDoc(str(p.relative_to(folder)), (lambda p=p: p.read_bytes()), source=str(p)) for p in paths],
                      select=bool(paths))
        self.window.toast(f'{len(paths):,} candidate file(s) found.')

    def open_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open Archive', '', 'Archives (*.000 *.001 *.bin *.afs);;All files (*.*)')
        if not path:
            return
        from koctool.archive.archive_injection import parse_archive
        from koctool.archive.catalog_cache import index_cached
        from koctool.archive.file_ids import format_file_id
        from koctool.archive.file_types import decoded_entry

        def work(context):
            data = Path(path).read_bytes()
            document = parse_archive(data, None if data[:4] == b'AFS\0' else self._guess_game(data))
            rows = index_cached(document, archive_name=Path(path).name, progress=context.progress)
            return [TextureDoc(f'{Path(path).name} · file{format_file_id(r.index + 1)}{r.info.extension}',
                               (lambda d=document, i=r.index: decoded_entry(d, i)), source=path)
                    for r in rows if r.info.family in ('texture', 'image')]
        self.window.run_busy('Reading Archive', work, lambda docs: (self.add_docs(docs, select=True),
                             self.window.toast(f'{len(docs):,} textures found in {Path(path).name}.')), cancellable=True)

    @staticmethod
    def _guess_game(data):
        from koctool.archive.archive_injection import parse_archive
        for game in ('koc2', 'koc1'):
            try:
                parse_archive(data, game)
                return game
            except ValueError:
                continue
        return None

    # --------------------------------------------------------------- display
    def _filter(self, text):
        text = text.casefold()
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(bool(text) and text not in item.text().casefold())

    def show_doc(self, *_):
        doc = self.current()
        self._sync()
        self.window.refresh_header()
        if doc is None:
            return
        if doc.pictures:
            self._display(doc)
            return
        self.heading.setText(doc.name)
        self.detail.setText('Decoding…')
        if self._decode_task is not None:
            self._decode_task.cancel()

        def done(result):
            doc.data, doc.info, doc.pictures = result
            if doc is self.current():
                self._display(doc)

        def failed(exc):
            doc.error = str(exc)
            if doc is self.current():
                self.detail.setText(doc.error)
                self.pictures.load([])
        self._decode_task = run_task(lambda context: decode(doc), done=done, failed=failed)

    def _display(self, doc):
        self.heading.setText(doc.name)
        first = doc.pictures[0]
        parts = [doc.info.description or doc.info.extension, f'{len(doc.pictures)} picture(s)',
                 f'{first.get("width", first["pil_image"].width)}×{first.get("height", first["pil_image"].height)}']
        if first.get('format_name'):
            parts.append(first['format_name'])
        if first.get('color_count'):
            parts.append(f'{first["color_count"]} colours')
        parts.append(f'{len(doc.data):,} bytes')
        self.detail.setText(' · '.join(parts))
        self.pictures.load(doc.pictures, ps2=doc.info.family == 'texture')
        self._sync()

    def _start_thumbnails(self):
        if self._thumbs_task is not None and not self._thumbs_task.finished:
            return
        pending = [i for i, doc in enumerate(self.docs) if not doc.pictures and not doc.error]
        if not pending:
            return

        def work(context):
            results = []
            for number, index in enumerate(pending):
                context.check()
                doc = self.docs[index]
                try:
                    data, info, pictures = decode(doc)
                    image = pictures[0]['pil_image'].convert('RGBA')
                    image.thumbnail((112, 112))
                    results.append((index, data, info, pictures, image))
                except Exception as exc:
                    results.append((index, None, None, None, str(exc)))
                if number % 25 == 0:
                    context.progress(f'Decoding textures {number + 1:,} / {len(pending):,}', number * 100 / len(pending))
            return results

        def done(results):
            for index, data, info, pictures, thumb in results:
                doc = self.docs[index]
                if pictures is None:
                    doc.error = thumb
                    continue
                doc.data, doc.info, doc.pictures = data, info, pictures
                item = next((self.list.item(r) for r in range(self.list.count())
                             if self.list.item(r).data(Qt.ItemDataRole.UserRole) == index), None)
                if item is not None:
                    item.setIcon(QIcon(QPixmap.fromImage(pil_to_qimage(thumb))))
                    item.setText(f'{doc.name}\n{len(pictures)} × {pictures[0]["pil_image"].width}×{pictures[0]["pil_image"].height}')
            if self.current() is not None and self.current().pictures:
                self._display(self.current())

        def finished():
            self.window.show_task(None)
        self._thumbs_task = run_task(work, done=done, finished=finished,
                                     progress=lambda message, percent: self.window.show_task(message, percent))

    # ---------------------------------------------------------------- export
    def _picture(self):
        doc = self.current()
        if not doc or not doc.pictures:
            return None, None
        return doc, doc.pictures[max(0, self.pictures.picker.currentIndex())]

    def _save_picture(self, picture, path):
        image, palette = picture['pil_image'], picture.get('palette') or []
        if palette and picture.get('storage_mode', '').startswith('INDEX'):
            save_indexed_png(image, palette, path)
        else:
            image.convert('RGBA').save(path)

    def export_png(self):
        doc, picture = self._picture()
        if picture is None:
            return
        stem = Path(doc.name.replace(' · ', '_')).stem
        if len(doc.pictures) > 1:
            stem += f'_{self.pictures.picker.currentIndex() + 1}'
        path, _ = QFileDialog.getSaveFileName(self, 'Export PNG', stem + '.png', 'PNG images (*.png)')
        if path:
            self._save_picture(picture, path)
            self.window.toast(f'Saved {path}', 'success')

    def export_all(self):
        folder = QFileDialog.getExistingDirectory(self, 'Export Every Decoded Texture as PNG')
        if not folder:
            return
        docs = [doc for doc in self.docs if doc.pictures]

        def work(context):
            written = 0
            for number, doc in enumerate(docs):
                context.progress(f'Exporting {doc.name}', number * 100 / max(1, len(docs)))
                stem = Path(doc.name.replace(' · ', '_')).stem
                for i, picture in enumerate(doc.pictures):
                    self._save_picture(picture, os.path.join(folder, f'{stem}{"_" + str(i + 1) if len(doc.pictures) > 1 else ""}.png'))
                    written += 1
            return written
        self.window.run_busy('Exporting Textures', work,
                             lambda n: self.window.toast(f'Exported {n:,} picture(s) to {folder}', 'success'), cancellable=True)

    def export_palette(self):
        doc, picture = self._picture()
        palette = picture.get('palette') if picture else None
        if not palette:
            return
        path, _ = QFileDialog.getSaveFileName(self, 'Export Palette', Path(doc.name).stem + '.pal',
                                              'JASC palette (*.pal)')
        if not path:
            return
        lines = ['JASC-PAL', '0100', str(len(palette))] + [f'{c[0]} {c[1]} {c[2]}' for c in palette]
        Path(path).write_text('\r\n'.join(lines) + '\r\n', encoding='ascii')
        self.window.toast(f'Saved {len(palette)}-colour palette to {path}', 'success')

    def save_raw(self):
        doc = self.current()
        if not doc or not doc.data:
            return
        suggested = Path(doc.name.replace(' · ', '_')).stem + (doc.info.extension if doc.info else '.bin')
        path, _ = QFileDialog.getSaveFileName(self, 'Save Texture File', suggested, 'All files (*.*)')
        if path:
            Path(path).write_bytes(doc.data)
            self.window.toast(f'Saved {path}', 'success')

    def convert(self):
        doc = self.current()
        if not doc:
            return
        if doc.source and Path(doc.source).is_file() and Path(doc.source).suffix.lower() not in ('.000', '.001', '.afs', '.bin'):
            self.window.show_page('converters', kind='image', path=doc.source)
            return
        import tempfile
        folder = Path(tempfile.gettempdir()) / 'koctool_convert'
        folder.mkdir(exist_ok=True)
        target = folder / (Path(doc.name.replace(' · ', '_')).stem + (doc.info.extension if doc.info else '.tm2'))
        target.write_bytes(doc.data)
        self.window.show_page('converters', kind='image', path=str(target))

    def replace_in_project(self):
        doc = self.current()
        if not doc or not doc.origin:
            return
        archive, entry = doc.origin
        files = self.window.show_page('files', path=archive.key, entry=entry.index)
        if files is not None and files.state is not None and files.state.key == archive.key:
            files.replace_entry(entry)
        else:
            self.window.toast('Open the archive in Files, select the entry and choose Replace.', 'info')
