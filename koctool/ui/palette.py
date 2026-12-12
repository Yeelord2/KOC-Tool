"""The original texture viewer palette, shared with archive previews."""
import tkinter as tk
from tkinter import ttk


def effective_color_count(picture):
    palette = picture.get('palette') or []
    declared = int(picture.get('effective_color_count') or picture.get('color_count') or len(palette))
    width, height = picture.get('width', 0), picture.get('height', 0)
    indexed4 = ('4' in str(picture.get('storage_mode', '')) or
                (width and height and picture.get('image_size') == (width * height + 1) // 2))
    if indexed4 and len(palette) >= 32 and all(not any(c) for c in palette[16:32]):
        declared = min(declared, 16)
    return min(256, max(0, declared), len(palette))


class PaletteGrid(ttk.Frame):
    """Fixed sixteen-by-sixteen grid of borderless 10px swatches.

    Only actual colours are displayed, matching the original Texture Viewer.
    Canvas items keep that appearance without creating 256 child windows.
    """
    def __init__(self, parent, heading=False, columns=16):
        super().__init__(parent)
        self.palette, self.cells, self.tooltip = [], [], None
        self.columns = columns
        if heading:
            ttk.Label(self, text='Palette:', anchor='w').pack(fill='x', pady=(0, 5))
        self.canvas = tk.Canvas(self, width=columns*10, height=160, highlightthickness=0,
                                bd=0, bg='#f0f0f0')
        self.canvas.pack(anchor='nw')
        self.canvas.bind('<Motion>', self._hover)
        self.canvas.bind('<Leave>', self._hide_tooltip)
        self.canvas.bind('<Destroy>', self._hide_tooltip)
        self.canvas.bind('<Button-1>', self._copy)
        self.hover_index = None

    def set_picture(self, picture):
        self._hide_tooltip()
        palette = list((picture.get('palette') or [])[:effective_color_count(picture)])
        if palette == self.palette:
            return
        self.palette = palette
        self.canvas.delete('all')
        columns = self.columns
        self.cells = [self.canvas.create_rectangle((i % columns) * 10, (i // columns) * 10,
                     (i % columns + 1) * 10, (i // columns + 1) * 10,
                     fill='#%02x%02x%02x' % tuple(color[:3]), outline='')
                      for i, color in enumerate(self.palette)]

    def _index(self, event):
        if not (0 <= event.x < self.columns*10 and 0 <= event.y < self.canvas.winfo_height()):
            return None
        index = event.y // 10 * self.columns + event.x // 10
        return index if index < len(self.palette) else None

    def _hide_tooltip(self, _event=None):
        if self.tooltip is not None:
            self.tooltip.destroy()
            self.tooltip = None
        self.hover_index = None

    def _hover(self, event):
        index = self._index(event)
        if index == self.hover_index:
            return
        self._hide_tooltip()
        if index is None:
            return
        self.hover_index = index
        r, g, b, a = self.palette[index]
        self.tooltip = tk.Toplevel(self)
        self.tooltip.overrideredirect(True)
        self.tooltip.geometry(f'+{event.x_root+10}+{event.y_root+10}')
        tk.Label(self.tooltip, text=f'Index: {index}\nR: {r}\nG: {g}\nB: {b}\nA: {a}',
                 bg='#fff', fg='#000', relief='solid', bd=1, justify='left', padx=4, pady=2).pack()

    def _copy(self, event):
        index = self._index(event)
        if index is not None:
            self.clipboard_clear()
            self.clipboard_append('#' + ''.join(f'{v:02X}' for v in self.palette[index]))
