"""Visual-only sloped shoreline and illustrative building windows."""
from pathlib import Path
from datetime import datetime,timezone
import json,uuid,hashlib,shutil,sys,collections
import numpy as np,geopandas as gpd,rasterio,trimesh,shapely
from shapely.geometry import box,Point
from shapely.affinity import translate
from shapely.geometry.polygon import orient
from pyproj import Transformer
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
from build_scene import resolve_height,polygon_parts
BASE=ROOT/'output/palu_sky_coast_20261204T161416Z_bc9b96f8';COAST=ROOT/'output/palu_smooth_coast_20261204T160812Z_0a1910ab/coast_comparison.geojson';DEM=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif';OSM=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet'
def build():
 out=ROOT/'output'/('palu_soft_bank_windows_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 for p in BASE.iterdir():
  if p.is_file() and p.suffix.lower() in ['.xml','.ply'] and p.name!='shore_banks.ply':shutil.copy2(p,out/p.name)
 geo=gpd.read_file(COAST).to_crs(32750);water=translate(geo[geo.kind.isin(['coast_smoothed','gedtm_internal_water'])].geometry.union_all(),xoff=-817500,yoff=-9901500)
 ground=trimesh.load(BASE/'terrain.ply',force='mesh',process=False);unique,counts=np.unique(np.sort(ground.edges,axis=1),axis=0,return_counts=True);edges=unique[counts==1];v=ground.vertices[edges];d0=shapely.distance(shapely.points(v[:,0,0],v[:,0,1]),water.boundary);d1=shapely.distance(shapely.points(v[:,1,0],v[:,1,1]),water.boundary);edges=edges[(d0<0.1)&(d1<0.1)]
 normals=collections.defaultdict(list);accepted=[];skipped=0
 for ia,ib in edges:
  a,b=ground.vertices[ia],ground.vertices[ib];d=b[:2]-a[:2];length=np.linalg.norm(d)
  if length<1e-5:skipped+=1;continue
  normal=np.array([-d[1],d[0]])/length;mid=(a[:2]+b[:2])/2;plus=water.covers(Point(*(mid+normal*.5)));minus=water.covers(Point(*(mid-normal*.5)))
  if plus==minus:
   for dist in [2,5,10,20,40]:
    plus=water.covers(Point(*(mid+normal*dist)));minus=water.covers(Point(*(mid-normal*dist)))
    if plus!=minus:break
  if plus==minus:skipped+=1;normal=np.array([0.,0.])
  if minus:normal=-normal
  normals[int(ia)].append(normal);normals[int(ib)].append(normal);accepted.append((int(ia),int(ib)))
 def shifted(i):
  p=ground.vertices[i];n=np.sum(normals[i],axis=0);q=np.linalg.norm(n);n=n/q if q>1e-9 else normals[i][0];return np.array([p[0]+10*n[0],p[1]+10*n[1],0.0])
 vertices=[];faces=[]
 for ia,ib in accepted:
  a,b=ground.vertices[ia],ground.vertices[ib];a0,b0=shifted(ia),shifted(ib);i=len(vertices);vertices.extend([a,b,a0,b0]);faces.extend([(i,i+2,i+1),(i+1,i+2,i+3)])
 banks=trimesh.Trimesh(vertices=vertices,faces=faces,process=False);banks.vertices=np.asarray(banks.vertices,dtype=np.float32).astype(np.float64);drop=int(np.sum(banks.area_faces<=1e-10));banks.update_faces(banks.area_faces>1e-10);banks.remove_unreferenced_vertices()
 if len(banks.faces)==0:raise ValueError('No valid shore bank faces')
 banks.export(out/'shore_banks.ply')
 region=box(816600,9900600,818400,9902400);df=read_features(OSM,'2018-09-27T23:59:59Z');df=df[df.intersects(region)].reset_index(drop=True);damage_zip=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip';import zipfile
 with zipfile.ZipFile(damage_zip) as zz: names=[n for n in zz.namelist() if n.endswith('_built_up_p.shp')]
 if len(names)!=1:raise ValueError('damage layer ambiguous')
 damaged=gpd.read_file('/vsizip/'+damage_zip.as_posix()+'/'+names[0]).to_crs(32750);damaged=damaged[damaged.intersects(region)];labels=collections.defaultdict(list);index=df.sindex
 for record in damaged.itertuples():
  matches=index.query(record.geometry,predicate='intersects')
  if len(matches)==1:labels[int(matches[0])].append(str(record.damage_gra))
 destroyed={i for i,ls in labels.items() if len(ls)==1 and ls[0]=='Destroyed'};tr=Transformer.from_crs(32750,4326,always_xy=True);cfg={'level_height_m':3.,'default_height_m':6.};windows=[];windows_after=[];window_count=0;skips=0
 with rasterio.open(DEM) as ds:
  for row_index,row in df.iterrows():
   if str(row['id'])=='190386686':continue
   pt=row.geometry.intersection(region).representative_point();sample=next(ds.sample([tr.transform(pt.x,pt.y)],masked=True))[0]
   if np.ma.is_masked(sample):skips+=1;continue
   base=float(sample)*ds.scales[0]+ds.offsets[0];height,_=resolve_height(row,cfg)
   if height<2.8:skips+=1;continue
   for poly in polygon_parts(row.geometry):
    p=orient(poly,sign=1.0);coords=list(p.exterior.coords)
    for (x1,y1),(x2,y2) in zip(coords,coords[1:]):
     dx,dy=x2-x1,y2-y1;length=np.hypot(dx,dy)
     if length<3.:continue
     nx,ny=dy/length,-dx/length;num=min(4,int(length//4));w=min(1.,length/(num+1)*.5);low=base+min(2.,height*.35);hi=min(low+1.2,base+height-.3)
     if hi<=low:continue
     for j in range(num):
      t=(j+1)/(num+1);mx,my=x1+t*dx+nx*.08,y1+t*dy+ny*.08;ux,uy=dx/length,dy/length
      left=(mx-ux*w/2-817500,my-uy*w/2-9901500);right=(mx+ux*w/2-817500,my+uy*w/2-9901500);v1=(*left,low);v2=(*right,low);v3=(*right,hi);v4=(*left,hi);windows.extend([v1,v2,v3,v1,v3,v4]);window_count+=1
      if row_index not in destroyed:windows_after.extend([v1,v2,v3,v1,v3,v4])
 if not windows:raise ValueError('No visual windows generated')
 np.save(out/'windows_A.npy',np.asarray(windows,dtype=np.float32),allow_pickle=False);np.save(out/'windows_B.npy',np.asarray(windows_after,dtype=np.float32),allow_pickle=False)
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 info={'status':'experimental visual scene; G2 FAIL; not for radio coverage','method':'10m assumed sloped shore bank into hypothetical water to z=0; adjacent edge directions averaged; windows generated along exterior polygon edges, 1 row, 0.08m from facade','shore_offset_m_assumption':10,'shore_edges':len(accepted),'shore_edges_skipped_ambiguous':skipped,'shore_degenerate_triangles_removed':drop,'shore_triangles':len(banks.faces),'windows_count':window_count,'windows_B_count':len(windows_after)//6,'destroyed_buildings_window_suppression':len(destroyed),'window_rows':1,'window_width_m_assumption':1.,'window_height_m_assumption':1.2,'window_colors':'illustrative; no facade data','windows_missing_ground_or_low_building':skips,'base_scene':str(BASE),'water_mask_and_z':'unverified; graphics only','limits':['window placement invented, not real building facade','10m slope not observed shoreline or bathymetry','synthetic trees and roads can overlap water','windows and blue water are pythreejs overlay and do not affect RT','scene remains unvalidated'],'source_sha256':{'coast':sha(COAST),'terrain':sha(DEM),'OSM':sha(OSM)},'files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}}
 (out/'provenance.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8');print('OUTPUT',out,'BANK_EDGES',len(accepted),'SKIPPED',skipped,'BANK_FACES',len(banks.faces),'WINDOWS',window_count);return out
if __name__=='__main__':build()
