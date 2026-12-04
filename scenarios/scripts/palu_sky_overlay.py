"""Illustrative clouds and sun, pythreejs overlay only, no Sionna RT geometry."""
from pythreejs import Mesh,SphereGeometry,MeshBasicMaterial

def add_visual_sky(scene):
 widget=getattr(scene,'_preview_widget',None)
 if widget is None or not hasattr(widget,'_p3s_scene'):raise RuntimeError('Unsupported installed preview widget')
 before=len(scene.objects);objects=[]
 sun=Mesh(geometry=SphereGeometry(radius=105,widthSegments=24,heightSegments=16),material=MeshBasicMaterial(color='#ffe36a'),position=(-850,850,1050),name='visual_only_sun');objects.append(sun)
 clouds=[(-600,-350,650,1.0),(-200,700,780,.85),(530,400,700,1.05),(700,-650,830,.8),(-950,250,900,.75)]
 for ci,(x,y,z,scale) in enumerate(clouds):
  for j,(dx,dy,dz,radius) in enumerate([(-85,0,0,65),(-35,0,24,85),(30,0,27,90),(95,0,0,65)]):
   cloud=Mesh(geometry=SphereGeometry(radius=radius*scale,widthSegments=12,heightSegments=8),material=MeshBasicMaterial(color='#ffffff'),position=(x+dx*scale,y+dy*scale,z+dz*scale),name=f'visual_cloud_{ci}_{j}');objects.append(cloud)
 widget._p3s_scene.children=tuple(widget._p3s_scene.children)+tuple(objects)
 if len(scene.objects)!=before:raise RuntimeError('Radio scene unexpectedly modified')
 return objects
