"""Reviewable Red/Green -> II movesets using existing II moves only.

No assets, scripts, names, skills or COM logic are copied. The review produces
field-level changes for one destination attire, never a record transplant.
"""
from dataclasses import dataclass

from koctool.model.wrestler_import_conversion import (
    Conversion, normal, options, parent, situations, transfer_finishers)


ALIASES = {
    'ガードポジションヘッドバット': 'ガードポジションヘッドバッド',
    '両足を刈ってガードポジションヘ': '両足を刈ってガードポジションへ',
    'エルボーパット': 'エルボーパッド', '腕回し1': '腕回し',
    '横抱えバックドロップクラッチに移行': '横抱え式バックドロップクラッチに移行',
    'ジャーマンクラッチに移行': 'ジャーマンクラッチへ移行する',
}
ALIASES = {normal(k): normal(v) for k, v in ALIASES.items()}
ALIASES.update({v: k for k, v in tuple(ALIASES.items())})
SETUP_ALIASES={normal('フロントスープレックス'):normal('フロント')}
SETUP_ALIASES.update({v:k for k,v in tuple(SETUP_ALIASES.items())})


@dataclass
class Entry:
    source: int | None
    destination: int | None
    source_name: str
    choice: int | None = None  # None explicitly retains the destination move.
    automatic: int | None = None
    reason: str = ''
    origin: str = ''
    source_parent: int | None = None
    manual: bool = False
    remembered: bool = False


class Review:
    def __init__(self, source, source_row, target, target_row, *, source_reference=None, target_reference=None):
        if source.details.modern or not target.details.modern:
            raise ValueError('Choose a Red/Green source and a KOC2 destination.')
        self.source, self.target = source, target
        self.source_row, self.target_row = source_row, target_row
        self.source_reference = source_reference
        self.target_reference = target_reference
        self.sv = source.details.read(source_row)
        self.base = target.details.read(target_row)
        self.pasted = None
        self.clipboard_dirty = False
        self.memory_set_loaded = False
        self.memory_set_cleared = False
        self.memory_notes = []
        self.memory_applied = 0
        self.fields = {f.key: f for f in target.details.fields(target_row)}
        sf = {f.key for f in source.details.fields(source_row)}
        pairs = situations(source.details, target.details)
        reverse = {dst: src for src, dst in pairs.items() if f'move.{src}' in sf}
        self.entries = []
        self.by_destination = {}
        for key in self.fields:
            if not key.startswith('move.'):
                continue
            dst = int(key.split('.')[1]); src = reverse.get(dst)
            name = self.source_label(src) if src is not None else ''
            entry = Entry(src, dst, name)
            self.entries.append(entry); self.by_destination[dst] = entry
        for dst, name in ((39, 'タイアップ'), (45, 'ジャーマン')):
            self.by_destination[dst].origin = 'fixed'
            self.by_destination[dst].source_name = name
        for ordinal, offset in enumerate((0, 1, 2, 4, 5)):
            entry = self.by_destination[159 + ordinal]
            code = self.sv[f'clutch_transition.{offset}']
            entry.origin = 'pickup'
            entry.source_parent = (112 + ordinal if code == offset else
                                   117 + ordinal if code == 12 + offset else None)
            entry.source_name = self.source_label(entry.source_parent) if entry.source_parent is not None else '何もしない' if code == 255 else 'Unresolved pick-up reference'
        for src in sorted(int(key.split('.')[1]) for key in sf if key.startswith('move.')):
            if src not in pairs:
                self.entries.append(Entry(src, None, self.source_label(src), reason='No corresponding KOC2 situation.'))
        # Parents first: child menus depend on the chosen destination clutch.
        for entry in sorted(self.by_destination.values(), key=lambda e: (parent(target.details, e.destination) is not None, e.destination)):
            if entry.source is None and not entry.origin:
                entry.reason = 'No direct source mapping; keep the existing KOC2 move.'
                continue
            if self.source_inactive(entry):
                entry.reason = 'Unused source situation: its grapple setup is None.'
                continue
            src_parent = entry.source_parent if entry.origin == 'pickup' else parent(source.details, entry.source) if entry.source is not None else None
            if src_parent is not None:
                p = next((e for e in self.entries if e.source == src_parent), None)
                if p is None or p.choice is None:
                    entry.reason = 'Source grapple setup was not matched; review this move manually.'
                    continue
            choices = self.choices(entry)
            values = self.final_values()
            matches=self.matching_choices(entry,choices,values)
            value = next(iter(matches)) if len(matches) == 1 else None
            entry.choice = entry.automatic = value
            if value is not None:
                entry.reason=('Mapped KOC1 fixed/pick-up grapple setup. Preview its linked attacks to compare behavior.'
                              if entry.origin else 'Name match within the corresponding native move situation. Compare both previews.')
            elif matches:
                candidates=', '.join(f'{code:04X} · {name}' for code,name in choices if code in matches)
                entry.reason=('Several KOC2 moves match this name: '+candidates+
                              '. Compare their previews and choose a replacement, or keep the existing move.')
            else:
                entry.reason='No KOC2 name match in this situation. Keep the existing move or choose a replacement.'

    @staticmethod
    def direct_names(details, reference, index, values, code):
        """Stable native labels, without potentially shared tooltip translations."""
        catalogue=reference.details if reference is not None else details
        result={normal(name) for value,name in options(catalogue,index,values) if value==code}
        if not result and catalogue is not details:
            result={normal(name) for value,name in options(details,index,values) if value==code}
        return result

    def matching_choices(self,entry,choices,values):
        src=entry.source if entry.source is not None else entry.source_parent
        def source_names(reference):
            return (self.direct_names(self.source.details,reference,src,self.sv,self.sv[f'move.{src}'])
                    if src is not None else {normal(entry.source_name)})
        # An exact native match must not become ambiguous because two distinct
        # Japanese moves happen to have the same English tooltip. Project
        # labels and explicit spelling aliases remain available in later tiers.
        native=source_names(self.source_reference)
        matches={code for code,_ in choices if native & self.direct_names(
            self.target.details,self.target_reference,entry.destination,values,code)}
        if matches:return matches
        aliases=ALIASES
        if self.target.details.move_rows[entry.destination][3]==4 or entry.origin=='pickup':
            # II shortens this grapple-setup caption. Never apply the alias
            # to ordinary attacks, which still have their own move names.
            aliases={**ALIASES,**SETUP_ALIASES}
        direct=native|source_names(None)
        direct.update(aliases[n] for n in tuple(direct) if n in aliases)
        matches=set()
        for code,_ in choices:
            labels=self.direct_names(self.target.details,self.target_reference,entry.destination,values,code)
            labels|=self.direct_names(self.target.details,None,entry.destination,values,code)
            labels.update(aliases[n] for n in tuple(labels) if n in aliases)
            if direct & labels:matches.add(code)
        if matches:return matches
        translated=(self.names(self.source.details,self.source_reference,src,self.sv,self.sv[f'move.{src}'])
                    if src is not None else direct)
        return {code for code,_ in choices if translated & self.names(
            self.target.details,self.target_reference,entry.destination,values,code)}

    @staticmethod
    def names(details, reference, index, values, code):
        from koctool.model.caption_english import describe
        names = set()
        for catalogue in (details, reference.details if reference is not None else None):
            if catalogue is None: continue
            for value, name in options(catalogue, index, values):
                if value != code: continue
                names.add(normal(name))
                translated = describe(name)
                if translated: names.add(normal(translated))
        names.update(ALIASES[name] for name in tuple(names) if name in ALIASES)
        return names

    def source_label(self, index):
        names = {name for code, name in options(self.source.details, index, self.sv)
                 if code == self.sv[f'move.{index}']}
        return next(iter(names)) if len(names) == 1 else f'Unresolved source move {self.sv[f"move.{index}"]:04X}'

    def source_inactive(self, entry):
        p = parent(self.source.details, entry.source) if entry.source is not None else None
        return p is not None and self.sv[f'move.{p}'] == 255

    def final_values(self):
        values = dict(self.base)
        for entry in self.by_destination.values():
            if entry.choice is not None:
                values[f'move.{entry.destination}'] = entry.choice
                voice = f'move_modifier.{entry.source}'
                dest_voice = f'move_modifier.{entry.destination}'
                if voice in self.sv and dest_voice in self.fields and self.sv[voice] in (0, 1, 2):
                    values[dest_voice] = self.sv[voice]
                if self.pasted is not None and entry.choice == self.pasted.get(f'move.{entry.destination}'):
                    values[dest_voice] = self.pasted.get(dest_voice,values.get(dest_voice,0))
        # II requires neutral children when the owning clutch is None.
        for entry in self.by_destination.values():
            p = parent(self.target.details, entry.destination)
            if p is not None and values[f'move.{p}'] == 0 and values[f'move.{p}'] != self.base[f'move.{p}']:
                values[f'move.{entry.destination}'] = 0
                if f'move_modifier.{entry.destination}' in self.fields:
                    values[f'move_modifier.{entry.destination}'] = 0
        return values

    def choices(self, entry):
        if entry.destination is None:
            return ()
        return options(self.target.details, entry.destination, self.final_values())

    def destination_label(self, entry, *, current=False):
        if entry.destination is None:
            return 'No corresponding situation'
        values = self.base if current else self.final_values()
        index = entry.destination
        p = parent(self.target.details, index)
        if p is not None and values[f'move.{p}'] == 0:
            return '(inactive grapple situation)'
        code = values[f'move.{index}']
        return dict(options(self.target.details, index, values)).get(code, f'Invalid move {code:04X}')

    def errors(self):
        values = self.final_values(); errors = []
        for entry in self.by_destination.values():
            i = entry.destination; p = parent(self.target.details, i)
            if p is not None and values[f'move.{p}'] == 0:
                continue
            choices = options(self.target.details, i, values)
            if choices and values[f'move.{i}'] not in dict(choices):
                errors.append(f'{i:03d}: {self.fields[f"move.{i}"].label} needs a valid move for its selected grapple setup.')
        return errors

    def result(self, *, finishers=True):
        errors = self.errors()
        if errors:
            raise ValueError('\n'.join(errors))
        values = self.final_values(); notices = []
        if finishers:
            if self.pasted is not None:
                values.update({k:v for k,v in self.pasted.items() if k.startswith('finisher.')})
            else:
                self._source_finishers(values, notices)
        # A retained marker cannot reference an empty or now-inactive move.
        from koctool.model.wrestler_moves import can_assign_move_skill
        from koctool.model.wrestler_import import Dependency
        for key in (f'finisher.{i}' for i in range(5)):
            code = values[key]
            if not code: continue
            index = code - 1; p = parent(self.target.details, index)
            affected = (values[f'move.{index}'] != self.base[f'move.{index}'] or
                        p is not None and values[f'move.{p}'] != self.base[f'move.{p}'] or values[key] != self.base[key])
            if affected and ((p is not None and values[f'move.{p}'] == 0) or not can_assign_move_skill(self.target.details, f'move.{index}', values)):
                values[key] = 0
                notices.append(Dependency('Move skills', code, self.fields[key].label, 'Adapt', 0,
                                          'Clear the assignment because its move is empty or its grapple setup is None.'))
        changes = {key: value for key, value in values.items() if value != self.base[key]}
        if any(not key.startswith(('move.', 'move_modifier.', 'finisher.')) for key in changes):
            raise ValueError('Unexpected non-moveset field in import.')
        return changes, notices

    def _source_finishers(self, values, notices):
        from koctool.model.wrestler_import import Proposal
        proposal = Proposal('Finisher assignments')
        converted = Conversion(b'', moves={e.source: e.destination for e in self.entries
                                           if e.source is not None and e.destination is not None and e.choice is not None})
        def write(key, value):
            values[key] = value
        transfer_finishers(self.source.details, self.target.details, self.sv, values,
                           converted, self.fields, write, proposal.add,adapt=True)
        notices.extend(proposal.dependencies)

    def copy_moveset(self, *, finishers=True):
        changes,_=self.result(finishers=finishers)
        return {k:changes.get(k,v) for k,v in self.base.items() if k.startswith(('move.','move_modifier.','finisher.'))}

    def paste_moveset(self, values):
        expected={k for k in self.base if k.startswith(('move.','move_modifier.','finisher.'))}
        if set(values)!=expected:raise ValueError('This clipboard uses a different KOC2 moveset layout.')
        for key,value in values.items():
            field=self.fields[key]
            if not isinstance(value,int) or not field.minimum<=value<=field.maximum:
                raise ValueError('A copied move value is outside its native range.')
        previous=self.pasted;choices={i:e.choice for i,e in self.by_destination.items()}
        self.pasted=dict(values)
        for i,entry in self.by_destination.items():entry.choice=values[f'move.{i}']
        errors=self.errors()
        if errors:
            self.pasted=previous
            for i,choice in choices.items():self.by_destination[i].choice=choice
            raise ValueError('The copied moveset does not fit this attire: '+errors[0])
        self.clipboard_dirty=True

    def needs_review(self):
        return any(e.choice is None and (e.source is not None or e.origin) and not self.source_inactive(e) for e in self.entries)


def move_files(records, row, expected, changes):
    """Pack an already-reviewed batch atomically, avoiding the editor's parent-reset behavior."""
    if not records.modern or row.appearance.file != 2000:
        raise ValueError('Choose a KOC2 normal-roster attire.')
    if records.details.read(row) != expected:
        raise ValueError('The destination moveset changed after review. Reopen the importer.')
    fields = {f.key: f for f in records.details.fields(row)}
    values = dict(expected)
    for key, value in changes.items():
        if key not in fields or not key.startswith(('move.', 'move_modifier.', 'finisher.')):
            raise ValueError('Only moveset fields can be imported.')
        if not fields[key].minimum <= value <= fields[key].maximum:
            raise ValueError('A moveset value is outside its native field range.')
        values[key] = value
    for key in fields:
        if not key.startswith('move.'): continue
        index = int(key.split('.')[1]); p = parent(records.details, index)
        if p is not None and values[f'move.{p}'] == 0:
            if values[f'move.{p}'] != expected[f'move.{p}'] and values[key] != 0:
                raise ValueError('An inactive grapple must have neutral child moves.')
            continue
        choices = options(records.details, index, values)
        if choices and values[key] not in dict(choices):
            raise ValueError(f'{key} is invalid for the selected grapple setup.')
    before = records.data(row); output = bytearray(before)
    # restore=True bypasses the single-field editor's automatic child clearing;
    # all native ranges and final dependent menus were explicitly checked above.
    records.details.apply(row, output, changes, restore=True)
    # Only the move-ID/voice area and the five marker references may change.
    start = row.name_offset + 0x116; end = row.name_offset + 0x2CD
    if output[:start] != before[:start] or output[end:] != before[end:]:
        raise ValueError('The import touched data outside the selected moveset.')
    return {row.appearance.file: bytes(output)}


def prepare(records, row, expected, changes):
    return records.stage(move_files(records, row, expected, changes))
