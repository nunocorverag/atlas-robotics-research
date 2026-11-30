"""Entry point for offline restoration and headline results."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atlas.reproduce import main

if __name__ == '__main__':
    main()
