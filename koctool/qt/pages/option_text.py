"""Option text: the names on the create-a-wrestler screens — Profile (Red / Green: Name entry), Skill, Parameter,
Moves, COM logic — in all three games, as sections of the Game Text page (the user, 2026-10-22: "Everything in Edit
Mode Parts under OPTION TEXT to be moved to the main text section"; they were Edit Mode Parts' OPTION TEXT lists).

Each list is named by the game's caption picture of it, written anew there (caption_art: Change caption…, its reset
arrow), as is an option the game draws as a picture (Parameter's offence and defence, the skills' settings); a voice
list plays its voices and takes Import… / Add voice…; a Move Names row plays its move. ``OptionTextHost`` is the
page's share of it (mixed in before CatalogueHost), ``ListPanel`` every Game Text section's rail and table,
``OptionTextPanel`` an option page's.
"""
from collections import OrderedDict
from dataclasses import dataclass, replace
from threading import Event

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QFileDialog, QMenu, QSplitter, QStackedWidget, QTabWidget, QVBoxLayout, QWidget

from koctool.model import text_width
from koctool.qt import theme
from koctool.qt.pages.catalogue_text import CatalogueGroup, CatalogueRow, GroupRail, TextRowsView, display
from koctool.qt.pages.editor_base import EditorPage, project_token
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, button, label

PROFILE_LABELS = {'weight_class': 'Weight Class', 'nationality': 'Nationality', 'build': 'Build',
                  'fight_style': 'Fighting Style', 'reversal_probability': 'Reversal Style',
                  'reversal_moves': 'Reversal Moves', 'favourite_colour': 'Favorite Color',
                  'popularity': 'Popularity', 'voice1': 'Voice 1', 'voice2': 'Voice 2',
                  'flip_name': 'Change Common Name', 'separator': 'Center Point'}
PROFILE_ORDER = tuple(PROFILE_LABELS)
NUMBER_NOTE = 'These are numeric settings, not stored names.'
# The option lists' captions in KOC II's caption textures (model.game_captions): Profile's lists by their keys,
# Skill's skill.N, Moves' categories (in the game's order, as the Wrestlers page's Moves tab names them), COM
# logic's situations (its last list, the tool's own, has none). Parameter's two headings have no caption picture.
PROFILE_CAPTIONS = {'weight_class': 'Weight Class', 'nationality': 'Nationality', 'build': 'Build',
                    'fight_style': 'Fighting Style', 'reversal_probability': 'Reversal Type (Rate)',
                    'reversal_moves': 'Reversal Type (Moves)', 'favourite_colour': 'Favourite Colour',
                    'popularity': 'Popularity', 'voice1': 'Voice 1', 'voice2': 'Voice 2'}
# Every section's rail (its lists, or Text files' file list) this wide, so every table stands in one place and its
# columns are one width on every list of every section (the user, 2026-10-21: "All these columns need to be the same
# size in every page"); dragging one section's divider moves every section's.
RAIL_WIDTH = 220


def sections(modern):
    """The option pages, (section key, title), in the game's order."""
    return (('text:profile', 'Profile' if modern else 'Name Entry'), ('text:skill', 'Skill'),
            ('text:parameter', 'Parameter'), ('text:moves', 'Moves'), ('text:logic', 'COM Logic'),
            ('text:parts', 'Edit Mode'))


@dataclass(frozen=True)
class CaptionKey:
    """A caption picture among the page's drafts: its texture and band."""
    entry: int
    box: tuple


@dataclass(frozen=True)
class MappingKey:
    """The game's mapping of a screen's caption sprites among the page's drafts (model.caption_mapping's screen, and
    the captions of it sharing their numbers: ``unit``, None for all)."""
    screen: str
    unit: tuple = None


def caption_slot(section, key, serial=None):
    """(caption group, slot) of an option list's caption picture in the game's textures (``serial``: Red / Green;
    None: KOC II), or None."""
    from koctool.model import game_captions
    key = str(key)
    if section == 'parts':                      # (Edit Mode's lists: their pages' captions, every game)
        return _part_list_slot(key, serial)
    if serial in game_captions.LEGACY_SHEETS:
        return _legacy_slot(section, key, serial)
    if section == 'profile' and key in PROFILE_CAPTIONS:
        return 'profile', game_captions.GROUPS['profile'][2].index(PROFILE_CAPTIONS[key])
    if section == 'skill' and key.startswith('skill.') and key[6:].isdigit():
        number = int(key[6:])
        return ('skills', number) if number < 14 else ('special_skills', number - 14) if number < 19 else None
    if section == 'parameter' and key in ('0', '1'):     # (OFFENSE / DEFENSE: the gold headings under the dials)
        return ('offence_heading', 0) if key == '0' else ('defence_heading', 0)
    if section == 'moves' and key.isdigit() and int(key) < 35:
        return ('categories', int(key)) if int(key) < 18 else ('categories_2', int(key) - 18)
    if section == 'logic' and key.isdigit() and int(key) < 20:
        return 'logic_situations', int(key)
    return None


# Edit Mode's lists of parts by the game's pages (the user, 2026-10-24: "These are textures, I want to be able to edit
# these labels in the Game Text section. Have it under OPTION TEXT under Edit Mode"): (list key, English, the page's
# caption (attire slot key) or None, its rows as (caption group, slot key)). KOC II's 試合用 / 入場用 pages and its
# colours; Red / Green's 顔/他, 上半身, 下半身 and 入場 pages (their captions' columns on the menu sheet).
def part_lists(serial=None):
    from koctool.model import game_captions
    if serial in game_captions.LEGACY_SHEETS:
        match = [('match_parts', key) for key in (0, 1, 2, 3, 4, 'glasses.MATCH', 'base')]
        return (('face', 'Face / Other', 'Face / Other', match),
                ('upper', 'Upper Body', 'Upper Body', [('match_parts', key) for key in range(6, 11)]),
                ('lower', 'Lower Body', 'Lower Body', [('match_parts', key) for key in range(11, 15)]),
                ('entrance', 'Entrance', 'Entrance',
                 [('entrance_parts', key) for key in game_captions.slot_keys('entrance_parts', serial)]))
    return (('match', 'Match', 'Match', [('match_parts', key) for key in game_captions.slot_keys('match_parts')]),
            ('entrance', 'Entrance', 'Entrance',
             [('entrance_parts', key) for key in game_captions.slot_keys('entrance_parts')]),
            ('colours', 'Colors', None, [(group, key) for group in ('base_colours', 'part_colours')
                                         for key in game_captions.slot_keys(group)]))


def _part_list_slot(key, serial):
    """(caption group, slot) of an Edit Mode list's page caption (試合用 …), or None."""
    from koctool.model import game_captions
    page = next((page for k, _, page, _ in part_lists(serial) if k == key), None)
    keys = game_captions.slot_keys('attire', serial)
    return ('attire', keys.index(page)) if page in keys else None


def part_slot(group, key, serial=None):
    """(caption group, slot) of a part's caption picture; a picture two of them share, the first one's (Red / Green
    show one 顔 on the 顔/他 and 入場 pages, one 入場タイプ for two lists), so both are one caption."""
    from koctool.model import game_captions
    keys = game_captions.slot_keys(group, serial)
    if key not in keys:
        return None
    slot = (group, keys.index(key))
    if serial in game_captions.LEGACY_SHEETS:
        groups = game_captions.LEGACY_GROUPS
        where = (groups[group][0], groups[group][1][slot[1]])
        for other in ('match_parts', 'entrance_parts'):
            for n, box in enumerate(groups[other][1]):
                if (groups[other][0], box) == where:
                    return other, n
    return slot


def part_english(key, modern):
    """A part caption's English: the Edit Mode list it names (a colour caption: its colour)."""
    from koctool.qt.pages.edit_mode_tables import part_sections
    names = {cat: english for _, entries in part_sections(modern) for cat, english in entries}
    names.update({0: 'Face', 15: 'Face', 'glasses.MATCH': 'Sunglasses', 'glasses.ENTRANCE': 'Sunglasses',
                  'base': 'Base Colors', 'Colour 1': 'Color 1', 'Colour 2': 'Color 2'})
    if not modern:
        names[16] = 'Entrance Type'             # (one caption for Entrance Shapes and Entrance Attire)
    if isinstance(key, str) and key.startswith('entrance.'):
        key = int(key.split('.')[1])
    return names.get(key, str(key))


# Red / Green's option lists' captions (game_captions.LEGACY_GROUPS): list key -> (group, slot key). Their Skill
# page holds the profile's lists (as the game's Skill Edit screen does), Profile the name screen's two; Reversal
# Style has none of its own (the game draws 返し then ファイトスタイル's スタイル).
LEGACY_CAPTIONS = {
    'profile': {'flip_name': ('name_screen', 'Flip Name'), 'separator': ('name_screen', 'Separator')},
    'skill': {'weight_class': ('profile', 'Weight Class'), 'nationality': ('profile', 'Nationality'),
              'build': ('profile', 'Build'), 'fight_style': ('profile', 'Fighting Style'),
              'reversal_probability': ('reversal_style', 'Reversal Style'),      # (its own cell: reversal_style)
              'reversal_moves': ('profile', 'Reversal Type (Moves)'), 'favourite_colour': ('profile', 'Favourite Colour'),
              'popularity': ('profile', 'Popularity'), 'voice1': ('profile', 'Voice 1'), 'voice2': ('profile', 'Voice 2'),
              'tag': ('skills', 'Tagging'), 'cut': ('skills', 'Breakup'), 'composite': ('skills', 'Special Skills'),
              **{f'special.{i}': ('skills', f'Setting {i + 1}') for i in range(3)}},
    'parameter': {'0': ('screen', 'OFFENSE'), '1': ('screen', 'DEFENSE')},
}
# Red / Green's captions the game puts together from other captions' pictures until they have one of their own
# (model.reversal_style): list key -> its pieces, each (group, slot key) and the sheet column it starts at (None:
# the whole caption). Reversal Style is 返し whole, then the スタイル of ファイトスタイル from x 124 of the Skill Edit
# sheet (KOC1DATA 120 / KOC2DATA 88; found 2026-10-21 against the user's PCSX2 screenshot of EDIT SKILL: "KOC Green,
# where is this caption? find it"). Its own picture (Change caption…, 2026-10-22: "Make the 返しスタイル caption
# editable too") goes in the cell caption_art.MADE names, the screen's layout drawing it from there.
LEGACY_COMPOSITES = {
    'skill': {'reversal_probability': ((('profile', 'Reversal Type (Moves)'), None),
                                       (('profile', 'Fighting Style'), 124))},
}


def legacy_pieces(section, key, serial):
    """((caption group, slot), first column or None) of each piece of a Red / Green caption made of others', or
    None."""
    from koctool.model import game_captions
    pieces = LEGACY_COMPOSITES.get(section, {}).get(str(key)) if serial in game_captions.LEGACY_SHEETS else None
    if not pieces:
        return None
    found = []
    for (group, name), start in pieces:
        keys = game_captions.slot_keys(group, serial)
        if name not in keys:
            return None
        found.append(((group, keys.index(name)), start))
    return tuple(found)


def game_captions_keys(group, serial):
    from koctool.model import game_captions
    return game_captions.slot_keys(group, serial)


def _legacy_slot(section, key, serial):
    from koctool.model import game_captions
    from koctool.model.editor_labels import LEGACY_SKILLS
    found = LEGACY_CAPTIONS.get(section, {}).get(key)
    if found is None and section == 'skill' and key.startswith('skill.') and key[6:].isdigit() and \
            int(key[6:]) < len(LEGACY_SKILLS):
        found = ('skills', LEGACY_SKILLS[int(key[6:])])
    if found is None:
        return None
    keys = game_captions.slot_keys(found[0], serial)
    return (found[0], keys.index(found[1])) if found[1] in keys else None


BUTTON_TEXT = None


def input_text(buttons):
    global BUTTON_TEXT
    if BUTTON_TEXT is None:
        from koctool.model.wrestler_moves import BUTTON_TEXT as table
        BUTTON_TEXT = table
    return ' '.join(BUTTON_TEXT.get(b, b) for b in buttons)


class PageStack(QStackedWidget):
    """The side panel's player (a voice's, a move's): as tall as the page it shows wants, not its tallest page."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentChanged.connect(lambda *_: self.updateGeometry())

    def sizeHint(self):
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self):
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()


class ListPanel(QWidget):
    """A Game Text section: the rail of its lists (Text files: the file list) beside its text table, FRAME_GAP apart,
    the rail one width on every section (the user, 2026-10-22: "I need everything in the main text section to be
    laid out like the "Profile" page"). A section still being read shows its waiting state in their place
    (``holder``)."""

    def __init__(self, page, rail, content, waiting=None):
        super().__init__()
        from koctool.qt.pages.wrestler_widgets import FRAME_GAP
        self.page = page
        self.left = rail
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(FRAME_GAP)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(rail)
        self.split.addWidget(content)
        self.split.setStretchFactor(1, 1)       # (the rail keeps its width, the table takes the rest)
        self.split.setSizes([page.rail_width, 900])
        self.split.splitterMoved.connect(lambda *_: page.rail_moved(self.split.sizes()[0]))
        self.holder = QStackedWidget()
        self.holder.addWidget(self.split)
        if waiting is not None:
            self.holder.addWidget(waiting)
        layout.addWidget(self.holder)

    def set_rail_width(self, width):
        sizes = self.split.sizes()
        if len(sizes) == 2 and sizes[0] != width:
            self.split.setSizes([width, max(1, sum(sizes) - width)])

    def views(self):
        return ()

    def current_view(self):
        """The table shown (a Moves page's Situations or Move Names), or None."""
        return None

    def current_group(self):
        """The list chosen in the rail (a move category, a profile setting, a text file …)."""
        view = self.current_view()
        return view.group if view is not None else None

    def activate(self):
        """The section shown: its lists read again (an option page's, from the catalogue as it is now)."""

    def refresh_values(self):
        for view in self.views():
            view.refresh_values()

    def refresh_titles(self):
        pass


class GroupPanel(ListPanel):
    """A section of lists: their names in the rail, the list chosen in the table beside it."""

    def __init__(self, page, waiting=None):
        self.rail = GroupRail()
        self.rows = TextRowsView(page)
        super().__init__(page, self.rail, self._content(), waiting)
        for view in self.views():
            page.adopt_view(view)
        self.rail.group_chosen.connect(self.choose)

    def _content(self):
        return self.rows

    def views(self):
        return (self.rows,)

    def current_view(self):
        return self.rows

    def choose(self, group):
        self.rows.set_group(group)


class OptionTextPanel(GroupPanel):
    """An option page (profile, skills, parameters, moves, COM logic): its lists named by the game's captions in the
    rail; Moves' situations and their move names on two tabs."""

    def __init__(self, page, section):
        self.section = section
        self.tabs = QTabWidget()
        self.names = TextRowsView(page) if section == 'moves' else None
        super().__init__(page)

    def _content(self):
        if self.names is None:
            return self.rows
        self.tabs.addTab(self.rows, 'Situations')
        self.tabs.addTab(self.names, 'Move Names')
        return self.tabs

    def views(self):
        return (self.rows, self.names) if self.names else (self.rows,)

    def current_view(self):
        return self.tabs.currentWidget() if self.names is not None else self.rows

    def choose(self, group):
        self.rows.set_group(group)
        if self.names:
            self.names.set_group(CatalogueGroup(group.key + '.names', 'Move Names', group.move_names or (),
                                                section=self.section))
        self.page.refresh_caption()

    def activate(self):
        groups = self.page.option_groups(self.section)
        self.rail.set_groups(groups, [self.page.rail_title(g, self.section) for g in groups],
                             tips=[self.page.rail_tip(g, self.section) for g in groups])

    def refresh_values(self):
        super().refresh_values()
        self.refresh_titles()

    def refresh_titles(self):
        self.rail.update_titles([self.page.rail_title(g, self.section) for g in self.rail.groups],
                                [self.page.rail_tip(g, self.section) for g in self.rail.groups])


class CaptionPlate(QWidget):
    """An option list's caption as the game shows it: centred on a dark plate one size for every caption, so the
    frame is the same whichever list is shown (the user, 2026-10-21: "Ensure that these are all consistent when
    switching between entries, pages"); a faint line in its place while there is no picture to show."""
    HEIGHT = 34

    def __init__(self, parent=None):
        from PyQt6.QtWidgets import QSizePolicy
        super().__init__(parent)
        self.image, self.text = None, ''
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_image(self, image):
        from koctool.qt.imageview import pil_to_qimage
        self.image, self.text = (pil_to_qimage(image) if image is not None else None), ''
        self.update()

    def set_text(self, text):
        self.image, self.text = None, text
        self.update()

    def paintEvent(self, event):
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QColor, QPainter, QPainterPath
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        painter.fillPath(path, QColor(theme.DARK.viewport))         # (white glyphs: dark in either theme)
        if self.image is not None:
            image = self.image
            if image.width() > self.width() - 8:                    # (never wider than the plate)
                image = image.scaledToWidth(self.width() - 8, Qt.TransformationMode.SmoothTransformation)
            painter.drawImage((self.width() - image.width()) // 2, (self.height() - image.height()) // 2, image)
        elif self.text:
            painter.setPen(QColor(theme.DARK.text_faint))
            painter.drawText(self.rect(), int(Qt.AlignmentFlag.AlignCenter), self.text)
        painter.end()


class CaptionFrame(Card):
    """A caption picture of the games' edit screens with Change caption… and its reset arrow: a list's (its name, on
    top of the side panel of every section) or an option's whose name the game draws as a picture (in the Row frame's
    place, titled by it as the Row frame is, with the game's original under the title). ``slot()``: the caption shown,
    as (caption group, slot), or None."""

    def __init__(self, page, slot, tooltip, *, row=False):
        from PyQt6.QtWidgets import QSizePolicy
        from koctool.qt.pages.wrestler_widgets import FRAME_PADDING, FieldRow
        super().__init__(padding=FRAME_PADDING, spacing=6)
        self.page, self.slot = page, slot
        if row:                                 # (the Row frame's insets and title)
            self.body.setContentsMargins(12, 10, 12, 10)
            self.title = label('', 'h2')
            self.title.setStyleSheet('font-size: 11pt;')
        else:
            self.title = label('CAPTION', 'section')
            # (one size on every list of every section, with a picture or without)
            self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        # (a text the screen also draws as a picture: under its Row frame, which names it, this frame is its picture)
        self.heading = label('PICTURE', 'section')
        self.heading.hide()
        self.add(self.heading)
        self.add(self.title)
        self.original = label('', 'muted', wrap=True, selectable=True)
        self.original.setVisible(row)
        self.add(self.original)
        self.picture = CaptionPlate()
        self.change = button('Change caption…', 'type', clicked=lambda _=False: page.change_caption(self.slot()),
                             tooltip='Write this caption into the game\'s picture of it, in its lettering')
        self.row = FieldRow('', self.picture, extras_width=0, tooltip=tooltip)
        self.row.caption.hide()                 # (the frame's title names it)
        self.row.add(self.change, 0)
        self.row.reset_requested.connect(lambda *_: page.reset_caption(self.slot()))
        self.add(self.row)
        self.hide()


class OptionTextHost:
    """The Game Text page's option text: its lists, their caption pictures (the Caption frame on top of the side
    panel, an option's in its Row frame's place), a voice's player with Import… / Add voice…, a move name's move.
    Mixed in before CatalogueHost; the page gives ``book``, ``widths``, ``sections`` / ``section``, ``set_header``,
    ``list_header(group)`` and ``section_title()``."""

    def _build_option_text(self):
        """The caption frames, the player frame and the option text's state (the page's build)."""
        from koctool.qt.pages.wrestler_widgets import FRAME_PADDING
        # A list's caption: the game's picture of it, written anew as the referees' and rings' names are (2026-10-21:
        # "For the categories, pull the text from the texture. I want to be able to edit that and then the texture
        # update too. Just like how Referee and Arena names are done"). One size whatever the caption and on every
        # section (2026-10-21: "Ensure that these are all consistent when switching between entries, pages"): the
        # picture centred on its plate, Change caption… and the reset arrow after it.
        self.caption_card = CaptionFrame(self, self._caption_slot,
                                         'The list\'s name as the game\'s edit screens show it: a picture in its '
                                         'caption texture')
        self.caption_picture, self.caption_change = self.caption_card.picture, self.caption_card.change
        self.caption_row = self.caption_card.row
        # An option the game names with a picture (Parameter's offence and defence, the skills' settings: 2026-10-21,
        # "All of this to be pulled from the texture"): its caption in the Row frame's place, written anew the same way.
        self.row_caption = CaptionFrame(self, self._row_caption_slot,
                                        'The option\'s name as the game\'s edit screens show it: a picture in its '
                                        'caption texture', row=True)
        self.captions = None                # caption_art.Captions, read once in the background
        self._captions_task = None
        self.captions_error = ''            # (why the game's lettering could not be read: shown where it is wanted)
        self.caption_drafts = {}            # (caption group, slot) -> (text, picture): not applied yet
        self._caption_sheets = {}           # entry -> the project's caption texture as a picture
        self._caption_texts = {}            # (caption group, slot) -> the text this session wrote there
        self._caption_states = {}           # (caption group, slot) -> 'changed' / 'applied' / '' (the table's tints)
        # The area of its band a caption's letters were written in (model.caption_mapping: its bar's face, unless the
        # user set another: then kept here, and with the project's reading of its texture), and the game's mapping of
        # a screen's captions not applied yet (screen -> caption_mapping.Mapping)
        self._caption_areas = {}            # (caption group, slot) -> (left, top, right, bottom): applied / read
        self._caption_area_drafts = {}      # (caption group, slot) -> the area, or None (the bar's): not applied
        self.mapping_drafts = {}            # (screen, unit) -> caption_mapping.Mapping: not applied, in order
        self._drafted_exe = None            # (the project's executable with them: made when wanted)
        self._bar_sheets = {}               # (bar texture -> the project's picture of it: read once)
        self._description_lines = {}        # a skill description's line (ref) -> all its lines' refs
        # A voice's player, and a move name's move, in a frame of their own over the Row frame (2026-10-21: "The sound
        # player to be where the Model preview window is"; "For Move Names, have the move preview with the actual
        # moves. Like on the wrestler edit").
        self.sound_card = QWidget()
        sound = QVBoxLayout(self.sound_card)
        sound.setContentsMargins(0, 0, 0, 0)
        sound.setSpacing(8)
        sound.addWidget(label('SOUND', 'section'))
        self.sound_title = label('', 'h2', wrap=True)
        sound.addWidget(self.sound_title)
        from koctool.qt.audio import AudioTransport
        self.audio = AudioTransport()
        sound.addWidget(self.audio, 1)
        self.viewer_stack = PageStack()
        self.viewer_stack.addWidget(self.sound_card)
        self.move_panel = None              # (a Move Names row's move: wrestler_preview.PreviewPanel, made when first wanted)
        self._move_ctx = None               # (project state, what the move preview plays from)
        self._move_task = None
        self._move_then = None
        self.preview_card = Card(padding=FRAME_PADDING, spacing=8)
        self.preview_card.add(self.viewer_stack)
        self.preview_card.hide()
        self._audio_cancel = Event()
        self._audio_cache = OrderedDict()   # (sound, code, project state) -> (pcm, rate): decoded already
        self._play_when_ready = False
        self._op_running = False
        from koctool.qt.pages import game_labels
        game_labels.signals.changed.connect(lambda: self.model is not None and self._captions_changed())

    def on_project_opened(self):
        super().on_project_opened()
        self.captions = None                # (another disc: its lettering read again)
        self.captions_error = ''
        self.caption_drafts.clear()
        self._caption_texts.clear()
        self._caption_states.clear()
        self._caption_sheets = {}
        self._caption_areas, self._caption_area_drafts, self.mapping_drafts = {}, {}, {}
        self._drafted_exe = None
        self._bar_sheets = {}
        self._move_ctx = None

    def on_hide(self):
        self.stop_audio()
        super().on_hide()

    def load_captions(self):
        """The captions the project's textures show (the option lists' names), in each of the three games (populate)."""
        model = self.model
        self._caption_sheets = {}           # (the project's caption textures as they are now)
        self._caption_states = {}
        from koctool.qt.pages import game_labels
        game_labels.load(self.window, self.session.current_iso_path, dict(self.session.archive_edits),
                         dict(self.session.replaced_files), None if model.catalogue.modern else model.assets.profile,
                         done=lambda: QTimer.singleShot(0, lambda: self.model is model and self._captions_changed()))

    # ======================================================== host protocol
    def context_value(self, group, row):
        if row.buttons:
            return input_text(row.buttons)
        return super().context_value(group, row)

    def row_title(self, row, number, group=None):
        """An option's Row frame title: the row's own text, as the list shows it (a move's name, a weight class …; the
        user, 2026-10-21: "Where Row 5 is, have the move name there")."""
        if group is not None and group.section and not row.detail:
            text = display(self.book.value(row.ref) if row.ref is not None else self.label_text(row, False))
            if text:
                return text
        return super().row_title(row, number, group)

    def rail_title(self, group, section=None):
        title = self.caption_text(section, group) or self.group_title(group)
        if group.buttons:
            symbols = input_text(group.buttons)
            stripped = title.strip('　 □×○△ＲR１２' + '12＋+')
            return f'{title}  {symbols}' if stripped else symbols
        return title

    def rail_tip(self, group, section=None):
        """A list's hover: its English (every list has one; the user, 2026-10-21, "ALL ... SIDE BUTTONS TO HAVE
        ENGLISH HOVER TOOLTIPS"): its name in the tool where the game's caption or text names it, the direct English
        of a name the game's text gives, then a list's input in words."""
        from koctool.model.caption_english import describe, english
        name = self.caption_text(section, group) or self.group_title(group)
        title = group.title if group.title.isascii() else describe(group.title)
        tip = title or describe(name) or group.title
        if group.buttons:
            words = english(input_text(group.buttons))
            if words:
                tip = f'{tip} · {words}'
        return tip

    def group_title(self, group):
        """A list's name: an option list's caption picture of it where it has one (as written here, or as the
        project's texture reads), else its text."""
        return self.caption_text(group.section, group) or super().group_title(group)

    def caption_serial(self):
        """The game the captions are counted in (model.game_captions): None for KOC II, Red's / Green's serial."""
        return None if self.catalogue is None or self.catalogue.modern else self.catalogue.assets.profile

    def caption_text(self, section, group):
        """The game's caption of an option list, or None: the one written here and not applied yet, the one written
        this session, else what the project's caption texture says (game_labels)."""
        if section is None or group is None or self.catalogue is None:
            return None
        slot = caption_slot(section, group.key, self.caption_serial())
        from koctool.model import caption_art
        if slot is not None and slot[0] in caption_art.MADE and slot not in self.caption_drafts and \
                slot not in self._caption_texts and (self.captions is None or self._made(slot)):
            from koctool.qt.pages import game_labels    # (Red / Green draw 返し, then ファイトスタイル's スタイル)
            texts = [self.slot_text(piece) for piece, _ in
                     legacy_pieces(section, group.key, self.caption_serial()) or ()]
            shown, hover = game_labels.reversal_style(*(['Reversal Type (Rate)', *texts] if len(texts) == 2 and
                                                        all(texts) else []))
            return shown if hover else None
        return self.slot_text(slot) if slot is not None else None

    def slot_text(self, slot):
        """A caption's text: the one written here and not applied yet, the one written this session, else what the
        project's caption texture says (game_labels)."""
        if slot in self.caption_drafts:
            return self.caption_drafts[slot][0]
        if slot in self._caption_texts:
            return self._caption_texts[slot]
        from koctool.model import game_captions
        from koctool.qt.pages import game_labels
        keys = game_captions.slot_keys(slot[0], self.caption_serial())
        return game_labels.lookup((slot[0],), keys[slot[1]]) if slot[1] < len(keys) else None

    def label_text(self, row, original):
        """An option the game names with a picture (``row.caption``): the original game's caption (``original``),
        else the caption as the project will show it."""
        if not self._picture_row(row):
            return row.label
        if original:
            from koctool.model import game_captions
            return game_captions._set(self.caption_serial()).groups[row.caption[0]][3][row.caption[1]]
        return self.slot_text(row.caption) or row.label

    def _picture_row(self, row):
        """Whether a row's name is a picture alone (``row.caption``, no text of its own): KOC II's picture options,
        every game's Edit Mode parts. Red / Green's parameters are text with a picture beside it."""
        return row.caption is not None and self.catalogue is not None and (self.catalogue.modern or row.ref is None)

    def label_status(self, row):
        """A picture option's tint: changed here, or applied (the project's picture not the disc's)."""
        if not self._picture_row(row):
            return ''
        return {'changed': 'draft', 'applied': 'modified'}.get(self._caption_state(row.caption), '')

    def change_label(self, row):
        if self._picture_row(row):
            self.change_caption(row.caption)

    def english(self, group, row, text, original):
        """A skill description's line: its whole description in English (the game breaks it into lines mid-sentence);
        else the row's English (CatalogueHost)."""
        lines = self._description_lines.get(row.ref) if row.detail and group is not None and group.section else None
        if lines:
            from koctool.model.caption_english import describe
            whole = ''.join(display(self.book.original(r) if original else self.book.value(r)) for r in lines)
            return describe(whole.replace('＃', '').strip())        # (＃: the game's end of a description)
        return super().english(group, row, text, original)

    # ============================================================== the lists
    def option_groups(self, section):
        """An option page's lists, each marked as that page's (``CatalogueGroup.section``)."""
        return [replace(group, section=section) for group in self._option_groups(section)]

    def _option_groups(self, section):
        c = self.catalogue
        G, R = CatalogueGroup, CatalogueRow
        if section == 'profile':
            groups = []
            for key in PROFILE_ORDER:
                if key not in c.profile_options:
                    continue
                if c.modern or key in ('flip_name', 'separator'):
                    groups.append(self.options(key, PROFILE_LABELS[key], c.profile_options[key],
                                               sound='profile.' + key if key.startswith('voice') else None))
            return groups
        if section == 'skill':
            return self.skill_groups()
        if section == 'parameter':
            from koctool.model.editor_labels import DEFENCE, OFFENCE, PARAMETER_HEADINGS
            groups = []
            from koctool.qt.pages.game_labels import LEGACY_DEFENCE, LEGACY_OFFENCE
            parts = () if c.modern else game_captions_keys('parameter_parts', c.assets.profile)
            for side, title, labels in ((0, PARAMETER_HEADINGS[0], OFFENCE), (1, PARAMETER_HEADINGS[1], DEFENCE)):
                # (KOC II draws them from its caption texture: each row its picture there, written anew there. Red /
                # Green keep them as text and draw the Parameter Edit screen's from pictures too, in two pieces (突き
                # then 技): each row its text, and its own piece's picture beside it; 2026-10-21, "Make the Red/Green
                # parameter rows editable from the texture too IF APPLICABLE")
                names = (LEGACY_OFFENCE, LEGACY_DEFENCE)[side]
                if c.parameter_refs[side]:
                    rows = tuple(R(ref, context=text, caption=('parameter_parts', parts.index(names[n]))
                                   if n < len(names) and names[n] in parts else None)
                                 for n, (text, ref) in enumerate(c.parameter_refs[side]))
                else:
                    rows = tuple(R(label=s, context=s, caption=(('offence', 'defence')[side], n)) if c.modern
                                 else R(label=s) for n, s in enumerate(labels))
                groups.append(G(str(side), title, rows))
            return groups
        if section == 'moves':
            from koctool.model import move_availability
            from koctool.model.wrestler_moves import category_buttons, category_label
            # (KOC II: each move whether the game's Move Edit offers it, its badge in the list; the user, 2026-10-22,
            # "Show all the hidden moves in the move lists and have the availability flag and the ability to make
            # them available")
            gate = move_availability.of if c.modern else (lambda ref: None)
            return [G(str(i), category_label(c.details, i, g.title), tuple(R(r, buttons=b) for r, b in zip(g.rows, g.buttons)),
                      ref=g.ref, buttons=category_buttons(c.details, i),
                      move_names=tuple(R(r, availability=gate(r)) for r in names.rows))
                    for i, (g, names) in enumerate(c.moves)]
        if section == 'logic':
            return [G(str(i), g.title, tuple(R(r) for r in g.rows), ref=g.ref) for i, g in enumerate(c.logic)]
        if section == 'parts':
            return self.part_groups()
        return []

    def part_groups(self):
        """Edit Mode's lists (``part_lists``): each row a part's caption picture, written anew in its texture as the
        options' pictures are (Change caption…, its reset arrow); the lists named by their pages' captions."""
        from koctool.model import game_captions
        serial = self.caption_serial()
        groups = game_captions._set(serial).groups
        lists = []
        for key, english, _, entries in part_lists(serial):
            rows, seen = [], set()
            for group, name in entries:
                slot = part_slot(group, name, serial)
                if slot is None or slot in seen:
                    continue
                seen.add(slot)
                rows.append(CatalogueRow(label=groups[slot[0]][3][slot[1]], context=part_english(name, self.catalogue.modern),
                                         caption=slot))
            lists.append(CatalogueGroup(key, english, tuple(rows)))
        return lists

    def options(self, key, title, options, *, sound=None, description=None, extra=()):
        from koctool.model.editor_labels import english_skill_text
        c = self.catalogue
        rows = list(extra)
        for code, ref in options:
            translation = ''
            if key.startswith('skill.') or key in ('tag', 'cut'):
                native = c.read(ref)
                translated = english_skill_text(native)
                if translated != native:
                    translation = translated
            rows.append(CatalogueRow(ref, code=code, context=translation))
            if description:
                lines = tuple(c.skill_descriptions.get((description, code), ()))
                rows.extend(CatalogueRow(r, detail=True) for r in lines)
                for line in lines:              # (each line's hover: its whole description in English)
                    self._description_lines[line] = lines
        if sound in ('profile.voice1', 'profile.voice2'):
            part = sound.split('.')[1]
            return CatalogueGroup(key, title, lambda: tuple(CatalogueRow(ref, code=code)
                                                            for code, ref in self.catalogue.profile_options[part]),
                                  sound=sound, note='Voice names are shared by Voice 1 and Voice 2; Add voice… creates '
                                                    'a new choice.')
        return CatalogueGroup(key, title, tuple(rows), sound=sound)

    def skill_groups(self):
        from koctool.model.editor_labels import II_SKILL_OPTIONS, LEGACY_SKILLS, SKILLS
        c = self.catalogue
        G, R = CatalogueGroup, CatalogueRow
        groups = []

        def literal(index, labels, note=''):
            groups.append(G(f'skill.{index}', SKILLS[index], tuple(R(label=str(s)) for s in labels), note=note))
        if c.modern:
            literal(0, range(6), NUMBER_NOTE)
            # (the settings' values are KOC II's caption pictures, each list's from one shared set: 普通 is one
            # picture wherever a list offers it)
            from koctool.model import game_captions
            values = game_captions.slot_keys('skill_values')
            for i in range(1, 14):
                groups.append(G(f'skill.{i}', SKILLS[i], tuple(
                    R(label=text, context=text, caption=('skill_values', values.index(text)) if text in values else None)
                    for _, text in II_SKILL_OPTIONS[i])))
            for i, key in ((14, 'mode_skill'), (15, 'preset'), (16, 'match_skill'), (17, 'match_skill'), (18, 'match_skill')):
                groups.append(self.options(f'skill.{i}', SKILLS[i], c.skill_options[key], description=key,
                                           extra=(R(label='Free Selection' if i == 15 else 'None'),)))
        else:
            for key in PROFILE_ORDER:
                options = c.profile_options[key]
                if key not in ('flip_name', 'separator'):
                    groups.append(self.options(key, PROFILE_LABELS[key], options,
                                               sound='profile.' + key if key.startswith('voice') else None))
            groups.append(G('skill.0', LEGACY_SKILLS[0], tuple(R(label=str(i)) for i in range(5)), note=NUMBER_NOTE))
            for i, key in ((1, 'critical'), (2, 'strength'), (3, 'strength'), (4, 'breathing'), (5, 'breathing'),
                           (6, 'strength'), (7, 'strength'), (8, 'strength'), (9, 'strength'), (10, 'strength'),
                           (11, 'strength'), (12, 'climbing')):
                groups.append(self.options(f'skill.{i}', LEGACY_SKILLS[i], c.skill_options[key]))
            groups.append(G('skill.13', LEGACY_SKILLS[13], tuple(R(label=str(i)) for i in range(21)), note=NUMBER_NOTE))
            for key, title in (('tag', 'Tagging'), ('cut', 'Breakup')):
                groups.append(self.options(key, title, c.skill_options['speed']))
            groups.append(self.options('composite', 'Special Skills', c.skill_options['composite'], description='composite'))
            for i in range(3):
                groups.append(self.options(f'special.{i}', f'Setting {i + 1}', c.skill_options['special'],
                                           description='special'))
        return groups

    def row_actions(self, group, row):
        if row is None or group is None or not group.sound or row.code in (None, 65535) or row.detail:
            return ()
        # (no Play: the sound plays from its player over the Row frame; 2026-10-21)
        actions = [('Import', 'upload', lambda: self.sound_import_menu(group.sound, row.code, row.ref), True,
                    'Replace this sound from an audio file or another KOC disc')]
        if group.sound in ('profile.voice1', 'profile.voice2'):
            actions.append(('Add voice…', 'plus', lambda: self.add_sound(group.sound, row.code,
                                                                       self.book.value(row.ref)), True,
                            'Add a new voice based on this one'))
        return actions

    def text_row_selected(self, group, row):
        """A row chosen in the table shown (or none): the bar names its list (a move name its move), the side panel
        is its Row frame, with a voice's player or a move name's move over it."""
        sound = group is not None and group.sound and row is not None and row.code not in (None, 65535) \
            and not row.detail
        move = (group is not None and group.section == 'moves' and str(group.key).endswith('.names')
                and row is not None and row.ref is not None)
        self.preview_card.setVisible(bool(sound) or move)
        self.side_filler.setVisible(not (sound or move))    # (the Row frame under the caption, or under the player)
        if not move and self.move_panel is not None:
            self.move_panel.cancel()
        if move:
            self.stop_audio()
            self.show_move_name(row)
            self.set_header(display(self.book.value(row.ref)) or group.title, f'{self.section_title()}  ·  {group.title}')
        elif sound:
            self.show_sound_panel(group.sound, row.code, self.book.value(row.ref) if row.ref is not None else '')
        else:
            self.stop_audio()
            if group is not None:
                self.set_header(*self.list_header(group))
            else:
                self.set_header(self.section_title())
        self.refresh_caption()                  # (a picture option's caption in the Row frame's place)

    # ============================================================ move names
    def show_move_name(self, row):
        """The move a Move Names row names, playing over its Row frame as the Wrestlers page's Moves tab plays a move
        (the user, 2026-10-21: "For Move Names, have the move preview with the actual moves. Like on the wrestler
        edit"): the game's own move by its native table address, on the game's default performer."""
        from koctool.model.move_preview import name_selector
        if self.move_panel is None:
            from koctool.qt.pages.wrestler_preview import PreviewPanel
            self.move_panel = PreviewPanel(self)
            self.move_panel.titles = False          # (the page's bar names the move)
            self.viewer_stack.addWidget(self.move_panel)
        panel = self.move_panel
        self.viewer_stack.setCurrentWidget(panel)
        name = display(self.book.value(row.ref)) or 'Move'
        try:
            selector = name_selector(self.catalogue, row.ref)
        except (ValueError, IndexError, KeyError, StopIteration) as exc:
            panel.cancel()
            panel.show_message('Move Preview Unavailable', str(exc))
            panel.set_status(str(exc))
            return
        context = self._move_context(then=lambda: self._move_ready(row))
        if context is None:
            panel.cancel()
            panel.show_message('Loading Move Preview…', 'Reading the game\'s models and motions for the move preview.')
            return
        panel.show_move(context, context.state, 0, 0, {}, name, autoplay=True, selector=selector)

    def _move_ready(self, row):
        """What the move preview plays from, read: the move named played if its row is still the one chosen."""
        view = self._text_view()
        if view is not None and view.current_row() == row and view.group is not None and \
                str(view.group.key).endswith('.names'):
            self.show_move_name(row)

    def _move_context(self, then=None):
        """What the move preview plays from: the project's wrestlers and the game's default performer, on the game's
        models. The page itself needs none of the models, so they are read in the background the first time a move
        name is chosen, then kept for the project's state; None while they are read (``then`` runs once they are)."""
        token = project_token(self.session)
        if self._move_ctx is not None and self._move_ctx[0] == token:
            return self._move_ctx[1]
        self._move_then = then
        if self._move_task is not None:
            return None
        s = self.session
        iso, edits, files = s.current_iso_path, dict(s.archive_edits), dict(s.replaced_files)
        modern = self.catalogue.modern

        def work(context):
            from types import SimpleNamespace
            from koctool.model.edit_mode_assets import EditModeAssets
            from koctool.model.move_preview_actors import actor_selection
            from koctool.model.wrestler_records import WrestlerRecords
            assets = EditModeAssets.open(iso, edits, files, include_presets=False, progress=context.progress)
            records = WrestlerRecords(assets)
            return SimpleNamespace(assets=assets, records=records, iso=iso, edits=edits, files=files, modern=modern,
                                   state=actor_selection(records, 0))

        def done(context):
            if project_token(self.session) != token:
                return
            self._move_ctx = (token, context)
            then, self._move_then = self._move_then, None
            if then is not None:
                then()

        def failed(exc):
            from concurrent.futures import CancelledError
            if self.move_panel is not None and not isinstance(exc, CancelledError):
                self.move_panel.show_message('Move Preview Unavailable', str(exc))

        def finished():
            self._move_task = None
        self._move_task = run_task(work, done=done, failed=failed, finished=finished)
        return None

    # ============================================================== captions
    def _caption_slot(self):
        """(caption group, slot) of the option list shown, or None (no caption picture of its own)."""
        widget = self.sections.get(self.section)
        if not isinstance(widget, OptionTextPanel) or self.catalogue is None:
            return None
        group = widget.current_group()
        return caption_slot(widget.section, group.key, self.caption_serial()) if group is not None else None

    def _text_view(self):
        """The table shown (a Moves page's Situations or Move Names), or None."""
        widget = self.sections.get(self.section)
        return widget.current_view() if isinstance(widget, ListPanel) else None

    def _row_caption_slot(self):
        """(caption group, slot) of the option selected when the game draws it as a picture, or None."""
        view = self._text_view()
        row = view.current_row() if view is not None else None
        if row is None or row.caption is None or self.catalogue is None:
            return None
        return row.caption

    def _caption_state(self, slot):
        """'changed' (a draft), 'applied' (the project's picture is not the disc's) or ''."""
        if slot in self.caption_drafts:
            return 'changed'
        if slot not in self._caption_states:
            crop = self.captions.crop(*slot) if self.captions is not None else None
            if crop is None or self.model is None:
                return ''                       # (not known yet: the lettering still being read)
            from koctool.model.referee_art import same_picture
            disc, sheet = self.captions.disc(crop.entry), self._caption_sheet(crop.entry)
            self._caption_states[slot] = 'applied' if (disc is not None and sheet is not None and not same_picture(
                sheet.crop(crop.box), disc.crop(crop.box))) else ''
        return self._caption_states[slot]

    def _caption_sheet(self, entry):
        """The project's caption texture as a picture (read once per project state)."""
        if entry not in self._caption_sheets:
            from koctool.model import referee_art
            try:
                self._caption_sheets[entry] = referee_art.sheet_image(bytes(self.model.assets.text.read(entry + 1)))
            except Exception:
                self._caption_sheets[entry] = None
        return self._caption_sheets[entry]

    def _caption_now(self, slot, crop):
        """A caption's band as it will be: the draft, else the project's (a caption the game draws from others'
        pictures, as long as it has none of its own: those pictures as they will be)."""
        if slot in self.caption_drafts:
            return self.caption_drafts[slot][1]
        sheet = self._caption_sheet(crop.entry)
        if sheet is not None and self._made(slot):
            from koctool.model import caption_art
            sheet = sheet.copy()
            for other, (_, picture) in self.caption_drafts.items():
                piece = self.captions.crop(*other)
                if piece is not None and piece.entry == crop.entry and picture is not None:
                    sheet.paste(picture, piece.box[:2])
            return caption_art.MADE[crop.group](sheet)
        return sheet.crop(crop.box) if sheet is not None else None

    def _made(self, slot):
        """The pieces (as the list names them now) a caption is drawn from while it has no picture of its own —
        Red / Green's 返しスタイル: 返し, the スタイル of ファイトスタイル — else []."""
        from koctool.model import caption_art
        if slot is None or slot[0] not in caption_art.MADE or slot in self.caption_drafts or self.captions is None:
            return []
        if self._caption_state(slot) == 'applied':
            return []                           # (its own picture in the project)
        widget = self.sections.get(self.section)
        section = widget.section if isinstance(widget, OptionTextPanel) else 'skill'
        names = []
        for (group, name), start in LEGACY_COMPOSITES.get(section, {}).get('reversal_probability', ()):
            keys = game_captions_keys(group, self.caption_serial())
            text = self.slot_text((group, keys.index(name))) if name in keys else None
            names.append(f'the スタイル of {text}' if start is not None else text or name)
        return names

    def _caption_shown(self, picture, crop):
        """The part of a caption's band to show: its lettering's columns with a margin (a band is its whole
        column, up to 512 wide)."""
        import numpy as np
        pixels = np.asarray(picture.convert('RGBA'))
        empty = np.asarray(self.captions.empty(crop), dtype=pixels.dtype)
        used = np.flatnonzero((pixels != empty).any(-1).any(0))
        if not len(used):
            return picture.crop((0, 0, min(picture.width, 120), picture.height))
        return picture.crop((max(0, int(used[0]) - 8), 0, min(picture.width, int(used[-1]) + 9), picture.height))

    def refresh_caption(self):
        """The Caption frame (one size on every list of every section, in all three games: a list without a caption
        picture has it empty and its button disabled), and a picture option's caption in its Row frame's place.
        Every caption with its English on hover."""
        widget = self.sections.get(self.section)
        shown = isinstance(widget, OptionTextPanel) and self.catalogue is not None
        self.caption_card.show()
        group = widget.current_group() if isinstance(widget, ListPanel) else None
        slot = self._caption_slot()
        self._show_caption(self.caption_card, slot)
        self.caption_row.setToolTip(f'{group.title}: the list\'s name as the game\'s edit screens show it, a picture '
                                    f'in its caption texture' if shown and group is not None else
                                    'Game Text\'s own lists have no caption picture')
        if shown and group is not None and slot is not None:
            self.caption_picture.setToolTip(self.rail_tip(group, widget.section))
            made = self._made(slot)
            if made:            # (返しスタイル without a picture of its own: what the game draws instead)
                self.caption_picture.setToolTip(
                    f'{self.rail_tip(group, widget.section)}\nThe game draws this caption from '
                    + ', then '.join(made) + ' until it has a picture of its own.')
            self.caption_card.change.setToolTip('\n'.join(
                ['Write this caption into the game\'s picture of it, in its lettering', *(
                    ['It gets a picture of its own (the game drew it from ' + ' and '.join(made) + '): the '
                     'Skill Edit screen draws it from there.'] if made else []),
                 *self._composite_notes(widget, slot)]))
        slot = self._row_caption_slot() if shown else None
        if slot is not None:
            from koctool.model import game_captions
            view = self._text_view()
            row = view.current_row()
            frame = self.row_caption
            serial = self.caption_serial()
            groups = game_captions._set(serial).groups
            english = self.english(view.group, row, self.label_text(row, True), True) or row.label
            frame.title.setText(self.slot_text(slot) or row.label)
            frame.original.setText(f'Original: {groups[slot[0]][3][slot[1]]}')
            texted = row.ref is not None        # (its Row frame above names it: this frame is only its picture)
            frame.heading.setVisible(texted)
            frame.title.setVisible(not texted)
            frame.original.setVisible(not texted)
            self._show_caption(frame, slot)
            for part in (frame.title, frame.original, frame.picture):
                part.setToolTip(english)
            frame.row.setToolTip(f'{english}: the option\'s name as the game\'s edit screens show it, a picture in '
                                 f'its caption texture')
            from koctool.model.editor_labels import II_SKILL_OPTIONS
            key = game_captions.slot_keys(slot[0], serial)[slot[1]]
            notes = []
            if slot[0] == 'skill_values' and sum(any(text == key for _, text in options)
                                                 for options in II_SKILL_OPTIONS.values()) > 1:
                notes.append('The game draws this one picture in every list that offers it: changing it changes it '
                             'in each.')
            if slot[0] == 'parameter_parts':        # (Red / Green: a parameter's name in two pieces)
                users = sum(r.caption == slot for g in self.option_groups('parameter') for r in g.items())
                if users > 1:
                    notes.append('Offence and defence share this picture: changing it changes both.')
                side = view.group.key if view.group is not None else '0'
                position = next((n for n, r in enumerate(view.group.items()) if r is row), 0) if view.group else 0
                suffix = ('Moves' if side == '0' and position < 5 else 'Defence' if side == '1' else None)
                if suffix:
                    piece = self.slot_text(('parameter_parts', game_captions.slot_keys(slot[0], serial).index(suffix)))
                    notes.append(f'The Parameter Edit screen draws {piece or suffix} after it (a picture of its own).')
            if widget.section == 'parts':           # (Red / Green's 顔: one picture on two pages)
                pages = [self.rail_title(g, 'parts') for g in self.option_groups('parts')
                         if any(r.caption == slot for r in g.items())]
                if len(pages) > 1:
                    notes.append(f'The game shows this one picture on the {" and ".join(pages)} pages: changing it '
                                 f'changes it on each.')
            frame.change.setToolTip('\n'.join(['Write this caption into the game\'s picture of it, in its lettering',
                                               *notes]))
        self._show_text_editor()

    def _show_caption(self, frame, slot):
        """A Caption frame showing ``slot``'s picture as it will be (None: the list has no caption picture)."""
        crop = self.captions.crop(*slot) if slot is not None and self.captions is not None else None
        frame.change.setToolTip('Write this caption into the game\'s picture of it, in its lettering')
        if slot is None:
            frame.picture.set_text('No caption picture')
            frame.picture.setToolTip('The game shows this list without a caption picture of its own.')
            frame.change.setEnabled(False)
            frame.row.set_state('', resettable=False)
            return
        if self.captions is None:
            self._read_captions()
            frame.picture.set_text('Reading the game\'s lettering…')
        elif crop is None:
            frame.picture.set_text('This caption cannot be told apart in its texture')
        frame.picture.setToolTip('')
        frame.change.setEnabled(crop is not None and not self.busy)
        now = self._caption_now(slot, crop) if crop is not None else None
        if now is not None:
            frame.picture.set_image(self._caption_shown(now, crop))
        state = self._caption_state(slot) if crop is not None else ''
        if crop is not None and self._made(slot):
            # (drawn from other captions' pictures: tinted as they are; nothing of its own to reset)
            states = [self._caption_state(piece) for piece, _ in
                      legacy_pieces('skill', 'reversal_probability', self.caption_serial()) or ()]
            state = 'changed' if 'changed' in states else 'applied' if 'applied' in states else ''
            frame.row.set_state(state, resettable=False)
            return
        frame.row.set_state(state, resettable=bool(state))

    def _composite_notes(self, widget, slot):
        """Change caption's notes for a caption the game also draws (whole or part) in another list's, while that
        one has no picture of its own."""
        notes = []
        serial = self.caption_serial()
        for key in LEGACY_COMPOSITES.get(widget.section, {}):
            group = next((g for g in widget.rail.groups if str(g.key) == key), None)
            if not self._made(caption_slot(widget.section, key, serial)):
                continue
            for piece, start in legacy_pieces(widget.section, key, serial) or ():
                if piece == slot and group is not None:
                    shown = self.caption_text(widget.section, group) or group.title
                    notes.append(f'The game also draws {"its スタイル" if start is not None else "it"} in {shown}\'s '
                                 f'caption: changing it changes that one too.')
        return notes

    def _read_captions(self):
        """The game's lettering, read in the background once (then from the label cache)."""
        if self.captions is not None or self._captions_task is not None or self.model is None or self.captions_error:
            return                              # (read, being read, or failed: said where it is wanted, not retried)
        from koctool.model import caption_art
        text, iso = self.model.assets.text, self.model.iso
        edits, files, serial = dict(self.session.archive_edits), dict(self.session.replaced_files), self.caption_serial()

        def work(context):
            from koctool.model import game_captions
            try:                                # (the areas captions were written in, with their textures' reading)
                areas = game_captions.areas(iso, edits, files, serial)
            except Exception:
                areas = {}
            return caption_art.load(text, iso), areas

        def done(result):
            self.captions, self._caption_areas = result
            self.captions_error = '' if self.captions is not None else 'this disc\'s archive is not one the tool reads'
            self._captions_changed()            # (the picture options' tints too)

        def failed(exc):
            self.captions_error = str(exc) or type(exc).__name__
            for frame in (self.caption_card, self.row_caption):
                frame.picture.set_text('The game\'s lettering could not be read')
                frame.picture.setToolTip(str(exc))
            self.refresh_caption()              # (a screen's part chosen: its frame says so)
            self.window.toast(f'The game\'s lettering could not be read: {self.captions_error}', 'warning')

        def finished():
            self._captions_task = None
            toast, self._captions_toast = self._captions_toast, None
            if toast is not None:               # (the reading done: its toast gone)
                try:
                    toast.dismiss()
                except RuntimeError:            # (closed already)
                    pass

        def announce():                         # (a reading that takes a while — read anew, not from the cache —
            if self._captions_task is not None and self._captions_toast is None:    # said in the bottom-right
                self._captions_toast = self.window.toast(   # corner until it is done: the user, 2026-10-30)
                    'Reading the game\'s lettering… the words in its pictures can be written once it is done.',
                    'info', timeout=0)
        self._captions_toast = None
        self._captions_task = run_task(work, done=done, failed=failed, finished=finished)
        QTimer.singleShot(800, announce)

    def change_caption(self, slot=None):
        """Write a caption anew (``slot``; the option list's when None), into the game's picture of it (the Referees
        page's name dialog, with the area of its band the letters stand inside — its bar's face as the game maps the
        captions, unless set otherwise — and the Appearance screen's mapping: caption_dialogs)."""
        slot = self._caption_slot() if slot is None else slot
        crop = self.captions.crop(*slot) if slot is not None and self.captions is not None else None
        if crop is None or self.model is None or self.busy:
            return
        from koctool.model import caption_mapping, referee_art
        from koctool.qt.pages.caption_dialogs import CaptionDialog, GameMappingDialog
        text = self.slot_text(slot) or crop.text
        captions = self.captions
        screen = caption_mapping.screen_of(crop.group, crop.slot)
        whole = (0, 0, *crop.size)

        def default():
            return caption_mapping.area(crop, self.caption_mapping_now(screen, crop.slot)) or whole

        def backdrop():
            return caption_mapping.backdrop(crop, self._bars(screen), self.caption_mapping_now(screen, crop.slot))

        def edit_mapping():
            band = dialog.picture if dialog.picture is not None else self._caption_now(slot, crop)
            disc = caption_mapping.read(self._disc_executable(), screen, crop.slot) or \
                caption_mapping.SCREENS[screen].stock
            window = GameMappingDialog(self, screen, crop, band, self._bars(screen),
                                       self.caption_mapping_now(screen, crop.slot),
                                       self._project_mapping(screen, crop.slot), disc)
            if not window.exec() or window.mapping is None:
                return False
            self._set_mapping(screen, crop.slot, window.mapping)
            return True
        editable = screen is not None and self._project_mapping(screen, crop.slot) is not None
        area = self._caption_area_drafts[slot] if slot in self._caption_area_drafts else self._caption_areas.get(slot)
        dialog = CaptionDialog(self, referee_art.Crop(crop.entry, crop.box),
                               bytes(self.model.assets.text.read(crop.entry + 1)), text, self._caption_now(slot, crop),
                               self._caption_sheet(crop.entry),
                               render=lambda typed, at: captions.render(crop, typed, None if at == whole else at),
                               unwritten=lambda typed: captions.unwritten(typed, crop), area=area, default=default,
                               backdrop=backdrop,
                               mapping_note=(lambda: self._mapping_words(screen, crop.slot)) if editable else None,
                               edit_mapping=edit_mapping if editable else None,
                               title='Change Caption', placeholder='Caption', action='Change caption',
                               note='The caption is written into the game\'s picture of it, in the lettering of its own '
                                    'captions.' + (' The game shows its box alone: a longer caption is narrowed to it.'
                                                   if captions.groups[crop.group].boxed else ''))
        if dialog.exec() and dialog.picture is not None:
            self._set_caption(slot, crop, dialog.written, dialog.picture, dialog.area)

    def _set_caption(self, slot, crop, text, picture, area=None):
        from koctool.model.referee_art import same_picture
        sheet = self._caption_sheet(crop.entry)
        if sheet is not None and same_picture(picture, sheet.crop(crop.box)):
            self.caption_drafts.pop(slot, None)          # (what the project has already)
            self._caption_area_drafts.pop(slot, None)
        else:
            self.caption_drafts[slot] = (text, picture)
            self._caption_area_drafts[slot] = area
        self._captions_changed()
        self.changed()

    # (the game's mapping of a screen's captions: model.caption_mapping)
    def _project_executable(self):
        """KOC II's executable as the project has it (None: Red / Green, or none)."""
        if self.model is None or self.caption_serial() is not None:
            return None
        return getattr(self.model.assets, 'executable', None)

    def _disc_executable(self):
        assets = self.model.assets if self.model is not None else None
        return getattr(assets, 'original_executable', None) or self._project_executable()

    def _project_mapping(self, screen, slot=None):
        """A screen's caption mapping (its caption ``slot``'s) as the project's executable draws it (None: not to be
        changed — its code there is not the game's, or the screen's mapping is not known to be set by code)."""
        from koctool.model import caption_mapping
        return caption_mapping.read(self._project_executable(), screen, slot)

    def _drafted(self):
        """The project's executable with the mapping drafts in (in the order they were set)."""
        if self._drafted_exe is None:
            from koctool.model import caption_mapping
            exe = self._project_executable()
            for (screen, unit), mapping in self.mapping_drafts.items():
                exe = caption_mapping.patched(exe, mapping, screen, unit[0] if unit else None)
            self._drafted_exe = exe
        return self._drafted_exe

    def caption_mapping_now(self, screen, slot=None):
        """A screen's caption mapping (its caption ``slot``'s) as it will be: with the drafts, else the project's,
        else the disc's."""
        from koctool.model import caption_mapping
        if screen is None or screen not in caption_mapping.SCREENS:
            return None
        if self.mapping_drafts:
            drafted = caption_mapping.read(self._drafted(), screen, slot)
            if drafted is not None:
                return drafted
        return self._project_mapping(screen, slot) or caption_mapping.SCREENS[screen].stock

    def _set_mapping(self, screen, slot, mapping):
        """A screen's caption mapping drafted (its caption ``slot``'s unit; its shared numbers for its other captions
        too): every draft dropped when they leave the executable as the project has it."""
        from koctool.model import caption_mapping
        key = (screen, caption_mapping.unit(screen, slot))
        self.mapping_drafts.pop(key, None)
        self.mapping_drafts[key] = mapping
        self._drafted_exe = None
        if self._drafted() == self._project_executable():
            self.mapping_drafts.clear()         # (what the project has already)
            self._drafted_exe = None
        self._captions_changed()
        self.changed()

    def _mapping_words(self, screen, slot=None):
        """How the game draws a screen's captions, in words (Change Caption's line)."""
        from koctool.model import caption_mapping
        m = self.caption_mapping_now(screen, slot)
        disc = caption_mapping.read(self._disc_executable(), screen, slot)
        drawn = '1:1' if not m.scaled else f'{m.span} texels in {m.width} pixels'
        project = self._project_mapping(screen, slot)
        state = ('not applied yet' if m != project else 'the disc\'s' if m == disc else 'changed in the project')
        return f'Game mapping: {drawn}, texels {m.start}–{m.start + m.span} from screen x {m.x} ({state}).'

    def _bars(self, screen):
        """The texture of the bars under a screen's captions as the project has it (a picture), or None."""
        from koctool.model import caption_mapping, referee_art
        info = caption_mapping.SCREENS.get(screen)
        texture = info.bar[0] if info is not None and info.bar is not None else None
        if texture is not None and texture not in self._bar_sheets:
            try:
                self._bar_sheets[texture] = referee_art.sheet_image(bytes(self.model.assets.text.read(texture + 1)))
            except Exception:
                self._bar_sheets[texture] = None
        return self._bar_sheets.get(texture)

    def reset_caption(self, slot=None):
        """A caption (``slot``; the option list's when None) back to the game's: a draft dropped, or the disc's
        picture drafted over an applied one."""
        slot = self._caption_slot() if slot is None else slot
        crop = self.captions.crop(*slot) if slot is not None and self.captions is not None else None
        if crop is None:
            return
        if slot in self.caption_drafts:
            self.caption_drafts.pop(slot)
            self._caption_area_drafts.pop(slot, None)
        else:
            disc = self.captions.disc(crop.entry)
            if disc is not None:
                self.caption_drafts[slot] = (crop.text, disc.crop(crop.box))
                self._caption_area_drafts[slot] = None
        self._captions_changed()
        self.changed()

    def _captions_changed(self):
        """The option lists' names again, and the picture options' (a caption written, applied, or read from the
        textures)."""
        for widget in self.sections.values():
            if isinstance(widget, OptionTextPanel):
                widget.refresh_titles()
                for view in widget.views():
                    view.model.refresh_rows()
        widget = self.sections.get(self.section)
        if isinstance(widget, OptionTextPanel) and widget.current_group() is not None and \
                self._text_view() is widget.rows:       # (a move name's bar names its move)
            self.set_header(*self.list_header(widget.current_group()))
        self.refresh_caption()

    def _show_text_editor(self):
        """The Row frame of the table shown (each table's is in the side panel), or a picture option's caption in its
        place."""
        view = self._text_view()
        pictured = self._row_caption_slot() is not None
        row = view.current_row() if view is not None else None
        # (a picture alone: its frame in the Row frame's place; a text the screen also draws as a picture (Red /
        # Green's parameters): the Row frame, the picture's frame under it)
        active = getattr(view, 'editor', None) if not pictured or (row is not None and row.ref is not None) else None
        for editor in list(self._text_editors):
            try:
                editor.setVisible(editor is active)
            except RuntimeError:                # (a section rebuilt for another game: its editor gone)
                self._text_editors.remove(editor)
        self.row_caption.setVisible(pictured)

    # ------------------------------------------------------------ staging
    def caption_pending(self, drafts):
        """``drafts`` with the captions written: their pictures, by texture and band (staged into the caption
        textures)."""
        for slot, (_, picture) in self.caption_drafts.items():
            crop = self.captions.crop(*slot) if self.captions is not None else None
            if crop is not None:
                drafts[CaptionKey(crop.entry, crop.box)] = picture
        for (screen, unit), mapping in self.mapping_drafts.items():
            drafts[MappingKey(screen, unit)] = mapping
        return drafts

    def stage_captions(self, model, pictures, edits, files, mappings=None):
        """The captions written (``pictures``: (texture, band) -> picture) staged over ``edits`` / ``files``, and the
        game's mapping of screens' captions (``mappings``: (screen, unit) -> caption_mapping.Mapping, in the order they
        were set) into its executable (over its text's edits to it, where there are some)."""
        if mappings:
            from koctool.model import caption_mapping
            from koctool.projects.file_replacement import FileReplacement
            key = model.assets.executable_key
            exe = files[key].to_bytes() if key in files else model.assets.executable
            for (screen, unit), mapping in mappings.items():
                exe = caption_mapping.patched(exe, mapping, screen, unit[0] if unit else None)
            files = {**files, key: FileReplacement(exe)}
        if not pictures:
            return edits, files
        from koctool.model import caption_art
        edits, files = caption_art.stage(model.assets.text, self.captions, pictures, edits, files)
        # (Red / Green's 返しスタイル given a picture of its own: the Skill Edit screen's layout draws it from its
        # cell; the cell the disc's again, the layout is too)
        made = self.captions.crop('reversal_style', 0) if self.caption_serial() else None
        if made is not None and (made.entry, made.box) in pictures:
            from koctool.model import reversal_style
            from koctool.model.referee_art import same_picture
            disc = self.captions.disc(made.entry)
            written = disc is None or not same_picture(pictures[(made.entry, made.box)], disc.crop(made.box))
            edits, files = reversal_style.stage_layout(model.assets.text, model.assets.profile, written,
                                                       edits, files)
        return edits, files

    def discard_captions(self):
        if self.caption_drafts or self.mapping_drafts:
            self.caption_drafts.clear()
            self._caption_area_drafts.clear()
            self.mapping_drafts.clear()
            self._drafted_exe = None
            self._captions_changed()

    def _commit(self, edits, files):
        # (the captions written are known by their text from now on, not read back off their pictures: here, and on
        # every page — Edit Mode's lists — through the captions' reading of their texture as it now is; the areas
        # they were written in kept with it)
        written = {slot: text for slot, (text, _) in self.caption_drafts.items()}
        for slot, text in written.items():
            self._caption_texts[slot] = text
            area = self._caption_area_drafts.get(slot)
            if area is None:
                self._caption_areas.pop(slot, None)
            else:
                self._caption_areas[slot] = area
        self._caption_sheets, self._caption_states = {}, {}
        if written:
            from koctool.model import game_captions
            from koctool.qt.pages import game_labels
            s, serial = self.session, self.caption_serial()
            try:
                every_edit, every_file = {**s.archive_edits, **edits}, {**s.replaced_files, **files}
                game_captions.remember(s.current_iso_path, every_edit, every_file, written,
                                       game_labels.captions_of(serial), serial)
                game_captions.remember_areas(s.current_iso_path, every_edit, every_file, self._caption_areas, serial)
            except Exception:                   # (unreadable: the pictures are read back instead)
                pass
        super()._commit(edits, files)

    # ================================================================ audio
    @property
    def assets(self):
        return self.catalogue.assets if self.catalogue is not None else None

    def show_sound_panel(self, key, code, name, shown=None):
        """A sound in the player (``code``: its bank's code; ``shown``: the ID the entry shows)."""
        self.stop_audio()
        shown = code if shown is None else shown
        self.set_header(display(name) or 'Sound', f'Sound ID {shown:04X}')
        self.viewer_stack.setCurrentWidget(self.sound_card)
        self.sound_title.setText(f'{display(name)} · {shown:04X}' if code != 65535 else 'None')
        self._sound_shown = shown
        self.audio.unload()
        self._sound_key = (key, code)
        # Decoded at once, so it is ready to play the moment it is asked for (the user, 2026-10-21: "When selecting
        # an audio track record in the edit mode part, ensure that it decodes and is ready for playback").
        self._prepare_sound(key, code, name)

    def _prepare_sound(self, key, code, name, play=False):
        """The sound decoded in the background (or taken from those decoded for this project state) and loaded
        into the player; played when ``play`` (or when asked while it decoded)."""
        self._audio_cancel.set()
        self._audio_cancel = cancelled = Event()
        self._play_when_ready = play
        if code == 65535 or self.model is None:
            return
        cache_key = (key, code, project_token(self.session))
        cached = self._audio_cache.get(cache_key)
        if cached is not None:
            self._audio_cache.move_to_end(cache_key)
            self._sound_loaded(cached, name, code)
            return
        details = self.catalogue.details
        iso, edits, files = self.session.current_iso_path, dict(self.session.archive_edits), dict(self.session.replaced_files)
        self.sound_title.setText(f'{display(name)} · {getattr(self, "_sound_shown", code):04X} · decoding…')

        def work(context):
            from koctool.model.wrestler_audio import prepare_audio
            return prepare_audio(details, key, code, iso, edits, files, cancelled)

        def done(result):
            if cancelled.is_set() or result is None:
                return
            self._audio_cache[cache_key] = result
            while len(self._audio_cache) > 24:  # (the last two dozen sounds heard)
                self._audio_cache.popitem(last=False)
            self._sound_loaded(result, name, code)

        def failed(exc):
            if not cancelled.is_set():
                self.sound_title.setText(f'Audio preview: {exc}')
        run_task(work, done=done, failed=failed)

    def _sound_loaded(self, result, name, code):
        pcm, rate = result
        self.sound_title.setText(f'{display(name)} · {getattr(self, "_sound_shown", code):04X}')
        self.audio.load(pcm, rate)
        if self._play_when_ready:
            self._play_when_ready = False
            self.audio.toggle()

    def stop_audio(self):
        self._audio_cancel.set()
        if hasattr(self, 'audio'):
            self.audio.unload()
        if getattr(self, 'move_panel', None) is not None:      # (a move name's move, and its voice)
            self.move_panel.cancel()

    # ====================================================== voice operations
    def _ready_for_operation(self):
        if self._op_running:
            self.window.toast('Wait for the current operation to finish.', 'warning')
            return False
        if self.has_pending():
            if self.window.ask('Apply Changes First', 'This operation changes the project directly. Your unapplied '
                               'Game Text changes will be applied first.', ('Apply and continue', 'Cancel'), 0) != 0:
                return False
            if not self.apply_pending():
                return False
        return True

    def run_operation(self, title, work, done):
        """Run ``work(context, model)`` on the project as it is (pending edits applied first); ``done(result)``
        commits on the UI thread."""
        if not self._ready_for_operation() or self._op_running:
            return
        session = self.session
        snapshot = self.snapshot_session()
        token = project_token(session)
        self._op_running = True
        self.window.show_task(f'{title}…')

        def task(context):
            snapshot.bind(context)
            return work(context, self.load(context))

        def on_done(result):
            if project_token(session) != token:
                self.window.error(title, 'The project changed while this operation ran. Nothing was applied; try again.')
                return
            done(result)

        def failed(exc):
            from concurrent.futures import CancelledError
            if not isinstance(exc, CancelledError):
                self.window.error(title, str(exc))

        def finished():
            self._op_running = False
            self.window.show_task(None)
            self.refresh_buttons()
        run_task(task, done=on_done, failed=failed, finished=finished)

    def commit_project(self, edits, files, *, message=''):
        """Stage files in the session and read the project again."""
        EditorPage._commit(self, edits, files)
        if message:
            self.window.toast(message, 'success')

    def sound_import_menu(self, key, code, ref):
        menu = QMenu(self)
        menu.addAction('From audio file…', lambda: self.import_sound_file(key, code))
        menu.addAction('From another game…', lambda: self.import_sound_source(key, code, ref))
        from PyQt6.QtGui import QCursor
        menu.exec(QCursor.pos())

    def import_sound_file(self, key, code):
        path, _ = QFileDialog.getOpenFileName(self, 'Import Sound', '',
                                              'Audio (*.wav *.mp3 *.flac *.ogg *.adx *.vag *.adpcm);;All files (*.*)')
        if not path:
            return

        def read():
            from koctool.conversion.audio_conversion import decode_audio
            pcm, info = decode_audio(path, raw_rate=48000)
            return pcm, info.sample_rate
        self.import_sound(key, code, read, path)

    def import_sound_source(self, key, code, ref):
        from koctool.qt.pages.edit_mode_dialogs import SoundSourceDialog
        dialog = SoundSourceDialog(self, key, code, ref)
        if not dialog.exec() or dialog.result_value is None:
            return
        reader, path, name = dialog.result_value
        if name is not None:
            name = text_width.convert(name, self.widths.width)
        self.import_sound(key, code, reader, path, name_ref=ref if name is not None else None, name=name)

    def import_sound(self, key, code, read, source_label, *, name_ref=None, name=None):
        iso = self.session.current_iso_path

        def work(context, model):
            from koctool.model.part_sound_import import prepare_sound_import, sound_target
            from koctool.projects.file_replacement import FileReplacement
            context.progress('Converting and validating the imported sound…', None)
            pcm, rate = read()
            proposals, executable, imported = prepare_sound_import(model.assets, key, code, iso, dict(context.edits),
                                                                   dict(context.files), pcm, rate, source_label,
                                                                   name_ref=name_ref, name=name)
            archive, indices, _ = sound_target(model.catalogue.details, key, code)
            edits, files = {}, {}
            for path, edit, plan in proposals:
                if plan is None:
                    continue
                if path == '/DATA/' + archive:
                    previous = dict(context.edits).get(path)
                    before = previous.replacements if previous else {}
                    for i in indices:
                        value = edit.replacements.get(i)
                        if value is not None and value is not before.get(i):
                            edit.replacements[i] = replace(value, row_keys=tuple(dict.fromkeys(
                                (*value.row_keys, ('sound', key, code)))))
                edits[path], files[path] = edit, plan
            if executable is not None:
                files[model.assets.executable_key] = FileReplacement(executable)
            return edits, files, imported

        def done(result):
            edits, files, imported = result
            self.commit_project(edits, files, message='Sound imported' + (' with its name' if imported is not None else '')
                                                      + '. Save the project to keep it.')
        self.run_operation('Importing Sound', work, done)

    def add_sound(self, key, code, name):
        from koctool.qt.pages.edit_mode_dialogs import AddSoundDialog
        if code == 65535:
            self.window.toast('Select a real sound as the starting point.', 'warning')
            return
        dialog = AddSoundDialog(self, key, code, name)
        if not dialog.exec() or dialog.value is None:
            return
        new_name = dialog.value
        iso = self.session.current_iso_path

        def work(context, model):
            from koctool.model.sound_additions import prepare_add
            from koctool.projects.file_replacement import FileReplacement
            context.progress('Adding and validating sound files…', None)
            proposals, exe, new_code, index = prepare_add(model.catalogue, key, code, new_name, iso,
                                                          dict(context.edits), dict(context.files))
            edits, files = {}, {}
            for path, edit, plan in proposals:
                edits[path], files[path] = edit, plan
            if exe != model.assets.executable:
                files[model.assets.executable_key] = FileReplacement(exe)
            return edits, files, new_code

        def done(result):
            edits, files, new_code = result
            self.commit_project(edits, files, message=f'Added sound {new_code:04X}. Import audio into the new entry, '
                                                      'then save the project.')
        self.run_operation('Adding Sound', work, done)
