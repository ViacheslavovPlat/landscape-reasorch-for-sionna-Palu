"""Convert previous visual-only Palu scenes to a continuous shared-vertex terrain."""
from pathlib import Path
import sys,json,hashlib,shutil,uuid
from datetime import datetime,timezone
import numpy as np,rasterio,trimesh
from pyproj import Transformer
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'output/palu_experimental_scenes_20261204T154338Z_035a37a4'
def build():
 out=ROOT/'output'/('palu_smooth_visual_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 for p in SOURCE.iterdir():
  if p.is_file() and (p.name.endswith('_buildings.ply') or p.name.endswith('_rubble.ply')):shutil.copy2(p,out/p.name)
 terrain=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif';water=ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif';converter=Transformer.from_crs(4326,32750,always_xy=True)
 with rasterio.open(terrain) as ds,rasterio.open(water) as wm:
  if ds.transform!=wm.transform or ds.shape!=wm.shape:raise ValueError('incompatible terrain and mask grids')
  h=ds.read(1,masked=True).astype(float).filled(np.nan)*ds.scales[0]+ds.offsets[0];mask=wm.read(1,masked=True);valid=(~np.ma.getmaskarray(mask))&(mask.data==0)&np.isfinite(h);n,m=h.shape
  totals=np.zeros((n+1,m+1),dtype=float);counts=np.zeros((n+1,m+1),dtype=int)
  for dr,dc in [(0,0),(0,1),(1,0),(1,1)]:
   totals[dr:dr+n,dc:dc+m]+=np.where(valid,h,0);counts[dr:dr+n,dc:dc+m]+=valid
  corner=np.divide(totals,counts,out=np.full_like(totals,np.nan),where=counts>0)
  lookup={};verts=[];faces=[];cells=0
  def vertex(row,col):
   key=(int(row),int(col))
   if key not in lookup:
    lon,lat=ds.transform*(int(col),int(row));x,y=converter.transform(lon,lat);lookup[key]=len(verts);verts.append((x-817500,y-9901500,float(corner[row,col])))
   return lookup[key]
  for row,col in zip(*np.where(valid)):
   lon,lat=ds.transform*(int(col)+.5,int(row)+.5);x,y=converter.transform(lon,lat)
   if not (816600<=x<=818400 and 9900600<=y<=9902400):continue
   a=vertex(row,col);b=vertex(row,col+1);c=vertex(row+1,col+1);d=vertex(row+1,col);faces.extend([(a,c,b),(a,d,c)]);cells+=1
  mesh=trimesh.Trimesh(vertices=verts,faces=faces,process=False)
  if not np.isfinite(mesh.vertices).all() or np.any(mesh.area_faces<=0):raise ValueError('invalid terrain triangles')
  mesh.export(out/'terrain.ply')
 for v in ['A','B0','B1','B2']:
  tree=ET.parse(SOURCE/(v+'.xml'))
  for shape in tree.getroot().findall('shape'):
   if shape.get('id')=='mesh-ground':
    for node in shape.findall('boolean'):
     if node.get('name')=='face_normals':node.set('value','false')
  tree.write(out/(v+'.xml'),encoding='utf8',xml_declaration=True)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 data={'status':'experimental visual only; G2 FAIL; do not use for coverage','method':'each raster corner elevation = arithmetic mean of adjacent valid hypothetical-land pixel elevations; shared grid vertices, two triangles per land cell; no interpolation across water cells; smooth vertex normals; raster resolution is unchanged','original_scene':str(SOURCE),'source_terrain_sha256':sha(terrain),'source_mask_sha256':sha(water),'cells':cells,'terrain_vertices':len(mesh.vertices),'terrain_triangles':len(mesh.faces),'old_terrain_was_disconnected_pixel_quads':True,'buildings':'unchanged from prior experimental scenes; height 6m assumed for all; bases sampled from prior raw GEDTM so ground intersections can remain','water':'unverified water hypothesis; holes with no reflective water surface; no mask for coverage','assumptions':'corner averaging and corner positioning are visual interpolation assumptions, not measured elevations','files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}}
 (out/'provenance.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8');return out,data
if __name__=='__main__':
 out,info=build();print('OUTPUT',out);print('LAND_CELLS',info['cells'],'VERTICES',info['terrain_vertices'],'TRIANGLES',info['terrain_triangles'])
