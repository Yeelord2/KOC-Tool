# Validated format handling adapted from the local v2 reference.
"""Red/Green palette-only GS uploads, with the native CLUT order preserved."""
import struct
from PIL import Image

def parse_palette(data):
    if len(data)<1040:
        raise ValueError('A palette upload needs its 16-byte header and 256 colours.')
    b0,b1,b2,b3,base,count,mode,image_base,w,h=struct.unpack_from('<4B6H',data)
    if not (b0&15==1 and 1<=b0>>4<=10 and 1<=b1&15<=10 and b2==0 and b3 in (0,128)
            and count==16 and mode==16 and image_base==w==h==0 and not any(data[1040:])):
        raise ValueError('Not a validated Red/Green palette-only upload.')
    # GS palette index bits 3 and 4 are exchanged within each 32-colour block.
    order=[(i&~24)|((i&8)<<1)|((i&16)>>1) for i in range(256)]
    colours=[tuple(data[16+j*4:20+j*4]) for j in order]
    return dict(palette=colours,palette_base=base,order=order)

def palette_picture(data):
    parsed=parse_palette(data)
    image=Image.new('RGBA',(16,16));image.putdata(parsed['palette'])
    return dict(pil_image=image,palette=parsed['palette'],ps2_alpha=True,
                palette_base=parsed['palette_base'],palette_only=True, width=16, height=16,
                color_count=256, storage_mode='Palette upload', image_size=0, clut_size=1024)

def replace_palette(data,colours):
    parsed=parse_palette(data)
    if len(colours)!=256: raise ValueError('Provide exactly 256 RGBA colours.')
    result=bytearray(data)
    for colour,index in zip(colours,parsed['order']):
        if len(colour)!=4 or any(not 0<=c<=255 for c in colour):
            raise ValueError('Palette colours must be four bytes.')
        result[16+index*4:20+index*4]=bytes(colour)
    return bytes(result)
