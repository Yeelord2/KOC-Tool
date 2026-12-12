"""Heads use the same source-ID catalogue layout as other edit parts."""
from koctool.viewers.part_list_panel import PartListPanel
from koctool.model.part_details import ref as detail_ref

class HeadOrderPanel(PartListPanel):
    def __init__(self,layout,parent):
        super().__init__(layout,parent,((0,'Match'),(15,'Entrance')))
        self.load()

    def load(self,maps=None):
        self.rows={cat:self.e.assets.category(cat) for cat in (0,15)}
        self.groups={i:self.layout.drafts.get(detail_ref(self.layout.catalogue,0,i,'subgroup'),row['subgroup']) for i,row in enumerate(self.rows[0])}
        self.refresh()

    def category_name(self,index,row):
        if not self.layout.catalogue.modern:return super().category_name(index,row)
        labels=self.e.assets.text.menus.get(0,())
        group=self.groups[index] if self.cat==0 else row['subgroup']
        return labels[group]['name'] if group<len(labels) else f'{group:04X}'

    def reset_defaults(self):
        super().reset_defaults();self.load()

    def plans(self):return {}
    def category_plan(self):return None
    def visibility_plan(self):return None
    @property
    def dirty(self):return False
