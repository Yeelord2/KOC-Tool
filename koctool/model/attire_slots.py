"""KOC II project-only extra references. Never widen the game's four-entry array.

The tool uses the last 16 zero bytes of a regular descriptor. Before writing
an ISO, remove that metadata and its records, remap the native references,
and move the extra payloads to the executable.
"""
import struct

TAG = b'K8AT'
MAX = 8


def count(d):
    if d[48:52] != TAG:
        return d[10]
    if d[10] != 4 or not 1 <= d[52] <= 4 or any(d[53:56]) or any(d[56+2*d[52]:64]):
        raise ValueError('Invalid extended attire descriptor.')
    return 4 + d[52]


def offset(slot):
    """Byte position of a zero-based slot in a project descriptor."""
    if not 0 <= slot < MAX:
        raise ValueError('Choose an attire between 1 and 8.')
    return 2 + slot*2 if slot < 4 else 56 + (slot-4)*2


def refs(d):
    return tuple(struct.unpack_from('<H', d, offset(i))[0] for i in range(count(d)))


def append_ref(d, slot, index):
    if slot < 4:
        d[10] = d[14] = slot+1
    else:
        if slot >= MAX:
            raise ValueError('This wrestler already has eight attires.')
        if slot == 4 and any(d[48:64]):
            raise ValueError('The extra attire area of this wrestler is already in use.')
        d[48:52] = TAG
        d[52] = slot-3
    struct.pack_into('<H', d, offset(slot), index)


def extensions(data):
    """Map extra record indices to (wrestler, 1-based slot). Reject aliases."""
    n, total = struct.unpack_from('<II', data)
    start = 16 + n*64
    if start > len(data) or TAG not in bytes(data[16:start]):
        return {}
    from koctool.model.wrestler_additions import is_created_slot, split
    ds, rs = split(data)
    occupied = {i for d in ds for i in refs(d)[:4]}
    extra = {}
    for wid,d in enumerate(ds):
        if count(d) <= 4:
            continue
        if is_created_slot(d,rs):
            raise ValueError('Extended attires cannot use a memory-card wrestler.')
        for slot,idx in enumerate(refs(d)[4:],5):
            if idx >= total or idx in occupied or idx in extra:
                raise ValueError('An extended attire has an invalid or shared record.')
            r = rs[idx]
            if (struct.unpack_from('<H',r)[0] != wid or r[2]&3 != (slot-1)&3
                    or r[3] in (1,3,5)):
                raise ValueError(f'Wrestler {wid:04X} has an invalid attire {slot}.')
            extra[idx] = wid,slot
    return extra


def native_roster(data):
    from koctool.model.wrestler_additions import split, join
    extra = extensions(data)
    if not extra:
        return data, {}
    ds,rs = split(data)
    keep = [i for i in range(len(rs)) if i not in extra]
    remap = {i:k for k,i in enumerate(keep)}
    bank = {}
    for wid,desc in enumerate(ds):
        d = bytearray(desc)
        indices = refs(d)
        if len(indices) > 4:
            bank[wid] = tuple(rs[i] for i in indices[4:])
            d[48:64] = bytes(16)
        for slot,index in enumerate(indices[:4]):
            struct.pack_into('<H', d, offset(slot), remap[index])
        ds[wid] = bytes(d)
    return join(data,ds,[rs[i] for i in keep]), bank
