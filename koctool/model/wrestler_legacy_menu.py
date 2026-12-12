"""Red/Green edit-menu strings and costs, read from the loaded game.

Red: menu apply 0x158220, component draw 0x159D60, descriptions 0x159F40,
point calculators 0x1841C0 / 0x1843B8. Green uses the same saved schema.
"""
import struct


class LegacyMenu:
    limit = 374
    special_limit = 50
    basic_skills = {'skill.0': (0, 5), 'skill.1': (8, 7),
                    **{f'skill.{i}': (16, 3) for i in range(2, 8)},
                    **{f'skill.{i}': (24, 3) for i in range(8, 12)},
                    'skill.12': (32, 3)}
    special_skills = tuple(f'skill.extra.{i}' for i in range(4))
    point_keys = (*basic_skills, *special_skills)

    def __init__(self, details):
        self.details = details
        green = details.assets.profile == 'SLPM_652.06'
        base = 0x33BC18 if green else 0x317418
        def literal(address):
            return details.executable(address, 32).split(b'\0', 1)[0].decode('cp932')
        words = [literal(base + i * 8) for i in range(15)]
        extra = 0x3252D0 if green else 0x302A28
        junior, superheavy, cannot, jump = [literal(extra + i * 16) for i in range(4)]
        self.options = {
            # The game draws the classes in this order (Green 0x158188, Red 0x156E80).
            'weight_class': tuple(enumerate((junior, words[0], words[1], superheavy))),
            'build': tuple(enumerate(words[10:15])),
            'strength': ((2, words[5]), (1, words[3]), (0, words[6])),
            'breathing': ((2, words[2]), (1, words[3]), (0, words[4])),
            'climbing': tuple(enumerate((cannot, words[7], jump))),
            'speed': ((2, words[8]), (1, words[3]), (0, words[9])),
        }
        self.component_start = 1062 if green else 903
        self.description_start = 969 if green else 810
        self.costs = details.executable(0x33BF20 if green else 0x3176E8, 35)
        self.composite_costs = struct.unpack('73b', details.executable(0x328340 if green else 0x3056F0, 73))
        self.individual_costs = struct.unpack('31b', details.executable(0x328390 if green else 0x305740, 31))

    def _triple(self, kind, value, start):
        ordinal = next((i for i, (code, _) in enumerate(self.details._options[kind]) if code == int(value)), None)
        if ordinal is None:
            return ('—',) * 3
        pos = start + 3 * ordinal
        return tuple(self.details.strings[pos:pos + 3])

    def components(self, value):
        return self._triple('composite', value, self.component_start)

    def description(self, value):
        return self._triple('special', value, self.description_start)

    def skill_cost(self, key, value):
        """The selected skill's contribution to its native point budget."""
        if key in self.basic_skills:
            base, count = self.basic_skills[key]
            code = int(value)
            if not 0 <= code < count:
                raise ValueError('Unknown native skill value')
            return self.costs[base + code]
        if key in self.special_skills:
            code = int(value)
            combined = key == 'skill.extra.3'
            if code not in dict(self.details._options['composite' if combined else 'special']):
                raise ValueError('Unknown native special skill')
            return self.composite_costs[code] if combined else self.individual_costs[code >> 2]
        return None

    def calculate(self, values):
        basic = sum(self.skill_cost(key, values[key]) for key in self.basic_skills)
        basic += sum(int(values[f'parameter.{side}.{i}']) - 1 for side in range(2) for i in range(11))
        return basic, self.special_cost(values)

    def special_cost(self, values):
        return sum(self.skill_cost(key, values[key]) for key in self.special_skills)

    def validate(self, values, old):
        if not any(k.startswith(('skill.', 'parameter.')) and str(v) != str(old[k]) for k, v in values.items()):
            return
        current = {**old, **values}
        basic, _ = self.calculate(current)
        previous_basic, _ = self.calculate(old)
        if basic > self.limit and basic > previous_basic:
            raise ValueError(f'Total edit points cannot exceed {self.limit}.')
        cost = self.special_cost(current)
        try:
            previous = self.special_cost(old)
        except ValueError:
            previous = 0
        if cost > self.special_limit and cost > previous:
            raise ValueError('Combined and individual special skills share a 50-point budget.')
