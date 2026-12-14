"""Parsing domains out of list files and reasoning about domain hierarchies."""
import re

MAX_DOMAIN_LENGTH = 253

# A whole token that is a valid hostname. Keeps every label (including "www"), allows "_" in
# labels, and requires a TLD that is not all digits so IP addresses are rejected.
DOMAIN_PATTERN = re.compile(
    r'(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?\.)+'
    r'(?:[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?|xn--[a-z0-9-]{1,59})'
)

# Characters that separate a domain from the syntax around it in hosts, adblock, dnsmasq and unbound lists
TOKEN_SEPARATORS = re.compile(r'[\s|^"\'/=,;$:@]+')

# "#" at the start of a line or after whitespace starts a comment
INLINE_COMMENT = re.compile(r'(^|\s)#.*$')

# Hostnames that appear in hosts files but are never real blocking targets
IGNORED_HOSTNAMES = frozenset({
    'localhost.localdomain', 'local', 'localhost', 'broadcasthost',
    'ip6-localhost', 'ip6-loopback', 'ip6-localnet', 'ip6-mcastprefix',
    'ip6-allnodes', 'ip6-allrouters', 'ip6-allhosts',
})

# Lines that are comments or headers in the list formats we understand
COMMENT_PREFIXES = ('#', '//', '!', '[')


def extract_domains(line):
    """
    Extracts every domain from one line of a domain list.

    Understands hosts files, plain domain lists, adblock (||domain^), dnsmasq and unbound syntax.
    Domains are lowercased and otherwise kept exactly as written ("www.example.com" stays as is,
    because NextDNS applies an entry to the domain and all of its subdomains).

    Returns an empty list for blank lines, comments, adblock exception rules (@@) and lines
    without a domain.
    """

    line = line.strip()
    if not line or line.startswith(COMMENT_PREFIXES):
        return []

    # Adblock exception rules un-block a domain; turning them into entries would do the opposite
    if line.startswith('@@'):
        return []

    line = INLINE_COMMENT.sub('', line).lower()

    domains = []
    for token in TOKEN_SEPARATORS.split(line):
        token = token.strip('.')
        if token.startswith('*.'):
            token = token[2:]
        if token in IGNORED_HOSTNAMES:
            continue
        if len(token) <= MAX_DOMAIN_LENGTH and DOMAIN_PATTERN.fullmatch(token):
            domains.append(token)
    return domains


def parent_domains(domain):
    """Yields every parent of a domain: "a.b.example.com" -> "b.example.com", "example.com", "com"."""
    labels = domain.split('.')
    for index in range(1, len(labels)):
        yield '.'.join(labels[index:])


def covering_domain(domain, entries):
    """Returns the entry in `entries` that covers `domain` (the domain itself or a parent), or None."""
    if domain in entries:
        return domain
    for parent in parent_domains(domain):
        if parent in entries:
            return parent
    return None


def compact_domains(domains):
    """
    Removes every domain whose parent is also in the list.

    NextDNS applies an entry to the domain and all of its subdomains, so "ads.example.com" adds
    nothing when "example.com" is present and only spends one of the 5,000 entries.

    `domains` is in priority order and may contain duplicates. The result keeps that order, and a
    parent pulled in by a high-priority subdomain takes that subdomain's place.
    """

    ordered = list(dict.fromkeys(domains))
    all_domains = set(ordered)
    kept = {d for d in all_domains if not any(p in all_domains for p in parent_domains(d))}

    rank = {}
    for index, domain in enumerate(ordered):
        rank.setdefault(covering_domain(domain, kept), index)
    return sorted(kept, key=rank.__getitem__)
