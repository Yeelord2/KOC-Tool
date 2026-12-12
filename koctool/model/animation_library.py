"""All native animation IDs and atomic replacements of their runtime copies."""
from dataclasses import dataclass
import struct
from koctool.model.move_preview import Clip
from koctool.codecs.motion import parse_motion,rotation_tracks
from koctool.codecs.motion_bundle import split
from koctool.model.wrestler_audio import read_archive_entries


@dataclass(frozen=True)
class AnimationRow:
    bank:int
    identity:int
    label:str


class AnimationLibrary:
    def __init__(self,source):
        self.source=source;self.legacy=source.assets.profile!='SLPM_656.02';self.banks={}
        if self.legacy:
            self.start=1479 if source.assets.profile=='SLPM_652.06' else 1099
            rows=[]
            # The loader registers 67 assets, but banks 63–66 are model
            # geometry. Slots 4 and 60 are blank on both original discs.
            for bank in range(63):
                data=source.assets.text.read(self.start+bank)
                if not any(data):continue
                entries=split(data);self.banks[bank]=entries
                rows.extend(AnimationRow(bank,i,f'{bank:04X}:{i:04X} - Animation') for i in range(len(entries)))
            self.rows=tuple(rows)
        else:
            self.metadata=source.assets.text.read(2008);count=struct.unpack_from('<I',self.metadata)[0]
            if len(self.metadata)!=16+count*16:raise ValueError('Animation metadata is truncated.')
            self.rows=tuple(AnimationRow(0,i,f'{i:04X} - Animation') for i in range(count))

    def clip(self,row):
        raw=self.banks[row.bank][row.identity] if self.legacy else read_archive_entries(self.source.path,'KC2FIRE.MVS',(0x208a+row.identity,),self.source.edits,self.source.files)[0]
        metadata=b'' if self.legacy else self.metadata[16+16*row.identity:32+16*row.identity]
        return Clip(row.label,raw,self.legacy,0,metadata)

    def prepare_replace(self,row,payload):
        """Stage a replacement and any required native buffer patch atomically."""
        import copy
        from koctool.model.wrestler_import import Source,snapshot
        from koctool.model import legacy_motion_buffer as buffers
        motion=parse_motion(payload,legacy=self.legacy)
        if len(motion.decoded)>0x10000:raise ValueError('Animation exceeds the maximum 64 KB playback buffer.')
        a=snapshot(self.source.assets)
        if self.legacy and len(motion.decoded)>buffers.capacity(a.executable,a.profile):
            a.executable=buffers.install(a.executable,a.profile);a.palette_engine.exe=a.executable
        candidate=copy.copy(self)
        candidate.source=Source(a,self.source.path,dict(self.source.edits),dict(self.source.files))
        return (*candidate.replace(row,payload),a.executable)

    def prepare_add(self,payload,template_row,bank=None):
        """Stage a new animation ID; existing IDs and clips are never moved.

        KOC2 appends the clip to KC2FIRE.MVS (on-demand entries only, outside
        the preload groups) with the template clip's playback metadata.
        Red/Green append it to a motion bank (the template's, or `bank`),
        installing the 64 KB playback buffers when the clip needs them.
        Returns (updates, executable, row) where updates is a list of
        (iso_path, ArchiveEdit, ArchivePlan).
        """
        from koctool.model.wrestler_import import Source,snapshot
        motion=parse_motion(payload,legacy=self.legacy);tracks=rotation_tracks(motion,legacy=self.legacy)
        if len(tracks)!=len(self.clip(template_row).tracks()):
            raise ValueError('The new animation needs the same skeleton as the template animation.')
        if len(motion.decoded)>0x10000:raise ValueError('Animation exceeds the maximum 64 KB playback buffer.')
        a=snapshot(self.source.assets);work=Source(a,self.source.path,dict(self.source.edits),dict(self.source.files))
        if not self.legacy:
            from koctool.model.motion_additions import prepare_add
            metadata=self.metadata[16+16*template_row.identity:32+16*template_row.identity]
            updates,identity=prepare_add(work,payload,metadata)
            return updates,a.executable,AnimationRow(0,identity,f'{identity:04X} - Animation')
        from koctool.model import legacy_motion_buffer as buffers
        from koctool.model.wrestler_import import stage_text
        from koctool.model.wrestler_additions import defaults
        from koctool.codecs.motion_bundle import append
        from koctool.archive.archive_injection import build_archive
        from koctool.projects.project_replacements import ArchiveEdit
        bank=template_row.bank if bank is None else int(bank)
        if bank not in self.banks:raise ValueError('Choose an existing motion bank.')
        if len(motion.decoded)>buffers.capacity(a.executable,a.profile):
            a.executable=buffers.install(a.executable,a.profile);a.palette_engine.exe=a.executable
        capacity=buffers.capacity(a.executable,a.profile)
        number=self.start+bank;current=a.text.read(number);base=defaults(a.text,number)
        identity=len(split(current))
        if len(split(base))!=identity:raise ValueError('Animation creation defaults have a different clip count.')
        stage_text(a,{number:append(current,(payload,),capacity=capacity)},{number:append(base,(payload,),capacity=capacity)})
        if split(a.text.read(number))[identity]!=payload+bytes(-len(payload)%4):
            raise ValueError('The appended animation failed verification.')
        key=a.text.iso_key
        update=(key,ArchiveEdit(a.text.document,dict(a.text.replacements),a.text.game,None,a.text.baseline),
                build_archive(a.text.document,a.text.replacements,a.text.game))
        return [update],a.executable,AnimationRow(bank,identity,f'{bank:04X}:{identity:04X} - Animation')

    def replace(self,row,payload):
        motion=parse_motion(payload,legacy=self.legacy);tracks=rotation_tracks(motion,legacy=self.legacy)
        original=self.clip(row);old=original.motion()
        if len(tracks)!=len(rotation_tracks(old,legacy=self.legacy)):
            raise ValueError('The imported animation needs the same skeleton as the destination.')
        from koctool.model.legacy_motion_buffer import capacity
        if len(motion.decoded)>capacity(self.source.assets.executable,self.source.assets.profile):raise ValueError('Animation exceeds the game playback buffer.')
        a=self.source.assets
        from koctool.archive.archive_injection import prepare_replacement,build_archive,parse_archive
        from koctool.projects.project_replacements import ArchiveEdit
        if self.legacy:
            number=self.start+row.bank;raw=a.text.read(number);alignment=struct.unpack_from('<I',raw)[0]
            entries=list(split(raw));entries[row.identity]=payload
            pieces=[p+bytes(-len(p)%alignment) for p in entries];offsets=[];offset=0
            for p in pieces:offsets.append(offset);offset+=len(p)
            table=struct.pack('<2I',alignment,len(pieces))+struct.pack('<'+'I'*len(pieces),*offsets)
            encoded=table+bytes(-len(table)%alignment)+b''.join(pieces)
            verified=split(encoded)
            if any(verified[i]!=p for i,p in enumerate(split(raw)) if i!=row.identity):raise ValueError('Replacement changed another animation.')
            document=a.text.document;changes=dict(a.text.replacements);key=a.text.iso_key;baseline=a.text.baseline
            changes[number-1]=prepare_replacement(document,number-1,encoded,'Store uncompressed','Imported animation',a.text.game)
            game=a.text.game
        else:
            from koctool.projects.project_replacements import _source_document
            key='/DATA/KC2FIRE.MVS';edit=self.source.edits.get(key);baseline=edit.baseline_replacement if edit else self.source.files.get(key)
            if edit:document=edit.base;changes=dict(edit.replacements)
            elif baseline:
                from pathlib import Path
                document=parse_archive(baseline.to_bytes() if hasattr(baseline,'to_bytes') else Path(baseline).read_bytes(),'koc2');changes={}
            else:document,_=_source_document(self.source.path,key,'koc2');changes={}
            game='koc2'
            # Both the preloaded and on-demand copies must agree.
            indices=(row.identity,0x208a+row.identity) if row.identity<0x208a else (0x208a+row.identity,)
            if row.identity<0x208a:
                # Preload copies sit inside the two bulk groups (3222 and 5108
                # entries) that the game reads in one piece. A payload within
                # the original block keeps both groups' extents unchanged.
                limit=document.entries[row.identity].block_size
                if (len(payload)+127)//128*128>limit:
                    raise ValueError(f'Animation {row.identity:04X} is preloaded in a bulk group; its replacement can use at most '
                                     f'{limit:,} bytes (this one needs {len(payload):,}). Simplify it, or add it as a new animation.')
            for index in indices:changes[index]=prepare_replacement(document,index,payload,'Store uncompressed','Imported animation',game)
        return key,ArchiveEdit(document,changes,game,None,baseline),build_archive(document,changes,game)
