"""The wrestler editor's captions, as read from the open game's caption textures (model.game_captions).

Every game shows its own captions (KOC II's, or the Red / Green edit screens'): the original game's by
default, replaced by what the project's textures say once they have been read (an edited texture is shown
as read). Hover text is the direct English translation (model.caption_english). The ``modern`` arguments
below are kept for the callers; the captions follow the game set with ``set_captions``.
"""
from PyQt6.QtCore import QObject, pyqtSignal

from koctool.model.caption_english import describe


class _Signals(QObject):
    changed = pyqtSignal()


signals = _Signals()
_groups = None          # group -> {slot key: text}; None until set (then the originals are used)
_serial = None          # the game the captions belong to (None: KOC II)
generation = 0          # bumped whenever the captions change (forms rebuild when it moves)

# Red / Green parameter names are drawn in two parts: 突き + 技 for the first five offence moves, and every
# defence name + 防御 (game_captions 'parameter_parts').
LEGACY_OFFENCE = ('Punches', 'Kicks', 'Throws', 'Joint Locks', 'Chokeholds', 'Raw Power', 'Explosive Power',
                  'Arm Strength', 'Technique', 'Rough Fighting', 'Mixed Martial Arts')
LEGACY_DEFENCE = ('Strikes', 'Kicks', 'Throws', 'Joint Locks', 'Chokeholds', 'Aerial Moves', 'Slams', 'Lariats',
                  'Technique', 'Rough Fighting', 'Mixed Martial Arts')


def _join(*parts):
    """Caption parts as the game shows them together (Latin parts with a space)."""
    parts = [p for p in parts if p]
    return (' ' if any(p.isascii() for p in parts) else '').join(parts)


def _mapping(groups, serial=None):
    from koctool.model.game_captions import slot_keys
    mapping = {group: {key: c.text for key, c in zip(slot_keys(group, serial), captions) if c.text}
               for group, captions in groups.items()}
    parts = mapping.get('parameter_parts')
    if parts:
        mapping['offence'] = {name: _join(parts.get(name), parts.get('Moves') if i < 5 else None)
                              for i, name in enumerate(LEGACY_OFFENCE) if parts.get(name)}
        mapping['defence'] = {name: _join(parts.get(name), parts.get('Defence'))
                              for name in LEGACY_DEFENCE if parts.get(name)}
    # Two-line captions (NICK / NAME): one caption.
    for group in list(mapping):
        lines = {key[:-2] for key in mapping[group] if isinstance(key, str) and key.endswith('.1')}
        for key in lines:
            mapping[group][key] = _join(mapping[group].get(key + '.1'), mapping[group].get(key + '.2'))
    return mapping


def originals_of(serial=None):
    """group -> {slot key: caption} of game ``serial``'s own captions (None: KOC II) — the disc's words, whatever
    game the pages show now (the KOC Porter names its categories by the game it ports to)."""
    from koctool.model.game_captions import originals
    return _mapping(originals(serial), serial)


def captions_of(serial=None):
    """group -> {slot key: caption} of game ``serial`` as the open project's textures say (a caption written in Game
    Text and applied, too) when its captions are the ones set, else the disc's (``originals_of``)."""
    return _current() if serial == _serial else originals_of(serial)


def set_captions(groups, serial=None):
    """``groups``: model.game_captions.read's result for the game ``serial`` (None: KOC II); None for that
    game's original captions."""
    global _groups, _serial, generation
    if groups is None:
        from koctool.model.game_captions import originals
        groups = originals(serial)
    mapping = _mapping(groups, serial)
    if mapping != _groups or serial != _serial:
        _groups, _serial = mapping, serial
        generation += 1
        signals.changed.emit()


def legacy():
    """Whether the captions are Red / Green's."""
    from koctool.model.game_captions import LEGACY_SHEETS
    return _serial in LEGACY_SHEETS


def _current():
    global _groups
    if _groups is None:
        from koctool.model.game_captions import originals
        _groups = _mapping(originals(_serial), _serial)
    return _groups


def _display(text):
    return '→ ' + text[1:] if text.startswith('→') and not text.startswith('→ ') else text


def lookup(groups, key):
    """The game caption for ``key`` in the first of ``groups`` that has it, else None."""
    current = _current()
    for group in groups:
        text = current.get(group, {}).get(key)
        if text:
            return _display(text)
    return None


def hover(shown, english, tooltip=None):
    """Hover text: the direct translation of a Japanese caption (else the English caption), then ``tooltip``."""
    first = describe(shown, english) if shown != english else None
    lines = [line for line in (first, tooltip) if line]
    return '\n'.join(lines) or None


FORM_GROUPS = ('profile', 'skills', 'special_skills', 'offence', 'defence', 'base_colours', 'part_colours')


def caption(english, modern=None, tooltip=None, groups=FORM_GROUPS):
    """(shown text, hover text): the game's caption with its direct English translation, else ``english``."""
    japanese = lookup(groups, english)
    if japanese is None:
        return english, tooltip
    return japanese, hover(japanese, english, tooltip)


def appearance_caption(key, english, modern=None, tooltip=None):
    """Appearance rows by slot: category numbers and detail keys (the game lists them in the same order)."""
    japanese = lookup(('match_parts', 'entrance_parts'), key)
    if japanese is None:
        return english, tooltip
    return japanese, hover(japanese, english, tooltip)


def colour_name(english, modern=None):
    """A colour chip's name: '肌 (Skin)' where the game has a caption for it, else the English."""
    japanese = lookup(('base_colours', 'part_colours'), english)
    if not japanese:
        return english
    return f'{japanese} ({describe(japanese, english) or english})'


def attire_page(english, modern=None):
    """(text, hover) for the appearance page buttons (KOC II Match / Entrance; Red / Green's four pages)."""
    japanese = lookup(('attire',), english)
    return (japanese, hover(japanese, english)) if japanese else (english, None)


def tab(english, modern=None):
    """(text, hover) for the page's tabs (the game's edit menu)."""
    japanese = lookup(('tabs',), english)
    return (japanese, hover(japanese, english)) if japanese else (english, None)


def option(english, modern=None):
    """(text, hover) for a drop-down value the game draws as a picture (skill values, Yes / No)."""
    japanese = lookup(('skill_values', 'yes_no'), english)
    return (japanese, hover(japanese, english)) if japanese else (english, None)


def name_caption(english, modern=None):
    """(text, hover) for the name screen's captions (KOC II SHORT NAME, LONG NAME, 入れ替え, 中間; Red / Green
    NICK NAME, LEFT NAME, RIGHT NAME, CHANGE COMMON NAME, CENTER POINT)."""
    japanese = lookup(('name_screen',), english)
    return (japanese, hover(japanese, english)) if japanese else (english, None)


def name_option(key, modern=None):
    """(text, hover) for an 入れ替え / 中間 value by slot key ('On', 'Off', 'Space', 'None', '・', '＝'): the
    game's ON / OFF, 空白, なし, ・, ＝ with the English on hover."""
    japanese = lookup(('name_screen', 'name_text'), key)
    if not japanese:
        return key, describe(key)
    return japanese, describe(japanese) or (key if key != japanese else None)


def category(cat, modern=None):
    """The game's caption for move category ``cat`` (KOC II), or None."""
    return lookup(('categories', 'categories_2'), cat)


def attack_type(index, modern=None):
    """The Moves screen's caption for attack type ``index`` (KOC II), or None."""
    if legacy():
        return None
    from koctool.model.editor_labels import OFFENCE
    return lookup(('moves_screen',), f'type.{index}') or (
        lookup(('offence',), OFFENCE[index]) if 0 <= index < len(OFFENCE) else None)


def moves_screen(key, english, modern=None):
    """A Moves-screen caption ('Attack Type', 'Main', 'Sub', 'Breathing', 'Move Name' …)."""
    return lookup(('moves_screen',), key) or english


def logic_situation(root, english, modern=None):
    """(text, hover) for a COM situation (KOC II: the game's caption from the menu atlas)."""
    japanese = lookup(('logic_situations',), root) if root >= 0 else None
    return (japanese, hover(japanese, english)) if japanese else (english, describe(english))


def logic_variant(root, index, english, modern=None):
    """(text, hover) for a COM situation's variant."""
    key = f'{root}.{index}'
    japanese = lookup(('logic_variants', 'logic_variants_2', 'logic_variants_3'), key)
    return (japanese, hover(japanese, english)) if japanese else (english, describe(english))


DAMAGE_KEYS = {'Low damage': 'Low', 'Medium damage': 'Medium', 'High damage': 'High', 'Critical damage': 'Critical',
               'Low / medium damage': 'Low / medium', 'High / critical damage': 'High / critical'}


def damage(condition, modern=None):
    """(text, hover) for a COM damage column ('Low damage' → 小)."""
    key = DAMAGE_KEYS.get(condition)
    japanese = lookup(('logic_damage',), key) if key else None
    short = condition.replace(' damage', '').replace('All damage levels', 'All').capitalize()
    return (japanese, hover(japanese, condition.capitalize())) if japanese else (short, describe(condition))


def screen(key, english=None):
    """(text, hover) for a Red / Green edit-screen caption (INDEX, SETTING, POINT, OFFENSE, MAIN, PARAMETER,
    COMPATIBILITY, NAME OF MOVE, RATE, NEXT, 残りポイント, 呼吸との相性, 相手のダメージ …) by slot key."""
    english = english or key
    shown = lookup(('screen', 'screen_misc'), key)
    return (shown, hover(shown, english)) if shown else (english, None)


def reversal_style(english='Reversal Type (Rate)', reversal=None, style=None):
    """(text, hover) for Red / Green's 返しスタイル: the game draws 返し then the スタイル of ファイトスタイル, until it
    is given a picture of its own (model.reversal_style: then what that picture says). ``reversal`` / ``style``:
    those two captions as they will be (Edit Mode's drafts), else as the project's textures say."""
    if reversal is None:
        own = lookup(('reversal_style',), 'Reversal Style')
        if own and own != '返しスタイル':
            return own, hover(own, english)
    reversal = reversal or lookup(('profile',), 'Reversal Type (Moves)')
    style = style or lookup(('profile',), 'Fighting Style')
    if not reversal:
        return english, None
    if reversal.isascii():
        shown = _join(reversal, 'Style')
    else:
        suffix = style[len('ファイト'):] if style and style.startswith('ファイト') else 'スタイル'
        shown = reversal + suffix
    return shown, hover(shown, english)


def translate(text, fallback=None):
    """The direct English for Japanese ``text`` (game data shown in the Moves tab), else ``fallback``."""
    return describe(text, fallback)


# The Promotions page in each game's own words: its Edit Mode menu (KOC II 団体エディット · 団体移籍 · 順番入れ替え,
# Red / Green 団体エディット · 団体移籍 · 入れ替え) and promotion editor screens. key: ((KOC II group, slot),
# (Red / Green group, slot)).
PROMOTION_CAPTIONS = {
    'Profile': (('company_editmenu', 'Promotion Edit'), ('promotion_menu', 'Promotion Edit')),
    'Trade': (('company_editmenu', 'Promotion Transfer'), ('promotion_menu', 'Promotion Transfer')),
    'Order': (('company_editmenu', 'Change Order'), ('promotion_menu', 'Swap')),
    'Logo Library': (('company_menu', 'Promotion Logo'), ('promotion_screen', 'Promotion Logo')),     # 団体ロゴ
    'Name': (('company_menu', 'Promotion Name'), ('promotion_screen', 'Name Entry')),
    'Logo': (('company_menu', 'Promotion Logo'), ('promotion_screen', 'Promotion Logo')),
    # (the game has no word for a promotion's call: its Edit Mode's own for the ring announcer's call, コール)
    'Call': (('entrance_parts', 'entrance.24'), ('entrance_parts', 'entrance.22')),
}


def promotion(key, english=None):
    """(text, hover) for a Promotions page caption ('Profile', 'Roster', 'Order', 'Logo Library', 'Name',
    'Logo'): the open game's promotion-editor caption with its direct English, else ``english``."""
    english = english or key
    group, slot = PROMOTION_CAPTIONS[key][legacy()]
    shown = lookup((group,), slot)
    return (shown, hover(shown, english)) if shown else (english, None)


_reading = {}           # (iso, serial) -> callbacks waiting for a background caption read


def load(window, iso, edits, files, serial, done=None):
    """Make the open game's captions current: at once when every caption texture is the original or was read
    before, else read in the background (once, however many pages ask; the progress shows in the status
    bar). ``done()`` runs after the captions are set (at once, or when the reading ends)."""
    from koctool.model import game_captions
    from koctool.qt.tasks import run_task
    try:
        known = game_captions.cached(iso, edits, files, serial)
    except Exception:                           # unreadable textures: keep the original captions
        known = None
    set_captions(known, serial)
    if done is not None:
        done()
    if known is not None:
        return
    key = (iso, serial)
    if key in _reading:
        if done is not None:
            _reading[key].append(done)
        return
    _reading[key] = [done] if done is not None else []

    def work(context):
        return game_captions.read(iso, edits, files, cancelled=context.cancelled, progress=context.progress,
                                  serial=serial)

    def finished(groups):
        callbacks = _reading.pop(key, [])
        if groups and _serial == serial:
            set_captions(groups, serial)
            for callback in callbacks:
                callback()

    def failed(exc):
        _reading.pop(key, None)
    run_task(work, done=finished, failed=failed, progress=lambda message, percent: window.show_task(message, percent),
             finished=lambda: window.show_task(None))
