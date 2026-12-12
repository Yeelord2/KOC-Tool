"""KOC II's Match Maker dialogue, page by page (the user, 2026-10-22: "Dialogue, maybe include in the text page").

KC2FIRE.000 entries (0-based; the tool's file numbers are one more), one entry per campaign slot 0-7 —
新日本 (slot 0, unused), 新日本, ノア, 全日本, ゼロワン, WJ, パンクラス (cut), フリー (slot 7: no office):

  2853-2860  briefings: what a Match Maker is, then each show's (parser 0x1D5600)
  2861-2868  verdicts after a show when both goals were met, a show's best to worst (0x1DF5A0)
  2869-2876  verdicts when a goal was missed
  2877-2884  advice (the office's Advice: a prompt, then Matchmaking / Match Rating / Other; 0x1D58C4)
  2901       loading tips, one picked at random (0x1B27AC)
(2885-2892, the advice index, hold item numbers only.) Slots 0, 1 and 7 are byte-identical copies on the disc
(``COPIES``): an edit is written to all three.

Format (verified on the disc, every entry round-trips): Shift-JIS, CR LF. An item is a "quoted string" or an
unquoted line (headers such as 新日本（蝶野・藤波）, なし = no answer: keys the code compares — kept as they are). In
a string, ↓ ends a page (the CR LF after it skipped). A page's trailing tags (every tag on the disc stands at its
page's end): （笑）（怒）（気） its expression, （藤波）（井上） the second president speaks it; any other （…） is skipped
by the game. <…> is yellow; ○ × △ □ button icons. A page without its tags is copied into a 0xC0 buffer: at most 191
bytes (tips 127), drawn line by line (CR LF), 3 lines (tips 2; one disc page has 4: as many as the disc's page has
are allowed). Text goes through 0x1B1410, which turns half-width letters, digits, space and + - * / , . ' : ; ( )
into full-width glyphs itself; any other ASCII must be typed full-width.

Editable here: a page's words (its line breaks as '\\n'); its trailing tags, the quotes, the ↓ and the headers stay.
"""
import re

SLOTS = ('新日本', '新日本', 'ノア', '全日本', 'ゼロワン', 'WJ', 'パンクラス', 'フリー')
BRIEFING, VERDICT, MISSED, ADVICE, TIPS = 'briefing', 'verdict', 'missed', 'advice', 'tips'
FIRST = {BRIEFING: 2853, VERDICT: 2861, MISSED: 2869, ADVICE: 2877}
TIPS_ENTRY = 2901
KINDS = {**{FIRST[kind] + s: (kind, s) for kind in FIRST for s in range(8)}, TIPS_ENTRY: (TIPS, None)}
COPIES = tuple((FIRST[kind], FIRST[kind] + 1, FIRST[kind] + 7) for kind in FIRST)
SHOWN_SLOTS = (1, 2, 3, 4, 5, 6)        # (slot 0 and 7: slot 1's copies)
TITLES = {BRIEFING: 'Match Maker Briefing', VERDICT: 'Match Maker Verdict', MISSED: 'Match Maker Verdict (Goal Missed)',
          ADVICE: 'Match Maker Advice', TIPS: 'Match Maker Tips'}
PAGE_BYTES, TIP_BYTES = 191, 127
LINES, TIP_LINES = 3, 2
GAME_HALF = set('ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789 +-*/,.\':;()')
TAG = re.compile('（[^）]*）')
SUFFIX = re.compile('(?:[ 　]*（[^）]*）)+[ 　]*$')
PAGE_BREAK = re.compile('(↓(?:\r\n)?)')
EXPRESSIONS = {'（笑）': 'smiling', '（怒）': 'angry', '（気）': 'fired up'}
SPEAKERS = {'（藤波）': '藤波', '（井上）': '井上'}


def parts(text):
    """[(kind, text)] in file order — 'raw' (outside quotes, the quotes included) or 'string' (a string's
    contents); joined they give the file back."""
    out, at = [], 0
    for match in re.finditer('"([^"]*)"', text):
        out.append(('raw', text[at:match.start() + 1]))
        out.append(('string', match.group(1)))
        at = match.end() - 1
    out.append(('raw', text[at:]))
    return out


def pages(string):
    """[(page text, separator)] of a string: joined they give it back."""
    pieces = PAGE_BREAK.split(string)
    return [(pieces[i], pieces[i + 1] if i + 1 < len(pieces) else '') for i in range(0, len(pieces), 2)]


def split(body):
    """(words, trailing tags) of a page as stored."""
    match = SUFFIX.search(body)
    return (body[:match.start()], match.group()) if match else (body, '')


def entry_pages(data):
    """[(item, page in its item, page as stored)] of every page of every string of an entry, in file order."""
    out, item = [], 0
    for kind, value in parts(bytes(data).decode('cp932')):
        if kind != 'string':
            continue
        for page, (body, _) in enumerate(pages(value)):
            out.append((item, page, body))
        item += 1
    return out


def words(data, index):
    """Page ``index`` (in file order) of an entry: its words, line breaks as '\\n' (its tags not included)."""
    return split(entry_pages(data)[index][2])[0].replace('\r\n', '\n')


def tags(data, index):
    """Page ``index``'s trailing tags as stored (spaces included)."""
    return split(entry_pages(data)[index][2])[1]


def describe_tags(suffix):
    """'smiling · 藤波 speaks' for a page's tags (English, for its hover), or ''."""
    found = TAG.findall(suffix)
    bits = [EXPRESSIONS[t] for t in found if t in EXPRESSIONS] + [f'{SPEAKERS[t]} speaks' for t in found if t in SPEAKERS]
    return ' · '.join(bits)


def limits(entry):
    """(bytes a page holds, lines it shows) of an entry."""
    return (TIP_BYTES, TIP_LINES) if entry == TIPS_ENTRY else (PAGE_BYTES, LINES)


def problems(entry, text, original='', suffix=''):
    """Why ``text`` (a page's words, '\\n' lines) cannot be stored on page of ``entry`` (empty when it can);
    ``original``: the disc's words (as many lines as it has are allowed); ``suffix``: the page's tags."""
    out = []
    size_limit, lines = limits(entry)
    lines = max(lines, len(original.split('\n')) if original else 0)
    shown = text + TAG.sub('', suffix)
    try:
        size = len(shown.replace('\n', '\r\n').encode('cp932'))
    except UnicodeEncodeError:
        return ['it has a character the game cannot store']
    if size > size_limit:
        out.append(f'a page holds {size_limit} bytes; this one needs {size}')
    if len(text.split('\n')) > lines:
        out.append(f'a page shows {lines} lines; this one has {len(text.split(chr(10)))}')
    odd = sorted({c for c in text if c.isascii() and c not in GAME_HALF and c not in '\n<>'})
    if odd:
        out.append('type ' + ' '.join(odd) + ' full-width (the game draws only letters, digits and '
                                            '+ - * / , . \' : ; ( ) from half-width text)')
    if '"' in text or '↓' in text or '\r' in text:
        out.append('" and ↓ belong to the file\'s structure')
    if TAG.search(text):
        out.append('（…） marks a page\'s expression or speaker (the game skips it): use ( ) for words')
    if text.count('<') != text.count('>'):
        out.append('< > come in pairs (they mark the yellow text)')
    return out


def with_words(data, changes):
    """``data`` with ``changes`` ({page index in file order: words, '\\n' lines}) written in; each page's tags, the
    quotes, the ↓ and the headers kept."""
    text = bytes(data).decode('cp932')
    out, index = [], 0
    for kind, value in parts(text):
        if kind == 'string':
            new = []
            for body, separator in pages(value):
                if index in changes:
                    body = changes[index].replace('\r\n', '\n').replace('\n', '\r\n') + split(body)[1]
                new.append(body + separator)
                index += 1
            value = ''.join(new)
        out.append(value)
    if any(i >= index for i in changes):
        raise ValueError('No such Match Maker page.')
    return ''.join(out).encode('cp932')


def copies(entry):
    """The entries holding the same text as ``entry`` (itself included)."""
    return next((group for group in COPIES if entry in group), (entry,))


def groups():
    """[(kind, slot, title, entry)] of the dialogue as the Text page lists it: each kind's slots 1-6 (slots 0 and 7
    are slot 1's copies), then the tips."""
    out = [(kind, slot, f'{TITLES[kind]} · {SLOTS[slot]}', FIRST[kind] + slot) for kind in FIRST for slot in SHOWN_SLOTS]
    out.append((TIPS, None, TITLES[TIPS], TIPS_ENTRY))
    return out
