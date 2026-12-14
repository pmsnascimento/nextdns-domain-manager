import os
import tempfile
import unittest

from nextdns_manager import discover
from nextdns_manager.api import NextDnsClient
from nextdns_manager.config import Paths
from tests.helpers import PROFILE, FakeSession, write_text


class WordScoreTest(unittest.TestCase):
    def test_strong_and_weak_words(self):
        self.assertEqual(discover.word_score('telemetry.example.com')[0], discover.STRONG_WORD_POINTS)
        self.assertEqual(discover.word_score('adserver2.example.com')[0], discover.STRONG_WORD_POINTS)
        self.assertEqual(discover.word_score('stats.example.com')[0], discover.WEAK_WORD_POINTS)
        self.assertEqual(discover.word_score('www.example.com'), (0, []))

    def test_whole_words_only(self):
        # "ad" inside another word does not count; "load" is not "ad", "headlines" is not "ads"
        self.assertEqual(discover.word_score('load.headlines.example.com')[0], 0)
        self.assertEqual(discover.word_score('ad.example.com')[0], discover.STRONG_WORD_POINTS)

    def test_word_points_are_capped(self):
        points, reasons = discover.word_score('ads.telemetry.metrics.tracking.example.com')
        self.assertEqual(points, discover.MAX_WORD_POINTS)
        self.assertEqual(len(reasons), 4)


class FindCandidatesTest(unittest.TestCase):
    def test_scores_and_orders(self):
        allowed = [
            {'domain': 'www.example.com', 'root': 'example.com', 'queries': 900},
            {'domain': 'metrics.vendor.com', 'root': 'vendor.com', 'queries': 50},
            {'domain': 'x1.cdn-zz.net', 'root': 'cdn-zz.net', 'queries': 5},
            {'domain': 'stats.shop.com', 'root': 'shop.com', 'queries': 70},
            {'domain': 'events.tv.com', 'root': 'tv.com', 'queries': 40},
        ]
        candidates = discover.find_candidates(
            allowed, blocked_roots={'tv.com'}, reference_domains={'cdn-zz.net'}, excluded=set())
        self.assertEqual([(c.domain, c.score) for c in candidates],
                         [('x1.cdn-zz.net', 4), ('metrics.vendor.com', 3), ('events.tv.com', 3)])
        self.assertIn('in a reference list (as cdn-zz.net)', candidates[0].reasons)
        self.assertIn('other tv.com subdomains are already blocked', candidates[2].reasons)

    def test_excluded_domains_and_subdomains(self):
        allowed = [{'domain': 'v10.events.data.microsoft.com', 'root': 'microsoft.com', 'queries': 9},
                   {'domain': 'telemetry.ok.com', 'queries': 9}]
        candidates = discover.find_candidates(allowed, set(), set(), excluded={'data.microsoft.com'})
        self.assertEqual([c.domain for c in candidates], ['telemetry.ok.com'])
        self.assertEqual(candidates[0].root, 'ok.com')


class DiscoverRunTest(unittest.TestCase):
    def test_reads_analytics_and_respects_allowlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = Paths(os.path.join(tmp, 'config'), os.path.join(tmp, 'output'))
            os.makedirs(paths.config_dir)
            write_text(paths.config('allow-domains.txt'), 'telemetry.allowed.com\n')
            write_text(paths.discover_ignore_file, 'ads.ignored.com\n')
            session = FakeSession(
                lists={'allowlist': [{'id': 'metrics.manual.com', 'active': True}]},
                analytics={
                    'default': [
                        {'domain': 'telemetry.allowed.com', 'root': 'allowed.com', 'queries': 1},
                        {'domain': 'ads.ignored.com', 'root': 'ignored.com', 'queries': 1},
                        {'domain': 'metrics.manual.com', 'root': 'manual.com', 'queries': 1},
                        {'domain': 'telemetry.tv.com', 'root': 'tv.com', 'queries': 30},
                    ],
                    'blocked': [{'domain': 'ads.tv.com', 'root': 'tv.com', 'queries': 3}],
                })
            client = NextDnsClient('k', PROFILE, session=session)
            candidates = discover.discover(client, paths, since='-1d', use_reference_lists=False)

            self.assertEqual([(c.domain, c.score) for c in candidates], [('telemetry.tv.com', 5)])
            statuses = [(c[3].get('status'), c[3].get('root')) for c in session.calls if 'analytics' in c[1]]
            self.assertEqual(statuses, [('default', None), ('blocked', 'true')])

            csv_path = paths.output('discover-candidates.csv')
            discover.write_candidates_csv(candidates, csv_path)
            with open(csv_path) as file:
                self.assertEqual(file.readline().strip(), 'domain,root,queries,score,reasons')


if __name__ == '__main__':
    unittest.main()
