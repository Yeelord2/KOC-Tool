"""Display-only Treeview sorting with numeric IDs/masks and direction markers."""
import re
import unicodedata

class TreeColumnSort:
    def __init__(self,tree,changed=None,default=None,hex_columns=(),numeric_columns=()):
        self.tree=tree;self.changed=changed;self.column=default;self.reverse=False;self.hex_columns=set(hex_columns);self.numeric_columns=set(numeric_columns)
        for column in tree.cget('columns'):
            tree.heading(column,command=lambda c=column:self.toggle(c))

    def toggle(self,column):
        self.reverse=not self.reverse if self.column==column else False
        self.column=column
        if self.changed:self.changed()
        else:self.apply()

    def reset(self,column=None):
        self.column=column;self.reverse=False

    @staticmethod
    def key(column,value):
        if column in ('id','order'):return int(value)
        if column=='enabled':return {'☐':0,'▣':1,'☑':2}.get(value,-1)
        if column=='flags':
            number=re.match(r'0x([0-9a-fA-F]+)',value)
            flag=re.search(r'\(([0-9a-fA-F]+)\)$',value)
            return (int(number[1],16) if number else -1,int(flag[1],16) if flag else -1)
        return unicodedata.normalize('NFKC',value).casefold()

    def apply(self):
        tree=self.tree
        if self.column is not None:
            rows=sorted(tree.get_children(),key=lambda iid:int(tree.set(iid,self.column),16) if self.column in self.hex_columns else int(tree.set(iid,self.column)) if self.column in self.numeric_columns else self.key(self.column,tree.set(iid,self.column)),reverse=self.reverse)
            tree.set_children('',*rows)
        for column in tree.cget('columns'):
            title=tree.heading(column,'text').removesuffix(' ▲').removesuffix(' ▼')
            tree.heading(column,text=title+(' ▼' if self.reverse else ' ▲') if column==self.column else title)
