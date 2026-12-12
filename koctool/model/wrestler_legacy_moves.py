"""Red/Green saved move flags and native menu metadata."""
import json
import struct
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def script_tables():
    return json.loads(Path(__file__).with_name('legacy_move_tables.json').read_text(encoding='utf-8'))


def catalogue_indices(details,index):
    """All native name records usable by a move situation across clutch choices."""
    category,selector,group,dependency,_,_,limit=details.move_rows[index][1]
    if category<0:return ()
    kind=details.move_kinds[category][selector]
    groups={group}
    if group==112:
        if dependency in (-1,-2):groups={0 if dependency==-1 else 22}
        elif 112<=dependency<122:
            parent=details.move_rows[dependency][1]
            parent_kind=details.move_kinds[parent[0]][parent[1]]
            groups={ident&255 for _,k,g,ident,level,_ in details.move_catalog
                    if k==parent_kind and g==parent[2] and level<=parent[6] and ident&255!=255}
    # Negative kinds are real reversal families. Only the unused selectors
    # in the category directory use -1; the situation chooses the valid kind.
    return tuple(i for i,(_,k,g,_,level,_) in enumerate(details.move_catalog)
                 if k==kind and g in groups and level<=limit)


def attack_info(details,key,value,values):
    """Red 15F174/1606D4; script definition lookup follows 1D4DC8.

    Table addresses come from the native preview selector. Move definitions,
    parameter names and style compatibility are read from the open ISO.
    """
    if not key.startswith('move.') or not value:return None
    index=int(key.split('.')[1])
    kind,selector,group,dependency,_,_,limit=details.move_rows[index][1]
    native_kind=details.move_kinds[kind][selector]
    if native_kind>=110 or 112<=index<122:return None
    if group==112:
        group=0 if dependency==-1 else 22 if dependency==-2 else int(values.get(f'move.{dependency}',0))&255
    matches=[(i,row) for i,row in enumerate(details.move_catalog)
             if row[1]==native_kind and row[2]==group and (abs(row[3])&255)==value and row[4]<=limit]
    if not matches:return None
    green=details.assets.profile=='SLPM_652.06';disc='green' if green else 'red'
    record,row=matches[-1];kind,group,ident=abs(row[1]),row[2],row[3]
    if kind>=32:return None
    if ident<0:
        reverse=struct.unpack_from('<b',details.assets.text.read(10 if green else 9),16+record*64+58)[0]
        kind|=0x4000 if reverse==-1 else 0x8000
        ident=abs(ident) if reverse in (-1,0) else 0
    if kind&0x3fff==10 and group==2:group=0
    table=script_tables()[disc].get(f'{kind}:{group}')
    if not table:return None
    from koctool.model.legacy_move_pool import resolve_table
    table=resolve_table(details.assets.executable,details.assets.profile,table)
    read=details.executable
    address=struct.unpack('<I',read(table+ident*4,4))[0]
    if not address:return None
    seen=set();definition=None
    while address not in seen and len(seen)<128:
        seen.add(address);op,flags,jump,_,target=struct.unpack('<4BI',read(address,8));op&=63
        if op in (20,21):definition=read(target,3);break
        if op==36 or flags&12:break
        address+=jump*8 if op==24 else 8
    if definition is None:return None
    main,sub=definition[1:3];start=757 if green else 600
    def describe(t):
        return (details.strings[start+t],str(values.get(f'parameter.0.{t}','—'))) if t<11 else ('—','—')
    style=int(values.get('profile.fight_style',0));grade='—'
    if main<11 and 0<=style<26:
        amount=struct.unpack('<H',read((0x287D60 if green else 0x274378)+(style*12+main)*2,2))[0]
        grade={128:'A',192:'B',256:'C',384:'D',512:'E'}.get(amount,'—')
    return (*describe(main),*describe(sub),grade,main,sub)


def matching_moves(details,values,index):
    """Resolve local IDs through the legacy catalogue before sharing edits.

    Homing and rope dash use the same kind-10 definitions (groups 0 and 2).
    Clutch menus select their catalogue group from the current parent clutch;
    a matching number in an unrelated kind/group is a different move.
    """
    def identity(i):
        value=int(values.get(f'move.{i}',0))
        if not value:return None
        kind,selector,group,dependency,_,_,_=details.move_rows[i][1]
        if kind<0:return None
        native_kind=details.move_kinds[kind][selector]
        if native_kind>=110:return None
        if group==112:
            group=0 if dependency==-1 else 22 if dependency==-2 else int(values.get(f'move.{dependency}',255))&255
            if group==255:return None
        if native_kind==10 and group==2:group=0
        return native_kind,group,value
    source=identity(index)
    if source is None:return (index,)
    return tuple(i for i in range(len(details.move_rows)) if identity(i)==source)


def available_skills(details,values,index):
    """Skills (1 finisher, 2-5 skills 1-4) no other move holds; this move's own (and its matches') count."""
    masks=(16,1,2,4,8)
    linked=set(matching_moves(details,values,index))
    used=0
    for k,v in values.items():
        if k.startswith('move_skill.') and int(k.split('.')[1]) not in linked:used|=int(v)
    return tuple(skill for skill,mask in enumerate(masks,1) if not used&mask)


def assign_skill(details,values,index,skill):
    """Red 15D150 / 161590: unique skill marks, shared by matching menu moves."""
    key=f'move_skill.{index}'
    if skill not in range(6) or key not in values:raise ValueError('Choose an available move skill.')
    masks=(0,16,1,2,4,8);mask=masks[skill]
    linked={i for i in matching_moves(details,values,index) if f'move_skill.{i}' in values}
    changes={f'move_skill.{i}':mask for i in linked}
    if mask:
        changes.update({k:int(v)&~mask for k,v in values.items()
                        if k.startswith('move_skill.') and k not in changes and int(v)&mask})
    return changes
