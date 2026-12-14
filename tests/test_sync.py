import unittest
from unittest import mock

from nextdns_manager import sync
from nextdns_manager.api import NextDnsClient
from tests.helpers import PROFILE, FakeSession


def client_for(session):
    return NextDnsClient('k', PROFILE, session=session)


class BuildEntriesTest(unittest.TestCase):
    def test_limit_keeps_highest_priority(self):
        entries, left_out = sync.build_entries(['a.com', 'b.com', 'c.com'], limit=2)
        self.assertEqual([e['id'] for e in entries], ['a.com', 'b.com'])
        self.assertEqual(left_out, 1)

    def test_existing_entries_are_kept_and_count_towards_limit(self):
        existing = [{'id': 'manual.com', 'active': True}, {'id': 'paused.com', 'active': False}]
        entries, left_out = sync.build_entries(['new.com', 'more.com', 'paused.com'], existing, limit=3)
        self.assertEqual(entries, [{'id': 'manual.com', 'active': True}, {'id': 'paused.com', 'active': False},
                                   {'id': 'new.com', 'active': True}])
        self.assertEqual(left_out, 1)

    def test_skips_domains_covered_by_active_existing_entry(self):
        entries, _ = sync.build_entries(['ads.manual.com'], [{'id': 'manual.com', 'active': True}])
        self.assertEqual([e['id'] for e in entries], ['manual.com'])

    def test_body_size_limit(self):
        domains = [f'{"a" * 60}{i}.example.com' for i in range(5000)]
        entries, left_out = sync.build_entries(domains, max_body_bytes=10_000)
        self.assertLessEqual(sync.body_size(entries), 10_000)
        self.assertEqual(len(entries) + left_out, 5000)
        self.assertGreater(left_out, 0)


class SyncListTest(unittest.TestCase):
    def test_one_put_keeps_existing_entries(self):
        session = FakeSession({'denylist': [{'id': 'manual.com', 'active': False}]})
        self.assertTrue(sync.sync_list(client_for(session), 'denylist', ['a.com', 'b.com']))
        self.assertEqual(len(session.writes()), 1)
        self.assertEqual([e['id'] for e in session.collections['denylist']], ['manual.com', 'a.com', 'b.com'])

    def test_replace_removes_entries_not_in_sources(self):
        session = FakeSession({'denylist': [{'id': 'old.com', 'active': True}]})
        self.assertTrue(sync.sync_list(client_for(session), 'denylist', ['a.com'], replace=True))
        self.assertEqual(session.collections['denylist'], [{'id': 'a.com', 'active': True}])

    def test_no_write_when_up_to_date(self):
        session = FakeSession({'denylist': [{'id': 'a.com', 'active': True}]})
        self.assertTrue(sync.sync_list(client_for(session), 'denylist', ['a.com']))
        self.assertEqual(session.writes(), [])

    def test_collection_items_only_added(self):
        session = FakeSession({'privacy/blocklists': [{'id': 'oisd'}]})
        self.assertTrue(sync.enable_collection_items(client_for(session), 'privacy/blocklists',
                                                     ['oisd', 'nextdns-recommended']))
        self.assertEqual(session.writes(), [('POST', 'privacy/blocklists', {'id': 'nextdns-recommended'})])

    def test_failed_read_sends_nothing(self):
        session = FakeSession()
        with mock.patch.object(NextDnsClient, 'get_collection', return_value=None):
            self.assertFalse(sync.sync_list(client_for(session), 'denylist', ['a.com']))
        self.assertEqual(session.writes(), [])


if __name__ == '__main__':
    unittest.main()
