"""Exactly 250 illustrative rooftop people; preview overlay, not RT geometry."""
from pathlib import Path
import sys
import numpy as np,trimesh
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshLambertMaterial
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from palu_people_overlay import create_people,create_shape
from palu_rooftop_people import select_rooftops

def add_only_rooftop_people(scene):
 viewer=getattr(scene,'_preview_widget',None)
 if viewer is None or not hasattr(viewer,'_p3s_scene'):raise RuntimeError('Unsupported installed preview widget')
 initial=[p for p in create_people() if p['placement']=='roof_arms_up'];roofs=select_rooftops();rng=np.random.default_rng(20261205)
 people=initial+[{'placement':'roof_arms_up','x_m':p['x_m'],'y_m':p['y_m'],'z_m':p['z_m'],'angle':float(rng.uniform(0,2*np.pi)),'building_id':p['building_id']} for p in roofs]
 if len(people)!=250 or len({p['building_id'] for p in people})!=250:raise ValueError('Expected exactly 250 distinct roofs')
 combined=trimesh.util.concatenate([create_shape(p) for p in people]);positions=np.asarray(combined.vertices,dtype=np.float32)[np.asarray(combined.faces)].reshape(-1,3)
 geometry=BufferGeometry(attributes={'position':BufferAttribute(array=positions,normalized=False)});geometry.exec_three_obj_method('computeVertexNormals');mesh=Mesh(geometry=geometry,material=MeshLambertMaterial(color='#111111',side='DoubleSide'),name='exactly_250_illustrative_roof_people')
 before=len(scene.objects);viewer._p3s_scene.children=tuple(viewer._p3s_scene.children)+(mesh,)
 if len(scene.objects)!=before:raise RuntimeError('Radio scene unexpectedly changed')
 return mesh,people
