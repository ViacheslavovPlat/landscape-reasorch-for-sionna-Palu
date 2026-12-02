"""Centre-sampled building rings and coastline disagreement; diagnostic only."""
from pathlib import Path
from datetime import datetime, timezone
import argparse,hashlib,json,sys,zipfile
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.transform import xy
from shapely.geometry import box
from shapely.ops import unary_union
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features


def describe(v):
    if not v:return {'n':0,'median_m':None,'p10_m':None,'p90_m':None}
    return {'n':len(v),'median_m':float(np.median(v)),'p10_m':float(np.quantile(v,.1)),'p90_m':float(np.quantile(v,.9))}


def components(items):
    lookup={(r['row'],r['col']):r for r in items};seen=set();result=[]
    for cell in lookup:
        if cell in seen:continue
        stack=[cell];seen.add(cell);group=[]
        while stack:
            cur=stack.pop();group.append(lookup[cur])
            for dr in (-1,0,1):
                for dc in (-1,0,1):
                    other=(cur[0]+dr,cur[1]+dc)
                    if other in lookup and other not in seen:seen.add(other);stack.append(other)
        result.append({'n':len(group),'bbox_utm_m':[min(r['utm_x_m'] for r in group),min(r['utm_y_m'] for r in group),max(r['utm_x_m'] for r in group),max(r['utm_y_m'] for r in group)],'mask_water_coast_land':sum(r['mask_class']==2 and r['coast_side_hypothesis']=='land' for r in group),'mask_land_coast_water':sum(r['mask_class']!=2 and r['coast_side_hypothesis']=='water' for r in group)})
    return sorted(result,key=lambda g:-g['n'])


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();out=args.output;out.mkdir(parents=True,exist_ok=False)
    base=ROOT/'output/palu_terrain_sources_20261117';osm=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet'
    bld=read_features(osm,'2018-09-27T23:59:59Z');square=box(817000,9901000,818000,9902000)
    own=bld[bld.geometry.map(square.covers)].copy();other_union=bld.geometry.union_all()
    with rasterio.open(base/'gedtm30_window.tif') as src:
        raw=src.read(1,masked=True).astype(float).filled(np.nan);values=raw*src.scales[0]+src.offsets[0]
        rr,cc=np.where(np.isfinite(values));lon,lat=xy(src.transform,rr,cc)
        points=gpd.GeoDataFrame({'height_m':values[rr,cc],'raster_row':rr,'raster_col':cc},geometry=gpd.points_from_xy(lon,lat),crs=src.crs).to_crs(32750)
        source={'filename':src.name,'scale':src.scales[0],'offset':src.offsets[0],'resolution_deg':src.res}
    point_idx=points.sindex;records=[]
    # Square quadrants fixed for reproducible spatial reporting, not an urban-block dataset.
    for row in own.itertuples():
        shape=row.geometry;ring=shape.buffer(10).difference(other_union)
        inner_ids=point_idx.query(shape,predicate='intersects');ring_ids=point_idx.query(ring,predicate='intersects')
        inside=points.iloc[inner_ids].height_m.to_numpy();around=points.iloc[ring_ids].height_m.to_numpy()
        delta=float(np.median(inside)-np.median(around)) if len(inside) and len(around) else None
        c=shape.centroid;quadrant=('N' if c.y>=9901500 else 'S')+('E' if c.x>=817500 else 'W')
        records.append({'osm_type':row.element,'osm_id':int(row.id),'quadrant':quadrant,'inner_centres':len(inside),'ring_centres':len(around),'delta_m':delta})
    summary={'fully_inside_C3_buildings':len(own),'partially_inside_or_boundary_excluded':int(bld.geometry.intersects(square).sum()-len(own)),
             'ring_width_m_assumption':10,'point_selection':'centres intersect footprint / centre intersects 10 m ring excluding all OSM building footprints','building_ids_not_independent':'multiple buildings may share one coarse raster pixel',
             'no_inside_centres':sum(r['inner_centres']==0 for r in records),'no_ring_centres':sum(r['ring_centres']==0 for r in records),
             'both_available':sum(r['delta_m'] is not None for r in records),
             'quadrants':{q:describe([r['delta_m'] for r in records if r['quadrant']==q and r['delta_m'] is not None]) for q in ('NW','NE','SW','SE')},
             'terrain_source':source,'osm_sha256':hashlib.sha256(osm.read_bytes()).hexdigest(),'warning':'This is not validated ground error, building height, or evidence of a systematic building artefact.'}
    items=json.loads((ROOT/'output/palu_g2_water_20261118/disagree_pixels.json').read_text(encoding='utf-8'));groups=components(items)
    distances=[r['distance_coast_m'] for r in items]
    coast_stats={'pixel_count':len(items),'component_sizes':[g['n'] for g in groups],'components':groups,
          'distance_quantiles_m':{str(q):float(np.quantile(distances,q)) for q in (0,.5,.9,1)},
          'status':'NOT RUN: no independent coastline or approved accuracy tolerance; clustered disagreement alone cannot identify erroneous layer',
          'connectivity':'8 adjacent raster centres; not independent observations'}
    gpd.GeoDataFrame(items,geometry=gpd.points_from_xy([r['utm_x_m'] for r in items],[r['utm_y_m'] for r in items]),crs=32750).to_crs(4326).to_file(out/'coast_disagreements.geojson',driver='GeoJSON')
    zipfile_path=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(zipfile_path) as z:names=z.namelist()
    hydro=gpd.read_file('/vsizip/'+zipfile_path.as_posix()+'/'+next(n for n in names if n.endswith('_hydrography_l.shp'))).to_crs(32750)
    fig,ax=plt.subplots(figsize=(9,8));hydro[hydro.obj_type.eq('BA010-Coastline')].plot(ax=ax,color='blue',linewidth=1,label='Copernicus coastline')
    for val,col,lab in [(True,'#c82e34','GEDTM water / assumed land'),(False,'#e69f00','GEDTM land / assumed water')]:
        group=[r for r in items if (r['mask_class']==2)==val]
        if group:ax.scatter([r['utm_x_m'] for r in group],[r['utm_y_m'] for r in group],s=8,c=col,label=lab)
    gpd.GeoSeries([box(816600,9900600,818400,9902400)],crs=32750).boundary.plot(ax=ax,color='black');gpd.GeoSeries([square],crs=32750).boundary.plot(ax=ax,color='green')
    ax.set_xlim(816500,818500);ax.set_ylim(9900500,9902500);ax.set_xlabel('Easting (m)');ax.set_ylabel('Northing (m)');ax.ticklabel_format(style='plain',useOffset=False);ax.set_title('Coast disagreement; side assignment HYPOTHESIS');ax.legend(fontsize=8);fig.tight_layout();fig.savefig(out/'coast_disagreement.png',dpi=160);plt.close(fig)
    for name,obj in [('ring_summary.json',summary),('ring_buildings.json',records),('coast_summary.json',coast_stats)]:
        (out/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'ring':summary,'coast':{'n':len(items),'component_sizes':coast_stats['component_sizes'][:10]},'output':str(out)},ensure_ascii=False,indent=2))

if __name__=='__main__':main()
