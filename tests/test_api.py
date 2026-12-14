import unittest
from unittest import mock

import requests

from nextdns_manager import api
from tests.helpers import PROFILE, FakeSession, fake_response


class RetryDelayTest(unittest.TestCase):
    def test_uses_numeric_retry_after(self):
        self.assertEqual(api.retry_delay(fake_response(429, headers={'Retry-After': '12'}), 0), 12)

    def test_falls_back_to_backoff(self):
        base = api.RETRY_BASE_DELAY_SECONDS
        self.assertEqual(api.retry_delay(None, 0), base)
        self.assertEqual(api.retry_delay(None, 3), base * 8)
        date = fake_response(429, headers={'Retry-After': 'Wed, 21 Oct 2026 07:28:00 GMT'})
        self.assertEqual(api.retry_delay(date, 1), base * 2)


class RequestTest(unittest.TestCase):
    def client(self, *responses):
        session = mock.Mock()
        session.headers = {}
        session.request.side_effect = list(responses)
        self.sleep = mock.Mock()
        return api.NextDnsClient('key123', PROFILE, session=session, sleep=self.sleep), session

    def test_sends_key_and_payload(self):
        client, session = self.client(fake_response(204))
        self.assertTrue(client.replace_collection('denylist', [{'id': 'a.com'}]))
        self.assertEqual(session.headers['X-Api-Key'], 'key123')
        args, kwargs = session.request.call_args
        self.assertEqual(args, ('PUT', f'https://api.nextdns.io/profiles/{PROFILE}/denylist'))
        self.assertEqual(kwargs['json'], [{'id': 'a.com'}])
        self.assertEqual(kwargs['timeout'], api.REQUEST_TIMEOUT_SECONDS)

    def test_errors_in_a_200_response_are_failures(self):
        client, _ = self.client(fake_response(200, {'errors': [{'code': 'duplicate'}]}))
        self.assertFalse(client.add_to_collection('denylist', {'id': 'a.com'}))

    def test_client_errors_are_not_retried(self):
        client, session = self.client(fake_response(400, {'errors': [{'code': 'listLimitExceeded'}]}))
        with self.assertLogs(api.log, level='ERROR') as logs:
            import logging
            logging.disable(logging.NOTSET)
            try:
                self.assertFalse(client.replace_collection('denylist', []))
            finally:
                logging.disable(logging.CRITICAL)
        self.assertIn('listLimitExceeded', logs.output[0])
        self.assertEqual(session.request.call_count, 1)

    def test_retries_429_with_retry_after(self):
        client, _ = self.client(fake_response(429, headers={'Retry-After': '7'}), fake_response(204))
        self.assertTrue(client.replace_collection('denylist', []))
        self.sleep.assert_called_once_with(7)

    def test_retries_network_errors_and_5xx(self):
        client, session = self.client(requests.Timeout(), fake_response(503), fake_response(200, {'data': []}))
        self.assertEqual(client.get_collection('denylist'), [])
        self.assertEqual(session.request.call_count, 3)

    def test_gives_up(self):
        client, session = self.client(*[fake_response(429)] * (api.MAX_RETRIES + 1))
        self.assertIsNone(client.get_collection('denylist'))
        self.assertEqual(session.request.call_count, api.MAX_RETRIES + 1)


class PaginationTest(unittest.TestCase):
    def test_follows_cursor_and_passes_filters(self):
        rows = [{'domain': f'd{i}.com', 'queries': 10 - i} for i in range(5)]
        session = FakeSession(analytics={'default': rows}, page_size=2)
        client = api.NextDnsClient('k', PROFILE, session=session)
        self.assertEqual(client.domain_analytics(status='default', since='-7d', device='tv'), rows)
        params = [c[3] for c in session.calls]
        self.assertEqual(len(params), 3)
        self.assertEqual(params[0], {'status': 'default', 'from': '-7d', 'device': 'tv', 'limit': 1000})
        self.assertEqual(params[1]['cursor'], '2')

    def test_max_items(self):
        rows = [{'domain': f'd{i}.com', 'queries': 1} for i in range(5)]
        session = FakeSession(analytics={'default': rows}, page_size=2)
        client = api.NextDnsClient('k', PROFILE, session=session)
        self.assertEqual(len(client.domain_analytics(status='default', max_items=3)), 3)
        self.assertEqual(len(session.calls), 2)


if __name__ == '__main__':
    unittest.main()
