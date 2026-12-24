# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender in background mode, with the default startup scene."""
import json
import sys
import tempfile
from pathlib import Path
import bpy
from mathutils import Vector

assert bpy.app.background and not bpy.data.filepath
sys.dont_write_bytecode = True
from_source = "--factory-startup" in sys.argv
if from_source:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import motion_notes as addon
    addon.register()
else:
    from bl_ext.user_default import motion_notes as addon

C = bpy.context
sc = C.scene
core = addon.core
cube = sc.objects["Cube"]
assert not sc.mtnote.tree_picker and not C.window_manager.mtnote_armed
bpy.ops.object.armature_add()
rig = C.active_object
group = cube.vertex_groups.new(name=rig.data.bones[0].name)
group.add(list(range(len(cube.data.vertices))), 1.0, "REPLACE")
mod = cube.modifiers.new("Follow", "ARMATURE")
mod.object = rig
dg = C.evaluated_depsgraph_get()
hit, loc, _, face, obj, matrix = sc.ray_cast(dg, Vector((.25, .1, 8)), Vector((0, 0, -1)))
assert hit and obj == cube
anchor = core.surface(sc, dg, obj, loc, face, matrix)
anchor.label = "Pivot"
anchor.memo = "UNIQUE_NOTE_413"
info = addon.picker.face_info(cube, cube.evaluated_get(dg), face)
assert info and len(info[1]) == 4
assert set(ends for _, ends in info[1]) == set(cube.data.polygons[face].edge_keys)
choice = addon.picker.Picker.__new__(addon.picker.Picker)
choice.hit = (cube, loc, face, matrix)
choice.frame = sc.frame_current
choice.info = info
choice.tri = core.triangle(cube.data, face, loc)
choice.world = {i: matrix @ cube.data.vertices[i].co for i in info[0]}
choice.index = 0
choice.rows = [(addon.picker.Node("Edge", "EDGE", info[1][0]), 0)]
edge = choice.choose(C)
core.connect(sc.mtnote, anchor.uid, edge.uid, "HINGE")
bone = rig.pose.bones[0]
for frame, offset in [(1, 0.), (11, .5)]:
    bone.location.x = offset
    bone.keyframe_insert(data_path="location", frame=frame)
for frame in (1, 4, 8, 11):
    sc.frame_set(frame)
    dg = C.evaluated_depsgraph_get()
    ob = cube.evaluated_get(dg)
    i, j = edge.ends
    midpoint = ob.matrix_world @ ((ob.data.vertices[i].co + ob.data.vertices[j].co) * .5)
    pos, warning = core.resolve(edge, sc, dg)
    assert not warning and (pos - midpoint).length < 1e-6
    point, warning = core.resolve(anchor, sc, dg)
    assert not warning and (pos - point - (Vector(edge.captured) - Vector(anchor.captured))).length < 1e-5
assert (pos - Vector(edge.captured)).length > .1
with tempfile.TemporaryDirectory() as d:
    path = Path(d) / "PRIVATE_FILE_413.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(path))
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False)
    sc = C.scene
    dg = C.evaluated_depsgraph_get()
    dest = core.export(sc, dg, Path(d))
    text = dest.read_text(encoding="utf-8")
    doc = json.loads(text)
    assert "PRIVATE_FILE_413" not in dest.name + text
    assert "blend" not in doc and str(path) not in text
    assert text.count("UNIQUE_NOTE_413") == 1 and doc["marks"][0]["note"] == "UNIQUE_NOTE_413"
    assert doc["schema"] == "motion-notes/1" and doc["relations"][0]["kind"] == "HINGE"
    assert doc["marks"][1]["mesh_element"]["endpoints"] == list(sc.mtnote.pins[1].ends)
    assert not any(row["warning"] for row in doc["marks"])
    cube = sc.objects["Cube"]
    cube.modifiers.new("Change topology", "SUBSURF")
    dg = C.evaluated_depsgraph_get()
    assert addon.picker.face_info(cube, cube.evaluated_get(dg), face) is None
    assert core.resolve(sc.mtnote.pins[1], sc, dg)[1]
print("PASS", "source" if from_source else "installed", "rig, edge, save/reopen, export fields, changed topology")
if from_source:
    addon.unregister()
