"""Red/Green's aligned pointer tables of inner Spike motion streams.

Red EE 111878 resolves (bundle, clip); 1193B8/119400 register 67 consecutive
archive entries from 044A. Green uses the same layout from 05C6. These are
KOC1DATA/KOC2DATA files, not the ADPCM sounds in the ACTU archive.
"""
import struct
from koctool.codecs.motion import parse_motion,rotation_tracks


def split(data):
    if len(data)<12:raise ValueError('Truncated motion bundle.')
    alignment,count=struct.unpack_from('<2I',data)
    if alignment not in (4,8,16) or not 0<count<=65535:
        raise ValueError('Unsupported motion-bundle header.')
    table_end=8+count*4;base=(table_end+alignment-1)&-alignment
    if base>=len(data):raise ValueError('Truncated motion-bundle pointer table.')
    offsets=struct.unpack_from('<'+str(count)+'I',data,8)
    if offsets[0]!=0 or any(a>=b for a,b in zip(offsets,offsets[1:])) or base+offsets[-1]>=len(data):
        raise ValueError('Invalid motion-bundle offsets.')
    ends=(*offsets[1:],len(data)-base)
    return tuple(bytes(data[base+a:base+b]) for a,b in zip(offsets,ends))


def append(data,clips,*,capacity=0x4000):
    """Keep every existing clip byte-for-byte; new clip IDs go at the end."""
    if capacity not in (0x4000,0x10000):raise ValueError("Unsupported native animation-buffer capacity.")
    original=split(data);clips=tuple(clips)
    if not clips:return bytes(data)
    alignment=struct.unpack_from('<I',data)[0]
    if alignment!=4:raise ValueError('Only verified four-byte motion bundles can be extended.')
    for clip in clips:
        motion=parse_motion(clip,legacy=True);rotation_tracks(motion,legacy=True)
        if len(motion.decoded)>capacity:raise ValueError(f'The motion exceeds the legacy {capacity//1024} KB actor buffer.')
    payloads=tuple(c+bytes(-len(c)%alignment) for c in (*original,*clips))
    if len(payloads)>65535:raise ValueError('The motion bundle has reached its clip-ID limit.')
    offsets=[];offset=0
    for clip in payloads:offsets.append(offset);offset+=len(clip)
    result=struct.pack('<2I',alignment,len(payloads))+struct.pack('<'+str(len(offsets))+'I',*offsets)+b''.join(payloads)
    if split(result)[:len(original)]!=original:
        raise ValueError('Motion-bundle extension changed an existing clip.')
    return result
