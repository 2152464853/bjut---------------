"""Discover the installed UU remote client; never confuse it with UU booster."""

import math
import os
from pathlib import Path
import re

from .applications import ApplicationMonitor, ApplicationStatus
import time


DEFAULT_SETTINGS = {'enabled': False, 'auto_start': True, 'executable': '', 'restart_cooldown_seconds': 60}


def settings_for(config):
    value = config.get('uu_remote', {})
    if not isinstance(value, dict):
        raise ValueError('uu_remote 必须是 JSON 对象。')
    settings = dict(DEFAULT_SETTINGS, **value)
    if not isinstance(settings['enabled'], bool) or not isinstance(settings['auto_start'], bool):
        raise ValueError('UU 远程的 enabled 和 auto_start 必须是 true 或 false。')
    if not isinstance(settings['executable'], str):
        raise ValueError('UU 远程 executable 必须是程序路径字符串。')
    cooldown = settings['restart_cooldown_seconds']
    if isinstance(cooldown, bool) or not isinstance(cooldown, (int, float)) or not math.isfinite(cooldown) or cooldown < 15:
        raise ValueError('UU 远程重试间隔必须是至少 15 秒的有限数字。')
    return settings


def icon_executable(value):
    value = value.strip()
    if value.startswith('"'):
        match = re.match(r'^"([^\"]+\.exe)"(?:,\s*-?\d+)?$', value, re.I)
        return Path(match.group(1)) if match else None
    value = re.sub(r',\s*-?\d+$', '', value)
    return Path(value) if value.lower().endswith('.exe') else None


def discover_executable():
    if os.name != 'nt':
        return None
    import winreg
    uninstall = r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, uninstall, 0, winreg.KEY_READ | view) as root:
                    for index in range(winreg.QueryInfoKey(root)[0]):
                        try:
                            with winreg.OpenKey(root, winreg.EnumKey(root, index)) as key:
                                display = winreg.QueryValueEx(key, 'DisplayName')[0]
                                if not isinstance(display, str) or 'UU' not in display.upper() or '远程' not in display:
                                    continue
                                for field in ('DisplayIcon', 'InstallLocation'):
                                    try:
                                        value = winreg.QueryValueEx(key, field)[0]
                                        if not isinstance(value, str):
                                            continue
                                        path = icon_executable(value) if field == 'DisplayIcon' else Path(value) / 'GameViewer.exe'
                                        if path and path.is_absolute() and path.name.casefold() == 'gameviewer.exe' and path.is_file():
                                            return path.resolve()
                                    except OSError:
                                        pass
                        except OSError:
                            continue
            except OSError:
                continue
    for variable in ('ProgramFiles', 'ProgramFiles(x86)', 'LOCALAPPDATA'):
        base = os.environ.get(variable)
        if base:
            for folder in ('Netease/GameViewer', 'Programs/Netease/GameViewer'):
                path = Path(base) / folder / 'GameViewer.exe'
                if path.is_file():
                    return path.resolve()
    return None


def build_monitor(config):
    settings = settings_for(config)
    path = Path(os.path.expandvars(settings['executable'])).expanduser() if settings['executable'] else discover_executable()
    if path and (not path.is_absolute() or path.name.casefold() != 'gameviewer.exe'):
        raise ValueError('UU 远程路径应为 GameViewer.exe 的绝对路径。')
    paths = []
    if path:
        paths = [path, path.parent / 'bin' / 'GameViewer.exe']
        if path.parent.name.casefold() == 'bin':
            paths.append(path.parent.parent / 'GameViewer.exe')
    monitor = ApplicationMonitor(path, paths, 'UU 远程', settings['auto_start'], settings['restart_cooldown_seconds'])
    return monitor


def inspect_config(config):
    if not settings_for(config)['enabled']:
        return ApplicationStatus('disabled', '未启用检测。', time.time())
    return build_monitor(config).inspect()
