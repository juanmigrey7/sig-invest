"""Load a lot's terrain mesh and boundaries into Blender (4.x).

Run inside Blender: Scripting tab > Open > this file > Run Script, after setting LOT_DIR to
the folder written by ``python -m core.site.survey_cli`` (it holds terrain.obj and
outline_*.obj). Or from a terminal::

    blender --python scripts/blender/import_lot.py -- C:/path/to/out

The mesh is in metres with a local origin (see the first lines of terrain.obj for the
drawing CRS and the origin to add back). X = east, Y = north, Z = elevation.
"""

from __future__ import annotations

import sys
from pathlib import Path

import bpy  # type: ignore[import-not-found]  # only available inside Blender

LOT_DIR = Path(sys.argv[sys.argv.index("--") + 1]) if "--" in sys.argv else Path(".")


def material(name: str, rgba: tuple[float, float, float, float]) -> bpy.types.Material:
    mat = bpy.data.materials.get(name) or bpy.data.materials.new(name)
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = rgba
    return mat


def import_obj(path: Path) -> list[bpy.types.Object]:
    before = set(bpy.data.objects)
    bpy.ops.wm.obj_import(filepath=str(path), forward_axis="Y", up_axis="Z")
    return [o for o in bpy.data.objects if o not in before]


def main() -> None:
    terrain = import_obj(LOT_DIR / "terrain.obj")
    for o in terrain:
        o.data.materials.append(material("terrain", (0.78, 0.70, 0.50, 1)))
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.shade_smooth()
    colours = [(0.84, 0.07, 0.49, 1), (0.08, 0.14, 0.18, 1)]
    for i, path in enumerate(sorted(LOT_DIR.glob("outline_*.obj"))):
        for o in import_obj(path):
            o.name = path.stem
            # lines need thickness to render: convert to a curve with a bevel
            bpy.context.view_layer.objects.active = o
            o.select_set(True)
            bpy.ops.object.convert(target="CURVE")
            o.data.bevel_depth = 0.4
            o.data.materials.append(material(path.stem, colours[i % len(colours)]))
            o.select_set(False)
    sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN"))
    sun.rotation_euler = (0.9, 0.0, 2.4)
    bpy.context.scene.collection.objects.link(sun)


main()
