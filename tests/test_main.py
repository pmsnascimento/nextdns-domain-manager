import contextlib
import logging
import os
import sys
import tempfile
import unittest
from unittest import mock

import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import main  # noqa: E402

logging.disable(logging.CRITICAL)


def write_text(p, text):
    with open(p, 'w') as f:
        f.write(text)


def read_words(p):
    with open(p) as f:
        return f.read().split()


class ExtractDomainsTest(unittest.TestCase):
    def check(self, line, expected):
        self.assertEqual(main.extract_domains(line), expected, line)

    def test_plain_and_hosts_formats(self):
        self.check('ads.example.com', ['ads.example.com'])
        self.check('0.0.0.0 ads.example.com', ['ads.example.com'])
        self.check('127.0.0.1 a.com b.org', ['a.com', 'b.org'])

    def test_keeps_www_and_subdomains(self):
        self.check('www.googleapis.com', ['www.googleapis.com'])
        self.check('a_b.example.com', ['a_b.example.com'])
        self.check('sub.www.example.com', ['sub.www.example.com'])

    def test_lowercases(self):
        self.check('ADS.Example.COM', ['ads.example.com'])

    def test_other_list_syntaxes(self):
        self.check('||ads.example.com^', ['ads.example.com'])
        self.check('||ads.example.com^$third-party', ['ads.example.com'])
        self.check('address=/bad.com/0.0.0.0', ['bad.com'])
        self.check('local-zone: "bad.com" always_nxdomain', ['bad.com'])
        self.check('example.com:443', ['example.com'])
        self.check('xn--80ak6aa92e.com', ['xn--80ak6aa92e.com'])

    def test_comments_and_blank(self):
        self.check('', [])
        self.check('   ', [])
        self.check('# comment.com', [])
        self.check('// note.com', [])
        self.check('! adblock title example.com', [])
        self.check('[Adblock Plus 2.0]', [])
        self.check('ads.example.com # also tracker.net', ['ads.example.com'])

    def test_rejects_non_domains(self):
        self.check('192.168.1.10 printer', [])
        self.check('1.2.3.4', [])
        self.check('127.0.0.1 localhost.localdomain', [])
        self.check('-bad-.com', [])
        self.check('@@||allowed.example.com^', [])

    def test_wildcards_trailing_dots_and_length(self):
        self.check('*.wild.com', ['wild.com'])
        self.check('example.com.', ['example.com'])
        self.check('a' * 64 + '.com', [])
        long_ok = '.'.join(['a' * 60] * 4) + '.com'  # 247 chars
        self.check(long_ok, [long_ok])
        self.check('.'.join(['a' * 60] * 4) + '.abcdefghij', [])  # 254 chars

    def test_ipv6_and_tld_rules(self):
        self.check('::1 localhost ip6-localhost', [])
        self.check('fe80::1%lo0 host.example.com', ['host.example.com'])
        self.check('example.c0m', ['example.c0m'])
        self.check('example.123', [])
        self.check('nodot', [])

    def test_ignores_free_text_without_domains(self):
        self.check('Title: My Blocklist', [])
        self.check('0.0.0.0 0.0.0.0', [])


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, data):
        p = os.path.join(self.tmp.name, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def test_files_without_trailing_newline(self):
        a = self.write('a.txt', b'one.com\nlast.com')
        self.assertEqual(main.load_domains_file(a), ['one.com', 'last.com'])

    def test_bad_bytes_do_not_crash(self):
        a = self.write('a.txt', b'ok.com\n\xff\xfe bad\nalso-ok.com\n')
        self.assertEqual(main.load_domains_file(a), ['ok.com', 'also-ok.com'])

    def test_native_blocklist_ids(self):
        p = self.write('n.txt', b'# intro\n\nOISD\n# hagezi-pro\nnextdns-recommended  # comment\n')
        self.assertEqual(main.load_native_blocklist_ids(p), ['oisd', 'nextdns-recommended'])

    def test_missing_file_is_empty(self):
        self.assertEqual(main.load_domains_file(os.path.join(self.tmp.name, 'nope.txt')), [])

    def test_extract_list_urls_skips_commented(self):
        p = self.write('l.txt', b'https://a/x.txt\n# https://b/y.txt\n\nhttp://c/z.txt\n')
        self.assertEqual(main.extract_list_urls(p), ['https://a/x.txt'])


def fake_response(status=200, text='{}', content_type='text/plain', headers=None):
    r = requests.Response()
    r.status_code = status
    r._content = text.encode()
    r.headers['Content-Type'] = content_type
    r.headers.update(headers or {})
    r.url = 'https://example.test'
    return r


class RetryDelayTest(unittest.TestCase):
    def test_uses_numeric_retry_after(self):
        self.assertEqual(main.retry_delay(fake_response(429, headers={'Retry-After': '12'}), 0), 12)

    def test_falls_back_to_backoff(self):
        self.assertEqual(main.retry_delay(None, 0), main.RETRY_BASE_DELAY)
        self.assertEqual(main.retry_delay(None, 3), main.RETRY_BASE_DELAY * 8)
        # An HTTP-date Retry-After is not parsed; backoff is used instead
        date = fake_response(429, headers={'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT'})
        self.assertEqual(main.retry_delay(date, 1), main.RETRY_BASE_DELAY * 2)


class DownloadTest(unittest.TestCase):
    def test_clears_stale_files_and_skips_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            temp_dir = os.path.join(tmp, 'lists')
            os.makedirs(temp_dir)
            stale = os.path.join(temp_dir, 'stale.txt')
            write_text(stale, 'old.com\n')

            def get(url, timeout):
                self.assertTrue(timeout)
                if 'html' in url:
                    return fake_response(text='<html>github.githubassets.com</html>', content_type='text/html')
                if 'fail' in url:
                    raise requests.ConnectionError('down')
                return fake_response(text='new.com\n')

            with mock.patch.object(main.requests, 'get', side_effect=get):
                files = main.download_domainlists(
                    ['https://ok/list.txt', 'https://html/page', 'https://fail/list.txt'], temp_dir)

            self.assertFalse(os.path.exists(stale))
            self.assertEqual(len(files), 1)
            self.assertEqual(main.load_domains_file(files[0]), ['new.com'])


class CompactTest(unittest.TestCase):
    def test_parent_covers_subdomains(self):
        self.assertEqual(main.compact_domains(['a.example.com', 'example.com', 'b.example.com', 'other.org']),
                         ['example.com', 'other.org'])

    def test_keeps_unrelated_lookalikes(self):
        self.assertEqual(main.compact_domains(['badexample.com', 'example.com']),
                         ['badexample.com', 'example.com'])

    def test_parent_takes_best_priority_of_what_it_covers(self):
        # "first.org" comes first; "x.late.com" is second and is covered by "late.com", listed last
        self.assertEqual(main.compact_domains(['first.org', 'x.late.com', 'mid.net', 'late.com']),
                         ['first.org', 'late.com', 'mid.net'])

    def test_dedupes(self):
        self.assertEqual(main.compact_domains(['a.com', 'a.com']), ['a.com'])


class BuildEntriesTest(unittest.TestCase):
    def test_limit_keeps_highest_priority(self):
        entries, dropped = main.build_entries(['a.com', 'b.com', 'c.com'], limit=2)
        self.assertEqual([e['id'] for e in entries], ['a.com', 'b.com'])
        self.assertEqual(dropped, 1)

    def test_existing_entries_are_kept_and_count_towards_limit(self):
        existing = [{'id': 'manual.com', 'active': True}, {'id': 'paused.com', 'active': False}]
        entries, dropped = main.build_entries(['new.com', 'more.com', 'paused.com'], existing, limit=3)
        self.assertEqual(entries, [{'id': 'manual.com', 'active': True},
                                   {'id': 'paused.com', 'active': False},
                                   {'id': 'new.com', 'active': True}])
        self.assertEqual(dropped, 1)

    def test_skips_domains_covered_by_active_existing_entry(self):
        entries, _ = main.build_entries(['ads.manual.com'], [{'id': 'manual.com', 'active': True}])
        self.assertEqual([e['id'] for e in entries], ['manual.com'])

    def test_body_size_limit(self):
        domains = [f'{"a" * 60}{i}.example.com' for i in range(5000)]
        with mock.patch.object(main, 'MAX_BODY_BYTES', 10_000):
            entries, dropped = main.build_entries(domains)
            self.assertLessEqual(main.body_size(entries), 10_000)
        self.assertEqual(len(entries) + dropped, 5000)
        self.assertGreater(dropped, 0)


class ApiRequestTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(main.time, 'sleep')
        self.sleep = p.start()
        self.addCleanup(p.stop)

    def session(self, *responses):
        s = mock.Mock()
        s.request.side_effect = list(responses)
        return s

    def test_success(self):
        s = self.session(fake_response(204, text=''))
        self.assertIsNotNone(main.api_request(s, 'PUT', 'u', [{'id': 'a.com'}]))
        self.assertEqual(s.request.call_args.kwargs['json'], [{'id': 'a.com'}])
        self.assertEqual(s.request.call_args.kwargs['timeout'], main.SUBMIT_TIMEOUT)

    def test_errors_in_a_200_response_are_failures(self):
        s = self.session(fake_response(200, text='{"errors":[{"code":"duplicate"}]}'))
        self.assertIsNone(main.api_request(s, 'POST', 'u', {'id': 'a.com'}))

    def test_list_limit_error_not_retried(self):
        body = '{"errors":[{"code":"listLimitExceeded","list":"denylist","limit":5000}]}'
        s = self.session(fake_response(400, text=body))
        with self.assertLogs(level='ERROR') as logs:
            logging.disable(logging.NOTSET)
            try:
                self.assertIsNone(main.api_request(s, 'PUT', 'u', []))
            finally:
                logging.disable(logging.CRITICAL)
        self.assertIn('listLimitExceeded', logs.output[0])
        self.assertEqual(s.request.call_count, 1)

    def test_retries_429_with_retry_after(self):
        s = self.session(fake_response(429, headers={'Retry-After': '7'}), fake_response(204, text=''))
        self.assertIsNotNone(main.api_request(s, 'PUT', 'u', []))
        self.sleep.assert_called_once_with(7)

    def test_retries_network_errors_and_5xx(self):
        s = self.session(requests.Timeout(), fake_response(503), fake_response(200, text='{"data":[]}'))
        self.assertIsNotNone(main.api_request(s, 'GET', 'u'))
        self.assertEqual(s.request.call_count, 3)

    def test_gives_up(self):
        s = self.session(*[fake_response(429)] * (main.MAX_RETRIES + 1))
        self.assertIsNone(main.api_request(s, 'GET', 'u'))
        self.assertEqual(s.request.call_count, main.MAX_RETRIES + 1)


class FakeApi:
    """Answers NextDNS requests from an in-memory profile."""

    def __init__(self, lists=None, blocklists=None):
        self.lists = {'allowlist': [], 'denylist': [], 'privacy/blocklists': list(blocklists or [])}
        self.lists.update(lists or {})
        self.calls = []

    def request(self, method, url, json=None, timeout=None):
        self.calls.append((method, url, json))
        name = url.split('/profiles/prof1/', 1)[1]
        if method == 'GET':
            return fake_response(200, text=main.json.dumps({'data': self.lists[name]}))
        if method == 'PUT':
            self.lists[name] = json
            return fake_response(204, text='')
        if method == 'POST':
            self.lists[name].append(json)
            return fake_response(204, text='')
        raise AssertionError(method)

    def writes(self):
        return [c for c in self.calls if c[0] != 'GET']


class SyncTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(main, 'PROFILE_ID', 'prof1')
        p.start()
        self.addCleanup(p.stop)

    def test_one_put_keeps_existing_entries(self):
        api = FakeApi({'denylist': [{'id': 'manual.com', 'active': False}]})
        self.assertTrue(main.sync_list(api, 'denylist', ['a.com', 'b.com']))
        self.assertEqual(len(api.writes()), 1)
        self.assertEqual([e['id'] for e in api.lists['denylist']], ['manual.com', 'a.com', 'b.com'])

    def test_replace_removes_entries_not_in_sources(self):
        api = FakeApi({'denylist': [{'id': 'old.com', 'active': True}]})
        self.assertTrue(main.sync_list(api, 'denylist', ['a.com'], replace=True))
        self.assertEqual(api.lists['denylist'], [{'id': 'a.com', 'active': True}])

    def test_no_write_when_up_to_date(self):
        api = FakeApi({'denylist': [{'id': 'a.com', 'active': True}]})
        self.assertTrue(main.sync_list(api, 'denylist', ['a.com']))
        self.assertEqual(api.writes(), [])

    def test_native_blocklists_only_added(self):
        api = FakeApi(blocklists=[{'id': 'oisd'}])
        self.assertTrue(main.sync_native_blocklists(api, ['oisd', 'nextdns-recommended']))
        self.assertEqual(api.writes(), [('POST', 'https://api.nextdns.io/profiles/prof1/privacy/blocklists',
                                         {'id': 'nextdns-recommended'})])


class MainTest(unittest.TestCase):
    def make_dir(self, block_lists=''):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        write_text(os.path.join(tmp.name, '00allowdomains.txt'), '# c\nwww.Example.com\n')
        write_text(os.path.join(tmp.name, '00blockdomains.txt'), '0.0.0.0 bad.com\nads.bad.com\n')
        write_text(os.path.join(tmp.name, '01allowlists.txt'), '')
        write_text(os.path.join(tmp.name, '01blocklists.txt'), block_lists)
        write_text(os.path.join(tmp.name, '02nativeblocklists.txt'), 'nextdns-recommended\n')
        return tmp.name

    def patches(self, tmp, **extra):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.object(main, 'BASE_DIR', tmp))
        stack.enter_context(mock.patch.object(main.lib_logger, 'setup_logger'))
        for name, value in extra.items():
            stack.enter_context(mock.patch.object(main, name, value))
        return stack

    def test_dry_run_uses_local_files_and_never_calls_api(self):
        tmp = self.make_dir('https://x/list.txt\n')
        self.patches(tmp)
        with mock.patch.object(main.requests, 'get', return_value=fake_response(text='ads.net\n')), \
                mock.patch.object(main, 'api_session') as session:
            self.assertEqual(main.main(['--dry-run']), 0)
            session.assert_not_called()

        self.assertEqual(read_words(os.path.join(tmp, 'merged_allowed_domains.txt')), ['www.example.com'])
        self.assertEqual(read_words(os.path.join(tmp, 'merged_blocked_domains.txt')), ['bad.com', 'ads.net'])

    def test_live_run_sends_one_put_per_list(self):
        tmp = self.make_dir()
        self.patches(tmp, API_KEY='key123', PROFILE_ID='prof1')
        api = FakeApi()
        with mock.patch.object(main, 'api_session', return_value=api):
            self.assertEqual(main.main([]), 0)
        self.assertEqual(api.lists['allowlist'], [{'id': 'www.example.com', 'active': True}])
        self.assertEqual(api.lists['denylist'], [{'id': 'bad.com', 'active': True}])
        self.assertEqual(api.lists['privacy/blocklists'], [{'id': 'nextdns-recommended'}])
        self.assertEqual(len(api.writes()), 3)

    def test_live_run_exits_1_when_a_write_fails(self):
        tmp = self.make_dir()
        self.patches(tmp, API_KEY='key123', PROFILE_ID='prof1')
        api = FakeApi()
        real = api.request

        def request(method, url, **kwargs):
            if method == 'PUT' and url.endswith('denylist'):
                return fake_response(400, text='{"errors":[{"code":"listLimitExceeded"}]}')
            return real(method, url, **kwargs)

        api.request = request
        with mock.patch.object(main, 'api_session', return_value=api):
            self.assertEqual(main.main([]), 1)

    def test_api_session_sends_key(self):
        with mock.patch.object(main, 'API_KEY', 'key123'):
            self.assertEqual(main.api_session().headers['X-Api-Key'], 'key123')

    def test_parse_args(self):
        args = main.parse_args(['--dry-run', '--debug', '--replace'])
        self.assertTrue(args.dry_run and args.debug and args.replace)
        self.assertFalse(main.parse_args([]).dry_run)

    def test_missing_credentials_fails(self):
        with mock.patch.object(main, 'API_KEY', ''), \
                mock.patch.object(main.lib_logger, 'setup_logger'):
            self.assertEqual(main.main([]), 1)
            self.assertEqual(main.main(['--list-native-blocklists']), 1)


if __name__ == '__main__':
    unittest.main()
