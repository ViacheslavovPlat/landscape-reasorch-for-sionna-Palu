"""G2 preflight: assess whether DSM supplies unoccupied neighbour cells."""
from pathlib import Path
import json
import numpy as np
import rasterio
from rasterio.warp import calculate_default_transform, reproject, Resampling
from rasterio.features import rasterize
from rasterio.transform import array_bounds
import geopandas as gpd
from shapely.geometry import box
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import sys
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'scenarios/scripts'))
from ohsome_v2 import read_features

out=Path(__file__).resolve().parent
raw=ROOT/'scenarios/output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet'
buildings=read_features(raw,'2018-09-27T23:59:59Z')
scene=box(816600,9900600,818400,9902400)
# Extra margin permits identifying buildings contaminating neighbouring cells.
near=buildings[buildings.geometry.intersects(scene.buffer(60))].copy()
with rasterio.open(out/'source_dsm.tif') as src:
    bounds=gpd.GeoSeries([scene.buffer(60)],crs=32750).to_crs(src.crs).total_bounds
    win=rasterio.windows.from_bounds(*bounds,transform=src.transform).round_offsets().round_lengths()
    arr=src.read(1,window=win,masked=True);tr=src.window_transform(win)
    trans,w,h=calculate_default_transform(src.crs,'EPSG:32750',arr.shape[1],arr.shape[0],*rasterio.transform.array_bounds(arr.shape[0],arr.shape[1],tr),resolution=30)
    dst=np.full((h,w),np.nan,dtype='float32')
    reproject(arr.filled(np.nan),dst,src_transform=tr,src_crs=src.crs,src_nodata=np.nan,dst_transform=trans,dst_crs='EPSG:32750',dst_nodata=np.nan,resampling=Resampling.bilinear)
    source={'crs':str(src.crs),'resolution_degrees':list(src.res),'nodata':src.nodata,'source_tags':src.tags()}
inside=rasterize([(scene,1)],out_shape=dst.shape,transform=trans,fill=0,dtype='uint8').astype(bool)
occupied=rasterize([(g,1) for g in near.geometry],out_shape=dst.shape,transform=trans,all_touched=True,fill=0,dtype='uint8').astype(bool)
valid=np.isfinite(dst)
scene_buildings=near[near.geometry.intersects(scene)]
# 30 m ring is explicitly a diagnostic assumption, not an accepted ground model.
missing=0
for geom in scene_buildings.geometry:
    ring=geom.buffer(30).difference(geom)
    mask=rasterize([(ring,1)],out_shape=dst.shape,transform=trans,all_touched=True,fill=0,dtype='uint8').astype(bool)
    if not (mask & ~occupied & valid).any():missing+=1
report={'source':source,'grid_resolution_m_assumption':30,'ring_width_m_diagnostic_assumption':30,'scene_pixels':int(inside.sum()),
        'scene_nodata_pixels':int((inside & ~valid).sum()),'scene_pixels_touching_osm_buildings':int((inside & occupied).sum()),
        'scene_building_objects':len(scene_buildings),'buildings_without_unoccupied_valid_ring_pixels':missing,
        'boundary_warning':'G1 extraction bbox may omit buildings beyond bbox; absence of OSM polygon is not proof of bare ground',
        'limitation':'30 m DSM includes unlabelled roofs and vegetation; clean DSM cells and pre-earthquake ground are not verified.'}
(out/'audit.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
fig,ax=plt.subplots(figsize=(8,7));ax.imshow(dst,extent=(array_bounds(h,w,trans)[0],array_bounds(h,w,trans)[2],array_bounds(h,w,trans)[1],array_bounds(h,w,trans)[3]),cmap='terrain')
gpd.GeoSeries([scene],crs=32750).boundary.plot(ax=ax,color='black');ax.set_title('Copernicus DSM, not ground; elevation colour');ax.ticklabel_format(useOffset=False,style='plain');fig.tight_layout();fig.savefig(out/'dsm_overview.png',dpi=150);plt.close(fig)
print(json.dumps(report,ensure_ascii=False,indent=2))
