"""Review-only union of GEDTM water and coastline-side water hypotheses."""
from pathlib import Path
import argparse, hashlib, json, sys, zipfile
import geopandas as gpd
import numpy as np
import rasterio
from rasterio.features import shapes
from shapely.geometry import box, shape
from shapely.ops import split
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from ohsome_v2 import read_features

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--output',type=Path,required=True);args=ap.parse_args();out=args.output;out.mkdir(parents=True,exist_ok=False)
    archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(archive) as f:names=f.namelist()
    def read(s):return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+next(n for n in names if n.endswith(s))).to_crs(32750)
    aoi=read('_area_of_interest_a.shp').geometry.union_all();hyd=read('_hydrography_l.shp');coast=hyd[hyd.obj_type.eq('BA010-Coastline')].geometry.union_all()
    c2=box(816000,9902000,817000,9903000);parts=list(split(c2,coast).geoms)
    if len(parts)!=2:raise ValueError('C2 coastline seed ambiguous')
    seed=max(parts,key=lambda p:p.centroid.y).representative_point();regions=list(split(aoi,coast).geoms)
    if len(regions)!=2:raise ValueError('AOI coastline topology ambiguous')
    coastwater=next(g for g in regions if g.covers(seed))
    records=json.loads((ROOT/'output/palu_g2_water_20261118/disagree_pixels.json').read_text(encoding='utf-8'))
    # The source water audit recorded only disagreements, so derive all centres directly.
    srcpath=ROOT/'output/palu_terrain_sources_20261117/mask_window.tif'
    scene=box(816600,9900600,818400,9902400);c3=box(817000,9901000,818000,9902000)
    if not aoi.covers(scene):raise ValueError('AOI does not contain extended scene')
    with rasterio.open(srcpath) as src:
        a=src.read(1,masked=True);valid=~np.ma.getmaskarray(a)
        if not np.all(valid):
            # Unknown cells cannot silently become land; handled by class 3 below.
            pass
        rows,cols=np.indices(a.shape);xs,ys=rasterio.transform.xy(src.transform,rows.ravel(),cols.ravel())
        pts=gpd.GeoSeries(gpd.points_from_xy(xs,ys),crs=src.crs).to_crs(32750)
        domain=np.asarray(pts.intersects(scene)).reshape(a.shape);inc3=np.asarray(pts.intersects(c3)).reshape(a.shape)
        coast=np.asarray(pts.map(coastwater.covers)).reshape(a.shape);gedtm=valid & (a.data==2)
        result=np.full(a.shape,255,dtype='uint8');result[domain & valid]=0
        result[domain & ~valid & ~coast]=3;result[domain & coast]=1;result[domain & valid & ~coast & gedtm]=2
        profile=src.profile.copy();profile.update(dtype='uint8',count=1,nodata=255,compress='deflate')
        with rasterio.open(out/'water_hypothesis.tif','w',**profile) as target:
            target.write(result,1);target.update_tags(status='HYPOTHESIS_NOT_VALIDATED',legend='0 land hypothesis, 1 coast water, 2 GEDTM added water, 3 unknown, 255 outside')
        polygons=[]
        for geom,value in shapes(result,mask=np.isin(result,[1,2,3]),transform=src.transform):
            polygons.append({'class_id':int(value),'geometry':shape(geom)})
        vec=gpd.GeoDataFrame(polygons,geometry='geometry',crs=src.crs).to_crs(32750)
        vec['geometry']=vec.geometry.intersection(scene);vec=vec[~vec.geometry.is_empty]
        vec.to_crs(4326).to_file(out/'water_components.geojson',driver='GeoJSON')
        counts={}
        for label,area in [('C3',inc3),('scene',domain),('buffer',domain & ~inc3)]:
            counts[label]={'pixels':int(area.sum()),'land_hypothesis':int((area & (result==0)).sum()),'coast_water':int((area & (result==1)).sum()),'gedtm_added_water':int((area & (result==2)).sum()),'unknown':int((area & (result==3)).sum())}
        area_m2={}
        for cl in (1,2,3):
            geoms=vec.loc[vec.class_id.eq(cl),'geometry'];union=geoms.union_all() if len(geoms) else None
            area_m2[str(cl)]={'scene':float(union.area) if union is not None else 0.0,'C3':float(union.intersection(c3).area) if union is not None else 0.0}
    buildings=read_features(ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet','2018-09-27T23:59:59Z')
    added=vec.loc[vec.class_id.eq(2),'geometry'].union_all()
    affected=int(buildings.geometry.map(lambda g:g.intersection(added).area>0).sum()) if not added.is_empty else 0
    gdf=gpd.GeoDataFrame(geometry=buildings.geometry,crs=32750)
    fig,ax=plt.subplots(figsize=(9,8));gdf.plot(ax=ax,facecolor='#ddd8cd',edgecolor='#a8a49e',linewidth=.15)
    if len(vec[vec.class_id.eq(1)]):vec[vec.class_id.eq(1)].plot(ax=ax,color='#a5d8ef',label='Coast-side water (hypothesis)')
    if len(vec[vec.class_id.eq(2)]):vec[vec.class_id.eq(2)].plot(ax=ax,color='#e25740',label='Added GEDTM water (hypothesis)')
    if len(vec[vec.class_id.eq(3)]):vec[vec.class_id.eq(3)].plot(ax=ax,color='#9d9d9d',label='Unknown GEDTM')
    hyd[hyd.obj_type.eq('BA010-Coastline')].plot(ax=ax,color='#205d92',linewidth=1)
    gpd.GeoSeries([scene],crs=32750).boundary.plot(ax=ax,color='black');gpd.GeoSeries([c3],crs=32750).boundary.plot(ax=ax,color='green')
    ax.set(xlim=(816600,818400),ylim=(9900600,9902400),xlabel='Easting, m',ylabel='Northing, m',title='W0 proposed union; both water sources are hypotheses');ax.ticklabel_format(useOffset=False,style='plain');ax.legend(fontsize=8);fig.tight_layout();fig.savefig(out/'combined_water.png',dpi=160);plt.close(fig)
    summary={'status':'HYPOTHESIS_NOT_ACCEPTED_FOR_SCENE','rule':'water = coastwater OR GEDTM class 2; coast land + invalid GEDTM = unknown',
       'pixel_centre_counts':counts,'area_m2_grid_cells_clipped':area_m2,'buildings_intersecting_added_cells':affected,'osm_building_semantics':'intersection, not proof of actual dry land',
       'sources':{'gedtm_mask_sha256':hashlib.sha256(srcpath.read_bytes()).hexdigest(),'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'previous_disagreement_points':len(records)},
       'limitations':['coast water side is hypothesis','class 2 may contain rivers/inland water or misclassification and need not describe 2018','pixel centres and full pixel polygons cause boundary approximation','water remains absent as a reflecting surface in W0','no radio coverage computed']}
    (out/'provenance.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(summary,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
