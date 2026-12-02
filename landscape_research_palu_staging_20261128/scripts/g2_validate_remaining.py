"""One recorded filter-validation and control-count batch; no retries."""
from pathlib import Path
from datetime import datetime,timezone
import json,os,time
from uuid import uuid4
import requests
from ohsome_v2 import redact
ROOT=Path(__file__).resolve().parents[1]
def save(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def main():
    out=ROOT/'output'/('palu_g2_filter_remaining_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'_'+uuid4().hex[:8]);out.mkdir(parents=True)
    prior=json.loads((ROOT/'output/palu_g2_batch_plan_20261123/osm_batch_spec.json').read_text(encoding='utf-8'))
    filters=prior['filters'];date=prior['time'];aoi=prior['aoi'];base=prior['base_url'].rstrip('/')
    # Four validations + two control counts; schema-confirmed API path differs from prior prose.
    jobs=[{'kind':'validate','name':k,'url':base+'/filter/validation','body':{'filter':v}} for k,v in filters.items()]
    jobs=jobs[1:]  # Buildings already validated HTTP 200 with empty body; no retry.
    jobs += [{'kind':'count','name':k,'url':base+'/stats/features/count.json','body':{'aoi':aoi,'time':date,'filter':k+'=*'}} for k in ['landuse','natural']]
    spec={'jobs':jobs,'starting_quota':{'extraction':246,'stats':246,'source':'last batch response headers 2026-11-23','validation_cost':'unknown until headers'},'max_requests':5,'previous_attempt':'palu_g2_filter_controls_20261123T122418525557Z_d495d870: buildings HTTP 200 empty body; parser expected JSON and stopped, no retry','no_retries':True,'status':'SPEC_RECORDED_BEFORE_REQUEST'};save(out/'spec.json',spec)
    key=os.environ.get('OHSOME_API_KEY','').strip();run={'requests':[],'status':'FAIL'}
    try:
        if not key:raise RuntimeError('OHSOME_API_KEY absent')
        for job in jobs:
            log={'kind':job['kind'],'name':job['name'],'started':datetime.now(timezone.utc).isoformat()};run['requests'].append(log);save(out/'provenance.json',run)
            try:
                r=requests.post(job['url'],json=job['body'],headers={'Authorization':key},timeout=(30,240),allow_redirects=False)
                log['http_status']=r.status_code;log['quota']={k:r.headers[k] for k in ['x-ratelimit-limit','x-ratelimit-remaining','x-ratelimit-reset','retry-after'] if k in r.headers}
                txt=redact(r.text,key);(out/(job['kind']+'_'+job['name']+'.json')).write_text(txt,encoding='utf-8')
                if r.status_code!=200:raise RuntimeError('HTTP '+str(r.status_code))
                log['response']=json.loads(txt) if txt.strip() else None;log['status']='ok'
            except Exception as e:log['status']='failed';log['error']=redact(type(e).__name__+': '+str(e),key);raise RuntimeError(log['error']) from None
            finally:save(out/'provenance.json',run)
            time.sleep(5)
        run['status']='PASS'
    except Exception as e:run['error']=redact(type(e).__name__+': '+str(e),key)
    run['finished']=datetime.now(timezone.utc).isoformat();save(out/'provenance.json',run);print('STATUS',run['status']);print('OUTPUT',out);print('REQUESTS',len(run['requests']))
    for x in run['requests']:print(x['name'],x.get('http_status'),x.get('quota'),x.get('response'))
if __name__=='__main__':main()
