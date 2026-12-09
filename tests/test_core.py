"""Domain tests: ignore rules, snapshots and dedupe, diffs, restore with its
safety checkpoint and dry run, deleted files, pruning and the guard."""

import json
import os
import time
import unittest
import zlib
from pathlib import Path

from app import diff as differ
from app import guard as guarding
from app.blobs import BlobStore
from app.ignore import Ignore, parse
from app.prune import choose
from app.catalog import Checkpoint
from tests.helpers import Base, write


class IgnoreRules(unittest.TestCase):
    def test_gitignore_semantics(self):
        rules = Ignore(parse(["*.log", "/secret.txt", "cache/", "docs/**/draft*", "!keep.log", "a?c.md"]))
        self.assertTrue(rules.ignored("x.log"))
        self.assertTrue(rules.ignored("deep/in/y.log"))
        self.assertFalse(rules.ignored("keep.log"))
        self.assertTrue(rules.ignored("secret.txt"))
        self.assertFalse(rules.ignored("sub/secret.txt"))
        self.assertTrue(rules.ignored("cache", True))
        self.assertTrue(rules.ignored("lib/cache", True))
        self.assertFalse(rules.ignored("cache", False))
        self.assertTrue(rules.ignored("docs/a/b/draft1.md"))
        self.assertTrue(rules.ignored("docs/draft2.md"))
        self.assertTrue(rules.ignored("abc.md"))
        self.assertFalse(rules.ignored("abbc.md"))

    def test_defaults_rewindignore_settings_and_size(self):
        root = Path(self._tmp())
        write(root / ".rewindignore", "# mine\nprivate/\n!dist/\n")
        rules = Ignore.for_folder(root, ["*.bak"], max_bytes=10)
        self.assertTrue(rules.ignored("node_modules", True))
        self.assertTrue(rules.ignored(".git", True))
        self.assertTrue(rules.ignored("x/__pycache__", True))
        self.assertTrue(rules.ignored("private", True))
        self.assertTrue(rules.ignored("old.bak"))
        self.assertFalse(rules.ignored("dist", True))
        self.assertTrue(rules.too_big(11))
        self.assertFalse(rules.too_big(10))

    def _tmp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return d.name


class Snapshots(Base):
    settings = {"max_file_mb": "0.001"}

    def test_first_checkpoint_skips_ignored_and_big(self):
        write(self.proj / "big.bin", b"x" * 5000)
        made = self.rw.create(self.proj, "first")
        entries = self.rw.catalog.entries(made.id)
        self.assertEqual(sorted(entries), ["README.md", "docs/guide.txt", "logo.png", "src/app.py", "src/util.py"])
        self.assertIn("big.bin", [p for p, _ in made.skipped])
        self.assertEqual(made.added, 5)

    def test_dedupe_and_incremental(self):
        write(self.proj / "copy.py", (self.proj / "src" / "app.py").read_text())
        first = self.rw.create(self.proj)
        store = self.rw.catalog.storage()
        self.assertEqual(store["blobs"], 5)
        e = self.rw.catalog.entries(first.id)
        self.assertEqual(e["copy.py"].hash, e["src/app.py"].hash)
        blob = self.rw.blobs.path(e["copy.py"].hash)
        self.assertTrue(blob.is_file())
        self.assertEqual(zlib.decompress(blob.read_bytes()), (self.proj / "copy.py").read_bytes())
        second = self.rw.create(self.proj)
        self.assertEqual((second.added, second.changed, second.deleted, second.new_bytes), (0, 0, 0, 0))
        self.assertEqual(self.rw.catalog.storage()["blobs"], 5)
        write(self.proj / "src" / "util.py", "X = 9\nY = 2\n", mtime_shift=5)
        third = self.rw.create(self.proj)
        self.assertEqual(third.changed, 1)
        self.assertEqual(self.rw.catalog.storage()["blobs"], 6)
        self.assertGreater(self.rw.status()["ratio"], 1.5)

    def test_unchanged_stat_reuses_hash_without_reading(self):
        first = self.rw.create(self.proj)
        calls = []
        real = self.rw.blobs.put_file
        self.rw.blobs.put_file = lambda *a, **k: calls.append(a) or real(*a, **k)
        self.rw.create(self.proj)
        self.assertEqual(calls, [])
        self.assertEqual(self.rw.catalog.count(), 2)
        self.assertTrue(first.id)

    def test_skip_if_same(self):
        first = self.rw.create(self.proj)
        again = self.rw.create(self.proj, kind="guard", skip_if_same=True)
        self.assertTrue(again.same)
        self.assertEqual(again.id, first.id)
        self.assertEqual(self.rw.catalog.count(), 1)

    def test_large_file_streams(self):
        store = BlobStore(self.root / "b2")
        data = os.urandom(1 << 16) * 80
        path = write(self.root / "huge.bin", data)
        digest, stored, size = store.put_file(path)
        self.assertEqual(size, len(data))
        self.assertGreater(stored, 0)
        self.assertEqual(store.read(digest), data)
        self.assertEqual(store.put_file(path)[1], 0)


class Diffs(Base):
    def test_changes_and_now(self):
        cp = self.rw.create(self.proj)
        write(self.proj / "src" / "app.py", "def main():\n    return 2\n\nprint(main())\n", mtime_shift=3)
        (self.proj / "docs" / "guide.txt").unlink()
        write(self.proj / "new.md", "hi\n")
        items, _, _ = self.rw.diff(self.rw.checkpoint(cp.id), None)
        got = {c.path: c.status for c in items}
        self.assertEqual(got, {"src/app.py": "changed", "docs/guide.txt": "deleted", "new.md": "added"})
        self.assertEqual(items[0].status, "deleted")

    def test_two_checkpoints_and_lines(self):
        a = self.rw.create(self.proj)
        write(self.proj / "src" / "util.py", "X = 1\nY = 3\nZ = 4\n")
        b = self.rw.create(self.proj)
        items, _, _ = self.rw.diff(self.rw.checkpoint(a.id), self.rw.checkpoint(b.id))
        self.assertEqual([(c.path, c.status, c.old_size, c.new_size) for c in items], [("src/util.py", "changed", 12, 18)])
        rows, stats = differ.rows("X = 1\nY = 2\n", "X = 1\nY = 3\nZ = 4\n")
        self.assertEqual(stats, {"added": 2, "removed": 1})
        self.assertEqual([r["t"] for r in rows], ["eq", "chg", "add"])
        self.assertIn("-Y = 2", differ.unified("X = 1\nY = 2\n", "X = 1\nY = 3\n", "a", "b"))

    def test_binary_detection(self):
        self.assertTrue(differ.is_binary(b"\x00abc"))
        self.assertFalse(differ.is_binary("héllo".encode("utf-8")))
        self.assertEqual(differ.as_text("caf\xe9".encode("cp1252")), "café")


class Restores(Base):
    def test_dry_run_changes_nothing(self):
        cp = self.rw.checkpoint(self.rw.create(self.proj).id)
        (self.proj / "README.md").unlink()
        out = self.rw.restore(cp, dry_run=True)
        self.assertEqual([(s.action, s.path) for s in out.plan.steps], [("recreate", "README.md")])
        self.assertFalse((self.proj / "README.md").exists())
        self.assertIsNone(out.safety)
        self.assertEqual(self.rw.catalog.count(), 1)

    def test_restore_takes_safety_checkpoint_first(self):
        cp = self.rw.checkpoint(self.rw.create(self.proj).id)
        write(self.proj / "src" / "app.py", "broken!\n")
        write(self.proj / "src" / "extra.py", "new file\n")
        (self.proj / "docs" / "guide.txt").unlink()
        (self.proj / "docs").rmdir()
        out = self.rw.restore(cp, dry_run=False)
        self.assertEqual((self.proj / "src" / "app.py").read_text(), "def main():\n    return 1\n\nprint(main())\n")
        self.assertEqual((self.proj / "docs" / "guide.txt").read_text(), "Step one.\nStep two.\n")
        self.assertFalse((self.proj / "src" / "extra.py").exists())
        self.assertTrue((self.proj / "node_modules" / "lib" / "index.js").exists())
        safety = self.rw.checkpoint(out.safety)
        self.assertEqual(safety.kind, "safety")
        self.assertIn(f"#{cp.id}", safety.label)
        old = self.rw.catalog.entries(safety.id)
        self.assertEqual(self.rw.blobs.read(old["src/app.py"].hash), b"broken!\n")
        self.assertIn("src/extra.py", old)
        self.assertIn("restore_done", self.agi.types())
        self.assertIn(f"Safety checkpoint #{out.safety}", self.agi.events[-1]["text"])
        undo = self.rw.restore(safety, dry_run=False)
        self.assertEqual((self.proj / "src" / "app.py").read_text(), "broken!\n")
        self.assertIsNotNone(undo.safety)

    def test_restore_deleted_files_and_mtime(self):
        cp = self.rw.checkpoint(self.rw.create(self.proj).id)
        before = (self.proj / "logo.png").stat().st_mtime_ns
        data = (self.proj / "logo.png").read_bytes()
        (self.proj / "logo.png").unlink()
        (self.proj / "src" / "util.py").unlink()
        out = self.rw.restore(cp, ["logo.png"], dry_run=False)
        self.assertEqual(out.done["restored"], ["logo.png"])
        self.assertEqual((self.proj / "logo.png").read_bytes(), data)
        self.assertEqual((self.proj / "logo.png").stat().st_mtime_ns, before)
        self.assertFalse((self.proj / "src" / "util.py").exists())

    def test_restore_whole_deleted_folder(self):
        cp = self.rw.checkpoint(self.rw.create(self.proj).id)
        import shutil
        shutil.rmtree(self.proj)
        out = self.rw.restore(cp, dry_run=False)
        self.assertEqual(out.plan.count("recreate"), 5)
        self.assertTrue((self.proj / "src" / "util.py").is_file())

    def test_read_only_file_is_overwritten(self):
        cp = self.rw.checkpoint(self.rw.create(self.proj).id)
        target = write(self.proj / "README.md", "changed\n")
        os.chmod(target, 0o444)
        self.rw.restore(cp, ["README.md"], dry_run=False)
        self.assertEqual(target.read_text(), "# Demo\n\nA small project.\n")

    def test_paths_cannot_leave_the_folder(self):
        cp = self.rw.checkpoint(self.rw.create(self.proj).id)
        from kit import ToolError
        with self.assertRaises(ToolError):
            self.rw.restore(cp, ["../outside"], dry_run=True)


class Pruning(Base):
    def _cp(self, i, created):
        return Checkpoint(i, 1, "f", created, "", "auto", 1, 1, 0, 0, 0, 0, 0.0)

    def test_choose_keeps_last_and_daily(self):
        now = time.time()
        cps = [self._cp(i, now - (10 - i) * 86400) for i in range(10)] + [self._cp(20 + i, now - i) for i in range(3)]
        kept, dropped = choose(cps, keep_last=2, keep_daily=4, now=now)
        kept_ids = {c.id for c in kept}
        self.assertIn(20, kept_ids)
        self.assertIn(21, kept_ids)
        self.assertNotIn(0, kept_ids)
        self.assertTrue({7, 8, 9} <= kept_ids)
        self.assertEqual(len(kept) + len(dropped), 13)
        kept, _ = choose(cps, keep_last=0, keep_daily=0, now=now)
        self.assertEqual([c.id for c in kept], [20])

    def test_prune_frees_blobs(self):
        self.rw.create(self.proj)
        write(self.proj / "src" / "util.py", "changed a lot\n")
        self.rw.create(self.proj)
        write(self.proj / "src" / "util.py", "changed again\n", mtime_shift=2)
        last = self.rw.create(self.proj)
        dry = self.rw.prune(None, 1, 0, dry_run=True)
        self.assertEqual(len(dry["dropped"]), 2)
        self.assertEqual(self.rw.catalog.count(), 3)
        got = self.rw.prune(None, 1, 0, dry_run=False)
        self.assertEqual(got["blobs_deleted"], 2)
        self.assertEqual(self.rw.catalog.count(), 1)
        for e in self.rw.catalog.entries(last.id).values():
            self.assertTrue(self.rw.blobs.has(e.hash))
        self.assertEqual(self.rw.catalog.orphan_blobs(), [])


class Guarding(Base):
    def test_risky_names(self):
        for name in ("write_file", "edit_file", "terminal_send", "run_command", "delete_path", "agi__apply_patch"):
            self.assertTrue(guarding.risky(name), name)
        for name in ("read_file", "list_files", "search_code", "get_status", "web_fetch"):
            self.assertFalse(guarding.risky(name), name)

    def test_paths_from_args(self):
        args = json.dumps({"path": "src/a.py", "cwd": str(self.proj), "command": f'del "{self.proj / "x y.txt"}" && echo'})
        found = [str(p) for p in guarding.paths(args)]
        self.assertIn(str(self.proj / "src" / "a.py"), found)
        self.assertIn(str(self.proj / "x y.txt"), found)
        self.assertEqual(guarding.paths("not json C:\\Work\\a.txt"), [Path("C:\\Work\\a.txt")])

    def test_guard_checkpoints_project_folder(self):
        done = self.rw.guard("write_file", json.dumps({"path": str(self.proj / "src" / "app.py"), "content": "x"}))
        self.assertEqual(len(done), 1)
        self.assertEqual(Path(done[0]["folder"]), self.proj)
        self.assertEqual(self.rw.checkpoint(done[0]["id"]).kind, "guard")
        again = self.rw.guard("write_file", json.dumps({"path": str(self.proj / "src" / "app.py")}))
        self.assertTrue(again[0]["same"])
        self.assertEqual(self.rw.guard("read_file", json.dumps({"path": str(self.proj)})), [])

    def test_guard_prefers_protected_folder(self):
        self.rw.watch(self.proj, True)
        done = self.rw.guard("edit_file", {"file_path": str(self.proj / "docs" / "guide.txt")})
        self.assertEqual(done[0]["why"], "protected folder")
        self.assertEqual(Path(done[0]["folder"]), self.proj)

    def test_guard_refuses_broad_folders(self):
        folder, why = self.rw.guard_target(Path.home())
        self.assertIsNone(folder)
        folder, why = self.rw.guard_target(Path(Path.home().anchor))
        self.assertIsNone(folder)


if __name__ == "__main__":
    unittest.main()
