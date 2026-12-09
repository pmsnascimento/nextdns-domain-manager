"""Building the allowlist/denylist from local files and downloaded lists, and sending them."""
import json
import logging

from nextdns_manager.domains import compact_domains, covering_domain
from nextdns_manager.sources import load_domains_file, load_downloaded_domains, load_source_urls, write_domains_file

log = logging.getLogger(__name__)

# NextDNS limits (https://docs.nextdns.io/api-reference/profiles/domain-lists): at most 5,000
# entries per allowlist/denylist, inactive ones included, and a JSON body of at most 1 MiB.
MAX_LIST_ENTRIES = 5000
MAX_BODY_BYTES = 1024 * 1024


def body_size(entries):
    """Size in bytes of the JSON body NextDNS receives for these entries."""
    return len(json.dumps(entries, separators=(',', ':')).encode('utf-8'))


def build_entries(domains, existing=None, limit=MAX_LIST_ENTRIES, max_body_bytes=MAX_BODY_BYTES):
    """
    Builds the complete list of entries to send with one PUT, within the NextDNS limits.

    `domains` are new domains in priority order. `existing` are entries already in the profile to
    keep unchanged ({'id', 'active'}), or None to replace the list with `domains` only.

    Returns (entries, number of new domains left out because of the limits).
    """

    entries = [{'id': e['id'], 'active': e.get('active', True)} for e in (existing or [])][:limit]
    existing_ids = {e['id'] for e in entries}
    active_ids = {e['id'] for e in entries if e['active']}

    candidates = [d for d in compact_domains(domains)
                  if d not in existing_ids and covering_domain(d, active_ids) is None]

    room = limit - len(entries)
    entries.extend({'id': d, 'active': True} for d in candidates[:room])
    left_out = max(0, len(candidates) - room)

    # Drop the lowest-priority new entries until the body fits
    size = body_size(entries)
    while len(entries) > len(existing_ids) and size > max_body_bytes:
        size -= body_size(entries.pop()) + 1  # the entry and its comma
        left_out += 1

    return entries, left_out


def same_entries(a, b):
    """True if both lists hold the same ids with the same active state, in any order."""
    def key(entries):
        return {(e['id'], e.get('active', True)) for e in entries}
    return key(a) == key(b)


def sync_list(client, list_name, domains, replace=False):
    """
    Makes a NextDNS allowlist/denylist contain `domains`, with a single PUT.

    By default the entries already in the profile are kept (including ones added by hand in the
    NextDNS app, and inactive ones) and new domains fill the remaining room. With replace=True the
    list becomes exactly `domains`.

    Returns True if the list is up to date.
    """

    current = client.get_collection(list_name)
    if current is None:
        return False

    entries, left_out = build_entries(domains, existing=None if replace else current)
    if left_out:
        log.warning('%d domains were left out of the %s: NextDNS allows %d entries per list. '
                    'Prefer native NextDNS blocklists (config/native-blocklists.txt) for large lists.',
                    left_out, list_name, MAX_LIST_ENTRIES)

    if same_entries(current, entries):
        log.info('The %s is already up to date (%d entries), nothing sent', list_name, len(current))
        return True

    log.info('Replacing the %s: %d -> %d entries', list_name, len(current), len(entries))
    return client.replace_collection(list_name, entries)


def enable_collection_items(client, collection, ids):
    """
    Adds ids to a profile collection such as privacy/blocklists or privacy/natives.
    Only adds: an item already enabled is never removed. Returns True if all are enabled.
    """

    if not ids:
        return True
    current = client.get_collection(collection)
    if current is None:
        return False

    enabled = {item['id'] for item in current}
    ok = True
    for item_id in ids:
        if item_id in enabled:
            continue
        log.info('Enabling %s [%s]', collection, item_id)
        ok = client.add_to_collection(collection, {'id': item_id}) and ok
    return ok


def build_list_domains(spec):
    """
    Collects the domains for one list and writes them to its output file.
    Returns them in priority order: the local domains file first, then each list in file order.
    """

    log.info('===== %s =====', spec.name)
    domains = load_domains_file(spec.domains_file)
    domains += load_downloaded_domains(load_source_urls(spec.sources_file), spec.cache_dir)

    compacted = compact_domains(domains)
    log.info('%d unique domains, %d after removing subdomains already covered by a parent',
             len(set(domains)), len(compacted))
    write_domains_file(compacted, spec.output_file)

    if len(compacted) > MAX_LIST_ENTRIES:
        log.warning('%d domains exceed the NextDNS limit of %d entries for the %s and will be left out.',
                    len(compacted) - MAX_LIST_ENTRIES, MAX_LIST_ENTRIES, spec.name)
    return compacted
