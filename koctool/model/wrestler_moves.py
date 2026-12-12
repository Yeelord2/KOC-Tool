"""Native move menu grouping and the Attack Type panel."""
import struct
import re
from koctool.model.wrestler_details import OFFENCE,clutch_group

II_CATEGORIES=('Strikes','Dash Moves','Counters','Corner Moves','Clutch Setup',
    *('Front Clutch' for _ in range(6)),*('Back Clutch' for _ in range(6)),
    'German Reversals','Face Up','Face Down','Clutch Pick-Up','Half Down','Kneeling',
    'All Fours','Top Rope','Outside Dives','Apron','Rope Grapples','Ground Clutches',
    'Ground Reversals','Catches','Double Team','Taunts','Entrance','Post-Match Taunts')
# II EE 18D740's 31-way icon dispatcher (table 3ABA90). A direction or
# R1 prefix is distinct from a plain face-button combination.
BUTTONS={0:('square',),1:('cross',),2:('circle',),3:('triangle',),
    4:('square','cross'),5:('triangle','circle'),
    6:('square','cross','spirit'),7:('triangle','circle','spirit')}
BUTTONS.update({i+8:('direction','plus',*BUTTONS[i]) for i in range(8)})
BUTTONS[15]=('direction','plus','cross','circle','spirit')
BUTTONS.update({i+16:('R1','plus',*BUTTONS[i]) for i in range(8)})
BUTTONS.update({24:('R1',),25:('R2',),26:('R2','plus','direction'),
    27:('stick_up',),28:('stick_left',),29:('stick_right',),30:('stick_down',),999:()})
# EE 18E318..18E3AC: IDs 27..30 draw sprites 13,11,12,14. The native
# taunt rows use IDs 28,30,29,27: Left, Down, Right, Up on the right stick.
BUTTON_TEXT={'square':'□','cross':'×','circle':'○','triangle':'△','direction':'Direction','plus':'+','spirit':'Spirit'}
BUTTON_TEXT.update({f'stick_{direction}':f'{arrow} (Right stick)' for direction,arrow in
                    (('up','↑'),('left','←'),('right','→'),('down','↓'))})
INPUTS={k:' '.join(BUTTON_TEXT.get(t,t) for t in v) for k,v in BUTTONS.items()}
MOVE_SKILLS=((0,'None'),(1,'Finisher'),(2,'Skill 1'),(3,'Skill 2'),(4,'Skill 3'),(5,'Skill 4'))


def button_parts(details,button):
    # Red EE 27BE90's bit flags retain triangle/circle for direction + soul.
    if not details.modern and button==15:return ('direction','plus','triangle','circle','spirit')
    return BUTTONS.get(button,())


def category_id(details,field):
    if field.key.startswith(('move.','move_modifier.','move_skill.')):
        row=details.move_rows[int(field.key.split('.')[1])]
        return row[3] if details.modern else row[1][0]
    if not details.modern and field.key.startswith('clutch_transition.'):return 25
    return 'finishers' if field.key.startswith('finisher.') else field.group


def categories(details,fields,values=None):
    result={}
    for field in fields:
        if field.section!='MOVES':continue
        cat=category_id(details,field)
        if cat in result:continue
        label=II_CATEGORIES[cat] if details.modern and isinstance(cat,int) else details.move_kind_names[cat] if isinstance(cat,int) else field.group
        result[cat]=category_label(details,cat,label,values=values)
    # Both menus walk category IDs: II EE 169878/169920; Red 15DDD0.
    # Derived clutch transitions belong at category 25, not after the taunts.
    result=dict(sorted(result.items(),key=lambda item:(not isinstance(item[0],int),item[0])))
    return result


def legacy_category_string_index(details,category,values=None):
    """Red EE 1612E8 / Green 1626C0: runtime category captions are indexed text.

    Category record +28 is a clutch dependency, not part of its name.
    Fixed pages use groups 0 / 22. A wrestler's configurable pages use the
    chosen parent clutch; the text catalogue uses the fixed front/back names.
    """
    if details.modern or not isinstance(category,int):return None
    dependency=details.move_category_dependencies[category]
    if dependency==0:return None
    if dependency in (-1,-2):group=0 if dependency==-1 else 22
    else:
        group=int((values or {}).get(f'move.{dependency}',0 if dependency<117 else 22))&255
        if group==255:group=-1
    if not -1<=group<34:group=-1
    return (1747 if details.assets.profile=='SLPM_652.06' else 1519)+group


def category_label(details,category,label=None,*,values=None):
    index=legacy_category_string_index(details,category,values)
    if index is not None:return details.strings[index]
    if label is not None:return label
    return II_CATEGORIES[category] if details.modern else details.move_kind_names[category]


def category_buttons(details,category):
    """Use the same Clutch Setup row as the game's category icon renderer.

    EE 169040 selects row (category - 5) of category 4 and draws its +1E
    button ID. Both sides run R1 + square, cross, circle, triangle, square /
    cross, triangle / circle; the dependent move slots keep their native IDs.
    """
    if not details.modern:
        if not isinstance(category,int):return ()
        dependency=details.move_category_dependencies[category]
        # Red EE 161408 / Green 1627E0 dispatch on category +28.
        # These category icons are independent of the setup situation input.
        if dependency in (-1,-2):return BUTTONS[3]
        if 112<=dependency<122:return BUTTONS[(0,1,2,4,5)[(dependency-112)%5]]
        return ()
    if not isinstance(category,int) or not 5<=category<=16:return ()
    parents=[row for row in details.move_rows if row[3]==4]
    return BUTTONS.get(parents[category-5][2],())


def input_label(details,field):
    if not field.key.startswith('move.'):return field.label
    row=details.move_rows[int(field.key.split('.')[1])]
    name,button=(row[0],row[2]) if details.modern else (row[0],details.move_buttons[int(field.key.split('.')[1])])
    button_text=' '.join(BUTTON_TEXT.get(t,t) for t in button_parts(details,button))
    if any(char in name for char in '□×○△'):return name
    return (name+'  '+button_text).strip()


def input_parts(details,field):
    if not field.key.startswith('move.'):return field.label,()
    row=details.move_rows[int(field.key.split('.')[1])]
    name,button=(row[0],row[2]) if details.modern else (row[0],details.move_buttons[int(field.key.split('.')[1])])
    if details.modern and 5<=row[3]<=16:
        # Most clutch menu rows store only an icon. The selected clutch's
        # name is resolved while building the field's dependent move options.
        name=field.group.rsplit(' · ',1)[-1]
    elif not details.modern and row[1][2]==112:
        name=field.group.rsplit(' · ',1)[-1]
    else:
        # A few menu rows duplicate the input glyph in their text. Keep all
        # controller artwork in the dedicated input column, including R 1.
        name=re.sub(r'(?:\s*[□×○△＋+]\s*|\s*[RＲ]\s*[1１]\s*)+$','',name).strip()
        if not name:
            cat=category_id(details,field)
            name=II_CATEGORIES[cat] if details.modern else details.move_kind_names[cat]
    return name,button_parts(details,button)


def inactive_clutch(details,key,values):
    """A saved 0xFF setup has no dependent move menu in Red/Green."""
    if details.modern or not key.startswith('move.'):return False
    meta=details.move_rows[int(key.split('.')[1])][1]
    return meta[2]==112 and 112<=meta[3]<122 and (int(values[f'move.{meta[3]}'])&255)==255


def logic_action_label(details,field,label):
    """COM clutch rows use the selected clutch, including both soul inputs."""
    cat=category_id(details,field)
    if details.modern and isinstance(cat,int) and 5<=cat<=16:
        return input_parts(details,field)[0]
    if not details.modern and field.key.startswith('move.'):
        meta=details.move_rows[int(field.key.split('.')[1])][1]
        if meta[2]==112 and 112<=meta[3]<122:return input_parts(details,field)[0]
    if not label.strip(' □×○△ＲR１２12＋+'):
        return input_parts(details,field)[0]
    return label


def matching_moves(details,values,index):
    """II EE 163F98/1638E8: match within a situation and its native links.

    Local IDs are not global move identities. In particular dash, front/back
    clutches and ground clutches have explicit cross-menu relationships.
    """
    if not details.modern:
        from koctool.model.wrestler_legacy_moves import matching_moves as legacy_matching_moves
        return legacy_matching_moves(details,values,index)
    if not int(values.get(f'move.{index}',0)):return (index,)
    rows=details.move_rows;cat,group=rows[index][3:5]
    parents=[i for i,r in enumerate(rows) if r[3]==4]
    def clutch(c):return int(values.get(f'move.{parents[c-5]}',0))
    def resolved(i):
        c=rows[i][3]
        return clutch_group(c,sum(r[3]==c for r in rows[:i]),clutch(c)) if 5<=c<=16 else rows[i][4]
    candidates={i for i,r in enumerate(rows) if r[3:5]==(cat,group)}
    if 8<=index<=15:candidates.update(range(8,16))
    elif 5<=cat<=16:
        setup=clutch(cat);side=range(5,11) if cat<11 else range(11,17)
        candidates.update(i for i,r in enumerate(rows) if r[3] in side and clutch(r[3])==setup)
        ground=range(222,229) if cat<11 and 21<=setup<=26 else range(229,236) if cat<11 and setup==27 else range(236,243) if cat>=11 and 9<=setup<=11 else range(243,250) if cat<11 and setup==28 else ()
        candidates.update(ground)
    elif 222<=index<250:
        block=(index-222)//7
        side=range(11,17) if block==2 else range(5,11)
        def linked(c):
            v=clutch(c)
            return (21<=v<=26,v==27,9<=v<=11,v==28)[block]
        candidates.update(i for i,r in enumerate(rows) if r[3] in side and linked(r[3]))
    source=int(values[f'move.{index}']);source_group=resolved(index)
    def normalized(group,value):
        # Group 74 has two extra R1 transitions absent from group 54.
        return (-1 if 25<=value<=26 else value-2 if 27<=value<114 else value) if group==74 else value
    return tuple(i for i in sorted(candidates) if i<len(rows) and
        (normalized(source_group,source)==normalized(resolved(i),int(values.get(f'move.{i}',0)))
         if {source_group,resolved(i)}=={54,74} else source==int(values.get(f'move.{i}',0))))


def move_skill(values,index,details=None):
    """The five references at record +2C3 become runtime flags at EE 114FFC."""
    if details is not None and not details.modern:
        flags=int(values.get(f'move_skill.{index}',0))
        return next((skill for mask,skill in ((16,1),(1,2),(2,3),(4,4),(8,5)) if flags&mask),0)
    linked={i+1 for i in matching_moves(details,values,index)} if details else {index+1}
    return next((n+1 for n in range(5) if int(values.get(f'finisher.{n}',0)) in linked),0)


def assign_move_skill(values,index,skill,details=None):
    """Reassign a global marker without touching move IDs or voice bits."""
    if details is not None and not details.modern:
        from koctool.model.wrestler_legacy_moves import assign_skill
        return assign_skill(details,values,index,skill)
    if skill not in dict(MOVE_SKILLS) or not 0<=index<285:
        raise ValueError('Choose an available move skill.')
    linked={i+1 for i in matching_moves(details,values,index)} if details else {index+1}
    changes={f'finisher.{n}':0 for n in range(5)
             if int(values.get(f'finisher.{n}',0)) in linked and n!=skill-1}
    if skill:changes[f'finisher.{skill-1}']=index+1
    return changes


def available_move_skills(details,values,index):
    """Markers this move can take without taking one from another move: free ones and its own."""
    if details is not None and not details.modern:
        from koctool.model.wrestler_legacy_moves import available_skills
        return available_skills(details,values,index)
    linked={i+1 for i in matching_moves(details,values,index)} if details else {index+1}
    return tuple(n+1 for n in range(5) if int(values.get(f'finisher.{n}',0)) in (0,*linked))


def skill_holders(details,values):
    """{skill: move index} for every assigned marker (II: the stored move; Red/Green: the first flagged)."""
    if details is not None and not details.modern:
        result={}
        for skill,mask in enumerate((16,1,2,4,8),1):
            holder=min((int(k.split('.')[1]) for k,v in values.items()
                        if k.startswith('move_skill.') and int(v)&mask),default=None)
            if holder is not None:result[skill]=holder
        return result
    return {n+1:int(values.get(f'finisher.{n}',0))-1 for n in range(5) if int(values.get(f'finisher.{n}',0))>0}


def can_assign_move_skill(details,key,values):
    # EE 1633D8 excludes empty moves, clutch setup/pick-up and taunts.
    if not details.modern:
        return key.startswith('move.') and f'move_skill.{key.split(".")[1]}' in values and int(values[key])>0
    if not key.startswith('move.'):return False
    cat=details.move_rows[int(key.split('.')[1])][3]
    return cat not in (4,20,32,33,34) and int(values[key])>0


def attack_info(details,key,value,values):
    """II 1656C8 -> 118F50; displayed ratings are the wrestler's offence.

    file2007: 4-byte directories, 8-byte move refs, 60-byte move definitions.
    Definition +5 high/low nibbles are main/sub types. EE 169190 reads the
    wrestler's corresponding rating; 169248/25D0D0 derive breathing by style.
    """
    if not details.modern:
        from koctool.model.wrestler_legacy_moves import attack_info as legacy_attack_info
        return legacy_attack_info(details,key,value,values)
    if not key.startswith('move.'):return None
    index=int(key.split('.')[1]);name,slot,button,cat,group=details.move_rows[index]
    if cat in (4,32,33,34) or not value:return None
    if 5<=cat<=16:
        parents=[i for i,r in enumerate(details.move_rows) if r[3]==4]
        clutch=int(values[f'move.{parents[cat-5]}'])
        ordinal=sum(r[3]==cat for r in details.move_rows[:index])
        group=clutch_group(cat,ordinal,clutch)
    data=details.assets.text.read(2007)
    count,total,definitions,_=struct.unpack_from('<4I',data)
    group+=1
    if not 0<=group<count:return None
    n,first=struct.unpack_from('<2H',data,16+group*4)
    if not 0<=value<n:return None
    refs=16+count*4;definition=struct.unpack_from('<H',data,refs+(first+value)*8+4)[0]
    if definition>=definitions:return None
    types=data[refs+total*8+definition*60+5];main,sub=types>>4,types&15
    def describe(t):return (OFFENCE[t],str(values.get(f'parameter.0.{t}','—'))) if t<len(OFFENCE) else ('—','—')
    style=int(values.get('profile.fight_style',0))
    grade=details.executable(0x3D4A90+main*26+style,1)[0] if main<11 and 0<=style<26 else 255
    # The trailing type indices let callers caption the types (the classic panel reads the first five).
    return (*describe(main),*describe(sub),'ABCDE'[grade] if grade<5 else '—',main,sub)
