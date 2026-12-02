"""Review-only southward C2 translation, never changes the accepted candidate set."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile
import geopandas as gpd
from shapely.geometry import box
from shapely.ops import split
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--step-m',type=int,default=25)
    parser.add_argument('--max-shift-m',type=int,default=2000)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.step_m<=0 or args.max_shift_m<0:parser.error('Positive step and nonnegative range required')
    out=args.output;out.mkdir(parents=True,exist_ok=False)
    archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(archive) as z:names=z.namelist()
    def read(suffix):return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+next(n for n in names if n.endswith(suffix))).to_crs(32750)
    points=read('_built_up_p.shp');aoi=read('_area_of_interest_a.shp').geometry.union_all()
    hydro=read('_hydrography_l.shp');coast=hydro[hydro.obj_type.eq('BA010-Coastline')].geometry.union_all()
    footprints=read('_image_footprint_a.shp')
    if set(footprints.obj_type)!= {'Image Footprint'}:
        raise ValueError('Coverage schema changed; inspect Not Analysed before proceeding')
    c2=box(816000,9902000,817000,9903000)
    seed=max(split(c2,coast).geoms,key=lambda g:g.centroid.y).representative_point()
    parts=list(split(aoi,coast).geoms)
    if len(parts)!=2:raise ValueError('Ambiguous coastline split')
    water=next(g for g in parts if g.covers(seed))
    rows=[];geometries={}
    def record(cid,sq,shift=None):
        x,y,X,Y=sq.bounds
        local=points[(points.geometry.x>=x)&(points.geometry.x<X)&(points.geometry.y>=y)&(points.geometry.y<Y)]
        land=sq.difference(water);dest=local[local.damage_gra.eq('Destroyed')]
        dest_land=int(dest.geometry.map(land.covers).sum())
        return {'candidate':cid,'south_shift_m':shift,'bounds_utm_m':list(sq.bounds),
                'fully_inside_AOI':bool(aoi.covers(sq)), 'land_fraction_hypothesis':land.area/sq.area,
                'land_km2_hypothesis':land.area/1e6,'all_records':len(local),'Destroyed':len(dest),
                'Damaged':int(local.damage_gra.eq('Damaged').sum()),'Possibly damaged':int(local.damage_gra.eq('Possibly damaged').sum()),
                'Destroyed_994':int(dest.or_src_id.eq(994).sum()),'Destroyed_on_land':dest_land,
                'Destroyed_per_land_km2_hypothesis':dest_land/(land.area/1e6),
                'Not_Analysed_fraction_recorded_coverage_layer':0.0,
                'Not_Analysed_limitation':'No such coverage polygons in original image_footprint; not proof of complete assessment',
                'buffer_outside_AOI_fraction':{str(b):box(x-b,y-b,X+b,Y+b).difference(aoi).area/(1000+2*b)**2 for b in [0,200,400]}}
    for cid,sq in [('C3',box(817000,9901000,818000,9902000)),('C1',box(818000,9901000,819000,9902000)),('C2',c2)]:
        rows.append(record(cid,sq));geometries[cid]=sq
    trials=[]
    for shift in range(0,args.max_shift_m+1,args.step_m):
        sq=box(816000,9902000-shift,817000,9903000-shift)
        r=record('C2_inland_proposal',sq,shift);trials.append(r)
        if r['fully_inside_AOI'] and r['land_fraction_hypothesis']>=.90:
            rows.append(r);geometries[r['candidate']]=sq;break
    provenance={'status':'PROPOSAL ONLY; user selects','source_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),
                'source':str(archive),'epsg':32750,'S_m':1000,'criterion':'first south-only translation with land>=90% and AOI fully contains square',
                'step_m_assumption':args.step_m,'max_shift_m_assumption':args.max_shift_m,'minimum_land_fraction_user_requirement':.90,
                'coast_side':'HYPOTHESIS: northern C2-connected AOI component is water','no_optimization_claim':'No search of lateral shifts or all orientations; not a global optimum'}
    (out/'proposal.json').write_text(json.dumps({'provenance':provenance,'candidates':rows,'trials':trials},ensure_ascii=False,indent=2),encoding='utf-8')
    gpd.GeoDataFrame({'candidate':list(geometries)},geometry=list(geometries.values()),crs=32750).to_crs(4326).to_file(out/'windows.geojson')
    fig,ax=plt.subplots(figsize=(10,9))
    gpd.GeoSeries([water],crs=32750).plot(ax=ax,color='#acd5e9')
    gpd.GeoSeries([aoi],crs=32750).boundary.plot(ax=ax,color='gray',linewidth=1,label='AOI')
    colors={'Destroyed':'#b2182b','Damaged':'#ef8a62','Possibly damaged':'#8073ac'}
    for cls,col in colors.items():points[points.damage_gra.eq(cls)].plot(ax=ax,color=col,markersize=2,label=cls)
    for cid,sq in geometries.items():
        gpd.GeoSeries([sq],crs=32750).boundary.plot(ax=ax,color='green' if 'proposal' in cid else 'black',linewidth=2,linestyle='--' if cid=='C2' else '-')
        ax.text(sq.bounds[0]+30,sq.bounds[1]+40,cid,fontsize=9,bbox={'facecolor':'white','alpha':.85})
    ax.set(xlim=(815800,819200),ylim=(9900500,9903200),xlabel='Easting m (EPSG:32750)',ylabel='Northing m',title='Review only: inland translation; blue water side = HYPOTHESIS')
    ax.ticklabel_format(style='plain',useOffset=False);ax.legend();fig.tight_layout();fig.savefig(out/'windows.png',dpi=160);plt.close(fig)
    print(json.dumps(rows,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
