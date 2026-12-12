"""Reviewed KOC II catalogue restorations, independent of labels and head order."""
from functools import lru_cache
from pathlib import Path
import json
import struct
from koctool.model.edit_text import parse_catalog
from koctool.model.head_order import identities


@lru_cache(maxsize=1)
def manifest():
    return json.loads(Path(__file__).with_name('restoration_catalogue.json').read_text(encoding='utf-8'))


def targets(data, key):
    spec = manifest()
    if key not in spec['groups']:raise ValueError('Unknown Edit Mode restoration.')
    groups = parse_catalog(data)
    if {c:len(rows) for c,rows in groups.items()} != spec['counts']:
        raise ValueError('The Edit Mode catalogue layout is not recognized.')
    lookup = {int(cat):dict(zip(identities(rows), rows)) for cat,rows in groups.items()}
    result = []
    for cat,source,occurrence,original_mask,enabled_mask,original_flag in spec['groups'][key]:
        row = lookup[cat].get((source,occurrence))
        if row is None:raise ValueError('A restoration item has a different source identity.')
        p = row['offset']
        mask = struct.unpack_from('<H',data,p+8)[0]
        flag = struct.unpack_from('<H',data,p+26)[0]
        if mask not in (original_mask,enabled_mask) or flag not in (original_flag,0):
            raise ValueError('A restoration item has custom availability settings.')
        result.append((p,original_mask,enabled_mask,original_flag,mask,flag))
    return result


def state(data, key):
    flags = []
    for _,old,new,old_flag,mask,flag in targets(data,key):
        if old != new:flags.append(mask == new)
        if old_flag != 0:flags.append(flag == 0)
    return 1 if all(flags) else 0 if not any(flags) else -1


def set_enabled(data, key, value):
    """Preserve sources, links, colours, names and all unapproved selector rows."""
    if type(value) is not bool:raise ValueError('Invalid Edit Mode restoration setting.')
    rows = targets(data,key)  # Validate the complete group before writing.
    result = bytearray(data)
    for p,old,new,old_flag,_,_ in rows:
        struct.pack_into('<H',result,p+8,new if value else old)
        struct.pack_into('<H',result,p+26,0 if value else old_flag)
    return bytes(result)
