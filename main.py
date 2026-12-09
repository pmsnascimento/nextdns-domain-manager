# Import Section
import argparse
import concurrent.futures
import hashlib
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

# MAX_THREADS: The maximum number of concurrent requests to NextDNS
MAX_THREADS = 5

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


def clean_up_line(line):
    """
    Kept for compatibility: returns the domains of a line joined by spaces, or None if there are none.
    Use extract_domains() for new code.
    """
    domains = extract_domains(line)
    return " ".join(domains) if domains else None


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


def merge_domains(local_domains, list_files):
    """
    Combines local domains and downloaded lists into one sorted list without duplicates.

    Each file is read line by line on its own, so a file without a trailing newline
    can never run into the next one.
    """

    domains = set(local_domains)
    for file_path in list_files:
        for line in read_lines(file_path):
            domains.update(extract_domains(line))
    return sorted(domains)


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


def submit_domain(domain, endpoint_url, headers, session=requests):
    """
    Adds one domain to a NextDNS list.

    Retries on rate limits (429), server errors (5xx), timeouts and connection errors.

    Returns:
    - bool: True if NextDNS accepted the domain.
    """

    data = {'id': domain, 'active': True}
    for attempt in range(MAX_RETRIES + 1):
        response = None
        try:
            lib_logger.log_debug(f"[{domain}] Submitting domain")
            response = session.post(endpoint_url, json=data, headers=headers, timeout=SUBMIT_TIMEOUT)

            if response.status_code == 429 or response.status_code >= 500:
                reason = f'HTTP {response.status_code}'
            else:
                response.raise_for_status()
                lib_logger.log_debug(f"[{domain}] Submitted. Response: {response.text}")
                return True
        except (requests.ConnectionError, requests.Timeout) as e:
            reason = type(e).__name__
        except requests.RequestException as e:
            lib_logger.log_error(f"[{domain}] Error submitting: {e}")
            return False

        if attempt < MAX_RETRIES:
            delay = retry_delay(response, attempt)
            lib_logger.log_warning(f"[{domain}] {reason}, retry {attempt + 1} of {MAX_RETRIES} in {delay}s")
            time.sleep(delay)

    lib_logger.log_error(f"[{domain}] Gave up after {MAX_RETRIES} retries")
    return False


def submit_domains_concurrently(domains, endpoint_url, max_threads=MAX_THREADS):
    """
    Submits domains to NextDNS using a pool of threads.

    Returns:
    - tuple: (number submitted, list of domains that failed)
    """

    lib_logger.log_info(f'Submitting {len(domains)} domains to {endpoint_url}')

    headers = {
        'X-Api-Key': API_KEY,
        'Content-Type': 'application/json'
    }

    failed = []
    succeeded = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_threads) as executor:
        futures = {executor.submit(submit_domain, domain, endpoint_url, headers): domain for domain in domains}
        for future in concurrent.futures.as_completed(futures):
            domain = futures[future]
            try:
                ok = future.result()
            except Exception as e:  # Never lose an error raised inside a worker thread
                lib_logger.log_error(f"[{domain}] Unexpected error: {e!r}")
                ok = False
            if ok:
                succeeded += 1
            else:
                failed.append(domain)

    lib_logger.log_info(f'Finished submitting: {succeeded} succeeded, {len(failed)} failed')
    return succeeded, failed


def process_list(config, dry_run=False):
    """
    Builds and (unless dry_run) submits one list type.

    Returns:
    - list: Domains that failed to submit.
    """

    lib_logger.log_info(f"===== {config['name']} =====")

    local_domains = load_domains_file(path(config['domains_file']))
    urls = extract_list_urls(path(config['lists_file']))
    list_files = download_domainlists(urls, path(config['temp_dir']))

    domains = merge_domains(local_domains, list_files)
    write_domains_file(domains, path(config['output_file']))

    if dry_run:
        lib_logger.log_info(f"Dry run: not submitting {len(domains)} domains to the {config['name']}")
        return []

    endpoint_url = API_BASE_URL.format(PROFILE_ID, config['name'])
    _, failed = submit_domains_concurrently(domains, endpoint_url)
    return failed


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description='Build NextDNS allow/deny lists and submit them.')
    parser.add_argument('--dry-run', action='store_true',
                        help='Build the merged files but do not call the NextDNS API.')
    parser.add_argument('--debug', action='store_true', help='Log every domain and API response.')
    return parser.parse_args(argv)


def main(argv=None):
    """
    Builds the allowlist and denylist from the local domain files and the downloaded lists,
    writes them to merged_*.txt, and submits them to NextDNS.

    Returns the process exit code: 0 if everything was submitted, 1 otherwise.
    """

    args = parse_args(argv)
    lib_logger.setup_logger(logging.DEBUG if args.debug else logging.INFO, log_dir=BASE_DIR)

    if not args.dry_run and (not API_KEY or not PROFILE_ID):
        lib_logger.log_error('Set the NEXTDNS_API_KEY and NEXTDNS_PROFILE_ID environment variables, '
                             'or use --dry-run.')
        return 1

    all_failed = []
    for config in LIST_CONFIGS:
        all_failed.extend(process_list(config, dry_run=args.dry_run))

    if all_failed:
        lib_logger.log_error(f'{len(all_failed)} domains failed to submit. See the log for details.')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
