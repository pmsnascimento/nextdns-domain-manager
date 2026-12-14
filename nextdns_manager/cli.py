"""Command line: nextdns-manager <command> [options]."""
import argparse
import logging

from nextdns_manager import __version__
from nextdns_manager.api import NextDnsClient
from nextdns_manager.config import API_KEY_VARIABLE, PROFILE_ID_VARIABLE, Credentials, Paths
from nextdns_manager.discover import DEFAULT_APPLY_SCORE, discover, print_candidates, write_candidates_csv
from nextdns_manager.logs import setup_logging
from nextdns_manager.privacy import RECOMMENDED_PRIVACY, audit_profile, enable_privacy, print_audit
from nextdns_manager.sources import load_ids_file
from nextdns_manager.sync import build_list_domains, enable_collection_items, sync_list

log = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_FAILED = 1


def build_parser():
    parser = argparse.ArgumentParser(
        prog='nextdns-manager',
        description='Manage a NextDNS profile: domain lists, native blocklists, privacy settings, '
                    'and discovery of new ad and telemetry domains.')
    parser.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
    parser.add_argument('--config-dir', default='config', help='Folder with the configuration files (default: config).')
    parser.add_argument('--output-dir', default='output',
                        help='Folder for merged lists, downloads, reports and logs (default: output).')
    parser.add_argument('--debug', action='store_true', help='Log every API request.')
    commands = parser.add_subparsers(dest='command', required=True, metavar='command')

    sync = commands.add_parser('sync', help='Build the allowlist and denylist and send them to NextDNS.')
    sync.add_argument('--dry-run', action='store_true', help='Build the files in the output folder only.')
    sync.add_argument('--replace', action='store_true',
                      help='Make each list exactly match the sources, removing other entries '
                           '(including ones added by hand in the NextDNS app). By default they are kept.')

    commands.add_parser('blocklists', help='Print the native blocklists NextDNS offers, with their ids.')

    privacy = commands.add_parser('privacy', help='Show which NextDNS protections are off, and turn them on.')
    privacy.add_argument('--enable-native', nargs='+', default=[], metavar='ID',
                         help='Enable native tracking protection for these ids (for example samsung windows).')
    privacy.add_argument('--enable-setting', nargs='+', default=[], metavar='NAME', choices=RECOMMENDED_PRIVACY,
                         help=f"Turn on privacy settings: {', '.join(RECOMMENDED_PRIVACY)}.")

    find = commands.add_parser('discover', help='Find ad and telemetry domains the profile still lets through.')
    find.add_argument('--since', default='-7d', help='How far back to look, as NextDNS accepts it (default: -7d).')
    find.add_argument('--device', help='Only look at one device (an id from the NextDNS analytics).')
    find.add_argument('--max-domains', type=int, default=5000, help='Most allowed domains to read (default: 5000).')
    find.add_argument('--no-reference-lists', action='store_true',
                      help='Do not download the reference lists (faster, fewer signals).')
    find.add_argument('--apply', action='store_true', help='Add the candidates at or above --min-score to the denylist.')
    find.add_argument('--min-score', type=int, default=DEFAULT_APPLY_SCORE,
                      help=f'Lowest score added by --apply (default: {DEFAULT_APPLY_SCORE}).')
    return parser


def make_client(credentials):
    if not credentials.is_complete:
        log.error('Set the %s and %s environment variables.', API_KEY_VARIABLE, PROFILE_ID_VARIABLE)
        return None
    return NextDnsClient(credentials.api_key, credentials.profile_id)


def run_sync(args, paths, credentials):
    native_ids = load_ids_file(paths.native_blocklists_file)
    built = [(spec.name, build_list_domains(spec)) for spec in paths.list_specs]
    if args.dry_run:
        log.info('Dry run: nothing was sent. Native blocklists that would be enabled: %s', ', '.join(native_ids) or 'none')
        return EXIT_OK

    client = make_client(credentials)
    if client is None:
        return EXIT_FAILED
    ok = enable_collection_items(client, 'privacy/blocklists', native_ids)
    for list_name, domains in built:
        ok = sync_list(client, list_name, domains, replace=args.replace) and ok
    return EXIT_OK if ok else EXIT_FAILED


def run_blocklists(args, paths, credentials):
    client = make_client(credentials)
    catalog = client and client.get_catalog('blocklists')
    if catalog is None:
        return EXIT_FAILED
    for item in sorted(catalog, key=lambda b: b.get('id', '')):
        size = f"{item['entries']} domains" if item.get('entries') is not None else ''
        print(f"{item.get('id', ''):40} {item.get('name', '')}  {size}".rstrip())
    return EXIT_OK


def run_privacy(args, paths, credentials):
    client = make_client(credentials)
    if client is None:
        return EXIT_FAILED
    if args.enable_native or args.enable_setting:
        if not enable_privacy(client, args.enable_native, args.enable_setting):
            return EXIT_FAILED
    audit = audit_profile(client)
    if audit is None:
        return EXIT_FAILED
    print_audit(audit)
    return EXIT_OK


def run_discover(args, paths, credentials):
    client = make_client(credentials)
    if client is None:
        return EXIT_FAILED
    candidates = discover(client, paths, since=args.since, device=args.device, max_domains=args.max_domains,
                          use_reference_lists=not args.no_reference_lists)
    if candidates is None:
        return EXIT_FAILED

    write_candidates_csv(candidates, paths.output('discover-candidates.csv'))
    print_candidates(candidates)
    if not args.apply:
        return EXIT_OK

    selected = [c.domain for c in candidates if c.score >= args.min_score]
    log.info('Adding %d candidates with score >= %d to the denylist', len(selected), args.min_score)
    if not selected:
        return EXIT_OK
    return EXIT_OK if sync_list(client, 'denylist', selected) else EXIT_FAILED


COMMANDS = {
    'sync': run_sync,
    'blocklists': run_blocklists,
    'privacy': run_privacy,
    'discover': run_discover,
}


def main(argv=None, environ=None):
    """Runs one command. Returns the process exit code: 0 on success, 1 if anything failed."""
    args = build_parser().parse_args(argv)
    paths = Paths(args.config_dir, args.output_dir)
    setup_logging(logging.DEBUG if args.debug else logging.INFO, paths.log_dir)

    code = COMMANDS[args.command](args, paths, Credentials.from_environment(environ))
    if code != EXIT_OK:
        log.error('Not everything was applied. See the log above for details.')
    return code
