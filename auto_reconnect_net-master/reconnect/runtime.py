"""One monitor per project, with verifiable process identity and status."""

import json
import os
from pathlib import Path
import time

import psutil


ROOT = Path(__file__).resolve().parent.parent


class RunAlreadyActive(RuntimeError):
    """The scheduler launched an overlapping run."""


def read_state(root=ROOT):
    try:
        value = json.loads((root / '.runtime' / 'status.json').read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def monitor_process(state, root=ROOT):
    """Never trust a PID alone: it may have been reused by another process."""
    try:
        process = psutil.Process(state['pid'])
        if abs(process.create_time() - state['created']) > 0.01:
            return None
        entries = {str((root / name).resolve()).casefold() for name in ('monitor.py', 'campus.py', 'net_test.py')}
        if not any(str(Path(arg).resolve()).casefold() in entries for arg in process.cmdline()[1:]):
            return None
        return process if process.is_running() else None
    except (KeyError, TypeError, ValueError, OSError, psutil.Error):
        return None


class MonitorSession:
    def __init__(self, root=ROOT):
        self.directory = root / '.runtime'
        self.file = None
        self.state = {}

    def __enter__(self):
        self.directory.mkdir(exist_ok=True)
        self.file = (self.directory / 'monitor.lock').open('a+b')
        self.file.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.file.close()
            raise RunAlreadyActive('上一轮尚未结束。') from None
        if os.fstat(self.file.fileno()).st_size == 0:
            self.file.write(b'0')
            self.file.flush()
        try:
            self.state = {'pid': os.getpid(), 'created': psutil.Process().create_time()}
            self.update(phase='starting', started_at=time.time())
        except Exception:
            self.file.close()
            raise
        return self

    def update(self, **values):
        self.state.update(values)
        temporary = self.directory / 'status.tmp'
        temporary.write_text(json.dumps(self.state, ensure_ascii=False), encoding='utf-8')
        temporary.replace(self.directory / 'status.json')

    def __exit__(self, *exc):
        try:
            self.update(phase='failed' if exc[0] else 'finished', finished_at=time.time())
        finally:
            self.file.close()
