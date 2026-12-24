# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene-local motion annotations. No marker objects, mesh changes or rig constraints."""
import bpy
import bmesh
import json
import os
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from mathutils import Vector, geometry
from bpy.props import (BoolProperty, CollectionProperty, EnumProperty, FloatVectorProperty,
                       IntProperty, IntVectorProperty, PointerProperty, StringProperty)

KINDS = [
    ('POINT', 'Surface', 'Follows a triangle'),
    ('SPACE', 'Space', 'Fixed world position'),
    ('PART', 'Part', 'One or more objects'),
    ('PATCH', 'Region', 'Selected vertices in Edit Mode'),
    ('BONE', 'Bone', 'Pose bone midpoint'),
    ('FACE', 'Face', 'Face under the cursor'),
    ('EDGE', 'Edge', 'Original edge midpoint'),
    ('VERT', 'Vertex', 'Original mesh vertex'),
    ('COLLECTION', 'Collection', 'Collection containing the marked object'),
    ('RIG', 'Armature', 'Rig associated with this object'),
]
RELATIONS = [
    ('DRIVE', 'Drives', 'Source drives target'),
    ('HINGE', 'Hinge', 'Target rotates around source'),
    ('SLIDE', 'Slide', 'Target slides relative to source'),
    ('AXIS', 'Axis', 'Source and target define a 3D axis'),
    ('AIM', 'Aim', 'Source points toward target'),
    ('OPPOSE', 'Oppose', 'Parts move in opposite directions'),
    ('TOUCH', 'Contact', 'Parts touch or meet the ground'),
    ('FLEX', 'Flex', 'Flexible hose, tendon or membrane'),
    ('FIX', 'Rigid', 'Parts stay fixed relative to each other'),
    ('MAYBE', 'Unsure', 'Possible connection'),
]
KIND = {k:v for k,v,_ in KINDS}
REL = {k:v for k,v,_ in RELATIONS}

def refresh(_self=None, _context=None):
    if bpy.app.background:
        return
    for w in bpy.context.window_manager.windows:
        for area in w.screen.areas:
            if area.type=='VIEW_3D':
                area.tag_redraw()

class MTNOTE_Part(bpy.types.PropertyGroup):
    obj: PointerProperty(type=bpy.types.Object)
    original: StringProperty()
    ranges: StringProperty()
    count: IntProperty()
    anchor: IntProperty(default=-1)
    nverts: IntProperty()

class MTNOTE_Pin(bpy.types.PropertyGroup):
    uid: IntProperty()
    kind: EnumProperty(items=KINDS)
    label: StringProperty(name='Labels', maxlen=72, update=refresh)
    memo: StringProperty(name='Motion note', maxlen=1024)
    frame: IntProperty()
    action: StringProperty()
    obj: PointerProperty(type=bpy.types.Object)
    original: StringProperty()
    bone: StringProperty()
    group: PointerProperty(type=bpy.types.Collection)
    element: IntProperty(default=-1)
    ends: IntVectorProperty(size=2,default=(-1,-1))
    boundary: StringProperty()
    nedges: IntProperty(default=-1)
    nfaces: IntProperty(default=-1)
    captured: FloatVectorProperty(size=3, subtype='XYZ')
    local: FloatVectorProperty(size=3)
    face: IntProperty(default=-1)
    tri: IntVectorProperty(size=3,default=(-1,-1,-1))
    nverts: IntProperty()
    weights: FloatVectorProperty(size=3)
    direction: FloatVectorProperty(size=3)
    parts: CollectionProperty(type=MTNOTE_Part)

class MTNOTE_Link(bpy.types.PropertyGroup):
    a: IntProperty()
    b: IntProperty()
    kind: EnumProperty(items=RELATIONS,name='Link',update=refresh)
    memo: StringProperty(name='Detail',maxlen=1024)

class MTNOTE_State(bpy.types.PropertyGroup):
    pins: CollectionProperty(type=MTNOTE_Pin)
    links: CollectionProperty(type=MTNOTE_Link)
    index: IntProperty(default=0,update=refresh)
    next_id: IntProperty(default=1)
    source: IntProperty(default=0,options={'SKIP_SAVE'},update=refresh)
    relation: EnumProperty(items=RELATIONS,name='Relationship')
    visible: BoolProperty(name='Show notes',default=True,update=refresh)
    names: BoolProperty(name='Show labels',default=True,update=refresh)
    show_links: BoolProperty(name='Show links',default=True,update=refresh)
    tree_picker: BoolProperty(name='Hold for hierarchy',default=False,
        description='Hold Ctrl + MMB for 0.4 s. Release, click a triangle to expand, then a name to mark. A quick drag still sketches a direction')
    @property
    def active(self):
        return self.pins[self.index] if 0<=self.index<len(self.pins) else None

CLASSES=(MTNOTE_Part,MTNOTE_Pin,MTNOTE_Link,MTNOTE_State)

def tag(n):
    return f'#{n:02d}'

def action_name(o):
    if not o: return ''
    rig=o if o.type=='ARMATURE' else o.find_armature()
    for owner in (rig,o):
        if owner and owner.animation_data and owner.animation_data.action:
            return owner.animation_data.action.name
    return ''

def new(sc,kind,world,obj=None):
    st=sc.mtnote
    p=st.pins.add()
    p.uid=st.next_id
    st.next_id+=1
    p.kind=kind
    p.captured=world
    p.frame=sc.frame_current
    if obj:
        p.obj=obj
        p.original=obj.name
        p.local=obj.matrix_world.inverted_safe() @ Vector(world)
        p.action=action_name(obj)
    st.index=len(st.pins)-1
    st.visible=True
    refresh()
    return p

def member(o,sc):
    return bool(o and sc.objects.get(o.name)==o)

def ancestors(obj):
    items=[]
    while obj.parent:
        obj=obj.parent
        items.append(obj)
    return list(reversed(items))

def center(o,dg):
    ob=o.evaluated_get(dg)
    if ob.type in {'MESH','CURVE','SURFACE','FONT','META','VOLUME','POINTCLOUD','LATTICE'}:
        return ob.matrix_world @ (sum((Vector(v) for v in ob.bound_box),Vector()) / 8)
    return ob.matrix_world.translation.copy()

def encode_indices(seq):
    spans=[]
    for i in sorted(seq):
        if spans and i==spans[-1][-1]+1:
            spans[-1][-1]=i
        else:
            spans.append([i,i])
    return ','.join(str(a) if a==b else f'{a}-{b}' for a,b in spans)

def decode_indices(s):
    for part in s.split(','):
        a,_,b=part.partition('-')
        yield from range(int(a),int(b or a)+1)

def part_mark(sc,dg,objects):
    if not objects: raise ValueError('Select an object first')
    pts=[center(o,dg) for o in objects]
    p=new(sc,'PART',sum(pts,Vector())/len(pts),objects[0])
    for o in objects:
        m=p.parts.add()
        m.obj=o
        m.original=o.name
    return p

def from_selection(c):
    sc=c.scene
    dg=c.evaluated_depsgraph_get()
    if c.mode=='POSE':
        bone=c.active_pose_bone
        if not bone: raise ValueError('Select an active bone')
        o=c.object
        p=new(sc,'BONE',o.matrix_world@((bone.head+bone.tail)*.5),o)
        p.bone=bone.name
        return p
    if c.mode=='EDIT_MESH':
        rows=[]
        for o in c.objects_in_mode_unique_data:
            bm=bmesh.from_edit_mesh(o.data)
            bm.verts.index_update()
            sel=[v for v in bm.verts if v.select and not v.hide]
            if not sel: continue
            mean=sum((v.co for v in sel),Vector())/len(sel)
            anchor=min(sel,key=lambda v:(v.co-mean).length_squared)
            rows.append((o,len(bm.verts),anchor.index,o.matrix_world@anchor.co,
                         encode_indices(v.index for v in sel),len(sel)))
        if not rows: raise ValueError('Select vertices, edges or faces first')
        p=new(sc,'PATCH',sum((r[3] for r in rows),Vector())/len(rows),rows[0][0])
        for o,n,i,_,ranges,count in rows:
            m=p.parts.add()
            m.obj=o
            m.original=o.name
            m.nverts=n
            m.anchor=i
            m.ranges=ranges
            m.count=count
        return p
    if c.mode!='OBJECT': raise ValueError('Use Object, Edit Mesh or Pose Mode')
    return part_mark(sc,dg,list(c.selected_objects))

def triangle(me,face,co):
    """Capture the actual tessellated triangle, including quads and n-gons."""
    if not (0<=face<len(me.polygons)): return None
    poly=me.polygons[face]
    start=poly.loop_start-2*face
    tris=me.loop_triangles
    best=None
    for i in range(start,start+poly.loop_total-2):
        if not 0<=i<len(tris) or tris[i].polygon_index!=face: continue
        ids=tuple(tris[i].vertices)
        a,b,c=(me.vertices[v].co.copy() for v in ids)
        q=geometry.closest_point_on_tri(co,a,b,c)
        u,v,w=b-a,c-a,q-a
        uu,uv,vv=u.dot(u),u.dot(v),v.dot(v)
        det=uu*vv-uv*uv
        if det<=1e-12*uu*vv: continue
        x=(vv*w.dot(u)-uv*w.dot(v))/det
        y=(uu*w.dot(v)-uv*w.dot(u))/det
        err=(co-q).length
        if best is None or err<best[0]:
            best=(err,ids,(1-x-y,x,y))
    if best and best[0]<max(1e-5,co.length*1e-5):
        return best[1:]
    return None

@contextmanager
def mesh_view(ev):
    """5.1 can expose only an edit BMesh. Materialize a temporary mesh at pick time."""
    if ev.type=='MESH' and ev.mode=='EDIT' and not len(ev.data.vertices):
        me=ev.to_mesh()
        try:yield me
        finally:ev.to_mesh_clear()
    else:yield ev.data

def surface(sc,dg,obj,world,face,matrix):
    if obj.type!='MESH':
        raise ValueError('Click a mesh surface or use Selection')
    ev=obj.evaluated_get(dg)
    if any(abs(x-y)>1e-5 for a,b in zip(ev.matrix_world,matrix) for x,y in zip(a,b)):
        raise ValueError('Instance hit. Use the cursor or select the entire instance')
    local=matrix.inverted_safe()@world
    with mesh_view(ev) as me:
        tri=triangle(me,face,local)
        count=len(me.vertices)
    if not tri:
        raise ValueError('No reliable triangle. Use Selection or 3D Cursor')
    p=new(sc,'POINT',world,obj)
    p.local=local
    p.face=face
    p.nverts=count
    p.tri,p.weights=tri
    return p

def edit_coords(obj,p):
    """Read live edit coordinates without copying a whole mesh on every redraw."""
    bm=bmesh.from_edit_mesh(obj.data)
    if len(bm.verts)!=p.nverts or not 0<=p.face<len(bm.faces):return None
    bm.faces.ensure_lookup_table()
    face=bm.faces[p.face]
    verts={v.index:v.co for v in face.verts}
    if any(i<0 for i in verts) or len(verts)!=len(face.verts):return None
    if p.kind in {'FACE','EDGE','VERT'}:
        if (len(bm.edges)!=p.nedges or len(bm.faces)!=p.nfaces
            or not topology_matches(p,obj.data) or p.boundary!=','.join(map(str,verts))):return None
        if p.kind=='VERT':return verts.get(p.element)
        if p.kind=='EDGE':
            bm.edges.ensure_lookup_table()
            edge=bm.edges[p.element]
            if edge not in face.edges or sorted(v.index for v in edge.verts)!=sorted(p.ends):return None
            return (edge.verts[0].co+edge.verts[1].co)*.5
    if set(p.tri).issubset(verts):return sum((verts[i]*w for i,w in zip(p.tri,p.weights)),Vector())

def resolve(p,sc,dg):
    """Never silently attach an invalid point to another mesh."""
    frozen=Vector(p.captured)
    if p.kind=='SPACE': return frozen,''
    if p.kind in {'PART','PATCH'}:
        pts=[]
        for m in p.parts:
            if not member(m.obj,sc): return frozen,'Missing part'
            if p.kind=='PART': pts.append(center(m.obj,dg))
            else:
                ob=m.obj.evaluated_get(dg)
                if ob.type!='MESH' or m.anchor<0 or m.anchor>=m.nverts:
                    return frozen,'Region topology changed'
                if m.obj.mode=='EDIT' and not len(ob.data.vertices):
                    bm=bmesh.from_edit_mesh(m.obj.data)
                    if len(bm.verts)!=m.nverts:return frozen,'Region topology changed'
                    bm.verts.ensure_lookup_table()
                    pts.append(ob.matrix_world@bm.verts[m.anchor].co)
                elif len(ob.data.vertices)==m.nverts:pts.append(ob.matrix_world@ob.data.vertices[m.anchor].co)
                else:return frozen,'Region topology changed'
        return (sum(pts,Vector())/len(pts),'') if pts else (frozen,'Empty group')
    if not member(p.obj,sc): return frozen,'Missing object'
    ob=p.obj.evaluated_get(dg)
    if p.kind=='RIG':
        return ob.matrix_world@Vector(p.local),''
    if p.kind=='COLLECTION' and (not p.group or p.group.all_objects.get(p.obj.name)!=p.obj):
        return frozen,'Membership changed'
    if p.kind=='COLLECTION' and p.face<0:
        return ob.matrix_world@Vector(p.local),''
    if p.kind=='BONE':
        b=ob.pose.bones.get(p.bone) if ob.pose else None
        if not b:return frozen,'Bone missing or renamed'
        return ob.matrix_world@((b.head+b.tail)*.5),''
    if ob.type!='MESH': return frozen,'Missing mesh'
    me=ob.data
    if p.obj.mode=='EDIT' and not len(me.vertices):
        co=edit_coords(p.obj,p)
        if co is None:return frozen,'Mesh IDs changed'
        return ob.matrix_world@co,''
    if p.kind in {'VERT','EDGE','FACE'}:
        if not topology_matches(p,me) or not topology_matches(p,p.obj.data):
            return frozen,'Mesh IDs changed'
        if p.kind=='VERT':return ob.matrix_world@me.vertices[p.element].co,''
        if p.kind=='EDGE':
            return ob.matrix_world@((me.vertices[p.ends[0]].co+me.vertices[p.ends[1]].co)*.5),''
    if (len(me.vertices)!=p.nverts or not 0<=p.face<len(me.polygons)
            or not set(p.tri).issubset(me.polygons[p.face].vertices)):
        return frozen,'Surface changed'
    pos=sum((me.vertices[i].co*w for i,w in zip(p.tri,p.weights)),Vector())
    return ob.matrix_world@pos,''

def topology_matches(p,me):
    if (me is None or (len(me.vertices),len(me.edges),len(me.polygons))!=(p.nverts,p.nedges,p.nfaces)
            or not 0<=p.face<p.nfaces):return False
    poly=me.polygons[p.face]
    if p.boundary!=','.join(map(str,poly.vertices)):return False
    if p.kind=='VERT':return p.element in poly.vertices
    if p.kind=='EDGE':
        return (0<=p.element<p.nedges and sorted(me.edges[p.element].vertices)==sorted(p.ends)
                and p.element in (me.loops[i].edge_index for i in poly.loop_indices))
    return p.element==p.face

def connect(st,a,b,kind):
    ids={p.uid for p in st.pins}
    if a==b or a not in ids or b not in ids: raise ValueError('Two distinct marks required')
    if any(r.a==a and r.b==b and r.kind==kind for r in st.links):
        raise ValueError('This link already exists')
    r=st.links.add()
    r.a=a
    r.b=b
    r.kind=kind
    st.source=0
    refresh()
    return r

def delete_pin(st):
    if not st.active:return
    n=st.active.uid
    for i in reversed(range(len(st.links))):
        if n in (st.links[i].a,st.links[i].b):st.links.remove(i)
    if st.source==n:st.source=0
    st.pins.remove(st.index)
    st.index=max(0,min(st.index,len(st.pins)-1))
    refresh()

def payload(sc,dg):
    st=sc.mtnote
    rows=[]
    for p in st.pins:
        pos,err=resolve(p,sc,dg)
        row=dict(id=p.uid,tag=tag(p.uid),type=p.kind,label=p.label,note=p.memo,
                 frame=p.frame,action_at_mark=p.action,object=p.obj.name if p.obj else p.original,
                 action_now=action_name(p.obj),world_at_mark=list(p.captured),world_now=list(pos),
                 warning=err)
        if p.kind in {'POINT','FACE'} or (p.kind=='COLLECTION' and p.face>=0):
            row.update(local_at_mark=list(p.local),triangle_vertex_ids=list(p.tri),
                       weights=list(p.weights),evaluated_face=p.face,evaluated_vertex_count=p.nverts)
        if p.bone:row['bone']=p.bone
        if p.kind=='COLLECTION':row['collection']=p.group.name if p.group else ''
        if p.kind in {'FACE','EDGE','VERT'}:
            row['mesh_element']=dict(kind=p.kind,index=p.element,zero_based=True,
                hit_face=p.face,face_vertices=[int(i) for i in p.boundary.split(',')],
                size=[p.nverts,p.nedges,p.nfaces])
            if p.kind=='EDGE':row['mesh_element']['endpoints']=list(p.ends)
        if p.obj:
            row['parents']=[o.name for o in ancestors(p.obj)]
            row['collections']=[coll.name for coll in p.obj.users_collection]
        if p.parts:
            row['parts']=[dict(object=m.obj.name if m.obj else m.original,missing=not member(m.obj,sc),
                          **(dict(vertex_ranges=m.ranges,selected_count=m.count,
                                 base_vertex_count=m.nverts,anchor_vertex=m.anchor) if m.ranges else {}))
                          for m in p.parts]
        d=Vector(p.direction)
        if d.length>1e-10:
            row.update(suggested_world_delta=list(d),direction_tip_now=list(pos+d),
                       interpretation='Direction sketched in the view plane. Length does not imply travel')
        rows.append(row)
    return dict(schema='motion-notes/1',exported=datetime.now(timezone.utc).isoformat(),
        scene=sc.name,frame=sc.frame_current,fps=sc.render.fps/sc.render.fps_base,
        units=sc.unit_settings.system,scale_length=sc.unit_settings.scale_length,up='Z',
        marks=rows,relations=[dict(source=r.a,target=r.b,kind=r.kind,meaning=REL[r.kind],
          note=r.memo) for r in st.links])

def export(sc,dg,folder):
    data=payload(sc,dg)
    if not data['marks']:raise ValueError('No notes in this scene')
    root=Path(folder)
    root.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    dest=root/f'motion-{stamp}.json'
    with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=root,delete=False) as f:
        tmp=Path(f.name)
        try:json.dump(data,f,ensure_ascii=False,indent=2,allow_nan=False)
        except Exception:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:os.replace(tmp,dest)
    finally:tmp.unlink(missing_ok=True)
    return dest
