"""Append catalogue records without renumbering any existing category rows."""
import struct
from koctool.model.edit_text import parse_catalog,game_name as fullwidth_name

ADDABLE=(0,*range(6,16),17,19,20,21,22,23,24)
LEGACY_ADDABLE=(0,*range(6,16),17,19,20,21,22)


def validate_defaults(items):
    result=[];seen=set()
    if not isinstance(items,(tuple,list)):raise ValueError('Invalid added-part defaults.')
    for item in items:
        if not isinstance(item,(tuple,list)) or len(item)!=4:raise ValueError('Invalid added-part default record.')
        cat,index,record,name=item
        if type(cat) is not int or cat not in (*ADDABLE,18) or type(index) is not int or not 0<=index<65535 or (cat,index) in seen:
            raise ValueError('Invalid added-part identity.')
        if not isinstance(record,str) or len(bytes.fromhex(record)) not in (32,64) or not isinstance(name,str):raise ValueError('Invalid added-part data.')
        if len(name.encode('cp932'))>255 or not name.strip() or any(c in name for c in '\0\r\n'):raise ValueError('Invalid added-part name.')
        seen.add((cat,index));result.append((cat,index,record,name))
    return tuple(result)


def append_legacy(data,header,cat,record,name):
    rows=parse_catalog(data,header);native=cat+int(cat>=6)
    if cat not in LEGACY_ADDABLE or cat>=23 or len(record)!=64:raise ValueError('Invalid legacy part category.')
    counts=list(struct.unpack_from('<32H',header));index=counts[native]
    if index>=32767:raise ValueError('This category has reached its native record limit.')
    name=fullwidth_name(name);raw=name.encode('cp932')
    if not name.strip() or any(c in name for c in '\0\r\n') or len(raw)>31:raise ValueError('Enter a part name of up to 31 encoded bytes.')
    record=bytearray(record);record[:32]=(raw+b'\0').ljust(32,b'\0')
    end=sum(counts[:native+1])*64;data=data[:end]+record+data[end:]
    counts[native]+=1;head=bytearray(header);struct.pack_into('<32H',head,0,*counts)
    return bytes(data),bytes(head),(cat,index,bytes(record).hex(),name)


def append_record(data,cat,record,name):
    rows=parse_catalog(data);count,total,size=struct.unpack_from('<3I',data)
    if cat not in ADDABLE or cat>=count or len(record)!=32:raise ValueError('This category cannot receive a new part record.')
    n=len(rows[str(cat)])
    if n>=32767:raise ValueError('This category has reached its record limit.')
    name=fullwidth_name(name)
    if not name.strip() or any(c in name for c in '\0\r\n') or len(name.encode('cp932'))>255:raise ValueError('Enter a part name of up to 255 encoded bytes.')
    encoded=name.encode('cp932')+b'\0'
    # Match/Entrance rows can share a name pointer. Keep separate native
    # records, but do not append the same string for each use of a new head.
    pointer=next((struct.unpack_from('<I',data,r['offset'])[0] for group in rows.values() for r in group if r['name']==name),size)
    extra=encoded if pointer==size else b''
    record=bytearray(record);struct.pack_into('<I',record,0,pointer)
    first=struct.unpack_from('<I',data,16+cat*8+4)[0];end=16+count*8+(first+n)*32
    result=bytearray(data[:end]+record+data[end:]+extra)
    struct.pack_into('<II',result,4,total+1,size+len(extra));struct.pack_into('<H',result,16+cat*8+2,n+1)
    for other in range(cat+1,count):
        p=16+other*8+4;struct.pack_into('<I',result,p,struct.unpack_from('<I',result,p)[0]+1)
    return bytes(result),(cat,n,bytes(record).hex(),name)


def extended_defaults(data,items):
    for cat,index,record,name in validate_defaults(items):
        # Older projects added 0016 before creation metadata existed.
        if cat==19 and index==32 and len(parse_catalog(data)['19'])==31:
            from koctool.model.belt_catalogue import append_missing_belt
            data,_=append_missing_belt(data)
        if len(parse_catalog(data)[str(cat)])!=index:raise ValueError('Added-part defaults do not match the catalogue.')
        data,_=append_record(data,cat,bytes.fromhex(record),name)
    return data


def clone_record(catalogue,cat,index,source=None):
    if cat not in (ADDABLE if catalogue.modern else LEGACY_ADDABLE):raise ValueError('This category cannot receive a new record.')
    if not catalogue.modern:
        row=catalogue.assets.category(cat)[index];p=row['offset'];raw=bytearray(catalogue.source.data[p:p+64])
        if source is not None:
            struct.pack_into('<I',raw,40,source)
            if cat in (0,15):struct.pack_into('<I',raw,36,source)
        if cat in range(6,15):
            struct.pack_into('<H',raw,56,0);raw[58]=255;raw[59]=0
        struct.pack_into('<H',raw,50,0);struct.pack_into('<H',raw,54,0)
        if not row['mask']:
            from koctool.model.part_availability import suggested_mask
            struct.pack_into('<H',raw,52,suggested_mask(catalogue,cat,index) or 1)
        return bytes(raw)
    row=catalogue.assets.category(cat)[index];p=row['offset'];raw=bytearray(catalogue.source.data[p:p+32])
    if source is not None:struct.pack_into('<H',raw,4,source)
    if cat in range(6,15):
        # A duplicate starts as an independent part. Its links can then be
        # built without changing the garment that supplied its defaults.
        struct.pack_into('<H',raw,10,0);struct.pack_into('<b',raw,12,-1)
        raw[13]=0
    if cat in (0,15):
        from koctool.model.head_order import category_identities
        raw[7]=category_identities(catalogue.assets).index(7);raw[13]=0
    struct.pack_into('<H',raw,26,0)
    if not row['mask']:
        from koctool.model.part_availability import suggested_mask
        struct.pack_into('<H',raw,8,suggested_mask(catalogue,cat,index) or 1)
    return bytes(raw)
