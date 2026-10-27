"""A reachable public site cannot replace BIT gateway authentication."""

import unittest
from unittest.mock import Mock, patch

from reconnect.adapters.bit import Adapter
from reconnect.connectivity import ConnectivityResult
from reconnect.runner import run_once


class PortalVerificationTests(unittest.TestCase):
    def adapter(self, states):
        adapter = Adapter()
        adapter.connect_access_network = Mock(return_value=True)
        adapter.authentication_status = Mock(side_effect=states)
        adapter.authenticate = Mock(return_value=True)
        return adapter

    @patch('reconnect.runner.ConnectivityChecker')
    def test_reachable_site_still_requires_login_when_gateway_offline(self, checker):
        checker.return_value.check.return_value = ConnectivityResult(True, 'https://example.test')
        adapter = self.adapter([False, True])
        result = run_once(adapter, 'fixture', 'fixture', ['https://example.test'], logger=Mock())
        adapter.authenticate.assert_called_once_with('fixture', 'fixture')
        self.assertTrue(result.online)
        self.assertTrue(result.authentication_verified)

    @patch('reconnect.runner.ConnectivityChecker')
    def test_reachable_site_without_credentials_cannot_report_success(self, checker):
        checker.return_value.check.return_value = ConnectivityResult(True)
        result = run_once(self.adapter([False]), None, None, ['https://example.test'], logger=Mock())
        self.assertFalse(result.online)

    @patch('reconnect.runner.ConnectivityChecker')
    def test_existing_gateway_session_does_not_submit_login(self, checker):
        checker.return_value.check.return_value = ConnectivityResult(True)
        adapter = self.adapter([True])
        result = run_once(adapter, None, None, ['https://example.test'], logger=Mock())
        self.assertTrue(result.online)
        adapter.authenticate.assert_not_called()
        adapter.authentication_status.assert_called_once()

    @patch('reconnect.runner.ConnectivityChecker')
    def test_login_acknowledgement_is_not_verified_session(self, checker):
        checker.return_value.check.return_value = ConnectivityResult(True)
        adapter = self.adapter([False, False])
        result = run_once(adapter, 'fixture', 'fixture', ['https://example.test'], logger=Mock())
        self.assertFalse(result.online)
        self.assertTrue(result.authentication_attempted)

    @patch('reconnect.runner.ConnectivityChecker')
    def test_gateway_online_but_external_probe_fails_is_not_success(self, checker):
        checker.return_value.check.return_value = ConnectivityResult(False)
        result = run_once(self.adapter([True]), None, None, ['https://example.test'], logger=Mock())
        self.assertFalse(result.online)

    @patch('reconnect.runner.ConnectivityChecker')
    def test_initial_probe_success_cannot_mask_failed_final_probe(self, checker):
        checker.return_value.check.side_effect = [ConnectivityResult(True), ConnectivityResult(True), ConnectivityResult(False)]
        result = run_once(self.adapter([False, True]), 'fixture', 'fixture', ['https://example.test'], logger=Mock())
        self.assertTrue(result.authentication_verified)
        self.assertFalse(result.online)

    @patch('reconnect.runner.ConnectivityChecker')
    def test_unknown_status_after_login_cannot_report_success(self, checker):
        checker.return_value.check.return_value = ConnectivityResult(True)
        adapter = self.adapter([None, RuntimeError('sensitive details')])
        messages = []
        result = run_once(adapter, 'fixture', 'fixture', ['https://example.test'], logger=messages.append)
        self.assertFalse(result.online)
        adapter.authenticate.assert_called_once()
        self.assertNotIn('sensitive details', '\n'.join(messages))

    @patch('reconnect.adapters.bit._get_jsonp')
    def test_bit_online_status_requires_explicit_online_user(self, get):
        get.side_effect = [{'error': 'ok', 'user_name': 'fixture'}, {'error': 'not_online_error'}, {'error': 'ok'}]
        adapter = Adapter()
        self.assertTrue(adapter.authentication_status())
        self.assertFalse(adapter.authentication_status())
        self.assertIsNone(adapter.authentication_status())


if __name__ == '__main__':
    unittest.main()
