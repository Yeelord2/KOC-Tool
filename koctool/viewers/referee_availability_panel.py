"""Referee list matching the Wrestlers table in Edit Mode."""
from koctool.model import referee_availability
from koctool.viewers.wrestler_availability_panel import WrestlerAvailabilityPanel

class RefereeAvailabilityPanel(WrestlerAvailabilityPanel):
    model=referee_availability
    title='Referees'
    singular='Referee'
    description='Referees, including hidden designs.'
    availability_help='Referee flags use 0001 for the game’s own unlock condition. Availability controls Configuration. Match rules select referees separately.'
    def __init__(self,layout,parent):
        super().__init__(layout,parent)
        self.bank.master.winfo_children()[0].configure(text='List')
        self.tree.heading('category',text='Type')
    def selected(self,event=None):
        if self.loading or not self.parent.winfo_ismapped():return
        row=self.items.get(self.index());ready=self.ready(row)
        for button in (self.details_button,self.reset_button):button.state(['!disabled' if ready else 'disabled'])
        self.note.configure(text='Double-click a referee name to edit appearance. Match referee assignments are edited in Survival → Rules.')
        key=(row.id if row else None,id(self.e.assets))
        if key==self.preview_key:return
        self.preview_key=key
        if row is None:self.layout.show_model(False);return
        self.e.selection=row.appearance.selection(self.e.assets);self.e.whole.set(True)
        self.layout.show_model(True);self.e._request_frame()
    def open_record(self):
        row=self.items.get(self.index())
        if self.ready(row) and self.e.flush_to_memory():self.e.app.open_referee_editor(referee=row.id)
