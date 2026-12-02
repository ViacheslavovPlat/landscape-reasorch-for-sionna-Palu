"""All three candidates, original v3 point denominators, cached OSM history, no CSV."""
from pathlib import Path
from datetime import datetime, timezone
import argparse, hashlib, inspect, json, shutil, zipfile
from importlib.metadata import version
import geopandas as gpd
import osmnx as ox
from shapely.geometry import box
from osm_history_http import HistoryHTTP, OHSOME, ohsome_frame
from ohsome_v2 import V2Client, ROOTS as V2_ROOTS
from palu_land_mask import coastal_masks, load_land_mask
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]
DATES=['2018-09-27T23:59:59Z','2018-10-10T23:59:59Z','2018-10-31T23:59:59Z','2018-12-31T23:59:59Z']
ENDPOINTS=['https://overpass.private.coffee/api/interpreter','https://overpass-api.de/api/interpreter']
def save(path,obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def point_matches(points,buildings):
    counts=[sum(g.covers(p) for g in buildings.geometry) for p in points.geometry]
    n=len(counts)
    return {'point_denominator':n,'exactly_one':sum(c==1 for c in counts),'multiple':sum(c>1 for c in counts),
            'outside':sum(c==0 for c in counts),'fraction_at_least_one':sum(c>0 for c in counts)/n if n else None,
            'fraction_exactly_one':sum(c==1 for c in counts)/n if n else None,'fraction_multiple':sum(c>1 for c in counts)/n if n else None,
            'fraction_outside':sum(c==0 for c in counts)/n if n else None}


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path);parser.add_argument('--offline',action='store_true');parser.add_argument('--source',choices=['auto','overpass','ohsome','ohsome-v2'],default='auto');parser.add_argument('--land-mask',type=Path);parser.add_argument('--ohsome-v2-root',choices=V2_ROOTS,default=V2_ROOTS[0]);parser.add_argument('--current-debug',action='store_true');args=parser.parse_args()
    out=args.output or ROOT/'output'/('osm_diagnostics_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    if out.exists():
        backup=out/('backup_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
        backup.mkdir()
        for previous in out.iterdir():
            if previous.is_file():shutil.copy2(previous,backup/previous.name)
    out.mkdir(parents=True,exist_ok=True);(out/'raw').mkdir(exist_ok=True)
    client=HistoryHTTP(out/'raw')
    def request(query,endpoint,folder):return client.get_json(endpoint,{'data':query},method='POST')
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
    policies=json.loads((ROOT/'data/palu/assumptions.json').read_text(encoding='utf-8'))
    water_policy=policies.get('water_scenarios',{})
    accepted_land=policies.get('coastal_land_mask_hypothesis',{}).get('accepted_for_metrics',False) and water_policy.get('baseline')=='W0'
    coastline=hydro[hydro.obj_type.eq('BA010-Coastline')].geometry.union_all()
    coast_rows,proposed_masks,coast=coastal_masks(squares,aoi,coastline,points,out,accepted=accepted_land)
    land_masks=load_land_mask(args.land_mask,squares) if args.land_mask else proposed_masks if accepted_land else None
    save(out/'coast_candidates.json',coast_rows)
    manifest=out/'provenance.json'
    if manifest.exists():
        provenance=json.loads(manifest.read_text(encoding='utf-8'))
        was_debug=provenance.get('run_mode')=='current-debug' or str(provenance.get('usage','')).startswith('DEBUG ONLY')
        if was_debug != args.current_debug:
            raise ValueError('Do not reuse one output directory for debug and historical diagnostics; choose a new output')
    else:
        provenance={'dates':DATES+[datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')],
                    'created_at_utc':datetime.now(timezone.utc).isoformat(),'candidate_sha256':sha(cp),'archive_sha256':sha(archive),
                    'versions':{n:version(n) for n in ['osmnx','geopandas','shapely','requests']},
                    'osmnx_parser_signature':str(inspect.signature(ox.features._create_gdf)),
                    'count_contract':'OSM building polygons with positive area intersection; height or building:levels presence, not validity. Points: v3 Destroyed and or_src_id=994, separate fixed denominator.',
                    'date_contract':'date-only end of day UTC; current instant frozen once; database snapshot is not physical pre-disaster state',
                    'docs':['https://wiki.openstreetmap.org/wiki/Overpass_API/Overpass_QL','https://overpass.private.coffee/']}
        save(manifest,provenance)
    provenance['network_policy']={'source_mode':args.source,'timeout_seconds':[30,240],'pause_seconds':5,'parallel_requests':False,'ohsome_version':1,'ohsome_endpoint':OHSOME+'/elements/geometry'}
    provenance['script_sha256']={p.name:sha(p) for p in [Path(__file__),Path(__file__).with_name('osm_history_http.py'),Path(__file__).with_name('palu_land_mask.py')]}
    provenance['docs']=list(dict.fromkeys(provenance['docs']+['https://docs.ohsome.org/ohsome-api/development/endpoints.html','https://api.ohsome.org/v1/metadata','https://docs.ohsome.org/ohsome-api/stable/migration_guide.html']))
    provenance['land_mask']={'path':str(args.land_mask.resolve()),'sha256':sha(args.land_mask)} if args.land_mask else None
    provenance['water_policy']=water_policy
    if accepted_land and not args.land_mask:provenance['land_mask']={'source':'generated BA010-Coastline','accepted_for_W0':True}
    provenance['count_contract']='Count independent OSM way/relation building polygons with positive area intersection, excluding building=no. No undocumented member suppression for either provider. OSM objects are not guaranteed one-to-one physical buildings. Points: original v3 Destroyed and or_src_id=994; boundary included.'
    provenance['run_mode']='current-debug' if args.current_debug else 'history'
    if args.current_debug:
        provenance['dates']=['latest'] if args.source=='ohsome-v2' else [provenance['dates'][-1]]
        provenance['usage']='DEBUG ONLY: не довоенное состояние; не используется в выводах'
    else:provenance['usage']='snapshot diagnostics; not proof of physical pre-disaster condition'
    if args.source=='ohsome-v2':
        provenance['network_policy'].update(ohsome_version=2,ohsome_endpoint=args.ohsome_v2_root+'/extraction/features.parquet',timeout_seconds=[30,300],max_extraction_requests=len(provenance['dates']))
        provenance['script_sha256']['ohsome_v2.py']=sha(Path(__file__).with_name('ohsome_v2.py'))
    save(manifest,provenance)
    save(out/'buffers.json',buffers);save(out/'coast.json',coast)
    print('OUTPUT',out,flush=True);print('Buffers',json.dumps(buffers),flush=True)
    ap=ROOT/'data/palu/assumptions.json';sp=ROOT/'data/palu/damage/SOURCE.txt'
    if not (out/'assumptions_before.json').exists():
        shutil.copy2(ap,out/'assumptions_before.json');shutil.copy2(sp,out/'SOURCE_before.txt')
        assumptions=json.loads(ap.read_text(encoding='utf-8'))
        assumptions['coastal_land_mask_hypothesis']={'method':coast,'candidates':coast_rows,'accepted_for_metrics':accepted_land,'numerical_tolerance_m2':0.01}
        assumptions['scene_B_damage_scope']={'status':'user accepted modelling rule','replace_only':'matched original v3 Destroyed',
           'other_buildings':'geometry unchanged from A; no mark = status not established','interpretation':'нижняя оценка разрушений в рамках принятого правила; не доказанная нижняя граница потерь радиоканала',
           'variants':'B0 removal; B1 clamp(0.33*h,0.5,3); B2 clamp(0.66*h,0.5,3)', 'coastal_B0_hypothesis':coast}
        save(ap,assumptions)
        with sp.open('a',encoding='utf-8') as f:f.write('\nAccepted damage-data stage. B0/B1/B2 replace only matched Destroyed from original v3. Other buildings remain as A; absent mark = status not established. B is a lower-destruction modelling estimate, not a proven radio-loss bound. Coastal B0 preference is HYPOTHESIS, not an established cause/probability.\n')
        with sp.open('a',encoding='utf-8') as f:f.write('Coast/land mask: original 07 PALU v3 hydrography_l, BA010-Coastline. Northern C2-connected AOI component = water is HYPOTHESIS, not a labelled water polygon; see '+str(out/'coast.json')+'. Mask acceptance follows water_policy in provenance; W1 not implemented. OSM fallback: ohsome v1 elements/geometry, OSM/ODbL attribution retained in raw responses; dataset coverage is checked via metadata, not a completeness guarantee.\n')
    rows=[];endpoint=None;probes=[];metadata=None;metadata_error=None
    v2=None;v2_error=None
    if not args.offline and args.source=='ohsome-v2':
        try:v2=V2Client(out/'raw',root=args.ohsome_v2_root,max_requests=len(provenance['dates']))
        except Exception as exc:v2_error=str(exc)
    if not args.offline and args.source in ['auto','overpass']:
        for url in ENDPOINTS:
            try:
                old=request('[out:json][timeout:180][date:"2018-09-27T23:59:59Z"];node(1);out meta;',url,out/'raw')
                nodes=[n for n in old['elements'] if n.get('id')==1 and n.get('type')=='node']
                if not nodes or nodes[0].get('timestamp','9999')>DATES[0]:raise ValueError('Historical protocol probe failed')
                endpoint=url;probes.append({'endpoint':url,'status':'accepted','node':nodes[0]});break
            except Exception as exc:probes.append({'endpoint':url,'status':'failed','error':str(exc)})
            print('probe',probes[-1],flush=True)
    if not args.offline and args.source in ['auto','ohsome']:
        try:
            metadata=client.get_json(OHSOME+'/metadata',kind='metadata',cache=False)
            save(out/'ohsome_metadata.json',metadata)
        except Exception as exc:metadata_error=type(exc).__name__+': '+str(exc)
    save(out/'history_probes.json',{'overpass':probes,'ohsome_metadata_error':metadata_error})
    full=box(min(s.bounds[0] for s in squares.values())-400,min(s.bounds[1] for s in squares.values())-400,
             max(s.bounds[2] for s in squares.values())+400,max(s.bounds[3] for s in squares.values())+400)
    geographic=gpd.GeoSeries([full],crs=32750).to_crs(4326).iloc[0];west,south,east,north=geographic.bounds
    for date in provenance['dates']:
        provider=None
        frame=None;error='Network probe unavailable' if not args.offline else 'Offline run; no OSM query attempted'
        if v2_error:error=v2_error
        if v2 is not None:
            try:frame=v2.snapshot(date,(west,south,east,north));error=None;provider='ohsome_v2'
            except Exception as exc:
                error=str(exc)
                save(out/'raw'/('v2_failure_'+date.replace(':','-')+'_'+datetime.now(timezone.utc).strftime('%H%M%S%f')+'.json'),{'date':date,'error':error})
        if endpoint:
            try:
                query=f'[out:json][timeout:180][date:"{date}"];(way["building"]({south},{west},{north},{east});relation["building"]({south},{west},{north},{east}););(._;>;);out meta;'
                raw=request(query,endpoint,out/'raw')
                tagged=[e for e in raw['elements'] if 'building' in e.get('tags',{})]
                if not tagged:frame=gpd.GeoDataFrame(geometry=[],crs=32750)
                else:
                    frame=ox.features._create_gdf([raw],geographic,{'building':True}).reset_index().to_crs(32750)
                    frame=frame[frame.geom_type.isin(['Polygon','MultiPolygon']) & frame.building.notna() & frame.building.ne('no')].copy()
                if not frame.geometry.is_valid.all():raise ValueError('Invalid Overpass building geometry; no silent repair')
                error=None;provider='overpass'
            except Exception as exc:
                frame=None
                error=type(exc).__name__+': '+str(exc)
                save(out/'raw'/('overpass_failure_'+date.replace(':','-')+'_'+datetime.now(timezone.utc).strftime('%H%M%S%f')+'.json'),{'date':date,'endpoint':endpoint,'error':error})
        if frame is None and metadata is not None:
            try:
                frame=ohsome_frame(client,metadata,date,(west,south,east,north));error=None;provider='ohsome_v1'
            except Exception as exc:
                error=str(error)+'; ohsome: '+type(exc).__name__+': '+str(exc)
                save(out/'raw'/('ohsome_failure_'+date.replace(':','-')+'_'+datetime.now(timezone.utc).strftime('%H%M%S%f')+'.json'),{'date':date,'error':error})
        elif frame is None and metadata_error:
            error=str(error)+'; ohsome metadata: '+metadata_error
        if frame is not None:
            if not frame.geometry.is_valid.all():
                error='Invalid building geometry; no silent repair';frame=None
            else:
                target=out/('buildings_'+date.replace(':','-')+'.geojson')
                if len(frame):frame.to_crs(4326).to_file(target,driver='GeoJSON')
                else:save(target,{'type':'FeatureCollection','features':[]})
        for cid,sq in squares.items():
            row={'candidate':cid,'date':date,'usage':provenance['usage'],'provider':provider,'land_area_km2_hypothesis':next(r['land_area_km2_hypothesis'] for r in coast_rows if r['candidate']==cid),'building_denominator':None,'height_tag_fraction':None,'point_denominator':len(point_sets[cid]),
                 'exactly_one':None,'multiple':None,'outside':None,'fraction_exactly_one':None,'fraction_multiple':None,'fraction_outside':None,
                 'fraction_at_least_one':None,'status':'unavailable','error':error}
            if frame is not None:
                b=frame[frame.geometry.intersection(sq).area>0]
                def present(col):return b[col].notna() & b[col].astype(str).str.strip().ne('') if col in b else __import__('pandas').Series(False,index=b.index)
                row.update(status='ok',building_denominator=len(b),height_tag_fraction=float((present('height')|present('building:levels')).mean()) if len(b) else None,**point_matches(point_sets[cid],b))
                row['duplicate_geometry_count']=int(b.geometry.to_wkb().duplicated().sum())
                if land_masks is not None:
                    land=land_masks[cid]
                    land_points=point_sets[cid][point_sets[cid].geometry.map(land.covers)]
                    row['land_only']={'area_m2':land.area,**point_matches(land_points,b),
                        'building_footprint_area_fraction':b.geometry.union_all().intersection(land).area/land.area}
            rows.append(row)
        save(out/'comparison.json',rows);print(date,json.dumps(rows[-3:]),flush=True)
    table=['# C1/C2/C3: OSM diagnostics', '', 'OSM dates are database snapshots, not proven pre-disaster building states.',
           'Land areas: HYPOTHESIS. Missing response is unavailable, not zero buildings.', '',
           '|Candidate|Date UTC|Provider|Buildings (OSM objects)|Destroyed 994: one/multiple/outside|Match fraction|Height fraction|Land km2 (hypothesis)|Status|',
           '|---|---|---|---:|---|---:|---:|---:|---|']
    table.insert(2,provenance['usage'])
    if water_policy.get('baseline')=='W0':table.insert(2,'W0: '+water_policy['W0']['report_label'])
    for r in rows:
        def fmt(value):return '—' if value is None else f'{value:.4f}' if isinstance(value,float) else str(value)
        table.append('|'+ '|'.join(fmt(v) for v in [r['candidate'],r['date'],r['provider'],r['building_denominator'],
            '/'.join(fmt(r[k]) for k in ['exactly_one','multiple','outside']),r['fraction_at_least_one'],r['height_tag_fraction'],r['land_area_km2_hypothesis'],r['status']])+'|')
    (out/'COMPARISON.md').write_text('\n'.join(table)+'\n',encoding='utf-8')
    fig,axes=plt.subplots(1,3,figsize=(15,4))
    for cid in squares:
        cr=[r for r in rows if r['candidate']==cid]
        for ax,key,title in zip(axes,['building_denominator','fraction_at_least_one','height_tag_fraction'],['OSM building objects','Destroyed 994 match fraction','Height tag fraction']):
            ax.plot(range(len(cr)),[float('nan') if r[key] is None else r[key] for r in cr],marker='o',label=cid)
            ax.set_title(title);ax.set_xticks(range(len(cr)),[r['date'][:10] for r in cr],rotation=30);ax.legend()
    if not any(r['status']=='ok' for r in rows):fig.suptitle('OSM data unavailable — no measured values')
    fig.tight_layout();fig.savefig(out/'osm_comparison.png',dpi=150);plt.close(fig)
    print('DONE',out,flush=True)

if __name__=='__main__':main()
