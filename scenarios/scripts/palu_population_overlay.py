"""Synthetic people markers for Jupyter preview; never radio objects."""
from pathlib import Path
import sys
import numpy as np,rasterio,shapely
from pyproj import Transformer
from pythreejs import BufferGeometry,BufferAttribute,Points,PointsMaterial
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
SEED=20261204;MARKERS=99972

def marker_data():
 footprints=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet';df=read_features(footprints,'2018-09-27T23:59:59Z');union=df.geometry.union_all();shapely.prepare(union)
 raster=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif';water=ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif';rng=np.random.default_rng(SEED);tr=Transformer.from_crs(4326,32750,always_xy=True)
 with rasterio.open(raster) as ds,rasterio.open(water) as wm:
  if ds.transform!=wm.transform or ds.shape!=wm.shape:raise ValueError('Grid mismatch')
  heights=ds.read(1,masked=True);mask=wm.read(1,masked=True);valid=(~np.ma.getmaskarray(mask))&(mask.data==0)&(~np.ma.getmaskarray(heights));rows,cols=np.where(valid);sx,sy=ds.transform*(cols+.5,rows+.5);cx,cy=tr.transform(sx,sy);inside=(np.abs(np.asarray(cx)-817500)<895)&(np.abs(np.asarray(cy)-9901500)<895);rows,cols=rows[inside],cols[inside]
  if len(rows)==0:raise ValueError('No valid land points')
  chunks=[];remaining=MARKERS;attempts=0
  while remaining:
   size=min(max(remaining*2,5000),300000);pick=rng.integers(len(rows),size=size);rr,cc=rows[pick],cols[pick];fraction_x=rng.uniform(0,1,size=size);fraction_y=rng.uniform(0,1,size=size);lon,lat=ds.transform*(cc+fraction_x,rr+fraction_y);x,y=tr.transform(lon,lat);x=np.asarray(x);y=np.asarray(y);keep=(np.abs(x-817500)<900)&(np.abs(y-9901500)<900)&(~shapely.intersects_xy(union,x,y));idx=np.flatnonzero(keep)[:remaining]
   z=heights.data[rr[idx],cc[idx]].astype(float)*ds.scales[0]+ds.offsets[0]+2.;chunks.append(np.column_stack((x[idx]-817500,y[idx]-9901500,z)).astype(np.float32));remaining-=len(idx);attempts+=size
   if attempts>4_000_000:raise RuntimeError('Insufficient unbuilt land for markers')
 positions=np.concatenate(chunks);colors=np.empty((MARKERS,3),np.float32);colors[0::2]=[.12,.46,.95];colors[1::2]=[.95,.22,.59];return positions,colors,attempts

def add_population(scene):
 widget=getattr(scene,'_preview_widget',None)
 if widget is None or not hasattr(widget,'_p3s_scene'):raise RuntimeError('Unsupported installed preview widget')
 position,color,attempts=marker_data();geom=BufferGeometry(attributes={'position':BufferAttribute(array=position,normalized=False),'color':BufferAttribute(array=color,normalized=False)});material=PointsMaterial(size=3.0,sizeAttenuation=False,vertexColors='VertexColors');points=Points(geometry=geom,material=material,name='synthetic_population_markers');before=len(scene.objects);widget._p3s_scene.children=tuple(widget._p3s_scene.children)+(points,)
 if len(scene.objects)!=before:raise RuntimeError('RT scene unexpectedly changed')
 return points,attempts
