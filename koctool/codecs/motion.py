# Validated format handling adapted from the local v2 reference.
"""KOC movement streams: inner Spike compression and frame-indexed XYZ keys.

Translation keys and packed Euler tracks follow the native KOC2 decoder at
EE 290EE8 / 291158. The original payload remains unchanged on round trip.
"""
from dataclasses import dataclass
import struct
import numpy as np
from koctool.codecs.LZSS import inspect_comp,decompress_comp,compress_bytes

@dataclass
class Motion:
    last_frame: int
    footer_count: int
    secondary_offset: int
    frames: object
    values: object
    decoded: bytes
    track_end: int

    def at(self,frame):
        return np.array([np.interp(frame,self.frames,self.values[:,i]) for i in range(3)])

def parse_decoded(data, *, legacy=False):
    if len(data)<36: raise ValueError('Motion header is truncated.')
    last,footer_count,secondary,reserved,count=struct.unpack_from('<5I',data)
    # Legacy exports can leave a tool pointer in +4 when no event table exists.
    # It is not a footer count in that case (Red native playback 10E740).
    if legacy and not secondary:footer_count=0
    end=20+count*16
    if not 0<last<=100000 or footer_count>65535 or (reserved and not legacy) or not 1<=count<=last+1 or end>len(data):
        raise ValueError('Unsupported motion header or XYZ key count.')
    if secondary and not end<=secondary<=len(data): raise ValueError('Motion secondary offset exceeds its payload.')
    if footer_count and (not secondary or secondary+footer_count*4!=len(data)):
        raise ValueError('Motion footer table length does not match its header.')
    records=np.frombuffer(data,dtype=np.dtype([('frame','<u4'),('xyz','<f4',(3,))]),count=count,offset=20)
    frames=records['frame'].copy(); values=records['xyz'].copy()
    if frames[0]!=0 or frames[-1]>last or np.any(frames[1:]<=frames[:-1]) or not np.isfinite(values).all() or np.max(np.abs(values))>100000:
        raise ValueError('Invalid motion frame sequence or coordinates.')
    return Motion(last,footer_count,secondary,frames,values,bytes(data),end)

def parse_motion(data, *, legacy=False):
    size,end=inspect_comp(data)
    if (end!=len(data) and not (legacy and 0<=len(data)-end<=3 and not any(data[end:]))) or size>64*1024*1024:
        raise ValueError('Expected one complete inner Spike motion stream.')
    return parse_decoded(decompress_comp(data),legacy=legacy)

def encode_motion(data):
    parse_decoded(data)
    result=compress_bytes(data,0)
    if parse_motion(result).decoded!=data: raise ValueError('Motion compression verification failed.')
    return result


@dataclass(frozen=True)
class RotationTrack:
    frames: object
    angles: object

    def at(self, frame):
        """Stateless shortest-arc sampling; native playback also caches an interval."""
        if frame<=self.frames[0]:return self.angles[0].copy()
        # Retail streams contain duplicate and out-of-order keys. Preserve
        # their order. A stateless preview searches from the beginning;
        # native cached playback can choose another overlapping interval.
        i=next((n for n in range(len(self.frames)-1)
                if self.frames[n]<=frame<=self.frames[n+1]
                and self.frames[n]<self.frames[n+1]),None)
        if i is None:return self.angles[-1].copy()
        t=(frame-self.frames[i])/(self.frames[i+1]-self.frames[i])
        delta=self.angles[i+1]-self.angles[i]
        delta=np.where(delta < -np.pi,delta+2*np.pi,delta)
        delta=np.where(delta > np.pi,delta-2*np.pi,delta)
        return self.angles[i]+t*delta


def rotation_tracks(motion, *, legacy=False):
    """Two keys per 12-byte packet; the LAST track carries the high-word marker.

    Each key has four low bytes (frame, X, Y, Z) and four packed high
    nibbles. Frame is unsigned 12-bit; each angle uses sign-magnitude.
    The low byte of the track header is its key count. The next byte is
    a runtime cache, not another count. There is no separate end record.
    Results are memoised on the (never mutated) Motion object.
    """
    cache=motion.__dict__.setdefault('_rotation_tracks',{})
    legacy=bool(legacy)
    if legacy not in cache:cache[legacy]=_rotation_tracks(motion,legacy)
    return cache[legacy]


def _rotation_tracks(motion, legacy):
    data=motion.decoded;p=motion.track_end;tracks=[]
    limit=motion.secondary_offset or len(data)
    while len(tracks)<256 and p+4<=limit:
        header=struct.unpack_from('<I',data,p)[0];count=header&(65535 if legacy else 255)
        end=p+4+12*((count+1)//2)
        if not 1<=count or end>limit:raise ValueError('Truncated skeletal rotation track.')
        frames=[];angles=[]
        for i in range(count):
            pair=p+4+12*(i//2);nibbles=struct.unpack_from('<I',data,pair+8)[0]>>(16*(i%2))
            low=data[pair+4*(i%2):pair+4*(i%2)+4]
            frames.append(low[0]+((nibbles&15)<<8));xyz=[]
            for axis in range(3):
                high=(nibbles>>(4*(axis+1)))&15
                magnitude=low[axis+1]+((high&7)<<8)
                # Exact constants in the native conversion: 5.68888855, 180, pi.
                angle=magnitude/5.6888885498046875/180*3.141592502593994
                xyz.append(-angle if high&8 else angle)
            angles.append(xyz)
        f=np.asarray(frames,dtype='int32');a=np.asarray(angles,dtype='float64')
        if f[0]!=0 or np.any(f>motion.last_frame):
            raise ValueError('Invalid skeletal rotation key times.')
        tracks.append(RotationTrack(f,a));p=end
        if header>>16:return tuple(tracks)
    raise ValueError('Skeletal rotation tracks have no end marker.')


@dataclass(frozen=True)
class MotionConversion:
    tracks:int
    frames:int
    decoded_bytes:int
    changed_headers:int
    changed_events:int=0


@dataclass(frozen=True)
class MotionCompatibility:
    tracks:int
    frames:int
    decoded_bytes:int
    capacity:int
    issues:tuple

    @property
    def ready(self):return not self.issues


def conversion_compatibility(motion, *, source_legacy, target_legacy, tracks=None, target_capacity=None):
    """Report every known conversion barrier, including buffer/event overlap."""
    tracks=rotation_tracks(motion,legacy=source_legacy) if tracks is None else tracks
    capacity=(0x4000 if target_legacy else 0x10000) if target_capacity is None else target_capacity
    if capacity not in ((0x4000,0x10000) if target_legacy else (0x10000,)):
        raise ValueError('Unsupported native animation-buffer capacity.')
    issues=[]
    if len(motion.decoded)>capacity:
        issues.append(('buffer',f'The decoded motion needs {len(motion.decoded):,} bytes; the destination buffer holds {capacity:,} bytes.'))
    reserved=struct.unpack_from('<I',motion.decoded,12)[0]
    if not target_legacy and reserved:issues.append(('header',f'Unmapped legacy motion header at +000C: {reserved:08X}.'))
    if not target_legacy and (len(motion.frames)>255 or any(len(t.frames)>255 for t in tracks)):
        issues.append(('keys','KOC2 supports at most 255 keys per track.'))
    if source_legacy!=target_legacy:
        if len(tracks) not in (10,53):
            issues.append(('skeleton',f'This {len(tracks)}-track skeleton has no verified counterpart in the destination game.'))
        for i in range(motion.footer_count):
            frame,payload=struct.unpack_from('<HH',motion.decoded,motion.secondary_offset+4*i)
            kind=payload>>12 if source_legacy else frame>>12
            if kind not in ((2,8) if source_legacy else (1,2)):
                issue=('event',f'Unmapped {"legacy" if source_legacy else "KOC2"} animation event kind {kind:X}.')
                if issue not in issues:issues.append(issue)
            if source_legacy and frame>0xFFF:
                issue=('event_time',"Animation event exceeds KOC2's 12-bit time field.")
                if issue not in issues:issues.append(issue)
            if not source_legacy and payload>0xFFF:
                issue=('event_payload','Animation event payload exceeds the legacy 12-bit field.')
                if issue not in issues:issues.append(issue)
    if not source_legacy and target_legacy:
        masks={}
        for i in range(motion.footer_count):
            frame,payload=struct.unpack_from('<HH',motion.decoded,motion.secondary_offset+4*i)
            if frame>>12==2:masks.setdefault(frame&0xFFF,set()).add(payload)
        if any(len(values)>1 for values in masks.values()):
            issues.append(('event_mask','Simultaneous different contact masks need explicit combination for legacy playback.'))
    return MotionCompatibility(len(tracks),motion.last_frame,len(motion.decoded),capacity,tuple(issues))


def convert_motion(data, *, source_legacy, target_legacy, target_capacity=None):
    """Convert skeletal keys and verified animation events between families.

    Legacy pulse events use kind 2 in the payload; II uses frame kind 1
    (Red 1113CC, II 292CE8). Persistent contact masks use legacy payload
    kind 8 (111530/111548) and II frame kind 2 (292D18/114488/1E9AC8).
    Identical retail skeleton streams 1540/1546/154C/1556 and legacy bank
    1D verify matching mask values and activation/reset frames. Other kinds need
    semantic mapping and are rejected rather than silently changing gameplay.
    Playback metadata and native move instructions are separate dependencies.
    Unknown nonzero header fields are rejected on legacy-to-II conversion.
    Legacy defaults to the retail 16 KB limit. A caller staging the verified
    buffer relocation may request 64 KB; encoding alone does not patch the game.
    """
    motion=parse_motion(data,legacy=source_legacy)
    tracks=rotation_tracks(motion,legacy=source_legacy)
    compatibility=conversion_compatibility(motion,source_legacy=source_legacy,target_legacy=target_legacy,tracks=tracks,target_capacity=target_capacity)
    if not compatibility.ready:
        raise ValueError(' '.join(detail for _,detail in compatibility.issues))
    output=bytearray(motion.decoded);changed=0
    reserved=struct.unpack_from('<I',output,12)[0]
    if not target_legacy and reserved:
        raise ValueError(f'Unmapped legacy motion header at +000C: {reserved:08X}.')
    if not motion.secondary_offset and struct.unpack_from('<I',output,4)[0]:
        struct.pack_into('<I',output,4,0);changed+=1
    if not target_legacy and len(motion.frames)>255:raise ValueError('KOC2 supports at most 255 root translation keys.')
    p=motion.track_end
    for track in tracks:
        header=struct.unpack_from('<I',output,p)[0];count=len(track.frames)
        if not target_legacy and count>255:raise ValueError('KOC2 supports at most 255 keys per rotation track.')
        # II's second byte is the decoder's mutable search cache, whereas
        # legacy playback reads an unsigned 16-bit key count.
        normalized=(header&0xFFFF0000)|count
        if normalized!=header:struct.pack_into('<I',output,p,normalized);changed+=1
        p+=4+12*((count+1)//2)
    event_changes=0
    if source_legacy != target_legacy:
        for i in range(motion.footer_count):
            pos=motion.secondary_offset+4*i
            frame,payload=struct.unpack_from('<HH',output,pos)
            if source_legacy:
                kind=payload>>12
                if kind not in (2,8):
                    raise ValueError(f'Unmapped legacy animation event kind {kind:X} '
                                     f'at frame {frame} (payload {payload:04X}).')
                if frame>0xFFF:
                    raise ValueError(f"Animation event frame {frame} exceeds KOC2's 12-bit time field.")
                frame,payload=frame|({2:1,8:2}[kind]<<12),payload&0xFFF
            else:
                kind=frame>>12
                if kind not in (1,2):
                    raise ValueError(f'Unmapped KOC2 animation event kind {kind:X} '
                                     f'at frame {frame&0xFFF} (payload {payload:04X}).')
                if payload>0xFFF:
                    raise ValueError(f'Animation event payload {payload:04X} exceeds the legacy 12-bit field.')
                frame,payload=frame&0xFFF,payload|({1:2,2:8}[kind]<<12)
            struct.pack_into('<HH',output,pos,frame,payload);event_changes+=1
    # Red: 10E760/10E7F8 use actor*8000 and bases 448A30/44CA30.
    # Green: 10EBF8/10EC90, bases 46D2B0/4712B0. Each bank is 4000.
    # II: 291B9C/291BE8 allocate 10000 bytes for each alternating bank.
    capacity=compatibility.capacity
    if len(output)>capacity:raise ValueError(f'The decoded motion exceeds the destination buffer ({capacity} bytes).')
    encoded=compress_bytes(bytes(output),0)
    verify=parse_motion(encoded,legacy=target_legacy);actual=rotation_tracks(verify,legacy=target_legacy)
    if (verify.last_frame!=motion.last_frame or not np.array_equal(verify.frames,motion.frames)
            or not np.array_equal(verify.values,motion.values) or len(actual)!=len(tracks)
            or any(not np.array_equal(a.frames,b.frames) or not np.array_equal(a.angles,b.angles) for a,b in zip(tracks,actual))):
        raise ValueError('Motion conversion changed skeletal keyframes.')
    return encoded,MotionConversion(len(tracks),motion.last_frame,len(output),changed,event_changes)
