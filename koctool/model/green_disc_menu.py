"""Hide Green's redundant Disc Change item when global unlock 0040 is forced.

The count at 28E3C0 controls cursor wrapping and menu animation loops, but
shortening it leaves the last sprites visible. Sprite +BC is a dirty flag;
the renderer at 1259AC/125A00 checks +8C for actual visibility. Replace the
combined-disc overlay with an explicit hide of both Disc Change sprites.
Only known native/installed bytes are accepted; all changes are reversible.
"""
import struct
from koctool.model.edit_text_catalogue import executable_offset

OVERLAY=0x129BFC
OVERLAY_NATIVE=bytes.fromhex('4900401068e3c5272000648e80af828f0a0006240800838c801002000000728c')
# Earlier builds only skipped the overlay, leaving cached sprites visible.
OVERLAY_LEGACY=struct.pack('<I',0x10000049)+OVERLAY_NATIVE[4:]
OVERLAY_HIDDEN=struct.pack('<8I',
    0x8E620020,  # lw v0, 0x20(s3): menu resource
    0x8C420008,  # lw v0, 8(v0): object table
    0x8C420000,  # lw v0, 0(v0): label object
    0x8C420070,  # lw v0, 0x70(v0): sprite array
    0xAC40133C,  # sw zero, 0x12B0+0x8C(v0): highlighted Disc Change
    0xAC40097C,  # sw zero, 0x08F0+0x8C(v0): normal Disc Change
    0x10000043,  # b 0x129D24: skip the old overlay
    0x00000000)  # nop (branch delay slot)
PATCHES=((0x28E3C0,b'\x0b',b'\x0a'),
         (OVERLAY,OVERLAY_NATIVE,OVERLAY_HIDDEN))


def configure(executable,enabled):
    out=bytearray(executable)
    for address,native,hidden in PATCHES:
        p=executable_offset(executable,address,len(native))
        accepted=(native,hidden,OVERLAY_LEGACY) if address==OVERLAY else (native,hidden)
        if executable[p:p+len(native)] not in accepted:
            raise ValueError('Green Mode Select has an unrecognized modification.')
        out[p:p+len(native)]=hidden if enabled else native
    return bytes(out)
