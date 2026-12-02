"""Offline sensitivity with full G1 footprints; no OSM calls or coverage modelling."""
from pathlib import Path
import sys,json,hashlib,contextlib,io
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import g2_batch_strata as original
from ohsome_v2 import read_features
out=ROOT/'output'/('palu_g2_buffer_metrics_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'));out.mkdir()
g1=ROOT/'output/palu_C3_G1_20261117T221704875389Z_90c0d654/features.parquet'
full=read_features(g1,'2018-09-27T23:59:59Z')
original.batch_polygons=lambda name: full.copy() if name=='buildings' else (_ for _ in ()).throw(ValueError(name))
results=[]
for width in (9.5,10,10.5):
 dest=out/str(width);sys.argv=['g2_batch_strata','--output',str(dest),'--building-buffer-m',str(width)]
 with contextlib.redirect_stdout(io.StringIO()): original.main()
 p=dest/'summary.json';r=json.loads(p.read_text(encoding='utf8'));r['status']='PARTIAL: exploratory data comparison, no G2 acceptance';r['assumptions']['building_source']='complete G1 footprints; wrapper replaces original clipped batch loader';p.write_text(json.dumps(r,ensure_ascii=False,indent=2),encoding='utf8');results.append({'buffer_m':width,**r['overall'],'slope_groups':r['slopes']})
report={'status':'PARTIAL','created_utc':datetime.now(timezone.utc).isoformat(),'purpose':'boundary sensitivity only; water/vegetation masks remain unvalidated; no scene mask applied','results':results}
(out/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
files=[Path(__file__),ROOT/'scripts/g2_batch_strata.py',g1,ROOT/'decisions.json']+list(out.rglob('*.json'))
(out/'sha256.json').write_text(json.dumps({str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},indent=2),encoding='utf8')
print(out);print(json.dumps(report,indent=2))
