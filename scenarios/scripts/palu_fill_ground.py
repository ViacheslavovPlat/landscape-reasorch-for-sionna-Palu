"""Fill enclosed non-water terrain holes and keep hypothetical water untouched."""
from pathlib import Path
from datetime import datetime,timezone
import json,uuid,hashlib,shutil
import numpy as np,geopandas as gpd,trimesh,shapely
from shapely.geometry import Polygon
from shapely.affinity import translate
from scipy.spatial import cKDTree
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'output/palu_terrain_perimeter_20261204T170802Z_6c665f00';WATER=ROOT/'output/palu_smooth_coast_20261204T160812Z_0a1910ab/coast_comparison.geojson'
def components(g):
 if g.geom_type=='Polygon':return [g]
 return [x for c in getattr(g,'geoms',[]) for x in components(c)]
def build():
 out=ROOT/'output'/('palu_filled_ground_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 meshes=[trimesh.load(BASE/n,force='mesh',process=False) for n in ['terrain.ply','terrain_perimeter.ply']];triangles=np.concatenate([m.vertices[m.faces,:2] for m in meshes]);union=shapely.union_all(shapely.polygons(triangles),grid_size=.03)
 polygons=components(union);holes=[Polygon(ring) for p in polygons for ring in p.interiors];g=gpd.read_file(WATER).to_crs(32750);water=translate(g[g.kind.isin(['coast_smoothed','gedtm_internal_water'])].geometry.union_all(),xoff=-817500,yoff=-9901500)
 patches=[]
 for hole in holes:
  candidate=hole.difference(water.buffer(.2))
  for piece in components(candidate):
   if piece.area>1:patches.append(piece)
 if not patches:raise ValueError('No enclosed non-water terrain holes found')
 nodes=np.concatenate([m.vertices for m in meshes]);tree=cKDTree(nodes[:,:2]);verts=[];faces=[];max_distance=0.
 for patch in patches:
  for triangle in shapely.constrained_delaunay_triangles(patch).geoms:
   if not patch.covers(triangle):continue
   xy=np.asarray(triangle.exterior.coords[:3]);dist,ids=tree.query(xy,k=1);max_distance=max(max_distance,float(np.max(dist)));z=nodes[ids,2];start=len(verts);verts.extend([(float(x),float(y),float(h)+.02) for (x,y),h in zip(xy,z)]);orientation=(xy[1,0]-xy[0,0])*(xy[2,1]-xy[0,1])-(xy[1,1]-xy[0,1])*(xy[2,0]-xy[0,0]);faces.append((start,start+1,start+2) if orientation>0 else (start,start+2,start+1))
 if max_distance>2:raise ValueError('Patch vertex lacks nearby terrain boundary')
 mesh=trimesh.Trimesh(vertices=verts,faces=faces,process=False);mesh.vertices=np.asarray(mesh.vertices,dtype=np.float32).astype(np.float64);valid=mesh.area_faces>1e-10;dropped=int((~valid).sum());mesh.update_faces(valid);mesh.remove_unreferenced_vertices();mesh.export(out/'terrain_patches.ply')
 for p in BASE.iterdir():
  if p.is_file() and p.suffix.lower()=='.ply':shutil.copy2(p,out/p.name)
 for variant in ['A','B0','B1','B2']:
  tree_xml=ET.parse(BASE/(variant+'.xml'));sh=ET.SubElement(tree_xml.getroot(),'shape',type='ply',id='mesh-terrain_patches');ET.SubElement(sh,'string',name='filename',value='terrain_patches.ply');ET.SubElement(sh,'boolean',name='face_normals',value='false');ET.SubElement(sh,'ref',id='material_ground',name='bsdf');tree_xml.write(out/(variant+'.xml'),encoding='utf8',xml_declaration=True)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 info={'status':'experimental visual-only; G2 FAIL; not for radio','method':'polygonize existing terrain triangles with 0.03m precision; find enclosed holes; exclude water plus 0.2m margin; constrained triangulation with nearest boundary heights plus 0.02m graphic offset','holes_filled':len(patches),'filled_area_m2':sum(p.area for p in patches),'triangles':len(mesh.faces),'dropped_degenerate':dropped,'max_boundary_distance_m':max_distance,'warning':'fills gaps with estimated heights; not new ground measurements; outer-edge gaps may remain; water areas and north coast remain excluded','base_scene':str(BASE),'water_file':str(WATER),'water_sha256':sha(WATER),'files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}};(out/'provenance.json').write_text(json.dumps(info,indent=2),encoding='utf8');print('OUTPUT',out,'FILLED',len(patches),'AREA_M2',round(info['filled_area_m2'],1),'MAX_SAMPLE_DISTANCE_M',round(max_distance,4));return out
if __name__=='__main__':build()
