"""Smooth water-hypothesis shoreline for visual preview; no radio use."""
from pathlib import Path
from datetime import datetime,timezone
import json,uuid,hashlib,shutil,sys
import numpy as np,geopandas as gpd,rasterio,trimesh,shapely
from rasterio.features import shapes
from shapely.geometry import shape,Polygon,box
from shapely.ops import unary_union
from shapely.affinity import translate
from pyproj import Transformer
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'output/palu_smooth_roads_20261204T155826Z_684e1686';MASK=ROOT/'output/palu_g2_water_union_20261123/water_hypothesis.tif';DEM=ROOT/'output/palu_terrain_sources_20261117/gedtm30_window.tif'

def parts(g):
 if g.geom_type=='Polygon':return [g]
 return [p for child in getattr(g,'geoms',[]) for p in parts(child)]

def build():
 out=ROOT/'output'/('palu_smooth_coast_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:8]);out.mkdir(parents=True,exist_ok=False)
 for p in BASE.iterdir():
  if p.is_file() and (p.suffix.lower() in ['.xml','.ply']) and p.name!='terrain.ply':shutil.copy2(p,out/p.name)
 with rasterio.open(DEM) as ds,rasterio.open(MASK) as wm:
  if ds.transform!=wm.transform or ds.shape!=wm.shape:raise ValueError('Grid mismatch')
  mask=wm.read(1,masked=True);h=ds.read(1,masked=True).astype(float).filled(np.nan)*ds.scales[0]+ds.offsets[0]; valid=~np.ma.getmaskarray(mask);t=Transformer.from_crs(ds.crs,32750,always_xy=True);local=Transformer.from_crs(32750,ds.crs,always_xy=True)
  classes={}
  for code in (1,2):
   geoms=[shape(g) for g,v in shapes(mask.data,mask=valid&(mask.data==code),transform=ds.transform)]
   gs=gpd.GeoSeries(geoms,crs=ds.crs).to_crs(32750);classes[code]=gs.union_all()
  radius=25.;coast=classes[1];smoothed=coast.buffer(radius,quad_segs=12).buffer(-radius,quad_segs=12).buffer(-radius,quad_segs=12).buffer(radius,quad_segs=12);region=box(816600,9900600,818400,9902400);smoothed=smoothed.intersection(region);original=coast.intersection(region)
  if smoothed.is_empty or not smoothed.is_valid:raise ValueError('Coastal smoothing invalid')
  water=unary_union([smoothed,classes[2].intersection(region)]);water_local=translate(water,xoff=-817500,yoff=-9901500)
  # Corner heights average measured source pixels, including water-adjacent pixels;
  # this is a visual approximation and must not validate the DEM.
  n,m=h.shape;counts=np.zeros((n+1,m+1),np.int32);sums=np.zeros((n+1,m+1));validh=np.isfinite(h)
  for dr,dc in [(0,0),(0,1),(1,0),(1,1)]:sums[dr:dr+n,dc:dc+m]+=np.where(validh,h,0);counts[dr:dr+n,dc:dc+m]+=validh
  corner=np.divide(sums,counts,out=np.full_like(sums,np.nan),where=counts>0)
  vertices=[];faces=[];lookup={};cells=0
  def vtx(x,y,z):
   key=(round(float(x),5),round(float(y),5),round(float(z),5))
   if key not in lookup:lookup[key]=len(vertices);vertices.append((float(x),float(y),float(z)))
   return lookup[key]
  for row,col in zip(*np.where(valid&validh)):
   lon,lat=ds.transform*(int(col)+.5,int(row)+.5);cx,cy=t.transform(lon,lat)
   if not region.covers(shapely.Point(cx,cy)):continue
   xy=[ds.transform*(int(col)+dc,int(row)+dr) for dc,dr in [(0,0),(1,0),(1,1),(0,1)]];xs,ys=t.transform(*zip(*xy));xy=np.column_stack([np.asarray(xs)-817500,np.asarray(ys)-9901500]);zs=np.array([corner[row,col],corner[row,col+1],corner[row+1,col+1],corner[row+1,col]])
   if not np.isfinite(zs).all():continue
   for inds in [(0,2,1),(0,3,2)]:
    p=xy[list(inds)];z=zs[list(inds)];tri=Polygon(p)
    if water_local.covers(tri):continue
    rest=tri.difference(water_local) if tri.intersects(water_local) else tri
    coeff=np.linalg.solve(np.column_stack([p,np.ones(3)]),z)
    for component in parts(rest):
     if component.area<1e-8:continue
     for tt in shapely.constrained_delaunay_triangles(component).geoms:
      if not component.covers(tt):continue
      coords=np.array(tt.exterior.coords[:3]);zz=np.column_stack([coords,np.ones(3)])@coeff
      u=coords[1]-coords[0];v=coords[2]-coords[0];cross=u[0]*v[1]-u[1]*v[0];order=(0,1,2) if cross>0 else (0,2,1);faces.append(tuple(vtx(*coords[i],zz[i]) for i in order))
   cells+=1
  ground=trimesh.Trimesh(vertices=vertices,faces=faces,process=False)
  ground.vertices=np.asarray(ground.vertices,dtype=np.float32).astype(np.float64)
  invalid_count=int(np.sum(ground.area_faces<=1e-10))
  if invalid_count:ground.update_faces(ground.area_faces>1e-10);ground.remove_unreferenced_vertices()
  if not np.isfinite(ground.vertices).all() or np.any(ground.area_faces<=0):raise ValueError('invalid ground mesh')
  ground.export(out/'terrain.ply')
  # Flat blue overlay, never added to Sionna RT geometry.
  wv=[];wf=[]
  for component in parts(water_local):
   for tri in shapely.constrained_delaunay_triangles(component).geoms:
    if not component.covers(tri):continue
    i=len(wv);wv.extend([(x,y,0.0) for x,y in list(tri.exterior.coords)[:3]]);wf.append((i,i+1,i+2))
  watermesh=trimesh.Trimesh(vertices=wv,faces=wf,process=False);watermesh.export(out/'water_overlay.ply')
  gpd.GeoDataFrame({'kind':['coast_original','coast_smoothed','gedtm_internal_water']},geometry=[original,smoothed,classes[2].intersection(region)],crs=32750).to_file(out/'coast_comparison.geojson',driver='GeoJSON')
 sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
 info={'status':'experimental visual only; G2 FAIL; not for radio coverage','coast_smoothing_radius_m_assumption':25,'method':'morphological closing and opening of coastal water polygon in UTM, preserve GEDTM class2; clip terrain triangles against smoothed water; shared vertices; water overlay at z=0','water_level_z_m_assumption':0,'old_coast_area_m2':original.area,'smoothed_coast_area_m2':smoothed.area,'coast_symmetric_difference_m2':original.symmetric_difference(smoothed).area,'source_cells':cells,'terrain_vertices':len(ground.vertices),'terrain_faces':len(ground.faces),'filtered_zero_area_sliver_triangles':invalid_count,'water_faces':len(wf),'limitations':['land/water hypothesis not validated','coast averaging and 25m scale are assumptions, not measured historical shoreline','heights averaged across adjacent cells near coast','roads and illustrative trees retained from old mask; some may overlap new shoreline','buildings may intersect terrain','physical water reflection not modeled'], 'sources':{'mask_sha256':sha(MASK),'dem_sha256':sha(DEM),'base_path':str(BASE)},'files_sha256':{p.name:sha(p) for p in out.iterdir() if p.is_file()}}
 (out/'provenance.json').write_text(json.dumps(info,ensure_ascii=False,indent=2),encoding='utf8');print('OUTPUT',out);print('COAST AREA CHANGE',round(info['coast_symmetric_difference_m2'],1),'TERRAIN FACES',len(faces),'WATER FACES',len(wf));return out
if __name__=='__main__':build()
