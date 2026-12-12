"""Reversible native KOC II Face-category visibility and head availability."""
import struct
from koctool.model.edit_text import parse_catalog
from koctool.model.edit_text_catalogue import executable_offset

PROFILE = 'SLPM_656.02'
BRANCH_ADDRESS = 0x157780
MYSTERY_SOURCES = frozenset((41,407,42,43,44,46,47,48,66,45,343,341,313))


def mystery_rows(data):
    categories = parse_catalog(data)
    result = []
    for cat in (0,15):
        rows = [r for r in categories[str(cat)] if r['source'] in MYSTERY_SOURCES]
        if len(rows) != 13 or {r['source'] for r in rows} != MYSTERY_SOURCES:
            raise ValueError('The KOC II catalogue does not contain the expected Mystery faces.')
        result.extend(rows)
    return result


def enabled(executable, data):
    offset = executable_offset(executable, BRANCH_ADDRESS, 4)
    return (struct.unpack_from('<I', executable, offset)[0] == 0 and
            all(struct.unpack_from('<H', data, r['offset']+8)[0] == 0x0fff and
                struct.unpack_from('<H', data, r['offset']+26)[0] == 0
                for r in mystery_rows(data)))


def original_enabled(assets):
    from koctool.archive.file_types import decoded_entry
    return enabled(getattr(assets, 'original_executable', assets.executable),
                   decoded_entry(assets.text.original_document, assets.text.number-1))


def set_enabled(executable, data, value):
    """Patch only the known branch and the 26 faces' mask/availability fields.

    Physical IDs survive names, category changes and catalogue reordering.
    Both native and already-enabled inputs are supported. Unknown code/fields
    fail before either replacement is installed.
    """
    if type(value) is not bool:
        raise ValueError('Invalid Face category setting.')
    offset = executable_offset(executable, BRANCH_ADDRESS-4, 20)
    words = struct.unpack_from('<5I', executable, offset)
    if (words[0] != 0x24020005 or words[1] not in (0x1222001f,0) or
            words[2:] != (0x0260102d,0x1000001c,0x24130001)):
        raise ValueError('The KOC II category check is not recognized; no changes were applied.')
    catalogue = bytearray(data)
    for row in mystery_rows(data):
        p = row['offset']
        mask, flag = struct.unpack_from('<H', data, p+8)[0], struct.unpack_from('<H', data, p+26)[0]
        if mask not in (0,0x0fff) or flag not in (0,2):
            raise ValueError('A Mystery face has custom availability settings; no changes were applied.')
        struct.pack_into('<H', catalogue, p+8, 0x0fff if value else 0)
        struct.pack_into('<H', catalogue, p+26, 0 if value else 2)
    code = bytearray(executable)
    struct.pack_into('<I', code, offset+4, 0 if value else 0x1222001f)
    return bytes(code), bytes(catalogue)


def category_open(executable):
    offset = executable_offset(executable, BRANCH_ADDRESS, 4)
    return struct.unpack_from('<I', executable, offset)[0] == 0


def open_category(executable):
    """Remove the category gate without changing any individual head record."""
    offset = executable_offset(executable, BRANCH_ADDRESS-4, 20)
    words = struct.unpack_from('<5I', executable, offset)
    if (words[0] != 0x24020005 or words[1] not in (0x1222001f, 0) or
            words[2:] != (0x0260102d, 0x1000001c, 0x24130001)):
        raise ValueError('The KOC II category check is not recognized; no changes were applied.')
    code = bytearray(executable)
    struct.pack_into('<I', code, offset+4, 0)
    return bytes(code)
