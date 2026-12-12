"""KOC2 Match Maker scenario memberships, separate from its base roster.

EE 0x1D13D8 loads KC2FIRE.000 file2010 through 0x119028 with argument 1.
0x1D1420 selects scenario - 1 and reads its eight-byte entries via 0x119280.
The two affiliation bytes select the parent promotion and the subgroup in
file2021. All base descriptors in the retail file2019 instead say Retired.
These are scenario pools, not a first-show selection. Entry +6 supplies the
show-eligibility bits; file2798+scenario supplies per-group show limits. Native
0x1D1868 selects the show and randomly removes excess non-champions; 0x1D17E8
protects current champions. The booking menu at 0x1E0A48 consumes the resulting
+0x2402 exclusion bytes, rather than the descriptor/global unlock flags.
See pancrase_checks/verify_matchmaker_roster.py for native execution evidence.
"""
import struct
from dataclasses import dataclass


@dataclass(frozen=True)
class Membership:
    roster: int
    promotion: int
    subgroup: int


def read_scenarios(data):
    """Return each scenario's memberships in native order without changing data."""
    if len(data) < 16:
        raise ValueError('Invalid Match Maker scenario table (file2010).')
    count, total = struct.unpack_from('<2I', data)
    start = 16 + count * 8
    if count > 256 or start + total * 8 != len(data):
        raise ValueError('Invalid Match Maker scenario table size (file2010).')
    scenarios = []
    for i in range(count):
        identity, size, first = struct.unpack_from('<HHI', data, 16 + i * 8)
        if identity != i or first + size > total:
            raise ValueError('Invalid Match Maker scenario range (file2010).')
        members = tuple(Membership(*struct.unpack_from('<HBB', data, start + j * 8))
                        for j in range(first, first + size))
        if len({member.roster for member in members}) != len(members):
            raise ValueError('Duplicate wrestler in Match Maker scenario (file2010).')
        scenarios.append(members)
    return tuple(scenarios)


def membership_index(scenarios):
    result = {}
    for scenario, members in enumerate(scenarios):
        for member in members:
            result.setdefault(member.roster, []).append((scenario, member.subgroup))
    return {roster: tuple(groups) for roster, groups in result.items()}
