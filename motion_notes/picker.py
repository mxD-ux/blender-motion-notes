# SPDX-License-Identifier: GPL-3.0-or-later
"""In-viewport picker. Object parenting, collection membership and skinning are separate paths."""
import bmesh
import blf
from mathutils import Vector
from . import core
from .overlay import Canvas, to_screen, right_edge, scale, TEAL, GOLD, WHITE, INK

active=None
DELAY=.38

class Node:
    def __init__(self, text, kind='', data=None, note='', children=None, opened=False):
        self.text,self.kind,self.data,self.note=text,kind,data,note
        self.children=children or []
        self.opened=opened

def flatten(roots):
    rows=[]
    def walk(node,depth):
        rows.append((node,depth))
        if node.opened:
            for child in node.children:walk(child,depth+1)
    for n in roots:walk(n,0)
    return rows

def collection_tree(scene,obj):
    # Show just paths to the hit object, never scan unrelated geometry.
    owners=set(obj.users_collection)
    def walk(coll):
        paths=[]
        for child in coll.children:paths.extend(walk(child))
        if coll not in owners and not paths:return []
        return [Node(coll.name,'COLLECTION',coll,'Collection',paths,True)]
    out=[]
    for child in scene.collection.children:out+=walk(child)
    if scene.collection in owners:out.insert(0,Node(scene.collection.name,'COLLECTION',scene.collection,'Root'))
    return out

def face_info(o,ev,face):
    with core.mesh_view(ev) as me:return mesh_info(o,me,face)

def mesh_info(o,me,face):
    """Only expose original mesh IDs if hit loops and endpoints can be verified."""
    if o.type!='MESH':return None
    src=o.data
    if not 0<=face<len(me.polygons):return None
    size=lambda m:(len(m.vertices),len(m.edges),len(m.polygons))
    if size(src)!=size(me):return None
    if o.mode=='EDIT':
        bm=bmesh.from_edit_mesh(src)
        if (len(bm.verts),len(bm.edges),len(bm.faces))!=size(src):return None
        bm.faces.ensure_lookup_table()
        if [v.index for v in bm.faces[face].verts]!=list(me.polygons[face].vertices):return None
    def values(mesh):
        poly=mesh.polygons[face]
        return tuple(poly.vertices),[(mesh.loops[i].edge_index,
              tuple(sorted(mesh.edges[mesh.loops[i].edge_index].vertices))) for i in poly.loop_indices]
    info=values(me)
    if info!=values(src):return None
    if o.mode=='EDIT':
        bm.edges.ensure_lookup_table()
        for idx,ends in info[1]:
            if tuple(sorted(v.index for v in bm.edges[idx].verts))!=ends:return None
    return info

def bone_paths(o,rig,tri):
    strength={}
    if o.parent==rig and o.parent_type=='BONE' and o.parent_bone:
        strength[o.parent_bone]=1.
    if tri:
        for v,w in zip(*tri):
            for g in o.data.vertices[v].groups:
                if g.group>=len(o.vertex_groups):continue
                name=o.vertex_groups[g.group].name
                bone=rig.data.bones.get(name)
                if bone and bone.use_deform and g.weight*w>1e-6:
                    strength[name]=strength.get(name,0.)+w*g.weight
    result=[]
    for name in sorted(strength,key=strength.get,reverse=True):
        bone=rig.data.bones.get(name)
        if not bone:continue
        dest=result
        for b in list(reversed(bone.parent_recursive))+[bone]:
            node=next((n for n in dest if n.text==b.name),None)
            if not node:
                weight=strength.get(b.name)
                node=Node(b.name,'BONE',(rig,b.name),f'{weight:.0%}' if weight else 'Parent',opened=True)
                dest.append(node)
            dest=node.children
    return result

def dist2(mouse,a,b):
    if a is None or b is None:return 1e20
    d=b-a
    fac=max(0,min(1,(mouse-a).dot(d)/max(1e-10,d.length_squared)))
    return (mouse-(a+fac*d)).length_squared

def trim(s,w):
    if blf.dimensions(0,s)[0]<=w:return s
    while s and blf.dimensions(0,s+'…')[0]>w:s=s[:-1]
    return s+'…'

class Picker:
    def __init__(self,c,xy,hit):
        self.region=c.region.as_pointer()
        self.pt=xy.copy()
        self.hit=hit
        self.frame=c.scene.frame_current
        self.roots=[]
        self.info=None
        self.xyz={}
        self.world={}
        self.index=0
        self.offset=0
        o,location,f,matrix=hit
        dg=c.evaluated_depsgraph_get()
        ev=o.evaluated_get(dg)
        if any(abs(a-b)>1e-5 for ra,rb in zip(matrix,ev.matrix_world) for a,b in zip(ra,rb)):
            raise ValueError('Use Selection or 3D Cursor for instances')
        with core.mesh_view(ev) as me:
            self.info=mesh_info(o,me,f)
            self.tri=core.triangle(me,f,matrix.inverted_safe()@location) if self.info else None
            if self.tri:
                for i in self.info[0]:
                    self.world[i]=matrix@me.vertices[i].co
                    self.xyz[i]=to_screen(c,self.world[i])
        self.roots.append(Node('Mark this point','POINT',note='Surface') if self.tri else Node('Object level only',note='IDs unavailable'))
        rig=o.find_armature()
        if rig:
            bb=bone_paths(o,rig,self.tri)
            self.roots.append(Node(rig.name,'RIG',rig,'Armature',bb))
        group=collection_tree(c.scene,o)
        if group:self.roots.append(Node('Collections',note=str(len(o.users_collection)),children=group))
        parents=core.ancestors(o)
        level=self.roots
        for ob in parents:
            n=Node(ob.name,'OBJECT',ob,'Parent',opened=True)
            level.append(n)
            level=n.children
        leaf=Node(o.name,'OBJECT',o,'Hit object',opened=True)
        level.append(leaf)
        if self.tri:
            self.face=Node(f'Face  F{f}','FACE',f,f'{len(self.info[1])} edges')
            leaf.children.append(self.face)
            self.edges=sorted(self.info[1],key=lambda e:dist2(xy,*(self.xyz[i] for i in e[1])))
            # Vertices are created only when the corresponding edge is opened.
            for k,(i,pair) in enumerate(self.edges):
                self.face.children.append(Node(f'Edge  E{i}','EDGE',(i,pair),'Nearest' if k==0 else '2 ends'))
        self.rows=flatten(self.roots)
        self.index=next(i for i,(node,d) in enumerate(self.rows) if node==leaf)
        self.s=s=scale(c)
        self.row=26*s
        self.w=w=min(360*s,max(165*s,right_edge(c)-12*s))
        self.h=36*s
        self.foot=28*s
        self.limit=max(2,min(13,int((c.region.height-self.h-self.foot-42*s)/self.row)))
        self.x=xy.x+34*s if xy.x+42*s+w<right_edge(c) else xy.x-w-34*s
        self.x=max(6*s,min(max(6*s,right_edge(c)-w-6*s),self.x))
        bottom=min(self.limit,len(self.rows)+4)*self.row+self.h+self.foot+8*s
        self.y=min(c.region.height-10*s,max(bottom,xy.y+123*s))
        self.limit=min(self.limit,max(2,int((self.y-self.h-self.foot-6*s)/self.row)))
        self.ensure()
        self.hilite(c)

    def expandable(self,n):
        return bool(n.children) or n.kind=='EDGE'

    def ensure(self):
        self.index=min(max(self.index,0),len(self.rows)-1)
        self.offset=min(self.offset,self.index)
        self.offset=max(0,self.offset,self.index-self.limit+1)
        self.offset=min(self.offset,max(0,len(self.rows)-self.limit))

    def indent(self,d):return min(6,d)*13*self.s

    def toggle(self,c):
        node=self.rows[self.index][0]
        if node.kind=='EDGE' and not node.children:
            node.children=[Node(f'Vertex  V{i}','VERT',i,'Endpoint') for i in node.data[1]]
        if not node.children:return
        node.opened=not node.opened
        self.rows=flatten(self.roots)
        if node.opened:
            self.offset=max(self.offset,self.index+min(3,len(node.children))+1-self.limit)
        self.ensure()
        self.hilite(c)

    def row_at(self,xy):
        if not self.x<=xy.x<=self.x+self.w:return None
        row=int((self.y-self.h-xy.y)//self.row)
        if row<0 or row>=self.limit or self.offset+row>=len(self.rows):return None
        return self.offset+row

    def hilite(self,c):
        node=self.rows[self.index][0]
        self.lines=[]
        self.dots=[]
        def line(a,b):
            if a is not None and b is not None:self.lines.append((a,b))
        def dot(p):
            if p is not None:self.dots.append(p)
        if node.kind=='VERT':dot(self.xyz[node.data])
        elif node.kind=='EDGE':
            a,b=(self.xyz[i] for i in node.data[1])
            line(a,b);dot(a);dot(b)
        elif node.kind=='FACE':
            for _,(i,j) in self.info[1]:line(self.xyz[i],self.xyz[j])
        elif node.kind=='BONE':
            rig,name=node.data
            b=rig.pose.bones.get(name)
            if b:
                a,b=(to_screen(c,rig.matrix_world@x) for x in (b.head,b.tail))
                line(a,b);dot(a);dot(b)
        elif node.kind=='OBJECT' and node.data.type=='MESH':
            ob=node.data.evaluated_get(c.view_layer.depsgraph)
            v=[to_screen(c,ob.matrix_world@Vector(x)) for x in ob.bound_box]
            for i in range(4):
                line(v[i],v[(i+1)%4]);line(v[i+4],v[(i+1)%4+4]);line(v[i],v[i+4])
        elif node.kind=='OBJECT':
            dot(to_screen(c,core.center(node.data,c.view_layer.depsgraph)))
        else:dot(self.pt)

    def choose(self,c):
        node=self.rows[self.index][0]
        if not node.kind:return None
        o,location,face,matrix=self.hit
        sc=c.scene
        dg=c.evaluated_depsgraph_get()
        if sc.frame_current!=self.frame:raise ValueError('Frame changed. Hold to pick again')
        ev=o.evaluated_get(dg)
        k=node.kind
        if k=='OBJECT':
            p=core.part_mark(sc,dg,[node.data])
            p.label=node.data.name
        elif k=='RIG':
            p=core.new(sc,k,location,node.data)
            p.label='Rig '+node.data.name
        elif k=='BONE':
            rig,name=node.data
            b=rig.pose.bones.get(name)
            if not b:raise ValueError('Bone changed')
            p=core.new(sc,k,rig.matrix_world@((b.head+b.tail)*.5),rig)
            p.bone=name
            p.label=name
        elif k=='COLLECTION':
            p=core.surface(sc,dg,o,location,face,matrix) if self.tri else core.new(sc,'SPACE',location,o)
            p.kind=k
            p.group=node.data
            p.label='Collection '+node.data.name
        else:
            if not self.tri or self.info!=face_info(o,ev,face):raise ValueError('Topology changed. Pick again')
            if k in {'FACE','POINT'}:
                p=core.surface(sc,dg,o,location,face,matrix)
                if k=='POINT':return p
                p.kind='FACE'
                p.element=face
            elif k=='EDGE':
                idx,pair=node.data
                center=(self.world[pair[0]]+self.world[pair[1]])*.5
                p=core.new(sc,k,center,o)
                p.ends=pair
                p.element=idx
            elif k=='VERT':
                p=core.new(sc,k,self.world[node.data],o)
                p.element=node.data
            else:raise ValueError('Unknown level')
            p.face=face
            me=o.data
            p.nverts=len(me.vertices)
            p.nedges=len(me.edges)
            p.nfaces=len(me.polygons)
            p.boundary=','.join(map(str,self.info[0]))
            p.label=node.text.replace('  ',' ')
        return p

    def event(self,c,e,xy):
        if c.scene.frame_current!=self.frame:return 'CANCEL'
        if e.type=='MOUSEMOVE' or (e.type=='LEFTMOUSE' and e.value=='PRESS'):
            row=self.row_at(xy)
            if row is not None and self.index!=row:
                self.index=row
                self.hilite(c)
            if e.type=='LEFTMOUSE':
                if row is None:return 'CANCEL'
                node,d=self.rows[row]
                if not node.kind or (self.expandable(node) and xy.x<=self.x+27*self.s+self.indent(d)):
                    self.toggle(c)
                else:return 'CHOOSE'
        elif e.value=='PRESS':
            node=self.rows[self.index][0]
            if e.type in {'WHEELUPMOUSE','WHEELDOWNMOUSE'}:
                by=1 if e.type=='WHEELDOWNMOUSE' else -1
                self.offset=max(0,min(self.offset+by,len(self.rows)-self.limit))
                row=self.row_at(xy)
                if row is not None:self.index=row
                self.index=min(self.offset+self.limit-1,max(self.index,self.offset))
                self.hilite(c)
            elif e.type in {'UP_ARROW','DOWN_ARROW'}:
                self.index+=1 if e.type=='DOWN_ARROW' else -1
                self.ensure()
                self.hilite(c)
            elif e.type in {'RIGHT_ARROW','LEFT_ARROW','SPACE'}:
                if e.type=='SPACE' or node.opened==(e.type=='LEFT_ARROW'):self.toggle(c)
            elif e.type in {'RET','NUMPAD_ENTER'}:
                if node.kind:return 'CHOOSE'
                self.toggle(c)
        return None

    def draw(self,c):
        s,x,y,w=self.s,self.x,self.y,self.w
        cv=Canvas()
        dim=(.65,.74,.84,1)
        bg=(.047,.078,.12,1)
        shadow=(.002,.006,.013,.66)
        node=self.rows[self.index][0]
        color=GOLD if node.kind in {'EDGE','VERT','FACE'} else TEAL
        for a,b in self.lines:
            size=(1.4 if node.kind=='OBJECT' else 3)*s
            cv.line(a,b,size+2*s,shadow)
            cv.line(a,b,size,color)
        cv.dot(self.pt,5*s,shadow)
        cv.dot(self.pt,3*s,WHITE)
        for p in self.dots:
            cv.dot(p,6*s,shadow)
            cv.dot(p,4.5*s,color)
            cv.dot(p,1.8*s,INK)
        rows=self.rows[self.offset:self.offset+self.limit]
        length=self.h+len(rows)*self.row+self.foot
        bottom=y-length
        cv.rect(x-3*s,bottom-4*s,w+6*s,length+6*s,shadow)
        cv.rect(x,bottom,w,length,(.022,.039,.066,.995))
        cv.rect(x,y-self.h,w,self.h,bg)
        cv.rect(x,y-2*s,w,2*s,TEAL)
        cv.text(x+12*s,y-23*s,14*s,'Pick a target',TEAL)
        count=f'{self.index+1}  /  {len(self.rows)}'
        blf.size(0,11*s)
        cv.text(x+w-13*s-blf.dimensions(0,count)[0],y-22*s,11*s,count,dim)
        for i,(n,d) in enumerate(rows):
            mid=y-self.h-(i+.5)*self.row
            on=self.index==self.offset+i
            accent=GOLD if n.kind in {'FACE','EDGE','VERT'} else TEAL
            if on:
                cv.rect(x+3*s,mid-self.row*.5,w-6*s,self.row,(.115,.212,.31,1))
                cv.rect(x+3*s,mid-self.row*.5,2.5*s,self.row,accent)
            left=x+self.indent(d)+16*s
            if d:
                cv.rect(left-13*s,mid-self.row*.5,s,self.row,(.18,.28,.37,1))
                cv.rect(left-13*s,mid,7*s,s,(.18,.28,.37,1))
            if self.expandable(n):
                pts=((-4,2.5),(4,2.5),(0,-3.5)) if n.opened else ((-2.5,-4),(-2.5,4),(3.5,0))
                cv.tri(*[(left+dx*s,mid+dy*s) for dx,dy in pts],accent)
            else:cv.dot((left,mid),2.2*s,accent if n.kind else dim)
            blf.size(0,11*s)
            aside=x+w-13*s-blf.dimensions(0,n.note)[0]
            cv.text(aside,mid-4*s,11*s,n.note,accent if on or n.note=='Nearest' else dim)
            blf.size(0,13*s)
            cv.text(left+12*s,mid-4.6*s,13*s,trim(n.text,aside-left-20*s),accent if on else WHITE)
        if self.limit<len(self.rows):
            unit=len(rows)*self.row/len(self.rows)
            cv.rect(x+w-4*s,y-self.h-(self.offset+self.limit)*unit,2.5*s,self.limit*unit,TEAL)
        cv.rect(x,bottom,w,self.foot,bg)
        blf.size(0,11*s)
        hint='Expand with triangle   ·   Click name to mark   ·   Esc cancel'
        if self.limit<len(self.rows):hint='Scroll   ·   Expand with triangle   ·   Click name   ·   Esc cancel'
        if blf.dimensions(0,hint)[0]>w-20*s:hint='Click name to mark  ·  Esc cancel'
        cv.text(x+11*s,bottom+10*s,11*s,hint,dim)
        cv.finish()
