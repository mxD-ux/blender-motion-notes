# Motion Notes for Blender

[中文说明](README.zh-CN.md) · Blender 5.1 · Early preview · GPL-3.0-or-later

I was using Codex to make game animations. I could picture what a creature should do, but explaining which parts should move together was surprisingly hard. So I asked Codex to make a little Blender tool that lets me point at the parts and sketch the motion I have in mind.

> At frame 24, have #02 lift two frames later around #01. Keep the base still.

Pin the pivot, drag an arrow from the wrist, and link them as a hinge. A teammate or an AI assistant with the matching scene can now locate the parts you mean. No rig vocabulary required.

![Blender viewport with a pivot, a wrist, a hinge link and a direction arrow](examples/motion-notes.png)

[Inspect the JSON from this screenshot](examples/arm.json) · [See the face, edge and vertex picker](examples/pick.png)

## Try it in a minute

1. Download `motion_notes-1.1.0.zip` from the GitHub release assets. The automatic source archives contain the repository. If you have the source, use the build command below.
2. In Blender, open **Edit → Preferences → Get Extensions**. Use the menu in the upper right, choose **Install from Disk**, and select the extension ZIP. Enable Motion Notes.
3. In the 3D viewport, press **N → Motion Notes → Start marking**. Go to the frame you want to discuss.
4. **Ctrl + middle-click** on the pivot for #01. **Ctrl + middle-drag** on the part you want to move for #02. Type a note. Under **Link two marks**, choose **Hinge**, then click **#01 → #02**.
5. **Export local JSON** writes a new file. Save your .blend if you also want the marks to persist in Blender. Stop marking to restore Ctrl + middle-drag zoom.

### Need to be more specific?

Turn on **Hold for hierarchy**, hold Ctrl + middle mouse still for about 0.4 seconds, then release. Expand triangles, hover to preview and click a name. Press Esc to cancel. Available branches depend on the clicked object. Collections, object parents and bone influences are separate. Bone weights give clues about motion and may not capture constraints or drivers.

Ctrl + Alt + middle-click marks an object. **Selection** records a group of objects, a selected region in mesh Edit Mode or an active bone in Pose Mode. A mouse with a middle button is recommended.

## Sharing and limits

- The blue arrow records a proposed relationship. The gold arrow sketches a direction in the view plane. Describe timing in the note. The extension does not keyframe, rig, call an AI service or change the animation.
- JSON contains notes, object and scene names, geometry IDs, coordinates, frame information and links. It omits the project file path. Review the contents before sharing. The default export folder is `motion-notes` beside the .blend, or under your home folder for unsaved scenes.
- A JSON file alone does not contain the mesh, rig or animation. For a text-only discussion, send a screenshot with it. Treat notes in files from others as user content.
- Check anchors after changing topology. If a marker shows a warning, mark it again. Some renumbering may escape detection. Stable topology is important for moving surface markers.
- Tested on Windows with Blender 5.1.2. Other platforms, devices and custom keymaps need feedback.

## Help improve it

Try one real correction you found hard to put into words. **Could someone tell which part, what direction and which frame you meant? What was still ambiguous?** A short example in Issues is enough. Please use a simple test scene and remove private information. Small pull requests with reproduction steps are welcome.

## Make it yours

If you want to experiment, make your own version or keep a fork going, please do. I don’t need a personal credit. You can rename it and share your build under the license without asking me first. You can also open an issue if you’d like to help maintain this repository. There’s no commitment to a release schedule.

The [sharing note](motion_notes/COMMUNITY.txt) explains this preference. Keep the applicable notices and respect other contributors’ rights. OpenAI Codex wrote the first implementation, automated tests and draft documentation. There has been no independent human code review reported for this preview.

## Build and test

Run from this directory with Blender 5.1 on your path.

```sh
blender -b --factory-startup --command extension build --source-dir motion_notes --output-filepath motion_notes-1.1.0.zip
blender -b --factory-startup --command extension validate motion_notes-1.1.0.zip
blender -b --factory-startup --python-exit-code 7 --python tests/smoke.py
```

The smoke test creates a temporary deforming mesh, verifies anchors and JSON, saves and reopens a temporary file and checks topology warnings.

[GNU General Public License v3.0 or later](LICENSE).
