"""Configuration referee status, editable with other Edit Mode lists."""
from koctool.model import referees
from koctool.model.edit_text_catalogue import TextRef
from koctool.model.wrestler_availability import Row
from koctool.model.edit_presets import Appearance
from koctool.model import arena_availability as status

def state(flag,modern=True):return status.state(flag,True)
def label(flag,modern=True):return status.label(flag,True)
def mark(flag,modern=True):return status.mark(flag,True)
def flag_text(flag,modern=True):return status.flag_text(flag,True)

def banks(c):return ((0,'Referees'),)
def rows(c,bank):
    backend=referees.for_profile(c.assets.profile)
    designs,_=backend.values(c.assets.executable)
    return tuple(Row(i,name,'Referees',TextRef('referee_availability',0,i),Appearance(name,1,0,0,designs[i],i,'Referees'))
        for i,name in enumerate(backend.names(c.assets.executable)))
def read_field(c,ref):
    backend=referees.for_profile(c.assets.profile)
    if not 0<=ref.index<backend.COUNT:raise ValueError('Invalid referee.')
    _,flags=backend.values(c.assets.executable)
    return backend.native_flags(c.assets.executable)[ref.index] if flags[ref.index]==255 else flags[ref.index]
def write_field(c,ref,value,exe):
    if type(value) is not int or value not in (0,1,2,c.read(ref),c.default(ref)):raise ValueError('Choose a supported referee status.')
    backend=referees.for_profile(c.assets.profile)
    designs,flags=backend.values(exe);flags=list(flags)
    native=backend.native_flags(exe)[ref.index]
    flags[ref.index]=255 if value==native or value==1 and c.assets.profile!='SLPM_656.02' else value
    return backend.configure(exe,designs,flags)
