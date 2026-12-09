import os
import tempfile
import unittest
from unittest import mock

import requests

from nextdns_manager import sources
from tests.helpers import fake_response, write_text


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, name, data):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'wb') as file:
            file.write(data)
        return path

    def test_no_trailing_newline_and_bad_bytes(self):
        path = self.write('a.txt', b'one.com\n\xff\xfe bad\nlast.com')
        self.assertEqual(sources.load_domains_file(path), ['one.com', 'last.com'])

    def test_missing_file_is_empty(self):
        self.assertEqual(sources.load_domains_file(os.path.join(self.tmp.name, 'nope.txt')), [])

    def test_ids_file(self):
        path = self.write('n.txt', b'# intro\n\nOISD\n# hagezi-pro\nnextdns-recommended  # comment\n')
        self.assertEqual(sources.load_ids_file(path), ['oisd', 'nextdns-recommended'])

    def test_source_urls_skip_commented(self):
        path = self.write('l.txt', b'https://a/x.txt\n# https://b/y.txt\n\nhttp://c/z.txt\n')
        self.assertEqual(sources.load_source_urls(path), ['https://a/x.txt'])

    def test_write_creates_folder(self):
        path = os.path.join(self.tmp.name, 'deep', 'out.txt')
        sources.write_domains_file(['a.com', 'b.com'], path)
        with open(path) as file:
            self.assertEqual(file.read(), 'a.com\nb.com\n')


class DownloadTest(unittest.TestCase):
    def test_clears_stale_files_skips_html_and_failures(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = os.path.join(tmp, 'cache')
            os.makedirs(cache)
            stale = os.path.join(cache, 'stale.txt')
            write_text(stale, 'old.com\n')

            def get(url, timeout):
                self.assertTrue(timeout)
                if 'html' in url:
                    return fake_response(text='<html>x.com</html>', content_type='text/html')
                if 'fail' in url:
                    raise requests.ConnectionError('down')
                return fake_response(text='new.com\n', content_type='text/plain')

            with mock.patch.object(sources.requests, 'get', side_effect=get):
                domains = sources.load_downloaded_domains(
                    ['https://ok/list.txt', 'https://html/page', 'https://fail/list.txt'], cache)

            self.assertFalse(os.path.exists(stale))
            self.assertEqual(domains, ['new.com'])


if __name__ == '__main__':
    unittest.main()
