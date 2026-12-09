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

    def test_clean_up_line_compat(self):
        self.assertIsNone(main.clean_up_line('# x'))
        self.assertEqual(main.clean_up_line('0.0.0.0 a.com b.com'), 'a.com b.com')


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, data):
        p = os.path.join(self.tmp.name, name)
        with open(p, 'wb') as f:
            f.write(data)
        return p

    def test_merge_files_without_trailing_newline(self):
        a = self.write('a.txt', b'one.com\nlast.com')
        b = self.write('b.txt', b'first.org\n# c\ntwo.org')
        self.assertEqual(main.merge_domains([], [a, b]),
                         ['first.org', 'last.com', 'one.com', 'two.org'])

    def test_merge_dedupes_and_includes_local(self):
        a = self.write('a.txt', b'a.com\nA.COM\nb.com\n')
        self.assertEqual(main.merge_domains(['b.com', 'c.com'], [a]), ['a.com', 'b.com', 'c.com'])

    def test_bad_bytes_do_not_crash(self):
        a = self.write('a.txt', b'ok.com\n\xff\xfe bad\nalso-ok.com\n')
        self.assertEqual(main.merge_domains([], [a]), ['also-ok.com', 'ok.com'])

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
            self.assertEqual(main.merge_domains([], files), ['new.com'])


class SubmitTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(main.time, 'sleep')
        self.sleep = p.start()
        self.addCleanup(p.stop)

    def session(self, *responses):
        s = mock.Mock()
        s.post.side_effect = list(responses)
        return s

    def test_success(self):
        s = self.session(fake_response(200))
        self.assertTrue(main.submit_domain('a.com', 'u', {}, s))
        self.assertEqual(s.post.call_args.kwargs['json'], {'id': 'a.com', 'active': True})
        self.assertEqual(s.post.call_args.kwargs['timeout'], main.SUBMIT_TIMEOUT)

    def test_retries_429_with_retry_after(self):
        s = self.session(fake_response(429, headers={'Retry-After': '7'}), fake_response(200))
        self.assertTrue(main.submit_domain('a.com', 'u', {}, s))
        self.sleep.assert_called_once_with(7)

    def test_retries_network_errors_and_5xx(self):
        s = self.session(requests.Timeout(), fake_response(503), fake_response(200))
        self.assertTrue(main.submit_domain('a.com', 'u', {}, s))
        self.assertEqual(s.post.call_count, 3)

    def test_gives_up(self):
        s = self.session(*[fake_response(429)] * (main.MAX_RETRIES + 1))
        self.assertFalse(main.submit_domain('a.com', 'u', {}, s))
        self.assertEqual(s.post.call_count, main.MAX_RETRIES + 1)

    def test_client_error_not_retried(self):
        s = self.session(fake_response(400, text='{"errors":[]}'))
        self.assertFalse(main.submit_domain('a.com', 'u', {}, s))
        self.assertEqual(s.post.call_count, 1)

    def test_concurrent_reports_failures_including_exceptions(self):
        def fake_submit(domain, url, headers):
            if domain == 'boom.com':
                raise ValueError('unexpected')
            return domain != 'bad.com'

        with mock.patch.object(main, 'submit_domain', side_effect=fake_submit):
            ok, failed = main.submit_domains_concurrently(['a.com', 'bad.com', 'boom.com', 'b.com'], 'u')
        self.assertEqual(ok, 2)
        self.assertEqual(sorted(failed), ['bad.com', 'boom.com'])


class MainTest(unittest.TestCase):
    def test_dry_run_uses_local_files_and_never_posts(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_text(os.path.join(tmp, '00allowdomains.txt'), '# c\nwww.Example.com\n')
            write_text(os.path.join(tmp, '00blockdomains.txt'), '0.0.0.0 bad.com\n')
            write_text(os.path.join(tmp, '01allowlists.txt'), '')
            write_text(os.path.join(tmp, '01blocklists.txt'), 'https://x/list.txt\n')

            with mock.patch.object(main, 'BASE_DIR', tmp), \
                    mock.patch.object(main.lib_logger, 'setup_logger'), \
                    mock.patch.object(main.requests, 'get', return_value=fake_response(text='ads.net\n')), \
                    mock.patch.object(main.requests, 'post') as post:
                self.assertEqual(main.main(['--dry-run']), 0)
                post.assert_not_called()

            allowed = read_words(os.path.join(tmp, 'merged_allowed_domains.txt'))
            blocked = read_words(os.path.join(tmp, 'merged_blocked_domains.txt'))
            self.assertEqual(allowed, ['www.example.com'])
            self.assertEqual(blocked, ['ads.net', 'bad.com'])

    def test_missing_credentials_fails(self):
        with mock.patch.object(main, 'API_KEY', ''), \
                mock.patch.object(main.lib_logger, 'setup_logger'):
            self.assertEqual(main.main([]), 1)


if __name__ == '__main__':
    unittest.main()
