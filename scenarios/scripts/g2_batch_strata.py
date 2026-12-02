"""Exploratory G2 DSM versus GEDTM, conservative strata; not a terrain product."""
from pathlib import Path
import argparse,json,zipfile,sys,hashlib
import numpy as np
import geopandas as gpd
import rasterio
from rasterio.warp import reproject,Resampling
from rasterio.features import rasterize,geometry_mask
from shapely.geometry import box
from shapely import from_wkb
import pyarrow.parquet as pq
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from shapely import from_wkb
import pyarrow.parquet as pq
BATCH=ROOT/'output/palu_g2_batch_20261123T120103490038Z_64ddc8a3'
def batch_polygons(name):
    table=pq.read_table(BATCH/(name+'_extraction.parquet'));geoms=[from_wkb(x) for x in table['geom'].to_pylist()]
    if any(g is None or g.is_empty or not g.is_valid or g.geom_type not in ('Polygon','MultiPolygon') for g in geoms):raise ValueError('Invalid batch polygons; stop')
    return gpd.GeoDataFrame(geometry=geoms,crs=4326).to_crs(32750)

def metrics(values):
    v=np.asarray(values,dtype=float);v=v[np.isfinite(v)]
    if len(v)==0:return {'n':0}
    p10,q1,med,q3,p90=np.quantile(v,[.1,.25,.5,.75,.9])
    return {'n':len(v),'median_signed_m':med,'iqr_m':q3-q1,'p10_signed_m':p10,'p90_signed_m':p90,'median_abs_m':float(np.median(abs(v))),'p90_abs_m':float(np.quantile(abs(v),.9))}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);ap.add_argument('--building-buffer-m',type=float,default=10);args=ap.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=False)
    if args.building_buffer_m<0:raise ValueError('negative buffer')
    data=ROOT/'output/palu_terrain_sources_20261117';dsm=ROOT/'output/palu_C3_G2_20261117/source_dsm.tif';archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    wood=BATCH/'forest_extraction.parquet'
    with zipfile.ZipFile(archive) as z:names=z.namelist()
    layer=gpd.read_file('/vsizip/'+archive.as_posix()+'/'+next(n for n in names if n.endswith('_natural_land_use_a.shp'))).to_crs(32750)
    buildings=batch_polygons('buildings')
    table=pq.read_table(wood);forest=[]
    for item in table.to_pylist():
        t=dict(item['tags']);geom=from_wkb(item['geom'])
        if not geom.is_valid:raise ValueError('wood schema/geometry invalid')
        if t.get('natural')=='wood' or t.get('landuse')=='forest':forest.append(geom)
    forest_g=gpd.GeoSeries(forest,crs=4326).to_crs(32750)
    info=layer['info'].fillna('').astype(str)
    categories={'forest':list(layer[info.eq('31-Forests')].geometry)+list(forest_g),
       'agricultural':list(layer[info.eq('24-Heterogeneous agricultural areas')].geometry),
       'grassland':list(layer[info.eq('321-Natural grassland')].geometry),
       'wetland':list(layer[info.eq('41-Inland wetlands')].geometry),
       'unknown':list(layer[~info.isin(['31-Forests','24-Heterogeneous agricultural areas','321-Natural grassland','41-Inland wetlands'])].geometry)}
    with rasterio.open(data/'gedtm30_window.tif') as h,rasterio.open(data/'std_window.tif') as sd,rasterio.open(data/'mask_window.tif') as mask,rasterio.open(dsm) as src:
        if h.transform!=sd.transform or h.transform!=mask.transform:raise ValueError('inconsistent grids')
        height=h.read(1,masked=True).astype(float).filled(np.nan)*h.scales[0]+h.offsets[0]
        sig=sd.read(1,masked=True).astype(float).filled(np.nan)*sd.scales[0]+sd.offsets[0];water=mask.read(1,masked=True)
        surface=np.full(h.shape,np.nan,dtype='float32');reproject(rasterio.band(src,1),surface,src_transform=src.transform,src_crs=src.crs,dst_transform=h.transform,dst_crs=h.crs,dst_nodata=np.nan,resampling=Resampling.bilinear)
        def select(geometries):
            if not geometries:return np.zeros(h.shape,bool)
            w=gpd.GeoSeries(geometries,crs=32750).to_crs(h.crs)
            return rasterize(((geom,1) for geom in w),out_shape=h.shape,transform=h.transform,all_touched=False).astype(bool)
        ext=select([box(816600,9900600,818400,9902400)]);c3=select([box(817000,9901000,818000,9902000)])
        cls={k:select(v) for k,v in categories.items()}
        occupied=select(list(buildings.geometry.buffer(args.building_buffer_m)))
        clean=ext & ~occupied & ~cls['forest'] & ~cls['agricultural'] & ~cls['grassland'] & ~cls['wetland'] & ~cls['unknown'] & (water.data!=2) & ~np.ma.getmaskarray(water)
        # No tree inventory is available: selected pixels are candidates, not proven treeless.
        valid=np.isfinite(height)&np.isfinite(surface)&np.isfinite(sig)
        deg_x=h.res[0]*111320;deg_y=h.res[1]*110574
        gy,gx=np.gradient(height,deg_y,deg_x);slope=np.degrees(np.arctan(np.hypot(gx,gy)))
        diff=surface-height
        bins={'0-5':(slope>=0)&(slope<5),'5-15':(slope>=5)&(slope<=15),'>15':slope>15}
        result={'status':'NOT RUN: absence of tree/vegetation cannot be established from source masks; values exploratory',
          'assumptions':{'building_buffer_m':args.building_buffer_m,'slope_spacing_m':'degree step approximated with 111320/110574 m per degree; exploratory only','resampling':'DSM bilinear onto GEDTM grid','domain':'centre-in-pixel; EPSG:4326 grid retained','difference':'DSM minus GEDTM','forest_source':'OSM v2 batch 2018-09-27 + EMSR 31-Forests','limitations':'OSM wood absent does not establish absence of trees; unknown EMSR excluded; no local vegetation ground truth'},
          'counts':{'scene_pixels':int(ext.sum()),'C3_pixels':int(c3.sum()),'wood_osm_objects':len(forest),'building_buffer_pixels':int((occupied&ext).sum()),'forest_pixels':int((cls['forest']&ext).sum()),'agricultural_pixels':int((cls['agricultural']&ext).sum()),'grassland_pixels':int((cls['grassland']&ext).sum()),'wetland_pixels':int((cls['wetland']&ext).sum()),'unknown_pixels':int((cls['unknown']&ext).sum()),'open_candidates':int(clean.sum()),'open_valid':int((clean&valid).sum()),'open_invalid':int((clean&~valid).sum())},
          'overall':metrics(diff[clean&valid]),'slopes':{name:metrics(diff[clean&valid&bin]) for name,bin in bins.items()},
          'other_strata':{name:metrics(diff[ext&v&valid&(water.data!=2)]) for name,v in cls.items()}}
    (out/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
