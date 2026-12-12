"""KOC II's rule-set text files as the Text page shows them (model.text_formats): Survival Road's rule sets (files
2404-2423) and Match Maker's show and title rule sets (2814-2821, 2838-2845).

A file is sets of 30 rules (model.survival_rules.LABELS), one rule a line, "value<TAB>○/×": the rule's value (one of
the game's strings for that rule, model.survival_rules.ADDRESSES) and its Locked flag (○: the game shows the rule
fixed and the player cannot change it before the match; × the player may; bit n of the set's lock mask — the Match
Rules page's "Locked" box, Survival › Rules'). Both fields are edited as the owning pages allow them:
  Survival files      Survival › Rules (SurvivalRecords.rule): the executable's strings for the rule and every value
                      the Survival files give it (survival_rules.choices); the loader 1BEB48 picks file 2404 / 2413 +
                      path (1BEB94 / 1BEBA0) or the finals 2422 / 2423 (1BEB8C / 1BEB9C), parser 1B4208.
  Match Maker files   Match Rules › Match Maker (MatchRulesRecords.change): the executable's strings, the row's own
                      value kept (その興行で指定された会場 …); loaded at 1CEAF4 (2814 + scenario) and 1D2A50 (2838 +
                      scenario), their option flags just after (1CEB00 / 1D2A5C).
The row's value as the disc has it stays allowed too (so a row can go back to it). Match Maker's option flags (files
2822-2829, 2846-2853: which values it offers for each rule, 160 ○/× lines a set) are not text files — Match Rules ›
Match Maker Options edits them.
"""
from dataclasses import replace

from koctool.model import survival_rules as sr
from koctool.model.text_formats import Column, TabbedFormat, register

SERIAL = 'SLPM_656.02'
RULES = len(sr.LABELS)                          # 30 a set
SURVIVAL = sr.FILES                             # 2404-2423
SHOWS = tuple(range(2814, 2822))
TITLES = tuple(range(2838, 2846))
OPTION_FLAGS = 8                                # (a Match Maker rule file's option flags: the file 8 after it)
TITLE_NAMES = 2830                              # (+ scenario: every 9th line names a title set — match_rules_records)
# (match_rules_records' names of the eight Match Maker scenarios, the Survival page's of its rule paths)
SCENARIOS = ('Fallback', 'New Japan', 'NOAH', 'All Japan', 'ZERO-ONE', 'WJ', 'Pancrase', 'Custom')
PATHS = ('New Japan', 'NOAH', 'All Japan', 'ZERO-ONE', 'WJ', 'Pancrase', 'Fighters', 'Superstars')
TAG_EXCLUDED = ('Pancrase', 'Fighters')         # (Survival page: the game keeps them out of Tag)

LOCK_TIP = ('○ locked: the game shows this rule fixed and the player cannot change it before the match; × the '
            'player may change it (the Locked box on {pages}; bit {bit} of the set\'s lock mask)')


def survival_name(number):
    """A Survival rule file's mode and path as the Survival page names them."""
    if number in (2422, 2423):
        return f'{"Singles" if number == 2422 else "Tag"} · Finals (all paths)'
    mode, base = ('Singles', 2404) if number < 2413 else ('Tag', 2413)
    return f'{mode} · ' + ('Default (fallback)' if number == base else PATHS[number - base - 1])


def _english(text):
    try:
        from koctool.model.caption_english import describe
        return describe(text) or ''
    except Exception:           # (a hover's extra: never the reason a row cannot be shown)
        return ''


class RuleSetRows(TabbedFormat):
    """A rule file: sets of 30 "value<TAB>○/×" rules (a subclass says whose)."""
    record = 'Rule'
    title = 'Rule sets'
    pages = 'Match Rules'
    room = None

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        from koctool.model.edit_text_catalogue import executable_offset
        exe = catalogue.assets.executable

        def string(address):
            p = executable_offset(exe, address, 1)
            return exe[p:exe.index(b'\0', p)].decode('cp932')
        self.game_values = tuple(tuple(string(a) for a in addresses) for addresses in sr.ADDRESSES)
        try:                    # (the disc's rows: a row may always go back to its own value)
            self.disc = tuple(r['text'] for r in catalogue.records(number, True)[1])
        except (KeyError, IndexError, ValueError, UnicodeError):
            self.disc = ()
        self.columns = (
            Column('value', 'Value', 'choice', '', self.room, blank=False),
            Column('flag', 'Locked', 'flag', ''))

    # ---------------------------------------------------------------- layout
    def complete(self, rows):
        return bool(rows) and len(rows) % RULES == 0

    def cells(self, rows, index):
        if not self.complete(rows) or '\n' in rows[index]:
            return None
        return super().cells(rows, index)

    def sets(self, rows):
        return len(rows) // RULES

    def set_name(self, s):
        return ''

    # ---------------------------------------------------------------- texts
    def describe(self, rows, index):
        if self.cells(rows, index) is None:
            return self.record
        s, f = divmod(index, RULES)
        name = self.set_name(s)
        return f'Set {s + 1}' + (f' · {name}' if name else '') + f' · Rule {f + 1} · {sr.LABELS[f]}'

    def row_rule(self):
        return 'a row is one rule, 2 tab-separated fields — its value (one of the game\'s strings for the rule) · ' \
               'Locked (○ fixed in the game, × the player may change it)'

    def summary(self, rows):
        if not self.complete(rows):
            return f'{self.title}: {len(rows)} rows, not whole 30-rule sets (left to the plain script rules)'
        return f'{self.title}: {self.sets(rows)} rule sets of {RULES} rules ({len(rows)} rows); {self.row_rule()}.'

    # ---------------------------------------------------------------- fields
    def values(self, rows, index):
        """The values row ``index``'s rule may take (its own and the disc's among them)."""
        f = index % RULES
        own = rows[index].split('\t')[0]
        disc = self.disc[index].split('\t')[0] if index < len(self.disc) and len(self.disc) == len(rows) else own
        return tuple(dict.fromkeys((*self.game_values[f], own, disc)))

    def value_tip(self, rows, index):
        return ''

    def column(self, rows, index, column, value):
        f = index % RULES
        if column.key == 'value':
            english = _english(value)
            tip = self.value_tip(rows, index) + (f'. Now: {value} = {english}' if english else '')
            return replace(column, label=sr.LABELS[f], tip=tip, choices=self.values(rows, index))
        return replace(column, tip=LOCK_TIP.format(pages=self.pages, bit=f))


class SurvivalRules(RuleSetRows):
    """files 2404-2423: a Survival Road path's (or the fallback's, the finals') five rule sets (Survival › Rules)."""
    pages = 'Survival › Rules and Match Rules › Survival Mode'
    room = 63                   # (survival_rules.table: a value of 64 bytes or more is no rule the page can read)

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.title = f'Survival Road rules · {survival_name(number)}'
        # every value the Survival files give a rule (survival_rules.choices: the Survival page's), read once
        shared = catalogue.__dict__.setdefault('_survival_rule_values', {})
        if 'values' not in shared:
            seen = [dict.fromkeys(values) for values in self.game_values]
            for n in SURVIVAL:
                try:
                    lines = bytes(catalogue.source.read(n)).decode('cp932').splitlines()
                except (KeyError, IndexError, ValueError, UnicodeError):
                    continue
                if len(lines) != 5 * RULES:
                    continue
                for j, line in enumerate(lines):
                    value, sep, _ = line.partition('\t')
                    if sep and value:
                        seen[j % RULES][value] = None
            shared['values'] = tuple(tuple(values) for values in seen)
        self.file_values = shared['values']

    def complete(self, rows):
        return len(rows) == 5 * RULES           # (survival_rules.table: 150 lines, or the page cannot read it)

    def values(self, rows, index):
        return tuple(dict.fromkeys((*self.file_values[index % RULES], *super().values(rows, index))))

    def value_tip(self, rows, index):
        return (f'{sr.LABELS[index % RULES]} in set {index // RULES + 1}: one of the game\'s values for this rule '
                '(the executable\'s, and those the Survival files use — as Survival › Rules offers them). Survival '
                'reads it on loading the path\'s file (1BEB48, parser 1B4208)')

    def summary(self, rows):
        text = super().summary(rows)
        name = survival_name(self.number)
        if 'fallback' in name:
            text += ' The fallback: for a path without its own file.'
        elif 'Finals' in name:
            text += ' The last matches of every path use these.'
        elif name.startswith('Tag') and name.split(' · ')[1] in TAG_EXCLUDED:
            text += ' The game offers this path in Singles only.'
        return text


class MatchMakerRules(RuleSetRows):
    """files 2814-2821 (show rules) and 2838-2845 (title rules) of the eight Match Maker scenarios (Match Rules ›
    Match Maker)."""
    pages = 'Match Rules › Match Maker'

    def __init__(self, catalogue, number):
        super().__init__(catalogue, number)
        self.titles = number in TITLES
        self.scenario = number - (TITLES[0] if self.titles else SHOWS[0])
        self.title = f'Match Maker {"title" if self.titles else "show"} rules · {SCENARIOS[self.scenario]}'
        self.names = ()
        if self.titles:
            try:
                lines = bytes(catalogue.source.read(TITLE_NAMES + self.scenario)).decode('cp932').splitlines()
                self.names = tuple(line.split('\t')[0].strip(' 　') for line in lines[::9])
            except (KeyError, IndexError, ValueError, UnicodeError):
                self.names = ()

    def set_name(self, s):
        return self.names[s] if s < len(self.names) else ''

    def value_tip(self, rows, index):
        f, s = index % RULES, index // RULES
        where = f'the {self.set_name(s)} title' if self.set_name(s) else f'set {s + 1}'
        return (f'{sr.LABELS[f]} for {where}: one of the game\'s values for this rule (the executable\'s, as Match '
                'Rules offers them; the row\'s own value stays allowed). Which values Match Maker offers for it are '
                f'the set\'s option flags (file{self.number + OPTION_FLAGS}, Match Rules › Match Maker Options). '
                f'Match Maker loads this file at {"1D2A50" if self.titles else "1CEAF4"}')

    def summary(self, rows):
        text = super().summary(rows)
        if self.titles and self.complete(rows) and self.names:
            text += f' Its sets are the titles {", ".join(self.names[:self.sets(rows)])} (file' \
                    f'{TITLE_NAMES + self.scenario}).'
        return text + f' Match Maker\'s option flags for them: file{self.number + OPTION_FLAGS} (not a text file).'


register(SERIAL, SURVIVAL, SurvivalRules)
register(SERIAL, (*SHOWS, *TITLES), MatchMakerRules)
