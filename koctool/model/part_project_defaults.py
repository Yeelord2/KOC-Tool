"""One-time defaults for hidden native attire, without replacing custom links."""
import copy
from koctool.model import part_availability as availability,part_details as details
from koctool.model.part_named_chains import matching

VERSION=1


def first_open_values(catalogue):
    values=availability.compatibility_repairs(catalogue)
    rows=copy.deepcopy(catalogue.source.categories)
    hidden=set()
    for cat,entries in rows.items():
        for i,row in enumerate(entries):
            mr,fr=availability.refs(catalogue,int(cat),i)
            flag=catalogue.read(fr)
            if availability.state(row['mask'],flag,catalogue.modern)==0:hidden.add((int(cat),i))
            row['mask']=values.get(mr,row['mask'])
    occupied=set();chains=[]
    for cat in details.LINK_CATEGORIES:
        for i,row in enumerate(rows[str(cat)]):
            root=cat,i
            # Retain existing links, dependent rows, and parts claimed by an
            # earlier owner. Never turn an explicitly available part dependent.
            if root not in hidden or root in occupied or row['link_category']!=-1:continue
            chain=matching(rows,root)
            if len(chain)<2 or any(node not in hidden or node in occupied for node in chain):continue
            if any(rows[str(c)][j]['link_category'] not in (-1,-2) for c,j in chain):continue
            common=0xffff
            for c,j in chain:common&=rows[str(c)][j]['mask']
            if not common:continue  # Names alone do not prove compatible fitted geometry.
            proposed=details.chain_values(catalogue,rows,chain,[False]+[True]*(len(chain)-1))
            values.update(proposed)
            for ref,value in proposed.items():
                if ref.kind in ('part_link_category','part_link_index'):rows[str(ref.extra)][ref.index][ref.kind[5:]]=value
                elif ref.kind=='part_mask':rows[str(ref.extra)][ref.index]['mask']=value
            occupied.update(chain);chains.append(tuple(chain))
    return {ref:value for ref,value in values.items() if catalogue.read(ref)!=value},tuple(chains)
