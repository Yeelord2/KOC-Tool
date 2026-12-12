"""Fast fixed-allocation updates to an already validated wrestler archive plan."""
from dataclasses import replace
import struct
from koctool.archive.archive_injection import _original_payload, align, GAME_ALIGNMENTS


def patch_record_plan(plan,updates,changes,document):
    # Asset imports, compression changes and growing records continue through
    # the full archive planner. Record edits normally fit their existing slots.
    # Added archive entries have no corresponding original entry. Their group
    # layout must go through the full planner, including on repeated renames.
    if (len(plan.entries)!=len(document.entries) or
            any(not 0<=i<len(document.entries) for i in changes) or
            any(not 0<=i<len(plan.entries) for i in updates)):
        return None
    if document.kind!='koc' or any(r.comp_flag or len(r.data)>plan.entries[i].block_size or
            r.uncomp_size!=len(r.data) for i,r in updates.items()):return None
    effective={}
    for i,r in changes.items():
        e=document.entries[i]
        same=(r.comp_flag==e.comp_flag and r.uncomp_size==e.uncomp_size and len(r.data)<=e.block_size and
              document.data[e.offset:e.offset+len(r.data)]==r.data)
        if not same:effective[i]=r
    if not effective:return None  # Restore the exact original, including padding.
    entries=list(plan.entries);payloads=list(plan.payloads)
    first=memoryview(plan.chunks[0]);base=document.base_offset
    if len(first)<base:return None
    header=bytearray(first[:base]);edits=[]
    source_chunks=((first[base:],) if len(first)>base else ())+plan.chunks[1:]
    # Rebuild only affected forward groups, with the same allocation and
    # padding rules as the full planner. Other groups remain shared chunks.
    for start,end in document.groups:
        if not any(start<=i<end for i in updates):continue
        first,last=document.entries[start],document.entries[end-1]
        group_start=entries[start].offset;cursor=group_start
        old_size=last.offset+last.block_size-first.offset
        parts=[];changed=any(i in effective for i in range(start,end))
        for i in range(start,end):
            old=document.entries[i];r=effective.get(i)
            if changed:
                payload=r.data if r else _original_payload(document,i,trim_padding=i==end-1)
                block=(max(group_start+old_size,align(cursor+len(payload),document.sector_size))-cursor
                       if i==end-1 else max(align(len(payload),GAME_ALIGNMENTS[plan.game_format]),old.block_size if r else 0))
                parts.extend((payload,bytes(block-len(payload))))
            else:
                payload=_original_payload(document,i);block=old.block_size
            if entries[i].offset!=cursor or entries[i].block_size!=block:return None
            entry=entries[i]=replace(old,offset=cursor,block_size=block,
                uncomp_size=r.uncomp_size if r else old.uncomp_size,comp_flag=r.comp_flag if r else old.comp_flag)
            struct.pack_into('<IIIHH',header,8+i*16,cursor-base,block,entry.uncomp_size,entry.flag1,entry.comp_flag)
            payloads[i]=payload;cursor+=block
        replacement=b''.join(parts) if changed else document.data[first.offset:first.offset+old_size]
        edits.append((group_start,cursor,replacement))
    chunks=[bytes(header)];pos=len(header);edit=0
    for chunk in source_chunks:
        end=pos+len(chunk);cursor=pos
        while cursor<end:
            if edit>=len(edits):chunks.append(memoryview(chunk)[cursor-pos:]);break
            start,stop,replacement=edits[edit]
            if cursor<start:
                upto=min(end,start);chunks.append(memoryview(chunk)[cursor-pos:upto-pos]);cursor=upto
            elif cursor<stop:
                if cursor==start:chunks.append(replacement)
                cursor=min(end,stop)
                if cursor==stop:edit+=1
            else:edit+=1
        pos=end
    if edit!=len(edits):return None
    return replace(plan,chunks=tuple(chunks),entries=tuple(entries),payloads=tuple(payloads),changed_count=len(effective))
