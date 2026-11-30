"""Offline smoke check for Atlas."""
import json
import subprocess
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from atlas.store import connect,import_legacy
from atlas.export import export_map
from tempfile import TemporaryDirectory
with TemporaryDirectory() as directory:
    with connect(Path(directory)/'atlas.db') as db:
        assert import_legacy(db)==len(json.loads((ROOT/'data/cases.json').read_text()))
        path=Path(directory)/'map.html'
        export_map(db,path)
        html=path.read_text()
        assert all(case['name'] in html for case in json.loads((ROOT/'data/cases.json').read_text()))
print('Atlas smoke test passed')
