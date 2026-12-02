"""G0: check v2 health and metadata, without persisting the API key."""
import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import requests

ROOT = Path(__file__).resolve().parents[1]
BASE = 'https://api.heigit.org/ohsome-api/v2'


def redact(value, secret):
    for token in {secret, quote(secret, safe=''), json.dumps(secret)[1:-1]}:
        if token:
            value = value.replace(token, '[REDACTED]')
    return value


def main():
    out = ROOT / 'output' / ('ohsome_g0_' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '_' + uuid4().hex[:8])
    out.mkdir(parents=True)
    secret = os.environ.get('OHSOME_API_KEY', '').strip()
    report = {'created_utc': datetime.now(timezone.utc).isoformat(), 'api_root': BASE,
              'key_present': bool(secret), 'requests': [], 'status': 'FAIL'}
    if secret:
        for index, name in enumerate(('health', 'metadata')):
            if index:
                time.sleep(5)
            item = {'endpoint': name, 'started_utc': datetime.now(timezone.utc).isoformat()}
            try:
                response = requests.get(BASE + '/' + name, headers={'Authorization': secret},
                                        timeout=(30, 240), allow_redirects=False)
                item['http_status'] = response.status_code
                # Only redacted text is stored; response headers can contain credentials/cookies.
                body = redact(response.text, secret)
                raw = body.encode('utf-8')
                (out / (name + '.response.txt')).write_bytes(raw)
                item['response_sha256_redacted'] = hashlib.sha256(raw).hexdigest()
                item['quota_remaining'] = redact(response.headers.get('x-ratelimit-remaining', ''), secret)
                item['quota_reset'] = redact(response.headers.get('x-ratelimit-reset', ''), secret)
                if response.status_code != 200:
                    item['error'] = 'HTTP ' + str(response.status_code) + '; stopped without retry or redirect'
                    report['requests'].append(item)
                    break
                report['requests'].append(item)
            except Exception as exc:
                item['error'] = redact(type(exc).__name__ + ': ' + str(exc), secret)
                report['requests'].append(item)
                break
        if len(report['requests']) == 2 and all(x.get('http_status') == 200 for x in report['requests']):
            report['status'] = 'PASS'
    else:
        report['error'] = 'OHSOME_API_KEY missing from this process; no request sent'
    (out / 'access_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('API status:', report['status'])
    print('Key present:', report['key_present'])
    print('Report:', out / 'access_report.json')
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
