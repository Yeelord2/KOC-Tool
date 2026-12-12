"""Data layer for the Wrestlers page: loading, the roster index, drafts and staging.

Nothing here touches Qt. The page keeps drafts as field-level changes keyed by a
stable wrestler identity ``(file, roster, costume, duplicate)``; ``stage`` re-applies
them to a freshly opened model, which is the rebase the EditorPage convention needs.

Draft keys are ``(identity, kind, key)``:
    kind 'profile'       key = WrestlerRecords.profile() key (first, last, stable, height, …)
    kind 'detail'        key = WrestlerDetails field key (skill.3, move.12, logic.40, …)
    kind 'appearance'    key = None, value = a complete EditSelection
    kind 'availability'  key = TextRef of the wrestler's availability flag
"""
import copy
import struct
import threading
from dataclasses import dataclass, field, replace

MODERN = 'SLPM_656.02'
GREEN = 'SLPM_652.06'

# Detail keys whose change rebuilds dependent move fields (clutch families).
def structural_key(details, key):
    if not key.startswith('move.'):
        return False
    index = int(key.split('.')[1])
    if details.modern:
        return details.move_rows[index][3] == 4
    return 112 <= index < 122


# ----------------------------------------------------------------- identities
def identity_of(row, records):
    a = row.appearance
    base = (a.file, a.roster, a.costume)
    dup = 0
    index = getattr(records, '_identity_index', None)
    if index is not None:
        dup = index.get(row.key, (base, 0))[1]
    return base + (dup,)


def build_identity_index(records):
    """identity -> row and row.key -> (base identity, duplicate number)."""
    by_identity, by_key, seen = {}, {}, {}
    for row in records.rows:
        a = row.appearance
        base = (a.file, a.roster, a.costume)
        dup = seen.get(base, 0)
        seen[base] = dup + 1
        by_identity[base + (dup,)] = row
        by_key[row.key] = (base, dup)
    records._identity_index = by_key
    return by_identity


def display_name(records, row):
    if row.appearance.menu_index is not None:
        try:
            return records.template_name(row, records.profile(row))
        except (ValueError, KeyError, IndexError):
            pass
    return row.appearance.sample_name or row.appearance.name


# ------------------------------------------------------------------- roster
@dataclass
class RosterWrestler:
    key: tuple                 # (file, roster)
    name: str
    rows: list                 # Wrestler rows sorted by costume (first per costume)
    group: tuple               # (section, stable)

    @property
    def identity(self):
        return self.key


@dataclass
class RosterGroup:
    key: tuple                 # (section, stable)
    section: str
    caption: str               # section caption shown in the database filter
    label: str                 # promotion / group label
    members: list = field(default_factory=list)


def section_caption(section):
    return section if section.startswith('Trial Road · ') else section.title()


def roster_groups(records):
    """The legacy promotion/wrestler navigation, in the same native order."""
    groups = {}
    for row in records.visible_rows:
        for group in records.navigation_groups(row):
            groups.setdefault(group, {}).setdefault(row.wrestler_key, []).append(row)
    section_order = {section: i for i, section in enumerate(dict.fromkeys(section for section, _ in groups))}
    match_maker = min((p for s, p in section_order.items() if s.startswith('Match Maker · ')), default=0)

    def stable_order(group):
        representative = next(iter(groups[group].values()))[0]
        try:
            return records.navigation_stable_order(representative, group[1])
        except (KeyError, IndexError, ValueError):
            return (group[1], group[1])

    def order(group):
        section, _ = group
        return (0 if section == 'Default appearances' else 1 if section.startswith('Sample') else
                3 if section.startswith('Stored copy') else 2,
                ('Sample templates', 'Sample wrestlers', 'Sample fighters').index(section)
                if section in ('Sample templates', 'Sample wrestlers', 'Sample fighters') else
                match_maker if section.startswith('Match Maker · ') else section_order[section],
                int(section.rsplit(' ', 1)[1]) if section.startswith('Match Maker · Scenario ') else
                256 if section == 'Match Maker · Other stored wrestlers' else 0,
                stable_order(group))
    result = []
    for key in sorted(groups, key=order):
        section, stable = key
        members = list(groups[key].values())
        if not section.startswith('Sample'):
            def member_order(rows, key=key):
                try:
                    return records.navigation_member_order(rows[0], key)
                except (KeyError, IndexError, ValueError):
                    return (1 << 30, rows[0].appearance.roster)
            members.sort(key=member_order)
        representative = members[0][0]
        stables = records.stable_names(representative)
        label = stables[stable] if 0 <= stable < len(stables) else 'Other wrestlers'
        caption = section_caption(section)
        if section.startswith('Sample'):
            label = caption
        group = RosterGroup(key, section, caption, label)
        for rows in members:
            costumes = {}
            for row in sorted(rows, key=lambda r: r.appearance.costume):
                costumes.setdefault(row.appearance.costume, row)
            ordered = [costumes[c] for c in sorted(costumes)]
            group.members.append(RosterWrestler(rows[0].wrestler_key, display_name(records, ordered[0]),
                                                ordered, key))
        result.append(group)
    return result


# ------------------------------------------------------------------- loading
class AssetCache:
    """Reuse decoded Edit Mode assets when only the wrestler text archive changed.

    Opening the part archive takes several seconds; this page's own applies only
    replace the text archive, so a reload just reinstalls its replacements.
    """

    def __init__(self):
        self.lock = threading.Lock()
        self.entry = None   # (iso, edits, files, assets)

    def clear(self):
        with self.lock:
            self.entry = None

    def get(self, iso, edits, files):
        with self.lock:
            entry = self.entry
        if entry is None:
            return None
        old_iso, old_edits, old_files, assets = entry
        if old_iso != iso:
            return None
        text_key = assets.text.iso_key
        for key in set(edits) | set(old_edits) | set(files) | set(old_files):
            if key == text_key:
                continue
            if edits.get(key) is not old_edits.get(key) or files.get(key) is not old_files.get(key):
                return None
        new_edit, old_edit = edits.get(text_key), old_edits.get(text_key)
        if new_edit is not None:
            if new_edit.base is not assets.text.document or new_edit.baseline_replacement is not assets.text.baseline:
                return None
        elif old_edit is not None or files.get(text_key) is not old_files.get(text_key):
            return None
        result = copy.copy(assets)
        result.text = copy.copy(assets.text)
        result.text.install(dict(new_edit.replacements) if new_edit else {})
        return result

    def put(self, iso, edits, files, assets):
        with self.lock:
            self.entry = (iso, dict(edits), dict(files), assets)


def original_records(assets):
    """ISO defaults (with creation baselines for added wrestlers), like WrestlerChanges."""
    from koctool.model.wrestler_additions import default_files
    from koctool.model.wrestler_records import WrestlerRecords
    original = copy.copy(assets)
    original.text = copy.copy(assets.text)
    original.text.document = original.text.original_document
    original.text.install(default_files(original.text))
    active = assets.executable
    original.executable = getattr(assets, 'original_executable', assets.executable)
    if assets.profile == MODERN:
        from koctool.model.wrestler_additions import SYNC_OFFSET, SYNC_EXPANDED
        if struct.unpack_from('<I', active, SYNC_OFFSET)[0] == SYNC_EXPANDED:
            exe = bytearray(original.executable)
            struct.pack_into('<I', exe, SYNC_OFFSET, SYNC_EXPANDED)
            original.executable = bytes(exe)
    return WrestlerRecords(original)


class WrestlerModel:
    """Everything the page shows, built on a worker thread."""

    def __init__(self, assets, records, *, iso, edits, files):
        self.assets, self.records = assets, records
        self.iso, self.edits, self.files = iso, edits, files
        self.profile = assets.profile
        self.modern = assets.profile == MODERN
        self.by_identity = build_identity_index(records)
        self.groups = roster_groups(records)
        self.wrestlers = {}
        for group in self.groups:
            for member in group.members:
                self.wrestlers.setdefault(member.key, member)
        self.original = None
        self.original_error = None
        self.catalogue = None
        self._lock = threading.Lock()

    # Lookups ----------------------------------------------------------------
    def row(self, identity):
        return self.by_identity.get(tuple(identity)) if identity else None

    def identity(self, row):
        return identity_of(row, self.records)

    def attires(self, wrestler_key):
        member = self.wrestlers.get(tuple(wrestler_key))
        if member is not None:
            return member.rows
        rows = {}
        for row in self.records.rows:
            if row.wrestler_key == tuple(wrestler_key):
                rows.setdefault(row.appearance.costume, row)
        return [rows[c] for c in sorted(rows)]

    def original_row(self, identity):
        if self.original is None:
            return None
        index = getattr(self.original, '_by_identity', None)
        if index is None:
            index = self.original._by_identity = build_identity_index(self.original)
        return index.get(tuple(identity))

    def ensure_original(self):
        with self._lock:
            if self.original is None and self.original_error is None:
                try:
                    self.original = original_records(self.assets)
                except Exception as exc:  # defaults are optional; never block editing
                    self.original_error = exc
        return self.original

    def ensure_catalogue(self):
        with self._lock:
            if self.catalogue is None:
                from koctool.model.edit_text_catalogue import EditTextCatalogue
                self.catalogue = EditTextCatalogue(self.assets)
        return self.catalogue


def open_model(context, cache):
    from koctool.model.edit_mode_assets import EditModeAssets
    from koctool.model.wrestler_records import WrestlerRecords
    progress = getattr(context, 'progress', None) or (lambda *a: None)
    assets = cache.get(context.iso, context.edits, context.files) if cache is not None else None
    if assets is None:
        assets = EditModeAssets.open(context.iso, context.edits, context.files, include_presets=False,
                                     progress=lambda message, percent=None: progress(message, percent))
        if cache is not None:
            cache.put(context.iso, context.edits, context.files, assets)
        # Work on a private copy so staging never mutates the cached base.
        base = assets
        assets = copy.copy(base)
        assets.text = copy.copy(base.text)
    if assets.profile != MODERN:
        assets = copy.copy(assets)
        assets.use_attire_moveset = True
    progress('Reading wrestler records…', 97)
    records = WrestlerRecords(assets)
    from koctool.archive.archive_injection import ArchivePlan
    plan = context.files.get(assets.text.iso_key)
    records._stage_plan = plan if isinstance(plan, ArchivePlan) else None
    model = WrestlerModel(assets, records, iso=context.iso, edits=context.edits, files=context.files)
    model.ensure_original()
    return model


# ------------------------------------------------------------- working view
def overlay_records(records, files, *, keep_fields=None):
    """A cheap read-only view of ``records`` with replaced native files.

    Shares rows, options and strings; only ``text.read`` and the derived
    caches differ, so ``details.read/fields`` see the drafted bytes.
    """
    text = copy.copy(records.text)
    base_read = records.text.read
    text.read = lambda number, _f=files, _r=base_read: _f[number] if number in _f else _r(number)
    assets = copy.copy(records.assets)
    assets.text = text
    view = copy.copy(records)
    view.assets, view.text = assets, text
    mode = getattr(records, 'mode_data', None)
    if mode is not None:
        mode = copy.copy(mode)
        mode.records = view
        mode.cache = {}
        view.mode_data = mode
    details = copy.copy(records.details)
    details.records = view
    details.assets = assets
    details._field_cache = dict(keep_fields or {})
    details._read_cache = {}
    view._details = details
    return view


@dataclass
class Working:
    """Effective values of one wrestler with its drafts applied."""
    profile: dict
    details: dict
    fields: tuple
    selection: object
    files: dict
    error: str = ''            # any validation error (names, points, totals, …)
    detail_error: str = ''     # an error caused by the skill/move/logic/parameter drafts alone


def split_drafts(drafts, identity):
    profile, details, selection, availability = {}, {}, None, {}
    for (ident, kind, key), value in drafts.items():
        if ident != identity:
            continue
        if kind == 'profile':
            profile[key] = value
        elif kind == 'detail':
            details[key] = value
        elif kind == 'appearance':
            selection = value
        elif kind == 'availability':
            availability[key] = value
    return profile, details, selection, availability


def restore_keys(drafts, identity):
    return {key for (ident, kind, key), value in drafts.items()
            if ident == identity and kind == 'restore'}


def working(model, identity, drafts, *, base_fields=None):
    """Compute the effective values of ``identity`` (validation errors are reported, not raised)."""
    records = model.records
    row = model.row(identity)
    profile_drafts, detail_drafts, selection, _ = split_drafts(drafts, identity)
    restore = restore_keys(drafts, identity)
    base_profile = records.profile(row)
    profile = dict(base_profile)
    profile.update(profile_drafts)
    fields = base_fields if base_fields is not None else records.details.fields(row)
    stored = {k: v for k, v in detail_drafts.items() if k != 'skill.preset' or int(v) != -1}
    error = detail_error = ''
    files = detail_files = {}
    if stored:
        try:
            detail_files = records.edited_files(row, None, dict(base_profile), dict(stored))
        except (ValueError, IndexError, KeyError) as exc:
            detail_error = str(exc)
    if profile_drafts or stored or selection is not None:
        try:
            files = records.edited_files(row, selection, dict(profile), dict(stored), restore=restore)
        except (ValueError, IndexError, KeyError) as exc:
            error = str(exc)
            files = detail_files
    if files and stored:
        structural = any(structural_key(records.details, key) for key in stored)
        keep = None if structural else {row.key: fields}
        view = overlay_records(records, files, keep_fields=keep)
        try:
            details = view.details.read(row)
            fields = view.details.fields(row)
        except (ValueError, IndexError, KeyError) as exc:
            error = error or str(exc)
            details = records.details.read(row)
    else:
        details = records.details.read(row)
    if 'skill.preset' in detail_drafts:
        details['skill.preset'] = int(detail_drafts['skill.preset'])
    return Working(profile, details, tuple(fields), selection, files, error or detail_error, detail_error)


# ------------------------------------------------------------------ staging
def stage(model, drafts):
    """Apply every draft to ``model`` (a private fresh copy) → (archive_edits, replaced_files)."""
    from koctool.projects.project_replacements import ArchiveEdit
    from koctool.projects.file_replacement import FileReplacement
    records = model.records
    text = model.assets.text
    identities = []
    for (identity, kind, key) in drafts:
        if identity not in identities:
            identities.append(identity)
    staged = False
    availability = {}
    for identity in identities:
        row = model.row(identity)
        profile_drafts, detail_drafts, selection, avail = split_drafts(drafts, identity)
        availability.update(avail)
        if not (profile_drafts or detail_drafts or selection is not None):
            continue
        if row is None:
            raise ValueError(f'Wrestler {identity[1]:04X} (file {identity[0]}, attire {identity[2]}) '
                             'no longer exists in the project.')
        values = records.profile(row)
        values.update(profile_drafts)
        details = {k: v for k, v in detail_drafts.items() if k != 'skill.preset' or int(v) != -1}
        files = records.edited_files(row, selection, values, details, restore=restore_keys(drafts, identity))
        if not files:
            continue
        changes, plan = records.stage(files)
        text.install(changes)
        records.refresh(files)
        # Refresh replaces the Wrestler rows (stable, appearance bytes).
        model.by_identity = build_identity_index(records)
        staged = True
    edits, replaced = {}, {}
    executable = None
    if availability:
        from koctool.model.edit_text_catalogue import EditTextCatalogue
        catalogue = EditTextCatalogue(model.assets)
        changes, plan, executable = catalogue.stage_many(availability)
        if plan is not None:
            text.install(changes)
            edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
            replaced[text.iso_key] = plan
            staged = False
    if staged:
        changes = dict(text.replacements)
        plan = getattr(records, '_stage_plan', None)
        if plan is None:
            from koctool.archive.archive_injection import build_archive
            plan = build_archive(text.document, changes, text.game)
        edits[text.iso_key] = ArchiveEdit(text.document, changes, text.game, None, text.baseline)
        replaced[text.iso_key] = plan
    if executable is not None:
        replaced[model.assets.executable_key] = FileReplacement(executable)
    return edits, replaced


def commit_text(model, changes, plan, executable=None):
    """(archive_edits, replaced_files) for a structural proposal on the text archive."""
    from koctool.projects.project_replacements import ArchiveEdit
    from koctool.projects.file_replacement import FileReplacement
    text = model.assets.text
    edits = {text.iso_key: ArchiveEdit(text.document, changes, text.game, None, text.baseline)}
    files = {text.iso_key: plan}
    if executable is not None and executable != model.assets.executable:
        files[model.assets.executable_key] = FileReplacement(executable)
    return edits, files


# --------------------------------------------------------------- defaults
def default_values(model, identity):
    """(profile, details, selection) of the ISO default for ``identity`` or None."""
    original = model.ensure_original()
    if original is None:
        return None
    previous = model.original_row(identity)
    if previous is None:
        return None
    try:
        profile = original.profile(previous)
        details = original.details.read(previous)
        state = original.selection(previous)
    except (ValueError, IndexError, KeyError, StopIteration):
        return None
    # Reset the physical head, resolving its current catalogue position
    # (WrestlerChanges.values(original=True)).
    try:
        from koctool.model.head_defaults import head_row
        flags = list(state.head_flags)
        for cat in (0, 15):
            before = head_row(original.assets, state, cat)
            current = head_row(model.assets, state, cat)
            if current is None:
                state.choices.pop(cat, None)
                continue
            state.choices[cat] = model.assets.category(cat).index(current)
            if before and current['head_flags'] != before['head_flags']:
                flags[int(cat == 15)] = current['head_flags']
        state.head_flags = tuple(flags)
    except (ValueError, IndexError, KeyError):
        pass
    return profile, details, state


def part_value(selection, cat):
    attributes = {0: ('head',), 15: ('entrance_head',), 2: ('body_type',), 3: ('body_size',),
                  4: ('body_shape',), 16: ('outfit_shape',)}
    flags = selection.head_flags[int(cat == 15)] if cat in (0, 15) else None
    return (selection.choices.get(cat), tuple(getattr(selection, k) for k in attributes.get(cat, ())), flags)


def palette_keys(states, cat):
    keys = {k for state in states if state is not None for k in state.palettes if k.startswith(f'{cat}.')}
    if cat == 0:
        keys.update(('skin', 'hair', 'eyes'))
    if cat == 2:
        keys.add('skin')
    if cat in (5, 18):
        keys.update(f'mask{int(cat == 18)}.{i}' for i in (0, 1))
    return keys


def palette_value(assets, state, cat, keys):
    from koctool.model.edit_palette_links import fixed_palette_values
    with assets.catalogue():
        colours = state.palettes | fixed_palette_values(assets.profile, state)
    opacity = state.mask_alpha[int(cat == 18)] if cat in (5, 18) else None
    return tuple((k, colours.get(k)) for k in sorted(keys)), opacity


def reset_parts(assets, current, original, categories):
    """Restore part/palette categories of ``current`` to ``original`` (WrestlerChanges.reset_options).

    Returns (new selection, detail restores) where detail restores holds the
    sunglasses opacity fields that follow a palette reset.
    """
    from koctool.model.wrestler_appearance import attire_reset_groups
    state = copy.deepcopy(current)
    keys = [('part', cat) for cat in categories] + [('palette', cat) for cat in categories]
    companions = [other for cat, other in ((0, 15), (15, 0)) if ('part', cat) in keys]
    keys = list(dict.fromkeys(keys + [(kind, cat) for cat in companions for kind in ('part', 'palette')]))
    groups = attire_reset_groups(assets, state, original)
    linked = {target for kind, key in keys if kind in ('part', 'palette') for target in groups.get(key, ())}
    keys = list(dict.fromkeys(keys + [(kind, cat) for cat in sorted(linked) for kind in ('part', 'palette')]))
    alphas = {}
    for kind, key in keys:
        if kind == 'part':
            index = original.choices.get(key)
            if index is not None:
                state.choices[key] = index
            else:
                state.choices.pop(key, None)
            for attr in {0: ('head',), 15: ('entrance_head',), 2: ('body_type',), 3: ('body_size',),
                         4: ('body_shape',), 16: ('outfit_shape',)}.get(key, ()):
                setattr(state, attr, getattr(original, attr))
            if key in original.sources:
                state.sources[key] = original.sources[key]
            else:
                state.sources.pop(key, None)
            if key in (0, 15):
                slot = int(key == 15)
                flags = list(state.head_flags)
                flags[slot] = original.head_flags[slot]
                state.head_flags = tuple(flags)
        else:
            for colour in palette_keys((current, original), key):
                if colour in original.palettes:
                    state.palettes[colour] = original.palettes[colour]
                else:
                    state.palettes.pop(colour, None)
            if key in (5, 18):
                slot = int(key == 18)
                alpha = list(state.mask_alpha)
                alpha[slot] = original.mask_alpha[slot]
                state.mask_alpha = tuple(alpha)
                alphas['glasses_alpha.' + ('ENTRANCE' if slot else 'MATCH')] = original.mask_alpha[slot]
    return state, alphas


# --------------------------------------------------------------- appearance
def preview_state(model, selection, details, *, entrance=False):
    """The selection to render: drafted glasses/accessories mirrored into the state."""
    state = copy.deepcopy(selection)
    if model.modern:
        for slot, section in enumerate(('MATCH', 'ENTRANCE')):
            enabled = list(state.mask_enabled)
            alpha = list(state.mask_alpha)
            if f'glasses.{section}' in details:
                enabled[slot] = bool(int(details[f'glasses.{section}']))
            if f'glasses_alpha.{section}' in details:
                alpha[slot] = int(details[f'glasses_alpha.{section}'])
            state.mask_enabled, state.mask_alpha = tuple(enabled), tuple(alpha)
        for cat, attr in ((19, 'belt'), (20, 'accessory')):
            key = f'entrance.{cat}'
            if key in details:
                setattr(state, attr, int(details[key]))
    else:
        from koctool.model.edit_mode import legacy_entrance_glasses
        enabled = list(state.mask_enabled)
        if 'glasses.MATCH' in details:
            enabled[0] = bool(int(details['glasses.MATCH']))
            state.glasses = enabled[0]
        if 'entrance.18' in details:
            state.choices[18] = int(details['entrance.18'])
            enabled[1] = legacy_entrance_glasses(model.profile, state.choices[18])
        state.mask_enabled = tuple(enabled)
    state.active = 16 if entrance else 4
    return state


def select_part(model, selection, cat, index):
    """WrestlerEditor.select_part on a copy; returns the new selection (raises ValueError)."""
    from koctool.model.edit_catalog import CATEGORY_SLOTS
    assets = model.assets
    state = copy.deepcopy(selection)
    if cat == 15:
        from koctool.model.wrestler_appearance import select_entrance_head
        select_entrance_head(assets, state, index)
    else:
        assets.select(state, cat, index)
    if cat in (4, 16):
        for c in (CATEGORY_SLOTS if cat == 4 else (17,)):
            current = state.choices.get(c, -1)
            catalogue = assets.category(c)
            if c in range(6, 15) and 0 <= current < len(catalogue) and catalogue[current]['mask'] & (1 << state.body_shape):
                continue
            rows = assets.allowed(c, state)
            if state.choices.get(c) not in {i for i, r in rows}:
                state.choices.pop(c, None)
                state.sources.pop(c, None)
                rows = assets.allowed(c, state)
                if rows:
                    assets.select(state, c, rows[0][0])
        state.active = cat
    return state


def selection_equal(a, b):
    if a is None or b is None:
        return a is b
    return replace(a, active=0, preset_name='') == replace(b, active=0, preset_name='')


# ------------------------------------------------------------- availability
def availability_ref(model, wrestler_key):
    """TextRef of the availability flag of (file, roster), or None."""
    from koctool.model.edit_text_catalogue import TextRef
    file, roster = wrestler_key
    if model.modern:
        from koctool.model.wrestler_availability import BANKS
        if file == 2006:
            return TextRef('wrestler_availability', 1453, roster)
        if file in dict(BANKS):
            return TextRef('wrestler_availability', file, roster)
        return None
    from koctool.model.stable_records import StableRecords
    store = StableRecords(model.assets.text)
    if any(b.file == file for b in store.banks):
        return TextRef('wrestler_availability', file, roster)
    return None


def availability_info(model, wrestler_key):
    """(ref, stored value, ISO default, unlock values, hidden value, bank label) for the wrestler."""
    from koctool.model import wrestler_availability as availability
    from koctool.model.availability_values import policy
    catalogue = model.ensure_catalogue()
    ref = availability_ref(model, wrestler_key)
    if ref is None:
        return None
    value = catalogue.read(ref)
    try:
        default = catalogue.default(ref)
    except (ValueError, KeyError, IndexError):
        default = value
    unlocks = policy(catalogue, ref)
    hidden = 2 if catalogue.modern else 0xFFFF
    label = dict(availability.banks(catalogue)).get(wrestler_key[0], f'file{wrestler_key[0]}')
    return ref, value, default, unlocks, hidden, label


def availability_map(model, cancelled=None):
    """{(file, roster): (ref, stored flag)} for every wrestler that has an availability flag (worker)."""
    catalogue = model.ensure_catalogue()
    result = {}
    if model.modern:
        for key in list(model.wrestlers):
            if cancelled is not None and cancelled.is_set():
                break
            ref = availability_ref(model, key)
            if ref is None:
                continue
            try:
                result[key] = (ref, catalogue.read(ref))
            except (ValueError, IndexError, KeyError):
                continue
        return result
    # Red/Green: resolve each bank's flag array once (StableRecords is costly to build per wrestler).
    from koctool.model.edit_text_catalogue import TextRef
    from koctool.model.stable_records import StableRecords
    text = model.assets.text
    store = StableRecords(text)
    for bank in store.banks:
        try:
            counts, positions = store._legacy_positions(bank)
            data = text.read(bank.file)
        except (ValueError, IndexError, KeyError):
            continue
        for key in model.wrestlers:
            if key[0] != bank.file or not 0 <= key[1] < counts[13]:
                continue
            p = positions[13] + key[1] * 4 + 2
            result[key] = (TextRef('wrestler_availability', bank.file, key[1]), int.from_bytes(data[p:p + 2], 'little'))
    return result


def availability_codes(model, info, state):
    """Writable flag values for an availability state (1 available, -1 unlockable, 0 hidden)."""
    from koctool.model.availability_values import valid_flag
    ref, stored, default, unlocks, hidden, _ = info
    size = 1 if model.modern and ref.file != 1453 else 2
    candidates = dict.fromkeys((0, 1, 2, 3, 5, 0xFFFF, stored, default, *unlocks))
    return [code for code in candidates if code < (1 << (8 * size)) and availability_state(code, model.modern) == state
            and valid_flag(model.profile, code, size, existing=(stored, default))]


def availability_state(flag, modern):
    from koctool.model import wrestler_availability as availability
    return availability.state(flag, modern)


# ----------------------------------------------------------- save safety
FALLBACK_WARNING = ('Existing memory-card saves of created wrestlers may not load after changing the roster. '
                    'Back up EditData / roster saves before building and testing this disc.')


def roster_warning(profile, kind):
    """Text from koctool.model.save_compatibility when present, else a built-in warning."""
    try:
        from koctool.model import save_compatibility
    except ImportError:
        return FALLBACK_WARNING
    function = getattr(save_compatibility, 'roster_change_warning', None)
    if function is None:
        return FALLBACK_WARNING
    try:
        text = function(profile, kind)
    except Exception:
        return FALLBACK_WARNING
    if not text:
        return ''
    if isinstance(text, (list, tuple)):
        text = '\n'.join(str(t) for t in text if t)
    return str(text)


# ------------------------------------------------------------- move groups
def move_groups_module():
    try:
        from koctool.model import move_groups
    except ImportError:
        return None
    return move_groups if hasattr(move_groups, 'list_groups') else None
