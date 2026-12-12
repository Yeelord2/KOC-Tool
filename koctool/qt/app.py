"""Entry point for the Qt interface."""
import sys


def main(argv=None):
    argv = list(sys.argv if argv is None else argv)
    _record_crashes()
    if sys.platform == 'win32':
        try:  # own taskbar group and icon instead of python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('SKStylez.KOCTool.3')
        except Exception:
            pass
    from PyQt6.QtCore import QCoreApplication, Qt
    from PyQt6.QtGui import QGuiApplication
    from PyQt6.QtWidgets import QApplication
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    # One GL context group for every 3D view, so opening a page with a viewer never re-creates the window.
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    from koctool.qt.modelview import configure_default_format
    configure_default_format()
    app = QApplication(argv)
    app.setApplicationName('King of Colosseum Tool')
    app.setOrganizationName('S.K. Stylez')
    from koctool.projects import app_settings
    from koctool.qt import theme
    theme.apply_theme(app_settings.preference('theme', 'dark'))
    from koctool.qt.widgets import install_combo_behaviour, install_dialog_polish
    install_dialog_polish()
    install_combo_behaviour(app)
    _preload_shared_modules()
    from koctool.qt.main_window import MainWindow
    window = MainWindow()
    _install_exception_hook(window)
    window.showMaximized()
    project = next((arg for arg in argv[1:] if arg.lower().endswith('.kocproj')), None)
    if project:
        window.open_project(project)
    code = app.exec()
    # Stop background work, then destroy the window (and its OpenGL views) while the application still
    # exists: left to Python's teardown, a GL view destroyed after the QApplication can crash on exit.
    from PyQt6 import sip
    from koctool.qt import tasks
    tasks.shutdown()
    sip.delete(window)
    return code


def _record_crashes():
    """A hard crash (an access violation: no Python exception, so errors.log never hears of it) writes every thread's
    Python stack to crash.log beside KOCTool.ini, a header line per run saying when it started (the user, 2026-10-23:
    "The app crashes with the KOC Porter", with nothing logged)."""
    import faulthandler
    from datetime import datetime
    from koctool.paths import APP_DIR
    try:
        log = (APP_DIR / 'crash.log').open('a', encoding='utf-8')
        if log.tell() > 2_000_000:              # (kept small: a fresh file once it grows past 2 MB)
            log.close()
            log = (APP_DIR / 'crash.log').open('w', encoding='utf-8')
        log.write(f'--- run started {datetime.now():%Y-%m-%d %H:%M:%S}\n')
        log.flush()
        faulthandler.enable(file=log, all_threads=True)
        _record_crashes.log = log               # (open for the whole run: faulthandler writes to it as it dies)
    except OSError:
        pass


def _preload_shared_modules():
    """Import numpy-based layers on the UI thread first.

    Worker threads that import them concurrently for the first time can hit
    "partially initialized module" errors (seen with numpy._typing).
    """
    import importlib
    for name in ('numpy', 'PIL.Image', 'koctool.codecs.tm2', 'koctool.codecs.motion', 'koctool.model.model_render',
                 'koctool.model.materials', 'koctool.model.move_pose', 'koctool.archive.catalog',
                 'koctool.model.edit_mode_assets', 'koctool.viewers.ArchivePreview'):
        try:
            importlib.import_module(name)
        except Exception:
            pass


def _install_exception_hook(window):
    """PyQt6 aborts the process on an exception escaping a slot; log it and keep running."""
    import traceback
    from datetime import datetime
    from pathlib import Path

    def hook(kind, value, tb):
        text = ''.join(traceback.format_exception(kind, value, tb))
        sys.stderr.write(text)
        try:
            import os
            import tempfile
            log = Path(os.environ.get('LOCALAPPDATA') or tempfile.gettempdir()) / 'KOCTool' / 'errors.log'
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open('a', encoding='utf-8') as handle:
                handle.write(f'--- {datetime.now():%Y-%m-%d %H:%M:%S}\n{text}\n')
            window.toast(f'Unexpected error: {value}\n(details in {log})', 'error', 9000)
        except Exception:
            pass
    sys.excepthook = hook


if __name__ == '__main__':
    sys.exit(main())
