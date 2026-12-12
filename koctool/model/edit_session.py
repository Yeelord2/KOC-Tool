"""Keep or discard an editor's staged memory changes without saving a project."""


class EditMemorySession:
    def __init__(self,app):
        self.app=app
        self.before={};self.after={};self.conflicts=set()
        self.revision=None;self.other_changes=False;self.was_dirty=False
        self.accepted={}
        self.attributes_before={};self.attributes_after={};self.attributes_accepted={}

    def _value(self,key):
        return self.app.archive_edits.get(key),self.app.replaced_files.get(key)

    @staticmethod
    def _same(a,b):
        return all(x is y for x,y in zip(a,b))

    def begin(self,key):
        revision=getattr(self.app,'_change_revision',0)
        if not self.before and not self.attributes_before:
            self.was_dirty=getattr(self.app,'has_unsaved_changes',False)
            self.revision=getattr(self.app,'_change_revision',0)
        elif revision!=self.revision:self.other_changes=True
        current=self._value(key)
        if key in self.after and not self._same(current,self.after[key]):self.conflicts.add(key)
        self.before.setdefault(key,current)

    def begin_attribute(self,name):
        if (self.before or self.attributes_before) and getattr(self.app,'_change_revision',0)!=self.revision:self.other_changes=True
        if not self.before and not self.attributes_before:
            self.was_dirty=getattr(self.app,'has_unsaved_changes',False)
            self.revision=getattr(self.app,'_change_revision',0)
        self.attributes_before.setdefault(name,getattr(self.app,name,0))

    def changed_attribute(self,name):
        self.attributes_after[name]=getattr(self.app,name,0)
        self.app._mark_unsaved();self.revision=getattr(self.app,'_change_revision',0)

    def changed(self,key):
        self.after[key]=self._value(key)
        self.app._mark_unsaved()
        self.revision=getattr(self.app,'_change_revision',0)

    @property
    def dirty(self):
        return any(key not in self.accepted or not self._same(value,self.accepted[key]) for key,value in self.after.items()) or any(name not in self.attributes_accepted or value!=self.attributes_accepted[name] for name,value in self.attributes_after.items())

    def accept(self):
        """Acknowledge Save Changes while retaining the window's Reset baseline."""
        self.accepted=dict(self.after)
        self.attributes_accepted=dict(self.attributes_after)

    def discard(self):
        if self.conflicts or any(not self._same(self._value(key),value) for key,value in self.after.items()):
            raise ValueError('These archives were changed in another window after your edits. '
                'Keep the changes in memory or cancel closing to review them.')
        if any(getattr(self.app,name,0)!=value for name,value in self.attributes_after.items()):
            raise ValueError('Project defaults changed in another editor. Keep the changes or cancel closing.')
        for name,value in {**self.attributes_before,**self.attributes_accepted}.items():setattr(self.app,name,value)
        other_changes=self.other_changes or getattr(self.app,'_change_revision',0)!=self.revision
        for key,values in {**self.before,**self.accepted}.items():
            for mapping,value in zip((self.app.archive_edits,self.app.replaced_files),values):
                if value is None:mapping.pop(key,None)
                else:mapping[key]=value
        self.app._mark_unsaved()
        self.app.has_unsaved_changes=self.was_dirty or other_changes or bool(self.accepted) or bool(self.attributes_accepted)
        # _mark_saved updates status/menu indicators only; no disk save occurs.
        update=getattr(self.app,'_mark_saved' if not self.app.has_unsaved_changes else '_update_title',None)
        if update is None:update=getattr(self.app,'_update_title',None)
        if update:update()
        self.before.clear();self.after.clear();self.attributes_before.clear();self.attributes_after.clear()
