import contextlib
import io
import logging
import os
import tempfile
import unittest
from unittest import mock

from nextdns_manager import cli, logs, sources
from nextdns_manager.config import Credentials
from tests.helpers import PROFILE, FakeSession, fake_response, write_text

ENV = {'NEXTDNS_API_KEY': 'key123', 'NEXTDNS_PROFILE_ID': PROFILE}


class CredentialsTest(unittest.TestCase):
    def test_reads_environment(self):
        credentials = Credentials.from_environment({'NEXTDNS_API_KEY': ' k ', 'NEXTDNS_PROFILE_ID': 'p'})
        self.assertEqual((credentials.api_key, credentials.profile_id), ('k', 'p'))
        self.assertTrue(credentials.is_complete)
        self.assertFalse(Credentials.from_environment({}).is_complete)


class CliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = os.path.join(tmp.name, 'config')
        self.output = os.path.join(tmp.name, 'output')
        os.makedirs(self.config)
        write_text(os.path.join(self.config, 'allow-domains.txt'), '# c\nwww.Example.com\n')
        write_text(os.path.join(self.config, 'deny-domains.txt'), '0.0.0.0 bad.com\nads.bad.com\n')
        write_text(os.path.join(self.config, 'allow-sources.txt'), '')
        write_text(os.path.join(self.config, 'deny-sources.txt'), '')
        write_text(os.path.join(self.config, 'native-blocklists.txt'), 'nextdns-recommended\n')
        self.session = FakeSession()
        fake_session = self.session

        def fake_init(client, api_key, profile_id, session=None, sleep=None):
            client.profile_id = profile_id
            client.session = fake_session
            client._sleep = lambda seconds: None

        for patcher in (mock.patch.object(cli, 'setup_logging'),
                        mock.patch.object(cli.NextDnsClient, '__init__', fake_init)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv, environ=ENV):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main(['--config-dir', self.config, '--output-dir', self.output, *argv], environ=environ)
        return code, out.getvalue()

    def read_output(self, name):
        with open(os.path.join(self.output, name)) as file:
            return file.read().split()

    def test_dry_run_never_calls_the_api(self):
        write_text(os.path.join(self.config, 'deny-sources.txt'), 'https://x/list.txt\n')
        with mock.patch.object(sources.requests, 'get', return_value=fake_response(text='ads.net\n', content_type='text/plain')):
            code, _ = self.run_cli('sync', '--dry-run', environ={})
        self.assertEqual(code, 0)
        self.assertEqual(self.session.calls, [])
        self.assertEqual(self.read_output('allowlist.txt'), ['www.example.com'])
        self.assertEqual(self.read_output('denylist.txt'), ['bad.com', 'ads.net'])

    def test_sync_sends_one_put_per_list(self):
        code, _ = self.run_cli('sync')
        self.assertEqual(code, 0)
        self.assertEqual(self.session.collections['allowlist'], [{'id': 'www.example.com', 'active': True}])
        self.assertEqual(self.session.collections['denylist'], [{'id': 'bad.com', 'active': True}])
        self.assertEqual(self.session.collections['privacy/blocklists'], [{'id': 'nextdns-recommended'}])
        self.assertEqual(len(self.session.writes()), 3)

    def test_sync_exits_1_when_a_write_fails(self):
        self.session.fail[('PUT', 'denylist')] = fake_response(400, {'errors': [{'code': 'listLimitExceeded'}]})
        self.assertEqual(self.run_cli('sync')[0], 1)

    def test_missing_credentials_fail(self):
        for command in ('sync', 'blocklists', 'privacy', 'discover'):
            self.assertEqual(self.run_cli(command, environ={})[0], 1, command)

    def test_blocklists_prints_catalog(self):
        self.session.catalogs['blocklists'] = [{'id': 'oisd', 'name': 'OISD', 'entries': 10}]
        code, out = self.run_cli('blocklists')
        self.assertEqual(code, 0)
        self.assertIn('oisd', out)

    def test_discover_reports_and_applies(self):
        self.session.analytics = {'default': [{'domain': 'telemetry.tv.com', 'root': 'tv.com', 'queries': 3},
                                              {'domain': 'metrics.app.com', 'root': 'app.com', 'queries': 3}],
                                  'blocked': [{'domain': 'ads.tv.com', 'root': 'tv.com', 'queries': 1}]}
        code, out = self.run_cli('discover', '--no-reference-lists')
        self.assertEqual(code, 0)
        self.assertIn('telemetry.tv.com', out)
        self.assertEqual(self.session.writes(), [])

        code, _ = self.run_cli('discover', '--no-reference-lists', '--apply')
        self.assertEqual(code, 0)
        self.assertEqual(self.session.collections['denylist'], [{'id': 'telemetry.tv.com', 'active': True}])

    def test_privacy_audit_and_enable(self):
        self.session.catalogs['natives'] = [{'id': 'samsung', 'name': 'Samsung'}]
        self.session.privacy = {'disguisedTrackers': False}
        code, out = self.run_cli('privacy', '--enable-native', 'samsung', '--enable-setting', 'disguisedTrackers')
        self.assertEqual(code, 0)
        self.assertEqual(self.session.collections['privacy/natives'], [{'id': 'samsung'}])
        self.assertTrue(self.session.privacy['disguisedTrackers'])
        self.assertIn('Every recommended protection is on.', out)


class LoggingTest(unittest.TestCase):
    def test_no_duplicate_handlers_and_plain_file(self):
        root = logging.getLogger()
        before = len(root.handlers)
        level = root.level
        with tempfile.TemporaryDirectory() as tmp:
            logs.setup_logging(logging.DEBUG, tmp)
            log_file = logs.setup_logging(logging.INFO, tmp)
            try:
                self.assertEqual(len(root.handlers), before + 2)
                self.assertTrue(os.path.basename(log_file).startswith('nextdns-manager_'))
            finally:
                for handler in list(logs._installed_handlers):
                    root.removeHandler(handler)
                    handler.close()
                logs._installed_handlers.clear()
                root.setLevel(level)

    def test_colours(self):
        record = logging.LogRecord('t', logging.ERROR, __file__, 1, 'hello', None, None)
        self.assertEqual(logs.ColourFormatter('%(message)s').format(record), '\033[91mhello\033[0m')


if __name__ == '__main__':
    unittest.main()
