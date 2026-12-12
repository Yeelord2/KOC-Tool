"""Design tokens, palette and stylesheet for the Qt interface.

Every colour used by custom-painted widgets comes from ``tokens()`` so that a
theme switch only needs ``apply_theme`` followed by a repaint.
"""
from dataclasses import dataclass, fields

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPalette
from PyQt6.QtWidgets import QApplication


@dataclass(frozen=True)
class Tokens:
    name: str
    window: str
    sidebar: str
    surface: str
    surface_alt: str
    hover: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_text: str
    accent_soft: str
    success: str
    warning: str
    danger: str
    info: str
    changed: str
    changed_mark: str    # the edited yellow at full strength (dots, the Edited badge's border)
    applied: str
    hidden: str
    viewport: str
    checker_a: str
    checker_b: str
    create: str          # create / add buttons
    create_hover: str
    delete: str          # delete / remove buttons
    delete_hover: str
    game_koc2: str       # per-game identity colours
    game_green: str
    game_red: str
    gold: str            # 'Unlockable' availability
    orange: str          # things to notice that are not a fault: unused texture sets

    def color(self, name, alpha=None):
        value = QColor(getattr(self, name))
        if alpha is not None:
            value.setAlphaF(alpha)
        return value


DARK = Tokens(
    name='dark',
    window='#121419', sidebar='#0c0e12', surface='#181b21', surface_alt='#1e2229', hover='#252a33',
    border='#2a2f39', border_strong='#3a414d',
    text='#e8eaef', text_muted='#a0a8b6', text_faint='#6c7483',
    accent='#3b82f6', accent_hover='#5b9bff', accent_pressed='#2f6bd8', accent_text='#ffffff',
    accent_soft='#17284a',
    success='#3fb950', warning='#d8a031', danger='#f2555a', info='#58a6ff',
    changed='#3b3214', changed_mark='#facc15', applied='#173322', hidden='#3a2614',
    viewport='#0f1115', checker_a='#2a2d33', checker_b='#1f2227',
    create='#238636', create_hover='#2ea043', delete='#c93c37', delete_hover='#e5534b',
    game_koc2='#4f8cff', game_green='#3fb950', game_red='#ef4444', gold='#e3b341', orange='#f0883e',
)

LIGHT = Tokens(
    name='light',
    window='#f5f6f8', sidebar='#eceef2', surface='#ffffff', surface_alt='#f3f4f7', hover='#e9ebf0',
    border='#dfe2e8', border_strong='#c6cbd4',
    text='#151821', text_muted='#4f5868', text_faint='#8a92a0',
    accent='#2563eb', accent_hover='#3b76f0', accent_pressed='#1d4fd0', accent_text='#ffffff',
    accent_soft='#dbe7ff',
    success='#1f883d', warning='#9a6700', danger='#cf222e', info='#0969da',
    changed='#fff4c2', changed_mark='#eab308', applied='#d7f5dd', hidden='#ffe4c4',
    viewport='#e6e8ec', checker_a='#ffffff', checker_b='#e3e5e9',
    create='#1f883d', create_hover='#2a9d4a', delete='#cf222e', delete_hover='#e0353f',
    game_koc2='#2563eb', game_green='#1f9d4c', game_red='#dc2626', gold='#b7791f', orange='#bc4c00',
)


GAME_ORDER = ('SLPM_651.76', 'SLPM_652.06', 'SLPM_656.02')     # Red, Green, II
GAME_SHORT = {'SLPM_651.76': 'KOC Red', 'SLPM_652.06': 'KOC Green', 'SLPM_656.02': 'KOC II'}


def game_colour(serial):
    """Identity colour of a game: Red is red, Green is green, KOC II is blue."""
    t = _current
    return {'SLPM_651.76': t.game_red, 'SLPM_652.06': t.game_green, 'SLPM_656.02': t.game_koc2}.get(serial, t.accent)

THEMES = {'dark': DARK, 'light': LIGHT}
_current = DARK

UI_FONT = 'Segoe UI'
MONO_FONT = 'Cascadia Mono'
JAPANESE_FONT = 'MS Gothic'
# Explicit fallbacks so every kanji/kana in the game data has a glyph.
UI_FAMILIES = ['Segoe UI', 'Yu Gothic UI', 'Meiryo UI', 'MS UI Gothic', 'MS Gothic']
MONO_FAMILIES = ['Cascadia Mono', 'Consolas', 'MS Gothic', 'Yu Gothic', 'Meiryo']
QSS_UI_FAMILY = ', '.join(f"'{name}'" for name in UI_FAMILIES)
QSS_MONO_FAMILY = ', '.join(f"'{name}'" for name in MONO_FAMILIES)


class _ThemeSignals(QObject):
    changed = pyqtSignal(object)


signals = _ThemeSignals()


class _Follower(QObject):
    """Owned by a widget, so the theme connection dies with it (no calls on deleted widgets)."""

    def __init__(self, owner, callback):
        super().__init__(owner)
        self._callback = callback
        signals.changed.connect(self._fire)

    def _fire(self, *_):
        self._callback()


def follow(widget, callback):
    """Run ``callback()`` after every theme change for as long as ``widget`` exists."""
    return _Follower(widget, callback)


def tokens():
    return _current


def mono_font(size=10):
    font = QFont(MONO_FONT, size)
    font.setFamilies(MONO_FAMILIES)
    font.setStyleHint(QFont.StyleHint.Monospace)
    return font


def ui_font(size=10, weight=QFont.Weight.Normal):
    font = QFont(UI_FONT, size)
    font.setFamilies(UI_FAMILIES)
    font.setWeight(weight)
    return font


def _palette(t):
    p = QPalette()
    roles = QPalette.ColorRole
    def put(role, value, disabled=None):
        p.setColor(role, QColor(value))
        if disabled:
            p.setColor(QPalette.ColorGroup.Disabled, role, QColor(disabled))
    put(roles.Window, t.window)
    put(roles.WindowText, t.text, t.text_faint)
    put(roles.Base, t.surface_alt)
    put(roles.AlternateBase, t.surface)
    put(roles.ToolTipBase, t.surface)
    put(roles.ToolTipText, t.text)
    put(roles.PlaceholderText, t.text_faint)
    put(roles.Text, t.text, t.text_faint)
    put(roles.Button, t.surface_alt)
    put(roles.ButtonText, t.text, t.text_faint)
    put(roles.BrightText, '#ffffff')
    put(roles.Highlight, t.accent)
    put(roles.HighlightedText, t.accent_text)
    put(roles.Link, t.info)
    put(roles.Mid, t.border)
    put(roles.Midlight, t.border_strong)
    put(roles.Dark, t.sidebar)
    put(roles.Shadow, '#000000')
    put(roles.Light, t.hover)
    return p


def _assets(t):
    """Small SVG images the stylesheet references (check marks and arrows)."""
    import tempfile
    from pathlib import Path
    folder = Path(tempfile.gettempdir()) / 'koctool_qt_assets' / t.name
    folder.mkdir(parents=True, exist_ok=True)
    stroke = 'fill="none" stroke-linecap="round" stroke-linejoin="round"'
    files = {
        'check.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M3.5 8.5l3 3 6-7" {stroke} stroke="{t.accent_text}" stroke-width="2.2"/></svg>',
        'partial.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4 8h8" {stroke} stroke="{t.accent_text}" stroke-width="2.2"/></svg>',
        'dot.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="3.5" fill="{t.accent_text}"/></svg>',
        'down.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4 6l4 4 4-4" {stroke} stroke="{t.text_muted}" stroke-width="1.8"/></svg>',
        'up.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4 10l4-4 4 4" {stroke} stroke="{t.text_muted}" stroke-width="1.8"/></svg>',
        'right.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M6 4l4 4-4 4" {stroke} stroke="{t.text_faint}" stroke-width="1.8"/></svg>',
        'open.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4 6l4 4 4-4" {stroke} stroke="{t.text_faint}" stroke-width="1.8"/></svg>',
        'close.svg': f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><path d="M4.5 4.5l7 7M11.5 4.5l-7 7" {stroke} stroke="{t.text_muted}" stroke-width="1.6"/></svg>',
    }
    for name, svg in files.items():
        path = folder / name
        if not path.exists() or path.read_text(encoding='utf-8') != svg:
            path.write_text(svg, encoding='utf-8')
    return {name.split('.')[0]: (folder / name).as_posix() for name in files}


# Every badge (Edited, Available / Unlockable / Hidden, the games', counts …) as the Edited badge: its text 8 pt, 1 px
# of padding and a 1 px border above and below, so one height across the app (the user, 2026-10-24: "Make all badge
# heights the same as the "Edited" badge"; "Badge height and text sizes. All across the app"). The availability
# badges painted in lists and beside the tabs (widgets.paint_availability) use these too.
BADGE_POINT = 8.0
BADGE_WEIGHT = QFont.Weight.DemiBold        # (the stylesheet's font-weight: 600)


def badge_font(base=None):
    """The badges' font (``base``'s family, else the UI font)."""
    font = QFont(base) if base is not None else QFont(UI_FONT)
    font.setPointSizeF(BADGE_POINT)
    font.setWeight(BADGE_WEIGHT)
    return font


def badge_text_width(base=None):
    """A pill badge's room for its text: the widest availability word's, so every pill badge is at least as wide as
    Unlockable (the user, 2026-10-24: "Make them all the same size (Same width as Unlockable pill badge)"); a longer
    text widens its own."""
    from PyQt6.QtGui import QFontMetrics
    return QFontMetrics(badge_font(base)).horizontalAdvance('Unlockable') + 1


def badge_width(base=None):
    """A pill badge's whole width: its text room, 8 px of padding and a 1 px border a side."""
    return badge_text_width(base) + 18


def _game_badges(t):
    widest = badge_text_width()
    rules = []
    for key, colour in (('koc2', t.game_koc2), ('green', t.game_green), ('red', t.game_red)):
        c = QColor(colour)
        # (the edge at full strength, as Edited's: the user, 2026-10-24, "The border thickness and font style need to
        # match the Edited version. This is for all pill badges")
        rules.append(f'QLabel[role="game-{key}"] {{ background: rgba({c.red()}, {c.green()}, {c.blue()}, 0.16); '
                     f'border: 1px solid {c.name()}; border-radius: 9px; '
                     f'padding: 1px 8px; min-width: {widest}px; '
                     f'color: {c.lighter(125).name() if t.name == "dark" else c.name()}; '
                     f'font-size: 8pt; font-weight: 600; }}')
    # Availability badges (same everywhere): Available green, Unlockable gold, Hidden grey; equal widths (the widest
    # word's, as every pill badge).
    for role, colour in (('avail-on', t.success), ('avail-unlock', t.gold), ('avail-off', t.text_faint)):
        c = QColor(colour)
        rules.append(f'QLabel[role="{role}"] {{ background: rgba({c.red()}, {c.green()}, {c.blue()}, 0.16); '
                     f'border: 1px solid {colour}; border-radius: 9px; '
                     f'padding: 1px 8px; min-width: {widest}px; color: {colour}; font-size: 8pt; font-weight: 600; }}')
    # Two-colour page toggles (e.g. Appearance: Match red, Entrance green).
    for tint, colour in (('red', t.game_red), ('green', t.create)):
        c = QColor(colour)
        rules.append(f'QPushButton[tint="{tint}"] {{ color: {colour}; border-color: rgba({c.red()}, {c.green()}, '
                     f'{c.blue()}, 0.55); font-weight: 600; }}')
        rules.append(f'QPushButton[tint="{tint}"]:checked {{ background: {colour}; border-color: {colour}; '
                     f'color: #ffffff; }}')
    return '\n'.join(rules)


def game_role(serial):
    return {'SLPM_656.02': 'game-koc2', 'SLPM_652.06': 'game-green', 'SLPM_651.76': 'game-red'}.get(serial, 'badge')


def stylesheet(t):
    a = _assets(t)
    return f"""
QCheckBox::indicator, QRadioButton::indicator, QTreeView::indicator, QListView::indicator, QTableView::indicator {{
    width: 15px; height: 15px; border: 1px solid {t.border_strong}; background: {t.surface_alt}; border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked, QListView::indicator:checked, QTableView::indicator:checked {{
    background: {t.accent}; border-color: {t.accent}; image: url({a['check']}); }}
QCheckBox::indicator:indeterminate, QTreeView::indicator:indeterminate {{ background: {t.accent}; border-color: {t.accent}; image: url({a['partial']}); }}
QRadioButton::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; image: url({a['dot']}); }}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{ background: {t.surface}; border-color: {t.border}; }}
QComboBox::down-arrow {{ image: url({a['down']}); width: 12px; height: 12px; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({a['up']}); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({a['down']}); width: 10px; height: 10px; }}
QTreeView::branch:has-children:!has-siblings:closed, QTreeView::branch:closed:has-children:has-siblings {{ image: url({a['right']}); }}
QTreeView::branch:open:has-children:!has-siblings, QTreeView::branch:open:has-children:has-siblings {{ image: url({a['open']}); }}
""" + _base_stylesheet(t, a)


def _base_stylesheet(t, a):
    room = badge_text_width()               # (every pill badge at least as wide as Unlockable)
    return f"""
* {{ outline: none; }}
QWidget {{ color: {t.text}; font-family: {QSS_UI_FAMILY}; font-size: 10pt; }}
QMainWindow, QDialog {{ background: {t.window}; }}
QToolTip {{ background: {t.surface}; color: {t.text}; border: 1px solid {t.border_strong}; padding: 6px 8px; border-radius: 6px; }}

/* ---- Sidebar ---- */
#Sidebar {{ background: {t.sidebar}; border-right: 1px solid {t.border}; }}
#SidebarBrand {{ color: {t.text}; font-size: 10.5pt; font-weight: 700; }}
#SidebarBrandSub {{ color: {t.text_faint}; font-size: 8pt; letter-spacing: 1px; }}
#NavGroup {{ color: {t.text_faint}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; padding: 14px 14px 4px 14px; }}
QToolButton#NavButton {{ background: transparent; border: none; border-radius: 7px; color: {t.text_muted};
    text-align: left; padding: 6px 10px 6px 15px; margin: 0px 8px; font-size: 10pt; }}
QToolButton#NavButton:hover {{ background: {t.hover}; color: {t.text}; }}
QToolButton#NavButton:checked {{ background: {t.accent_soft}; color: {t.text}; font-weight: 600; }}
QToolButton#NavButton:disabled {{ color: {t.text_faint}; }}
QToolButton#NavButton[rail="true"], QToolButton#NavButton[rail="true"]:hover,
QToolButton#NavButton[rail="true"]:checked, QToolButton#NavButton[rail="true"]:disabled {{ color: transparent; }}

/* ---- Header / top bar ---- */
#TopBar {{ background: {t.window}; border-bottom: 1px solid {t.border}; }}
#PageTitle {{ font-size: 15pt; font-weight: 600; }}
#PageSubtitle {{ color: {t.text_muted}; }}
#ProjectChip {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 12px; padding: 3px 10px; color: {t.text_muted}; }}
#DirtyDot {{ color: {t.warning}; font-size: 14pt; }}

/* ---- Text ---- */
QLabel[role="title"] {{ font-size: 20pt; font-weight: 700; }}
QLabel[role="h2"] {{ font-size: 13pt; font-weight: 600; }}
QLabel[role="section"] {{ color: {t.text_faint}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
QLabel[role="muted"] {{ color: {t.text_muted}; }}
QLabel[role="faint"] {{ color: {t.text_faint}; }}
QLabel[role="mono"] {{ font-family: {QSS_MONO_FAMILY}; }}
QLabel[role="badge"] {{ background: {t.surface_alt}; border: 1px solid {t.border_strong}; border-radius: 9px; padding: 1px 8px; min-width: {room}px; color: {t.text_muted}; font-size: 8pt; font-weight: 600; }}
QLabel[role="badge-accent"] {{ background: {t.accent_soft}; border: 1px solid {t.accent}; border-radius: 9px; padding: 1px 8px; min-width: {room}px; color: {t.accent_hover}; font-size: 8pt; font-weight: 600; }}
QLabel[role="badge-changed"] {{ background: {t.changed}; border: 1px solid {t.changed_mark}; border-radius: 9px; padding: 1px 8px; min-width: {room}px; color: {t.warning}; font-size: 8pt; font-weight: 600; }}
QLabel[role="badge-applied"] {{ background: {t.applied}; border: 1px solid {t.success}; border-radius: 9px; padding: 1px 8px; min-width: {room}px; color: {t.success}; font-size: 8pt; font-weight: 600; }}
QLabel[role="value-cell"] {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 5px; padding: 2px 6px; color: {t.text}; font-weight: 600; }}
QLabel[role="error"] {{ color: {t.danger}; }}
QLabel[role="success"] {{ color: {t.success}; }}
QLabel[role="warning"] {{ color: {t.warning}; }}

/* ---- Cards ---- */
QFrame[card="true"] {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
QFrame[card="hover"] {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 10px; }}
QFrame[card="hover"]:hover {{ border-color: {t.border_strong}; background: {t.surface_alt}; }}
QFrame[separator="true"] {{ background: {t.border}; max-height: 1px; min-height: 1px; border: none; }}

/* ---- Buttons ---- */
QPushButton, QToolButton {{ background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 6px; padding: 5px 12px; color: {t.text}; }}
QPushButton:hover, QToolButton:hover {{ background: {t.hover}; border-color: {t.border_strong}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {t.border}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {t.text_faint}; background: {t.surface}; border-color: {t.border}; }}
QPushButton:checked, QToolButton:checked {{ background: {t.accent_soft}; border-color: {t.accent}; }}
QPushButton[variant="primary"] {{ background: {t.accent}; border-color: {t.accent}; color: {t.accent_text}; font-weight: 600; }}
QPushButton[variant="primary"]:hover {{ background: {t.accent_hover}; border-color: {t.accent_hover}; }}
QPushButton[variant="primary"]:pressed {{ background: {t.accent_pressed}; }}
QPushButton[variant="primary"]:disabled {{ background: {t.surface_alt}; border-color: {t.border}; color: {t.text_faint}; }}
/* (every button looks like one, the ghost and link ones too — the user, 2026-10-24: "All buttons except reset buttons
   within changed rows to look like buttons"; the reset arrows stay flat: reset="true", wrestler_widgets.reset_button;
   so do the close crosses of the pop-up messages and the find bar: dismiss="true" — "Revert these close buttons back
   to how they were") */
QToolButton[compact="true"] {{ padding: 2px; }}
QToolButton[reset="true"], QToolButton[dismiss="true"] {{ background: transparent; border-color: transparent; }}
QToolButton[reset="true"]:hover {{ background: {t.hover}; }}
QToolButton[dismiss="true"]:hover, QToolButton[dismiss="true"]:pressed {{ background: transparent;
    border-color: transparent; }}
/* (the Default Color Preset swatches: a swatch and its name, no frame — the user, 2026-10-25, "Do not put these in
   frames"; the editable ones, which open the picker, turn the accent colour under the pointer) */
QToolButton[chip="true"], QToolButton[chip="true"]:hover, QToolButton[chip="true"]:pressed,
QToolButton[chip="true"]:disabled {{ background: transparent; border-color: transparent; padding: 2px 10px 2px 0px; }}
QToolButton[chip="true"][editable="true"]:hover {{ color: {t.accent}; }}
/* (an icon alone in a table's row — Manage Part's chain trash cans: "Trash icon to be here, and no background") */
QToolButton[bare="true"], QToolButton[bare="true"]:hover, QToolButton[bare="true"]:pressed {{ background: transparent;
    border-color: transparent; }}
QPushButton[variant="danger"]:hover {{ color: {t.danger}; border-color: {t.danger}; }}
QPushButton[segment] {{ border-radius: 0px; padding: 3px 12px; }}
QPushButton[tight="true"] {{ padding: 5px 6px; }}
QPushButton[segment="first"] {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; }}
QPushButton[segment="middle"], QPushButton[segment="last"] {{ border-left: none; }}
QPushButton[segment="last"] {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; }}
QPushButton[segment]:checked {{ background: {t.accent}; border-color: {t.accent}; color: {t.accent_text}; font-weight: 600; }}
QPushButton[slot] {{ padding: 0px; }}
QPushButton[slot="stored"][state="changed"] {{ background: {t.changed}; border-color: {t.changed_mark}; }}
QPushButton[slot="stored"][state="applied"] {{ background: {t.applied}; border-color: {t.success}; }}
QPushButton[slot="stored"][state="changed"]:checked, QPushButton[slot="stored"][state="applied"]:checked {{ border-color: {t.accent}; }}
QPushButton[scale="large"] {{ font-size: 11pt; font-weight: 600; padding: 12px 18px; border-radius: 10px; }}
QPushButton[intent="create"] {{ background: {t.create}; border-color: {t.create}; color: #ffffff; font-weight: 600; }}
QPushButton[intent="create"]:hover {{ background: {t.create_hover}; border-color: {t.create_hover}; }}
/* (Delete / Remove / Clear: a normal button, red only under the pointer — the user, 2026-10-23: "Make the red text
   and all the trash cans normal button color, red on hover"; its icon turns red with it, widgets.set_icon) */
QPushButton[intent="delete"]:hover {{ color: {t.delete_hover}; border-color: {t.delete_hover}; }}
QPushButton[intent="create"]:disabled, QPushButton[intent="delete"]:disabled {{ background: {t.surface_alt}; border-color: {t.border}; color: {t.text_faint}; }}
{_game_badges(t)}
QToolButton::menu-indicator {{ image: none; width: 0; }}

/* ---- Inputs ---- */
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QAbstractSpinBox {{
    background: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 6px; padding: 4px 8px;
    selection-background-color: {t.accent}; selection-color: {t.accent_text}; }}
QPlainTextEdit, QTextEdit {{ padding: 4px; }}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {t.border_strong}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {t.accent}; }}
QComboBox[selected="true"] {{ border-color: {t.accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled {{ color: {t.text_faint}; background: {t.surface}; }}
QLineEdit[search="true"] {{ padding-left: 28px; border-radius: 8px; }}
QComboBox {{ combobox-popup: 0; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {t.surface}; border: 1px solid {t.border_strong}; selection-background-color: {t.accent_soft}; selection-color: {t.text}; padding: 4px; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 16px; border: none; background: transparent; }}

/* ---- Item views ---- */
QAbstractItemView {{ background: {t.surface}; alternate-background-color: {t.surface_alt}; border: 1px solid {t.border}; border-radius: 8px;
    selection-background-color: {t.accent_soft}; selection-color: {t.text}; gridline-color: {t.border}; }}
QAbstractItemView[plain="true"] {{ border: none; background: transparent; }}
QAbstractItemView::item {{ padding: 3px 6px; }}
QAbstractItemView::item:hover {{ background: {t.hover}; }}
QAbstractItemView::item:selected {{ background: {t.accent_soft}; color: {t.text}; }}
QTreeView::branch {{ background: transparent; }}
QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ background: {t.surface}; color: {t.text_muted}; border: none; border-bottom: 1px solid {t.border}; border-right: 1px solid {t.border}; padding: 5px 8px; font-weight: 600; }}
QHeaderView::section:last {{ border-right: none; }}
/* The header sits inside the view's rounded frame: round its outer sections to the frame's inner radius, or
   their square backgrounds paint over the frame's top corners. */
QHeaderView::section:horizontal:first {{ border-top-left-radius: 7px; }}
QHeaderView::section:horizontal:last {{ border-top-right-radius: 7px; }}
QHeaderView::section:horizontal:only-one {{ border-top-left-radius: 7px; border-top-right-radius: 7px; }}
QTableCornerButton::section {{ background: {t.surface}; border: none; }}

/* ---- Tabs ---- */
QTabWidget::pane {{ border: none; top: -1px; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {t.text_muted}; padding: 7px 14px; border: none; border-bottom: 2px solid transparent; margin-right: 2px; }}
QTabBar::tab:hover {{ color: {t.text}; }}
QTabBar::tab:selected {{ color: {t.text}; border-bottom: 2px solid {t.accent}; font-weight: 600; }}
QTabBar::close-button {{ subcontrol-position: right; image: url({a['close']}); width: 14px; height: 14px; border-radius: 4px; margin-left: 4px; }}
QTabBar::close-button:hover {{ background: {t.hover}; }}
QTabBar[document="true"]::tab {{ background: {t.surface}; border: 1px solid {t.border}; border-bottom: none; border-top-left-radius: 7px; border-top-right-radius: 7px; padding: 6px 10px 6px 12px; }}
QTabBar[document="true"]::tab:selected {{ background: {t.surface_alt}; border-top: 2px solid {t.accent}; }}

/* ---- Scrollbars ---- */
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 11px; margin: 2px; }}
QScrollBar::handle {{ background: {t.border_strong}; border-radius: 3px; min-height: 28px; min-width: 28px; }}
QScrollBar::handle:hover {{ background: {t.text_faint}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* ---- Misc ---- */
QSplitter::handle {{ background: transparent; }}
QMenu {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 12px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t.hover}; }}
QMenu::item:disabled {{ color: {t.text_faint}; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 5px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QProgressBar {{ background: {t.surface_alt}; border: none; border-radius: 4px; height: 8px; text-align: center; color: transparent; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 4px; }}
QGroupBox {{ border: 1px solid {t.border}; border-radius: 8px; margin-top: 14px; padding: 12px 10px 10px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {t.text_muted}; font-weight: 600; }}
QStatusBar {{ background: {t.sidebar}; border-top: 1px solid {t.border}; color: {t.text_muted}; }}
QStatusBar QLabel {{ color: {t.text_muted}; padding: 0 6px; }}
QStatusBar::item {{ border: none; }}
QSlider::groove:horizontal {{ height: 4px; background: {t.border}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {t.text}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QCheckBox, QRadioButton {{ spacing: 7px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
#Toast {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 10px; }}
#Toast QLabel#ToastText {{ background: transparent; }}
#Alert {{ border-radius: 8px; }}
#Alert QLabel#AlertText {{ background: transparent; color: {t.text}; }}
#Overlay {{ background: transparent; }}
#OverlayCard {{ background: {t.surface}; border: 1px solid {t.border_strong}; border-radius: 12px; }}
""" + _toasts(t)


def _mixed(base, colour, amount):
    """``colour`` laid over ``base`` at ``amount`` (0-1), as one solid colour."""
    b, c = QColor(base), QColor(colour)
    return QColor(*(round(x + (y - x) * amount) for x, y in ((b.red(), c.red()), (b.green(), c.green()),
                                                             (b.blue(), c.blue())))).name()


def _toasts(t):
    """A notification's box in its kind's colour: success green, warning yellow, error red, info blue (solid: it
    floats over the page)."""
    amount = 0.16 if t.name == 'dark' else 0.12
    return '\n'.join(f'#{box}[kind="{kind}"] {{ background: {_mixed(t.surface, colour, amount)}; '
                     f'border: 1px solid {colour}; }}'
                     for box in ('Toast', 'Alert')
                     for kind, colour in (('success', t.success), ('warning', t.warning), ('error', t.danger),
                                          ('info', t.info)))


_styled_apps = set()


def apply_theme(name='dark', app=None):
    global _current
    app = app or QApplication.instance()
    _current = THEMES.get(name, DARK)
    sheet = stylesheet(_current)
    first = id(app) not in _styled_apps
    if not first:
        app.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        if first:
            _styled_apps.add(id(app))
            app.setStyle('Fusion')
            app.setFont(ui_font(10))
        elif app.styleSheet():
            # Replacing an application style sheet makes Qt repolish each widget once per ancestor (tens of
            # seconds with every page open). Removing it first and then setting the new one polishes each widget
            # once per pass.
            app.setStyleSheet('')
        app.setPalette(_palette(_current))
        app.setStyleSheet(sheet)
        signals.changed.emit(_current)
    finally:
        if not first:
            app.restoreOverrideCursor()
    return _current


def repolish(widget):
    """Re-evaluate dynamic-property selectors after a property changes."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def token_names():
    return [f.name for f in fields(Tokens)]
