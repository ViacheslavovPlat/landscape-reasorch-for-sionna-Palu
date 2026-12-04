"""Black human silhouettes for visualization, with GPU-instanced positions."""
from pathlib import Path
import sys
import numpy as np,trimesh
from pythreejs import BufferGeometry,BufferAttribute,InstancedBufferGeometry,InstancedBufferAttribute,Mesh,MeshLambertMaterial,ShaderMaterial
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from palu_people_overlay import create_people,create_shape
from palu_population_overlay import marker_data

VERTEX_SHADER='''attribute vec3 instanceOffset; attribute float instanceRotation; varying float vShade; void main() { float c=cos(instanceRotation); float s=sin(instanceRotation); vec3 p=vec3(c*position.x-s*position.y,s*position.x+c*position.y,position.z); vec3 rotatedNormal=vec3(c*normal.x-s*normal.y,s*normal.x+c*normal.y,normal.z); vec3 n=normalize(normalMatrix*rotatedNormal); vShade=0.55+0.45*abs(dot(n,normalize(vec3(0.35,0.5,1.0)))); gl_Position=projectionMatrix*modelViewMatrix*vec4(p+instanceOffset,1.0); }'''
FRAGMENT_SHADER='''varying float vShade; void main() { gl_FragColor=vec4(vec3(0.04)*vShade,1.0); }'''

def add_scattered_people(scene):
 viewer=getattr(scene,'_preview_widget',None)
 if viewer is None or not hasattr(viewer,'_p3s_scene'):raise RuntimeError('Unsupported installed preview widget')
 people=create_people();detail=trimesh.util.concatenate([create_shape(p) for p in people]);p=np.asarray(detail.vertices,dtype=np.float32)[np.asarray(detail.faces)].reshape(-1,3)
 detail_geometry=BufferGeometry(attributes={'position':BufferAttribute(array=p,normalized=False)});detail_geometry.exec_three_obj_method('computeVertexNormals');detail_mesh=Mesh(geometry=detail_geometry,material=MeshLambertMaterial(color='#111111',side='DoubleSide'),name='black_28_people')
 positions,_,attempts=marker_data();positions=positions[:9972].copy();positions[:,2]-=2.0
 rotations=np.random.default_rng(20261205).uniform(0,2*np.pi,size=(len(positions),1)).astype(np.float32)
 # Detailed but lightweight 3D figure, up to 1.72m, matching original dimensions.
 def limb(a,b,r):return trimesh.creation.cylinder(radius=r,sections=6,segment=np.stack((a,b)))
 segments=[((0,0,.65),(0,0,1.3),.20),((0,0,.75),(-.22,0,.08),.09),((0,0,.75),(.22,0,.08),.09),((0,0,1.22),(-.38,0,.68),.085),((0,0,1.22),(.38,0,.68),.085)]
 pieces=[limb(a,b,r) for a,b,r in segments];head=trimesh.creation.icosphere(subdivisions=1,radius=.18);head.apply_translation([0,0,1.54]);pieces.append(head);template=trimesh.util.concatenate(pieces)
 vertices=np.asarray(template.vertices,dtype=np.float32)[np.asarray(template.faces)].reshape(-1,3);normals=np.asarray(template.vertex_normals,dtype=np.float32)[np.asarray(template.faces)].reshape(-1,3)
 geom=InstancedBufferGeometry(attributes={'position':BufferAttribute(array=vertices,normalized=False),'normal':BufferAttribute(array=normals,normalized=False),'instanceOffset':InstancedBufferAttribute(array=positions,normalized=False),'instanceRotation':InstancedBufferAttribute(array=rotations,normalized=False)},maxInstancedCount=len(positions))
 instances=Mesh(geometry=geom,material=ShaderMaterial(vertexShader=VERTEX_SHADER,fragmentShader=FRAGMENT_SHADER,side='DoubleSide'),name='black_instanced_people');instances.frustumCulled=False
 before=len(scene.objects);viewer._p3s_scene.children=tuple(viewer._p3s_scene.children)+(detail_mesh,instances)
 # Back the camera away without modifying scale or measured coordinates.
 camera=viewer._camera;target=np.asarray(viewer._orbit.target,dtype=float);pos=np.asarray(camera.position,dtype=float);camera.position=tuple(target+1.35*(pos-target));camera.far=max(float(camera.far),20000.);camera.exec_three_obj_method("updateProjectionMatrix")
 if len(scene.objects)!=before:raise RuntimeError('RT scene unexpectedly changed')
 return detail_mesh,instances,{'detailed':len(people),'instanced':len(positions),'total':len(people)+len(positions),'template_height_m':float(np.ptp(template.vertices[:,2])),'template_triangles':len(template.faces),'seed':20261204,'camera_distance_multiplier':1.35,'attempted_points':attempts,'rotation_seed':20261205,'unique_positions':int(len(np.unique(positions[:,:2],axis=0)))}
