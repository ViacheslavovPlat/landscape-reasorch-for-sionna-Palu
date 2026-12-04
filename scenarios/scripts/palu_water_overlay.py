"""Add blue hypothetical water ONLY to Sionna's notebook preview widget."""
from pathlib import Path
import numpy as np,rasterio
from pyproj import Transformer
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshBasicMaterial
ROOT=Path(__file__).resolve().parents[1]

def water_triangles():
 p=ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif'; converter=Transformer.from_crs(4326,32750,always_xy=True); verts=[];counts={1:0,2:0}
 with rasterio.open(p) as src:
  mask=src.read(1,masked=True);valid=~np.ma.getmaskarray(mask)
  for row,col in zip(*np.where(valid & np.isin(mask.data,[1,2]))):
   lon,lat=src.transform*(int(col)+.5,int(row)+.5);x,y=converter.transform(lon,lat)
   if not (816600<=x<=818400 and 9900600<=y<=9902400):continue
   coords=[src.transform*(int(col)+dc,int(row)+dr) for dc,dr in [(0,0),(1,0),(1,1),(0,1)]];xs,ys=converter.transform(*zip(*coords));a,b,c,d=[(float(xx)-817500,float(yy)-9901500,0.0) for xx,yy in zip(xs,ys)];verts.extend([a,b,c,a,c,d]);counts[int(mask.data[row,col])]+=1
 if not verts:raise ValueError('Water hypothesis has no pixels in the scene')
 return np.asarray(verts,dtype=np.float32),counts

def add_water_overlay(scene):
 # Sionna 2.2.0: scene.preview creates _preview_widget; Previewer inherits
 # Viewer, whose _p3s_scene is the THREE.js visual scene. Neither is radio geometry.
 widget=getattr(scene,'_preview_widget',None)
 if widget is None or not hasattr(widget,'_p3s_scene'):raise RuntimeError('Preview widget unavailable or installed Sionna internals changed')
 points,counts=water_triangles();geom=BufferGeometry(attributes={'position':BufferAttribute(array=points,normalized=False)});material=MeshBasicMaterial(color='#287fca',side='DoubleSide');water=Mesh(geometry=geom,material=material,name='visual_only_water_hypothesis');before=len(scene.objects);widget._p3s_scene.children=tuple(widget._p3s_scene.children)+(water,)
 if len(scene.objects)!=before:raise RuntimeError('Scene radio objects unexpectedly changed')
 return water,counts
