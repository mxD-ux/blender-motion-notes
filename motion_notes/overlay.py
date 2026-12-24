# SPDX-License-Identifier: GPL-3.0-or-later
"""Lightweight overlay in the viewport only. Does not create renderable objects."""
import bpy
import blf
import gpu
import math
from mathutils import Vector
from gpu_extras.batch import batch_for_shader
from bpy_extras.view3d_utils import location_3d_to_region_2d
from .core import resolve,tag,REL

TEAL=(.17,.95,.84,1)
GOLD=(1,.70,.19,1)
BLUE=(.46,.74,1,1)
RED=(1,.30,.30,1)
PINK=(1,.42,.72,1)
INK=(.021,.043,.078,.96)
WHITE=(.96,.98,1,1)
SHADOW=(.008,.012,.024,.83)
cursor={}
font=0

def to_screen(c,world):
    return location_3d_to_region_2d(c.region,c.region_data,world)

def scale(c):
    return max(.85,c.preferences.system.ui_scale)

def right_edge(c):
    ui=next((r for r in c.area.regions if r.type=='UI'),None)
    if ui and c.space_data.show_region_ui and ui.x>c.region.x:
        return min(c.region.width,ui.x-c.region.x)
    return c.region.width

def layout(c):
    st=c.scene.mtnote
    s=scale(c)
    dg=c.view_layer.depsgraph
    occupied=[]
    edge=right_edge(c)
    out={}
    for p in st.pins:
        world,err=resolve(p,c.scene,dg)
        xy=to_screen(c,world)
        if xy is None:continue
        x,y=xy
        if not (-100<x<c.region.width+100 and -100<y<c.region.height+100):continue
        text=tag(p.uid)
        if st.names and p.label:text+='  '+p.label[:18]
        if err:text+=' !'
        size=13*s
        blf.size(font,size)
        w=blf.dimensions(font,text)[0]+15*s
        h=23*s
        left=x+12*s if x+w+18*s<edge else x-w-12*s
        for offset in (0,1,-1,2,-2,3,-3,4,-4,5,-5):
            base=max(2,min(c.region.height-h-2,y+s*7+offset*(h+s*3)))
            if all(left+w<a or left>b or base+h<d or base>e for a,b,d,e in occupied):break
        occupied.append((left,left+w,base,base+h))
        out[p.uid]=(xy,world,(left,base,w,h),text,err,p)
    return out

def pick_label(c,mouse):
    if not c.scene.mtnote.visible:return
    for uid,(xy,_,(x,y,w,h),*_) in reversed(list(layout(c).items())):
        if x<=mouse.x<=x+w and y<=mouse.y<=y+h or (mouse-xy).length<=7*scale(c):
            return uid

class Canvas:
    def __init__(self):
        self.v=[]
        self.colors=[]
        self.labels=[]

    def tri(self,a,b,c,color):
        self.v.extend([(a[0],a[1],0),(b[0],b[1],0),(c[0],c[1],0)])
        self.colors.extend((color,)*3)

    def rect(self,x,y,w,h,color):
        self.tri((x,y),(x+w,y),(x+w,y+h),color)
        self.tri((x,y),(x+w,y+h),(x,y+h),color)

    def line(self,a,b,w,color):
        a,b=Vector(a),Vector(b)
        d=(b-a).normalized()
        p=Vector((-d.y,d.x))*(w*.5)
        self.tri(a+p,a-p,b-p,color)
        self.tri(a+p,b-p,b+p,color)

    def dot(self,pt,r,color):
        x,y=pt
        last=(x+r,y)
        for i in range(1,25):
            angle=i*math.tau/24
            b=(x+r*math.cos(angle),y+r*math.sin(angle))
            self.tri(pt,last,b,color)
            last=b

    def arrow(self,a,b,color,s,gap=0):
        if a is None or b is None or (b-a).length<10*s:return
        d=(b-a).normalized()
        tip=b-gap*s*d
        root=tip-min(12*s,(b-a).length*.32)*d
        p=Vector((-d.y,d.x))*(5*s)
        self.line(a,root,4.5*s,SHADOW)
        self.line(a,root,2.2*s,color)
        self.tri(tip,root+p,root-p,color)

    def text(self,x,y,size,text,color):
        self.labels.append((x,y,size,text,color))

    def finish(self):
        if self.v:
            sh=gpu.shader.from_builtin('SMOOTH_COLOR')
            batch=batch_for_shader(sh,'TRIS',{'pos':self.v,'color':self.colors})
            sh.bind()
            batch.draw(sh)
        for x,y,size,text,col in self.labels:
            blf.size(font,size)
            blf.color(font,*col)
            blf.position(font,round(x),round(y),0)
            blf.draw(font,text)

def draw():
    c=bpy.context
    if not c.region_data or not c.scene or not hasattr(c.scene,'mtnote'):return
    st=c.scene.mtnote
    armed=c.window_manager.mtnote_armed
    if not armed and not (st.visible and st.pins):return
    s=scale(c)
    cv=Canvas()
    table=layout(c) if st.visible else {}
    active=st.active.uid if st.active else -1
    if st.show_links:
        for link in st.links:
            if link.a not in table or link.b not in table:continue
            a,b=table[link.a][0],table[link.b][0]
            cv.arrow(a,b,BLUE,s,8)
            if (b-a).length>115*s:
                m=a.lerp(b,.5)
                cv.rect(m.x-19*s,m.y-9*s,38*s,19*s,INK)
                cv.text(m.x-13*s,m.y-5*s,12*s,REL[link.kind],BLUE)
    for uid,(xy,world,box,text,err,p) in table.items():
        d=Vector(p.direction)
        if d.length>1e-10:
            cv.arrow(xy,to_screen(c,world+d),GOLD,s)
    if cursor.get('region')==c.region.as_pointer():
        cv.arrow(cursor['a'],cursor['b'],GOLD,s)
    for uid,(xy,world,(x,y,w,h),text,err,p) in table.items():
        color=RED if err else PINK if uid==st.source else GOLD if uid==active else TEAL
        cv.line(xy,(x if x>xy.x else x+w,y+h*.5),1.45*s,color)
        cv.dot(xy,7*s,SHADOW)
        cv.dot(xy,5.6*s,color)
        cv.dot(xy,2.7*s,INK)
        cv.rect(x,y,w,h,INK)
        cv.rect(x,y,2.8*s,h,color)
        cv.text(x+8*s,y+6*s,13*s,text,color)
    if armed:
        msg='Ctrl + MMB    Click to pin    ·    Drag to sketch    ·    Alt for part'
        if st.tree_picker:msg='Ctrl + MMB    Click to pin    ·    Drag to sketch    ·    Hold to pick'
        edge=right_edge(c)
        if edge<480*s:msg='Marking    Ctrl + MMB'
        blf.size(font,13*s)
        w=blf.dimensions(font,msg)[0]+24*s
        x=max(10*s,(edge-w)/2)
        cv.rect(x,26*s,w,28*s,INK)
        cv.rect(x,26*s,3*s,28*s,TEAL)
        cv.text(x+12*s,34*s,13*s,msg,WHITE)
    old=gpu.state.blend_get()
    try:
        gpu.state.blend_set('ALPHA')
        cv.finish()
        from . import picker
        if picker.active and picker.active.region==c.region.as_pointer():
            picker.active.draw(c)
    finally:
        gpu.state.blend_set(old)
