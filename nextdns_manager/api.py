"""A small client for the NextDNS API (https://docs.nextdns.io/)."""
import logging
import time

import requests

log = logging.getLogger(__name__)

API_ROOT = 'https://api.nextdns.io'

# Per profile, NextDNS allows 300 reads and 60 writes per minute, shared by every caller.
REQUEST_TIMEOUT_SECONDS = 30
MAX_RETRIES = 5
RETRY_BASE_DELAY_SECONDS = 2

# Largest page size for logs and analytics
MAX_PAGE_SIZE = 1000


class ApiError(Exception):
    """A request that NextDNS refused or that could not be completed."""


def error_codes(response):
    """Returns the error codes in a NextDNS response body. NextDNS can answer 200 with errors."""
    try:
        body = response.json()
    except ValueError:
        return []
    if not isinstance(body, dict):
        return []
    return [e.get('code', 'unknown') if isinstance(e, dict) else str(e) for e in body.get('errors') or []]


def retry_delay(response, attempt, base_delay=RETRY_BASE_DELAY_SECONDS):
    """Seconds to wait before a retry: the server's Retry-After if numeric, otherwise exponential backoff."""
    if response is not None:
        retry_after = response.headers.get('Retry-After', '')
        if retry_after.isdigit():
            return int(retry_after)
    return base_delay * (2 ** attempt)


class NextDnsClient:
    """
    Talks to one NextDNS profile.

    Every request is retried on rate limits (429), server errors (5xx), timeouts and connection
    errors. Methods return None (or False) when a request finally fails; the reason is logged.
    """

    def __init__(self, api_key, profile_id, session=None, sleep=time.sleep):
        self.profile_id = profile_id
        self.session = session or requests.Session()
        self.session.headers.update({'X-Api-Key': api_key, 'Content-Type': 'application/json'})
        self._sleep = sleep

    # -- low level ---------------------------------------------------------

    def profile_url(self, path):
        return f'{API_ROOT}/profiles/{self.profile_id}/{path}'

    def request(self, method, url, payload=None, params=None):
        """Sends one request. Returns the response, or None if it failed."""

        for attempt in range(MAX_RETRIES + 1):
            response = None
            try:
                log.debug('%s %s %s', method, url, params or '')
                response = self.session.request(method, url, json=payload, params=params,
                                                timeout=REQUEST_TIMEOUT_SECONDS)
                if response.status_code == 429 or response.status_code >= 500:
                    reason = f'HTTP {response.status_code}'
                elif response.status_code >= 400:
                    codes = ', '.join(error_codes(response)) or response.text[:200]
                    log.error('%s %s failed: HTTP %d (%s)', method, url, response.status_code, codes)
                    return None
                elif error_codes(response):
                    log.error('%s %s was not applied: %s', method, url, ', '.join(error_codes(response)))
                    return None
                else:
                    return response
            except (requests.ConnectionError, requests.Timeout) as error:
                reason = type(error).__name__
            except requests.RequestException as error:
                log.error('%s %s failed: %s', method, url, error)
                return None

            if attempt < MAX_RETRIES:
                delay = retry_delay(response, attempt)
                log.warning('%s %s: %s, retry %d of %d in %ss', method, url, reason, attempt + 1, MAX_RETRIES, delay)
                self._sleep(delay)

        log.error('%s %s: gave up after %d retries', method, url, MAX_RETRIES)
        return None

    def get_data(self, url, params=None):
        """GETs a resource and returns its "data" member, or None on failure."""
        response = self.request('GET', url, params=params)
        if response is None:
            return None
        return response.json().get('data')

    def get_pages(self, url, params=None, max_items=None):
        """
        GETs every page of a paginated resource (logs, analytics) and returns all items,
        or None on failure. Stops after `max_items` items when given.
        """

        params = dict(params or {})
        params.setdefault('limit', MAX_PAGE_SIZE)
        items = []
        while True:
            response = self.request('GET', url, params=params)
            if response is None:
                return None
            body = response.json()
            items.extend(body.get('data') or [])
            cursor = ((body.get('meta') or {}).get('pagination') or {}).get('cursor')
            if not cursor or (max_items and len(items) >= max_items):
                return items[:max_items] if max_items else items
            params['cursor'] = cursor

    # -- profile collections (allowlist, denylist, privacy/blocklists, privacy/natives) --

    def get_collection(self, name):
        return self.get_data(self.profile_url(name))

    def replace_collection(self, name, entries):
        """Replaces a whole collection with one PUT (one write, whatever its size)."""
        return self.request('PUT', self.profile_url(name), payload=entries) is not None

    def add_to_collection(self, name, entry):
        return self.request('POST', self.profile_url(name), payload=entry) is not None

    # -- settings ----------------------------------------------------------

    def get_settings(self, section):
        """Returns a settings object such as "privacy" or "security"."""
        return self.get_data(self.profile_url(section))

    def update_settings(self, section, changes):
        return self.request('PATCH', self.profile_url(section), payload=changes) is not None

    def get_catalog(self, name):
        """Returns what NextDNS offers for "blocklists" or "natives" (not profile-specific)."""
        return self.get_data(f'{API_ROOT}/privacy/{name}')

    # -- analytics ---------------------------------------------------------

    def domain_analytics(self, status=None, root=False, since=None, device=None, max_items=None):
        """Returns [{'domain', 'root', 'queries'}, ...] for the profile, busiest first."""
        params = {}
        if status:
            params['status'] = status
        if root:
            params['root'] = 'true'
        if since:
            params['from'] = since
        if device:
            params['device'] = device
        return self.get_pages(self.profile_url('analytics/domains'), params, max_items)
