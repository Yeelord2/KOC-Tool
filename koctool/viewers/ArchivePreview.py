"""Selection-driven, read-only archive previews. Workers never access Tk."""
from koctool.archive.file_ids import format_file_id

from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
import io
import threading
import tkinter as tk
from tkinter import ttk

from PIL import Image

from koctool.codecs.LZSS import inspect_comp, decompress_comp
from koctool.archive.file_types import text_strings, AssetType
from koctool.archive.catalog import classify
from koctool.ui.texture_display import TextureCanvas
from koctool.ui.palette import PaletteGrid
from koctool.ui.audio_playback import playback_lock, claim_playback, release_playback


class Tooltip:
    def __init__(self, widget, text):
        self.widget, self.text, self.tip, self.timer = widget, text, None, None
        widget.bind('<Enter>', self.enter, add='+')
        widget.bind('<Leave>', self.hide, add='+')
        widget.bind('<Unmap>', self.hide, add='+')
        widget.bind('<ButtonPress>', self.hide, add='+')
        widget.bind('<Destroy>', self.hide, add='+')

    def enter(self, _event=None):
        self.hide()
        self.timer = self.widget.after(650, self.show)

    def show(self):
        self.timer = None
        # A tab switch can hide or move the control while its timer is pending.
        # Only show help for the visible widget still under the pointer.
        try:
            if not self.widget.winfo_viewable():return
            hovered = self.widget.winfo_containing(*self.widget.winfo_pointerxy())
            while hovered is not None and hovered is not self.widget: hovered = hovered.master
            if hovered is None:return
        except tk.TclError:return
        self.tip = tk.Toplevel(self.widget)
        self.tip.overrideredirect(True)
        self.tip.geometry(f'+{self.widget.winfo_rootx()}+{self.widget.winfo_rooty() + self.widget.winfo_height() + 3}')
        ttk.Label(self.tip, text=self.text, padding=5, relief='solid', wraplength=280).pack()

    def hide(self, _event=None):
        if self.timer:
            self.widget.after_cancel(self.timer)
            self.timer = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


def icon_button(parent, symbol, title, command):
    button = ttk.Button(parent, text=symbol, width=3, command=command)
    Tooltip(button, title)
    return button


def preview_payload(raw, block_size, allocation, compressed):
    if allocation < 0 or block_size < 0 or len(raw) < block_size:
        raise ValueError('Entry storage is truncated or has invalid sizes.')
    raw = raw[:block_size]
    if compressed:
        size, _ = inspect_comp(raw)
        if size > allocation:
            raise ValueError('Entry expands beyond its declared allocation.')
        if size > 128 * 1024 * 1024:
            raise ValueError('Entry is too large for an in-memory preview (128 MiB limit).')
        return decompress_comp(raw)
    if allocation > len(raw):
        raise ValueError('Entry exceeds its stored block.')
    if allocation > 128 * 1024 * 1024:
        raise ValueError('Entry is too large for an in-memory preview (128 MiB limit).')
    return raw[:allocation]


def decode_pictures(data, info):
    if info.format == 'cmp1':
        from koctool.codecs.cmp1 import pictures
        return pictures(data)
    if info.format == 'palette':
        from koctool.codecs.palette import palette_picture
        return [palette_picture(data)]
    if info.family == 'image':
        with Image.open(io.BytesIO(data)) as original:
            original.seek(0)
            palette = []
            if original.mode == 'P':
                pal = Image.new('P', (256, 1))
                pal.putpalette(original.getpalette('RGBA'), rawmode='RGBA')
                pal.putdata(range(256))
                pal.info.update(original.info)
                palette = list(pal.convert('RGBA').getdata())
            return [dict(pil_image=original.convert('RGBA'), palette=palette)]
    import koctool.codecs.tm2 as tm2
    if info.format == 'piw':
        from koctool.codecs.piw import read_piw_bytes
        pictures = read_piw_bytes(data)
    elif info.format == 'koc1':
        pictures = tm2.read_koc_bin_bytes(data)
    else:
        pictures = tm2.read_tim2_bytes(data)
    if not pictures:
        raise ValueError('No supported pictures found.')
    return pictures


def prepare_preview(raw, block_size, allocation, compressed, alignment, raw_audio=False, known_type=None,
                    texture_context=None, preferred=(), related=None, cancelled=None, model_entry=None, motion_source=None):
    data = preview_payload(raw, block_size, allocation, compressed)
    info = classify(data, alignment=alignment)
    if info.family == 'binary' and known_type and known_type.family in ('soundbank', 'animation', 'audio'):
        info = known_type
    if known_type and known_type.format == 'motion-bundle' and info.family in ('binary', 'text'):
        # Red/Green bundles are identified by their archive slot (catalog.py).
        info = known_type
    if raw_audio and info.family == 'binary':
        from koctool.codecs.soundbank import valid_adpcm
        if valid_adpcm(data, skip=16):
            from koctool.codecs.audio_preview import HEADERLESS_ADPCM_RATE
            info = AssetType('.adpcm', 'audio', 'adpcm', f'Headerless ADPCM (preview assumes {HEADERLESS_ADPCM_RATE} Hz)')
    result = dict(info=info, size=len(data))
    if info.family == 'model':
        from koctool.viewers.ModelViewer import prepare_preview_scene
        result['scene'] = prepare_preview_scene(data)
        scene = result['scene']
        materials = None
        if texture_context is not None:
            from koctool.model.materials import model_materials
            from koctool.model.auto_textures import find_candidate
            materials = model_materials(data, scene['blocks'])
            if materials:
                scene['automatic_result'] = find_candidate(materials, texture_context, related,
                    cancelled or threading.Event(), preferred, model_entry, use_selected=False)
        if 'prepared_part_names' not in scene and scene.get('chunks') is not None:
            # Name the layers like the classic viewer (Face / scalp, Hair / headwear, … Blood, Glasses).
            try:
                from koctool.model.materials import model_materials
                from koctool.model.part_names import model_part_names
                if materials is None:
                    materials = model_materials(data, scene['blocks'])
                scene['prepared_part_names'] = model_part_names(materials, scene['blocks'], scene['chunks'],
                                                                scene['geometry_cache'], model_entry)
            except Exception:
                pass
    elif info.family in ('texture', 'image'):
        result['pictures'] = decode_pictures(data, info)
        result['data'] = data
    elif info.text:
        result['strings'] = text_strings(data, info.text)
    elif info.family == 'animation' and info.format == 'motion-bundle':
        from koctool.codecs.motion import parse_motion
        from koctool.codecs.motion_bundle import split
        clips = split(data)
        result['data'] = data
        result['clips'] = [(index, parse_motion(clip, legacy=True).last_frame + 1) for index, clip in enumerate(clips)]
        result['metadata'] = (f'Motion bundle: {len(clips):,} clips\n'
                              f'Clip 0: {result["clips"][0][1]:,} frames\nInner LZSS streams validated')
        if motion_source is not None:
            try:result['motion_preview'] = motion_source.prepare(clips[0],cancelled or threading.Event())
            except (ValueError,OSError) as exc:result['metadata'] += '\nAnimation preview: '+str(exc)
        else:result['metadata'] += '\nOpen a game ISO project to preview this animation on a wrestler.'
    elif info.family == 'animation':
        from koctool.codecs.motion import parse_motion
        motion = parse_motion(data)
        result['data'] = data
        result['metadata'] = f'Motion: {motion.last_frame + 1:,} frames\n{len(motion.frames):,} keyframes\nInner LZSS stream validated'
        if motion_source is not None:
            try:result['motion_preview'] = motion_source.prepare(data,cancelled or threading.Event())
            except (ValueError,OSError) as exc:result['metadata'] += '\nAnimation preview: '+str(exc)
        else:result['metadata'] += '\nOpen a game ISO project to preview this animation on a wrestler.'
    elif info.family == 'audio':
        from koctool.conversion.audio_conversion import AudioInfo
        from koctool.codecs.audio_preview import decode_audio_bytes, waveform_peaks
        pcm,rate=decode_audio_bytes(data,info.format,cancelled)
        result['pcm'],result['audio']=pcm,AudioInfo(info.format,rate,pcm.shape[1],len(pcm))
        result['peaks'] = waveform_peaks(result['pcm'])
    elif info.format == 'part-map':
        from koctool.codecs.part_map import parse_part_map
        result['part_map'] = parse_part_map(data)
        result['data'] = data
    elif info.family == 'video':
        import av
        with av.open(io.BytesIO(data)) as container:
            stream = next(iter(container.streams.video), None)
            if stream is None:
                raise ValueError('No video stream found.')
            frame = next(container.decode(stream), None)
            if frame is None:
                raise ValueError('No video frames found.')
            result['poster'] = frame.to_image()
            result['video_detail'] = f'{stream.width} × {stream.height} | {float(stream.average_rate or 0):g} fps'
    else:
        result['data'] = data
    return result


class PCMTransport:
    """Own one stream, with at most one audible preview across all windows."""
    def __init__(self, pcm, rate):
        self.pcm, self.rate = pcm, rate
        self.cursor, self.playing, self.volume, self.stream = 0, False, 0.7, None
        self.lock = threading.Lock()

    def callback(self, output, frames, _time, _status):
        import numpy as np
        output.fill(0)
        with self.lock:
            if not self.playing:
                return
            end = min(self.cursor + frames, len(self.pcm))
            count = end - self.cursor
            np.multiply(self.pcm[self.cursor:end], self.volume / 32768.0, out=output[:count], casting='unsafe')
            self.cursor = end
            if end == len(self.pcm):
                self.playing = False

    def play_pause(self):
        with playback_lock:
            with self.lock:
                if self.playing:
                    self.playing = False
                    return
            claim_playback(self)
            try:
                if self.stream is None:
                    import sounddevice as sd
                    stream = sd.OutputStream(samplerate=self.rate, channels=self.pcm.shape[1], dtype='float32', callback=self.callback)
                    try:
                        stream.start()
                    except Exception:
                        stream.close()
                        raise
                    self.stream = stream
                with self.lock:
                    if self.cursor == len(self.pcm):
                        self.cursor = 0
                    self.playing = True
            except Exception:
                release_playback(self)
                raise

    def seek(self, seconds):
        with self.lock:
            self.cursor = max(0, min(len(self.pcm), int(float(seconds) * self.rate)))

    def stop(self):
        with playback_lock:
            with self.lock:
                self.playing, self.cursor = False, 0
            if self.stream:
                self.stream.close()
                self.stream = None
            release_playback(self)


class ArchivePreview(ttk.Frame):
    def __init__(self, parent, open_viewer=None, motion_source=None):
        super().__init__(parent, padding=(8, 4), width=340)
        self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='koc-preview')
        self.future, self.timer, self.closed = None, None, False
        self.transport, self.model, self.photo, self.result = None, None, None, None
        self.generation = 0
        self.motion_source = motion_source
        self.motion_player = None
        self.open_viewer = open_viewer or (lambda: None)
        self.cache = OrderedDict()
        self.cache_bytes = 0
        self.selection_key = None
        self.view_kind = None
        self.selected_entry = None
        self.prepare_cancel = threading.Event()
        self.texture_surface = None
        self.archive_texture_sources = []
        self.related_texture_factory = None
        self.ignore_ps2_transparency_var = tk.BooleanVar(self, True)
        self.ignore_all_transparency_var = tk.BooleanVar(self, False)
        self.name_var = tk.StringVar(self, 'Preview')
        self.detail_var = tk.StringVar(self)
        header = ttk.Frame(self)
        header.pack(fill='x')
        self.name_label = ttk.Label(header, textvariable=self.name_var, anchor='w', wraplength=280)
        self.name_label.pack(side='left', fill='x', expand=True)
        self.open_button = icon_button(header, '\u2197', 'Open in separate viewer', open_viewer or (lambda: None))
        self.open_button.pack(side='right')
        self.detail_label = ttk.Label(self, textvariable=self.detail_var, wraplength=300, anchor='w')
        self.detail_label.pack(fill='x', pady=(3, 6))
        ttk.Separator(self).pack(fill='x')
        self.body = ttk.Frame(self)
        self.body.pack(fill='both', expand=True, pady=(6, 0))
        self.bind('<Configure>', self._resize_labels)
        self.clear()

    @property
    def archive_texture_sources(self):
        return self._archive_texture_sources

    @archive_texture_sources.setter
    def archive_texture_sources(self, entries):
        from koctool.model.texture_catalog import TextureSourceIndex
        self._archive_texture_sources = list(entries)
        self.texture_source_index = TextureSourceIndex(self._archive_texture_sources)
        self.cache.clear()
        self.cache_bytes = 0
        self.selection_key = None

    def _resize_labels(self, _event=None):
        width = max(120, self.winfo_width() - 25)
        self.name_label.configure(wraplength=max(90, width - 40))
        self.detail_label.configure(wraplength=width)

    def destroy(self):
        self.close()
        super().destroy()

    def _cancel_pending(self):
        self.generation += 1
        self.prepare_cancel.set()
        self.prepare_cancel = threading.Event()
        if self.timer:
            self.after_cancel(self.timer)
            self.timer = None
        if self.future:
            self.future.cancel()
            self.future = None
        self.result = None
        self.open_button.state(['disabled'])

    def _clear_body(self):
        if self.motion_player:
            self.motion_player.close();self.motion_player=None
        if self.transport:
            self.transport.stop()
            self.transport = None
        if self.texture_surface:
            self.texture_surface.close()
            self.texture_surface = None
        if self.model:
            self.model.dispose()
        for child in self.body.winfo_children():
            child.destroy()
        if self.model:
            # Release Tcl variables on the UI thread, before a worker can
            # collect the renderer's widget/controller reference cycle.
            self.model.status_var = None
            self.model.wireframe_var = None
            self.model.view_widget.viewer = None
            self.model.root = None
        self.model, self.photo, self.result = None, None, None
        self.view_kind = None
        self.pictures = []

    def _reset(self):
        self._cancel_pending()
        self._clear_body()
        self.selection_key = None
        self.open_button.state(['disabled'])

    def clear(self, message='No file selected'):
        self._reset()
        self.name_var.set('Preview')
        self.detail_var.set('')
        self._message(message)

    def _message(self, text):
        label = ttk.Label(self.body, text=text, anchor='nw', justify='left', wraplength=280)
        label.pack(fill='both', expand=True)
        label.bind('<Configure>', lambda e: label.configure(wraplength=max(100, e.width - 8)))

    def select(self, entry, alignment=128, raw_audio=False):
        key = self._entry_key(entry, alignment, raw_audio)
        if key == self.selection_key:
            return
        self._cancel_pending()
        if self.motion_player:self.motion_player.pause()
        if self.transport:
            self.transport.stop()
        if self.model:
            self.model._cancel_auto_texture()
        self.selection_key = key
        self.selected_entry = entry
        name = entry.filename or f'file{format_file_id(entry.index)}{entry.ext}'
        self.name_var.set(name + (' (Replacement)' if getattr(entry, 'modified', False) else ''))
        self.detail_var.set('Loading...')
        if key in self.cache:
            self.result = self.cache[key][0]
            self.cache.move_to_end(key)
            self._display(self.result)
            return
        args = (entry.data, entry.block_size, entry.uncomp_size, bool(entry.comp_flag), alignment, raw_audio,
                getattr(entry, 'asset_type', None),
                self.texture_source_index if not self.model or self.model.texture_auto.get() else None,
                (getattr(entry, 'texture_source_index', None),) + getattr(entry, 'texture_source_indices', ()),
                self.related_texture_factory() if self.related_texture_factory else None, self.prepare_cancel, entry, self.motion_source() if self.motion_source else None)
        generation = self.generation
        self.timer = self.after(70, lambda: self._start(args, generation))

    def _entry_key(self, entry, alignment, raw_audio):
        return (entry.data, entry.block_size, entry.uncomp_size, bool(entry.comp_flag), alignment, raw_audio,
                entry.index, getattr(entry, 'modified', False), entry.filename, entry.ext)

    def cached_result(self, entry, alignment=128, raw_audio=False):
        key = self._entry_key(entry, alignment, raw_audio)
        if key == self.selection_key and self.result:
            return self.result
        cached = self.cache.get(key)
        return cached[0] if cached else None

    def _remember(self, result):
        if result.get('motion_preview') is not None:return
        cost = result['size'] + len(self.selection_key[0])
        if 'pcm' in result:
            cost += result['pcm'].nbytes + result['peaks'].nbytes
        for picture in result.get('pictures', []):
            cost += picture['pil_image'].width * picture['pil_image'].height * 4
        if 'poster' in result:
            cost += result['poster'].width * result['poster'].height * 4
        for geometry in result.get('scene', {}).get('geometry_cache', {}).values():
            cost += sum(getattr(v, 'nbytes', len(v) * 96) for v in geometry.values())
        automatic = result.get('scene', {}).get('automatic_result')
        if automatic:
            cost += sum(p[1].width*p[1].height*4 for p in automatic[0])
        if cost > (64 if 'pcm' in result else 32) * 1024 * 1024:
            return
        previous = self.cache.pop(self.selection_key, None)
        if previous:
            self.cache_bytes -= previous[1]
        self.cache[self.selection_key] = result, cost
        self.cache_bytes += cost
        while len(self.cache) > 12 or self.cache_bytes > 64 * 1024 * 1024:
            _, (_, removed) = self.cache.popitem(last=False)
            self.cache_bytes -= removed

    def _start(self, args, generation):
        self.timer = None
        if self.closed or generation != self.generation:
            return
        self.future = self.executor.submit(prepare_preview, *args)
        self.timer = self.after(16, lambda: self._poll(generation))

    def _poll(self, generation):
        self.timer = None
        if self.closed or generation != self.generation:
            return
        if not self.future.done():
            self.timer = self.after(16, lambda: self._poll(generation))
            return
        future, self.future = self.future, None
        try:
            self.result = future.result()
            self._remember(self.result)
            self._display(self.result)
        except Exception as exc:
            self._clear_body()
            self.detail_var.set('Preview unavailable')
            self._message(str(exc))

    def _display(self, result):
        kind = 'motion' if result.get('motion_preview') is not None else 'model' if 'scene' in result else 'pictures' if 'pictures' in result else 'other'
        reuse = kind == self.view_kind and kind in ('model', 'pictures', 'motion')
        if not reuse:
            self._clear_body()
        self.view_kind, self.result = kind, result
        info = result['info']
        description = info.description or info.extension
        if info.text:
            description = {'A': 'Pointer-based text', 'B': 'Pointer-based text', 'C': 'Pointer-based text',
                           'fixed': 'Fixed-slot text', 'records': 'Name records', 'headered': 'Character list',
                           'nul': 'NUL-separated text', 'plain': 'Plain text'}.get(info.format, 'Text')
            description += f" | {len(result['strings']):,} entries"
        self.detail_var.set(f"{description} | {result['size']:,} bytes")
        self.open_button.state(['!disabled'])
        if kind == 'motion':
            from koctool.viewers.archive_motion_preview import ArchiveMotionPlayer
            if not reuse:self.motion_player=ArchiveMotionPlayer(self.body)
            self.motion_player.load(result['motion_preview'])
        elif 'scene' in result:
            from koctool.viewers.ModelViewer import ModelViewerGUI
            if not reuse:
                self.model = ModelViewerGUI(self.body, embedded=True)
            self.model.current_archive_file = self.selected_entry
            self.model.set_archive_textures(self.archive_texture_sources, self.related_texture_factory,
                context=self.texture_source_index, auto=False)
            self.model.load_preview_scene(result['scene'])
        elif 'pictures' in result:
            if reuse:
                self.pictures = result['pictures']
                self.picture_selector.configure(values=[f'Picture {i+1}' for i in range(len(self.pictures))])
                self.picture_selector.current(0)
                self._picture_changed()
            else:
                self._images(result['pictures'])
        elif 'strings' in result:
            self._text(result['strings'])
        elif 'pcm' in result:
            self._audio(result['pcm'], result['audio'], result['peaks'])
        elif 'poster' in result:
            self._video(result)
        else:
            if 'metadata' in result:
                ttk.Label(self.body, text=result['metadata'], wraplength=280).pack(fill='x', pady=(0, 6))
            if info.family == 'soundbank':
                self._message('Sound bank: individual sample playback is not available.')
            elif info.family == 'video':
                self._message('Video playback is available in the separate viewer.')
            else:
                from koctool.viewers.HexViewer import HexEditor
                self.hex_preview = HexEditor(self.body, result['data'], readonly=True, compact=True)
                self.hex_preview.pack(fill='both', expand=True)

    def _video(self, result):
        ttk.Label(self.body, text=result['video_detail']).pack(fill='x')
        canvas = tk.Canvas(self.body, width=1, height=1, bg='#181818', highlightthickness=0)
        canvas.pack(fill='both', expand=True, pady=6)
        self.texture_surface = TextureCanvas(canvas)
        poster = result['poster']
        def draw(_event=None):
            scale = min(1, canvas.winfo_width() / poster.width, canvas.winfo_height() / poster.height)
            self.texture_surface.draw(poster, max(.01, scale))
        canvas.bind('<Configure>', draw)
        ttk.Button(self.body, text='Open media player', command=self.open_viewer).pack(fill='x')

    def _text_box(self, value, monospace=False):
        frame = ttk.Frame(self.body)
        frame.pack(fill='both', expand=True)
        text = tk.Text(frame, wrap='word', width=1, height=1, relief='flat', padx=5, pady=5,
                       font=('Consolas', 9) if monospace else 'TkDefaultFont')
        scroll = ttk.Scrollbar(frame, command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y')
        text.pack(fill='both', expand=True)
        text.insert('1.0', value)
        text.configure(state='disabled')
        return text

    def _text(self, strings):
        labels = [f"Entry {i + 1} | " + s['text'][:60].replace('\n', ' ').replace('\r', ' ') for i, s in enumerate(strings)]
        self.text_selector = ttk.Combobox(self.body, values=labels, state='readonly', width=1)
        self.text_selector.pack(fill='x', pady=(0, 5))
        self.text_widget = self._text_box('')

        def selected(_event=None):
            index = self.text_selector.current()
            self.text_widget.configure(state='normal')
            self.text_widget.delete('1.0', 'end')
            if 0 <= index < len(strings):
                self.text_widget.insert('1.0', strings[index]['text'])
            self.text_widget.configure(state='disabled')
        self.text_selector.bind('<<ComboboxSelected>>', selected)
        if labels:
            self.text_selector.current(0)
            selected()

    def _images(self, pictures):
        self.pictures = pictures
        toolbar = ttk.Frame(self.body)
        toolbar.pack(fill='x')
        self.picture_selector = ttk.Combobox(toolbar, state='readonly', width=1,
                                              values=[f'Picture {i + 1}' for i in range(len(pictures))])
        self.picture_selector.pack(side='left', fill='x', expand=True)
        self.picture_selector.current(0)
        self.picture_selector.bind('<<ComboboxSelected>>', self._picture_changed)
        self.zoom = ttk.Combobox(toolbar, state='readonly', width=6,
                                  values=['10%', '25%', '50%', '75%', '100%', '150%', '200%', '400%', '800%', '1000%'])
        self.zoom.set('100%')
        self.zoom.pack(side='right', padx=(5, 0))
        self.zoom.bind('<<ComboboxSelected>>', self._zoom_selected)
        self.image_info = ttk.Label(self.body, anchor='w')
        self.image_info.pack(fill='x', pady=4)
        self.ps2_transparency_check = ttk.Checkbutton(self.body, text='Ignore PS2 Transparency',
            variable=self.ignore_ps2_transparency_var, command=self._transparency_changed)
        self.ps2_transparency_check.pack(fill='x')
        self.all_transparency_check = ttk.Checkbutton(self.body, text='Ignore All Transparency',
            variable=self.ignore_all_transparency_var, command=self._transparency_changed)
        self.all_transparency_check.pack(fill='x', pady=(0, 5))
        surface = ttk.Frame(self.body)
        surface.pack(fill='both', expand=True)
        self.image_canvas = tk.Canvas(surface, width=1, height=1, background='#d8d8d8', highlightthickness=0)
        self.image_canvas.grid(row=0, column=0, sticky='nsew')
        self.texture_surface = TextureCanvas(self.image_canvas)
        vertical = ttk.Scrollbar(surface, command=self.texture_surface.yview)
        horizontal = ttk.Scrollbar(surface, orient='horizontal', command=self.texture_surface.xview)
        vertical.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        self.image_canvas.configure(xscrollcommand=horizontal.set, yscrollcommand=vertical.set)
        surface.rowconfigure(0, weight=1)
        surface.columnconfigure(0, weight=1)
        self.image_canvas.bind('<Configure>', self._draw_image)
        self.image_canvas.bind('<MouseWheel>', self._image_wheel)
        self.palette_grid = PaletteGrid(self.body, heading=True)
        self.palette_grid.pack(fill='x', pady=(5, 0))
        self._picture_changed()
        self._transparency_changed()

    def _transparency_changed(self):
        self.all_transparency_check.state(['disabled' if self.ignore_ps2_transparency_var.get() else '!disabled'])
        self.ps2_transparency_check.state(['disabled' if self.ignore_all_transparency_var.get() else '!disabled'])
        self._draw_image()

    def _image_wheel(self, event):
        self.auto_zoom = False
        pic = self.pictures[self.picture_selector.current()]['pil_image']
        percent = round(100 * min(self.image_canvas.winfo_width() / pic.width, self.image_canvas.winfo_height() / pic.height)) if self.zoom.get() == 'Fit' else int(self.zoom.get()[:-1])
        self.zoom.set(f'{max(10, min(1000, percent + (10 if event.delta > 0 else -10)))}%')
        self._draw_image()
        return 'break'

    def _zoom_selected(self, _event=None):
        self.auto_zoom = False
        self._draw_image()

    def _picture_changed(self, _event=None):
        pic = self.pictures[self.picture_selector.current()]
        width, height = pic['pil_image'].size
        self.image_info.configure(text=f"{width} x {height} | {pic.get('storage_mode', 'RGBA')}")
        self.auto_zoom = True
        self.zoom.set('100%')
        self.image_canvas.xview_moveto(0)
        self.image_canvas.yview_moveto(0)
        self._draw_image()
        self._draw_palette()

    def _draw_image(self, _event=None):
        pic = self.pictures[self.picture_selector.current()]['pil_image']
        width, height = self.image_canvas.winfo_width(), self.image_canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        oversized = pic.width > width or pic.height > height
        if self.auto_zoom:
            self.zoom.set('Fit' if oversized else '100%')
        options = ['Fit', '10%', '25%', '50%', '75%', '100%', '150%', '200%', '400%', '800%', '1000%']
        if tuple(self.zoom['values']) != tuple(options):
            self.zoom.configure(values=options)
        scale = min(1, width / pic.width, height / pic.height) if self.zoom.get() == 'Fit' else int(self.zoom.get()[:-1]) / 100
        self.texture_surface.draw(pic, scale,
                                  self.ignore_ps2_transparency_var.get(), self.ignore_all_transparency_var.get())

    def _draw_palette(self, _event=None):
        self.palette_grid.set_picture(self.pictures[self.picture_selector.current()])

    def _audio(self, pcm, info, peaks):
        self.transport = PCMTransport(pcm, info.sample_rate)
        self.duration = len(pcm) / info.sample_rate
        ttk.Label(self.body, text=f'{info.sample_rate:,} Hz | {info.channels} channel(s)', anchor='w').pack(fill='x')
        self.wave = tk.Canvas(self.body, height=130, width=1, bg='#f4f4f4', highlightthickness=0)
        self.wave.pack(fill='x', pady=12)
        self.wave.bind('<Configure>', lambda e: self._waveform(peaks, e.width))
        self.seek = ttk.Scale(self.body, from_=0, to=self.duration)
        self.seek.pack(fill='x')
        self.seeking = False
        self.seek.bind('<ButtonPress-1>', lambda e: setattr(self, 'seeking', True))
        self.seek.bind('<ButtonRelease-1>', self._seek_audio)
        self.seek.bind('<KeyRelease>', self._seek_audio)
        self.time_label = ttk.Label(self.body, anchor='w')
        self.time_label.pack(fill='x', pady=4)
        controls = ttk.Frame(self.body)
        controls.pack(fill='x')
        self.play_button = icon_button(controls, '\u25b6', 'Play / pause', self._play_audio)
        self.play_button.pack(side='left')
        icon_button(controls, '\u25a0', 'Stop', self._stop_audio).pack(side='left')
        ttk.Label(controls, text='Volume').pack(side='left', padx=(8, 4))
        volume = ttk.Scale(controls, from_=0, to=1, command=self._volume)
        volume.set(0.7)
        volume.pack(side='left', fill='x', expand=True)
        self.audio_error = ttk.Label(self.body, wraplength=280, anchor='w')
        self.audio_error.pack(fill='x', pady=6)
        self._audio_tick()

    def _waveform(self, peaks, width):
        import numpy as np
        self.wave.delete('all')
        count = max(1, width)
        indices = np.linspace(0, len(peaks), count + 1, dtype=int)
        for x, (start, end) in enumerate(zip(indices[:-1], indices[1:])):
            if end > start:
                peak = float(np.max(peaks[start:end]))
                self.wave.create_line(x, 65 - peak * 60, x, 65 + peak * 60, fill='#28736b')

    def _play_audio(self):
        try:
            self.transport.play_pause()
            self.audio_error.configure(text='')
        except Exception as exc:
            self.audio_error.configure(text=f'Audio output unavailable: {exc}')

    def _stop_audio(self):
        self.transport.stop()

    def _seek_audio(self, _event=None):
        self.transport.seek(self.seek.get())
        self.seeking = False

    def _volume(self, value):
        if self.transport:
            self.transport.volume = float(value)

    def _audio_tick(self):
        self.timer = None
        if self.closed or self.transport is None:
            return
        position = self.transport.cursor / self.transport.rate
        if not self.seeking:
            self.seek.set(position)
        def stamp(seconds):
            return f'{int(seconds) // 60}:{int(seconds) % 60:02}'
        self.time_label.configure(text=f'{stamp(position)} / {stamp(self.duration)}')
        self.play_button.configure(text='\u23f8' if self.transport.playing else '\u25b6')
        self.timer = self.after(100, self._audio_tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self._reset()
        self.name_var = self.detail_var = None
        self.ignore_ps2_transparency_var = self.ignore_all_transparency_var = None
        self.cache.clear()
        self.cache_bytes = 0
        self.executor.shutdown(wait=False, cancel_futures=True)
