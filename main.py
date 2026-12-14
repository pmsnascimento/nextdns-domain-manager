# Import Section
import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import time

import requests

import lib_authentication
import lib_logger

# Global Variables

# BASE_DIR: All input and output files live next to this script, whatever the current directory is
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# API_KEY / PROFILE_ID: read from the NEXTDNS_API_KEY / NEXTDNS_PROFILE_ID environment variables
API_KEY = lib_authentication.NEXTDNS_API_KEY
PROFILE_ID = lib_authentication.NEXTDNS_PROFILE_ID

API_BASE_URL = 'https://api.nextdns.io/profiles/{}/{}'

# One entry per list type: where the domains come from, where the result goes, and which API list it feeds
LIST_CONFIGS = [
    {
        'name': 'allowlist',
        'domains_file': '00allowdomains.txt',
        'lists_file': '01allowlists.txt',
        'output_file': 'merged_allowed_domains.txt',
        'temp_dir': 'temp_allowlists',
    },
    {
        'name': 'denylist',
        'domains_file': '00blockdomains.txt',
        'lists_file': '01blocklists.txt',
        'output_file': 'merged_blocked_domains.txt',
        'temp_dir': 'temp_blocklists',
    },
]

# NextDNS limits (https://docs.nextdns.io/api-reference/profiles/domain-lists):
# at most 5,000 entries per allowlist/denylist, inactive ones included, and a JSON body of at most 1 MiB.
# Writes are also limited to 60 per minute per profile, which is why each list is sent with one PUT.
MAX_LIST_ENTRIES = 5000
MAX_BODY_BYTES = 1024 * 1024

# Native NextDNS blocklists to enable, and the catalog of the ids NextDNS offers
NATIVE_BLOCKLISTS_FILE = '02nativeblocklists.txt'
NATIVE_CATALOG_URL = 'https://api.nextdns.io/privacy/blocklists'

# MAX_RETRIES: How many times a request is retried after a rate limit, server error or network error
MAX_RETRIES = 5

# RETRY_BASE_DELAY: Seconds to wait before the first retry; doubles on each further retry
RETRY_BASE_DELAY = 2

# Timeouts in seconds, so a stalled server can never hang the run
DOWNLOAD_TIMEOUT = 60
SUBMIT_TIMEOUT = 30

# domain_pattern: a whole token that is a valid hostname. Keeps every label (including "www"),
# allows "_" in labels, and requires a TLD that is not all digits so IP addresses are rejected.
domain_pattern = re.compile(
    r'(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+'
    r'(?:[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?|xn--[a-z0-9-]{1,59})'
)

# Characters that separate a domain from the syntax around it in hosts, adblock, dnsmasq and unbound lists
TOKEN_SPLIT = re.compile(r'[\s|^"\'/=,;$:@]+')

# Inline comments: "#" at the start of a line or after whitespace
INLINE_COMMENT = re.compile(r'(^|\s)#.*$')

# Hostnames that appear in hosts files but are never real blocking targets
IGNORED_DOMAINS = {
    'localhost.localdomain', 'local', 'localhost', 'broadcasthost',
    'ip6-localhost', 'ip6-loopback', 'ip6-localnet', 'ip6-mcastprefix',
    'ip6-allnodes', 'ip6-allrouters', 'ip6-allhosts',
}


def path(name):
    """Returns the absolute path of a file next to this script."""
    return os.path.join(BASE_DIR, name)


def extract_domains(line):
    """
    Extracts every domain from one line of a domain list.

    Parameters:
    - line (str): A line from a hosts file, plain domain list, adblock list, dnsmasq or unbound config.

    Returns:
    - list: Domains found, lowercased, in the order they appear. Empty for blank lines, comments,
      adblock exception rules (@@) and lines with no domain.

    Domains are kept exactly as written: "www.example.com" stays "www.example.com",
    because NextDNS applies an entry to all of its subdomains.
    """

    line = line.strip()
    if not line or line.startswith(('#', '//', '!', '[')):
        return []

    # Adblock exception rules un-block a domain; turning them into entries would do the opposite
    if line.startswith('@@'):
        return []

    line = INLINE_COMMENT.sub('', line).lower()

    domains = []
    for token in TOKEN_SPLIT.split(line):
        token = token.strip('.')
        if token.startswith('*.'):
            token = token[2:]
        if token in IGNORED_DOMAINS:
            continue
        if domain_pattern.fullmatch(token) and len(token) <= 253:
            domains.append(token)
    return domains


def read_lines(file_path):
    """Reads a text file as lines, tolerating bad bytes. A missing file is treated as empty."""
    if not os.path.exists(file_path):
        lib_logger.log_warning(f'File not found, treating it as empty [{file_path}]')
        return []
    with open(file_path, 'r', encoding='utf-8', errors='replace') as file:
        return file.read().splitlines()


def extract_list_urls(source_file):
    """
    Extracts the list URLs from a source file.

    Only lines that start with "https://" are used, so a URL can be disabled by commenting it out.
    """

    lib_logger.log_info(f'Reading list URLs [{source_file}]')
    return [line.strip() for line in read_lines(source_file) if line.strip().startswith('https://')]


def load_domains_file(source_file):
    """Returns the domains listed in a local file (00allowdomains.txt / 00blockdomains.txt)."""

    domains = []
    for line in read_lines(source_file):
        domains.extend(extract_domains(line))
    lib_logger.log_info(f'Loaded {len(domains)} domains from [{source_file}]')
    return domains


def download_domainlists(list_urls, temp_dir):
    """
    Downloads domain lists into a fresh temporary directory.

    The directory is emptied first, so lists removed from the sources file, or that failed to
    download this time, are never submitted from an old copy.

    Returns:
    - list: Paths of the files that downloaded successfully.
    """

    lib_logger.log_info(f'Downloading {len(list_urls)} lists [{temp_dir}]')

    shutil.rmtree(temp_dir, ignore_errors=True)
    os.makedirs(temp_dir, exist_ok=True)

    downloaded = []
    for url in list_urls:
        url_hash = hashlib.md5(url.encode('utf-8')).hexdigest()
        filename = os.path.join(temp_dir, f"{url_hash}.txt")

        try:
            response = requests.get(url, timeout=DOWNLOAD_TIMEOUT)
            response.raise_for_status()

            content_type = response.headers.get('Content-Type', '')
            if 'text/html' in content_type:
                lib_logger.log_error(f'Skipped {url}: it returned a web page, not a domain list. '
                                     f'For GitHub, use the raw.githubusercontent.com URL.')
                continue

            with open(filename, 'wb') as file:
                file.write(response.content)
            downloaded.append(filename)
            lib_logger.log_info(f'Downloaded list from {url}')
        except requests.RequestException as e:
            lib_logger.log_error(f'Failed to download list from {url}: {e}')

    lib_logger.log_info(f'Finished downloading lists ({len(downloaded)} of {len(list_urls)} succeeded)')
    return downloaded


def write_domains_file(domains, output_file):
    """Writes one domain per line, so the result can be inspected before or after submitting."""
    with open(output_file, 'w', encoding='utf-8') as file:
        for domain in domains:
            file.write(domain + '\n')
    lib_logger.log_info(f'Wrote {len(domains)} domains to [{output_file}]')


def retry_delay(response, attempt):
    """Seconds to wait before a retry: the server's Retry-After if given, otherwise exponential backoff."""
    if response is not None:
        retry_after = response.headers.get('Retry-After')
        if retry_after and retry_after.isdigit():
            return int(retry_after)
    return RETRY_BASE_DELAY * (2 ** attempt)


# ---------------------------------------------------------------------------
# Building the list that will be sent
# ---------------------------------------------------------------------------

def parent_domains(domain):
    """Yields every parent of a domain: "a.b.example.com" -> "b.example.com", "example.com", "com"."""
    labels = domain.split('.')
    for i in range(1, len(labels)):
        yield '.'.join(labels[i:])


def covering_domain(domain, kept):
    """Returns the domain in `kept` that already covers `domain` (itself or a parent), or None."""
    if domain in kept:
        return domain
    for parent in parent_domains(domain):
        if parent in kept:
            return parent
    return None


def compact_domains(domains):
    """
    Removes every domain whose parent is also in the list.

    NextDNS applies an entry to the domain and all of its subdomains, so "ads.example.com"
    adds nothing when "example.com" is present, and only spends one of the 5,000 entries.

    Parameters:
    - domains (iterable): Domains in priority order (most important first). Duplicates are allowed.

    Returns:
    - list: The remaining domains, ordered by the best priority of anything each one covers,
      so a parent pulled in by a high-priority subdomain keeps that subdomain's place.
    """

    ordered = list(dict.fromkeys(domains))
    all_domains = set(ordered)
    kept = {d for d in all_domains if not any(p in all_domains for p in parent_domains(d))}

    rank = {}
    for index, domain in enumerate(ordered):
        cover = covering_domain(domain, kept)
        rank.setdefault(cover, index)
    return sorted(kept, key=rank.__getitem__)


def body_size(entries):
    """Size in bytes of the JSON body NextDNS receives for these entries."""
    return len(json.dumps(entries, separators=(',', ':')).encode('utf-8'))


def build_entries(domains, existing=None, limit=MAX_LIST_ENTRIES):
    """
    Builds the full list of entries to send with PUT, within the NextDNS limits.

    Parameters:
    - domains (list): New domains in priority order: own domains first, then each downloaded list.
    - existing (list): Entries already in the profile to keep as they are ({'id', 'active'}),
      or None to replace the list with `domains` only.
    - limit (int): Maximum number of entries (NextDNS allows 5,000 per list, inactive ones included).

    Returns:
    - tuple: (entries, number of domains left out because of the limits)
    """

    entries = [{'id': e['id'], 'active': e.get('active', True)} for e in (existing or [])][:limit]
    existing_ids = {e['id'] for e in entries}
    covered_by_existing = {e['id'] for e in entries if e['active']}

    candidates = [d for d in compact_domains(domains)
                  if d not in existing_ids and covering_domain(d, covered_by_existing) is None]

    room = limit - len(entries)
    entries.extend({'id': d, 'active': True} for d in candidates[:room])
    dropped = max(0, len(candidates) - room)

    # The size limit is 1 MiB of JSON; drop the lowest-priority new entries until it fits
    size = body_size(entries)
    while len(entries) > len(existing_ids) and size > MAX_BODY_BYTES:
        size -= body_size(entries.pop()) + 1  # the entry and its comma
        dropped += 1

    return entries, dropped


# ---------------------------------------------------------------------------
# NextDNS API
# ---------------------------------------------------------------------------

def api_errors(response):
    """Returns the error codes in a NextDNS response body (NextDNS can answer 200 with errors)."""
    try:
        body = response.json()
    except ValueError:
        return []
    if not isinstance(body, dict):
        return []
    return [e.get('code', 'unknown') if isinstance(e, dict) else str(e) for e in body.get('errors') or []]


def api_request(session, method, url, payload=None):
    """
    Sends one request to the NextDNS API.

    Retries on rate limits (429), server errors (5xx), timeouts and connection errors.

    Returns:
    - requests.Response, or None if the request failed. Failures, including errors reported
      in a 200 response, are logged with the codes from the NextDNS documentation.
    """

    for attempt in range(MAX_RETRIES + 1):
        response = None
        try:
            lib_logger.log_debug(f'{method} {url}')
            response = session.request(method, url, json=payload, timeout=SUBMIT_TIMEOUT)

            if response.status_code == 429 or response.status_code >= 500:
                reason = f'HTTP {response.status_code}'
            elif response.status_code >= 400:
                codes = ', '.join(api_errors(response)) or response.text[:200]
                lib_logger.log_error(f'{method} {url} failed: HTTP {response.status_code} ({codes})')
                return None
            else:
                codes = api_errors(response)
                if codes:
                    lib_logger.log_error(f'{method} {url} was not applied: {", ".join(codes)}')
                    return None
                return response
        except (requests.ConnectionError, requests.Timeout) as e:
            reason = type(e).__name__
        except requests.RequestException as e:
            lib_logger.log_error(f'{method} {url} failed: {e}')
            return None

        if attempt < MAX_RETRIES:
            delay = retry_delay(response, attempt)
            lib_logger.log_warning(f'{method} {url}: {reason}, retry {attempt + 1} of {MAX_RETRIES} in {delay}s')
            time.sleep(delay)

    lib_logger.log_error(f'{method} {url}: gave up after {MAX_RETRIES} retries')
    return None


def api_session():
    """A requests session that sends the API key with every request."""
    session = requests.Session()
    session.headers.update({'X-Api-Key': API_KEY, 'Content-Type': 'application/json'})
    return session


def get_entries(session, url):
    """Returns the entries of a profile collection (list, blocklists...), or None on failure."""
    response = api_request(session, 'GET', url)
    if response is None:
        return None
    return response.json().get('data', [])


def same_entries(a, b):
    """True if both lists hold the same ids with the same active state, in any order."""
    def key(entries):
        return {(e['id'], e.get('active', True)) for e in entries}
    return key(a) == key(b)


def sync_list(session, list_name, domains, replace=False):
    """
    Makes a NextDNS allowlist/denylist match the given domains with a single PUT request.

    By default the entries already in the profile are kept (including ones added by hand in the
    NextDNS app and inactive ones), and new domains fill the remaining room. With replace=True the
    list becomes exactly `domains`, so domains no longer in any source are removed.

    Returns:
    - bool: True if the list is up to date.
    """

    url = API_BASE_URL.format(PROFILE_ID, list_name)

    current = get_entries(session, url)
    if current is None:
        return False

    entries, dropped = build_entries(domains, existing=None if replace else current)
    if dropped:
        lib_logger.log_warning(f'{dropped} domains were left out of the {list_name}: NextDNS allows '
                               f'{MAX_LIST_ENTRIES} entries per list. Prefer the native NextDNS blocklists '
                               f'(02nativeblocklists.txt) for large lists.')

    if same_entries(current, entries):
        lib_logger.log_info(f'The {list_name} is already up to date ({len(current)} entries), nothing sent')
        return True

    lib_logger.log_info(f'Replacing the {list_name}: {len(current)} -> {len(entries)} entries')
    return api_request(session, 'PUT', url, entries) is not None


def sync_native_blocklists(session, blocklist_ids):
    """
    Adds the given NextDNS blocklists (ids from the NextDNS catalog) to the profile.

    Only adds: blocklists already enabled in the profile are never removed.

    Returns:
    - bool: True if every blocklist is enabled.
    """

    if not blocklist_ids:
        return True

    url = API_BASE_URL.format(PROFILE_ID, 'privacy/blocklists')
    current = get_entries(session, url)
    if current is None:
        return False

    enabled = {e['id'] for e in current}
    ok = True
    for blocklist_id in blocklist_ids:
        if blocklist_id in enabled:
            continue
        lib_logger.log_info(f'Enabling NextDNS blocklist [{blocklist_id}]')
        if api_request(session, 'POST', url, {'id': blocklist_id}) is None:
            ok = False
    return ok


def print_native_catalog(session):
    """Prints the blocklists NextDNS offers, so their ids can be copied into 02nativeblocklists.txt."""
    catalog = get_entries(session, NATIVE_CATALOG_URL)
    if catalog is None:
        return False
    for item in sorted(catalog, key=lambda b: b.get('id', '')):
        entries = item.get('entries')
        size = f'{entries} domains' if entries is not None else ''
        print(f"{item.get('id', ''):40} {item.get('name', '')}  {size}".rstrip())
    return True


# ---------------------------------------------------------------------------
# Running
# ---------------------------------------------------------------------------

def load_native_blocklist_ids(source_file):
    """Reads NextDNS blocklist ids, one per line. "#" starts a comment."""
    ids = []
    for line in read_lines(source_file):
        value = INLINE_COMMENT.sub('', line).strip().lower()
        if value:
            ids.append(value)
    return ids


def build_domains(config):
    """
    Collects the domains for one list type and writes them to its merged_*.txt file.

    Returns:
    - list: Domains in priority order: the local domains file first, then each list in file order.
    """

    lib_logger.log_info(f"===== {config['name']} =====")

    domains = load_domains_file(path(config['domains_file']))
    urls = extract_list_urls(path(config['lists_file']))
    for file_path in download_domainlists(urls, path(config['temp_dir'])):
        for line in read_lines(file_path):
            domains.extend(extract_domains(line))

    compacted = compact_domains(domains)
    lib_logger.log_info(f'{len(set(domains))} unique domains, {len(compacted)} after removing '
                        f'subdomains already covered by a parent domain')
    write_domains_file(compacted, path(config['output_file']))

    if len(compacted) > MAX_LIST_ENTRIES:
        lib_logger.log_warning(f"{len(compacted) - MAX_LIST_ENTRIES} domains exceed the NextDNS limit of "
                               f"{MAX_LIST_ENTRIES} entries for the {config['name']} and will be left out.")
    return compacted


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Build NextDNS allow/deny lists and send them to a profile.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Build the merged files but do not call the NextDNS API.')
    parser.add_argument('--replace', action='store_true',
                        help='Make each list exactly match the sources, removing entries that are not in '
                             'them (including ones added by hand in the NextDNS app). By default existing '
                             'entries are kept.')
    parser.add_argument('--list-native-blocklists', action='store_true',
                        help='Print the blocklists NextDNS offers, with the ids to use in '
                             f'{NATIVE_BLOCKLISTS_FILE}, and exit.')
    parser.add_argument('--debug', action='store_true', help='Log every API request.')
    return parser.parse_args(argv)


def main(argv=None):
    """
    Builds the allowlist and denylist from the local domain files and the downloaded lists,
    writes them to merged_*.txt, sends each one to NextDNS with a single request, and enables
    the native NextDNS blocklists listed in 02nativeblocklists.txt.

    Returns the process exit code: 0 if everything is up to date, 1 otherwise.
    """

    args = parse_args(argv)
    lib_logger.setup_logger(logging.DEBUG if args.debug else logging.INFO, log_dir=BASE_DIR)

    needs_api = args.list_native_blocklists or not args.dry_run
    if needs_api and (not API_KEY or not PROFILE_ID):
        lib_logger.log_error('Set the NEXTDNS_API_KEY and NEXTDNS_PROFILE_ID environment variables, '
                             'or use --dry-run.')
        return 1

    if args.list_native_blocklists:
        return 0 if print_native_catalog(api_session()) else 1

    native_ids = load_native_blocklist_ids(path(NATIVE_BLOCKLISTS_FILE))
    built = [(config['name'], build_domains(config)) for config in LIST_CONFIGS]

    if args.dry_run:
        lib_logger.log_info('Dry run: nothing was sent to NextDNS. Native blocklists that would be enabled: '
                            f"{', '.join(native_ids) or 'none'}")
        return 0

    session = api_session()
    ok = sync_native_blocklists(session, native_ids)
    for list_name, domains in built:
        ok = sync_list(session, list_name, domains, replace=args.replace) and ok

    if not ok:
        lib_logger.log_error('Some changes were not applied. See the log for details.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
