"""Part-scoped feedback and Reset for the project Model Import browser."""
from dataclasses import replace
from koctool.model.edit_text_catalogue import EditTextCatalogue,TextRef
from koctool.model.part_asset_references import PartAssetReferences
from koctool.model.part_colour_transfer import part_default_refs
from koctool.archive.archive_injection import build_archive


class ImportPartChanges:
    def __init__(self,assets):
        self.assets=assets;self.catalogue=EditTextCatalogue(assets)
        self.references=PartAssetReferences(assets);self.linked_colours={};self._status={}
        self.accept()

    def accept(self):
        a=self.assets;c=self.catalogue
        self.saved_assets=dict(a.replacements);self.saved_values={}
        for cat,rows in a.text.categories.items():
            cat=int(cat)
            for index,row in enumerate(rows):
                self.saved_values[c.part(cat,index)]=row['name']
                for ref in part_default_refs(c,cat,index):self.saved_values[ref]=c.read(ref)
        self.refresh()

    def refresh(self):
        self._status.clear()
        for value in (*self.assets.replacements.values(),*self.assets.text.replacements.values()):
            for key,fields,last in value.row_colours:
                self.linked_colours.setdefault(key,{})[TextRef('part_palette',*fields)]=last

    def record(self,key,proposal,before):
        self.record_colours(key,proposal.colours,proposal.text_changes)
        for index,value in tuple(proposal.changes.items()):
            if value is before.get(index):continue
            old=before.get(index)
            keys=tuple(dict.fromkeys((*getattr(old,'row_keys',()),*value.row_keys,key)))
            colours={(k,r):v for k,r,v in (*getattr(old,'row_colours',()),*value.row_colours)}
            colours.update({(key,(r.file,r.index,r.size,r.extra)):v for r,v in proposal.colours.items()})
            proposal.changes[index]=replace(value,row_keys=keys,row_colours=tuple((k,r,v) for (k,r),v in colours.items()))

    def record_colours(self,key,values,changes):
        self.linked_colours.setdefault(key,{}).update(values)
        if not values or changes is None:return
        for index,value in tuple(changes.items()):
            if index not in {ref.file-1 for ref in values}:continue
            colours={(k,r):v for k,r,v in value.row_colours}
            colours.update({(key,(r.file,r.index,r.size,r.extra)):v for r,v in values.items()})
            changes[index]=replace(value,row_colours=tuple((k,r,v) for (k,r),v in colours.items()))

    def fields(self,cat,index):
        c=self.catalogue;refs=[c.part(cat,index)]
        refs.extend(part_default_refs(c,cat,index))
        refs.extend(self.linked_colours.get(('part',cat,index),{}))
        return tuple(dict.fromkeys(refs))

    def files(self,cat,index):
        a=self.assets;key=('part',cat,index)
        if not (a.replacements or self.saved_assets):return set()
        result={n-1 for n in self.references.part_files(cat,index)}
        result.update(i for i,v in {**self.saved_assets,**a.replacements}.items() if key in v.row_keys)
        return result

    def status(self,cat,index):
        key=cat,index
        if key not in self._status:
            c=self.catalogue;changed=pending=False
            for ref in self.fields(cat,index):
                value=c.read(ref);original=c.default(ref)
                changed|=value!=original;pending|=value!=self.saved_values.get(ref,original)
            current=self.assets.replacements
            for number in self.files(cat,index):
                changed|=number in current
                pending|=current.get(number) is not self.saved_assets.get(number)
            self._status[key]=('changed' if pending else 'saved' if changed else '',changed)
        return self._status[key][0]

    def can_reset(self,cat,index):
        self.status(cat,index)
        return self._status[cat,index][1]

    def prepare_reset(self,cat,index):
        a=self.assets;c=self.catalogue;key=('part',cat,index)
        for ref,last in self.linked_colours.get(key,{}).items():
            if ref.extra!=cat and c.read(ref) not in (last,c.default(ref)):
                raise ValueError('A linked Default color was changed by another part. Reset the more recent edit first.')
        values={ref:c.default(ref) for ref in self.fields(cat,index)}
        text_changes,text_plan,_=c.stage_many(values,restore=values)
        changes=dict(a.replacements)
        for number in self.files(cat,index):
            if number>=len(a.document.entries) and number in changes:
                from koctool.archive.archive_injection import creation_replacement
                changes[number]=creation_replacement(changes[number])
            else:changes.pop(number,None)
        plans=[]
        if changes.keys()!=a.replacements.keys():plans.append((a,changes,build_archive(a.document,changes,a.game)))
        if text_plan is not None:plans.append((a.text,text_changes,text_plan))
        return plans
