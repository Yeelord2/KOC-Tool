"""Set only Pancrase/WAR ring availability to 00 for new and loaded saves."""
import struct
from koctool.model.edit_text_catalogue import executable_offset

# Native GP is 0x3EAA70; GP - 0x1012 is the availability array, 0x3E9A5E.
# The four-instruction getter clears exactly its +0x56 and +0x59 bytes before
# returning the same pointer. The second store occupies the JR delay slot.
GETTER = 0x101220
ORIGINAL = (0x3C02003F,0x03E00008,0x24429A5E,0x00000000)
ENABLED = (0x2782EFEE,0xA0400056,0x03E00008,0xA0400059)
DEFAULTS = ((0x101280,0xA3A40056,0xA3A00056),
            (0x101288,0xA3A40059,0xA3A00059))


def native_state(executable):
    offset = executable_offset(executable,GETTER,16)
    words = struct.unpack_from('<4I',executable,offset)
    if words not in (ORIGINAL,ENABLED):raise ValueError('The ring-availability routine is not recognized.')
    # Validate the ELF GP used by this fixed profile before installing GP-relative code.
    start = struct.unpack_from('<I',executable,32)[0]
    stride,count = struct.unpack_from('<HH',executable,46)
    gp = None
    for i in range(count):
        _,kind,_,_,pos,size = struct.unpack_from('<6I',executable,start+i*stride)
        if kind == 0x70000006 and size == 24:gp = struct.unpack_from('<I',executable,pos+20)[0]
    if gp != 0x3EAA70:raise ValueError('The executable global-pointer layout is not recognized.')
    flags = [words == ENABLED]
    for address,old,new in DEFAULTS:
        word = struct.unpack_from('<I',executable,executable_offset(executable,address,4))[0]
        if word not in (old,new):raise ValueError('A ring default has a custom availability instruction.')
        flags.append(word == new)
    return 1 if all(flags) else 0 if not any(flags) else -1


def state(executable):
    native=native_state(executable)
    from koctool.model.arena_availability import overrides
    choices=overrides(executable)
    values=[(native if choices[i]==255 else int(choices[i]==0)) for i in (9+13,9+16)]
    return 1 if all(v==1 for v in values) else 0 if all(v==0 for v in values) else -1


def set_enabled(executable, value):
    if type(value) is not bool:raise ValueError('Invalid ring restoration setting.')
    native_state(executable)
    result = bytearray(executable)
    struct.pack_into('<4I',result,executable_offset(executable,GETTER,16),*(ENABLED if value else ORIGINAL))
    for address,old,new in DEFAULTS:
        struct.pack_into('<I',result,executable_offset(executable,address,4),new if value else old)
    from koctool.model.arena_availability import overrides,store_overrides
    values=bytearray(overrides(executable));values[9+13]=values[9+16]=255
    return store_overrides(bytes(result),values)
