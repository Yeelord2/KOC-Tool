"""Red/Green sound additions using native archive indices and voice tables.

Voice IDs stay unchanged. The first addition copies the contiguous voice bank
to the archive tail and redirects all four native users. Later additions extend
that bank. Original entries and string indices remain intact.
"""
import struct
from dataclasses import replace
from pathlib import Path
from koctool.archive.archive_injection import prepare_replacement,build_archive,parse_archive,creation_replacement
from koctool.projects.project_replacements import ArchiveEdit

SPECS={
 'SLPM_651.76':(0x81,1129,287,(0x15CB1C,0x15CB8C,0x1CD764,0x1CD770),(0x158D88,0x158E40),0x27BC9C),
 'SLPM_652.06':(0x8D,1288,356,(0x15DEE8,0x15DF58,0x1DBDD4,0x1DBDE0),(0x15A138,0x15A1F0),0x28F95C),
}

def voice_layout(exe,profile):
    base,start,count,bases,names,limit=SPECS[profile]
    def immediate(address,upper):
        word=struct.unpack_from('<I',exe,address-0xFF000)[0]
        if word>>16!=upper:raise ValueError('The native voice loader has an unsupported modification.')
        return word&65535
    values=[immediate(a,0x2631 if i<3 else 0x2652) for i,a in enumerate(bases)]
    starts=[immediate(a,0x2484) for a in names]
    counts=struct.unpack_from('<2H',exe,limit-0xFF000)
    if len(set(values))!=1 or len(set(starts))!=1 or len(set(counts))!=1:
        raise ValueError('The two voice menus do not share a consistent native bank.')
    if not base<=values[0]<32767 or not start<=starts[0]<32767 or not count<=counts[0]<32767:
        raise ValueError('The voice bank is outside its supported native range.')
    return values[0],starts[0],counts[0]

def prepare(catalogue,key,code,name,iso_path,edits,files):
    from koctool.model.sound_additions import current
    from koctool.model.wrestler_audio import legacy_source,LEGACY_SPEECH_BASES
    from koctool.model.edit_text_catalogue import fullwidth_text,encoded_text
    assets=catalogue.assets;text=assets.text;exe=assets.executable;profile=assets.profile
    if code==65535:raise ValueError('Choose a real sound as the starting point.')
    voice=key.startswith('profile.voice');green=profile=='SLPM_652.06'
    archive,original=legacy_source(catalogue,key,code)
    if not voice and key=='entrance.20' and green:archive='KOC2WAVE.BIN'
    path='/DATA/'+archive;edit=edits.get(path);baseline=edit.baseline_replacement if edit else files.get(path)
    if edit:document=edit.base;changes=dict(edit.replacements)
    else:
        if baseline:document=parse_archive(baseline.to_bytes() if hasattr(baseline,'to_bytes') else Path(baseline).read_bytes(),text.game)
        else:
            from koctool.projects.project_replacements import _source_document
            document,_=_source_document(iso_path,path,text.game)
        changes={}
    end=max([len(document.entries),*(i+1 for i in changes)])
    def append(payload,label,**metadata):
        nonlocal end
        if end>=32767:raise ValueError('This archive has reached its signed native sound-ID limit.')
        value=prepare_replacement(document,end,payload,'Store uncompressed',label,text.game)
        changes[end]=replace(value,asset_data=payload,creation=(payload,len(payload),0),**metadata);end+=1
    if voice:
        base,start,count=voice_layout(exe,profile)
        if not 0<=code<count:raise ValueError('Choose an existing voice.')
        raw=encoded_text(fullwidth_text(name),'',255)
        if not name.strip():raise ValueError('Enter a voice name.')
        payload=current(document,changes,base+code)
        if not payload.startswith(b'VAGp'):raise ValueError('The selected voice is not a native VAG sound.')
        if base+count!=end:
            newbase=end
            for n in range(count):
                data=current(document,changes,base+n)
                append(data,'Voice bank extension',filename=f'file{end:04X}.vag')
        else:newbase=base
        append(payload,'New voice',filename=f'file{end:04X}.vag',row_keys=(('sound','profile.voice1',count),('sound','profile.voice2',count)))
        poolnum=13 if green else 12;pool=text.read(poolnum);indices=text.read(poolnum+1)
        total=(len(indices)-16)//4
        if len(indices)%4 or start+count>total:raise ValueError('Invalid native voice-name pointer range.')
        newstart=start if start+count==total else total
        pointers=indices[16+start*4:16+(start+count)*4] if newstart==total else b''
        newpool=bytearray(pool+raw+b'\0');struct.pack_into('<I',newpool,0,len(newpool)-16)
        newindices=bytearray(indices+pointers+struct.pack('<I',len(pool)-16));struct.pack_into('<I',newindices,0,len(newindices)-16)
        if newstart+count+1>=32767:raise ValueError('No native voice-name indices remain.')
        textchanges=dict(text.replacements)
        def default(number):
            previous=textchanges.get(number-1)
            return creation_replacement(previous).asset_data if previous and previous.creation else current(text.document,{},number-1)
        defaultpool=default(poolnum);defaultindices=default(poolnum+1)
        dpointers=defaultindices[16+start*4:16+(start+count)*4] if newstart==total else b''
        defaults=bytearray(defaultpool+raw+b'\0');struct.pack_into('<I',defaults,0,len(defaults)-16)
        didx=bytearray(defaultindices+dpointers+struct.pack('<I',len(defaultpool)-16));struct.pack_into('<I',didx,0,len(didx)-16)
        for number,data,initial in ((poolnum,bytes(newpool),bytes(defaults)),(poolnum+1,bytes(newindices),bytes(didx))):
            value=prepare_replacement(text.document,number-1,data,'Match original','Voice names',text.game)
            textchanges[number-1]=replace(value,asset_data=data,creation=(initial,len(initial),0))
        updated=bytearray(exe);spec=SPECS[profile]
        for address in spec[3]:struct.pack_into('<H',updated,address-0xFF000,newbase)
        for address in spec[4]:struct.pack_into('<H',updated,address-0xFF000,newstart)
        struct.pack_into('<2H',updated,spec[5]-0xFF000,count+1,count+1);exe=bytes(updated)
        voice_layout(exe,profile);newcode=count;row=count
        textplan=build_archive(text.document,textchanges,text.game)
    else:
        cat=int(key.split('.')[1])
        if cat not in (19,20,21,22):raise ValueError('Unsupported sound category.')
        from koctool.model.wrestler_audio import read_archive_entries
        source_archive,source_index=legacy_source(catalogue,key,code)
        payload=read_archive_entries(iso_path,source_archive,(source_index,),edits,files)[0]
        newcode=(end+138 if green else end-1) if cat==20 else end-LEGACY_SPEECH_BASES[green][cat]
        if not 0<=newcode<32767:raise ValueError('No signed sound IDs remain in this bank.')
        append(payload,'New sound',row_keys=(('sound',key,newcode),))
        from koctool.model.part_additions import clone_record
        index=next(i for i,r in enumerate(assets.category(cat)) if r['source']&65535==code)
        textchanges,textplan,_=catalogue.stage_many({},add_records=[(cat,clone_record(catalogue,cat,index,newcode),name)])
        row=len(assets.category(cat))
    return [(path,ArchiveEdit(document,changes,text.game,None,baseline),build_archive(document,changes,text.game)),
            (text.iso_key,ArchiveEdit(text.document,textchanges,text.game,None,text.baseline),textplan)],exe,newcode,row

