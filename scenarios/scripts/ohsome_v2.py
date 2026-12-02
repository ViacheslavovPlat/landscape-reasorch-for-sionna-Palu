"""Five sequential, authenticated feature snapshots; credentials never persisted."""
import hashlib
import importlib.util
import json
import os
import time
from datetime import datetime, timezone
from urllib.parse import quote
from uuid import uuid4
import geopandas as gpd
import requests
from shapely import from_wkb
from osm_history_http import utc, write_json

ROOTS = ['https://api.heigit.org/ohsome-api/v2-rc', 'https://api.heigit.org/ohsome-api/v2']


def redact(value, secret):
    for token in {secret, quote(secret, safe=''), json.dumps(secret)[1:-1]}:
        if token:
            value = value.replace(token, '[REDACTED]')
    return value


def read_features(path, date):
    # Official v2 extraction schema: geom=WKB in WGS84, tags=MAP<string,string>.
    import pyarrow.parquet as pq
    table = pq.read_table(path)
    required = {'geom', 'tags', 'osm_type', 'osm_id', 'clipped', 'edit_timestamp', 'valid_to_timestamp'}
    if not required <= set(table.column_names):
        raise ValueError('Unexpected v2 extraction schema; missing: ' + str(sorted(required-set(table.column_names))))
    records = table.to_pylist()
    output = []
    for row in records:
        tags = dict(row['tags']) if row['tags'] is not None else {}
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in tags.items()):
            raise ValueError('OSM tags must remain string values')
        if row['clipped'] is not False:
            raise ValueError('Clipped or unknown-clipping geometry in clip=false response')
        if date != 'latest':
            target = utc(date)
            if not row['edit_timestamp'] <= target < row['valid_to_timestamp']:
                raise ValueError('Response object validity does not include requested timestamp')
        geom = from_wkb(row['geom'])
        if geom is None or geom.is_empty or not geom.is_valid or geom.geom_type not in ['Polygon', 'MultiPolygon']:
            raise ValueError('Invalid/non-polygon building geometry; no repair or substitution')
        if 'building' not in tags:
            raise ValueError('Missing building tag in filtered response')
        if tags['building'] == 'no':
            continue
        item = {'geometry': geom, 'element': row['osm_type'], 'id': row['osm_id'],
                'osm_tags_json': json.dumps(tags, ensure_ascii=False)}
        # Keep metadata distinct from arbitrary OSM tag names.
        for key in ['building', 'height', 'building:levels', 'source']:
            if key in tags:
                item[key] = tags[key]
        output.append(item)
    if not output:
        return gpd.GeoDataFrame(geometry=[], crs=32750)
    frame = gpd.GeoDataFrame(output, crs=4326).to_crs(32750)
    if frame.duplicated(['element', 'id']).any():
        raise ValueError('More than one version of OSM object in single-date extraction')
    return frame


class V2Client:
    def __init__(self, folder, root=ROOTS[0], max_requests=5):
        if root not in ROOTS:
            raise ValueError('Only documented HeiGIT roots allowed; no credential forwarding')
        self.secret = os.environ.get('OHSOME_API_KEY', '').strip()
        if not self.secret:
            raise RuntimeError('OHSOME_API_KEY is absent; set it in the launching PowerShell. Do not print it.')
        if importlib.util.find_spec('pyarrow') is None:
            raise RuntimeError('pyarrow is required for Parquet; installation needs user approval')
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.max_requests = max_requests
        self.sent = 0
        self.remaining = None
        self.stopped = None
        self.next_request = 0.0

    def snapshot(self, date, bounds):
        if date != 'latest':
            utc(date)
        body = {'aoi': list(bounds), 'time': date, 'filter': 'building=* and geometry:polygon', 'clip': False}
        url = self.root + '/extraction/features.parquet'
        key = hashlib.sha256(json.dumps([url, body], sort_keys=True).encode()).hexdigest()
        cached = self.folder / (key+'.parquet')
        if cached.exists():
            return read_features(cached, date)
        if self.stopped:
            raise RuntimeError(self.stopped)
        if self.sent >= self.max_requests:
            raise RuntimeError('Local request budget exhausted; no automatic retry')
        if self.remaining is not None and self.remaining < 1:
            raise RuntimeError('Server reports no remaining daily quota; stop until reset')
        wait = self.next_request-time.monotonic()
        if wait > 0:
            time.sleep(wait)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        prefix = self.folder / (key+'.'+stamp+'.'+uuid4().hex)
        log = {'url': url, 'body': body, 'started_utc': stamp, 'timeout_seconds': [30,300],
               'authentication': 'OHSOME_API_KEY environment variable; value omitted'}
        self.sent += 1
        try:
            response = requests.post(url, json=body, headers={'Authorization': self.secret},
                                     timeout=(30,300), allow_redirects=False)
            log['http_status'] = response.status_code
            log['response_headers'] = {k:redact(v,self.secret) for k,v in response.headers.items()
                                       if k.lower() not in ['authorization','set-cookie']}
            remaining = response.headers.get('x-ratelimit-remaining')
            if remaining is not None:
                try:self.remaining=int(remaining)
                except ValueError:log['quota_header_unparsed']=remaining
            log['daily_remaining']=self.remaining
            content = response.content
            # An error page might echo a credential: full content except mandatory redaction.
            secret_bytes = self.secret.encode()
            if response.status_code != 200 or not content.startswith(b'PAR1'):
                text = redact(response.text, self.secret)
                prefix.with_suffix(prefix.suffix+'.response.txt').write_text(text,encoding='utf-8')
                if response.status_code in [401,403,429] or 300 <= response.status_code < 400:
                    self.stopped=f'ohsome v2 HTTP {response.status_code}; stopped, no retry or redirect; see raw response'
                raise RuntimeError(self.stopped or f'ohsome v2 HTTP {response.status_code}, not a Parquet response; see raw response')
            if secret_bytes in content:
                prefix.with_suffix(prefix.suffix+'.response.redacted').write_bytes(content.replace(secret_bytes,b'[REDACTED]'))
                raise RuntimeError('Credential unexpectedly present in response; redacted and not parsed')
            cached.write_bytes(content)
            log['response_file']=cached.name
            log['sha256']=hashlib.sha256(content).hexdigest()
            return read_features(cached, date)
        except Exception as exc:
            message=redact(type(exc).__name__+': '+str(exc),self.secret)
            log['error']=message
            raise RuntimeError(message) from None
        finally:
            self.next_request=time.monotonic()+5.0
            log['ended_utc']=datetime.now(timezone.utc).isoformat()
            write_json(prefix.with_suffix(prefix.suffix+'.request.json'),log)
