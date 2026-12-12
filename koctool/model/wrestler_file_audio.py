"""Pack only the audio referenced by this wrestler. Match complete takes before allocating."""
from dataclasses import replace
from hashlib import sha256

from koctool.archive.archive_injection import build_archive, prepare_replacement
from koctool.model import announcement_variants as variants, pre_entrance_calls as pre
from koctool.model.edit_text_catalogue import EditTextCatalogue
from koctool.model.moveset_file import recording_key, install_voice
from koctool.model.part_sound_import import sound_target
from koctool.model.sound_additions import prepare_add
from koctool.model.wrestler_audio import ANNOUNCEMENT_BANKS, announcement_options, catalogue_sound_id
from koctool.model.wrestler_details import Field, PROFILE_BITS
from koctool.model.wrestler_records import WrestlerRecords, MODERN
from koctool.model.wrestler_sound_match import CatalogueReader, Recording, stream_digest


def fields(game, rows):
    modern = game == MODERN
    for row in rows if modern else rows[1:3]:
        for i in range(2):
            bit = PROFILE_BITS[f'voice{i+1}'][0] if modern else 0
            pos = 0x7A if modern else 0x40+2*i
            yield row, Field('profile.voice1','','',(pos,),bit,16)
    for row in rows if modern else rows[3:7]:
        for i in range(4):
            cat, pos = (21+i,0x108+2*i) if modern else (19+i,0x48+2*i)
            yield row, Field(f'entrance.{cat}','','',(pos,),width=16)


def choices(details,key):
    if key == 'profile.voice1':
        return dict(details._options['voice1'])
    a = details.assets
    return {catalogue_sound_id(a.profile,r['source']):r['name'] for r in a.category(int(key.split('.')[1]))}


def clips(reader, key, code):
    d = reader.details
    profile = d.assets.profile
    data = list(reader.get(key,code).data)
    if key == ('entrance.24' if d.modern else 'entrance.22'):
        if code < ANNOUNCEMENT_BANKS[profile][0]:
            for speaker,_ in announcement_options(profile)[1:]:
                data.append(reader.get(key,code,announcer=speaker).data[0])
        elif d.modern:
            from koctool.model.afs_import import current_entries
            o = reader.owner
            takes = variants.take_indices(current_entries(o.path,pre.AFS,o.edits,o.files),code)
            for speaker in (1,2,3):
                idx = variants.playback_index(code,speaker,takes)
                data.append(reader.read('KC2FIRE.AFS',(idx,))[0] if idx is not None else variants.silence())
        o = reader.owner
        addr = pre.address(profile,code,o.path,o.edits,o.files)
        if addr:
            data.append(reader.read(addr[0],(addr[1],))[0])
    return tuple(data)


def collect(edit,owner,details,context):
    with CatalogueReader(owner,details) as reader:
        for row,f in fields(edit.game,edit.records):
            code = f.read(row)
            tag = f'{f.key}/{code}'
            if code == 65535 or tag in edit.sounds:
                continue
            context.check()
            name = choices(details,f.key).get(code) or f'Sound {code:04X}'
            audio = clips(reader,f.key,code)
            edit.sounds[tag] = [name,[edit.store(raw) for raw in audio]]


def append(owner,details,key,name,audio,template):
    if key == 'profile.voice1':
        kind = 'bank' if details.modern else 'vag'
        recording_key(kind,audio)
        Recording(kind,audio).pcm
        return install_voice(owner,details,template,name,audio,{})
    if not details.modern and key == 'entrance.22' and len(audio)>1:
        raise ValueError('This Red/Green ring call has different announcer banks. Restore matching calls before importing.')
    cat = EditTextCatalogue(owner.assets)
    stages,exe,new,_ = prepare_add(cat,key,template,name,owner.path,owner.edits,owner.files)
    archive,(index,),kind = sound_target(details,key,new)
    for path,edit,plan in stages:
        if path == '/DATA/'+archive:
            changes = dict(edit.replacements)
            for i,raw in enumerate(audio):
                if kind == 'stream':
                    stream_digest(raw)
                elif not raw or len(raw)%16:
                    raise ValueError('Invalid entrance audio.')
                if i == 0:
                    idx = index
                    old = changes[idx]
                    filename,refs = old.filename,old.row_keys
                else:
                    if key != 'entrance.24' or not details.modern:
                        raise ValueError('Unexpected extra sound.')
                    idx = max(len(edit.base.entries),max(changes)+1)
                    if idx >= 32767:
                        raise ValueError('No room for an additional announcement.')
                    filename = f'kr{new:04x}{i}.adx' if i<4 else f'kpre{new:04x}.adx'
                    refs = () if i<4 else (('sound',pre.KEY,new),)
                value = prepare_replacement(edit.base,idx,raw,'Store uncompressed','Wrestler edit audio',edit.game)
                changes[idx] = replace(value, asset_data=raw, filename=filename, row_keys=refs,
                                       creation=(value.data,value.uncomp_size,value.comp_flag))
            edit = replace(edit,replacements=changes)
            plan = build_archive(edit.base,changes,edit.game)
        owner.edits[path],owner.files[path] = edit,plan
        if path == owner.assets.text.iso_key:
            owner.assets.text.install(edit.replacements)
    owner.assets.executable = owner.assets.palette_engine.exe = exe
    return new


def fingerprint(kind, audio):
    """Compare all takes in order. Preserve stream loops and voice playback settings."""
    try:
        if kind in ('bank', 'vag'):
            return kind, recording_key(kind, audio)
        if kind == 'stream':
            return kind, tuple(stream_digest(raw) for raw in audio)
    except ValueError:
        # Some native Red/Green banks include non-ADX entries. Only reuse
        # exact bytes for unknown encodings. New slots still require validation.
        pass
    return 'raw', tuple(sha256(raw).digest() for raw in audio)


def resolve(edit, owner, details, key, code, context, assets):
    item = edit.sounds.get(f'{key}/{code}')
    if not isinstance(item,list) or len(item)!=2 or not isinstance(item[0],str) or not isinstance(item[1],list):
        raise ValueError(f'The file is missing {key} audio.')
    name,ids = item
    voice = key == 'profile.voice1'
    counts = (2,) if voice and details.modern else (1,)
    if key == ('entrance.24' if details.modern else 'entrance.22'):
        counts = (4,5) if details.modern else (1,len(announcement_options(edit.game))+1)
    if len(ids) not in counts or any(not isinstance(h,str) or h not in edit.blobs for h in ids):
        raise ValueError('The edit contains incomplete audio.')
    audio = tuple(edit.blobs[h] for h in ids)
    options = choices(details,key)
    ordered = sorted((v for v in options if v!=65535),key=lambda v:(v!=code,options[v]!=name,v))
    kind = sound_target(details, key, code)[2]
    signature = (key, fingerprint(kind, audio))
    if signature in assets.sounds:
        return assets.sounds[signature]
    with CatalogueReader(owner,details) as reader:
        for v in ordered:
            context.check()
            try:
                if not voice:
                    archive,indices,_ = sound_target(details,key,v)
                    if reader.read(archive,indices,limit=20)[0] != audio[0][:20]:
                        continue
                candidate = clips(reader,key,v)
                if candidate == audio or fingerprint(kind, candidate) == signature[1]:
                    return v
            except (ValueError,KeyError,IndexError):
                continue
    if not ordered:
        raise ValueError(f'No available template for {name}.')
    assets.require_new('sound', name)
    new = append(owner,details,key,name,audio,ordered[0])
    assets.sounds[signature] = new
    return new


def install(edit,owner,rows,context,assets):
    mapping = {}
    details = WrestlerRecords(owner.assets).details
    for row,f in fields(edit.game,rows):
        code = f.read(row)
        if code == 65535:
            continue
        tag = (f.key,code)
        if tag not in mapping:
            context.progress(f'Matching sound {len(mapping)+1} of {len(edit.sounds)}…')
            previous = owner.assets.executable
            mapping[tag] = resolve(edit,owner,details,*tag,context,assets)
            if previous is not owner.assets.executable:
                details = WrestlerRecords(owner.assets).details
        f.write(row,mapping[tag],restore=True)
