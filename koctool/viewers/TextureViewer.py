#!/usr/bin/env python3
"""
King of Colosseum TIM2 Texture Viewer
Extracts images from TIM2 files with proper format handling and deswizzling.
"""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.archive.file_ids import format_file_id

import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, filedialog, messagebox
import tkinter.font as tkfont
from PIL import Image, ImageTk
import struct
import os
import re
import sys
try:
    import koctool.codecs.tm2 as tm2; import koctool.codecs.piw as piw; import koctool.codecs.LZSS as LZSS
    from koctool.ui.texture_display import TextureCanvas, enable_maximize
except ImportError:
    import koctool.codecs.tm2 as tm2
    import koctool.codecs.piw as piw
    import koctool.codecs.LZSS as LZSS
    from koctool.ui.texture_display import TextureCanvas, enable_maximize

# Progress dialog used by KOCTool/MediaPlayer (match KOCTool.py import style)
try:
    from koctool.ui.progress import ProgressDialog
except Exception:
    # Fallback for running TextureViewer.py directly from within the modules folder
    try:
        from koctool.ui.progress import ProgressDialog
    except Exception:
        ProgressDialog = None

import threading


# ---------------------------
# Archive Support Functions
# ---------------------------

def pad_to_alignment(data, alignment=0x10):
    """Pad data to the nearest alignment boundary"""
    padding_needed = (alignment - (len(data) % alignment)) % alignment
    if padding_needed > 0:
        return data + b'\x00' * padding_needed
    return data

def calculate_padding_len(length):
    """Calculate padding to nearest 2048 bytes"""
    div = 2048
    return (div - (length % div)) % div

def has_fftim2_header(data):
    """Check if the data has an FFTIM2 header"""
    if len(data) >= 5:
        return data[:5] == b'\xFFTIM2'
    return False

def remove_trailing_zeros(data):
    """Remove trailing zeros from FFTIM2 files"""
    if not has_fftim2_header(data):
        return data

    data_array = bytearray(data)
    idx = len(data_array) - 1
    while idx >= 0 and data_array[idx] == 0:
        idx -= 1

    return bytes(data_array[:idx + 1])

def detect_tim2_size(data):
    """Detect the actual size of a TIM2 texture file"""
    if len(data) < 16:
        return None

    if data[:4] == b'TIM2':
        # For TIM2 files, the size is at offset 0x80 (picture header)
        # NOT at offset 0x04 (which may be version/format info)
        if len(data) >= 0x84:
            try:
                # Read picture total size from offset 0x80
                pic_total_size = struct.unpack("<I", data[0x80:0x84])[0]
                if pic_total_size > 0:
                    # Total file size = 0x80 (header) + picture size
                    total_size = 0x80 + pic_total_size
                    if total_size <= len(data):
                        return total_size
            except:
                pass

        # Fallback: try reading from offset 4 (old method)
        try:
            total_size = struct.unpack("<I", data[4:8])[0]
            if 16 <= total_size <= len(data):
                return total_size
        except:
            pass

    elif data[:5] == b'\xFFTIM2':
        try:
            total_size = struct.unpack("<I", data[5:9])[0]
            if 16 <= total_size <= len(data):
                return total_size + 1
        except:
            pass

    # If we can't detect size, return None (use full data)
    return None

class ArchiveFile:
    """Represents a file in the archive"""
    def __init__(self, index, offset, block_size, uncomp_size, comp_flag, ext, data):
        self.index = index
        self.offset = offset
        self.block_size = block_size
        self.uncomp_size = uncomp_size
        self.comp_flag = comp_flag
        self.ext = ext
        self.data = data
        self.decompressed_data = None

def parse_archive(file_path):
    """Parse .000/.001 archive file"""
    files = []
    with open(file_path, "rb") as f:
        signature = f.read(4)
        num_of_files = struct.unpack("<l", f.read(4))[0]
        header_size = 8 + num_of_files * 16
        padd_len = calculate_padding_len(header_size)
        base_offset = header_size + padd_len

        for i in range(num_of_files):
            f_offset = base_offset + struct.unpack("<l", f.read(4))[0]
            block_size = struct.unpack("<l", f.read(4))[0]
            uncomp_size = struct.unpack("<l", f.read(4))[0]
            flag1 = struct.unpack("<h", f.read(2))[0]
            comp_flag = struct.unpack("<h", f.read(2))[0]

            back_offset = f.tell()
            f.seek(f_offset)
            data = f.read(block_size)
            ext = tm2.detect_extension(data)
            files.append(ArchiveFile(i + 1, f_offset, block_size, uncomp_size, comp_flag, ext, data))
            f.seek(back_offset)

    return files

class TIM2ExtractorGUI(tm2.TM2Codec):
    def __init__(
        self,
        root,
        archive_mode: bool = False,
        initial_title: str | None = None,
        compact_archive_ui: bool | None = None,
    ):
        super().__init__()
        self.root = root
        root.withdraw()
        enable_maximize(self.root)
        self.root.protocol('WM_DELETE_WINDOW', self._close_viewer)
        self.root.bind('<Destroy>', self._release_display, add='+')
        self.root.title("King of Colosseum Tool: Texture Viewer")
        window_header(self.root,'Texture Viewer')
        self.root.geometry("1000x700")
        self.root.configure(bg='#e8e8e8')

        # File information
        self.input_file = ""
        self.output_dir = ""
        self.images = []
        self.palette_labels = []
        self.current_image_index = 0
        self.resize_timer = None

        # Zoom settings
        self.zoom_level = 1.0
        self.min_zoom = 0.1
        self.max_zoom = 10.0
        self.zoom_step = 0.1

        # Archive support
        self.archive_files = []
        self.current_archive = ""
        self.archive_mode = bool(archive_mode)

        # When viewing textures *from* Archive Explorer, we usually want a compact UI
        # (hide the file list and the File menu). For "View All Textures" we want
        # the file list to remain visible, so we allow this to be overridden.
        if compact_archive_ui is None:
            self.compact_archive_ui = bool(archive_mode)
        else:
            self.compact_archive_ui = bool(compact_archive_ui)


        self.setup_ui()

        # Initialize export menu state
        self._update_export_source_menu_state()

    
        self._update_title(initial_title)
        if archive_mode:
            self._set_archive_ui_mode(bool(self.compact_archive_ui))

    def _get_active_source_path_or_name(self):
        """Return a filename/path hint for the currently 'active' source texture."""
        # 1) File list selection (preferred)
        try:
            if hasattr(self, "file_listbox"):
                sel = self.file_listbox.curselection()
                if sel:
                    idx = int(sel[0])
                    # Stored entries may differ; try common lists first
                    if hasattr(self, "file_paths") and idx < len(self.file_paths):
                        return self.file_paths[idx]
                    if hasattr(self, "archive_files") and idx < len(self.archive_files):
                        entry = self.archive_files[idx]
                        if isinstance(entry, (list, tuple)) and entry:
                            # (display_name, path, ...)
                            if len(entry) > 1 and entry[1]:
                                return entry[1]
                            return entry[0]
        except Exception:
            pass

        # 2) Single-file open from Archive Explorer (no list selection)
        af = getattr(self, "current_archive_file", None)
        if af is not None:
            return getattr(af, "name", None) or getattr(af, "filename", None) or getattr(af, "path", None) or "texture"

        # 3) Standalone open
        in_path = getattr(self, "input_file", None)
        if in_path:
            return in_path

        return None

    def _get_active_source_ext(self):
        """Return '.tm2' or '.piw' when determinable, else None."""
        hint = self._get_active_source_path_or_name()
        if hint:
            ext = os.path.splitext(str(hint))[1].lower()
            if ext in (".tm2", ".piw"):
                return ext
        return getattr(self, "_active_source_ext", None)

    def _update_export_source_menu_state(self):
        """Keep Tools→Export TM2/PIW menu item label + enabled state in sync with the active texture."""
        if not hasattr(self, "tools_menu") or not hasattr(self, "_export_source_menu_index"):
            return

        ext = self._get_active_source_ext()

        if ext == ".piw":
            label = "Export PIW File..."
            state = tk.NORMAL
        elif ext == ".tm2":
            label = "Export TM2 File..."
            state = tk.NORMAL
        else:
            label = "Export TM2 File..."
            state = tk.DISABLED

        try:
            self.tools_menu.entryconfig(self._export_source_menu_index, label=label, state=state)
        except Exception:
            pass

    def setup_ui(self):
        # Menu bar
        self.menubar = tk.Menu(self.root)
        self.root.config(menu=self.menubar)

        # File menu
        self.file_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="File", menu=self.file_menu)
        self.file_menu.add_command(label="Open File...", command=self.browse_input)
        self.file_menu.add_command(label="Open Folder...", command=self.browse_folder)
        self.file_menu.add_command(label="Open Archive...", command=self.open_archive)
        self.file_menu.add_separator()
        self.file_menu.add_command(label="Exit", command=self._close_viewer)

        # Tools menu
        self.tools_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Tools", menu=self.tools_menu)
        self.tools_menu.add_command(label="Export As PNG...", command=self.save_current_image)
        self.tools_menu.add_command(label="Export All As PNG...", command=self.save_all_images)
        self.tools_menu.add_command(label="Export TM2 File...", command=self.save_tm2_file, state=tk.DISABLED)
        self._export_source_menu_index = self.tools_menu.index("end")
        self.tools_menu.add_command(label="Export Palette...", command=self.export_palette_psp)

        # Standalone-only tools (hidden when launched via Archive Explorer)
        if not getattr(self, "archive_mode", False):
            self.tools_menu.add_separator()
            self.tools_menu.add_command(label="Convert TIM2...", command=self.convert_tim2_format)
            self.tools_menu.add_command(label="Convert PNG to TM2...", command=self.convert_png_to_tm2)
            self.tools_menu.add_command(label="Compress TM2 File...", command=self.compress_tm2_file)


        # Bind keyboard shortcuts
        self.root.bind('<Control-o>', lambda e: self.browse_input())
        self.root.bind('<Control-O>', lambda e: self.browse_input())
        self.root.bind('<Control-Shift-O>', lambda e: self.browse_folder())
        self.root.bind('<Control-a>', lambda e: self.open_archive())
        self.root.bind('<Control-s>', lambda e: self.save_current_image())
        self.root.bind('<Control-S>', lambda e: self.save_all_images())
        self.root.bind('<Control-t>', lambda e: self.save_tm2_file())

        # Bind left/right arrow keys for image navigation
        self.root.bind('<Left>', self.navigate_images)
        self.root.bind('<Right>', self.navigate_images)

        
        # (Toolbar removed — use menu/shortcuts)

        main_container = tk.Frame(self.root, bg='#f0f0f0')

        main_container.pack(side=tk.TOP, fill=tk.BOTH, expand=True)

        # Configure grid for main container
        main_container.grid_rowconfigure(0, weight=1)
        main_container.grid_columnconfigure(0, weight=0, minsize=5)  # File list
        main_container.grid_columnconfigure(1, weight=1)  # Image preview
        main_container.grid_columnconfigure(2, weight=0, minsize=5)  # Sidebar - fixed width

        # File list panel (left side)
        self.file_list_frame = tk.Frame(main_container,relief=tk.FLAT)
        self.file_list_frame.grid(row=0, column=0, sticky='ns')

        # Inner frame with light background
        file_list_inner = tk.Frame(self.file_list_frame, bg='#f0f0f0')
        file_list_inner.pack(fill=tk.BOTH, expand=True, padx=1, pady=1)

        # File list label
        file_list_label = tk.Label(file_list_inner, text="Files", bg='#f0f0f0', fg='#333',
                                   font=('Segoe UI', 9), anchor=tk.W)
        file_list_label.pack(side=tk.TOP, fill=tk.X, padx=3, pady=1)

        # File list with scrollbar - black border around white listbox
        list_scroll_frame = tk.Frame(file_list_inner, bg='#f0f0f0', bd=0, highlightthickness=1, highlightbackground='#000000', highlightcolor='#000000')
        list_scroll_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=5, pady=0)

        scrollbar = tk.Scrollbar(list_scroll_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self.file_listbox = tk.Listbox(list_scroll_frame, 
                                       yscrollcommand=scrollbar.set,
                                       bg='#ffffff', fg='#333',
                                       font=('Segoe UI', 9),
                                       selectmode=tk.SINGLE,
                                       relief=tk.FLAT,
                                       highlightthickness=0,
                                       activestyle='none',
                                       borderwidth=0)
        self.file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.file_listbox.yview)

        # Bind selection event
        self.file_listbox.bind('<<ListboxSelect>>', self.on_file_select)

        # Bind keyboard navigation
        self.file_listbox.bind('<Up>', self.on_arrow_key)
        self.file_listbox.bind('<Down>', self.on_arrow_key)
        self.file_listbox.bind('<Return>', self.on_enter_key)
        self.file_listbox.bind('<Button-3>', self.show_file_list_context_menu)

        # Store file paths
        self.file_paths = []

        # Main content area (center)
        self.main_content = tk.Frame(main_container, bg='#808080')
        self.main_content.grid(row=0, column=1, sticky='nsew')

        # Image canvas
        image_frame = tk.Frame(self.main_content, bg='#606060')
        image_frame.pack(fill=tk.BOTH, expand=True)
        self.image_canvas = tk.Canvas(image_frame, bg='#606060', highlightthickness=0)
        self.image_canvas.grid(row=0, column=0, sticky='nsew')
        self.texture_surface = TextureCanvas(self.image_canvas)
        image_x = ttk.Scrollbar(image_frame, orient='horizontal', command=self.texture_surface.xview)
        image_y = ttk.Scrollbar(image_frame, command=self.texture_surface.yview)
        image_x.grid(row=1, column=0, sticky='ew')
        image_y.grid(row=0, column=1, sticky='ns')
        self.image_canvas.configure(xscrollcommand=image_x.set, yscrollcommand=image_y.set)
        image_frame.columnconfigure(0, weight=1)
        image_frame.rowconfigure(0, weight=1)

        # Thumbnail strip at bottom
        self.thumbnail_frame = tk.Frame(self.main_content, bg='#f0f0f0')
        self.thumbnail_frame.pack(side=tk.BOTTOM, fill=tk.X)

        # Scrollable thumbnail container
        self.thumbnail_canvas = tk.Canvas(self.thumbnail_frame, bg='#f0f0f0', 
                                         highlightthickness=0, height=80)
        self.thumbnail_canvas.pack(side=tk.TOP, fill=tk.X, expand=False)

        # Horizontal scrollbar for thumbnails (under the thumbnails)
        thumb_scrollbar = tk.Scrollbar(self.thumbnail_frame, orient=tk.HORIZONTAL,
                                       command=self.thumbnail_canvas.xview)
        thumb_scrollbar.pack(side=tk.TOP, fill=tk.X)
        self.thumbnail_canvas.config(xscrollcommand=thumb_scrollbar.set)



        self.thumbnail_inner = tk.Frame(self.thumbnail_canvas, bg='#f0f0f0')
        self.thumbnail_canvas.create_window((0, 0), window=self.thumbnail_inner, anchor='nw')

        # Store thumbnail references
        self.thumbnail_buttons = []
        self.thumbnail_images = []  # Keep references to prevent garbage collection

        # Bind resize event
        self.image_canvas.bind('<Configure>', self.on_canvas_resize)

        # Bind mouse wheel for zooming
        self.image_canvas.bind('<MouseWheel>', self.on_mouse_wheel)  # Windows/Mac
        self.image_canvas.bind('<Button-4>', self.on_mouse_wheel)    # Linux scroll up
        self.image_canvas.bind('<Button-5>', self.on_mouse_wheel)    # Linux scroll down

        # Bind right-click menu

        # Create context menus
        # NOTE: Export label is rebuilt dynamically on right-click (tm2 vs piw)
        self.image_context_menu = tk.Menu(self.root, tearoff=0)
        self.image_context_menu.add_command(label="Export As PNG...", command=self.save_current_image)

        self.file_list_context_menu = tk.Menu(self.root, tearoff=0)
        # (Dynamic) items are rebuilt on right-click based on the selected file type
        self.image_canvas.bind('<Button-3>', self.show_context_menu)  # Right-click

        # Empty state - use canvas text instead of Label widget to avoid extra Configure events
        self.empty_text_id = self.image_canvas.create_text(
            0, 0, text="",
            fill='#999', font=('Segoe UI', 12), anchor=tk.CENTER
        )

        # Sidebar (right side) - fixed width, doesn't resize
        self.sidebar = tk.Frame(main_container, bg='#f0f0f0', relief=tk.FLAT, bd=1, width=200)
        self.sidebar.grid(row=0, column=2, sticky='ns')
        self.sidebar.grid_propagate(False)  # Maintain fixed width

        # Info section with labels
        info_frame = tk.Frame(self.sidebar, bg='#f0f0f0')
        info_frame.pack(side=tk.TOP, fill=tk.X, padx=10, pady=10)

        # Image counter label (moved above Format)
        self.image_counter_label = tk.Label(info_frame, text="Image: ", bg='#f0f0f0', fg='#333',
                                           font=('Segoe UI', 9), anchor=tk.W)
        self.image_counter_label.pack(side=tk.TOP, fill=tk.X, pady=0)

        # Format label
        self.format_label = tk.Label(info_frame, text="Format: ", bg='#f0f0f0', fg='#333',
                                     font=('Segoe UI', 9), anchor=tk.W)
        self.format_label.pack(side=tk.TOP, fill=tk.X, pady=0)

        # Size label
        self.size_label = tk.Label(info_frame, text="Size: ", bg='#f0f0f0', fg='#333',
                                   font=('Segoe UI', 9), anchor=tk.W)
        self.size_label.pack(side=tk.TOP, fill=tk.X, pady=0)

        # Colors label
        self.colors_label = tk.Label(info_frame, text="Colors: ", bg='#f0f0f0', fg='#333',
                                     font=('Segoe UI', 9), anchor=tk.W)
        self.colors_label.pack(side=tk.TOP, fill=tk.X, pady=0)

        # Transparency checkboxes (under Colors label)
        self.ignore_ps2_transparency_var = tk.BooleanVar(value=True)
        ps2_transparency_check = ttk.Checkbutton(info_frame, text="Ignore PS2 Transparency", 
                                               variable=self.ignore_ps2_transparency_var,
                                               command=self.toggle_ps2_transparency)
        ps2_transparency_check.pack(side=tk.TOP, fill=tk.X, pady=(5, 0))

        self.ignore_all_transparency_var = tk.BooleanVar(value=False)
        self.all_transparency_check = ttk.Checkbutton(info_frame, text="Ignore All Transparency", 
                                                     variable=self.ignore_all_transparency_var,
                                                     command=self.toggle_all_transparency)
        self.all_transparency_check.pack(side=tk.TOP, fill=tk.X, pady=(2, 0))

        # Store checkbox widgets for enabling/disabling
        self.ps2_transparency_check = ps2_transparency_check

        # Separator
        separator2 = tk.Frame(self.sidebar, bg='#ccc', height=1)
        separator2.pack(side=tk.TOP, fill=tk.X, pady=10)

        # Palette section - NO CANVAS, NO WHITE BOX
        palette_frame = tk.Frame(self.sidebar, bg='#f0f0f0')
        palette_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=0)

        palette_label = tk.Label(palette_frame, text="Palette:", bg='#f0f0f0', fg='#333',
                                font=('Segoe UI', 9), anchor=tk.W)
        palette_label.pack(side=tk.TOP, fill=tk.X, pady=(10, 8))

        # Export Palette button (match KOCTool File Properties style)
        self.export_palette_btn = ttk.Button(
            palette_frame,
            text="Export Palette",
            command=self.export_palette_psp
        )
        self.export_palette_btn.pack(side=tk.TOP, fill=tk.X, pady=(0, 8))

        # Hover/pressed styling for an embossed look
        # Direct frame for palette colors - NO CANVAS
        # Set minimum height to match typical palette size (16 rows x 10px + spacing)
        self.palette_inner_frame = tk.Frame(palette_frame, bg='#f0f0f0', height=180, width=160)
        self.palette_inner_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.palette_inner_frame.pack_propagate(False)  # Maintain minimum height

        from koctool.ui.status_bar import StatusBar
        from koctool.ui.theme import zoom_controls
        self.status_var = tk.StringVar(value="Ready")
        self.status_right_var = tk.StringVar(value="")
        self.status_frame = StatusBar(self.root, textvariable=self.status_var, rightvariable=self.status_right_var)
        self.status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        self.status_left, self.status_right = self.status_frame.left, self.status_frame.right
        self.zoom_toolbar = ttk.Frame(self.main_content, padding=(8, 4))
        self.zoom_toolbar.pack(side='top', fill='x', before=self.main_content.pack_slaves()[0])
        ttk.Label(self.zoom_toolbar, text='Zoom').pack(side='left')
        zoom, buttons = zoom_controls(self.zoom_toolbar, self.zoom_out, self.zoom_reset, self.zoom_in)
        zoom.pack(side='left')
        self.zoom_out_btn, self.zoom_reset_btn, self.zoom_in_btn = buttons


    def update_status(self, text: str):
        """Update left-side status bar text (compat helper)."""
        try:
            self.status_var.set(text)
        except Exception:
            pass

    def _update_title(self, name=None):
        base = "King of Colosseum Tool: Texture Viewer"

        # When browsing an archive via "View All Textures", we lock the title to the archive name.
        if getattr(self, "lock_title_to_archive", False):
            arch = getattr(self, "current_archive", None) or "Archive"
            self.root.title(f"{base} - {arch}")
            return

        if name:
            self.root.title(f"{base} - {name}")
        else:
            self.root.title(base)

    def _set_archive_ui_mode(self, enabled: bool):
        try:
            if enabled:
                self.file_list_frame.grid_remove()
            else:
                self.file_list_frame.grid()
        except Exception:
            pass

        try:
            if enabled:
                end = self.menubar.index("end")
                if end is not None:
                    for i in range(end, -1, -1):
                        try:
                            if self.menubar.type(i) == "cascade" and self.menubar.entrycget(i, "label") == "File":
                                self.menubar.delete(i)
                                break
                        except Exception:
                            continue
            else:
                end = self.menubar.index("end")
                has_file = False
                if end is not None:
                    for i in range(end, -1, -1):
                        try:
                            if self.menubar.type(i) == "cascade" and self.menubar.entrycget(i, "label") == "File":
                                has_file = True
                                break
                        except Exception:
                            continue
                if not has_file:
                    self.menubar.insert_cascade(0, label="File", menu=self.file_menu)
        except Exception:
            pass




    def _set_file_menu_visible(self, visible: bool):
        """Show/hide the File menu without touching the file list panel."""
        try:
            end = self.menubar.index("end")
        except Exception:
            end = None

        if not visible:
            try:
                if end is not None:
                    for i in range(end, -1, -1):
                        try:
                            if self.menubar.type(i) == "cascade" and self.menubar.entrycget(i, "label") == "File":
                                self.menubar.delete(i)
                                break
                        except Exception:
                            continue
            except Exception:
                pass
            return

        # visible == True
        try:
            has_file = False
            if end is not None:
                for i in range(end, -1, -1):
                    try:
                        if self.menubar.type(i) == "cascade" and self.menubar.entrycget(i, "label") == "File":
                            has_file = True
                            break
                    except Exception:
                        continue
            if not has_file:
                self.menubar.insert_cascade(0, label="File", menu=self.file_menu)
        except Exception:
            pass



    def on_canvas_resize(self, event):
        """Handle canvas resize event to redraw the image with debouncing."""
        # Only handle resize events from the canvas itself, not child widgets
        if event.widget != self.image_canvas:
            return

        # Update empty text position
        self.image_canvas.coords(self.empty_text_id, event.width // 2, event.height // 2)

        # Cancel previous timer if it exists
        if self.resize_timer:
            self.root.after_cancel(self.resize_timer)

        # Set new timer to redraw after 100ms of no resize events
        if self.images and hasattr(self, 'photo_image'):
            self.resize_timer = self.root.after(100, lambda: self.redraw_image_only())

    def on_mouse_wheel(self, event):
        """Handle mouse wheel for zooming."""
        if not self.images:
            return

        # Determine zoom direction
        if event.num == 4 or event.delta > 0:  # Scroll up
            self.zoom_in()
        elif event.num == 5 or event.delta < 0:  # Scroll down
            self.zoom_out()

    def show_context_menu(self, event):
        """Show right-click context menu (image preview).
        Kept for compatibility; now dynamic like the file list export menu.
        """
        if not self.images:
            return

        # Build a fresh menu (so labels/extensions match current texture type)
        context_menu = tk.Menu(self.root, tearoff=0)

        # Always available
        context_menu.add_command(label="Export As PNG...", command=self.save_current_image)

        # Dynamic source export (TM2 vs PIW)
        try:
            ext = self._infer_current_texture_ext()
        except Exception:
            ext = ".tm2"

        is_piw = (ext == ".piw")
        export_label = "Export PIW File..." if is_piw else "Export TIM2 File..."
        # If the method isn't available for some reason, don't break the menu
        if hasattr(self, "export_current_preview_source"):
            context_menu.add_command(label=export_label, command=self.export_current_preview_source)

        try:
            context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            context_menu.grab_release()
    def zoom_in(self):
        """Zoom in on the image."""
        if not self.images:
            return

        new_zoom = min(self.zoom_level + self.zoom_step, self.max_zoom)
        if new_zoom != self.zoom_level:
            self.zoom_level = new_zoom
            self.update_zoom_label()
            self.redraw_image_only()

    def zoom_out(self):
        """Zoom out on the image."""
        if not self.images:
            return

        new_zoom = max(self.zoom_level - self.zoom_step, self.min_zoom)
        if new_zoom != self.zoom_level:
            self.zoom_level = new_zoom
            self.update_zoom_label()
            self.redraw_image_only()

    def zoom_reset(self):
        """Reset zoom to 100%."""
        if not self.images:
            return

        if self.zoom_level != 1.0:
            self.zoom_level = 1.0
            self.update_zoom_label()
            self.redraw_image_only()

    def update_zoom_label(self):
        """Update the zoom percentage display in the status bar."""
        zoom_percent = int(self.zoom_level * 100)
        # We display zoom on the reset button to keep the status bar height identical to ArchiveTool.
        if hasattr(self, "zoom_reset_btn") and self.zoom_reset_btn is not None:
            try:
                self.zoom_reset_btn.config(text=f"{zoom_percent}%")
            except Exception:
                pass

    def toggle_ps2_transparency(self):
        """Toggle PS2 transparency override on/off for the current image.

        When enabled: expand PS2-style alpha (0..128) to standard 0..255 for preview/export.
        - a == 0 stays 0
        - 0 < a < 128 becomes a*2 (capped)
        - a >= 128 becomes 255
        """
        if not self.images or self.current_image_index >= len(self.images):
            return

        # If PS2 transparency is checked, disable All transparency
        if self.ignore_ps2_transparency_var.get():
            self.all_transparency_check.config(state=tk.DISABLED)
        else:
            self.all_transparency_check.config(state=tk.NORMAL)

        # Redraw the current image with or without transparency
        self.redraw_image_only()

    def toggle_all_transparency(self):
        """Toggle all transparency (all alpha -> 0xFF) on/off for the current image."""
        if not self.images or self.current_image_index >= len(self.images):
            return

        # If All transparency is checked, disable PS2 transparency
        if self.ignore_all_transparency_var.get():
            self.ps2_transparency_check.config(state=tk.DISABLED)
        else:
            self.ps2_transparency_check.config(state=tk.NORMAL)

        # Redraw the current image with or without transparency
        self.redraw_image_only()

    def _get_active_file_list_index(self) -> int | None:
        """Return the currently selected index in the file list, if any."""
        try:
            sel = self.file_listbox.curselection()
            if sel:
                return int(sel[0])
        except Exception:
            pass
        return None

    def _infer_current_texture_ext(self) -> str:
        """Infer ext for the currently previewed texture."""
        idx = self._get_active_file_list_index()
        if idx is not None:
            return self._infer_texture_ext_for_index(idx)

        # Fall back to current archive file info, if present
        try:
            ext = self._infer_texture_ext_for_obj(getattr(self, "current_archive_file", None))
            if ext:
                return ext
        except Exception:
            pass

        return ".tm2"

    
    def _default_export_name_for_current(self, forced_ext: str) -> str:
        """Build a safe default filename for exporting the current texture (never generic 'texture' if we can avoid it)."""
        # 0) Status bar text often contains the real filename in Archive Explorer single-texture mode
        try:
            sv = getattr(self, "status_var", None)
            if sv is not None:
                s = sv.get()
                if isinstance(s, str) and s.strip():
                    s = self._sanitize_display_filename(s)
                    base = os.path.splitext(os.path.basename(s.strip()))[0]
                    if base and base.lower() not in ("temp", "texture", "image", "ready") and not base.lower().startswith("temp"):
                        return base + forced_ext
        except Exception:
            pass

        # 1) Archive-provided basename (set by load_archive_file when available)
        try:
            bn = getattr(self, "current_archive_basename", None)
            if isinstance(bn, str):
                bn = bn.strip()
                if bn and bn.lower() not in ("temp", "texture", "image") and not bn.lower().startswith("temp"):
                    return bn + forced_ext
        except Exception:
            pass

        # 1b) ArchiveFile object (filename/index)
        try:
            af = getattr(self, "current_archive_file", None)
            if af is not None:
                nm = getattr(af, "filename", None) or getattr(af, "name", None)
                if isinstance(nm, str) and nm.strip():
                    base = os.path.splitext(os.path.basename(nm.strip()))[0]
                    if base and base.lower() not in ("temp", "texture", "image") and not base.lower().startswith("temp"):
                        return base + forced_ext
                idx = getattr(af, "index", None)
                if isinstance(idx, int) and idx > 0:
                    return f"file{format_file_id(idx)}{forced_ext}"
        except Exception:
            pass

        # 2) input_file basename (avoid temp/temp.tm2)
        try:
            in_path = getattr(self, "input_file", "")
            if isinstance(in_path, str) and in_path:
                base = os.path.splitext(os.path.basename(in_path))[0]
                if base and base.lower() not in ("temp", "texture", "image") and not base.lower().startswith("temp"):
                    return base + forced_ext
        except Exception:
            pass

        return "texture" + forced_ext


    def _get_export_bytes_for_current(self, kind_ext: str) -> bytes | None:
        """Get raw bytes for the currently previewed texture."""
        idx = self._get_active_file_list_index()
        if idx is not None:
            return self._get_export_bytes_for_index(idx, kind_ext)

        # Use currently loaded archive data if present
        try:
            data = getattr(self, "current_archive_data", None)
            if isinstance(data, (bytes, bytearray)) and data:
                return bytes(data)
        except Exception:
            pass

        # Standalone mode: if input_file is a path, read it
        try:
            p = getattr(self, "input_file", None)
            if isinstance(p, str) and os.path.isfile(p):
                with open(p, "rb") as f:
                    return f.read()
        except Exception:
            pass

        return None

    def _rebuild_image_context_menu(self):
        """Rebuild the image preview right-click menu so Export matches tm2 vs piw."""
        try:
            self.image_context_menu.delete(0, tk.END)
        except Exception:
            self.image_context_menu = tk.Menu(self.root, tearoff=0)

        # Always available
        self.image_context_menu.add_command(label="Export As PNG...", command=self.save_current_image)

        ext = self._infer_current_texture_ext()
        is_piw = (ext == ".piw")
        label = "Export PIW File..." if is_piw else "Export TIM2 File..."

        # Export uses the currently previewed texture bytes
        self.image_context_menu.add_command(label=label, command=self.export_current_preview_source)

    def export_current_preview_source(self):
        """Export the currently previewed texture as its source format (.tm2/.piw)."""
        ext = self._infer_current_texture_ext()
        is_piw = (ext == ".piw")
        title = "Export PIW File" if is_piw else "Export TIM2 File"
        forced_ext = ".piw" if is_piw else ".tm2"

        data = self._get_export_bytes_for_current(ext)
        if not data:
            messagebox.showerror("Error", "Failed to read the current texture data.")
            return

        default_name = self._default_export_name_for_current(forced_ext)

        save_path = self._run_file_dialog_modal(
            filedialog.asksaveasfilename,
            title=title,
            defaultextension=forced_ext,
            initialfile=default_name,
            filetypes=([("PIW texture", "*.piw"), ("All files", "*.*")]
                      if is_piw else
                      [("TIM2 files", "*.tm2"), ("All files", "*.*")])
        )
        if not save_path:
            return

        # Enforce extension if omitted
        if not save_path.lower().endswith(forced_ext):
            save_path += forced_ext

        try:
            with open(save_path, "wb") as f:
                f.write(data)
            self.status_var.set(f"Exported: {os.path.basename(save_path)}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save file: {e}")

    def show_image_context_menu(self, event):
        """Show context menu for image (dynamic like file list)."""
        # Rebuild menu so Export label matches current file type
        self._rebuild_image_context_menu()
        try:
            self.image_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.image_context_menu.grab_release()

    # ---------------------------
    # Dynamic export (file list right-click)
    # ---------------------------

    def _sanitize_display_filename(self, s: str) -> str:
        """Extract a clean base filename from a listbox/display string."""
        if not isinstance(s, str):
            return ""
        s = s.strip()

        # If the string contains an actual filename with an extension anywhere, prefer that.
        m = re.search(r"([A-Za-z0-9 _\-]+\.(?:tm2|piw|bin))", s, flags=re.I)
        if m:
            s = m.group(1)

        s = os.path.basename(s)
        # Remove any trailing UI decorations like ' (compressed)' etc.
        s = re.sub(r"\s*\(.*?\)\s*$", "", s).strip()
        return s

    def _infer_texture_ext_for_obj(self, obj) -> str | None:
        """Infer ext from an ArchiveFile-like object."""
        if obj is None:
            return None

        # Common attribute names used across the toolset
        for attr in ("ext", "detected_ext", "file_ext", "default_ext"):
            try:
                v = getattr(obj, attr, None)
                if isinstance(v, str) and v.startswith("."):
                    v = v.lower()
                    if v in (".tm2", ".piw"):
                        return v
            except Exception:
                pass

        # Try filename-like attrs
        for attr in ("name", "filename", "file_name", "display_name"):
            try:
                v = getattr(obj, attr, None)
                if isinstance(v, str):
                    e = os.path.splitext(v.strip())[1].lower()
                    if e in (".tm2", ".piw"):
                        return e
            except Exception:
                pass

        return None

    def _infer_texture_ext_for_index(self, index: int) -> str:
        """Infer the intended texture extension for a file list entry."""
        obj = None
        try:
            obj = self.file_paths[index]
        except Exception:
            pass

        ext = self._infer_texture_ext_for_obj(obj)
        if ext:
            return ext

        # Fallback: parse from the displayed listbox name
        try:
            name = self.file_listbox.get(index)
            name = self._sanitize_display_filename(name)
            e = os.path.splitext(name)[1].lower()
            if e in (".tm2", ".piw"):
                return e
        except Exception:
            pass

        # Final fallback
        return ".tm2"

    
    def _default_export_name_for_index(self, index: int, forced_ext: str) -> str:
        """Build a safe default filename for an export dialog (never generic 'texture' if we can avoid it)."""
        # Prefer the visible listbox name (e.g. 'file2266.tm2', 'something.piw')
        try:
            display_name = self.file_listbox.get(index)
            display_name = self._sanitize_display_filename(display_name)
            if isinstance(display_name, str) and display_name.strip():
                base = os.path.splitext(display_name.strip())[0]
                base = os.path.basename(base)
                if base and (base.lower() not in ("temp", "texture", "image")) and (not base.lower().startswith("temp")):
                    return base + forced_ext
        except Exception:
            pass

        # If we have an ArchiveFile index, use that
        try:
            obj = self.file_paths[index]
            fidx = getattr(obj, "index", None)
            if isinstance(fidx, int) and fidx > 0:
                return f"file{format_file_id(fidx)}{forced_ext}"
            nm = getattr(obj, "filename", None) or getattr(obj, "name", None)
            if isinstance(nm, str) and nm.strip():
                base = os.path.splitext(os.path.basename(nm.strip()))[0]
                if base and base.lower() not in ("temp", "texture", "image") and not base.lower().startswith("temp"):
                    return base + forced_ext
        except Exception:
            pass

        # As a last resort, use current status text
        try:
            sv = getattr(self, "status_var", None)
            if sv is not None:
                s = sv.get()
                if isinstance(s, str) and s.strip():
                    s = self._sanitize_display_filename(s)
                    base = os.path.splitext(os.path.basename(s.strip()))[0]
                    if base and base.lower() not in ("temp", "texture", "image", "ready") and not base.lower().startswith("temp"):
                        return base + forced_ext
        except Exception:
            pass

        return "texture" + forced_ext


    def _get_export_bytes_for_index(self, index: int, kind_ext: str) -> bytes | None:
        """Get raw bytes for the selected file list entry (decompressing if needed).

        IMPORTANT: Match ArchiveTool's "File Size" (uncomp_size) behaviour so exports don't include
        block/sector padding bytes.
        """
        try:
            obj = self.file_paths[index]
        except Exception:
            obj = None

        # ArchiveFile object
        if obj is not None and hasattr(obj, "data"):
            try:
                data = obj.data
                if getattr(obj, "comp_flag", 0) != 0:
                    data = LZSS.lzss_decompress(data)

                # Enforce the true payload size (ArchiveTool "File Size")
                expected = 0
                try:
                    expected = int(getattr(obj, "uncomp_size", 0) or 0)
                except Exception:
                    expected = 0
                if expected <= 0:
                    try:
                        expected = int(getattr(obj, "block_size", 0) or 0)
                    except Exception:
                        expected = 0

                if expected > 0:
                    if len(data) > expected:
                        data = data[:expected]
                    elif len(data) < expected:
                        data = data + (b"\x00" * (expected - len(data)))

                return bytes(data)
            except Exception:
                return None

        # Standalone path
        if isinstance(obj, str) and obj and os.path.exists(obj):
            try:
                with open(obj, "rb") as f:
                    return f.read()
            except Exception:
                return None

        return None


        # Standalone path
        if isinstance(obj, str) and obj and os.path.exists(obj):
            try:
                with open(obj, "rb") as f:
                    return f.read()
            except Exception:
                return None

        return None

    def export_file_list_item(self, index: int):
        """Export the right-clicked file list entry, with correct label/ext."""
        ext = self._infer_texture_ext_for_index(index)
        is_piw = (ext == ".piw")
        title = "Export PIW File" if is_piw else "Export TIM2 File"
        forced_ext = ".piw" if is_piw else ".tm2"

        data = self._get_export_bytes_for_index(index, ext)
        if not data:
            messagebox.showerror("Error", "Failed to read the selected texture data.")
            return

        default_name = self._default_export_name_for_index(index, forced_ext)

        save_path = self._run_file_dialog_modal(
            filedialog.asksaveasfilename,
            title=title,
            defaultextension=forced_ext,
            initialfile=default_name,
            filetypes=([("PIW texture", "*.piw"), ("All files", "*.*")]
                      if is_piw else
                      [("TIM2 files", "*.tm2"), ("All files", "*.*")])
        )

        if save_path:
            # Force the correct extension if the user omitted it
            root, user_ext = os.path.splitext(save_path)
            if not user_ext:
                save_path = save_path + forced_ext
            try:
                with open(save_path, "wb") as f:
                    f.write(data)
            except Exception as e:
                messagebox.showerror("Error", f"Failed to export file: {str(e)}")

    def _rebuild_file_list_context_menu(self, index: int):
        """Rebuild the file list right-click menu so the export label is dynamic."""
        try:
            self.file_list_context_menu.delete(0, tk.END)
        except Exception:
            # If menu doesn't exist for some reason, recreate it
            self.file_list_context_menu = tk.Menu(self.root, tearoff=0)

        ext = self._infer_texture_ext_for_index(index)
        label = "Export PIW File..." if ext == ".piw" else "Export TIM2 File..."
        self.file_list_context_menu.add_command(
            label=label,
            command=lambda idx=index: self.export_file_list_item(idx)
        )


    def show_file_list_context_menu(self, event):
        """Show context menu for file list"""
        # Select the item under cursor
        index = self.file_listbox.nearest(event.y)
        self.file_listbox.selection_clear(0, tk.END)
        self.file_listbox.selection_set(index)


        # Rebuild menu so Export label matches selected file type
        self._rebuild_file_list_context_menu(index)

        try:
            self.file_list_context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.file_list_context_menu.grab_release()

    def browse_input(self):
        self.archive_mode = False
        # Keep current menu visibility; do not force File menu visible on Ctrl+O.
        filename = self._run_file_dialog_modal(filedialog.askopenfilename, 
            title="Select TIM2 file",
            filetypes=[("PIW texture", "*.piw"), ("TIM2 files", "*.tm2"), ("All files", "*.*")]
        )
        if filename:
            self.archive_mode = False  # Reset archive mode
            self.input_file = filename
            # Add single file to file list
            self.file_listbox.delete(0, tk.END)
            self.file_paths = []

            # Add the file to the list
            basename = os.path.basename(filename)
            self.file_listbox.insert(tk.END, basename)
            self.file_paths.append(filename)

            # Select the file in the list
            self.file_listbox.selection_set(0)

            self.load_and_preview()

    def browse_folder(self):
        """Browse for a folder containing TIM2 files"""
        folder = self._run_file_dialog_modal(filedialog.askdirectory, title="Select folder with TIM2 files")
        if folder:
            self.load_folder(folder)

    def load_folder(self, folder):
        """Load all TIM2 files from a folder"""
        self.archive_mode = False  # Reset archive mode
        # Keep current menu visibility; do not force File menu visible on Ctrl+O.
        # Clear current file list
        self.file_listbox.delete(0, tk.END)
        self.file_paths = []

        # Find all .tm2 files in the folder
        try:
            files = [f for f in os.listdir(folder) if f.lower().endswith(('.tm2', '.piw', '.bin'))]
            files.sort()  # Sort alphabetically

            if not files:
                messagebox.showinfo("No Files", "No TIM2 files found in the selected folder")
                return

            # Add files to listbox
            for filename in files:
                self.file_listbox.insert(tk.END, filename)
                self.file_paths.append(os.path.join(folder, filename))

            # Select and load the first file
            if self.file_paths:
                self.file_listbox.selection_set(0)
                self.input_file = self.file_paths[0]
                self.load_and_preview()

        except Exception as e:
            messagebox.showerror("Error", f"Failed to load folder: {str(e)}")

    def load_archive_file(self, archive_file, prepared=None):
        """Load and preview a TM2 file from archive"""
        if prepared is None:
            from koctool.ui.viewer_loading import load_viewer
            name=getattr(archive_file,'filename',None) or f'file{format_file_id(archive_file.index)}{archive_file.ext}'
            load_viewer(self,name,lambda:self._prepare_archive_texture(archive_file),
                lambda result:self.load_archive_file(archive_file,prepared=result),self._load_failed)
            return
        try:
            # Archive Explorer single-file view uses a compact UI (hide file list + File menu).
            # "View All Textures" keeps the file list visible.
            self._set_archive_ui_mode(bool(getattr(self, "compact_archive_ui", True)))

            # If we're in "View All Textures" (browse) mode, keep the left file list visible
            # and ALWAYS hide the File menu, even though _set_archive_ui_mode(False) would
            # normally re-insert it.
            if getattr(self, "lock_title_to_archive", False):
                try:
                    self.file_list_frame.grid()
                except Exception:
                    pass
                self._set_file_menu_visible(False)
            # Get the data
            prepared = prepared if prepared and 'pictures' in prepared else None
            data = prepared['data'] if prepared else archive_file.data

            # Decompress if needed
            if archive_file.comp_flag != 0 and not prepared:
                # IMPORTANT:
                # Do NOT strip trailing 0x00 bytes from the *compressed* stream.
                # Some valid LZSS streams legitimately end in 0x00 and trimming them
                # can corrupt/de-truncate the output (leading to short TIM2 payloads).
                data = LZSS.lzss_decompress(data)

            # Allocation bounds the decoded payload; it is not image padding.
            expected = int(getattr(archive_file, "uncomp_size", 0) or 0)
            if expected <= 0:
                expected = int(getattr(archive_file, "block_size", 0) or 0)

            if expected > 0:
                if archive_file.comp_flag:
                    if len(data) > expected:
                        raise ValueError('Texture expands beyond its declared allocation.')
                else:
                    if len(data) < expected:
                        raise ValueError('Texture storage is truncated.')
                    data = data[:expected]

            # Detect texture kind (TIM2 vs PIW)
            kind = self._detect_texture_kind(data, getattr(archive_file, 'filename', '') or getattr(archive_file, 'name', '') or '')

            if kind == "tm2":
                # Validate TIM2 signature
                if data[:4] != b'TIM2':
                    raise Exception("Not a valid TIM2 file")
            elif kind == "piw":
                if data[:4] != b'PiW\x00':
                    raise Exception("Not a valid PIW file")
            elif kind == "palette":
                from koctool.codecs.palette import parse_palette
                parse_palette(data)
            elif kind == 'cmp1':
                pass  # The bounded decoder below validates every member.
            elif kind == "kocbin":
                # KOC-style BIN / headerless TM2 blocks (custom header, CLUT-first blocks)
                ok = False
                try:
                    if hasattr(tm2, "is_koc_texture_bin") and tm2.is_koc_texture_bin(data):
                        ok = True
                except Exception:
                    pass
                if not ok:
                    try:
                        if hasattr(tm2, "is_headerless_tm2_block") and tm2.is_headerless_tm2_block(data):
                            ok = True
                    except Exception:
                        pass
                if not ok:
                    raise Exception("Not a supported texture BIN / headerless TM2 block")
            else:
                raise Exception("Unsupported texture type")

            # ---- NO TEMP FILE VERSION ----
            # Store archive references
            self.current_archive_file = archive_file
            self.current_archive_data = data

            # Remember active source type for dynamic export menu
            self._active_source_ext = '.cmp1' if kind == 'cmp1' else '.pal' if kind == 'palette' else '.piw' if kind == 'piw' else '.tm2'
            self._update_export_source_menu_state()

            # Store original archive basename for exports
            try:
                aname = getattr(archive_file, 'name', None) or getattr(archive_file, 'filename', None)
                if aname:
                    self.current_archive_basename = os.path.splitext(os.path.basename(str(aname)))[0]
                else:
                    self.current_archive_basename = None
            except Exception:
                self.current_archive_basename = None

            # Decode directly from memory (no temp files)
            if prepared and 'pictures' in prepared:
                self.images = [dict(picture) for picture in prepared['pictures']]
            else:
                self.images = self._read_texture_bytes(data)

            if self.images:
                self.current_image_index = 0
                self.create_thumbnails()
                self.show_image(0)


            # Update title/status with archive filename (or fallback)
            try:
                display_name = getattr(archive_file, 'filename', None) or f"file{format_file_id(archive_file.index)}{self._active_source_ext}"
                self.status_var.set(display_name)
                if not getattr(self, "lock_title_to_archive", False):
                    self._update_title(display_name)
            except Exception:
                pass

            # Use the displayed archive filename for export basenames (avoid temp/temp.tm2)
            try:
                _bn = os.path.splitext(os.path.basename(str(display_name)))[0]
                if _bn:
                    self.current_archive_basename = _bn
            except Exception:
                pass
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load file from archive: {str(e)}")
            import traceback
            traceback.print_exc()


    def _load_failed(self,exc):
        self.status_var.set('Error loading file')
        messagebox.showerror('Texture Viewer',str(exc),parent=self.root.winfo_toplevel())

    def _prepare_archive_texture(self,archive_file):
        data=archive_file.data
        if archive_file.comp_flag:data=LZSS.lzss_decompress(data)
        expected=int(archive_file.uncomp_size or archive_file.block_size or 0)
        if expected>0:
            if archive_file.comp_flag:
                if len(data)>expected:raise ValueError('Texture expands beyond its declared allocation.')
            else:
                if len(data)<expected:raise ValueError('Texture storage is truncated.')
                data=data[:expected]
        return {'data':data,'pictures':self._read_texture_bytes(data)}

    def open_archive(self):
        filename=self._run_file_dialog_modal(filedialog.askopenfilename,title='Select Archive file',
            filetypes=[('PS2 Archives','*.000 *.001'),('All files','*.*')])
        if not filename:return
        from koctool.ui.viewer_loading import load_viewer
        def work():
            files=parse_archive(filename);textures=[f for f in files if f.ext=='.tm2']
            return files,textures,self._prepare_archive_texture(textures[0]) if textures else None
        def loaded(result):
            self.archive_files,self.file_paths,prepared=result;self.archive_mode=True
            self.file_listbox.delete(0,tk.END)
            for f in self.file_paths:self.file_listbox.insert(tk.END,f'file{format_file_id(f.index)}.tm2')
            if self.file_paths:
                self.file_listbox.selection_set(0);self.load_archive_file(self.file_paths[0],prepared=prepared)
            else:self.status_var.set('No TM2 files found in archive')
        load_viewer(self,os.path.basename(filename),work,loaded,self._load_failed)

    def load_archive_files_from_external(self, archive_files, archive_name: str = "Archive"):
        """Load texture entries (TM2/PIW) from an already-parsed in-memory archive.

        This is used by ArchiveTool's "View All Textures" option so the viewer
        can show a list of all texture files without re-parsing from disk.
        """
        try:
            self.archive_files = list(archive_files or [])
            self.archive_mode = True
            self.current_archive = archive_name or "Archive"

            # "View All Textures" mode:
            # - keep the file list visible
            # - hide the File menu
            # - lock the title bar to the archive name (not per-file)
            self.lock_title_to_archive = True
            try:
                self.file_list_frame.grid()
            except Exception:
                pass
            self._set_file_menu_visible(False)
            self._update_title(None)

            # Build listbox from texture entries (TM2/PIW)
            self.file_listbox.delete(0, tk.END)
            self.file_paths = []

            tex_count = 0
            for f in self.archive_files:
                ext = (getattr(f, "ext", "") or "").lower()
                oext = (getattr(f, "original_ext", "") or "").lower()
                if ext in (".tm2", ".piw", ".pal", ".cmp1"):
                    use_ext = ext
                elif oext in (".tm2", ".piw", ".pal", ".cmp1"):
                    use_ext = oext
                else:
                    continue

                tex_count += 1
                # Prefer stored filename (AFS) if it already carries an extension; otherwise synthesize.
                display_name = getattr(f, "filename", None)
                if not display_name:
                    display_name = f"file{format_file_id(getattr(f, 'index', tex_count))}{use_ext}"
                else:
                    # Ensure it has the right extension for display consistency
                    if os.path.splitext(display_name)[1] == "":
                        display_name = display_name + use_ext

                self.file_listbox.insert(tk.END, display_name)
                self.file_paths.append(f)

            if tex_count == 0:
                messagebox.showinfo("No Texture Files", "No TM2 or PIW files found in the provided archive.")
                return

            # Select and load the first file
            self.file_listbox.selection_set(0)
            self.load_archive_file(self.file_paths[0])
# Keep a helpful title indicating which archive we're browsing
            try:
                self._update_title(self.current_archive)
            except Exception:
                pass
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load in-memory archive textures: {e}")

    def on_file_select(self, event):
        """Handle file selection from listbox"""
        selection = self.file_listbox.curselection()
        if selection:
            index = selection[0]
            # Update export menu based on selected file
            try:
                sel_path = self.file_paths[index] if hasattr(self, "file_paths") and index < len(self.file_paths) else ""
                sel_ext = os.path.splitext(str(sel_path))[1].lower()
                if sel_ext in (".tm2", ".piw"):
                    self._active_source_ext = sel_ext
            except Exception:
                pass
            self._update_export_source_menu_state()
            if self.archive_mode:
                # Loading from archive
                archive_file = self.file_paths[index]
                self.load_archive_file(archive_file)
            else:
                # Loading regular file
                self.input_file = self.file_paths[index]
                self.load_and_preview()

    def on_arrow_key(self, event):
        """Handle arrow key navigation in file list"""
        if not self.file_paths:
            return

        current_selection = self.file_listbox.curselection()
        if not current_selection:
            # No selection, select first item
            self.file_listbox.selection_set(0)
            self.file_listbox.see(0)
            return 'break'

        current_index = current_selection[0]

        if event.keysym == 'Up' and current_index > 0:
            # Move up
            new_index = current_index - 1
            self.file_listbox.selection_clear(0, tk.END)
            self.file_listbox.selection_set(new_index)
            self.file_listbox.see(new_index)

            # Load file based on mode
            if self.archive_mode:
                archive_file = self.file_paths[new_index]
                self.load_archive_file(archive_file)
            else:
                self.input_file = self.file_paths[new_index]
                self.load_and_preview()
            return 'break'

        elif event.keysym == 'Down' and current_index < len(self.file_paths) - 1:
            # Move down
            new_index = current_index + 1
            self.file_listbox.selection_clear(0, tk.END)
            self.file_listbox.selection_set(new_index)
            self.file_listbox.see(new_index)

            # Load file based on mode
            if self.archive_mode:
                archive_file = self.file_paths[new_index]
                self.load_archive_file(archive_file)
            else:
                self.input_file = self.file_paths[new_index]
                self.load_and_preview()
            return 'break'

        return 'break'

    def navigate_images(self, event):
        """Handle left/right arrow keys for navigating between images in multi-picture textures"""
        if not self.images or len(self.images) <= 1:
            return

        if event.keysym == 'Left' and self.current_image_index > 0:
            # Go to previous image
            self.current_image_index -= 1
            self.show_image(self.current_image_index)
        elif event.keysym == 'Right' and self.current_image_index < len(self.images) - 1:
            # Go to next image
            self.current_image_index += 1
            self.show_image(self.current_image_index)

    def on_enter_key(self, event):
        """Handle Enter key in file list"""
        selection = self.file_listbox.curselection()
        if selection:
            index = selection[0]
            self.input_file = self.file_paths[index]
            self.load_and_preview()
        return 'break'

    def save_indexed_png(self, img, palette, filename):
        """Save image as indexed PNG using the *actual* palette size (do not force 256).

        This is required for headerless PSMT4 textures that truly have a 16-colour CLUT.
        """
        from PIL import Image

        # Create indexed image
        indexed_img = Image.new('P', img.size)

        # Build palette data (RGB for PLTE) and alpha for tRNS
        palette_rgb = []
        transparency = []

        for color in palette:
            r, g, b, a = color
            palette_rgb.extend([int(r) & 0xFF, int(g) & 0xFF, int(b) & 0xFF])
            transparency.append(int(a) & 0xFF)

        # PIL accepts palette sizes < 256 as long as it's a multiple of 3.
        while (len(palette_rgb) % 3) != 0:
            palette_rgb.append(0)

        indexed_img.putpalette(palette_rgb)

        # Convert RGBA image pixels to indices (exact match; preserve first duplicate)
        pixels = list(img.getdata())
        color_to_index = {}
        for i, color in enumerate(palette):
            if color not in color_to_index:
                color_to_index[color] = i

        indices = []
        for pixel in pixels:
            indices.append(color_to_index.get(pixel, 0))

        indexed_img.putdata(indices)

        # Save with transparency sized to the actual palette length
        indexed_img.save(filename, transparency=bytes(transparency))

    def _run_file_dialog_modal(self, dialog_func, **kwargs):
        """Run a file dialog while disabling other tool windows (Windows-friendly modal behavior)."""
        # Ensure dialog is parented to this window
        if 'parent' not in kwargs or kwargs.get('parent') is None:
            kwargs['parent'] = self.root

        # Collect toplevels to disable (this viewer + optional parent/owner)
        to_disable = []
        seen = set()
        for w in [getattr(self, 'root', None), getattr(self, 'window', None), getattr(self, 'parent_window', None),
                  getattr(self, 'parent', None), getattr(self, 'master', None)]:
            try:
                if w is None:
                    continue
                tl = w.winfo_toplevel()
                if str(tl) not in seen and tl.winfo_exists():
                    seen.add(str(tl))
                    to_disable.append(tl)
            except Exception:
                pass

        # Also disable other top-levels owned by the same root (e.g., ArchiveTool behind)
        try:
            base = getattr(self, 'root', None)
            if base is not None:
                base_tl = base.winfo_toplevel()
                for child in base_tl.winfo_children():
                    try:
                        if isinstance(child, tk.Toplevel):
                            tl = child.winfo_toplevel()
                            if str(tl) not in seen and tl.winfo_exists():
                                seen.add(str(tl))
                                to_disable.append(tl)
                    except Exception:
                        pass
        except Exception:
            pass

        # Disable, run dialog, re-enable
        disabled = []
        try:
            for tl in to_disable:
                try:
                    tl.attributes('-disabled', True)
                    disabled.append(tl)
                except Exception:
                    pass
            result = dialog_func(**kwargs)
        finally:
            for tl in disabled:
                try:
                    tl.attributes('-disabled', False)
                except Exception:
                    pass
            try:
                self.root.focus_force()
            except Exception:
                pass
        return result

    def _get_current_png_basename(self) -> str:
        """Best-effort basename for PNG exports.

        When viewing from Archive Explorer, the actual working file is often
        temp/temp.tm2, so we prefer the original archive filename when available.
        """
        # 1) Archive-provided original basename
        bn = getattr(self, "current_archive_basename", None)
        if isinstance(bn, str) and bn.strip():
            return bn.strip()

        # 2) Current selection in the left file list (folder mode / view-all mode)
        try:
            if hasattr(self, "file_listbox"):
                sel = self.file_listbox.curselection()
                if sel:
                    name = self.file_listbox.get(sel[0])
                    if isinstance(name, str) and name.strip():
                        return os.path.splitext(os.path.basename(name.strip()))[0]
        except Exception:
            pass

        # 1b) ArchiveFile object index/filename fallback (covers single-texture view where listbox is hidden)
        try:
            af = getattr(self, "current_archive_file", None)
            if af is not None:
                # Prefer an explicit filename if present
                nm = getattr(af, "filename", None) or getattr(af, "name", None)
                if isinstance(nm, str) and nm.strip():
                    bn2 = os.path.splitext(os.path.basename(nm.strip()))[0]
                    if bn2 and bn2.lower() not in ("temp", "texture", "image"):
                        return bn2
                # Otherwise fall back to file{index}
                idx = getattr(af, "index", None)
                if isinstance(idx, int) and idx > 0:
                    return f"file{format_file_id(idx)}"
        except Exception:
            pass

        # 3) Fallback: input_file basename (but avoid temp/temp.tm2)
        try:
            if getattr(self, "input_file", ""):
                _bn = os.path.splitext(os.path.basename(self.input_file))[0]
                if _bn and _bn.lower() not in ("temp", "texture", "image"):
                    return _bn
        except Exception:
            pass

        return "image"


    def _get_current_tm2_basename(self) -> str:
        """Best-effort basename for TIM2 exports.

        Avoids temp/temp.tm2 and generic fallbacks like 'texture' where possible.
        """
        # 1) Archive-provided original basename
        try:
            bn = getattr(self, "current_archive_basename", None)
            if isinstance(bn, str):
                bn = bn.strip()
                if bn and bn.lower() not in ("temp", "texture", "image"):
                    return bn
        except Exception:
            pass

        # 2) Current selection in the left file list
        try:
            if hasattr(self, "file_listbox"):
                sel = self.file_listbox.curselection()
                if sel:
                    name = self.file_listbox.get(sel[0])
                    if isinstance(name, str) and name.strip():
                        bn = os.path.splitext(os.path.basename(name.strip()))[0]
                        if bn and bn.lower() not in ("temp", "texture", "image"):
                            return bn
        except Exception:
            pass

        # 3) input_file basename (avoid temp/temp.tm2)
        try:
            in_path = getattr(self, "input_file", "")
            if isinstance(in_path, str) and in_path:
                bn = os.path.splitext(os.path.basename(in_path))[0]
                if bn and bn.lower() not in ("temp", "texture", "image"):
                    return bn
        except Exception:
            pass

        # 4) Status text (sometimes carries original name)
        try:
            sv = getattr(self, "status_var", None)
            if sv is not None:
                txt = sv.get()
                if isinstance(txt, str) and txt.strip():
                    bn = os.path.splitext(os.path.basename(txt.strip()))[0]
                    if bn and bn.lower() not in ("temp", "texture", "image", "ready"):
                        return bn
        except Exception:
            pass

        return "file"


    def _get_effective_color_count(self, img_info):
        from koctool.ui.palette import effective_color_count
        return effective_color_count(img_info)



    def export_palette_psp(self):
        """Export the current texture's palette as a PSP7 .PAL (JASC-PAL text, CRLF) file."""
        if not self.images or self.current_image_index >= len(self.images):
            messagebox.showwarning("Warning", "No image loaded")
            return

        img_info = self.images[self.current_image_index]
        palette = img_info.get('palette', None)

        if not palette:
            messagebox.showinfo("No Palette", "This texture has no palette to export (direct-color texture).")
            return

        # Default filename
        base_name = self._get_current_png_basename()
        if len(self.images) > 1:
            default_name = f"{base_name}_{self.current_image_index + 1}.pal"
        else:
            default_name = f"{base_name}.pal"

        filename = self._run_file_dialog_modal(
            filedialog.asksaveasfilename,
            title="Export Palette (PSP7 .PAL)",
            initialfile=default_name,
            defaultextension=".pal",
            filetypes=[("PaintShop Pro Palette", "*.pal"), ("All files", "*.*")]
        )
        if not filename:
            return

        # PaintShop Pro uses the text-based JASC-PAL format:
        # JASC-PAL
        # 0100
        # <count>
        # r g b
        try:
            # Detect PSMT4 from the actual indexed pixel payload size (most reliable here)
            w = int(img_info.get('width', 0) or 0)
            h = int(img_info.get('height', 0) or 0)
            image_size = int(img_info.get('image_size', 0) or 0)
            clut_size = int(img_info.get('clut_size', 0) or 0)
            is_psmt4 = (clut_size > 0 and w > 0 and h > 0 and image_size == (w * h) // 2)

            # Use the effective palette size (handles 32-entry CLUTs that are logically 16 colours).
            declared = self._get_effective_color_count(img_info)
            declared = declared if declared > 0 else len(palette)

            if is_psmt4:
                # Legacy requirement: many PSP tools dislike 32-entry palettes, so we pad PSMT4(32) to 256.
                # But for true 16-col headerless palettes, keep it as 16 (user requirement).
                target_count = 16 if declared <= 16 else 256
            else:
                target_count = min(declared, len(palette))

            rgb_lines = []
            # Only use the "real" palette entries (don't include any decode padding)
            for c in palette[:min(declared, len(palette))]:
                try:
                    r, g, b, a = c
                except Exception:
                    r, g, b = c[0], c[1], c[2]
                r = max(0, min(255, int(r)))
                g = max(0, min(255, int(g)))
                b = max(0, min(255, int(b)))
                rgb_lines.append(f"{r} {g} {b}")

            if target_count == 256:
                # Pad out to 256 (black) if needed.
                while len(rgb_lines) < 256:
                    rgb_lines.append("0 0 0")
                if len(rgb_lines) > 256:
                    rgb_lines = rgb_lines[:256]
            else:
                # Trim to the exact palette size requested (e.g. 16)
                rgb_lines = rgb_lines[:target_count]

            # Write with CRLF line endings to match PSP7 .PAL expectations
            content = "JASC-PAL\r\n" + "0100\r\n" + f"{len(rgb_lines)}\r\n" + "\r\n".join(rgb_lines) + "\r\n"
            with open(filename, "wb") as f:
                f.write(content.encode("ascii", errors="strict"))

            self.status_var.set(f"Palette saved to {os.path.basename(filename)}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to export palette: {str(e)}")



    def save_current_image(self):
        if not self.images or self.current_image_index >= len(self.images):
            messagebox.showwarning("Warning", "No image loaded")
            return

        
        # Generate default filename
        if self.archive_mode and hasattr(self, 'current_archive_file'):
            # Use archive file index for filename
            base_name = (getattr(self, 'current_archive_basename', None) or f"file{format_file_id(self.current_archive_file.index)}")
            if len(self.images) > 1:
                default_name = f"{base_name}_{self.current_image_index + 1}.png"
            else:
                default_name = f"{base_name}.png"
        elif self.input_file:
            base_name = (getattr(self, 'current_archive_basename', None) or os.path.splitext(os.path.basename(self.input_file))[0])
            if len(self.images) > 1:
                default_name = f"{base_name}_{self.current_image_index + 1}.png"
            else:
                default_name = f"{base_name}.png"
        else:
            default_name = "image.png"
        filename = self._run_file_dialog_modal(filedialog.asksaveasfilename, 
            title="Export As PNG",
            initialfile=default_name,
            defaultextension=".png",
            filetypes=[("PNG files", "*.png"), ("All files", "*.*")]
        )

        if filename:
            try:
                img_info = self.images[self.current_image_index]
                img_to_save = img_info['pil_image'].copy()

                # Apply transparency options if checked (same logic as preview)
                modified_palette = None
                if img_to_save.mode == 'RGBA':
                    if self.ignore_ps2_transparency_var.get():
                        # Expand PS2 alpha range (0–128) to standard 0–255 (a==0 stays 0; otherwise a*2 capped)
                        data = img_to_save.getdata()
                        new_data = [(r, g, b, (0 if a == 0 else (255 if a >= 128 else min(255, a * 2)))) for r, g, b, a in data]
                        img_to_save.putdata(new_data)
                        # Also modify palette if present
                        if 'palette' in img_info and img_info['palette']:
                            modified_palette = [(r, g, b, (0 if a == 0 else (255 if a >= 128 else min(255, a * 2)))) for r, g, b, a in img_info['palette']]
                    elif self.ignore_all_transparency_var.get():
                        # Change all alpha values to 0xFF (255)
                        data = img_to_save.getdata()
                        new_data = [(r, g, b, 255) for r, g, b, a in data]
                        img_to_save.putdata(new_data)
                        # Also modify palette if present
                        if 'palette' in img_info and img_info['palette']:
                            modified_palette = [(r, g, b, 255) for r, g, b, a in img_info['palette']]

                # Save with palette for indexed formats
                if 'palette' in img_info and img_info['palette']:
                    palette_to_use = modified_palette if modified_palette else img_info['palette']

                    # IMPORTANT: For headerless PSMT4 16-colour textures, the palette is truly 16 entries.
                    # Use the declared color_count to avoid exporting a 256-entry PNG palette.
                    try:
                        declared = self._get_effective_color_count(img_info)
                    except Exception:
                        declared = 0
                    if declared > 0 and declared < len(palette_to_use):
                        palette_to_use = palette_to_use[:declared]

                    self.save_indexed_png(img_to_save, palette_to_use, filename)
                else:
                    img_to_save.save(filename)

                self.status_var.set(f"Image saved to {os.path.basename(filename)}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to save image: {str(e)}")

    def save_all_images(self):
        if not self.images:
            messagebox.showwarning("Warning", "No images loaded")
            return

        directory = self._run_file_dialog_modal(filedialog.askdirectory, title="Select output directory")

        if directory:
            try:
                base_name = self._get_current_png_basename()

                for i, img_info in enumerate(self.images):
                    # Generate filename without "img_" prefix
                    if len(self.images) > 1:
                        img_filename = f"{base_name}_{i+1}.png"
                    else:
                        img_filename = f"{base_name}.png"

                    img_path = os.path.join(directory, img_filename)
                    img_to_save = img_info['pil_image'].copy()

                    # Apply transparency options if checked
                    if img_to_save.mode == 'RGBA':
                        if self.ignore_ps2_transparency_var.get():
                            # Expand PS2 alpha range (0–128) to standard 0–255 (a==0 stays 0; otherwise a*2 capped)
                            data = img_to_save.getdata()
                            new_data = [(r, g, b, (0 if a == 0 else (255 if a >= 128 else min(255, a * 2)))) for r, g, b, a in data]
                            img_to_save.putdata(new_data)
                        elif self.ignore_all_transparency_var.get():
                            # Change all alpha values to 0xFF (255)
                            data = img_to_save.getdata()
                            new_data = [(r, g, b, 255) for r, g, b, a in data]
                            img_to_save.putdata(new_data)

                    # Save with palette for indexed formats
                    if 'palette' in img_info and img_info['palette']:
                        palette_to_use = img_info['palette']
                        try:
                            declared = self._get_effective_color_count(img_info)
                        except Exception:
                            declared = 0
                        if declared > 0 and declared < len(palette_to_use):
                            palette_to_use = palette_to_use[:declared]
                        self.save_indexed_png(img_to_save, palette_to_use, img_path)
                    else:
                        img_to_save.save(img_path)

                self.status_var.set(f"Saved {len(self.images)} images to {os.path.basename(directory)}")
                messagebox.showinfo("Success", f"Saved {len(self.images)} images to {directory}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to save images: {str(e)}")
    # ---------------------------
    # PIW Texture Support
    # ---------------------------
    def _detect_texture_kind(self, data: bytes, path: str = "") -> str:
        """Return tm2, piw, palette, or kocbin based on validated content."""
        if data[:4] == b'CMP1':
            return 'cmp1'
        if len(data) >= 1040 and data[:1] and data[0] & 15 == 1 and data[10:16] == bytes(6):
            from koctool.codecs.palette import parse_palette
            try:
                parse_palette(data)
                return 'palette'
            except ValueError:
                pass
        try:
            if data and (data[:4] == b'TIM2' or (len(data) >= 5 and data[:5] == b'\xFFTIM2')):
                return "tm2"
            if data and data[:4] == b'PiW\x00':
                return "piw"
            # Custom BIN texture format used by some KOC-era games
            if data and hasattr(tm2, "is_koc_texture_bin") and tm2.is_koc_texture_bin(data):
                return "kocbin"
            # ArchiveTool-style strict headerless TM2 blocks (0x40 0x1A marker)
            if data and hasattr(tm2, "is_headerless_tm2_block") and tm2.is_headerless_tm2_block(data):
                return "kocbin"
        except Exception:
            pass

        # Fallback to extension (only accept .bin if it matches the heuristic)
        try:
            ext = os.path.splitext(path or "")[1].lower()
            if ext == ".piw":
                return "piw"
            if ext == ".bin" and data and hasattr(tm2, "is_koc_texture_bin") and tm2.is_koc_texture_bin(data):
                return "kocbin"
            if ext == ".tm2" and data and hasattr(tm2, "is_headerless_tm2_block") and tm2.is_headerless_tm2_block(data):
                return "kocbin"
        except Exception:
            pass
        return "tm2"

    def read_piw_bytes(self, data: bytes, source_name: str = "<buffer>"):
        return piw.read_piw_bytes(data, source_name=source_name)

    def read_piw_file(self, filename: str):
        return piw.read_piw_file(filename)

    def _read_texture_file(self, filename: str):
        """Read either TIM2 (.tm2) or PIW (.piw) from disk into the standard self.images list format."""
        with open(filename, "rb") as f:
            raw = f.read()
        return self._read_texture_bytes(raw, filename)

    def _read_texture_bytes(self, data: bytes, source_name: str = "<buffer>"):
        """Read either TIM2 (.tm2) or PIW (.piw) from bytes."""
        if data[:4] == b'CMP1':
            from koctool.codecs.cmp1 import pictures
            return pictures(data)
        kind = self._detect_texture_kind(data, source_name)
        if kind == 'palette':
            from koctool.codecs.palette import palette_picture
            return [palette_picture(data)]
        if kind == "piw":
            return self.read_piw_bytes(data, source_name=source_name)
        if kind == "kocbin":
            return tm2.read_koc_bin_bytes(data, source_name=source_name)
        return self.read_tim2_bytes(data, source_name=source_name)



    def load_and_preview(self):
        if not self.input_file:
            return


        # Update export menu based on current input file
        try:
            ext = os.path.splitext(str(self.input_file))[1].lower()
            if ext in ('.tm2', '.piw', '.cmp1', '.pal'):
                self._active_source_ext = ext
        except Exception:
            pass
        self._update_export_source_menu_state()

        filename=self.input_file
        from koctool.ui.viewer_loading import load_viewer
        def loaded(images):
            self.images=images
            if self.images:
                self.current_image_index=0;self.create_thumbnails();self.show_image(0)
                self.image_canvas.itemconfig(self.empty_text_id,state='hidden')
                basename=os.path.basename(filename)
                if not basename.lower().startswith('temp'):self.status_var.set(basename)
            else:
                self.format_label.config(text='Format: ');self.size_label.config(text='Size: ');self.colors_label.config(text='Colors: ')
                self.image_canvas.delete('all');self.status_var.set('No images found')
        load_viewer(self,os.path.basename(filename),lambda:self._read_texture_file(filename),loaded,self._load_failed)


    def save_tm2_file(self):
        """Export the currently loaded TIM2 file to disk.

        Works for:
          - archive-loaded TM2s (uses the original bytes held in memory when available)
          - standalone TM2s (copies from the input file path)
        """
        # Prefer original archive bytes if present (even if archive_mode is False due to temp paths)
        data = getattr(self, 'current_archive_data', None)

        if not data:
            # Fallback: read from the currently loaded file on disk
            in_path = getattr(self, 'input_file', None)
            if not in_path or not os.path.exists(in_path):
                messagebox.showwarning("No File", "No TM2 file is currently loaded.")
                return
            try:
                with open(in_path, 'rb') as f:
                    data = f.read()
            except Exception as e:
                messagebox.showerror("Error", f"Failed to read TM2 file: {str(e)}")
                return


        # If this came from an archive entry, enforce the ArchiveTool "File Size" (uncomp_size) on export.
        # This prevents writing trailing padding bytes that may exist in block-aligned archive storage.
        af = getattr(self, 'current_archive_file', None)
        if af is not None:
            try:
                expected = int(getattr(af, "uncomp_size", 0) or 0)
            except Exception:
                expected = 0
            if expected <= 0:
                # Fallbacks (some callers may use different attribute names)
                for attr in ("file_size", "size", "orig_size"):
                    try:
                        expected = int(getattr(af, attr, 0) or 0)
                        if expected > 0:
                            break
                    except Exception:
                        pass
            if expected > 0:
                if len(data) > expected:
                    data = data[:expected]
                elif len(data) < expected:
                    data = data + (b"\x00" * (expected - len(data)))

        base_name = self._get_current_tm2_basename()
        ext = ".piw" if (data[:4] == b"PiW\x00") else ".tm2"
        default_name = f"{base_name}{ext}"

        save_path = self._run_file_dialog_modal(
            filedialog.asksaveasfilename,
            title="Export Texture File",
            defaultextension='.tm2',
            initialfile=default_name,
            filetypes=[("PIW texture", "*.piw"), ("TIM2 files", "*.tm2"), ("All files", "*.*")]
        )

        if save_path:
            try:
                with open(save_path, 'wb') as f:
                    f.write(data)
                messagebox.showinfo("Success", f"TIM2 file saved to:\n{save_path}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to save file: {str(e)}")


    
    def lzss_compress(self, data: bytes) -> bytes:
        """Compress bytes using LZSS from LZSS.py (payload-only)."""
        return LZSS.lzss_compress(data)

    def compress_tm2_file(self):
        """Compress a file using the same routine/UX as KOCTool.py (LZSS -> .comp).

        Notes:
        - The progress dialog is determinate and supports Cancel.
        - Cancel does not interrupt the LZSS call mid-flight, but guarantees no output is written.
        """
        input_path = self._run_file_dialog_modal(
            filedialog.askopenfilename,
            title="Select file to compress",
            filetypes=[("All files", "*.*")]
        )
        if not input_path:
            return

        default_output = os.path.splitext(input_path)[0] + ".comp"

        output_path = self._run_file_dialog_modal(
            filedialog.asksaveasfilename,
            title="Save compressed file as",
            defaultextension=".comp",
            initialfile=os.path.basename(default_output),
            filetypes=[("Compressed files", "*.comp"), ("All files", "*.*")]
        )
        if not output_path:
            return

        prog = ProgressDialog(
            self.root,
            title="Compressing File",
            message=f"Compressing:\n\n{os.path.basename(input_path)}",
            show_cancel=True,
            mode="determinate",
        )
        prog.set_progress(0)

        cancel_flag = {"cancelled": False}
        progress_state = {"done": False}
        tick_job = {"id": None}

        def _stop_tick_job():
            try:
                if tick_job["id"] is not None:
                    self.root.after_cancel(tick_job["id"])
                    tick_job["id"] = None
            except Exception:
                pass

        def on_cancel():
            # Cannot safely interrupt LZSS mid-flight, but we can:
            # - stop progress updates immediately
            # - suppress writing output
            # - suppress success message
            cancel_flag["cancelled"] = True
            progress_state["done"] = True
            _stop_tick_job()
            try:
                prog.set_text("Cancelling...")
            except Exception:
                pass

        # Wire cancel button
        try:
            prog.set_cancel_callback(on_cancel)
        except Exception:
            pass

        def tick_progress():
            if progress_state["done"] or cancel_flag["cancelled"]:
                return

            try:
                v = float(prog.pb["value"])
            except Exception:
                v = 0.0

            v = min(95.0, v + 1.0)
            try:
                prog.set_progress(v)
            except Exception:
                pass

            tick_job["id"] = self.root.after(120, tick_progress)

        tick_job["id"] = self.root.after(120, tick_progress)

        def worker():
            err = None
            orig_size = 0
            comp_size = 0
            ratio = 0.0

            try:
                def set_msg(msg: str):
                    try:
                        prog.set_text(msg)
                    except Exception:
                        pass

                with open(input_path, "rb") as f:
                    data = f.read()

                if cancel_flag["cancelled"]:
                    err = "cancelled"
                    return

                set_msg(f"Compressing:\n\n{os.path.basename(input_path)}")

                compressed_data = self.lzss_compress(data)

                if cancel_flag["cancelled"]:
                    err = "cancelled"
                    return

                set_msg(f"Writing output file:\n\n{os.path.basename(output_path)}")

                if cancel_flag["cancelled"]:
                    err = "cancelled"
                    return

                with open(output_path, "wb") as f:
                    f.write(compressed_data)

                orig_size = len(data)
                comp_size = len(compressed_data)
                ratio = (comp_size / orig_size) * 100 if orig_size else 0.0

            except Exception as e:
                err = e

            finally:
                def finish():
                    progress_state["done"] = True
                    _stop_tick_job()

                    try:
                        prog.set_progress(100)
                    except Exception:
                        pass

                    try:
                        prog.close()
                    except Exception:
                        pass

                    if cancel_flag["cancelled"] or (isinstance(err, str) and err == "cancelled"):
                        try:
                            messagebox.showinfo("Cancelled", "Compression cancelled.", parent=self.root)
                        except Exception:
                            pass
                        return

                    if err:
                        messagebox.showerror("Error", f"Compression failed:\n{err}", parent=self.root)
                        return

                    message = (
                            f"Compression successful!\n\n"
                            f"Original size: {orig_size:,} bytes\n"
                            f"Compressed size: {comp_size:,} bytes\n"
                            f"Compression ratio: {ratio:.1f}%\n"
                            f"Space saved: {orig_size - comp_size:,} bytes"
                    )
                    messagebox.showinfo("Success", message, parent=self.root)

                    try:
                        self.root.lift()
                        self.root.focus_force()
                    except Exception:
                        pass

                self.root.after(0, finish)

        threading.Thread(target=worker, daemon=True).start()


    def _detect_tim2_family(self, data: bytes) -> str | None:
        """Return 'KOC2' for standard TIM2/PIW, 'KOC1' for headerless KOC1-style textures."""
        try:
            if not data:
                return None
            if data[:4] == b'TIM2' or data[:4] == b'PiW\x00' or (len(data) >= 5 and data[:5] == b'\xFFTIM2'):
                return 'KOC2'
            if hasattr(tm2, 'is_headerless_tm2_block') and tm2.is_headerless_tm2_block(data):
                return 'KOC1'
            if hasattr(tm2, 'is_koc_texture_bin') and tm2.is_koc_texture_bin(data):
                return 'KOC1'
        except Exception:
            pass
        return None

    def _read_tim2_family_pictures(self, data: bytes, family: str):
        """Read pictures from either a standard TIM2 container or KOC1 headerless texture container."""
        if family == 'KOC2':
            if hasattr(tm2, 'read_tim2_bytes'):
                return tm2.read_tim2_bytes(data, '<buffer>')
            return self.read_tim2_bytes(data, '<buffer>')
        if family == 'KOC1':
            if hasattr(tm2, 'read_koc_bin_bytes'):
                return tm2.read_koc_bin_bytes(data, '<buffer>')
            raise ValueError('KOC1 texture reader not available')
        raise ValueError(f'Unsupported TIM2 family: {family}')

    def _ensure_picture_raw_payloads(self, pictures):
        """Best-effort fill raw payloads for conversion when the reader did not provide them."""
        fixed = []
        for pic in pictures or []:
            item = dict(pic)
            if item.get('raw_image_data') is not None:
                fixed.append(item)
                continue

            mode = item.get('storage_mode') or item.get('format') or 'INDEX8'
            width = int(item.get('width', 0) or 0)
            height = int(item.get('height', 0) or 0)
            palette = item.get('palette') or []
            pil_img = item.get('pil_image')
            if pil_img is None:
                raise ValueError('Missing image payload for conversion')

            if mode == 'INDEX4':
                rgba = pil_img.convert('RGBA')
                indices = []
                pal16 = list(palette[:16])
                while len(pal16) < 16:
                    pal16.append((0, 0, 0, 0))
                lookup = {tuple(map(int, c)): i for i, c in enumerate(pal16)}
                for px in rgba.getdata():
                    indices.append(lookup.get(tuple(map(int, px)), 0) & 0x0F)
                raw_image, raw_clut = self.encode_psmt4_from_indexed(indices, pal16 + [(0,0,0,0)] * 16, width, height)
                item['raw_image_data'] = raw_image
                item['raw_clut_data'] = raw_clut
                item.setdefault('clut_type', 0x43)
                item.setdefault('image_type', 0x09)
            elif mode == 'INDEX8':
                rgba = pil_img.convert('RGBA')
                pal = list(palette[:256])
                while len(pal) < 256:
                    pal.append((0, 0, 0, 0))
                lookup = {tuple(map(int, c)): i for i, c in enumerate(pal)}
                indices = [lookup.get(tuple(map(int, px)), 0) & 0xFF for px in rgba.getdata()]
                raw_image, raw_clut = self.encode_psmt8_from_indexed(indices, pal, width, height)
                item['raw_image_data'] = raw_image
                item['raw_clut_data'] = raw_clut
                item.setdefault('clut_type', 0x03 if len(pal) > 32 else 0x43)
                item.setdefault('image_type', 0x0A)
            elif mode == 'RGBA32':
                item['raw_image_data'] = self.encode_psmct32(list(pil_img.convert('RGBA').getdata()), width, height)
                item['raw_clut_data'] = b''
                item.setdefault('clut_type', 0x00)
                item.setdefault('image_type', 0x00)
            else:
                raise ValueError(f'Unsupported picture mode for conversion: {mode}')
            fixed.append(item)
        return fixed

    def show_tim2_convert_dialog(self, source_name: str, source_family: str, pictures):
        """Simple settings dialog for KOC1 <-> KOC2 TIM2 conversion."""
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title('Convert TIM2')
        window_header(dialog,'Convert Texture Format')
        dialog.transient(self.root)
        dialog.grab_set()

        result = {}

        main = ttk.Frame(dialog, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        info = ttk.LabelFrame(main, text='Source', padding=12)
        info.pack(fill=tk.X)
        ttk.Label(info, text=f'File: {os.path.basename(source_name)}', anchor='w').pack(fill=tk.X)
        ttk.Label(info, text=f'Format: {source_family}', anchor='w').pack(fill=tk.X)
        ttk.Label(info, text=f'Pictures: {len(pictures)}', anchor='w').pack(fill=tk.X)

        target_frame = ttk.LabelFrame(main, text='Convert To', padding=12)
        target_frame.pack(fill=tk.X, pady=(8, 0))
        target_var = tk.StringVar(value=('KOC1' if source_family == 'KOC2' else 'KOC2'))
        ttk.Radiobutton(target_frame, text='KOC1 (headerless/custom)', variable=target_var, value='KOC1').pack(anchor=tk.W)
        ttk.Radiobutton(target_frame, text='KOC2 (standard TIM2)', variable=target_var, value='KOC2').pack(anchor=tk.W)

        def on_ok():
            result['target_family'] = target_var.get()
            dialog.destroy()

        def on_cancel():
            dialog.destroy()

        dialog_actions(dialog,primary=('Convert',on_ok),cancel=('Cancel',on_cancel))
        dialog.bind('<Escape>',lambda event:on_cancel())

        dialog.update_idletasks()
        req_w = dialog.winfo_reqwidth()
        req_h = dialog.winfo_reqheight()
        try:
            self.root.update_idletasks()
            px = self.root.winfo_rootx()
            py = self.root.winfo_rooty()
            pw = self.root.winfo_width()
            ph = self.root.winfo_height()
            x = px + max(0, (pw - req_w) // 2)
            y = py + max(0, (ph - req_h) // 2)
        except Exception:
            x = y = 100
        dialog.geometry(f'{req_w}x{req_h}+{x}+{y}')
        dialog.resizable(False, False)
        show_centered(dialog)
        dialog.lift()
        dialog.focus_force()
        self.root.wait_window(dialog)
        return result if result else None

    def convert_tim2_format(self):
        """Convert between KOC1 headerless textures and KOC2 standard TIM2 containers."""
        source_path = self._run_file_dialog_modal(
            filedialog.askopenfilename,
            title='Select texture file to convert',
            filetypes=[('Texture files', '*.tm2 *.piw *.bin'), ('All files', '*.*')]
        )
        if not source_path:
            return

        try:
            with open(source_path, 'rb') as f:
                data = f.read()

            source_family = self._detect_tim2_family(data)
            if not source_family:
                raise ValueError('The selected file is not a supported KOC1/KOC2 TIM2 texture container.')

            pictures = self._read_tim2_family_pictures(data, source_family)
            pictures = self._ensure_picture_raw_payloads(pictures)

            settings = self.show_tim2_convert_dialog(source_path, source_family, pictures)
            if not settings:
                return

            target_family = settings.get('target_family')
            if target_family == source_family:
                out_data = data
            elif target_family == 'KOC2':
                if hasattr(tm2, 'build_tim2_pictures'):
                    out_data = tm2.build_tim2_pictures(pictures)
                else:
                    out_data = self.build_tim2_pictures(pictures)
            elif target_family == 'KOC1':
                if hasattr(tm2, 'build_koc1_headerless_file'):
                    out_data = tm2.build_koc1_headerless_file(pictures)
                else:
                    out_data = self.build_koc1_headerless_file(pictures)
            else:
                raise ValueError(f'Unsupported target family: {target_family}')

            base = os.path.splitext(os.path.basename(source_path))[0]
            default_name = f'{base}_{target_family.lower()}.tm2'
            save_path = self._run_file_dialog_modal(
                filedialog.asksaveasfilename,
                title='Save converted texture',
                defaultextension='.tm2',
                initialfile=default_name,
                filetypes=[('Texture files', '*.tm2'), ('All files', '*.*')]
            )
            if not save_path:
                return
            if not save_path.lower().endswith('.tm2'):
                save_path += '.tm2'

            with open(save_path, 'wb') as f:
                f.write(out_data)

            self.status_var.set(f'Converted {os.path.basename(source_path)} -> {os.path.basename(save_path)}')
            messagebox.showinfo('Success', f'Converted texture saved to\n{save_path}')
        except Exception as e:
            messagebox.showerror('Error', f'Failed to convert TIM2: {str(e)}')
            import traceback
            traceback.print_exc()

    def convert_png_to_tm2(self):

        """Convert PNG to TM2 format with settings dialog"""
        # Open PNG file
        png_path = self._run_file_dialog_modal(filedialog.askopenfilename, 
            title="Select PNG file to convert",
            filetypes=[("PNG files", "*.png"), ("All files", "*.*")]
        )

        if not png_path:
            return

        try:
            # Load PNG image
            png_img = Image.open(png_path)

            # Get default settings from current loaded TM2 (if any)
            default_mode = "INDEX4"  # default indexed 4-bit
            default_colors = 32

            if self.images and len(self.images) > 0:
                current_img = self.images[self.current_image_index]
                default_mode = current_img.get('storage_mode') or current_img.get('format') or "INDEX4"
                default_colors = current_img['color_count']

            # Show settings dialog
            settings = self.show_tm2_settings_dialog(png_img, default_mode, default_colors)

            if not settings:
                return  # User cancelled

            # Convert PNG to TM2
            tm2_data = self.create_tm2_from_png(png_img, settings)

            # Ask where to save
            default_name = os.path.splitext(os.path.basename(png_path))[0] + ".tm2"
            save_path = self._run_file_dialog_modal(filedialog.asksaveasfilename, 
                title="Export Texture File",
                defaultextension='.tm2',
                initialfile=default_name,
                filetypes=[("TM2 files", "*.tm2"), ("All files", "*.*")]
            )

            if save_path:
                with open(save_path, 'wb') as f:
                    f.write(tm2_data)
                messagebox.showinfo("Success", f"TM2 file created successfully!\n{save_path}")

        except Exception as e:
            messagebox.showerror("Error", f"Failed to convert PNG to TM2: {str(e)}")
            import traceback
            traceback.print_exc()

    def show_tm2_settings_dialog(self, png_img, default_mode, default_colors):
        from koctool.ui.texture_conversion_dialog import show_texture_settings
        return show_texture_settings(self.root,png_img,default_mode,default_colors)

    def create_tm2_from_png(self, png_img, settings):
        """Create TM2 file data from PNG image"""
        width = settings['width']
        height = settings['height']
        mode = settings['mode']
        color_count = settings['colors']

        # For PSMT8, some TIM2s use 32-color CLUTs. Honor the requested color_count when sensible.
        target_colors_psmt8 = 32 if color_count == 32 else 256

        # Check if PNG is already indexed (from TM2 export)
        if png_img.mode == 'P' and mode in ("INDEX4", "INDEX8"):
            # PNG is indexed - preserve exact palette and indices
            palette_data = png_img.getpalette() or []
            transparency = png_img.info.get('transparency', None)
            indices = list(png_img.getdata())

            # Reconstruct RGBA palette
            palette = []
            # Build only as many palette entries as requested (16 for PSMT4; 32/256 for PSMT8)
            pal_n = (32 if mode == "INDEX4" else (32 if int(color_count) == 32 else 256))
            for i in range(pal_n):
                r = palette_data[i*3] if i*3 < len(palette_data) else 0
                g = palette_data[i*3+1] if i*3+1 < len(palette_data) else 0
                b = palette_data[i*3+2] if i*3+2 < len(palette_data) else 0
                if transparency is None:
                    a = 255
                elif isinstance(transparency, int):
                    # Single transparent palette index (color-key)
                    a = 0 if i == transparency else 255
                else:
                    # Per-entry alpha table (often bytes) - may be shorter than 256
                    a = transparency[i] if i < len(transparency) else 255
                palette.append((r, g, b, a))

            # Pad palette to expected size for the chosen indexed mode
            while len(palette) < pal_n:
                palette.append((0, 0, 0, 0))

            # For PSMT4 (INDEX4) we store a 32-entry CLUT, but only indices 0-15 are usable.
            # Ensure the unused half (16-31) is fully transparent so it doesn't get written as 0x80 alpha.
            if mode == "INDEX4":
                for _pi in range(16, len(palette)):
                    r, g, b, _a = palette[_pi]
                    palette[_pi] = (r, g, b, 0)

            if mode == "INDEX4":  # indexed 4-bit
                image_data, clut_data = self.encode_psmt4_from_indexed(indices, palette, width, height)
            else:  # INDEX8
                image_data, clut_data = self.encode_psmt8_from_indexed(indices, palette, width, height)
                # Use format 0x01 for standard PSMT8
                pass  # mode already reflects INDEX8
        else:
            # Convert image to RGBA if needed
            if png_img.mode != 'RGBA':
                png_img = png_img.convert('RGBA')

            # Get pixel data
            pixels = list(png_img.getdata())

            if mode in ("INDEX4", "INDEX8"):
                # RGBA/RGB -> indexed: quantize to a stable palette then use the indexed encoders.
                # This avoids the old set() palette construction (non-deterministic and breaks indices).
                max_colors = 32 if mode == "INDEX4" else (32 if int(color_count) == 32 else 256)

                # Ensure RGBA source
                if png_img.mode != "RGBA":
                    src_rgba = png_img.convert("RGBA")
                else:
                    src_rgba = png_img

                # Build an RGB image for quantization, but preserve fully transparent pixels as index 0.
                # (Indexed TIM2 can only represent transparency reliably as palette alpha.)
                w, h = src_rgba.size
                src_pixels = list(src_rgba.getdata())

                # Create RGB composite for quantize (Pillow's adaptive quantize operates on RGB)
                src_rgb = Image.new("RGB", (w, h), (0, 0, 0))
                rgb_pixels = []
                transparent_mask = []
                for (r, g, b, a) in src_pixels:
                    is_t = (a == 0)
                    transparent_mask.append(is_t)
                    rgb_pixels.append((r, g, b) if not is_t else (0, 0, 0))
                src_rgb.putdata(rgb_pixels)
                # Reserve the LAST palette entry for transparency (only if the source has any fully transparent pixels).
                # This prevents real colours (e.g. white) from accidentally being assigned to a "transparent" index.
                has_transparent = any(transparent_mask)
                transparent_index = (max_colors - 1) if has_transparent else None

                # Quantize using at most (max_colors-1) colours when transparency exists, so the last entry is unused.
                q_colors = (max_colors - 1) if has_transparent else max_colors
                if q_colors < 1:
                    q_colors = 1

                q = src_rgb.convert("P", palette=Image.ADAPTIVE, colors=q_colors)
                q_indices = list(q.getdata())

                # Indices: keep quantized indices for non-transparent pixels; map fully transparent pixels to the last entry.
                if has_transparent:
                    indices = list(q_indices)
                    for i, is_t in enumerate(transparent_mask):
                        if is_t:
                            indices[i] = transparent_index
                else:
                    indices = q_indices

                
                pal = q.getpalette() or []

                # Build RGBA palette sized for the target indexed format (16 for PSMT4, 256 for PSMT8).
                palette = []
                for si in range(q_colors):
                    r = pal[si * 3] if (si * 3) < len(pal) else 0
                    g = pal[si * 3 + 1] if (si * 3 + 1) < len(pal) else 0
                    b = pal[si * 3 + 2] if (si * 3 + 2) < len(pal) else 0
                    palette.append((r, g, b, 255))

                # Pad up to max_colors with opaque black (avoid accidental transparency)
                while len(palette) < max_colors:
                    palette.append((0, 0, 0, 0))

                # For PSMT4 (INDEX4), palette indices 16-31 are unused and should be fully transparent
                # to avoid exporting 0x80 alpha into blank CLUT rows.
                if mode == "INDEX4":
                    for _pi in range(16, len(palette)):
                        r, g, b, _a = palette[_pi]
                        palette[_pi] = (r, g, b, 0)

                # If transparency exists, reserve the last palette entry for fully transparent pixels.
                if has_transparent and transparent_index is not None and 0 <= transparent_index < len(palette):
                    palette[transparent_index] = (0, 0, 0, 0)

                if mode == "INDEX4":  # indexed 4-bit
                    image_data, clut_data = self.encode_psmt4_from_indexed(indices, palette, width, height)
                else:  # INDEX8
                    image_data, clut_data = self.encode_psmt8_from_indexed(indices, palette, width, height)
                    pass  # mode already reflects INDEX8  # standard PSMT8
            elif mode == "RGBA32":  # direct 32-bit
                image_data = self.encode_psmct32(pixels, width, height)
                clut_data = b''
            else:
                raise ValueError(f"Unsupported mode: {mode}")

        # Build TM2 file
        tm2_data = self.build_tm2_file(image_data, clut_data, width, height, mode, color_count,
                                    picture_format_byte=settings.get("picture_format_byte", 0x00))

        return tm2_data






    def create_thumbnails(self):
        """Create thumbnail strip for all textures in current file"""
        # Clear existing thumbnails
        for widget in self.thumbnail_inner.winfo_children():
            widget.destroy()
        self.thumbnail_buttons = []
        self.thumbnail_images = []

        if not self.images:
            # Hide thumbnail strip if no images
            self.thumbnail_frame.pack_forget()
            return

        # Show thumbnail strip for all files (single or multiple textures)
        self.thumbnail_frame.pack(side=tk.BOTTOM, fill=tk.X)

        # Create thumbnails for each texture
        thumbnail_height = 60
        padding = 10  # More space between thumbnails

        for i, img_info in enumerate(self.images):
            # Get the PIL image
            from koctool.ui.texture_display import display_rgba
            pil_img = display_rgba(img_info['pil_image'],ignore_ps2=True)

            # Calculate thumbnail size maintaining aspect ratio
            thumb_width = 60

            # Resize to thumbnail
            thumb_img = pil_img.resize((thumb_width, thumbnail_height), Image.BILINEAR)
            thumb_photo = ImageTk.PhotoImage(thumb_img)
            self.thumbnail_images.append(thumb_photo)  # Keep reference

            # Create container for thumbnail and label
            thumb_container = tk.Frame(self.thumbnail_inner, bg='#f0f0f0')
            thumb_container.pack(side=tk.LEFT, padx=padding, pady=(padding, 5))

            # Create button frame with border (flat, no emboss)
            btn_frame = tk.Frame(thumb_container, bg='#e8e8e8', bd=1, relief=tk.FLAT)
            btn_frame.pack(side=tk.TOP)

            # Create button with thumbnail
            btn = tk.Button(btn_frame, image=thumb_photo, 
                          command=lambda idx=i: self.select_thumbnail(idx),
                          bg='#e8e8e8', activebackground='#d8d8d8',
                          relief=tk.FLAT, bd=0, cursor='hand2')
            btn.pack()

            # Add image number label under thumbnail
            img_num_label = tk.Label(thumb_container, text=f"#{i+1}",
                                    bg='#f0f0f0', fg='#666',
                                    font=('Segoe UI', 8))
            img_num_label.pack(side=tk.TOP, pady=(2, 0))

            self.thumbnail_buttons.append(btn_frame)

        # Update thumbnail canvas scroll region
        self.thumbnail_inner.update_idletasks()
        self.thumbnail_canvas.config(scrollregion=self.thumbnail_canvas.bbox('all'))

        # Highlight current thumbnail
        self.highlight_thumbnail(self.current_image_index)

    def select_thumbnail(self, index):
        """Handle thumbnail click to switch texture"""
        if 0 <= index < len(self.images):
            self.current_image_index = index
            self.show_image(index)
            self.highlight_thumbnail(index)

    def highlight_thumbnail(self, index):
        """Highlight the selected thumbnail"""
        for i, btn_frame in enumerate(self.thumbnail_buttons):
            if i == index:
                btn_frame.config(bg='#00aaff', relief=tk.FLAT, bd=2)
            else:
                btn_frame.config(bg='#e8e8e8', relief=tk.FLAT, bd=1)

    def _close_viewer(self):
        self.root.withdraw()
        self.root.destroy()

    def _release_display(self, event):
        if event.widget is not self.root:
            return
        if self.resize_timer:
            self.root.after_cancel(self.resize_timer)
            self.resize_timer = None
        if hasattr(self, 'texture_surface'):
            self.texture_surface.close()
        self.photo_image = None
        self.thumbnail_images = []
        for name, value in list(vars(self).items()):
            if isinstance(value, tk.Variable):
                setattr(self, name, None)

    def redraw_image_only(self):
        """Redraw only the image without updating palette or info."""
        if not self.images or self.current_image_index >= len(self.images):
            return

        img_info = self.images[self.current_image_index]

        # Display image preview
        try:
            self.texture_surface.draw(img_info['pil_image'], self.zoom_level,
                                      self.ignore_ps2_transparency_var.get(), self.ignore_all_transparency_var.get())
            self.photo_image = self.texture_surface.photo
        except Exception as e:
            self.image_canvas.delete("all")
            self.image_canvas.create_text(self.image_canvas.winfo_width()//2, self.image_canvas.winfo_height()//2,
                                         text=f"Preview Error: {str(e)}", fill="red")

    def show_image(self, index):
        if not self.images or index >= len(self.images):
            return

        img_info = self.images[index]

        # Reset zoom when switching images
        self.zoom_level = 1.0
        self.update_zoom_label()
        self.image_canvas.xview_moveto(0)
        self.image_canvas.yview_moveto(0)

        # Update image counter (always show, even for single image)
        self.image_counter_label.config(text=f"Image: {index + 1} of {len(self.images)}")

        # Determine format based on indexed pixel data size (NOT palette entry count).
        # NOTE: PSMT4 CLUTs are often stored as 32 entries in GS/CSM2 layout even though the texture is 4-bit.
        w = int(img_info.get('width', 0) or 0)
        h = int(img_info.get('height', 0) or 0)
        image_size = int(img_info.get('image_size', 0) or 0)
        clut_size = int(img_info.get('clut_size', 0) or 0)

        format_name = img_info.get('format_name', 'Unknown')

        if clut_size > 0 and w > 0 and h > 0:
            if image_size == (w * h) // 2:
                format_name = "PSMT4"
            elif image_size == (w * h):
                format_name = "PSMT8"

        # Display image information as labels
        self.format_label.config(text=f"Format: {format_name}")
        self.size_label.config(text=f"Size: {img_info['width']} x {img_info['height']}")
        self.colors_label.config(text=f"Colors: {self._get_effective_color_count(img_info)}")

        # Display image preview
        self.redraw_image_only()

        # Display palette (only if changed)
        self.show_palette(img_info)

        # Highlight the current thumbnail
        if self.thumbnail_buttons:
            self.highlight_thumbnail(index)


    def show_palette(self, img_info):
        from koctool.ui.palette import PaletteGrid
        if not hasattr(self, 'palette_grid'):
            self.palette_grid = PaletteGrid(self.palette_inner_frame)
            self.palette_grid.pack(fill='x', anchor='nw')
        self.palette_grid.set_picture(img_info)



    def show_color_tooltip(self, event, frame):
        """Show tooltip with color information."""
        # Create tooltip window
        self.tooltip = tk.Toplevel(self.root)
        self.tooltip.wm_overrideredirect(True)
        self.tooltip.wm_geometry(f"+{event.x_root+10}+{event.y_root+10}")

        label = tk.Label(
            self.tooltip,
            text=frame.color_info,
            background="#fff",
            foreground="#000",
            relief=tk.SOLID,
            borderwidth=1,
            font=("Courier New", 9),
            justify=tk.LEFT,
            padx=8,
            pady=4
        )
        label.pack()

    def hide_color_tooltip(self):
        """Hide the color tooltip."""
        if hasattr(self, 'tooltip'):
            self.tooltip.destroy()
            del self.tooltip












def main():
    root = tk.Tk()
    app = TIM2ExtractorGUI(root)
    show_centered(root)
    root.mainloop()

if __name__ == "__main__":
    main()
