"""G2 exploratory land-use and DSM comparisons; no scene or accepted raster export."""
from pathlib import Path
import argparse,json,sys,zipfile
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject
from shapely.geometry import box
from shapely.ops import split
from pyproj import Transformer
from shapely import points, covers

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--building-buffer-m',type=float,default=5);args=parser.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=False)
    if args.building_buffer_m<0:raise ValueError('negative building buffer')
    base=ROOT/'output/palu_terrain_sources_20261117';z=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(z) as f:names=f.namelist()
    def layer(s):return gpd.read_file('/vsizip/'+z.as_posix()+'/'+next(n for n in names if n.endswith(s))).to_crs(32750)
    area=layer('_area_of_interest_a.shp').geometry.union_all();hyd=layer('_hydrography_l.shp');coast=hyd[hyd.obj_type.eq('BA010-Coastline')].geometry.union_all()
    seed=max(split(box(816000,9902000,817000,9903000),coast).geoms,key=lambda x:x.centroid.y).representative_point();water=next(x for x in split(area,coast).geoms if x.covers(seed))
    lu=layer('_natural_land_use_a.shp');building=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
    building_zone=building.geometry.buffer(args.building_buffer_m).union_all()
    def union(info):return lu[lu['info'].eq(info)].geometry.union_all()
    forest=union('31-Forests');agri=union('24-Heterogeneous agricultural areas');grass=union('321-Natural grassland')
    # Broad classes without detailed information stay uncertain, never automatically open.
    uncertain=lu[~lu['info'].isin(['31-Forests','24-Heterogeneous agricultural areas','321-Natural grassland'])].geometry.union_all()
    with rasterio.open(base/'gedtm30_window.tif') as h,rasterio.open(base/'std_window.tif') as sd,rasterio.open(ROOT/'output/palu_C3_G2_20261117/source_dsm.tif') as dsm:
        ground=h.read(1,masked=True).astype(float).filled(np.nan)*h.scales[0]+h.offsets[0]
        sigma=sd.read(1,masked=True).astype(float).filled(np.nan)*sd.scales[0]+sd.offsets[0]
        d=np.full(h.shape,np.nan,dtype='float32')
        reproject(rasterio.band(dsm,1),d,src_transform=dsm.transform,src_crs=dsm.crs,src_nodata=dsm.nodata,dst_transform=h.transform,dst_crs=h.crs,dst_nodata=np.nan,resampling=Resampling.bilinear)
        rr,cc=np.indices(h.shape);xx,yy=rasterio.transform.xy(h.transform,rr.ravel(),cc.ravel());xx=np.array(xx);yy=np.array(yy)
        X,Y=Transformer.from_crs(h.crs,32750,always_xy=True).transform(xx,yy);xy=points(X,Y);bbox=box(816600,9900600,818400,9902400)
        inside=covers(bbox,xy);wet=covers(water,xy);built=covers(building_zone,xy);forested=covers(forest,xy);farm=covers(agri,xy);grassy=covers(grass,xy);unknown=covers(uncertain,xy)
        valid=np.isfinite(ground.ravel())&np.isfinite(sigma.ravel())&np.isfinite(d.ravel())
        # Slope is a first-order approximation from the original GEDTM grid; latitude scaling accounted for.
        gy,gx=np.gradient(ground,abs(h.res[1])*110574,abs(h.res[0])*111320*np.cos(np.deg2rad(-.89)))
        slope=np.degrees(np.arctan(np.hypot(gx,gy))).ravel();diff=d.ravel()-ground.ravel()
    strata={'building':built,'forest':forested&~built,'unknown_landuse':unknown&~built&~forested,
            'agriculture':farm&~built&~forested&~unknown,'grassland':grassy&~built&~forested&~unknown&~farm}
    strata['open_unclassified']=~(built|forested|unknown|farm|grassy)
    output={'status':'NOT RUN — absence of mapped woods does not verify all forest-free pixels; unknown land cover remains','building_buffer_m_assumption':args.building_buffer_m,'wood_features_osm':0,'difference_definition':'DSM minus GEDTM30, metres','water_side':'HYPOTHESIS','counts':{},'diagnostic_distributions':{}}
    for name,mask in strata.items():
        selected=inside&~wet&mask;output['counts'][name]={'all':int(selected.sum()),'valid_height_and_sigma':int((selected&valid).sum())}
        for label,sl in [('0_5',(slope>=0)&(slope<5)),('5_15',(slope>=5)&(slope<15)),('over_15',slope>=15)]:
            v=diff[selected&valid&sl];output['diagnostic_distributions'][name+'_'+label]={'n':len(v),'p10':float(np.quantile(v,.1)) if len(v) else None,'median':float(np.median(v)) if len(v) else None,'p90':float(np.quantile(v,.9)) if len(v) else None,'iqr':float(np.quantile(v,.75)-np.quantile(v,.25)) if len(v) else None}
    (out/'land_audit.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(output,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
