"""Audit original coverage geometry, source references and raw point labels only."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import zipfile
import geopandas as gpd
import pandas as pd
import shapely
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

def main():
    root=Path(__file__).resolve().parents[1]
    archive=root/'data/palu/ESMR317/EMSR317_13PALUSOUTHEAST_02GRADING_MAP_v1_vector.zip'
    out=root/'output'/('palusoutheast_coverage_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    out.mkdir()
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
    def read(suffix):
        name=next(n for n in names if n.endswith(suffix))
        return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+name)
    aoi=read('_area_of_interest_a.shp'); footprints=read('_image_footprint_a.shp')
    points=read('_built_up_p.shp'); sources=read('_source.dbf')
    lon=float(aoi.to_crs(4326).total_bounds[[0,2]].mean()); lat=float(aoi.to_crs(4326).total_bounds[[1,3]].mean())
    zone=int((lon+180)//6)+1; epsg=(32700 if lat<0 else 32600)+zone
    checks={}
    for name,frame in [('AOI',aoi),('image_footprint',footprints),('built_up',points)]:
        checks[name]={'records':len(frame),'crs':str(frame.crs),'geometry_types':frame.geom_type.value_counts().to_dict(),
                      'null_geometry':int(frame.geometry.isna().sum()),'empty_geometry':int(frame.geometry.is_empty.sum()),
                      'invalid_geometry':int((~frame.geometry.is_valid).sum()),
                      'validity_reasons':shapely.is_valid_reason(frame.geometry).value_counts().to_dict()}
        if not frame.geometry.is_valid.all() or frame.geometry.is_empty.any() or frame.geometry.isna().any():
            (out/'geometry_failure.json').write_text(json.dumps(checks,indent=2),encoding='utf-8')
            raise ValueError('Invalid geometry; no automatic repair')
    source_records=json.loads(sources.drop(columns='geometry',errors='ignore').to_json(orient='records'))
    ids=set(sources.src_id)
    refs={}
    for name,frame,fields in [('images',footprints,['or_src_id']),('points',points,['or_src_id','dmg_src_id'])]:
        for field in fields: refs[name+'.'+field]=sorted(int(v) for v in set(frame[field])-ids)
    if sources.src_id.duplicated().any(): raise ValueError('Duplicate source identifiers')
    aoi=aoi.to_crs(epsg); footprints=footprints.to_crs(epsg); points=points.to_crs(epsg)
    region=aoi.geometry.union_all()
    images=footprints[footprints.obj_type.eq('Image Footprint')]
    excluded=footprints[footprints.obj_type.eq('Not Analysed')]
    assert len(images)+len(excluded)==len(footprints)
    image_union=images.geometry.union_all(); excluded_union=excluded.geometry.union_all()
    # Conservative proposal: exclude every recorded Not Analysed polygon, even if another image covers it.
    conservative=region.intersection(image_union).difference(excluded_union)
    usable=[]
    for src,group in images.groupby('or_src_id'):
        bad=excluded[excluded.or_src_id.eq(src)].geometry.union_all()
        usable.append(group.geometry.union_all().difference(bad))
    per_image=region.intersection(shapely.union_all(usable))
    masks={'AOI':region,'image_union':image_union,'Not Analysed':excluded_union,
           'conservative_proposal':conservative,'per_image_geometric_alternative':per_image}
    counts=[]
    for name,geom in masks.items():
        inside=points.geometry.map(geom.covers)
        for label,group in points.groupby('damage_gra'):
            counts.append({'mask':name,'damage_gra':label,'inside_or_boundary':int(inside.loc[group.index].sum()),
                           'outside':int((~inside.loc[group.index]).sum())})
    boundary_count={name:(int(points.geometry.map(geom.boundary.intersects).sum()) if geom.boundary is not None else None) for name,geom in masks.items()}
    result={'created_at_utc':datetime.now(timezone.utc).isoformat(),'archive':str(archive),'sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),
            'geometry_checks':checks,'utm_calculation':{'longitude':lon,'latitude':lat,'zone':zone,'epsg':epsg},
            'source_rows':source_records,'unresolved_source_ids':refs,'counts':counts,'points_on_boundary':boundary_count,
            'areas_m2':{name:geom.area for name,geom in masks.items()},
            'excluded_outside_AOI_m2':excluded_union.difference(region).area,
            'AOI_without_image_m2':region.difference(image_union).area,
            'alternative_minus_conservative_m2':per_image.difference(conservative).area,
            'mask_status':'PROPOSAL ONLY; no class assignment or candidate selection',
            'versions':{'geopandas':gpd.__version__,'shapely':shapely.__version__,'matplotlib':matplotlib.__version__}}
    (out/'coverage.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    gpd.GeoDataFrame([{'mask':n,'status':'proposal' if 'proposal' in n or 'alternative' in n else 'source_union','geometry':g} for n,g in masks.items()],crs=epsg).to_file(out/'coverage_masks.geojson',driver='GeoJSON')
    fig,axes=plt.subplots(1,2,figsize=(15,9),layout='constrained')
    colors={'None':'#8b8b8b','Possibly damaged':'#dbb528','Damaged':'#e77521','Destroyed':'#bf1634'}
    for ax in axes:
        aoi.boundary.plot(ax=ax,color='black',linewidth=1.5)
        excluded.plot(ax=ax,color='#6379bc',alpha=.3,edgecolor='#4057a0')
        for sid,group in images.groupby('or_src_id'):
            group.boundary.plot(ax=ax,linewidth=1,linestyle='--',color='#15978f' if sid==3 else '#9a50ac')
        ax.set_xlabel(f'Easting (m), EPSG:{epsg}'); ax.set_ylabel('Northing (m)'); ax.set_aspect('equal')
    for label,color in colors.items():
        points[points.damage_gra.eq(label)].plot(ax=axes[0],color=color,markersize=2 if label=='None' else 5,alpha=.65)
    gpd.GeoSeries([conservative],crs=epsg).plot(ax=axes[1],color='#2baf77',alpha=.45)
    axes[0].set_title('Original point labels; None meaning unresolved')
    axes[1].set_title('Conservative coverage mask — PROPOSAL ONLY')
    for ax in axes:
        xmin,ymin,xmax,ymax=region.bounds; margin=max(xmax-xmin,ymax-ymin)*.04
        ax.set_xlim(xmin-margin,xmax+margin);ax.set_ylim(ymin-margin,ymax+margin)
    handles=[Line2D([],[],marker='o',linestyle='',color=c,label=k) for k,c in colors.items()]
    handles += [Patch(facecolor='#6379bc',alpha=.3,label='Not Analysed'),Line2D([],[],color='black',label='AOI'),Line2D([],[],color='#15978f',linestyle='--',label='Image src 3'),Line2D([],[],color='#9a50ac',linestyle='--',label='Image src 4'),Patch(facecolor='#2baf77',alpha=.45,label='Proposed mask')]
    fig.legend(handles=handles,loc='outside lower center',ncol=5)
    fig.suptitle('EMSR317 13 PALUSOUTHEAST v1 | no damage reclassification')
    fig.savefig(out/'coverage.png',dpi=170);plt.close(fig)
    print(out);print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__': main()
