"""Remove added catalogue records, remapping links while retaining asset IDs."""
import struct
from dataclasses import replace
from koctool.model.edit_text import parse_catalog
from koctool.model.expanded_assets import is_added
from koctool.archive.archive_injection import prepare_replacement,build_archive


def prepare(catalogue,cat,index):
    a=catalogue.assets;text=catalogue.source
    if not is_added(a,cat,index):raise ValueError('Only records added to this project can be deleted.')
    deleted={(cat,index)};rows=text.categories
    if cat in (0,15):
        head=a.category(cat)[index]['source']
        deleted={(c,i) for c in (0,15) for i,r in enumerate(a.category(c)) if r['source']==head and is_added(a,c,i)}
        from koctool.model.wrestler_records import WrestlerRecords
        records=WrestlerRecords(a)
        for row in records.rows:
            state=records.selection(row)
            if head in (state.head,state.entrance_head):
                raise ValueError('A wrestler uses this added head. Change that appearance before deleting its records.')
    maps={c:{i:i-sum(dc==c and di<i for dc,di in deleted) for i in range(len(group)) if (c,i) not in deleted} for c,group in ((int(c),r) for c,r in rows.items())}
    from koctool.model.part_details import link_target
    for c,group in ((int(c),r) for c,r in rows.items()):
        for i,r in enumerate(group):
            target=link_target(r['link_category'])
            if (c,i) not in deleted and (target,r['link_index']) in deleted:
                raise ValueError('Another part links to this record. Edit or remove that link before deleting it.')
    data=text.data;modern=catalogue.modern;size=32 if modern else 64
    output=[]
    for c,group in ((int(c),r) for c,r in rows.items()):
        for i,r in enumerate(group):
            if (c,i) in deleted:continue
            raw=bytearray(data[r['offset']:r['offset']+size]);target=link_target(r['link_category'])
            if target in maps and r['link_index'] in maps[target]:struct.pack_into('<H',raw,10 if modern else 56,maps[target][r['link_index']])
            if not modern and c==15:
                parent=struct.unpack_from('<I',raw,32)[0]
                if parent in maps[0]:struct.pack_into('<I',raw,32,maps[0][parent])
            output.append(bytes(raw))
    files={};previous=text.replacements[text.number-1]
    if modern:
        count,total,pool=struct.unpack_from('<3I',data);head=bytearray(data[:16+count*8])
        struct.pack_into('<I',head,4,total-len(deleted));first=0
        for c in range(count):
            struct.pack_into('<HI',head,16+c*8+2,len(maps[c]),first);first+=len(maps[c])
        strings=data[16+count*8+total*32:]
        # Drop only names orphaned by this deletion; every other string keeps
        # its order, so deleting an appended part restores the original pool.
        kept={struct.unpack_from('<I',raw)[0] for raw in output}
        orphans=sorted({struct.unpack_from('<I',data,r['offset'])[0] for c,group in ((int(c),r) for c,r in rows.items())
                        for i,r in enumerate(group) if (c,i) in deleted}-kept)
        spans=[(p,strings.index(b'\0',p)+1) for p in orphans]
        if spans:
            def moved(p):return p-sum(end-start for start,end in spans if end<=p)
            output=[struct.pack('<I',moved(struct.unpack_from('<I',raw)[0]))+raw[4:] for raw in output]
            parts=[];last=0
            for start,end in spans:parts.append(strings[last:start]);last=end
            strings=b''.join(parts)+strings[last:]
            struct.pack_into('<I',head,8,len(strings))
        payload=bytes(head)+b''.join(output)+strings
    else:
        # Legacy has an unexposed native category 6 between sunglasses (5)
        # and the first garment category (native 7); parse_catalog skips it.
        header=bytearray(text.header);counts=list(struct.unpack_from('<32H',header));native_output=[];pos=0
        for native,n in enumerate(counts):
            c=native-int(native>=7)
            if native==6:native_output.append(data[pos:pos+n*64])
            else:
                for i in range(n):
                    if (c,i) in deleted:continue
                    r=rows[str(c)][i];raw=bytearray(data[r['offset']:r['offset']+64]);target=link_target(r['link_category'])
                    if target in maps and r['link_index'] in maps[target]:struct.pack_into('<H',raw,56,maps[target][r['link_index']])
                    if c==15:
                        parent=struct.unpack_from('<I',raw,32)[0]
                        if parent in maps[0]:struct.pack_into('<I',raw,32,maps[0][parent])
                    native_output.append(bytes(raw))
                counts[native]-=sum(dc==c for dc,di in deleted)
            pos+=n*64
        struct.pack_into('<32H',header,0,*counts);files[text.header_number]=bytes(header)
        payload=b''.join(native_output)+data[pos:]
    files[text.number]=payload
    identities={(c,a.category(c)[i].get('_original_index',i)) for c,i in deleted}
    additions=[]
    for c,i,record,name in previous.added_parts:
        if (c,i) in identities:continue
        new=i-sum(dc==c and di<i for dc,di in identities)
        raw=bytearray.fromhex(record)
        if not modern and c==15:
            parent=struct.unpack_from('<I',raw,32)[0];struct.pack_into('<I',raw,32,parent-sum(dc==0 and di<parent for dc,di in identities))
        additions.append((c,new,bytes(raw).hex(),name))
    lineage_categories = dict.fromkeys((0, 15, *(c for c, _ in previous.head_row_order)))
    lineage = []
    for c in lineage_categories:
        kept = [r.get('_original_index', i) for i, r in enumerate(a.category(c)) if (c, i) not in deleted]
        lineage.append((c, tuple(i - sum(dc == c and di < i for dc, di in identities) for i in kept)))
    changes=dict(text.replacements)
    for number,payload in files.items():
        old=changes.get(number-1);value=prepare_replacement(text.document,number-1,payload,'Store uncompressed','Deleted added part',text.game)
        if old:
            from koctool.model.head_order import remap_replacement
            keys=tuple(k for k in old.row_keys if not (len(k)==3 and k[0]=='part' and (k[1],k[2]) in deleted))
            colours=tuple(v for v in old.row_colours if not (len(v[0])==3 and v[0][0]=='part' and (v[0][1],v[0][2]) in deleted))
            value=replace(value,creation=old.creation,added_parts=old.added_parts,head_row_order=old.head_row_order,face_category_order=old.face_category_order,row_keys=keys,row_colours=colours)
            value=remap_replacement(value,maps)
        if number==text.number:value=replace(value,added_parts=tuple(additions),head_row_order=tuple(lineage))
        changes[number-1]=value
    # Decode before committing so malformed counts or links cannot reach the project.
    parsed=parse_catalog(files[text.number],files.get(text.header_number,text.header) if not modern else None)
    assert all(len(parsed[str(c)])==len(mapping) for c,mapping in maps.items())
    return changes,build_archive(text.document,changes,text.game),maps
