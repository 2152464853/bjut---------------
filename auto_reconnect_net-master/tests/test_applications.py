"""UU watchdog tests never start or stop the real remote-access application."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from reconnect.applications import ApplicationMonitor, ApplicationStatus
from reconnect.uu_remote import build_monitor, icon_executable, settings_for


class ApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.executable = Path(self.temporary.name) / 'GameViewer.exe'
        self.executable.touch()
        self.paths = [self.executable, self.executable.parent / 'bin' / 'GameViewer.exe']
        self.monitor = ApplicationMonitor(self.executable, self.paths, 'UU 远程')
        self.monitor.startup_wait = 0

    def process(self, name='GameViewer.exe', path=None, pid=100):
        return SimpleNamespace(info={'name': name, 'exe': path, 'pid': pid})

    @patch('reconnect.applications.session_id', return_value=1)
    @patch('reconnect.applications.psutil.process_iter')
    def test_real_client_in_bin_is_running(self, processes, session):
        processes.return_value = [self.process(path=str(self.paths[1]))]
        self.assertEqual(self.monitor.inspect().state, 'running')

    @patch('reconnect.applications.session_id', return_value=1)
    @patch('reconnect.applications.psutil.process_iter')
    def test_services_and_uu_booster_are_not_client(self, processes, session):
        processes.return_value = [self.process(name=name) for name in ['MuMuRemoteService.exe', 'MuMuRemoteBackend.exe', 'uu_launcher.exe']]
        self.assertEqual(self.monitor.inspect().state, 'stopped')

    @patch('reconnect.applications.session_id', return_value=1)
    @patch('reconnect.applications.psutil.process_iter')
    def test_same_name_different_installation_is_not_client(self, processes, session):
        processes.return_value = [self.process(path=str(self.executable.parent / 'other' / 'GameViewer.exe'))]
        self.assertEqual(self.monitor.inspect().state, 'stopped')

    @patch('reconnect.applications.session_id', side_effect=[1, 2])
    @patch('reconnect.applications.psutil.process_iter')
    def test_other_login_session_does_not_count(self, processes, session):
        processes.return_value = [self.process(path=str(self.executable))]
        self.assertEqual(self.monitor.inspect().state, 'stopped')

    @patch('reconnect.applications.session_id', return_value=1)
    @patch('reconnect.applications.psutil.process_iter')
    @patch('reconnect.applications.subprocess.Popen')
    def test_unreadable_process_is_unknown_and_not_duplicated(self, spawn, processes, session):
        processes.return_value = [self.process(path=None)]
        self.assertEqual(self.monitor.tick(Mock()).state, 'unknown')
        spawn.assert_not_called()

    @patch('reconnect.applications.subprocess.Popen')
    @patch('reconnect.applications.time.time')
    def test_launch_is_verified_and_retries_are_limited(self, clock, spawn):
        self.monitor.inspect = Mock(return_value=ApplicationStatus('stopped', '未运行', 1))
        clock.return_value = 0
        self.assertEqual(self.monitor.tick(Mock()).state, 'starting')
        clock.return_value = 15
        self.assertEqual(self.monitor.tick(Mock()).state, 'cooldown')
        clock.return_value = 61
        self.assertEqual(self.monitor.tick(Mock()).state, 'starting')
        self.assertEqual(spawn.call_count, 2)
        self.assertEqual(spawn.call_args.args[0], [str(self.executable)])
        self.assertNotIn('shell', spawn.call_args.kwargs)

    @patch('reconnect.applications.subprocess.Popen')
    def test_running_client_is_not_launched(self, spawn):
        self.monitor.inspect = Mock(return_value=ApplicationStatus('running', '正在运行', 1))
        self.assertEqual(self.monitor.tick(Mock()).state, 'running')
        spawn.assert_not_called()

    @patch('reconnect.applications.subprocess.Popen', side_effect=PermissionError('private text'))
    def test_launch_failure_is_sanitized(self, spawn):
        self.monitor.inspect = Mock(return_value=ApplicationStatus('stopped', '未运行', 1))
        status = self.monitor.tick(Mock())
        self.assertEqual(status.state, 'start_failed')
        self.assertNotIn('private text', status.message)

    @patch('reconnect.applications.subprocess.Popen')
    def test_monitor_only_does_not_launch(self, spawn):
        self.monitor.auto_start = False
        self.monitor.inspect = Mock(return_value=ApplicationStatus('stopped', '未运行', 1))
        self.assertEqual(self.monitor.tick(Mock()).state, 'stopped')
        spawn.assert_not_called()

    def test_invalid_settings_rejected(self):
        for value in [{'enabled': 'yes'}, {'auto_start': 1}, {'restart_cooldown_seconds': 0}, {'restart_cooldown_seconds': float('nan')}, {'executable': []}]:
            with self.subTest(value=value), self.assertRaises(ValueError):
                settings_for({'uu_remote': value})

    def test_quoted_registry_icon_path(self):
        self.assertEqual(icon_executable('"D:\\Program Files\\UU\\GameViewer.exe",0'), Path('D:/Program Files/UU/GameViewer.exe'))
        self.assertIsNone(icon_executable('"D:\\UU.exe" --bad-argument'))

    def test_explicit_path_builds_launcher_and_bin_candidates(self):
        monitor = build_monitor({'uu_remote': {'executable': str(self.executable)}})
        self.assertIn(str(self.paths[1].resolve()).casefold(), monitor.process_paths)



if __name__ == '__main__':
    unittest.main()
