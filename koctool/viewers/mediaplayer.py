#!/usr/bin/env python3
"""
King of Colosseum: Media Player (GUI)

- Uses pss.py for PSS-specific parsing and exporting.
- Uses sfd.py for SFD-specific parsing and exporting.
- Can also open standalone audio files:
    - ADX (.adx)
    - WAV (.wav)
    - VAG (.vag)
    - Headerless PSX ADPCM (.bin, .adpcm)
"""

import io
import os
import threading
import time
import wave
import traceback

import tkinter as tk
from tkinter import filedialog, Menu, messagebox, ttk

import av
import numpy as np
import sounddevice as sd
from PIL import Image, ImageTk

# Local modules (adjust paths if needed)
from koctool.codecs.pss import parse_sshd_header, build_full_audio_buffer_from_bytes, deinterleave_blocks_int16_stereo, PCM_DTYPE, export_pss_video_m2v
from koctool.codecs.sfd import parse_sofdec_filenames, export_sfd_video_m2v, export_sfd_sfa_bitstream

# Audio-only decoders
from koctool.codecs.audio_preview import decode_audio_bytes
from koctool.ui.audio_playback import playback_lock, claim_playback, release_playback


def decode_external_audio_file(path: str):
    """
    Decode an external audio file (ADX / WAV / VAG / headerless ADPCM)
    to float32 PCM suitable for mediaplayer:

        returns (pcm_f32, sample_rate, channels)

    pcm_f32 is np.float32 in [-1,1] with shape (N, C).
    """
    with open(path,'rb') as handle:return decode_external_audio_bytes(handle.read(),path)


def decode_external_audio_bytes(data,name):
    pcm,rate=decode_audio_bytes(data,os.path.splitext(name)[1].lower().lstrip('.'),raw_rate=48000)
    return pcm.astype(np.float32)/32768.0,rate,pcm.shape[1]



from koctool.ui.progress import ProgressDialog
from koctool.ui.window_layout import window_header

class PSSPlayer:
    def __init__(self, root, standalone=True, parent=None, *, modal=True):
        """
        standalone:
          - True: show File menu (for direct use via main()).
          - False: hide File menu (when embedded in another program).

        parent:
          - Parent window (Tk or Toplevel) when embedded. Used for centering only.
        """
        self.root = root
        root.withdraw()
        self.standalone = standalone
        self.parent = parent or root

        self._set_window_title(None)
        window_header(root,"Media Player")

        self.current_path      = None  # path to .pss / .sfd / audio file
        self.current_basename  = None
        self.current_pss_bytes = None  # raw file bytes (for PSS/SFD)

        # Sofdec original names (from SFD)
        self.sfd_video_name = None
        self.sfd_audio_name = None

        # Slider and loop tracking
        self.slider_dragging = False
        self._video_loop_job = None

        # Menu
        menubar = Menu(root)

        # File menu only for standalone usage
        if self.standalone:
            filemenu = Menu(menubar, tearoff=0)
            filemenu.add_command(label="Open Media / Audio...", command=self.open_file)
            menubar.add_cascade(label="File", menu=filemenu)

        toolsmenu = Menu(menubar, tearoff=0)
        toolsmenu.add_command(label="Export Video (.m2v) [PSS/SFD]", command=self.export_video)
        toolsmenu.add_command(label="Export Audio (.wav)", command=self.export_audio)
        toolsmenu.add_command(label="Export SFA (.sfa) [SFD only]", command=self.export_sfa_sfd)
        toolsmenu.add_command(label="Export SSHD Audio (.ss2) [PSS only]", command=self.export_sshd)
        menubar.add_cascade(label="Tools", menu=toolsmenu)

        root.config(menu=menubar)

        # Video canvas (640x448)
        self.canvas_width  = 640
        self.canvas_height = 448
        self.canvas = tk.Canvas(root, width=self.canvas_width,
                                height=self.canvas_height, bg='black')
        self.canvas.pack(padx=4, pady=4)

        # Progress slider (0-100, mapped to total_duration)
        self.progress = tk.DoubleVar(value=0)
        self.slider = ttk.Scale(
            root, from_=0, to=100, orient='horizontal',
            variable=self.progress, command=self.slider_seek,
            length=self.canvas_width
        )
        self.slider.pack(pady=2)

        # Slider bindings: drag + click seek
        self.slider.bind("<ButtonPress-1>", self.on_slider_press)
        self.slider.bind("<ButtonRelease-1>", self.on_slider_release)
        self.slider.bind("<Button-1>", self.on_slider_click, add="+")

        # ROW 1: playback controls (centered)
        ctrl_frame = ttk.Frame(root)
        ctrl_frame.pack(fill='x', pady=4)

        center_frame = ttk.Frame(ctrl_frame)
        center_frame.pack(pady=0)

        self.play_pause_btn = ttk.Button(center_frame, text="Play",
                                        command=self.toggle_play_pause,
                                        state='disabled')
        self.play_pause_btn.pack(side='left', padx=4)
        ttk.Button(center_frame, text="Stop", command=self.stop).pack(side='left', padx=4)
        ttk.Button(center_frame, text="−5 sec", command=lambda: self.seek_relative(-5)).pack(side='left', padx=4)
        ttk.Button(center_frame, text="+5 sec",
                  command=lambda: self.seek_relative(5)).pack(side='left', padx=4)

        # ROW 2: time label only, centered
        time_row = ttk.Frame(root)
        time_row.pack(fill='x', pady=(0, 2))

        self.time_label = ttk.Label(time_row, text="00:00 / 00:00")
        self.time_label.pack(pady=0)

        # ROW 3: info (left) and volume (right)
        bottom_row = ttk.Frame(root)
        bottom_row.pack(fill='x', pady=(0, 4))

        # Left: static info label – same place, text updated when file loads
        self.info_label = ttk.Label(
            bottom_row,
            text="Sample Rate: -                |  Bitrate: -                 |  Channels: -",
            anchor='w'
        )
        self.info_label.pack(side='left', padx=(4, 0))

        # Right: volume percentage + slider
        vol_frame = ttk.Frame(bottom_row)
        vol_frame.pack(side='right', padx=4)

        self.vol_label = ttk.Label(vol_frame, text="Volume: 100%")
        self.vol_label.pack(side='left', padx=(0, 4))

        self.vol_var = tk.DoubleVar(value=1.0)
        self.vol_scale = ttk.Scale(
            vol_frame,
            from_=0.0,
            to=1.0,
            orient='horizontal',
            variable=self.vol_var,
            command=self.on_volume_change,
            length=150,
        )
        self.vol_scale.pack(side='left')

        from koctool.ui.status_bar import StatusBar
        self.status_left_var = tk.StringVar(value="No file loaded")
        self.status_right_var = tk.StringVar(value="")
        self.status_bar = StatusBar(self.root, textvariable=self.status_left_var, rightvariable=self.status_right_var)
        self.status_bar.pack(fill=tk.X, side=tk.BOTTOM)

        # Backwards compatibility: ArchiveTool expects .status.config(text=...)
        self.status = self.status_bar.left

        # Video state
        self.frames         = []
        self.frame_index    = 0
        self.playing        = False
        self.orig_fps       = 30.0
        self.video_duration = 0.0
        self.total_duration = 0.0  # max(video, audio)

        # Audio state
        self.audio_samples    = None  # (N, C) float32 for playback
        self.audio_sr         = 48000
        self.audio_channels   = 2
        self.audio_thread     = None
        self.audio_stop_event = threading.Event()
        self.audio_lock       = threading.Lock()
        self.audio_pos        = 0.0   # float index in audio_samples
        self.volume           = 1.0   # 0.0–1.0

        # Time base for play/pause/seeking
        self.play_start_wall    = 0.0
        self.play_start_video_t = 0.0

        # Keep the player associated with its parent; archive playback is nonmodal.
        if self.parent is not self.root and isinstance(self.parent, (tk.Tk, tk.Toplevel)):
            try:
                self.root.transient(self.parent)   # stay above parent
            except Exception:
                pass
        self.center_on_parent_or_screen()
        try:
            if modal:self.root.grab_set()
        except Exception:
            pass


    def _set_window_title(self, path_or_name):
        """Set window title to include current filename (if any)."""
        base = "King of Colosseum Tool: Media Player"
        if path_or_name:
            name = os.path.basename(str(path_or_name))
            self.root.title(f"{base} - {name}")
        else:
            self.root.title(base)

    def center_on_parent_or_screen(self):
        """Use the same screen-centered placement as the other windows."""
        from koctool.ui.windows import show_centered
        show_centered(self.root)

    def on_close(self):
        """Stop playback and destroy the window."""
        try:
            self.stop()  # stops video loop and audio thread
        except Exception:
            pass
        try:
            sd.stop()    # ensure PortAudio backend is stopped
        except Exception:
            pass
        try:
            self.root.grab_release()
        except Exception:
            pass
        self.root.destroy()


    # ------------------------------
    # Volume handler
    # ------------------------------
    def on_volume_change(self, _val):
        try:
            self.volume = float(self.vol_var.get())
        except Exception:
            self.volume = 1.0

        perc = int(self.volume * 100)
        self.vol_label.config(text=f"Volume: {perc}%")

    # ------------------------------
    # Toggle play/pause button
    # ------------------------------
    def toggle_play_pause(self):
        if self.playing:
            self.pause()
        else:
            self.play()

    # ------------------------------
    # File loading (PSS + SFD + external audio)
    # ------------------------------
    def open_file(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            filetypes=[
                ("Media / Audio", "*.pss *.sfd *.adx *.wav *.vag *.bin *.adpcm"),
                ("PSS / SFD files", "*.pss *.sfd"),
                ("ADX files", "*.adx"),
                ("WAV files", "*.wav"),
                ("VAG files", "*.vag"),
                ("Headerless ADPCM", "*.bin *.adpcm"),
                ("All files", "*.*"),
            ],
            defaultextension=".pss"
        )

        if not path:
            return

        self._open_media(path)

    def load_bytes(self,data,name):
        """Open an archive/ISO preview without extracting anything to disk."""
        self._open_media(name,bytes(data))

    def _open_media(self,path,payload=None):
        self.current_path = path
        self.current_basename = os.path.splitext(os.path.basename(path))[0]

        self._stop_audio()
        self._stop_video_loop()
        self.playing = False
        self.frames.clear()
        self.frame_index = 0
        self.canvas.delete("all")
        self.progress.set(0)
        self.time_label.config(text="00:00 / 00:00")
        self.play_pause_btn.config(state='disabled')
        self.audio_samples = None
        self.audio_pos = 0.0
        self.video_duration = 0.0
        self.total_duration = 0.0

        filename = os.path.basename(path)
        self.status.config(text=filename)
        self.status_left_var.set(filename) if hasattr(self, 'status_left_var') else None
        self._set_window_title(path)
        self.root.update()

        ext = os.path.splitext(path)[1].lower()

        # --------- external audio-only file ----------
        if ext in (".adx", ".wav", ".vag", ".bin", ".adpcm"):
            # Show a progress dialog while decoding external audio
            prog = ProgressDialog(self.root, title="Loading Audio", message="Decoding audio file...")
            prog.set_progress(0)

            def worker_ext():
                try:
                    # Step 1: decode the external audio file
                    try:
                        # This can take some time for large ADX/VAG; we run it in a thread
                        pcm_f32, sr, ch = (decode_external_audio_file(path) if payload is None
                                           else decode_external_audio_bytes(payload,path))
                    except Exception as e:
                        def err_decode(err=e):
                            prog.close()
                            self._show_error("Error", f"Failed to decode audio file:\n{err}")
                        self.root.after(0, err_decode)
                        return

                    # Step 2: update player state on main thread
                    def finish_ext():
                        self.current_pss_bytes = None
                        self.sfd_video_name = None
                        self.sfd_audio_name = None

                        self.frames = []
                        self.frame_index = 0
                        self.audio_samples = pcm_f32
                        self.audio_sr = sr
                        self.audio_channels = ch

                        audio_duration = len(pcm_f32) / float(sr)
                        self.video_duration = 0.0
                        self.total_duration = audio_duration

                        bitrate = sr * ch * 16
                        kbps = bitrate // 1000
                        self.info_label.config(
                            text=f"Sample Rate: {sr} Hz  |  Bitrate: {kbps} kb/s  |  Channels: {ch}"
                        )

                        self.play_pause_btn.config(state='normal')
                        self.play_pause_btn.config(text="Play")
                        self.progress.set(0)
                        self.time_label.config(
                            text=f"00:00 / {int(audio_duration)//60:02d}:{int(audio_duration)%60:02d}"
                        )

                        prog.set_progress(100)
                        prog.close()

                        # Start playback immediately (like PSS/SFD)
                        self.play()

                    # Schedule UI update on main thread
                    self.root.after(0, finish_ext)

                except Exception as e:
                    def show_err(err=e):
                        try:
                            prog.close()
                        except Exception:
                            pass
                        self._show_error("Error", f"Failed to load audio file:\n{err}")
                    self.root.after(0, show_err)

            threading.Thread(target=worker_ext, daemon=True).start()
            return


        # --------- PSS/SFD path with progress dialog ----------
        prog = ProgressDialog(self.root, title="Loading File", message="Reading file...")
        prog.set_progress(0)

        def worker():
            try:
                try:
                    if payload is None:
                        with open(path, 'rb') as f:data = f.read()
                    else:data=payload
                except Exception as e:
                    def err_file(err=e):
                        self.status.config(text=f"Error: {err}")
                        prog.close()
                        self._show_error("Error", f"Failed to read file:\n{err}")
                    self.root.after(0, err_file)
                    return

                self.current_pss_bytes = data
                ext2 = os.path.splitext(path)[1].lower()

                self.sfd_video_name = None
                self.sfd_audio_name = None

                if ext2 == ".sfd":
                    sof = parse_sofdec_filenames(data)
                    self.sfd_video_name = sof.get("video_name")
                    self.sfd_audio_name = sof.get("audio_name")

                self.root.after(0, lambda: prog.set_progress(20))
                self.root.after(0, lambda: prog.set_text("Preparing audio..."))

                audio_duration = 0.0
                self.audio_samples = None

                if ext2 == ".pss":
                    self.root.after(0, lambda: prog.set_text("Parsing PSS audio header..."))
                    sshd = parse_sshd_header(data)
                    interleave = 0
                    if sshd:
                        self.audio_channels = sshd["channels"] or 2
                        interleave = sshd["interleave"] or 0
                        self.audio_sr = sshd["sample_rate"] or 48000
                    else:
                        self.audio_channels = 2
                        self.audio_sr = 48000

                    self.root.after(0, lambda: prog.set_progress(35))
                    self.root.after(0, lambda: prog.set_text("Extracting PSS audio stream..."))

                    try:
                        audio_bytes = build_full_audio_buffer_from_bytes(data)
                    except Exception as e:
                        audio_bytes = b""
                        self.root.after(
                            0,
                            lambda err=e: self.status.config(
                                text=f"Audio extract error: {err}"
                            )
                        )

                    self.root.after(0, lambda: prog.set_progress(50))
                    self.root.after(0, lambda: prog.set_text("Decoding PSS audio..."))

                    if audio_bytes:
                        try:
                            raw = np.frombuffer(audio_bytes, dtype=PCM_DTYPE)
                            if self.audio_channels == 2 and interleave == 0x200:
                                self.audio_samples = deinterleave_blocks_int16_stereo(
                                    raw, interleave
                                )
                            else:
                                ch = max(1, self.audio_channels)
                                if len(raw) % ch != 0:
                                    raw = raw[:len(raw) - (len(raw) % ch)]
                                raw = raw.reshape(-1, ch)
                                self.audio_samples = raw.astype(np.float32) / 32768.0
                            audio_duration = len(self.audio_samples) / float(self.audio_sr)
                        except Exception as e:
                            self.audio_samples = None
                            self.root.after(
                                0,
                                lambda err=e: self.status.config(
                                    text=f"PCM parse error: {err}"
                                )
                            )

                else:
                    self.root.after(0, lambda: prog.set_progress(35))
                    self.root.after(0, lambda: prog.set_text("Decoding SFD audio..."))

                    try:
                        container_a = av.open(io.BytesIO(data), format='mpeg')
                        audio_streams = [s for s in container_a.streams if s.type == 'audio']
                        if audio_streams:
                            a_stream = audio_streams[0]

                            self.audio_sr = int(a_stream.rate or 48000)
                            self.audio_channels = a_stream.channels or 2

                            samples = []

                            for frame in container_a.decode(audio=a_stream.index):
                                try:
                                    arr = frame.to_ndarray()
                                except Exception:
                                    continue

                                if arr is None or arr.size == 0:
                                    continue

                                if arr.ndim == 1:
                                    arr = arr.reshape(-1, 1)
                                elif arr.ndim == 2:
                                    arr = arr.T  # (C,N) -> (N,C)
                                else:
                                    arr = arr.reshape(-1, 1)

                                if arr.dtype != np.float32:
                                    arr = arr.astype(np.float32)
                                arr /= 32768.0

                                samples.append(arr)

                            if samples:
                                self.audio_samples = np.concatenate(samples, axis=0)

                                gain = 1.5
                                self.audio_samples *= gain
                                np.clip(self.audio_samples, -1.0, 1.0, out=self.audio_samples)

                                audio_duration = len(self.audio_samples) / float(self.audio_sr)
                            else:
                                self.audio_samples = None

                        container_a.close()
                    except Exception as e:
                        print("ERROR opening/handling SFD audio container:")
                        traceback.print_exc()
                        self.audio_samples = None
                        self.root.after(
                            0,
                            lambda err=e: self.status.config(
                                text=f"SFD audio decode error: {err}"
                            )
                        )

                self.root.after(0, lambda: prog.set_progress(65))
                self.root.after(0, lambda: prog.set_text("Opening video stream..."))

                try:
                    container_v = av.open(io.BytesIO(data), format='mpeg')
                except Exception as e:
                    def err_vid_open(err=e):
                        self.status.config(text=f"Video open error: {err}")
                        prog.close()
                        self._show_error("Error", f"Failed to open video:\n{err}")
                    self.root.after(0, err_vid_open)
                    return

                video_stream = next((s for s in container_v.streams if s.type == 'video'), None)
                if not video_stream:
                    container_v.close()
                    def no_vid():
                        self.status.config(text="No video stream found")
                        prog.close()
                        self._show_error("Error", "No video stream found in this file.")
                    self.root.after(0, no_vid)
                    return

                self.orig_fps = float(video_stream.average_rate) if video_stream.average_rate else 30.0

                self.root.after(0, lambda: prog.set_progress(75))
                self.root.after(0, lambda: prog.set_text("Decoding video frames..."))

                frames = []
                try:
                    for packet in container_v.demux(video_stream):
                        try:
                            for frame in packet.decode():
                                try:
                                    img = frame.to_image()
                                except Exception:
                                    traceback.print_exc()
                                    continue

                                img = img.resize(
                                    (self.canvas_width, self.canvas_height),
                                    resample=Image.BILINEAR
                                )
                                frames.append(img)
                        except Exception:
                            print("ERROR decoding packet to frames:")
                            traceback.print_exc()
                            continue

                except Exception as e:
                    container_v.close()
                    def err_decode(err=e):
                        self.status.config(text=f"Decoding video error: {err}")
                        prog.close()
                        self._show_error("Error", f"Video decode error:\n{err}")
                    self.root.after(0, err_decode)
                    return

                container_v.close()

                if not frames:
                    def no_frames():
                        self.status.config(text="No video frames decoded")
                        prog.close()
                        self._show_error("Error", "No video frames decoded.")
                    self.root.after(0, no_frames)
                    return

                def finish_success():
                    self.frames = frames
                    self.video_duration = len(self.frames) / self.orig_fps
                    self.total_duration = max(self.video_duration, audio_duration)
                    self.frame_index = 0
                    self.playing = False

                    self.play_pause_btn.config(state='normal')
                    self.play_pause_btn.config(text="Play")

                    sr = self.audio_sr
                    ch = self.audio_channels
                    bitrate = sr * ch * 16  # bits/second
                    kbps = bitrate // 1000
                    self.info_label.config(
                        text=f"Sample Rate: {sr} Hz  |  Bitrate: {kbps} kb/s  |  Channels: {ch}"
                    )

                    prog.set_progress(100)
                    prog.close()

                    self.play()

                self.root.after(0, finish_success)

            except Exception as e:
                def show_err(err=e):
                    try:
                        prog.close()
                    except Exception:
                        pass
                    self.status.config(text=f"Error: {err}")
                    traceback.print_exc()
                    self._show_error("Error", f"Failed to load file:\n{err}")
                self.root.after(0, show_err)

        threading.Thread(target=worker, daemon=True).start()

    # ------------------------------
    # Time helpers
    # ------------------------------
    def _current_video_time(self):
        return self.frame_index / self.orig_fps if self.frames else 0.0

    def _update_play_start_time(self):
        self.play_start_wall    = time.time()
        self.play_start_video_t = self._current_video_time()

    def _logical_playback_time(self):
        if not self.playing:
            return self._current_video_time()
        dt = time.time() - self.play_start_wall
        return self.play_start_video_t + dt

    # ------------------------------
    # Audio handling (sounddevice)
    # ------------------------------
    def _audio_callback(self, outdata, frames, t, status):
        if self.audio_samples is None:
            outdata.fill(0)
            return

        with self.audio_lock:
            if self.audio_stop_event.is_set():
                outdata.fill(0)
                return

        start = int(self.audio_pos)
        end   = start + frames

        if start >= len(self.audio_samples):
            outdata.fill(0)
            return

        if end > len(self.audio_samples):
            end = len(self.audio_samples)

        chunk = self.audio_samples[start:end]
        out   = np.zeros((frames, self.audio_samples.shape[1]), dtype=np.float32)
        take  = min(len(chunk), frames)
        if take > 0:
            out[:take, :] = chunk[:take, :]

        if self.volume != 1.0:
            out *= self.volume

        outdata[:] = out
        self.audio_pos += take

    def _start_audio(self):
        with playback_lock:
            self._stop_audio()
            if self.audio_samples is None:
                return

            claim_playback(self)
            self.audio_stop_event.clear()

            def run():
                try:
                    ch = self.audio_samples.shape[1] if self.audio_samples.ndim == 2 else 1
                    with sd.OutputStream(
                        samplerate=self.audio_sr,
                        channels=ch,
                        dtype='float32',
                        callback=self._audio_callback
                    ):
                        while not self.audio_stop_event.is_set():
                            sd.sleep(50)
                except Exception as e:
                    self.status.config(text=f"Audio playback error: {e}")

            self.audio_thread = threading.Thread(target=run, daemon=True)
            self.audio_thread.start()

    def _stop_audio(self):
        with playback_lock:
            self.audio_stop_event.set()
            if self.audio_thread and self.audio_thread.is_alive():
                try:
                    self.audio_thread.join(timeout=0.5)
                except Exception:
                    pass
            self.audio_thread = None
            release_playback(self)

    def _seek_audio_to_time(self, t_sec):
        if self.audio_samples is None:
            return
        with self.audio_lock:
            idx = int(t_sec * self.audio_sr)
            if idx < 0:
                idx = 0
            if idx >= len(self.audio_samples):
                idx = len(self.audio_samples) - 1
            self.audio_pos = float(idx)

    # ------------------------------
    # Video loop helpers
    # ------------------------------
    def _stop_video_loop(self):
        if self._video_loop_job is not None:
            try:
                self.root.after_cancel(self._video_loop_job)
            except Exception:
                pass
            self._video_loop_job = None

    def _start_video_loop(self):
        if self._video_loop_job is None and self.playing:
            delay = int(1000 / self.orig_fps) if self.orig_fps > 0 else 33
            self._video_loop_job = self.root.after(delay, self._video_loop)

    # ------------------------------
    # Playback controls
    # ------------------------------
    def _seek_to_time_with_restart(self, t_sec: float):
        if self.total_duration <= 0:
            t_sec = 0.0
        else:
            t_sec = max(0.0, min(self.total_duration, float(t_sec)))

        was_playing = self.playing

        self.playing = False
        self._stop_video_loop()
        self._stop_audio()

        if self.frames:
            self.frame_index = int(t_sec * self.orig_fps)
            self.frame_index = max(0, min(self.frame_index, len(self.frames) - 1))

        self._seek_audio_to_time(t_sec)
        self.play_start_video_t = t_sec
        self.play_start_wall    = time.time()

        if was_playing:
            self.play()
        else:
            self._show_frame()

    def play(self):
        if not self.frames and self.audio_samples is None:
            return
        if self.playing:
            return

        audio_len = len(self.audio_samples) if self.audio_samples is not None else 0
        if (self.frames and self.frame_index >= len(self.frames) - 1) and \
           (self.audio_samples is None or self.audio_pos >= audio_len):
            self.frame_index = 0
            self.progress.set(0)
            if self.total_duration > 0:
                total_s = int(self.total_duration)
                self.time_label.config(
                    text=f"00:00 / {total_s // 60:02d}:{total_s % 60:02d}"
                )
            with self.audio_lock:
                self.audio_pos = 0.0

        self.playing = True
        self.play_pause_btn.config(text="Pause")
        self._update_play_start_time()
        if self.audio_samples is not None:
            self._start_audio()
        self._stop_video_loop()
        self._start_video_loop()

    def pause(self):
        if not self.playing:
            return
        self.playing = False
        self.play_pause_btn.config(text="Play")
        self._stop_audio()
        self._stop_video_loop()

    def stop(self):
        self.playing = False
        self.play_pause_btn.config(text="Play")
        self.frame_index = 0
        self.progress.set(0)
        if self.total_duration > 0:
            total_s = int(self.total_duration)
            self.time_label.config(
                text=f"00:00 / {total_s // 60:02d}:{total_s % 60:02d}"
            )
        else:
            self.time_label.config(text="00:00 / 00:00")
        self.canvas.delete("all")
        self._stop_audio()
        self._stop_video_loop()
        with self.audio_lock:
            self.audio_pos = 0.0

    # ------------------------------
    # Slider / seek logic
    # ------------------------------
    def slider_seek(self, val):
        if (not self.frames) and (self.audio_samples is None):
            return
        if self.total_duration <= 0:
            return

        t_sec = (float(val) / 100.0) * self.total_duration

        if self.frames:
            self.frame_index = int(t_sec * self.orig_fps)
            self.frame_index = max(0, min(self.frame_index, len(self.frames) - 1))

        self.play_start_video_t = t_sec
        self.play_start_wall    = time.time()
        self._seek_audio_to_time(t_sec)
        if not self.playing:
            self._show_frame()

    def on_slider_press(self, event):
        self.slider_dragging = True

    def on_slider_release(self, event):
        self.slider_dragging = False
        if self.total_duration <= 0:
            return
        try:
            val = float(self.progress.get())
        except Exception:
            return
        t_sec = (val / 100.0) * self.total_duration
        self._seek_to_time_with_restart(t_sec)

    def on_slider_click(self, event):
        if (not self.frames) and (self.audio_samples is None):
            return
        if self.total_duration <= 0:
            return

        width = self.slider.winfo_width()
        if width <= 0:
            return

        x = event.x
        if x < 0:
            x = 0
        elif x > width:
            x = width

        frac = x / float(width)

        slider_min = float(self.slider.cget("from"))
        slider_max = float(self.slider.cget("to"))
        new_val = slider_min + frac * (slider_max - slider_min)

        self.slider_dragging = True
        self.progress.set(new_val)
        self.slider_dragging = False

        t_sec = (new_val / 100.0) * self.total_duration
        self._seek_to_time_with_restart(t_sec)

    def seek_relative(self, seconds):
        if (not self.frames) and (self.audio_samples is None):
            return
        if self.total_duration <= 0:
            return
        curr_v = self._current_video_time()
        curr_a = self.audio_pos / float(self.audio_sr) if self.audio_samples is not None else 0.0
        t_sec  = max(curr_v, curr_a) + seconds
        t_sec  = max(0.0, min(t_sec, self.total_duration))
        if self.frames:
            self.frame_index = int(t_sec * self.orig_fps)
            self.frame_index = max(0, min(self.frame_index, len(self.frames) - 1))
        self.play_start_video_t = t_sec
        self.play_start_wall    = time.time()
        self._seek_audio_to_time(t_sec)
        self.progress.set((t_sec / self.total_duration) * 100.0)
        if not self.playing:
            self._show_frame()

    # ------------------------------
    # Video rendering / loop
    # ------------------------------
    def _update_time_label(self):
        if self.total_duration <= 0:
            self.time_label.config(text="00:00 / 00:00")
            return

        curr_v = self._current_video_time()
        curr_a = self.audio_pos / float(self.audio_sr) if self.audio_samples is not None else 0.0
        curr   = max(curr_v, curr_a)
        if curr > self.total_duration:
            curr = self.total_duration

        total = self.total_duration
        cs, ct = int(curr), int(total)
        self.time_label.config(
            text=f"{cs // 60:02d}:{cs % 60:02d} / {ct // 60:02d}:{ct % 60:02d}"
        )

    def _show_frame(self):
        self.canvas.delete("all")
        if self.frames and 0 <= self.frame_index < len(self.frames):
            pil_img = self.frames[self.frame_index]
            tkimg   = ImageTk.PhotoImage(pil_img)
            self.canvas.create_image(0, 0, anchor='nw', image=tkimg)
            self.canvas.image = tkimg
        else:
            self.canvas.image = None  # black canvas

        if self.total_duration > 0:
            curr_v = self._current_video_time()
            curr_a = self.audio_pos / float(self.audio_sr) if self.audio_samples is not None else 0.0
            curr   = max(curr_v, curr_a)
            if curr > self.total_duration:
                curr = self.total_duration
            if not self.slider_dragging:
                self.progress.set((curr / self.total_duration) * 100.0)
        else:
            self.progress.set(0)

        self._update_time_label()

    def _video_loop(self):
        if not self.playing:
            self._video_loop_job = None
            return

        t = self._logical_playback_time()
        if self.frames:
            new_index = int(t * self.orig_fps)
        else:
            new_index = 0

        if self.frames and new_index < len(self.frames):
            self.frame_index = new_index
        else:
            self.frame_index = len(self.frames) if self.frames else 0

        self._show_frame()

        audio_done = True
        if self.audio_samples is not None:
            with self.audio_lock:
                audio_done = self.audio_pos >= len(self.audio_samples)

        if (not self.frames or self.frame_index >= len(self.frames)) and audio_done:
            # Playback finished; reset everything using stop()
            self.stop()
            return

        if self.playing:
            delay = int(1000 / self.orig_fps) if self.orig_fps > 0 else 33
            self._video_loop_job = self.root.after(delay, self._video_loop)
        else:
            self._video_loop_job = None

    # ------------------------------
    # Tools: export video, WAV, SFA, SSHD audio
    # ------------------------------
    def export_video(self):
        if not self.current_pss_bytes:
            self._show_error("Error", "No file loaded.")
            return

        ext = os.path.splitext(self.current_path)[1].lower()

        # Default filename: for SFD, use Sofdec video name unless it's a ~1 alias
        if ext == ".sfd" and self.sfd_video_name:
            base = os.path.basename(self.sfd_video_name)
            root, _ = os.path.splitext(base)
            if "~1" in root.upper():
                root = self.current_basename.upper()
        elif ext == ".sfd":
            root = self.current_basename.upper()
        else:
            root = getattr(self, "current_basename", "output")
        default_name = root + ".m2v"

        #self._before_dialog()
        out_path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".m2v",
            initialfile=default_name,
            filetypes=[("MPEG-2 Video", "*.m2v"), ("All Files", "*.*")]
        )
        #self._after_dialog()

        if not out_path:
            return

        try:
            if ext == ".pss":
                export_pss_video_m2v(self.current_pss_bytes, out_path)
            else:
                export_sfd_video_m2v(self.current_pss_bytes, out_path)
        except Exception as e:
            self._show_error("Export Video Error", str(e))
            return

        messagebox.showinfo("Export Video", f"Exported video to:\n{out_path}")

    def export_audio(self):
        if self.audio_samples is None:
            self._show_error("Export Audio Error", "No audio data available.")
            return

        # External audio-only file: just export what we have as WAV
        if self.current_pss_bytes is None:
            sr = self.audio_sr
            ch = self.audio_channels
            default_name = (self.current_basename or "audio") + ".wav"

            #self._before_dialog()
            out_path = filedialog.asksaveasfilename(
                parent=self.root,
                defaultextension=".wav",
                initialfile=default_name,
                filetypes=[("WAV Audio", "*.wav"), ("All Files", "*.*")]
            )
            #self._after_dialog()

            if not out_path:
                return

            try:
                pcm = (self.audio_samples * 32768.0).clip(-32768, 32767).astype(np.int16)
                channels = pcm.shape[1] if pcm.ndim == 2 else 1
                with wave.open(out_path, 'wb') as wf:
                    wf.setnchannels(channels)
                    wf.setsampwidth(2)
                    wf.setframerate(sr)
                    wf.writeframes(pcm.tobytes())
            except Exception as e:
                self._show_error("Export Audio Error", f"Failed to write WAV: {e}")
                return

            messagebox.showinfo("Export Audio", f"Exported audio to:\n{out_path}")
            return

        # PSS/SFD export logic
        ext = os.path.splitext(self.current_path)[1].lower()

        # Default name: for SFD use original Sofdec audio name unless it's a ~1 alias
        if ext == ".sfd" and self.sfd_audio_name:
            base = os.path.basename(self.sfd_audio_name)
            root, _ = os.path.splitext(base)
            if "~1" in root.upper():
                root = self.current_basename.upper()
            else:
                root = root
        elif ext == ".sfd":
            root = self.current_basename.upper()
        else:
            root = getattr(self, "current_basename", "output")
        default_name = root + ".wav"

        #self._before_dialog()
        out_path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".wav",
            initialfile=default_name,
            filetypes=[("WAV Audio", "*.wav"), ("All Files", "*.*")]
        )
        #self._after_dialog()

        if not out_path:
            return

        if ext == ".sfd":
            # SFD path: use already-decoded audio
            try:
                pcm = (self.audio_samples * 32768.0).clip(-32768, 32767).astype(np.int16)
                channels = pcm.shape[1] if pcm.ndim == 2 else 1
                with wave.open(out_path, 'wb') as wf:
                    wf.setnchannels(channels)
                    wf.setsampwidth(2)
                    wf.setframerate(self.audio_sr)
                    wf.writeframes(pcm.tobytes())
            except Exception as e:
                self._show_error("Export Audio Error", f"Failed to write WAV: {e}")
                return

            messagebox.showinfo("Export Audio", f"Exported audio to:\n{out_path}")
            return

        # ---------- PSS WAV export ----------
        pss_data = self.current_pss_bytes

        sshd = parse_sshd_header(pss_data)
        if sshd:
            sample_rate = sshd["sample_rate"] or 48000
            channels    = sshd["channels"] or 2
            interleave  = sshd["interleave"] or 0
        else:
            sample_rate = self.audio_sr
            channels    = 2
            interleave  = 0x200

        try:
            audio_bytes = build_full_audio_buffer_from_bytes(pss_data)
        except Exception as e:
            self._show_error("Export Audio Error", f"Audio extract error: {e}")
            return

        if not audio_bytes:
            self._show_error("Export Audio Error", "No audio data found in PSS.")
            return

        try:
            raw = np.frombuffer(audio_bytes, dtype=PCM_DTYPE)
            if channels == 2 and interleave == 0x200:
                pcm_float = deinterleave_blocks_int16_stereo(raw, interleave)
                pcm_int16 = (pcm_float * 32768.0).clip(-32768, 32767).astype(np.int16)
            else:
                if len(raw) % channels != 0:
                    raw = raw[:len(raw) - (len(raw) % channels)]
                pcm_int16 = raw.reshape(-1, channels)
        except Exception as e:
            self._show_error("Export Audio Error", f"PCM parse error: {e}")
            return

        try:
            with wave.open(out_path, 'wb') as wf:
                wf.setnchannels(channels)
                wf.setsampwidth(2)  # 16-bit
                wf.setframerate(sample_rate)
                wf.writeframes(pcm_int16.tobytes())
        except Exception as e:
            self._show_error("Export Audio Error", f"Failed to write WAV: {e}")
            return

        messagebox.showinfo("Export Audio", f"Exported audio to:\n{out_path}")

    def export_sfa_sfd(self):
        if not self.current_pss_bytes:
            self._show_error("Error", "No file loaded.")
            return

        ext = os.path.splitext(self.current_path)[1].lower()
        if ext != ".sfd":
            self._show_error("Export SFA Error", "SFA export is only available for SFD files.")
            return

        # Decide default filename using Sofdec name if present
        if self.sfd_audio_name:
            base = os.path.basename(self.sfd_audio_name)
            root, _ = os.path.splitext(base)
            if "~1" in root.upper():
                root = self.current_basename.upper()
        else:
            root = self.current_basename.upper()
        default_name = root + ".sfa"

        #self._before_dialog()
        out_path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".sfa",
            initialfile=default_name,
            filetypes=[("Sofdec Audio (SFA)", "*.sfa"), ("All Files", "*.*")]
        )
        #self._after_dialog()

        if not out_path:
            return

        try:
            export_sfd_sfa_bitstream(self.current_pss_bytes, out_path)
        except Exception as e:
            self._show_error("Export SFA Error", str(e))
            return

        messagebox.showinfo("Export SFA", f"Exported SFA audio to:\n{out_path}")

    def export_sshd(self):
        if not self.current_pss_bytes:
            self._show_error("Error", "No file loaded.")
            return

        ext = os.path.splitext(self.current_path)[1].lower()
        if ext != ".pss":
            self._show_error("Export SSHD Error", "SSHD export is only available for PSS files.")
            return

        sshd = parse_sshd_header(self.current_pss_bytes)
        if not sshd:
            self._show_error("Export SSHD Error", "No SShd header found in this PSS.")
            return

        default_name = getattr(self, "current_basename", "output") + ".ss2"

        #self._before_dialog()
        out_path = filedialog.asksaveasfilename(
            parent=self.root,
            defaultextension=".ss2",
            initialfile=default_name,
            filetypes=[("SSHD audio", "*.ss2"), ("All Files", "*.*")]
        )
        #self._after_dialog()

        if not out_path:
            return

        try:
            audio_payload = build_full_audio_buffer_from_bytes(self.current_pss_bytes)
        except Exception as e:
            self._show_error("Export SSHD Error", f"Audio extract error: {e}")
            return

        if not audio_payload:
            self._show_error("Export SSHD Error", "No SSHD audio data found in PSS.")
            return

        try:
            with open(out_path, 'wb') as out:
                out.write(sshd["raw_header"])
                out.write(audio_payload)
        except Exception as e:
            self._show_error("Export SSHD Error", f"Failed to write SSHD: {e}")
            return

        messagebox.showinfo("Export SSHD", f"Exported SSHD audio to:\n{out_path}")

    def _show_error(self, title, message):
        """
        Show an error dialog owned by this player window and keep
        the player in front of the main app afterwards.
        """
        try:
            messagebox.showerror(title, message, parent=self.root)
        except TypeError:
            # Older Tk versions may not accept parent=; fallback
            messagebox.showerror(title, message)
        # Re-raise the player window
        try:
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass


def main():
    root = tk.Tk()
    root.withdraw()

    app = PSSPlayer(root, standalone=True, parent=None)
    root.protocol("WM_DELETE_WINDOW", app.on_close)

    root.update_idletasks()
    app.center_on_parent_or_screen()
    root.deiconify()

    root.mainloop()


if __name__ == "__main__":
    main()
