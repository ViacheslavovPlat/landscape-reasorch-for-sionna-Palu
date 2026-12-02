"""Read-only Blender inspection; writes derived evidence, never saves the blend."""
import bpy
import hashlib
import json
from pathlib import Path
import numpy as np

out = Path(__file__).resolve().parent
obj = bpy.data.objects['Landscape']
evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
mesh = evaluated.to_mesh()
mesh.calc_loop_triangles()
vertices = np.array([tuple(evaluated.matrix_world @ v.co) for v in mesh.vertices])
triangles = np.array([tuple(t.vertices) for t in mesh.loop_triangles], dtype=np.int32)
np.savez_compressed(out / 'terrain_geometry.npz', vertices=vertices, triangles=triangles)
report = {
    'source': bpy.data.filepath,
    'sha256': hashlib.sha256(Path(bpy.data.filepath).read_bytes()).hexdigest(),
    'blender': bpy.app.version_string,
    'units': bpy.context.scene.unit_settings.system,
    'unit_scale': bpy.context.scene.unit_settings.scale_length,
    'object': obj.name,
    'object_scale': list(obj.scale),
    'base_vertices': len(obj.data.vertices),
    'base_faces': len(obj.data.polygons),
    'modifiers': [{'name': m.name, 'type': m.type,
                   'viewport': m.show_viewport, 'render': m.show_render,
                   'levels': getattr(m, 'levels', None),
                   'render_levels': getattr(m, 'render_levels', None)} for m in obj.modifiers],
    'evaluated_vertices': len(vertices),
    'evaluated_triangles': len(triangles),
    'bounds_world_min': vertices.min(axis=0).tolist(),
    'bounds_world_max': vertices.max(axis=0).tolist(),
    'extent_world': np.ptp(vertices, axis=0).tolist(),
    'finite_vertices': bool(np.isfinite(vertices).all()),
    'note': 'Evaluated viewport geometry in world Blender units; physical scale not chosen. No source modifications saved.'
}
(out / 'terrain_inspection.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
evaluated.to_mesh_clear()
print(json.dumps(report, indent=2))
