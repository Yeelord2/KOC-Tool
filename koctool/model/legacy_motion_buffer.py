"""Relocate both Red/Green animation buffers into the shared runtime segment.

The two decode entry points compute actor * 0x8000 + bank base in retail.
Changing the stride to 0x20000 and separating the bank bases by 0x10000
provides two independent 64 KiB buffers per actor. Eight pairs are reserved;
the original actor-state structures and pointers stored in them stay in place.
The created-slot extension owns the segment and both heap boundaries, so slot
expansion and animation expansion can be installed in either order.
"""
import struct
from koctool.model.edit_text_catalogue import executable_offset

STOCK=0x4000
EXPANDED=0x10000
ACTORS=8
SPECS={
    'SLPM_651.76':(0x10E760,0x10E76C,0x10E770,0x10E7F8,0x10E7FC,0x10E800,0x448A30),
    'SLPM_652.06':(0x10EBF8,0x10EC04,0x10EC08,0x10EC90,0x10EC94,0x10EC98,0x46D2B0),
}

def words(profile,base=None):
    a,b,c,d,e,f,stock=SPECS[profile]
    base=stock if base is None else base;second=base+(STOCK if base==stock else EXPANDED)
    stride=15 if base==stock else 17
    return {a:0x00119800|(stride<<6),b:0x3C010000|((base+0x8000)>>16),c:0x24210000|(base&65535),
        d:0x00108800|(stride<<6),e:0x3C010000|((second+0x8000)>>16),f:0x24210000|(second&65535)}

def capacity(exe,profile):
    if profile=='SLPM_656.02':return EXPANDED
    if profile not in SPECS:raise ValueError('Unsupported animation-buffer executable.')
    from koctool.model.legacy_created_capacity import runtime_info
    _,expanded=runtime_info(exe,profile)
    if not expanded:
        for address,expected in words(profile).items():
            if struct.unpack_from('<I',exe,executable_offset(exe,address,4))[0]!=expected:
                raise ValueError('The native animation buffers were modified by an unrecognized patch.')
    return EXPANDED if expanded else STOCK

def install(exe,profile):
    from koctool.model.legacy_created_capacity import capacity as slots,install as install_runtime
    if capacity(exe,profile)==EXPANDED:return exe
    return install_runtime(exe,slots(exe,profile),profile,animation_buffer=True)
