# Validated format handling adapted from the local v2 reference.
"""22-slot texture displacement maps: body slots 0..15 and outfit slots 16..21."""
import struct

def parse_part_map(data):
    if len(data) != 44:
        raise ValueError('Expected a 22-slot map (44 bytes).')
    values=struct.unpack('<22H',data)
    active=[v for v in values if v!=0xFFFF]
    if not any(v==0xFFFF for v in values) or any(v%4 or v>4096 for v in active):
        raise ValueError('Not a supported model companion map.')
    return values
