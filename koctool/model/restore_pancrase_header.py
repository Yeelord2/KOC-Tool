"""Use the actual height of Pancrase's four-show title texture.

The shared Match Maker header samples a 32-pixel row from a 256-pixel
texture. Pancrase's retained sheet (file3020) is only 128 pixels high.
Double its vertical UV coordinates, preserving the on-screen rectangle,
all original artwork and every other company's title coordinates.
"""
import hashlib
import struct
from koctool.model.edit_text_catalogue import executable_offset

START, SIZE = 0x1D0EE0, 0x110
ORIGINAL_SHA = '9ee66a3a0de52326e48d555ea8a0288e944f27be55a33ac722dd537442c38246'
# f14 is already 1.0 at 0x1D0F3C; replace only its redundant second load.
# The divisions move into branch delay slots and execute for every company.
# The additions execute only for company 6, scaling V by 256/128.
PATCHES = {
    0x1D0F90: (0x3C013F80, 0x24020006),  # li v0,6
    0x1D0F94: (0x44817000, 0x02221026),  # xor v0,s1,v0
    0x1D0FB4: (0x00000000, 0x14400002),  # bne v0,zero,0x1D0FC0
    0x1D0FB8: (0x00000000, 0x46016B43),  # div.s f13,f13,f1 (delay)
    0x1D0FBC: (0x46016B43, 0x460D6B40),  # add.s f13,f13,f13
    0x1D0FD8: (0x00000000, 0x14400002),  # bne v0,zero,0x1D0FE4
    0x1D0FDC: (0x00000000, 0x46017BC3),  # div.s f15,f15,f1 (delay)
    0x1D0FE0: (0x46017BC3, 0x460F7BC0),  # add.s f15,f15,f15
}


def enabled(executable):
    start = executable_offset(executable, START, SIZE)
    raw = bytearray(executable[start:start+SIZE])
    states = set()
    for address, (old, new) in PATCHES.items():
        offset = address-START
        word = struct.unpack_from('<I', raw, offset)[0]
        if word not in (old, new):
            raise ValueError('The Pancrase event-header drawing code has a custom modification.')
        states.add(word == new)
        struct.pack_into('<I', raw, offset, old)
    if len(states) != 1 or hashlib.sha256(raw).hexdigest() != ORIGINAL_SHA:
        raise ValueError('The Pancrase event-header drawing code is not recognized.')
    return states.pop()


def set_enabled(executable, value):
    if type(value) is not bool:raise ValueError('Invalid Pancrase header setting.')
    enabled(executable)
    output = bytearray(executable)
    for address, pair in PATCHES.items():
        struct.pack_into('<I', output, executable_offset(executable,address,4), pair[int(value)])
    return bytes(output)
