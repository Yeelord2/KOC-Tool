"""Stable native preview actors, independent of promotion order and names."""
import copy


def actor_selection(records, actor):
    if records.modern:
        # Retail regular-roster trainee records 0097 through 009A.
        row=next(r for r in records.visible_rows if r.wrestler_key==(2000,0x97+actor) and r.appearance.costume==1)
        state=records.selection(row)
    else:
        from koctool.model.edit_mode import EditSelection
        from koctool.model.part_preview import preview_selection
        assets=records.assets
        # Red reuses Original Wrestler 2 for P3; Green has Original 3 at 0109.
        heads=(0,0x62,0x109) if assets.profile=='SLPM_652.06' else (0,0x62,0x62)
        source=heads[actor%len(heads)]
        rows=assets.category(0)
        index=next(i for i,r in enumerate(rows) if r['source']==source)
        state=preview_selection(assets,EditSelection(),0,index)
    state.active=4
    return copy.deepcopy(state)
