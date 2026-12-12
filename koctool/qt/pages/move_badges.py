"""Move badges styled from the game's own artwork.

KOC II KC2FIRE.000 file 05C4 holds the controller buttons (the 魂 Spirit button is taken from it;
R1 / R2 / L1 / L2 and the face buttons keep the app's own style); file 068F holds the move badges
(必 finisher, 得1-得4 special skills, 声1 / 声2 voices) and 068E the bars of the Moves screen's
攻撃属性 (Attack Type) box. The badge text is transcribed from that
artwork. The colours are sampled from the project's own copies of the two textures, so a replaced
texture is followed; the stock colours are used until they load, when they cannot be read, and for
Red / Green.
"""
from collections import Counter

from PyQt6.QtCore import QObject, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QAbstractButton, QSizePolicy, QWidget

from koctool.qt import theme

BUTTONS_FILE, ATTACK_FILE, BADGES_FILE = 0x05C4, 0x068E, 0x068F
SIZES = {BUTTONS_FILE: (128, 128), ATTACK_FILE: (256, 128), BADGES_FILE: (512, 512)}

# key: (texture, regions (x0, y0, x1, y1, inclusive), stock body, stock text)
SOURCES = {
    'spirit': (BUTTONS_FILE, ((97, 5, 118, 21),), '#a6051f', '#ffffff'),
    'finisher': (BADGES_FILE, ((82, 258, 107, 279),), '#821820', '#ffffff'),
    'skill': (BADGES_FILE, ((82, 282, 107, 302), (114, 282, 139, 302), (146, 282, 171, 302), (178, 282, 203, 302)),
              '#597e95', '#ffffff'),
    'voice': (BADGES_FILE, ((82, 306, 107, 326), (82, 330, 107, 350)), '#266202', '#ffffff'),
    # The Moves screen's 攻撃属性 (Attack Type) box: header bar, caption tab, value bar, rating cell.
    'attack_header': (ATTACK_FILE, ((80, 4, 230, 18),), '#1d5847', '#ffffff'),
    'attack_label': (ATTACK_FILE, ((70, 33, 118, 46), (70, 61, 118, 74)), '#904c14', '#ffffff'),
    'attack_value': (ATTACK_FILE, ((130, 33, 210, 46), (130, 61, 210, 74), (80, 89, 210, 102)), '#154643', '#ffffff'),
    'attack_rating': (ATTACK_FILE, ((222, 33, 246, 46), (222, 61, 246, 74), (222, 89, 246, 102)), '#5d1004',
                      '#ffffff'),
}

# Text on the artwork: (English, the word it abbreviates).
SPIRIT = '魂'
ENGLISH = {
    '魂': ('Spirit button', 'tamashii'),
    '必': ('Finisher', '必殺技, hissatsu-waza'),
    '得': ('Special Skill', '得意技, tokui-waza'),
    '声': ('Voice', 'koe'),
}


def english(glyph, suffix=''):
    """'Special Skill 1 (得1: 得意技, tokui-waza)'."""
    name, word = ENGLISH[glyph]
    return f'{name}{" " + suffix if suffix else ""} ({glyph}{suffix}: {word})'


# The game draws the Attack Type bars about 1.4× brighter than their texels (the badges are stored as
# shown), so the bars are brightened to match the badges and the game's own screen.
GAIN = {'attack_header': 140, 'attack_label': 140, 'attack_value': 140, 'attack_rating': 140}


def _shown(key, colour):
    return colour.lighter(GAIN[key]) if key in GAIN else colour


def _stock():
    return {key: (_shown(key, QColor(body)), QColor(text)) for key, (_, _, body, text) in SOURCES.items()}


_colours = _stock()
_signature = None
generation = 0            # bumped whenever the colours change (pixmap caches key on it)


class _Signals(QObject):
    changed = pyqtSignal()


signals = _Signals()


def colours(key):
    """(body, text) QColors for ``key``."""
    return _colours[key]


def ink(colour, dark):
    """Text in a badge colour over the app's light tint of it: the colour itself, or in the dark theme a version
    light enough to read on the dark surface."""
    if not dark:
        return QColor(colour)
    shown = QColor(colour).lighter(150)
    if shown.lightnessF() < 0.6:
        shown = QColor.fromHslF(max(0.0, shown.hslHueF()), shown.hslSaturationF(), 0.6)
    return shown


# ------------------------------------------------------------------ sampling
def _sample(image, regions):
    """(body, text) RGB: the commonest saturated colour (the badge body) and the commonest near-white (its text)."""
    pixels = []
    for x0, y0, x1, y1 in regions:
        crop = image.crop((x0, y0, x1 + 1, y1 + 1))
        pixels.extend(p[:3] for p in crop.getdata() if p[3] >= 0x30)       # PS2 alpha: 0x80 is opaque
    if len(pixels) < 16:
        return None

    def luma(c):
        return 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2]

    def saturation(c):
        return (max(c) - min(c)) / max(c) if max(c) else 0.0

    def mode(group):
        return Counter(group).most_common(1)[0][0]
    body = [c for c in pixels if saturation(c) >= 0.35 and max(c) >= 64]     # 魂 / 必 red, 得 blue, 声 green
    if len(body) < len(pixels) // 10:
        return None
    bright = [c for c in pixels if luma(c) >= 200 and saturation(c) < 0.25]
    return mode(body), mode(bright) if bright else (255, 255, 255)


def sample_textures(iso, edits, files):
    """{key: ((r, g, b) body, text)} sampled from the project's KC2FIRE.000 textures."""
    from koctool.archive.catalog import classify
    from koctool.model.wrestler_audio import read_archive_entries
    from koctool.viewers.ArchivePreview import decode_pictures
    images = {}
    ids = tuple(SIZES)
    for file_id, payload in zip(ids, read_archive_entries(iso, 'KC2FIRE.000', ids, edits, files)):
        payload = bytes(payload)
        try:
            pictures = decode_pictures(payload, classify(payload, alignment=128))
        except Exception:                     # a replaced entry that is no longer a picture
            continue
        if pictures:
            image = pictures[0]['pil_image'].convert('RGBA')
            if image.size == SIZES[file_id]:          # the regions only make sense on the original layout
                images[file_id] = image
    result = {}
    for key, (file_id, regions, _, _) in SOURCES.items():
        if file_id in images:
            sampled = _sample(images[file_id], regions)
            if sampled:
                result[key] = sampled
    return result


def _texture_signature(model):
    edit = (getattr(model, 'edits', None) or {}).get('/DATA/KC2FIRE.000')
    replaced = tuple(id(edit.replacements.get(i)) for i in SIZES) if edit else ()
    return id(model), replaced


def load(model, modern):
    """Sample the badge colours for ``model`` in the background (KOC II only); emits signals.changed."""
    global _signature
    if model is None:
        return
    signature = _texture_signature(model) if modern else None
    if signature == _signature:
        return
    _signature = signature
    if not modern:
        _apply({})
        return
    from koctool.qt.tasks import run_task
    args = (model.iso, model.edits, model.files)

    def done(result):
        if _signature == signature:
            _apply(result)

    def failed(exc):
        if _signature == signature:
            _apply({})
    run_task(lambda context: sample_textures(*args), done=done, failed=failed)


def _apply(sampled):
    global _colours, generation
    colours_ = _stock()
    for key, (body, text) in sampled.items():
        colours_[key] = (_shown(key, QColor(*body)), QColor(*text))
    if {k: tuple(c.name() for c in v) for k, v in colours_.items()} == \
            {k: tuple(c.name() for c in v) for k, v in _colours.items()}:
        return
    _colours = colours_
    generation += 1
    signals.changed.emit()


# ------------------------------------------------------------------ painting
def badge_font(pixels, *, japanese=True):
    font = QFont()
    font.setFamilies(['Yu Gothic UI', 'Yu Gothic', 'Meiryo', theme.JAPANESE_FONT] if japanese else [theme.UI_FONT])
    font.setPixelSize(max(6, int(round(pixels))))
    font.setWeight(QFont.Weight.Bold)
    # Greyscale antialiasing: subpixel (coloured) fringes show on cached transparent pixmaps.
    font.setStyleStrategy(QFont.StyleStrategy.PreferAntialias | QFont.StyleStrategy.NoSubpixelAntialias)
    return font


def draw_centred(painter, rect, parts, colour):
    """Draw [(text, font)] side by side on one baseline, centred on the ink (not the font box) so the
    glyphs sit in the middle of the badge."""
    rect = QRectF(rect)
    x = 0.0
    ink = None
    placed = []
    for text, font in parts:
        metrics = QFontMetricsF(font)
        box = metrics.tightBoundingRect(text).translated(x, 0)
        ink = box if ink is None else ink.united(box)
        placed.append((x, text, font))
        x += metrics.horizontalAdvance(text)
    if ink is None:
        return
    offset = rect.center() - ink.center()
    painter.save()
    painter.setPen(colour)
    for x, text, font in placed:
        painter.setFont(font)
        painter.drawText(QPointF(offset.x() + x, offset.y()), text)
    painter.restore()


def outline_for(body):
    """A darker edge for a coloured badge; the theme's strong border for a black one (so it shows in dark mode)."""
    if body.lightness() < 40:
        return QColor(theme.tokens().border_strong)
    return body.darker(150)


def paint_badge(painter, rect, key, text, suffix='', *, radius=4.0, hover=False):
    """A rounded game badge: body / text colours from the artwork, text centred."""
    body, ink = colours(key)
    rect = QRectF(rect)
    painter.setPen(QPen(outline_for(body), 1.0))
    painter.setBrush(body.lighter(118) if hover else body)
    painter.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
    height = rect.height()
    parts = [(text, badge_font(height * 0.72, japanese=not text.isascii()))]
    if suffix:
        parts.append((suffix, badge_font(height * 0.52, japanese=False)))
    draw_centred(painter, rect, parts, ink)


# ------------------------------------------------------------------ widgets
class BadgeLabel(QWidget):
    """A badge that only shows a value (the Finisher / Skills summary)."""

    def __init__(self, kind, value, parent=None, *, size=(34, 20)):
        super().__init__(parent)
        self.kind, self.value = kind, value
        self.setFixedSize(*size)
        badge = badge_for(kind, value)
        if badge is not None:
            self.setToolTip(english(*badge[1:]))
        signals.changed.connect(self.update)
        theme.signals.changed.connect(self._theme_changed)

    def _theme_changed(self, *_):
        self.update()

    def paintEvent(self, event):
        badge = badge_for(self.kind, self.value)
        if badge is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_badge(p, QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), *badge)
        p.end()


SKILL_BADGES = {1: ('finisher', '必', ''), 2: ('skill', '得', '1'), 3: ('skill', '得', '2'), 4: ('skill', '得', '3'),
                5: ('skill', '得', '4')}


def badge_for(kind, value):
    """(colour key, text, suffix) for a Skill / Voice value, or None for 'none'."""
    value = int(value or 0)
    if not value:
        return None
    if kind == 'skill':
        return SKILL_BADGES.get(value, ('skill', '得', str(value)))
    return 'voice', '声', str(value)


def badge_tooltip(kind, value):
    badge = badge_for(kind, value)
    if badge is None:
        text = 'No finisher or special skill' if kind == 'skill' else 'No voice'
    else:
        text = english(*badge[1:])
    return text + '\nClick for the next, right-click for the previous, or scroll.'


class CycleBadge(QAbstractButton):
    """A Skill or Voice badge that steps through its values: click for the next, right-click for the
    previous, or scroll. The owner decides the new value (step_requested)."""
    step_requested = pyqtSignal(int)

    WIDTH, HEIGHT = 42, 24

    def __init__(self, kind, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.value = 0
        self._wheel = 0
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.clicked.connect(lambda: self.step_requested.emit(1))
        signals.changed.connect(self.update)
        theme.signals.changed.connect(self._theme_changed)
        self.setToolTip(badge_tooltip(kind, 0))

    def _theme_changed(self, *_):
        self.update()

    def set_value(self, value, note=None):
        """``note`` (e.g. why the badge is disabled) is added to the tooltip."""
        value = int(value or 0)
        tip = badge_tooltip(self.kind, value) + (f'\n{note}' if note else '')
        if tip != self.toolTip():
            self.setToolTip(tip)
        if value != self.value:
            self.value = value
            self.update()

    def sizeHint(self):
        return QSize(self.WIDTH, self.HEIGHT)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            if self.isEnabled():
                self.step_requested.emit(-1)
            event.accept()
            return
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        if not self.isEnabled():
            event.ignore()
            return
        self._wheel += event.angleDelta().y()
        while abs(self._wheel) >= 120:
            step = -1 if self._wheel > 0 else 1
            self._wheel += 120 * step
            self.step_requested.emit(step)
        event.accept()

    def paintEvent(self, event):
        t = theme.tokens()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            p.setOpacity(0.35)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.isEnabled() and self.underMouse()
        badge = badge_for(self.kind, self.value)
        if badge is None:
            pen = QPen(QColor(t.border_strong if hover else t.border), 1.0, Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(QColor(t.hover) if hover else Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 4, 4)
            p.setPen(QPen(QColor(t.text_faint), 1.4))
            centre = rect.center()
            p.drawLine(QPointF(centre.x() - 4, centre.y()), QPointF(centre.x() + 4, centre.y()))
        else:
            paint_badge(p, rect, *badge, hover=hover)
        p.end()
