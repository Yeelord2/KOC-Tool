"""COM menu mappings read from the loaded game's executable and text files.

II EE 0x115E00: (table[row] & 0xFFF) + condition * (table[row] >> 12).
Red menu file17/file18 (Green 19/20) supplies the equivalent byte bases.
"""
import struct
from dataclasses import dataclass
from itertools import groupby
from koctool.model.wrestler_details import Field,text

# Native condition types (Red file12 strings 1599..1618; II file1452 +34).
CONDITIONS=(('Low damage','Medium damage','High damage','Critical damage'),
            ('Low / medium damage','High damage','Critical damage'),
            ('Low / medium damage','High / critical damage'),('All damage levels',),('Critical damage',))


def condition_labels(kind,count):
    labels=CONDITIONS[kind]
    # Nested menus inherit their parent's damage columns (II Outside Dives).
    return labels if len(labels)==count else CONDITIONS[{4:0,3:1,2:2,1:4}[count]]


def legacy_condition_labels(schema,kind,count):
    start=1834 if schema.assets.profile=='SLPM_652.06' else 1599
    if len(CONDITIONS[kind])!=count:kind={4:0,3:1,2:2,1:4}[count]
    return tuple(schema.strings[start+kind*4:start+kind*4+count])


def modern_fields(schema,row):
    table=struct.unpack('<558H',schema.executable(0x3A8710,558*2))
    result=[];i=0;covered=set()
    while i<len(table):
        start=table[i]&4095;stride=table[i]>>12
        if not stride or i+stride>len(table):raise ValueError('Invalid COM logic mapping.')
        if any(table[i+k]!=(stride<<12|start+k) for k in range(stride)):raise ValueError('Invalid COM action group.')
        end=table[i+stride]&4095 if i+stride<len(table) else 1786
        if (end-start)%stride:raise ValueError('Invalid COM condition group.')
        for condition in range((end-start)//stride):
            labels=condition_labels(schema.logic_rows[i][1][1],(end-start)//stride)
            group=f'{i+1:03} · {schema.logic_rows[i][0]} · {labels[condition]}'
            for k in range(stride):
                index=start+condition*stride+k;covered.add(index)
                label=schema.logic_rows[i+k][0]
                result.append(Field(f'logic.{index}','COM LOGIC',f'{label} · {k+1}',
                    (row.name_offset+0x2CD+index*7//8,),bit=index*7%8,width=7,maximum=100,group=group))
        i+=stride
    if covered!=set(range(1786)):raise ValueError('Incomplete native COM logic mapping.')
    return result


def legacy_fields(schema,row,locations):
    result=[];actions=schema.logic_rows
    for start,items in groupby(enumerate(actions),key=lambda x:x[1][1][4]):
        items=list(items);first=items[0][0];stride=len(items)
        end=actions[first+stride][1][4] if first+stride<len(actions) else 1690
        if (end-start)%stride:raise ValueError('Invalid legacy COM condition group.')
        heading=next(((name,meta) for name,meta in schema.logic_groups if meta[2]<=first< meta[2]+meta[3]),None)
        title=heading[0] if heading else 'COM actions'
        # Nested move choices inherit their parent situation's damage columns.
        count=(end-start)//stride
        labels=legacy_condition_labels(schema,heading[1][1] if heading else 0,count)
        for condition in range((end-start)//stride):
            group=f'{first+1:03} · {title} · {labels[condition]}'
            for k,(_, (name,meta)) in enumerate(items):
                index=start+condition*stride+k
                result.append(Field(f'logic.{index}','COM LOGIC',f'{name} · {k+1}',
                    tuple(p+index for p in locations),maximum=100,group=group))
    return result


# II menu atlas files 1689..1692, indexed by file1452 +28/+2A.
SITUATIONS=('Away From Opponent','Opponent Dazed Or Winded','Front Grapple',
    'Back Grapple','In A German Clutch','Hammer Throw','Opponent Leaning In Corner',
    'Opponent Down','Top Rope Moves','Apron Dives','Opponent Outside Ring',
    'Rope Grapples','Taunts 1','Taunts 2','Ground Clutches','Catches',
    'Ground Reversals','Finishing Moves','Tag Match','Other')
VARIANTS={1:('Facing You','Facing Away'),5:('Throw Direction','Opponent Rebounding'),
    7:('Face Up','Face Down','Half Down','Kneeling','All Fours'),
    8:('Down Near Corner','Dazed Or Winded Near Corner'),
    9:('Down Near Ropes','Dazed Or Winded In Ring Centre'),
    11:('In Ring, Opponent On Apron','On Apron, Opponent In Ring'),
    12:('Opponent Dazed Or Winded','Opponent Down','Opponent Half Down','Opponent Kneeling',
        'Opponent On All Fours','Opponent Outside Ring','Away From Opponent','Opponent Taunting'),
    13:('After Skill 1','After Skill 2','After Skill 3','After Skill 4','After Finisher'),
    14:('Guard Position','Mount Position','Back Mount','Front Headlock'),
    15:('Arm Catch','Leg Catch'),
    16:('In Guard Position','In Mount Position','In Back Mount','In Front Headlock'),
    18:('Tag Timing','Save Timing','Double Team Moves'),
    19:('Breathing Timing','Drag To Centre','Escape Outside','Return To Ring',
        'Whip Into Barricade','Pick Up Weapons')}


@dataclass(frozen=True)
class LogicAction:
    label:str
    button:int
    move:int
    next_group:int|None


@dataclass(frozen=True)
class LogicGroup:
    first:int
    label:str
    conditions:tuple
    fields:tuple
    actions:tuple


@dataclass(frozen=True)
class LogicSituation:
    label:str
    groups:tuple
    variants:tuple=()
    root:int=-1          # II menu root (SITUATIONS / VARIANTS index); -1 for Red/Green
    variant_ids:tuple=() # II: each variant's index in VARIANTS[root]


def menus(schema,fields):
    """Keep native percentage locations while exposing the game's navigation.

    II EE 16AA30 indexes roots/variants/children using +28/+2A/+2C; +2E
    links an action to a child. Legacy action +48 stores a menu table index.
    Every Field is reused, including its original bit offset and save group.
    """
    grouped={}
    for field in fields:
        if field.section=='COM LOGIC':grouped.setdefault(field.group,[]).append(field)
    by_first={}
    for name,items in grouped.items():
        first=int(name.split(' · ',1)[0])-1
        by_first.setdefault(first,[]).append(tuple(items))
    groups={};situations=[]
    if schema.modern:
        children={schema.logic_rows[first][1][6]:first for first in by_first
                  if schema.logic_rows[first][1][6]!=9999}
        roots={}
        for first,conditions in by_first.items():
            meta=schema.logic_rows[first][1];actions=[]
            for name,m in schema.logic_rows[first:first+len(conditions[0])]:
                actions.append(LogicAction(name,m[0],m[2],children.get(m[7])))
            groups[first]=LogicGroup(first,schema.logic_rows[first][0],
                condition_labels(meta[1],len(conditions)),tuple(conditions),tuple(actions))
            if meta[4]!=9999:roots.setdefault(meta[4],[]).append((meta[5],first))
        for root,items in sorted(roots.items()):
            items.sort()
            variants=tuple(VARIANTS[root][variant] for variant,_ in items) if root in VARIANTS else ()
            situations.append(LogicSituation(SITUATIONS[root],tuple(first for _,first in items),variants,root,
                                             tuple(variant for variant,_ in items) if root in VARIANTS else ()))
    else:
        referenced={m[2] for _,m in schema.logic_rows if m[2]>=0}
        for menu,(label,meta) in enumerate(schema.logic_groups):
            first=meta[2]
            if first not in by_first:continue
            conditions=by_first[first];actions=[]
            for name,m in schema.logic_rows[first:first+len(conditions[0])]:
                target=schema.logic_groups[m[2]][1][2] if 0<=m[2]<len(schema.logic_groups) else None
                actions.append(LogicAction(name,m[0],m[1],target))
            groups[first]=LogicGroup(first,label,legacy_condition_labels(schema,meta[1],len(conditions)),
                                    tuple(conditions),tuple(actions))
            if menu not in referenced:situations.append(LogicSituation(label,(first,)))
    return tuple(situations),groups


def validate(output,fields,values,old):
    groups={fields[key].group for key in values if key.startswith('logic.') and str(values[key])!=str(old[key])}
    for group in groups:
        members=[f for f in fields.values() if f.section=='COM LOGIC' and f.group==group]
        total=sum(f.read(output) for f in members)
        if total>100:raise ValueError(f'COM logic percentages for {group} total {total}; the game allows at most 100.')
