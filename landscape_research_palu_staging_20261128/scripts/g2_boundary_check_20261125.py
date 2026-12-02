from pathlib import Path
import sys,json,zipfile,hashlib
import numpy as np, geopandas as gpd, rasterio
from rasterio.features import rasterize
from rasterio.transform import xy
from shapely.geometry import box
import pyarrow.parquet as pq
from shapely import from_wkb
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R/'scripts'))
from ohsome_v2 import read_features
out=R/'output/palu_g2_boundary_check_20261125';out.mkdir(exist_ok=False)
full=read_features(R/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
t=pq.read_table(R/'output/palu_g2_batch_20261123T120103490038Z_64ddc8a3/buildings_extraction.parquet'); clipped=gpd.GeoSeries([from_wkb(g) for g in t['geom'].to_pylist()],crs=4326).to_crs(32750)
z=R/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
with zipfile.ZipFile(z) as f:name=next(n for n in f.namelist() if n.endswith('_natural_land_use_a.shp'))
land=gpd.read_file('/vsizip/'+z.as_posix()+'/'+name).to_crs(32750)
base=R/'output/palu_terrain_sources_20261117'
with rasterio.open(base/'gedtm30_window.tif') as dem,rasterio.open(base/'std_window.tif') as sd,rasterio.open(base/'mask_window.tif') as water:
 def cells(g):
  s=gpd.GeoSeries(list(g),crs=32750).to_crs(4326)
  return rasterize(((v,1) for v in s),out_shape=dem.shape,transform=dem.transform,all_touched=False).astype(bool) if len(s) else np.zeros(dem.shape,bool)
 domain=cells([box(816600,9900600,818400,9902400)]); a=cells(full.geometry.buffer(10));b=cells(clipped.buffer(10));w=water.read(1,masked=True);h=dem.read(1,masked=True);s=sd.read(1,masked=True)
 exclusion=cells(land.geometry);available=domain & ~(np.ma.getmaskarray(w)|(w.data==2)|np.ma.getmaskarray(h)|np.ma.getmaskarray(s)|exclusion)
 results=[]
 for row,col in zip(*np.where(available & (a!=b))):
  lon,lat=xy(dem.transform,row,col); point=gpd.GeoSeries(gpd.points_from_xy([lon],[lat]),crs=4326).to_crs(32750).iloc[0]
  results.append({'row':int(row),'col':int(col),'lon':lon,'lat':lat,'utm_x_m':point.x,'utm_y_m':point.y,'full_buffer':bool(a[row,col]),'clipped_buffer':bool(b[row,col]),'distance_full_geometry_m':float(full.distance(point).min()),'distance_clipped_geometry_m':float(clipped.distance(point).min()),'distance_scene_boundary_m':float(point.distance(box(816600,9900600,818400,9902400).boundary))})
 result={'status':'PARTIAL; mask audit only; no validation of terrain','full_count':int((available&~a).sum()),'clipped_count':int((available&~b).sum()),'different_pixels':len(results),'pixels':results,'rule':'center in 10m buffer; rasterize all_touched=False','note':'Using same masks and domain for both calculations; available excludes all EMSR natural land use polygons'}
(out/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))
