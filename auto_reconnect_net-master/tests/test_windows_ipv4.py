"""Replay IPv4 discovery in Windows PowerShell without changing the network."""

import os
import unittest
from unittest.mock import Mock, patch

from reconnect.windows_wifi import WindowsWifi
from reconnect.adapters.bit import Adapter
from reconnect.connectivity import ConnectivityResult
from reconnect.runner import run_once


@unittest.skipUnless(os.name == 'nt', 'Windows PowerShell regression')
class WindowsIPv4Tests(unittest.TestCase):
    @patch('reconnect.windows_wifi.time.sleep')
    @patch('reconnect.windows_wifi.time.monotonic', side_effect=[0, 0, 31])
    def test_saved_adapter_name_matches_powershell_json_array(self, clock, sleep):
        wifi = WindowsWifi()
        real_run = wifi._run
        fixture = r'''
function Get-NetAdapter {
    [pscustomobject]@{Name='WLAN'; Status='Up'; ifIndex=22}
}
function Get-NetIPAddress {
    [pscustomobject]@{IPAddress='10.0.0.2'; AddressState='Preferred'}
}
function Get-NetIPInterface {
    [pscustomobject]@{Dhcp='Enabled'}
}
'''

        def replay(command, **kwargs):
            self.assertEqual(command[0], 'powershell.exe', 'An assigned IPv4 must not trigger DHCP renewal')
            command = list(command)
            command[-1] = fixture + command[-1]
            return real_run(command, **kwargs)

        wifi._run = Mock(side_effect=replay)
        wifi.wait_for_ipv4([{'Name': 'WLAN'}])
        self.assertEqual(wifi._run.call_count, 1)
        sleep.assert_not_called()

        # Replay the reported state: Wi-Fi and IPv4 are ready, but Internet
        # is still blocked by the portal. Authentication must be submitted.
        clock.side_effect = [0, 0, 31]
        wifi.prepare = Mock(return_value=[{'Name': 'WLAN'}])
        wifi.connected_ssids = Mock(return_value={'bit-web'})
        adapter = Adapter()
        adapter.authentication_status = Mock(side_effect=[False, True])
        adapter.authenticate = Mock(return_value=True)
        with patch('reconnect.adapters.bit.WindowsWifi', return_value=wifi), patch('reconnect.runner.ConnectivityChecker') as checker:
            checker.return_value.check.side_effect = [
                ConnectivityResult(False), ConnectivityResult(False), ConnectivityResult(True),
            ]
            result = run_once(adapter, 'fixture-account', 'fixture-password', ['https://example.test'], logger=Mock())
        adapter.authenticate.assert_called_once_with('fixture-account', 'fixture-password')
        self.assertTrue(result.online)


if __name__ == '__main__':
    unittest.main()
