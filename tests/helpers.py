"""Shared test setup: a module built in a temp folder with a recording AGI,
and a small project tree to checkpoint."""

import os
import tempfile
import unittest
from pathlib import Path

import main
from kit import RecordingAgi
from kit.testing import Client, config

HERE = Path(__file__).resolve().parent.parent


def write(path: Path, text, mtime_shift: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))
    if mtime_shift:
        st = path.stat()
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + mtime_shift * 1_000_000_000))
    return path


def project(root: Path) -> Path:
    write(root / "README.md", "# Demo\n\nA small project.\n")
    write(root / "src" / "app.py", "def main():\n    return 1\n\nprint(main())\n")
    write(root / "src" / "util.py", "X = 1\nY = 2\n")
    write(root / "docs" / "guide.txt", "Step one.\nStep two.\n")
    write(root / "logo.png", bytes(range(256)) * 4)
    write(root / "node_modules" / "lib" / "index.js", "module.exports = 1;\n")
    write(root / ".git" / "HEAD", "ref: refs/heads/main\n")
    write(root / "__pycache__" / "app.cpython-312.pyc", b"\x00\x01")
    return root


class Base(unittest.TestCase):
    settings: dict = {}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.agi = RecordingAgi()
        self.app = main.build(config(self.root, HERE, **self.settings), agi=self.agi)
        self.rw = self.app.rewind
        self.c = Client(self.app)
        self.proj = project(self.root / "proj")

    def tearDown(self):
        self.app.watcher.stop()
        self.rw.close()
        self.tmp.cleanup()
