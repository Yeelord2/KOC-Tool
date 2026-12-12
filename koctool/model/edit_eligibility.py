"""Native independent-part and linked-family gates for wrestler menus.

II EE 157258/157328/157470; Red EE 14F558..14F758 (Green equivalent).
Body masks alone also admit the private sleeves/tattoos supplied by garments.
"""
from koctool.model.edit_catalog import category


def selected_row(profile,state,cat):
    rows=category(profile,cat);index=state.choices.get(cat)
    source=state.sources.get(cat)
    if index is not None and 0<=index<len(rows):
        row=rows[index]
        if source is None or row['source']==source:return row
    if source is not None:
        return next((r for r in rows if r['source']==source and r['mask']&(1<<state.body_shape)),
                    next((r for r in rows if r['source']==source),{}))
    return rows[0] if rows else {}


def colour_owner(cat,group):
    owner=6 if 1<=group<=10 else 11 if 11<=group<=20 else 7 if 21<=group<=30 else 8 if 31<=group<=40 else None
    return owner if owner!=cat else None


def selection_gate(profile,state,cat):
    """A compact cache key for all state used by the native candidate gate."""
    if cat not in range(6,15):return None
    row=selected_row(profile,state,cat)
    if profile!='SLPM_656.02':return row.get('link_flags',0)
    owner=colour_owner(cat,row.get('colour_group',0))
    return None if owner is None else selected_row(profile,state,owner).get('colour_group',0)


def candidate_allowed(profile,cat,row,gate):
    if cat not in range(6,15):return True
    if profile=='SLPM_656.02':
        # When a garment owns this part, allow that family's alternatives.
        # Otherwise the native menu rejects every signed dependent link.
        return row.get('colour_group',0)==gate if gate is not None else row.get('link_category',-1)>=-1
    current=gate or 0;candidate=row.get('link_flags',0)
    family,current_family=candidate&0xFC,current&0xFC
    if current&0xFE==0x1A:return family==0x18  # Plain long-tights knee variants.
    if current_family==0 and family and candidate&3!=1:return False
    if family in (4,8,12) and family!=current_family and candidate&3!=1:return False
    if family==0 and candidate&2:return False
    if current&2 and family!=current_family:return False
    return True


def part_locked(profile,state,cat):
    row=selected_row(profile,state,cat)
    if profile=='SLPM_656.02':
        return row.get('link_category',-1)<-1 and colour_owner(cat,row.get('colour_group',0)) is None
    if not row.get('link_flags',0)&2:return False
    if row.get('link_flags',0)&0xFC==0:return True
    gate=selection_gate(profile,state,cat)
    # Families such as long-tights knees and linked wrists still have their
    # own native alternatives. Private sleeves/paint have no independent row.
    return not any(candidate_allowed(profile,cat,r,gate) and r['mask']&(1<<state.body_shape)
                   and r is not row for r in category(profile,cat))
