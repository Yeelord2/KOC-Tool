"""OpenGL model viewport shared by the Files preview, Model & Animation page and editors.

Geometry comes from the existing CPU pipeline (``prepare_preview_scene`` /
``build_geometry`` / Edit Mode assemblies); textures from ``texture_binding``.

Controls: left-drag orbit · right/middle-drag pan · wheel zoom · double-click reset.
"""
import ctypes
import math
from collections import OrderedDict

# PyOpenGL checks every call for errors by default, which costs more than the drawing itself in an
# animated view. Set before OpenGL.GL is first imported.
try:
    import OpenGL
    OpenGL.ERROR_CHECKING = False
except ImportError:
    pass

import numpy as np
from PyQt6.QtCore import QPointF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QSurfaceFormat
from PyQt6.QtOpenGLWidgets import QOpenGLWidget

from koctool.model.model_render import unit_vectors
from koctool.model.texture_binding import TextureBinding
from koctool.qt import theme


def configure_default_format():
    """Call before QApplication: a compatibility context with depth and MSAA."""
    fmt = QSurfaceFormat()
    fmt.setRenderableType(QSurfaceFormat.RenderableType.OpenGL)
    fmt.setVersion(2, 1)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CompatibilityProfile)
    fmt.setDepthBufferSize(24)
    fmt.setSamples(4)
    fmt.setSwapInterval(1)              # vsync: animations are paced by the display's refresh
    QSurfaceFormat.setDefaultFormat(fmt)


class PoseCache:
    """Posed geometry of one animation (anything with ``at(frame)``) for smooth playback.

    Cache nearby frames and blend their vertices. Never prepare a whole move
    up front: paired actors can otherwise retain hundreds of full meshes."""
    MAX_BYTES = 24 * 1024 * 1024
    MAX_FRAMES = 48
    PREFETCH_FRAMES = 6

    def __init__(self):
        self.frames = OrderedDict()
        self._weights = {}
        self._bytes = 0
        self.source = None
        self.last = 1.0
        self.task = None

    def reset(self, source, last_frame, *, prefetch=True):
        self.cancel()
        self.frames, self.source, self.last = OrderedDict(), source, max(1.0, float(last_frame))
        self._weights, self._bytes = {}, 0
        if not prefetch or source is None:
            return
        from koctool.qt.tasks import run_task
        last = min(int(self.last), self.PREFETCH_FRAMES - 1)

        def work(context):
            frames = {}
            for n in range(last + 1):
                context.check()
                frames[n] = source.at(float(n))
            return frames

        def done(frames):
            if self.source is source:
                for n, geometry in frames.items():
                    if n not in self.frames: self._store(n, geometry)
        self.task = run_task(work, done=done, failed=lambda exc: None)

    def cancel(self):
        if self.task is not None:
            self.task.cancel()
            self.task = None

    def clear(self):
        self.cancel()
        self.frames, self.source = OrderedDict(), None
        self._weights, self._bytes = {}, 0

    def _store(self, n, geometry):
        # Posed strips are views into shared NumPy allocations. Count each
        # backing array once, rather than each slice or the immutable UV data.
        arrays = {}
        for block in geometry.values():
            for key in ('vertices', 'normals', 'face_normals'):
                value = block.get(key)
                if value is None: continue
                while getattr(value, 'base', None) is not None: value = value.base
                arrays[id(value)] = getattr(value, 'nbytes', 0)
        size = sum(arrays.values()) + len(geometry) * 512
        if size > self.MAX_BYTES: return
        if n in self.frames: self._bytes -= self._weights.pop(n)
        self.frames[n] = geometry
        self.frames.move_to_end(n)
        self._weights[n] = size; self._bytes += size
        while self._bytes > self.MAX_BYTES or len(self.frames) > self.MAX_FRAMES:
            key, _ = self.frames.popitem(last=False)
            self._bytes -= self._weights.pop(key)

    def whole(self, n):
        geometry = self.frames.get(n)
        if geometry is None:
            geometry = self.source.at(float(n))
            self._store(n, geometry)
        else:
            self.frames.move_to_end(n)
        return geometry

    def at(self, source, frame, last_frame=None):
        if source is not self.source:
            self.reset(source, last_frame if last_frame is not None else getattr(source, 'last_frame', 1.0),
                       prefetch=False)
        whole = int(frame)
        blend = frame - whole
        first = self.whole(whole)
        if blend < 0.02 or whole + 1 > self.last:
            return first
        second = self.whole(whole + 1)
        if blend > 0.98:
            return second
        mixed = {}
        for index, a in first.items():
            b = second.get(index)
            if b is None or len(b['vertices']) != len(a['vertices']):
                mixed[index] = a
                continue
            mixed[index] = dict(a, vertices=a['vertices'] + (b['vertices'] - a['vertices']) * blend,
                                normals=a['normals'] + (b['normals'] - a['normals']) * blend)
        return mixed


def _perspective(fov, aspect, near, far):
    f = 1.0 / math.tan(math.radians(fov) / 2)
    m = np.zeros((4, 4), dtype='float32')
    m[0, 0], m[1, 1] = f / aspect, f
    m[2, 2], m[2, 3] = (far + near) / (near - far), 2 * far * near / (near - far)
    m[3, 2] = -1
    return m


def _rotation(axis, degrees):
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    m = np.identity(4, dtype='float32')
    if axis == 'x':
        m[1, 1], m[1, 2], m[2, 1], m[2, 2] = c, -s, s, c
    else:
        m[0, 0], m[0, 2], m[2, 0], m[2, 2] = c, s, -s, c
    return m


def _translation(x, y, z):
    m = np.identity(4, dtype='float32')
    m[:3, 3] = x, y, z
    return m


class ModelView(QOpenGLWidget):
    status_changed = pyqtSignal(str)
    option_changed = pyqtSignal(str, object)     # (name, value): a toolbar follows it

    FOV = 38.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(200, 160)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.scene = None
        self.geometry = {}
        self.blocks = []
        self.binding = TextureBinding()
        self.hidden = set()
        self.options = dict(textures=True, wireframe=False, edges=False, smooth=True, smooth_strength=1.0,
                            ps2_alpha=False, ignore_alpha=False, flip_v=False, grid=True, ambient=0.38,
                            horizontal=False)
        self.center = np.zeros(3, dtype='float32')
        self.radius = 1.0
        self.floor = -1.0
        self.rot_x, self.rot_y, self.distance = 12.0, -28.0, 3.0
        self.pan = [0.0, 0.0]
        self._drag = None
        self._buffers = {}      # name -> (vbo, count)
        self._textures = {}     # label -> (gl id, signature)
        self._surfaces = []     # (first vertex, vertex count, texture label) in the 'surfaces' buffer
        self._groups = []       # (label, [geometry index...]) cached topology for animation
        self._dirty = True
        self._gl = None
        theme.follow(self, lambda: self.update())

    # ---------------------------------------------------------------- public API
    def clear(self):
        self.scene, self.geometry, self.blocks = None, {}, []
        self.binding = TextureBinding()
        self._dirty = True
        self.update()

    def set_scene(self, scene, binding=None, *, keep_camera=False, hidden=()):
        """Show a scene dict (blocks, geometry_cache, scene_center, scene_radius, …)."""
        self.scene = scene
        self.blocks = list(scene.get('blocks', ()))
        self.geometry = dict(scene.get('geometry_cache', {}))
        self.binding = binding or TextureBinding()
        self.hidden = set(hidden)
        self._measure()
        if not keep_camera:
            self.reset_camera(update=False)
        self._dirty = True
        self.status_changed.emit(self.summary())
        self.update()

    def set_binding(self, binding):
        self.binding = binding or TextureBinding()
        self._dirty = True
        self.update()

    def set_frame_geometry(self, geometry):
        """Replace vertex data for an animation frame; topology and materials are kept. The upload happens
        in the next paint (only positions and normals change), so a frame costs one buffer refresh."""
        self.geometry = geometry
        if self._groups and self._gl is not None:
            self._pending_frame = True
        else:
            self._dirty = True
        self.update()

    def set_hidden(self, indices):
        self.hidden = set(indices)
        self._dirty = True
        self.update()

    def set_option(self, name, value):
        changed = self.options.get(name) != value
        self.options[name] = value
        if changed:
            self.option_changed.emit(name, value)
        if name in ('textures', 'wireframe', 'edges', 'smooth', 'smooth_strength', 'flip_v', 'ps2_alpha', 'ignore_alpha'):
            self._dirty = True
        self.update()

    def set_bounds(self, center, radius):
        """Bounds of the page's own (an animation's, over all its frames): the camera fits the sphere round them."""
        self.center = np.asarray(center, dtype='float32')
        self.radius = max(0.001, float(radius))
        self._fitted = False

    def fit_motion(self):
        """An animated model (Edit Mode's stance playing): the camera frames the sphere round it, as Reset camera
        then does, not the drawing of one pose (which made each Reset a different zoom, by the pose it caught)."""
        self._fitted = False
        if getattr(self, '_untouched', False):
            self.reset_camera(update=False)

    def reset_camera(self, *_, update=True, turn=None, tilt=None):
        """The default view. ``turn`` (degrees about the vertical axis) and ``tilt`` (degrees looking down) set
        the view the camera keeps for its default from now on (e.g. move previews look from a raised
        three-quarter view). Positional arguments are ignored: a button's clicked(checked) connected straight
        to this must still repaint."""
        if turn is not None:
            self.default_turn = float(turn)
        if tilt is not None:
            self.default_tilt = float(tilt)
        self.rot_x, self.rot_y = (4.0, 0.0) if self.options['horizontal'] else (12.0, -28.0)
        if getattr(self, 'default_tilt', None) is not None:
            self.rot_x = self.default_tilt
        self.rot_y += getattr(self, 'default_turn', 0.0)
        self.pan = [0.0, 0.0]
        self.distance = self.radius / math.tan(math.radians(self.FOV) / 2) * 1.12 / getattr(self, 'default_zoom', 1.0)
        if getattr(self, '_fitted', False):
            self._fit()
        self._untouched = True              # (refitted when the view is resized, until the user moves the camera)
        if update:
            self.update()

    FILL = 0.8      # a still model's default view: it spans this share of the view's height or width, the tighter

    def _fit(self):
        """The camera as near as lets the model's drawing span ``FILL`` of the view, centred: measured on its own
        vertices from the view's angle (the sphere round its box left a flat or long part, a belt, a wrist, small
        in the middle of the view; the user, 2026-10-21, "Check all default zoom levels. They're not correct")."""
        points = [geo['vertices'] for _, geo in self.visible_blocks() if len(geo['vertices'])]
        if not points:
            return
        moved = np.concatenate(points).astype(np.float64) - np.asarray(self.center, np.float64)
        turn = (_rotation('x', self.rot_x) @ _rotation('y', self.rot_y))[:3, :3].astype(np.float64)
        q = moved @ turn.T
        f = 1.0 / math.tan(math.radians(self.FOV) / 2)
        aspect = max(1, self.width()) / max(1, self.height())
        share = self.FILL               # (default_zoom is the sphere framing's: an animation's)
        pan = np.zeros(2)
        distance = self.distance
        for _ in range(3):                  # (the distance for the share, then centred, then again)
            x, y = q[:, 0] + pan[0], q[:, 1] + pan[1]
            distance = max(float(np.max(q[:, 2] + f * np.abs(x) / (aspect * share))),
                           float(np.max(q[:, 2] + f * np.abs(y) / share)), float(q[:, 2].max()) + self.radius * 0.05)
            depth = distance - q[:, 2]
            across, up = f * x / (aspect * depth), f * y / depth
            pan[0] -= (across.max() + across.min()) / 2 * aspect * distance / f
            pan[1] -= (up.max() + up.min()) / 2 * distance / f
        self.distance = max(self.radius * 0.05, distance)
        self.pan = [float(pan[0]), float(pan[1])]

    def summary(self):
        if not self.scene:
            return ''
        visible = [b for b in self.blocks if b['index'] in self.geometry and b['index'] not in self.hidden]
        vertices = sum(len(self.geometry[b['index']]['vertices']) for b in visible)
        faces = sum(len(self.geometry[b['index']]['faces']) for b in visible)
        fmt = {'kocred': 'Red/Green', 'koc2': 'KOC II'}.get(self.scene.get('vertex_format'), self.scene.get('vertex_format', ''))
        text = f'{fmt} model · {len(visible)} blocks · {vertices:,} vertices · {faces:,} triangles'
        if self.binding.status:
            text += f' · {self.binding.status}'
        return text

    def visible_blocks(self):
        for block in self.blocks:
            geo = self.geometry.get(block['index'])
            if geo is not None and block['index'] not in self.hidden:
                yield block, geo

    # ------------------------------------------------------------------- bounds
    def _measure(self):
        center = self.scene.get('scene_center') if self.scene else None
        radius = self.scene.get('scene_radius') if self.scene else None
        points = [geo['vertices'] for _, geo in self.visible_blocks() if len(geo['vertices'])]
        if points:
            stacked = np.concatenate(points)
            low, high = stacked.min(axis=0), stacked.max(axis=0)
            self.floor = float(low[1])
            if center is None or radius is None:
                center, radius = (low + high) / 2, float(np.linalg.norm(high - low)) / 2
        self.center = np.asarray(center if center is not None else (0, 0, 0), dtype='float32')
        self.radius = max(0.001, float(radius or 1.0))
        self._fitted = bool(points)         # (a still model: the camera fits its drawing)

    # ----------------------------------------------------------------------- GL
    def initializeGL(self):
        from OpenGL import GL
        self._gl = GL
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glEnable(GL.GL_NORMALIZE)
        GL.glShadeModel(GL.GL_SMOOTH)
        GL.glLightModeli(GL.GL_LIGHT_MODEL_TWO_SIDE, GL.GL_TRUE)
        GL.glEnable(GL.GL_BLEND)
        # Blend colour normally but keep the framebuffer opaque: Qt composites this
        # widget as premultiplied alpha, so a partly transparent pixel would wash out
        # (or over-saturate to red/yellow) when shown.
        GL.glBlendFuncSeparate(GL.GL_SRC_ALPHA, GL.GL_ONE_MINUS_SRC_ALPHA, GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        try:
            GL.glEnable(GL.GL_MULTISAMPLE)
        except Exception:
            pass

    def resizeGL(self, width, height):
        self._gl.glViewport(0, 0, width, height)
        if getattr(self, '_untouched', False) and getattr(self, '_fitted', False):
            self._fit()                     # (a view sized after its model came: fitted to its own shape again)

    def _release(self, keep_textures=False):
        gl = self._gl
        for buffer, _ in self._buffers.values():
            gl.glDeleteBuffers(1, [buffer])
        self._buffers.clear()
        if not keep_textures:
            for texture, _ in self._textures.values():
                gl.glDeleteTextures([texture])
            self._textures.clear()
        self._surfaces.clear()
        self._groups.clear()

    def _upload(self, name, array):
        gl = self._gl
        array = np.ascontiguousarray(array, dtype='float32')
        existing = self._buffers.get(name)
        buffer = existing[0] if existing else int(gl.glGenBuffers(1))
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, buffer)
        if existing and existing[1] == len(array) and len(array):
            gl.glBufferSubData(gl.GL_ARRAY_BUFFER, 0, array.nbytes, array)
        else:
            gl.glBufferData(gl.GL_ARRAY_BUFFER, array.nbytes, array if len(array) else None, gl.GL_DYNAMIC_DRAW)
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, 0)
        self._buffers[name] = (buffer, len(array))

    def _label(self, block):
        if not self.options['textures']:
            return None
        label = self.binding.label_for(block)
        return label if label in self.binding.images else None

    def _rebuild(self):
        self._release(keep_textures=True)
        composite = bool(self.scene and self.scene.get('composite'))
        groups = {}
        for block, geo in self.visible_blocks():
            component = block.get('component') if composite else None
            groups.setdefault((component, self._label(block)), []).append(block['index'])
        self._groups = [(label, indices) for (_, label), indices in groups.items()]
        self._upload_dynamic(first=True)
        used = {label for label, _ in self._groups if label}
        for label in [l for l in self._textures if l not in used]:
            self._gl.glDeleteTextures([self._textures.pop(label)[0]])
        for label in used:
            self._ensure_texture(label)
        self._dirty = False

    def _upload_dynamic(self, first=False):
        """Every visible triangle in one interleaved buffer (position, normal, UV), drawn as one range per
        texture group. Triangle indices and UVs are kept between animation frames (they never change), so a
        frame only refills positions and normals and uploads once."""
        opts = self.options
        grouped = [[self.geometry[i] for i in indices if i in self.geometry] for _, indices in self._groups]
        geometries = [g for items in grouped for g in items]
        signature = (tuple(len(items) for items in grouped), tuple(len(g['vertices']) for g in geometries))
        cache = getattr(self, '_surface_cache', None)
        if first or cache is None or cache[0] != signature:
            offsets = np.cumsum([0, *signature[1]])
            parts, ranges, start, item = [], [], 0, 0
            for (label, _), items in zip(self._groups, grouped):
                faces = [np.asarray(g['faces'], dtype='int32').reshape(-1) + offsets[item + n]
                         for n, g in enumerate(items)]
                item += len(items)
                faces = np.concatenate(faces) if faces else np.empty(0, dtype='int32')
                parts.append(faces)
                ranges.append((start, len(faces), label))
                start += len(faces)
            faces = np.concatenate(parts) if parts else np.empty(0, dtype='int32')
            array = np.empty((len(faces), 8), dtype='float32')
            if len(faces):
                array[:, 6:] = np.concatenate([g['uvs'] for g in geometries])[faces]
                if opts['flip_v']:
                    array[:, 7] = 1 - array[:, 7]
            cache = self._surface_cache = (signature, faces, array, ranges)
        _, faces, array, ranges = cache
        if len(faces):
            array[:, :3] = np.concatenate([g['vertices'] for g in geometries])[faces]
            smooth, strength = opts['smooth'], float(opts['smooth_strength'])
            if smooth:
                array[:, 3:6] = np.concatenate([g['normals'] for g in geometries])[faces]
            if not smooth or strength < 1:
                flat = np.repeat(np.concatenate([g['face_normals'] for g in geometries]), 3, axis=0)
                array[:, 3:6] = unit_vectors(flat * (1 - strength) + array[:, 3:6] * strength) if smooth else flat
        self._upload('surfaces', array)
        self._surfaces = ranges                 # (first vertex, vertex count, texture label)
        if geometries and (opts['wireframe'] or opts['edges']):
            self._upload('edges', np.concatenate([g['vertices'][g['edges']].reshape(-1, 3) for g in geometries
                                                  if len(g['edges'])] or [np.empty((0, 3), 'float32')]))
        else:
            self._buffers.pop('edges', None)

    def _ensure_texture(self, label):
        from koctool.ui.texture_display import display_rgba
        gl = self._gl
        image, ps2 = self.binding.images[label]
        # The picture itself is kept (and compared by identity), not its id: a new picture may be given the id
        # of the freed old one, and the old texture was then kept (a texture changed under the preview did not
        # always show the first time, 2026-10-18).
        signature = (ps2, self.options['ps2_alpha'], self.options['ignore_alpha'])
        current = self._textures.get(label)
        if current and current[1][0] is image and current[1][1:] == signature:
            return
        if current:
            gl.glDeleteTextures([current[0]])
        rgba = display_rgba(image, ignore_ps2=ps2 and not self.options['ps2_alpha'], ignore_all=self.options['ignore_alpha'])
        limit = int(gl.glGetIntegerv(gl.GL_MAX_TEXTURE_SIZE))
        if rgba.width > limit or rgba.height > limit:
            rgba.thumbnail((limit, limit))
        texture = int(gl.glGenTextures(1))
        gl.glBindTexture(gl.GL_TEXTURE_2D, texture)
        gl.glPixelStorei(gl.GL_UNPACK_ALIGNMENT, 1)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MIN_FILTER, gl.GL_LINEAR)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_MAG_FILTER, gl.GL_NEAREST)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_S, gl.GL_REPEAT)
        gl.glTexParameteri(gl.GL_TEXTURE_2D, gl.GL_TEXTURE_WRAP_T, gl.GL_REPEAT)
        gl.glTexImage2D(gl.GL_TEXTURE_2D, 0, gl.GL_RGBA, rgba.width, rgba.height, 0, gl.GL_RGBA,
                        gl.GL_UNSIGNED_BYTE, rgba.tobytes())
        gl.glBindTexture(gl.GL_TEXTURE_2D, 0)
        self._textures[label] = (texture, (image, *signature))

    def _draw_buffer(self, name, mode, lit=False, textured=False):
        gl = self._gl
        if name not in self._buffers:
            return
        buffer, count = self._buffers[name]
        if not count:
            return
        gl.glBindBuffer(gl.GL_ARRAY_BUFFER, buffer)
        gl.glEnableClientState(gl.GL_VERTEX_ARRAY)
        try:
            stride = 32 if lit else 12
            gl.glVertexPointer(3, gl.GL_FLOAT, stride, ctypes.c_void_p(0))
            if lit:
                gl.glEnableClientState(gl.GL_NORMAL_ARRAY)
                gl.glNormalPointer(gl.GL_FLOAT, 32, ctypes.c_void_p(12))
            if textured:
                gl.glEnableClientState(gl.GL_TEXTURE_COORD_ARRAY)
                gl.glTexCoordPointer(2, gl.GL_FLOAT, 32, ctypes.c_void_p(24))
            gl.glDrawArrays(mode, 0, count)
        finally:
            gl.glDisableClientState(gl.GL_TEXTURE_COORD_ARRAY)
            gl.glDisableClientState(gl.GL_NORMAL_ARRAY)
            gl.glDisableClientState(gl.GL_VERTEX_ARRAY)
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, 0)

    BACKGROUND_TOP, BACKGROUND_BOTTOM = QColor('#80858d'), QColor('#5c6067')   # neutral grey in both themes

    def _background(self):
        gl = self._gl
        top, bottom = self.BACKGROUND_TOP, self.BACKGROUND_BOTTOM
        gl.glMatrixMode(gl.GL_PROJECTION)
        gl.glLoadIdentity()
        gl.glMatrixMode(gl.GL_MODELVIEW)
        gl.glLoadIdentity()
        gl.glDisable(gl.GL_DEPTH_TEST)
        gl.glDisable(gl.GL_LIGHTING)
        gl.glBegin(gl.GL_QUADS)
        gl.glColor3f(bottom.redF(), bottom.greenF(), bottom.blueF())
        gl.glVertex2f(-1, -1)
        gl.glVertex2f(1, -1)
        gl.glColor3f(top.redF(), top.greenF(), top.blueF())
        gl.glVertex2f(1, 1)
        gl.glVertex2f(-1, 1)
        gl.glEnd()
        gl.glEnable(gl.GL_DEPTH_TEST)

    def _grid(self):
        gl = self._gl
        color = QColor('#000000')     # black floor grid on the grey stage
        extent = self.radius * 1.6
        step = extent / 8
        y = self.floor
        cx, cz = float(self.center[0]), float(self.center[2])
        # The grid must not inherit texture, lighting or material state from the
        # previous frame's surfaces (that tinted it with texel colours).
        gl.glPushAttrib(gl.GL_ENABLE_BIT | gl.GL_CURRENT_BIT | gl.GL_LINE_BIT | gl.GL_TEXTURE_BIT)
        try:
            for capability in (gl.GL_TEXTURE_2D, gl.GL_LIGHTING, gl.GL_COLOR_MATERIAL, gl.GL_ALPHA_TEST):
                gl.glDisable(capability)
            gl.glBindTexture(gl.GL_TEXTURE_2D, 0)
            gl.glLineWidth(1.0)
            gl.glBegin(gl.GL_LINES)
            for i in range(-8, 9):
                alpha = 0.75 if i == 0 else 0.45
                gl.glColor4f(color.redF(), color.greenF(), color.blueF(), alpha)
                gl.glVertex3f(cx + i * step, y, cz - extent)
                gl.glVertex3f(cx + i * step, y, cz + extent)
                gl.glVertex3f(cx - extent, y, cz + i * step)
                gl.glVertex3f(cx + extent, y, cz + i * step)
            gl.glEnd()
        finally:
            gl.glPopAttrib()

    CORNER_RADIUS = 8        # the frames' inner radius: every 3D view has rounded corners

    def paintGL(self):
        try:
            self._paint_scene()
        finally:
            self._corners()

    def _corner_colour(self):
        """What is behind the view: a frame's surface, else the window."""
        t = theme.tokens()
        widget = self.parentWidget()
        while widget is not None:
            if widget.property('card'):
                return QColor(t.surface)
            widget = widget.parentWidget()
        return QColor(t.window)

    def _corners(self):
        """Round the view: the four areas outside a rounded rectangle are painted in the colour behind the
        view (multisampled, so the curve is smooth)."""
        gl = self._gl
        width, height = float(max(1, self.width())), float(max(1, self.height()))
        r = min(float(self.CORNER_RADIUS), width / 2, height / 2)
        colour = self._corner_colour()
        gl.glPushAttrib(gl.GL_ENABLE_BIT | gl.GL_CURRENT_BIT)
        try:
            for capability in (gl.GL_DEPTH_TEST, gl.GL_LIGHTING, gl.GL_TEXTURE_2D, gl.GL_ALPHA_TEST,
                               gl.GL_COLOR_MATERIAL):
                gl.glDisable(capability)
            gl.glMatrixMode(gl.GL_PROJECTION)
            gl.glLoadIdentity()
            gl.glOrtho(0, width, height, 0, -1, 1)
            gl.glMatrixMode(gl.GL_MODELVIEW)
            gl.glLoadIdentity()
            gl.glColor4f(colour.redF(), colour.greenF(), colour.blueF(), 1.0)
            # (corner, arc centre, start angle) with y pointing down; each fan fills corner → arc.
            for (x, y), (cx, cy), start in (((0, 0), (r, r), 180), ((width, 0), (width - r, r), 270),
                                            ((width, height), (width - r, height - r), 0),
                                            ((0, height), (r, height - r), 90)):
                gl.glBegin(gl.GL_TRIANGLE_FAN)
                gl.glVertex2f(x, y)
                for step in range(13):
                    angle = math.radians(start + 90 * step / 12)
                    gl.glVertex2f(cx + r * math.cos(angle), cy + r * math.sin(angle))
                gl.glEnd()
        finally:
            gl.glPopAttrib()

    def _paint_scene(self):
        gl = self._gl
        gl.glClearColor(0, 0, 0, 1)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT | gl.GL_DEPTH_BUFFER_BIT)
        self._background()
        if not self.scene:
            return
        if self._dirty:
            self._rebuild()
        elif getattr(self, '_pending_frame', False):
            self._upload_dynamic()
        self._pending_frame = False
        for label in {label for _, _, label in self._surfaces if label}:
            self._ensure_texture(label)
        width, height = max(1, self.width()), max(1, self.height())
        near = max(self.radius * 0.005, 0.0005)
        far = self.distance + self.radius * 20
        gl.glMatrixMode(gl.GL_PROJECTION)
        gl.glLoadMatrixf(_perspective(self.FOV, width / height, near, far).T)
        gl.glMatrixMode(gl.GL_MODELVIEW)
        gl.glLoadIdentity()
        # Headlight in eye space, slightly above and to the left.
        ambient = float(self.options['ambient'])
        gl.glLightfv(gl.GL_LIGHT0, gl.GL_POSITION, (-0.35, 0.55, 1.0, 0.0))
        gl.glLightfv(gl.GL_LIGHT0, gl.GL_DIFFUSE, (0.82, 0.82, 0.82, 1.0))
        gl.glLightfv(gl.GL_LIGHT0, gl.GL_SPECULAR, (0.0, 0.0, 0.0, 1.0))
        gl.glLightModelfv(gl.GL_LIGHT_MODEL_AMBIENT, (ambient, ambient, ambient, 1.0))
        view = (_translation(self.pan[0], self.pan[1], -self.distance) @ _rotation('x', self.rot_x)
                @ _rotation('y', self.rot_y) @ _translation(*(-self.center)))
        gl.glLoadMatrixf(view.T)
        if self.options['grid']:
            self._grid()
        gl.glEnable(gl.GL_LIGHTING)
        gl.glEnable(gl.GL_LIGHT0)
        gl.glEnable(gl.GL_COLOR_MATERIAL)
        gl.glColorMaterial(gl.GL_FRONT_AND_BACK, gl.GL_AMBIENT_AND_DIFFUSE)
        if not self.options['wireframe'] and self._buffers.get('surfaces', (0, 0))[1]:
            gl.glEnable(gl.GL_POLYGON_OFFSET_FILL)
            gl.glPolygonOffset(1.0, 1.0)
            # One buffer for every surface; a draw call per texture range.
            gl.glBindBuffer(gl.GL_ARRAY_BUFFER, self._buffers['surfaces'][0])
            gl.glEnableClientState(gl.GL_VERTEX_ARRAY)
            gl.glEnableClientState(gl.GL_NORMAL_ARRAY)
            gl.glEnableClientState(gl.GL_TEXTURE_COORD_ARRAY)
            gl.glVertexPointer(3, gl.GL_FLOAT, 32, ctypes.c_void_p(0))
            gl.glNormalPointer(gl.GL_FLOAT, 32, ctypes.c_void_p(12))
            gl.glTexCoordPointer(2, gl.GL_FLOAT, 32, ctypes.c_void_p(24))
            try:
                for start, count, label in self._surfaces:
                    if not count:
                        continue
                    texture = self._textures.get(label) if label else None
                    if texture:
                        gl.glEnable(gl.GL_TEXTURE_2D)
                        gl.glEnable(gl.GL_ALPHA_TEST)
                        gl.glAlphaFunc(gl.GL_GREATER, 0.01)
                        gl.glBindTexture(gl.GL_TEXTURE_2D, texture[0])
                        gl.glTexEnvi(gl.GL_TEXTURE_ENV, gl.GL_TEXTURE_ENV_MODE, gl.GL_MODULATE)
                        gl.glColor4f(1, 1, 1, 1)
                    else:
                        gl.glColor4f(0.74, 0.75, 0.78, 1)
                    gl.glDrawArrays(gl.GL_TRIANGLES, start, count)
                    if texture:
                        gl.glDisable(gl.GL_TEXTURE_2D)
                        gl.glDisable(gl.GL_ALPHA_TEST)
            finally:
                gl.glDisableClientState(gl.GL_TEXTURE_COORD_ARRAY)
                gl.glDisableClientState(gl.GL_NORMAL_ARRAY)
                gl.glDisableClientState(gl.GL_VERTEX_ARRAY)
                gl.glBindBuffer(gl.GL_ARRAY_BUFFER, 0)
            gl.glBindTexture(gl.GL_TEXTURE_2D, 0)
            gl.glDisable(gl.GL_POLYGON_OFFSET_FILL)
        gl.glDisable(gl.GL_LIGHTING)
        if self.options['wireframe'] or self.options['edges']:
            accent = QColor(theme.tokens().accent)
            if self.options['wireframe']:
                gl.glColor4f(accent.redF(), accent.greenF(), accent.blueF(), 0.95)
            else:
                gl.glColor4f(0.0, 0.0, 0.0, 0.45)
            gl.glLineWidth(1.0)
            self._draw_buffer('edges', gl.GL_LINES)

    # -------------------------------------------------------------- interaction
    def mousePressEvent(self, event):
        self._drag = (event.button(), QPointF(event.position()))
        self.setFocus()

    def mouseMoveEvent(self, event):
        if not self._drag:
            return
        button, last = self._drag
        position = QPointF(event.position())
        dx, dy = position.x() - last.x(), position.y() - last.y()
        self._untouched = False
        if button == Qt.MouseButton.LeftButton:
            self.rot_y += dx * 0.45
            self.rot_x = max(-89.0, min(89.0, self.rot_x + dy * 0.45))
        else:
            scale = self.distance * math.tan(math.radians(self.FOV) / 2) * 2 / max(1, self.height())
            self.pan[0] += dx * scale
            self.pan[1] -= dy * scale
        self._drag = (button, position)
        self.update()

    def mouseReleaseEvent(self, event):
        self._drag = None

    def mouseDoubleClickEvent(self, event):
        self.reset_camera()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        self.distance = max(self.radius * 0.05, self.distance * (0.88 ** steps))
        self._untouched = False
        self.update()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_R:
            self.reset_camera()
        elif key == Qt.Key.Key_W:
            self.set_option('wireframe', not self.options['wireframe'])
        elif key == Qt.Key.Key_T:
            self.set_option('textures', not self.options['textures'])
        elif key == Qt.Key.Key_G:
            self.set_option('grid', not self.options['grid'])
        else:
            super().keyPressEvent(event)

    def zoom(self, factor):
        self.distance = max(self.radius * 0.05, self.distance / factor)
        self._untouched = False
        self.update()

    def dispose(self):
        if self._gl is not None and self.context() is not None:
            self.makeCurrent()
            try:
                self._release()
            finally:
                self.doneCurrent()


class ModelPanel:
    """Toolbar helpers so every page offers the same viewport controls."""

    @staticmethod
    def toolbar(view, parent=None, *, extra=(), compact=False):
        """Reset camera and zoom, then Textures, Wireframe, Edges, PS2 alpha and the floor grid as icon toggles: the
        one row of controls under every 3D view of a file or a part (Files, Models, Edit Mode Parts, Arenas; the user,
        2026-10-19: "Make the buttons in image 4 match the ones in image 3 under the viewer", then "Bring back
        Wireframe and Floor as icon buttons"). ``compact`` is accepted for older callers: the row is the same."""
        from PyQt6.QtWidgets import QHBoxLayout, QWidget
        from koctool.qt.widgets import tool_button
        bar = QWidget(parent)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(tool_button('focus', 'Reset camera (R or double-click the view)', view.reset_camera))
        layout.addWidget(tool_button('zoom-in', 'Zoom in', lambda: view.zoom(1.25)))
        layout.addWidget(tool_button('zoom-out', 'Zoom out', lambda: view.zoom(0.8)))
        layout.addSpacing(6)
        boxes = {}
        for key, icon, tip in (('textures', 'image', 'Show textures (T)'),
                               ('wireframe', 'wireframe', 'Wireframe only (W)'),
                               ('edges', 'grid', 'Draw triangle edges over the surface'),
                               ('ps2_alpha', 'layers', 'Use the raw PS2 alpha channel (0x80 = opaque)'),
                               ('grid', 'floor', 'Show the floor grid (G)')):
            box = boxes[key] = tool_button(icon, tip, checkable=True)
            box.setChecked(bool(view.options[key]))
            box.toggled.connect(lambda on, k=key: view.set_option(k, on))
            layout.addWidget(box)

        def follow(name, value):                    # (the view's keys W / T / G toggle them too)
            box = boxes.get(name)
            if box is not None and box.isChecked() != bool(value):
                box.blockSignals(True)
                box.setChecked(bool(value))
                box.blockSignals(False)
        view.option_changed.connect(follow)
        layout.addStretch(1)
        for widget in extra:
            layout.addWidget(widget)
        return bar
