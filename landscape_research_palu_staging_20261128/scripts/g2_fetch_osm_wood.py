"""Fetch OSM woodland for C3 + buffer without saving credentials."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4
import geopandas as gpd
import requests
from shapely.geometry import box
from ohsome_v2 import redact

ROOT=Path(__file__).resolve().parents[1]

def main():
    out=ROOT/'output'/('palu_g2_osm_wood_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'_'+uuid4().hex[:8]);out.mkdir(parents=True)
    key=os.environ.get('OHSOME_API_KEY','').strip()
    report={'status':'FAIL','key_present':bool(key),'timestamp_utc':datetime.now(timezone.utc).isoformat()}
    try:
        if not key:raise RuntimeError('OHSOME_API_KEY отсутствует; запрос не отправлен')
        d=json.loads((ROOT/'decisions.json').read_text(encoding='utf-8'));b=d['buffer_B_m']
        geom=box(817000-b,9901000-b,818000+b,9902000+b)
        bounds=list(gpd.GeoSeries([geom],crs=32750).to_crs(4326).total_bounds)
        body={'aoi':bounds,'time':'2018-09-27T23:59:59Z','filter':'(natural=wood or landuse=forest) and geometry:polygon','clip':False}
        report['request']=body
        response=requests.post('https://api.heigit.org/ohsome-api/v2/extraction/features.parquet',json=body,headers={'Authorization':key},timeout=(30,300),allow_redirects=False)
        report['http_status']=response.status_code
        if response.status_code!=200:
            (out/'error.txt').write_text(redact(response.text,key),encoding='utf-8');raise RuntimeError('HTTP '+str(response.status_code)+'; остановка')
        content=response.content
        if key.encode() in content:raise RuntimeError('Ключ обнаружен в ответе; сохранение отменено')
        if not content.startswith(b'PAR1'):raise RuntimeError('Ответ не является Parquet')
        import pyarrow.parquet as pq
        path=out/'wood.parquet';path.write_bytes(content);table=pq.read_table(path)
        required={'geom','tags','clipped'}
        if not required.issubset(table.column_names):raise ValueError('Неожиданная схема ответа')
        if any(x is not False for x in table['clipped'].to_pylist()):raise ValueError('Ответ содержит обрезанную геометрию')
        report.update(status='PASS',features=table.num_rows,sha256=hashlib.sha256(content).hexdigest())
    except Exception as exc:report['error']=redact(type(exc).__name__+': '+str(exc),key)
    (out/'provenance.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('OSM лес:',report['status']);print('OUTPUT',out)
    if report['status']!='PASS':print(report['error'])
    return 0 if report['status']=='PASS' else 1
if __name__=='__main__':raise SystemExit(main())
