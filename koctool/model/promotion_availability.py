"""Promotion gates in the native names table; names and roster order are preserved."""
from koctool.model.edit_text_catalogue import TextRef
from koctool.model.wrestler_availability import Row
from koctool.model.part_availability import state as part_state
from koctool.model.stable_records import StableRecords


def banks(c):
    result={}
    for bank in StableRecords(c.source).banks:
        result.setdefault(bank.names_file,bank.label.split(' · Scenario')[0])
    return tuple(result.items())


def rows(c,bank):
    store=StableRecords(c.source);native=next(b for b in store.banks if b.names_file==bank)
    return tuple(Row(r.id,r.name,dict(banks(c))[bank],TextRef('promotion_availability',bank,r.id),None,r.reserved)
                 for r in store.stables(native))


def position(c,ref,data):
    stride,offset,size=(40,39,1) if c.modern else (48,44,2)
    if ref.file not in dict(banks(c)) or len(data)<16 or (len(data)-16)%stride or not 0<=ref.index<(len(data)-16)//stride:
        raise ValueError('Invalid promotion availability record.')
    return 16+ref.index*stride+offset,size


def read_field(c,ref):
    data=c.source.read(ref.file);p,n=position(c,ref,data)
    return int.from_bytes(data[p:p+n],'little')


def write_field(c,ref,value,data):
    p,n=position(c,ref,data)
    from koctool.model.availability_values import valid_flag
    if not valid_flag(c.assets.profile,value,n,existing=(c.read(ref),c.default(ref))):
        raise ValueError('Choose Available, Hidden or Unlockable (the original game unlock).')
    out=bytearray(data);out[p:p+n]=value.to_bytes(n,'little');return bytes(out)


def state(flag,modern=True):return part_state(1,flag,modern)
def label(flag,modern=True):return {1:'Available',0:'Hidden',-1:'Unlockable'}[state(flag,modern)]
def mark(flag,modern=True):return {1:'\u2611',0:'\u2610',-1:'\u25a3'}[state(flag,modern)]
def flag_text(flag,modern=True):return f'{label(flag,modern)} ({flag:04X})'
