"""Where KOC II's code sets each edit screen's caption sprites (model.caption_mapping's screens): the instructions
that set a caption's screen x, its width on the screen and the strip of its texture it draws, traced 2026-10-25/26 in
the executable and every one checked against the disc's word (scratch caption_mapping/: agent_sites.py, made into this
by make_sites.py; verify_sites.py). An instruction holds (-value if ``negate`` else value) + ``offset``: an x's offset
the slide the code adds at rest, a strip's the list's column; 'end' is the strip's absolute end (start + span). Also
each screen's bar (its face on the screen; per row where the bars differ), the captions it draws of its groups and the
texture rows it draws of them. Not tested in an emulator.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Site:
    """An instruction that sets one of a caption sprite's numbers (``field``: 'x', 'width', 'start', 'span' or 'end'):
    ``encoding`` 'lui_float' (the top half of a float: rt), 'addiu' (rt = rs + the number), 'move_zero' (rt = zero
    while the number is 0, else addiu rt, zero, ...), 'data_word' (a word of the executable's data), 'fixed' (a store
    of zero: the number cannot change) or 'kept' (an adder the numbers go through: checked, never written); ``slots``:
    the captions it is for (None: every one the screen draws); ``word``: the disc's."""
    address: int
    field: str
    encoding: str
    rt: int = 0
    rs: int = 0
    offset: int = 0
    negate: bool = False
    slots: tuple = None
    word: int = None


@dataclass(frozen=True)
class Mapping:
    """A caption sprite: the strip of its list's column it shows (``start`` texels in, ``span`` wide) drawn from
    screen x ``x`` (its left, at rest), ``width`` pixels wide."""
    x: int
    width: int
    start: int = 0
    span: int = 256

    @property
    def scaled(self):
        """Whether the strip is drawn at another width than its own (the game then drops or doubles columns)."""
        return self.width != self.span


@dataclass(frozen=True)
class Screen:
    title: str
    groups: dict            # caption group -> the first texel of its column (a strip counts from it)
    stock: Mapping          # as the disc's code draws them (the first of its captions with sites of their own)
    face: tuple = None      # the bar's face on the screen (left, right); None: the strip's all
    face_rows: dict = field(default_factory=dict)   # slot -> its bar's face, where the bars differ (Parameters)
    face_on_strip: bool = False     # ``face`` in the strip's own texels (the attire tabs: the tab is its bar)
    bar: tuple = None       # the bar drawn under each caption: (texture, screen x, width, texels wide), rows 0-24
    column: int = 256       # how wide each list's column of the caption texture is (a strip stays inside it)
    slots: tuple = None     # the captions of its groups it draws (None: all)
    rows: tuple = None      # the texture rows it draws of them (v0, v1; None: the tool's band)
    sites: tuple = ()

    @property
    def editable(self):
        return any(site.encoding not in ('fixed', 'kept') for site in self.sites)


SCREENS = {
    'appearance': Screen('Appearance (parts lists)', {'match_parts': 0, 'entrance_parts': 256}, Mapping(-58, 256), face=(10 + 4 * 120 / 216, 10 + 210 * 120 / 216), bar=(0x66F, 10, 120, 216), sites=(
        Site(0x15C908, 'x', 'lui_float', rt=1, word=0x3C01C268),
        Site(0x15CA18, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x15C994, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x15C85C, 'start', 'move_zero', rt=22, word=0x0000B02D),
        Site(0x15C8FC, 'start', 'addiu', rt=6, offset=256, word=0x24060100),
        Site(0x15C9D8, 'span', 'addiu', rt=30, rs=22, word=0x26DE0100),
        Site(0x15C99C, 'span', 'addiu', rt=11, rs=9, word=0x252B0100))),
    'edit_menu': Screen('Edit menu', {'tabs': 0}, Mapping(20, 256), face=(40 + 4, 40 + 210), bar=(0x66F, 40, 216, 216), sites=(
        Site(0x151A6C, 'x', 'addiu', rt=5, word=0x24050014),
        Site(0x152F64, 'x', 'lui_float', rt=1, word=0x3C0141A0),
        Site(0x151A70, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x1517FC, 'start', 'move_zero', rt=17, word=0x0000882D),
        Site(0x151A40, 'start', 'addiu', rt=3, offset=256, word=0x24030100),
        Site(0x151A7C, 'span', 'addiu', rt=11, rs=17, word=0x262B0100))),
    'profile': Screen('Profile', {'profile': 0}, Mapping(59, 256), face=(83 + 4 * 200 / 216, 83 + 210 * 200 / 216), bar=(0x66F, 83, 200, 216), sites=(
        Site(0x1551E4, 'x', 'addiu', rt=5, word=0x2405003B),
        Site(0x1562E4, 'x', 'lui_float', rt=1, word=0x3C01426C),
        Site(0x1551F8, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x155200, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x15632C, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x1563F4, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x155204, 'end', 'addiu', rt=11, word=0x240B0100),
        Site(0x15633C, 'end', 'addiu', rt=8, word=0x24080100),
        Site(0x1563F8, 'end', 'addiu', rt=8, word=0x24080100))),
    'attire_tabs': Screen('Appearance (attire tabs)', {'attire': 0}, Mapping(399, 100, 0, 100), face=(36, 100), face_on_strip=True, column=100, sites=(
        Site(0x15B530, 'x', 'addiu', rt=5, slots=(0,), word=0x2405018F),
        Site(0x15B568, 'x', 'addiu', rt=5, slots=(1,), word=0x24050200),
        Site(0x15B51C, 'width', 'addiu', rt=7, slots=(0,), word=0x24070064),
        Site(0x15B554, 'width', 'addiu', rt=7, slots=(1,), word=0x24070064),
        Site(0x15B524, 'start', 'move_zero', rt=9, slots=(0,), word=0x0000482D),
        Site(0x15B55C, 'start', 'move_zero', rt=9, slots=(1,), word=0x0000482D),
        Site(0x15B52C, 'end', 'addiu', rt=11, slots=(0,), word=0x240B0064),
        Site(0x15B564, 'end', 'addiu', rt=11, slots=(1,), word=0x240B0064))),
    'colour_cells': Screen('Appearance (colour rows)', {'base_colours': 0, 'part_colours': 128}, Mapping(36, 128, 0, 128), face=(24 + 2, 24 + 363), column=128, sites=(
        Site(0x15971C, 'x', 'addiu', rt=16, rs=3, offset=-24, word=0x2470000C),
        Site(0x159724, 'width', 'addiu', rt=6, word=0x24060080),
        Site(0x15938C, 'start', 'fixed', word=0xA4600122),
        Site(0x15939C, 'start', 'fixed', word=0xA4600124),
        Site(0x1593AC, 'start', 'fixed', word=0xA4600126),
        Site(0x1593BC, 'start', 'fixed', word=0xA4600128),
        Site(0x1593CC, 'start', 'fixed', word=0xA460012A),
        Site(0x1593E8, 'start', 'addiu', rt=4, offset=128, word=0x24040080),
        Site(0x159434, 'start', 'addiu', rt=5, offset=128, word=0x24050080),
        Site(0x15944C, 'start', 'addiu', rt=5, offset=256, word=0x24050100),
        Site(0x159760, 'span', 'addiu', rt=3, rs=13, word=0x25A30080))),
    'skills': Screen('Skills', {'skills': 0, 'special_skills': 256}, Mapping(32, 256), face=(56 + 4, 56 + 210), bar=(0x66F, 56, 216, 216), sites=(
        Site(0x15F6B8, 'x', 'lui_float', rt=1, offset=56, negate=True, word=0x3C0141C0),
        Site(0x160760, 'x', 'lui_float', rt=1, offset=56, negate=True, word=0x3C0141C0),
        Site(0x15F718, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x15F6DC, 'start', 'move_zero', rt=17, word=0x0000882D),
        Site(0x15F6E4, 'start', 'addiu', rt=17, offset=256, word=0x24110100),
        Site(0x16079C, 'start', 'move_zero', rt=21, word=0x0000A82D),
        Site(0x1607A0, 'start', 'addiu', rt=21, offset=256, word=0x24150100),
        Site(0x1606C0, 'start', 'move_zero', rt=21, word=0x0000A82D),
        Site(0x1606DC, 'start', 'addiu', rt=21, offset=256, word=0x24150100),
        Site(0x15F720, 'span', 'addiu', rt=11, rs=9, word=0x252B0100),
        Site(0x1607F8, 'span', 'addiu', rt=8, rs=6, word=0x24C80100),
        Site(0x160700, 'span', 'addiu', rt=8, rs=6, word=0x24C80100))),
    'skill_values': Screen('Skills (values)', {'skill_values': 0}, Mapping(235, 256), face=(275 + 1 * 186 / 256, 275 + 244 * 186 / 256), sites=(
        Site(0x15DD64, 'x', 'lui_float', rt=1, offset=275, negate=True, word=0x3C014220),
        Site(0x15DE44, 'width', 'addiu', rt=6, word=0x24060100),
        Site(0x15DF80, 'width', 'addiu', rt=6, word=0x24060100),
        Site(0x15D67C, 'start', 'move_zero', rt=8, word=0x0000402D),
        Site(0x15D774, 'start', 'addiu', rt=8, offset=256, word=0x24080100),
        Site(0x15D790, 'start', 'addiu', rt=8, offset=256, word=0x24080100),
        Site(0x15D7B8, 'start', 'addiu', rt=8, offset=256, word=0x24080100),
        Site(0x15DE34, 'span', 'addiu', rt=3, rs=13, word=0x25A30100),
        Site(0x15DF70, 'span', 'addiu', rt=3, rs=13, word=0x25A30100))),
    'parameters_offence': Screen('Parameters (offence)', {'offence': 0}, Mapping(32, 256), face=(24 + 9, 24 + 164), face_rows={0: (24 + 9, 24 + 384), 1: (24 + 9, 24 + 362), 2: (24 + 9, 24 + 340), 3: (24 + 9, 24 + 318), 4: (24 + 9, 24 + 296), 5: (24 + 9, 24 + 274), 6: (24 + 9, 24 + 252), 7: (24 + 9, 24 + 230), 8: (24 + 9, 24 + 208), 9: (24 + 9, 24 + 186), 10: (24 + 9, 24 + 164)}, sites=(
        Site(0x161664, 'x', 'addiu', rt=5, word=0x24050020),
        Site(0x161678, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x161680, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x161684, 'end', 'addiu', rt=11, word=0x240B0100))),
    'parameters_defence': Screen('Parameters (defence)', {'defence': 256}, Mapping(437, 256), face=(200 + 239, 200 + 398), face_rows={0: (200 + 239, 200 + 398), 1: (200 + 213, 200 + 398), 2: (200 + 196, 200 + 398), 3: (200 + 173, 200 + 398), 4: (200 + 151, 200 + 398), 5: (200 + 129, 200 + 398), 6: (200 + 107, 200 + 398), 7: (200 + 85, 200 + 398), 8: (200 + 63, 200 + 398), 9: (200 + 41, 200 + 398), 10: (200 + 19, 200 + 398)}, sites=(
        Site(0x1616C4, 'x', 'addiu', rt=5, word=0x240501B5),
        Site(0x1616D8, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x1616E0, 'start', 'addiu', rt=9, offset=256, word=0x24090100),
        Site(0x1616E4, 'end', 'addiu', rt=11, offset=256, word=0x240B0200))),
    'offence_heading': Screen('Parameters (OFFENSE heading)', {'offence_heading': 0}, Mapping(302, 104, 0, 104), column=128, rows=(472, 488), sites=(
        Site(0x161538, 'x', 'lui_float', rt=1, offset=-24, word=0x3C01438B),
        Site(0x161EF0, 'x', 'lui_float', rt=1, offset=-24, word=0x3C01438B),
        Site(0x161564, 'width', 'addiu', rt=7, word=0x24070068),
        Site(0x16156C, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x161578, 'end', 'addiu', rt=11, word=0x240B0068))),
    'defence_heading': Screen('Parameters (DEFENSE heading)', {'defence_heading': 0}, Mapping(216, 104, 0, 104), column=128, rows=(472, 488), sites=(
        Site(0x161600, 'x', 'lui_float', rt=1, offset=-200, word=0x3C014180),
        Site(0x161FD8, 'x', 'lui_float', rt=1, offset=-200, word=0x3C014180),
        Site(0x16162C, 'width', 'addiu', rt=7, word=0x24070068),
        Site(0x161634, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x161640, 'end', 'addiu', rt=11, word=0x240B0068))),
    'moves_categories': Screen('Moves (category list)', {'categories': 0, 'categories_2': 256}, Mapping(188, 256), face=(199 + 2 * 245 / 224, 199 + 218 * 245 / 224), sites=(
        Site(0x165E2C, 'x', 'lui_float', rt=1, offset=199, negate=True, word=0x3C014130),
        Site(0x167A90, 'x', 'lui_float', rt=1, offset=199, negate=True, word=0x3C014130),
        Site(0x1663B0, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x166374, 'start', 'move_zero', rt=16, word=0x0000802D),
        Site(0x16637C, 'start', 'addiu', rt=16, offset=256, word=0x24100100),
        Site(0x167A80, 'start', 'move_zero', rt=20, word=0x0000A02D),
        Site(0x167A8C, 'start', 'addiu', rt=20, offset=256, word=0x24140100),
        Site(0x1663B8, 'span', 'addiu', rt=11, rs=9, word=0x252B0100),
        Site(0x167B00, 'span', 'addiu', rt=8, rs=6, word=0x24C80100))),
    'moves_category_header': Screen('Moves (chosen category header)', {'categories': 0, 'categories_2': 256}, Mapping(150, 256), sites=(
        Site(0x1666AC, 'x', 'lui_float', rt=1, word=0x3C014316),
        Site(0x167B94, 'x', 'lui_float', rt=1, word=0x3C014316),
        Site(0x1666C4, 'width', 'addiu', rt=30, word=0x241E0100),
        Site(0x166734, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x167BBC, 'start', 'move_zero', rt=20, word=0x0000A02D),
        Site(0x167BD0, 'start', 'addiu', rt=20, offset=256, word=0x24140100),
        Site(0x167C24, 'span', 'addiu', rt=8, rs=6, word=0x24C80100))),
    'moves_headers': Screen('Moves (Category Select / Move Name)', {'moves_screen': 0}, Mapping(450, 128, 0, 128), slots=(0, 2), sites=(
        Site(0x1666A8, 'x', 'addiu', rt=2, slots=(0,), word=0x240201C2),
        Site(0x167B40, 'x', 'lui_float', rt=1, slots=(0,), word=0x3C0143E1),
        Site(0x1666B8, 'x', 'addiu', rt=3, slots=(2,), word=0x240301E5),
        Site(0x1666C8, 'width', 'addiu', rt=23, word=0x24170080),
        Site(0x166734, 'start', 'move_zero', rt=9, word=0x0000482D))),
    'moves_info_labels': Screen('Moves (info labels)', {'moves_screen': 0}, Mapping(60, 128, 0, 128), face=(28 + 2, 28 + 188), slots=(3, 4, 5, 6), sites=(
        Site(0x3AA498, 'x', 'data_word', offset=64, slots=(3,), word=0x0000007C),
        Site(0x3AA49C, 'x', 'data_word', offset=64, slots=(4,), word=0x00000039),
        Site(0x3AA4A0, 'x', 'data_word', offset=64, slots=(5,), word=0x00000039),
        Site(0x3AA4A4, 'x', 'data_word', offset=64, slots=(6,), word=0x0000006E),
        Site(0x1665B8, 'x', 'kept', word=0x2454FFC0),
        Site(0x1665DC, 'width', 'addiu', rt=7, word=0x24070080),
        Site(0x1665E4, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x1665E8, 'end', 'addiu', rt=11, word=0x240B0080))),
    'moves_type_labels': Screen('Moves (attack types)', {'moves_screen': 0}, Mapping(70, 256), slots=(7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17), sites=(
        Site(0x166648, 'x', 'addiu', rt=5, word=0x24050046),
        Site(0x166688, 'x', 'addiu', rt=5, word=0x24050046),
        Site(0x166638, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x166690, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x166640, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x166698, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x168098, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x1680D0, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x166644, 'end', 'addiu', rt=11, word=0x240B0100),
        Site(0x16669C, 'end', 'addiu', rt=11, word=0x240B0100),
        Site(0x16809C, 'end', 'addiu', rt=8, word=0x24080100),
        Site(0x1680E4, 'end', 'addiu', rt=8, word=0x24080100))),
    'logic_situations': Screen('COM logic (situations)', {'logic_situations': 0}, Mapping(-100, 512, 0, 512), face=(16 + 4 * 274 / 320, 16 + 317 * 274 / 320), column=512, sites=(
        Site(0x16B13C, 'x', 'addiu', rt=5, word=0x2405FF9C),
        Site(0x16B158, 'width', 'addiu', rt=7, word=0x24070200),
        Site(0x16B160, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x16C23C, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x16B164, 'end', 'addiu', rt=11, word=0x240B0200),
        Site(0x16C248, 'end', 'addiu', rt=8, word=0x24080200))),
    'logic_variants': Screen('COM logic (variants)', {'logic_variants': 0, 'logic_variants_2': 0, 'logic_variants_3': 0}, Mapping(205, 512, 0, 512), face=(296 + 4, 296 + 317), column=512, sites=(
        Site(0x16B1A4, 'x', 'addiu', rt=5, word=0x240500CD),
        Site(0x16B1B4, 'width', 'addiu', rt=7, word=0x24070200),
        Site(0x16B1C0, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x16C350, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x16B1C4, 'end', 'addiu', rt=11, word=0x240B0200),
        Site(0x16C358, 'end', 'addiu', rt=8, word=0x24080200))),
    'logic_damage': Screen('COM logic (damage)', {'logic_damage': 0}, Mapping(16, 128, 0, 128), column=128, sites=(
        Site(0x16B30C, 'x', 'addiu', rt=5, word=0x24050010),
        Site(0x16B31C, 'width', 'addiu', rt=7, word=0x24070080),
        Site(0x16B328, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x16C7FC, 'start', 'move_zero', rt=6, word=0x0000302D),
        Site(0x16B32C, 'end', 'addiu', rt=11, word=0x240B0080),
        Site(0x16C7F4, 'end', 'addiu', rt=8, word=0x24080080))),
    'name_headings': Screen('Name screen (SHORT NAME ...)', {'name_screen': 0}, Mapping(69, 128, 0, 128), column=128, slots=(0, 1, 2, 3), sites=(
        Site(0x3AB768, 'x', 'data_word', offset=64, slots=(0,), word=0x00000085),
        Site(0x3AB76C, 'x', 'data_word', offset=64, slots=(1,), word=0x00000127),
        Site(0x3AB770, 'x', 'data_word', offset=64, slots=(2,), word=0x000001B8),
        Site(0x3AB774, 'x', 'data_word', offset=64, slots=(3,), word=0x00000212),
        Site(0x189F6C, 'x', 'kept', word=0x2450FFC0),
        Site(0x189F84, 'width', 'addiu', rt=7, word=0x24070080),
        Site(0x189F8C, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x189F44, 'end', 'addiu', rt=20, word=0x24140080))),
    'name_modes': Screen('Name screen (Hiragana ... Confirm)', {'name_screen': 0}, Mapping(32, 128, 0, 128), face=(32 + 2, 32 + 124), column=128, slots=(4, 5, 6, 7, 8, 9, 10), sites=(
        Site(0x18A11C, 'x', 'addiu', rt=5, word=0x24050020),
        Site(0x18A130, 'width', 'addiu', rt=7, word=0x24070080),
        Site(0x18A138, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x18A13C, 'end', 'addiu', rt=11, word=0x240B0080))),
    'name_l1r1': Screen('Name screen (L1 / R1)', {'name_screen': 0}, Mapping(36, 128, 0, 128), column=128, slots=(11, 12), sites=(
        Site(0x189FD4, 'x', 'addiu', rt=5, slots=(11,), word=0x24050024),
        Site(0x18A00C, 'x', 'addiu', rt=5, slots=(12,), word=0x2405024C),
        Site(0x189FC0, 'width', 'addiu', rt=7, slots=(11,), word=0x24070080),
        Site(0x189FF8, 'width', 'addiu', rt=7, slots=(12,), word=0x24070080),
        Site(0x189FC8, 'start', 'move_zero', rt=9, slots=(11,), word=0x0000482D),
        Site(0x18A000, 'start', 'move_zero', rt=9, slots=(12,), word=0x0000482D),
        Site(0x189FD0, 'end', 'addiu', rt=11, slots=(11,), word=0x240B0080),
        Site(0x18A008, 'end', 'addiu', rt=11, slots=(12,), word=0x240B0080))),
    'edit_mode_menu': Screen('Edit Mode menu', {'company_editmenu': 0}, Mapping(24, 256), face=(0 + 0, 0 + 237), sites=(
        Site(0x14FFE4, 'x', 'kept', word=0x0000282D),
        Site(0x15088C, 'x', 'lui_float', rt=1, word=0x3C0141C0),
        Site(0x14FFEC, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x14FFF4, 'start', 'move_zero', rt=9, word=0x0000482D),
        Site(0x14FFFC, 'end', 'addiu', rt=11, word=0x240B0100))),
    'company_menu': Screen('Company Edit menu', {'company_menu': 128}, Mapping(20, 256), face=(40 + 4, 40 + 210), bar=(0x66F, 40, 216, 216), sites=(
        Site(0x17438C, 'x', 'addiu', rt=5, word=0x24050014),
        Site(0x1749B0, 'x', 'lui_float', rt=1, word=0x3C0141A0),
        Site(0x1743A0, 'width', 'addiu', rt=7, word=0x24070100),
        Site(0x1743A8, 'start', 'addiu', rt=9, offset=128, word=0x24090080),
        Site(0x1743AC, 'end', 'addiu', rt=11, offset=128, word=0x240B0180))),
    'company_titles': Screen('Company screens (titles)', {'company_titles': 0}, Mapping(64, 512, 0, 512), column=512, sites=(
        Site(0x1741A4, 'x', 'addiu', rt=5, slots=(0,), word=0x24050040),
        Site(0x1741B0, 'width', 'addiu', rt=7, slots=(0,), word=0x24070200),
        Site(0x1741B8, 'start', 'move_zero', rt=9, slots=(0,), word=0x0000482D),
        Site(0x1741C0, 'end', 'addiu', rt=11, slots=(0,), word=0x240B0200),
        Site(0x175364, 'x', 'addiu', rt=5, slots=(1,), word=0x24050040),
        Site(0x175350, 'width', 'addiu', rt=7, slots=(1,), word=0x24070200),
        Site(0x175358, 'start', 'move_zero', rt=9, slots=(1,), word=0x0000482D),
        Site(0x175360, 'end', 'addiu', rt=11, slots=(1,), word=0x240B0200),
        Site(0x176BCC, 'x', 'addiu', rt=5, slots=(2,), word=0x24050040),
        Site(0x176BB8, 'width', 'addiu', rt=7, slots=(2,), word=0x24070200),
        Site(0x176BC0, 'start', 'move_zero', rt=9, slots=(2,), word=0x0000482D),
        Site(0x176BC8, 'end', 'addiu', rt=11, slots=(2,), word=0x240B0200),
        Site(0x178F34, 'x', 'addiu', rt=5, slots=(3, 4), word=0x24050040),
        Site(0x178F24, 'width', 'addiu', rt=7, slots=(3, 4), word=0x24070200),
        Site(0x178F2C, 'start', 'move_zero', rt=9, slots=(3, 4), word=0x0000482D),
        Site(0x178F30, 'end', 'addiu', rt=11, slots=(3, 4), word=0x240B0200))),
}
