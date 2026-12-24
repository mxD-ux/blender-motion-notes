# SPDX-License-Identifier: GPL-3.0-or-later
"""Motion Notes for Blender."""
import bpy
import bmesh
import time
from bpy.props import BoolProperty, PointerProperty, StringProperty, IntProperty
from bpy_extras import view3d_utils as vu
from mathutils import Vector
from pathlib import Path
from . import core,overlay,picker
from .core import tag,refresh

class MTNOTE_Preferences(bpy.types.AddonPreferences):
    bl_idname=__package__
    folder:StringProperty(name='Export folder',subtype='DIR_PATH',description='Used only on export. Default is motion-notes next to the blend file, or in your home directory for unsaved scenes')
    def draw(self,c):
        self.layout.prop(self,'folder')
        self.layout.label(text='Turn marking off to restore normal Ctrl + MMB zoom.')

def folder(c):
    addon=c.preferences.addons.get(__package__)
    if addon and addon.preferences.folder:
        return Path(bpy.path.abspath(addon.preferences.folder))
    return (Path(bpy.data.filepath).parent if bpy.data.filepath else Path.home())/'motion-notes'

def mouse(e):
    return Vector((e.mouse_region_x,e.mouse_region_y))

def ray(c,xy):
    r,rv=c.region,c.region_data
    return (vu.region_2d_to_origin_3d(r,rv,xy),vu.region_2d_to_vector_3d(r,rv,xy))

def hit_at(c,xy):
    origin,direction=ray(c,xy)
    dg=c.evaluated_depsgraph_get()
    ok,world,_,face,o,matrix=c.scene.ray_cast(dg,origin,direction)
    if ok and not o.visible_get(view_layer=c.view_layer,viewport=c.space_data):
        raise ValueError('Object outside local view. Try Selection.')
    return (o,world,face,matrix) if ok else None

def select_id(st,uid):
    for i,p in enumerate(st.pins):
        if p.uid==uid:
            st.index=i
            return p
    raise ValueError('Please select another mark')

def create_at(c,xy,whole=False):
    hit=hit_at(c,xy)
    if not hit:
        if whole: raise ValueError('No object under the cursor')
        pos=vu.region_2d_to_location_3d(c.region,c.region_data,xy,c.scene.cursor.location)
        return core.new(c.scene,'SPACE',pos)
    ob,pos,face,matrix=hit
    dg=c.evaluated_depsgraph_get()
    if whole:
        if any(abs(x-y)>1e-5 for a,b in zip(ob.evaluated_get(dg).matrix_world,matrix) for x,y in zip(a,b)):
            raise ValueError('Use Selection for an instance')
        return core.part_mark(c.scene,dg,[ob])
    return core.surface(c.scene,dg,ob,pos,face,matrix)

class MTNOTE_OT_mark(bpy.types.Operator):
    bl_idname='mtnote.mark'
    bl_label='Motion Notes · Click or drag'
    bl_options={'UNDO','INTERNAL'}
    whole:BoolProperty(default=False)

    def invoke(self,c,e):
        if not c.window_manager.mtnote_armed or not c.region_data or c.region.type!='WINDOW':
            return {'PASS_THROUGH'}
        if not c.scene.is_editable:
            self.report({'WARNING'},'Choose an editable local scene')
            return {'CANCELLED'}
        self.start=mouse(e)
        self.uid=overlay.pick_label(c,self.start) if not self.whole else None
        self.region_ptr=c.region.as_pointer()
        self.scene_ptr=c.scene.as_pointer()
        self.button=e.type
        self._tree=None
        self._timer=None
        if not self.whole and c.scene.mtnote.tree_picker:
            self._since=time.monotonic()
            self._timer=c.window_manager.event_timer_add(.055,window=c.window)
        c.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def stop_timer(self,c):
        if self._timer:
            c.window_manager.event_timer_remove(self._timer)
            self._timer=None

    def cancel(self,c):
        self.stop_timer(c)
        if picker.active is self._tree:picker.active=None
        self._tree=None
        overlay.cursor.clear()
        refresh()

    def modal(self,c,e):
        if (e.type in {'ESC','RIGHTMOUSE','WINDOW_DEACTIVATE'} or not c.region
                or not c.region_data or c.region.as_pointer()!=self.region_ptr
                or c.scene.as_pointer()!=self.scene_ptr or not c.window_manager.mtnote_armed):
            self.cancel(c)
            return {'CANCELLED'}
        pos=mouse(e)
        dragged=(pos-self.start).length>=6*overlay.scale(c)
        try:
            if self._timer and e.type=='MOUSEMOVE' and dragged:self.stop_timer(c)
            if self._timer and e.type=='TIMER' and time.monotonic()-self._since>=picker.DELAY:
                self.stop_timer(c)
                hit=hit_at(c,self.start)
                if hit:
                    picker.active=self._tree=picker.Picker(c,self.start,hit)
                    overlay.cursor.clear()
                    c.area.tag_redraw()
            if self._tree:
                op=self._tree.event(c,e,pos)
                if op=='CANCEL':
                    self.cancel(c)
                    return {'CANCELLED'}
                if op=='CHOOSE':
                    p=self._tree.choose(c)
                    c.scene.mtnote.visible=True
                    self.report({'INFO'},tag(p.uid)+' '+(p.label or core.KIND[p.kind]))
                    self.cancel(c)
                    return {'FINISHED'}
                if e.type!='TIMER':c.area.tag_redraw()
                return {'RUNNING_MODAL'}
        except (RuntimeError,ValueError,ReferenceError,IndexError) as ex:
            self.cancel(c)
            self.report({'WARNING'},str(ex))
            return {'CANCELLED'}
        if e.type=='MOUSEMOVE':
            overlay.cursor.clear()
            if dragged:overlay.cursor.update(region=self.region_ptr,a=self.start,b=pos)
            c.area.tag_redraw()
        if e.type==self.button and e.value=='RELEASE':
            self.cancel(c)
            st=c.scene.mtnote
            try:
                p=select_id(st,self.uid) if self.uid else create_at(c,self.start,self.whole)
                if dragged:
                    at,warning=core.resolve(p,c.scene,c.evaluated_depsgraph_get())
                    if not warning:
                        vec=lambda x:vu.region_2d_to_location_3d(c.region,c.region_data,x,at)
                        p.direction=vec(pos)-vec(self.start)
                st.visible=True
                self.report({'INFO'},tag(p.uid)+' '+core.KIND[p.kind]+(' · At 3D cursor depth' if p.kind=='SPACE' else ''))
                refresh()
                return {'FINISHED'}
            except (RuntimeError,ValueError) as ex:
                self.report({'WARNING'},str(ex))
                return {'CANCELLED'}
        return {'RUNNING_MODAL'}

class MTNOTE_OT_action(bpy.types.Operator):
    bl_idname='mtnote.action'
    bl_label='Edit Motion Note'
    bl_options={'UNDO','INTERNAL'}
    op:StringProperty()
    idx:IntProperty(default=-1)
    @classmethod
    def description(cls,c,properties):
        return {
          'selection':'Object Mode groups selected parts. Edit Mode records selected vertices. Pose Mode marks the active bone',
          'cursor':'Mark a fixed world position at the 3D cursor',
          'start':'Pick a source, then select a second mark',
          'link':'Link from the source to the active mark. For a hinge, the target rotates around the source',
          'previous':'Link the previous mark to the active mark',
          'select':'Select objects in Object Mode, geometry in Edit Mode or bones in Pose Mode',
          'remove':'Delete this mark and its links. Ctrl + Z undoes the removal',
          'clear':'Clear just the direction arrow',
          'frame':'Jump to the frame when this mark was added. Does not switch actions',
          'unlink':'Remove this link',
        }.get(properties.op,'Edit note')
    def execute(self,c):
        sc=c.scene
        st=sc.mtnote
        p=st.active
        try:
            if self.op=='selection':
                p=core.from_selection(c)
            elif self.op=='cursor':
                p=core.new(sc,'SPACE',sc.cursor.location)
            elif self.op=='unlink':
                if not 0<=self.idx<len(st.links):return {'CANCELLED'}
                st.links.remove(self.idx)
            elif not p:return {'CANCELLED'}
            elif self.op=='remove':core.delete_pin(st)
            elif self.op=='clear':p.direction=(0,0,0)
            elif self.op=='start':st.source=0 if st.source else p.uid
            elif self.op=='link':core.connect(st,st.source,p.uid,st.relation)
            elif self.op=='previous':
                if st.index<=0:raise ValueError('Pick a mark after the first')
                core.connect(st,st.pins[st.index-1].uid,p.uid,st.relation)
            elif self.op=='frame':sc.frame_set(p.frame)
            elif self.op=='select':
                if p.kind in {'EDGE','VERT','FACE'} and c.mode=='EDIT_MESH':
                    if not p.obj or p.obj.mode!='EDIT':raise ValueError('Enter Edit Mode on the marked mesh first')
                    ev=p.obj.evaluated_get(c.evaluated_depsgraph_get())
                    if core.resolve(p,sc,c.view_layer.depsgraph)[1] or not picker.face_info(p.obj,ev,p.face):
                        raise ValueError('Mesh IDs changed. Mark again')
                    bm=bmesh.from_edit_mesh(p.obj.data)
                    seq={'VERT':bm.verts,'EDGE':bm.edges,'FACE':bm.faces}[p.kind]
                    seq.ensure_lookup_table()
                    el=seq[p.element]
                    if el.hide:raise ValueError('Unhide the element first')
                    c.tool_settings.mesh_select_mode=tuple(k==p.kind for k in ('VERT','EDGE','FACE'))
                    bm.select_mode={p.kind}
                    for elements in (bm.faces,bm.edges,bm.verts):
                        for item in elements:item.select=False
                    bm.select_history.clear()
                    el.select_set(True)
                    bm.select_history.add(el)
                    if p.kind=='FACE':bm.faces.active=el
                    bm.select_flush_mode()
                    bmesh.update_edit_mesh(p.obj.data,loop_triangles=False,destructive=False)
                elif p.kind=='PATCH' and c.mode=='EDIT_MESH':
                    ready=[]
                    for m in p.parts:
                        if not m.obj or m.obj.mode!='EDIT':raise ValueError('Enter Edit Mode on the marked objects')
                        bm=bmesh.from_edit_mesh(m.obj.data)
                        if len(bm.verts)!=m.nverts:raise ValueError('Vertex count changed')
                        bm.verts.ensure_lookup_table()
                        ids=list(core.decode_indices(m.ranges))
                        if not ids or max(ids)>=len(bm.verts):raise ValueError('Vertex ID unavailable')
                        ready.append((m.obj,bm,ids))
                    c.tool_settings.mesh_select_mode=(True,False,False)
                    for ob,bm,ids in ready:
                        for v in bm.verts:v.select_set(False)
                        for i in ids:bm.verts[i].select_set(True)
                        bm.select_flush_mode()
                        bmesh.update_edit_mesh(ob.data,loop_triangles=False,destructive=False)
                elif p.kind=='BONE' and c.mode=='POSE':
                    if not p.obj or c.pose_object!=p.obj:raise ValueError('Enter Pose Mode on the marked armature')
                    pb=p.obj.pose.bones.get(p.bone)
                    if not pb or pb.bone.hide_select or pb not in (c.visible_pose_bones or ()):
                        raise ValueError('Check bone name and visibility')
                    for item in c.selected_pose_bones or ():item.select=False
                    pb.select=True
                    p.obj.data.bones.active=pb.bone
                elif c.mode=='OBJECT':
                    obs=[m.obj for m in p.parts] if p.parts else [p.obj]
                    if p.kind=='COLLECTION':
                        if not p.group:raise ValueError('Collection unavailable')
                        obs=list(p.group.all_objects)
                    obs=[ob for ob in obs if ob and ob.visible_get(view_layer=c.view_layer,viewport=c.space_data)]
                    if not obs:raise ValueError('No visible object to select')
                    for o in c.selected_objects:o.select_set(False)
                    for o in obs:o.select_set(True)
                    c.view_layer.objects.active=obs[0]
                else:raise ValueError('Return to Object Mode to select this part')
            else:return {'CANCELLED'}
            refresh()
            return {'FINISHED'}
        except (RuntimeError,ValueError) as ex:
            self.report({'WARNING'},str(ex))
            return {'CANCELLED'}

class MTNOTE_OT_export(bpy.types.Operator):
    bl_idname='mtnote.export'
    bl_label='Export local JSON'
    bl_description='Save notes locally. Check names, coordinates and comments before sharing. No automatic uploads'
    def execute(self,c):
        try:
            file=core.export(c.scene,c.evaluated_depsgraph_get(),folder(c))
        except (ValueError,OSError,RuntimeError) as ex:
            self.report({'ERROR'},str(ex))
            return {'CANCELLED'}
        c.window_manager.mtnote_last=str(file)
        self.report({'INFO'},'Exported '+file.name)
        return {'FINISHED'}

class MTNOTE_UL_marks(bpy.types.UIList):
    def draw_item(self,c,layout,data,item,icon,active_data,active_propname,index):
        row=layout.row(align=True)
        row.label(text=tag(item.uid),icon='RADIOBUT_ON' if data.source==item.uid else 'NONE')
        row.label(text=item.label or core.KIND[item.kind])
        if Vector(item.direction).length>1e-10:row.label(text='',icon='FORWARD')
        if item.memo:row.label(text='',icon='TEXT')

def button(layout,op,text='',icon='NONE',idx=-1):
    b=layout.operator('mtnote.action',text=text,icon=icon)
    b.op=op
    b.idx=idx
    return b

class MTNOTE_PT_panel(bpy.types.Panel):
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='Motion Notes'
    bl_label='Motion Notes'
    bl_idname='MTNOTE_PT_motion_notes'

    def draw(self,c):
        ui=self.layout
        wm=c.window_manager
        sc=c.scene
        st=sc.mtnote
        row=ui.row(align=True)
        row.scale_y=1.3
        row.prop(wm,'mtnote_armed',text='Stop marking' if wm.mtnote_armed else 'Start marking',icon='GREASEPENCIL',toggle=True)
        row.prop(st,'visible',text='',icon='HIDE_OFF' if st.visible else 'HIDE_ON',toggle=True)
        ui.prop(st,'tree_picker',icon='OUTLINER',toggle=True)
        if wm.mtnote_armed:
            tips=ui.column(align=True)
            tips.label(text='Ctrl + MMB · Click or drag')
            if st.tree_picker:tips.label(text='Hold for 0.4 s, release, then pick')
            tips.label(text='Add Alt for the whole object')
            tips.label(text='Empty space uses cursor depth')
        row=ui.row(align=True)
        button(row,'selection','Selection' if c.mode!='POSE' else 'Bone','ADD')
        button(row,'cursor','3D Cursor','PIVOT_CURSOR')
        if not st.pins:
            ui.label(text='Select parts or faces to mark a group')
            ui.label(text='Use the numbers to discuss motion')
            return
        row=ui.row(align=True)
        row.prop(st,'names',text='Labels',toggle=True)
        row.prop(st,'show_links',text='Links',toggle=True)
        ui.template_list('MTNOTE_UL_marks','',st,'pins',st,'index',rows=3,maxrows=6)
        p=st.active
        if not p:return
        box=ui.box()
        row=box.row(align=True)
        row.label(text=tag(p.uid)+'  '+core.KIND[p.kind])
        button(row,'frame','Frame '+str(p.frame),'TIME')
        button(row,'remove',icon='TRASH')
        if p.kind!='SPACE':
            name=p.bone or (p.obj.name if p.obj else p.original)
            if p.kind=='COLLECTION' and p.group:name=p.group.name
            if len(p.parts)>1:name=f'{len(p.parts)} parts · '+name
            if p.kind=='PATCH':name=f'{sum(m.count for m in p.parts)} verts · '+name
            row=box.row(align=True)
            row.label(text=name)
            button(row,'select',icon='RESTRICT_SELECT_OFF')
            if p.kind=='EDGE':box.label(text=f'Edge E{p.element}    V{p.ends[0]} — V{p.ends[1]}')
            if p.kind=='VERT':box.label(text=f'Vertex V{p.element}')
            if p.kind=='FACE':box.label(text=f'Face F{p.element}')
            _,warn=core.resolve(p,sc,c.view_layer.depsgraph)
            if warn:
                row=box.row()
                row.alert=True
                row.label(text=warn+' · Re-mark',icon='ERROR')
        box.prop(p,'label',text='Labels')
        box.prop(p,'memo',text='Note')
        if Vector(p.direction).length>1e-10:
            button(box,'clear','Clear direction','X')
        if len(st.pins)>1:
            box=ui.box()
            box.label(text='Link two marks',icon='LINKED')
            box.prop(st,'relation',text='')
            row=box.row(align=True)
            if st.source:
                button(row,'start','Clear source')
                sub=row.row(align=True)
                sub.enabled=st.source!=p.uid
                button(sub,'link',tag(st.source)+' → '+tag(p.uid))
                if st.source==p.uid:box.label(text='Select a second mark')
            else:
                button(row,'start','Use '+tag(p.uid)+' as source')
                if st.index>0:button(row,'previous',tag(st.pins[st.index-1].uid)+' → '+tag(p.uid))
            for i,r in enumerate(st.links):
                if p.uid not in (r.a,r.b):continue
                row=box.row(align=True)
                row.label(text=tag(r.a)+' → '+tag(r.b))
                row.prop(r,'kind',text='')
                button(row,'unlink',icon='X',idx=i)
                box.prop(r,'memo',text='Detail')
        row=ui.row()
        row.scale_y=1.3
        row.operator('mtnote.export',icon='EXPORT')
        if wm.mtnote_last:
            ui.operator('wm.path_open',text='Open export folder',icon='FILE_FOLDER').filepath=str(Path(wm.mtnote_last).parent)
        ui.label(text='Check names and notes before sharing')
        ui.label(text='Save the .blend to keep your notes')

def header(self,c):
    self.layout.prop(c.window_manager,'mtnote_armed',text='Mark',icon='GREASEPENCIL',toggle=True)

classes=core.CLASSES+(MTNOTE_Preferences,MTNOTE_OT_mark,MTNOTE_OT_action,MTNOTE_OT_export,MTNOTE_UL_marks,MTNOTE_PT_panel)
keymaps=[]
handler=None

def register():
    global handler
    for cl in classes:bpy.utils.register_class(cl)
    bpy.types.Scene.mtnote=PointerProperty(type=core.MTNOTE_State)
    bpy.types.WindowManager.mtnote_armed=BoolProperty(name='Motion Notes',default=False,options={'SKIP_SAVE'},
        description='Take over Ctrl + MMB only while marking. See Sidebar > Motion Notes',update=refresh)
    bpy.types.WindowManager.mtnote_last=StringProperty(options={'SKIP_SAVE'})
    if not bpy.app.background:
        bpy.types.VIEW3D_HT_header.append(header)
        handler=bpy.types.SpaceView3D.draw_handler_add(overlay.draw,(),'WINDOW','POST_PIXEL')
        kc=bpy.context.window_manager.keyconfigs.addon
        if kc:
            km=kc.keymaps.new(name='3D View',space_type='VIEW_3D')
            for alt in (False,True):
                k=km.keymap_items.new('mtnote.mark','MIDDLEMOUSE','PRESS',ctrl=True,alt=alt,head=True)
                k.properties.whole=alt
                keymaps.append((km,k))

def unregister():
    global handler
    if handler:
        bpy.types.SpaceView3D.draw_handler_remove(handler,'WINDOW')
        bpy.types.VIEW3D_HT_header.remove(header)
        handler=None
    for km,k in keymaps:km.keymap_items.remove(k)
    keymaps.clear()
    picker.active=None
    overlay.cursor.clear()
    del bpy.types.WindowManager.mtnote_last
    del bpy.types.WindowManager.mtnote_armed
    del bpy.types.Scene.mtnote
    for cl in reversed(classes):bpy.utils.unregister_class(cl)
