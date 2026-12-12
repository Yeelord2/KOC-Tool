"""KOC II's Dojo (道場): its trainers' dialogue, line by line (the user, 2026-10-22: "Dialogue, maybe include in the text
page"), and its courses.

Dialogue: KC2FIRE.000 entry 1455 (0-based; the tool's file1456, "Training dialogue"), 1,495 records of 0x58 bytes,
read in order by the Dojo screen (0x17AD90):
  +0x00  84 bytes  one line, NUL-padded Shift-JIS (empty in marker records)
  +0x54  u16       1 = a line, 0x63 = end of a page (waits for a button), 0x270F = end of a section
  +0x56  u16       speaker: 0 = 山本 小鉄 (Kotetsu Yamamoto), 1 = 星野 勘太郎 (Kantaro Hoshino, the weapons lessons)
A page is up to three line records then a marker record; the screen counts records, so records never move: an edit
fills a line record in place (a line left empty is skipped). Each line is cut on the two-byte grid (0x191290):
「…」 is drawn yellow (brackets included), ○ △ □ × Ｒ１ Ｒ２ Ｌ１ Ｌ２ as button icons — so every character is
stored FULL-WIDTH (a half-width byte would shift every token after it): at most 82 bytes (41 characters) a line.

Courses (EE 0x3A8D58, u16 lesson counts, 12 courses, 84 lessons): 13 11 12 7 3 8 7 5 3 13 1 1; cleared lessons are
save data. Clearing course 10 runs 0x17AC80: unlock flags 13 (Kotetsu Yamamoto, wrestler 45) and 71 (his shop row)
and the referee option (0x18, 9): the route needs no data of its own.
"""
import struct

ENTRY = 1455
RECORD, TEXT = 0x58, 0x54
LINE, PAGE_END, SECTION_END = 1, 0x63, 0x270F
SPEAKERS = {0: '山本 小鉄', 1: '星野 勘太郎'}
MAX_BYTES = 82
LESSONS_AT = 0x3A8D58
COURSES = 12


def records(data):
    """[(text, marker, speaker)] of the entry."""
    data = bytes(data)
    if len(data) % RECORD:
        raise ValueError('The Dojo dialogue is not a whole number of records.')
    out = []
    for i in range(len(data) // RECORD):
        record = data[i * RECORD:(i + 1) * RECORD]
        marker, speaker = struct.unpack_from('<HH', record, TEXT)
        out.append((record[:TEXT].split(b'\0')[0].decode('cp932', 'backslashreplace'), marker, speaker))
    return out


def lines(data):
    """[(record, text, speaker, section, page, line)] of every line record, in screen order (section / page / line
    counted from 1)."""
    out, section, page, line = [], 1, 1, 0
    for index, (text, marker, speaker) in enumerate(records(data)):
        if marker == LINE:
            line += 1
            out.append((index, text, speaker, section, page, line))
        elif marker == SECTION_END:
            section, page, line = section + 1, 1, 0
        else:
            page, line = page + 1, 0
    return out


def line_text(data, index):
    """Record ``index``'s line."""
    record = bytes(data)[index * RECORD:(index + 1) * RECORD]
    if len(record) < RECORD:
        raise ValueError('No such Dojo record.')
    return record[:TEXT].split(b'\0')[0].decode('cp932', 'backslashreplace')


def problem(text):
    """Why ``text`` cannot be a Dojo line ('' when it can)."""
    try:
        raw = text.encode('cp932')
    except UnicodeEncodeError:
        return 'It has a character the game cannot store.'
    if any(len(c.encode('cp932')) != 2 for c in text):
        return ('Dojo lines are drawn on a two-byte grid: every character full-width (Full, F8, or To full width).')
    if '\n' in text or '\r' in text:
        return 'A Dojo record holds one line.'
    if len(raw) > MAX_BYTES:
        return f'A Dojo line holds {MAX_BYTES // 2} characters; this one has {len(raw) // 2}.'
    if text.count('「') != text.count('」'):
        return '「 」 come in pairs (they mark the yellow text).'
    return ''


def with_lines(data, changes):
    """``data`` with ``changes`` ({record index: text}) written into their line records, in place."""
    out = bytearray(data)
    for index, text in changes.items():
        if not 0 <= index < len(out) // RECORD or struct.unpack_from('<H', out, index * RECORD + TEXT)[0] != LINE:
            raise ValueError(f'Dojo record {index} is a page marker, not a line.')
        message = problem(text)
        if message:
            raise ValueError(message)
        out[index * RECORD:index * RECORD + TEXT] = text.encode('cp932').ljust(TEXT, b'\0')
    return bytes(out)


def lesson_counts(exe):
    """The 12 courses' lesson counts (EE 0x3A8D58)."""
    from koctool.model.edit_text_catalogue import executable_offset
    p = executable_offset(exe, LESSONS_AT, 2 * COURSES)
    return struct.unpack_from(f'<{COURSES}H', exe, p)
