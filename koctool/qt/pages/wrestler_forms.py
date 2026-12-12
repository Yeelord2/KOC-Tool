"""Profile, Skills and Parameters tabs of the Wrestlers page, the availability popup and the shared sound
player.

Profile holds the classic editor's fields in one list (with the voices); the entrance sounds live on the
Appearance tab's Entrance page, the roster availability in a popup that opens from the badge after the tabs.
"""
from concurrent.futures import CancelledError

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QValidator
from PyQt6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLineEdit, QProgressBar, QSizePolicy, QVBoxLayout,
                             QWidget)

from koctool.qt.pages.wrestler_widgets import (EXTRAS_WIDTH, FRAME_GAP, FRAME_PADDING, LABEL_WIDTH, POPUP_WIDTH,
                                               TAB_MARGINS, FieldRow, NumberBox, OptionCombo, OverlayScrollArea, RadarChart)
from koctool.qt.tasks import run_task
from koctool.qt.widgets import Card, button, clear_layout, label, set_icon, set_role, tool_button

PROFILE_TITLES = {'stable': 'Promotion', 'first': 'Name', 'nickname': 'Nickname',
                  'profile.weight_class': 'Weight Class', 'profile.nationality': 'Nationality',
                  'profile.build': 'Build', 'height': 'Height / Weight', 'year': 'Date of Birth',
                  'profile.fight_style': 'Fighting Style', 'profile.reversal_probability': 'Reversal Type (Rate)',
                  'profile.reversal_moves': 'Reversal Type (Moves)', 'profile.voice1': 'Voice 1',
                  'profile.voice2': 'Voice 2', 'profile.favourite_colour': 'Favourite Colour',
                  'profile.popularity': 'Popularity'}
NAME_TIPS = {
    'first': 'Stored in Shift-JIS. With ASCII font support installed, English stays half-width. '
             'Full-width characters use two bytes each; English half-width characters use one.',
    'nickname': 'Shown under the name in menus and match introductions. With ASCII font support installed, '
                'English stays half-width: KOC2 fits 32 English characters or 16 full-width characters.',
    'nickname2': 'Red/Green store a second nickname copy in the alternate profile array.',
    'finisher': 'The finisher name announced by the commentary.',
}
AVAILABILITY_STATES = [(1, 'Available'), (-1, 'Unlockable'), (0, 'Hidden')]


class ShortNameValidator(QValidator):
    def __init__(self, page, parent):
        super().__init__(parent)
        self.page = page

    def validate(self, value, position):
        from koctool.model.short_name_fit import validate_short_name
        records = self.page.model.records
        try:
            validate_short_name(value, records.assets.executable, fullwidth=not records.halfwidth_names)
        except ValueError:
            return self.State.Invalid, value, position
        return self.State.Acceptable, value, position


class Binding:
    """Connects one FieldRow to page values: paint state, reset and value refresh."""

    def __init__(self, page, row, entries):
        self.page, self.row, self.entries = page, row, entries   # entries: [(kind, key, control, setter)]
        row.reset_requested.connect(self.reset)

    def update(self):
        page = self.page
        states = [page.state_of(kind, key) for kind, key, _, _ in self.entries]
        paint = 'changed' if any(s == 'changed' for s, _ in states) else 'applied' if any(s == 'applied' for s, _ in states) else ''
        self.row.set_state(paint, any(r for _, r in states))
        for kind, key, control, setter in self.entries:
            if setter is not None:
                setter(control, page.value(kind, key))

    def reset(self):
        for kind, key, _, _ in self.entries:
            self.page.reset_field(kind, key)


def game_options(options, modern):
    """Drop-down values the game draws as pictures (skill values, Yes / No) in its own words for KOC II, with
    the direct English on hover. Returns (options, {value: hover text})."""
    from koctool.qt.pages import game_labels
    shown, tips = [], {}
    for value, text in options:
        caption, tip = game_labels.option(str(text), modern)
        if tip is None and modern:
            tip = game_labels.translate(str(text))
        shown.append((value, caption))
        if tip:
            tips[value] = tip
    return shown, tips


def set_combo(control, value):
    control.set_value(value)


def set_number(control, value):
    control.set_value(value)


def set_text(control, value):
    value = '' if value is None else str(value)
    if control.text() != value and not control.hasFocus():
        control.setText(value)


# ----------------------------------------------------------------- sounds
class SoundPlayer:
    """Play buttons for wrestler sounds (voices, entrance speech, theme, commentary, announcement).

    One sound plays at a time; pressing the playing sound's button again stops it.
    """

    def __init__(self, page):
        self.page = page
        self.task = None
        self.player = None
        self.key = None
        self.selection = None
        self.buttons = {}            # key -> [tool buttons]
        self.timer = QTimer()
        self.timer.setInterval(200)
        self.timer.timeout.connect(self._poll)

    def button(self, key):
        widget = tool_button('play', 'Play this sound', lambda _=False, k=key: self.toggle(k))
        self.buttons.setdefault(key, []).append(widget)
        self._enable(key)
        return widget

    def _live(self, key):
        alive = []
        for widget in self.buttons.get(key, ()):
            try:
                widget.objectName()
                alive.append(widget)
            except RuntimeError:
                pass
        self.buttons[key] = alive
        return alive

    def _value(self, key):
        page = self.page
        try:
            return int(page.work.details.get(key, 65535)) if page.work is not None else 65535
        except (TypeError, ValueError):
            return 65535

    def _enable(self, key):
        from koctool.model.wrestler_audio import audio_fields
        page = self.page
        try:
            playable = page.model is not None and key in audio_fields(page.details)
        except Exception:
            playable = False
        enabled = playable and self._value(key) != 65535
        for widget in self._live(key):
            widget.setEnabled(enabled)
            tip = 'Play a random take of this crowd chant' if key == 'crowd.chant' else 'Play this sound'
            widget.setToolTip(tip if enabled else 'No sound selected')

    def refresh(self):
        if self.selection is not None and self._value(self.key) != self.selection[1]:
            self.stop()
        for key in list(self.buttons):
            self._enable(key)

    def toggle(self, key):
        if self.selection == (key, self._value(key)):
            self.stop()
            return
        self.stop()
        page = self.page
        model = page.model
        value = self._value(key)
        if model is None or value == 65535:
            return
        details = page.details
        args = (model.iso, model.edits, model.files)
        self.key = key
        selection = self.selection = (key, value)
        self._icons(key, 'stop')

        def work(context):
            from koctool.model.wrestler_audio import prepare_audio
            result = prepare_audio(details, key, value, *args, context.cancelled)
            if result is None:
                raise CancelledError()
            return result

        def done(result):
            if self.selection is not selection:
                return
            from koctool.qt.audio import PCMPlayer
            pcm, rate = result
            self.player = PCMPlayer(pcm, rate)
            try:
                self.player.play()
            except Exception as exc:
                page.window.toast(f'Audio device error: {exc}', 'warning')
                self.stop()
                return
            self.timer.start()

        def failed(exc):
            if self.selection is not selection:
                return
            if not isinstance(exc, CancelledError):
                page.window.toast('Sound preview: ' + str(exc), 'warning')
            self.stop()
        self.task = run_task(work, done=done, failed=failed)

    def _poll(self):
        if self.player is None or not self.player.playing:
            self.stop()

    def _icons(self, key, icon):
        for widget in self._live(key):
            set_icon(widget, icon)

    def stop(self):
        self.timer.stop()
        if self.task is not None:
            self.task.cancel()
            self.task = None
        if self.player is not None:
            self.player.stop()
            self.player = None
        if self.key is not None:
            self._icons(self.key, 'play')
        self.key = None
        self.selection = None


def sound_player(page):
    if getattr(page, '_sounds', None) is None:
        page._sounds = SoundPlayer(page)
    return page._sounds


# ----------------------------------------------------------------- base tab
class FormTab(QWidget):
    """A scrolling form, plus an optional fixed footer underneath the scroll area."""
    title = ''
    preview = False
    extras_width = EXTRAS_WIDTH

    def __init__(self, page):
        super().__init__()
        self.page = page
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, TAB_MARGINS[3])
        outer.setSpacing(FRAME_GAP)
        self.scroll = OverlayScrollArea()
        self.holder = QWidget()
        self.content = QVBoxLayout(self.holder)
        self.content.setContentsMargins(0, TAB_MARGINS[1], 0, 0)
        self.content.setSpacing(FRAME_GAP)
        self.scroll.setWidget(self.holder)
        outer.addWidget(self.scroll, 1)
        self.footer_area = QVBoxLayout()
        self.footer_area.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(self.footer_area)
        self.bindings = []

    # Lifecycle -------------------------------------------------------------
    def load(self):
        self.holder.setUpdatesEnabled(False)
        try:
            clear_layout(self.content)
            clear_layout(self.footer_area)
            self.bindings = []
            self.build()
            self.content.addStretch(1)
            self.refresh()
        finally:
            self.holder.setUpdatesEnabled(True)

    def build(self):
        raise NotImplementedError

    def refresh(self):
        for binding in self.bindings:
            binding.update()

    def set_footer(self, widget):
        """Keep ``widget`` visible below the scrolling form."""
        self.footer_area.addWidget(widget)

    # Builders --------------------------------------------------------------
    def card(self, title=None, note=None):
        card = Card(padding=FRAME_PADDING, spacing=4)
        if title:
            card.add(label(title.upper(), 'section'))
        if note:
            card.add(label(note, 'faint', wrap=True))
        self.content.addWidget(card)
        return card

    def field_row(self, title, *controls, tooltip=None, reset=True):
        """KOC II rows show the game's own caption (game_labels), with the English on hover."""
        from koctool.qt.pages.game_labels import caption
        shown, tip = caption(title, self.page.modern, tooltip)
        return FieldRow(shown, *controls, tooltip=tip, reset=reset, extras_width=self.extras_width)

    def bind(self, row, entries):
        binding = Binding(self.page, row, entries)
        self.bindings.append(binding)
        return binding

    def detail_control(self, key, *, width=None):
        page = self.page
        field = page.field(key)
        if field is None:
            return None
        value = page.value('detail', key)
        if field.options:
            options, tips = game_options(field.options, page.modern)
            control = OptionCombo(options, value)
            control.set_tips(tips)
            control.value_changed.connect(lambda v, k=key: page.set_values('detail', {k: v}))
            setter = set_combo
        else:
            control = NumberBox(field.minimum, field.maximum, value or 0)
            control.value_committed.connect(lambda v, k=key: page.set_values('detail', {k: v}))
            setter = set_number
        if width:
            control.setMaximumWidth(width)
        return control, setter

    def detail_row(self, parent, key, title=None, tooltip=None, *, extras=()):
        made = self.detail_control(key)
        if made is None:
            return None
        control, setter = made
        field = self.page.field(key)
        row = self.field_row(title or field.label, control, tooltip=tooltip)
        for extra in extras:
            row.add_extra(extra)
        self.bind(row, [('detail', key, control, setter)])
        parent.add(row)
        return row, control

    def text_control(self, key, maximum=None):
        page = self.page
        control = QLineEdit(str(page.value('profile', key) or ''))
        if maximum:
            control.setMaxLength(maximum)
        control.editingFinished.connect(lambda k=key, c=control: page.set_values('profile', {k: c.text()}, strict=False))
        return control

    def profile_text(self, parent, key, title, tooltip=None, maximum=None):
        control = self.text_control(key, maximum)
        row = self.field_row(title, control, tooltip=tooltip or NAME_TIPS.get(key))
        self.bind(row, [('profile', key, control, set_text)])
        parent.add(row)
        return row

    def profile_options(self, key, options):
        page = self.page
        control = OptionCombo(options, page.value('profile', key))
        control.value_changed.connect(lambda v, k=key: page.set_values('profile', {k: v}, strict=False))
        return control

    def profile_number(self, key, minimum, maximum, suffix=''):
        page = self.page
        control = NumberBox(minimum, maximum, page.value('profile', key) or minimum, suffix=suffix)
        control.value_committed.connect(lambda v, k=key: page.set_values('profile', {k: v}, strict=False))
        return control

    def points_label(self):
        widget = label('—', 'mono')
        widget.setMinimumWidth(56)
        widget.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        widget.setToolTip('Edit points used by this setting')
        return widget


# ---------------------------------------------------------------- Profile
class ProfileTab(FormTab):
    """Everything in the classic Profile list, in its order."""
    title = 'Profile'
    preview = True

    def __init__(self, page):
        super().__init__(page)
        self.template = None

    def build(self):
        page = self.page
        modern = page.modern
        records = page.records
        row = page.row
        values = page.work.profile
        sounds = sound_player(page)
        card = self.card()
        stables = records.stable_names(row)
        stable = self.profile_options('stable', list(enumerate(stables)))
        stable_row = self.field_row('Promotion', stable, tooltip='Affiliation within this database\'s promotion table.')
        self.bind(stable_row, [('profile', 'stable', stable, set_combo)])
        card.add(stable_row)
        self._name_row(card, modern)
        self.template = None
        if modern and 'template' in values:
            template = QLineEdit(str(values.get('template', '')))
            template.setReadOnly(True)
            card.add(self.field_row('Template Menu Name', template, reset=False,
                                    tooltip='Edit Mode sample menu name. It follows the formatted two-part name.'))
            self.template = template
        self.profile_text(card, 'nickname', 'Nickname', maximum=32 if modern else 35)
        if not modern and 'nickname2' in values:
            self.profile_text(card, 'nickname2', 'Alternate Nickname', maximum=35)
        for key in ('profile.weight_class', 'profile.nationality', 'profile.build'):
            self.detail_row(card, key, PROFILE_TITLES[key])
        height = self.profile_number('height', 150, 250, ' cm')
        weight = self.profile_number('weight', 50, 400, ' kg')
        body_row = self.field_row('Height / Weight', height, weight)
        self.bind(body_row, [('profile', 'height', height, set_number), ('profile', 'weight', weight, set_number)])
        card.add(body_row)
        years = range(1900, 2155) if modern else range(1900, 2022)
        year = self.profile_options('year', [('', '—')] + [(y, str(y)) for y in years])
        month = self.profile_options('month', [(0, '—')] + [(m, f'{m:02}') for m in range(1, 13)])
        day = self.profile_options('day', [(0, '—')] + [(d, f'{d:02}') for d in range(1, 32)])
        for control in (year, month, day):
            control.setMinimumWidth(70)
        birth = self.field_row('Date of Birth', year, month, day, tooltip='Year, month and day. Leave empty for unknown.')
        self.bind(birth, [('profile', 'year', year, set_combo), ('profile', 'month', month, set_combo),
                          ('profile', 'day', day, set_combo)])
        card.add(birth)
        for key in ('profile.fight_style', 'profile.reversal_probability', 'profile.reversal_moves'):
            self.detail_row(card, key, PROFILE_TITLES[key])
        for key in ('profile.voice1', 'profile.voice2'):
            self.detail_row(card, key, PROFILE_TITLES[key], extras=(sounds.button(key),),
                            tooltip='The shout used by moves whose Voice column selects it.')
        for key in ('profile.favourite_colour', 'profile.popularity'):
            self.detail_row(card, key, PROFILE_TITLES[key])

        if modern:
            self.detail_row(card, 'crowd.chant', 'Crowd chant', extras=(sounds.button('crowd.chant'),),
                            tooltip='The fans’ chant during in-ring introductions for this attire.')

    # KOC II's WRESTLER NAME screen: 入れ替え is ON / OFF, 中間 is 空白 / なし / ・ / ＝ (game_labels.name_option).
    NAME_VALUES = {'profile.flip_name': ((0, 'Off'), (1, 'On')),
                   'profile.separator': ((0, 'Space'), (1, 'None'), (2, '・'), (3, '＝'))}

    def _name_row(self, card, modern):
        """Name · Short Name · Long Name · Flip Name · Separator, captions above the boxes (KOC II: the WRESTLER
        NAME screen's own captions and values, with the English on hover)."""
        from koctool.qt.pages import game_labels
        from koctool.model.short_name_fit import MAX_CHARACTERS
        page = self.page
        first = self.text_control('first', MAX_CHARACTERS if modern else 15)
        if modern:
            first.setValidator(ShortNameValidator(page, first))
            first.setToolTip(f'Short Name allows {MAX_CHARACTERS} half-width or 7 full-width characters. '
                             'Extra-wide lettering may need fewer characters.')
        last = self.text_control('last', 20 if modern else 23)
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(2)
        captions = ('Short Name', 'Long Name') if modern else ('Left Name', 'Right Name')
        columns = [(captions[0], first, 3), (captions[1], last, 4)]
        entries = [('profile', 'first', first, set_text), ('profile', 'last', last, set_text)]
        for key, caption in (('profile.flip_name', 'Flip Name'), ('profile.separator', 'Separator')):
            field = page.field(key)
            if field is None:
                continue
            options = list(field.options)
            if modern and {v for v, _ in options} == {v for v, _ in self.NAME_VALUES[key]}:
                options, tips = [], {}
                for value, slot in self.NAME_VALUES[key]:
                    text, tip = game_labels.name_option(slot, modern)
                    options.append((value, text))
                    if tip:
                        tips[value] = tip
            else:
                if key == 'profile.flip_name' and {v for v, _ in options} == {0, 1}:
                    options = [(0, 'No'), (1, 'Yes')]
                options, tips = game_options(options, modern)
            control = OptionCombo(options, page.value('detail', key), minimum_width=80)
            control.value_changed.connect(lambda v, k=key: page.set_values('detail', {k: v}))
            control.set_tips(tips)
            columns.append((caption, control, 2))
            entries.append(('detail', key, control, set_combo))
        for column, (caption, control, stretch) in enumerate(columns):
            text, tip = game_labels.name_caption(caption, modern)
            heading = label(text, 'faint')
            heading.setToolTip(tip or '')
            if modern and control is first:
                counter = label('', 'faint')
                counter.setToolTip(first.toolTip())

                def update_count(value):
                    from koctool.model.edit_text import game_name
                    stored = value if page.model.records.halfwidth_names else game_name(value)
                    counter.setText(f'{len(stored.encode("cp932", errors="replace"))}/{MAX_CHARACTERS} bytes')

                first.textChanged.connect(update_count)
                update_count(first.text())
                name_heading = QHBoxLayout()
                name_heading.addWidget(heading)
                name_heading.addStretch(1)
                name_heading.addWidget(counter)
                grid.addLayout(name_heading, 0, column)
            else:
                grid.addWidget(heading, 0, column)
            grid.addWidget(control, 1, column)
            grid.setColumnStretch(column, stretch)
        name_row = self.field_row('Name', holder, tooltip=NAME_TIPS['first'])
        name_row.caption.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        name_row.caption.setFixedHeight(first.sizeHint().height() + 22)
        self.bind(name_row, entries)
        card.add(name_row)

    # ------------------------------------------------------------ refresh
    def refresh(self):
        super().refresh()
        if self.template is not None:
            try:
                self.template.setText(self.page.display_name())
            except RuntimeError:
                self.template = None
        sound_player(self.page).refresh()

    def load(self):
        self.template = None
        super().load()


# ------------------------------------------------------------ Name Entry
NAME_ORDER_STRINGS = (23, 22)       # Red / Green text table: the name order, normal then swapped (入替)


def name_orders(details):
    """((text, English), (text, English)) for the normal and swapped name order, as the game stores them
    ('ＬＥＦＴ ＮＡＭＥ と ＲＩＧＨＴ ＮＡＭＥ' → 'Left Name and Right Name')."""
    import unicodedata
    strings = getattr(details, 'strings', None) or ()
    result = []
    for index, fallback in zip(NAME_ORDER_STRINGS, ('LEFT NAME と RIGHT NAME', 'RIGHT NAME と LEFT NAME')):
        text = strings[index] if index < len(strings) and 'と' in str(strings[index]) else fallback
        plain = unicodedata.normalize('NFKC', text)
        english = ' '.join('and' if word == 'と' else word.capitalize() for word in plain.split())
        result.append((text, english))
    return tuple(result)


class NameEntryTab(FormTab):
    """Red / Green's ネームエントリー: NICK NAME, LEFT NAME, RIGHT NAME, CHANGE COMMON NAME (the game's 入替: swaps
    which name comes first) and CENTER POINT (the mark between them), captioned from the name screen's texture."""
    title = 'Name Entry'
    preview = True

    def build(self):
        from koctool.qt.pages import game_labels
        page = self.page
        values = page.work.profile
        card = self.card()

        def row(english, control, entries, tooltip=None):
            shown, tip = game_labels.name_caption(english)
            # The texture's captions are upper case; a row without one (Alternate Nickname) matches them.
            shown = shown.upper() if shown == english else shown
            line = FieldRow(shown, control, tooltip=game_labels.hover(shown, english, tooltip) if tip else tooltip,
                            extras_width=self.extras_width)
            self.bind(line, entries)
            card.add(line)
        nickname = self.text_control('nickname', 35)
        row('Nick Name', nickname, [('profile', 'nickname', nickname, set_text)], NAME_TIPS['nickname'])
        if 'nickname2' in values:
            second = self.text_control('nickname2', 35)
            row('Alternate Nickname', second, [('profile', 'nickname2', second, set_text)], NAME_TIPS['nickname2'])
        first = self.text_control('first', 15)
        row('Left Name', first, [('profile', 'first', first, set_text)], NAME_TIPS['first'])
        last = self.text_control('last', 23)
        row('Right Name', last, [('profile', 'last', last, set_text)], NAME_TIPS['first'])
        field = page.field('profile.flip_name')
        if field is not None:
            # The game's CHANGE COMMON NAME is an action (入替: swap LEFT NAME and RIGHT NAME): a button as wide as
            # the text boxes showing the game's own caption for the current order (its text table, strings 23 /
            # 22: ＬＥＦＴ ＮＡＭＥ と ＲＩＧＨＴ ＮＡＭＥ, swapped ＲＩＧＨＴ ＮＡＭＥ と ＬＥＦＴ ＮＡＭＥ), lit while swapped.
            orders = name_orders(page.details)
            swap = button(orders[0][0], checkable=True)
            swap.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            swap.clicked.connect(lambda on: page.set_values('detail', {'profile.flip_name': int(on)}))

            def show_swap(control, value):
                swapped = str(value) == '1'
                text, english = orders[swapped]
                control.setChecked(swapped)
                control.setText(text)
                control.setToolTip(f'{english}\nClick to swap which name comes first.')
            row('Change Common Name', swap, [('detail', 'profile.flip_name', swap, show_swap)])
        made = self.detail_control('profile.separator')
        if made is not None:
            control, setter = made
            row('Center Point', control, [('detail', 'profile.separator', control, setter)])


# ----------------------------------------------------------- Availability
class AvailabilityPopup(QFrame):
    """The roster availability (Available / Unlockable / Hidden and the stored flag value) in a small window
    that opens under the wrestler's availability badge; it closes on a click outside it or Escape. Edits are
    drafts like any other."""

    AVAIL_TIP = ('Whether this wrestler is available, unlocked by the game, or hidden in this roster or menu; '
                 'the second box is the stored flag value.')

    def __init__(self, page, parent):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setProperty('card', True)
        self.page = page
        self.info = None
        self.info_key = None
        self.task = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(FRAME_PADDING, FRAME_PADDING, FRAME_PADDING, FRAME_PADDING)
        layout.setSpacing(6)
        self.avail_state = OptionCombo(AVAILABILITY_STATES, None, minimum_width=120)
        self.avail_code = OptionCombo((), None, minimum_width=90)
        self.avail_state.value_changed.connect(self._avail_state_changed)
        self.avail_code.value_changed.connect(self._avail_code_changed)
        self.avail_row = FieldRow('Availability', self.avail_state, self.avail_code, tooltip=self.AVAIL_TIP,
                                  extras_width=0)
        self.avail_row.body.setStretch(0, 3)
        self.avail_row.body.setStretch(1, 2)
        self.avail_row.reset_requested.connect(self._avail_reset)
        layout.addWidget(self.avail_row)
        self.note = label('', 'faint', wrap=True)
        self.note.hide()                 # only for a problem, so the popup is the Promotions popup's size
        layout.addWidget(self.note)
        self.setFixedWidth(POPUP_WIDTH)
        for widget in (self.avail_state, self.avail_code):
            widget.setEnabled(False)

    def open_at(self, anchor):
        """Show under ``anchor`` (kept on its screen)."""
        self._avail_request()
        self.adjustSize()
        from PyQt6.QtCore import QPoint
        position = anchor.mapToGlobal(QPoint(0, anchor.height() + 4))
        screen = anchor.screen().availableGeometry()
        position.setX(max(screen.left(), min(position.x(), screen.right() - self.width())))
        self.move(position)
        self.show()
        self.avail_state.setFocus()

    def _avail_tip(self, note):
        """The flag's details (database, stored value, game default) under the row."""
        if self.note.text() != (note or ''):
            self.note.setText(note or '')
            self.note.setVisible(bool(note))
            self.adjustSize()

    def _avail_request(self):
        page = self.page
        model, key = page.model, page.wrestler_key()
        if model is None or key is None:
            return
        token = (id(model), key)
        if self.info_key == token:
            self._avail_show()
            return
        self.info, self.info_key = None, None
        if self.task is not None:
            self.task.cancel()

        def work(context):
            from koctool.qt.pages import wrestler_data as data
            return data.availability_info(model, key)

        def done(info):
            if (id(page.model), page.wrestler_key()) != token:
                return
            self.info, self.info_key = info, token
            self._avail_show()

        def failed(exc):
            if not isinstance(exc, CancelledError):
                try:
                    self._avail_tip(f'Availability unavailable: {exc}')
                except RuntimeError:
                    pass
        self.task = run_task(work, done=done, failed=failed)

    def _avail_value(self):
        ref, stored = self.info[0], self.info[1]
        page = self.page
        return page.drafts.get((page.availability_identity(), 'availability', ref), stored)

    def _avail_show(self):
        try:
            self.avail_row.isVisible()
        except RuntimeError:
            return
        page = self.page
        if self.info is None:
            self._avail_tip('This database has no availability flag for this wrestler.')
            self.avail_row.set_state('', False)
            return
        from koctool.qt.pages import wrestler_data as data
        ref, stored, default, unlocks, hidden, bank = self.info
        modern = page.modern
        value = self._avail_value()
        state = data.availability_state(value, modern)
        self.avail_state.set_value(state)
        codes = data.availability_codes(page.model, self.info, state)
        if value not in codes:
            codes.insert(0, value)
        self.avail_code.set_options([(c, f'{c:04X}') for c in codes], value)
        self.avail_state.setEnabled(True)
        self.avail_code.setEnabled(len(codes) > 1)
        self._avail_tip('')             # the row says it all (the note only reports problems)
        self.avail_row.set_state('changed' if value != stored else 'applied' if stored != default else '',
                                 value != default)

    def _avail_state_changed(self, state):
        if self.info is None:
            return
        from koctool.qt.pages import wrestler_data as data
        ref, stored, default = self.info[:3]
        current = self._avail_value()
        if data.availability_state(current, self.page.modern) == state:
            return
        codes = data.availability_codes(self.page.model, self.info, state)
        preferred = [c for c in (stored, default) if c in codes]
        if not codes:
            self.page.window.toast('This wrestler has no value for that availability.', 'warning')
            self._avail_show()
            return
        self._avail_set(preferred[0] if preferred else codes[0])

    def _avail_code_changed(self, value):
        if self.info is not None and value is not None:
            self._avail_set(value)

    def _avail_set(self, value):
        page = self.page
        ref, stored = self.info[0], self.info[1]
        key = (page.availability_identity(), 'availability', ref)
        if value == stored:
            page.drafts.pop(key, None)
        else:
            page.drafts[key] = value
        page._after_change()
        self._avail_show()

    def _avail_reset(self):
        if self.info is not None:
            self._avail_set(self.info[2])

    def availability_info(self):
        return self.info if self.info_key == (id(self.page.model), self.page.wrestler_key()) else None

    def refresh(self):
        if not self.isVisible():
            return
        try:
            if self.info_key == (id(self.page.model), self.page.wrestler_key()):
                self._avail_show()
            else:
                self._avail_request()
        except RuntimeError:
            pass


# ---------------------------------------------------------------- points
class PointsFooter(Card):
    """The edit points: KOC II's total / limit; Red / Green's 残りポイント (points left / limit) like the game."""

    def __init__(self, page):
        super().__init__(padding=12, spacing=6)
        self.page = page
        row = QHBoxLayout()
        self.remaining = not page.modern
        if self.remaining:
            from koctool.qt.pages import game_labels
            text, tip = game_labels.screen('Remaining Points')
            heading = label(text, 'section')
            heading.setToolTip(tip or '')
        else:
            heading = label('TOTAL EDIT POINTS', 'section')
        row.addWidget(heading)
        row.addStretch(1)
        self.special = label('', 'faint')
        row.addWidget(self.special)
        row.addSpacing(16)
        self.total = label('—', 'h2')
        row.addWidget(self.total)
        self.add(row)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.add(self.bar)

    mode = 'main'

    def set_mode(self, mode):
        """'main' (the edit points) or 'special' (Red / Green's special-skill frames: their own points)."""
        self.mode = mode
        self.update_points()

    def update_points(self):
        page = self.page
        values = page.work.details
        try:
            if page.modern:
                points = page.details.points.calculate(values)
                total, limit = points.total, points.limit
                special = f'Match special skills: {points.special} / {points.special_limit}'
            else:
                # Red / Green count down: the points left (残りポイント), as the game shows them.
                menu = page.details.legacy_menu
                total, extra = menu.calculate(values)
                limit = menu.limit
                special = f'Special skills left: {menu.special_limit - extra} / {menu.special_limit}'
                if self.mode == 'special':
                    total, limit, special = extra, menu.special_limit, ''
        except (ValueError, KeyError, AttributeError, TypeError):
            self.total.setText('—')
            self.special.setText('')
            return
        self.total.setText(f'{limit - total} / {limit}' if self.remaining else f'{total} / {limit}')
        set_role(self.total, 'error' if total > limit else 'h2')
        self.bar.setRange(0, max(1, limit))
        self.bar.setValue(max(0, limit - total) if self.remaining else min(total, limit))
        self.special.setText(special)


# ---------------------------------------------------------------- Skills
class SkillsTab(FormTab):
    title = 'Skills'

    def build(self):
        page = self.page
        self.points = {}
        self.footer = PointsFooter(page)
        if page.modern:
            self._modern()
        else:
            self._legacy()
        self.set_footer(self.footer)

    def _skill_row(self, card, key, title=None):
        points = self.points_label()
        made = self.detail_row(card, key, title, extras=(points,))
        if made:
            self.points[key] = points
        return made

    def _modern(self):
        # One card: the skills, then the Match Special Skills preset and its three settings.
        card = self.card('Skills')
        for i in range(15):
            self._skill_row(card, f'skill.{i}')
        self.preset_row = self._skill_row(card, 'skill.preset')
        settings = [f'skill.{i}' for i in (16, 17, 18) if self.page.field(f'skill.{i}') is not None]
        if self.preset_row:
            control = self.preset_row[1]
            control.value_changed.disconnect()
            control.value_changed.connect(self.choose_preset)
            control.setToolTip('Choose a preset, or Free Selection to set the three settings individually.')
            # The preset chooses the three settings, so its reset puts them back too.
            self.bindings[-1].entries.extend(('detail', key, None, None) for key in settings)
        self.settings = []
        for key in settings:
            made = self._skill_row(card, key)
            if made:
                self.settings.append(made[1])

    def choose_preset(self, value):
        page = self.page
        value = int(value)
        changes = {'skill.preset': value}
        if value >= 0:
            triple = page.details.skill_presets[value]
            changes.update({f'skill.{16 + slot}': triple[slot] for slot in range(3)})
        page.set_values('detail', changes)

    def _legacy(self):
        card = self.card('Skills')
        for key in [*(f'skill.{i}' for i in range(14)), 'skill.tag', 'skill.cut']:
            self._skill_row(card, key)
        combined = self.card('Special Skills')
        combined.setToolTip('A combined special skill grants up to three settings. '
                            'Combined and individual special skills share a 50-point budget.')
        self._skill_row(combined, 'skill.extra.3', 'Special skills')
        self.components = []
        for i in range(3):
            value = QLineEdit()
            value.setReadOnly(True)
            combined.add(self.field_row(f'Setting {i + 1}', value, reset=False))
            self.components.append(value)
        individual = self.card('Individual Special Skills')
        self.focused = 'skill.extra.0'
        for i in range(3):
            made = self._skill_row(individual, f'skill.extra.{i}', f'Setting {i + 1}')
            if made:
                made[1].installEventFilter(self)
                made[1].setProperty('skill_key', f'skill.extra.{i}')
        self.description = label('', 'muted', wrap=True)
        self.description.setMinimumHeight(48)
        individual.add(self.description)

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if event.type() == QEvent.Type.FocusIn and obj.property('skill_key'):
            self.focused = obj.property('skill_key')
            self._update_special()
        return False

    def _update_special(self):
        page = self.page
        if page.modern:
            return
        menu = page.details.legacy_menu
        values = page.work.details
        try:
            for widget, text in zip(self.components, menu.components(values['skill.extra.3'])):
                widget.setText(text)
            self.description.setText('\n'.join(menu.description(values[self.focused])))
        except (ValueError, KeyError):
            pass

    def refresh(self):
        super().refresh()
        page = self.page
        values = page.work.details
        try:
            if page.modern:
                points = page.details.points.calculate(values)
                for key, widget in self.points.items():
                    widget.setText(f'{points.special} / {points.special_limit}' if key == 'skill.preset'
                                   else str(points.costs.get(key, '—')))
                free = int(values.get('skill.preset', -1)) == -1
                for control in getattr(self, 'settings', ()):
                    control.setEnabled(free)
                    control.setToolTip(control.current_tip() if free else
                                       'Choose Free Selection to edit the settings individually.')
            else:
                menu = page.details.legacy_menu
                for key, widget in self.points.items():
                    try:
                        cost = menu.skill_cost(key, values[key])
                    except (ValueError, KeyError):
                        cost = None
                    widget.setText('—' if cost is None else str(cost))
        except (ValueError, KeyError, AttributeError):
            for widget in self.points.values():
                widget.setText('—')
        self._update_special()
        if hasattr(self, 'footer'):
            self.footer.update_points()


# ------------------------------------------------------------ Skill Edit
class LegacySkillTab(SkillsTab):
    """Red / Green's スキルエディット in the game's order (所属団体 … 返し, the special skills, 魂ボタン … カット,
    声1 / 声2, 好きな色, 人気) under its INDEX ▼ / SETTING ▼ captions, with rows like KOC II's Skills tab: the
    caption, the value as wide as the column, and each skill's edit points on the right. 複合特殊スキル and
    単体特殊スキル open their own frame with NEXT (as the game's NEXT does), with Back at its foot. 残りポイント
    underneath: the points left (the special skills' own on their frames). Captions come from the edit
    screen's texture."""
    title = 'Skill Edit'
    MAIN, COMBINED, INDIVIDUAL = range(3)

    def build(self):
        from PyQt6.QtWidgets import QStackedWidget
        from koctool.qt.pages import game_labels
        page = self.page
        self.points = {}            # skill key -> its edit-points label (the right-hand column, as on KOC II)
        self.footer = PointsFooter(page)
        self.frames = QStackedWidget()
        self.content.addWidget(self.frames)
        sounds = sound_player(page)
        card = self._frame()
        # 所属団体 … 返し
        stables = page.records.stable_names(page.row)
        stable = self.profile_options('stable', list(enumerate(stables)))
        self._row(card, 'Promotion', stable, [('profile', 'stable', stable, set_combo)])
        for key in ('profile.weight_class', 'profile.nationality', 'profile.build'):
            self._detail(card, key, PROFILE_TITLES[key])
        for key, english, low, high, unit in (('height', 'Height', 150, 250, ' cm'),
                                              ('weight', 'Weight', 50, 400, ' kg')):
            control = self.profile_number(key, low, high, unit)
            self._row(card, english, control, [('profile', key, control, set_number)])
        for key, english, options in (('year', 'Birth Year', [('', '—')] + [(y, str(y)) for y in range(1900, 2022)]),
                                      ('month', 'Birth Month', [(0, '—')] + [(m, str(m)) for m in range(1, 13)]),
                                      ('day', 'Birth Day', [(0, '—')] + [(d, str(d)) for d in range(1, 32)])):
            control = self.profile_options(key, options)
            self._row(card, english, control, [('profile', key, control, set_combo)])
        self._detail(card, 'profile.fight_style', PROFILE_TITLES['profile.fight_style'])
        shown, tip = game_labels.reversal_style()
        self._detail(card, 'profile.reversal_probability', shown=shown, tip=tip)
        self._detail(card, 'profile.reversal_moves', PROFILE_TITLES['profile.reversal_moves'])
        # The special skills: NEXT opens their frames.
        base = game_labels.lookup(('skills',), 'Special Skills') or 'Special Skills'
        self.special_names = {}
        for frame, prefix, english in ((self.COMBINED, '複合', 'Combined Special Skill'),
                                       (self.INDIVIDUAL, '単体', 'Individual Special Skill')):
            name = f'{english.split()[0]} {base}' if base.isascii() else prefix + base
            self.special_names[frame] = (name, english)
            self._row(card, None, self._next_button(frame), [], shown=name, tip=english)
        # 魂ボタン … カット
        for key in [*(f'skill.{i}' for i in range(14)), 'skill.tag', 'skill.cut']:
            self._detail(card, key)
        # 声1 / 声2 (with their sounds), 好きな色, 人気
        for key in ('profile.voice1', 'profile.voice2'):
            self._detail(card, key, PROFILE_TITLES[key], extras=(sounds.button(key),),
                         tooltip='The shout used by moves whose Voice column selects it.')
        for key in ('profile.favourite_colour', 'profile.popularity'):
            self._detail(card, key, PROFILE_TITLES[key])
        self._combined_frame()
        self._individual_frame()
        self.frames.setCurrentIndex(self.MAIN)
        self.set_footer(self.footer)

    # ------------------------------------------------------------- layout
    def _frame(self):
        """A frame of the stack: a card headed INDEX ▼ / SETTING ▼ (the game's column captions), each over its
        column."""
        from koctool.qt.pages import game_labels
        card = Card(padding=FRAME_PADDING, spacing=4)
        head = QHBoxLayout()
        head.setContentsMargins(8, 0, 4, 2)          # a FieldRow's own insets, so the captions line up
        head.setSpacing(8)
        for key, english, width in (('INDEX', 'Index', LABEL_WIDTH), ('SETTING', 'Setting', None)):
            text, tip = game_labels.screen(key, english)
            heading = label(text + ' ▼', 'section')
            heading.setToolTip(tip or '')
            if width:
                heading.setFixedWidth(width)
                head.addWidget(heading)
            else:
                head.addWidget(heading, 1)
        card.add(head)
        holder = QWidget()
        column = QVBoxLayout(holder)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(card)
        column.addStretch(1)
        self.frames.addWidget(holder)
        return card

    def _row(self, card, english, control, entries, *, shown=None, tip=None, extras=(), tooltip=None):
        """A row like KOC II's Skills rows: the caption, then the value (or NEXT) as wide as the column."""
        if shown is None:
            from koctool.qt.pages.game_labels import caption
            shown, tip = caption(english, self.page.modern, tooltip)
        control.setSizePolicy(QSizePolicy.Policy.Expanding, control.sizePolicy().verticalPolicy())
        # Every row keeps the reset button's place (hidden until a value differs), so all values end level.
        row = FieldRow(shown, control, tooltip=tip, extras_width=self.extras_width)
        for extra in extras:
            row.add_extra(extra)
        if entries:
            self.bind(row, entries)
        card.add(row)
        return row

    def _detail(self, card, key, title=None, *, shown=None, tip=None, extras=(), tooltip=None):
        made = self.detail_control(key)
        if made is None:
            return None
        control, setter = made
        field = self.page.field(key)
        if key.startswith('skill.'):
            points = self.points_label()
            self.points[key] = points
            extras = (*extras, points)
        row = self._row(card, title or field.label, control, [('detail', key, control, setter)], shown=shown,
                        tip=tip, extras=extras, tooltip=tooltip)
        return row, control

    def detail_control(self, key, *, width=None):
        """Skill values in the game's words (なし, 弱い, 速い …, as its screen shows them) with the English on
        hover; the model keeps them in English."""
        made = super().detail_control(key, width=width)
        if made is None or not key.startswith('skill.'):
            return made
        from koctool.model.editor_labels import GENERIC_SKILL_TEXT
        japanese = {english: text for text, english in GENERIC_SKILL_TEXT.items()}
        control, setter = made
        if not isinstance(control, OptionCombo):
            return made
        options = [(value, japanese.get(str(text), text)) for value, text in control.options]
        if options != list(control.options):
            control.set_options(options, control.value())
        return control, setter

    def _next_button(self, frame):
        from koctool.qt.pages import game_labels
        text, tip = game_labels.screen('NEXT')
        widget = button(text, 'arrow-right', clicked=lambda: self.open_frame(frame),
                        tooltip=(tip + '\n' if tip else '') + 'Open the settings')
        return widget

    def _back(self, card):
        line = QHBoxLayout()
        line.setContentsMargins(4, 8, 0, 0)
        line.addWidget(button('Back', 'chevron-left', variant='ghost', clicked=lambda: self.open_frame(self.MAIN)))
        line.addStretch(1)
        card.add(line)

    def _title(self, card, frame):
        """The frame's first line: the special skill's caption (as the game heads its frame)."""
        name, english = self.special_names[frame]
        heading = label(name, 'h3')
        heading.setToolTip(english)
        heading.setContentsMargins(8, 4, 0, 4)          # over the captions, like the INDEX ▼ heading
        return heading

    def _combined_frame(self):
        """複合特殊スキル: the combined skill, then the three settings it grants (shown only)."""
        card = self._frame()
        name, english = self.special_names[self.COMBINED]
        self._detail(card, 'skill.extra.3', shown=name, tip=english)
        self.components = []
        for i in range(3):
            value = QLineEdit()                         # shown only: the combined skill decides them
            value.setReadOnly(True)
            self._row(card, f'Setting {i + 1}', value, [])
            self.components.append(value)
        self._back(card)

    def _individual_frame(self):
        """単体特殊スキル: its three settings, and the focused one's [条件] / [効能] / [備考] underneath."""
        card = self._frame()
        card.add(self._title(card, self.INDIVIDUAL))
        self.focused = 'skill.extra.0'
        for i in range(3):
            made = self._detail(card, f'skill.extra.{i}', f'Setting {i + 1}')
            if made:
                made[1].installEventFilter(self)
                made[1].setProperty('skill_key', f'skill.extra.{i}')
        box = Card(padding=FRAME_PADDING, spacing=2)
        self.description = label('', 'muted', wrap=True)
        self.description.setMinimumHeight(64)
        box.add(self.description)
        card.add(box)
        self._back(card)

    def open_frame(self, frame):
        self.frames.setCurrentIndex(frame)
        self.footer.set_mode('special' if frame != self.MAIN else 'main')
        self.scroll.verticalScrollBar().setValue(0)
        self.refresh()

    # ------------------------------------------------------------ refresh
    def _update_special(self):
        menu = self.page.details.legacy_menu
        values = self.page.work.details
        try:
            for widget, text in zip(self.components, menu.components(values['skill.extra.3'])):
                widget.setText(text)
            lines = menu.description(values[self.focused])
        except (ValueError, KeyError, AttributeError):
            return
        heads = ('[条件]', '[効能]', '[備考]')
        self.description.setText('\n'.join(line if str(line).startswith(('[', '［')) else f'{head} − {line}'
                                           for head, line in zip(heads, lines)))

    def refresh(self):
        FormTab.refresh(self)
        page = self.page
        values = page.work.details
        try:
            menu = page.details.legacy_menu
            for key, widget in self.points.items():
                try:
                    cost = menu.skill_cost(key, values[key])
                except (ValueError, KeyError):
                    cost = None
                widget.setText('—' if cost is None else str(cost))
        except AttributeError:
            pass
        self._update_special()
        self.footer.update_points()


# ------------------------------------------------------------ Parameters
class ParametersTab(FormTab):
    """The classic layout: for Offence and Defence, an INDEX / POINT list beside the parameter wheel."""
    title = 'Parameters'
    extras_width = None

    def build(self):
        from koctool.model.editor_labels import PARAMETER_HEADINGS
        page = self.page
        row = QHBoxLayout()
        row.setSpacing(FRAME_GAP)
        self.charts = []
        from koctool.qt.pages import game_labels

        def heading_label(key):
            # Red / Green: the edit screen's own OFFENSE / DEFENSE / INDEX / POINT captions.
            text, tip = game_labels.screen(key)
            widget = label(text, 'section')
            widget.setToolTip(tip or '')
            return widget
        for side, heading in enumerate(('OFFENCE', 'DEFENCE')):
            card = Card(padding=FRAME_PADDING, spacing=6)
            card.add(heading_label(PARAMETER_HEADINGS[side]))
            inner = QHBoxLayout()
            inner.setSpacing(14)
            column = QVBoxLayout()
            column.setSpacing(0)
            head = QHBoxLayout()
            head.setContentsMargins(8, 0, 0, 4)
            index_label = heading_label('INDEX')
            index_label.setFixedWidth(132)
            head.addWidget(index_label)
            head.addWidget(heading_label('POINT'))
            head.addStretch(1)
            column.addLayout(head)
            fields = [f for f in page.work.fields if f.section == 'PARAMETER' and f.group == heading]
            from koctool.qt.pages.game_labels import caption
            names = []
            for field in fields:
                shown, tip = caption(field.label, page.modern, groups=(('offence',), ('defence',))[side])
                names.append(field.label if shown == field.label else f'{shown} ({tip or field.label})')
                made = self.detail_control(field.key, width=76)
                if made is None:
                    continue
                control, setter = made
                line = FieldRow(shown, control, label_width=124, tooltip=tip)
                line.layout().setStretch(1, 0)          # compact: label, value, reset
                self.bind(line, [('detail', field.key, control, setter)])
                column.addWidget(line)
            column.addStretch(1)
            inner.addLayout(column)
            chart = RadarChart(names, defence=bool(side))
            chart.setMinimumSize(230, 230)
            inner.addWidget(chart, 1)
            card.add(inner)
            self.charts.append((chart, [f.key for f in fields]))
            row.addWidget(card, 1)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self.content.addWidget(holder)
        self.content.addWidget(label('Each parameter ranges from 1 to 10. Hover a wheel to read its axes.', 'faint'))
        self.footer = PointsFooter(page)
        self.set_footer(self.footer)

    def refresh(self):
        super().refresh()
        values = self.page.work.details
        for chart, keys in getattr(self, 'charts', ()):
            try:
                chart.set_values([int(values[k]) for k in keys])
            except (KeyError, ValueError):
                pass
        if hasattr(self, 'footer'):
            self.footer.update_points()
