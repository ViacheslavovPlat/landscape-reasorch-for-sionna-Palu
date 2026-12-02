from pathlib import Path
import sys,json,hashlib,zipfile
import numpy as np,geopandas as gpd,rasterio
from rasterio.features import rasterize
from rasterio.warp import reproject,Resampling
from shapely.geometry import box
R=Path(__file__).resolve().parents[1];sys.path.insert(0,str(R/'scripts'));from ohsome_v2 import read_features
out=R/'output/palu_g2_autonomous_step3_20261125';out.mkdir(exist_ok=False);base=R/'output/palu_terrain_sources_20261117';z=R/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
with zipfile.ZipFile(z) as f:name=next(x for x in f.namelist() if x.endswith('_natural_land_use_a.shp'))
land=gpd.read_file('/vsizip/'+z.as_posix()+'/'+name).to_crs(32750);build=read_features(R/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
with rasterio.open(base/'gedtm30_window.tif') as h,rasterio.open(base/'std_window.tif') as sd,rasterio.open(base/'mask_window.tif') as w,rasterio.open(R/'output/palu_C3_G2_20261117/source_dsm.tif') as ds:
 def cells(g):return rasterize(((x,1) for x in gpd.GeoSeries(list(g),crs=32750).to_crs(4326)),out_shape=h.shape,transform=h.transform,all_touched=False).astype(bool)
 domain=cells([box(816600,9900600,818400,9902400)]);height=h.read(1,masked=True).astype(float).filled(np.nan)*h.scales[0]+h.offsets[0];sig=sd.read(1,masked=True).astype(float).filled(np.nan)*sd.scales[0]+sd.offsets[0];water=w.read(1,masked=True);pre=domain&~cells(build.geometry.buffer(10))&~(np.ma.getmaskarray(water)|(water.data==2))&~cells(land.geometry);missing=int((pre&~np.isfinite(sig)).sum());good=pre&np.isfinite(sig)&np.isfinite(height);dsm=np.full(h.shape,np.nan,dtype='float32');reproject(rasterio.band(ds,1),dsm,src_transform=ds.transform,src_crs=ds.crs,dst_transform=h.transform,dst_crs=h.crs,dst_nodata=np.nan,resampling=Resampling.bilinear);valid=good&np.isfinite(dsm);gy,gx=np.gradient(height,h.res[1]*110574,h.res[0]*111320);slope=np.degrees(np.arctan(np.hypot(gx,gy)));delta=dsm-height
 def stats(mask):
  v=delta[mask];a=np.abs(v)
  if len(v)==0:return {'n':0}
  p10,q1,med,q3,p90=np.quantile(a,[.1,.25,.5,.75,.9]);return {'n':len(v),'abs_median_m':float(med),'abs_iqr_m':float(q3-q1),'abs_p10_m':float(p10),'abs_p90_m':float(p90),'signed_median_m':float(np.median(v)),'positive':int((v>0).sum()),'negative':int((v<0).sum()),'zero':int((v==0).sum())}
 result={'status':'PARTIAL, forest absence unverified; buildings FAIL','mask_pre_sigma':int(pre.sum()),'sigma_missing':missing,'sigma_valid':int(good.sum()),'sigma_gt5_count':int((good&(sig>5)).sum()),'sigma_gt5_fraction':float((good&(sig>5)).sum()/good.sum()),'sigma_limit':.2,'overall':stats(valid),'slope_0_5':stats(valid&(slope<5)),'slope_5_15':stats(valid&(slope>=5)&(slope<=15)),'slope_over15':stats(valid&(slope>15)),'median_limit_m':2,'mask':'all EMSR land use excluded including unknown, 10m full G1 buffer, GEDTM class2 excluded only for diagnostics, not accepted land map','caveat':'sigma is ensemble variability, missing excluded; candidate open ground not independently verified','unit':'metres','method':'DSM bilinear to GEDTM, median slope approximate gradient'}
(out/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf8');(out/'sha256.json').write_text(json.dumps({'summary.json':hashlib.sha256((out/'summary.json').read_bytes()).hexdigest(),'script':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},indent=2),encoding='utf8');print(json.dumps(result,indent=2))
