"""
Finding advertising and telemetry domains that the profile still lets through.

DNS cannot tell an ad from content when both come from the same domain (YouTube serves ads and
videos from the same googlevideo.com servers), so this only looks for domains whose purpose is
ads or telemetry. It reads the profile's own analytics and scores every allowed domain on:

- its name: words such as "telemetry", "ads", "metrics" or "tracking" in its labels;
- its neighbours: other subdomains of the same root are already being blocked;
- reference lists: the domain is in one of the lists in config/reference-sources.txt or
  config/deny-sources.txt, which did not fit in the 5,000-entry denylist.

Candidates are reported for review. They are added to the denylist only with --apply, and only
those at or above --min-score.
"""
import csv
import logging
import os
import re
from dataclasses import dataclass, field

from nextdns_manager.domains import covering_domain, extract_domains
from nextdns_manager.sources import load_domains_file, load_downloaded_domains, load_source_urls, read_lines

log = logging.getLogger(__name__)

# Words that almost always mean ads or telemetry when they are a whole label part
STRONG_WORDS = frozenset({
    'ad', 'ads', 'adserver', 'adservice', 'adservices', 'adsystem', 'adtech', 'advert', 'advertising',
    'doubleclick', 'telemetry', 'tracking', 'tracker', 'trackers', 'analytics', 'metrics', 'beacon',
    'beacons', 'pixel', 'crashlytics', 'appmeasurement', 'appsflyer',
})
# Prefixes of the same families ("adsrv", "telemetrysvc", "analyticsapi"...)
STRONG_PREFIXES = ('adserv', 'adsrv', 'advert', 'telemetr', 'tracking', 'analytic', 'metric', 'doubleclick')

# Words that often, but not always, mean telemetry
WEAK_WORDS = frozenset({
    'stats', 'stat', 'statistics', 'log', 'logs', 'logging', 'logger', 'events', 'event', 'collect',
    'collector', 'insights', 'crash', 'crashes', 'sentry', 'diag', 'diagnostics', 'reporting', 'report',
    'feedback', 'usage', 'track', 'click', 'clicks', 'impression', 'impressions', 'promo', 'promotions',
    'measure', 'measurement', 'monitoring', 'vortex', 'banner', 'banners',
})

STRONG_WORD_POINTS = 3
WEAK_WORD_POINTS = 1
MAX_WORD_POINTS = 6
BLOCKED_SIBLING_POINTS = 2
REFERENCE_LIST_POINTS = 4

# Domains below this score are not reported at all
MIN_REPORT_SCORE = 3
# Default for --apply
DEFAULT_APPLY_SCORE = 5

LABEL_SEPARATORS = re.compile(r'[.\-_0-9]+')


@dataclass
class Candidate:
    domain: str
    root: str
    queries: int
    score: int = 0
    reasons: list = field(default_factory=list)


def words_in(domain):
    """The words in a domain's labels: "v10.events.data.microsoft.com" -> events, data, microsoft, com."""
    return [w for w in LABEL_SEPARATORS.split(domain.lower()) if w]


def word_score(domain):
    """Points and reasons for ad/telemetry words in the domain name."""
    points = 0
    reasons = []
    for word in dict.fromkeys(words_in(domain)):
        if word in STRONG_WORDS or word.startswith(STRONG_PREFIXES):
            points += STRONG_WORD_POINTS
            reasons.append(f'name: {word}')
        elif word in WEAK_WORDS:
            points += WEAK_WORD_POINTS
            reasons.append(f'name: {word}')
    return min(points, MAX_WORD_POINTS), reasons


def root_of(domain, root=None):
    """The registrable root NextDNS reported, or the last two labels as a fallback."""
    return root or '.'.join(domain.split('.')[-2:])


def score_candidate(candidate, blocked_roots, reference_domains):
    """Fills in candidate.score and candidate.reasons."""
    points, reasons = word_score(candidate.domain)

    if candidate.root in blocked_roots and candidate.domain != candidate.root:
        points += BLOCKED_SIBLING_POINTS
        reasons.append(f'other {candidate.root} subdomains are already blocked')

    listed = covering_domain(candidate.domain, reference_domains)
    if listed:
        points += REFERENCE_LIST_POINTS
        reasons.append('in a reference list' + ('' if listed == candidate.domain else f' (as {listed})'))

    candidate.score = points
    candidate.reasons = reasons
    return candidate


def find_candidates(allowed, blocked_roots, reference_domains, excluded, min_score=MIN_REPORT_SCORE):
    """
    Scores the allowed domains and returns those at or above min_score, best first.

    - allowed: analytics rows [{'domain', 'root', 'queries'}] for queries NextDNS let through
    - blocked_roots: roots that have at least one blocked subdomain
    - reference_domains: domains from reference lists
    - excluded: domains never to suggest (allowlist entries, ignore file); covers subdomains
    """

    candidates = []
    for row in allowed:
        domain = (row.get('domain') or '').lower().rstrip('.')
        if not domain or covering_domain(domain, excluded):
            continue
        candidate = Candidate(domain, root_of(domain, row.get('root')), int(row.get('queries') or 0))
        score_candidate(candidate, blocked_roots, reference_domains)
        if candidate.score >= min_score:
            candidates.append(candidate)

    candidates.sort(key=lambda c: (-c.score, -c.queries, c.domain))
    return candidates


def load_reference_domains(paths):
    """Domains from config/reference-sources.txt and config/deny-sources.txt, as a set."""
    urls = load_source_urls(paths.reference_sources_file) + load_source_urls(paths.list_spec('denylist').sources_file)
    urls = list(dict.fromkeys(urls))
    if not urls:
        return set()
    return set(load_downloaded_domains(urls, paths.output('cache', 'reference')))


def load_excluded_domains(client, paths):
    """Domains never to suggest: the profile's allowlist, config/allow-domains.txt and config/discover-ignore.txt."""
    excluded = set(load_domains_file(paths.list_spec('allowlist').domains_file))
    excluded.update(d for line in read_lines(paths.discover_ignore_file) for d in extract_domains(line))
    allowlist = client.get_collection('allowlist')
    if allowlist is None:
        return None
    excluded.update(entry['id'] for entry in allowlist if entry.get('active', True))
    return excluded


def discover(client, paths, since='-7d', device=None, max_domains=5000, use_reference_lists=True):
    """Reads the profile's analytics and returns the scored candidates, or None if the API failed."""
    log.info('Reading allowed domains since %s%s', since, f' for device {device}' if device else '')
    allowed = client.domain_analytics(status='default', since=since, device=device, max_items=max_domains)
    blocked = client.domain_analytics(status='blocked', root=True, since=since, device=device, max_items=max_domains)
    excluded = load_excluded_domains(client, paths)
    if allowed is None or blocked is None or excluded is None:
        return None

    blocked_roots = {row.get('root') or row.get('domain') for row in blocked}
    reference = load_reference_domains(paths) if use_reference_lists else set()
    log.info('%d allowed domains, %d roots with blocked queries, %d reference domains, %d excluded',
             len(allowed), len(blocked_roots), len(reference), len(excluded))
    return find_candidates(allowed, blocked_roots, reference, excluded)


def write_candidates_csv(candidates, path):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='') as file:
        writer = csv.writer(file)
        writer.writerow(['domain', 'root', 'queries', 'score', 'reasons'])
        for c in candidates:
            writer.writerow([c.domain, c.root, c.queries, c.score, '; '.join(c.reasons)])
    log.info('Wrote %d candidates to [%s]', len(candidates), path)


def print_candidates(candidates, limit=50):
    if not candidates:
        print('No new ad or telemetry candidates found.')
        return
    print(f"{'score':>5}  {'queries':>8}  domain  (reasons)")
    for c in candidates[:limit]:
        print(f"{c.score:>5}  {c.queries:>8}  {c.domain}  ({'; '.join(c.reasons)})")
    if len(candidates) > limit:
        print(f'... and {len(candidates) - limit} more in the CSV file')
