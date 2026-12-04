"""Atlas research platform."""
from pathlib import Path as _Path


def source_stamp():
    """Newest modification time among the package's source files."""
    return max(f.stat().st_mtime for f in _Path(__file__).parent.rglob('*.py'))


LOADED_STAMP = source_stamp()
