"""Remember applied KOC1 move decisions, with source and grapple context."""
import hashlib
import json
from pathlib import Path

from koctool.projects import app_settings
from koctool.model.wrestler_import_conversion import parent


def path():
    return Path(app_settings.CONFIG_FILE).with_suffix('.koc1-move-corrections.json')


def load():
    if not path().exists():return dict(version=1,rules={},sets={},origins={})
    value=json.loads(path().read_text(encoding='utf-8'))
    if value.get('version')!=1 or any(not isinstance(value.get(k),dict) for k in ('rules','sets')):
        raise ValueError('The saved KOC1 move corrections have an unsupported format.')
    value.setdefault('origins',{})
    if not isinstance(value['origins'],dict):raise ValueError('Invalid saved moveset origins.')
    return value


def save(value):
    destination=path();temporary=destination.with_suffix(destination.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(destination)


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def source_info(review):
    row=review.source_row
    return dict(name=row.appearance.name,game=review.source.assets.profile,
                file=row.appearance.file,roster=row.appearance.roster,attire=row.appearance.costume)


def set_key(review):
    info=source_info(review)
    # A pasted complete set is local to that source wrestler/attire and bank.
    # It must not turn a personal variant into a rule for every wrestler.
    values={k:v for k,v in review.sv.items() if k.startswith(('move.','move_modifier.','move_skill.','clutch_transition.'))}
    return digest([info['game'],info['file'],info['roster'],info['attire'],values])


def rule_key(review, entry):
    if entry.destination is None or entry.source is None and not entry.origin:return None
    source=entry.source if entry.source is not None else entry.source_parent
    source_parent=(entry.source_parent if entry.origin=='pickup' else
                   parent(review.source.details,source) if source is not None else None)
    target_parent=parent(review.target.details,entry.destination)
    values=review.final_values()
    return digest([review.source.assets.profile,entry.source,entry.origin,
                   review.sv.get(f'move.{source}') if source is not None else entry.source_name,
                   source_parent,review.sv.get(f'move.{source_parent}') if source_parent is not None else None,
                   entry.destination,target_parent,values.get(f'move.{target_parent}') if target_parent is not None else None])


def names(review, index, values, code):
    # Prefer the original labels, so a project translation does not invalidate
    # an otherwise identical native option. New options use current labels.
    reference=review.target_reference
    if reference is not None:
        from koctool.model.moveset_import import Review
        result=Review.direct_names(reference.details,None,index,values,code)
        if result:return sorted(result)
    from koctool.model.moveset_import import Review
    return sorted(Review.direct_names(review.target.details,None,index,values,code))


def signatures(review,values):
    result={}
    for key,code in values.items():
        if not key.startswith('move.'):continue
        i=int(key.split('.')[1]);p=parent(review.target.details,i)
        if p is not None and values[f'move.{p}']==0:continue
        label=names(review,i,values,code)
        if label:result[str(i)]=label
    return result


def apply_saved(review, store):
    notes=[];applied=0
    recipe=store.get('sets',{}).get(set_key(review))
    if recipe:
        previous=review.pasted;choices={i:e.choice for i,e in review.by_destination.items()}
        try:
            review.paste_moveset(recipe['values'])
            values=review.final_values()
            for key,expected in recipe['names'].items():
                index=int(key)
                if not set(expected)&set(names(review,index,values,values[f'move.{index}'])):
                    raise ValueError('A saved move ID now refers to a different KOC2 move.')
            review.clipboard_dirty=False;review.memory_set_loaded=True
            for entry in review.by_destination.values():entry.remembered=True
            applied+=1
        except (ValueError,KeyError) as exc:
            review.pasted=previous;review.clipboard_dirty=False
            for i,choice in choices.items():review.by_destination[i].choice=choice
            notes.append('Saved moveset was not reused: '+str(exc))
    # The exact reviewed/pasted set wins over general move-pair preferences.
    if not review.memory_set_loaded:
        ordered=sorted(review.by_destination.values(),key=lambda e:(parent(review.target.details,e.destination) is not None,e.destination))
        for entry in ordered:
            rule=store.get('rules',{}).get(rule_key(review,entry))
            if rule is None:continue
            value=rule['choice']
            if value is not None:
                options=dict(review.choices(entry))
                if value not in options or not set(rule['names'])&set(names(review,entry.destination,review.final_values(),value)):
                    entry.reason+=' Saved correction is unavailable for this grapple setup/catalogue; review it again.'
                    notes.append(f'{entry.destination:03d}: saved correction needs review.')
                    continue
            entry.choice=value;entry.remembered=True
            entry.reason+=' Reused your saved move correction.'
            applied+=1
    review.memory_notes=notes
    review.memory_applied=applied
    return applied


def capture(reviews, *, finishers=True):
    """Build a JSON-only proposal; saving waits until the game commit succeeds."""
    proposal=dict(rules={},sets={})
    for review in reviews:
        values=review.copy_moveset(finishers=finishers)  # validates the whole review
        manual=[e for e in review.by_destination.values() if e.manual]
        if review.memory_set_cleared:proposal['sets'][set_key(review)]=None
        if review.clipboard_dirty or review.memory_set_loaded and manual:
            proposal['sets'][set_key(review)]=dict(source=source_info(review),values=values,
                names=signatures(review,values))
        if review.pasted is not None:continue
        for entry in manual:
            key=rule_key(review,entry)
            if key is None:continue
            proposal['rules'][key]=dict(source=source_info(review),source_move=entry.source_name,
                situation=review.fields[f'move.{entry.destination}'].label,
                choice=entry.choice,names=names(review,entry.destination,values,entry.choice) if entry.choice is not None else [],
                target=review.destination_label(entry) if entry.choice is not None else 'Keep existing KOC2 move')
    return proposal


def commit(proposal):
    if not any(proposal.values()):return 0
    store=load()
    store['rules'].update(proposal['rules'])
    for key,value in proposal['sets'].items():
        if value is None:store['sets'].pop(key,None)
        else:store['sets'][key]=value
    save(store)
    return sum(len(value) for value in proposal.values())


def tracked_review(review,identity,*,finishers=True):
    return dict(identity=list(identity[:3]),key=set_key(review),source=source_info(review),
                baseline=review.copy_moveset(finishers=finishers))


def track(session,origins):
    from koctool.model.koc1_appearance_memory import target_key
    store=load()
    for origin in origins:store['origins'][target_key(session,origin['identity'])]=origin
    if origins:save(store)


def untrack(session,identities):
    from koctool.model.koc1_appearance_memory import target_key
    store=load();changed=False
    for identity in identities:
        if store['origins'].pop(target_key(session,identity),None) is not None:changed=True
    if changed:save(store)


def learn(session,model,drafts,edits):
    """Learn later manual Moves-tab edits for an imported KOC1 attire."""
    identities={tuple(identity) for identity,kind,key in drafts if kind=='detail' and
                key.startswith(('move.','move_modifier.','finisher.'))}
    if not identities or model is None:return 0
    from koctool.model.koc1_appearance_memory import target_key
    store=load();tracked={i:store['origins'].get(target_key(session,i)) for i in identities}
    tracked={i:v for i,v in tracked.items() if v}
    if not tracked:return 0
    from koctool.model.wrestler_import import snapshot
    from koctool.model.wrestler_records import WrestlerRecords
    from koctool.model.moveset_import import Review
    from koctool.qt.pages.wrestler_data import build_identity_index,original_records
    from types import SimpleNamespace
    assets=snapshot(model.assets);edit=edits.get(assets.text.iso_key)
    if edit is None:return 0
    assets.text.install(edit.replacements);records=WrestlerRecords(assets);rows=build_identity_index(records)
    reference=original_records(assets)
    native=SimpleNamespace(target=records,target_reference=reference,names=Review.names)
    def moves(records,row):
        return {k:v for k,v in records.details.read(row).items() if k.startswith(('move.','move_modifier.','finisher.'))}
    count=0;changed=False
    for identity,origin in tracked.items():
        before=model.row(identity);after=rows.get(identity)
        if before is None or after is None:continue
        if moves(model.records,before)!=origin['baseline']:
            store['origins'].pop(target_key(session,identity),None);changed=True;continue
        values=moves(records,after)
        if values==origin['baseline']:continue
        store['sets'][origin['key']]=dict(source=origin['source'],values=values,names=signatures(native,values))
        origin['baseline']=values;count+=1
    if count or changed:save(store)
    return count
