"""Read the editor's selected sounds from the current project's archives."""
from contextlib import ExitStack
from pathlib import Path
import mmap
import struct

from koctool.archive.archive_injection import ArchivePlan,parse_archive
from koctool.archive.file_types import decoded_entry, decoded_plan_entry
from koctool.iso.inventory_reader import IsoImage
from koctool.codecs.audio_preview import decode_stream


ENTRANCE_BASES={21:0x1488,22:0x2232,23:0xEAB,24:0x1325}
LEGACY_SPEECH_BASES={False:{19:0xB88,21:0x1115,22:0xD82},
                     True:{19:0xCF3,21:0x164D,22:0xF63}}

RING_ANNOUNCER_NAMES = ('Hidekazu Tanaka', 'Ryu Nakata', 'Fumihito Kihara', 'Okkie Okita')

# The ring introduction uses separate banks for each announcer. The entrance
# call is a separate sound category and has no per-announcer selector.
# Red uses a +0x1C2 shift for Kihara. Green uses +0x23A and +0x474 for
# Kihara and Nakata, respectively. KOC2 selects its bases at EE 0x229610.
ANNOUNCEMENT_BANKS = {
    'SLPM_651.76': (175, (0xD82, None, 0xF44, None)),
    'SLPM_652.06': (266, (0xF63, 0x13D7, 0x119D, None)),
    'SLPM_656.02': (344, (0x1325, 0x18DC, 0x0BCE, 0x1BB9)),
}


def announcement_options(profile):
    _, bases = ANNOUNCEMENT_BANKS[profile]
    return [(i, name) for i, name in enumerate(RING_ANNOUNCER_NAMES) if bases[i] is not None]


def announcement_index(profile, value, announcer):
    limit, bases = ANNOUNCEMENT_BANKS[profile]
    if not 0 <= announcer < len(bases) or bases[announcer] is None:
        raise ValueError('This disc does not have a bank for that ring announcer.')
    if announcer and not 0 <= value < limit:
        raise ValueError('This custom announcement only has a Tanaka slot. Choose Hidekazu Tanaka.')
    return bases[announcer] + value


def catalogue_sound_id(profile, source):
    """Convert an entrance catalogue row to the stored 16-bit sound ID.

    II's catalogue starts with 0 = None, followed by one-based sound numbers.
    Red/Green already store the sound ID and use -1/0xFFFF for None.
    """
    return (source-(1 if profile=='SLPM_656.02' else 0))&65535


def audio_fields(details):
    categories=ENTRANCE_BASES if details.modern else (19,20,21,22)
    fields = {'profile.voice1','profile.voice2',*(f'entrance.{i}' for i in categories)}
    if details.modern:
        fields.add('crowd.chant')
    return fields


def legacy_source(details,key,value,*,announcer=0):
    """Zero-based archive indices from Red/Green's native preview dispatchers."""
    if announcer and key != 'entrance.22':
        raise ValueError('Announcer selection applies to ring announcements only.')
    green=details.assets.profile=='SLPM_652.06'
    prefix='KOC2' if green else 'KOC1'
    if key.startswith('profile.voice'):
        # Red EE 15CB18 / Green EE 15DEE8; these are VAG entries.
        from koctool.model.legacy_sound_additions import voice_layout
        base,_,_=voice_layout(details.assets.executable,details.assets.profile)
        return prefix+'SNDA.BIN',value+base
    category=int(key.split('.')[1])
    if category == 22:
        return prefix+'ACTU.BIN', announcement_index(details.assets.profile, value, announcer)
    if category==20:
        # Green EE 115778 selects the second wave archive from ID 138.
        return ('KOC2WAVE.BIN',value-138) if green and value>=138 else ('KOC1WAVE.BIN',value+1)
    # Red EE 156B38 / Green EE 157DA0.
    return prefix+'ACTU.BIN',LEGACY_SPEECH_BASES[green][category]+value


def read_archive_entries(path,archive,indices,edits,files):
    """Copy only selected payloads, including staged archive replacements."""
    key='/DATA/'+archive;edit=edits.get(key)
    if edit:
        from koctool.viewers.ArchivePreview import preview_payload
        result=[]
        for index in indices:
            replacement=edit.replacements.get(index)
            result.append((replacement.asset_data if replacement.asset_data is not None else
                preview_payload(replacement.data,len(replacement.data),replacement.uncomp_size,replacement.comp_flag))
                if replacement else decoded_entry(edit.base,index))
        return result
    baseline=files.get(key)
    if isinstance(baseline,ArchivePlan):
        return [decoded_plan_entry(baseline, i) for i in indices]
    from koctool.projects.file_replacement import FileReplacement
    if isinstance(baseline, FileReplacement):
        document = parse_archive(baseline.data)
        return [decoded_entry(document, i) for i in indices]
    with ExitStack() as stack:
        if baseline:
            handle=stack.enter_context(open(Path(baseline),'rb'))
            data=stack.enter_context(mmap.mmap(handle.fileno(),0,access=mmap.ACCESS_READ))
        else:
            iso=stack.enter_context(IsoImage(path))
            data=iso.view(next(e for e in iso.entries if e.path==key))
            stack.callback(data.release)
        document=parse_archive(data)
        try:return [decoded_entry(document,i) for i in indices]
        finally:del document


def voice_sample(header, body):
    from koctool.codecs.soundbank import sections
    vagi=next((s for s in sections(header) if s['name']=='Vagi'),None)
    if not vagi or struct.unpack_from('<I',header,vagi['offset']+12)[0]!=0:
        raise ValueError('Expected a single-sample wrestler voice bank.')
    record=vagi['offset']+struct.unpack_from('<I',header,vagi['offset']+16)[0]
    if not vagi['offset']+20<=record<=vagi['offset']+vagi['size']-8:
        raise ValueError('The voice bank has an invalid sample table.')
    start,rate=struct.unpack_from('<IH',header,record)
    if start%16 or start>=len(body) or not 1000<=rate<=192000:
        raise ValueError('The voice bank has invalid sample metadata.')
    return body[start:], rate


def decode_voice(header, body):
    from koctool.codecs.psx_adpcm import decode_headerless_psx_adpcm_mono
    sample, rate = voice_sample(header, body)
    # The final ADPCM frame can include a loop marker; previews play once.
    return decode_headerless_psx_adpcm_mono(sample, skip_bytes=16).reshape(-1, 1), rate


def prepare_audio(details,key,value,path,edits,files,cancelled,*,announcer=0):
    if key == 'entrance.pre':
        from koctool.model.pre_entrance_calls import preview
        return preview(details.assets.profile, value, path, edits, files, cancelled)
    if key not in audio_fields(details):raise ValueError('This sound is unavailable on the loaded disc.')
    if cancelled.is_set():return None
    if value==65535:return None
    if not details.modern:
        archive,index=legacy_source(details,key,value,announcer=announcer)
        data=read_archive_entries(path,archive,(index,),edits,files)[0]
        if cancelled.is_set():return None
        if archive.endswith('SNDA.BIN'):
            from koctool.codecs.vag import decode_vag_from_bytes
            pcm,rate,channels,_=decode_vag_from_bytes(data)
            return None if cancelled.is_set() else (pcm.reshape(-1,channels),rate)
        if archive.endswith('ACTU.BIN'):
            # The game's mono speech stream has a fixed 48 kHz SPU rate.
            from koctool.codecs.psx_adpcm import decode_headerless_psx_adpcm_mono
            pcm=decode_headerless_psx_adpcm_mono(data,skip_bytes=16)
            return None if cancelled.is_set() else (pcm.reshape(-1,1),48000)
        return decode_stream(data,cancelled)
    if announcer and key != 'entrance.24':
        raise ValueError('Announcer selection applies to ring announcements only.')
    if key == 'crowd.chant':
        from koctool.model.crowd_chants import preview
        return preview(details.assets.text, value)
    if key.startswith('profile.voice'):
        # II EE 196FD0 loads zero-based file (2 * saved voice ID + 5).
        # The following entry is the bank's body; Vagi stores its true rate.
        header,body=(details.assets.text.read(2*value+n) for n in (6,7))
        if cancelled.is_set():return None
        return decode_voice(header,body)
    # II EE 156C18: the four appearance selectors use separate AFS ranges.
    if key == 'entrance.24' and announcer:
        from koctool.model.pre_entrance_calls import FIRST_CUSTOM
        if value >= FIRST_CUSTOM:
            from koctool.model.announcement_variants import playback_index, take_indices
            from koctool.model.roster_audio import archives
            entries, _ = archives(path, edits, files)
            takes = take_indices(entries, value)
            index = playback_index(value, announcer, takes)
            if index is None:
                return None
        else:
            index = announcement_index('SLPM_656.02', value, announcer)
    else:
        index = ENTRANCE_BASES[int(key.split('.')[1])] + value
    data=read_archive_entries(path,'KC2FIRE.AFS',(index,),edits,files)[0]
    return decode_stream(data,cancelled)
