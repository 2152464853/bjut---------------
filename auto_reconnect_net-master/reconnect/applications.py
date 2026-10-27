"""Reusable local application watchdog, independent of school and networking."""

from dataclasses import asdict, dataclass
import ctypes
import json
import math
import os
from pathlib import Path
import subprocess
import time

import psutil


def session_id(pid):
    if os.name != 'nt':
        return 0
    value = ctypes.c_ulong()
    if not ctypes.windll.kernel32.ProcessIdToSessionId(pid, ctypes.byref(value)):
        return None
    return value.value


@dataclass
class ApplicationStatus:
    state: str
    message: str
    checked_at: float

    def to_dict(self):
        return asdict(self)


class ApplicationMonitor:
    def __init__(self, executable, process_paths, name, auto_start=True, cooldown=60):
        self.executable = Path(executable) if executable else None
        self.process_paths = {str(Path(path).resolve()).casefold() for path in process_paths}
        self.process_names = {Path(path).name.casefold() for path in process_paths}
        self.name = name
        self.auto_start = auto_start
        self.cooldown = cooldown
        self.last_attempt = None
        self.last_message = None
        self.child = None
        self.state_path = None
        self.startup_wait = 5

    def _load_attempt(self):
        if self.state_path is None:
            return
        try:
            state = json.loads(self.state_path.read_text(encoding='utf-8'))
            value = state['attempted_at']
            if state.get('executable') == str(self.executable) and isinstance(value, (int, float)) and math.isfinite(value):
                # Discard a future timestamp after a clock rollback.
                self.last_attempt = value if value <= time.time() else None
        except (OSError, ValueError, TypeError, KeyError):
            pass

    def _save_attempt(self):
        if self.state_path is not None:
            self.state_path.parent.mkdir(exist_ok=True)
            temporary = self.state_path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'attempted_at': self.last_attempt, 'executable': str(self.executable)}), encoding='utf-8')
            temporary.replace(self.state_path)

    def inspect(self):
        now = time.time()
        if os.name != 'nt':
            return ApplicationStatus('unsupported', '目前只支持 Windows。', now)
        own_session = session_id(os.getpid())
        if own_session is None:
            return ApplicationStatus('unknown', '无法确定当前登录会话，暂不自动启动。', now)
        uncertain = False
        try:
            for process in psutil.process_iter(['pid', 'name', 'exe'], ad_value=None):
                info = process.info
                if (info.get('name') or '').casefold() not in self.process_names:
                    continue
                process_session = session_id(info['pid'])
                if process_session is None:
                    uncertain = True
                    continue
                if process_session != own_session:
                    continue
                if not info.get('exe'):
                    uncertain = True
                    continue
                if str(Path(info['exe']).resolve()).casefold() in self.process_paths:
                    return ApplicationStatus('running', '客户端进程正在运行（未验证登录或远程连接）。', now)
        except (OSError, psutil.Error):
            uncertain = True
        if uncertain:
            return ApplicationStatus('unknown', '无法读取客户端进程信息，请检查权限；暂不重复启动。', now)
        if not self.executable or not self.executable.is_file():
            return ApplicationStatus('not_installed', '未找到客户端，请安装或配置程序路径。', now)
        return ApplicationStatus('stopped', '客户端未运行。', now)

    def tick(self, log):
        status = self.inspect()
        self._load_attempt()
        if self.child is not None and self.child.poll() is not None:
            self.child = None
        if status.state == 'stopped' and self.auto_start:
            now = time.time()
            if self.last_attempt is None or now - self.last_attempt >= self.cooldown:
                self.last_attempt = now
                try:
                    self._save_attempt()
                    self.child = subprocess.Popen(
                        [str(self.executable)], cwd=str(self.executable.parent),
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    # Launchers may exit before their real client is ready.
                    # Process existence, not Popen success, confirms startup.
                    status = self.inspect()
                    deadline = time.monotonic() + self.startup_wait
                    while status.state == 'stopped' and time.monotonic() < deadline:
                        time.sleep(0.5)
                        status = self.inspect()
                    if status.state == 'stopped':
                        status = ApplicationStatus('starting', '已发送启动请求，等待客户端进程；尚未确认启动成功。', time.time())
                except OSError as exc:
                    status = ApplicationStatus('start_failed', '启动失败（{}），请检查路径和权限。'.format(type(exc).__name__), time.time())
                log('{}：{}'.format(self.name, status.message))
                self.last_message = status.message
                return status
            status = ApplicationStatus('cooldown', '客户端尚未运行，等待重试（最短间隔 {} 秒）。'.format(self.cooldown), time.time())
        if status.message != self.last_message:
            log('{}：{}'.format(self.name, status.message))
            self.last_message = status.message
        return status
