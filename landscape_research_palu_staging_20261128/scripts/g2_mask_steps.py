"""Centre-grid exclusion counts with full uncut G1 footprints; exploratory."""
from pathlib import Path
import argparse,json,sys,zipfile
import numpy as np,geopandas as gpd,rasterio
from rasterio.features import rasterize
from shapely.geometry import box
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);args=ap.parse_args();args.output.mkdir(parents=True,exist_ok=False)
    z=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(z) as f:names=f.namelist()
    land=gpd.read_file('/vsizip/'+z.as_posix()+'/'+next(n for n in names if n.endswith('_natural_land_use_a.shp'))).to_crs(32750)
    building=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
    base=ROOT/'output/palu_terrain_sources_20261117'
    with rasterio.open(base/'gedtm30_window.tif') as dem,rasterio.open(base/'std_window.tif') as sd,rasterio.open(base/'mask_window.tif') as water:
        shape=dem.shape;trans=dem.transform
        def cells(geom):
            if len(geom)==0:return np.zeros(shape,bool)
            return rasterize(((g,1) for g in gpd.GeoSeries(geom,crs=32750).to_crs(4326)),out_shape=shape,transform=trans,all_touched=False).astype(bool)
        domain=cells([box(816600,9900600,818400,9902400)])
        occupied=cells(list(building.geometry.buffer(10)))
        info=land['info'].fillna('').astype(str);forest=cells(list(land[info.eq('31-Forests')].geometry));agri=cells(list(land[info.eq('24-Heterogeneous agricultural areas')].geometry));grass=cells(list(land[info.eq('321-Natural grassland')].geometry));wet=cells(list(land[info.eq('41-Inland wetlands')].geometry));unknown=cells(list(land[~info.isin(['31-Forests','24-Heterogeneous agricultural areas','321-Natural grassland','41-Inland wetlands'])].geometry))
        w=water.read(1,masked=True);h=dem.read(1,masked=True);sigma=sd.read(1,masked=True)
        steps=[];current=domain.copy()
        def remove(name,mask):
            nonlocal current
            before=int(current.sum());current &= ~mask;steps.append({'name':name,'before':before,'excluded':before-int(current.sum()),'after':int(current.sum())})
        remove('OSM buildings + 10m',occupied);remove('GEDTM water class 2 or unknown',np.ma.getmaskarray(w)|(w.data==2));remove('EMSR forest 31-Forests',forest)
        remove('missing GEDTM or sigma',np.ma.getmaskarray(h)|np.ma.getmaskarray(sigma));remove('EMSR agricultural',agri);remove('EMSR grassland',grass);remove('EMSR wetland',wet);remove('EMSR unknown',unknown)
        result={'status':'PARTIAL - candidate open, not proved treeless','domain_pixels':int(domain.sum()),'steps':steps,'result_candidate_pixels':int(current.sum()),'prior_645':'full G1 building geometries','prior_646':'clipped batch building polygons; one pixel differs because 10m buffer beyond scene boundary was lost','definitions':'C3+B pixel centre; full G1 polygons buffered 10m, water class2 or nodata, EMSR 31-Forests, no height or sigma; separate exclusions agriculture/grass/wetland/unknown; OSM forest count=0 does not prove treeless','sigma_no_data':'excluded, not zero'}
    (args.output/'summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
