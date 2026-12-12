"""KOC II's Unlockables additions (the user, 2026-10-22: "Implement the Unlocks and hidden extras in the unlockables
page", "Developer stuff on a the Unlockables page in tabs"): the Secret Shop tab (model.secret_shop), the Hidden
extras cards of the Hidden Content tab — the password, the unlock-everything routine, the hidden wrestlers, the
Dojo, the option values the game hides (model.unlock_extras) — and the developers' files' tabs (model.dev_files).
The page (unlocks.UnlocksPage) owns the drafts; these widgets show them and send edits back to it."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QHBoxLayout, QLineEdit, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from koctool.model import dev_files, secret_shop, unlock_extras
from koctool.qt.pages.modes_common import (AVAILABLE, HIDDEN, UNLOCK, Column, NoWheelCombo, RecordTable,
                                           detail_header, note, section, set_badge)
from koctool.qt.widgets import Card, button, label, overlay_scrollbar

KOC2 = 'SLPM_656.02'
REGULAR_ROSTER = 2000           # (the regular roster's file: its records hold the wrestlers' unlock flags)


def _english(text):
    from koctool.model.caption_english import describe
    return describe((text or '').strip()) or ''


class Extras:
    """A KOC II project's data beyond the unlock IDs (``load``)."""


def load(unlocks, iso_path):
    """Extras of a loaded UnlockRecords, or None (Red / Green have none of these)."""
    if unlocks.profile != KOC2:
        return None
    from koctool.archive.file_types import decoded_entry
    from koctool.iso.inventory_reader import IsoImage
    from koctool.model.stable_records import StableRecords
    text, exe = unlocks.text, unlocks.executable
    x = Extras()
    x.shop, x.shop_tail = secret_shop.read(text.read(secret_shop.ENTRY + 1))
    x.shop_disc = {r.line: r for r in secret_shop.read(decoded_entry(text.original_document, secret_shop.ENTRY))[0]}
    x.categories = secret_shop.categories(text.read(secret_shop.CATEGORIES + 1))
    x.courses = secret_shop.courses(text.read(secret_shop.COURSES + 1))
    x.password = unlock_extras.password(exe)
    with IsoImage(iso_path) as iso:
        disc = iso.read_entry(next(e for e in iso.entries if e.name == iso.serial))
    x.disc_password = unlock_extras.password(disc)
    x.typable = unlock_extras.typable(text.read(unlock_extras.KANJI + 1), text.read(unlock_extras.DICTIONARY + 1))
    x.options = []
    try:
        for category, item, state in unlock_extras.option_defaults(exe):
            x.options.append((category, item, state, unlock_extras.option_name(exe, category, item)))
    except (ValueError, IndexError):
        pass
    x.lessons = unlock_extras.lesson_counts(exe)
    store = StableRecords(text)
    bank = next(b for b in store.banks if b.file == REGULAR_ROSTER)
    x.wrestlers = {m.id: m.name for m in store.members(bank)}
    x.moves = dev_files.moves(text.read(dev_files.MOVES + 1))
    x.sounds = dev_files.sounds(text.read(dev_files.SCRIPT + 1), text.read(dev_files.HEADER + 1))
    return x


def stage_shop(model, drafts, edits, files):
    """``edits`` / ``files`` with the Secret Shop rows ``drafts`` ({line: the row's cells}) written into entry 2396 of
    the freshly opened ``model``'s text archive (the disc's own entry again when every row is the disc's)."""
    from dataclasses import replace as updated
    from koctool.archive.archive_injection import build_archive, prepare_replacement
    from koctool.archive.file_types import decoded_entry
    from koctool.projects.project_replacements import ArchiveEdit
    text = model.unlocks.text
    entry = secret_shop.ENTRY
    rows, tail = secret_shop.read(text.read(entry + 1))
    by_line = {r.line: r for r in rows}
    categories = secret_shop.categories(text.read(secret_shop.CATEGORIES + 1))
    courses = secret_shop.courses(text.read(secret_shop.COURSES + 1))
    for line, cells in drafts.items():
        current = by_line.get(line)
        if current is None or (str(current.flag), current.name) != tuple(cells[:2]):
            raise ValueError('The Secret Shop changed in another editor; edit its rows again.')
        row = secret_shop.ShopRow(line, current.flag, current.name, *cells[2:])
        problems = secret_shop.validate(row, categories, courses)
        if problems:
            raise ValueError(f'Secret Shop, {row.name}: {" ".join(problems)}')
        by_line[line] = row
    data = secret_shop.write([by_line[r.line] for r in rows], tail)
    if data == bytes(text.read(entry + 1)):
        return edits, files
    key = text.iso_key
    changes = dict(edits[key].replacements) if key in edits else dict(text.replacements)
    if data == bytes(decoded_entry(text.original_document, entry)):
        changes.pop(entry, None)                # (the disc's own entry again)
    else:
        item = prepare_replacement(text.document, entry, data, 'Match original', 'Unlocks & Hidden', text.game)
        if entry in changes:
            item = updated(changes[entry], data=item.data, uncomp_size=item.uncomp_size, comp_flag=item.comp_flag,
                           asset_data=item.asset_data, path=item.path)
        changes[entry] = item
    edits[key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
    files[key] = build_archive(text.document, changes, text.game)
    return edits, files


def stage_password(model, value, files):
    """``files`` with the executable (the staged one, else the project's) holding the password ``value``."""
    from koctool.projects.file_replacement import FileReplacement
    key = model.unlocks.key
    staged = files.get(key)
    exe = bytes(staged.data) if getattr(staged, 'data', None) is not None else model.unlocks.executable
    files[key] = FileReplacement(unlock_extras.with_password(exe, value, model.extras.typable))
    return files


# ------------------------------------------------------------------ Secret Shop
def shop_state(row):
    """(badge word, its colour) of a shop row, in the badges' words (the user, 2026-10-22: "Remember Available,
    Unlockable, Hidden badge flag names"): Hidden never offered, Unlockable on sale once its course or courses are
    cleared, Available on sale from the start."""
    if not row.offered:
        return 'Hidden', 'text_faint'
    if not row.course and row.courses.strip() in ('', '0'):
        return 'Available', 'success'
    return 'Unlockable', 'warning'


SHOP_FIELDS = (('price', 'Price', 'Souls it costs (half with the King of Kings title); empty: never on sale'),
               ('description', 'Description', 'What the shop says about it (63 bytes)'),
               ('category', 'Category', 'The shop\'s list it is in (entry 2397); none: never on sale'),
               ('course', 'Course', 'The Survival Road course whose clearing puts it on sale (entry 2400)'),
               ('courses', 'Courses cleared', 'Without a course: how many courses must be cleared'),
               ('difficulty', 'Difficulty', 'At this difficulty or harder'),
               ('picture', 'Picture', 'Its preview picture (entry 2475 + this; -1: none)'))


class ShopTab(QWidget):
    """The Secret Shop's rows (Survival Road's souls shop), each editable on the right; its name and unlock flag the
    game's (the code finds some rows by name, and copies their state into their flags)."""

    def __init__(self, page):
        from koctool.qt.pages.wrestler_widgets import FieldRow
        super().__init__()
        self.page = page
        self._filling = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(note('The souls shop of Survival Road. What a player has bought, or has on sale, is kept in '
                              'their save; here are the rows themselves: their prices, what puts them on sale and '
                              'what they unlock.', 'faint'))
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(10)
        left = Card(padding=12, spacing=8)
        left.add(section('Shop rows'))
        self.table = RecordTable(
            [Column('id', 'ID', 62, mono=True, tip='The row\'s unlock flag (the Unlocks tab\'s ID)'),
             Column('name', 'Name', 230), Column('category', 'Category', 130),
             Column('price', 'Price', 64, align='center', tip='Souls'),
             Column('requirement', 'Requirement', stretch=True, tip='What puts it on sale'),
             Column('status', 'Status', 120, status=True)],
            placeholder='Search names, categories or descriptions', legend=('changed', 'applied'), multi=False,
            filters=(('All', None), ('Available', lambda r: r['state'] == 'Available'),
                     ('Unlockable', lambda r: r['state'] == 'Unlockable'), ('Hidden', lambda r: r['state'] == 'Hidden'),
                     ('Edited', lambda r: r['tone'] in ('changed', 'applied'))),
            count_text='{shown} of {total} shop rows')
        overlay_scrollbar(self.table.view)
        self.table.selection_changed.connect(self._selected)
        left.add(self.table)
        splitter.addWidget(left)
        right = Card(padding=16, spacing=6)
        head, self.title, self.sub, badges, _ = detail_header('Select a shop row')
        self.badge = label('', 'badge')
        badges.addWidget(self.badge)
        right.add(head)
        self.rows = {}
        for key, caption, tip in SHOP_FIELDS:
            if key in ('category', 'course', 'difficulty'):
                widget = NoWheelCombo()
                widget.activated.connect(lambda _=0, k=key: self._commit(k))
            else:
                widget = QLineEdit()
                widget.editingFinished.connect(lambda k=key: self._commit(k))
            widget.setToolTip(tip)
            row = FieldRow(caption, widget, extras_width=0, tooltip=tip)
            row.reset_requested.connect(lambda k=key: self.reset_field(k))
            right.add(row)
            self.rows[key] = (row, widget)
        self.error = label('', 'error', wrap=True)
        self.error.hide()
        right.add(self.error)
        right.add(section('What buying it unlocks'))
        self.content = QTreeWidget()
        self.content.setHeaderHidden(True)
        self.content.setUniformRowHeights(True)
        overlay_scrollbar(self.content)
        right.body.addWidget(self.content, 1)
        splitter.addWidget(right)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([760, 480])
        layout.addWidget(splitter, 1)

    # -------------------------------------------------------------- content
    def row(self, line):
        """The row as it will be: the draft, else the project's."""
        m = self.page.model
        return m.shop_values.get(line) or m.extras.shop[line]

    def state(self, line, field=None):
        m = self.page.model
        now, saved, disc = self.row(line), m.extras.shop[line], m.extras.shop_disc.get(line)
        get = (lambda r: getattr(r, field)) if field else (lambda r: r)
        if get(now) != get(saved):
            return 'changed'
        return 'applied' if disc is not None and get(saved) != get(disc) else ''

    def refresh(self):
        m = self.page.model
        rows = []
        for saved in m.extras.shop:
            r = self.row(saved.line)
            state = self.state(saved.line)
            english = _english(r.name)
            text, tone = shop_state(r)
            rows.append({'id': r.line, 'offered': r.offered, 'state': text, 'tone': state or None,
                         'cells': {'id': f'{r.flag:04X}' if r.flag >= 0 else '—', 'name': r.name,
                                   'category': r.category, 'price': r.price, 'requirement': r.requirement(),
                                   'status': text},
                         'sort': {'id': r.flag, 'price': int(r.price) if r.price.strip().isdigit() else -1},
                         'status': tone, 'search': f'{r.description} {english}',
                         'tips': {'name': '\n'.join(t for t in (english, r.description, _english(r.description)) if t),
                                  'category': _english(r.category), 'requirement': _english(r.course)}})
        self.table.set_rows(rows)
        self.table.ensure_selection()
        self._selected()

    def _selected(self):
        m = self.page.model
        line = self.table.current_id()
        if m is None or line is None:
            self.title.setText('Select a shop row')
            self.sub.setText('')
            return
        r = self.row(line)
        self._filling = True
        try:
            self.title.setText(r.name)
            self.title.setToolTip(_english(r.name))
            self.sub.setText((f'Unlock {r.flag:04X}' if r.flag >= 0 else 'A course / difficulty row (no unlock of its '
                              'own)') + (' · its name is the game\'s key: it stays' if r.keyed else ''))
            set_badge(self.badge, *shop_state(r))
            for key, (row, widget) in self.rows.items():
                value = getattr(r, key)
                if isinstance(widget, NoWheelCombo):
                    items = {'category': m.extras.categories, 'course': m.extras.courses,
                             'difficulty': secret_shop.DIFFICULTIES}[key]
                    widget.set_items(['', *items], value)
                    widget.setToolTip(_english(value) or dict((k, t) for k, _, t in SHOP_FIELDS)[key])
                elif not widget.hasFocus():
                    widget.setText(value)
                state = self.state(line, key)
                row.set_state(state, resettable=bool(state))
            self.error.hide()
        finally:
            self._filling = False
        self._fill_content(r)

    def _fill_content(self, r):
        self.content.clear()
        rows = getattr(self.page, 'rows', {})
        if r.flag < 0:
            QTreeWidgetItem(self.content, ['Nothing of its own: the shop finds this row by its name.'])
            return
        for flag in dict.fromkeys(secret_shop.unlocks(r.flag)):
            unlock = rows.get(flag)
            top = QTreeWidgetItem([f'{flag:04X} · {unlock.name}' if unlock else f'{flag:04X}'])
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            for group, name in (unlock.content[:60] if unlock else ()):
                item = QTreeWidgetItem(top, [f'{group}: {name}'])
                item.setToolTip(0, _english(name.split(' - ', 1)[-1]))
            self.content.addTopLevelItem(top)
        ring = secret_shop.RING_OF.get(r.flag)
        if ring is not None:
            QTreeWidgetItem(self.content, [f'Ring option {ring} (Arenas)'])
        self.content.expandAll()

    # ---------------------------------------------------------------- edits
    def _value(self, key):
        widget = self.rows[key][1]
        return widget.currentText() if isinstance(widget, NoWheelCombo) else widget.text()

    def _commit(self, key):
        if self._filling:
            return
        m = self.page.model
        line = self.table.current_id()
        if m is None or line is None or self.page.busy:
            return
        current = self.row(line)
        value = self._value(key)
        if key in ('price', 'courses', 'picture'):
            value = value.strip()
        if value == getattr(current, key):
            return
        self.set_field(line, key, value)

    def set_field(self, line, key, value):
        m = self.page.model
        new = secret_shop.edited(self.row(line), **{key: value})
        problems = secret_shop.validate(new, m.extras.categories, m.extras.courses)
        if problems:
            self.error.setText(' '.join(problems))
            self.error.show()
            self._filling = True
            try:
                widget = self.rows[key][1]
                if isinstance(widget, NoWheelCombo):
                    widget.set_items([widget.itemText(i) for i in range(widget.count())], getattr(self.row(line), key))
                else:
                    widget.setText(getattr(self.row(line), key))
            finally:
                self._filling = False
            return
        m.remember()
        if new == m.extras.shop[line]:
            m.shop_values.pop(line, None)
        else:
            m.shop_values[line] = new
        self.page.refresh_view()
        self.page.changed()

    def reset_field(self, key):
        m = self.page.model
        line = self.table.current_id()
        if m is None or line is None:
            return
        disc = m.extras.shop_disc.get(line, m.extras.shop[line])
        self.set_field(line, key, getattr(disc, key))


# ----------------------------------------------------------- Hidden extras
WRESTLER_ORDER = (147, 151, 152, 153, 154, 45)
OPTION_PAGES = {14: ('Arenas…', 'arenas'), 16: ('Arenas…', 'arenas'), 24: ('Referees…', 'referees')}


class ExtrasCards:
    """The Hidden Content tab's extras: built into its column, refreshed with the page."""

    def __init__(self, page, column, model):
        from koctool.qt.pages.wrestler_widgets import FieldRow
        from koctool.model.survival_rules import LABELS
        self.page = page
        x = model.extras
        column.addWidget(section('Hidden extras'))
        # the password
        card = Card(padding=14, spacing=6)
        card.add(label('Password', 'h2'))
        card.add(note('Typed as a wrestler\'s given name in Edit Mode, it runs the developers\' unlock-everything '
                      'routine (below). Full-width characters the name-entry keyboard can type, up to ten.', 'muted'))
        self.password = QLineEdit()
        self.password.setToolTip('The name the game compares a confirmed given name with (EE 0x3AB7A0, 20 bytes)')
        self.password.editingFinished.connect(self._password_edited)
        self.password_row = FieldRow('Password', self.password, extras_width=0,
                                     tooltip='The game\'s name-entry password')
        self.password_row.reset_requested.connect(self._password_reset)
        card.add(self.password_row)
        self.password_error = label('', 'error', wrap=True)
        self.password_error.hide()
        card.add(self.password_error)
        column.addWidget(card)
        # the unlock-everything routine
        card = Card(padding=14, spacing=6)
        card.add(label('Unlock everything', 'h2'))
        card.add(note('The password runs 0x100C40: every unlock 003C-0116 with its wrestlers and colours, every ring, '
                      'every shop row bought, 400 Edit points, 9,999 souls and every promotion\'s rank — written into '
                      'the player\'s save. Forcing every unlock on here gives the same availability without '
                      'touching saves.', 'muted'))
        actions = QHBoxLayout()
        self.force_all = button('Force every unlock on', 'unlock', clicked=lambda _=False: page.force_ids(None),
                                tooltip='Every unlock ID forced on (the Unlocks tab); nothing written into saves')
        actions.addWidget(self.force_all)
        self.revert_all = button('Revert Unlock Everything', 'undo', variant='ghost',
                                 clicked=page.revert_unlock_everything,
                                 tooltip='Remove all forced unlock overrides and restore normal game conditions')
        actions.addWidget(self.revert_all)
        actions.addStretch(1)
        card.body.addLayout(actions)
        card.add(note('Revert clears every forced unlock override in this project. Apply changes, save and rebuild '
                      'the ISO, then restart the game. Unlocks already earned or written into a memory-card save '
                      'remain in that save; individual content edits are kept.', 'muted'))
        column.addWidget(card)
        # the hidden wrestlers
        card = Card(padding=14, spacing=4)
        card.add(label('Hidden wrestlers', 'h2'))
        card.add(note('Wrestlers the regular roster keeps behind unlocks: 0093 behind 0019, which nothing in the game '
                      'earns; the Trainees 0097-009A behind 0018 (and 0004, 引退); 山本 小鉄 002D behind 000D (the '
                      'Dojo\'s course 10).', 'muted'))
        self.wrestlers = {}
        for identity in WRESTLER_ORDER:
            name = x.wrestlers.get(identity, '')
            line = QHBoxLayout()
            line.setSpacing(8)
            caption = label(f'{identity:04X}  {name.strip() or "(unnamed)"}')
            caption.setToolTip(_english(name))
            caption.setFixedWidth(260)
            line.addWidget(caption)
            flags = label(' + '.join(f'{f:04X}' for f in unlock_extras.HIDDEN_WRESTLERS[identity]), 'faint')
            flags.setToolTip('The unlock IDs that make it available')
            flags.setFixedWidth(110)
            line.addWidget(flags)
            badge = label('', 'badge')
            line.addWidget(badge)
            line.addStretch(1)
            make = button('Make available', 'unlock', variant='ghost',
                          clicked=lambda _=False, i=identity: page.force_ids(unlock_extras.HIDDEN_WRESTLERS[i]),
                          tooltip='Force its unlock IDs on (the Unlocks tab)')
            line.addWidget(make)
            card.body.addLayout(line)
            self.wrestlers[identity] = (badge, make)
        column.addWidget(card)
        # the Dojo
        card = Card(padding=14, spacing=6)
        card.add(label('Dojo', 'h2'))
        counts = '  ·  '.join(f'{n + 1}: {c}' for n, c in enumerate(x.lessons))
        card.add(note(f'Twelve courses, {sum(x.lessons)} lessons (course: lessons — {counts}); the lessons a player '
                      'has cleared are save data. Clearing course 10 unlocks 山本 小鉄 (000D, his shop row 0047) and '
                      'him as referee 9. The trainers\' dialogue is entry 1455, in Game Text › Mode Text › Training '
                      'Dialogue.', 'muted'))
        actions = QHBoxLayout()
        actions.addWidget(button('Make 山本 小鉄 available', 'unlock', variant='ghost',
                                 clicked=lambda _=False: page.force_ids(unlock_extras.KOTETSU['unlocks']),
                                 tooltip='Force 000D and 0047 on (the Unlocks tab)'))
        actions.addWidget(button('Dojo dialogue…', 'type', variant='ghost',
                                 clicked=lambda _=False: page.window.show_page('text', section='mode', group='dojo'),
                                 tooltip='Game Text › Mode Text › Training Dialogue'))
        actions.addStretch(1)
        card.body.addLayout(actions)
        column.addWidget(card)
        # the option values the game hides
        card = Card(padding=14, spacing=6)
        card.add(label('Option values the game hides', 'h2'))
        card.add(note('Values the game\'s option lists start without (0x101230): Hidden (never shown), or Unlockable '
                      '(once the shop or the Dojo unlocks them). Edit them on their pages.', 'muted'))
        self.options = RecordTable(
            [Column('setting', 'Setting', 170), Column('value', 'Value', stretch=True),
             Column('state', 'State', 170, status=True)],
            search=False, legend=(), multi=False, count_text='{total} values')
        rows = []
        for n, (category, item, state, name) in enumerate(x.options):
            rows.append({'id': n, 'cells': {'setting': LABELS[category] if category < len(LABELS) else str(category),
                                            'value': name or f'Value {item}', 'state': unlock_extras.STATES.get(state, '')},
                         'sort': {'setting': category, 'value': item},
                         'status': 'text_faint' if state >= 2 else 'warning', 'tips': {'value': _english(name)}})
        self.options.set_rows(rows)
        self.options.view.setMinimumHeight(220)
        card.add(self.options)
        links = QHBoxLayout()
        for text, key in (('Match Rules…', 'match_rules'), ('Arenas…', 'arenas'), ('Referees…', 'referees')):
            links.addWidget(button(text, 'external', variant='ghost',
                                   clicked=lambda _=False, k=key: page.window.show_page(k)))
        links.addStretch(1)
        card.body.addLayout(links)
        column.addWidget(card)

    def refresh(self):
        m = self.page.model
        x = m.extras
        if not self.password.hasFocus():
            self.password.setText(m.password_value)
        state = 'changed' if m.password_value != x.password else 'applied' if x.password != x.disc_password else ''
        self.password_row.set_state(state, resettable=m.password_value != x.disc_password)
        rows = self.page.rows
        for identity, (badge, make) in self.wrestlers.items():
            flags = unlock_extras.HIDDEN_WRESTLERS[identity]
            states = [HIDDEN if f in unlock_extras.NEVER_EARNED and m.state(rows[f]) == UNLOCK else m.state(rows[f])
                      for f in flags if f in rows]     # (an unlock nothing earns: hidden, whatever its name)
            available = all(s == AVAILABLE for s in states)
            pending = any((f in m.values) != (f in m.saved) for f in flags)
            text = 'Available' if available else 'Hidden' if HIDDEN in states else 'Unlockable'
            set_badge(badge, text + (' · not applied' if pending else ''),
                      'warning' if pending else 'success' if available else
                      'text_faint' if HIDDEN in states else 'warning' if UNLOCK in states else 'text_muted')
            make.setEnabled(not available)          # (the page's body is greyed out while it loads or applies)
        self.force_all.setEnabled(any(r.editable and r.id not in (0, 1) and r.id not in m.values
                                      for r in m.unlocks.rows))
        # populate runs while busy is still true. The page's BusyBodyMixin
        # blocks interaction until loading finishes; this button's own state
        # must depend on its data so it becomes usable with the rest of the body.
        self.revert_all.setEnabled(bool(m.values))

    def _password_edited(self):
        m = self.page.model
        if m is None or self.page.busy:
            return
        text = self.password.text().strip()
        if text == m.password_value:
            return
        self.set_password(text)

    def _password_reset(self):
        self.set_password(self.page.model.extras.disc_password)

    def set_password(self, text):
        m = self.page.model
        problem = unlock_extras.password_problem(text, m.extras.typable)
        self.password_error.setText(problem)
        self.password_error.setVisible(bool(problem))
        if problem:
            self.password.setText(m.password_value)
            return
        m.remember()
        m.password_value = text
        self.page.refresh_view()
        self.page.changed()


# ------------------------------------------------------------ developer files
class DevTab(QWidget):
    """A developer file the game never loads, as a read-only searchable table."""

    def __init__(self, text, columns, placeholder, count_text):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(note(text, 'faint'))
        card = Card(padding=12, spacing=8)
        self.table = RecordTable(columns, placeholder=placeholder, legend=(), multi=False, count_text=count_text)
        overlay_scrollbar(self.table.view)
        card.add(self.table)
        layout.addWidget(card, 1)


def moves_tab():
    columns = [Column('c0', 'ID', 56, mono=True, tip='Row id'), Column('c1', 'Motion', 100, mono=True, tip='Motion code'),
               Column('c2', 'Group', 56, mono=True, tip=dev_files.MOVE_COLUMNS[2][1]),
               Column('c3', 'Name', stretch=True, tip='The move or action\'s name')]
    columns += [Column(f'c{n}', title, 40, align='center', mono=True, tip=f'{tip} (a reading of the data, not certain)')
                for n, (title, tip) in enumerate(dev_files.MOVE_COLUMNS) if n >= 4]
    return DevTab('The developers\' move and action spreadsheet (KC2FIRE.000 entry 2029), left on the disc and never '
                  'read by the game. Only the ID, motion code and name columns are certain.', columns,
                  'Search names or motion codes', '{shown} of {total} rows')


def sounds_tab():
    columns = [Column('entry', 'Entry', 62, mono=True, tip='KC2FIRE.AFS entry (zero-based)'),
               Column('file', 'File', 120, mono=True), Column('clip', 'Clip', 80, mono=True,
                                                             tip='The script\'s name for it'),
               Column('said', 'What is said', stretch=True), Column('note', 'Note', 180)]
    return DevTab('The developers\' script of every sound in KC2FIRE.AFS (KC2FIRE.000 entry 2030, joined by name with '
                  'the file list 2031): every announcer, commentator and wrestler clip. Never read by the game.',
                  columns, 'Search what is said, files or clips', '{shown} of {total} sounds')


def fill_moves(tab, rows):
    tab.table.set_rows([{'id': n, 'cells': {f'c{i}': cell for i, cell in enumerate(cells)},
                         'sort': {'c0': int(cells[0]) if cells[0].isdigit() else 0},
                         'tips': {'c3': _english(cells[3]) if len(cells) > 3 else ''}}
                        for n, cells in enumerate(rows)], keep_selection=False)


def fill_sounds(tab, rows):
    tab.table.set_rows([{'id': entry, 'cells': {'entry': f'{entry:04d}', 'file': name, 'clip': clip, 'said': said,
                                                'note': note_},
                         'sort': {'entry': entry}, 'tips': {'said': _english(said), 'note': _english(note_)}}
                        for entry, name, clip, said, note_ in rows], keep_selection=False)
