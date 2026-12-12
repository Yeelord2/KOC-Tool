"""Read-only, exact-content fallback for KOC1 parts already present in KOC2."""
from koctool.model.edit_catalog import outfit_shape_source
from koctool.model.edit_catalog import CATEGORY_SLOTS, appearance_source
from koctool.model.wrestler_import_assets import AppearanceTransfer


class ExistingPartMatcher:
    def __init__(self, source, target, cancelled=None):
        # Only the read-only hash methods are used. No allocation, catalogue
        # addition or asset conversion is installed in either game.
        self.transfer=AppearanceTransfer(source,target,lambda *args:None)
        self.cancelled=cancelled
        self.cache={}

    def fingerprint(self, assets, cat, row):
        if self.cancelled is not None and self.cancelled.is_set():
            raise InterruptedError('Import cancelled.')
        if cat not in (0,15,*CATEGORY_SLOTS):return None
        shape=outfit_shape_source(assets.profile,row) if cat==17 else 0
        # Judogi uses several independent body banks; it is not one gown
        # texture set. A bare/no-outfit selector has no artwork to compare.
        if cat==17 and shape in (0,2):return None
        code=appearance_source(assets.profile,cat,row)
        key=(id(assets),0 if cat==15 else cat,code,shape)
        if key not in self.cache:
            try:
                self.cache[key]=(self.transfer.head_hash(assets,code) if cat in (0,15) else
                                 self.transfer.design_hash(assets,cat,code,shape))
            except (ValueError,IndexError,KeyError):
                self.cache[key]=None
        return self.cache[key]

    def matches(self, cat, index, choices):
        source,target=self.transfer.source,self.transfer.target
        wanted=self.fingerprint(source,cat,source.category(cat)[index])
        if wanted is None:return []
        return [(i,row) for i,row in choices if self.fingerprint(target,cat,row)==wanted]
