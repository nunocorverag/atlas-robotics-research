"""Compatibility wrapper for the Atlas offline map export."""
from atlas.store import connect
from atlas.export import export_map

if __name__ == '__main__':
    with connect() as db:
        print(export_map(db))
