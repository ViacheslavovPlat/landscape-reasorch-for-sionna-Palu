"""GEDTM added-water centre test: OSM-line distance, land-ring heights, JRC occurrence."""
from pathlib import Path
import argparse,json
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.transform import xy
from shapely import from_wkb
from shapely.geometry import Point
import pyarrow.parquet as pq
ROOT=Path(__file__).resolve().parents[1]
def summary(a):
    if not len(a):return {'n':0}
    a=np.asarray(a,dtype=float);return {'n':len(a),'min':float(a.min()),'p10':float(np.quantile(a,.1)),'median':float(np.median(a)),'p90':float(np.quantile(a,.9)),'max':float(a.max())}
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);args=ap.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    source=ROOT/'output/palu_g2_water_20261118/disagree_pixels.json';items=json.loads(source.read_text(encoding='utf-8'))
    added=[r for r in items if r['mask_class']==2 and r['coast_side_hypothesis']=='land'];assert len(added)==167
    tb=pq.read_table(ROOT/'output/palu_g2_batch_20261123T120103490038Z_64ddc8a3/water_lines_extraction.parquet');line=gpd.GeoSeries([from_wkb(x) for x in tb['geom'].to_pylist()],crs=4326).to_crs(32750).union_all()
    base=ROOT/'output/palu_terrain_sources_20261117'
    with rasterio.open(base/'gedtm30_window.tif') as h,rasterio.open(base/'mask_window.tif') as w,rasterio.open(ROOT/'output/palu_g2_stage_A_20261123/jrc_occurrence_window.tif') as j:
        hv=h.read(1,masked=True).astype(float).filled(np.nan)*h.scales[0]+h.offsets[0];wm=w.read(1,masked=True)
        rr,cc=np.where(np.isfinite(hv)&~np.ma.getmaskarray(wm)&(wm.data!=2));lon,lat=xy(h.transform,rr,cc)
        pts=gpd.GeoSeries(gpd.points_from_xy(lon,lat),crs=4326).to_crs(32750);coords=np.array([(p.x,p.y) for p in pts]);heights=hv[rr,cc]
        records=[]
        for r in added:
            dx=coords[:,0]-r['utm_x_m'];dy=coords[:,1]-r['utm_y_m'];distance=np.hypot(dx,dy);ring=heights[(distance>=200)&(distance<=300)]
            jv=list(j.sample([(r['lon'],r['lat'])],masked=True))[0][0];jvalue=None if np.ma.is_masked(jv) or int(jv)==255 else int(jv)
            records.append({'row':r['row'],'col':r['col'],'utm_x_m':r['utm_x_m'],'utm_y_m':r['utm_y_m'],'height_m':r['height_m'],'ring_land_pixels_n':len(ring),'ring_median_m':float(np.median(ring)) if len(ring) else None,'height_minus_ring_m':float(r['height_m']-np.median(ring)) if len(ring) and r['height_m'] is not None else None,'distance_to_clipped_osm_water_line_m':float(Point(r['utm_x_m'],r['utm_y_m']).distance(line)),'jrc_occurrence_percent':jvalue})
    delta=[r['height_minus_ring_m'] for r in records if r['height_minus_ring_m'] is not None];jvals=[r['jrc_occurrence_percent'] for r in records if r['jrc_occurrence_percent'] is not None];dist=[r['distance_to_clipped_osm_water_line_m'] for r in records]
    result={'status':'PARTIAL: cannot validate water independently, no accepted shoreline tolerance','primary_n':len(records),'osm_line_distance_m':summary(dist),'height_minus_land_ring_m':summary(delta),'jrc_occurrence_percent':summary(jvals),'jrc_unavailable_n':len(records)-len(jvals),'jrc_mixed_1_to_99_n':sum(1<=x<=99 for x in jvals),'jrc_0_n':sum(x==0 for x in jvals),'jrc_100_n':sum(x==100 for x in jvals),
       'ring_definition':'200–300m between pixel centres, GEDTM finite and class !=2, any location within downloaded window; ring may be incomplete at window boundary; not independently verified land',
       'mixed_definition':'JRC occurrence 1..99 percent over 1984–2021; temporal water variability, not proof of sub-pixel mixture',
       'jrc_note':'JRC GSW used in GEDTM v1.1; not independent; v1.4 deprecated and may have known occurrence issues; no 2018 date assertion','osm_line_note':'line has no width; zero water polygons does not show water absence'}
    (args.output/'pixels.json').write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8');(args.output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
