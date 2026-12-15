"""Exit 0 when web/dist was built after the last change to the web page sources; exit 1 when it is missing or older.

A folder copied from another PC keeps its built page; a download from GitHub has none, and a git pull leaves an old one.
"""
from __future__ import annotations
import sys
from pathlib import Path


def current(root):
    root = Path(root)
    built = root/'web'/'dist'/'index.html'
    if not built.is_file():
        return False
    sources = [f for f in (root/'web'/'src').rglob('*') if f.is_file()]
    sources += [f for f in (root/'web'/'index.html', root/'web'/'package.json', root/'web'/'package-lock.json') if f.is_file()]
    return built.stat().st_mtime >= max((f.stat().st_mtime for f in sources), default=0)


if __name__ == '__main__':
    sys.exit(0 if current(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]) else 1)
