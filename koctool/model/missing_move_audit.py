"""Read-only conversion diagnostics for absent cross-family playable moves.

A successful skeletal conversion is never reported as a completed move.
Attack definitions, playback queues, branching and native transitions still
need verified compilation; no animation or roster is installed by this audit.
"""
import struct
from koctool.codecs.motion import convert_motion,parse_motion,conversion_compatibility
from koctool.codecs.motion_bundle import split


class MissingMoveAudit:
    def __init__(self,source,details,cancelled=None):
        self.source=source;self.details=details;self.cancelled=cancelled
        self.programs={};self.bundles={};self.clips={};self.modern=None

    def check(self):
        if self.cancelled is not None and self.cancelled.is_set():raise InterruptedError('Import cancelled.')

    def animation(self,key,payload,legacy,proposal,name):
        self.check()
        if key not in self.clips:
            try:
                compatibility=conversion_compatibility(parse_motion(payload,legacy=legacy),source_legacy=legacy,target_legacy=not legacy,target_capacity=0x10000)
                if not compatibility.ready:raise ValueError(' '.join(detail for _,detail in compatibility.issues))
                _,info=convert_motion(payload,source_legacy=legacy,target_legacy=not legacy,target_capacity=0x10000)
                self.clips[key]=(True,f'{info.tracks} skeletal tracks, {info.frames} frames, '
                    f'{info.decoded_bytes} decoded bytes; {info.changed_events} timed events converted. '
                    + ('Requires the verified 64 KB Red/Green buffer expansion. ' if not legacy and info.decoded_bytes>0x4000 else '')
                    + 'Stream conversion checked only. Playback metadata and complete move behavior are not installed.')
            except ValueError as exc:self.clips[key]=(False,str(exc))
        ok,detail=self.clips[key]
        identity=key[-1]
        proposal.add('Animation conversion',identity,name,'Checked' if ok else 'Blocked',None,detail)

    def add(self,index,value,values,proposal,name):
        self.check();sd=self.details
        try:
            if not sd.modern:
                from koctool.model.legacy_move_program import resolve,inspect
                key=resolve(sd,index,value,values)
                if key not in self.programs:self.programs[key]=inspect(self.source.assets,*key)
                program=self.programs[key]
                proposal.add('Move program conversion',value,name,'Blocked',None,
                    f'{len(program.instructions)} native instructions; {len(program.attack_definitions)} attack definitions '
                    f'of 40 bytes; {len(program.clips)} direct animation references. '
                    + (' '.join(program.unresolved)+' ' if program.unresolved else '')
                    + 'KOC2 needs its own 60-byte definition, playback metadata and actor transitions. Those mappings are not complete.')
                start=1479 if sd.assets.profile=='SLPM_652.06' else 1099
                for bank,clip in program.clips:
                    self.check()
                    if bank not in self.bundles:self.bundles[bank]=split(sd.assets.text.read(start+bank))
                    clips=self.bundles[bank]
                    if clip>=len(clips):raise ValueError(f'Animation {bank:04X}:{clip:04X} exceeds its native bank.')
                    self.animation((bank,clip),clips[clip],True,proposal,f'{name}: bank {bank:04X}, clip {clip:04X}')
            else:
                from koctool.model.move_animation_data import ModernMoves
                from koctool.model.wrestler_import_modern import group_for
                from koctool.model.wrestler_audio import read_archive_entries
                if self.modern is None:self.modern=ModernMoves(self.source)
                group=group_for(sd,values,index);move=self.modern.move(group,value)
                proposal.add('Move program conversion',value,name,'Blocked',None,
                    f'Native family {group:04X}: 60-byte definition and {len(move.animations)} animation references. '
                    'Red/Green require native bytecode, 40-byte attack definitions and actor playback queues; those mappings are not complete.')
                ids=[i for i in move.animations if i not in self.bundles]
                if ids:
                    src=self.source
                    data=read_archive_entries(src.path,'KC2FIRE.MVS',tuple(0x208A+i for i in ids),src.edits,src.files)
                    self.bundles.update(zip(ids,data))
                for clip in move.animations:
                    self.animation((clip,),self.bundles[clip],False,proposal,f'{name}: animation {clip:04X}')
        except (ValueError,IndexError,struct.error) as exc:
            proposal.add('Move program conversion',value,name,'Blocked',None,str(exc))
