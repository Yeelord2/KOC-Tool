"""Per-option baselines and accepted state for catalogue row feedback/reset."""
from dataclasses import dataclass,field


@dataclass
class AssetChange:
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    saved: dict = field(default_factory=dict)


class RowChanges:
    def __init__(self):
        self.original_text={};self.saved_text={};self.assets={};self.colours={}

    @staticmethod
    def key(group,row):
        if row.detail:return None
        if group.part is not None and row.code is not None:return ('part',group.part,row.code)
        if group.sound and row.code not in (None,65535):return ('sound',group.sound,row.code)

    def original(self,ref,current):
        return self.original_text.setdefault(ref,current) if ref is not None else current

    def record(self,key,path,before,after):
        if key is None:return
        record=self.assets.setdefault(key,AssetChange())
        for index in before.keys()|after.keys():
            old,new=before.get(index),after.get(index)
            if old is new:continue
            address=path,index
            record.before.setdefault(address,old);record.after[address]=new

    def status(self,key,ref,value):
        changed=ref in self.original_text and value!=self.original_text[ref]
        unsaved=ref in self.original_text and value!=self.saved_text.get(ref,self.original_text[ref])
        asset=self.assets.get(key)
        if asset:
            changed|=any(asset.before.get(k) is not v for k,v in asset.after.items())
            unsaved|=any(asset.saved.get(k,asset.before.get(k)) is not v for k,v in asset.after.items())
        return 'changed' if unsaved else 'saved' if changed else ''

    def can_reset(self,key,ref,value):
        asset=self.assets.get(key)
        return (ref in self.original_text and value!=self.original_text[ref] or
                bool(asset and any(asset.before.get(k) is not v for k,v in asset.after.items())))

    def accept(self,read):
        self.saved_text={ref:read(ref) for ref in self.original_text}
        for asset in self.assets.values():asset.saved=dict(asset.after)
