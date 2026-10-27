"""Regression tests isolate Windows changes and never submit credentials."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from reconnect.adapters.bit import _get_response, _parse_jsonp, _BitPortalError
from reconnect.connectivity import ConnectivityChecker, ConnectivityResult
from reconnect.runner import run_once
from reconnect.windows_wifi import WindowsWifi, WifiError
from reconnect.cli import main


class RecoveryTests(unittest.TestCase):
    @patch("reconnect.windows_wifi.subprocess.run")
    def test_powershell_json_preserves_non_ascii_adapter_names(self, run):
        run.return_value = Mock(returncode=0, stdout='{"Name":"无线网络连接"}'.encode("utf-8"))
        code, output = WindowsWifi()._run(["powershell.exe", "-Command", "Get-NetAdapter"])
        self.assertEqual(json.loads(output)["Name"], "无线网络连接")

    def test_probe_falls_back_when_one_site_fails(self):
        response = Mock(status_code=200, url="https://two.example/")
        session = Mock()
        session.get.side_effect = [requests.ConnectionError(), response]
        checker = ConnectivityChecker(["https://one.example/", "https://two.example/"], session=session)
        self.assertTrue(checker.check().online)
        response.close.assert_called_once()

    @patch("reconnect.connectivity.time.sleep")
    def test_transient_probe_failure_is_confirmed_before_recovery(self, sleep):
        session = Mock()
        session.get.side_effect = [requests.ConnectionError(), Mock(status_code=204, url="https://one.example/")]
        self.assertTrue(ConnectivityChecker(["https://one.example/"], session=session).check().online)
        self.assertEqual(session.get.call_count, 2)

    def test_portal_redirect_is_not_internet(self):
        session = Mock()
        session.get.return_value = Mock(status_code=200, url="http://10.0.0.55/login")
        result = ConnectivityChecker(["http://one.example/"], session=session, attempts=1).check()
        self.assertFalse(result.online)

    @patch("reconnect.runner.ConnectivityChecker")
    def test_wifi_reconnect_can_restore_internet_without_credentials(self, checker):
        checker.return_value.check.side_effect = [ConnectivityResult(False), ConnectivityResult(True, "https://one.example/")]
        adapter = Mock()
        adapter.connect_access_network.return_value = True
        messages = []
        result = run_once(adapter, None, None, ["https://one.example/"], logger=messages.append)
        self.assertTrue(result.online)
        adapter.authenticate.assert_not_called()
        self.assertFalse(result.authentication_attempted)
        self.assertIn("https://one.example/", messages[-1])
        self.assertIn("未提交门户认证", messages[-1])
        self.assertNotIn("无需门户认证", messages[-1])

    @patch("reconnect.runner.ConnectivityChecker")
    def test_authentication_runs_only_after_wifi_and_failed_probe(self, checker):
        checker.return_value.check.side_effect = [ConnectivityResult(False), ConnectivityResult(False), ConnectivityResult(True)]
        adapter = Mock()
        adapter.connect_access_network.return_value = True
        adapter.authenticate.return_value = True
        self.assertTrue(run_once(adapter, "dummy", "dummy", ["https://one.example/"], logger=Mock()).online)
        adapter.authenticate.assert_called_once_with("dummy", "dummy")

    def test_already_associated_does_not_request_reassociation(self):
        wifi = WindowsWifi()
        wifi.prepare = Mock(return_value=[{"Name": "WLAN"}])
        wifi.connected_ssids = Mock(return_value={"bit-web"})
        wifi.wait_for_ipv4 = Mock()
        wifi._run = Mock()
        self.assertTrue(wifi.connect())
        wifi._run.assert_not_called()

    @patch("reconnect.windows_wifi.time.sleep")
    def test_disconnected_wifi_connects_saved_profile(self, sleep):
        wifi = WindowsWifi()
        wifi.prepare = Mock(return_value=[{"Name": "WLAN"}])
        wifi.connected_ssids = Mock(side_effect=[set(), set(), {"bit-web"}])
        wifi.wait_for_ipv4 = Mock()
        wifi._run = Mock(return_value=(0, ""))
        self.assertTrue(wifi.connect())
        self.assertIn("name=BIT-Web", wifi._run.call_args.args[0])
        wifi.wait_for_ipv4.assert_called_once()

    @patch("reconnect.windows_wifi.time.sleep")
    def test_missing_ipv4_renews_only_wireless_lease(self, sleep):
        wifi = WindowsWifi()
        wifi._run = Mock(side_effect=[
            (0, json.dumps([{"name": "WLAN", "ready": False, "dhcp": True}])),
            (0, ""),
            (0, json.dumps([{"name": "WLAN", "ready": True, "dhcp": True}])),
        ])
        wifi.wait_for_ipv4([{"Name": "WLAN"}])
        self.assertEqual(wifi._run.call_args_list[1].args[0], ["ipconfig", "/renew", "WLAN"])

    @patch("reconnect.windows_wifi.platform.system", return_value="Windows")
    @patch("reconnect.windows_wifi.ensure_software_radio")
    def test_admin_failure_has_actionable_sanitized_message(self, radio, system):
        wifi = WindowsWifi()
        wifi._run = Mock(return_value=(0, '{"ok":false,"reason":"ADMIN_OR_POLICY"}'))
        with self.assertRaisesRegex(WifiError, "管理员"):
            wifi.prepare()
        radio.assert_not_called()

    @patch("reconnect.adapters.bit.time.sleep")
    def test_read_only_gateway_requests_retry_transient_failure(self, sleep):
        session = Mock()
        session.get.side_effect = requests.ConnectionError("sensitive-url")
        with self.assertRaises(_BitPortalError) as error:
            _get_response(session, "http://gateway/", {}, 1, "门户页")
        self.assertEqual(session.get.call_count, 3)
        self.assertNotIn("sensitive-url", error.exception.safe_message)

    def test_login_request_is_not_replayed_automatically(self):
        session = Mock()
        session.get.side_effect = requests.ConnectionError()
        with self.assertRaises(_BitPortalError):
            _get_response(session, "http://gateway/", {}, 1, "认证请求")
        self.assertEqual(session.get.call_count, 1)

    def test_jsonp_and_plain_json_with_parentheses(self):
        self.assertEqual(_parse_jsonp('callback({"error":"ok"});')["error"], "ok")
        self.assertEqual(_parse_jsonp('{"error":"bad (request)"}')["error"], "bad (request)")

    def test_missing_open_profile_is_recreated_without_a_key(self):
        wifi = WindowsWifi({"wifi_security": "open"})

        def fake_run(command):
            if "show" in command:
                return 1, ""
            filename = next(value.split("=", 1)[1] for value in command if value.startswith("filename="))
            xml = Path(filename).read_text(encoding="utf-8")
            self.assertIn("<authentication>open</authentication>", xml)
            self.assertNotIn("sharedKey", xml)
            return 0, ""

        wifi._run = Mock(side_effect=fake_run)
        wifi.ensure_profile("BIT-Web", "BIT-Web")
        self.assertEqual(wifi._run.call_count, 2)

    def test_missing_secure_profile_is_not_replaced_by_open_network(self):
        wifi = WindowsWifi()
        wifi._run = Mock(return_value=(1, ""))
        with self.assertRaises(WifiError):
            wifi.ensure_profile("Secure", "Secure")
        self.assertEqual(wifi._run.call_count, 1)

    @patch("reconnect.windows_wifi.time.sleep")
    @patch("reconnect.windows_wifi.time.monotonic", side_effect=[0, 0, 31])
    def test_invalid_static_ip_is_not_overwritten(self, monotonic, sleep):
        wifi = WindowsWifi()
        wifi._run = Mock(return_value=(0, '[{"name":"WLAN","ready":false,"dhcp":false}]'))
        with self.assertRaises(WifiError):
            wifi.wait_for_ipv4([{"Name": "WLAN"}])
        self.assertEqual(wifi._run.call_count, 1)



if __name__ == "__main__":
    unittest.main()
