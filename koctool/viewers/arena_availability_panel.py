"""Venue and ring tables with the shared availability filters and ring viewer."""
from threading import Event
from koctool.model import arena_availability
from koctool.viewers.wrestler_availability_panel import WrestlerAvailabilityPanel


class ArenaAvailabilityPanel(WrestlerAvailabilityPanel):
    model=arena_availability
    title='Arenas'
    singular='Arena'
    description='Venues and ring designs, listed by native ID.'
    availability_help=('Choose Always available, Hidden, or the original game condition.\n'
        'Green unlock 0040 uses the combined-disc state. An edited arena choice takes priority; unedited choices keep the native rules.\n'
        'Ropes use the game’s native mesh or procedural geometry and colours, shown at rest.')

    def __init__(self,layout,parent):
        super().__init__(layout,parent)
        self.bank.master.winfo_children()[0].configure(text='List')
        self.tree.heading('category',text='Type')
        self.bank.current(1)

    def selected(self,event=None):
        if self.loading or not self.parent.winfo_ismapped():return
        row=self.items.get(self.index());ready=self.ready(row)
        for button in (self.details_button,self.reset_button,self.unlock.button):
            button.state(['!disabled' if ready else 'disabled'])
        self.note.configure(text=('Availability changes apply to this venue or ring design.' if self.layout.catalogue.modern else
            'Green unlock 0040 uses combined-disc availability. Other unedited match-mode restrictions remain in effect.' if self.layout.catalogue.green else 'Red rings 0007-0009 have no native texture set and remain unavailable.'))
        self.count.configure(text=f'{len(self.tree.get_children())} of {len(self.items)} entries. IDs are four-character hexadecimal values.')
        key=(self.bank_id,row.id if row else None,id(self.e.assets))
        if key==self.preview_key:return
        self.preview_key=key;self.layout.show_model(False)
        if row is None:return
        if row.reserved:
            self.e.status.set('This Red ring has no native texture set.');return
        if self.bank_id==0:
            self.e.status.set(f'Venue {row.id:04X} - {row.name}');return
        from koctool.model.arena_preview import prepare_ring
        e=self.e;e.cancelled.set();e.cancelled=Event();e.serial+=1
        serial,cancelled,assets=e.serial,e.cancelled,e.assets
        e.frame_pending=True;e._start_frame_loading_progress()
        def loaded(result):
            if serial!=e.serial or cancelled.is_set():return
            e.frame_pending=False;e._finish_loading_progress()
            if result is None:return
            first_ring=getattr(e.viewer,'_scope',None)!=(100,False)
            e.result=result;e.viewer.show_result(result,False);self.layout.show_model(True)
            if first_ring:
                e.viewer.rot_x=25;e.viewer.rot_y=-35;e.viewer.zoom_level=1.15;e.viewer.queue_redraw()
            e.status.set(f'Ring {row.id:04X} - {row.name} - {len(result["texture_ids"])} textures - native ropes')
        def failed(exc):
            if serial!=e.serial:return
            e.frame_pending=False;e._finish_loading_progress()
            self.layout.show_model(False);e.status.set(f'Ring {row.id:04X}: {exc}')
        e.jobs.submit(lambda:prepare_ring(assets,row.id,cancelled),loaded,failed)
