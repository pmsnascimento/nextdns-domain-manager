import importlib
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lib_authentication  # noqa: E402


class AuthenticationTest(unittest.TestCase):
    def tearDown(self):
        importlib.reload(lib_authentication)

    def test_reads_environment(self):
        with mock.patch.dict(os.environ, {'NEXTDNS_API_KEY': 'k', 'NEXTDNS_PROFILE_ID': 'p'}):
            importlib.reload(lib_authentication)
        self.assertEqual(lib_authentication.NEXTDNS_API_KEY, 'k')
        self.assertEqual(lib_authentication.NEXTDNS_PROFILE_ID, 'p')

    def test_empty_when_unset(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('NEXTDNS_')}
        with mock.patch.dict(os.environ, env, clear=True):
            importlib.reload(lib_authentication)
        self.assertEqual(lib_authentication.NEXTDNS_API_KEY, '')
        self.assertEqual(lib_authentication.NEXTDNS_PROFILE_ID, '')


if __name__ == '__main__':
    unittest.main()
