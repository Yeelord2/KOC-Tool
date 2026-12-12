"""Probability-preserving COM tree conversion and explicit engine adaptations."""
from fractions import Fraction
from koctool.model.wrestler_logic import menus
from koctool.model.wrestler_logic_conversion import ROOTS, DAMAGE, normal, action_pairs

TAUNTS = ((386, 395), (392, 400), (398, 405), (404, 410), (410, 415), (416, 420))


def rounded(values, total=None):
    """Largest-remainder rounding, keeping the distribution total."""
    values = [Fraction(v) for v in values]
    if any(v < 0 for v in values):raise ValueError('Negative COM probability.')
    total = round(sum(values)) if total is None else total
    result = [v.numerator // v.denominator for v in values]
    for i in sorted(range(len(values)), key=lambda i: (values[i] - result[i], -i), reverse=True)[:total-sum(result)]:
        result[i] += 1
    if sum(result) != total or any(v > 100 for v in result):raise ValueError('Invalid COM distribution.')
    return result


def at(group, values, damage):
    for label, fields in zip(group.conditions, group.fields):
        band = DAMAGE.get(normal(label))
        if band is None:raise ValueError('Unknown native COM damage band.')
        if damage in band:
            row = [Fraction(values[f.key]) for f in fields]
            if any(v < 0 or v > 100 for v in row) or sum(row) > 100:
                raise ValueError('Source COM percentages are invalid.')
            return row
    available=[d for label in group.conditions for d in DAMAGE[normal(label)]]
    return at(group,values,min(available,key=lambda d:abs(d-damage)))


def put(group, rows, write):
    for label, fields in zip(group.conditions, group.fields):
        band = DAMAGE.get(normal(label))
        if band is None:raise ValueError('Unknown destination COM damage band.')
        values = rounded([sum(rows[d][i] for d in band) / len(band) for i in range(len(fields))])
        for field, value in zip(fields, values):write(field.key, value)


def transfer(sd, td, sf, tf, sv, source_data, write, add, check):
    from koctool.model.wrestler_import_conversion import situations
    legacy, modern = (td, sd) if sd.modern else (sd, td)
    lf, mf = (tf, sf) if sd.modern else (sf, tf)
    _, lg = menus(legacy, lf.values()); _, mg = menus(modern, mf.values())
    if len(lg) != 113 or len(mg) != 117:raise ValueError('Unrecognized cross-game COM menu layout.')
    sg, tg = (mg, lg) if sd.modern else (lg, mg)
    slots = situations(legacy, modern)
    slots.update({-1:39, -2:45, **{206+i:159+i for i in range(5)}})
    source_seen, target_seen, queue = set(), set(), list(ROOTS) + [(457,490)]
    visited = set()
    for old, new in TAUNTS:
        left, right = lg[old], mg[new]; child = lg[left.actions[1].next_group]
        pairs = action_pairs(child, right, slots)
        if len(pairs) != 4:raise ValueError('Taunt action layout changed.')
        if not sd.modern:
            rows = []
            for d in range(4):
                root, selected = at(left, sv, d), at(child, sv, d)
                row = [Fraction(0)] * 5
                for i, j in pairs.items():row[j] = root[1] * selected[i] / 100
                row[0] = root[0] + root[1] * (100-sum(selected)) / 100
                rows.append(row)
            put(right, rows, write)
            source_seen.update((old,child.first)); target_seen.add(new)
        else:
            root_rows, child_rows = [], []
            for d in range(4):
                row = at(right, sv, d); yes = sum(row[j] for j in pairs.values())
                root_rows.append([row[0],yes])
                child_rows.append([row[pairs[i]]*100/yes if yes else Fraction(25) for i in range(4)])
            put(left, root_rows, write); put(child, child_rows, write)
            source_seen.add(new);target_seen.update((old,child.first))
        add('COM logic', new if sd.modern else old, 'Taunt decision tree', 'Adapt', old if sd.modern else new,
            'Convert the taunt/no-taunt branch and four button choices together. Round percentages while preserving their total.')
    # Tag/assist timing is an enum in Red/Green and a damage-dependent COM choice in II.
    for key, first in (('skill.tag',540),('skill.cut',542)):
        group=mg[first]
        if not sd.modern:
            value=sv[key]
            if value not in (0,1,2):raise ValueError('Unknown legacy tag/assist timing.')
            early=100-50*value
            put(group, [[Fraction(early),Fraction(100-early)]]*4, write);target_seen.add(first)
            add('COM logic',value,sf[key].label,'Adapt',first,
                f'Use {early}% early and {100-early}% late timing at every damage level.')
        else:
            early=sum(at(group,sv,d)[0] for d in range(4))/4
            value=min((0,1,2),key=lambda v:(abs(100-50*v-early),abs(v-1)))
            write(key,value);source_seen.add(first)
            add('Skills',first,tf[key].label,'Adapt',value,
                f'Mean early-timing probability {float(early):g}% becomes the closest Slow/Normal/Fast setting.')
    for old,new in queue:
        check()
        if (old,new) in visited:continue
        visited.add((old,new))
        left,right=lg[old],mg[new]
        pairs=action_pairs(left,right,slots)
        for i,j in pairs.items():
            a,b=left.actions[i].next_group,right.actions[j].next_group
            if a is not None and b is not None:queue.append((a,b))
        source,target=(right,left) if sd.modern else (left,right)
        if target.first in target_seen:continue
        actions={j:i for i,j in pairs.items()} if sd.modern else pairs
        source_seen.add(source.first);target_seen.add(target.first)
        rows=[];adapted=len(actions)!=len(source.actions) or len(set(actions.values()))!=len(target.actions)
        for damage in range(4):
            src=at(source,sv,damage);row=[Fraction(0)]*len(target.actions)
            for i,j in actions.items():row[j]+=src[i]
            lost=sum(src[i] for i in range(len(src)) if i not in actions)
            if lost:
                # Preserve relative preferences among the retained choices.
                total=sum(row)
                if total:row=[v*(total+lost)/total for v in row]
                else:
                    indices=list(actions.values()) or list(range(len(row)))
                    for j in indices:row[j]=lost/len(indices)
            rows.append(row)
        put(target,rows,write)
        merged=any(len({tuple(rows[d]) for d in DAMAGE[normal(label)]})>1 for label in target.conditions)
        add('COM logic',source.first,source.label,'Adapt' if adapted or merged else 'Copy',target.first,
            ('Map shared actions; newly added choices start at zero. Redistribute removed choices proportionally among the retained actions. ' if adapted else
             'Map corresponding actions and native damage conditions. ') +
            ('Average damage bands that the destination combines; preserve percentage totals after rounding.' if merged else ''))
    # Remaining native branches get a documented closest decision distribution.
    # Do not borrow any percentages from the destination starter wrestler.
    derived = ({13:27,425:392,430:386,435:482,440:487,445:492,450:497,455:502}
               if not sd.modern else {295:315,297:321,319:324,512:546})
    for first,group in tg.items():
        if first in target_seen:continue
        check();candidate=sg.get(derived.get(first,-1))
        rows=[]
        # Match remaining child decisions by their selectable moves/buttons.
        def paired(src):
            p=action_pairs(group,src,slots) if sd.modern else action_pairs(src,group,slots)
            return {j:i for i,j in p.items()} if sd.modern else p
        candidates=[(len(paired(src)), -src.first,src,paired(src)) for src in sg.values()]
        if candidate is None:
            score,_,best,p=max(candidates,key=lambda x:x[:2])
            candidate=best if score==len(group.actions) and score else None
        mapping=paired(candidate) if candidate else {}
        if candidate and mapping:
            for damage in range(4):
                row=[Fraction(0)]*len(group.actions);src=at(candidate,sv,damage)
                for i,j in mapping.items():row[j]+=src[i]
                rows.append(row)
            detail=f'Use the corresponding action preferences from source COM group {candidate.first:04X} in this destination-only context; extra choices start at zero.'
        else:
            # Explicit neutral behavior for an engine-only decision.
            neutral=next((i for i,a in enumerate(group.actions) if normal(a.label) in
                ('何もしない','しない','アピールしない','登らない','拾わない','振らない')),None)
            row=[Fraction(0)]*len(group.actions)
            if neutral is not None:row[neutral]=100
            else:row=[Fraction(100,len(row))]*len(row)
            rows=[row]*4
            detail='No source counterpart: use no action when that option exists; otherwise use equal probabilities across the destination choices.'
        put(group,rows,write);target_seen.add(first)
        add('COM logic',candidate.first if candidate else None,group.label,'Adapt',first,detail)
    for first,group in sg.items():
        if first not in source_seen:
            add('COM logic',first,group.label,'Adapt',None,
                'This independent source decision has no matching destination branch. The destination uses its mapped parent decisions and native behavior.')

