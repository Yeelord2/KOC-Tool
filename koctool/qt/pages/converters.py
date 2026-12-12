"""Converters: one page with a tab per asset kind, batch input and verified output."""
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QListWidget,
                             QPlainTextEdit, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from koctool.qt.pages import Page
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, button, hbox, label


class ConverterTab(QWidget):
    title = ''
    description = ''
    formats = {}
    input_filter = 'All files (*.*)'
    multiple = True

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.busy = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(14)
        left = Card(padding=18, spacing=10)
        left.add(label(self.title, 'h2'))
        if self.description:
            left.add(label(self.description, 'muted', wrap=True))
        left.add(label('INPUT', 'section'))
        self.inputs = QListWidget()
        self.inputs.setMaximumHeight(130)
        self.inputs.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        left.add(self.inputs)
        left.add(hbox(button('Add files…', 'plus', clicked=lambda _=False: self.add_inputs()),   # (clicked(bool))
                      button('Remove', 'trash', clicked=self.remove_inputs),
                      button('Clear', 'trash', variant='ghost', intent='delete', clicked=self.clear_inputs), 'stretch'))
        self.form = QFormLayout()
        self.form.setHorizontalSpacing(14)
        self.form.setVerticalSpacing(8)
        self.target = QComboBox()
        for key, name in self.formats.items():
            self.target.addItem(name, key)
        if self.formats:
            self.form.addRow('Output format', self.target)
        self.build_options(self.form)
        self.output = QLineEdit()
        self.output.setPlaceholderText('Same folder as the input')
        out_row = QHBoxLayout()
        out_row.addWidget(self.output, 1)
        out_row.addWidget(button('Browse…', 'folder-open', clicked=self.browse_output))
        self.form.addRow('Output folder', out_row)
        left.add(self.form)
        left.body.addStretch(1)
        self.convert_button = button(self.action_text(), 'repeat', variant='primary', clicked=self.convert)
        left.add(hbox('stretch', self.convert_button))
        layout.addWidget(left, 3)
        right = Card(padding=18, spacing=8)
        right.add(label('RESULTS', 'section'))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText('Conversion results appear here. Every output is verified before it is written.')
        right.add(self.log)
        layout.addWidget(right, 2)
        self.target.currentIndexChanged.connect(lambda _: self.target_changed())

    def action_text(self):
        return 'Convert'

    def build_options(self, form):
        pass

    def target_changed(self):
        pass

    def inspect(self, path):
        """Return a short description of an input, or raise."""
        return ''

    def add_inputs(self, paths=None):
        if paths is None:
            if self.multiple:
                paths, _ = QFileDialog.getOpenFileNames(self, f'{self.title}: Input', '', self.input_filter)
            else:
                path, _ = QFileDialog.getOpenFileName(self, f'{self.title}: Input', '', self.input_filter)
                paths = [path] if path else []
        if not self.multiple:
            self.inputs.clear()
        for path in paths:
            if not path:
                continue
            try:
                note = self.inspect(Path(path))
            except Exception as exc:
                note = f'⚠ {exc}'
            self.inputs.addItem(f'{path}' + (f'   —   {note}' if note else ''))
            self.inputs.item(self.inputs.count() - 1).setData(Qt.ItemDataRole.UserRole, path)
        self.inputs_changed()

    def inputs_changed(self):
        pass

    def remove_inputs(self):
        for item in self.inputs.selectedItems():
            self.inputs.takeItem(self.inputs.row(item))
        self.inputs_changed()

    def clear_inputs(self):
        self.inputs.clear()
        self.inputs_changed()

    def paths(self):
        return [Path(self.inputs.item(i).data(Qt.ItemDataRole.UserRole)) for i in range(self.inputs.count())]

    def browse_output(self):
        folder = QFileDialog.getExistingDirectory(self, 'Output Folder')
        if folder:
            self.output.setText(folder)

    def extension(self):
        return '.' + (self.target.currentData() or 'bin')

    def output_for(self, source):
        folder = Path(self.output.text()) if self.output.text().strip() else source.parent
        target = self.target.currentData() or ''
        name = f'{source.stem}.{target}{self.extension()}' if target in ('koc1', 'koc2', 'red', 'green') else \
            f'{source.stem}{self.extension()}'
        output = folder / name
        if output.resolve() == source.resolve():
            output = folder / f'{source.stem}.converted{self.extension()}'
        return output

    def job(self, source, output):
        """Return a callable performing one conversion and returning a result line."""
        raise NotImplementedError

    def convert(self):
        if self.busy:
            return
        sources = self.paths()
        if not sources:
            self.page.window.toast('Add at least one input file.', 'warning')
            return
        try:
            jobs = [(source, self.output_for(source)) for source in sources]
            existing = [str(output) for _, output in jobs if output.exists()]
            if existing and self.page.window.ask('Replace Outputs', f'{len(existing)} output file(s) already exist:\n'
                                                 + '\n'.join(existing[:6]) + ('\n…' if len(existing) > 6 else ''),
                                                 ('Replace', 'Cancel'), 1) != 0:
                return
            prepared = [(source, output, self.job(source, output)) for source, output in jobs]
        except Exception as exc:
            self.page.window.error(self.title, str(exc))
            return
        self.busy = True
        self.convert_button.setEnabled(False)
        self.log.appendPlainText(f'— {self.title}: {len(prepared)} file(s)')

        def work(context):
            lines = []
            for number, (source, output, run) in enumerate(prepared):
                context.progress(f'{self.title}: {source.name}', number * 100 / len(prepared))
                try:
                    lines.append(f'✓ {source.name} → {output.name}\n    {run() or "Saved and verified."}')
                except Exception as exc:
                    lines.append(f'✕ {source.name}: {exc}')
            return lines

        def done(lines):
            for line in lines:
                self.log.appendPlainText(line)
            failures = sum(line.startswith('✕') for line in lines)
            self.page.window.toast(f'{self.title}: {len(lines) - failures} converted' +
                                   (f', {failures} failed' if failures else ''), 'warning' if failures else 'success')

        def finished():
            self.busy = False
            self.convert_button.setEnabled(True)
            self.page.window.show_task(None)
        run_task(work, done=done, failed=lambda exc: self.page.window.error(self.title, str(exc)), finished=finished,
                 progress=lambda message, percent: self.page.window.show_task(message, percent))


class ImageTab(ConverterTab):
    title = 'Images & Textures'
    description = ('Convert between TM2 textures (KOC II or Red/Green layout) and common image formats. A template TM2 '
                   'keeps the original texture’s format, size and palette layout when importing an image.')
    input_filter = 'Images and textures (*.tm2 *.png *.jpg *.jpeg *.bmp *.tga *.tif *.tiff *.webp *.gif *.ico *.bin);;All files (*.*)'

    def __init__(self, page):
        from koctool.conversion.image_conversion import IMAGE_FORMATS
        self.formats = IMAGE_FORMATS
        super().__init__(page)

    def build_options(self, form):
        self.picture = QSpinBox()
        self.picture.setRange(1, 1)
        self.picture.setToolTip('Which picture of a multi-picture texture to export or replace')
        form.addRow('Picture', self.picture)
        self.template = QLineEdit()
        self.template.setPlaceholderText('Optional: original TM2 to match')
        row = QHBoxLayout()
        row.addWidget(self.template, 1)
        row.addWidget(button('Browse…', 'folder-open', clicked=self._template))
        form.addRow('Template', row)

    def _template(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Template Texture', '', 'TM2 textures (*.tm2 *.bin);;All files (*.*)')
        if path:
            self.template.setText(path)

    def extension(self):
        return '.tm2' if self.target.currentData() in ('koc1', 'koc2') else super().extension()

    def inspect(self, path):
        from koctool.conversion.image_conversion import texture_source_info
        try:
            info = texture_source_info(path.read_bytes())
            return f'{self.formats[info["format"]]} · {info["pictures"]} picture(s)'
        except (OSError, ValueError):
            from PIL import Image
            with Image.open(path) as image:
                return f'{image.format} · {image.width}×{image.height}'

    def inputs_changed(self):
        from koctool.conversion.image_conversion import texture_source_info
        counts = [1]
        for path in self.paths():
            try:
                counts.append(texture_source_info(path.read_bytes())['pictures'])
            except Exception:
                pass
        self.picture.setRange(1, max(counts))

    def job(self, source, output):
        from koctool.conversion.image_conversion import convert_image_file
        target, picture = self.target.currentData(), self.picture.value() - 1
        template = self.template.text().strip() or None
        return lambda: convert_image_file(source, output, target, template=template, picture_index=picture) and None


class ModelTab(ConverterTab):
    title = 'Models'
    description = ('Convert MDL models between KOC II and Red/Green, or to OBJ/FBX for editing in Blender. OBJ/FBX '
                   'back to MDL uses a template MDL for the native layout.')
    input_filter = 'Models (*.mdl *.obj *.fbx);;All files (*.*)'

    def __init__(self, page):
        from koctool.model.model_exchange import MODEL_TARGETS
        self.formats = MODEL_TARGETS
        super().__init__(page)

    def build_options(self, form):
        self.template = QLineEdit()
        self.template.setPlaceholderText('Required for OBJ/FBX → MDL: the original MDL')
        row = QHBoxLayout()
        row.addWidget(self.template, 1)
        row.addWidget(button('Browse…', 'folder-open', clicked=self._template))
        form.addRow('Template', row)

    def _template(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Template Model', '', 'Models (*.mdl);;All files (*.*)')
        if path:
            self.template.setText(path)

    def extension(self):
        return '.mdl' if self.target.currentData() in ('koc1', 'koc2') else super().extension()

    def inspect(self, path):
        if path.suffix.lower() == '.mdl':
            from koctool.codecs.koc_assets import parse_model
            info = parse_model(path.read_bytes())
            return f'{self.formats[info.format]} · {info.vertex_count:,} vertices · {info.packet_count} packets'
        return path.suffix.upper().lstrip('.')

    def job(self, source, output):
        from koctool.model.model_exchange import convert_mesh_file
        target = self.target.currentData()
        template = self.template.text().strip() or None
        return lambda: convert_mesh_file(source, output, target, template=template) and None


class AudioTab(ConverterTab):
    title = 'Audio'
    description = 'Convert between WAV, MP3, CRI ADX, Sony VAG and headerless PSX ADPCM (KOC sound archives).'
    formats = {'wav': 'WAV', 'mp3': 'MP3', 'adx': 'ADX', 'vag': 'VAG', 'adpcm': 'Headerless ADPCM'}
    input_filter = 'Audio (*.wav *.mp3 *.flac *.ogg *.adx *.vag *.adpcm *.bin);;All files (*.*)'

    def build_options(self, form):
        self.source = QComboBox()
        self.source.addItem('Auto detect', 'auto')
        for key, name in self.formats.items():
            self.source.addItem(name, key)
        self.rate = QComboBox()
        self.rate.setEditable(True)
        self.rate.addItems(['Keep source', '8000', '11025', '16000', '22050', '24000', '32000', '44100', '48000'])
        self.channels = QComboBox()
        self.channels.addItems(['Keep source', 'Mono', 'Stereo'])
        self.raw_rate = QComboBox()
        self.raw_rate.setEditable(True)
        self.raw_rate.addItems(['22050', '32000', '44100', '48000'])
        self.raw_rate.setCurrentText('48000')
        self.raw_rate.setToolTip('Sample rate of headerless ADPCM input (the KOC ACTU archives use 48000)')
        self.bitrate = QComboBox()
        self.bitrate.addItems(['64', '96', '128', '160', '192', '224', '256', '320'])
        self.bitrate.setCurrentText('192')
        self.loop = QCheckBox('Loop ADPCM / VAG')
        form.addRow('Input format', self.source)
        form.addRow('Sample rate (Hz)', self.rate)
        form.addRow('Channels', self.channels)
        form.addRow('Raw input rate (Hz)', self.raw_rate)
        form.addRow('MP3 bitrate (kbps)', self.bitrate)
        form.addRow('', self.loop)
        self.target_changed()

    def target_changed(self):
        mono = self.target.currentData() in ('vag', 'adpcm')
        if mono:
            self.channels.setCurrentText('Mono')
        self.channels.setEnabled(not mono)
        self.bitrate.setEnabled(self.target.currentData() == 'mp3')
        self.loop.setEnabled(mono)

    def inspect(self, path):
        from koctool.conversion.audio_conversion import probe_audio
        info = probe_audio(path, 'auto', int(self.raw_rate.currentText() or 44100))
        return f'{info.format.upper()} · {info.sample_rate:,} Hz · {info.channels} ch · {info.samples / max(1, info.sample_rate):.2f} s'

    def job(self, source, output):
        from koctool.conversion.audio_conversion import convert_audio_file
        target = self.target.currentData()
        rate = None if self.rate.currentText() == 'Keep source' else int(self.rate.currentText())
        channels = {'Keep source': None, 'Mono': 1, 'Stereo': 2}[self.channels.currentText()]
        options = dict(source_format=self.source.currentData(), sample_rate=rate, channels=channels,
                       raw_rate=int(self.raw_rate.currentText()), bitrate=int(self.bitrate.currentText()),
                       loop=self.loop.isChecked())

        def run():
            result = convert_audio_file(source, output, target, **options)
            return f'{result.sample_rate:,} Hz · {result.channels} channel(s) · {result.samples:,} samples'
        return run


class AnimationTab(ConverterTab):
    title = 'Animations'
    description = ('Convert an individual animation stream between KOC Red, Green and KOC II. A complete move also '
                   'needs its gameplay instructions — use the KOC Porter to port whole moves.')
    input_filter = 'Animation streams (*.mvs *.mot *.bin *.comp);;All files (*.*)'

    def __init__(self, page):
        from koctool.conversion.animation_conversion import ANIMATION_FORMATS
        self.formats = ANIMATION_FORMATS
        super().__init__(page)
        self.target.setCurrentIndex(list(self.formats).index('koc2'))

    def build_options(self, form):
        from koctool.conversion.animation_conversion import ANIMATION_FORMATS
        self.source = QComboBox()
        for key, name in ANIMATION_FORMATS.items():
            self.source.addItem(name, key)
        self.source.setCurrentIndex(list(ANIMATION_FORMATS).index('green'))
        form.addRow('Source game', self.source)

    def extension(self):
        return '.mvs'

    def job(self, source, output):
        from koctool.conversion.animation_conversion import convert_animation_file
        incoming, target = self.source.currentData(), self.target.currentData()

        def run():
            info = convert_animation_file(source, output, incoming, target)
            return (f'{info.tracks} tracks · {info.frames} frames · {info.decoded_bytes:,} decoded bytes · '
                    f'{info.changed_events} converted events')
        return run


class VideoTab(ConverterTab):
    title = 'Video (PSS)'
    description = ('Mux an MPEG-2 video (.m2v) with optional Sony audio (.ss2/.ads) into a PlayStation Stream, or '
                   'export the video stream of a .pss file. Muxed streams are verified byte for byte.')
    formats = {'mux': 'Mux .m2v (+ audio) → .pss', 'm2v': 'Export .pss video → .m2v'}
    input_filter = 'Video (*.m2v *.pss);;All files (*.*)'
    multiple = False

    def build_options(self, form):
        self.audio = QLineEdit()
        self.audio.setPlaceholderText('Optional .ss2 / .ads audio (found automatically next to the video)')
        row = QHBoxLayout()
        row.addWidget(self.audio, 1)
        row.addWidget(button('Browse…', 'folder-open', clicked=self._audio))
        form.addRow('Audio', row)

    def _audio(self):
        path, _ = QFileDialog.getOpenFileName(self, 'Audio Stream', '', 'Sony audio (*.ss2 *.ads);;All files (*.*)')
        if path:
            self.audio.setText(path)

    def action_text(self):
        return 'Run'

    def inputs_changed(self):
        paths = self.paths()
        if paths and not self.audio.text() and paths[0].with_suffix('.ss2').is_file():
            self.audio.setText(str(paths[0].with_suffix('.ss2')))

    def extension(self):
        return '.pss' if self.target.currentData() == 'mux' else '.m2v'

    def output_for(self, source):
        folder = Path(self.output.text()) if self.output.text().strip() else source.parent
        return folder / (f'{source.stem}.muxed.pss' if self.target.currentData() == 'mux' else f'{source.stem}.m2v')

    def job(self, source, output):
        if self.target.currentData() == 'm2v':
            from koctool.codecs.pss import export_pss_video_m2v
            return lambda: f'{export_pss_video_m2v(source.read_bytes(), str(output)):,} bytes of video'
        from koctool.codecs.pss_mux import mux_pss
        audio = Path(self.audio.text().strip()) if self.audio.text().strip() else None
        if audio is not None and not audio.is_file():
            raise ValueError('Choose a valid SS2/ADS file, or leave audio blank for video only.')

        def run():
            result = mux_pss(source, audio, output, overwrite=True)
            text = f'{result.pictures:,} pictures · video {result.video_duration:.3f} s'
            if result.audio_duration is not None:
                text += f' · audio {result.audio_duration:.3f} s'
            return text
        return run


class CompressionTab(ConverterTab):
    title = 'Compression'
    description = ('Spike LZSS, the compression used inside KOC archives (.comp). Compressed output is decoded again '
                   'and compared with the input before it is saved.')
    formats = {'compress': 'Compress → .comp', 'decompress': 'Decompress .comp'}
    input_filter = 'All files (*.*)'

    def extension(self):
        return '.comp' if self.target.currentData() == 'compress' else '.bin'

    def output_for(self, source):
        folder = Path(self.output.text()) if self.output.text().strip() else source.parent
        if self.target.currentData() == 'compress':
            return folder / (source.name + '.comp')
        name = source.name[:-5] if source.name.lower().endswith('.comp') else source.stem + '.bin'
        output = folder / name
        return output if output.resolve() != source.resolve() else folder / (source.stem + '.decompressed.bin')

    def inspect(self, path):
        size = path.stat().st_size
        if self.target.currentData() == 'decompress' or path.suffix.lower() == '.comp':
            from koctool.codecs.LZSS import inspect_comp
            try:
                unpacked, end = inspect_comp(path.read_bytes())
                return f'{size:,} bytes · decodes to {unpacked:,}'
            except Exception:
                pass
        return f'{size:,} bytes'

    def job(self, source, output):
        from koctool.codecs.LZSS import compress_bytes, decompress_comp
        compress = self.target.currentData() == 'compress'

        def run():
            data = source.read_bytes()
            if compress:
                packed = compress_bytes(data, 0)
                if decompress_comp(packed) != data:
                    raise ValueError('Compression did not round-trip; nothing was written.')
                output.write_bytes(packed)
                return f'{len(data):,} → {len(packed):,} bytes ({len(packed) * 100 / max(1, len(data)):.1f}%)'
            unpacked = decompress_comp(data)
            output.write_bytes(unpacked)
            return f'{len(data):,} → {len(unpacked):,} bytes'
        return run


class ConvertersPage(Page):
    title = 'Converters'
    TABS = (('image', ImageTab), ('model', ModelTab), ('audio', AudioTab), ('animation', AnimationTab),
            ('video', VideoTab), ('compression', CompressionTab))

    def __init__(self, window):
        super().__init__(window)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 10, 20, 16)
        self.tabs = QTabWidget()
        self.tab_index = {}
        for key, cls in self.TABS:
            tab = cls(self)
            self.tab_index[key] = self.tabs.addTab(tab, tab.title.replace('&', '&&'))
        layout.addWidget(self.tabs)
        from koctool.codecs import native_codec
        if getattr(native_codec, 'LIBRARY', None) is None:
            warning = label('The native codec library could not be loaded; compression and ADPCM run 100–300× '
                            'slower in pure Python.', 'warning', wrap=True)
            layout.insertWidget(0, warning)

    def on_show(self, kind=None, path=None, **kwargs):
        if kind in self.tab_index:
            self.tabs.setCurrentIndex(self.tab_index[kind])
        if path:
            self.tabs.currentWidget().add_inputs([str(path)])
