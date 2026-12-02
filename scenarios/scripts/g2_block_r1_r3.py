"""G2 R1/R3 exploratory block test using complete G1 building footprints."""
from pathlib import Path
import argparse,json,sys,hashlib
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.transform import xy
from shapely.geometry import box
from scipy.stats import binomtest
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    path=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet';buildings=read_features(path,'2018-09-27T23:59:59Z');idx=buildings.sindex
    base=ROOT/'output/palu_terrain_sources_20261117';scene=box(816600,9900600,818400,9902400)
    records=[];excluded={'outside_scene':0,'invalid_ring_or_interior':0,'partial_scene_block':0}
    with rasterio.open(base/'gedtm30_window.tif') as src,rasterio.open(base/'mask_window.tif') as mask:
        if src.transform!=mask.transform:raise ValueError('mask grid mismatch')
        h=src.read(1,masked=True).astype(float).filled(np.nan)*src.scales[0]+src.offsets[0];w=mask.read(1,masked=True)
        dy=src.res[1]*110574;dx=src.res[0]*111320;gy,gx=np.gradient(h,dy,dx);slope=np.degrees(np.arctan(np.hypot(gx,gy)))
        lon,lat=xy(src.transform,*np.indices(h.shape));points=gpd.GeoSeries(gpd.points_from_xy(np.array(lon).ravel(),np.array(lat).ravel()),crs=4326).to_crs(32750)
        in_scene=np.array(points.map(scene.covers)).reshape(h.shape);valid=in_scene & np.isfinite(h) & ~np.ma.getmaskarray(w) & (w.data!=2)
        for row in range(2,h.shape[0]-6,5):
            for col in range(2,h.shape[1]-6,5):
                inner=(slice(row,row+5),slice(col,col+5));outer=(slice(row-2,row+7),slice(col-2,col+7))
                if not in_scene[inner].any():excluded['outside_scene']+=1;continue
                if not in_scene[inner].all():excluded['partial_scene_block']+=1;continue
                bbox=rasterio.windows.bounds(rasterio.windows.Window(col,row,5,5),src.transform)
                poly=gpd.GeoSeries([box(*bbox)],crs=4326).to_crs(32750).iloc[0];ids=idx.query(poly,predicate='intersects')
                subset=buildings.iloc[ids];union=subset.geometry.union_all() if len(ids) else None
                fraction=union.intersection(poly).area/poly.area if union is not None else 0.0
                ring=valid[outer].copy();ring[2:7,2:7]=False;x=h[inner][valid[inner]];y=h[outer][ring]
                if len(x)==0 or len(y)==0:excluded['invalid_ring_or_interior']+=1;continue
                v=float(np.nanmedian(slope[inner]));sk='0-5' if v<5 else '5-15' if v<=15 else '>15';group='zero' if fraction==0 else '0-10%' if fraction<=.1 else '>10%';c=poly.centroid
                records.append({'row':row,'col':col,'building_fraction':fraction,'building_class':group,'slope_median_deg':v,'slope_class':sk,'height_delta_m':float(np.median(x)-np.median(y)),'x_utm_m':c.x,'y_utm_m':c.y,'spatial_500m':[int((c.x-816600)//500),int((c.y-9900600)//500)]})
    chosen=[r for r in records if r['building_class']=='>10%'];positive=sum(r['height_delta_m']>0 for r in chosen);negative=sum(r['height_delta_m']<0 for r in chosen);zero=len(chosen)-positive-negative
    # Zero differences have no direction and are excluded from binomial trials.
    n=len(chosen);test=binomtest(positive,n,.5,alternative='greater') if n else None;ci=binomtest(positive,n).proportion_ci(confidence_level=.95,method='exact') if n else None
    groups={}
    for b in ['zero','0-10%','>10%']:
        for sl in ['0-5','5-15','>15']:
            subset=[r for r in records if r['building_class']==b and r['slope_class']==sl];groups[b+' / '+sl]={'n':len(subset),'positive':sum(x['height_delta_m']>0 for x in subset),'zero':sum(x['height_delta_m']==0 for x in subset),'negative':sum(x['height_delta_m']<0 for x in subset)}
    spatial=sorted(set(tuple(r['spatial_500m']) for r in chosen));result={'status':'PARTIAL - spatial dependence and small 500m-group count; no PASS','G1_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
      'method':'5x5 grid (~139m); ring 2 cells (~55m); GEDTM class2 excluded; full G1 footprint union clipped only for area; per-block slope median from approximate metric gradient; centres in scene; quadrants not cadastral blocks',
      'assumptions':'zero differences included in total eligible blocks as not positive, per R1; independent Bernoulli assumption violated by spatial autocorrelation',
      'groups':groups,'eligible_blocks':len(chosen),'positive':positive,'negative':negative,'zero':zero,'positive_fraction_all_eligible':positive/n if n else None,'positive_fraction_nonzero_diagnostic':positive/(positive+negative) if positive+negative else None,
      'binomial_one_sided_p':float(test.pvalue) if test else None,'exact_binomial_95_ci':[float(ci.low),float(ci.high)] if ci else None,'ci_warning':'optimistic: treats spatially dependent blocks as independent',
      'spatial_500m_cells':len(spatial),'spatial_500m_indices':spatial,'spatial_cell_warning':'500m groups are not demonstrated independent; <20 means no robust conclusion',
      'excluded':excluded,'accepted_thresholds':{'occupancy_gt':.1,'positive_fraction_ge':.6,'alpha':.05},'building_contours':'full G1, not clipped B batch','n_records':len(records)}
    (args.output/'blocks.json').write_text(json.dumps(records,indent=2),encoding='utf-8');(args.output/'summary.json').write_text(json.dumps(result,indent=2),encoding='utf-8');print(json.dumps(result,indent=2))
if __name__=='__main__':main()
