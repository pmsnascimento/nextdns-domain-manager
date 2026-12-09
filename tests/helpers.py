import json
import logging

import requests

logging.disable(logging.CRITICAL)

PROFILE = 'prof1'


def fake_response(status=200, body=None, text=None, content_type='application/json', headers=None):
    response = requests.Response()
    response.status_code = status
    if text is None:
        text = '' if body is None else json.dumps(body)
    response._content = text.encode()
    response.headers['Content-Type'] = content_type
    response.headers.update(headers or {})
    response.url = 'https://example.test'
    return response


class FakeSession:
    """Answers NextDNS requests from an in-memory profile, like requests.Session.request."""

    def __init__(self, lists=None, privacy=None, security=None, catalogs=None, analytics=None, page_size=None):
        self.headers = {}
        self.collections = {'allowlist': [], 'denylist': [], 'privacy/blocklists': [], 'privacy/natives': []}
        self.collections.update(lists or {})
        self.privacy = dict(privacy or {})
        self.security = dict(security or {})
        self.catalogs = catalogs or {}
        self.analytics = analytics or {}   # {'default': rows, 'blocked': rows}
        self.page_size = page_size
        self.calls = []
        self.fail = {}                     # (method, path) -> response

    def request(self, method, url, json=None, params=None, timeout=None):
        assert timeout
        self.calls.append((method, url, json, dict(params or {})))
        if url.startswith('https://api.nextdns.io/privacy/'):
            return fake_response(body={'data': self.catalogs[url.rsplit('/', 1)[1]]})
        path = url.split(f'/profiles/{PROFILE}/', 1)[1]
        if (method, path) in self.fail:
            return self.fail[(method, path)]

        if path == 'analytics/domains':
            return self.analytics_page(params)
        if path in ('privacy', 'security'):
            settings = self.privacy if path == 'privacy' else self.security
            if method == 'PATCH':
                settings.update(json)
                return fake_response(204)
            data = dict(settings)
            if path == 'privacy':
                data['natives'] = self.collections['privacy/natives']
                data['blocklists'] = self.collections['privacy/blocklists']
            return fake_response(body={'data': data})
        if method == 'GET':
            return fake_response(body={'data': self.collections[path]})
        if method == 'PUT':
            self.collections[path] = json
            return fake_response(204)
        if method == 'POST':
            self.collections[path].append(json)
            return fake_response(204)
        raise AssertionError((method, path))

    def analytics_page(self, params):
        rows = self.analytics.get(params.get('status'), [])
        if params.get('root') == 'true':
            rows = [{'domain': r.get('root', r['domain']), 'queries': r['queries']} for r in rows]
        size = self.page_size or len(rows) or 1
        start = int(params.get('cursor') or 0)
        cursor = str(start + size) if start + size < len(rows) else None
        return fake_response(body={'data': rows[start:start + size], 'meta': {'pagination': {'cursor': cursor}}})

    def writes(self):
        return [(m, u.split(f'/profiles/{PROFILE}/', 1)[-1], j) for m, u, j, _ in self.calls if m != 'GET']


def write_text(path, text):
    with open(path, 'w', encoding='utf-8') as file:
        file.write(text)
