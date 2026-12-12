"""KOC II edit points: EE 0x101B48 (costs), 0x101F10 (total).

The table is read from the selected game's executable, including project edits.
The preset selector is a subtotal, not an additional charge.
"""
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class EditPoints:
    costs: dict
    total: int
    special: int
    special_limit: int
    limit: int = 400  # EE 0x101FE8: default edit allowance.


class WrestlerPoints:
    def __init__(self, executable):
        self.table = tuple(struct.iter_unpack('<40h', executable(0x3A5180, 19 * 80)))

    def calculate(self, values):
        costs = {}
        for index in range(19):
            if index == 15:
                continue
            key = f'skill.{index}'
            value = int(values[key])
            # EE 0x101C50 converts packed values to menu order. The fourth
            # durability setting retains its own native table entry.
            if 2 <= index <= 7 or 8 <= index <= 11 and value != 3:
                value = 2 - value
            if not 0 <= value < 40:
                raise ValueError('Skill value is outside the native point table.')
            costs[key] = self.table[index][value]
        for side in range(2):
            for index in range(11):
                key = f'parameter.{side}.{index}'
                costs[key] = int(values[key])
        total = sum(costs.values())
        special = sum(costs[f'skill.{index}'] for index in (16, 17, 18))
        # EE 0x160088: special skills have a 60-point ceiling, further limited
        # by the points left after the other skills and parameters.
        return EditPoints(costs, total, special, min(60, 400 - (total - special)))

    def validate(self, values, old):
        current=self.calculate(values);previous=self.calculate(old)
        if current.total>current.limit and current.total>previous.total:
            raise ValueError(f'Total edit points cannot exceed {current.limit}.')
        if current.special>60 and current.special>previous.special:
            raise ValueError('Special skills cannot exceed 60 points.')
