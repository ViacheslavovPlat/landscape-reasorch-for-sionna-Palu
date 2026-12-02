"""G2 water-first audit; raster grids unchanged, point positions transformed for distances."""
from pathlib import Path
from datetime import datetime, timezone
import argparse, json, zipfile, sys, hashlib
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import geometry_mask
from shapely.geometry import box
from shapely.ops import split

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

def stats(values):
    v=np.asarray(values,dtype=float);v=v[np.isfinite(v)]
    return {'n':len(v),'min_m':float(v.min()),'p10_m':float(np.quantile(v,.1)),
            'median_m':float(np.median(v)),'p90_m':float(np.quantile(v,.9)),
            'max_m':float(v.max()),'fraction_abs_le_5_m':float((np.abs(v)<=5).mean())} if len(v) else {'n':0}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);args=ap.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=False)
    base=ROOT/'output/palu_terrain_sources_20261117';archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(archive) as z:names=z.namelist()
    def read(s):return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+next(n for n in names if n.endswith(s))).to_crs(32750)
    aoi=read('_area_of_interest_a.shp').geometry.union_all();hyd=read('_hydrography_l.shp');coast=hyd[hyd.obj_type.eq('BA010-Coastline')].geometry.union_all()
    seed=max(split(box(816000,9902000,817000,9903000),coast).geoms,key=lambda x:x.centroid.y).representative_point()
    pieces=list(split(aoi,coast).geoms)
    if len(pieces)!=2:raise ValueError('Ambiguous coast split')
    water=next(x for x in pieces if x.covers(seed))
    buildings=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
    footprint=buildings.geometry.union_all();domain=box(816600,9900600,818400,9902400)
    with rasterio.open(base/'gedtm30_window.tif') as height,rasterio.open(base/'std_window.tif') as sd,rasterio.open(base/'mask_window.tif') as cls:
        if not (height.transform==sd.transform==cls.transform and height.shape==sd.shape==cls.shape):raise ValueError('Layer grids differ')
        hv=height.read(1,masked=True).astype(float).filled(np.nan)*height.scales[0]+height.offsets[0]
        sv=sd.read(1,masked=True).astype(float).filled(np.nan)*sd.scales[0]+sd.offsets[0]
        kv=cls.read(1,masked=True);geom=gpd.GeoSeries([domain],crs=32750).to_crs(height.crs).iloc[0]
        inside=geometry_mask([geom],out_shape=height.shape,transform=height.transform,invert=True)
        rr,cc=np.where(inside);xx,yy=rasterio.transform.xy(height.transform,rr,cc)
        geo=gpd.GeoSeries(gpd.points_from_xy(xx,yy),crs=height.crs).to_crs(32750)
        records=[]
        for row,col,lon,lat,point in zip(rr,cc,xx,yy,geo):
            h=hv[row,col];sigma=sv[row,col];k=int(kv[row,col]) if not np.ma.getmaskarray(kv)[row,col] else None
            assumed_water=water.covers(point);dist=float(point.distance(coast));d_build=float(point.distance(footprint))
            # Cell intersection is separate from the centre-based class selection.
            cell=box(*rasterio.windows.bounds(rasterio.windows.Window(int(col),int(row),1,1),height.transform))
            cell_utm=gpd.GeoSeries([cell],crs=height.crs).to_crs(32750).iloc[0]
            records.append({'row':int(row),'col':int(col),'lon':lon,'lat':lat,'utm_x_m':point.x,'utm_y_m':point.y,
              'mask_class':k,'height_m':float(h) if np.isfinite(h) else None,'sigma_m':float(sigma) if np.isfinite(sigma) else None,
              'coast_side_hypothesis':'water' if assumed_water else 'land','distance_coast_m':dist,
              'distance_to_osm_footprint_m':d_build,'centre_in_building':bool(footprint.covers(point)),
              'cell_touches_building':bool(footprint.intersects(cell_utm)),
              'disagrees':(k==2)!=assumed_water,'local_window_edge':row in (0,height.height-1) or col in (0,height.width-1)})
    disagreement=[r for r in records if r['disagrees']];missing=[r for r in records if r['sigma_m'] is None]
    dry=[r for r in missing if r['coast_side_hypothesis']=='land']
    summary={'pixels':len(records),'disagreements':len(disagreement),'sigma_missing':len(missing),
      'sigma_missing_by_mask':{str(k):sum(r['mask_class']==k for r in missing) for k in (0,1,2)},
      'sigma_missing_by_coast_side':{x:sum(r['coast_side_hypothesis']==x for r in missing) for x in ('water','land')},
      'sigma_missing_local_window_edge':sum(r['local_window_edge'] for r in missing),
      'height_by_mask':{str(k):stats([r['height_m'] for r in records if r['mask_class']==k and r['height_m'] is not None]) for k in (0,1,2)},
      'height_by_coast_side':{x:stats([r['height_m'] for r in records if r['coast_side_hypothesis']==x and r['height_m'] is not None]) for x in ('land','water')},
      'interpretation':'HYPOTHESIS: abs(height)<=5 m is a diagnostic interval, not a sea-level datum accuracy or validation criterion. GEDTM water predictions may be masked/filled; height alone cannot establish a coastline.',
      'tile_boundary':'NOT CHECKED: global COG internal tiling is storage layout, no authoritative GEDTM processing-tile boundary data supplied',
      'sources':{'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'gedtm_metadata':str(base/'layer_metadata_20261118.json'),'coast':'EMSR317 original 07 v3 hydrography_l BA010-Coastline','building_source':'OSM G1 features.parquet, full selected objects only'}}
    for name,obj in [('summary.json',summary),('disagree_pixels.json',disagreement),('missing_sigma_pixels.json',missing),('missing_land_pixels.json',dry)]:
        (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
