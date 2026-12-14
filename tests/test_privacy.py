import unittest

from nextdns_manager import privacy
from nextdns_manager.api import NextDnsClient
from tests.helpers import PROFILE, FakeSession


def session():
    return FakeSession(
        lists={'privacy/natives': [{'id': 'apple'}], 'privacy/blocklists': [{'id': 'oisd'}]},
        privacy={'disguisedTrackers': False, 'allowAffiliate': True},
        security={'cryptojacking': True, 'nrd': False},
        catalogs={'natives': [{'id': 'samsung', 'name': 'Samsung'}, {'id': 'apple', 'name': 'Apple'}]},
    )


class AuditTest(unittest.TestCase):
    def test_reports_what_is_off(self):
        audit = privacy.audit_profile(NextDnsClient('k', PROFILE, session=session()))
        self.assertEqual(audit.enabled_natives, ['apple'])
        self.assertEqual([n['id'] for n in audit.missing_natives], ['samsung'])
        self.assertEqual(audit.enabled_blocklists, ['oisd'])
        self.assertEqual(audit.privacy_off, ['disguisedTrackers'])
        self.assertEqual(audit.security_off, ['nrd'])

    def test_enable_adds_natives_and_settings_only(self):
        fake = session()
        client = NextDnsClient('k', PROFILE, session=fake)
        self.assertTrue(privacy.enable_privacy(client, ['samsung', 'apple'], ['disguisedTrackers']))
        self.assertEqual(fake.writes(), [('POST', 'privacy/natives', {'id': 'samsung'}),
                                         ('PATCH', 'privacy', {'disguisedTrackers': True})])

    def test_unknown_setting_is_refused(self):
        fake = session()
        self.assertFalse(privacy.enable_privacy(NextDnsClient('k', PROFILE, session=fake), [], ['allowAffiliate']))
        self.assertEqual(fake.writes(), [])


if __name__ == '__main__':
    unittest.main()
