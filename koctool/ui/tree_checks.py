"""Standard ttk checkbuttons for the visible rows of a Treeview.

Treeview has no native checkbox cell. Recycle real themed controls over the
visible cells, instead of drawing Unicode substitutes or creating a widget
for every strip in a model.
"""
import tkinter as tk
from tkinter import ttk


class TreeChecks:
    def __init__(self, tree, column, toggle):
        self.tree, self.column, self.toggle = tree, column, toggle
        self.states, self.controls = {}, []
        self.backgrounds = {}
        self.pending = None
        for event in ('<Configure>', '<Map>', '<ButtonRelease-1>', '<KeyRelease>',
                      '<<TreeviewOpen>>', '<<TreeviewClose>>', '<<TreeviewSelect>>'):
            tree.bind(event, self.schedule, add='+')
        tree.bind('<Destroy>', self._destroy, add='+')

    def _destroy(self, event):
        if event.widget == self.tree:
            if self.pending is not None:
                self.tree.after_cancel(self.pending)
                self.pending = None
            # Tk variables must be released on the UI thread, not later by
            # cyclic garbage collection in a texture worker.
            self.controls.clear()
            self.toggle = None

    def schedule(self, _event=None):
        if self.pending is None:
            self.pending = self.tree.after_idle(self.refresh)

    def set(self, item, value):
        self.states[item] = value
        self.schedule()

    def refresh(self):
        self.pending = None
        tree = self.tree
        seen, rows = set(), []
        if tree.winfo_ismapped():
            for y in range(0,tree.winfo_height(),4):
                item = tree.identify_row(y)
                if item and item not in seen:
                    seen.add(item)
                    box = tree.bbox(item,self.column)
                    if box and box[1] >= 0 and box[1]+box[3] <= tree.winfo_height():
                        rows.append((item,box))
        style = ttk.Style(tree)
        for i,(item,(x,y,w,h)) in enumerate(rows):
            if i == len(self.controls):
                var = tk.IntVar(tree)
                button = ttk.Checkbutton(tree, variable=var, onvalue=1, offvalue=0, takefocus=False)
                button.bind('<MouseWheel>',lambda event:tree.yview_scroll(-int(event.delta/120),'units'))
                self.controls.append((button,var))
            button,var = self.controls[i]
            var.set(self.states.get(item,1))
            selected = item in tree.selection()
            name = f'ModelRow{int(selected)}.TCheckbutton'
            background = style.lookup(tree.cget('style') or 'Treeview','background',('selected',) if selected else ()) or 'white'
            if self.backgrounds.get(name)!=background:
                style.configure(name,background=background,padding=0)
                style.map(name,background=[('active',background),('!active',background)])
                self.backgrounds[name]=background
            button.configure(style=name,command=lambda node=item:self.toggle(node))
            # Configure re-reads the variable and clears ttk's alternate bit.
            # Apply the mixed state after configuring the recycled control.
            button.state(['!selected','alternate'] if var.get()==-1 else ['!alternate'])
            bw,bh = button.winfo_reqwidth(),button.winfo_reqheight()
            button.place(x=x+(w-bw)//2,y=y+(h-bh)//2,width=bw,height=bh)
            button.lift()
        for button,_ in self.controls[len(rows):]:
            button.place_forget()
