"""The single application window: sidebar navigation, page stack, project commands."""
from concurrent.futures import CancelledError
import os
from pathlib import Path
import traceback

from PyQt6.QtCore import QEasingCurve, QEvent, QObject, QSize, Qt, QTimer, QUrl, QVariantAnimation
from PyQt6.QtGui import QDesktopServices, QIcon, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar, QScrollArea, QSizePolicy, QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from koctool.paths import APP_DIR
from koctool.projects import app_settings
from koctool.qt import icons, theme
from koctool.qt.pages import BY_ID, SPECS
from koctool.qt.session import GAME_TITLES, ProjectSession
from koctool.qt.tasks import collect_on_ui_thread, run_task
from koctool.qt.widgets import BusyOverlay, ToastHost, apply_intent, button, polish_views, retint, tool_button

APP_NAME = 'King of Colosseum Tool'


class NavButton(QToolButton):
    def __init__(self, spec, parent=None):
        super().__init__(parent)
        self.spec = spec
        self.setObjectName('NavButton')
        self.setText('  ' + spec.title.replace('&', '&&'))
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        # Ignored: the button always takes the sidebar's width (never wider in the rail), so the highlight
        # keeps the same 8px margin on both sides, and the 18px icon sits exactly centred in the rail.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setIconSize(QSize(18, 18))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pending = False
        self.retint()

    def retint(self):
        t = theme.tokens()
        self.setIcon(icons.icon(self.spec.icon, t.text_muted, active=t.text))

    def set_pending(self, pending):
        if pending != self.pending:
            self.pending = pending
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.pending:
            from PyQt6.QtGui import QPainter, QColor
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            # The edited yellow (the colour edited rows and fields are highlighted in).
            painter.setBrush(QColor(theme.tokens().changed_mark))
            if self.property('rail'):   # rail: right of the centred icon, with a little room
                painter.drawEllipse(self.width() // 2 + self.iconSize().width() // 2 + 4, self.height() // 2 - 3, 7, 7)
            else:
                painter.drawEllipse(self.width() - 18, self.height() // 2 - 3, 7, 7)
            painter.end()


SIDEBAR_WIDTH, RAIL_WIDTH = 232, 68
LOGO_SIZE = 30


class SidebarController(QObject):
    """Rail that expands over the page while hovered (or stays expanded when pinned in Settings)."""

    def __init__(self, window, root):
        super().__init__(window)
        self.window, self.root, self.bar, self.slot = window, root, window.sidebar, window.sidebar_slot
        self.pinned = app_settings.preference('sidebar_pinned', '0') == '1'
        self.expanded = self.target = self.pinned
        self.width = SIDEBAR_WIDTH if self.pinned else RAIL_WIDTH
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(140)
        self.animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.animation.valueChanged.connect(lambda value: self._apply(int(value)))
        self.animation.finished.connect(self._finished)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self.set_expanded(self.target))
        root.installEventFilter(self)
        self.bar.installEventFilter(self)
        self.slot.setFixedWidth(self.width)
        window._sidebar_mode(self.expanded)
        window.theme_box.setVisible(self.expanded)
        self._apply(self.width)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj is self.root and kind == QEvent.Type.Resize:
            self._place()
        elif obj is self.bar and not self.pinned and kind in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.target = kind == QEvent.Type.Enter
            self.timer.start(110 if self.target else 260)
        return False

    def set_expanded(self, expanded, animate=True):
        if expanded == self.expanded and not self.animation.state() == QVariantAnimation.State.Running:
            return
        self.expanded = expanded
        self.window.theme_box.hide()             # shown again once fully open
        if expanded:
            self.window._sidebar_mode(True)      # labels appear as the sidebar opens
        end = SIDEBAR_WIDTH if expanded else RAIL_WIDTH
        self.animation.stop()
        if animate:
            self.animation.setStartValue(self.width)
            self.animation.setEndValue(end)
            self.animation.start()
        else:
            self._apply(end)
            self._finished()

    def _finished(self):
        if self.expanded:
            self.window.theme_box.show()
        else:
            self.window._sidebar_mode(False)

    def set_pinned(self, pinned):
        self.pinned = pinned
        self.slot.setFixedWidth(SIDEBAR_WIDTH if pinned else RAIL_WIDTH)
        self.set_expanded(pinned, animate=False)

    def _apply(self, width):
        self.width = width
        self.bar.setFixedWidth(width)
        self._place()

    def _place(self):
        self.bar.setGeometry(0, 0, self.width, self.root.height())


class MainWindow(ToastHost, QMainWindow):
    def __init__(self):
        super().__init__()
        collect_on_ui_thread()          # (never on a pool thread: Qt objects freed there crashed the app)
        from PyQt6.QtWidgets import QApplication
        from koctool.qt.widgets import install_copy_menus
        install_copy_menus(QApplication.instance())     # (Copy on every list's, table's and drop-down's right-click)
        self.session = ProjectSession(self)
        self.session.flush_callback = self.flush_pages
        self.pages = {}
        self.page_views = {}
        self.nav = {}
        self.current = None
        self._page_status = {}          # page -> its own status line (set_status)
        self._busy = None
        self.setWindowTitle(APP_NAME)
        icon_path = APP_DIR / 'favicon.png'
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.setMinimumSize(980, 560)
        self._build()
        self._prime_gl()
        self._shortcuts()
        self.session.opened.connect(self._project_opened)
        self.session.closed.connect(self._project_closed)
        self.session.dirty_changed.connect(lambda *_: self._refresh_chrome())
        self.session.details_changed.connect(self._refresh_chrome)
        self.session.assets_changed.connect(self._assets_changed)
        theme.signals.changed.connect(self._theme_changed)
        self._pending_timer = QTimer(self)
        self._pending_timer.timeout.connect(self._refresh_pending_marks)
        self._pending_timer.start(700)
        self._refresh_chrome()
        self.show_page('home')

    # ------------------------------------------------------------------ layout
    def _build(self):
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        # The sidebar floats over the page: the layout only reserves the rail (or the full width when pinned).
        self.sidebar_slot = QWidget()
        outer.addWidget(self.sidebar_slot)
        main = QWidget()
        column = QVBoxLayout(main)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_topbar())
        self.stack = QStackedWidget()
        column.addWidget(self.stack, 1)
        outer.addWidget(main, 1)
        self.setCentralWidget(root)
        self.sidebar = self._build_sidebar()
        self.sidebar.setParent(root)          # above the page, below the busy overlay
        self.sidebar_control = SidebarController(self, root)
        self.overlay = BusyOverlay(root)
        self.overlay.cancel_requested.connect(self._cancel_busy)
        status = self.statusBar()
        status.setSizeGripEnabled(False)
        self.status_message = QLabel('Ready')
        self.task_label = QLabel('')
        self.task_bar = QProgressBar()
        self.task_bar.setFixedWidth(140)
        self.task_bar.setFixedHeight(6)
        self.task_bar.hide()
        self.game_label = QLabel('')
        status.addWidget(self.status_message, 1)
        status.addPermanentWidget(self.task_label)
        status.addPermanentWidget(self.task_bar)
        status.addPermanentWidget(self.game_label)

    def _prime_gl(self):
        """Create the native window GL-composited from the start.

        Qt re-creates a shown top-level window (it vanishes and reappears) when the first OpenGL view is
        added to it, which happened on the first visit to any page with a 3D viewer. A hidden GL child that
        exists before the window is shown avoids that.
        """
        try:
            from PyQt6.QtGui import QOpenGLContext
            from PyQt6.QtOpenGLWidgets import QOpenGLWidget
            if not QOpenGLContext().create():
                return
        except Exception:
            return
        self._gl_primer = QOpenGLWidget(self.centralWidget())
        self._gl_primer.setFixedSize(1, 1)
        self._gl_primer.hide()

    def _build_sidebar(self):
        bar = QFrame()
        bar.setObjectName('Sidebar')
        bar.setFixedWidth(SIDEBAR_WIDTH)
        layout = QVBoxLayout(bar)
        layout.setContentsMargins(0, 14, 0, 10)
        layout.setSpacing(0)
        # The logo sits centred in the rail and is never squeezed; the name beside it only shows when open.
        brand_box = QWidget()
        brand = QHBoxLayout(brand_box)
        brand.setContentsMargins((RAIL_WIDTH - LOGO_SIZE) // 2, 0, 12, 10)
        brand.setSpacing(10)
        logo = QLabel()
        logo.setFixedSize(LOGO_SIZE, LOGO_SIZE)
        icon_path = APP_DIR / 'favicon.png'
        if icon_path.exists():
            logo.setPixmap(QPixmap(str(icon_path)).scaled(LOGO_SIZE, LOGO_SIZE, Qt.AspectRatioMode.KeepAspectRatio,
                                                         Qt.TransformationMode.SmoothTransformation))
        brand.addWidget(logo)
        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel(APP_NAME)
        name.setObjectName('SidebarBrand')
        sub = QLabel('PS2 MODDING TOOL')
        sub.setObjectName('SidebarBrandSub')
        text.addWidget(name)
        text.addWidget(sub)
        brand.addLayout(text)
        brand.addStretch(1)
        layout.addWidget(brand_box)
        brand_box.ensurePolished()
        brand_box.setFixedHeight(brand_box.sizeHint().height())   # same height with or without the name
        self._brand_labels = (name, sub)
        self._nav_headings = []

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        nav = QVBoxLayout(holder)
        nav.setContentsMargins(0, 0, 0, 0)
        nav.setSpacing(0)
        group = None
        for spec in SPECS:
            if spec.page_id == 'settings':
                continue
            if spec.group != group:
                group = spec.group
                if group:
                    heading = QLabel(group.upper())
                    heading.setObjectName('NavGroup')
                    heading.ensurePolished()
                    heading.setFixedHeight(heading.sizeHint().height())   # same height with or without text
                    heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                    nav.addWidget(heading)
                    self._nav_headings.append((heading, group.upper()))
            nav.addWidget(self._nav_button(spec))
        nav.addStretch(1)
        scroll.setWidget(holder)
        layout.addWidget(scroll, 1)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 6, 0, 0)
        footer.setSpacing(0)
        footer.addWidget(self._nav_button(BY_ID['settings']), 1)
        # The theme toggle only appears once the sidebar is fully open, so Settings keeps its place and size
        # (exactly like the other items) while the sidebar opens and closes.
        self.theme_box = QWidget()
        theme_layout = QHBoxLayout(self.theme_box)
        theme_layout.setContentsMargins(0, 0, 8, 0)
        self.theme_button = tool_button('sun', 'Switch light/dark theme', self.toggle_theme)
        theme_layout.addWidget(self.theme_button)
        footer.addWidget(self.theme_box)
        layout.addLayout(footer)
        return bar

    def _sidebar_mode(self, expanded):
        """Rail (icons only) or full sidebar contents; positions never change between the two."""
        for widget in self._brand_labels:
            widget.setVisible(expanded)
        for heading, text in self._nav_headings:
            heading.setText(text if expanded else '')
        for nav_button in self.nav.values():
            # Same layout in both states (icons never move); in the rail the label is just not drawn.
            nav_button.setProperty('rail', not expanded)
            theme.repolish(nav_button)

    def set_sidebar_pinned(self, pinned):
        self.sidebar_control.set_pinned(pinned)

    def _nav_button(self, spec):
        widget = NavButton(spec)
        widget.clicked.connect(lambda _=False, page=spec.page_id: self.show_page(page))
        self.nav[spec.page_id] = widget
        return widget

    def _build_topbar(self):
        bar = QFrame()
        bar.setObjectName('TopBar')
        bar.setFixedHeight(60)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(22, 8, 16, 8)
        layout.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.page_title = QLabel('')
        self.page_title.setObjectName('PageTitle')
        self.page_subtitle = QLabel('')
        self.page_subtitle.setObjectName('PageSubtitle')
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_subtitle)
        layout.addLayout(titles)
        layout.addStretch(1)
        self.project_chip = QLabel('')
        self.project_chip.setObjectName('ProjectChip')
        layout.addWidget(self.project_chip)
        self.close_button = button('Close Project', 'x', clicked=lambda: self.close_project(),
                                   tooltip='Close the project and return to Home (Ctrl+W)')
        self.save_button = button('Save', 'save', clicked=lambda: self.save_project(), tooltip='Save project (Ctrl+S)')
        self.build_button = button('Build ISO', 'hammer', variant='primary', clicked=self.build_iso,
                                   tooltip='Write every change into the output ISO (Ctrl+B)')
        layout.addWidget(self.close_button)
        layout.addWidget(self.save_button)
        layout.addWidget(self.build_button)
        # (the project's chip as tall as the buttons beside it — the user, 2026-10-25: "Make this the same height of
        # the buttons that are to the right of it")
        self.save_button.ensurePolished()
        self.project_chip.setFixedHeight(self.save_button.sizeHint().height())
        return bar

    def _shortcuts(self):
        for keys, action in (('Ctrl+N', lambda: self.new_project()), ('Ctrl+O', lambda: self.open_project()),
                             ('Ctrl+S', lambda: self.save_project()), ('Ctrl+Shift+S', lambda: self.save_project(True)),
                             ('Ctrl+B', self.build_iso), ('Ctrl+K', self.command_palette),
                             ('Ctrl+W', self.close_project), ('F1', self.show_shortcuts)):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(action)

    # -------------------------------------------------------------- navigation
    def page(self, page_id, create=True):
        page = self.pages.get(page_id)
        if page is None and create:
            spec = BY_ID[page_id]
            try:
                page = spec.load()(self)
            except Exception as exc:
                traceback.print_exc()
                self.error('Page Unavailable', f'{spec.title} could not be opened:\n{exc}')
                return None
            page.page_id = page_id
            page.title = page.title or spec.title
            polish_views(page)    # whole-row hover, no sideways scrolling
            self.pages[page_id] = page
            # Each page owns its minimum independently. On a scaled/short
            # display, scroll to controls instead of drawing them off-screen.
            from PyQt6.QtWidgets import QLayout
            if page.layout() is not None:
                page.layout().setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
            view = QScrollArea()
            view.setFrameShape(QFrame.Shape.NoFrame)
            view.setWidgetResizable(True)
            view.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            view.setWidget(page)
            self.page_views[page_id] = view
            self.stack.addWidget(view)
        return page

    def available(self, spec):
        if spec.requires_project and not self.session.is_open:
            return False
        return not self.session.is_open or spec.supports(self.session.serial) or not spec.requires_project

    def show_page(self, page_id, **kwargs):
        spec = BY_ID.get(page_id)
        if spec is None or not self.available(spec):
            return None
        page = self.page(page_id)
        if page is None:
            return None
        if self.current is not None and self.current is not page:
            self.current.on_hide()
        self.current = page
        self.stack.setCurrentWidget(self.page_views[page_id])
        self.status_message.setText(self._page_status.get(page) or 'Ready')     # (this page's own line, or none)
        for key, widget in self.nav.items():
            widget.setChecked(key == page_id)
        self.page_title.setText(spec.title)
        self.page_subtitle.setText(page.header_subtitle() or spec.subtitle)
        try:
            page.on_show(**kwargs)
        except Exception as exc:
            traceback.print_exc()
            self.error(spec.title, str(exc))
        return page

    def refresh_header(self):
        if self.current is not None:
            spec = BY_ID[self.current.page_id]
            self.page_subtitle.setText(self.current.header_subtitle() or spec.subtitle)

    def command_palette(self):
        from koctool.qt.palette import CommandPalette
        CommandPalette(self).open()

    SHORTCUTS = (
        ('Project', (('Ctrl+N', 'New project'), ('Ctrl+O', 'Open project'), ('Ctrl+S', 'Save project'),
                     ('Ctrl+Shift+S', 'Save project as'), ('Ctrl+B', 'Build ISO'), ('Ctrl+W', 'Close project'),
                     ('Ctrl+K', 'Command palette — jump to any page or command'))),
        ('Hex editor', (('Ctrl+F / F3', 'Find / find next'), ('Ctrl+G', 'Go to offset (hex, #decimal, ±relative)'),
                        ('Insert', 'Toggle insert / overwrite'), ('Tab', 'Switch hex / text column'),
                        ('Ctrl+D', 'Toggle bookmark'), ('Ctrl+Z / Ctrl+Y', 'Undo / redo'))),
        ('3D viewport', (('Drag', 'Orbit'), ('Right-drag', 'Pan'), ('Wheel', 'Zoom'),
                         ('Double-click / R', 'Reset camera'), ('W / T / G', 'Wireframe / textures / floor'))),
        ('Media', (('Space', 'Play / pause'),)),
    )

    def show_shortcuts(self):
        from PyQt6.QtWidgets import QDialog, QGridLayout
        dialog = QDialog(self)
        dialog.setWindowTitle('Keyboard Shortcuts')
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(24, 20, 24, 20)
        from koctool.qt.widgets import label as make_label
        layout.addWidget(make_label('Keyboard Shortcuts', 'title'))
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(5)
        row = 0
        for section, items in self.SHORTCUTS:
            grid.addWidget(make_label(section.upper(), 'section'), row, 0, 1, 2)
            row += 1
            for keys, text in items:
                grid.addWidget(make_label(keys, 'badge'), row, 0, Qt.AlignmentFlag.AlignLeft)
                grid.addWidget(make_label(text), row, 1)
                row += 1
        layout.addLayout(grid)
        close = button('Close', clicked=dialog.accept)
        layout.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        dialog.exec()

    # ---------------------------------------------------------- chrome updates
    def _refresh_chrome(self):
        s = self.session
        title = APP_NAME
        if s.is_open:
            title = f'{s.display_name}{" •" if s.has_unsaved_changes else ""} — {s.game_title} — {APP_NAME}'
            self.project_chip.setText(f'{s.display_name}  ·  {s.serial}')
            self.project_chip.show()
            self.game_label.setText(f'{s.game_title}  ({s.serial})')
        else:
            self.project_chip.hide()
            self.game_label.setText('No project')
        self.setWindowTitle(title)
        self.close_button.setEnabled(s.is_open)
        self.save_button.setEnabled(s.is_open)
        self.save_button.setText('Save •' if s.is_open and s.has_unsaved_changes else 'Save')
        self.build_button.setEnabled(s.is_open)
        for key, widget in self.nav.items():
            spec = BY_ID[key]
            enabled = self.available(spec)
            widget.setEnabled(enabled)
            if s.is_open and not spec.supports(s.serial):
                widget.setToolTip(f'{spec.title} is available for King of Colosseum II projects.')
            elif spec.requires_project and not s.is_open:
                widget.setToolTip('Open or create a project first.')
            else:
                widget.setToolTip(spec.subtitle)
        changes = self.nav.get('changes')
        if changes is not None:
            count = len(s.pending_changes()) if s.is_open else 0
            changes.setText('  Changes && Build' + (f'   ·  {count}' if count else ''))
        self.theme_button.setProperty('koc_icon', 'sun' if theme.tokens().name == 'dark' else 'moon')
        retint(self.theme_button.parentWidget())

    def _refresh_pending_marks(self):
        for key, widget in self.nav.items():
            page = self.pages.get(key)
            try:
                widget.set_pending(bool(page and page.has_pending()))
            except Exception:
                widget.set_pending(False)

    def set_status(self, message, page=None):
        """The status bar's line. A page's own (``page``): kept for that page and shown only while it is the page
        shown — its own line again when it is shown again, never another page's (the user, 2026-10-25: Promotions'
        "Choose a promotion…" on Game Text, "Why is this carrying over to a different page?"). Without ``page``: the
        window's own (applying, Ready), shown now."""
        if page is not None:
            self._page_status[page] = message or ''
            if page is not self.current:
                return
        self.status_message.setText(message or '')

    def show_task(self, message, percent=None):
        """Non-blocking background work indicator in the status bar."""
        if message is None:
            self.task_label.setText('')
            self.task_bar.hide()
            return
        self.task_label.setText(message)
        self.task_bar.show()
        if percent is None or percent < 0:
            self.task_bar.setRange(0, 0)
        else:
            self.task_bar.setRange(0, 100)
            self.task_bar.setValue(int(percent))

    def _theme_changed(self, _tokens):
        retint(self)
        for widget in self.nav.values():
            widget.retint()
        self.project_chip.setFixedHeight(self.save_button.sizeHint().height())     # (as tall as the buttons still)
        self._refresh_chrome()

    def toggle_theme(self):
        name = 'light' if theme.tokens().name == 'dark' else 'dark'
        theme.apply_theme(name)
        app_settings.set_preference('theme', name)

    # --------------------------------------------------------- session events
    def _project_opened(self):
        for page in self.pages.values():
            page.on_project_opened()
        self._refresh_chrome()
        if self.current is not None:
            self.show_page(self.current.page_id if self.available(BY_ID[self.current.page_id]) else 'home')

    def _project_closed(self):
        self._page_status.clear()                   # (the pages' lines were of that project)
        for page in self.pages.values():
            page.on_project_closed()
        self._refresh_chrome()
        if self.current is None or not self.available(BY_ID[self.current.page_id]):
            self.show_page('home')
        else:
            self.show_page(self.current.page_id)

    def _assets_changed(self, source):
        for page in self.pages.values():
            page.on_assets_changed(source)
        self._refresh_chrome()

    def flush_pages(self):
        """Stage every page's drafts into the session. False stops the caller."""
        pending = [(page_id, page) for page_id, page in self.pages.items() if page.has_pending()]
        if not pending:
            return True
        from PyQt6.QtWidgets import QApplication
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for page_id, page in pending:
                self.set_status(f'Applying {BY_ID[page_id].title} edits…')
                if not page.apply_pending():
                    QApplication.restoreOverrideCursor()
                    self.show_page(page_id)
                    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
                    return False
        finally:
            QApplication.restoreOverrideCursor()
            self.set_status('Ready')
        return True

    # ------------------------------------------------------------- dialogs
    def error(self, title, message):
        box = QMessageBox(QMessageBox.Icon.Warning, title, str(message), QMessageBox.StandardButton.Ok, self)
        box.exec()

    def ask(self, title, message, buttons=('Yes', 'No'), default=0, icon=QMessageBox.Icon.Question, *, parent=None):
        """``parent``: the window it shows over (a dialog's own question), else this one."""
        box = QMessageBox(icon, title, message, QMessageBox.StandardButton.NoButton, parent or self)
        created = []
        for index, text in enumerate(buttons):
            role = (QMessageBox.ButtonRole.RejectRole if text in ('Cancel', 'No') and index == len(buttons) - 1
                    else QMessageBox.ButtonRole.AcceptRole if index == 0 else QMessageBox.ButtonRole.ActionRole)
            from koctool.qt.widgets import title_case
            created.append(box.addButton(title_case(text), role))      # (every button's words capitalised)
            apply_intent(created[-1])
        box.setDefaultButton(created[default])
        if 'Cancel' in buttons:
            box.setEscapeButton(created[buttons.index('Cancel')])
        box.exec()
        clicked = box.clickedButton()
        return created.index(clicked) if clicked in created else len(buttons) - 1

    def run_busy(self, title, work, done, *, message='', cancellable=False, failed=None):
        """Run ``work`` while the window is dimmed; only one blocking task at a time."""
        if self._busy is not None:
            self.toast('Another operation is still running.', 'warning')
            return None
        self.overlay.start(title, message, cancellable)

        def finished():
            self._busy = None
            self.overlay.stop()

        def on_failed(error):
            if isinstance(error, CancelledError):
                self.toast(f'{title} cancelled.', 'info')
            elif failed:
                failed(error)
            else:
                self.error(title, str(error))
        self._busy = run_task(work, done=done, failed=on_failed, finished=finished,
                              progress=self.overlay.update_progress)
        return self._busy

    def flush_async(self, proceed):
        """Apply every page's drafts off the UI thread (one page at a time), then ``proceed``."""
        if getattr(self, '_flushing', False):
            return
        pending = [(page_id, page) for page_id, page in self.pages.items() if page.has_pending()]
        if not pending:
            proceed()
            return
        self._flushing = True
        self.overlay.start('Applying Edits', '', cancellable=False)

        def step(index):
            if index == len(pending):
                self._flushing = False
                self.overlay.stop()
                proceed()
                return
            page_id, page = pending[index]
            self.overlay.update_progress(f'{BY_ID[page_id].title}…', index * 100 / len(pending))

            def finished(ok):
                if ok:
                    step(index + 1)
                else:
                    self._flushing = False
                    self.overlay.stop()
                    self.show_page(page_id)
            if hasattr(page, 'apply_async'):
                page.apply_async(finished)
            else:
                finished(page.apply_pending())
        step(0)

    def _cancel_busy(self):
        if self._busy is not None:
            self._busy.cancel()
            self.overlay.cancel.setEnabled(False)
            self.overlay.update_progress('Cancelling…', None)

    def guard_unsaved(self, action, proceed):
        """Offer Save / Don't Save / Cancel before anything is applied (the user, 2026-10-18: "do not apply
        changes before asking if the project wants to be saved"; the pages' drafts used to be applied first),
        then run ``proceed``: Save applies every page's drafts and saves the project first; Don't Save drops the
        drafts unapplied; Cancel does nothing."""
        if self._busy is not None or getattr(self, '_flushing', False):
            self.toast('Wait for the current operation to finish.', 'warning')
            return
        if not self.session.is_open:
            proceed()
            return
        drafts = any(page.has_pending() for page in self.pages.values())
        if not drafts and not self.session.has_unsaved_changes:
            proceed()
            return
        choice = self.ask('Unsaved Changes', f'Save changes to “{self.session.display_name}” before {action}?',
                          ('Save', "Don't Save", 'Cancel'))
        if choice == 0:
            self.save_project(then=proceed)
        elif choice == 1:
            for page in self.pages.values():
                page.discard_pending()
            proceed()

    # --------------------------------------------------------- project commands
    def new_project(self, serial=None):
        self.guard_unsaved('creating a new project', lambda: self._new_project(serial))

    def _new_project(self, serial):
        from koctool.qt.dialogs import NewProjectDialog
        dialog = NewProjectDialog(self, serial)
        if dialog.exec() and dialog.result_values:
            values = dialog.result_values
            try:
                self.session.new_project(values['name'], values['iso'], values['output'])
            except Exception as exc:
                self.error('New Project', str(exc))
                return
            self.toast(f'Project “{values["name"]}” created for {GAME_TITLES[self.session.serial]}.', 'success')
            self.show_page('home')

    def open_project(self, path=None):
        self.guard_unsaved('opening another project', lambda: self._open_project(path))

    def _open_project(self, path):
        if not path:
            path, _ = QFileDialog.getOpenFileName(self, 'Open Project', self._project_folder(),
                                                  'KOC projects (*.kocproj)')
            if not path:
                return
        try:
            data, source = ProjectSession.read_manifest(path)
        except Exception as exc:
            self.error('Open Project', f'Failed to open project:\n{exc}')
            if not Path(path).exists():
                app_settings.forget_project(path)
                self._refresh_home()
            return
        if not os.path.exists(source):
            self.error('Source ISO Not Found', f'The project’s source ISO was not found:\n{source}\n\nPlease locate it.')
            source, _ = QFileDialog.getOpenFileName(self, 'Locate Source ISO', '', 'ISO images (*.iso);;All files (*.*)')
            if not source:
                return
        self.run_busy('Opening Project', lambda ctx: ProjectSession.load_assets(path, data, source, ctx),
                      lambda assets: self._adopt(path, data, source, assets),
                      message=Path(path).name, cancellable=True,
                      failed=lambda exc: self.error('Open Project', f'Failed to open project:\n{exc}'))

    def _adopt(self, path, data, source, assets):
        try:
            self.session.adopt_project(path, data, source, assets)
        except Exception as exc:
            self.error('Open Project', f'Failed to open project:\n{exc}')
            return
        self.toast(f'Opened {self.session.display_name}.', 'success')
        self._refresh_home()

    def _project_folder(self):
        if self.session.current_project_path:
            return str(Path(self.session.current_project_path).parent)
        recent = app_settings.recent_projects()
        return str(Path(recent[0]).parent) if recent else str(APP_DIR.parent)

    def save_project(self, save_as=False, then=None):
        s = self.session
        if not s.is_open or self._busy is not None:
            return
        self.flush_async(lambda: self._save_after_flush(save_as, then))

    def _save_after_flush(self, save_as, then):
        s = self.session
        path = s.current_project_path
        if save_as or not path:
            suggested = str(Path(self._project_folder()) / f'{s.display_name}.kocproj')
            path, _ = QFileDialog.getSaveFileName(self, 'Save Project As', suggested, 'KOC projects (*.kocproj)')
            if not path:
                return
        def done(result):
            s.finish_save(path, result)
            self.toast(f'Project saved to {path}', 'success')
            self._refresh_home()
            if then:
                then()
        self.run_busy('Saving Project', s.save_job(path), done, message=Path(path).name,
                      failed=lambda exc: self.error('Save Project', f'Failed to save project:\n{exc}'))

    def close_project(self):
        if self.session.is_open:
            self.guard_unsaved('closing the project', self._close_project)

    def _close_project(self):
        for page in self.pages.values():
            page.discard_pending()
        self.session.close_project()
        self.toast('Project closed.')

    def build_iso(self):
        s = self.session
        if not s.is_open or self._busy is not None:
            return
        self.flush_async(self._build_after_flush)

    def _build_after_flush(self):
        from koctool.qt.project_health import check_project
        check_project(self, building=True)

    def check_project_health(self):
        if not self.session.is_open or self._busy is not None:
            return
        from koctool.qt.project_health import check_project
        self.flush_async(lambda: check_project(self))

    def _build_checked(self):
        s = self.session
        try:
            rows = s.build_rows()
            output = s.output_path()
            estimate, free = s.build_estimate(rows)
        except (OSError, ValueError) as exc:
            self.error('Build ISO', str(exc))
            return
        if free < estimate + 64 * 1024 * 1024:
            self.error('Not Enough Disk Space', f'Building needs about {estimate / 2**30:.2f} GB on the output drive, '
                       f'but only {free / 2**30:.2f} GB is free.')
            return
        if estimate > s.DVD5 and self.ask(
                'Larger Than a Single-Layer DVD', f'The output will be about {estimate / 1e9:.2f} GB, more than a '
                'single-layer DVD (4.70 GB) holds. Emulators are unaffected, but it cannot be burned to a DVD-5. '
                'Build anyway?', ('Build', 'Cancel'), 1, QMessageBox.Icon.Warning) != 0:
            return
        work, overwrite = s.build_job(rows, output)

        def done(path):
            s.finish_build(path, overwrite)
            self.toast(f'ISO built and verified:\n{path}', 'success', 8000)
            self._refresh_home()

        def failed(exc):
            s.reopen_reader()
            self.error('ISO Build Failed', f'{exc}\n\nPending replacements have been kept.')
        self.run_busy('Building ISO', work, done, message=f'{len(rows)} changed file(s) → {Path(output).name}',
                      failed=failed)

    def reveal(self, path):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent if Path(path).is_file() else path)))

    def _refresh_home(self):
        home = self.pages.get('home')
        if home is not None:
            home.stale = True
            if self.current is home:
                home.on_show()

    # ------------------------------------------------------------------ close
    def closeEvent(self, event):
        if not getattr(self, '_exit_confirmed', False):
            event.ignore()
            def confirmed():
                self._exit_confirmed = True
                # Qt ignores close() requested while this close event is still being handled.
                QTimer.singleShot(0, self.close)
            self.guard_unsaved('exiting', confirmed)
            return
        for page in self.pages.values():
            try:
                page.shutdown()
            except Exception:
                traceback.print_exc()
        self.session.close_project()
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_toasts()
