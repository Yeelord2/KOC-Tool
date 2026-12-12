"""KOC II: whether the game's Move Edit (技装備エディット) offers a move (the user, 2026-10-22: "Show all the hidden moves
in the move lists and have the availability flag and the ability to make them available").

File 2009 (KC2FIRE.000 entry 2008, loaded by EE 119028; no other copy on the disc) is the Move Edit lists: 85 groups
(<HHI> attr, count, first row at 16 + 8g), then 3,022 rows of 12 bytes from 16 + 8 × groups, then the name pool. A
row: <IH> name offset, move ID; +6 Spirit (魂) only; +9/+10 clutch dependency; +11 unlock gate. The list filter EE
164B80 hides a row when unlock(row[+11]) is false (EE 116910: the byte flag at 0x3EF1E8 + id; 0 and 1 are set at
boot by 116690), or the slot is not a Spirit slot and row[+6] is set, or 1643C0 reports its clutch unmet. On the disc
+11 is 0 on 3,005 rows and 2 on 17 (Hidden: nothing sets flag 2 — タイガー’８５, サイクロンホイップ～ヘッドシザース攻防,
羽交い締め, the apron ring-ins, four entrance look-arounds, three unnamed rows). Game Text › Moves' Move Names rows are
TextRef('move', 2009, record), record the global row index. One byte: unlock IDs 0-255 only.
"""
import struct

from koctool.model.edit_text_catalogue import TextRef

FILE = 2009             # (EditText.read's number: entry 2008)
KIND = 'move_availability'
GATE, SPIRIT = 11, 6
HIDDEN = 2


def ref(record):
    """The availability ref of Move Edit row ``record`` (the ``index`` of its 'move' name ref)."""
    return TextRef(KIND, FILE, record)


def of(name_ref):
    """The availability ref of a Move Names row's name ref (TextRef('move', 2009, record)), else None."""
    return ref(name_ref.index) if name_ref is not None and name_ref.kind == 'move' and name_ref.file == FILE else None


def _row(data, record):
    groups, total, pool = struct.unpack_from('<3I', data)
    start = 16 + groups * 8
    if not 0 <= record < total or start + total * 12 > len(data) - pool:
        raise ValueError('Unknown Move Edit row.')
    return start + record * 12


def read_field(catalogue, ref):
    data = catalogue.source.read(ref.file)
    return data[_row(data, ref.index) + GATE]


def write_field(catalogue, ref, value, data):
    from koctool.model.availability_values import valid_flag
    if ref.file != FILE:
        raise ValueError('Move availability belongs to the Move Edit lists.')
    if not valid_flag(catalogue.assets.profile, value, size=1, existing=(catalogue.read(ref), catalogue.default(ref))):
        raise ValueError('Choose Available, Hidden or Unlockable with one of the game’s unlock values.')
    out = bytearray(data)
    out[_row(out, ref.index) + GATE] = value
    return bytes(out)


def spirit_only(data, record):
    """Offered only in a Spirit (魂) slot (buttons 6, 7, 14, 15, 22, 23)."""
    return bool(data[_row(data, record) + SPIRIT])


def state(flag):
    """1 available, 0 hidden, -1 a game unlock (as the Edit Mode part lists count them)."""
    from koctool.model.part_availability import state as part_state
    return part_state(1, flag, True)


def gates(data):
    """{record: gate} of every row the game's Move Edit gates (not 0)."""
    groups, total, _ = struct.unpack_from('<3I', data)
    start = 16 + groups * 8
    return {r: data[start + r * 12 + GATE] for r in range(total) if data[start + r * 12 + GATE]}
