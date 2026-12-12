"""Edit Mode part preview: composite assemblies, isolated parts, layer roles and textures.

Re-implements the legacy ``PartViewport.show_result`` on the shared OpenGL ``ModelView``:

* composite scenes from ``edit_assembly`` bind pictures through their ``assembly_keys``;
* an isolated part shows only the surfaces whose pictures belong to its slots
  (``part_slots`` / category texture keys);
* Glasses and Blood layers start hidden; Sunglasses previews show only glasses;
  entrance prop previews hide the head except its glasses;
* layer visibility is a checkable list and is remembered across selections.
"""
from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QStackedWidget, QStyledItemDelegate,
                             QVBoxLayout, QWidget)

from koctool.qt.imageview import ImageView, pil_to_qimage
from koctool.qt.modelview import ModelView
from koctool.qt.widgets import EmptyState, label, tool_button

DEFAULT_HIDDEN_ROLES = ('Blood', 'Glasses')
# A whole wrestler's default (and Reset camera) zoom: the view's own fit (its drawing over 80% of the view, a little
# closer than the sphere round it was, as the user asked on 2026-10-20) is it now.
WHOLE_ZOOM = 1.15      # a stance: Reset camera's sphere framing, a little closer (the user, 2026-10-20)
THUMB_HEIGHT = 64           # every texture thumbnail this tall (the user, 2026-10-19: "Use the larger height")
THUMB_WIDEST = 256          # ... and at most this wide (a longer picture is shorter)


def _thumbnail(image):
    """(icon, width) of a texture picture THUMB_HEIGHT tall, its width following the picture (pixels kept sharp
    when it is enlarged)."""
    from PIL import Image
    from koctool.ui.texture_display import display_rgba
    picture = display_rgba(image, ignore_ps2=True)
    width = max(1, round(picture.width * THUMB_HEIGHT / max(1, picture.height)))
    height = THUMB_HEIGHT
    if width > THUMB_WIDEST:
        width, height = THUMB_WIDEST, max(1, round(picture.height * THUMB_WIDEST / max(1, picture.width)))
    filters = getattr(Image, 'Resampling', Image)
    picture = picture.resize((width, height), filters.NEAREST if height >= picture.height else filters.LANCZOS)
    return QIcon(QPixmap.fromImage(pil_to_qimage(picture))), width


THUMB_WIDTH = Qt.ItemDataRole.UserRole + 1      # a thumbnail item's picture width
THUMB_STATE = Qt.ItemDataRole.UserRole + 2      # 'changed' / 'applied': the picture replaced (tinted as the editors' rows)


class _ThumbDelegate(QStyledItemDelegate):
    """A texture thumbnail at its own width (every one THUMB_HEIGHT tall), its caption under it: the strip keeps a
    small even gap between pictures instead of one grid cell as wide as the widest (the user, 2026-10-19: "reduce
    the space between texture thumbnails")."""
    PAD = 4

    def sizeHint(self, option, index):
        width = index.data(THUMB_WIDTH) or THUMB_HEIGHT
        text = option.fontMetrics.horizontalAdvance(index.data(Qt.ItemDataRole.DisplayRole) or '')
        return QSize(max(width, text) + 2 * self.PAD, THUMB_HEIGHT + option.fontMetrics.height() + 3 * self.PAD)

    def paint(self, painter, option, index):
        from PyQt6.QtCore import QRect, QRectF
        from PyQt6.QtGui import QColor
        from PyQt6.QtWidgets import QStyle
        from koctool.qt import theme
        t = theme.tokens()
        painter.save()
        painter.setRenderHint(painter.RenderHint.Antialiasing)
        rect = option.rect
        state = index.data(THUMB_STATE)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if state:                       # (a picture replaced: tinted as a changed row, chosen or not; chosen, outlined)
            painter.setPen(QColor(t.accent) if selected else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.changed if state == 'changed' else t.applied))
            painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 6, 6)
        elif selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(t.accent_soft if selected else t.hover))
            painter.drawRoundedRect(QRectF(rect).adjusted(1, 1, -1, -1), 6, 6)
        width = index.data(THUMB_WIDTH) or THUMB_HEIGHT
        target = QRect(rect.left() + (rect.width() - width) // 2, rect.top() + self.PAD, width, THUMB_HEIGHT)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        if isinstance(icon, QIcon):
            icon.paint(painter, target)
        painter.setPen(QColor(t.text))
        caption = QRect(rect.left(), target.bottom() + self.PAD, rect.width(), rect.bottom() - target.bottom() - self.PAD)
        painter.drawText(caption, int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                         index.data(Qt.ItemDataRole.DisplayRole) or '')
        painter.restore()


def card_file_name(card):
    """A texture card's file as the Files page names it (its archive name, else file + its zero-based hex ID)."""
    if card.get('name'):
        return card['name']
    from koctool.archive.file_ids import format_file_id
    return f'file{format_file_id(card["file_id"])}.tm2'


def file_captions(cards):
    """Each card's file name as the TEXTURES strip and the Files page name it — the picture's number added where one
    file gives several of these pictures (the Import Models and Textures and Manage Part picture boxes, the KOC
    Porter's strips)."""
    from collections import Counter
    counts = Counter(card.get('file_id') for card in cards)
    return [card_file_name(card) if counts[card.get('file_id')] == 1 else
            f"{card_file_name(card)} · {card['picture'] + 1}" for card in cards]


def without_files(text):
    """A status line without its file names (the user, 2026-10-20: "I do not need file names here")."""
    import re
    parts = [part for part in (text or '').split(' · ') if not re.search(r'\bfile[0-9A-Fa-f]{4,}\.\w+', part)]
    return ' · '.join(parts)


def scene_roles(scene, entry):
    """(roles {block index: role}, details, title) for a prepared scene."""
    prepared = scene.get('prepared_part_names')
    if prepared:
        return prepared
    try:
        from koctool.model.materials import model_materials
        from koctool.model.part_names import model_part_names
        materials = model_materials(scene['model_data'], scene['blocks']) if scene.get('model_data') else {}
        return model_part_names(materials, scene['blocks'], scene.get('chunks', ()), scene.get('geometry_cache', {}),
                                entry)
    except Exception:
        return {}, {}, 'Model layers'


def result_binding(result):
    from koctool.model.texture_binding import bind, bind_automatic
    scene = result['scene']
    automatic = scene.get('automatic_result')
    if scene.get('composite'):
        return bind(scene, automatic[0] if automatic else ())
    return bind_automatic(scene, automatic, entry=result.get('entry'))


def visible_cards(result):
    cards = result.get('cards', ())
    slots = result.get('part_slots')
    if slots is not None and not result.get('prop_preview'):
        cards = [c for c in cards if c.get('slot') in slots or c.get('slot') is None]
    return list(cards)


class PartPreview(QWidget):
    """ModelView with layer list, texture strip and an optional colour row."""
    texture_opened = pyqtSignal(object)     # card dict
    shown = pyqtSignal(bool)                # a model shown (True), or a message / picture instead (False)

    def __init__(self, parent=None, *, layers=True, textures=True, compact=False):
        super().__init__(parent)
        self.result = None
        self.whole = False
        self.isolated = True
        self.roles = {}
        self.role_visible = {role: False for role in DEFAULT_HIDDEN_ROLES}
        self.filtered = set()
        self._scope = None
        self._thumbs = {}
        self._pose = self._pose_timer = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)                    # (the Wrestlers preview's: view, row of controls and status 8 apart)
        self.title = label('', 'h2')
        self.title.setStyleSheet('font-size: 11pt;')
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.subtitle = label('', 'faint', wrap=True)
        layout.addWidget(self.subtitle)
        self.title.hide()
        self.subtitle.hide()
        self.stack = QStackedWidget()
        self.view = ModelView()
        self.view.setMinimumSize(220, 200)
        self.image = ImageView()
        self.message = EmptyState('cube', 'No Preview')
        # Its title only ("No Model", "Audio Entry"), the explanation on its hover: the line under it was cut short
        # in the viewer (the user, 2026-10-20: "None of the labels as shown in image 3 and 4 to be shown").
        self.message.body.hide()
        frame = QFrame()
        frame.setProperty('card', 'true')
        self.frame = frame
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(1, 1, 1, 1)
        inner.addWidget(self.stack)
        for widget in (self.view, self.image, self.message):
            self.stack.addWidget(widget)
        layout.addWidget(frame, 3)
        from koctool.qt.modelview import ModelPanel
        self.bar = ModelPanel.toolbar(self.view)        # (the 3D views' one row of controls)
        layout.addWidget(self.bar)
        self.status = label('', 'faint', wrap=True)
        layout.addWidget(self.status)
        self.layers = None
        if layers:
            # The layers float in the view's top-right corner, as the Files viewer's parts list (the user,
            # 2026-10-19: "have the layers appear in the top right corner just like how it appears in the Files
            # model viewer").
            from koctool.qt.parts_overlay import LayersOverlay
            self.overlay = LayersOverlay(self.view, self.set_all)
            self.layers = self.overlay.list
            self.layers_title = self.overlay.title
            self.layers.itemChanged.connect(self._layer_changed)
        self.strip = None
        if textures:
            self.strip_title = label('TEXTURES', 'section')
            layout.addWidget(self.strip_title)
            self.strip = QListWidget()
            self.strip.setViewMode(QListWidget.ViewMode.IconMode)
            self.strip.setFlow(QListWidget.Flow.LeftToRight)
            self.strip.setWrapping(False)
            self.strip.setItemDelegate(_ThumbDelegate(self.strip))
            self.strip.setSpacing(4)
            self.strip.setFixedHeight(THUMB_HEIGHT + 48)
            self.strip.setMovement(QListWidget.Movement.Static)
            self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            self.strip.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.strip.setToolTip('Allocated texture pictures. Double-click to open one in the Texture Viewer.')
            self.strip.itemDoubleClicked.connect(self._open_texture)
            layout.addWidget(self.strip)
        self.show_message('No Preview', 'Select a part with a model.')

    def take_textures(self):
        """The texture strip (its title and list) taken out of the preview, for a page to place elsewhere (Edit Mode
        puts it in its Preview tab, under the shared viewer)."""
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        for widget in (self.strip_title, self.strip):
            self.layout().removeWidget(widget)
            column.addWidget(widget)
        return holder

    def set_view_height(self, height):
        """The viewer a fixed height (Edit Mode: one size on every tab)."""
        self.frame.setFixedHeight(height)

    # ------------------------------------------------------------ animation
    def play_pose(self, motion, pose):
        """Loop an animation of the shown model (a MovePose over its scene) at the games' 60 frames a second
        (Edit Mode's stances play their stance: the user, 2026-10-19)."""
        import time
        from PyQt6.QtCore import QTimer
        from koctool.qt.modelview import PoseCache
        if self._pose_timer is None:
            self._poses = PoseCache()
            self._pose_timer = QTimer(self)
            self._pose_timer.setTimerType(Qt.TimerType.PreciseTimer)
            self._pose_timer.setInterval(16)
            self._pose_timer.timeout.connect(self._pose_tick)
        self._pose = pose
        self._pose_last = max(1.0, float(motion.last_frame))
        self._poses.reset(pose, self._pose_last)
        self._pose_started = time.perf_counter()
        self._pose_timer.start()

    def stop_pose(self):
        if self._pose_timer is not None:
            self._pose_timer.stop()
        self._pose = None

    def _pose_tick(self):
        import time
        if self._pose is None or not self.view.isVisible():
            return
        frame = ((time.perf_counter() - self._pose_started) * 60) % self._pose_last
        self.view.set_frame_geometry(self._poses.at(self._pose, frame, self._pose_last))

    def set_view_flexible(self, minimum):
        """The viewer at least ``minimum`` high, taking the room it is given (Edit Mode's stances)."""
        self.frame.setMinimumHeight(minimum)
        self.frame.setMaximumHeight(16777215)

    # ------------------------------------------------------------- states
    def set_titles(self, title, subtitle=''):
        self.title.setText(title)
        self.title.setVisible(bool(title))
        self.subtitle.setText(subtitle)
        self.subtitle.setVisible(bool(subtitle))

    def show_message(self, title, body='', icon='cube'):
        self.result = None
        self.message.set_text(title, body)
        self.message.setToolTip(body)
        self.stack.setCurrentWidget(self.message)
        self.status.setText('')
        self._clear_lists()
        self.shown.emit(False)

    def showing_model(self):
        """A model on view (not a message or a picture)."""
        return self.stack.currentWidget() is self.view and self.result is not None

    def show_loading(self, text='Preparing preview…'):
        self.status.setText(text)

    def show_image(self, image, caption=''):
        """Show a 2D picture (e.g. a promotion logo) instead of a model."""
        self.result = None
        self.image.set_image(pil_to_qimage(image), image)
        self.stack.setCurrentWidget(self.image)
        self.status.setText(caption)
        self._clear_lists()
        self.shown.emit(False)

    def _clear_lists(self):
        self.stop_pose()
        if self.layers is not None:
            self.layers.blockSignals(True)
            self.layers.clear()
            self.layers.blockSignals(False)
            self.overlay.refresh()
        if self.strip is not None:
            self.strip.clear()

    # ------------------------------------------------------------- result
    def show_result(self, result, whole=False, *, isolated=True):
        """Display an EditModeAssets.prepare() result."""
        if result is None:
            return
        self.stop_pose()
        if result.get('unavailable'):
            self.show_message('No Model', result['unavailable'])
            return
        state = result['state']
        scene = result['scene']
        active = getattr(state, 'active', 0)
        # The camera kept only while the same part is shown again (a colour tried, a field changed): another part
        # opens framed to itself. It was kept across a list's parts, so a part opened at the zoom the one before
        # needed (the user, 2026-10-21: a belt filling the view; "Check all default zoom levels. They're not
        # correct"). A whole wrestler (stances) keeps it: one body. The same part assembled with other parts (Find
        # matching parts, a chain edited: a chest drawn with its sleeves and gloves) is framed to them all again (the
        # user, 2026-10-21: "When pressing find matching parts, have the preview zoom accordingly").
        part = None if whole else getattr(state, 'choices', {}).get(active)
        slots = None if whole or result.get('part_slots') is None else frozenset(result['part_slots'])
        scope = ((active in (15, 16, 17)) if whole else active, whole, part, slots)
        keep_camera = self._scope == scope and self.result is not None
        self._scope = scope
        self.result, self.whole, self.isolated = result, whole, isolated
        prop = bool(result.get('prop_preview'))
        glasses = bool(getattr(state, 'glasses', False))
        if active == 5 or prop:
            self.role_visible['Glasses'] = glasses
        elif isolated and not whole and active in (0, 15):
            self.role_visible['Glasses'] = False
        roles, details, title = scene_roles(scene, result.get('entry'))
        self.roles = dict(roles)
        binding = result_binding(result)
        keys = self._category_keys(result, binding)
        glasses_only = isolated and not whole and active == 5
        self.filtered = set()
        for block in scene.get('blocks', ()):
            index = block['index']
            role = self.roles.get(index)
            if prop and block.get('component') == 'Head' and role != 'Glasses':
                self.filtered.add(index)
            elif glasses_only and role != 'Glasses':
                self.filtered.add(index)
            elif keys is not None and (block.get('render_key') or b'') not in keys:
                self.filtered.add(index)
        hidden = self._hidden()
        shown = [b for b in scene.get('blocks', ()) if b['index'] not in hidden]
        own = [b for b in scene.get('blocks', ()) if b['index'] not in self.filtered]
        # Nothing to show of its own (a None option: what is left is a layer kept hidden, the head's glasses): No
        # Model, not an empty view (the user, 2026-10-20: "I want the No Model caption ... instead").
        if not shown and all(self.roles.get(b['index']) in DEFAULT_HIDDEN_ROLES for b in own):
            self.show_message('No Model', 'This option has no model or texture to preview.')
            self.result = result
            return
        # Isolated previews fit the camera to the visible surfaces, not the
        # assembly's whole-body bounds (legacy PartViewport part_extents).
        view_scene = ({k: v for k, v in scene.items() if k not in ('scene_center', 'scene_radius')}
                      if isolated else scene)
        self.stack.setCurrentWidget(self.view)
        # A whole wrestler (a stance) opens as Reset camera puts it, a little closer than the T-pose's bounds (the
        # user, 2026-10-20: it opened "too zoomed in": "Set default zoom as the same as the reset zoom, but change
        # that to a bit more zoomed in").
        self.view.default_zoom = WHOLE_ZOOM if whole else 1.0
        self.view.set_scene(view_scene, binding, keep_camera=keep_camera, hidden=hidden)
        self._fill_layers(title)
        self._fill_textures(result)
        self.status.setText(without_files(binding.status))
        self.shown.emit(True)

    def _category_keys(self, result, binding):
        from koctool.model.edit_catalog import CATEGORY_SLOTS
        state = result['state']
        active = getattr(state, 'active', 0)
        if self.whole or active not in (*CATEGORY_SLOTS, 16):
            return None
        slots = set(CATEGORY_SLOTS.get(active, ()))
        choice = result.get('choice')
        if choice is not None and (active in (16, 17) or not self.isolated and active == getattr(choice, 'edit_category', None)):
            slots.update(getattr(choice, 'component_slots', ()))
        if self.isolated and result.get('part_slots') is not None:
            slots = set(result['part_slots'])
        keys = {key for key, label_ in binding.assignments.items()
                if key is not None and binding.metadata.get(label_, {}).get('assembly_slot') in slots}
        if self.isolated and active == 16 and getattr(state, 'outfit_shape', 0) == 0:
            return set()
        return keys if keys or self.isolated else None

    def _role(self, index):
        role = self.roles.get(index)
        if role:
            return role
        from koctool.model.part_names import fallback_part_name
        return fallback_part_name(self.result.get('entry') if self.result else None, 1, 1)

    def _hidden(self):
        hidden = set(self.filtered)
        if self.result is None:
            return hidden
        for block in self.result['scene'].get('blocks', ()):
            if not self.role_visible.get(self._role(block['index']), True):
                hidden.add(block['index'])
        return hidden

    def _fill_layers(self, title):
        if self.layers is None:
            return
        counts = {}
        for block in self.result['scene'].get('blocks', ()):
            if block['index'] in self.filtered:
                continue
            role = self._role(block['index'])
            counts[role] = counts.get(role, 0) + 1
        self.layers.blockSignals(True)
        self.layers.clear()
        for role, count in counts.items():
            item = QListWidgetItem(f'{role}  ({count})')
            item.setData(Qt.ItemDataRole.UserRole, role)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if self.role_visible.get(role, True) else Qt.CheckState.Unchecked)
            self.layers.addItem(item)
        self.layers.blockSignals(False)
        self.layers_title.setText((title or 'Layers').replace(' (remembered)', '').upper())
        self.overlay.refresh()

    def _layer_changed(self, item):
        role = item.data(Qt.ItemDataRole.UserRole)
        self.role_visible[role] = item.checkState() == Qt.CheckState.Checked
        self.view.set_hidden(self._hidden())

    def set_all(self, visible):
        if self.layers is None:
            return
        for row in range(self.layers.count()):
            self.role_visible[self.layers.item(row).data(Qt.ItemDataRole.UserRole)] = visible
        self.layers.blockSignals(True)
        for row in range(self.layers.count()):
            self.layers.item(row).setCheckState(Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked)
        self.layers.blockSignals(False)
        self.view.set_hidden(self._hidden())

    def _fill_textures(self, result):
        if self.strip is None:
            return
        cards = visible_cards(result)
        self.strip.clear()
        thumbs = {}
        from collections import Counter
        files = Counter(card['file_id'] for card in cards)
        for card in cards:
            image = card['image']
            key = id(image)
            # (the picture is kept with its icon and compared by identity: a new picture may get a freed one's id)
            kept = self._thumbs.get(key)
            icon, width = (kept[1], kept[2]) if kept is not None and kept[0] is image else (None, THUMB_HEIGHT)
            if icon is None:
                try:
                    icon, width = _thumbnail(image)
                except Exception:
                    icon, width = QIcon(), THUMB_HEIGHT
            thumbs[key] = (image, icon, width)
            # Captioned with its file's name (the picture's number when the file holds several shown here); the user,
            # 2026-10-20: "For the texture preview, what is the text showing? I want it to show the filename".
            name = card_file_name(card)
            caption = name if files[card['file_id']] == 1 else f'{name} · {card["picture"] + 1}'
            item = QListWidgetItem(icon, caption)
            item.setToolTip(f'{name} · picture {card["picture"] + 1} · {image.width} × {image.height}'
                            + (f' · {card["component"]}' if card.get('component') else ''))
            item.setData(Qt.ItemDataRole.UserRole, card)
            item.setData(THUMB_WIDTH, width)
            self.strip.addItem(item)
        self._thumbs = thumbs
        self.strip_title.setText(f'TEXTURES ({len(cards)})')

    def _open_texture(self, item):
        card = item.data(Qt.ItemDataRole.UserRole)
        if card is not None:
            self.texture_opened.emit(card)

    def visible_blocks(self):
        return list(self.view.visible_blocks())

    def dispose(self):
        self.view.dispose()
