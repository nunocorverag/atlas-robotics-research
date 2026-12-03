"""Run the offline tests without pytest."""
import inspect
import os
import runpy
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT / 'tests'))  # tests may share helpers
# never let a test copy rows to a real durable store, even if local secrets exist
os.environ['ATLAS_REMOTE_OFF'] = '1'


class MonkeyPatch:
    """Minimal stand-in for pytest's monkeypatch fixture: setenv, delenv, setattr, undone after each test."""

    def __init__(self):
        self._env = []
        self._attrs = []

    def setenv(self, name, value):
        self._env.append((name, os.environ.get(name)))
        os.environ[name] = str(value)

    def delenv(self, name, raising=True):
        if name not in os.environ:
            if raising:
                raise KeyError(name)
            return
        self._env.append((name, os.environ[name]))
        del os.environ[name]

    def setattr(self, target, name, value):
        self._attrs.append((target, name, getattr(target, name)))
        setattr(target, name, value)

    def undo(self):
        for target, name, value in reversed(self._attrs):
            setattr(target, name, value)
        for name, value in reversed(self._env):
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        self._env.clear()
        self._attrs.clear()


count = 0
for path in sorted((ROOT / 'tests').glob('test_*.py')):
    scope = runpy.run_path(str(path))
    for name, call in sorted(scope.items()):
        if name.startswith('test_') and callable(call):
            params = inspect.signature(call).parameters
            patch = MonkeyPatch()
            try:
                call(**({'monkeypatch': patch} if 'monkeypatch' in params else {}))
            finally:
                patch.undo()
            count += 1
            print(name, 'passed')
print(f'PASS {count} tests, offline')
