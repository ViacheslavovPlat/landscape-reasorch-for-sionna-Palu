from pathlib import Path
import json,hashlib,datetime,requests,rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds
r=Path(__file__).resolve().parents[1];out=r/'output/palu_g2_sentinel_20180927';out.mkdir(exist_ok=False)
url='https://earth-search.aws.element84.com/v1/collections/sentinel-2-l2a/items/S2B_50MRE_20180927_0_L2A';resp=requests.get(url,timeout=(30,60));resp.raise_for_status();item=resp.json();(out/'stac.json').write_bytes(resp.content)
result={'source':url,'datetime':item['properties']['datetime'],'cloud_cover_tile_percent':item['properties'].get('eo:cloud_cover'),'bounds_lon_lat':[119.8443,-0.8982,119.8606,-0.8819],'assets':{},'status':'PARTIAL - independent imagery candidate, coverage/classification not yet validated; no threshold for shoreline'}
for k in ('green','nir','scl'):
 href=item['assets'][k]['href']
 with rasterio.Env(GDAL_HTTP_CONNECTTIMEOUT='30',GDAL_HTTP_TIMEOUT='180',GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR'):
  with rasterio.open(href) as src:
   bounds=transform_bounds('EPSG:4326',src.crs,*result['bounds_lon_lat'],densify_pts=21);win=from_bounds(*bounds,transform=src.transform).round_offsets().round_lengths();arr=src.read(1,window=win);profile=src.profile.copy();profile.update(driver='GTiff',height=arr.shape[0],width=arr.shape[1],transform=src.window_transform(win),tiled=False,compress='deflate');p=out/(k+'.tif')
   with rasterio.open(p,'w',**profile) as dst:dst.write(arr,1)
   result['assets'][k]={'url':href,'path':str(p),'shape':list(arr.shape),'crs':str(src.crs),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
result['downloaded_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();(out/'provenance.json').write_text(json.dumps(result,indent=2),encoding='utf8');print(json.dumps(result,indent=2))
