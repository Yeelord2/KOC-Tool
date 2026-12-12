"""Wrestler-selectable move groups: list them and add moves to them.

KOC2 (SLPM_656.02) text files in KC2FIRE.000, numbered from 1 as in EditText.read:
  1451  285 menu slots x 36 bytes: name[28], u16 slot, button, category, group.
        group is the 2009 edit-list index; the 2007 family is group + 1. Clutch
        categories 5..16 select their family from the parent clutch (EE 163580).
  2007  move table: <4I> families, refs, definitions, motion refs; <2h> count,
        first per family; 8-byte refs <HbBhh> (runtime name, clips, flags,
        definition, motion start); 60-byte definitions; u16 animation IDs.
  2009  edit-mode lists: <3I> groups, rows, pool size; <HHI> attr, count,
        first; 12-byte rows (+0 string, +4 move ID, +6.. attributes).
  2012  runtime names: <3I>; <HHI> (+4 first, read with LHU); 4-byte rows.
All four are heap-allocated at their file size (EE 118970/119028), so they can
grow. Limits: 10-bit move IDs in wrestler records (at most 1024 per family),
signed 16-bit table indices, and 16-bit name-row indices.

Red/Green list their (kind, group) families from the catalogue (Red file 9,
Green file 10). Each ID indexes a native program table in the ELF; adding
needs a cloned table in legacy_move_pool's protected window. That is used for
taunts only (legacy_taunt_transfer), so other legacy adds are not offered yet.
"""
import struct
from dataclasses import dataclass

MODERN = 'SLPM_656.02'
# Moves whose native routing is tied to their family/ID (see modern_move_transfer).
HARD_WIRED = frozenset(((1, 106), (59, 9), (75, 25), (75, 26)))
MAX_NAME_BYTES = 44          # longest retail edit-list name (2009)
MAX_MOVE_IDS = 1024          # wrestler records store 10-bit move IDs
SIGNED_LIMIT = 32767
ROW_LIMIT = 65535
LEGACY_UNAVAILABLE = ('Adding moves to Red/Green groups is not implemented yet. The relocated, start-up-protected '
                      'move pool can hold new program-table entries, but copying native move programs between '
                      'families still needs their family-indexed native data verified. Only taunts (7:0) are '
                      'supported, through wrestler import.')


@dataclass(frozen=True)
class MoveGroup:
    key: object        # KOC2: 2007 family number (1..85); Red/Green: (kind, group)
    label: str
    slots: tuple       # menu slot indices whose move list is this group
    count: int         # moves currently in the group
    capacity: int      # moves that can still be added (0 if adding is not offered)
    note: str = ''


@dataclass(frozen=True)
class StagedChange:
    """Staged project updates. Unpacks as (archive_edits, replaced_files, executable)."""
    archive_edits: dict    # ISO path -> ArchiveEdit
    replaced_files: dict   # ISO path -> ArchivePlan
    executable: bytes
    move_id: int
    description: str

    def __iter__(self):
        return iter((self.archive_edits, self.replaced_files, self.executable))


# ---------------------------------------------------------------- listing

def list_groups(details):
    """Every wrestler-selectable move group with its current size and remaining capacity."""
    return _modern_groups(details) if details.modern else _legacy_groups(details)


def _modern_groups(details):
    from koctool.model.wrestler_details import clutch_group
    data = details.assets.text.read(2007)
    families, total, definitions, references = struct.unpack_from('<4I', data)
    names = details.assets.text.read(2009)
    name_groups, name_rows = struct.unpack_from('<2I', names)
    runtime_rows = struct.unpack_from('<I', details.assets.text.read(2012), 4)[0]
    rows = details.move_rows
    direct, follow_ups = {}, {}
    parents = [r for r in rows if r[3] == 4]
    ordinals = {}
    for i, (name, _slot, _button, category, group) in enumerate(rows):
        ordinal = ordinals.get(category, 0); ordinals[category] = ordinal + 1
        if 5 <= category <= 16 and category - 5 < len(parents):
            parent = parents[category - 5]
            for clutch, clutch_name in details.move_options[parent[4]]:
                target = clutch_group(category, ordinal, clutch)
                if 0 <= target < len(details.move_options):
                    follow_ups.setdefault(target + 1, {}).setdefault(i, f'{parent[0]} · {clutch_name}')
        else:
            direct.setdefault(group + 1, []).append(i)
    clutch_parents = {r[4] + 1 for r in parents}
    result = []
    for family in range(1, len(details.move_options) + 1):
        count = struct.unpack_from('<2h', data, 16 + 4 * family)[0]
        slots = tuple(direct.get(family, ())) + tuple(sorted(follow_ups.get(family, {})))
        if family in direct:
            label = ' / '.join(dict.fromkeys(rows[i][0] for i in direct[family]))
        elif family in follow_ups:
            label = 'After ' + ' / '.join(dict.fromkeys(follow_ups[family].values()))
        else:
            label = 'Unused family'
        note = ''
        if family in clutch_parents:
            capacity, note = 0, 'Clutch families need new dependent families and transitions.'
        else:
            capacity = _modern_capacity(data, family, families, total, definitions, references,
                                        name_groups, name_rows, runtime_rows)
        result.append(MoveGroup(family, f'{family:02d} · {label}', slots, count, capacity, note))
    return tuple(result)


def _modern_capacity(data, family, families, total, definitions, references, name_groups, name_rows, runtime_rows):
    count, first = struct.unpack_from('<2h', data, 16 + 4 * family)
    tail = first + count == total
    # The first addition to a non-tail family copies its rows to the end.
    move_rows = SIGNED_LIMIT - total - (0 if tail else count)
    edit_rows = ROW_LIMIT - name_rows - count
    runtime = ROW_LIMIT - runtime_rows - count
    return max(0, min(MAX_MOVE_IDS - count, move_rows, SIGNED_LIMIT - definitions,
                      SIGNED_LIMIT - references, edit_rows, runtime))


def _legacy_groups(details):
    families = {}
    for index, (name, kind, group, identity, _level, _variant) in enumerate(details.move_catalog):
        key = (abs(kind), group)
        families.setdefault(key, []).append(abs(identity))
    slots = {}
    for i, (name, (category, selector, group, dependency, _a, _b, _limit)) in enumerate(details.move_rows):
        if category < 0 or group == 112:
            continue
        kind = details.move_kinds[category][selector]
        slots.setdefault((kind, group), []).append(i)
    result = []
    for key in sorted(families):
        label = ' / '.join(dict.fromkeys(details.move_rows[i][0] for i in slots.get(key, ()))) or 'Family'
        result.append(MoveGroup(key, f'{key[0]}:{key[1]} · {label}', tuple(slots.get(key, ())),
                                len(families[key]), 0, LEGACY_UNAVAILABLE))
    return tuple(result)


# ---------------------------------------------------------------- KOC2 adds

def prepare_add_existing(target, group_key, source_ref, name=None):
    """Add an existing native move to another move group.

    source_ref is (family, move_id) in the target project, or
    (source_project, family, move_id) for another KOC2 project; the move's
    definition, flags and ordered animations are copied (missing clips are
    appended to KC2FIRE.MVS). name overrides both menu and runtime names.
    """
    _require_modern(target)
    source, family, identity = _split_ref(target, source_ref)
    from koctool.model.move_animation_data import ModernMoves
    from koctool.model.modern_move_transfer import name_record
    if (family, identity) in HARD_WIRED:
        raise ValueError('This move has native routing tied to its original family and ID; it cannot be copied.')
    moves = ModernMoves(source)
    move = moves.move(family, identity)
    source_count = struct.unpack_from('<2h', moves.data, 16 + 4 * family)[0]
    edit_row, edit_name = name_record(source.assets.text.read(2009), family - 1, identity)
    run_row, run_name = name_record(source.assets.text.read(2012), family, identity, runtime=True, count=source_count)
    work = _workspace(target)
    animations = move.animations
    if source is not target:
        animations = _port_animations(source, work, move.animations)
    edit_name, run_name = _names(name, edit_name, run_name)
    return _stage_modern_add(target, work, group_key, move.data, move.flags, animations, edit_row, edit_name,
                             run_row, run_name, f'family {family:02d} move {identity}')


def prepare_add_new(target, group_key, template_ref, motions, name=None):
    """Add a new move built from a template move with replaced animations.

    template_ref is (family, move_id) in the target project. motions has one
    entry per template animation, in order: None keeps the template clip, an
    int reuses an existing animation ID, bytes is a new KOC2 motion appended
    to KC2FIRE.MVS with the template clip's playback metadata. Every clip
    must use the template clip's skeleton (same track count).
    """
    _require_modern(target)
    _, family, identity = _split_ref(target, template_ref)
    from koctool.model.move_animation_data import ModernMoves
    from koctool.model.modern_move_transfer import name_record
    from koctool.codecs.motion import parse_motion, rotation_tracks
    if (family, identity) in HARD_WIRED:
        raise ValueError('This template has native routing tied to its original family and ID.')
    moves = ModernMoves(target)
    template = moves.move(family, identity)
    motions = tuple(motions)
    if len(motions) != len(template.animations):
        raise ValueError(f'The template plays {len(template.animations)} animations; supply exactly one replacement '
                         '(or None) for each, in order.')
    if all(m is None or m == old for m, old in zip(motions, template.animations)):
        raise ValueError('No animation was replaced; use prepare_add_existing to copy the move instead.')
    count = struct.unpack_from('<2h', moves.data, 16 + 4 * family)[0]
    edit_row, edit_name = name_record(target.assets.text.read(2009), family - 1, identity)
    run_row, run_name = name_record(target.assets.text.read(2012), family, identity, runtime=True, count=count)
    work = _workspace(target)
    from koctool.model.wrestler_audio import read_archive_entries
    animations = []
    for position, (motion, old) in enumerate(zip(motions, template.animations)):
        expected = len(rotation_tracks(parse_motion(read_archive_entries(
            target.path, 'KC2FIRE.MVS', (0x208A + old,), target.edits, target.files)[0])))
        if motion is None:
            animations.append(old)
            continue
        if isinstance(motion, int):
            if not 0 <= motion < moves.motion_count:
                raise ValueError(f'Animation {motion:04X} does not exist.')
            raw = read_archive_entries(target.path, 'KC2FIRE.MVS', (0x208A + motion,), target.edits, target.files)[0]
            tracks = len(rotation_tracks(parse_motion(raw)))
            value = motion
        else:
            raw = bytes(motion)
            tracks = len(rotation_tracks(parse_motion(raw)))
            value = None
        if tracks != expected:
            raise ValueError(f'Animation {position + 1} has {tracks} tracks; the template clip uses {expected}.')
        if value is None:
            value = _append_motion(work, raw, moves.metadata[16 + 16 * old:32 + 16 * old])
        animations.append(value)
    edit_name, run_name = _names(name, edit_name, run_name)
    return _stage_modern_add(target, work, group_key, template.data, template.flags, tuple(animations),
                             edit_row, edit_name, run_row, run_name, f'template family {family:02d} move {identity}')


# ---------------------------------------------------------------- internals

def _require_modern(target):
    if target.assets.profile != MODERN:
        raise NotImplementedError(LEGACY_UNAVAILABLE)


def _split_ref(target, ref):
    ref = tuple(ref)
    if len(ref) == 2:
        return target, int(ref[0]), int(ref[1])
    if len(ref) == 3:
        source, family, identity = ref
        if source.assets.profile != MODERN:
            raise ValueError('Only KOC2 moves can be added to a KOC2 group.')
        return source, int(family), int(identity)
    raise ValueError('A move reference is (family, move_id) or (project, family, move_id).')


def _workspace(target):
    from koctool.model.wrestler_import import Source, snapshot
    return Source(snapshot(target.assets), target.path, dict(target.edits), dict(target.files))


def _names(name, edit_name, run_name):
    if name is None:
        return edit_name, run_name
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Enter a move name.')
    try:
        encoded = name.encode('cp932')
    except UnicodeEncodeError as exc:
        raise ValueError('The move name must use Shift-JIS characters.') from exc
    if b'\0' in encoded or len(encoded) > MAX_NAME_BYTES:
        raise ValueError(f'The move name must fit in {MAX_NAME_BYTES} Shift-JIS bytes.')
    return encoded + b'\0', encoded + b'\0'


def _append_motion(work, raw, metadata):
    from koctool.model.motion_additions import prepare_add
    updates, value = prepare_add(work, raw, metadata)
    for path, edit, plan in updates:
        work.edits[path] = edit; work.files[path] = plan
        if path == work.assets.text.iso_key:
            work.assets.text.install(edit.replacements)
    return value


def _port_animations(source, work, animations):
    """Reuse identical destination clips; append the rest (as ModernMoveTransfer does)."""
    from koctool.model.move_animation_data import ModernMoves
    from koctool.model.wrestler_audio import read_archive_entries
    source_moves = ModernMoves(source)
    source_moves.load(animations)
    destination = ModernMoves(work)
    index = None
    result = []
    for identity in animations:
        signature = source_moves.clips[identity][0]
        match = None
        if identity < destination.motion_count:
            # Projects from the same disc usually share IDs; check that first.
            destination.load((identity,))
            if destination.clips[identity][0] == signature:
                match = identity
        if match is None:
            if index is None:
                destination.load(range(destination.motion_count))
                index = {}
                for i, info in destination.clips.items():
                    index.setdefault(info[0], i)
            match = index.get(signature)
        if match is None:
            raw = read_archive_entries(source.path, 'KC2FIRE.MVS', (0x208A + identity,), source.edits, source.files)[0]
            match = _append_motion(work, raw, source_moves.metadata[16 + 16 * identity:32 + 16 * identity])
            index[signature] = match
        result.append(match)
    return tuple(result)


def _stage_modern_add(target, work, group_key, definition, flags, animations, edit_row, edit_name,
                      run_row, run_name, origin):
    from koctool.model.move_animation_data import ModernMoves, MoveDefinition
    from koctool.model.modern_move_transfer import append_name, append_definition, name_record
    from koctool.model.wrestler_import import stage_text
    from koctool.model.wrestler_additions import defaults
    group = _modern_group(target, group_key)
    moves = ModernMoves(work)
    count, first = struct.unpack_from('<2h', moves.data, 16 + 4 * group)
    existing = [moves.move(group, i) for i in range(count)]
    if definition[2] not in {m.data[2] for m in existing}:
        raise ValueError(f'Move group {group:02d} has no native move of this type (definition type {definition[2]}); '
                         'the game would not run it from this menu.')
    candidate = MoveDefinition(definition, flags, tuple(animations))
    if candidate in existing:
        raise ValueError(f'Move group {group:02d} already contains this move (ID {existing.index(candidate)}).')
    a = work.assets
    files, bases = {}, {}
    for baseline, output in ((False, files), (True, bases)):
        read = (lambda n: defaults(a.text, n)) if baseline else a.text.read
        if struct.unpack_from('<h', read(2007), 16 + 4 * group)[0] != count:
            raise ValueError('Move creation defaults have a different family count.')
        output[2009], _ = append_name(read(2009), group - 1, count, edit_row, edit_name, count)
        output[2012], name_id = append_name(read(2012), group, count, run_row, run_name, count, runtime=True)
        output[2007], new_id = append_definition(read(2007), group, definition, flags, tuple(animations), name_id)
        if new_id != count:
            raise ValueError('Move creation defaults have mismatched IDs.')
    stage_text(a, files, bases)
    # Verify the staged tables before anything is returned.
    after = ModernMoves(work)
    if after.move(group, count) != candidate:
        raise ValueError('The added move failed native table verification.')
    if any(after.move(group, i) != m for i, m in enumerate(existing)):
        raise ValueError('Adding the move changed an existing move.')
    if name_record(a.text.read(2009), group - 1, count)[1] != edit_name:
        raise ValueError('The added move name failed verification.')
    return _collect(target, work, count,
                    f'Added {edit_name[:-1].decode("cp932")} to move group {group:02d} as ID {count} ({origin}).')


def _modern_group(target, group_key):
    group = int(group_key.key if isinstance(group_key, MoveGroup) else group_key)
    names = target.assets.text.read(2009)
    if not 1 <= group <= struct.unpack_from('<I', names)[0]:
        raise ValueError('Choose a wrestler-selectable move group (families 1..85).')
    menu = target.assets.text.read(1451)
    clutch_parents = {struct.unpack_from('<H', menu, p + 34)[0] + 1 for p in range(0, len(menu), 36)
                      if struct.unpack_from('<H', menu, p + 32)[0] == 4}
    if group in clutch_parents:
        raise ValueError('Clutch groups need new dependent families and transitions; moves cannot be added to them.')
    return group


def _collect(target, work, move_id, description):
    """Return only the archives this addition changed (plus the text archive)."""
    from koctool.archive.archive_injection import build_archive
    from koctool.projects.project_replacements import ArchiveEdit
    a = work.assets
    edits = {path: edit for path, edit in work.edits.items() if target.edits.get(path) is not edit}
    files = {path: plan for path, plan in work.files.items() if target.files.get(path) is not plan}
    key = a.text.iso_key
    edits[key] = ArchiveEdit(a.text.document, dict(a.text.replacements), a.text.game, None, a.text.baseline)
    files[key] = build_archive(a.text.document, a.text.replacements, a.text.game)
    return StagedChange(edits, files, a.executable, move_id, description)
