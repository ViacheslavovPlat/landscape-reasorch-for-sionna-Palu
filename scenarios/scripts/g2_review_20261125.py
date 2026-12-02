from pathlib import Path
import json, zipfile, math, hashlib
import numpy as np, geopandas as gpd, rasterio
from shapely.geometry import Point, box
from scipy.stats import binomtest
R=Path(__file__).resolve().parents[1]; out=R/'output/palu_g2_review_20261125'; out.mkdir(exist_ok=False)
records=json.loads((R/'output/palu_g2_water167_20261125/pixels.json').read_text(encoding='utf8'))
d=np.array([x['distance_to_clipped_osm_water_line_m'] for x in records]); bins={'0_to_30':int((d<=30).sum()),'30_to_100':int(((d>30)&(d<=100)).sum()),'100_to_500':int(((d>100)&(d<=500)).sum()),'over_500':int((d>500).sum())}
with rasterio.open(R/'output/palu_terrain_sources_20261117/gedtm30_window.tif') as src:
    window=gpd.GeoSeries([box(*src.bounds)],crs=src.crs).to_crs(32750).iloc[0]
    for p in records:
        pt=Point(p['utm_x_m'],p['utm_y_m']); p['window_edge_distance_m']=pt.distance(window.boundary); p['ring_complete_300m']=window.covers(pt.buffer(300,quad_segs=64)); p['ring_complete_meaning']='geometric window only; excludes class 2 and nodata'
    a=src.read(1,masked=True).astype(float).filled(np.nan)*src.scales[0]+src.offsets[0]; dy=src.res[1]*110574;dx=src.res[0]*111320
    gy,gx=np.gradient(a,dy,dx);sl=np.degrees(np.arctan(np.hypot(gx,gy))); finite=sl[np.isfinite(sl)]
    slope={'method':'same np.gradient and degree-to-metre constants as block code','dx_m':dx,'dy_m':dy,'real_window_pixel_p50_deg':float(np.median(finite)),'real_window_pixel_p90_deg':float(np.quantile(finite,.9)),'real_window_pixel_max_deg':float(finite.max()),'synthetic':[],'real_known_slope':'NOT RUN: no independently measured reference slope supplied'}
    rows,cols=np.indices((20,20))
    for angle in (0,5,15,30):
        plane=cols*dx*np.tan(np.radians(angle)); sy,sx=np.gradient(plane,dy,dx); est=np.degrees(np.arctan(np.hypot(sx,sy))); slope['synthetic'].append({'input_degrees':angle,'median_degrees':float(np.median(est)),'max_abs_error_deg':float(np.max(abs(est-angle)))})
archive=R/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
with zipfile.ZipFile(archive) as z: layers=[n for n in z.namelist() if n.endswith('_natural_land_use_a.shp')]
land=[]
for name in layers:
    frame=gpd.read_file('/vsizip/'+archive.as_posix()+'/'+name)
    land.append({'layer':name,'records':len(frame),'fields':list(frame.columns),'info_values':{str(k):int(v) for k,v in frame['info'].fillna('<NULL>').value_counts(dropna=False).items()} if 'info' in frame else None})
summary={'status':'PARTIAL; internal only','distance_ranges_m':bins,'n':len(records),'ring_complete_geometric':sum(p['ring_complete_300m'] for p in records),'ring_incomplete_geometric':sum(not p['ring_complete_300m'] for p in records),'ring_completeness_caveat':'300m outer circle inside local raster window only; data availability and land status are distinct','slope':slope,'natural_land_use_all_package':land,'one_sided_binomial_test_05':float(binomtest(51,123,.5,alternative='greater').pvalue),'one_sided_binomial_test_06_exploratory':float(binomtest(51,123,.6,alternative='greater').pvalue)}
(out/'details.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf8');(out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(summary,ensure_ascii=False,indent=2))
