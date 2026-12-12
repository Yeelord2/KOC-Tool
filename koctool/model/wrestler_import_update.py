"""Opt-in updates for a single existing normal-roster attire."""
from copy import deepcopy
from dataclasses import dataclass

from koctool.model.edit_catalog import appearance_source, linked_records
from koctool.model.edit_mode import category_title
from koctool.model.existing_part_match import ExistingPartMatcher
from koctool.model.edit_presets import II_FIELDS
from koctool.model.koc1_appearance_memory import CATS, apply_saved, origin
from koctool.model.moveset_import import Review, move_files
from koctool.model.wrestler_data_import import existing_appearance, reference_records, row_at
from koctool.model.wrestler_import import attire_gameplay_source
from koctool.model.wrestler_import_conversion import options, parent
from koctool.model.wrestler_records import WrestlerRecords


@dataclass(frozen=True)
class Difference:
    key: tuple
    label: str
    source: str
    current: str
    proposed: str
    value: int


def part_label(assets, state, cat):
    index = state.choices.get(cat)
    if index is None:
        return 'Native default'
    row = assets.category(cat)[index]
    return f'{row["name"]} ({index:04X})'


def skin_label(value):
    if value is None or value == 0xffff:
        return 'Part default'
    return f'Colour {(value & 255) + 1}, shade {(value >> 8) + 1}'


class UpdateReview:
    def __init__(self, source, target, source_key, destination, bank, cancelled,
                 appearance_memory=None, move_memory=None):
        source = attire_gameplay_source(source, *source_key[:2], bank)
        sr = WrestlerRecords(source.assets)
        self.records = tr = WrestlerRecords(target)
        self.row = row_at(tr, destination)
        old = row_at(sr, source_key)
        self.current = tr.selection(self.row)
        self.differences = {}
        incoming = sr.selection(old)
        source_ref = reference_records(source.assets)
        target_ref = reference_records(target)
        matched = {}
        def ignore_note(*_):
            pass
        matcher = ExistingPartMatcher(source.assets, target, cancelled)
        state = existing_appearance(source.assets, target, incoming, self.current,
                                    source_ref, target_ref, ignore_note,
                                    matcher=matcher, matched_parts=matched)
        if appearance_memory:
            corrected = set()
            state = apply_saved(appearance_memory, origin(source.assets, old, incoming),
                                target, state, ignore_note, cancelled, corrected)
            matched.update((cat, state.choices.get(cat)) for cat in corrected)
        self.proposal = state
        for cat in CATS:
            index = state.choices.get(cat)
            if index is not None and matched.get(cat) == index and index != self.current.choices.get(cat):
                self.add(('part', cat), category_title(cat), part_label(source.assets, incoming, cat),
                         part_label(target, self.current, cat), part_label(target, state, cat), index)
        skin = state.palettes.get('skin')
        if skin is not None and skin != self.current.palettes.get('skin'):
            self.add(('skin', 0), 'Skin tone', skin_label(incoming.palettes.get('skin')),
                     skin_label(self.current.palettes.get('skin')), skin_label(skin), skin)
        self.incoming = incoming
        self.moves = review = Review(sr, old, tr, self.row, source_reference=source_ref,
                                     target_reference=target_ref)
        if move_memory:
            from koctool.model.koc1_move_memory import apply_saved as saved_moves
            saved_moves(review, move_memory)
        for i, entry in review.by_destination.items():
            if entry.choice is None:
                continue
            key = f'move.{i}'
            current = review.destination_label(entry, current=True)
            proposed = review.destination_label(entry)
            if review.base[key] != entry.choice or current != proposed:
                self.add(('move', i), review.fields[key].label, entry.source_name,
                         current, proposed, entry.choice)

    def add(self, key, *values):
        self.differences[key] = Difference(key, *values)

    def appearance(self, selected):
        state = deepcopy(self.current)
        assets = self.records.assets
        changed = {i for kind, i in selected if kind == 'part'}
        attrs = {0:'head', 2:'body_type', 3:'body_size', 4:'body_shape',
                 15:'entrance_head', 16:'outfit_shape'}
        for cat in changed:
            index = self.differences['part', cat].value
            state.choices[cat] = index
            if cat in attrs:
                setattr(state, attrs[cat], getattr(self.proposal, attrs[cat]))
            if cat in II_FIELDS:
                state.sources[cat] = appearance_source(assets.profile, cat, assets.category(cat)[index])
            if cat in (0, 15):
                flags = list(state.head_flags)
                flags[int(cat == 15)] = self.proposal.head_flags[int(cat == 15)]
                state.head_flags = tuple(flags)
        if ('skin', 0) in selected:
            state.palettes['skin'] = self.differences['skin', 0].value
        if changed:
            # A linked piece can be present even when it cannot be picked alone.
            # Check both the old and new owners before accepting a partial garment.
            owners = set()
            with assets.catalogue():
                for cat in range(6, 15):
                    index = state.choices.get(cat)
                    if index is None:
                        continue
                    for child, row in linked_records(assets.profile, cat, index).items():
                        if child == cat or child not in range(6, 15):
                            continue
                        child_index = state.choices.get(child)
                        if child_index is not None and assets.category(child)[child_index] == row:
                            owners.add(child)
                        elif cat in changed or child in changed:
                            raise ValueError(f'{category_title(cat)} needs its matching {category_title(child)}.')
            check = set(changed)
            if 4 in changed:
                check.update(range(6, 15))
                check.update((16, 17))
            if 16 in changed:
                check.add(17)
            for cat in check - owners - {15}:
                index = state.choices.get(cat)
                if index is None or (cat == 17 and not state.outfit_shape):
                    continue
                if index not in dict(assets.allowed(cat, state)):
                    raise ValueError(f'{category_title(cat)} does not fit this combination. Review its related parts.')
        return state

    def files(self, selected, *, cancelled=None):
        if not selected or not selected <= self.differences.keys():
            raise ValueError('Choose at least one change from this review.')
        records, row, review = self.records, self.row, self.moves
        state = self.appearance(selected)
        if any(kind == 'part' for kind, _ in selected):
            for active in (4, 15):
                if cancelled is not None and cancelled.is_set():
                    raise InterruptedError('Update cancelled.')
                state.active = active
                records.assets.prepare(state, cancelled, complete=True)
        changes = {f'move.{i}': self.differences[kind, i].value for kind, i in selected if kind == 'move'}
        if changes:
            values = dict(review.base, **changes)
            for i, entry in review.by_destination.items():
                p = parent(records.details, i)
                if p is None or f'move.{p}' not in changes and f'move.{i}' not in changes:
                    continue
                code = values[f'move.{i}']
                before = review.destination_label(entry, current=True)
                after = (dict(options(records.details, i, values)).get(code) if values[f'move.{p}']
                         else '(inactive grapple situation)')
                expected = self.differences['move', i].proposed if ('move', i) in selected else before
                if after != expected and code:
                    raise ValueError(f'{review.fields[f"move.{i}"].label} depends on its grapple setup. Review both together.')
            from koctool.model.wrestler_moves import can_assign_move_skill
            for k in range(5):
                index = values[f'finisher.{k}'] - 1
                if index < 0:
                    continue
                p = parent(records.details, index)
                if f'move.{index}' in changes or f'move.{p}' in changes:
                    if (p is not None and not values[f'move.{p}']) or not can_assign_move_skill(records.details, f'move.{index}', values):
                        raise ValueError('This change would invalidate a finisher or signature. Edit its assignment in Moves first.')
            out = bytearray(move_files(records, row, review.base, changes)[row.appearance.file])
        else:
            out = bytearray(records.data(row))
        # Keep every untouched byte as stored, even for noncanonical older records.
        before = records.appearance_data(row)
        after = records.appearance_bytes(row, state)
        for i, (old, new) in enumerate(zip(before, after)):
            if new != old:
                out[row.appearance.offset + i] = new
        return {row.appearance.file: bytes(out)}
