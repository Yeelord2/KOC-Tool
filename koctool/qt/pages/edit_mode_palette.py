"""Native palette chips: a colour grid and a separate shade row, as in the game's edit menu."""
import struct

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QToolButton

from koctool.qt import theme


def hsv_rgb(h, s, v):
    from koctool.model.edit_palettes import hsv_rgb as native
    return native(h, s, v)


def palette_dimensions(assets, kind):
    return (10, 1) if kind == 'opacity' else assets.palette_engine.dimensions(kind)


def chip_rgb(assets, kind, value, base=False):
    """The swatch colour the game's menu draws for ``value`` (colour | shade << 8)."""
    engine = assets.palette_engine
    colour = value & 255
    if engine.modern:
        if kind == 'eyes':
            return struct.unpack_from('<3i', assets.text.read(1450), (47 + colour) * 44 + 4)
        # EE 15995C–159A50 draws main chips through the shade HSV tables (shade 6).
        if base:
            value = colour | (6 << 8)
        if kind == 'skin':
            return tuple(engine.ramp('skin', value)[256:259])
        h, s, v, _ = engine.delta(kind, value)
        if kind == 'fabric':
            s += 50
            v += 150
        else:
            # EE 159530: hair's nine base offsets are selected by a jump table.
            target = struct.unpack_from('<I', engine.exe, 0x2AB280 + colour * 4)[0]
            if target == 0x159558:
                s += 30
                v += 30
            elif target == 0x159570:
                s += 150
                v += 140
            elif target == 0x159590:
                h += 24
                s += 120
                v += 120
            elif target == 0x1595A8:
                h += 16
                s += 120
                v += 120
        return hsv_rgb(h, s, v)
    # Red/Green store complete CLUTs instead of II's HSV chip table.
    ramp = engine.ramp(kind, value)
    index = {'skin': 64, 'hair': 16, 'fabric': 16, 'eyes': 32}[kind]
    return tuple(ramp[index * 4:index * 4 + 3])


def qcolour(rgb):
    return QColor(*(max(0, min(255, int(c))) for c in rgb[:3]))


class Swatch(QToolButton):
    """A small square colour button."""

    def __init__(self, rgb=(0, 0, 0), size=22, parent=None):
        super().__init__(parent)
        self.rgb = rgb
        self.selected = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet('QToolButton { border: none; background: transparent; padding: 0; }')

    def set_rgb(self, rgb):
        self.rgb = rgb
        self.update()

    def set_selected(self, selected):
        self.selected = selected
        self.update()

    def paintEvent(self, event):
        t = theme.tokens()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        painter.setPen(QPen(QColor(t.accent if self.selected else t.border_strong), 2 if self.selected else 1))
        painter.setBrush(qcolour(self.rgb) if self.isEnabled() else QColor(t.surface_alt))
        painter.drawRoundedRect(rect, 4, 4)
        painter.end()


class PaletteChip(Swatch):
    """Shows a default colour; clicking opens the native colour/shade picker.

    ``command(value, action)`` receives 'begin' (return False to refuse), 'preview',
    'accept', 'restore' and 'cancel' — the legacy PaletteChip protocol.
    """

    def __init__(self, assets, kind, title, value, command, *, default=None, default_label='Restore original',
                 default_action='restore', parent=None):
        super().__init__(chip_rgb(assets, kind, value), 24, parent)
        self.assets, self.kind, self.title_text, self.command = assets, kind, title, command
        self.default, self.default_label, self.default_action = default, default_label, default_action
        self.value = value
        self.setToolTip(f'{title}: colour {value & 255:02X}, shade {value >> 8:02X}. Click to choose.')
        self.clicked.connect(self.open)

    def set_value(self, value):
        self.value = value
        try:
            self.set_rgb(chip_rgb(self.assets, self.kind, value))
        except Exception:
            pass
        self.setToolTip(f'{self.title_text}: colour {value & 255:02X}, shade {value >> 8:02X}. Click to choose.')

    def open(self):
        """The colour window every swatch opens (porter_views.palette_window: Wrestler / Referee Edit's — the user,
        2026-10-28: "I WANT THE ONE IN IMAGE 1 TO BE USED FOR ALL SWATCH WINDOWS")."""
        from koctool.qt.pages.porter_views import palette_window
        if self.command(self.value, 'begin') is False:
            return
        dialog = palette_window(self.window(), self.assets, self.kind, self.title_text, self.value,
                                preview=lambda v: self.command(v, 'preview'), default=self.default)
        if dialog.exec():
            self.set_value(dialog.pending)
            self.command(dialog.pending, self.default_action if dialog.use_default else 'accept')
        else:
            self.command(self.value, 'cancel')


def colour_swatch(assets, kind, value, title):
    """A read-only swatch (heads use their own default colours)."""
    try:
        rgb = chip_rgb(assets, kind, value)
    except Exception:
        rgb = (0, 0, 0)
    swatch = Swatch(rgb, 22)
    swatch.setEnabled(True)
    swatch.setToolTip(title)
    swatch.setCursor(Qt.CursorShape.ArrowCursor)
    return swatch
