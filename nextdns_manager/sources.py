"""Reading local configuration files and downloading third-party lists."""
import hashlib
import logging
import os
import shutil

import requests

from nextdns_manager.domains import INLINE_COMMENT, extract_domains

log = logging.getLogger(__name__)

DOWNLOAD_TIMEOUT_SECONDS = 60


def read_lines(path):
    """Reads a text file as lines, tolerating bad bytes. A missing file is treated as empty."""
    if not os.path.exists(path):
        log.warning('File not found, treating it as empty [%s]', path)
        return []
    with open(path, 'r', encoding='utf-8', errors='replace') as file:
        return file.read().splitlines()


def load_domains_file(path):
    """Returns the domains in a local domain file, in file order."""
    domains = [domain for line in read_lines(path) for domain in extract_domains(line)]
    log.info('Loaded %d domains from [%s]', len(domains), path)
    return domains


def load_source_urls(path):
    """Returns the list URLs in a sources file. Only lines starting with https:// count, so "#" disables one."""
    return [line.strip() for line in read_lines(path) if line.strip().startswith('https://')]


def load_ids_file(path):
    """Returns the ids in a file (one per line, lowercased). "#" starts a comment."""
    ids = []
    for line in read_lines(path):
        value = INLINE_COMMENT.sub('', line).strip().lower()
        if value:
            ids.append(value)
    return ids


def download_lists(urls, cache_dir):
    """
    Downloads lists into a freshly emptied cache directory.

    The directory is emptied first, so a list removed from the sources file, or one that failed
    this time, is never used from an old copy. Web pages (for example GitHub "blob" URLs) are
    skipped because they are not domain lists.

    Returns the paths of the files that downloaded, in the same order as `urls`.
    """

    log.info('Downloading %d lists [%s]', len(urls), cache_dir)
    shutil.rmtree(cache_dir, ignore_errors=True)
    os.makedirs(cache_dir, exist_ok=True)

    downloaded = []
    for url in urls:
        target = os.path.join(cache_dir, hashlib.sha256(url.encode('utf-8')).hexdigest()[:16] + '.txt')
        try:
            response = requests.get(url, timeout=DOWNLOAD_TIMEOUT_SECONDS)
            response.raise_for_status()
        except requests.RequestException as error:
            log.error('Failed to download %s: %s', url, error)
            continue

        if 'text/html' in response.headers.get('Content-Type', ''):
            log.error('Skipped %s: it returned a web page, not a domain list. '
                      'For GitHub, use the raw.githubusercontent.com URL.', url)
            continue

        with open(target, 'wb') as file:
            file.write(response.content)
        downloaded.append(target)
        log.info('Downloaded %s', url)

    log.info('%d of %d lists downloaded', len(downloaded), len(urls))
    return downloaded


def load_downloaded_domains(urls, cache_dir):
    """Downloads `urls` and returns every domain in them, in list order."""
    return [domain
            for path in download_lists(urls, cache_dir)
            for line in read_lines(path)
            for domain in extract_domains(line)]


def write_domains_file(domains, path):
    """Writes one domain per line, creating the folder if needed."""
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8') as file:
        file.writelines(domain + '\n' for domain in domains)
    log.info('Wrote %d domains to [%s]', len(domains), path)
