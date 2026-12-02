"""All three candidates, original v3 point denominators, cached OSM history, no CSV."""
from pathlib import Path
from datetime import datetime, timezone
import argparse, hashlib, inspect, json, shutil, zipfile
from importlib.metadata import version
import requests
import geopandas as gpd
import osmnx as ox
from shapely.geometry import box
from shapely.ops import split
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
DATES=['2018-09-27T23:59:59Z','2018-10-10T23:59:59Z','2018-10-31T23:59:59Z','2018-12-31T23:59:59Z']
ENDPOINTS=['https://overpass.private.coffee/api/interpreter','https://overpass-api.de/api/interpreter']
HEADERS={'User-Agent':'PaluSceneStudy/1.0 (historical OSM building research; 15 candidate-date diagnostics)'}
def save(path,obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def point_matches(points,buildings):
    counts=[int(buildings.geometry.map(lambda g:g.covers(p)).sum()) for p in points.geometry]
    n=len(counts)
    return {'point_denominator':n,'exactly_one':sum(c==1 for c in counts),'multiple':sum(c>1 for c in counts),
            'outside':sum(c==0 for c in counts),'fraction_at_least_one':sum(c>0 for c in counts)/n if n else None,
            'fraction_exactly_one':sum(c==1 for c in counts)/n if n else None,'fraction_multiple':sum(c>1 for c in counts)/n if n else None,
            'fraction_outside':sum(c==0 for c in counts)/n if n else None}

def request(query,endpoint,folder):
    key=hashlib.sha256((endpoint+query).encode()).hexdigest();path=folder/(key+'.json')
    if path.exists():return json.loads(path.read_text(encoding='utf-8'))
    meta={'query':query,'endpoint':endpoint,'started_utc':datetime.now(timezone.utc).isoformat()}
    try:
        response=requests.get(endpoint,params={'data':query},headers=HEADERS,timeout=(10,55))
        meta['http_status']=response.status_code;response.raise_for_status();obj=response.json()
        if 'remark' in obj or not isinstance(obj.get('elements'),list):raise ValueError('Partial/invalid Overpass response: '+str(obj.get('remark')))
        save(path,obj);meta['sha256']=sha(path);return obj
    except Exception as exc:
        meta['error']=type(exc).__name__+': '+str(exc);raise
    finally:save(folder/(key+'.request.json'),meta)

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);parser.add_argument('--offline',action='store_true');args=parser.parse_args()
    out=args.output or ROOT/'output'/('osm_diagnostics_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    if out.exists():
        backup=out/('backup_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        backup.mkdir()
        for previous in out.iterdir():
            if previous.is_file():shutil.copy2(previous,backup/previous.name)
    out.mkdir(parents=True,exist_ok=True);(out/'raw').mkdir(exist_ok=True)
    cp=ROOT/'output/palu07_candidates_20261110T090743438371Z/candidates.json'
    selected=json.loads(cp.read_text(encoding='utf-8'))['candidates']
    archive=ROOT/'data/palu/ESMR317/EMSR317_07PALU_02GRADING_MAP_v3_vector.zip'
    with zipfile.ZipFile(archive) as z:names=z.namelist()
    def read(s):return gpd.read_file('/vsizip/'+archive.as_posix()+'/'+next(n for n in names if n.endswith(s))).to_crs(32750)
    points=read('_built_up_p.shp');aoi=read('_area_of_interest_a.shp').geometry.union_all();hydro=read('_hydrography_l.shp')
    squares={r['candidate']:box(int(r['grid_id'].split('_')[0])*1000,int(r['grid_id'].split('_')[1])*1000,int(r['grid_id'].split('_')[0])*1000+1000,int(r['grid_id'].split('_')[1])*1000+1000) for r in selected}
    buffers=[];point_sets={}
    for cid,sq in squares.items():
        x,y,X,Y=sq.bounds
        point_sets[cid]=points[points.damage_gra.eq('Destroyed') & points.or_src_id.eq(994) & (points.geometry.x>=x)&(points.geometry.x<X)&(points.geometry.y>=y)&(points.geometry.y<Y)]
        for b in [0,200,400]:
            extended=box(x-b,y-b,X+b,Y+b);ring=extended.difference(sq)
            buffers.append({'candidate':cid,'B_m':b,'fully_inside_AOI':aoi.covers(extended),
                            'extended_square_outside_AOI_fraction':extended.difference(aoi).area/extended.area,
                            'buffer_ring_outside_AOI_fraction':ring.difference(aoi).area/ring.area if b else None,
                            'outside_AOI_m2':extended.difference(aoi).area})
    coastline=hydro[hydro.obj_type.eq('BA010-Coastline')].geometry.union_all()
    parts=list(split(squares['C2'],coastline).geoms)
    # Explicit geographic hypothesis: northern side of this bay coast represents water.
    water=max(parts,key=lambda p:p.centroid.y) if len(parts)==2 else None
    coast={'source':'Copernicus 07 v3 hydrography_l BA010-Coastline','split_part_count':len(parts),
           'water_fraction_hypothesis':water.area/squares['C2'].area if water is not None else None,
           'hypothesis':'Northern split polygon treated as water; line is not a labelled water polygon; approximate, date-dependent coast.',
           'B0_warning':'ГИПОТЕЗА: для прибрежной зоны B0 может быть вероятнее базового B1; сравнительная вероятность не установлена, причина разрушений не утверждается.'}
    fig,ax=plt.subplots(figsize=(7,7));gpd.GeoSeries([squares['C2']],crs=32750).boundary.plot(ax=ax,color='black')
    if water is not None:gpd.GeoSeries([water],crs=32750).plot(ax=ax,color='#8cc9eb',alpha=.6)
    gpd.GeoSeries([coastline.intersection(squares['C2'])],crs=32750).plot(ax=ax,color='#16678f',linewidth=2)
    points[points.geometry.map(squares['C2'].covers)].plot(ax=ax,color='#bf253f',markersize=5)
    ax.set_title('C2: coastline; blue water side = HYPOTHESIS');ax.set_xlabel('Easting, m');ax.set_ylabel('Northing, m');ax.ticklabel_format(useOffset=False,style='plain')
    fig.tight_layout();fig.savefig(out/'C2_coast.png',dpi=150);plt.close(fig)
    manifest=out/'provenance.json'
    if manifest.exists():provenance=json.loads(manifest.read_text(encoding='utf-8'))
    else:
        provenance={'dates':DATES+[datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')],
                    'created_at_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),'archive_sha256':sha(archive),
                    'versions':{n:version(n) for n in ['osmnx','geopandas','shapely','requests']},
                    'osmnx_parser_signature':str(inspect.signature(ox.features._create_gdf)),
                    'count_contract':'OSM building polygons with positive area intersection; height or building:levels presence, not validity. Points: v3 Destroyed and or_src_id=994, separate fixed denominator.',
                    'date_contract':'date-only end of day UTC; current instant frozen once; database snapshot is not physical pre-disaster state',
                    'docs':['https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_QL','https://overpass.private.coffee/']}
        save(manifest,provenance)
    save(out/'buffers.json',buffers);save(out/'coast.json',coast)
    print('OUTPUT',out,flush=True);print('Buffers',json.dumps(buffers),flush=True)
    ap=ROOT/'data/palu/assumptions.json';sp=ROOT/'data/palu/damage/SOURCE.txt'
    if not (out/'assumptions_before.json').exists():
        shutil.copy2(ap,out/'assumptions_before.json');shutil.copy2(sp,out/'SOURCE_before.txt')
        assumptions=json.loads(ap.read_text(encoding='utf-8'))
        assumptions['scene_B_damage_scope']={'status':'user accepted modelling rule','replace_only':'matched original v3 Destroyed',
           'other_buildings':'geometry unchanged from A; no mark = status not established','interpretation':'нижняя оценка разрушений в рамках принятого правила; не доказанная нижняя граница потерь радиоканала',
           'variants':'B0 removal; B1 clamp(0.33*h,0.5,3); B2 clamp(0.66*h,0.5,3)', 'coastal_B0_hypothesis':coast}
        save(ap,assumptions)
        with sp.open('a',encoding='utf-8') as f:f.write('\nAccepted damage-data stage. B0/B1/B2 replace only matched Destroyed from original v3. Other buildings remain as A; absent mark = status not established. B is a lower-destruction modelling estimate, not a proven radio-loss bound. Coastal B0 preference is HYPOTHESIS, not an established cause/probability.\n')
    rows=[];endpoint=None;probes=[]
    if not args.offline:
        for url in ENDPOINTS:
            try:
                old=request('[out:json][timeout:25][date:"2018-09-27T23:59:59Z"];node(1);out meta;',url,out/'raw')
                nodes=[n for n in old['elements'] if n.get('id')==1 and n.get('type')=='node']
                if not nodes or nodes[0].get('timestamp','9999')>DATES[0]:raise ValueError('Historical protocol probe failed')
                endpoint=url;probes.append({'endpoint':url,'status':'accepted','node':nodes[0]});break
            except Exception as exc:probes.append({'endpoint':url,'status':'failed','error':str(exc)})
            print('probe',probes[-1],flush=True)
    save(out/'history_probes.json',probes)
    full=box(min(s.bounds[0] for s in squares.values())-400,min(s.bounds[1] for s in squares.values())-400,
             max(s.bounds[2] for s in squares.values())+400,max(s.bounds[3] for s in squares.values())+400)
    geographic=gpd.GeoSeries([full],crs=32750).to_crs(4326).iloc[0];west,south,east,north=geographic.bounds
    for date in provenance['dates']:
        frame=None;error='Network probe unavailable' if not args.offline else 'Offline run; no OSM query attempted'
        if endpoint:
            try:
                query=f'[out:json][timeout:45][date:"{date}"];(way["building"]({south},{west},{north},{east});relation["building"]({south},{west},{north},{east}););(._;>;);out meta;'
                raw=request(query,endpoint,out/'raw')
                tagged=[e for e in raw['elements'] if 'building' in e.get('tags',{})]
                if not tagged:frame=gpd.GeoDataFrame(geometry=[],crs=32750)
                else:
                    frame=ox.features._create_gdf([raw],geographic,{'building':True}).reset_index().to_crs(32750)
                    frame=frame[frame.geom_type.isin(['Polygon','MultiPolygon']) & frame.building.notna() & frame.building.ne('no')].copy()
                    members={m['ref'] for e in tagged if e['type']=='relation' and e.get('tags',{}).get('type')=='multipolygon' for m in e.get('members',[]) if m['type']=='way'}
                    frame=frame[~(frame.element.eq('way')&frame.id.isin(members))]
                    frame.to_crs(4326).to_file(out/('buildings_'+date.replace(':','-')+'.geojson'),driver='GeoJSON')
                error=None
            except Exception as exc:
                frame=None
                error=type(exc).__name__+': '+str(exc)
        for cid,sq in squares.items():
            row={'candidate':cid,'date':date,'building_denominator':None,'height_tag_fraction':None,'point_denominator':len(point_sets[cid]),'status':'unavailable','error':error}
            if frame is not None:
                b=frame[frame.geometry.intersection(sq).area>0]
                def present(col):return b[col].notna() & b[col].astype(str).str.strip().ne('') if col in b else __import__('pandas').Series(False,index=b.index)
                row.update(status='ok',building_denominator=len(b),height_tag_fraction=float((present('height')|present('building:levels')).mean()) if len(b) else None,**point_matches(point_sets[cid],b))
            rows.append(row)
        save(out/'comparison.json',rows);print(date,json.dumps(rows[-3:]),flush=True)
    print('DONE',out,flush=True)

if __name__=='__main__':main()
