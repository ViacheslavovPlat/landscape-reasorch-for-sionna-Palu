"""Original v3 only: review candidates, never assign classes or select a final area."""
from pathlib import Path
from datetime import datetime, timezone
import json, zipfile, math, hashlib, shutil
import geopandas as gpd
from shapely.geometry import box
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

def main():
    root=Path(__file__).resolve().parents[1]
    archive=root/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    out=root/'output'/('palu07_candidates_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));out.mkdir()
    with zipfile.ZipFile(archive) as z: names=z.namelist()
    def read(s): return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+next(n for n in names if n.endswith(s)))
    points=read('_built_up_p.shp'); aoi=read('_area_of_interest_a.shp'); images=read('_image_footprint_a.shp')
    center=aoi.total_bounds;zone=math.floor(((center[0]+center[2])/2+180)/6)+1
    epsg=(32700 if (center[1]+center[3])/2<0 else 32600)+zone
    points=points.to_crs(epsg);aoi=aoi.to_crs(epsg);images=images.to_crs(epsg)
    for f in [points,aoi,images]:
        assert f.geometry.is_valid.all() and not f.geometry.is_empty.any()
    region=aoi.geometry.union_all()
    bad=images[images.obj_type.str.startswith('Not Analysed')].geometry.union_all()
    side=1000;rows=[];geoms={}
    xmin,ymin,xmax,ymax=region.bounds
    for ix in range(math.floor(xmin/side),math.ceil(xmax/side)):
        for iy in range(math.floor(ymin/side),math.ceil(ymax/side)):
            geom=box(ix*side,iy*side,(ix+1)*side,(iy+1)*side)
            if not region.covers(geom) or geom.intersection(bad).area>0: continue
            # Half-open bins assign boundary points once.
            f=points[(points.geometry.x>=ix*side)&(points.geometry.x<(ix+1)*side)&(points.geometry.y>=iy*side)&(points.geometry.y<(iy+1)*side)]
            d=f[f.damage_gra.eq('Destroyed')];n=int(d.or_src_id.eq(994).sum())
            key=f'{ix}_{iy}';geoms[key]=geom
            rows.append({'grid_id':key,'total_records':len(f),**{c:int(f.damage_gra.eq(c).sum()) for c in ['Destroyed','Damaged','Possibly damaged']},
                         'Destroyed_994':n,'fraction_994_Destroyed':n/len(d) if len(d) else None,'Destroyed_not994':len(d)-n,
                         'AOI_fraction':geom.intersection(region).area/geom.area,'Not_Analysed_fraction':geom.intersection(bad).area/geom.area})
    # Review ordering only; no minimum-building threshold or final choice.
    rows.sort(key=lambda r:(-r['total_records'],-r['Destroyed'],r['grid_id']))
    selected=[]
    for criterion in ['total_records','Destroyed','total_records']:
        ordered=sorted(rows,key=lambda r:(-r[criterion],-r['total_records'],r['grid_id']))
        for r in ordered:
            if not r['total_records']: continue
            if any(geoms[r['grid_id']].intersection(geoms[s['grid_id']]).area>0 for s in selected): continue
            selected.append(r)
            break
    assert len(selected)==3
    for i,r in enumerate(selected,1):
        r['candidate']=f'C{i}'
        p=gpd.GeoSeries([geoms[r['grid_id']].centroid],crs=epsg).to_crs(4326).iloc[0]
        r['center_lon']=p.x;r['center_lat']=p.y
    config={'source':'original PALU v3 only','side_m':side,'epsg':epsg,'grid_origin_m':[0,0],
            'review_order':'C1 maximum total records; C2 maximum Destroyed without area overlap; C3 maximum total records without area overlap; ties total then grid_id',
            'distinctness':'zero overlap area; shared boundaries allowed; boundary points assigned to half-open bins',
            'minimum_records':None,'Not_Analysed_scope':'image_footprint only; per-object land-use/road grading is not a building analysis mask',
            'limitation':'No Not Analysed polygons in coverage layer does not prove full assessment; missing building point remains unknown.'}
    result={'created_at_utc':datetime.now(timezone.utc).isoformat(),'config':config,'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest(),'eligible_squares':len(rows),'all_squares':rows,'candidates':selected}
    (out/'candidates.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    gpd.GeoDataFrame([{**r,'geometry':geoms[r['grid_id']]} for r in selected],crs=epsg).to_crs(4326).to_file(out/'candidates.geojson',driver='GeoJSON')
    fig,axes=plt.subplots(1,4,figsize=(18,6),layout='constrained')
    colors={'Possibly damaged':'#d5b01a','Damaged':'#e77c22','Destroyed':'#bd1739'}
    for ax in axes:
        aoi.boundary.plot(ax=ax,color='black',linewidth=1)
        for label,col in colors.items(): points[points.damage_gra.eq(label)].plot(ax=ax,color=col,markersize=2)
        ax.set_aspect('equal');ax.set_xlabel('Easting (m)');ax.set_ylabel('Northing (m)');ax.ticklabel_format(style='plain',useOffset=False)
    for r in selected:
        geom=geoms[r['grid_id']];gpd.GeoSeries([geom],crs=epsg).boundary.plot(ax=axes[0],color='#1464ba',linewidth=2)
        axes[0].text(geom.centroid.x,geom.centroid.y,r['candidate'],bbox={'facecolor':'white','alpha':.8},fontsize=10)
    axes[0].set_title('PALU v3 — AOI and review squares')
    for ax,r in zip(axes[1:],selected):
        g=geoms[r['grid_id']];gpd.GeoSeries([g],crs=epsg).boundary.plot(ax=ax,color='#1464ba',linewidth=2)
        x,y,X,Y=g.bounds;ax.set_xlim(x-30,X+30);ax.set_ylim(y-30,Y+30);ax.set_title(f"{r['candidate']}: {r['total_records']} damage records")
    fig.legend(handles=[Line2D([],[],marker='o',linestyle='',color=c,label=k) for k,c in colors.items()],loc='outside lower center',ncol=3)
    fig.suptitle(f'Original EMSR317 07 v3 | S=1000 m | EPSG:{epsg} | no final selection')
    fig.savefig(out/'candidates.png',dpi=160);plt.close(fig)
    assumptions=root/'data/palu/assumptions.json';source=root/'data/palu/damage/SOURCE.txt'
    shutil.copy2(assumptions,out/'assumptions_before.json');shutil.copy2(source,out/'SOURCE_before.txt')
    obj=json.loads(assumptions.read_text(encoding='utf-8'))
    obj['palu07_source_policy']={'status':'user instruction + observed limitations','primary':'EMSR317 07 PALU v3',
        'HDX_v1':'cross-check; separate or_src_id=994 point pool for OSM snapshot metric only; never append to v3',
        'observed_version_differences':{'original_points':9457,'HDX_points':47175,'original_without_exact_coordinate_match':1,'pairs_with_different_damage_gra':7},
        'observed_source_issue':'image_footprint references code 3 absent from SOURCE v3; do not invent its sensor/date',
        'removed_rule':'dataset must contain None','candidate_proposal':config,'missing_point':'unknown, never infer no visible damage',
        'scenario13':'deferred separate user-proposed landslide/B0 scenario; not classified by this script'}
    assumptions.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
    with source.open('a',encoding='utf-8') as f:
        f.write('\n\nPALU 07 source policy 2026-11-10: primary original v3; HDX v1 cross-check only and separate or_src_id=994 OSM test pool. No version merging. Original 9457 versus HDX 47175 records; 1 original point without exact coordinate match, 7 coordinate pairs with different damage_gra. image_footprint code 3 absent from v3 SOURCE; unresolved. User removed None-presence filter. Candidate ranking is a review proposal, not final site selection.\n')
    print(out);print(json.dumps(selected,ensure_ascii=False))

if __name__=='__main__':main()
