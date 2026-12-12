"""Parts overlay for the 3D viewport: model layers grouped like the classic viewer, with show/hide checks."""
from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QHeaderView, QListWidget, QToolButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout)

from koctool.qt import icons
from koctool.qt.widgets import label, tool_button

BLOCK_ROLE = Qt.ItemDataRole.UserRole
SHOW = 1   # check column

# The 3D view is dark in both themes, so the overlay uses fixed dark colours.
STYLE = """
QFrame#PartsOverlay { background: rgba(14, 16, 20, 0.86); border: 1px solid rgba(255, 255, 255, 0.10);
                      border-radius: 8px; }
QFrame#PartsOverlay QLabel { color: #c9ced8; font-size: 8pt; font-weight: 700; letter-spacing: 1px;
                             background: transparent; }
QFrame#PartsOverlay QTreeWidget { background: transparent; border: none; color: #e6e9ef; }
QFrame#PartsOverlay QTreeWidget::item { padding: 1px 2px; }
QFrame#PartsOverlay QTreeWidget::item:hover { background: rgba(255, 255, 255, 0.07); }
QFrame#PartsOverlay QTreeWidget::item:selected { background: rgba(59, 130, 246, 0.30); color: #ffffff; }
QFrame#PartsOverlay QHeaderView::section { background: transparent; color: #8d95a3; border: none;
                                           border-bottom: 1px solid rgba(255, 255, 255, 0.10); padding: 2px 4px;
                                           font-weight: 600; }
QFrame#PartsOverlay QToolButton { background: transparent; border: none; border-radius: 4px; padding: 2px; }
QFrame#PartsOverlay QToolButton:hover { background: rgba(255, 255, 255, 0.10); }
QFrame#PartsOverlay QListWidget { background: transparent; border: none; color: #e6e9ef; }
QFrame#PartsOverlay QListWidget::item { padding: 1px 2px; }
QFrame#PartsOverlay QListWidget::item:hover { background: rgba(255, 255, 255, 0.07); }
QFrame#PartsOverlay QListWidget::item:selected { background: rgba(59, 130, 246, 0.30); color: #ffffff; }
"""


def part_groups(scene, entry=None):
    """[(label, role, [(section or None, [block index…])…])] in the classic viewer's order."""
    from koctool.model.body_textures import BODY_COMPONENTS
    from koctool.model.part_names import fallback_part_name
    prepared = scene.get('prepared_part_names')
    roles, details = (dict(prepared[0]), dict(prepared[1])) if prepared else ({}, {})
    blocks = list(scene.get('blocks', ()))
    groups = {}
    for block in blocks:
        role = roles.get(block['index'])
        key = None if role else (block.get('render_key') or b'')
        groups.setdefault((role, key), []).append(block)
    composite = bool(scene.get('composite'))

    def order(pair):
        (role, _), members = pair
        component = members[0].get('component')
        layer = {'Head': 0, 'Body': 1, 'Outfit': 2}.get(component, 3) if composite else 0
        return layer, BODY_COMPONENTS.index(role) if role in BODY_COMPONENTS else len(BODY_COMPONENTS)
    result = []
    ordered = sorted(groups.items(), key=order)
    for number, ((role, _), members) in enumerate(ordered, 1):
        name = role or fallback_part_name(entry, number, len(ordered))
        sections = {}
        for block in members:
            sections.setdefault(details.get(block['index']), []).append(block['index'])
        result.append((name, role, list(sections.items())))
    return result


class PartsOverlay(QFrame):
    """Floats in the top-right corner of a ModelView; emits the hidden block indices."""
    hidden_changed = pyqtSignal(object)
    WIDTH = 270
    FOLDED_WIDTH = 150

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.setObjectName('PartsOverlay')
        self.setStyleSheet(STYLE)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 6, 6)
        layout.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(2)
        self.title = label('PARTS')
        head.addWidget(self.title, 1)
        head.addWidget(self._button('eye', 'Show all parts', lambda: self.set_all(True)))
        head.addWidget(self._button('eye-off', 'Hide all parts', lambda: self.set_all(False)))
        self.fold = self._button('chevron-left', 'Show the parts list', self.toggle_folded)
        head.addWidget(self.fold)
        layout.addLayout(head)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(['Part / Surface', 'Show'])
        self.tree.setUniformRowHeights(True)
        self.tree.setIndentation(14)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(1, 44)
        self.tree.itemChanged.connect(self._changed)
        self.tree.itemExpanded.connect(lambda *_: self._place())
        self.tree.itemCollapsed.connect(lambda *_: self._place())
        layout.addWidget(self.tree, 1)
        # Starts collapsed (just the header); stays as the user leaves it while browsing entries.
        self.folded = True
        self.tree.hide()
        self._filling = False
        self.groups = []
        view.installEventFilter(self)
        self.hide()

    @staticmethod
    def _button(icon, tip, clicked):
        widget = tool_button(icon, tip, clicked, size=14)
        widget.setProperty('koc_icon', None)      # fixed light tint on the dark overlay, not theme-tinted
        widget.setIcon(icons.icon(icon, '#aeb5c2', active='#ffffff', size=14))
        return widget

    # ------------------------------------------------------------------ content
    def load(self, scene, hidden=(), entry=None):
        """Fill from a scene; parts in ``hidden`` start unchecked. Hidden when there is only one part."""
        self.groups = part_groups(scene, entry) if scene else []
        hidden = set(hidden)
        self._filling = True
        self.tree.clear()
        for name, role, sections in self.groups:
            indices = [i for _, members in sections for i in members]
            group = QTreeWidgetItem([f'{name} ({len(indices)})', ''])
            group.setFlags(group.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            group.setToolTip(0, name)
            self.tree.addTopLevelItem(group)
            for section, members in sections:
                parent = group
                if section and len(sections) > 1:
                    parent = QTreeWidgetItem([section, ''])
                    parent.setFlags(parent.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
                    group.addChild(parent)
                for number, index in enumerate(members, 1):
                    child = QTreeWidgetItem([f'Surface {number}', ''])
                    child.setFlags(child.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    child.setData(0, BLOCK_ROLE, index)
                    child.setToolTip(0, f'Block {index}' + (f' · {section}' if section else ''))
                    child.setCheckState(SHOW, Qt.CheckState.Unchecked if index in hidden else Qt.CheckState.Checked)
                    parent.addChild(child)
        self._filling = False
        self.setVisible(len(self.groups) > 1)
        self._place()

    def hidden(self):
        result = set()

        def visit(item):
            index = item.data(0, BLOCK_ROLE)
            if index is not None and item.checkState(SHOW) == Qt.CheckState.Unchecked:
                result.add(index)
            for i in range(item.childCount()):
                visit(item.child(i))
        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))
        return result

    def set_all(self, visible):
        state = Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked
        self._filling = True
        for i in range(self.tree.topLevelItemCount()):
            self.tree.topLevelItem(i).setCheckState(SHOW, state)
        self._filling = False
        self.hidden_changed.emit(self.hidden())

    def _changed(self, item, column):
        if not self._filling and column == SHOW:
            self.hidden_changed.emit(self.hidden())

    def toggle_folded(self):
        self.folded = not self.folded
        self.tree.setVisible(not self.folded)
        self.fold.setIcon(icons.icon('chevron-left' if self.folded else 'chevron-down', '#aeb5c2', active='#ffffff',
                                     size=14))
        self.fold.setToolTip('Show the parts list' if self.folded else 'Collapse the parts list')
        self._place()

    # ----------------------------------------------------------------- geometry
    def _place(self):
        view = self.view
        margin = 10
        if self.folded:
            height = self.layout().sizeHint().height()
        else:
            rows = 0
            iterator = [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
            while iterator:
                item = iterator.pop()
                rows += 1
                if item.isExpanded():
                    iterator.extend(item.child(i) for i in range(item.childCount()))
            row = self.tree.sizeHintForRow(0) if self.tree.topLevelItemCount() else 20
            height = 6 + 26 + 4 + self.tree.header().sizeHint().height() + rows * max(row, 18) + 10
        height = max(36, min(height, view.height() - 2 * margin))
        width = min(self.FOLDED_WIDTH if self.folded else self.WIDTH, max(120, view.width() - 2 * margin))
        self.setGeometry(view.width() - width - margin, margin, width, height)
        self.raise_()

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() == QEvent.Type.Resize:
            self._place()
        return False


class LayersOverlay(QFrame):
    """A part's layers (Face / scalp, Hair / headwear …) with show / hide checks, floating in the top-right corner
    of its ModelView as the Files viewer's parts list does (``PartsOverlay``: the same dark frame, title, eye buttons
    and fold arrow; it starts folded and stays as the user leaves it). The user, 2026-10-19: "have the layers appear
    in the top right corner just like how it appears in the Files model viewer". ``list`` is the checkable
    QListWidget its owner fills; the eye buttons call ``set_all(visible)``."""
    WIDTH = PartsOverlay.WIDTH
    FOLDED_WIDTH = PartsOverlay.FOLDED_WIDTH

    def __init__(self, view, set_all):
        super().__init__(view)
        self.view = view
        self.setObjectName('PartsOverlay')
        self.setStyleSheet(STYLE)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 6, 6)
        layout.setSpacing(4)
        self.head = QHBoxLayout()
        self.head.setSpacing(2)
        self.title = label('LAYERS')
        self.head.addWidget(self.title, 1)
        self.head.addWidget(PartsOverlay._button('eye', 'Show every layer', lambda: set_all(True)))
        self.head.addWidget(PartsOverlay._button('eye-off', 'Hide every layer', lambda: set_all(False)))
        self.fold = PartsOverlay._button('chevron-left', 'Show the layer list', self.toggle_folded)
        self.head.addWidget(self.fold)
        layout.addLayout(self.head)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setToolTip('Check a layer to show it. Choices are remembered for other parts.')
        layout.addWidget(self.list, 1)
        self.folded = True
        self.list.hide()
        view.installEventFilter(self)
        self.hide()

    def refresh(self):
        """Shown when there is more than one layer to choose from; placed again for its rows and title."""
        self.setVisible(self.list.count() > 1)
        self._place()

    def toggle_folded(self):
        self.folded = not self.folded
        self.list.setVisible(not self.folded)
        self.fold.setIcon(icons.icon('chevron-left' if self.folded else 'chevron-down', '#aeb5c2', active='#ffffff',
                                     size=14))
        self.fold.setToolTip('Show the layer list' if self.folded else 'Collapse the layer list')
        self._place()

    def _place(self):
        view = self.view
        margin = 10
        self.head.invalidate()                  # (the title may have just changed: MODEL LAYERS was cut short)
        head = self.head.sizeHint()
        title = self.title.sizeHint().width() + 3 * (self.fold.sizeHint().width() + 2) + 14 + 8
        if self.folded:
            height = 6 + head.height() + 6
            width = max(self.FOLDED_WIDTH, head.width() + 14, title)
        else:
            rows = self.list.count()
            row = self.list.sizeHintForRow(0) if rows else 20
            height = 6 + head.height() + 4 + rows * max(row, 18) + 4 + 6
            width = max(self.WIDTH, head.width() + 14, title)
        height = max(36, min(height, view.height() - 2 * margin))
        width = min(width, max(120, view.width() - 2 * margin))
        self.setGeometry(view.width() - width - margin, margin, width, height)
        self.raise_()

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() == QEvent.Type.Resize:
            self._place()
        return False


CORNER_STYLE = """
QToolButton#CornerButton { background: rgba(14, 16, 20, 0.86); border: 1px solid rgba(255, 255, 255, 0.10);
                           border-radius: 8px; padding: 5px; }
QToolButton#CornerButton:hover { background: rgba(44, 48, 56, 0.94); }
"""


class CornerButton(QToolButton):
    """An icon button floating in the bottom-right corner of a viewer, dark like the corner overlays whatever the
    theme (the user, 2026-10-19: "Open in model viewer button to be to the bottom right of the viewer. Just an icon.
    Same thing for all the other viewers")."""
    MARGIN = 10

    def __init__(self, host, icon, tooltip, clicked):
        super().__init__(host)
        self.host = host
        self.setObjectName('CornerButton')
        self.setStyleSheet(CORNER_STYLE)
        self.setIcon(icons.icon(icon, '#aeb5c2', active='#ffffff', size=16))
        self.setIconSize(QSize(16, 16))
        self.setToolTip(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(lambda _=False: clicked())
        host.installEventFilter(self)
        self._place()

    def _place(self):
        size = self.sizeHint()
        self.setGeometry(self.host.width() - size.width() - self.MARGIN, self.host.height() - size.height() - self.MARGIN,
                         size.width(), size.height())
        self.raise_()

    def eventFilter(self, obj, event):
        if obj is self.host and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self._place()
        return False


def open_in_models(window, view, name):
    """The model a ModelView shows, as it stands (the pose of the moment), opened in the Model viewer."""
    if view is None or view.scene is None:
        return
    window.show_page('models', scene=dict(view.scene, geometry_cache=dict(view.geometry)), binding=view.binding,
                     name=name or 'Preview')


def models_button(window, view, name):
    """The open-in-the-Model-viewer icon in a viewer's bottom-right corner (``name``: called for the title)."""
    return CornerButton(view, 'external', 'Open in the Model viewer', lambda: open_in_models(window, view, name()))
