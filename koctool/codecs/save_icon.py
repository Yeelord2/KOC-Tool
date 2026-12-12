# Validated format handling adapted from the local v2 reference.
"""PS2 memory-card icons: validated KOC geometry, morph keys and embedded texture.

The parser deliberately accepts the raw type-7 icons observed on these discs.
Other texture encodings remain binary until their storage is validated.
"""
from dataclasses import dataclass
import struct
import numpy as np
from PIL import Image

@dataclass
class SaveIcon:
    shapes: np.ndarray
    normals: np.ndarray
    uv: np.ndarray
    colour: np.ndarray
    tracks: dict
    frames: int
    speed: float
    image: object
    wrapper: int

    def positions(self,frame):
        weights=np.zeros(len(self.shapes))
        for shape,keys in self.tracks.items():
            weights[shape]=np.interp(frame,keys[:,0],keys[:,1],left=0.,right=0.)
        if weights.sum()<1e-7: return self.shapes[0].copy()
        return np.ascontiguousarray(np.einsum('s,svd->vd',weights,self.shapes),dtype='float32')

def parse_icon(data):
    start=0
    if len(data)>=36 and data[4:16]==bytes(12) and struct.unpack_from('<I',data)[0]==len(data)-16:
        start=16
    if len(data)-start<20: raise ValueError('Truncated save icon.')
    magic,shapes,kind,lighting,count=struct.unpack_from('<3IfI',data,start)
    if magic!=65536 or not 1<=shapes<=64 or kind!=7 or not 3<=count<=100000 or count%3 or not np.isfinite(lighting):
        raise ValueError('Not a supported PS2 save icon.')
    stride=shapes*8+16;pos=start+20+count*stride
    if pos+20>len(data): raise ValueError('Truncated icon vertices.')
    tag,frames,speed,play,tracks=struct.unpack_from('<IIfII',data,pos);pos+=20
    if tag!=1 or not 0<frames<100000 or not 0<speed<=100 or not 0<tracks<=shapes:
        raise ValueError('Invalid icon animation header.')
    keys={}
    for _ in range(tracks):
        if pos+8>len(data): raise ValueError('Truncated icon morph track.')
        shape,n=struct.unpack_from('<II',data,pos);pos+=8
        if shape>=shapes or shape in keys or not 1<=n<=10000 or pos+n*8>len(data):
            raise ValueError('Invalid icon morph keys.')
        values=np.frombuffer(data,dtype='<f4',count=n*2,offset=pos).reshape(-1,2).copy();pos+=n*8
        if not np.isfinite(values).all() or np.any(np.diff(values[:,0])<0) or values[:,0].min()<0 or values[:,0].max()>frames:
            raise ValueError('Invalid icon key times.')
        keys[shape]=values
    if len(data)-pos<32768 or any(data[pos+32768:]): raise ValueError('Invalid icon texture extent.')
    vertex=np.frombuffer(data,dtype='<i2',count=count*(stride//2),offset=start+20).reshape(count,-1)
    positions=vertex[:,:shapes*4].reshape(count,shapes,4)[:,:,:3].transpose(1,0,2).astype('float32')/4096
    normals=vertex[:,shapes*4:shapes*4+3].astype('float32')/4096
    # The memory-card icon convention looks down +Z with +Y downward.
    positions[:,:,[1,2]]*=-1;normals[:,[1,2]]*=-1
    # Signed fixed-point coordinates can extend slightly outside the texture.
    # Reinterpreting -20 as 65516 makes triangles interpolate across 16 repeats.
    uv=vertex[:,shapes*4+4:shapes*4+6].astype('float32')/4096
    colours=np.ndarray((count,4),dtype='u1',buffer=data,offset=start+20+shapes*8+12,strides=(stride,1)).copy()
    pixels=np.frombuffer(data,dtype='<u2',count=16384,offset=pos)
    rgba=np.empty((16384,4),dtype='u1')
    for channel,shift in enumerate((0,5,10)):
        c=(pixels>>shift)&31;rgba[:,channel]=(c<<3)|(c>>2)
    rgba[:,3]=np.where(pixels&32768,255,0)
    image=Image.frombytes('RGBA',(128,128),rgba.tobytes())
    return SaveIcon(positions,np.ascontiguousarray(normals),np.ascontiguousarray(uv),colours,keys,frames,speed,image,start)

def parse_icon_sys(data):
    if len(data)!=964 or data[:4]!=b'PS2D': raise ValueError('Not a PS2 icon.sys descriptor.')
    def string(start,size,encoding): return data[start:start+size].split(b'\0',1)[0].decode(encoding)
    return dict(title=string(192,68,'cp932'),view=string(260,64,'ascii'),
                copy=string(324,64,'ascii'),delete=string(388,64,'ascii'))

