"""Copy name text between attire drafts, checking differences in original text."""
from dataclasses import dataclass
import unicodedata

from koctool.qt.pages import wrestler_data as data

NAME_FIELDS = ('first', 'last')
NICKNAME_FIELDS = ('nickname', 'nickname2')
FINISHER_FIELDS = ('finisher',)
NAME_DETAILS = ('profile.flip_name', 'profile.separator')
TEXT_LABELS = dict(first='Name (first field)', last='Name (second field)',
                   nickname='Nickname', nickname2='Alternate nickname', finisher='Finisher name')


@dataclass(frozen=True)
class NameCopy:
    label: str
    profile: dict
    details: dict
    originals: dict | None


def original_text(model, identity):
    original = model.ensure_original()
    row = model.original_row(identity) if original is not None else None
    if row is None:
        return None
    profile = original.profile(row)
    return {key: profile[key] for key in NAME_FIELDS + NICKNAME_FIELDS + FINISHER_FIELDS if key in profile}


def capture(page):
    """Snapshot the displayed text, including edits not yet applied."""
    return NameCopy(f'{page.display_name()} · attire {page.row.appearance.costume}',
                    {key: page.work.profile[key] for key in NAME_FIELDS + NICKNAME_FIELDS + FINISHER_FIELDS
                     if key in page.work.profile},
                    {key: page.work.details[key] for key in NAME_DETAILS if key in page.work.details},
                    original_text(page.model, page.current))


def text_differences(model, identity, copied, *, names=True, nicknames=True, finishers=True):
    """Compare game defaults rather than an English translation typed over them.

    No translation guesses: matching Japanese originals can receive the same
    English replacement. Unknown defaults are reported rather than assumed equal.
    """
    target = original_text(model, identity)
    selected = ((NAME_FIELDS if names else ()) + (NICKNAME_FIELDS if nicknames else ())
                + (FINISHER_FIELDS if finishers else ()))
    fields = set(selected).intersection(copied.profile, model.records.profile(model.row(identity)))
    def normalized(value):
        return ' '.join(unicodedata.normalize('NFKC', str(value)).split()).casefold()
    return [(key, (copied.originals or {}).get(key), (target or {}).get(key))
            for key in selected if key in fields and
            (copied.originals is None or target is None or key not in copied.originals or key not in target
             or normalized(copied.originals[key]) != normalized(target[key]))]


def paste_drafts(model, drafts, identities, copied, *, names=True, nicknames=True, finishers=True, skipped=None):
    """Build and validate every destination before replacing any existing drafts."""
    if not names and not nicknames and not finishers:
        raise ValueError('Choose names, nicknames, or finisher names.')
    proposed = dict(drafts)
    identities = list(dict.fromkeys(identities))
    for identity in identities:
        row = model.row(identity)
        if row is None:
            raise ValueError('An attire no longer exists. Reopen Paste to attires.')
        profile = model.records.profile(row)
        details = model.records.details.read(row)
        excluded = (skipped or {}).get(identity, set())
        fields = tuple(key for key in ((NAME_FIELDS if names else ()) + (NICKNAME_FIELDS if nicknames else ())
                                      + (FINISHER_FIELDS if finishers else ()))
                       if key not in excluded)
        for kind, values, baseline in (
                ('profile', {key: copied.profile[key] for key in fields if key in copied.profile}, profile),
                ('detail', copied.details if names and not set(NAME_FIELDS).intersection(excluded) else {}, details)):
            for key, value in values.items():
                if key not in baseline:
                    continue
                draft_key = (identity, kind, key)
                if str(value) == str(baseline[key]):
                    proposed.pop(draft_key, None)
                else:
                    proposed[draft_key] = value
                if kind == 'profile':
                    proposed.pop((identity, 'restore', key), None)
        effective = data.working(model, identity, proposed)
        if effective.error:
            raise ValueError(f'Attire {row.appearance.costume}: {effective.error}')
    return proposed


def copy_names(page):
    if page.model is None or page.current is None or page.busy:
        return
    page.commit_editors()
    page._name_clipboard = capture(page)
    page.refresh_buttons()
    page.window.toast('Copied name, nicknames and finisher name. Select an attire and use More → Paste.', 'success')


def apply_paste(page, identities, *, names=True, nicknames=True, finishers=True):
    """Resolve all warnings first; Cancel never leaves a partial paste."""
    from PyQt6.QtWidgets import QMessageBox
    copied = page._name_clipboard
    if copied is None or page.model is None or page.busy:
        return False
    page.commit_editors()
    accepted = []
    skipped = {}
    for identity in dict.fromkeys(identities):
        differences = text_differences(page.model, identity, copied, names=names, nicknames=nicknames,
                                       finishers=finishers)
        if differences:
            row = page.model.row(identity)
            unknown = any(source is None or target is None for _, source, target in differences)
            lines = [f'Attire {row.appearance.costume}: ' + ('some original text could not be checked.' if unknown
                                                          else 'some original text differs.')]
            for key, source, target in differences:
                title = TEXT_LABELS[key]
                lines += [f'\n{title}:', f'Source original: {source if source is not None else "Unknown"}',
                          f'This attire’s original: {target if target is not None else "Unknown"}',
                          f'Paste: {copied.profile[key]}']
            box = QMessageBox(page.window)
            box.setWindowTitle('Original text differs')
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText('\n'.join(lines))
            box.setInformativeText('Proceed copies all selected text to this attire. Skip affected text preserves '
                                   'only the fields listed above and copies the other selected text. '
                                   'Cancel pastes nothing to any attire.')
            proceed = box.addButton('Proceed', QMessageBox.ButtonRole.AcceptRole)
            skip = box.addButton('Skip affected text', QMessageBox.ButtonRole.ActionRole)
            cancel = box.addButton('Cancel', QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(cancel)
            box.setEscapeButton(cancel)
            box.exec()
            if box.clickedButton() is skip:
                skipped[identity] = {key for key, _, _ in differences}
            elif box.clickedButton() is not proceed:
                return False
        accepted.append(identity)
    if not accepted:
        page.window.toast('No attires changed.', 'info')
        return True
    try:
        proposed = paste_drafts(page.model, page.drafts, accepted, copied, names=names, nicknames=nicknames,
                                finishers=finishers, skipped=skipped)
    except (ValueError, KeyError, IndexError) as exc:
        page.window.error('Paste attire text', str(exc))
        return False
    previous = page.drafts
    changed_attires = {identity for identity in accepted if
                      any(previous.get(key) != proposed.get(key) for key in set(previous) | set(proposed)
                          if key[0] == identity)}
    page.drafts = proposed
    page._recompute()
    page._after_change()
    kept = sum(len(fields) for fields in skipped.values())
    note = f' Kept {kept} differing text field(s).' if kept else ''
    page.window.toast(f'Updated {len(changed_attires)} attire(s).{note} Review and Apply changes.', 'success')
    return True


def paste_names(page, *, multiple=False):
    if page._name_clipboard is None or page.model is None or page.current is None or page.busy:
        return
    if not multiple:
        apply_paste(page, [page.current])
        return
    from PyQt6.QtWidgets import QCheckBox, QDialog, QHBoxLayout, QVBoxLayout
    from koctool.qt.widgets import button, label
    dialog = QDialog(page.window)
    dialog.setWindowTitle('Paste names, nicknames and finisher names to attires')
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 20, 20, 20)
    layout.setSpacing(12)
    layout.addWidget(label('Copied from: ' + page._name_clipboard.label, wrap=True))
    names = QCheckBox('Name (both fields and name order)')
    nicknames = QCheckBox('Nickname(s)')
    finishers = QCheckBox('Finisher name')
    names.setChecked(True)
    nicknames.setChecked(True)
    finishers.setChecked(True)
    layout.addWidget(names)
    layout.addWidget(nicknames)
    layout.addWidget(finishers)
    layout.addWidget(label('Destination attires', 'section'))
    choices = []
    for row in page.model.attires(page.current[:2]):
        identity = page.model.identity(row)
        choice = QCheckBox(f'Attire {row.appearance.costume}' + (' (shown)' if identity == page.current else ''))
        choice.setChecked(identity != page.current)
        layout.addWidget(choice)
        choices.append((identity, choice))
    if len(choices) == 1:
        choices[0][1].setChecked(True)
    row = QHBoxLayout()
    row.addWidget(button('Select all', clicked=lambda: [box.setChecked(True) for _, box in choices]))
    row.addWidget(button('Clear selection', clicked=lambda: [box.setChecked(False) for _, box in choices]))
    layout.addLayout(row)
    layout.addWidget(label('Different original names, nicknames or finisher names will be flagged before anything is pasted. '
                           'Changes remain drafts until Apply changes.', wrap=True))
    actions = QHBoxLayout()
    actions.addStretch(1)
    paste = button('Paste to selected attires', variant='primary')
    def refresh():
        paste.setEnabled((names.isChecked() or nicknames.isChecked() or finishers.isChecked()) and
                         any(box.isChecked() for _, box in choices))
    def run():
        if apply_paste(page, [identity for identity, box in choices if box.isChecked()],
                       names=names.isChecked(), nicknames=nicknames.isChecked(), finishers=finishers.isChecked()):
            dialog.accept()
    paste.clicked.connect(run)
    for box in [names, nicknames, finishers] + [box for _, box in choices]:
        box.toggled.connect(refresh)
    actions.addWidget(button('Cancel', clicked=dialog.reject))
    actions.addWidget(paste)
    layout.addLayout(actions)
    dialog.setMinimumWidth(440)
    refresh()
    dialog.exec()
