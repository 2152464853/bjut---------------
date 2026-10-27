"""Single-run entry point for Windows Task Scheduler."""

import os
from pathlib import Path
import sys


# Scheduled tasks do not inherit an activated Conda shell. Make the chosen
# interpreter's own DLL directories available before importing dependencies.
_dll_handles = []
if os.name == 'nt':
    _directories = [Path(sys.prefix), Path(sys.prefix) / 'Scripts', Path(sys.prefix) / 'Library' / 'bin']
    os.environ['PATH'] = os.pathsep.join(str(p) for p in _directories) + os.pathsep + os.environ.get('PATH', '')
    for _directory in _directories:
        if _directory.is_dir() and hasattr(os, 'add_dll_directory'):
            _dll_handles.append(os.add_dll_directory(str(_directory)))

try:
    from reconnect.cli import main
except ModuleNotFoundError:
    _message = '依赖未安装完整，请运行 python -m pip install -r requirements.txt'
    if sys.stderr is not None:
        print(_message, file=sys.stderr)
    else:
        with (Path(__file__).resolve().parent / 'run_log.txt').open('a', encoding='utf-8') as _output:
            _output.write(_message + '\n')
    raise SystemExit(2)


if __name__ == '__main__':
    raise SystemExit(main())
