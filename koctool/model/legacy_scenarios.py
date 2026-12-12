"""Trial Road roster banks verified against the Red/Green menu dispatchers.

Bank order differs from route order for Top of Junior and Vale Tudo.
See reports/LEGACY_TRIAL_ROAD_SCENARIOS.md for native addresses and evidence.
"""
NAMES = ('New Japan', 'All Japan', 'Top of Junior', 'Pro Wrestling vs. Vale Tudo',
         'NOAH', 'ZERO-ONE')
BANKS = {
    'SLPM_651.76': (23, 25, 27, 29),
    'SLPM_652.06': (25, 27, 29, 31, 33, 35),
}
LABELS = {profile: {number: 'Trial Road · ' + name for number, name in zip(numbers, NAMES)}
          for profile, numbers in BANKS.items()}
