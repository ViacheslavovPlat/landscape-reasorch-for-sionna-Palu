"""Visual-only smoothed water overlay, never a Sionna RT object."""
from pathlib import Path
import numpy as np,trimesh
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshBasicMaterial
ROOT=Path(__file__).resolve().parents[1]
PATH=ROOT/'output/palu_smooth_coast_20261204T160812Z_0a1910ab/water_overlay.ply'
def add_smoothed_water(scene):
 widget=getattr(scene,'_preview_widget',None)
 if widget is None or not hasattr(widget,'_p3s_scene'):raise RuntimeError('Unsupported preview widget in installed Sionna version')
 m=trimesh.load(PATH,force='mesh',process=False);points=np.asarray(m.vertices,dtype=np.float32)[np.asarray(m.faces)].reshape(-1,3)
 mesh=Mesh(geometry=BufferGeometry(attributes={'position':BufferAttribute(array=points,normalized=False)}),material=MeshBasicMaterial(color='#287fca',side='DoubleSide'),name='smoothed_visual_water_hypothesis');before=len(scene.objects);widget._p3s_scene.children=tuple(widget._p3s_scene.children)+(mesh,)
 if len(scene.objects)!=before:raise RuntimeError('Radio scene unexpectedly modified')
 return mesh
