"""Append native sound assets and catalogue entries as an atomic proposal."""
import struct
from dataclasses import replace
from pathlib import Path
from koctool.archive.archive_injection import prepare_replacement,build_archive,parse_archive
from koctool.archive.file_types import decoded_entry
from koctool.archive.archive_injection import creation_replacement
from koctool.projects.project_replacements import ArchiveEdit
from koctool.model.wrestler_audio import ENTRANCE_BASES,catalogue_sound_id,decode_voice

VOICE_FILE=1454
VOICE_COUNT_OFFSET=0x54ABC # EE 153ABC: addiu t3,zero,count, used by both voice menus

def voice_count(exe):
    word=struct.unpack_from('<I',exe,VOICE_COUNT_OFFSET)[0]
    if word>>16!=0x240B:raise ValueError('Unsupported Voice 1 / Voice 2 menu count.')
    return word&65535

def current(document,changes,index):
    value=changes.get(index)
    if value is None:return decoded_entry(document,index)
    if value.asset_data is not None:return value.asset_data
    from koctool.viewers.ArchivePreview import preview_payload
    return preview_payload(value.data,len(value.data),value.uncomp_size,bool(value.comp_flag))

def prepare_add(catalogue,key,code,name,iso_path,edits,files):
    if not catalogue.modern:
        from koctool.model.legacy_sound_additions import prepare
        return prepare(catalogue,key,code,name,iso_path,edits,files)
    if code==65535:raise ValueError('Select a real sound to use as the starting point.')
    assets=catalogue.assets;text=assets.text;exe=assets.executable
    if key.startswith('profile.voice'):
        from koctool.model.edit_text_catalogue import fullwidth_text,encoded_text
        names=text.read(VOICE_FILE);count=len(names)//48
        if len(names)%48 or voice_count(exe)!=count or not 480<=count<32767:
            raise ValueError('The native voice menu count does not match the voice catalogue.')
        raw=encoded_text(fullwidth_text(name),'',43)
        if not name.strip():raise ValueError('Enter a voice name.')
        row=next((p for p in range(0,len(names),48) if struct.unpack_from('<H',names,p+44)[0]==code),None)
        if row is None:raise ValueError('Select an existing voice.')
        changes=dict(text.replacements);document=text.document
        end=max([len(document.entries),*(i+1 for i in changes)])
        if (end-5)%2:
            changes[end]=prepare_replacement(document,end,b'','Store uncompressed','Voice alignment',text.game);end+=1
        new_code=(end-5)//2
        if new_code>32767 or end+1>65535:raise ValueError('No native voice IDs remain.')
        header,body=(text.read(2*code+n) for n in (6,7));decode_voice(header,body)
        for offset,payload in enumerate((header,body)):
            value=prepare_replacement(document,end+offset,payload,'Compress','New voice',text.game)
            changes[end+offset]=replace(value,asset_data=payload,append_group=2 if offset==0 else 1,
                filename=f'file{end+offset:04X}.bin',creation=(value.data,value.uncomp_size,value.comp_flag),
                row_keys=(('sound','profile.voice1',new_code),('sound','profile.voice2',new_code)))
        record=bytearray(names[row:row+48]);record[:44]=(raw+b'\0').ljust(44,b'\0');struct.pack_into('<H',record,44,new_code)
        payload=names+record
        value=prepare_replacement(document,VOICE_FILE-1,payload,'Match original','Voice catalogue',text.game)
        previous=changes.get(VOICE_FILE-1)
        # Creation bytes retain the initial names for all appended rows while
        # stock names continue to reset to their original ISO defaults.
        creation=(previous.creation if previous and previous.creation else ())
        original=creation_replacement(previous).asset_data if creation else current(document,{},VOICE_FILE-1)
        defaults=original+record
        changes[VOICE_FILE-1]=replace(value,asset_data=payload,creation=(defaults,len(defaults),0))
        updated=bytearray(exe);struct.pack_into('<H',updated,VOICE_COUNT_OFFSET,count+1);exe=bytes(updated)
        plan=build_archive(document,changes,text.game)
        return [(text.iso_key,ArchiveEdit(document,changes,text.game,None,text.baseline),plan)],exe,new_code,count
    cat=int(key.split('.')[1])
    if cat not in ENTRANCE_BASES:raise ValueError('Unsupported sound category.')
    index=next((i for i,r in enumerate(assets.category(cat)) if catalogue_sound_id(assets.profile,r['source'])==code),None)
    if index is None:raise ValueError('Select an existing sound.')
    path='/DATA/KC2FIRE.AFS';edit=edits.get(path);baseline=edit.baseline_replacement if edit else files.get(path)
    if edit:document=edit.base;changes=dict(edit.replacements)
    else:
        if baseline:
            document=parse_archive(baseline.to_bytes() if hasattr(baseline,'to_bytes') else Path(baseline).read_bytes())
        else:
            from koctool.projects.project_replacements import _source_document
            document,_=_source_document(iso_path,path,None)
        changes={}
    end=max([len(document.entries),*(i+1 for i in changes)]);new_code=end-ENTRANCE_BASES[cat]
    if not 0<=new_code<32767 or end+1>32767:raise ValueError('This archive has no compatible signed sound IDs remaining.')
    # EE 296D00 clamps speech/call streams below the original music bank.
    # Extend its validated limit to include appended streams, otherwise the
    # editor would play them while the game silently selected the last old sound.
    limit,fallback=struct.unpack_from('<II',exe,0x197D0C)
    if (limit>>16!=0x2CC3 or fallback>>16!=0x2402 or (fallback&65535)!=(limit&65535)-1
            or not 0x221C<=limit&65535<=end):
        raise ValueError('Unsupported native speech-stream limit.')
    updated=bytearray(exe);struct.pack_into('<II',updated,0x197D0C,0x2CC30000|(end+1),0x24020000|end);exe=bytes(updated)
    original=ENTRANCE_BASES[cat]+code;payload=current(document,changes,original)
    from koctool.archive.file_types import detect_asset
    if detect_asset(payload).format!='adx':raise ValueError('New KOC2 sounds require a native ADX template.')
    value=prepare_replacement(document,end,payload,'Store uncompressed','New sound')
    changes[end]=replace(value,asset_data=payload,filename=f'file{end:04X}.adx',creation=(payload,len(payload),0),row_keys=(('sound',key,new_code),))
    from koctool.model.part_additions import clone_record
    text_changes,text_plan,_=catalogue.stage_many({},add_records=[(cat,clone_record(catalogue,cat,index,new_code+1),name)])
    return [(path,ArchiveEdit(document,changes,None,None,baseline),build_archive(document,changes)),
            (text.iso_key,ArchiveEdit(text.document,text_changes,text.game,None,text.baseline),text_plan)],exe,new_code,len(assets.category(cat))
