"""Optional configuration helper; scheduling belongs to the operating system."""

import argparse
from datetime import datetime
from getpass import getpass
import json
import os
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values, set_key
import psutil

from .runtime import ROOT, monitor_process, read_state
from .uu_remote import build_monitor, inspect_config, settings_for


SCHOOLS = {
    'bit': ('北京理工大学（Windows 无线恢复及门户认证）', 'config.bit.example.json'),
    'bjut': ('北京工业大学（门户认证）', 'config.example.json'),
}


def school_config(school):
    return json.loads((ROOT / SCHOOLS[school][1]).read_text(encoding='utf-8'))


def load_config():
    path = ROOT / 'config.json'
    if not path.is_file():
        raise ValueError('尚未配置，请先运行 python .\\campus.py setup。')
    config = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(config, dict) or not isinstance(config.get('school'), str) or config['school'] not in SCHOOLS:
        raise ValueError('学校配置无效，请重新运行 setup。')
    return config


def setup():
    if monitor_process(read_state()):
        raise ValueError('上一轮仍在执行，请等待结束后再修改配置。')
    print('选择学校：')
    choices = list(SCHOOLS)
    for index, school in enumerate(choices, 1):
        print(f'  {index}. {SCHOOLS[school][0]}')
    choice = input('输入编号（或学校代码 bit / bjut）：').strip().lower()
    school = choices[int(choice) - 1] if choice in ('1', '2') else choice
    if school not in SCHOOLS:
        raise ValueError('学校选择无效，未修改配置。')
    config = school_config(school)
    path = ROOT / 'config.json'
    if path.exists():
        previous_text = path.read_text(encoding='utf-8')
        try:
            previous = json.loads(previous_text)
        except ValueError:
            previous = {}
        if isinstance(previous, dict):
            for key in ('check_urls', 'timeout', 'uu_remote'):
                if key in previous:
                    config[key] = previous[key]
            if previous.get('school') == school:
                old_settings = previous.get('school_settings', {})
                if isinstance(old_settings, dict):
                    config['school_settings'].update(old_settings)
    account = input('校园网账号：').strip()
    password = getpass('校园网密码（输入时不显示）：')
    if not account or not password:
        raise ValueError('账号和密码不能为空，未修改配置。')
    if path.exists():
        (ROOT / 'config.json.bak').write_bytes(path.read_bytes())
    env = ROOT / '.env'
    env.touch(exist_ok=True)
    set_key(str(env), 'CAMPUS_ACCOUNT', account, quote_mode='always')
    set_key(str(env), 'CAMPUS_PASSWORD', password, quote_mode='always')
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'已选择 {SCHOOLS[school][0]}。账号密码已保存到 .env。')
    print('配置已保存。运行 python .\\monitor.py 测试，再交给任务计划程序定期执行。')


def check():
    from .adapters import load_adapter
    config = load_config()
    settings_for(config)
    load_adapter(config['school'], config.get('school_settings', {}))
    values = dict(os.environ)
    values.update({key: value for key, value in dotenv_values(ROOT / '.env').items() if value is not None})
    for key in ('account_env', 'password_env'):
        name = config.get(key, 'CAMPUS_ACCOUNT' if key == 'account_env' else 'CAMPUS_PASSWORD')
        if not values.get(name):
            raise ValueError('账号或密码未配置，请运行 setup。')
    if not config.get('check_urls') or not isinstance(config['check_urls'], list):
        raise ValueError('check_urls 应为非空地址列表。')
    for key, default in (('timeout', 8),):
        value = config.get(key, default)
        if not isinstance(value, (int, float)) or not 0 < value < float('inf'):
            raise ValueError(f'{key} 必须是有限正数。')
    print(f'配置检查通过：{SCHOOLS[config["school"]][0]}')
    print(f'Python：{sys.executable}')
    print('账号密码已配置（不显示内容）。此检查不会登录校园网。')
    print('UU 远程：' + inspect_config(config).message)
    if config['school'] == 'bit' and os.name != 'nt':
        raise ValueError('BIT 无线恢复目前仅支持 Windows。')
    if os.name == 'nt':
        result = subprocess.run(['netsh', 'wlan', 'show', 'interfaces'], capture_output=True, timeout=15)
        if result.returncode:
            print('无线接口检查未通过：请检查 WLAN 服务、网卡及 Windows 位置访问权限。')
            return 1
        import ctypes
        print('管理员权限：' + ('有' if ctypes.windll.shell32.IsUserAnAdmin() else '无（恢复被禁用的网卡或服务时可能需要）'))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='可选配置工具：选择学校、填写账号、配置 UU 远程')
    parser.add_argument('command', nargs='?', choices=['setup', 'check', 'status', 'uu'])
    parser.add_argument('operation', nargs='?', choices=['enable', 'disable', 'status'])
    parser.add_argument('--executable', help='UU 远程 GameViewer.exe 的完整路径，配合 uu enable 使用')
    args = parser.parse_args(argv)
    try:
        if not args.command:
            print('配置工具（不启动监控）\n1. 选择学校并配置账号\n2. UU 远程检测设置\n3. 检查配置\n4. 查看最近结果\n0. 退出')
            choice = input('请输入编号：').strip()
            if choice == '0':
                return 0
            command = {'1': 'setup', '2': 'uu', '3': 'check', '4': 'status'}.get(choice)
            if not command:
                raise ValueError('无效编号。')
            return main([command])
        if args.executable is not None and (args.command != 'uu' or args.operation != 'enable'):
            raise ValueError('--executable 仅用于 uu enable。')
        if args.command == 'uu':
            return uu(args.operation, args.executable)
        if args.operation:
            raise ValueError('enable / disable / status 仅用于 uu。')
        return {'setup': setup, 'check': check, 'status': status}[args.command]() or 0
    except (ValueError, OSError, RuntimeError, psutil.Error, subprocess.SubprocessError) as exc:
        message = str(exc) if isinstance(exc, (ValueError, RuntimeError)) and not isinstance(exc, json.JSONDecodeError) else type(exc).__name__
        if sys.stderr is not None:
            print('操作失败：' + message, file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print('\n已取消。')
        return 0


def status():
    state = read_state()
    print('最近一轮：' + ('仍在执行' if monitor_process(state) else '已退出 / 尚未执行'))
    if state.get('checked_at'):
        print('最近网络检查：' + datetime.fromtimestamp(state['checked_at']).strftime('%Y-%m-%d %H:%M:%S'))
        print('结果：' + ('网络可用' if state.get('online') else '网络未恢复'))
    print('UU 远程：' + inspect_config(load_config()).message)
    print('日志：' + str(ROOT / 'run_log.txt'))
    return 0


def uu(operation=None, executable=None):
    if operation is None:
        print('1. 启用检测并自动启动 UU 远程\n2. 关闭 UU 远程检测\n3. 只查看当前状态')
        choice = input('请输入编号：').strip()
        operation = {'1': 'enable', '2': 'disable', '3': 'status'}.get(choice)
        if not operation:
            raise ValueError('无效编号。')
        if operation == 'enable':
            executable = input('UU 远程 GameViewer.exe 路径（回车自动查找）：').strip().strip('"')
    config = load_config()
    if operation == 'status':
        print('UU 远程监控：' + ('已启用' if settings_for(config)['enabled'] else '未启用'))
        print('UU 远程：' + build_monitor(config).inspect().message)
        print('此操作只检查进程，不启动客户端；不能确认登录及远程连接状态。')
        return 0
    if monitor_process(read_state()):
        raise ValueError('上一轮仍在执行，请等待结束后再修改 UU 远程设置。')
    settings = settings_for(config)
    settings['enabled'] = operation == 'enable'
    if operation == 'enable':
        settings['auto_start'] = True
        if executable is not None:
            settings['executable'] = executable
        monitor = build_monitor(dict(config, uu_remote=settings))
        if not monitor.executable or not monitor.executable.is_file():
            raise ValueError('未找到 UU 远程，请安装后重试，或使用 uu enable --executable "完整的 GameViewer.exe 路径"。')
        print('找到 UU 远程：' + str(monitor.executable))
    config['uu_remote'] = settings
    path = ROOT / 'config.json'
    temporary = ROOT / 'config.json.tmp'
    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)
    print('已启用 UU 远程检测和自动启动；下次执行 monitor.py 时生效。' if operation == 'enable'
          else '已关闭 UU 远程检测；不会关闭 UU 远程客户端。')
    return 0
