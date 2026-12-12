"""Edit KOC II's shared match/entrance head families by physical model ID."""
from collections import defaultdict

from koctool.model.part_details import ref

FIRST_FAMILY = 110
UNIVERSAL = 100


class EntranceHeadLinks:
    def __init__(self, catalogue, base_index, value):
        if not catalogue.modern:
            raise ValueError('Entrance head families require KOC II.')
        self.fields = defaultdict(list)
        self.groups = defaultdict(set)
        self.names = {}
        for cat in (0, 15):
            for i, row in enumerate(catalogue.assets.category(cat)):
                source = value(ref(catalogue, cat, i, 'source'))
                field = ref(catalogue, cat, i, 'colour_group')
                self.fields[source].append(field)
                self.groups[source].add(value(field))
                if cat == 0:
                    if i == base_index:
                        self.base = source
                else:
                    self.names.setdefault(source, value(catalogue.part(cat, i)) or f'Head {source:04X}')
        groups = self.groups[self.base]
        if len(groups) != 1 or not all(g == 0 or g >= FIRST_FAMILY for g in groups):
            raise ValueError('This head already has a special entrance rule.')
        self.family = next(iter(groups))
        self.members = {s for s, gs in self.groups.items() if self.family and self.family in gs}

    def editable(self, source):
        return (source in self.names and source != self.base and
                (self.groups[source] == {0} or
                 bool(self.family) and self.groups[source] == {self.family}))

    def changes(self, selected):
        editable = {s for s in self.names if self.editable(s)}
        if not selected <= editable:
            raise ValueError('This head belongs to another entrance family.')
        before = self.members & editable
        if selected == before:
            return {}
        group = self.family
        if not group:
            used = set().union(*self.groups.values())
            group = next((g for g in range(FIRST_FAMILY, 255) if g not in used), None)
            if group is None:
                raise ValueError('All available entrance head families are in use.')
        remaining = (self.members - before) | selected | {self.base}
        edits = {s: 0 for s in before - selected}
        if len(remaining) == 1:
            edits[self.base] = 0
        else:
            edits.update({s: group for s in selected - before})
            edits[self.base] = group
        return {field: g for s, g in edits.items() if self.groups[s] != {g}
                for field in self.fields[s]}
