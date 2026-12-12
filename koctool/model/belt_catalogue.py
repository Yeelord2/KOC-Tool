"""Restore KOC II's unlisted native belt without changing existing row IDs."""
import struct
from koctool.model.edit_text import parse_catalog,game_name as fullwidth_name

BELT_ID=0x0016
BELT_NAME='Belt 0016'


def append_missing_belt(data):
    rows=parse_catalog(data)['19']
    existing=next((i for i,r in enumerate(rows) if r['source']==BELT_ID),None)
    if existing is not None:return data,existing
    count,total,string_size=struct.unpack_from('<3I',data)
    if count<=19 or not rows or len(rows)>=32767:raise ValueError('The belt catalogue cannot accept another record.')
    template=next((r for r in rows if r['source']==1),rows[0])
    record=bytearray(data[template['offset']:template['offset']+32])
    struct.pack_into('<I',record,0,string_size)
    struct.pack_into('<H',record,4,BELT_ID)
    struct.pack_into('<H',record,8,0x0fff)
    struct.pack_into('<H',record,10,0);struct.pack_into('<b',record,12,-1)
    struct.pack_into('<H',record,26,0)
    name=fullwidth_name(BELT_NAME).encode('cp932')+b'\0'
    end=rows[-1]['offset']+32
    output=bytearray(data[:end]+record+data[end:]+name)
    struct.pack_into('<II',output,4,total+1,string_size+len(name))
    for cat in range(count):
        pos=16+cat*8;_,size,first=struct.unpack_from('<HHI',output,pos)
        if cat==19:struct.pack_into('<H',output,pos+2,size+1)
        elif cat>19:struct.pack_into('<I',output,pos+4,first+1)
    output=bytes(output);parsed=parse_catalog(output)
    assert parsed['19'][-1]['source']==BELT_ID
    return output,len(rows)


def added_belt_default(original,ref):
    """An added row has creation defaults because it has no original ISO row."""
    data,index=append_missing_belt(original)
    if ref.index!=index:raise ValueError('No default exists for this added catalogue row.')
    row=parse_catalog(data)['19'][index]
    if ref.kind=='part':return row['name']
    if ref.kind in ('part_mask','part_availability'):
        return struct.unpack_from('<H',data,row['offset']+(8 if ref.kind=='part_mask' else 26))[0]
    from koctool.model.part_details import FIELDS
    offset,fmt=FIELDS[ref.kind[5:]]
    return struct.unpack_from('<'+fmt,data,row['offset']+offset)[0]
