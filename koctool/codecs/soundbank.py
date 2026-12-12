# Validated format handling adapted from the local v2 reference.
"""Sony IECS soundbank metadata and validated raw PSX ADPCM frame structure."""
import struct
import numpy as np

def valid_adpcm(data, skip=0):
    if len(data) <= skip or (len(data)-skip)%16:
        return False
    frames=np.frombuffer(data[skip:],dtype='uint8').reshape(-1,16)
    return bool(np.all(frames[:,0]>>4<=4) and np.all(frames[:,0]&15<=12) and np.all(frames[:,1]<=7))

def sections(data):
    result=[]; pos=0
    while pos+16<=len(data) and data[pos:pos+4]==b'IECS':
        tag=data[pos+4:pos+8].decode('ascii',errors='replace')[::-1]
        size=struct.unpack_from('<I',data,pos+8)[0]
        if size<16 or pos+size>len(data): break
        result.append({'name':tag,'offset':pos,'size':size})
        pos+=size
    return result
