# -*- coding: utf-8 -*-

"""
Archive Explorer Module for King of Colosseum Tool
Enhanced with inline editable Comments feature
Features:
- List files in archive with proper formatting
- Auto file type detection (FF 54 49 4D 32 -> .tm2)
- TIM2 detection
- Tabbed interface for multiple archives
- Inline editable Comments with automatic save/load
"""
from koctool.ui.window_layout import window_header, dialog_actions
from koctool.archive.file_ids import format_file_id, parse_file_id, DATABASE_HEADER, database_uses_hex_ids

from koctool.paths import APP_DIR
from koctool.archive.search import ArchiveSearchMixin
import os
import struct
import threading
import copy
from pathlib import Path
import tkinter as tk
from koctool.ui.windows import show_centered
from tkinter import ttk, messagebox, filedialog

from koctool.codecs.LZSS import lzss_decompress, inspect_comp
from koctool.ui.progress import ProgressDialog
from koctool.viewers.HexViewer import show_hex_view, build_initial_render_cache
from koctool.archive.archive_injection import ArchiveError, GAME_IDS, parse_archive, prepare_replacement, build_archive, write_archive
from koctool.codecs.koc_assets import MODEL_FORMAT_NAMES
from koctool.projects.project_replacements import ArchiveEdit
from koctool.archive.archive_injection import ArchivePlan
from koctool.archive.file_types import detect_asset, AssetType, text_strings, rebuild_text
from koctool.archive.auto_replace import prepare_auto_replacement
from koctool.viewers.ArchivePreview import ArchivePreview
from koctool.ui.texture_display import enable_maximize


# ---------------------------
# Comments Management System
# ---------------------------
class CommentsManager:
    """Manages loading and saving comments for archive files"""
    
    def __init__(self, game_id="SLPM_656.02"):
        self.game_id = game_id
        self.comments_folder = str(APP_DIR / "ArchiveTable" / game_id)
        self.comments_data = {}
        
        # Create comments folder if it doesn't exist
        if not os.path.exists(self.comments_folder):
            os.makedirs(self.comments_folder)
    
    def load_comments(self, archive_name):
        """Load comments from text file for specific archive.

        Expected line format (after optional header):
            file_id=file_type;comment;table1_length;table2_length
        """
        filename = f"{self.comments_folder}/{archive_name}.txt"
        comments = {}
        
        if os.path.exists(filename):
            try:
                with open(filename, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                hex_ids = database_uses_hex_ids(lines)
                
                # Skip header line if it exists
                start_line = 0
                if lines and "File ID" in lines[0]:
                    start_line = 1
                
                for line in lines[start_line:]:
                    line = line.strip()
                    if not line:
                        continue
                    # Skip header-like lines if they appear again
                    if "File ID" in line:
                        continue

                    # New format: file_id=file_type;comment;table1_length;table2_length
                    if '=' not in line:
                        continue

                    left, right = line.split('=', 1)
                    left = left.strip()
                    right = right.strip()

                    try:
                        file_id = parse_file_id(left) if hex_ids else int(left)
                    except ValueError:
                        continue

                    # Split the right side on ';'
                    fields = right.split(';')
                    # Remove trailing empty if last char was ';'
                    if fields and fields[-1] == '':
                        fields.pop()

                    if len(fields) < 2:
                        # Need at least file_type and comment
                        continue

                    file_type = fields[0].strip()
                    comment = fields[1].strip()
                    table1_length = fields[2].strip() if len(fields) >= 3 else ""
                    table2_length = fields[3].strip() if len(fields) >= 4 else ""

                    comments[file_id] = {
                        'file_type': file_type,
                        'comment': comment,
                        'table1_length': table1_length,
                        'table2_length': table2_length
                    }

            except Exception as e:
                print(f"Error loading comments from {filename}: {e}")
        
        return comments

    def save_comments(self, archive_name, comments):
        """Save comments to text file for specific archive.

        Line format:
            file_id=file_type;comment;table1_length;table2_length
        """
        filename = f"{self.comments_folder}/{archive_name}.txt"
        
        try:
            with open(filename, 'w', encoding='utf-8') as f:
                # Write header (informational)
                f.write(DATABASE_HEADER)
                
                # Sort by file ID for consistent ordering
                sorted_comments = sorted(comments.items(), key=lambda x: x[0])
                
                for file_id, data in sorted_comments:
                    file_type = data.get('file_type', '')
                    comment = data.get('comment', '')
                    table1_length = data.get('table1_length', '')
                    table2_length = data.get('table2_length', '')
                    
                    # New format: file_id=file_type;comment;table1_length;table2_length
                    f.write(f"{format_file_id(file_id)}={file_type};{comment};{table1_length};{table2_length}\n")
                        
        except Exception as e:
            print(f"Error saving comments to {filename}: {e}")


# ---------------------------
# Padding calculation
# ---------------------------
def calculate_padding_len(length, sector_size=0x800):
    """
    Calculate padding length to a given sector/cluster boundary.

    sector_size is the archive's padding value (e.g. 0x800, 0x1000, etc.).
    """
    return (sector_size - (length % sector_size)) % sector_size


def calculate_padding_to_sector(current_offset, current_size, sector_size=0x800):
    next_offset = current_offset + current_size
    if next_offset % sector_size == 0:
        return 0
    next_sector = ((next_offset // sector_size) + 1) * sector_size
    return next_sector - next_offset
    
# ---------------------------
# TIM2 detection
# ---------------------------
def has_fftim2_header(data):
    """
    Check if the data has an FFTIM2 header.
    
    Args:
        data (bytes): The data to check
        
    Returns:
        bool: True if the data has an FFTIM2 header, False otherwise
    """
    if len(data) >= 5:
        return data[:5] == b'\xFFTIM2'
    return False

def detect_tim2_size(data):
    """
    Detect the actual size of a TIM2 texture file.
    
    Args:
        data (bytes): File data
        
    Returns:
        int or None: Detected file size, or None if not a TIM2 file or can't determine
    """
    # Check if it's a TIM2 file
    if len(data) < 16:
        return None
        
    # Check for TIM2 signature
    if data[:4] == b'TIM2':
        # Standard TIM2 format
        try:
            # Total file size is at offset 4 (4-byte little-endian)
            total_size = struct.unpack("<I", data[4:8])[0]
            if 16 <= total_size <= len(data):
                return total_size
        except:
            pass
    elif data[:5] == b'\xFFTIM2':
        # PS2 TIM2 format with FF prefix
        try:
            # Total file size is at offset 5 (4-byte little-endian)
            total_size = struct.unpack("<I", data[5:9])[0]
            if 16 <= total_size <= len(data):
                return total_size + 1  # Add 1 for the FF prefix
        except:
            pass
            
    return None

def has_mdl_signature(data: bytes, is_compressed: bool = False) -> bool:
    """Check for KOC model markers in the first 0x20 bytes of a compressed payload.

    Match either:
      - 80 3F
      - 80 xx 3F
    """
    if not is_compressed or not data:
        return False
    head = data[:0x20]
    n = len(head)
    for i in range(n - 1):
        if head[i] == 0x80 and head[i + 1] == 0x3F:
            return True
    for i in range(n - 2):
        if head[i] == 0x80 and head[i + 2] == 0x3F:
            return True
    return False


def detect_extension(data, default_ext=".bin", is_compressed=False):
    detected = detect_asset(data, compressed=is_compressed)
    return detected.extension if detected.family != "binary" else default_ext


def extension_label(ext: str):
    """Return a (label, pattern) pair for save dialog"""
    labels = {
        ".tm2": "TIM2 Texture",
        ".hd": "Header File",
        ".piw": "Baki's Image File",
        ".txt": "Text File",
        ".koctext": "KOC Text File",
        ".comp": "Compressed File",
        ".bin": "Binary File",
        ".pal": "Palette Upload", ".icn": "PS2 Save Icon", ".mot": "Motion",
        ".parts": "Model Companion Map", ".seq": "Sound-bank Sequence", ".cmp1": "CMP1 Container",
        ".mdl": "Model File",
        ".adx": "ADX Audio File",
        ".wav": "Wave Audio File",
        ".vag": "VAG Audio File",
        ".sfd": "SFD File",
    }
    return (labels.get(ext, "Unknown File"), f"*{ext}")

# ---------------------------
# File classes and parsing
# ---------------------------
class ArchiveFile:
    @property
    def data(self):
        # Unedited entries share the immutable archive buffer. Existing codecs
        # still receive ordinary bytes, materialized only for the selected entry.
        value = self._data
        return bytes(value) if isinstance(value, memoryview) else value

    @data.setter
    def data(self, value):
        self._data = value

    def __init__(self, index, offset, block_size, uncomp_size, comp_flag, ext, data, flag1=0, filename=None):
        self.index = index
        self.offset = offset
        self.block_size = block_size
        self.uncomp_size = uncomp_size
        self.comp_flag = comp_flag
        self.ext = ext              # current extension (may be overridden by DB)
        self.original_ext = ext     # detected extension from archive (default)
        self.data = data
        self.flag1 = flag1
        self.modified = False
        self.original_block_size = block_size
        self.comment = ""
        self.filename = filename    # For AFS or other archives with stored names

def _document_files(document, archive_name='', progress=None, *, cached=False):
    from koctool.archive.catalog import index_archive
    from koctool.archive.catalog_cache import index_cached
    files = []
    rows = (index_cached if cached else index_archive)(document, archive_name=archive_name,
                         progress=(lambda message, value: progress(message, value * .85)) if progress else None)
    for row, entry in zip(rows, document.entries):
        payload = memoryview(document.data)[entry.offset:entry.offset + entry.block_size]
        default_ext = os.path.splitext(entry.filename or "")[1].lower() or ".bin"
        ext = row.info.extension if row.info.format or row.info.family != "binary" else default_ext
        item = ArchiveFile(row.index + 1, entry.offset, entry.block_size, entry.uncomp_size,
                           entry.comp_flag, ext, payload, entry.flag1, entry.filename)
        item.asset_type = row.info
        item.group = row.group
        item.classification_error = row.error
        files.append(item)
        if progress and (row.index % 200 == 0 or row.index + 1 == len(rows)):
            progress(f'Preparing entries {row.index + 1:,} / {len(rows):,}', 85 + (row.index + 1) / len(rows) * 10)
    from koctool.model.source_associations import associate_sources
    associate_sources(files)
    return files


def parse_archive_from_memory(data):
    document = parse_archive(data)
    return _document_files(document), bytes(data[:4]), document.base_offset


def parse_afs_with_names_from_memory(data):
    return parse_archive_from_memory(data)


def parse_afs_from_memory(data):
    return parse_archive_from_memory(data)

# ---------------------------
# Archive Explorer Window
# ---------------------------
class ArchiveToolWindow(ArchiveSearchMixin):
    """Archive Explorer window for viewing KC2FIRE archives with inline editable comments"""
    
    def __init__(self, parent, main_app, standalone=False, target_file=None, replacement_file=None, iso_file_path=None, archive_data=None):
        self.parent = parent
        self.main_app = main_app
        self.iso_file_path = iso_file_path
        self._project_snapshot = self._project_token()
        self.archive_document = None
        self.archive_path = None
        self.archive_replacements = {}
        self.archive_plan = None
        self.archive_busy = False
        self.archive_dirty = False
        self.archive_source_stat = None
        game_id = "SLPM_656.02"
        self.archive_game_format = None

        if hasattr(self.main_app, "iso_reader") and self.main_app.iso_reader:
            detected_id = self.main_app.iso_reader.get_game_name()
            if detected_id:
                game_id = detected_id
                self.archive_game_format = GAME_IDS.get(detected_id) if iso_file_path else None
            
        # Initialize comments manager with Game ID
        self.comments_manager = CommentsManager(game_id)
        
        # Set window size and center on screen BEFORE showing
        width = min(1740, parent.winfo_screenwidth() - 48)
        height = min(960, parent.winfo_screenheight() - 90)
        self.initial_preview_width = min(640, max(440, int(width * .38)))
        self.window = tk.Toplevel(parent)
        self.window.geometry(f'{width}x{height}')
        self.window.withdraw()  # Hide window initially
        self.window.update_idletasks()  # Force update to get correct dimensions
        
        # Center on screen
        screen_width = self.window.winfo_screenwidth()
        screen_height = self.window.winfo_screenheight()
        x = (screen_width // 2) - (width // 2)
        y = (screen_height // 2) - (height // 2)
        self.window.geometry(f'{width}x{height}+{x}+{y}')
        self.window.minsize(min(1120, width), min(640, height))
        
        self.window.title("King of Colosseum Tool: Archive Explorer")
        window_header(self.window,'Archive Explorer')
        
        # Keep the main and ISO Explorer windows usable while browsing.
        enable_maximize(self.window)
        
        
        # Archive data storage
        self.archive_files = []  # Unified storage for any archive
        self.archive_signature = None
        self.archive_base_offset = None
        self.archive_name = None  # Store the actual archive name
        
        # Comments storage - will be loaded based on archive name
        self.archive_comments = {}
        
        self._create_widgets()
        from koctool.ui.jobs import BackgroundJobs
        self.jobs = BackgroundJobs(self.window)
        
        # Load archives based on mode
        if standalone and target_file:
            # Standalone mode - load single archive
            self._load_single_archive(target_file, archive_data)
        
        # Show window after everything is loaded
        show_centered(self.window)
        
        # Handle window close
        self.window.protocol("WM_DELETE_WINDOW", self._on_close)
    
    def _on_close(self):
        """Handle window close event"""
        if self.archive_busy:
            messagebox.showwarning("Archive busy", "Wait for the current archive operation to finish.", parent=self.window)
            return
        if self.archive_dirty:
            answer = messagebox.askyesnocancel("Unsaved replacements", "Save the staged archive replacements before closing?", parent=self.window)
            if answer is None:
                return
            if answer:
                self._save_archive(close_after=True)
                return
        self.window.grab_release()
        # Unmap the entire native window before dismantling packed panes and
        # releasing the OpenGL context. Otherwise Windows can paint a child
        # at its fallback position during the intermediate destroy events.
        self.window.withdraw()
        self.jobs.close()
        self.preview.close()
        self.window.destroy()
    
    def _get_comment_key(self, archive_name):
        """
        Generate comment key based on full archive filename (base + ext),
        stripped of non-alphanumeric characters, uppercased.
        """
        base_with_ext = os.path.basename(archive_name)  # e.g. "KC2FIRE.000"
        safe_name = ''.join(c for c in base_with_ext if c.isalnum()).upper()
        return safe_name if safe_name else "ARCHIVE"
    
    def _load_database(self):
        """Load comments/extension database from a text file (same format as CommentsManager)"""
        if not self.archive_files:
            messagebox.showwarning("No Archive Loaded", "No archive is currently loaded.")
            return

        # Use CommentsManager's comments_folder as default directory (same as Export)
        initial_dir = self.comments_manager.comments_folder

        db_path = filedialog.askopenfilename(
            parent=self.window,
            title="Load Database",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            initialdir=initial_dir
        )
        if not db_path:
            return

        # 1) RESET TO DEFAULTS BEFORE LOADING NEW DATA
        #    - clear all stored comments
        #    - reset file types back to their detected default
        #    - clear comments in the tree
        self.archive_comments.clear()

        for f in self.archive_files:
            if hasattr(f, "original_ext"):
                f.ext = f.original_ext  # restore detected extension
            f.comment = ""

        # Rebuild tree with defaults (no comments dict)
        self._populate_tree(self.archive_tree, self.archive_files, comments_dict=None)

        # 2) NOW LOAD THE NEW DATABASE AND APPLY IT
        new_comments = {}
        try:
            with open(db_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
            hex_ids = database_uses_hex_ids(lines)

            # Skip header if present
            start_line = 0
            if lines and "File ID" in lines[0]:
                start_line = 1

            for line in lines[start_line:]:
                line = line.strip()
                if not line:
                    continue
                # Skip header-like lines if they appear again
                if "File ID" in line:
                    continue

                # Expected format:
                #   file_id=file_type;comment;table1_length;table2_length
                if '=' not in line:
                    continue

                left, right = line.split('=', 1)
                left = left.strip()
                right = right.strip()

                try:
                    file_id = parse_file_id(left) if hex_ids else int(left)
                except ValueError:
                    continue

                # Split right side by ';'
                fields = right.split(';')
                # Remove trailing empty field if present
                if fields and fields[-1] == '':
                    fields.pop()

                if len(fields) < 2:
                    # Need at least file_type and comment
                    continue

                file_type = fields[0].strip()
                comment = fields[1].strip()
                table1_length = fields[2].strip() if len(fields) >= 3 else ""
                table2_length = fields[3].strip() if len(fields) >= 4 else ""

                new_comments[file_id] = {
                    'file_type': file_type,
                    'comment': comment,
                    'table1_length': table1_length,
                    'table2_length': table2_length
                }

            # Apply new comments to archive_comments
            self.archive_comments.update(new_comments)

            # Update MainApp.archive_comment_db cache for this archive
            if self.archive_name and hasattr(self.main_app, "archive_comment_db"):
                comment_key = self._get_comment_key(self.archive_name)
                self.main_app.archive_comment_db[comment_key] = dict(self.archive_comments)

            # Refresh the tree to show new comments and extensions
            self._refresh_tree_comments()

            messagebox.showinfo(
                "Database Loaded",
                f"Defaults restored, then loaded {len(new_comments)} entries from:\n{os.path.basename(db_path)}"
            )

        except Exception as e:
            messagebox.showerror("Error", f"Failed to load database:\n{str(e)}")

    def _export_database(self):
        """Export current comments/extension database to a text file (same format as CommentsManager)"""
        if not self.archive_files:
            messagebox.showwarning("No Archive Loaded", "No archive is currently loaded.")
            return

        if not self.archive_comments:
            messagebox.showinfo("No Data", "There are no comments or file type entries to export.")
            return

        # Default name based on archive name, with '.' removed
        if self.archive_name:
            # e.g. "KOC1WRES.BIN" -> "KOC1WRESBIN.txt"
            base = os.path.basename(self.archive_name)   # "KOC1WRES.BIN"
            base_no_dot = base.replace('.', '')          # "KOC1WRESBIN"
            default_name = f"{base_no_dot}.txt"
        else:
            default_name = "archivedatabase.txt"

        # Use CommentsManager's comments_folder as default directory
        initial_dir = self.comments_manager.comments_folder

        db_path = filedialog.asksaveasfilename(
            parent=self.window,
            title="Export Database",
            defaultextension=".txt",
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
            initialfile=default_name,
            initialdir=initial_dir
        )
        if not db_path:
            return

        try:
            with open(db_path, 'w', encoding='utf-8') as f:
                # Header in new style (matches load/save)
                f.write(DATABASE_HEADER)

                for file_id in sorted(self.archive_comments.keys()):
                    data = self.archive_comments[file_id]
                    file_type = data.get('file_type', '')
                    comment = data.get('comment', '')
                    table1_length = data.get('table1_length', '')
                    table2_length = data.get('table2_length', '')

                    # New format: file_id=file_type;comment;table1_length;table2_length
                    f.write(f"{format_file_id(file_id)}={file_type};{comment};{table1_length};{table2_length}\n")

            messagebox.showinfo("Database Exported",
                                f"Database exported to:\n{db_path}")

        except Exception as e:
            messagebox.showerror("Error", f"Failed to export database:\n{e}")

    def _create_widgets(self):
        """Create the archive tool widgets"""
        # Menu bar
        self.menubar = tk.Menu(self.window)
        self.window.config(menu=self.menubar)

        file_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Save Archive", command=self._save_archive)
        file_menu.add_command(label="Save Archive As...", command=lambda: self._save_archive(save_as=True))

        # Tools menu (entries will be added after archive load)
        tools_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Tools", menu=tools_menu)
        self.tools_menu = tools_menu

        # Database menu
        db_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Database", menu=db_menu)
        db_menu.add_command(label="Load Database", command=self._load_database)
        db_menu.add_command(label="Export Database", command=self._export_database)
        
        main_frame = ttk.Frame(self.window, padding="5")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        self.preview_split = tk.PanedWindow(main_frame, orient='horizontal', sashwidth=6,
                                           borderwidth=0, sashrelief='flat')
        self.preview_split.pack(fill=tk.BOTH, expand=True)
        frame_table = ttk.Frame(self.preview_split)
        self.preview_split.add(frame_table, minsize=620, width=1080, stretch='always')
        self.preview = ArchivePreview(self.preview_split, open_viewer=self._open_preview_viewer, motion_source=self._motion_preview_source)
        self.preview_split.add(self.preview, minsize=440, width=self.initial_preview_width, stretch='never')
        
        self._create_search(frame_table)

        # Create tree WITHOUT fixed columns; we will configure columns dynamically
        tree = ttk.Treeview(frame_table, show="headings")
        tree.grid(row=1, column=0, sticky="nsew")

        scrollbar = ttk.Scrollbar(frame_table, orient="vertical", command=tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        tree.configure(yscrollcommand=scrollbar.set)
        horizontal = ttk.Scrollbar(frame_table, orient='horizontal', command=tree.xview)
        horizontal.grid(row=2, column=0, sticky='ew')
        tree.configure(xscrollcommand=horizontal.set)

        frame_table.rowconfigure(1, weight=1)
        frame_table.columnconfigure(0, weight=1)

        # Store tree reference
        self.archive_tree = tree
        
        # Bind events
        tree.bind('<<TreeviewSelect>>', self._archive_selection_changed)
        tree.bind('<Double-1>', lambda e: self._on_double_click(e))
        tree.bind('<Button-3>', lambda e: self._on_right_click(e))
        from koctool.ui.status_bar import StatusBar
        self.archive_status_var = tk.StringVar(value="Ready")
        self.archive_info_var = tk.StringVar(value="")
        self.status_frame = StatusBar(self.window, textvariable=self.archive_status_var, rightvariable=self.archive_info_var)
        self.status_frame.pack(fill=tk.X, side=tk.BOTTOM)
        self.status_left, self.status_right = self.status_frame.left, self.status_frame.right

        return tree

    def _motion_preview_source(self):
        path=getattr(self.main_app,'current_iso_path',None)
        if not path:return None
        edits=getattr(self.main_app,'archive_edits',{})
        files=getattr(self.main_app,'replaced_files',{})
        token=(path,tuple((k,id(v)) for k,v in edits.items()),tuple((k,id(v)) for k,v in files.items()))
        if getattr(self,'_motion_context_token',None)!=token:
            from koctool.viewers.archive_motion_preview import MotionPreviewSource
            self._motion_context=MotionPreviewSource(path,edits,files)
            self._motion_context_token=token
        return self._motion_context

    def _preview_entry(self):
        selected = self.archive_tree.selection()
        if len(selected) != 1:
            return None
        values = self.archive_tree.item(selected[0], 'values')
        if not values:
            return None
        return self._entries_by_id.get(parse_file_id(values[0]))

    def _archive_selection_changed(self, _event=None):
        self._update_status_bar()
        self._refresh_preview()

    def _refresh_preview(self):
        if not hasattr(self, 'preview') or self.preview.closed:
            return
        entry = self._preview_entry()
        if entry is None:
            self.preview.clear('Multiple files selected' if self.archive_tree.selection() else 'No file selected')
            return
        raw_audio = (self.archive_name or '').upper() in ('KOC1ACTU.BIN', 'KOC2ACTU.BIN')
        self.preview.select(copy.copy(entry), alignment=64 if self.archive_game_format == 'koc1' else 128,
                            raw_audio=raw_audio)

    def _open_preview_viewer(self):
        entry = self._preview_entry()
        result = self.preview.result
        if entry is None or result is None:
            return
        if self.preview.transport:
            self.preview.transport.stop()
        info = result['info']
        if info.family == 'model':
            self._open_model_viewer_for_file(entry, info.extension)
        elif info.family == 'texture':
            self._open_texture_viewer_for_file(entry, info.extension)
        elif info.family == 'image':
            window = tk.Toplevel(self.window)
            window.withdraw()
            window.title('King of Colosseum Tool: Image Viewer')
            window_header(window,'Image Viewer')
            enable_maximize(window)
            pane = ArchivePreview(window)
            pane.pack(fill='both', expand=True)
            pane.result = result
            pane.name_var.set(self.preview.name_var.get())
            pane._display(result)
            pane.open_button.pack_forget()
            width, height = min(960, window.winfo_screenwidth() - 60), min(880, window.winfo_screenheight() - 100)
            window.geometry(f'{width}x{height}+{(window.winfo_screenwidth() - width) // 2}+{(window.winfo_screenheight() - height) // 2}')
            show_centered(window)
        elif info.family in ('audio', 'video'):
            if info.format == 'adpcm':
                self._open_headerless_adpcm_for_file(entry)
            else:
                self._open_audio_player_for_file(entry, info.extension)
        elif info.text:
            self._open_text_editor_for_file(entry)
        else:
            self._view_hex_selected_files()

    def _configure_tree_columns(self):
        """Configure tree columns based on archive type (AFS vs non-AFS)."""
        tree = self.archive_tree

        # Clear existing columns
        tree["columns"] = ()

        if getattr(self, "is_afs_archive", False):
            # AFS layout
            cols = (
                "File ID",
                "Filename",
                "File Type",
                "Address",
                "File Size",
                "Comments",
            )
            tree["columns"] = cols

            tree.heading("File ID", text="File ID")
            tree.heading("Filename", text="Filename")
            tree.heading("File Type", text="File Type")
            tree.heading("Address", text="Address")
            tree.heading("File Size", text="File Size")
            tree.heading("Comments", text="Comments")

            # Adjusted widths so everything fits comfortably
            tree.column("File ID",   width=60,  anchor='w', stretch=False)
            tree.column("Filename",  width=110, anchor='w', stretch=True)
            tree.column("File Type", width=70,  anchor='w', stretch=False)
            tree.column("Address",   width=90,  anchor='w', stretch=False)
            tree.column("File Size", width=90,  anchor='w', stretch=False)  
            tree.column("Comments",  width=410, anchor='w', stretch=True)

        else:
            # Non-AFS (KOC) layout with Filename
            cols = (
                "File ID",
                "Filename",
                "File Type",
                "Flag",
                "Address",
                "File Size",
                "Size in Archive",
                "Compressed",
                "Comments",
            )
            tree["columns"] = cols

            tree.heading("File ID", text="File ID")
            tree.heading("Filename", text="Filename")
            tree.heading("File Type", text="File Type")
            tree.heading("Flag", text="Flag")
            tree.heading("Address", text="Address")
            tree.heading("File Size", text="File Size")
            tree.heading("Size in Archive", text="Size in Archive")
            tree.heading("Compressed", text="Compressed")
            tree.heading("Comments", text="Comments")

            # Tuned widths: total stays within the window and still readable
            tree.column("File ID",         width=60,  anchor='w', stretch=False)
            tree.column("Filename",        width=110, minwidth=85, anchor='w', stretch=True)
            tree.column("File Type",       width=70,  anchor='w', stretch=False)
            tree.column("Flag",            width=60,  anchor='w', stretch=False)
            tree.column("Address",         width=90,  anchor='w', stretch=False)
            tree.column("File Size",       width=90,  anchor='w', stretch=False)
            tree.column("Size in Archive", width=110, anchor='w', stretch=False)
            tree.column("Compressed",      width=80,  anchor='w', stretch=False) 
            tree.column("Comments",        width=150, minwidth=110, anchor='w', stretch=True)

        
    def _on_double_click(self, event):
        """
        Handle double-click:
         - Comments column: inline edit
         - .adx / .wav / .vag files: open PSSPlayer
         - For KOC1ACTU.BIN / KOC2ACTU.BIN: .bin entries are treated as headerless ADPCM audio
        """
        tree = self.archive_tree
        comments_dict = self.archive_comments
        files_list = self.archive_files

        item = tree.identify('item', event.x, event.y)
        column = tree.identify('column', event.x, event.y)

        if not item:
            return

        is_afs = getattr(self, "is_afs_archive", False)
        comments_column_id = '#6' if is_afs else '#9'

        # 1) Comments column → inline edit
        if column == comments_column_id:
            item_values = tree.item(item, 'values')
            if not item_values:
                return

            file_id_int = parse_file_id(item_values[0])
            test_file_obj = next((f for f in files_list if f.index == file_id_int), None)
            if not test_file_obj:
                return

            self._create_inline_editor(tree, item, file_id_int, comments_dict, files_list)
            return

        # 2) Any other column → "open" behavior
        item_values = tree.item(item, 'values')
        if not item_values:
            return

        file_id = parse_file_id(item_values[0])
        file_obj = next((f for f in files_list if f.index == file_id), None)
        if not file_obj:
            return

        # Normalize current archive name
        archive_base = (self.archive_name or "").upper()

        # Determine extension / file type string
        # Prefer comments override, then file_obj.ext
        ext = None

        # Look up file_type from comments if present
        if file_id in self.archive_comments:
            ft = self.archive_comments[file_id].get("file_type", "")
            if ft:
                ext = ft

        # Fallback to file_obj.ext
        if not ext:
            ext = file_obj.ext or ""

        # Normalize to a ".ext" string
        if not ext.startswith("."):
            ext = "." + ext.lstrip(".")
        ext = ext.lower()

        if ext == '.bin' and getattr(file_obj, 'asset_type', None) and file_obj.asset_type.extension != '.bin':
            ext = file_obj.asset_type.extension

        if getattr(file_obj, 'asset_type', None) and file_obj.asset_type.text:
            self._open_text_editor_for_file(file_obj)
            return

        # .mdl -> open Model Viewer
        if ext in ('.icn', '.pal', '.cmp1'):
            if ext == '.icn':
                self._open_model_viewer_for_file(file_obj, ext)
            else:
                self._open_texture_viewer_for_file(file_obj, ext)
            return
        if ext == ".mdl":
            display_name = None
            try:
                if getattr(self, "is_afs_archive", False) and getattr(file_obj, "filename", None):
                    display_name = file_obj.filename
                else:
                    display_name = self._get_effective_filename(file_obj, ".mdl")
            except Exception:
                display_name = f"file{format_file_id(file_obj.index)}.mdl"

            prog = ProgressDialog(
                self.window,
                title="Loading Model",
                message=f"Decoding model file:\n{display_name}"
            )
            try:
                prog.set_progress(0)
            except Exception:
                pass

            progress_state = {"done": False}
            tick_job = {"id": None}

            def _tick_progress():
                if progress_state["done"]:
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
                tick_job["id"] = self.window.after(50, _tick_progress)

            tick_job["id"] = self.window.after(50, _tick_progress)

            def _do_open_mdl():
                err = None
                try:
                    self._open_model_viewer_for_file(file_obj, ext_override=".mdl")
                except Exception as e:
                    err = e

                progress_state["done"] = True
                try:
                    if tick_job["id"]:
                        self.window.after_cancel(tick_job["id"])
                except Exception:
                    pass
                try:
                    prog.set_progress(100)
                except Exception:
                    pass

                def _close_later():
                    try:
                        prog.close()
                    except Exception:
                        pass

                self.window.after(80, _close_later)

                if err:
                    messagebox.showerror(
                        "Model Viewer",
                        f"Failed to open model:\n\n{err}",
                        parent=self.window
                    )

            self.window.after(120, _do_open_mdl)
            return

        # .tm2 -> open Texture Viewer
        if ext == ".tm2":
            # Show the same style progress dialog used by SS2/ADX/SFD loads
            # so big TIM2 files don't feel like the UI is hanging.
            display_name = None
            try:
                # Prefer stored AFS filename if present; otherwise use our normal naming helper.
                if getattr(self, "is_afs_archive", False) and getattr(file_obj, "filename", None):
                    display_name = file_obj.filename
                else:
                    display_name = self._get_effective_filename(file_obj, ".tm2")
            except Exception:
                display_name = f"file{format_file_id(file_obj.index)}.tm2"

            prog = ProgressDialog(
                self.window,
                title="Loading Texture",
                message=f"Decoding TIM2 file:\n{display_name}"
            )
            try:
                prog.set_progress(0)
            except Exception:
                pass

            # Smooth determinate progress (0..100) while work runs (keeps bar moving)
            progress_state = {"done": False}
            tick_job = {"id": None}

            def _tick_progress():
                if progress_state["done"]:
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
                tick_job["id"] = self.window.after(50, _tick_progress)

            tick_job["id"] = self.window.after(50, _tick_progress)

            # Let the progress window paint and tick briefly before opening the viewer.
            def _do_open_tm2():
                err = None
                try:
                    self._open_texture_viewer_for_file(file_obj, ext_override=None)
                except Exception as e:
                    err = e

                progress_state["done"] = True
                try:
                    if tick_job["id"]:
                        self.window.after_cancel(tick_job["id"])
                except Exception:
                    pass
                try:
                    prog.set_progress(100)
                except Exception:
                    pass
                def _close_later():
                    try:
                        prog.close()
                    except Exception:
                        pass
                self.window.after(80, _close_later)

                if err:
                    messagebox.showerror(
                        "Texture Viewer",
                        f"Failed to open texture:\n\n{err}",
                        parent=self.window
                    )

            self.window.after(120, _do_open_tm2)
            return

# .piw -> open Texture Viewer (PIW support)
        if ext == ".piw":
            display_name = None
            try:
                if getattr(self, "is_afs_archive", False) and getattr(file_obj, "filename", None):
                    display_name = file_obj.filename
                else:
                    display_name = self._get_effective_filename(file_obj, ".piw")
            except Exception:
                display_name = f"file{format_file_id(file_obj.index)}.piw"

            prog = ProgressDialog(
                self.window,
                title="Loading Texture",
                message=f"Decoding PIW file:\n{display_name}"
            )
            try:
                prog.set_progress(0)
            except Exception:
                pass

            # Smooth determinate progress (0..100) while work runs (keeps bar moving)
            progress_state = {"done": False}
            tick_job = {"id": None}

            def _tick_progress():
                if progress_state["done"]:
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
                tick_job["id"] = self.window.after(50, _tick_progress)

            tick_job["id"] = self.window.after(50, _tick_progress)

            def _do_open_piw():
                err = None
                try:
                    self._open_texture_viewer_for_file(file_obj, ext_override=".piw")
                except Exception as e:
                    err = e

                progress_state["done"] = True
                try:
                    if tick_job["id"]:
                        self.window.after_cancel(tick_job["id"])
                except Exception:
                    pass
                try:
                    prog.set_progress(100)
                except Exception:
                    pass
                def _close_later():
                    try:
                        prog.close()
                    except Exception:
                        pass
                self.window.after(80, _close_later)

                if err:
                    messagebox.showerror(
                        "Texture Viewer",
                        f"Failed to open texture:\n\n{err}",
                        parent=self.window
                    )

            self.window.after(120, _do_open_piw)
            return
        # --- SPECIAL CASE: KOC1ACTU.BIN / KOC2ACTU.BIN, only .bin entries ---
        if archive_base in ("KOC1ACTU.BIN", "KOC2ACTU.BIN") and ext == ".bin":
            # Treat these as headerless ADPCM and open with custom decoder
            self._open_headerless_adpcm_for_file(file_obj)
            return
        # --- END SPECIAL CASE ---

        # Normalize ext again in case file_type from comments didn't have a dot
        if not ext.startswith("."):
            ext = "." + ext.lstrip(".")
        ext = ext.lower()

        # 3) Normal behavior: ADX/WAV/VAG/SFD open in player
        if ext not in (".adx", ".wav", ".vag", ".sfd"):
            return  # not a media file we handle in the normal path

        # Launch the media player with file_obj.data (in-memory)
        self._open_audio_player_for_file(file_obj, ext)


    
    def _on_right_click(self, event):
        """Handle right-click on tree for context menu"""
        tree = self.archive_tree
        comments_dict = self.archive_comments
        files_list = self.archive_files

        # Get the item that was right-clicked
        item = tree.identify('item', event.x, event.y)
        if not item:
            return

        # Current selection
        selected_items = tree.selection()
        right_clicked_in_selection = item in selected_items

        # If right-clicked item is not selected, select only it
        if not right_clicked_in_selection:
            tree.selection_set(item)
            selected_items = (item,)

        is_afs = getattr(self, "is_afs_archive", False)

        # MULTIPLE SELECTION
        if len(selected_items) > 1:
            context_menu = tk.Menu(self.window, tearoff=0)

            # Extract submenu
            extract_menu = tk.Menu(context_menu, tearoff=0)
            context_menu.add_cascade(label="Extract", menu=extract_menu)

            if is_afs:
                # AFS: label simply "Selected Files" (RAW only)
                extract_menu.add_command(
                    label="Selected Files",
                    command=lambda: self._extract_selected_files(decompress=False)
                )
            else:
                # Non-AFS: RAW + Decompressed
                extract_menu.add_command(
                    label="Selected Files",
                    command=lambda: self._extract_selected_files(decompress=True)
                )
                extract_menu.add_command(
                    label="Selected Files (RAW)",
                    command=lambda: self._extract_selected_files(decompress=False)
                )
            # View Hex submenu
            hex_menu = tk.Menu(context_menu, tearoff=0)
            hex_menu.add_command(
                label="Selected Files",
                command=lambda: self._view_hex_selected_files(raw=False)
            )
            hex_menu.add_command(
                label="Selected Files (RAW)",
                command=lambda: self._view_hex_selected_files(raw=True)
            )
            context_menu.add_cascade(label="View Hex", menu=hex_menu)



            context_menu.add_separator()
            context_menu.add_command(label="Properties", state="disabled")

            try:
                context_menu.tk_popup(event.x_root, event.y_root)
            finally:
                context_menu.grab_release()
            return

        # SINGLE SELECTION
        item_values = tree.item(item, 'values')
        if not item_values:
            return

        file_id = parse_file_id(item_values[0])
        file_obj = next((f for f in files_list if f.index == file_id), None)
        if not file_obj:
            return

        context_menu = tk.Menu(self.window, tearoff=0)

        # Extract submenu
        extract_menu = tk.Menu(context_menu, tearoff=0)
        context_menu.add_cascade(label="Extract", menu=extract_menu)

        if is_afs:
            # AFS: label simply "Selected Files" (RAW)
            extract_menu.add_command(
                label="Selected Files",
                command=lambda: self._extract_selected_files(decompress=False)
            )
        else:
            # Non-AFS: RAW + Decompressed
            extract_menu.add_command(
                label="Selected Files",
                command=lambda: self._extract_selected_files(decompress=True)
            )
            extract_menu.add_command(
                label="Selected Files (RAW)",
                command=lambda: self._extract_selected_files(decompress=False)
            )
        # View Hex submenu
        hex_menu = tk.Menu(context_menu, tearoff=0)
        hex_menu.add_command(
            label="Selected Files",
            command=lambda: self._view_hex_selected_files(raw=False)
        )
        hex_menu.add_command(
            label="Selected Files (RAW)",
            command=lambda: self._view_hex_selected_files(raw=True)
        )
        context_menu.add_cascade(label="View Hex", menu=hex_menu)
        context_menu.add_command(
            label="Text Editor",
            command=lambda: self._open_text_editor_for_file(file_obj),
            state="normal" if getattr(file_obj, "asset_type", None) and file_obj.asset_type.text else "disabled"
        )
        hex_menu.add_separator()
        hex_menu.add_command(label="Original File", command=lambda: self._view_hex_selected_files(original=True))
        hex_menu.add_command(label="Replacement File", command=lambda: self._view_hex_selected_files(replacement_only=True),
                             state="normal" if file_id - 1 in self.archive_replacements else "disabled")

        context_menu.add_separator()
        context_menu.add_command(label="Replace File...", command=self._replace_selected_file)
        context_menu.add_command(label="Reset Replacement", command=self._reset_selected_replacement,
                                  state="normal" if file_id - 1 in self.archive_replacements else "disabled")
        context_menu.add_command(
            label="Properties",
            command=lambda: self._show_properties(file_obj, comments_dict)
        )

        try:
            context_menu.tk_popup(event.x_root, event.y_root)
        finally:
            context_menu.grab_release()

    def _show_properties(self, file_obj, comments_dict):
        """Show Properties window for selected file"""
        PropertiesWindow(self.window, file_obj, comments_dict, self.archive_name, self)
    
    def _refresh_tree_comments(self):
        """Refresh comments in the tree"""
        if hasattr(self, 'archive_tree') and hasattr(self, 'archive_files'):
            if self.archive_files:
                self._populate_tree(self.archive_tree, self.archive_files, self.archive_comments)

    def _create_inline_editor(self, tree, item, file_id, comments_dict, files_list):
        """Create an inline editor for editing comments"""
        file_id_int = int(file_id) if isinstance(file_id, str) else file_id

        # Get the current comment
        current_comment = comments_dict.get(file_id_int, {}).get('comment', '')

        # Get the bbox of the cell (we're already on the Comments column)
        bbox = tree.bbox(item, tree["columns"][-1])  # last column is Comments
        if not bbox:
            return

        entry = tk.Entry(tree, width=20)
        entry.place(x=bbox[0], y=bbox[1], width=bbox[2], height=bbox[3])
        entry.insert(0, current_comment)
        entry.focus_set()
        entry.select_range(0, tk.END)

        self._current_editor = (entry, tree, item, file_id_int, comments_dict, files_list)

        entry.bind('<Return>', lambda e: self._save_comment())
        entry.bind('<Escape>', lambda e: self._cancel_edit())
        entry.bind('<FocusOut>', lambda e: self._save_comment())

        entry.config(relief=tk.SOLID, borderwidth=1)
    
    def _save_comment(self):
        """Save the edited comment"""
        
        if hasattr(self, '_current_editor'):
            entry, tree, item, file_id, comments_dict, files_list = self._current_editor
            
            new_comment = entry.get()
            
            
            # Ensure file_id is integer for comparison
            file_id_int = int(file_id) if isinstance(file_id, str) else file_id
            
            # Check if files_list is empty - this is the main issue!
            if not files_list:
                
                # Fallback: Save comment even without file object
                if file_id_int not in comments_dict:
                    comments_dict[file_id_int] = {'file_type': '.bin', 'comment': '', 'table1_length': '', 'table2_length': ''}
                
                comments_dict[file_id_int]['comment'] = new_comment
                
                # Update tree item
                current_values = list(tree.item(item, 'values'))
                current_values[-1] = new_comment
                tree.item(item, values=current_values)
                
                self.archive_status_var.set(f"Comment saved for file {format_file_id(file_id)}: '{new_comment}'")
                
            else:
                # Normal flow when files_list is not empty
                file_obj = next((f for f in files_list if f.index == file_id_int), None)
                
                if file_obj:
                    
                    # Update comments dictionary
                    if file_id not in comments_dict:
                        comments_dict[file_id] = {'file_type': file_obj.ext, 'comment': '', 'table1_length': '', 'table2_length': ''}
                    
                    comments_dict[file_id]['comment'] = new_comment
                    
                    # Update tree item directly instead of rebuilding entire tree
                    current_values = list(tree.item(item, 'values'))
                    current_values[-1] = new_comment  # Update Comments column
                    tree.item(item, values=current_values)
                    
                else:
                    
                    # Fallback save even if file object not found
                    if file_id_int not in comments_dict:
                        comments_dict[file_id_int] = {'file_type': '.bin', 'comment': '', 'table1_length': '', 'table2_length': ''}
                    
                    comments_dict[file_id_int]['comment'] = new_comment
                    
                    # Update tree
                    current_values = list(tree.item(item, 'values'))
                    current_values[-1] = new_comment
                    tree.item(item, values=current_values)
                    
            # Persist comments in MainApp for this session
            if self.archive_name:
                comment_key = self._get_comment_key(self.archive_name)
                if hasattr(self.main_app, "archive_comment_db"):
                    # Clone or assign the current dict
                    self.main_app.archive_comment_db[comment_key] = dict(self.archive_comments)

            
            # Destroy the entry widget
            entry.destroy()
            delattr(self, '_current_editor')
            self._index_rows()


    def _cancel_edit(self):
        if hasattr(self, '_current_editor'):
            entry = self._current_editor[0]
            entry.destroy()
            delattr(self, '_current_editor')
    
    def _center_child_window(self, window, width=760, height=620):
        """Reserve size while the caller builds the window off screen."""
        window.withdraw()
        window.geometry(f'{width}x{height}')

    def _parse_text_structure(self, data: bytes):
        from koctool.archive.catalog import classify
        info = classify(data, alignment=64 if self.archive_game_format == "koc1" else 128)
        if not info.text:
            from koctool.archive.mixed_text import mixed_text
            embedded = mixed_text(data,force=True)
            if embedded:
                return embedded
            raise ValueError("No supported text fields were found.")
        return info.text

    def _extract_text_strings(self, data: bytes, parsed_info: dict):
        return text_strings(data, parsed_info)

    def _open_text_editor_for_file(self, file_obj):
        """Open the KOC text editor for the selected archive file."""
        if not file_obj:
            return

        try:
            data = self._get_extracted_bytes(file_obj, decompress=True)
            parsed = self._parse_text_structure(data)
            strings = self._extract_text_strings(data, parsed)
        except Exception as e:
            messagebox.showerror(
                "Parse Error",
                f"Failed to parse text structure: {e}\n\nThis file may not contain supported text data.",
                parent=self.window
            )
            return

        if not strings:
            messagebox.showinfo("No Text", "No text strings found in this file.", parent=self.window)
            return

        try:
            filename = self._get_effective_filename(file_obj, file_obj.ext or '.bin')
        except Exception:
            ext = file_obj.ext if getattr(file_obj, 'ext', '') else '.bin'
            if ext and not str(ext).startswith('.'):
                ext = '.' + str(ext).lstrip('.')
            filename = f"file{format_file_id(file_obj.index)}{ext or '.bin'}"

        editor = tk.Toplevel(self.window)
        editor.withdraw()
        editor.title(f"King of Colosseum Tool: Text Editor - {filename}")
        window_header(editor,'Text Editor',subtitle=filename)
        from koctool.ui.texture_display import enable_maximize
        enable_maximize(editor)
        self._center_child_window(editor, width=760, height=640)
        editor.resizable(True, True)

        modified_strings = {}
        baseline = [file_obj.data]
        saving = [False]

        outer = ttk.Frame(editor, padding=10)
        outer.pack(fill=tk.BOTH, expand=True)

        selector_frame = ttk.Frame(outer)
        selector_frame.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(selector_frame, text="Text Entry:").pack(side=tk.LEFT, padx=(0, 6))

        entry_options = [
            f"Entry {s['index'] + 1} | " + s['text'][:50].replace('\r', ' ').replace('\n', ' ')
            + ('...' if len(s['text']) > 50 else '')
            for s in strings
        ]
        entry_dropdown = ttk.Combobox(selector_frame, values=entry_options, state="readonly", width=70)
        entry_dropdown.pack(side=tk.LEFT, fill=tk.X, expand=True)
        if entry_options:
            entry_dropdown.current(0)

        original_label=ttk.Label(outer, text="Original Text", anchor='w')
        original_label.pack(fill=tk.X, pady=(0, 2))
        original_frame = ttk.Frame(outer)
        original_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        original_text = tk.Text(original_frame, height=8, wrap=tk.WORD, font=None)
        original_scroll = ttk.Scrollbar(original_frame, orient="vertical", command=original_text.yview)
        original_text.configure(yscrollcommand=original_scroll.set, state='disabled')
        original_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        original_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        ttk.Label(outer, text="New Text", anchor='w').pack(fill=tk.X, pady=(0, 2))
        new_frame = ttk.Frame(outer)
        new_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        new_text = tk.Text(new_frame, height=8, wrap=tk.WORD, font=None)
        new_scroll = ttk.Scrollbar(new_frame, orient="vertical", command=new_text.yview)
        new_text.configure(yscrollcommand=new_scroll.set)
        new_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        new_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        current_entry_idx = [0]

        def ascii_to_fullwidth(value):
            result = []
            for ch in value:
                code = ord(ch)
                if code == 0x20:
                    result.append('\u3000')
                elif 0x21 <= code <= 0x7E:
                    result.append(chr(code - 0x21 + 0xFF01))
                else:
                    result.append(ch)
            return ''.join(result)

        def save_current_entry():
            idx = current_entry_idx[0]
            if 0 <= idx < len(strings):
                value = new_text.get('1.0', 'end-1c')
                if value == strings[idx]['text']:
                    modified_strings.pop(idx, None)
                else:
                    modified_strings[idx] = value
            from koctool.ui.editor_feedback import unsaved_title
            unsaved_title(editor,bool(modified_strings))

        def load_entry(entry_idx):
            s = strings[entry_idx]
            if parsed['structure']=='embedded':
                original_label.configure(text=f"Original Text · offset 0x{s['offset']:X} · maximum {s['capacity']} Shift-JIS bytes")
            original_text.configure(state='normal')
            original_text.delete('1.0', tk.END)
            original_text.insert('1.0', s['text'])
            original_text.configure(state='disabled')

            new_text.delete('1.0', tk.END)
            new_text.insert('1.0', modified_strings.get(entry_idx, s['text']))
            current_entry_idx[0] = entry_idx
            new_text.edit_modified(False)
            from koctool.ui.editor_feedback import unsaved_title
            unsaved_title(editor,bool(modified_strings))

        def text_changed(_event=None):
            if new_text.edit_modified():
                save_current_entry();new_text.edit_modified(False)
        new_text.bind('<<Modified>>',text_changed)

        def on_entry_change(_event=None):
            save_current_entry()
            idx = entry_dropdown.current()
            if idx >= 0:
                load_entry(idx)

        def show_control_codes():
            win = tk.Toplevel(editor)
            win.withdraw()
            win.title("Control Codes Reference")
            window_header(win,'Control Codes Reference')
            self._center_child_window(win, width=520, height=460)
            txt = tk.Text(win, wrap=tk.WORD, font=('Courier', 9))
            txt.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
            txt.insert('1.0',
                "Common Shift-JIS Control Codes:\n\n"
                "\n - Line break (0x0A)\n"
                "\r - Carriage return (0x0D)\n"
                "\t - Tab (0x09)\n\n"
                "Special Characters:\n"
                "・ - Bullet point\n"
                "「」 - Japanese quotation marks\n"
                "『』 - Double quotation marks\n\n"
                "Full-Width Conversion:\n"
                "The ASCII→Full-Width button converts ASCII letters, numbers, symbols and spaces to full-width forms.\n\n"
                "Examples:\n"
                '"Hello World" → "Ｈｅｌｌｏ　Ｗｏｒｌｄ"\n'
                '"Player 123" → "Ｐｌａｙｅｒ　１２３"\n\n'
                "Note: Text is encoded in Shift-JIS format.\n"
            )
            txt.configure(state='disabled')
            ttk.Button(win, text="Close", command=win.destroy).pack(pady=(0, 10))
            show_centered(win)

        def on_key_release(_event=None):
            cursor_pos = new_text.index(tk.INSERT)
            current = new_text.get('1.0', 'end-1c')
            converted = ascii_to_fullwidth(current) if parsed["structure"] in ("A", "B", "C", "fixed", "records") else current
            if converted != current:
                new_text.delete('1.0', tk.END)
                new_text.insert('1.0', converted)
                try:
                    new_text.mark_set(tk.INSERT, cursor_pos)
                except Exception:
                    pass
            save_current_entry()

        entry_dropdown.bind("<<ComboboxSelected>>", on_entry_change)
        new_text.bind("<KeyRelease>", on_key_release)
        load_entry(0)

        def export_to_bin():
            save_current_entry()
            if not modified_strings:
                messagebox.showinfo("No Changes", "No text has been modified. Nothing to export.", parent=editor)
                return

            export_path = filedialog.asksaveasfilename(
                parent=editor,
                defaultextension=".bin" if parsed["structure"] == "embedded" else ".koctext",
                filetypes=[("KOC text files", "*.koctext"), ("Text files", "*.txt"), ("Binary files", "*.bin"), ("All files", "*.*")],
                initialfile=os.path.splitext(filename)[0] + ("_modified.bin" if parsed["structure"] == "embedded" else "_modified.koctext")
            )
            if not export_path:
                return

            try:
                from koctool.codecs.koc_assets import _write_converted_file
                new_data = rebuild_text(data, parsed, modified_strings)
                _write_converted_file(Path(export_path), new_data)

                messagebox.showinfo(
                    "Success",
                    f"Exported modified file to:\n{export_path}",
                    parent=editor
                )
            except Exception as e:
                import traceback
                messagebox.showerror("Export Error", f"Failed to export: {e}\n\n{traceback.format_exc()}", parent=editor)

        def set_saving(value):
            saving[0] = value
            save_button.configure(state='disabled' if value else 'normal')
            export_button.configure(state='disabled' if value else 'normal')
            new_text.configure(state='disabled' if value else 'normal')
            entry_dropdown.configure(state='disabled' if value else 'readonly')

        def save_to_archive(close_after=False):
            if saving[0]:
                return
            save_current_entry()
            if not modified_strings:
                if close_after:
                    editor.destroy()
                else:messagebox.showinfo('Changes saved', 'There are no unsaved text changes.', parent=editor)
                return
            try:
                new_data = rebuild_text(data, parsed, modified_strings)
                def failed(_exc):
                    if editor.winfo_exists():
                        set_saving(False)
                        status_var.set('Save failed. Your text edits are still in this window.')
                def saved():
                    nonlocal data, parsed, strings
                    data = new_data
                    if parsed['structure']!='embedded':
                        parsed = self._parse_text_structure(data)
                    strings = self._extract_text_strings(data, parsed)
                    baseline[0] = self._entries_by_id[file_obj.index].data
                    modified_strings.clear()
                    if editor.winfo_exists():
                        set_saving(False)
                        entry_dropdown.configure(values=[f"Entry {s['index']+1} | " + s['text'][:50].replace('\n', ' ') for s in strings])
                        selected = min(current_entry_idx[0], len(strings)-1)
                        entry_dropdown.current(selected)
                        load_entry(selected)
                        status_var.set(f'{filename} | Saved to archive entry')
                        messagebox.showinfo('Changes saved',
                            'Text changes saved to the archive entry.\n\nSave Archive or Save Project to save them to disk.',parent=editor)
                        if close_after:
                            editor.destroy()
                started = self._stage_hex_edit(file_obj.index, baseline[0], new_data, saved,
                                               on_error=failed, editor_name='text editor')
                if started:
                    set_saving(True)
                    status_var.set(f'{filename} | Saving to archive entry…')
            except Exception as exc:
                messagebox.showerror('Save text', str(exc), parent=editor)

        def close_editor():
            if saving[0]:
                return
            save_current_entry()
            if modified_strings:
                answer = messagebox.askyesnocancel('Unsaved text', 'Save your text changes to the archive entry?', parent=editor)
                if answer is None:
                    return
                if answer:
                    save_to_archive(True)
                    return
            editor.destroy()

        button_frame = ttk.Frame(outer)
        button_frame.pack(fill=tk.X, pady=(0, 0))
        ttk.Button(button_frame, text="Control Codes", command=show_control_codes).pack(side=tk.LEFT)
        export_button = ttk.Button(button_frame, text="Export File", width=12, command=export_to_bin)
        export_button.pack(side=tk.RIGHT)
        save_button = ttk.Button(button_frame, text="Save", width=12, command=save_to_archive)
        save_button.pack(side=tk.RIGHT, padx=(0, 6))
        editor.bind('<Control-s>', lambda event: (save_to_archive(), 'break')[-1])
        editor.protocol('WM_DELETE_WINDOW', close_editor)
        editor.text_editor_controls = dict(original=original_text, text=new_text, selector=entry_dropdown,
                                            save=save_button, export=export_button, close=close_editor)

        layout_name = {"A": "Pointer-based text", "B": "Pointer-based text", "C": "Pointer-based text",
                       "fixed": "Fixed-slot text", "records": "Name records", "headered": "Character list",
                       "plain": "Line-based text", "nul": "NUL-separated text",
                       "embedded": "Text fields in binary data"}[parsed["structure"]]
        encoding_name = "Japanese (Windows Shift-JIS)" if parsed["encoding"] == "cp932" else parsed["encoding"].upper()
        status_var = tk.StringVar(value=f"{filename} | {len(strings):,} entries | {layout_name} | {encoding_name}")
        from koctool.ui.status_bar import StatusBar
        editor.status_bar = StatusBar(editor, textvariable=status_var)
        editor.status_bar.pack(fill=tk.X, side=tk.BOTTOM)
        show_centered(editor,maximized=True)

    def _load_single_archive(self, archive_path, archive_data=None):
        self.archive_busy = True
        self.archive_status_var.set('Reading archive and identifying files…')
        edit = getattr(self.main_app, 'archive_edits', {}).get(self.iso_file_path)
        in_memory = isinstance(archive_path, ArchivePlan) or archive_data is not None
        game = edit.game if edit else self.archive_game_format
        archive_name = os.path.basename(self.iso_file_path or archive_path)
        from koctool.ui.loading import ArchiveLoadingProgress
        self.window.deiconify()
        loading = self.loading_progress = ArchiveLoadingProgress(self.window, archive_name)
        def work():
            stat = None
            if in_memory:
                data = edit.base.data if edit else archive_data
                if data is None:
                    raise ArchiveError('In-memory archive has no editing baseline.')
            else:
                with open(archive_path, 'rb') as handle:
                    data, stat = handle.read(), os.fstat(handle.fileno())
            document = edit.base if edit else parse_archive(data, game)
            files = _document_files(document, archive_name, loading.report, cached=True)
            plan = build_archive(document, edit.replacements, edit.game) if edit else None
            return data, stat, document, files, plan
        def failed(exc):
            self.archive_busy = False
            loading.close()
            self.archive_status_var.set('Archive loading failed')
            messagebox.showerror('Open archive', str(exc), parent=self.window)
        def done(result):
            data, stat, document, files, plan = result
            loading.dialog.set_text(f'{archive_name}\nDisplaying {len(files):,} entries…')
            loading.dialog.set_progress(96)
            self.archive_busy = False
            self.archive_name = archive_name
            self.archive_baseline_replacement = (edit.baseline_replacement if edit else
                self.main_app.replaced_files.get(self.iso_file_path) if self.iso_file_path else None)
            self.archive_document = document
            self.archive_game_format = game or document.game_format
            self.archive_path = None if in_memory else os.path.abspath(archive_path)
            self.archive_source_stat = None if in_memory else (stat.st_size, stat.st_mtime_ns)
            self.archive_replacements, self.archive_plan, self.archive_dirty = {}, None, False
            self.archive_files = files
            self.archive_signature, self.archive_base_offset = bytes(data[:4]), document.base_offset
            self.is_afs_archive = document.kind == 'afs'
            self._rebuild_tools_menu()
            key = self._get_comment_key(archive_name)
            comments = self.comments_manager.load_comments(key)
            self.archive_comments = dict(getattr(self.main_app, 'archive_comment_db', {}).get(key, comments))
            self._populate_tree(self.archive_tree, files, self.archive_comments)
            if edit:
                self._apply_replacement_plan(dict(edit.replacements), plan, edit.game)
            self._update_status_bar()
            self.archive_status_var.set(f'Loaded {archive_name} — {len(files):,} files')
            self.window.title(f'King of Colosseum Tool: Archive Explorer - {archive_name}')
            self.preview.archive_texture_sources = [copy.copy(f) for f in files if f.asset_type.family in ('texture', 'image')]
            from koctool.archive.model_sources import related_texture_loader
            self.preview.related_texture_factory = (lambda: related_texture_loader(self)) if archive_name.upper() == 'KC2FIRE.001' else None
            loading.close()
        self.jobs.submit(work, done, failed)

    def _rebuild_tools_menu(self):
        """Rebuild Tools menu entries based on archive type (AFS vs non-AFS)."""
        if not hasattr(self, "tools_menu"):
            return

        # Clear all existing entries
        self.tools_menu.delete(0, "end")
        file_tools = tk.Menu(self.tools_menu, tearoff=0)
        self.tools_menu.add_cascade(label="File Tools", menu=file_tools)
        file_tools.add_command(label="Model Converter...", command=lambda: self.main_app.open_asset_converter("model", self.window))
        file_tools.add_command(label="Image Converter...", command=lambda: self.main_app.open_asset_converter("image", self.window))
        file_tools.add_command(label="Audio Converter...", command=lambda: self.main_app.open_asset_converter("audio", self.window))
        file_tools.add_command(label="PSS Muxer...", command=lambda: self.main_app.open_asset_converter("pss", self.window))
        self.tools_menu.add_separator()

        if getattr(self, "is_afs_archive", False):
            # AFS archive: only generic "Extract All Files"
            self.tools_menu.add_command(
                label="Extract All Files",
                command=lambda: self._extract_all_files(decompress=False)
            )
        else:
            # Non-AFS (KOC) archive: RAW + Decompressed
            self.tools_menu.add_command(
                label="Extract All Files",
                command=lambda: self._extract_all_files(decompress=True)
            )

            self.tools_menu.add_command(
                label="Extract All Files (RAW)",
                command=lambda: self._extract_all_files(decompress=False)
            )

        # If this archive contains textures (TM2 and/or PIW), expose a convenience viewer.
        try:
            has_textures = any(
                ((getattr(f, "ext", "") or "").lower() in (".tm2", ".piw", ".pal", ".cmp1"))
                or ((getattr(f, "original_ext", "") or "").lower() in (".tm2", ".piw", ".pal", ".cmp1"))
                for f in (self.archive_files or [])
            )
        except Exception:
            has_textures = False

        try:
            has_models = any(
                ((getattr(f, "ext", "") or "").lower() in ('.mdl', '.icn'))
                or ((getattr(f, "original_ext", "") or "").lower() in ('.mdl', '.icn'))
                for f in (self.archive_files or [])
            )
        except Exception:
            has_models = False

        if has_models or has_textures:
            try:
                self.tools_menu.add_separator()
            except Exception:
                pass

            if has_models:
                self.tools_menu.add_command(
                    label="View All Models",
                    command=self._view_all_models
                )

            if has_textures:
                self.tools_menu.add_command(
                    label="View All Textures",
                    command=self._view_all_textures
                )
    def _replace_selected_file(self):
        if self.archive_busy:
            return
        selected = self.archive_tree.selection()
        if len(selected) != 1:
            messagebox.showwarning("Select one file", "Select one archive entry to replace.", parent=self.window)
            return
        index = parse_file_id(self.archive_tree.item(selected[0], "values")[0])
        file_obj = next(f for f in self.archive_files if f.index == index)
        properties = PropertiesWindow(self.window, file_obj, self.archive_comments, self.archive_name, self)
        properties._replacement_file()

    def _reset_selected_replacement(self):
        if self.archive_busy:
            return
        selected = self.archive_tree.selection()
        if len(selected) != 1:
            messagebox.showwarning("Select one file", "Select one replaced entry to reset.", parent=self.window)
            return
        index = parse_file_id(self.archive_tree.item(selected[0], "values")[0])
        if index - 1 not in self.archive_replacements:
            return
        file_obj = next(f for f in self.archive_files if f.index == index)
        properties = PropertiesWindow(self.window, file_obj, self.archive_comments, self.archive_name, self)
        properties.replacement_path_var.set("")
        properties._save_properties()

    def _project_token(self):
        app=self.main_app
        return (getattr(app,'current_iso_path',None),
                id(getattr(app,'archive_edits',{}).get(self.iso_file_path)),
                id(getattr(app,'replaced_files',{}).get(self.iso_file_path)))

    def _check_project_current(self):
        # Other editors are usable while this archive snapshot is open.
        if self.iso_file_path and self._project_token()!=self._project_snapshot:
            raise ArchiveError('The project archive changed in another window. Reopen Archive Explorer before applying edits.')

    def _prepare_project_archive(self, replacements, plan):
        if not self.iso_file_path or not replacements:
            return None
        return plan

    def _commit_project_archive(self, replacements, game, output):
        if not self.iso_file_path:
            return
        self._check_project_current()
        app = self.main_app
        if not hasattr(app, "archive_edits"):
            app.archive_edits = {}
        if replacements:
            app.archive_edits[self.iso_file_path] = ArchiveEdit(
                self.archive_document, dict(replacements), game, None, self.archive_baseline_replacement)
            app.replaced_files[self.iso_file_path] = output
        else:
            app.archive_edits.pop(self.iso_file_path, None)
            if self.archive_baseline_replacement:
                app.replaced_files[self.iso_file_path] = self.archive_baseline_replacement
            else:
                app.replaced_files.pop(self.iso_file_path, None)
        self._project_snapshot = self._project_token()
        app._mark_unsaved()
        explorer = getattr(app, "iso_tool_window", None)
        if explorer and explorer.window.winfo_exists():
            explorer.refresh_highlighting()
            explorer._update_replacement_status()

    def _apply_replacement_plan(self, replacements, plan, game):
        previously_changed = set(self.archive_replacements)
        if len(self.archive_files)<len(plan.entries):
            for i in range(len(self.archive_files),len(plan.entries)):
                e=plan.entries[i]
                item=ArchiveFile(i+1,e.offset,e.block_size,e.uncomp_size,e.comp_flag,'.bin',b'',e.flag1)
                item.asset_type=detect_asset(b'');item.classification_error='';item.group=i
                self.archive_files.append(item)
        self.archive_files=self.archive_files[:len(plan.entries)]
        for i, (file_obj, entry) in enumerate(zip(self.archive_files, plan.entries)):
            if i in replacements or i in previously_changed or file_obj.block_size != entry.block_size:
                payload = bytes(plan.payloads[i])
                file_obj.data = payload + bytes(entry.block_size - len(payload))
                info = detect_asset(payload, compressed=bool(entry.comp_flag), allocated_size=entry.uncomp_size,
                                    alignment=64 if game == "koc1" else 128)
                file_obj.classification_error = ''
                if info.family == 'binary' and entry.uncomp_size <= 16 * 1024 * 1024:
                    from koctool.archive.catalog import classify
                    data = lzss_decompress(payload) if entry.comp_flag else payload[:entry.uncomp_size]
                    try:
                        info = classify(data, name=file_obj.filename or f'file{format_file_id(file_obj.index)}{file_obj.original_ext}',
                                        alignment=64 if game == 'koc1' else 128)
                    except ValueError as exc:
                        file_obj.classification_error = str(exc)
                file_obj.asset_type = info
                if info.format or info.family != "binary":
                    file_obj.ext = file_obj.original_ext = info.extension
            file_obj.offset = entry.offset
            file_obj.block_size = entry.block_size
            file_obj.uncomp_size = entry.uncomp_size
            file_obj.comp_flag = entry.comp_flag
            file_obj.modified = i in replacements
        from koctool.model.source_associations import associate_sources
        associate_sources(self.archive_files)
        self.preview.archive_texture_sources = [copy.copy(f) for f in self.archive_files if f.asset_type.family in ('texture', 'image')]
        if self.preview.model:
            self.preview.model.set_archive_textures(self.preview.archive_texture_sources, self.preview.related_texture_factory)
        self.archive_game_format = game
        self.archive_replacements = replacements
        self.archive_plan = plan
        self.archive_dirty = plan.changed_count > 0 and not self.iso_file_path
        self.window.title(f"King of Colosseum Tool: Archive Explorer - {self.archive_name}" + (" *" if self.archive_dirty else ""))
        self._refresh_tree_comments()
        status = f"{plan.changed_count} staged replacement(s). Archive size: {plan.size:,} bytes."
        if replacements:
            latest = next(reversed(replacements.values()))
            if latest.filename:
                status += f" {latest.filename}: {latest.conversion or 'Ready'}."
        self.archive_status_var.set(status)

    def _save_archive(self, save_as=False, close_after=False):
        if self.archive_busy or self.archive_document is None:
            return
        plan = self.archive_plan or build_archive(self.archive_document, {}, self.archive_game_format)
        output = self.archive_path
        if save_as or self.iso_file_path:
            project = getattr(self.main_app, "current_project_path", None)
            directory = os.path.dirname(project) if project else os.path.dirname(output or os.getcwd())
            output = filedialog.asksaveasfilename(
                parent=self.window, title="Save injected archive", initialdir=directory,
                initialfile=self.archive_name, filetypes=[("Archive files", "*.000 *.001 *.bin *.afs *.mvs"), ("All files", "*.*")],
            )
            if not output:
                return
        elif not messagebox.askyesno("Save archive", f"Replace this archive with the staged version?\n{output}", parent=self.window):
            return
        try:
            if self.archive_path and os.path.exists(output) and os.path.samefile(output, self.archive_path):
                stat = os.stat(self.archive_path)
                if (stat.st_size, stat.st_mtime_ns) != self.archive_source_stat:
                    raise ArchiveError("The source archive changed on disk. Reload it or save to a different path.")
            if self.iso_file_path:
                entry, _ = self.main_app._find_file_with_record_offset(self.iso_file_path)
                if entry is None:
                    raise ArchiveError("The original ISO archive entry could not be found. Reload the project before saving.")
            forbidden = [getattr(self.main_app, "current_iso_path", None)]
            forbidden.extend(r.path for r in self.archive_replacements.values())
            for path in forbidden:
                if path and os.path.exists(output) and os.path.exists(path) and os.path.samefile(output, path):
                    raise ArchiveError("The archive output cannot overwrite an ISO or a replacement asset.")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Cannot save archive", str(exc), parent=self.window)
            return
        self.archive_busy = True
        self.archive_status_var.set("Writing and verifying archive...")

        def worker():
            try:
                write_archive(plan, output)
                with open(output, "rb") as handle:
                    document = parse_archive(handle.read(), self.archive_game_format)
                    stat = os.fstat(handle.fileno())
            except Exception as exc:
                self.window.after(0, failed, str(exc))
            else:
                self.window.after(0, done, document, (stat.st_size, stat.st_mtime_ns))

        def failed(error):
            self.archive_busy = False
            self.archive_status_var.set("Archive save failed; replacements remain staged.")
            messagebox.showerror("Archive save failed", error, parent=self.window)

        def done(document, stat):
            self.archive_busy = False
            if self.iso_file_path:
                self.archive_status_var.set(f"Exported and verified: {output}")
                messagebox.showinfo("Archive exported", f"Archive exported and verified:\n{output}", parent=self.window)
                if close_after:
                    self._on_close()
                return
            self.archive_document = document
            self.archive_path = os.path.abspath(output)
            self.archive_source_stat = stat
            self.archive_replacements = {}
            self.archive_plan = None
            self.archive_dirty = False
            for file_obj in self.archive_files:
                file_obj.modified = False
            self._refresh_tree_comments()
            self.window.title(f"King of Colosseum Tool: Archive Explorer - {self.archive_name}")
            self.archive_status_var.set(f"Saved and verified: {output}")
            if self.iso_file_path:
                self.main_app.replaced_files[self.iso_file_path] = self.archive_path
                self.main_app._mark_unsaved()
                explorer = getattr(self.main_app, "iso_tool_window", None)
                if explorer and explorer.window.winfo_exists():
                    explorer.refresh_highlighting()
                    explorer._update_replacement_status()
            messagebox.showinfo("Archive saved", f"Archive saved and verified:\n{output}" + ("\n\nRegistered as the project's ISO replacement." if self.iso_file_path else ""), parent=self.window)
            if close_after:
                self._on_close()

        threading.Thread(target=worker, daemon=True).start()

    def _view_all_models(self):
        """Open ModelViewer with a list of all model files found in the current archive."""
        files_list = self.archive_files or []

        model_files = []
        for f in files_list:
            ext = (getattr(f, "ext", "") or "").lower()
            oext = (getattr(f, "original_ext", "") or "").lower()
            if ext in (".mdl", ".icn") or oext in (".mdl", ".icn"):
                model_files.append(f)

        if not model_files:
            messagebox.showinfo("No Model Files", "No supported model files found in the loaded archive.", parent=self.window)
            return

        archive_name = self.archive_name or "Archive"

        prog = ProgressDialog(
            self.window,
            title="Loading Model Viewer",
            message=f"Decoding model files from archive:\n{archive_name}"
        )
        try:
            prog.set_progress(0)
        except Exception:
            pass

        progress_state = {"done": False}
        tick_job = {"id": None}

        def _tick_progress():
            if progress_state["done"]:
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
            tick_job["id"] = self.window.after(50, _tick_progress)

        tick_job["id"] = self.window.after(50, _tick_progress)

        def _do_open_models():
            err = None
            try:
                self._open_model_viewer_for_archive_models(model_files, archive_name)
            except Exception as e:
                err = e

            progress_state["done"] = True
            try:
                if tick_job["id"]:
                    self.window.after_cancel(tick_job["id"])
            except Exception:
                pass
            try:
                prog.set_progress(100)
            except Exception:
                pass

            def _close_later():
                try:
                    prog.close()
                except Exception:
                    pass

            self.window.after(80, _close_later)

            if err:
                messagebox.showerror("Model Viewer", f"Failed to open model viewer:\n\n{err}", parent=self.window)

        self.window.after(120, _do_open_models)

    def _view_all_textures(self):
        """Open TextureViewer with a list of all textures (TM2/PIW) found in the current archive."""
        files_list = self.archive_files or []

        texture_files = []
        for f in files_list:
            ext = (getattr(f, "ext", "") or "").lower()
            oext = (getattr(f, "original_ext", "") or "").lower()
            if ext in (".tm2", ".piw", ".pal", ".cmp1") or oext in (".tm2", ".piw", ".pal", ".cmp1"):
                texture_files.append(f)

        if not texture_files:
            messagebox.showinfo("No Texture Files", "No supported texture files found in the loaded archive.", parent=self.window)
            return

        archive_name = self.archive_name or "Archive"

        prog = ProgressDialog(
            self.window,
            title="Loading Texture Viewer",
            message=f"Decoding texture files from archive:\n{archive_name}"
        )
        try:
            prog.set_progress(0)
        except Exception:
            pass

        # Smooth determinate progress (0..100) while work runs (keeps bar moving)
        progress_state = {"done": False}
        tick_job = {"id": None}

        def _tick_progress():
            if progress_state["done"]:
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
            tick_job["id"] = self.window.after(50, _tick_progress)

        tick_job["id"] = self.window.after(50, _tick_progress)

        def _do_open_all():
            err = None
            try:
                self._open_texture_viewer_for_archive_textures(texture_files, archive_name)
            except Exception as e:
                err = e

            progress_state["done"] = True
            try:
                if tick_job["id"]:
                    self.window.after_cancel(tick_job["id"])
            except Exception:
                pass
            try:
                prog.set_progress(100)
            except Exception:
                pass
            def _close_later():
                try:
                    prog.close()
                except Exception:
                    pass
            self.window.after(80, _close_later)

            if err:
                messagebox.showerror(
                    "Texture Viewer",
                    f"Failed to open textures:\n\n{err}",
                    parent=self.window
                )

        self.window.after(120, _do_open_all)

    def _update_status_bar(self):
        """Update status bar"""
        tree = self.archive_tree
        files = self.archive_files

        # Right-side info: archive type + total file count
        if files:
            is_afs = getattr(self, "is_afs_archive", False)
            kind = "AFS" if is_afs else "KOC"
            self.archive_info_var.set(f"{kind} | {getattr(self, '_visible_count', len(files)):,} / {len(files):,} files")
        else:
            self.archive_info_var.set("")

        # Left-side: selection status
        if not files:
            self.archive_status_var.set("No files loaded")
            return

        selected_count = len(tree.selection())
        if selected_count == 0:
            self.archive_status_var.set("0 files selected")
        elif selected_count == 1:
            self.archive_status_var.set("1 file selected")
        else:
            self.archive_status_var.set(f"{selected_count} files selected")

    def show(self):
        """Show the window"""
        self.window.deiconify()
        self.window.wait_window()

    def _populate_tree(self, tree, files_list, comments_dict=None):
        """Populate tree view with archive files and comments"""
        selected_ids = {parse_file_id(tree.item(item, 'values')[0]) for item in tree.selection() if tree.item(item, 'values')}
        previous_view = tree.yview()
        # Configure columns according to archive type
        self._configure_tree_columns()

        # Clear existing items
        old_rows = self._all_rows or list(tree.get_children())
        if old_rows:
            tree.delete(*old_rows)
        self._all_rows = []
        row_values = {}
        # Add files to tree
        for i, file_obj in enumerate(files_list):
            # Comments
            comment = ""
            if comments_dict and file_obj.index in comments_dict:
                comment = comments_dict[file_obj.index].get('comment', '')

            # Alternate row colors
            tag = "evenrow" if i % 2 == 0 else "oddrow"
            if file_obj.modified:
                tag = "replacement"
                tree.tag_configure(tag, background="#dff0df")

            if getattr(self, "is_afs_archive", False):
                # AFS layout
                filename_full = getattr(file_obj, "filename", None) or f"file{format_file_id(file_obj.index)}"
                base_root, base_ext = os.path.splitext(filename_full)
                # Display only base name in the Filename column
                filename_display = base_root or filename_full

                if base_ext:
                    file_type = base_ext.lower()
                    # If the filename says .bin but content was detected as KOC texture BIN, show .tm2
                    if file_type == ".bin" and getattr(file_obj, "asset_type", None):
                        file_type = file_obj.asset_type.extension
                else:
                    file_type = file_obj.ext

                values = (
                    format_file_id(file_obj.index),
                    filename_display,                 # no extension shown
                    file_type,                        # File Type next to filename
                    f"0x{file_obj.offset:08X}",
                    f"0x{file_obj.block_size:08X}",
                    comment
                )

            else:
                # KOC layout with Filename
                file_type = file_obj.ext
                if comments_dict and file_obj.index in comments_dict:
                    file_type = comments_dict[file_obj.index].get('file_type', file_obj.ext)
                if file_type.lower() in ('bin', '.bin', '') and getattr(file_obj, 'asset_type', None) and file_obj.asset_type.extension != '.bin':
                    file_type = file_obj.asset_type.extension

                # Normalize extension string for naming purposes
                ext = file_type if file_type.startswith(".") else f".{file_type.lstrip('.')}" if file_type else ".bin"

                # Base name (without extension) for display
                if ext.lower() == ".vag" and file_obj.data and len(file_obj.data) >= 0x30:
                    # Special case for VAG: internal name at 0x20
                    name_bytes = file_obj.data[0x20:0x30]
                    zero_pos = name_bytes.find(b"\x00")
                    if zero_pos != -1:
                        name_bytes = name_bytes[:zero_pos]
                    try:
                        base_name = name_bytes.decode("ascii", errors="ignore").strip()
                    except Exception:
                        base_name = ""
                    if not base_name:
                        base_name = f"file{format_file_id(file_obj.index)}"
                else:
                    base_name = f"file{format_file_id(file_obj.index)}"

                filename_display = base_name            # shown in the column, no extension

                values = (
                    format_file_id(file_obj.index),
                    filename_display,                   # Filename without extension
                    file_type,                          # File Type column right after
                    f"0x{file_obj.flag1:04X}",
                    f"0x{file_obj.offset:08X}",
                    f"0x{file_obj.uncomp_size:08X}",
                    f"0x{file_obj.block_size:08X}",
                    "Yes" if file_obj.comp_flag else "No",
                    comment,
                )

            item = tree.insert("", "end", values=values, tags=(tag,))
            row_values[item] = values
            self._all_rows.append(item)
            if file_obj.index in selected_ids:
                tree.selection_add(item)
        self._index_rows(row_values)
        if selected_ids and previous_view:
            tree.yview_moveto(previous_view[0])
        self._refresh_preview()

    def _open_audio_player_for_file(self, file_obj, ext: str):
        """Open archive media bytes directly; previews never create temp files."""
        data = file_obj.data
        if not data:
            messagebox.showwarning("Audio", "No data in selected file.", parent=self.window)
            return
        ext = '.' + ext.lstrip('.').lower()
        name = self._get_effective_filename(file_obj, ext)
        audio_root = tk.Toplevel(self.window)
        audio_root.withdraw()
        from koctool.viewers.mediaplayer import PSSPlayer
        player = PSSPlayer(audio_root, standalone=False, parent=self.window, modal=False)
        audio_root.protocol("WM_DELETE_WINDOW", player.on_close)
        show_centered(audio_root)
        player.load_bytes(data, name)


    def _open_model_viewer_for_file(self, file_obj, ext_override: str | None = None):
        """Open a .mdl file in ModelViewer from in-memory archive data."""
        import tkinter as tk
        from tkinter import messagebox
        import importlib
        import os
        import sys

        try:

            ModelViewer = importlib.import_module("koctool.viewers.ModelViewer")
            ModelViewerGUI = getattr(ModelViewer, "ModelViewerGUI")
        except Exception as e:
            messagebox.showerror(
                "Model Viewer",
                "Failed to import ModelViewer.py\n\n"
                "Check the King of Colosseum Tool installation and its dependencies.\n\n"
                + str(e)
            )
            return

        try:
            mv_root = tk.Toplevel(self.window)
            mv_root.withdraw()
            mv_root.title("King of Colosseum Tool: Model Viewer")

            try:
                mv_root.attributes("-alpha", 0.0)
            except Exception:
                pass
            mv_root.withdraw()

            mv_root.transient(self.window)

            ext_use = (ext_override or getattr(file_obj, 'ext', None) or '.mdl')
            if not ext_use.startswith('.'):
                ext_use = '.' + ext_use.lstrip('.')
            ext_use = ext_use.lower()
            display_name = getattr(file_obj, 'filename', None) or f"file{format_file_id(file_obj.index)}{ext_use}"
            viewer = ModelViewerGUI(mv_root, archive_mode=True, initial_title=display_name)

            mv_root.update_idletasks()
            sw = mv_root.winfo_screenwidth()
            sh = mv_root.winfo_screenheight()
            w = mv_root.winfo_width() or mv_root.winfo_reqwidth()
            h = mv_root.winfo_height() or mv_root.winfo_reqheight()
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
            mv_root.geometry(f"+{x}+{y}")

            show_centered(mv_root)
            mv_root.update_idletasks()

            prepared = self.preview.cached_result(file_obj, 64 if self.archive_game_format == 'koc1' else 128)
            viewer.set_archive_textures(self.preview.archive_texture_sources, self.preview.related_texture_factory, context=self.preview.texture_source_index, auto=False)
            viewer.load_archive_file(file_obj, prepared=prepared)
            if self.preview.model and prepared is self.preview.result and prepared is not None:
                viewer.copy_view_from(self.preview.model)

            try:
                mv_root.attributes("-alpha", 1.0)
            except Exception:
                pass
            mv_root.lift()

        except Exception as e:
            messagebox.showerror("Model Viewer", "Failed to open model:\n\n" + str(e))

    def _open_model_viewer_for_archive_models(self, model_files, archive_name: str):
        """Open ModelViewer with a selectable list of .mdl files from the loaded archive."""
        import tkinter as tk
        from tkinter import messagebox
        import importlib
        import os
        import sys

        try:

            ModelViewer = importlib.import_module("koctool.viewers.ModelViewer")
            ModelViewerGUI = getattr(ModelViewer, "ModelViewerGUI")
        except Exception as e:
            messagebox.showerror(
                "Model Viewer",
                "Failed to import ModelViewer.py\n\n"
                "Check the King of Colosseum Tool installation and its dependencies.\n\n"
                + str(e),
                parent=self.window,
            )
            return

        try:
            mv_root = tk.Toplevel(self.window)
            mv_root.withdraw()
            mv_root.title("King of Colosseum Tool: Model Viewer")

            try:
                mv_root.attributes("-alpha", 0.0)
            except Exception:
                pass
            mv_root.withdraw()

            mv_root.transient(self.window)

            viewer = ModelViewerGUI(
                mv_root,
                archive_mode=True,
                compact_archive_ui=False,
                initial_title=archive_name,
            )

            mv_root.update_idletasks()
            sw = mv_root.winfo_screenwidth()
            sh = mv_root.winfo_screenheight()
            w = mv_root.winfo_width() or mv_root.winfo_reqwidth()
            h = mv_root.winfo_height() or mv_root.winfo_reqheight()
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
            mv_root.geometry(f"+{x}+{y}")

            show_centered(mv_root)
            mv_root.update_idletasks()

            viewer.set_archive_textures(self.preview.archive_texture_sources, self.preview.related_texture_factory, context=self.preview.texture_source_index, auto=False)
            if hasattr(viewer, "load_archive_files_from_external"):
                viewer.load_archive_files_from_external(model_files, archive_name)
            else:
                viewer.load_archive_file(model_files[0])

            try:
                mv_root.attributes("-alpha", 1.0)
            except Exception:
                pass
            mv_root.lift()

        except Exception as e:
            messagebox.showerror("Model Viewer", "Failed to open model viewer:\n\n" + str(e), parent=self.window)

    def _spawn_texture_viewer_thread(self, file_obj, display_name: str, ext_override: str | None = None):
        """Open TextureViewer on a dedicated Tk root (separate thread) so progress dialogs can animate."""
        import tkinter as tk
        import importlib
        import os
        import sys


        TextureViewer = importlib.import_module("koctool.viewers.TextureViewer")
        TIM2ExtractorGUI = getattr(TextureViewer, "TIM2ExtractorGUI")

        root = tk.Tk()
        root.title("King of Colosseum Tool: Texture Viewer")

        ext_use = (ext_override or getattr(file_obj, "ext", None) or ".tm2")
        if not ext_use.startswith("."):
            ext_use = "." + ext_use.lstrip(".")
        ext_use = ext_use.lower()

        viewer = TIM2ExtractorGUI(root, archive_mode=True, initial_title=display_name)

        # Load from in-memory archive bytes
        viewer.load_archive_file(file_obj)

        # Force first render
        try:
            viewer.show_image(0)
            root.after(0, lambda: viewer.show_image(0))
        except Exception:
            pass

        root.mainloop()

    def _spawn_texture_viewer_thread_all(self, texture_files, archive_name: str):
        """Open TextureViewer for View All Textures on a dedicated Tk root (separate thread)."""
        import tkinter as tk
        import importlib
        import os
        import sys


        TextureViewer = importlib.import_module("koctool.viewers.TextureViewer")
        TIM2ExtractorGUI = getattr(TextureViewer, "TIM2ExtractorGUI")

        root = tk.Tk()
        root.title("King of Colosseum Tool: Texture Viewer")

        viewer = TIM2ExtractorGUI(
            root,
            archive_mode=True,
            compact_archive_ui=False,
            initial_title=archive_name,
        )

        if hasattr(viewer, "load_archive_files_from_external"):
            viewer.load_archive_files_from_external(texture_files, archive_name)
        else:
            viewer.load_archive_file(texture_files[0])

        root.mainloop()

    def _open_texture_viewer_for_file(self, file_obj, ext_override: str | None = None):
        """Open a .tm2 file in TextureViewer from in-memory archive data."""
        import tkinter as tk
        from tkinter import messagebox
        import importlib
        import os
        import sys

        try:

            TextureViewer = importlib.import_module("koctool.viewers.TextureViewer")
            TIM2ExtractorGUI = getattr(TextureViewer, "TIM2ExtractorGUI")
        except Exception as e:
            messagebox.showerror(
                "Texture Viewer",
                "Failed to import TextureViewer.py\n\n"
                "Check the King of Colosseum Tool installation and its dependencies.\n\n"
                + str(e)
            )
            return

        try:
            tv_root = tk.Toplevel(self.window)
            tv_root.withdraw()
            tv_root.title("King of Colosseum Tool: Texture Viewer")

            # Prevent any visible "white flash" while the UI builds:
            # keep it withdrawn and also set alpha=0 (Windows can still paint a frame briefly).
            try:
                tv_root.attributes("-alpha", 0.0)
            except Exception:
                pass
            tv_root.withdraw()

            # Match KOCTool / ArchiveTool tool-window behavior
            tv_root.transient(self.window)

            # Build viewer in archive mode BEFORE first paint
            ext_use = (ext_override or getattr(file_obj, 'ext', None) or '.tm2')
            if not ext_use.startswith('.'):
                ext_use = '.' + ext_use.lstrip('.')
            ext_use = ext_use.lower()
            display_name = getattr(file_obj, 'filename', None) or f"file{format_file_id(file_obj.index)}{ext_use}"
            viewer = TIM2ExtractorGUI(tv_root, archive_mode=True, initial_title=display_name)

            # Center on screen without resizing
            tv_root.update_idletasks()
            sw = tv_root.winfo_screenwidth()
            sh = tv_root.winfo_screenheight()
            w = tv_root.winfo_width() or tv_root.winfo_reqwidth()
            h = tv_root.winfo_height() or tv_root.winfo_reqheight()
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
            tv_root.geometry(f"+{x}+{y}")

            # Map the window (still invisible due to alpha=0), so the canvas gets real dimensions
            show_centered(tv_root)
            tv_root.update_idletasks()

            # Load TM2 from archive memory
            prepared = self.preview.cached_result(file_obj, 64 if self.archive_game_format == 'koc1' else 128)
            viewer.load_archive_file(file_obj, prepared=prepared)

            # Now make it visible
            try:
                tv_root.attributes("-alpha", 1.0)
            except Exception:
                pass
            tv_root.lift()

        except Exception as e:
            messagebox.showerror("Texture Viewer", "Failed to open texture:\n\n" + str(e))

    def _open_texture_viewer_for_archive_textures(self, texture_files, archive_name: str):
        """Open TextureViewer with a selectable list of TM2/PIW textures from the loaded archive."""
        import tkinter as tk
        from tkinter import messagebox
        import importlib
        import os
        import sys

        try:

            TextureViewer = importlib.import_module("koctool.viewers.TextureViewer")
            TIM2ExtractorGUI = getattr(TextureViewer, "TIM2ExtractorGUI")
        except Exception as e:
            messagebox.showerror(
                "Texture Viewer",
                "Failed to import TextureViewer.py\n\n"
                "Check the King of Colosseum Tool installation and its dependencies.\n\n"
                + str(e),
                parent=self.window,
            )
            return

        try:
            tv_root = tk.Toplevel(self.window)
            tv_root.withdraw()
            tv_root.title("King of Colosseum Tool: Texture Viewer")

            # Prevent any visible "white flash" while the UI builds
            try:
                tv_root.attributes("-alpha", 0.0)
            except Exception:
                pass
            tv_root.withdraw()

            tv_root.transient(self.window)

            # IMPORTANT: for "View All Textures" we want the file list visible.
            viewer = TIM2ExtractorGUI(
                tv_root,
                archive_mode=True,
                compact_archive_ui=False,
                initial_title=archive_name,
            )

            tv_root.update_idletasks()
            sw = tv_root.winfo_screenwidth()
            sh = tv_root.winfo_screenheight()
            w = tv_root.winfo_width() or tv_root.winfo_reqwidth()
            h = tv_root.winfo_height() or tv_root.winfo_reqheight()
            x = max(0, (sw - w) // 2)
            y = max(0, (sh - h) // 2)
            tv_root.geometry(f"+{x}+{y}")

            show_centered(tv_root)
            tv_root.update_idletasks()

            # Feed the in-memory list to the viewer.
            if hasattr(viewer, "load_archive_files_from_external"):
                viewer.load_archive_files_from_external(texture_files, archive_name)
            else:
                # Fallback: load first file only
                viewer.load_archive_file(texture_files[0])

            try:
                tv_root.attributes("-alpha", 1.0)
            except Exception:
                pass
            tv_root.lift()

        except Exception as e:
            messagebox.showerror("Texture Viewer", "Failed to open textures:\n\n" + str(e), parent=self.window)





    def _open_headerless_adpcm_for_file(self, file_obj):
        """Preview KOC action-bank ADPCM directly from the selected entry."""
        self._open_audio_player_for_file(file_obj, '.adpcm')


    def _show_progress_window(self, title, show_cancel=False):
        """Create and show progress window"""
        progress_window = tk.Toplevel(self.window)
        progress_window.withdraw()
        progress_window.title(title)
        window_header(progress_window,title)
        
        # Make window modal
        progress_window.transient(self.window)
        progress_window.grab_set()
        
        from koctool.ui.theme import action_bar, WINDOW_PADDING
        progress_window.resizable(False, False)
        actions = action_bar(progress_window) if show_cancel else None
        content = ttk.Frame(progress_window, padding=WINDOW_PADDING)
        content.pack(fill='both', expand=True)
        status_label = ttk.Label(content, text="Extracting...\n", anchor='w', justify='left', wraplength=376)
        status_label.pack(fill='x', pady=(0, 12))
        
        # Progress bar
        progress_bar = ttk.Progressbar(content, length=300, mode='determinate')
        progress_bar.pack(fill='x')
        
        # Cancel button (only for batch operations)
        cancel_button = None
        if show_cancel:
            cancel_button = ttk.Button(actions, text="Cancel", width=12,
                                     command=lambda: self._cancel_extraction(progress_window))
            cancel_button.pack(side='right')
        
        progress_window.update_idletasks()
        show_centered(progress_window, width=400, height=progress_window.winfo_reqheight())
        
        return progress_window, progress_bar, status_label, cancel_button

    def _get_output_extension(self, file_obj, decompress: bool) -> str:
        """
        Determine the output extension for a file based on compression and comments.
        - If decompress is False and file is compressed -> .comp
        - Else use file type from comments if present, otherwise file_obj.ext
        """
        # Base ext from comments or file_obj.ext
        if file_obj.index in self.archive_comments:
            base_ext = self.archive_comments[file_obj.index].get("file_type", file_obj.ext)
        else:
            base_ext = file_obj.ext

        # Normalize to something that starts with a dot
        if not base_ext.startswith("."):
            base_ext = f".{base_ext.lstrip('.')}" if base_ext else ".bin"

        if not decompress and file_obj.comp_flag:
            return ".comp"
        if base_ext.lower() == '.bin' and getattr(file_obj, 'asset_type', None) and file_obj.asset_type.extension != '.bin':
            return file_obj.asset_type.extension
        return base_ext

    def _get_effective_filename(self, file_obj, out_ext: str) -> str:
        """
        Compute the effective filename for extraction.

        - For AFS archives, use file_obj.filename if present, but ensure extension = out_ext.
        - For non-AFS:
          * Default: file + zero-based, four-digit hex ID + out_ext
          * For VAG (.vag): use internal name at 0x20, then + ".vag"
        """
        is_afs = getattr(self, "is_afs_archive", False)

        # AFS: use stored filename, but normalize extension
        if is_afs and getattr(file_obj, "filename", None):
            base, _ = os.path.splitext(file_obj.filename)
            return base + out_ext

        # Non-AFS:

        # Special case: VAG internal name at 0x20
        if out_ext.lower() == ".vag" and file_obj.data and len(file_obj.data) >= 0x30:
            name_bytes = file_obj.data[0x20:0x30]
            zero_pos = name_bytes.find(b"\x00")
            if zero_pos != -1:
                name_bytes = name_bytes[:zero_pos]
            try:
                base_name = name_bytes.decode("ascii", errors="ignore").strip()
            except Exception:
                base_name = ""

            if base_name:
                return base_name + ".vag"

        # Default fallback
        return f"file{format_file_id(file_obj.index)}{out_ext}"
    
    def _cancel_extraction(self, progress_window):
        """Handle extraction cancellation"""
        self.extraction_cancelled = True
        progress_window.destroy()

    def _get_extracted_bytes(self, file_obj, decompress: bool) -> bytes:
        """Keep payload, decompressed allocation and raw storage boundaries separate."""
        if not file_obj:
            return b""
        data = file_obj.data or b""
        block_size = int(file_obj.block_size)
        allocation = int(file_obj.uncomp_size)
        if len(data) < block_size or allocation < 0:
            raise ArchiveError("Entry storage is truncated or has an invalid size.")
        raw = data[:block_size]
        if not decompress:
            return raw
        if file_obj.comp_flag:
            decoded_size, _ = inspect_comp(raw)
            if decoded_size > allocation:
                raise ArchiveError(f"Entry {format_file_id(file_obj.index)} decodes to {decoded_size:,} bytes, exceeding its {allocation:,}-byte allocation.")
            return lzss_decompress(raw)
        if allocation > len(raw):
            raise ArchiveError("Uncompressed entry exceeds its stored block.")
        return raw[:allocation]

    def _view_hex_selected_files(self, raw=False, original=False, replacement_only=False):
        if self.archive_busy:
            return
        entries = []
        for row in self.archive_tree.selection():
            entry = self._entries_by_id[parse_file_id(self.archive_tree.item(row, 'values')[0])]
            if replacement_only and entry.index - 1 not in self.archive_replacements:
                continue
            entry = copy.copy(entry)
            baseline = entry.data
            if original:
                stored = self.archive_document.entries[entry.index - 1]
                entry.data = bytes(self.archive_document.data[stored.offset:stored.offset + stored.block_size])
                entry.offset, entry.block_size = stored.offset, stored.block_size
                entry.uncomp_size, entry.comp_flag = stored.uncomp_size, stored.comp_flag
            entries.append((entry, baseline))
        for entry, baseline in entries:
            self.archive_status_var.set('Loading hex data…')
            def opened(data, entry=entry, baseline=baseline):
                name = entry.filename or f'file{format_file_id(entry.index)}{entry.ext}'
                if original:
                    name += ' (Original)'
                state = [baseline]
                def apply(value):
                    editor = window.hex_editor
                    revision = editor.document.revision
                    def applied():
                        state[0] = self._entries_by_id[entry.index].data
                        if window.winfo_exists() and revision == editor.document.revision:
                            editor.document.mark_saved()
                            editor._status()
                            editor.status.set('Edits staged in archive. Save Archive or Save Project to keep them.')
                            messagebox.showinfo('Changes saved',
                                'Hex changes saved to the archive entry.\n\nSave Archive or Save Project to save them to disk.',parent=window)
                    self._stage_hex_edit(entry.index, state[0], value, applied)
                window = show_hex_view(data=data, parent=self.window, filename=name, raw=raw,
                    block_hex=entry.offset, length_hex=len(data), readonly=original,
                    on_apply=apply if not raw and not original else None)
                self._update_status_bar()
            self.jobs.submit(lambda entry=entry: self._get_extracted_bytes(entry, decompress=not raw), opened,
                             lambda exc: messagebox.showerror('Hex Viewer', str(exc), parent=self.window))

    def _stage_hex_edit(self, file_id, baseline, data, on_done=None, *, on_error=None, editor_name='hex editor'):
        if self.archive_busy:
            raise ArchiveError('Wait for the current archive operation to finish.')
        current = self._entries_by_id.get(file_id)
        if current is None or current.data != baseline:
            raise ArchiveError(f'This entry changed after the {editor_name} opened. Reopen it before applying edits.')
        if self.archive_document.kind == 'koc' and self.archive_game_format is None:
            game = self._choose_archive_game()
            if game is None:
                return
            self.archive_game_format = game
        self.archive_busy = True
        self.archive_status_var.set(f'Preparing {editor_name} replacement…')
        document, game = self.archive_document, self.archive_game_format
        replacements = dict(self.archive_replacements)
        def work():
            previous=replacements.get(file_id-1)
            value=prepare_replacement(document,file_id-1,data,mode='Match original',path='',game_format=game)
            from dataclasses import replace
            replacements[file_id-1]=replace(value,append_group=previous.append_group,creation=previous.creation,added_parts=previous.added_parts,head_row_order=previous.head_row_order) if previous else value
            plan = build_archive(document, replacements, game)
            return replacements, plan
        def failed(exc):
            self.archive_busy = False
            messagebox.showerror(f'Save {editor_name} edit', str(exc), parent=self.window)
            self.archive_status_var.set(f'Save failed. Edits remain in the {editor_name}.')
            if on_error:
                on_error(exc)
        def done(result):
            self.archive_busy = False
            replacements, plan = result
            try:self._commit_project_archive(replacements, game, self._prepare_project_archive(replacements, plan))
            except ArchiveError as exc:failed(exc);return
            self._apply_replacement_plan(replacements, plan, game)
            if on_done:
                on_done()
        self.jobs.submit(work, done, failed)
        return True

    def _choose_archive_game(self):
        """Standalone archives do not reliably identify their allocation profile."""
        dialog = tk.Toplevel(self.window)
        dialog.withdraw()
        dialog.title('Archive format')
        window_header(dialog,'Archive Format')
        dialog.transient(self.window)
        panel = ttk.Frame(dialog, padding=14)
        panel.pack(fill='both', expand=True)
        choice = tk.StringVar(dialog, 'koc2')
        for text, value in [('King of Colosseum II', 'koc2'), ('King of Colosseum Red / Green', 'koc1')]:
            ttk.Radiobutton(panel, text=text, value=value, variable=choice).pack(anchor='w')
        result = []
        def accept():
            result.append(choice.get())
            dialog.destroy()
        buttons = ttk.Frame(panel)
        buttons.pack(fill='x', pady=(12, 0))
        ttk.Button(buttons, text='Cancel', command=dialog.destroy).pack(side='right')
        ttk.Button(buttons, text='Apply', command=accept).pack(side='right', padx=(0,8))
        dialog.update_idletasks()
        x = self.window.winfo_rootx() + max(0, (self.window.winfo_width() - dialog.winfo_reqwidth()) // 2)
        y = self.window.winfo_rooty() + max(0, (self.window.winfo_height() - dialog.winfo_reqheight()) // 2)
        dialog.geometry(f'+{x}+{y}')
        show_centered(dialog)
        dialog.grab_set()
        dialog.wait_window()
        return result[0] if result else None

    def _extract_selected_files(self, decompress=False):
        """Extract selected files from the archive.

        Single selection:
            - Show Save As dialog with appropriate extension.
        Multiple selection:
            - Show folder dialog; write all there with auto-names.
        """
        tree = self.archive_tree
        files_list = self.archive_files

        selected_items = tree.selection()
        if not selected_items:
            messagebox.showwarning("No Selection", "Please select files to extract.")
            return

        # Single file: Save As
        if len(selected_items) == 1:
            item = selected_items[0]
            item_values = tree.item(item, "values")
            if not item_values:
                return

            file_id = parse_file_id(item_values[0])
            file_obj = next((f for f in files_list if f.index == file_id), None)
            if not file_obj:
                messagebox.showwarning("Error", "Selected file not found in archive.")
                return

            # Determine extension to propose
            out_ext = self._get_output_extension(file_obj, decompress=decompress)
            label, pattern = extension_label(out_ext)

            # Default filename using the internal VAG name or hexadecimal File ID
            default_name = self._get_effective_filename(file_obj, out_ext)

            save_path = filedialog.asksaveasfilename(
                parent=self.window,
                title="Save File As",
                defaultextension=out_ext,
                initialfile=default_name,
                filetypes=[(label, pattern), ("All files", "*.*")]
            )
            if not save_path:
                return

            # Actually extract
            try:
                data = self._get_extracted_bytes(file_obj, decompress=decompress)

                with open(save_path, "wb") as f:
                    f.write(data)

                messagebox.showinfo("Extraction Complete", f"Saved:\n{save_path}")
            except Exception as e:
                messagebox.showerror("Error", f"Failed to extract file:\n{e}")

            return  # done for single file

        # Multiple files: choose folder and write in bulk
        folder = filedialog.askdirectory(
            parent=self.window,
            title="Select folder to extract selected files"
        )
        if not folder:
            return

        # Progress window (optional: could reuse existing one)
        progress_window, progress_bar, status_label, _ = self._show_progress_window(
            "Extracting Files", show_cancel=False
        )

        extracted_count = 0
        errors = []
        total_files = len(selected_items)
        self.extraction_cancelled = False

        for i, item in enumerate(selected_items):
            item_values = tree.item(item, "values")
            if not item_values:
                continue

            file_id = parse_file_id(item_values[0])
            file_obj = next((f for f in files_list if f.index == file_id), None)
            if not file_obj:
                errors.append(f"File {format_file_id(file_id)} not found")
                continue

            out_ext = self._get_output_extension(file_obj, decompress=decompress)
            filename = self._get_effective_filename(file_obj, out_ext)

            filepath = os.path.join(folder, filename)

            # Update progress
            progress = ((i + 1) / total_files) * 100
            progress_bar["value"] = progress
            status_label.config(text=f"Extracting... {filename}")
            progress_window.update()

            try:
                data = self._get_extracted_bytes(file_obj, decompress=decompress)

                with open(filepath, "wb") as f:
                    f.write(data)

                extracted_count += 1

            except Exception as e:
                errors.append(f"Error extracting file {format_file_id(file_id)}: {e}")

        progress_window.destroy()

        if errors:
            msg = "\n".join(errors[:10])
            if len(errors) > 10:
                msg += f"\n... and {len(errors) - 10} more errors"
            messagebox.showwarning(
                "Extraction Complete with Errors",
                f"Successfully extracted {extracted_count} files.\n\nErrors:\n{msg}"
            )
        else:
            messagebox.showinfo(
                "Extraction Complete",
                f"Successfully extracted {extracted_count} files to:\n{folder}"
            )

    def _extract_all_files(self, decompress=False):
        """Extract all files from the current archive.

        - Ask for a folder.
        - Create a subfolder named after the archive with _RAW or _Decompressed.
        - Use auto filenames and extension rules.
        """
        files_list = self.archive_files

        if not files_list:
            messagebox.showwarning("No Files", "No files found in archive.")
            return

        # Choose base folder
        base_folder = filedialog.askdirectory(
            parent=self.window,
            title="Select folder to extract all files"
        )
        if not base_folder:
            return

        # Subfolder named after the archive with _RAW or _Decompressed
        archive_label = self.archive_name if self.archive_name else "archive"
        suffix = "_Decompressed" if decompress else "_RAW"
        subfolder_name = f"{archive_label}{suffix}"

        extract_dir = os.path.join(base_folder, subfolder_name)
        os.makedirs(extract_dir, exist_ok=True)

        # Progress window with cancel option
        progress_window, progress_bar, status_label, cancel_button = self._show_progress_window(
            "Extracting All Files", show_cancel=True
        )

        extracted_count = 0
        errors = []
        self.extraction_cancelled = False
        total_files = len(files_list)

        for i, file_obj in enumerate(files_list):
            if self.extraction_cancelled:
                break

            out_ext = self._get_output_extension(file_obj, decompress=decompress)
            filename = self._get_effective_filename(file_obj, out_ext)

            filepath = os.path.join(extract_dir, filename)

            # Update progress
            progress = ((i + 1) / total_files) * 100
            progress_bar["value"] = progress
            status_label.config(text=f"Extracting... {filename}")
            progress_window.update()

            try:
                data = self._get_extracted_bytes(file_obj, decompress=decompress)

                with open(filepath, "wb") as f:
                    f.write(data)

                extracted_count += 1

            except Exception as e:
                errors.append(f"Error extracting file {format_file_id(file_obj.index)}: {e}")

        progress_window.destroy()

        if errors:
            msg = "\n".join(errors[:10])
            if len(errors) > 10:
                msg += f"\n... and {len(errors) - 10} more errors"
            messagebox.showwarning(
                "Extraction Complete with Errors",
                f"Successfully extracted {extracted_count} files from {self.archive_name}.\n\nErrors:\n{msg}"
            )
        else:
            messagebox.showinfo(
                "Extraction Complete",
                f"Successfully extracted {extracted_count} files from {self.archive_name}.\n\n"
                f"Output folder:\n{extract_dir}"
            )


class PropertiesWindow:
    """Properties window for archive files"""

    def __init__(self, parent, file_obj, comments_dict, archive_name, archive_tool_window):
        self.parent = parent
        self.file_obj = file_obj
        self.comments_dict = comments_dict
        self.archive_name = archive_name
        self.archive_tool_window = archive_tool_window

        # Create window (HIDDEN FIRST to prevent top-left flash)
        self.window = tk.Toplevel(parent)
        self.window.withdraw()  # <-- key line
        self.window.title(f"Properties - File {format_file_id(file_obj.index)}")
        window_header(self.window,'File Properties')

        # Smaller height for AFS (fewer rows), original size for others
        is_afs = getattr(self.archive_tool_window, "is_afs_archive", False)
        if is_afs:
            self.window.geometry("540x355")
        else:
            self.window.geometry("540x510")

        self.window.resizable(False, False)

        # Make window modal
        self.window.transient(parent)
        self.window.grab_set()

        # Available file types (including .koctext)
        self.file_types = ['.mdl', '.tm2', '.hd', '.bd', '.piw', '.bin', '.txt', '.koctext',
                           '.adpcm', '.wav', '.adx', '.vag', '.mp3', '.flac', '.ogg',
                           '.png', '.jpg', '.bmp', '.tga', '.tiff', '.webp', '.gif', '.ico',
                           '.afs', '.elf', '.pss', '.sfd', '.pal', '.icn', '.sys', '.mot', '.parts', '.seq', '.cmp1']

        # Get current properties
        current_props = comments_dict.get(file_obj.index, {})
        current_file_type = current_props.get('file_type', file_obj.ext)
        current_comment = current_props.get('comment', '')
        current_table1 = current_props.get('table1_length', '')
        current_table2 = current_props.get('table2_length', '')

        self._create_widgets(current_file_type, current_comment, current_table1, current_table2)
        self._opening_values = self._property_values()

        # IMPORTANT: let Tk compute final widget sizes before centering
        self.window.update_idletasks()

        # Center the window
        self._center_window()

        # NOW show it (already centered)
        show_centered(self.window)

        # Handle window close
        self.window.protocol("WM_DELETE_WINDOW", self._on_close)
    
    def _create_widgets(self, current_file_type, current_comment, current_table1, current_table2):
        """Create the properties window widgets"""
        main_frame = ttk.Frame(self.window, padding=12)
        main_frame.pack(fill=tk.BOTH, expand=True)

        main_frame.columnconfigure(0, weight=0)
        main_frame.columnconfigure(1, weight=1)

        is_afs = getattr(self.archive_tool_window, "is_afs_archive", False)

        # Row indices
        row = 0

        # Row 0: File ID
        ttk.Label(main_frame, text="File ID").grid(
            row=row, column=0, sticky=tk.W, pady=(0, 8), padx=(0, 15)
        )
        self.file_id_label = ttk.Label(main_frame, text=format_file_id(self.file_obj.index))
        self.file_id_label.grid(
            row=row, column=1, sticky=tk.W, pady=(0, 8), padx=(0, 10)
        )
        row += 1

        # Row 1: Filename (both AFS and non-AFS)
        ttk.Label(main_frame, text="Filename").grid(
            row=row, column=0, sticky=tk.W, pady=8, padx=(0, 15)
        )
        if is_afs:
            # AFS: use stored filename or fileN
            filename = getattr(self.file_obj, "filename", None) or f"file{format_file_id(self.file_obj.index)}"
        else:
            # Non-AFS: derive filename like in ArchiveTool tree
            file_type = current_file_type or self.file_obj.ext
            if not file_type.startswith("."):
                file_type_ext = f".{file_type.lstrip('.')}" if file_type else ".bin"
            else:
                file_type_ext = file_type

            if (
                file_type_ext.lower() == ".vag"
                and self.file_obj.data
                and len(self.file_obj.data) >= 0x30
            ):
                name_bytes = self.file_obj.data[0x20:0x30]
                zero_pos = name_bytes.find(b"\x00")
                if zero_pos != -1:
                    name_bytes = name_bytes[:zero_pos]
                try:
                    base_name = name_bytes.decode("ascii", errors="ignore").strip()
                except Exception:
                    base_name = ""
                if not base_name:
                    base_name = f"file{format_file_id(self.file_obj.index)}"
                filename = base_name + ".vag"
            else:
                filename = f"file{format_file_id(self.file_obj.index)}{file_type_ext}"

        self.filename_label = ttk.Label(main_frame, text=filename)
        self.filename_label.grid(
            row=row, column=1, sticky=tk.W, pady=8, padx=(0, 10)
        )
        row += 1

        # Row 2 (non-AFS only): Compressed
        if not is_afs:
            ttk.Label(main_frame, text="Compressed").grid(
                row=row, column=0, sticky=tk.W, pady=8, padx=(0, 15)
            )
            compressed_text = "Yes" if self.file_obj.comp_flag else "No"
            self.compressed_label = ttk.Label(main_frame, text=compressed_text)
            self.compressed_label.grid(
                row=row, column=1, sticky=tk.W, pady=8, padx=(0, 10)
            )
            row += 1

        # Next row: Extension
        ttk.Label(main_frame, text="Extension").grid(
            row=row, column=0, sticky=tk.W, pady=8, padx=(0, 15)
        )
        self.file_type_var = tk.StringVar(value=current_file_type)
        self.file_type_combo = ttk.Combobox(
            main_frame,
            textvariable=self.file_type_var,
            values=self.file_types,
            state="readonly",
        )
        self.file_type_combo.grid(
            row=row, column=1, sticky=tk.EW, pady=8, padx=(0, 10)
        )
        if is_afs:
            # Do not allow changing file type for AFS
            self.file_type_combo.configure(state="disabled")
        row += 1

        # Next row: Comments
        ttk.Label(main_frame, text="Comments").grid(
            row=row, column=0, sticky=tk.W, pady=8, padx=(0, 15)
        )
        self.comment_var = tk.StringVar(value=current_comment)
        self.comment_entry = ttk.Entry(main_frame, textvariable=self.comment_var)
        self.comment_entry.grid(
            row=row, column=1, sticky=tk.EW, pady=8, padx=(0, 10)
        )
        row += 1

        # Table length fields: only for non-AFS, and only enabled for .koctext
        if not is_afs:
            ttk.Label(main_frame, text="Table 1 Length").grid(
                row=row, column=0, sticky=tk.W, pady=8, padx=(0, 15)
            )
            self.table1_var = tk.StringVar(value=current_table1)
            self.table1_entry = ttk.Entry(main_frame, textvariable=self.table1_var)
            self.table1_entry.grid(
                row=row, column=1, sticky=tk.EW, pady=8, padx=(0, 10)
            )
            row += 1

            ttk.Label(main_frame, text="Table 2 Length").grid(
                row=row, column=0, sticky=tk.W, pady=8, padx=(0, 15)
            )
            self.table2_var = tk.StringVar(value=current_table2)
            self.table2_entry = ttk.Entry(main_frame, textvariable=self.table2_var)
            self.table2_entry.grid(
                row=row, column=1, sticky=tk.EW, pady=8, padx=(0, 10)
            )
            row += 1
        else:
            # For AFS, table lengths not used
            self.table1_var = tk.StringVar(value="")
            self.table2_var = tk.StringVar(value="")

        # Separator
        ttk.Separator(main_frame, orient="horizontal").grid(
            row=row, column=0, columnspan=2, sticky=tk.EW, pady=(15, 10)
        )
        row += 1

        # Replacement file
        ttk.Label(main_frame, text="Replacement file").grid(
            row=row, column=0, sticky=tk.W, pady=(0, 8), padx=(0, 15)
        )
        pending = self.archive_tool_window.archive_replacements.get(self.file_obj.index - 1)
        self.original_replacement_path = pending.path if pending else ""
        self.replacement_path_var = tk.StringVar(value=self.original_replacement_path)
        self.replacement_selected = False

        replacement_container = ttk.Frame(main_frame)
        replacement_container.grid(
            row=row, column=1, sticky=tk.EW, pady=(0, 8), padx=(0, 10)
        )

        self.replacement_entry = ttk.Entry(
            replacement_container, textvariable=self.replacement_path_var
        )
        self.replacement_entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.replacement_button = ttk.Button(
            replacement_container,
            text="...",
            command=self._replacement_file,
            width=5,
        )
        self.replacement_button.pack(side=tk.RIGHT, padx=(5, 0))
        self.clear_replacement_button = ttk.Button(replacement_container, text="Clear", width=6,
                                                   command=lambda: self.replacement_path_var.set(""))
        self.clear_replacement_button.pack(side=tk.RIGHT, padx=(5, 0))
        row += 1

        self.replacement_mode = tk.StringVar(value="Match original")
        self.replacement_game = tk.StringVar(value=MODEL_FORMAT_NAMES.get(self.archive_tool_window.archive_game_format, ""))
        if pending:
            self.replacement_mode.set("Already compressed" if Path(pending.path).suffix.lower() == ".comp"
                                      else "Compress" if pending.comp_flag else "Store uncompressed")
        self.original_replacement_mode = self.replacement_mode.get()
        self.original_replacement_game = self.replacement_game.get()
        if not is_afs:
            ttk.Label(main_frame, text="Replacement mode").grid(row=row, column=0, sticky=tk.W, pady=6)
            ttk.Combobox(main_frame, state="readonly", textvariable=self.replacement_mode,
                         values=("Match original", "Compress", "Store uncompressed", "Already compressed")).grid(row=row, column=1, sticky=tk.EW, pady=6, padx=(0, 10))
            row += 1
            ttk.Label(main_frame, text="Archive game").grid(row=row, column=0, sticky=tk.W, pady=6)
            ttk.Combobox(main_frame, state="disabled" if self.archive_tool_window.iso_file_path else "readonly", textvariable=self.replacement_game,
                         values=tuple(MODEL_FORMAT_NAMES.values())).grid(row=row, column=1, sticky=tk.EW, pady=6, padx=(0, 10))
            row += 1

        _,buttons=dialog_actions(self.window,primary=('Save',self._save_properties),cancel=('Cancel',self._on_close))
        self.save_button=buttons['Save']

        # For non-AFS, set table fields enabled/disabled based on file type
        if not is_afs:
            self._update_table_fields_state()
            self.file_type_combo.bind(
                "<<ComboboxSelected>>",
                lambda e: self._update_table_fields_state()
            )
    
    def _update_table_fields_state(self):
        """Enable table fields only when file type is .koctext"""
        # Only applicable for non-AFS (AFS has no table entries displayed)
        is_afs = getattr(self.archive_tool_window, "is_afs_archive", False)
        if is_afs:
            return

        file_type = (self.file_type_var.get() or "").lower()
        if file_type == ".koctext":
            self.table1_entry.config(state="normal")
            self.table2_entry.config(state="normal")
        else:
            self.table1_entry.config(state="disabled")
            self.table2_entry.config(state="disabled")
            # Optionally clear values when disabled
            # self.table1_var.set("")
            # self.table2_var.set("")
    
    def _save_properties(self):
        """Save the properties"""
        archive = self.archive_tool_window
        if archive.archive_busy:
            return
        path = self.replacement_path_var.get().strip()
        changed = (path != self.original_replacement_path or self.replacement_selected
                   or bool(path) and (self.replacement_mode.get() != self.original_replacement_mode
                                     or self.replacement_game.get() != self.original_replacement_game))
        if not changed:
            self._commit_properties()
            return
        game = next((key for key, name in MODEL_FORMAT_NAMES.items() if name == self.replacement_game.get()), None)
        if archive.iso_file_path:
            game = archive.archive_game_format
        mode = self.replacement_mode.get()
        archive.archive_busy = True
        self.save_button.state(["disabled"])
        self.replacement_button.state(["disabled"])
        replacements = dict(archive.archive_replacements)

        def worker():
            try:
                index = self.file_obj.index - 1
                if path:
                    with open(path, "rb") as handle:
                        data = handle.read()
                    document=archive.archive_document;previous=replacements.get(index)
                    if index>=len(document.entries):
                        document=parse_archive(build_archive(document,replacements,game).to_bytes(),game)
                    value=prepare_auto_replacement(document,index,data,mode,path,game,target_type=getattr(self.file_obj,"asset_type",None))
                    from dataclasses import replace
                    replacements[index]=replace(value,append_group=previous.append_group,creation=previous.creation,added_parts=previous.added_parts,head_row_order=previous.head_row_order) if previous else value
                else:
                    if index>=len(archive.archive_document.entries):
                        from koctool.archive.archive_injection import creation_replacement
                        replacements[index]=creation_replacement(replacements[index])
                    else:replacements.pop(index,None)
                plan = build_archive(archive.archive_document, replacements, game)
                output = archive._prepare_project_archive(replacements, plan)
            except Exception as exc:
                self.window.after(0, failed, str(exc))
            else:
                self.window.after(0, done, plan, output)

        def failed(error):
            archive.archive_busy = False
            self.save_button.state(["!disabled"])
            self.replacement_button.state(["!disabled"])
            messagebox.showerror("Replacement failed", error, parent=self.window)

        def done(plan, output):
            archive.archive_busy = False
            try:archive._commit_project_archive(replacements, game, output)
            except ArchiveError as exc:failed(str(exc));return
            archive._apply_replacement_plan(replacements, plan, game)
            self._commit_properties()

        threading.Thread(target=worker, daemon=True).start()

    def _commit_properties(self):
        file_id = self.file_obj.index
        previous = dict(self.comments_dict.get(file_id, {}))
        
        # Get values
        file_type = self.file_type_var.get()
        comment = self.comment_var.get().strip()
        table1_length = self.table1_var.get().strip()
        table2_length = self.table2_var.get().strip()
        # Update table fields state based on the new file type
        self._update_table_fields_state()
        
        # Update comments dictionary (in-memory only)
        if file_id not in self.comments_dict:
            self.comments_dict[file_id] = {}

        self.comments_dict[file_id].update({
            'file_type': file_type,
            'comment': comment,
            'table1_length': table1_length,
            'table2_length': table2_length
        })
        if self.archive_tool_window.iso_file_path and previous != self.comments_dict[file_id]:
            self.archive_tool_window.main_app._mark_unsaved()

        # Persist in MainApp for this session
        if self.archive_name and hasattr(self.archive_tool_window.main_app, "archive_comment_db"):
            comment_key = self.archive_tool_window._get_comment_key(self.archive_name)
            # Make sure main cache exists and copy current comments_dict
            self.archive_tool_window.main_app.archive_comment_db[comment_key] = dict(self.comments_dict)

        # No automatic disk save here

        # Update tree
        self.archive_tool_window._refresh_tree_comments()
        messagebox.showinfo('Changes saved', 'Properties saved in the current session.', parent=self.window)
        self._close_window()

    def _property_values(self):
        return tuple(v.get() for v in (self.file_type_var,self.comment_var,self.table1_var,self.table2_var,
            self.replacement_path_var,self.replacement_mode,self.replacement_game))
    
    def _on_close(self):
        """Close the properties window"""
        if self.archive_tool_window.archive_busy:
            return
        if self.replacement_selected or self._property_values()!=self._opening_values:
            answer=messagebox.askyesnocancel('Unsaved properties','Save your property changes before closing?',parent=self.window)
            if answer is None:return
            if answer:self._save_properties();return
        self._close_window()

    def _close_window(self):
        self.window.grab_release()
        self.window.destroy()
        
    def _center_window(self):
        """Center the window on the parent window"""
        self.window.update_idletasks()
        
        # Get parent window dimensions
        parent_width = self.parent.winfo_width()
        parent_height = self.parent.winfo_height()
        parent_x = self.parent.winfo_x()
        parent_y = self.parent.winfo_y()
        
        # Get window dimensions
        window_width = self.window.winfo_width()
        window_height = self.window.winfo_height()
        
        # Calculate position
        x = parent_x + (parent_width // 2) - (window_width // 2)
        y = parent_y + (parent_height // 2) - (window_height // 2)
        
        # Set position
        self.window.geometry(f"+{x}+{y}")
    
    def _replacement_file(self):
        """Handle Replacement file button click"""
        path = filedialog.askopenfilename(parent=self.window, title=f"Replacement for file {format_file_id(self.file_obj.index)}",
                                          filetypes=[("All files", "*.*")])
        if path:
            self.replacement_path_var.set(path)
            self.replacement_selected = True
            if not self.archive_tool_window.is_afs_archive:
                self.replacement_mode.set("Already compressed" if Path(path).suffix.lower() == ".comp" else "Match original")
