"""Sequential cached HTTP for Overpass and ohsome v1; no optional SDK."""
import hashlib
import json
import time
from uuid import uuid4
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import geopandas as gpd
import requests
from shapely.geometry import box, shape

OHSOME = 'https://api.ohsome.org/v1'


def write_json(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')


def utc(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Timestamp must include timezone')
    return result


class HistoryHTTP:
    def __init__(self, folder, pause=5.0):
        if pause < 5:
            raise ValueError('Minimum inter-request pause is 5 seconds (client policy)')
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.pause = pause
        self.next_request = 0.0
        self.denied_endpoints = set()

    def get_json(self, endpoint, params=None, method='GET', kind='overpass', cache=True):
        key = hashlib.sha256(json.dumps([endpoint, params, method], sort_keys=True).encode()).hexdigest()
        path = self.folder / (key + '.json')
        if cache and path.exists():
            return json.loads(path.read_text(encoding='utf-8'))
        if endpoint in self.denied_endpoints:
            raise PermissionError('No further network requests this run: endpoint previously returned HTTP 403: ' + endpoint)
        delay = self.next_request - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        if not cache:
            path = self.folder / (key + '.' + stamp + '.json')
        log = {'endpoint': endpoint, 'parameters': params, 'method': method,
               'started_utc': stamp, 'timeouts_seconds': [30, 240]}
        response = None
        retry_after = self.pause
        try:
            kwargs = {'data' if method == 'POST' else 'params': params}
            response = requests.request(method, endpoint, timeout=(30, 240),
                headers={'User-Agent': 'PaluSceneStudy/1.1 (OSM history diagnostics)'}, **kwargs)
            log['http_status'] = response.status_code
            if response.status_code == 403:
                self.denied_endpoints.add(endpoint)
            if response.headers.get('Retry-After'):
                value = response.headers['Retry-After']
                log['retry_after'] = value
                try:
                    retry_after = max(retry_after, float(value))
                except ValueError:
                    try:
                        retry_after = max(retry_after, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
                    except (ValueError, TypeError):
                        pass
            response.raise_for_status()
            obj = response.json()
            if kind == 'overpass' and ('remark' in obj or not isinstance(obj.get('elements'), list)):
                raise ValueError('Partial/invalid Overpass response: ' + str(obj.get('remark')))
            if kind == 'geometry' and (obj.get('type') != 'FeatureCollection' or not isinstance(obj.get('features'), list)):
                raise ValueError('ohsome did not return a GeoJSON FeatureCollection')
            write_json(path, obj)
            log['response_file'] = path.name
            log['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
            return obj
        except Exception as exc:
            log['error'] = type(exc).__name__ + ': ' + str(exc)
            if response is not None:
                log['response_body'] = response.text
            raise
        finally:
            self.next_request = time.monotonic() + retry_after
            log['ended_utc'] = datetime.now(timezone.utc).isoformat()
            write_json(self.folder / (key + '.' + stamp + '.' + uuid4().hex + '.request.json'), log)


def check_coverage(metadata, date, bounds):
    region = metadata['extractRegion']
    extent = region['temporalExtent']
    if not utc(extent['fromTimestamp']) <= utc(date) <= utc(extent['toTimestamp']):
        raise ValueError(f'ohsome date {date} outside available interval {extent}; no date substitution')
    if not shape(region['spatialExtent']).covers(box(*bounds)):
        raise ValueError('Query bbox outside ohsome spatial coverage')


def ohsome_frame(client, metadata, date, bounds):
    check_coverage(metadata, date, bounds)
    params = {'bboxes': ','.join(map(str, bounds)), 'time': date,
              'filter': 'building=* and geometry:polygon', 'properties': 'tags',
              'clipGeometry': 'false', 'timeout': '180'}
    raw = client.get_json(OHSOME + '/elements/geometry', params, method='POST', kind='geometry')
    return geometry_frame(raw)


def geometry_frame(raw):
    features = raw['features']
    if not features:
        return gpd.GeoDataFrame(geometry=[], crs=32750)
    frame = gpd.GeoDataFrame.from_features(features, crs=4326).to_crs(32750)
    if 'building' not in frame:
        raise ValueError('ohsome properties=tags response has no building field')
    if not frame.geom_type.isin(['Polygon', 'MultiPolygon']).all() or not frame.geometry.is_valid.all():
        raise ValueError('Invalid/non-polygon ohsome building geometry; not repaired silently')
    return frame[frame.building.notna() & frame.building.ne('no')].copy()
