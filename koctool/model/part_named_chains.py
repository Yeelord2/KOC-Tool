"""Match garment chains by catalogue names, including hidden destination rows."""
import unicodedata
from koctool.model import part_details as details


def normal(name):return unicodedata.normalize('NFKC',name).strip().casefold()


def matching(rows,root):
    cat,index=root;name=normal(rows[str(cat)][index]['name'])
    if not name:return [root]
    # Native Red/Green links supply category order for retained KOC2 garments.
    from koctool.model.edit_catalog import catalogs
    chains=[]
    for profile in ('SLPM_651.76','SLPM_652.06'):
        native=catalogs()[profile]['categories']
        for i,r in enumerate(native[str(cat)]):
            if normal(r['name'])!=name:continue
            try:chain=details.link_chain(native,cat,i)
            except ValueError:continue
            candidate=[root]
            for c,j in chain[1:]:
                options=[n for n,row in enumerate(rows[str(c)]) if normal(row['name'])==normal(native[str(c)][j]['name'])]
                if len(options)==1:candidate.append((c,options[0]))
            chains.append(candidate)
    chain=max(chains,key=len) if chains else [root]
    used={c for c,i in chain}
    for c in details.LINK_CATEGORIES:
        if c in used:continue
        options=[i for i,r in enumerate(rows[str(c)]) if normal(r['name'])==name]
        if len(options)==1:chain.append((c,options[0]))
    return details.recommended_chain_order(chain)
