"""Named Red/Green samples and their complete scenario roster records.

The native sample-name lists start at string 1645 (Red) / 1880 (Green).
Their 64 / 87 identities were checked against every scenario bank. The first
26 generic entries are moves/COM presets, not complete wrestler records.
Use physical IDs so editing a name does not change roster membership.
"""

RED_SAMPLES = (
    *((29, n) for n in (96, 98, 100, *range(102, 143))),
    *((27, n) for n in (21, 22, 23, 25, 27)),
    *((25, n) for n in (8, 9, 10, 11, 19, 20, 21, 22, 32, 33)),
    *((23, n) for n in (7, 21, 22)),
    (29, 143), (29, 144),
)
GREEN_SAMPLES = (
    *((file + 2, roster) for file, roster in RED_SAMPLES),
    *((33, n) for n in (43, 44, 45, 46, 47, 49, 50, 51, 52, 53)),
    *((35, n) for n in (43, 44, 45, 46, 47, 48, 50, 51, 54, 56, 59, 60, 62)),
)


def sample_ids(profile):
    return GREEN_SAMPLES if profile == 'SLPM_652.06' else RED_SAMPLES
