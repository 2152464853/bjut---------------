"""One-shot checks for external schedulers; no menu or monitoring loop."""

import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
import math
import os
from pathlib import Path
import sys
import subprocess
import time

from dotenv import load_dotenv

from .adapters import load_adapter
from .applications import ApplicationStatus
from .runner import run_once
from .runtime import MonitorSession, RunAlreadyActive
from .uu_remote import build_monitor, settings_for


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = {
    'account_env': 'CAMPUS_ACCOUNT', 'password_env': 'CAMPUS_PASSWORD',
    'check_urls': ['https://www.baidu.com', 'https://www.bing.com'],
    'timeout': 8, 'school_settings': {},
}


def _configure_logging(log_path):
    logger = logging.getLogger('campus_reconnect')
    logger.setLevel(logging.INFO)
    for handler in logger.handlers[:]:
        handler.close()
        logger.removeHandler(handler)
    formatter = logging.Formatter('%(asctime)s %(levelname)s %(message)s')
    handler = RotatingFileHandler(str(log_path), maxBytes=1024 * 1024, backupCount=3, encoding='utf-8')
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    if sys.stderr is not None:
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        logger.addHandler(console)
    return logger


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description='检查网络和已启用的应用，按配置恢复，执行一轮后退出。')
    parser.add_argument('--config', help='配置路径，默认读取脚本旁的 config.json')
    parser.add_argument('--school', help='覆盖学校代码，并加载对应学校默认参数')
    parser.add_argument('--url', dest='check_urls', action='append', help='覆盖检测地址，可重复指定')
    parser.add_argument('--timeout', type=float, help='单次网络请求超时秒数')
    parser.add_argument('--task-info', action='store_true', help='仅显示任务计划程序需要填写的路径和参数')
    return parser.parse_args(argv)


def _network(config, args, logger):
    school = args.school or config.get('school')
    if not isinstance(school, str):
        raise ValueError('请先通过 campus.py setup 选择学校。')
    settings = config.get('school_settings', {})
    if not isinstance(settings, dict):
        raise ValueError('school_settings 必须是 JSON 对象。')
    templates = {'bit': 'config.bit.example.json', 'bjut': 'config.example.json'}
    if school in templates:
        template = json.loads((ROOT / templates[school]).read_text(encoding='utf-8'))
        defaults = dict(template.get('school_settings', {}))
        if school == config.get('school'):
            defaults.update(settings)
        settings = defaults
    urls = args.check_urls or config.get('check_urls')
    timeout = args.timeout if args.timeout is not None else config.get('timeout')
    if not isinstance(urls, list) or not urls or any(not isinstance(url, str) or not url.strip() for url in urls):
        raise ValueError('check_urls 必须是非空地址列表。')
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError('timeout 必须是有限正数。')
    keys = [config.get('account_env'), config.get('password_env')]
    if any(not isinstance(key, str) or not key for key in keys):
        raise ValueError('账号密码配置必须引用环境变量名称。')
    adapter = load_adapter(school, settings)
    return run_once(adapter=adapter, account=os.environ.get(keys[0]), password=os.environ.get(keys[1]),
                    check_urls=urls, timeout=float(timeout), logger=logger.info)


def _main(args, session):
    logger = _configure_logging(ROOT / 'run_log.txt')
    path = Path(args.config).expanduser() if args.config else ROOT / 'config.json'
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(config, dict):
            raise ValueError()
    except (OSError, ValueError):
        logger.error('无法读取配置文件：%s；请先运行 campus.py setup。', path)
        session.update(exit_code=2)
        return 2
    config = dict(DEFAULT_CONFIG, **config)
    load_dotenv(ROOT / '.env', override=True)
    logger.info('开始单次检查。')
    configuration_error = False
    network_ok = False
    try:
        result = _network(config, args, logger)
        network_ok = bool(result.online)
    except (ValueError, TypeError, ImportError) as exc:
        logger.error('网络配置或适配器初始化失败（%s），继续检查应用。', type(exc).__name__)
        configuration_error = True
    except Exception as exc:
        logger.error('网络检查失败（%s），继续检查应用。', type(exc).__name__)
    session.update(checked_at=time.time(), online=network_ok)
    app_ok = True
    try:
        if settings_for(config)['enabled']:
            monitor = build_monitor(config)
            monitor.state_path = ROOT / '.runtime' / 'uu_attempt.json'
            status = monitor.tick(logger.info)
            app_ok = status.state == 'running'
        else:
            status = ApplicationStatus('disabled', '未启用检测。', time.time())
    except (ValueError, TypeError) as exc:
        configuration_error = True
        app_ok = False
        status = ApplicationStatus('invalid_config', '应用配置无效（{}）。'.format(type(exc).__name__), time.time())
        logger.error('UU 远程：%s', status.message)
    except Exception as exc:
        app_ok = False
        status = ApplicationStatus('unknown', '检测失败（{}）。'.format(type(exc).__name__), time.time())
        logger.error('UU 远程：%s', status.message)
    code = 2 if configuration_error else (0 if network_ok and app_ok else 1)
    session.update(uu_remote=status.to_dict(), exit_code=code)
    app_labels = {'running': '已运行', 'disabled': '未启用检测', 'starting': '启动待确认',
                  'cooldown': '等待重试', 'stopped': '未运行', 'not_installed': '未找到程序',
                  'start_failed': '启动失败', 'unknown': '状态未知', 'invalid_config': '配置无效',
                  'unsupported': '系统不支持'}
    logger.info('本轮结束：网络检查%s，UU 远程%s，退出码 %s。',
                '通过' if network_ok else '未通过', app_labels.get(status.state, '状态未知'), code)
    return code


def main(argv=None):
    args = _parse_args(argv)
    if args.task_info:
        executable = Path(sys.executable).with_name('pythonw.exe')
        if not executable.is_file():
            executable = Path(sys.executable)
        config = Path(args.config).expanduser().resolve() if args.config else ROOT / 'config.json'
        print('程序或脚本：' + str(executable))
        print('添加参数：' + subprocess.list2cmdline([str(ROOT / 'monitor.py'), '--config', str(config)]))
        print('起始于：' + str(ROOT))
        print('建议：仅在用户登录时运行；每 1 分钟重复；已有实例运行时不启动新实例。')
        return 0
    try:
        with MonitorSession(ROOT) as session:
            return _main(args, session)
    except RunAlreadyActive:
        if sys.stderr is not None:
            print('上一轮尚未结束，本轮跳过。', file=sys.stderr)
        return 0
    except OSError as exc:
        if sys.stderr is not None:
            print('运行文件或日志无法访问（{}）。'.format(type(exc).__name__), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
