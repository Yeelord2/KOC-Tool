"""Promotion availability in the Edit Mode Editor."""
from koctool.model import promotion_availability
from koctool.viewers.wrestler_availability_panel import WrestlerAvailabilityPanel


class PromotionAvailabilityPanel(WrestlerAvailabilityPanel):
    model=promotion_availability
    title='Promotions'
    singular='Promotion'
    description='All native promotions, including hidden groups.'

    def selected(self,event=None):
        if self.loading or not self.parent.winfo_ismapped():return
        row=self.items.get(self.index());ready=self.ready(row)
        for button in (self.details_button,self.reset_button):button.state(['!disabled' if ready else 'disabled'])
        self.layout.show_model(False)
        if row is not None:
            try:
                from koctool.model.promotion_logos import SPECS,decode_logo
                spec=SPECS[self.e.assets.profile];source=self.layout.catalogue.source
                data=source.read(self.bank_id);p=16+row.id*spec.stride+spec.offset
                logo=int.from_bytes(data[p:p+spec.size],'little')
                if 0<=logo<=spec.count:self.layout.show_image(decode_logo(source.read(spec.first_file+logo)))
            except (ValueError,IndexError,OSError) as exc:self.e.status.set(str(exc))
        self.note.configure(text='Availability controls this promotion in the selected roster. Edit names and membership in Promotion Editor.')

    def open_record(self):
        row=self.items.get(self.index())
        if self.ready(row) and self.e.flush_to_memory():
            self.e.app.open_stable_editor(promotion=(self.bank_id,row.id))
