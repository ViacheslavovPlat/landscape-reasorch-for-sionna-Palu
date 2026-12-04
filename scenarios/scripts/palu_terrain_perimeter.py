"""Visual-only terrain perimeter on west/east/south; coast remains unchanged."""
from pathlib import Path
from datetime import datetime,timezone
import json,uuid,hashlib,shutil,zipfile
import numpy as np,geopandas as gpd,rasterio,trimesh
from pyproj import Transformer
from shapely.geometry import box,Point,Polygon
from shapely.ops import split
import xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'output/palu_soft_bank_windows_20261204T162016Z_e5feaded';DEM=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif';MASK=ROOT/'output/palu_terrain_sources_20261117/mask_window.tif';ARCHIVE=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
def build():
 out=ROOT/'output'/('palu_terrain_perimeter_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 with zipfile.ZipFile(ARCHIVE) as z:names=z.namelist()
 def read(suffix):
  layer=[x for x in names if x.endswith(suffix)]
  if len(layer)!=1:raise ValueError('Ambiguous layer '+suffix)
  return gpd.read_file('/vsizip/'+ARCHIVE.as_posix()+'/'+layer[0]).to_crs(32750)
 aoi=read('_area_of_interest_a.shp').geometry.union_all();hyd=read('_hydrography_l.shp');coast=hyd[hyd.obj_type.eq('BA010-Coastline')].geometry.union_all();c2=box(816000,9902000,817000,9903000);parts=list(split(c2,coast).geoms)
 if len(parts)!=2:raise ValueError('C2 coastline split ambiguous')
 seed=max(parts,key=lambda p:p.centroid.y).representative_point();regions=list(split(aoi,coast).geoms);waters=[g for g in regions if g.covers(seed)]
 if len(regions)!=2 or len(waters)!=1:raise ValueError('AOI coastline split ambiguous')
 coastwater=waters[0];coast_margin=coast.buffer(30);region=box(816600,9900600,818400,9902400);outer=box(816200,9900200,818800,9902400);transform=Transformer.from_crs(4326,32750,always_xy=True)
 with rasterio.open(DEM) as ds,rasterio.open(MASK) as mask:
  if ds.transform!=mask.transform or ds.shape!=mask.shape:raise ValueError('terrain/mask grid mismatch')
  h=ds.read(1,masked=True).astype(float).filled(np.nan)*ds.scales[0]+ds.offsets[0];mask_data=mask.read(1,masked=True);validh=np.isfinite(h);n,m=h.shape;total=np.zeros((n+1,m+1));count=np.zeros((n+1,m+1),int)
  for dr,dc in [(0,0),(0,1),(1,0),(1,1)]:total[dr:dr+n,dc:dc+m]+=np.where(validh,h,0);count[dr:dr+n,dc:dc+m]+=validh
  corner=np.divide(total,count,out=np.full_like(total,np.nan),where=count>0);lookup={};vertices=[];faces=[];stats={'land_cells':0,'skipped_coast_or_water':0,'skipped_nodata_or_unknown':0};outside_north=0
  def vtx(rr,cc):
   key=(int(rr),int(cc))
   if key not in lookup:
    lon,lat=ds.transform*(int(cc),int(rr));x,y=transform.transform(lon,lat);lookup[key]=len(vertices);vertices.append((x-817500,y-9901500,float(corner[rr,cc])))
   return lookup[key]
  for rr in range(n):
   for cc in range(m):
    lon,lat=ds.transform*(cc+.5,rr+.5);cx,cy=transform.transform(lon,lat);pt=Point(cx,cy)
    if not outer.covers(pt) or region.covers(pt):continue
    corners=[ds.transform*(cc+dc,rr+dr) for dc,dr in [(0,0),(1,0),(1,1),(0,1)]];xs,ys=transform.transform(*zip(*corners));cell=Polygon(zip(xs,ys))
    if max(ys)>9902400:outside_north+=1;continue
    if np.ma.getmaskarray(mask_data)[rr,cc] or int(mask_data.data[rr,cc])!=1 or not np.isfinite(h[rr,cc]):stats['skipped_nodata_or_unknown']+=1;continue
    if not aoi.covers(pt) or coastwater.intersects(cell) or coast_margin.intersects(cell):stats['skipped_coast_or_water']+=1;continue
    zz=[corner[rr,cc],corner[rr,cc+1],corner[rr+1,cc+1],corner[rr+1,cc]]
    if not np.isfinite(zz).all():stats['skipped_nodata_or_unknown']+=1;continue
    a=vtx(rr,cc);b=vtx(rr,cc+1);c=vtx(rr+1,cc+1);d=vtx(rr+1,cc);faces.extend([(a,c,b),(a,d,c)]);stats['land_cells']+=1
 if not faces:raise ValueError('No valid perimeter cells')
 mesh=trimesh.Trimesh(vertices=vertices,faces=faces,process=False);mesh.vertices=np.asarray(mesh.vertices,dtype=np.float32).astype(np.float64);bad=mesh.area_faces<=1e-10;dropped=int(bad.sum());mesh.update_faces(~bad);mesh.remove_unreferenced_vertices();mesh.export(out/'terrain_perimeter.ply')
 for p in BASE.iterdir():
  if p.is_file() and p.suffix.lower()=='.ply':shutil.copy2(p,out/p.name)
 for variant in ['A','B0','B1','B2']:
  tree=ET.parse(BASE/(variant+'.xml'));root=tree.getroot();sh=ET.SubElement(root,'shape',type='ply',id='mesh-terrain_perimeter');ET.SubElement(sh,'string',name='filename',value='terrain_perimeter.ply');ET.SubElement(sh,'boolean',name='face_normals',value='false');ET.SubElement(sh,'ref',id='material_ground',name='bsdf');tree.write(out/(variant+'.xml'),encoding='utf8',xml_declaration=True)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 info={'status':'experimental visual only; G2 FAIL; not for radio','source_scene':str(BASE),'additional_strip_m_assumption':400,'sides':'west east south; never north of existing scene; coastline and water geometry unchanged','coast_exclusion_distance_m_assumption':30,'method':'sample GEDTM corner mean, add valid class1 cells outside 1800m scene, exclude AOI water side and cells within 30m coastline; no new terrain cells added north','outer_bounds_UTM_m':[816200,9900200,818800,9902400],'stats':stats,'skipped_north_edge_crossing_cells':outside_north,'faces':len(mesh.faces),'dropped_degenerate_faces':dropped,'source_sha256':{'dem':sha(DEM),'mask':sha(MASK),'emsr':sha(ARCHIVE)},'limitations':['400m width is visual assumption','hypothetical coastwater and raw water class not validated','outer ground lacks buildings roads','perimeter cells outside AOI and water/unknown are omitted','existing shoreline, water and blue overlay are not changed','not a radio scene'],'files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}}
 (out/'provenance.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8');print('OUTPUT',out,'STATS',stats,'FACES',len(mesh.faces),'NORTH_EXCLUDED',outside_north);return out
if __name__=='__main__':build()
