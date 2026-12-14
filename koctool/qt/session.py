"""Project state shared by every page.

The attribute and method names match the legacy ``MainApp`` so the model layer
(EditMemorySession, restoration, staging helpers) works unchanged.
"""
from datetime import datetime
import json
import os
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

from koctool.archive.archive_injection import ArchivePlan
from koctool.iso.inventory_reader import GAMES, IsoImage
from koctool.iso.reader import PS2ISOReader
from koctool.projects import app_settings
from koctool.projects.file_replacement import FileReplacement
from koctool.projects.output_iso import default_output_iso, resolve_output_iso

GAME_TITLES = {
    'SLPM_656.02': 'King of Colosseum II',
    'SLPM_652.06': 'King of Colosseum (Green)',
    'SLPM_651.76': 'King of Colosseum (Red)',
}
GAME_SUBTITLES = {
    'SLPM_656.02': '',
    'SLPM_652.06': 'NOAH × Zero-One Disc',
    'SLPM_651.76': 'Shin Nippon × Zen Nippon × Pancrase Disc',
}
KOC2 = 'SLPM_656.02'


def encode_iso_datetime(moment):
    """ISO 9660 7-byte recording time with the local GMT offset in 15-minute units."""
    offset = moment.astimezone().utcoffset() if moment.tzinfo is None else moment.utcoffset()
    quarters = int(offset.total_seconds() // 900) if offset is not None else 0
    quarters = max(-48, min(52, quarters))
    return bytes([moment.year - 1900, moment.month, moment.day, moment.hour, moment.minute,
                  moment.second, quarters & 0xFF])


class ProjectSession(QObject):
    opened = pyqtSignal()
    closed = pyqtSignal()
    dirty_changed = pyqtSignal(bool)
    assets_changed = pyqtSignal(object)      # source page (or None) that staged new assets
    saved = pyqtSignal(str)
    details_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config_file = app_settings.CONFIG_FILE
        self.flush_callback = None
        self._reset_state()

    # ------------------------------------------------------------------ state
    def _reset_state(self):
        self.iso_reader = None
        self.iso_entries = {}
        self.current_iso_path = None
        self.output_iso_path = None
        self.current_project_path = None
        self.project_name = None
        self.has_unsaved_changes = False
        self._change_revision = 0
        self.replaced_files = {}
        self.archive_edits = {}
        self.archive_comment_db = {}
        self.text_width = 'full'
        self.edit_mode_defaults_version = 0
        from koctool.model.text_style import set_width
        set_width('full')

    @property
    def is_open(self):
        return self.iso_reader is not None

    @property
    def serial(self):
        return self.iso_reader.get_game_name() if self.iso_reader else None

    @property
    def game_title(self):
        return GAME_TITLES.get(self.serial, self.serial or '')

    @property
    def is_koc2(self):
        return self.serial == KOC2

    @property
    def display_name(self):
        if self.project_name:
            return self.project_name
        if self.current_project_path:
            return Path(self.current_project_path).stem
        return 'Untitled project'

    # ------------------------------------------------- legacy MainApp protocol
    def _mark_unsaved(self):
        self._change_revision += 1
        was = self.has_unsaved_changes
        self.has_unsaved_changes = True
        if not was:
            self.dirty_changed.emit(True)

    def _mark_saved(self):
        was = self.has_unsaved_changes
        self.has_unsaved_changes = False
        if was:
            self.dirty_changed.emit(False)

    def _update_title(self):
        self.dirty_changed.emit(self.has_unsaved_changes)

    def _flush_wrestler_editor(self):
        """Legacy name: stage every page's pending edits before a project-wide operation."""
        return self.flush_callback() if self.flush_callback else True

    def _find_file_with_record_offset(self, file_path):
        entry = self.find_entry(file_path)
        return (entry, entry.record_offset) if entry else (None, None)

    def notify_assets_changed(self, source=None):
        self.assets_changed.emit(source)

    # -------------------------------------------------------------- ISO index
    def find_entry(self, file_path):
        return self.iso_entries.get(file_path.replace('\\', '/').strip('/').casefold())

    def _index_iso(self, path):
        with IsoImage(path) as image:
            self.iso_entries = {e.path.strip('/').casefold(): e for e in image.entries}

    def _open_iso(self, path):
        reader = PS2ISOReader(path)
        reader.open()
        try:
            self._index_iso(path)
        except Exception:
            reader.close()
            raise
        self.iso_reader = reader
        self.current_iso_path = path

    # --------------------------------------------------------------- lifecycle
    def new_project(self, name, iso_path, output_iso):
        self.close_project()
        self._open_iso(iso_path)
        self.project_name = name
        self.output_iso_path = output_iso
        self.has_unsaved_changes = True
        self._change_revision = 1
        self.opened.emit()
        self.dirty_changed.emit(True)

    def close_project(self):
        was_open = self.is_open
        if self.iso_reader:
            self.iso_reader.close()
        self._reset_state()
        if was_open:
            self.closed.emit()
            self.dirty_changed.emit(False)

    @staticmethod
    def read_manifest(project_path):
        """Parse and validate a .kocproj file on the UI thread (fast, no ISO access)."""
        with open(project_path, 'r', encoding='utf-8') as handle:
            data = json.load(handle)
        if 'source_iso' not in data or 'replacements' not in data:
            raise ValueError('Invalid project file format.')
        if data.get('text_width', 'full') not in ('full', 'half'):
            raise ValueError('Invalid project text-width setting.')
        version = data.get('edit_mode_defaults_version', 0)
        if type(version) is not int or version not in (0, 1):
            raise ValueError('Invalid Edit Mode defaults setting.')
        source = data['source_iso']
        if not os.path.isabs(source):
            source = os.path.join(os.path.dirname(os.path.abspath(project_path)), source)
        return data, source

    @staticmethod
    def load_assets(project_path, data, source_iso, context):
        """Worker-thread part of opening a project."""
        from koctool.projects.project_replacements import load_project_assets
        return load_project_assets(project_path, data, source_iso=source_iso,
                                   progress=context.progress, cancelled=context.cancelled)

    def adopt_project(self, project_path, data, source_iso, assets):
        """UI-thread commit once assets have loaded."""
        output = resolve_output_iso(data.get('output_iso') or default_output_iso(source_iso), source_iso, project_path)
        self.close_project()
        self._open_iso(source_iso)
        self.output_iso_path = output
        self.current_project_path = str(project_path)
        self.replaced_files, self.archive_edits, self.archive_comment_db = assets
        self.edit_mode_defaults_version = data.get('edit_mode_defaults_version', 0)
        self.text_width = data.get('text_width', 'full')
        from koctool.model.text_style import set_width
        set_width(self.text_width)
        self.project_name = data.get('project_name') or Path(project_path).stem
        self.has_unsaved_changes = False
        app_settings.remember_project(project_path)
        self.opened.emit()
        self.dirty_changed.emit(False)

    def save_job(self, project_path):
        """Return a worker function that writes the project; commit with ``finish_save``."""
        args = (project_path, self.project_name, self.current_iso_path, dict(self.replaced_files),
                dict(self.archive_edits), self.archive_comment_db)
        options = dict(output_iso=self.output_iso_path, text_width=self.text_width,
                       edit_mode_defaults_version=self.edit_mode_defaults_version, game_serial=self.serial)
        revision = self._change_revision
        snapshot = (args[3], args[4])

        def work(context):
            from koctool.projects.project_replacements import save_project
            return save_project(*args, progress=context.progress, **options), revision, snapshot
        return work

    def finish_save(self, project_path, result):
        (replacements, edits), revision, (files_before, edits_before) = result
        if revision == self._change_revision:
            # Saved assets now refer to the project folder instead of temporary data.
            self.replaced_files, self.archive_edits = dict(replacements), dict(edits)
        else:
            # Something was staged while saving: only adopt entries that did not change since.
            for key, value in replacements.items():
                if self.replaced_files.get(key) is files_before.get(key):
                    self.replaced_files[key] = value
            for key, value in edits.items():
                if self.archive_edits.get(key) is edits_before.get(key):
                    self.archive_edits[key] = value
        self.current_project_path = str(project_path)
        if self.project_name is None:
            self.project_name = Path(project_path).stem
        app_settings.remember_project(project_path)
        if revision == self._change_revision:
            self._mark_saved()
        self.saved.emit(str(project_path))
        self.details_changed.emit()

    # ------------------------------------------------------------------ build
    def build_rows(self):
        from koctool.iso.iso_rebuild import IsoReplacement
        from koctool.model.green_roster_availability import prepare_build
        from koctool.model.short_name_fit import prepare_build as fit_short_names
        from koctool.model.entrance_sound_expansion import prepare_build as expand_sound_ids
        from koctool.model.referee_config_order import prepare_build as update_referee_order
        replacements = expand_sound_ids(self, fit_short_names(self, prepare_build(self)))
        replacements = update_referee_order(self, replacements)
        from koctool.model.painted_hair_runtime import prepare_build as apply_painted_hair
        replacements = apply_painted_hair(self, replacements)
        if self.is_koc2:
            from koctool.model.extended_attires import prepare_build as prepare_attires
            replacements = prepare_attires(self, replacements)
        rows = []
        for name, path in replacements.items():
            entry = self.find_entry(name)
            if entry is None or entry.is_directory:
                raise ValueError(f'Cannot locate ISO file and directory record: {name}')
            memory = isinstance(path, (ArchivePlan, FileReplacement))
            moment = datetime.now() if memory else datetime.fromtimestamp(os.path.getmtime(path))
            rows.append(IsoReplacement(name, entry.location, entry.size, entry.record_offset,
                                       '' if memory else path, encode_iso_datetime(moment),
                                       plan=path if memory else None))
        if not rows:
            raise ValueError('There are no changes to build yet.')
        return rows

    def output_path(self):
        output = resolve_output_iso(self.output_iso_path or default_output_iso(self.current_iso_path),
                                    self.current_iso_path, self.current_project_path)
        if os.path.abspath(output).casefold() == os.path.abspath(self.current_iso_path).casefold() or (
                os.path.exists(output) and os.path.samefile(output, self.current_iso_path)):
            # Saved projects fingerprint the source archives; overwriting the
            # source would make this project impossible to reopen.
            raise ValueError('The output ISO is the project’s source disc. Choose a different output ISO in '
                             'Project settings — the source must stay unmodified.')
        return output

    DVD5 = 4_700_372_992

    def build_estimate(self, rows):
        """(estimated output bytes, free bytes on the output drive)."""
        import shutil
        source = os.path.getsize(self.current_iso_path)
        growth = 0
        for row in rows:
            size = row.plan.size if row.plan is not None else os.path.getsize(row.path)
            growth += max(0, -(-size // 2048) * 2048 - -(-row.capacity // 2048) * 2048)
        folder = os.path.dirname(os.path.abspath(self.output_path())) or '.'
        free = shutil.disk_usage(folder).free
        return source + growth, free

    def build_job(self, rows, output):
        source = self.current_iso_path
        overwrite = os.path.abspath(source) == os.path.abspath(output) or (
            os.path.exists(output) and os.path.samefile(source, output))
        reader = self.iso_reader

        def work(context):
            from koctool.iso.iso_rebuild import rebuild_iso
            rebuild_iso(source, output, rows, context.progress,
                        before_replace=(lambda: reader.close()) if overwrite else None)
            check = PS2ISOReader(output)
            check.open()
            check.close()
            return output
        return work, overwrite

    def finish_build(self, output, overwrite):
        if not overwrite:
            return
        # The source now contains every replacement; nothing remains staged.
        self._open_iso(output)
        self.replaced_files.clear()
        self.archive_edits = {}
        self._mark_unsaved()
        self.notify_assets_changed(None)

    def reopen_reader(self):
        if self.iso_reader and self.iso_reader.file_handle is None:
            try:
                self.iso_reader.open()
            except Exception:
                pass

    # --------------------------------------------------------------- summary
    def pending_changes(self):
        """(path, kind, detail) rows describing what a build would write."""
        rows = []
        for key in sorted(set(self.replaced_files) | set(self.archive_edits), key=str.casefold):
            edit = self.archive_edits.get(key)
            value = self.replaced_files.get(key)
            if edit is not None:
                count = len(edit.replacements)
                rows.append((key, 'Archive', f'{count} entr{"y" if count == 1 else "ies"} replaced'))
            elif isinstance(value, FileReplacement):
                rows.append((key, 'Patched file', f'{value.size:,} bytes (in memory)'))
            elif isinstance(value, ArchivePlan):
                rows.append((key, 'Archive', f'{value.changed_count} entries'))
            elif value:
                rows.append((key, 'Replaced file', str(value)))
        return rows


def game_profile(serial):
    return GAMES.get(serial, (None, ''))[0]
