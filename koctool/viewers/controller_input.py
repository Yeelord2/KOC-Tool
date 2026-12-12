"""Resolution-independent controller icons; no font-dependent face symbols."""
import tkinter as tk
from tkinter import font
from functools import lru_cache
from PIL import Image,ImageDraw,ImageFont,ImageTk


@lru_cache(maxsize=64)
def _controller_image(buttons,width):
    """One antialiased icon strip for both native buttons and move rows."""
    scale=4;image=Image.new('RGBA',(width*scale,24*scale));draw=ImageDraw.Draw(image)
    def coords(points):return tuple(round(p*scale) for p in points)
    def line(points,fill):draw.line(coords(points),fill=fill,width=2*scale)
    def box(points,fill,outline):draw.rectangle(coords(points),fill=fill,outline=outline,width=scale)
    for i,token in enumerate(buttons):
        x=i*27
        if token=='plus':
            line((x+7,12,x+17,12),'#333');line((x+12,7,x+12,17),'#333');continue
        if token in ('square','cross','circle','triangle','direction'):
            draw.ellipse(coords((x+1,1,x+23,23)),fill='#20232b',outline='#626978',width=scale)
        if token=='square':draw.rectangle(coords((x+6,6,x+18,18)),outline='#e99edb',width=2*scale)
        elif token=='circle':draw.ellipse(coords((x+5,5,x+19,19)),outline='#f58380',width=2*scale)
        elif token=='cross':
            line((x+6,6,x+18,18),'#91baff');line((x+18,6,x+6,18),'#91baff')
        elif token=='triangle':
            # Two concentric equilateral triangles give all three strokes
            # the same thickness and keep the corners inside the button rim.
            draw.polygon(coords((x+12,6,x+18.5,17.5,x+5.5,17.5)),fill='#78d8bf')
            draw.polygon(coords((x+12,9.4,x+15.6,15.8,x+8.4,15.8)),fill='#20232b')
        elif token=='direction':
            wedge=((9,2),(15,2),(15,6),(12,10),(9,6))
            for turn in range(4):
                points=[]
                for px,py in wedge:
                    for _ in range(turn):px,py=24-py,px
                    points.extend((x+px,py))
                draw.polygon(coords(points),fill='#f4f4f5')
        elif token.startswith('stick_'):
            draw.ellipse(coords((x+1,1,x+23,23)),fill='#292c32',outline='#8e939a',width=scale)
            draw.ellipse(coords((x+3,2,x+21,20)),fill='#656b71',outline='#e3e5e7',width=scale)
            turns={'stick_up':0,'stick_right':1,'stick_down':2,'stick_left':3}[token]
            points=[]
            for px,py in ((12,4),(5,17),(19,17)):
                for _ in range(turns):px,py=24-py,px
                points.extend((x+px,py))
            draw.polygon(coords(points),fill='#f5f5f5')
        else:
            spirit=token=='spirit';label='魂' if spirit else token
            box((x+1,1 if spirit else 3,x+23,23 if spirit else 21),
                '#c63846' if spirit else '#262933','#7c1829' if spirit else '#626978')
            size=(18 if spirit else 9 if len(token)>2 else 12)*scale
            try:text_font=ImageFont.truetype('msgothic.ttc' if spirit else 'segoeuib.ttf',size)
            except OSError:text_font=ImageFont.load_default(size=size)
            draw.text(coords((x+12,12)),label,font=text_font,fill='white',anchor='mm')
    return image.resize((width,24),Image.Resampling.LANCZOS)


def controller_photo(buttons,master,*,width=None):
    buttons=tuple(buttons)
    width=max(1,len(buttons)*27-3) if width is None else width
    return ImageTk.PhotoImage(_controller_image(buttons,width),master=master)


class ControllerInput(tk.Canvas):
    SIZE=24
    def __init__(self,parent,label,buttons,*,width=None):
        self.text_font=font.nametofont('TkDefaultFont',root=parent)
        self.annotation='(Right Stick)' if any(b.startswith('stick_') for b in buttons) else ''
        self.annotation_width=self.text_font.measure(self.annotation)+6 if self.annotation else 0
        if width is None:
            width=max(1,len(buttons)*27-3)+self.annotation_width
            if label:width+=self.text_font.measure(label)+8
        super().__init__(parent,width=width,height=26,highlightthickness=0,bg='#f0f0f0')
        self.label,self.buttons=label,buttons
        self.icons=controller_photo(buttons,self)
        self._width=None
        self.bind('<Configure>',self._resize)
        self._draw(width)

    def destroy(self):
        super().destroy()
        self.icons=None  # PhotoImage deletion must run on the UI thread.

    def _resize(self,event):
        if event.width!=self._width:self._draw(event.width)

    def _draw(self,width):
        self._width=width;self.delete('all')
        size=self.SIZE;icons_width=max(0,len(self.buttons)*(size+3)-3)+self.annotation_width
        label_width=self.text_font.measure(self.label)
        same_line=not self.label or label_width+icons_width+8<=width
        if self.label:
            text=self.create_text(0,0,anchor='nw',text=self.label,font=self.text_font,
                                  width=max(80,width-(icons_width+8) if same_line else width))
            bbox=self.bbox(text);text_height=bbox[3]-bbox[1]
        else:text_height=0
        height=max(size,text_height) if same_line else text_height+size+4
        if self.label and same_line:self.move(text,0,(height-text_height)//2)
        x=label_width+8 if self.label and same_line else 0
        y=(height-size)//2 if same_line else text_height+4
        if self.buttons:self.create_image(x,y,anchor='nw',image=self.icons)
        if self.annotation:self.create_text(x+self.icons.width()+6,y+size/2,
            anchor='w',text=self.annotation,font=self.text_font)
        if self.winfo_reqheight()!=height:self.configure(height=height)
