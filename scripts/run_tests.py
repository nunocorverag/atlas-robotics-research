"""Run the offline tests without pytest."""
import runpy
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
count = 0
for path in sorted((ROOT / 'tests').glob('test_*.py')):
    scope = runpy.run_path(str(path))
    for name, call in sorted(scope.items()):
        if name.startswith('test_'):
            call()
            count += 1
            print(name, 'passed')
print(f'PASS {count} tests, offline')
