"""Validated native unlock indices, separate from option status bytes."""
from koctool.model.game_unlocks import SPECS

def unlock_values(profile, size=2):
    return tuple(range(4 if profile=='SLPM_656.02' else 3,min(SPECS[profile][2],1<<(8*size))))

def valid_flag(profile,value,size=2,existing=()):
    return type(value) is int and 0<=value<(1<<(8*size)) and value in (0,1,2,65535,*existing,*unlock_values(profile,size))

def policy(c,ref):
    if ref.kind=='referee_availability' or (ref.kind=='arena_availability' and c.modern):return (1,)
    if ref.kind=='arena_availability':
        # Red/Green arena overrides can express only available, hidden or the
        # native condition (Green 0040 for combined-disc choices).
        from koctool.model.legacy_arena_availability import native_flag
        native=native_flag(c.assets.profile,ref.extra,ref.index)
        return (native,) if native not in (0,0xFFFF) else ()
    size=2
    if c.modern and (ref.kind in ('promotion_availability','move_availability') or (ref.kind=='wrestler_availability' and ref.file!=1453)):size=1
    return unlock_values(c.assets.profile,size)

def cycle(owner,key,value,original,state,unlocks,hidden):
    memory=getattr(owner,'_unlock_choices',None)
    if memory is None:memory={};owner._unlock_choices=memory
    if state==-1:memory[key]=value;return hidden
    if state==0:return 0
    if not unlocks:return hidden  # No game-unlock value exists for this field.
    return memory.get(key,original if original in unlocks else unlocks[0])
