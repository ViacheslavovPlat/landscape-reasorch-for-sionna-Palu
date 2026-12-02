"""Single-use G2 batch: four clipped extractions and four independent counts."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib, json, os, time, traceback
from uuid import uuid4
import pyarrow.parquet as pq
import requests
from ohsome_v2 import redact

ROOT=Path(__file__).resolve().parents[1]
SPEC=ROOT/'output/palu_g2_batch_plan_20261123/osm_batch_spec.json'

def save(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main():
    out=ROOT/'output'/('palu_g2_batch_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'_'+uuid4().hex[:8]);out.mkdir(parents=True)
    key=os.environ.get('OHSOME_API_KEY','').strip();spec=json.loads(SPEC.read_text(encoding='utf-8'))
    report={'status':'FAIL','spec_path':str(SPEC),'spec_sha256':hashlib.sha256(SPEC.read_bytes()).hexdigest(),
      'started_utc':datetime.now(timezone.utc).isoformat(),'quota_before':{'source':'user-provided HeiGIT dashboard 2026-11-23','extraction_remaining':250,'stats_remaining':250,'per_minute_each':15},
      'requests':[],'pairs':[],'warning':'Quota can change concurrently; no retries. Stop on any error. Internal output only.'}
    save(out/'spec_snapshot.json',spec)
    try:
        if not key:raise RuntimeError('OHSOME_API_KEY missing')
        if spec['planned_extraction_and_count_requests']!=8 or len(spec['request_pairs'])!=4:raise ValueError('Unexpected spec')
        for entry in spec['request_pairs']:
            counts={}
            for kind in ['extraction','count']:
                body={'aoi':spec['aoi'],'time':spec['time'],'filter':entry['filter']}
                if kind=='extraction':body['clip']=True
                url=spec['base_url'].rstrip('/')+'/'+entry[kind+'_endpoint']
                name=entry['name']+'_'+kind;log={'name':name,'endpoint':url,'body':body,'started_utc':datetime.now(timezone.utc).isoformat(),'status':'in_progress'}
                report['requests'].append(log);save(out/'provenance.json',report)
                try:
                    response=requests.post(url,json=body,headers={'Authorization':key},timeout=(30,300),allow_redirects=False)
                    log['http_status']=response.status_code
                    log['quota_headers']={k:response.headers[k] for k in ['x-ratelimit-limit','x-ratelimit-remaining','x-ratelimit-reset','retry-after'] if k in response.headers}
                    content=response.content
                    if response.status_code!=200:
                        (out/(name+'_error.txt')).write_text(redact(response.text,key),encoding='utf-8');raise RuntimeError('HTTP '+str(response.status_code)+'; batch stopped')
                    if key.encode() in content:raise RuntimeError('Secret found in response; saving aborted')
                    if kind=='extraction':
                        if not content.startswith(b'PAR1'):raise ValueError('Invalid Parquet signature')
                        path=out/(name+'.parquet');path.write_bytes(content)
                        table=pq.read_table(path);required={'geom','tags','osm_id','osm_type','clipped'}
                        if not required.issubset(table.column_names):raise ValueError('Unexpected extraction schema')
                        counts[kind]=table.num_rows
                        log['clipped_true']=sum(x is True for x in table['clipped'].to_pylist())
                    else:
                        path=out/(name+'.json');path.write_bytes(content);obj=json.loads(content);result=obj['result']
                        vals=result['value'];times=result['timestamp']
                        if len(vals)!=1 or len(times)!=1 or datetime.fromisoformat(times[0].replace('Z','+00:00'))!=datetime.fromisoformat(spec['time'].replace('Z','+00:00')):raise ValueError('Count timestamp mismatch')
                        counts[kind]=vals[0];report['api_version']=obj.get('apiVersion')
                    log.update(status='ok',sha256=hashlib.sha256(content).hexdigest(),file=path.name,object_count=counts[kind])
                except Exception as exc:
                    log.update(status='failed',error=redact(type(exc).__name__+': '+str(exc),key));raise RuntimeError(log['error']) from None
                finally:
                    log['finished_utc']=datetime.now(timezone.utc).isoformat();save(out/'provenance.json',report)
                time.sleep(5)
            pair={'name':entry['name'],'extraction_count':counts['extraction'],'stats_count':counts['count'],'equal':counts['extraction']==counts['count']}
            report['pairs'].append(pair);save(out/'provenance.json',report)
            if not pair['equal']:raise ValueError('Count mismatch: '+entry['name'])
        report['status']='PASS'
    except Exception as exc:report['error']=redact(type(exc).__name__+': '+str(exc),key)
    report['finished_utc']=datetime.now(timezone.utc).isoformat()
    report['quota_after']={'source':'last response per endpoint; dashboard required if missing or ambiguous','headers_by_request':[{'name':x['name'],'headers':x.get('quota_headers',{})} for x in report['requests']]}
    save(out/'provenance.json',report);print('BATCH',report['status']);print('REQUESTS',len(report['requests']));print('PAIRS',json.dumps(report['pairs']));print('OUTPUT',out)
    if report.get('error'):print('ERROR',report['error'])
    return 0 if report['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
