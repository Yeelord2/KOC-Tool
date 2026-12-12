"""Model & Animation viewer: MDL models with textures and parts; motion playback on a wrestler."""
from dataclasses import dataclass, field
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QFileDialog, QHBoxLayout, QListWidget, QListWidgetItem, QSplitter, QStackedWidget,
                             QVBoxLayout, QWidget)

from koctool.qt import icons
from koctool.qt.pages import Page
from koctool.qt.preview import ElidedLabel, ModelStage, fixed_lines
from koctool.qt.tasks import run_task
from koctool.qt.widgets import EmptyState, SearchField, button, label

MODEL_FILTER = 'Models and animations (*.mdl *.icn *.mot *.mvs *.bin *.comp);;All files (*.*)'


@dataclass
class ModelDoc:
    name: str
    loader: object
    source: str = ''
    origin: object = None
    kind: str = ''           # 'model' | 'animation'
    result: dict = field(default_factory=dict)
    error: str = ''


class ModelPage(Page):
    title = 'Model & Animation'

    def __init__(self, window):
        super().__init__(window)
        self.docs = []
        self._task = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 12, 20, 14)
        layout.setSpacing(10)
        top = QHBoxLayout()
        top.addWidget(button('Open files…', 'folder-open', clicked=self.open_files))
        top.addWidget(button('Open archive…', 'archive', clicked=self.open_archive))
        top.addStretch(1)
        self.texture_button = button('Add textures…', 'plus', clicked=self.add_textures,
                                     tooltip='Load TM2/PIW/PNG files and bind them to this model’s materials')
        self.export_button = button('Export OBJ/FBX…', 'download', variant='ghost', clicked=self.export_mesh)
        self.save_button = button('Save file…', 'save', variant='ghost', clicked=self.save_raw)
        self.convert_button = button('Convert…', 'repeat', variant='ghost', clicked=self.convert)
        for widget in (self.texture_button, self.export_button, self.save_button, self.convert_button):
            top.addWidget(widget)
        layout.addLayout(top)
        split = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 6, 0)
        self.search = SearchField('Filter')
        self.search.textChanged.connect(self._filter)
        lv.addWidget(self.search)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self.show_doc)
        lv.addWidget(self.list, 1)
        left.setMinimumWidth(230)
        split.addWidget(left)
        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(6, 0, 6, 0)
        # One viewport for models and animations; its size never changes, the details sit underneath.
        self.stage = ModelStage()
        self.view = self.stage.view
        self.motion = self.stage
        self.center_stack = QStackedWidget()
        self.center_stack.addWidget(self.stage)
        self.message = EmptyState('info', '', '')
        self.center_stack.addWidget(self.message)
        cv.addWidget(self.center_stack, 1)
        self.heading = ElidedLabel('', 'h2')
        cv.addWidget(fixed_lines(self.heading, 1))
        self.detail = label('', 'muted', wrap=True)
        cv.addWidget(fixed_lines(self.detail, 2))
        self.status_line = ElidedLabel('', 'faint')
        cv.addWidget(fixed_lines(self.status_line, 1))
        self.view.status_changed.connect(self.status_line.setText)
        self.view.setToolTip('Drag: orbit · right-drag: pan · wheel: zoom · double-click or R: reset camera')
        split.addWidget(center)
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 4)
        self.empty = EmptyState('cube', 'No Models Open',
                                'Open MDL models or motion files, or send models and animations here from Files. '
                                'Animations play on a wrestler from the open project.',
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
        model = bool(doc and doc.kind == 'model' and doc.result)
        self.texture_button.setEnabled(model)
        self.export_button.setEnabled(model)
        self.save_button.setEnabled(bool(doc))
        self.convert_button.setEnabled(model)

    def current(self):
        row = self.list.currentRow()
        return self.docs[self.list.item(row).data(Qt.ItemDataRole.UserRole)] if 0 <= row < self.list.count() else None

    def header_subtitle(self):
        doc = self.current()
        return doc.name if doc else 'MDL models, animations and poses'

    # ---------------------------------------------------------------- opening
    def on_show(self, data=None, name='', entry=None, archive=None, scene=None, binding=None, **kwargs):
        if scene is not None:
            doc = ModelDoc(name or 'Scene', lambda: b'', kind='model', result=dict(scene=scene, binding=binding))
            self.add_docs([doc], select=True)
        elif data is not None:
            doc = ModelDoc(name, (lambda d=bytes(data): d), origin=(archive, entry) if archive is not None else None)
            self.add_docs([doc], select=True)
        self._sync()

    def add_docs(self, docs, select=False):
        start = len(self.docs)
        self.docs.extend(docs)
        for offset, doc in enumerate(docs):
            item = QListWidgetItem(icons.icon('cube'), doc.name)
            item.setData(Qt.ItemDataRole.UserRole, start + offset)
            item.setToolTip(doc.source or doc.name)
            self.list.addItem(item)
        if docs and (select or self.list.currentRow() < 0):
            self.list.setCurrentRow(self.list.count() - len(docs))
        self._sync()

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Open Models or Animations', '', MODEL_FILTER)
        self.add_docs([ModelDoc(Path(p).name, (lambda p=p: Path(p).read_bytes()), source=p) for p in paths], select=bool(paths))

    def open_archive(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Open Archive', '', 'Archives (*.000 *.001 *.mvs *.bin);;All files (*.*)')
        if not path:
            return
        from koctool.archive.archive_injection import parse_archive
        from koctool.archive.catalog_cache import index_cached
        from koctool.archive.file_ids import format_file_id
        from koctool.archive.file_types import decoded_entry
        from koctool.qt.pages.textures import TexturePage

        def work(context):
            data = Path(path).read_bytes()
            document = parse_archive(data, TexturePage._guess_game(data))
            rows = index_cached(document, archive_name=Path(path).name, progress=context.progress)
            return [ModelDoc(f'{Path(path).name} · file{format_file_id(r.index + 1)}{r.info.extension}',
                             (lambda d=document, i=r.index: decoded_entry(d, i)), source=path)
                    for r in rows if r.info.family in ('model', 'animation')]
        self.window.run_busy('Reading Archive', work, lambda docs: (self.add_docs(docs, select=True),
                             self.window.toast(f'{len(docs):,} models and animations found.')), cancellable=True)

    def _filter(self, text):
        text = text.casefold()
        for row in range(self.list.count()):
            item = self.list.item(row)
            item.setHidden(bool(text) and text not in item.text().casefold())

    # ---------------------------------------------------------------- display
    def show_doc(self, *_):
        doc = self.current()
        self._sync()
        self.window.refresh_header()
        if doc is None:
            return
        self.heading.setText(doc.name)
        if doc.result:
            self._display(doc)
            return
        if doc.error:
            self._error(doc.error)
            return
        self.detail.setText('Preparing…')
        if self._task is not None:
            self._task.cancel()
        origin = doc.origin
        session = self.session
        motion_source = self._motion_source()

        def work(context):
            from koctool.archive.catalog import classify
            from koctool.viewers.ArchivePreview import prepare_preview
            data = doc.loader()
            info = classify(data, name=doc.name)
            if info.family == 'animation':
                if motion_source is None:
                    raise ValueError('Open a project to play animations: they are shown on a wrestler from its disc.')
                sequence = motion_source.prepare(data, context.cancelled)
                if sequence is None:
                    raise ValueError('The animation preview was cancelled.')
                return dict(kind='animation', info=info, sequence=sequence, data=data)
            if info.family != 'model':
                raise ValueError(f'{info.description or "This file"} is not a model or animation.')
            texture_index = related = None
            preferred = ()
            entry = None
            if origin:
                archive, entry = origin
                texture_index = archive.texture_index
                preferred = (getattr(entry, 'texture_source_index', None),) + tuple(getattr(entry, 'texture_source_indices', ()))
                if archive.name.upper() == 'KC2FIRE.001':
                    from types import SimpleNamespace
                    from koctool.archive.model_sources import related_texture_loader
                    related = related_texture_loader(SimpleNamespace(iso_file_path=archive.key, archive_path=None,
                                                                     main_app=session))
            result = prepare_preview(data, len(data), len(data), False, 128, False, info, texture_index, preferred,
                                     related, context.cancelled, entry, None)
            from koctool.model.texture_binding import bind, bind_automatic
            scene = result['scene']
            binding = (bind(scene, scene['embedded_textures']) if scene.get('embedded_textures') else
                       bind_automatic(scene, scene.get('automatic_result'), entry=entry) if 'automatic_result' in scene else None)
            return dict(kind='model', info=info, scene=scene, binding=binding, data=data)

        def done(result):
            doc.kind, doc.result = result['kind'], result
            if doc is self.current():
                self._display(doc)

        def failed(exc):
            doc.error = str(exc)
            if doc is self.current():
                self._error(doc.error)
        self._task = run_task(work, done=done, failed=failed)

    def _motion_source(self):
        s = self.session
        if not s.is_open:
            return None
        token = (s.current_iso_path, tuple(sorted((k, id(v)) for k, v in s.archive_edits.items())),
                 tuple(sorted((k, id(v)) for k, v in s.replaced_files.items())))
        if getattr(self, '_motion_token', None) != token:
            from koctool.viewers.archive_motion_preview import MotionPreviewSource
            self._motion, self._motion_token = MotionPreviewSource(s.current_iso_path, s.archive_edits, s.replaced_files), token
        return self._motion

    def _error(self, text):
        self.stage.pause()
        self.detail.setText('Unavailable')
        self.message.set_text('Cannot Show This File', text)
        self.center_stack.setCurrentWidget(self.message)

    def _display(self, doc):
        result = doc.result
        self._sync()
        if doc.kind == 'animation':
            sequence = result['sequence']
            self.detail.setText(f'{result["info"].description} · {sequence.last_frame:g} frames · played on a wrestler '
                                'from the project at 60 fps')
            self.center_stack.setCurrentWidget(self.stage)
            self.stage.load(sequence, keep_camera=True)
            return
        self.center_stack.setCurrentWidget(self.stage)
        scene = result['scene']
        info = result.get('info')
        chunks = len(scene.get('chunks', ()))
        self.detail.setText(f'{info.description if info else "Model"} · {chunks} chunk(s) · {len(scene["blocks"])} blocks')
        self.stage.show_model(scene, result.get('binding'), entry=doc.origin[1] if doc.origin else None)

    # ---------------------------------------------------------------- actions
    def add_textures(self):
        doc = self.current()
        if not doc or doc.kind != 'model':
            return
        paths, _ = QFileDialog.getOpenFileNames(self, 'Add Textures', '',
                                                'Textures / images (*.tm2 *.bin *.piw *.pal *.comp *.png *.bmp *.tga *.jpg);;All files (*.*)')
        if not paths:
            return
        scene = doc.result['scene']

        def work(context):
            from koctool.model.textures import load_texture_data
            from koctool.model.texture_binding import bind
            pictures = []
            for path in paths:
                pictures.extend(load_texture_data(Path(path).read_bytes(), Path(path).name))
            return bind(scene, pictures)

        def done(binding):
            doc.result['binding'] = binding
            self.view.set_binding(binding)
            self.window.toast(binding.status or 'Textures loaded.', 'success')
        run_task(work, done=done, failed=lambda exc: self.window.error('Add Textures', str(exc)))

    def export_mesh(self):
        doc = self.current()
        if not doc or doc.kind != 'model':
            return
        path, chosen = QFileDialog.getSaveFileName(self, 'Export Model', Path(doc.name.replace(' · ', '_')).stem + '.obj',
                                                   'Wavefront OBJ (*.obj);;Autodesk FBX (*.fbx)')
        if not path:
            return
        target = 'fbx' if path.lower().endswith('.fbx') else 'obj'
        data = doc.result['data']

        def work(context):
            import tempfile
            from koctool.model.model_exchange import convert_mesh_file
            with tempfile.TemporaryDirectory() as folder:
                source = Path(folder) / 'model.mdl'
                source.write_bytes(data)
                convert_mesh_file(source, Path(path), target)
            return path
        run_task(work, done=lambda p: self.window.toast(f'Exported {p}', 'success'),
                 failed=lambda exc: self.window.error('Export Model', str(exc)))

    def save_raw(self):
        doc = self.current()
        if not doc:
            return
        data = doc.result.get('data') if doc.result else doc.loader()
        path, _ = QFileDialog.getSaveFileName(self, 'Save File', Path(doc.name.replace(' · ', '_')).name, 'All files (*.*)')
        if path:
            Path(path).write_bytes(data)
            self.window.toast(f'Saved {path}', 'success')

    def convert(self):
        doc = self.current()
        if not doc or doc.kind != 'model':
            return
        if doc.source and Path(doc.source).suffix.lower() == '.mdl':
            self.window.show_page('converters', kind='model', path=doc.source)
            return
        import tempfile
        folder = Path(tempfile.gettempdir()) / 'koctool_convert'
        folder.mkdir(exist_ok=True)
        target = folder / (Path(doc.name.replace(' · ', '_')).stem + '.mdl')
        target.write_bytes(doc.result['data'])
        self.window.show_page('converters', kind='model', path=str(target))

    def on_hide(self):
        self.motion.pause()

    def shutdown(self):
        self.motion.pause()
        self.view.dispose()
        self.motion.view.dispose()
