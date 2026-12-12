"""Append individual KOC2 motions without moving any existing archive IDs.

The first 208A MVS entries form bulk preload groups. Uncached playback uses
ID + 208A at EE 118D38, 118E14 and 118E54. An extra ID 208A therefore lives
at archive entry 4114, directly after both stock copies. No duplicate bank or
empty placeholders are needed. Metadata count is loaded from file07D7 at
118A78; allocation uses the archive's actual file length at 1189AC.

The inner motion decoder has two 64 KB buffers: the initializer at 291B60
allocates 10000 bytes at 291B9C and 291BE8 and stores the resulting pointers
at playback-state +18 and +34. Playback at 291F44 alternates those buffers.

This is an asset operation. A move still needs verified native definitions,
actor relationships, transitions and an editable catalogue entry.
"""
import struct
from dataclasses import replace
from pathlib import Path
from koctool.archive.archive_injection import prepare_replacement,build_archive,parse_archive
from koctool.projects.project_replacements import ArchiveEdit
from koctool.codecs.motion import parse_motion,rotation_tracks

MVS='/DATA/KC2FIRE.MVS'
BIAS=0x208A
NATIVE_LOADER=((0x118D38,0x24A5208A),(0x118E14,0x24A5208A),(0x118E54,0x24C6208A),
    (0x291B88,0x3C040001),(0x291B9C,0x0C0A2564),(0x291BA8,0xAE220018),
    (0x291BE8,0x0C0A2564),(0x291BEC,0x3C040001),(0x291BF4,0xAE220034),
    (0x291F44,0x0C0A28CE))


def check_native_loader(executable):
    """Verify the EE words this allocator relies on, mapping each virtual
    address through the ELF headers rather than a fixed load bias."""
    from koctool.model.edit_text_catalogue import executable_offset
    for address,expected in NATIVE_LOADER:
        try:offset=executable_offset(executable,address,4)
        except (ValueError,struct.error) as exc:
            raise ValueError('Unsupported native animation loading or decoding-buffer allocation.') from exc
        if struct.unpack_from('<I',executable,offset)[0]!=expected:
            raise ValueError('Unsupported native animation loading or decoding-buffer allocation.')


def prepare_add(source,payload,metadata):
    """Return staged MVS/text updates and the new native animation ID.

    Metadata is mandatory: its twelve playback bytes must come from a
    verified KOC2 animation. A guessed template would alter move behaviour.
    """
    a=source.assets
    if a.profile!='SLPM_656.02':raise ValueError('This allocator is for KOC2 individual motions.')
    check_native_loader(a.executable)
    if len(metadata)!=16 or any(metadata[:4]):raise ValueError('Animation metadata needs a zero runtime pointer and twelve native playback bytes.')
    motion=parse_motion(payload);rotation_tracks(motion)
    if len(motion.decoded)>0x10000:raise ValueError("The motion exceeds KOC2's native 64 KB decoding buffer.")
    directory=a.text.read(2008);count=struct.unpack_from('<I',directory)[0]
    if len(directory)!=16+count*16 or not BIAS<=count<32767:raise ValueError('Unsupported animation metadata count.')
    edit=source.edits.get(MVS);baseline=edit.baseline_replacement if edit else source.files.get(MVS)
    if edit:document=edit.base;changes=dict(edit.replacements)
    elif baseline:
        document=parse_archive(baseline.to_bytes() if hasattr(baseline,'to_bytes') else Path(baseline).read_bytes(),'koc2');changes={}
    else:
        from koctool.projects.project_replacements import _source_document
        document,_=_source_document(source.path,MVS,'koc2');changes={}
    if document.game_format is None:document=parse_archive(document.data,'koc2')
    index=max([len(document.entries),*(i+1 for i in changes)])
    if index!=BIAS+count:raise ValueError('Motion archive and metadata counts do not agree; no files were added.')
    replacement=prepare_replacement(document,index,payload,'Store uncompressed','Imported motion','koc2')
    changes[index]=replace(replacement,asset_data=payload,creation=(payload,len(payload),0),filename=f'file{index:04X}.bin')
    new_directory=bytearray(directory+metadata);struct.pack_into('<I',new_directory,0,count+1)
    from koctool.model.wrestler_import import snapshot,stage_text
    from koctool.model.wrestler_additions import defaults
    candidate=snapshot(a)
    base=bytearray(defaults(a.text,2008)+metadata);struct.pack_into('<I',base,0,count+1)
    if len(base)!=len(new_directory):raise ValueError('Animation creation defaults have a different count.')
    stage_text(candidate,{2008:bytes(new_directory)},{2008:bytes(base)})
    updates=[(MVS,ArchiveEdit(document,changes,'koc2',None,baseline),build_archive(document,changes,'koc2')),
        (a.text.iso_key,ArchiveEdit(a.text.document,candidate.text.replacements,a.text.game,None,a.text.baseline),build_archive(a.text.document,candidate.text.replacements,a.text.game))]
    return updates,count
