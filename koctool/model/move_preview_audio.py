"""Authored wrestler-voice cues, synchronized to the move's phase timeline."""
import struct
import numpy as np


def voice_cues(sequence,actor=0):
    # II 114330/114400 routes event 0033 to the selected Voice 1/2.
    # Red/Green carry the same event ID in the low 12 bits of kind 2.
    cues=[]
    for phase in sequence.phases:
        index=phase.clips.get(actor)
        if index is None:continue
        clip=sequence.items[index];motion=sequence.motions[index]
        if not motion.secondary_offset:continue
        data=motion.decoded[motion.secondary_offset:]
        for timeword,payload in struct.iter_unpack('<HH',data):
            if clip.legacy:frame,kind,identity=timeword,payload>>12,payload&4095;wanted=2
            else:frame,kind,identity=timeword&4095,timeword>>12,payload;wanted=1
            if kind==wanted and identity==0x33 and frame<=motion.last_frame:
                cues.append(phase.start+frame)
    return tuple(cues)


def prepare_voice_track(source,details,sequence,index,values,cancelled):
    voice=int(values.get(f'move_modifier.{index}',0))
    if voice not in (1,2):return None
    key=f'profile.voice{voice}';identity=int(values.get(key,65535))
    cues=voice_cues(sequence)
    if not cues or identity==65535:return None
    from koctool.model.wrestler_audio import prepare_audio
    audio=prepare_audio(details,key,identity,source.path,source.edits,source.files,cancelled)
    if audio is None:return None
    pcm,rate=audio
    length=int(np.ceil(sequence.last_frame/60*rate))+1
    if length>rate*600:raise ValueError('Voice preview exceeds ten minutes.')
    timeline=np.zeros((length,pcm.shape[1]),dtype=np.int16)
    for frame in cues:
        start=round(frame/60*rate);end=min(length,start+len(pcm))
        # The game's same actor voice channel replaces an earlier voice.
        timeline[start:]=0
        timeline[start:end]=pcm[:end-start]
    return timeline,rate,cues
