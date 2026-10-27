"""Single-run scheduling tests never authenticate or open the real UU client."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from dotenv import dotenv_values
from reconnect import cli, manage
from reconnect.applications import ApplicationMonitor, ApplicationStatus
from reconnect.runtime import MonitorSession, RunAlreadyActive, read_state


class SchedulingTests(unittest.TestCase):
    def test_lock_rejects_overlap_and_is_released(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with MonitorSession(root):
                with self.assertRaises(RunAlreadyActive):
                    with MonitorSession(root):
                        pass
            with MonitorSession(root) as session:
                session.update(exit_code=0)
            self.assertEqual(read_state(root)['phase'], 'finished')

    @patch('reconnect.manage.monitor_process', return_value=None)
    @patch('reconnect.manage.getpass', return_value="pa'ss #word")
    @patch('builtins.input', side_effect=['bjut', 'student'])
    def test_switch_school_preserves_uu_and_separates_secrets(self, *mocks):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            original = {'school': 'bit', 'school_settings': {'wifi_ssid': 'old'}, 'uu_remote': {'enabled': True}}
            (root / 'config.json').write_text(json.dumps(original), encoding='utf-8')
            (root / '.env').write_text('OTHER_KEY=keep\n', encoding='utf-8')
            with patch.object(manage, 'ROOT', root), patch.object(manage, 'school_config', return_value={'school': 'bjut', 'school_settings': {}}):
                manage.setup()
            saved = json.loads((root / 'config.json').read_text())
            self.assertEqual(saved['school_settings'], {})
            self.assertEqual(saved['uu_remote'], {'enabled': True})
            self.assertNotIn('check_interval_seconds', saved)
            values = dotenv_values(root / '.env')
            self.assertEqual(values['OTHER_KEY'], 'keep')
            self.assertEqual(values['CAMPUS_PASSWORD'], "pa'ss #word")
            self.assertNotIn('pa', (root / 'config.json').read_text())

    def test_persistent_cooldown_survives_a_new_script_process(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / 'GameViewer.exe'
            executable.touch()
            state = Path(directory) / 'attempt.json'
            first = ApplicationMonitor(executable, [executable], 'UU')
            first.state_path = state
            first.last_attempt = 100
            first._save_attempt()
            second = ApplicationMonitor(executable, [executable], 'UU')
            second.state_path = state
            second.inspect = Mock(return_value=ApplicationStatus('stopped', 'stopped', 110))
            with patch('reconnect.applications.time.time', return_value=110), patch('reconnect.applications.subprocess.Popen') as spawn:
                self.assertEqual(second.tick(Mock()).state, 'cooldown')
                spawn.assert_not_called()

    def run_case(self, network=True, application='running', network_exception=None, app_exception=None):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / 'config.json'
            config.write_text('{"school":"bit","uu_remote":{"enabled":true}}')
            with patch.object(cli, 'MonitorSession'), patch.object(cli, 'load_dotenv'), patch.object(cli, '_configure_logging'), \
                 patch.object(cli, '_network', return_value=Mock(online=network), side_effect=network_exception) as run, \
                 patch.object(cli, 'build_monitor') as build:
                build.return_value.tick.return_value = ApplicationStatus(application, 'test', 1)
                build.return_value.tick.side_effect = app_exception
                code = cli.main(['--config', str(config)])
                self.assertEqual(run.call_count, 1)
                self.assertEqual(build.return_value.tick.call_count, 1)
                return code

    def test_all_checks_healthy_returns_zero(self):
        self.assertEqual(self.run_case(), 0)

    def test_network_offline_does_not_skip_uu(self):
        self.assertEqual(self.run_case(network=False), 1)

    def test_network_exception_does_not_skip_uu(self):
        self.assertEqual(self.run_case(network_exception=OSError('private')), 1)

    def test_uu_exception_does_not_skip_network(self):
        self.assertEqual(self.run_case(app_exception=OSError('private')), 1)

    def test_unconfirmed_uu_start_is_not_success(self):
        self.assertEqual(self.run_case(application='starting'), 1)

    def test_invalid_network_config_still_checks_uu(self):
        self.assertEqual(self.run_case(network_exception=ValueError('invalid')), 2)

    @patch.object(cli, '_main')
    @patch.object(cli, 'MonitorSession', side_effect=RunAlreadyActive())
    def test_overlapping_run_is_skipped_without_actions(self, session, run):
        self.assertEqual(cli.main([]), 0)
        run.assert_not_called()

    @patch.object(cli, 'MonitorSession')
    @patch.object(cli, 'load_dotenv')
    @patch.object(cli, '_configure_logging')
    @patch.object(cli, 'run_once', return_value=Mock(online=True))
    @patch.object(cli, 'load_adapter')
    def test_school_override_loads_new_defaults(self, adapter, run, logging, dotenv, session):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.json'
            path.write_text('{"school":"bjut","school_settings":{"portal_url":"wrong"}}')
            self.assertEqual(cli.main(['--config', str(path), '--school', 'bit']), 0)
            self.assertEqual(adapter.call_args.args[1]['portal_url'], 'http://10.0.0.55')

    def test_process_exits_after_one_round_from_another_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'config.json').write_text('{"school":"bit"}')
            source = (
                'import sys\nfrom pathlib import Path\nfrom unittest.mock import Mock, patch\n'
                f'sys.path.insert(0, {str(cli.ROOT)!r})\nfrom reconnect import cli\n'
                f'cli.ROOT=Path({str(root)!r})\n'
                'with patch.object(cli,"load_dotenv"), patch.object(cli,"_network",return_value=Mock(online=True)) as run:\n'
                '    code=cli.main([])\n    assert run.call_count==1\n    raise SystemExit(code)\n'
            )
            result = subprocess.run([sys.executable, '-c', source], cwd=str(root), capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(read_state(root)['exit_code'], 0)
            self.assertEqual(read_state(root)['phase'], 'finished')

    def test_real_entry_prints_scheduler_fields_without_checking_network(self):
        with tempfile.TemporaryDirectory() as directory:
            environment = dict(os.environ, PYTHONIOENCODING='utf-8')
            result = subprocess.run([sys.executable, str(cli.ROOT / 'monitor.py'), '--task-info'],
                                    cwd=directory, capture_output=True, timeout=15, env=environment)
            self.assertEqual(result.returncode, 0, result.stderr)
            output = result.stdout.decode('utf-8')
            self.assertIn('程序或脚本：', output)
            self.assertIn(str(cli.ROOT / 'monitor.py'), output)
            self.assertIn(str(cli.ROOT / 'config.json'), output)
            self.assertNotIn('请输入', output)


if __name__ == '__main__':
    unittest.main()
