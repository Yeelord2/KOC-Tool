"""Remember confirmed KOC1 appearance fixes, separately from game/project files."""
import copy
import hashlib
import json
import os
from pathlib import Path

from koctool.projects import app_settings

CATS = (2, 3, 4, 16, 1, 0, 15, *range(6, 15), 17)
ATTRS = ('head_flags', 'mask_enabled', 'mask_alpha', 'belt', 'accessory', 'glasses')


def path():
    return Path(app_settings.CONFIG_FILE).with_suffix('.koc1-corrections.json')


def load():
    if not path().exists():
        return dict(version=1, rules={}, parts={}, origins={})
    value = json.loads(path().read_text(encoding='utf-8'))
    if value.get('version') != 1 or any(not isinstance(value.get(k), dict) for k in ('rules', 'parts', 'origins')):
        raise ValueError('The saved KOC1 appearance corrections have an unsupported format.')
    return value


def save(value):
    destination = path()
    temporary = destination.with_suffix(destination.suffix + '.tmp')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(destination)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def signature(row):
    # Translation and archive relocation do not change a native part identity.
    result={k:v for k,v in row.items() if k not in ('name', 'offset') and not k.startswith('_') and isinstance(v, (int, str, bool, type(None)))}
    if row.get('link_category')==16 and '_shape_source' in row:result['link_index']=row['_shape_source']
    return result


def selector(assets, state, cat):
    index = state.choices.get(cat)
    if index is None or not 0 <= index < len(assets.category(cat)):
        return None
    return dict(index=index, signature=signature(assets.category(cat)[index]))


def origin(assets, row, state):
    selectors = {str(cat):selector(assets,state,cat) for cat in CATS}
    # Raw appearance includes source colours; colour recipes must not spill
    # from (for example) black tights into a different red costume.
    key = digest([assets.profile, row.appearance.data.hex(), selectors])
    parts = {str(cat):digest([assets.profile,cat,selectors[str(cat)],state.body_type,
                              state.body_shape,state.outfit_shape if cat in (16,17) else None]) for cat in CATS}
    return dict(key=key, parts=parts, name=row.appearance.name, game=assets.profile,
                attire=row.appearance.costume)


def state_value(assets, state):
    return dict(parts={str(cat):selector(assets,state,cat) for cat in CATS},
                palettes=dict(state.palettes),
                attrs={k:list(getattr(state,k)) if isinstance(getattr(state,k),tuple) else getattr(state,k) for k in ATTRS})


def target_key(session, identity):
    project = getattr(session, 'current_project_path', None) or ''
    return digest([os.path.normcase(os.path.abspath(session.current_iso_path)),
                   os.path.normcase(os.path.abspath(project)) if project else '', list(identity[:3])])


def register(session, plan, assets):
    from koctool.model.wrestler_records import WrestlerRecords
    from koctool.model.wrestler_data_import import row_at
    store=load();records=WrestlerRecords(assets)
    for key, source in plan.appearance_origins.items():
        row=row_at(records,key)
        store['origins'][target_key(session,key)] = dict(source=source, baseline=state_value(assets,records.selection(row)))
    save(store)


def untrack(session, plan):
    store=load()
    for key in plan.appearance_origins:store['origins'].pop(target_key(session,key),None)
    save(store)


def learn(session, model, drafts, edits):
    """Capture only successfully committed manual appearance drafts."""
    identities={tuple(ident) for ident,kind,key in drafts if kind=='appearance' or
                kind=='detail' and (key.startswith(('glasses.', 'glasses_alpha.')) or key in ('entrance.19','entrance.20'))}
    if not identities or model is None:
        return 0
    store=load();tracked={ident:store['origins'].get(target_key(session,ident)) for ident in identities}
    tracked={ident:value for ident,value in tracked.items() if value}
    if not tracked:return 0
    from koctool.model.wrestler_import import snapshot
    from koctool.model.wrestler_records import WrestlerRecords
    from koctool.qt.pages.wrestler_data import build_identity_index
    assets=snapshot(model.assets);edit=edits.get(assets.text.iso_key)
    if edit is None:return 0
    assets.text.install(edit.replacements);records=WrestlerRecords(assets);rows=build_identity_index(records)
    count=0;changed=False
    for ident,tracking in tracked.items():
        row=rows.get(ident)
        if row is None:continue
        previous=model.row(ident)
        if previous is None or state_value(model.assets,model.records.selection(previous))!=tracking['baseline']:
            # Another structural operation replaced/swapped this attire since
            # import. Its new appearance has a different origin.
            store['origins'].pop(target_key(session,ident),None)
            changed=True
            continue
        after=state_value(assets,records.selection(row));before=tracking['baseline'];source=tracking['source']
        patch={kind:{key:value for key,value in after[kind].items() if value!=before[kind].get(key)}
               for kind in ('parts','palettes','attrs')}
        if not any(patch.values()):continue
        rule=store['rules'].setdefault(source['key'],dict(source=source,parts={},palettes={},attrs={}))
        for kind in patch:rule[kind].update(patch[kind])
        for cat,replacement in patch['parts'].items():
            if replacement is not None:
                store['parts'][source['parts'][cat]]=dict(owner=source['key'],replacement=replacement)
        tracking['baseline']=after;count+=1
    if count or changed:save(store)
    return count


def remove(store, key):
    store['rules'].pop(key,None)
    store['parts']={k:v for k,v in store['parts'].items() if v['owner']!=key}
    store['origins']={k:v for k,v in store['origins'].items() if v['source']['key']!=key}


def apply_saved(store, source, assets, state, add, cancelled, resolved=None):
    """Apply compatible saved selectors, then the exact source-colour recipe."""
    result=copy.deepcopy(state);rule=store.get('rules',{}).get(source['key'],{})
    replacements={cat:store['parts'][key]['replacement'] for cat,key in source['parts'].items()
                  if key in store.get('parts',{})}
    replacements.update(rule.get('parts',{}))
    used=0;applied=set()
    for cat in CATS:
        replacement=replacements.get(str(cat))
        if replacement is None:continue
        rows=assets.category(cat)
        candidates=[i for i,row in enumerate(rows) if signature(row)==signature(replacement['signature'])]
        hint=replacement['index']
        index=hint if hint in candidates else candidates[0] if len(candidates)==1 else None
        if index is None:
            add('Saved corrections',None,f'Part {cat}','Fallback',None,'The saved KOC2 replacement is absent or ambiguous. Keep the normal converted part.')
            return state
        result.choices[cat]=index;row=rows[index]
        from koctool.model.edit_catalog import appearance_source
        if cat in (0,15):
            setattr(result,'head' if cat==0 else 'entrance_head',row['source'])
            flags=list(result.head_flags);flags[int(cat==15)]=row.get('head_flags',1);result.head_flags=tuple(flags)
        elif cat in (2,3,4):setattr(result,{2:'body_type',3:'body_size',4:'body_shape'}[cat],row['source'])
        elif cat==16:result.outfit_shape=row['source'] if assets.profile=='SLPM_656.02' else index
        elif cat!=1:result.sources[cat]=appearance_source(assets.profile,cat,row)
        used+=1;applied.add(cat)
    result.palettes.update(rule.get('palettes',{}))
    for key,value in rule.get('attrs',{}).items():
        if key not in ATTRS:continue
        setattr(result,key,tuple(value) if isinstance(value,list) else value)
    if not used and not rule:return state
    try:
        # Test the final combination, rather than propagation/clearing from a
        # sequence of individual dropdown changes.
        from koctool.model.edit_catalog import linked_records
        permitted={cat:{i for i,_ in assets.allowed(cat,result)} for cat in CATS}
        linked={}
        with assets.catalogue():
            for cat in range(6,15):
                index=result.choices.get(cat)
                if index not in permitted[cat]:continue
                for child,row in linked_records(assets.profile,cat,index).items():
                    if child!=cat:linked.setdefault(child,[]).append(row)
        from koctool.model.expanded_assets import head_sources
        allocated=set(head_sources(assets))
        for cat in CATS:
            if str(cat) not in replacements:continue
            index=result.choices.get(cat)
            row=assets.category(cat)[index]
            # Tattoo/sleeve/knee components installed by their owning garment
            # are real saved parts even though they cannot be chosen alone.
            owned=any(row is expected for expected in linked.get(cat,()))
            entrance_head=cat==15 and row['source'] in allocated
            if index not in permitted[cat] and not owned and not entrance_head:
                raise ValueError(f'The saved replacement for part {cat} is incompatible with this body/outfit.')
        for active in (4,15):result.active=active;assets.prepare(result,cancelled,complete=True)
    except (ValueError,IndexError,KeyError) as exc:
        add('Saved corrections',None,'Appearance recipe','Fallback',None,str(exc)+' Keep the ordinary converted appearance and review it manually.')
        return state
    add('Saved corrections',None,'Remembered appearance','Reuse',None,
        f'Applied {used} saved part selection(s) and {len(rule.get("palettes",{}))} colour adjustment(s). '
        'Colour and other appearance adjustments follow the same source appearance; part replacements can also match compatible imports.')
    if resolved is not None:resolved.update(applied)
    return result
