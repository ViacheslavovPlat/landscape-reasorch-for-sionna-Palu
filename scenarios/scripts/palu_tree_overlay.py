"""Illustrative procedural trees for preview only; not Sionna RT geometry."""
from pathlib import Path
import sys,zipfile
import numpy as np, geopandas as gpd,rasterio,shapely
from shapely.geometry import box,Point
from shapely.ops import unary_union
from pyproj import Transformer
from pythreejs import BufferGeometry,BufferAttribute,Mesh,MeshLambertMaterial
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

SEED=20261204; TARGET=250
WIDTHS={'21120-Primary Road':8.,'21121-Secondary Road':6.,'21122-Local Road':4.,'21124-Cart Track':2.,'None':4.}

def make_trees():
 bounds=box(816600,9900600,818400,9902400);features=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z');features=features[features.intersects(bounds)];bindex=features.sindex
 archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
 with zipfile.ZipFile(archive) as z:paths=[x for x in z.namelist() if x.endswith('_transportation_l.shp')]
 if len(paths)!=1:raise ValueError('Ambiguous road layer')
 roads=gpd.read_file('/vsizip/'+archive.as_posix()+'/'+paths[0]).to_crs(32750);roads=roads[roads.intersects(bounds)]
 if set(roads['info'].fillna('None'))-set(WIDTHS):raise ValueError('Unexpected road class')
 road_union=gpd.GeoSeries([row.geometry.buffer(WIDTHS.get(row['info'] if row['info'] is not None else 'None')/2+3) for _,row in roads.iterrows()],crs=32750).union_all()
 transformer=Transformer.from_crs(32750,4326,always_xy=True);random=np.random.default_rng(SEED);trees=[];attempts=0
 with rasterio.open(ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif') as ds,rasterio.open(ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif') as wm:
  if ds.crs!=wm.crs or ds.transform!=wm.transform or ds.shape!=wm.shape:raise ValueError('Inconsistent grids')
  while len(trees)<TARGET and attempts<20000:
   attempts+=1;x,y=random.uniform(816600,818400),random.uniform(9900600,9902400);point=Point(x,y)
   if len(bindex.query(point.buffer(4),predicate='intersects')) or road_union.intersects(point):continue
   lonlat=transformer.transform(x,y);mask=next(wm.sample([lonlat],masked=True))[0];h=next(ds.sample([lonlat],masked=True))[0]
   if np.ma.is_masked(mask) or int(mask)!=0 or np.ma.is_masked(h):continue
   base=float(h)*ds.scales[0]+ds.offsets[0];height=float(random.uniform(4.,8.));radius=float(random.uniform(1.3,2.4));trees.append({'x_m':float(x-817500),'y_m':float(y-9901500),'base_m':base,'height_m':height,'crown_radius_m':radius})
 if len(trees)<TARGET:raise RuntimeError('Insufficient suitable points')
 return trees,attempts

def add_tree_overlay(scene):
 viewer=getattr(scene,'_preview_widget',None)
 if viewer is None or not hasattr(viewer,'_p3s_scene'):raise RuntimeError('Preview widget unavailable or Sionna internals changed')
 trees,attempts=make_trees();crown=[];trunk=[];sides=8
 for t in trees:
  x,y,z=t['x_m'],t['y_m'],t['base_m'];h=t['height_m'];radius=t['crown_radius_m'];top=(x,y,z+h);low=z+h*.35
  for i in range(sides):
   a,b=2*np.pi*i/sides,2*np.pi*(i+1)/sides;pa=(x+radius*np.cos(a),y+radius*np.sin(a),low);pb=(x+radius*np.cos(b),y+radius*np.sin(b),low);crown.extend([pa,pb,top]);ra=(x+.23*np.cos(a),y+.23*np.sin(a));rb=(x+.23*np.cos(b),y+.23*np.sin(b));trunk.extend([(ra[0],ra[1],z),(rb[0],rb[1],z),(rb[0],rb[1],low),(ra[0],ra[1],z),(rb[0],rb[1],low),(ra[0],ra[1],low)])
 def mesh(v,color):
  geom=BufferGeometry(attributes={'position':BufferAttribute(array=np.asarray(v,dtype=np.float32),normalized=False)});geom.exec_three_obj_method('computeVertexNormals');return Mesh(geometry=geom,material=MeshLambertMaterial(color=color,side='DoubleSide'))
 crown_mesh=mesh(crown,'#2d8e38');trunk_mesh=mesh(trunk,'#785033');before=len(scene.objects);viewer._p3s_scene.children=tuple(viewer._p3s_scene.children)+(crown_mesh,trunk_mesh)
 if len(scene.objects)!=before:raise RuntimeError('RT scene objects unexpectedly changed')
 return (crown_mesh,trunk_mesh),trees,attempts
