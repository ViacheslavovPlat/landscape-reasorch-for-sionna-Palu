"""Protocol, credential handling and real Parquet parsing using synthetic fixtures."""
import sys
from pathlib import Path
from datetime import datetime, timezone
from io import BytesIO
import json
import pytest
import pyarrow as pa
import pyarrow.parquet as pq
from shapely.geometry import box
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import ohsome_v2 as v2


def parquet(clipped=False):
    table=pa.table({'geom':[box(119.8,-.9,119.81,-.89).wkb],
        'tags':pa.array([[('building','yes'),('height','None')]],type=pa.map_(pa.string(),pa.string())),
        'osm_type':['way'],'osm_id':[1],'clipped':[clipped],
        'edit_timestamp':[datetime(2018,1,1,tzinfo=timezone.utc)],
        'valid_to_timestamp':[datetime(2020,1,1,tzinfo=timezone.utc)]})
    buf=BytesIO();pq.write_table(table,buf);return buf.getvalue()


def test_parquet_full_geometry_and_strings(tmp_path):
    path=tmp_path/'a.parquet';path.write_bytes(parquet())
    f=v2.read_features(path,'2018-09-27T23:59:59Z')
    assert len(f)==1 and f.height.iloc[0]=='None'
    assert f.crs.to_epsg()==32750 and f.geometry.area.iloc[0]>0


def test_parquet_rejects_clipped_or_wrong_date(tmp_path):
    path=tmp_path/'a.parquet';path.write_bytes(parquet(True))
    with pytest.raises(ValueError,match='Clipped'):v2.read_features(path,'2018-09-27T23:59:59Z')
    path.write_bytes(parquet())
    with pytest.raises(ValueError,match='validity'):v2.read_features(path,'2022-01-01T00:00:00Z')


def test_missing_key_no_network(tmp_path,monkeypatch):
    monkeypatch.delenv('OHSOME_API_KEY',raising=False)
    with pytest.raises(RuntimeError,match='absent'):v2.V2Client(tmp_path)


def test_authorization_redaction_stop_and_no_redirect(tmp_path,monkeypatch):
    secret='TEST_ONLY_SYNTHETIC_SECRET'
    monkeypatch.setenv('OHSOME_API_KEY',secret);calls=[]
    class Response:
        status_code=403;headers={'x-ratelimit-remaining':'0'}
        text='Quota Exceeded '+secret
        content=text.encode()
    def post(url,**kwargs):
        calls.append(kwargs)
        assert kwargs['headers']['Authorization']==secret
        assert kwargs['allow_redirects'] is False
        assert kwargs['timeout']==(30,300)
        assert kwargs['json']['clip'] is False
        return Response()
    monkeypatch.setattr(v2.requests,'post',post)
    c=v2.V2Client(tmp_path)
    for date in ['2018-09-27T23:59:59Z','2018-10-10T23:59:59Z']:
        with pytest.raises(RuntimeError) as error:c.snapshot(date,(119,-1,120,0))
        assert secret not in str(error.value)
    assert len(calls)==1
    assert all(secret.encode() not in p.read_bytes() for p in tmp_path.iterdir())
    assert any(b'Quota Exceeded' in p.read_bytes() for p in tmp_path.iterdir())


def test_success_cached_budget_and_quota(tmp_path,monkeypatch):
    monkeypatch.setenv('OHSOME_API_KEY','SYNTHETIC_ONLY');calls=[]
    class Response:
        status_code=200;headers={'x-ratelimit-remaining':'0','x-ratelimit-reset':'later'}
        content=parquet()
    def post(*args,**kwargs):calls.append(kwargs);return Response()
    monkeypatch.setattr(v2.requests,'post',post)
    c=v2.V2Client(tmp_path)
    for _ in range(2):assert len(c.snapshot('2018-09-27T23:59:59Z',(119,-1,120,0)))==1
    with pytest.raises(RuntimeError,match='quota'):c.snapshot('2018-10-10T23:59:59Z',(119,-1,120,0))
    assert len(calls)==1
    log=json.loads(next(tmp_path.glob('*.request.json')).read_text())
    assert log['body']['aoi']==[119,-1,120,0] and log['daily_remaining']==0
