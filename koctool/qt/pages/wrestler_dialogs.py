"""Roster dialogs for the Wrestlers page: create / copy / attire, delete and move groups.

Every roster change runs through ``WrestlersPage.run_structural`` on a clean copy of the
project and shows the memory-card save warning first."""
from concurrent.futures import CancelledError
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QCompleter, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
                             QSplitter, QVBoxLayout, QWidget)

from koctool.qt import theme
from koctool.qt.pages import wrestler_data as data
from koctool.qt.tasks import run_task
from koctool.qt.pages.wrestler_widgets import FRAME_PADDING
from koctool.qt.widgets import Card, button, label

TITLES = {'copy': 'Copy to normal roster', 'create': 'Create new wrestler', 'attire': 'Add attire'}
ACTIONS = {'copy': 'Copy to roster', 'create': 'Create wrestler', 'attire': 'Add attire'}


def warning_card(text, kind='warning'):
    """A bordered save-safety notice. Uses a static icon (no theme-signal connection),
    so dialogs holding it can be deleted safely."""
    from koctool.qt import icons
    card = Card(padding=FRAME_PADDING, spacing=6)
    row = QHBoxLayout()
    row.setSpacing(10)
    t = theme.tokens()
    colour = t.warning if kind == 'warning' else t.danger
    icon = label()
    icon.setPixmap(icons.pixmap('alert', colour, 20, stroke=2.0))
    icon.setFixedSize(24, 24)
    row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
    body = label(text, wrap=True)
    body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    row.addWidget(body, 1)
    card.body.addLayout(row)
    card.text = body
    card.setStyleSheet(f'QFrame[card] {{ border: 1px solid {colour}; }}')
    return card


def searchable(combo):
    combo.setEditable(True)
    combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    completer = combo.completer()
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    combo.setMaxVisibleItems(24)
    return combo


class DialogBase(QDialog):
    def __init__(self, page, title, subtitle=''):
        super().__init__(page.window)
        self.page = page
        self.setWindowTitle(title)
        self.setModal(True)
        # Small dialogs hold no theme-connected widgets, so they can be deleted on close.
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.layout_ = QVBoxLayout(self)
        self.layout_.setContentsMargins(22, 20, 22, 18)
        self.layout_.setSpacing(12)
        self.layout_.addWidget(label(title, 'title'))
        if subtitle:
            self.layout_.addWidget(label(subtitle, 'muted', wrap=True))

    def actions(self, primary, callback, *, secondary=()):
        row = QHBoxLayout()
        for text, icon, handler in secondary:
            row.addWidget(button(text, icon, clicked=handler))
        row.addStretch(1)
        self.primary = button(primary, 'check', variant='primary', clicked=callback)
        self.primary.setDefault(True)
        row.addWidget(self.primary)
        row.addWidget(button('Cancel', clicked=self.reject))
        self.layout_.addLayout(row)


# ------------------------------------------------------------ add / copy / attire
class AddWrestlerDialog(DialogBase):
    def __init__(self, page, operation):
        model, row = page.model, page.row
        name = f'{row.appearance.roster:04X} · {page.display_name()}' if row else ''
        super().__init__(page, TITLES[operation], name if operation != 'create' else
                         'Creates a separate normal-roster wrestler using a starter wrestler\'s appearance, moves '
                         'and COM logic.')
        self.operation = operation
        self.model = model
        self.setMinimumWidth(560)
        records = model.records
        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        self.starter = None
        if operation == 'create':
            self.starters = [r for r in records.visible_rows if r.appearance.costume == 1]
            self.starter = searchable(QComboBox())
            self.starter.addItems([f'{r.appearance.roster:04X} · {data.display_name(records, r)}  ({r.section})'
                                   for r in self.starters])
            current = next((i for i, r in enumerate(self.starters) if row is not None and
                            r.wrestler_key == row.wrestler_key), 0)
            self.starter.setCurrentIndex(current)
            form.addRow('Starter wrestler', self.starter)
            self.first, self.last = QLineEdit(), QLineEdit()
            self.first.setPlaceholderText('First name field')
            self.last.setPlaceholderText('Second name field')
            self.first.setMaxLength(14 if model.modern else 15)
            self.last.setMaxLength(20 if model.modern else 23)
            form.addRow('First name', self.first)
            form.addRow('Second name', self.last)
        self.promotions = []
        count = None
        if operation in ('copy', 'create'):
            from koctool.model.stable_records import StableRecords
            store = StableRecords(model.assets.text)
            bank = store.banks[0]
            self.promotions = [s for s in store.stables(bank) if s.name and not s.reserved and s.availability in (0, 1)]
            self.promotion = QComboBox()
            self.promotion.addItems([f'{s.id:04X} · {s.name}' for s in self.promotions])
            stable = row.stable if row is not None else 0
            self.promotion.setCurrentIndex(next((i for i, s in enumerate(self.promotions) if s.id == stable), 0))
            form.addRow('Normal-roster promotion', self.promotion)
            count = len(store.members(bank))
        self.layout_.addLayout(form)
        from koctool.model import attire_slots
        limit = attire_slots.MAX if model.modern else 4
        attire_count = 4
        if model.modern and row is not None:
            try:
                attire_count = attire_slots.count(model.assets.text.read(row.appearance.file)[row.descriptor:row.descriptor+64])
            except (IndexError, TypeError):
                attire_count = 4
        if operation == 'copy':
            note = (f'Creates wrestler {count:04X} with all {attire_count} existing attire(s), appearance, moves and '
                    'COM logic. The source stays available. All created-wrestler slots are preserved. New '
                    'normal-roster entries are separate from the scenario rosters.')
        elif operation == 'create':
            note = ('All created-wrestler slots are preserved. Customize the new wrestler afterwards; it starts '
                    'without a nickname, with the first and second names joined by a space.')
        else:
            note = (f'Creates attire {attire_count + 1} of {limit} by copying appearance {row.appearance.costume}. Existing '
                    'attires and created-wrestler slots are preserved.')
        if (operation == 'attire' and attire_count >= 4) or (operation == 'copy' and attire_count > 4):
            from koctool.qt.pages.extended_attires_dialog import EXTRA_ATTIRE_NOTE
            note += ' ' + EXTRA_ATTIRE_NOTE
        self.layout_.addWidget(label(note, 'muted', wrap=True))
        warning = None if operation == 'attire' and attire_count >= 4 else data.roster_warning(model.profile, 'attire' if operation == 'attire' else 'add')
        if warning:
            self.layout_.addWidget(warning_card(warning))
        self.error = label('', 'error', wrap=True)
        self.layout_.addWidget(self.error)
        self.actions(ACTIONS[operation], self.run)
        self.blocked = ''
        if operation == 'attire' and not (model.modern and row is not None and row.appearance.file == 2000
                                          and attire_count < limit):
            self.blocked = f'Select a normal-roster wrestler with fewer than {limit} attires.'
        if operation == 'copy' and row is None:
            self.blocked = 'Select a wrestler to copy.'
        if self.blocked:
            self.error.setText(self.blocked)
            self.primary.setEnabled(False)

    def run(self):
        if self.blocked:
            return
        page, operation = self.page, self.operation
        row = page.row
        promotion = None
        if self.promotions:
            promotion = self.promotions[self.promotion.currentIndex()].id
        elif operation in ('copy', 'create'):
            self.error.setText('No available normal-roster promotion was found.')
            return
        extra = {}
        if operation == 'create':
            index = self.starter.currentIndex()
            if not 0 <= index < len(self.starters):
                self.error.setText('Choose a starter wrestler.')
                return
            a = self.starters[index].appearance
            source = (a.file, a.roster, a.costume)
            extra = {'first': self.first.text(), 'last': self.last.text()}
            if not any(v.strip() for v in extra.values()):
                self.error.setText('Enter a name for the new wrestler.')
                return
        else:
            a = row.appearance
            source = (a.file, a.roster, a.costume)

        def operation_fn(fresh, context):
            from koctool.model.wrestler_additions import prepare
            changes, plan, exe, target = prepare(fresh.assets, *source, operation=operation, promotion=promotion,
                                                 **extra)
            edits, files = data.commit_text(fresh, changes, plan, exe)
            return edits, files, target

        def message(target):
            if operation == 'attire':
                return f'Attire {target[2]} added to wrestler {target[1]:04X}. Apply-free: it is already in the project.'
            return f'Wrestler {target[1]:04X} added to the normal roster.'
        self.accept()
        page.run_structural(TITLES[operation] + '…', operation_fn, message)


# ------------------------------------------------------------------- delete
def confirm_delete(page):
    row = page.row
    if row is None:
        return
    dialog = DialogBase(page, 'Delete Wrestler', f'{row.appearance.roster:04X} · {page.display_name()}')
    dialog.setMinimumWidth(520)
    attires = len(page.model.attires(page.current[:2]))
    dialog.layout_.addWidget(label(f'Deletes this added wrestler and its {attires} attire(s) from the normal roster. '
                                   'Default wrestlers and created-wrestler slots are protected.', 'muted', wrap=True))
    warning = data.roster_warning(page.model.profile, 'delete')
    if warning:
        dialog.layout_.addWidget(warning_card(warning, 'danger'))
    if not page.model.modern:
        dialog.layout_.addWidget(label('Red/Green: wrestler IDs after this one would shift, so only the most recently '
                                       'added wrestler can be deleted.', 'faint', wrap=True))
    dialog.actions('Delete wrestler', dialog.accept)
    dialog.primary.setProperty('variant', 'danger')
    from koctool.qt.widgets import set_icon
    set_icon(dialog.primary, 'trash')
    if not dialog.exec():
        return
    file, identity = row.appearance.file, row.appearance.roster

    def operation_fn(fresh, context):
        from koctool.model.wrestler_deletions import prepare
        changes, plan, files = prepare(fresh.assets, file, identity)
        edits, replaced = data.commit_text(fresh, changes, plan)
        return edits, replaced, (file, identity)
    page.run_structural('Deleting Wrestler…', operation_fn, 'Added wrestler deleted.')


def confirm_delete_attire(page):
    """Delete the wrestler's last attire, which this project added (the game's own attires stay)."""
    row = page.row
    attire, reason = page.deletable_attire()
    if row is None or not attire:
        return
    dialog = DialogBase(page, 'Delete Attire', f'{row.appearance.roster:04X} · {page.display_name()} · attire {attire}')
    dialog.setMinimumWidth(520)
    dialog.layout_.addWidget(label(f'Deletes attire {attire}, which was added in this project, with its profile, '
                                   'appearance, moves and COM logic. The game\'s own attires stay.', 'muted', wrap=True))
    warning = data.roster_warning(page.model.profile, 'attire')
    if warning:
        dialog.layout_.addWidget(warning_card(warning, 'danger'))
    dialog.actions('Delete attire', dialog.accept)
    dialog.primary.setProperty('variant', 'danger')
    from koctool.qt.widgets import set_icon
    set_icon(dialog.primary, 'trash')
    if not dialog.exec():
        return
    file, identity = row.appearance.file, row.appearance.roster

    def operation_fn(fresh, context):
        from koctool.model.wrestler_deletions import prepare_attire
        changes, plan, target = prepare_attire(fresh.assets, file, identity)
        edits, replaced = data.commit_text(fresh, changes, plan)
        return edits, replaced, target
    page.run_structural('Deleting Attire…', operation_fn,
                        lambda target: f'Attire {attire} deleted from wrestler {target[1]:04X}.')


# ------------------------------------------------------------- move groups
def open_move_group(page, group):
    """Add a move to a native move list through koctool.model.move_groups."""
    module = data.move_groups_module()
    if module is None or group is None:
        return

    def go():
        # One dialog per page: it owns a GL view, which must not be destroyed and recreated.
        dialog = getattr(page, '_move_group_dialog', None)
        if dialog is None:
            dialog = page._move_group_dialog = MoveGroupDialog(page, module, group)
        else:
            dialog.setup(group)
        dialog.exec()
    page.ensure_clean(go, 'adding a move')


class MoveGroupDialog(QDialog):
    """Copy an existing move into a move list, or build a new one from a template with
    replaced animations. The source move previews inline before anything is staged."""

    MODES = ('Copy an existing move', 'New move from a template')
    CLIP_CHOICES = ('Keep the template clip', 'Use animation ID', 'Import motion file…')

    def __init__(self, page, module, group):
        super().__init__(page.window)
        from koctool.qt.pages.wrestler_preview import PreviewPanel
        from koctool.qt.pages.wrestler_widgets import Segmented
        self.page, self.module, self.group = page, module, group
        self.motions = []
        self.moves = []
        self.groups = []
        self.task = None
        self.setWindowTitle('Add Move to Group')
        self.setModal(True)
        self.resize(1080, 700)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(10)
        outer.addWidget(label('Add Move to Group', 'title'))
        self.summary = label('', 'muted', wrap=True)
        outer.addWidget(self.summary)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        left = Card(padding=FRAME_PADDING, spacing=8)
        self.mode = Segmented(self.MODES)
        self.mode.changed.connect(self._mode_changed)
        left.add(self.mode)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)
        self.family = searchable(QComboBox())
        self.family.currentIndexChanged.connect(self._family_changed)
        form.addRow('Source group', self.family)
        self.move = searchable(QComboBox())
        self.move.currentIndexChanged.connect(self._move_changed)
        form.addRow('Source move', self.move)
        self.name = QLineEdit()
        self.name.setMaxLength(44)
        self.name.setPlaceholderText('Keep the source name')
        form.addRow('Menu name', self.name)
        left.body.addLayout(form)
        self.clips_card = QWidget()
        self.clips_layout = QFormLayout(self.clips_card)
        self.clips_layout.setContentsMargins(0, 4, 0, 0)
        self.clips_layout.setVerticalSpacing(6)
        left.add(label('ANIMATIONS', 'section'))
        left.add(label('Replace one or more of the template\'s animations. Each replacement must use the same skeleton '
                       '(track count) as the clip it replaces.', 'faint', wrap=True))
        left.add(self.clips_card)
        left.body.addStretch(1)
        self.note = label('', 'faint', wrap=True)
        left.add(self.note)
        self.error = label('', 'error', wrap=True)
        left.add(self.error)
        split.addWidget(left)
        right = Card(padding=FRAME_PADDING, spacing=8)
        self.preview = PreviewPanel(page, jobs=page.preview.jobs, models=False)
        right.add(self.preview)
        right.setMinimumWidth(360)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        outer.addWidget(split, 1)
        actions = QHBoxLayout()
        actions.addWidget(button('Preview', 'play', clicked=self.preview_source))
        actions.addStretch(1)
        self.add_button = button('Add move', 'plus', variant='primary', clicked=self.run)
        self.add_button.setDefault(True)
        actions.addWidget(self.add_button)
        actions.addWidget(button('Cancel', clicked=self.reject))
        outer.addLayout(actions)
        self.setup(group)

    def setup(self, group):
        """(Re)target the dialog: the page's current model and the chosen move list."""
        page = self.page
        self.group = group
        self.model = page.model
        self.details = page.details
        self.summary.setText(f'{group.label} · {group.count} moves · {group.capacity:,} more can be added. The move '
                             'becomes available in this list for every wrestler.')
        self.note.setText(group.note or '')
        self.note.setVisible(bool(group.note))
        self.error.setText('')
        self.name.clear()
        self.groups = list(self._groups() or ())
        self.family.blockSignals(True)
        self.family.clear()
        self.family.addItems([g.label for g in self.groups])
        self.family.setCurrentIndex(next((i for i, g in enumerate(self.groups) if g.key == group.key), 0))
        self.family.blockSignals(False)
        self.preview.show_message('Move Preview', 'Choose a source move and press Preview.')
        self.mode.set_current(0)
        self._family_changed()
        self._mode_changed(0)

    def _groups(self):
        try:
            return self.module.list_groups(self.details)
        except Exception:          # optional model feature
            return ()

    def _family_changed(self, *_):
        index = self.family.currentIndex()
        self.move.blockSignals(True)
        self.move.clear()
        self.moves = []
        if 0 <= index < len(self.groups):
            family = self.groups[index].key
            try:
                self.moves = list(self.details.move_options[int(family) - 1]) if self.model.modern else []
            except (IndexError, TypeError, ValueError):
                self.moves = []
            self.move.addItems([f'{identity:03} · {name}' for identity, name in self.moves])
        self.move.blockSignals(False)
        self._move_changed()

    def _selected(self):
        family_index, move_index = self.family.currentIndex(), self.move.currentIndex()
        if not (0 <= family_index < len(self.groups) and 0 <= move_index < len(self.moves)):
            return None
        return int(self.groups[family_index].key), int(self.moves[move_index][0])

    def _move_changed(self, *_):
        self.error.setText('')
        self._rebuild_clips()

    def _mode_changed(self, index):
        self.clips_card.setEnabled(index == 1)
        self._rebuild_clips()
        self.add_button.setText('Add move' if index == 0 else 'Create move')

    def _rebuild_clips(self):
        while self.clips_layout.rowCount():
            self.clips_layout.removeRow(0)
        self.motions = []
        selected = self._selected()
        if selected is None:
            return
        try:
            from koctool.model.move_animation_data import ModernMoves
            from koctool.model.wrestler_import import Source
            model = self.model
            moves = ModernMoves(Source(model.assets, model.iso, model.edits, model.files))
            animations = moves.move(*selected).animations
        except (ValueError, IndexError, KeyError) as exc:
            self.error.setText(str(exc))
            return
        from PyQt6.QtWidgets import QSpinBox
        for position, identity in enumerate(animations):
            row = QHBoxLayout()
            choice = QComboBox()
            choice.addItems(self.CLIP_CHOICES)
            number = QSpinBox()
            number.setRange(0, 0xFFFF)
            number.setDisplayIntegerBase(16)
            number.setPrefix('0x')
            number.setValue(identity)
            number.setEnabled(False)
            path = label('', 'faint')
            entry = dict(choice=choice, number=number, path=path, data=None, original=identity)

            def changed(index, entry=entry):
                entry['number'].setEnabled(index == 1)
                if index == 2:
                    file, _ = QFileDialog.getOpenFileName(self, 'Motion File', '', 'KOC2 motions (*.mvs *.mot *.bin);;All files (*.*)')
                    if not file:
                        entry['choice'].setCurrentIndex(0)
                        return
                    try:
                        entry['data'] = Path(file).read_bytes()
                    except OSError as exc:
                        self.error.setText(str(exc))
                        entry['choice'].setCurrentIndex(0)
                        return
                    entry['path'].setText(Path(file).name)
                else:
                    entry['data'] = None
                    entry['path'].setText('')
            choice.currentIndexChanged.connect(changed)
            row.addWidget(choice, 1)
            row.addWidget(number)
            row.addWidget(path)
            self.clips_layout.addRow(f'Clip {position + 1} ({identity:04X})', row)
            self.motions.append(entry)

    def preview_source(self):
        selected = self._selected()
        if selected is None:
            return
        page = self.page
        state = page.selection()
        if state is None:
            self.error.setText(page.selection_error or 'This wrestler has no previewable appearance.')
            return
        state = data.preview_state(self.model, state, page.work.details)
        self.preview.show_move(self.model, state, 0, selected[1], page.work.details, self.move.currentText(),
                               selector=selected, autoplay=True)

    def run(self):
        selected = self._selected()
        if selected is None:
            self.error.setText('Choose a source move.')
            return
        name = self.name.text().strip() or None
        group, module = self.group, self.module
        new = self.mode.current() == 1
        motions = None
        if new:
            motions = []
            for entry in self.motions:
                index = entry['choice'].currentIndex()
                motions.append(None if index == 0 else entry['number'].value() if index == 1 else entry['data'])
            if all(m is None or m == e['original'] for m, e in zip(motions, self.motions)):
                self.error.setText('Replace at least one animation, or copy the move instead.')
                return

        page = self.page
        if page.busy or page.has_pending():
            self.error.setText('Wait for the Wrestler Editor to finish, then try again.')
            return
        snapshot = page.snapshot_session()

        def work(context):
            from koctool.model.wrestler_import import Source
            fresh = page.load(snapshot.bind(context))
            target = Source(fresh.assets, fresh.iso, dict(fresh.edits), dict(fresh.files))
            if new:
                staged = module.prepare_add_new(target, group.key, selected, motions, name=name)
            else:
                staged = module.prepare_add_existing(target, group.key, selected, name=name)
            edits, files, executable = staged
            files = dict(files)
            if executable is not None and executable != fresh.assets.executable:
                from koctool.projects.file_replacement import FileReplacement
                files[fresh.assets.executable_key] = FileReplacement(executable)
            return dict(edits), files, getattr(staged, 'description', 'Move added.')

        def unchanged():
            s = page.session
            return (snapshot.iso == s.current_iso_path and set(snapshot.edits) == set(s.archive_edits)
                    and set(snapshot.files) == set(s.replaced_files)
                    and all(s.archive_edits[k] is v for k, v in snapshot.edits.items())
                    and all(s.replaced_files[k] is v for k, v in snapshot.files.items()))

        def done(result):
            edits, files, description = result
            if not unchanged():
                self.error.setText('The project changed while the move was prepared. Try again.')
                return
            self.preview.cancel()
            self.accept()
            page.pending_select = page.current
            page._commit(edits, files)
            page.window.toast(description, 'success')

        def failed(exc):
            # Native gates (type byte, duplicates, clutch / hard-wired moves, name length) are shown inline.
            if not isinstance(exc, CancelledError):
                self.error.setText(str(exc))

        def finished():
            self.add_button.setEnabled(True)
            page.window.show_task(None)
        self.error.setText('')
        self.add_button.setEnabled(False)
        page.window.show_task('Preparing the move…')
        self.task = run_task(work, done=done, failed=failed, finished=finished)

    def done(self, result):
        if self.task is not None and not self.task.finished:
            self.task.cancel()
        self.preview.cancel()
        self.preview._close_audio()
        super().done(result)

    def dispose(self):
        self.preview.shutdown()

