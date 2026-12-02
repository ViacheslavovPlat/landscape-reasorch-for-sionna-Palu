"""Synthetic protocol/geometry tests only, never substitutes for downloaded OSM."""
import sys
from pathlib import Path
import json
import pytest
import geopandas as gpd
from shapely.geometry import box, Point, mapping
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import osm_history_http as http
from palu_land_mask import load_land_mask, land_sample_mask


def metadata():
    return {'extractRegion': {'spatialExtent': mapping(box(-180, -90, 180, 90)),
        'temporalExtent': {'fromTimestamp': '2007-10-08T00:00:00Z', 'toTimestamp': '2026-07-27T09:00Z'}}}


def test_coverage_indonesia_2018_but_not_now():
    http.check_coverage(metadata(), '2018-09-27T23:59:59Z', (119, -1, 120, 0))
    with pytest.raises(ValueError, match='no date substitution'):
        http.check_coverage(metadata(), '2026-11-11T00:00:00Z', (119, -1, 120, 0))


def test_ohsome_parameters_and_full_geometry():
    class Client:
        def get_json(self, url, params, **kwargs):
            assert url.endswith('/elements/geometry')
            assert params['clipGeometry'] == 'false'
            assert params['properties'] == 'tags'
            assert params['filter'] == 'building=* and geometry:polygon'
            assert params['bboxes'] == '119,-1,120,0'
            return {'type': 'FeatureCollection', 'features': [{'type': 'Feature',
                'geometry': mapping(box(118.9, -0.9, 119.1, -0.8)),
                'properties': {'building': 'yes', 'height': 'None'}}]}
    frame = http.ohsome_frame(Client(), metadata(), '2018-10-10T23:59:59Z', (119, -1, 120, 0))
    assert len(frame) == 1 and frame.height.iloc[0] == 'None'
    assert frame.to_crs(4326).total_bounds[0] < 119  # not clipped to bbox


def test_empty_geometry_is_valid_zero():
    assert len(http.geometry_frame({'features': []})) == 0


def test_forbidden_stops_further_requests(tmp_path, monkeypatch):
    calls = []
    class Forbidden:
        status_code = 403
        headers = {}
        text = 'You do not have permission to access this resource.'
        def raise_for_status(self):
            raise http.requests.HTTPError('403 Forbidden')
    def request(*args, **kwargs):
        calls.append(kwargs)
        return Forbidden()
    monkeypatch.setattr(http.requests, 'request', request)
    client = http.HistoryHTTP(tmp_path)
    with pytest.raises(http.requests.HTTPError):
        client.get_json('https://example.invalid', {'time': '2018-09-27'})
    with pytest.raises(PermissionError, match='previously returned HTTP 403'):
        client.get_json('https://example.invalid', {'time': '2018-10-10'})
    assert len(calls) == 1
    assert 'permission' in json.loads(next(tmp_path.glob('*.request.json')).read_text())['response_body']


def test_http_failures_have_distinct_logs_and_pause(tmp_path, monkeypatch):
    calls = []; sleeps = []
    def fail(*args, **kwargs):
        calls.append(kwargs)
        raise http.requests.ConnectTimeout('synthetic timeout')
    monkeypatch.setattr(http.requests, 'request', fail)
    monkeypatch.setattr(http.time, 'sleep', sleeps.append)
    client = http.HistoryHTTP(tmp_path)
    for _ in range(2):
        with pytest.raises(http.requests.ConnectTimeout):
            client.get_json('https://example.invalid', {'data': 'query'})
    logs = list(tmp_path.glob('*.request.json'))
    assert len(logs) == 2 and len(sleeps) == 1 and sleeps[0] > 4
    assert all(c['timeout'] == (30, 240) for c in calls)
    assert all('synthetic timeout' in json.loads(p.read_text())['error'] for p in logs)


def test_http_success_cache_and_retry_after(tmp_path, monkeypatch):
    sleeps = []; calls = []
    class Response:
        status_code = 200
        headers = {'Retry-After': '12'}
        def raise_for_status(self): pass
        def json(self): return {'elements': []}
    def request(*a, **kw):
        calls.append(kw)
        return Response()
    monkeypatch.setattr(http.requests, 'request', request)
    monkeypatch.setattr(http.time, 'sleep', sleeps.append)
    client = http.HistoryHTTP(tmp_path)
    client.get_json('https://example.invalid', {'data': 'a'})
    client.get_json('https://example.invalid', {'data': 'a'})
    client.get_json('https://example.invalid', {'data': 'b'})
    assert len(calls) == 2 and sleeps[0] > 11


def test_land_mask_roundtrip_and_receiver_selection(tmp_path):
    square = box(818000, 9901000, 819000, 9902000)
    land = box(818000, 9901000, 818500, 9902000)
    path = tmp_path / 'mask.geojson'
    gpd.GeoDataFrame({'candidate': ['C1']}, geometry=[land], crs=32750).to_crs(4326).to_file(path)
    mask = load_land_mask(path, {'C1': square})['C1']
    points = gpd.GeoDataFrame(geometry=[Point(818100, 9901500), Point(818750, 9901500)], crs=32750)
    assert land_sample_mask(points, mask).tolist() == [True, False]
    with pytest.raises(ValueError, match='EPSG:32750'):
        land_sample_mask(points.to_crs(4326), mask)


def test_invalid_land_mask_rejected(tmp_path):
    path = tmp_path / 'bad.geojson'
    gpd.GeoDataFrame({'candidate': ['C1']}, geometry=[box(0, 0, 3, 3)], crs=32750).to_file(path)
    with pytest.raises(ValueError, match='outside candidate'):
        load_land_mask(path, {'C1': box(0, 0, 1, 1)})
