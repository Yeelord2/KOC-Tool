"""Eleven-axis parameter charts. Value edits only move the value polygon."""
import math
import tkinter as tk
from koctool.viewers.ArchivePreview import Tooltip


class ParameterChart(tk.Canvas):
    def __init__(self,parent,variables,labels,*,defence=False):
        super().__init__(parent,width=330,height=250,highlightthickness=0,bg='#f0f0f0')
        self.variables,self.labels=variables,labels;self.values=None;self.job=None
        self.cx,self.cy,self.radius=165,125,106
        self.angles=[-math.pi/2+i*math.tau/len(variables) for i in range(len(variables))]
        colours=('#315c79','#294b65','#203b51','#172c3c','#111e29') if defence else ('#87444b','#71383f','#5a2d35','#43242b','#2b1b23')
        self.rings=[];self.spokes=[]
        for scale,colour in zip((1,.8,.6,.4,.2),colours):
            self.rings.append((self.create_polygon(self.points([scale]*len(variables)),fill=colour,outline='#50565d',width=1),scale))
        for angle in self.angles:
            self.spokes.append(self.create_line(self.cx,self.cy,self.cx+self.radius*math.cos(angle),self.cy+self.radius*math.sin(angle),fill='#4e5358'))
        self.rim=self.create_polygon(self.points([1]*len(variables)),fill='',outline='#7f8891',width=3)
        self.polygon=self.create_polygon(self.points([0]*len(variables)),fill='',outline='#e5cc35',width=3)
        self.dots=[self.create_oval(0,0,0,0,fill='#ffe568',outline='') for _ in variables]
        self.tooltip=Tooltip(self,'');self.bind('<Motion>',self._hover)
        self.traces=[v.trace_add('write',self.schedule) for v in variables]
        self.bind('<Destroy>',self.close,add='+');self.refresh()
        self.bind('<Configure>',self.resize,add='+')

    def resize(self,event):
        cx,cy=event.width/2,event.height/2
        radius=max(1,min(106,cx-5,cy-5))
        if (cx,cy,radius)==(self.cx,self.cy,self.radius):return
        self.cx,self.cy,self.radius=cx,cy,radius
        for item,scale in self.rings:self.coords(item,*self.points([scale]*len(self.variables)))
        for item,angle in zip(self.spokes,self.angles):
            self.coords(item,self.cx,self.cy,self.cx+self.radius*math.cos(angle),self.cy+self.radius*math.sin(angle))
        self.coords(self.rim,*self.points([1]*len(self.variables)))
        self.values=None
        if self.job:self.after_cancel(self.job);self.job=None
        self.refresh()

    def points(self,values):
        return [coord for angle,value in zip(self.angles,values)
                for coord in (self.cx+self.radius*value*math.cos(angle),self.cy+self.radius*value*math.sin(angle))]

    def schedule(self,*args):
        if self.job is None:self.job=self.after_idle(self.refresh)

    def refresh(self):
        self.job=None
        try:values=tuple(max(0,min(10,int(v.get()))) for v in self.variables)
        except ValueError:return  # Keep the shape while a field is temporarily empty.
        if values==self.values:return
        self.values=values;points=self.points([v/10 for v in values]);self.coords(self.polygon,*points)
        for i,dot in enumerate(self.dots):
            x,y=points[2*i:2*i+2];self.coords(dot,x-2,y-2,x+2,y+2)

    def _hover(self,event):
        angle=(math.atan2(event.y-self.cy,event.x-self.cx)+math.pi/2)%math.tau
        index=round(angle/math.tau*len(self.variables))%len(self.variables)
        text=f'{self.labels[index]}: {self.variables[index].get()} / 10'
        if self.tooltip.text!=text:
            self.tooltip.text=text
            if self.tooltip.tip:self.tooltip.hide();self.tooltip.enter()

    def close(self,event):
        if event.widget is not self:return
        if self.job:self.after_cancel(self.job)
        for var,trace in zip(self.variables,self.traces):var.trace_remove('write',trace)
        # Destroyed canvases can live in tooltip/reference cycles. Release Tk
        # variables here on the UI thread, before a preview worker collects them.
        self.variables=[];self.traces=[];self.job=None
