"""Shared, non-destructive texture display for the viewer and archive pane."""

import math
from PIL import Image, ImageTk

BACKGROUND = '#606060'


def display_rgba(image, ignore_ps2=False, ignore_all=False):
    output = image.convert('RGBA')
    if ignore_all:
        output.putalpha(255)
    elif ignore_ps2:
        output.putalpha(output.getchannel('A').point([min(255, a * 2) for a in range(256)]))
    return output


def enable_maximize(window):
    # Transient Tk windows lose their native maximise button on Windows.
    window.transient('')
    window.resizable(True, True)


def toggle_maximize(window):
    window.state('normal' if window.state() == 'zoomed' else 'zoomed')


class TextureCanvas:
    """Render only the visible pixels at true zoom; retain unchanged Tk images."""
    def __init__(self, canvas):
        self.canvas = canvas
        canvas.configure(background=BACKGROUND)
        self.source = self.rgba = self.photo = self.args = None
        self.source_key = self.draw_key = self.item = self.region = None
        self.placement_key = None

    def draw(self, image, zoom=1.0, ignore_ps2=True, ignore_all=False):
        self.args = image, zoom, ignore_ps2, ignore_all
        width, height = self.canvas.winfo_width(), self.canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        source_key = (id(image), bool(ignore_ps2), bool(ignore_all))
        if source_key != self.source_key:
            self.source, self.source_key = image, source_key
            self.rgba = display_rgba(image, ignore_ps2, ignore_all)
        scaled_width = max(1, round(image.width * zoom))
        scaled_height = max(1, round(image.height * zoom))
        region = (0, 0, max(width, scaled_width), max(height, scaled_height))
        if region != self.region:
            self.canvas.configure(scrollregion=region)
            self.region = region
        x, y = max(0, (width - scaled_width) // 2), max(0, (height - scaled_height) // 2)
        left = max(0, math.floor(self.canvas.canvasx(0) - x))
        top = max(0, math.floor(self.canvas.canvasy(0) - y))
        right = min(scaled_width, math.ceil(self.canvas.canvasx(width) - x))
        bottom = min(scaled_height, math.ceil(self.canvas.canvasy(height) - y))
        if right <= left or bottom <= top:
            return
        key = source_key, scaled_width, scaled_height, left, top, right, bottom
        if key != self.draw_key:
            bounds = (left * image.width / scaled_width, top * image.height / scaled_height,
                      right * image.width / scaled_width, bottom * image.height / scaled_height)
            if zoom == 1.0:
                visible = self.rgba.crop((left, top, right, bottom))
            else:
                visible = self.rgba.transform((right - left, bottom - top), Image.Transform.EXTENT,
                                               bounds, Image.Resampling.NEAREST if zoom >= 1 else Image.Resampling.BILINEAR)
            background = Image.new('RGBA', visible.size, BACKGROUND)
            background.alpha_composite(visible)
            self.photo = ImageTk.PhotoImage(background, master=self.canvas)
            self.draw_key = key
        placement = (key, x+left, y+top)
        exists = self.item is not None and self.canvas.type(self.item)
        if exists and placement == self.placement_key:
            return
        if not exists:
            self.canvas.delete('all')
            self.item = self.canvas.create_image(x + left, y + top, anchor='nw', image=self.photo)
        else:
            self.canvas.coords(self.item, x + left, y + top)
            self.canvas.itemconfigure(self.item, image=self.photo)
        self.placement_key = placement

    def xview(self, *args):
        self.canvas.xview(*args)
        if self.args:
            self.draw(*self.args)

    def yview(self, *args):
        self.canvas.yview(*args)
        if self.args:
            self.draw(*self.args)

    def close(self):
        self.source = self.rgba = self.photo = self.args = None
