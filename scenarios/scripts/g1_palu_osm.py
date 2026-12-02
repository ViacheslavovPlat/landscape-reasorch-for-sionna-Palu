"""G1: compare raw ohsome feature extraction with count for identical bbox/date."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from uuid import uuid4

import geopandas as gpd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pyarrow.parquet as pq
import requests
from shapely.geometry import box
from ohsome_v2 import read_features, redact

ROOT = Path(__file__).resolve().parents[1]
DATE = '2018-09-27T23:59:59Z'
BASE = 'https://api.heigit.org/ohsome-api/v2'


def main():
    out = ROOT / 'output' / ('palu_C3_G1_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '_' + uuid4().hex[:8])
    out.mkdir(parents=True)
    decisions = json.loads((ROOT / 'decisions.json').read_text(encoding='utf-8'))
    (out / 'decisions.json').write_text(json.dumps(decisions, ensure_ascii=False, indent=2), encoding='utf-8')
    secret = os.environ.get('OHSOME_API_KEY', '').strip()
    report = {'status': 'FAIL', 'date_utc': DATE, 'started_utc': datetime.now(timezone.utc).isoformat(),
              'api_base': BASE, 'requests': [], 'key_present': bool(secret),
              'explanation': 'OSM database snapshot, not proof of pre-disaster physical condition'}
    try:
        if not secret:
            raise RuntimeError('OHSOME_API_KEY отсутствует; запросы не отправлены')
        b = decisions['buffer_B_m']
        square = box(817000, 9901000, 818000, 9902000)
        extended = box(817000-b, 9901000-b, 818000+b, 9902000+b)
        # Geodesic envelope contains projected square; clipping back happens only after comparison.
        bounds = list(gpd.GeoSeries([extended], crs=32750).to_crs(4326).total_bounds)
        payload = {'aoi': bounds, 'time': DATE, 'filter': 'building=* and geometry:polygon'}
        report.update(buffer_m=b, candidate='C3', bbox_wgs84=bounds, bbox_utm_m=list(extended.bounds), filter=payload['filter'])
        for i, (endpoint, filename) in enumerate([('/extraction/features.parquet', 'features.parquet'), ('/stats/features/count.json', 'stats.json')]):
            if i:
                time.sleep(5)
            body = dict(payload)
            if i == 0:
                body['clip'] = False
            response = requests.post(BASE + endpoint, json=body, headers={'Authorization': secret}, timeout=(30, 300), allow_redirects=False)
            entry = {'endpoint': endpoint, 'http_status': response.status_code, 'utc': datetime.now(timezone.utc).isoformat()}
            report['requests'].append(entry)
            if response.status_code != 200:
                (out / ('error_' + str(i) + '.txt')).write_text(redact(response.text, secret), encoding='utf-8')
                raise RuntimeError('HTTP ' + str(response.status_code) + ' on ' + endpoint + '; stopped without retry')
            content = response.content
            if secret.encode() in content:
                raise RuntimeError('Secret found in response; response not saved')
            (out / filename).write_bytes(content)
            entry['sha256'] = hashlib.sha256(content).hexdigest()
        raw_count = pq.read_metadata(out / 'features.parquet').num_rows
        stats = json.loads((out / 'stats.json').read_text(encoding='utf-8'))
        result = stats['result']
        values = result['value']; times = result['timestamp']
        if len(values) != 1 or len(times) != 1 or datetime.fromisoformat(times[0].replace('Z', '+00:00')) != datetime.fromisoformat(DATE.replace('Z', '+00:00')):
            raise ValueError('Stats response does not contain exactly requested timestamp')
        report.update(extraction_count=raw_count, stats_count=values[0], stats_timestamp=times[0], api_version=stats.get('apiVersion'))
        if raw_count != values[0]:
            raise ValueError('G1 count mismatch: extraction != stats')
        frame = read_features(out / 'features.parquet', DATE)
        local = frame[frame.geometry.intersects(extended)].copy()
        report.update(excluded_building_no=raw_count-len(frame), features_intersecting_scene=len(local),
                      extent_policy='API envelope in WGS84, full geometries; local selection is intersection with UTM scene square', status='PASS')
        fig, ax = plt.subplots(figsize=(8, 8))
        if len(local):local.plot(ax=ax, facecolor='#d9d3c7', edgecolor='#554b44', linewidth=.2)
        gpd.GeoSeries([extended], crs=32750).boundary.plot(ax=ax, color='blue', linewidth=1, label='Scene C3 + buffer')
        gpd.GeoSeries([square], crs=32750).boundary.plot(ax=ax, color='red', linewidth=1.5, label='Analysis C3')
        ax.set_title('C3: OSM buildings, 27 Sep 2018 (database snapshot)')
        ax.set_xlabel('Easting, m (EPSG:32750)');ax.set_ylabel('Northing, m (EPSG:32750)')
        ax.ticklabel_format(style='plain', useOffset=False); ax.legend(); fig.tight_layout()
        fig.savefig(out / 'buildings_map.png', dpi=160);plt.close(fig)
    except Exception as exc:
        report['status'] = 'FAIL'
        report['error'] = redact(type(exc).__name__ + ': ' + str(exc), secret)
    report['finished_utc'] = datetime.now(timezone.utc).isoformat()
    (out / 'provenance.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    (out / 'ISSUES.md').write_text('G1 ' + report['status'] + '\n\n' + report.get('error', 'Count agreement is not verification of OSM completeness or physical state.') + '\n', encoding='utf-8')
    print('G1', report['status'])
    if 'error' in report:print(report['error'])
    if 'extraction_count' in report:print('Extraction / stats:', report['extraction_count'], '/', report['stats_count'])
    print('OUTPUT', out)
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
