"""Atomic sound replacements for the native Edit Mode selectors."""
from pathlib import Path
from dataclasses import replace
import struct

from koctool.archive.archive_injection import parse_archive,prepare_replacement,build_archive
from koctool.archive.file_types import decoded_entry
from koctool.model.wrestler_audio import legacy_source,ENTRANCE_BASES,announcement_index,decode_voice
from koctool.projects.project_replacements import ArchiveEdit


def sound_target(details,key,value,*,announcer=0):
    if value==65535:raise ValueError('None has no sound file to import into.')
    if details.modern:
        if key == 'entrance.24':
            return 'KC2FIRE.AFS', (announcement_index('SLPM_656.02', value, announcer),), 'stream'
        if announcer:
            raise ValueError('Announcer selection applies to ring announcements only.')
        if key.startswith('profile.voice'):
            return 'KC2FIRE.000',(2*value+5,2*value+6),'bank'
        return 'KC2FIRE.AFS',(ENTRANCE_BASES[int(key.split('.')[1])]+value,),'stream'
    archive,index=legacy_source(details,key,value,announcer=announcer)
    return archive,(index,),'vag' if archive.endswith('SNDA.BIN') else 'adpcm' if archive.endswith('ACTU.BIN') else 'stream'


def project_sound_target(details, key, value, iso_path, edits, files, *, announcer=0):
    if details.modern and key == 'entrance.24' and announcer:
        from koctool.model.pre_entrance_calls import FIRST_CUSTOM
        if FIRST_CUSTOM <= value < 32767:
            from koctool.model.announcement_variants import take_indices
            from koctool.model.roster_audio import archives
            entries, _ = archives(iso_path, edits, files)
            index = take_indices(entries, value).get(announcer)
            if index is None:
                raise ValueError('This added announcement has no recording for the selected announcer.')
            return 'KC2FIRE.AFS', (index,), 'stream'
    return sound_target(details, key, value, announcer=announcer)


def encode_sound(kind,originals,pcm,rate):
    """Keep the destination's sample rate, channels and bank metadata."""
    from koctool.conversion.audio_conversion import encode_audio,probe_audio_bytes
    from koctool.codecs.soundbank import sections
    if kind=='stream':
        from koctool.archive.file_types import detect_asset
        kind=detect_asset(originals[0]).format
        if kind not in ('wav','adx','vag','mp3'):raise ValueError('This native audio container is not supported for import.')
    if kind=='bank':
        header,body=originals
        _,target_rate=decode_voice(header,body)
        vagi=next(s for s in sections(header) if s['name']=='Vagi')
        record=vagi['offset']+struct.unpack_from('<I',header,vagi['offset']+16)[0]
        start=struct.unpack_from('<I',header,record)[0];channels=1;fmt='adpcm'
    elif kind=='adpcm':target_rate=48000;channels=1;fmt=kind
    else:fmt=kind
    if kind not in ('bank','adpcm'):
        info=probe_audio_bytes(originals[0],kind);target_rate=info.sample_rate;channels=info.channels
    payload,_=encode_audio(pcm,rate,fmt,sample_rate=target_rate,channels=channels,name='output')
    if kind!='bank':return (payload,)
    payload=body[:start]+payload
    # IECS Head +10 is the bank-body byte count; Vagi's start and rate stay put.
    head=next(s for s in sections(header) if s['name']=='Head');new_header=bytearray(header)
    struct.pack_into('<I',new_header,head['offset']+16,len(payload))
    decode_voice(bytes(new_header),payload)
    return bytes(new_header),payload


def _archive(archive,iso_path,edits,files):
    """(path, document, game, changes, baseline) of ``archive`` as the project has it."""
    path='/DATA/'+archive
    edit=edits.get(path);baseline=edit.baseline_replacement if edit else files.get(path)
    if edit:document=edit.base;game=edit.game;changes=dict(edit.replacements)
    else:
        from koctool.iso.inventory_reader import IsoImage
        with IsoImage(iso_path) as iso:
            raw=(baseline.to_bytes() if hasattr(baseline,'to_bytes') else Path(baseline).read_bytes()) if baseline else iso.read_entry(next(e for e in iso.entries if e.path==path))
            document=parse_archive(raw,iso.game);game=iso.game
        changes={}
    return path,document,game,changes,baseline


def _current(document,changes,index):
    from koctool.viewers.ArchivePreview import preview_payload
    r=changes.get(index)
    return (r.asset_data if r.asset_data is not None else preview_payload(r.data,len(r.data),r.uncomp_size,r.comp_flag)) if r else decoded_entry(document,index)


def _staged(path,document,game,changes,baseline,payloads,label):
    for i,data in payloads.items():
        previous=changes.get(i)
        changes[i]=replace(prepare_replacement(document,i,data,'Match original',label,game),
            creation=getattr(previous,'creation',()),filename=getattr(previous,'filename',''),
            append_group=getattr(previous,'append_group',1),row_keys=getattr(previous,'row_keys',()))
    return path,ArchiveEdit(document,changes,game,None,baseline),build_archive(document,changes,game)


def stage_sound(details,key,value,iso_path,edits,files,pcm,rate,label,*,announcer=0):
    archive,indices,kind=project_sound_target(details,key,value,iso_path,edits,files,announcer=announcer)
    path,document,game,changes,baseline=_archive(archive,iso_path,edits,files)
    originals=tuple(_current(document,changes,i) for i in indices)
    payloads=encode_sound(kind,originals,pcm,rate)
    return _staged(path,document,game,changes,baseline,dict(zip(indices,payloads)),label)





def prepare_sound_import(assets,key,value,iso_path,edits,files,pcm,rate,label,*,name_ref=None,name=None):
    """Validate sound and optional catalogue name together before any commit."""
    from koctool.model.edit_text_catalogue import EditTextCatalogue
    path,edit,plan=stage_sound(EditTextCatalogue(assets).details,
        key,value,iso_path,edits,files,pcm,rate,label)
    if name is None:return ((path,edit,plan),),None,None
    if name_ref is None:raise ValueError('The selected sound has no editable name.')
    import copy
    from koctool.model.edit_text_catalogue import EditTextCatalogue
    candidate=copy.copy(assets);candidate.text=copy.copy(assets.text)
    if path==candidate.text.iso_key:candidate.text.install(edit.replacements)
    catalogue=EditTextCatalogue(candidate)
    name=catalogue.normalize(name_ref,name)
    changes,text_plan,executable=catalogue.stage_many({name_ref:name})
    text=candidate.text
    named=(text.iso_key,ArchiveEdit(text.document,changes,text.game,None,text.baseline),text_plan)
    proposals=((named,) if text_plan is not None else ((path,edit,plan),)) if path==text.iso_key else ((path,edit,plan),named)
    return proposals,executable,name
