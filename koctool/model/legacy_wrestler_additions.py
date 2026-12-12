"""Grow Red/Green's parallel roster arrays, retaining suffix records and CAWs.

Regular loaders Red 1782A0 / Green 17C8F0 read count header +1C, allocate
count*56 pointer tables, and stride each array using its own count. Custom
wrestlers occupy a separate 100-entry save bank (Red getter 179A08,
Green 17E118); no custom records are removed or overwritten here.
"""
import struct
from koctool.model.wrestler_records import STRIDES,encoded_name


def split(data,header):
    if len(header)<30:raise ValueError('Truncated roster header.')
    counts=struct.unpack_from('<15H',header)
    if not 0<counts[14]<32768 or any(c<counts[14] for c in counts) or sum(c*s for c,s in zip(counts,STRIDES))!=len(data):
        raise ValueError('Unsupported legacy wrestler array layout.')
    arrays=[];pos=0
    for count,stride in zip(counts,STRIDES):
        arrays.append([data[pos+i*stride:pos+(i+1)*stride] for i in range(count)]);pos+=count*stride
    return arrays


def copy_to_roster(data,header,source,identity,promotion,*,first=None,last=None):
    arrays=split(data,header);new_id=len(arrays[14])
    if max(map(len,arrays))>=32767:raise ValueError('The native roster ID limit has been reached.')
    if any(identity>=len(a) for a in source):raise ValueError('This starter does not have complete wrestler data.')
    order=max((struct.unpack_from('<H',r)[0] for i,r in enumerate(arrays[13]) if arrays[1][i][0x34]==promotion),default=-1)+1
    for n,(a,src) in enumerate(zip(arrays,source)):
        row=bytearray(src[identity])
        if n==0 and first is not None:
            row[0:72]=bytes(72);row[72:88]=encoded_name(first,16);row[88:112]=encoded_name(last or '',24)
            row[112:116]=bytes(4)
        if n in (1,2):row[0x34]=promotion
        if n==13:struct.pack_into('<HH',row,0,order,0)
        if n==14:struct.pack_into('<I',row,0,new_id)
        # The original files retain extra name/profile defaults after the
        # roster. Insert before that suffix instead of overwriting it.
        a.insert(new_id,bytes(row))
    out_header=bytearray(header);struct.pack_into('<15H',out_header,0,*(len(a) for a in arrays))
    out=b''.join(b''.join(a) for a in arrays);split(out,bytes(out_header))
    return out,bytes(out_header),new_id


def prepare_files(assets,source_file,identity,*,operation,promotion,first=None,last=None):
    from koctool.model.edit_presets import SPECS
    from koctool.model.stable_records import StableRecords
    from koctool.model.wrestler_additions import defaults
    if operation not in ('copy','create'):raise ValueError('Red and Green already have four attire records per wrestler. Select an appearance to edit it.')
    if operation=='create' and not (first or '').strip() and not (last or '').strip():raise ValueError('Enter a name for the new wrestler.')
    text=assets.text;number=SPECS[assets.profile][0]
    if source_file not in SPECS[assets.profile]:raise ValueError('Unknown wrestler bank.')
    store=StableRecords(text);choices=store.stables(store.banks[0])
    if not any(s.id==promotion and s.name and s.availability in (0,1) for s in choices):raise ValueError('Choose an available normal-roster promotion.')
    source=split(text.read(source_file),text.read(source_file+1))
    kw={'first':first or '', 'last':last or ''} if operation=='create' else {}
    data,header,new_id=copy_to_roster(text.read(number),text.read(number+1),source,identity,promotion,**kw)
    original,original_header,default_id=copy_to_roster(defaults(text,number),defaults(text,number+1),source,identity,promotion,**kw)
    if new_id!=default_id:raise ValueError('The roster creation baseline has a different count.')
    return {number:data,number+1:header},{number:original,number+1:original_header},(number,new_id,1)
