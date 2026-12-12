"""Ctrl+K quick navigation across pages and project commands."""
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QVBoxLayout

from koctool.qt import icons
from koctool.qt.pages import SPECS
from koctool.qt.widgets import SearchField


class CommandPalette(QDialog):
    def __init__(self, window):
        super().__init__(window, Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
        self.window = window
        self.setObjectName('OverlayCard')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        self.search = SearchField('Go to page or run a command…')
        self.search.textChanged.connect(self.filter)
        self.search.installEventFilter(self)
        self.list = QListWidget()
        self.list.itemActivated.connect(self.run)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        self.commands = []
        for spec in SPECS:
            if window.available(spec):
                self.commands.append((spec.title, spec.subtitle, spec.icon,
                                      lambda p=spec.page_id: window.show_page(p)))
        project = window.session.is_open
        for title, icon, action, enabled in (
                ('New project…', 'plus', window.new_project, True),
                ('Open project…', 'folder-open', window.open_project, True),
                ('Save project', 'save', window.save_project, project),
                ('Save project as…', 'save', lambda: window.save_project(True), project),
                ('Build ISO', 'hammer', window.build_iso, project),
                ('Project health check', 'check', window.check_project_health, project),
                ('Close project', 'x', window.close_project, project),
                ('Toggle light/dark theme', 'sun', window.toggle_theme, True),
                ('Keyboard shortcuts', 'command', window.show_shortcuts, True)):
            if enabled:
                self.commands.append((title, 'Command', icon, action))
        self.filter('')
        width = min(620, window.width() - 80)
        self.resize(width, 420)
        self.move(window.mapToGlobal(window.rect().center()).x() - width // 2, window.mapToGlobal(window.rect().topLeft()).y() + 90)

    def open(self):
        self.show()
        self.search.setFocus()

    def filter(self, text):
        words = text.lower().split()
        self.list.clear()
        for title, detail, icon, action in self.commands:
            haystack = f'{title} {detail}'.lower()
            if all(word in haystack for word in words):
                item = QListWidgetItem(icons.icon(icon), f'{title}    —    {detail}' if detail else title)
                item.setData(Qt.ItemDataRole.UserRole, action)
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                row = self.list.currentRow() + (1 if key == Qt.Key.Key_Down else -1)
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if self.list.currentItem():
                    self.run(self.list.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    def run(self, item):
        action = item.data(Qt.ItemDataRole.UserRole)
        self.close()
        action()
