import unittest

from nextdns_manager.domains import compact_domains, covering_domain, extract_domains, parent_domains


class ExtractDomainsTest(unittest.TestCase):
    def check(self, line, expected):
        self.assertEqual(extract_domains(line), expected, line)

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
        for line in ('', '   ', '# comment.com', '// note.com', '! title example.com', '[Adblock Plus 2.0]'):
            self.check(line, [])
        self.check('ads.example.com # also tracker.net', ['ads.example.com'])

    def test_rejects_non_domains(self):
        for line in ('192.168.1.10 printer', '1.2.3.4', '127.0.0.1 localhost.localdomain', '-bad-.com',
                     '@@||allowed.example.com^', 'Title: My Blocklist', '0.0.0.0 0.0.0.0', 'nodot', 'example.123'):
            self.check(line, [])

    def test_wildcards_trailing_dots_and_length(self):
        self.check('*.wild.com', ['wild.com'])
        self.check('example.com.', ['example.com'])
        self.check('a' * 64 + '.com', [])
        long_ok = '.'.join(['a' * 60] * 4) + '.com'  # 247 characters
        self.check(long_ok, [long_ok])
        self.check('.'.join(['a' * 60] * 4) + '.abcdefghij', [])  # 254 characters

    def test_ipv6(self):
        self.check('::1 localhost ip6-localhost', [])
        self.check('fe80::1%lo0 host.example.com', ['host.example.com'])


class HierarchyTest(unittest.TestCase):
    def test_parent_domains(self):
        self.assertEqual(list(parent_domains('a.b.example.com')), ['b.example.com', 'example.com', 'com'])

    def test_covering_domain(self):
        self.assertEqual(covering_domain('x.ads.com', {'ads.com'}), 'ads.com')
        self.assertEqual(covering_domain('ads.com', {'ads.com'}), 'ads.com')
        self.assertIsNone(covering_domain('badads.com', {'ads.com'}))

    def test_compact_parent_covers_subdomains(self):
        self.assertEqual(compact_domains(['a.example.com', 'example.com', 'b.example.com', 'other.org']),
                         ['example.com', 'other.org'])

    def test_compact_keeps_lookalikes_and_dedupes(self):
        self.assertEqual(compact_domains(['badexample.com', 'example.com', 'example.com']),
                         ['badexample.com', 'example.com'])

    def test_parent_takes_best_priority_of_what_it_covers(self):
        self.assertEqual(compact_domains(['first.org', 'x.late.com', 'mid.net', 'late.com']),
                         ['first.org', 'late.com', 'mid.net'])


if __name__ == '__main__':
    unittest.main()
