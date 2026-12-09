"""Every tool over MCP (a happy path and a bad input each), the tool checks,
and the page with its JSON routes."""

import json
import unittest

from kit.testing import tool_problems
from tests.helpers import Base, write


class Tools(Base):
    def test_tool_list_passes_the_checks(self):
        self.assertEqual(tool_problems(self.app), [])
        names = [t["name"] for t in self.c.rpc("tools/list")["tools"]]
        self.assertEqual(len(names), 12)
        self.assertLessEqual(len(json.dumps(self.app.tools.definitions())), 14000)
        defs = {t["name"]: t["annotations"] for t in self.c.rpc("tools/list")["tools"]}
        self.assertFalse(defs["create_checkpoint"]["readOnlyHint"])
        self.assertTrue(defs["create_checkpoint"]["idempotentHint"])
        self.assertTrue(defs["restore_checkpoint"]["destructiveHint"])
        self.assertTrue(defs["prune_checkpoints"]["destructiveHint"])

    def test_create_and_list(self):
        text = self.c.text("create_checkpoint", {"folder": str(self.proj), "label": "before refactor"})
        self.assertIn("Checkpoint #1", text)
        self.assertIn("5 files", text)
        self.assertIn("checkpoint_created", self.agi.types())
        listed = self.c.text("list_checkpoints", {"folder": str(self.proj)})
        self.assertIn("before refactor", listed)
        self.assertIn(str(self.proj), self.c.text("list_checkpoints"))
        self.assertIn("no folder", self.c.error("create_checkpoint", {"folder": str(self.root / "nope")}).lower())
        self.assertIn("not a full path", self.c.error("create_checkpoint", {"folder": "relative/dir"}))
        self.assertIn("no checkpoints", self.c.error("list_checkpoints", {"folder": str(self.root)}).lower())

    def test_list_pages(self):
        for i in range(3):
            write(self.proj / "n.txt", str(i) * (i + 1))
            self.c.text("create_checkpoint", {"folder": str(self.proj)})
        text = self.c.text("list_checkpoints", {"folder": str(self.proj), "limit": 2})
        self.assertIn("Pass offset=2", text)

    def test_diff_and_show_file(self):
        self.c.text("create_checkpoint", {"folder": str(self.proj)})
        write(self.proj / "src" / "app.py", "def main():\n    return 42\n\nprint(main())\n")
        (self.proj / "logo.png").unlink()
        text = self.c.text("diff_checkpoint", {"id": 1})
        self.assertIn("1 changed, 1 deleted", text)
        self.assertIn("src/app.py", text)
        lines = self.c.text("diff_checkpoint", {"id": 1, "path": "src/app.py"})
        self.assertIn("-    return 1", lines)
        self.assertIn("+    return 42", lines)
        binary = self.c.text("diff_checkpoint", {"id": 1, "path": "logo.png"})
        self.assertIn("binary", binary)
        shown = self.c.text("show_file", {"id": 1, "path": "src\\app.py"})
        self.assertIn("2      return 1", shown)
        result = self.c.call("show_file", {"id": 1, "path": "logo.png", "export": True})
        self.assertIn("binary", result["content"][0]["text"])
        self.assertIn("ghost.txt", self.c.error("show_file", {"id": 1, "path": "ghost.txt"}))
        self.assertIn("no checkpoint #99", self.c.error("diff_checkpoint", {"id": 99}).lower())
        self.assertIn("'id' is required", self.c.error("show_file", {"path": "x"}))

    def test_restore_tool_dry_run_then_real(self):
        self.c.text("create_checkpoint", {"folder": str(self.proj)})
        (self.proj / "README.md").unlink()
        dry = self.c.text("restore_checkpoint", {"id": 1})
        self.assertIn("Dry run", dry)
        self.assertFalse((self.proj / "README.md").exists())
        done = self.c.text("restore_checkpoint", {"id": 1, "dry_run": False})
        self.assertIn("Safety checkpoint #2", done)
        self.assertTrue((self.proj / "README.md").exists())
        self.assertIn("Nothing to restore", self.c.text("restore_checkpoint", {"id": 1}))
        self.assertIn("leaves the folder", self.c.error("restore_checkpoint", {"id": 1, "paths": ["../x"]}))

    def test_watch_unwatch(self):
        text = self.c.text("watch_folder", {"folder": str(self.proj)})
        self.assertIn("Protecting", text)
        self.assertTrue(self.rw.catalog.folders()[0].watched)
        self.assertIn("Stopped watching", self.c.text("unwatch_folder", {"folder": str(self.proj)}))
        self.assertIn("was not being watched", self.c.text("unwatch_folder", {"folder": str(self.proj)}))
        self.assertIn("no checkpoints", self.c.error("unwatch_folder", {"folder": str(self.root)}).lower())

    def test_prune_and_status(self):
        self.assertIn("watch_folder", self.c.text("get_status"))
        for i in range(3):
            write(self.proj / "n.txt", "v" * (i + 1))
            self.c.text("create_checkpoint", {"folder": str(self.proj)})
        dry = self.c.text("prune_checkpoints", {"keep_last": 1, "keep_daily": 0})
        self.assertIn("would be dropped", dry)
        self.assertIn("your files", dry)
        done = self.c.text("prune_checkpoints", {"keep_last": 1, "keep_daily": 0, "dry_run": False})
        self.assertIn("Dropped 2", done)
        status = self.c.text("get_status")
        self.assertIn("1 checkpoints", status)
        self.assertIn("smaller", status)
        self.assertIn("at least 1", self.c.error("prune_checkpoints", {"keep_last": 0}))

    def test_guard_hook_verdict(self):
        verdict = json.loads(self.c.text("guard_tool_use", {"tool": "write_file",
                                                            "args": json.dumps({"path": str(self.proj / "README.md")})}))
        self.assertIn("checkpoint #1", verdict["add"])
        self.assertNotIn("block", verdict)
        self.assertEqual(json.loads(self.c.text("guard_tool_use", {"tool": "read_file", "args": "{}"})), {})
        self.assertIn("'tool' is required", self.c.error("guard_tool_use", {}))


class Page(Base):
    def _job(self, job_id):
        job = self.app.jobs.get(job_id)
        self.assertTrue(job.finished.wait(10))
        return job

    def test_page_is_served(self):
        page = self.c.request("GET", "/ui/").body.decode()
        self.assertIn('src="static/app.js"', page)
        self.assertIn('href="static/app.css"', page)
        for path in ("/ui/static/app.js", "/ui/static/app.css", "/ui/kit/kit.js"):
            self.assertEqual(self.c.request("GET", path).status, 200, path)
        self.assertEqual(self.c.request("GET", "/ui/", key=None).status, 401)

    def test_routes(self):
        empty = self.c.get("api/summary")
        self.assertEqual(empty["folders"], [])
        started = self.c.post("api/checkpoint", {"folder": str(self.proj), "label": "x", "watch": True})
        self.assertEqual(self._job(started["job"]).state, "done")
        summary = self.c.get("api/summary")
        self.assertTrue(summary["folders"][0]["watched"])
        fid = summary["folders"][0]["id"]
        cps = self.c.get("api/checkpoints", folder=str(fid))
        self.assertEqual(cps["checkpoints"][0]["files"], 5)
        cp = cps["checkpoints"][0]["id"]
        write(self.proj / "src" / "util.py", "X = 1\nY = 5\n", mtime_shift=2)
        (self.proj / "README.md").unlink()
        diff = self.c.get("api/diff", a=str(cp))
        self.assertEqual(diff["summary"], {"added": 0, "changed": 1, "deleted": 1})
        fd = self.c.get("api/filediff", a=str(cp), path="src/util.py")
        self.assertEqual(fd["stats"], {"added": 1, "removed": 1})
        self.assertTrue(self.c.get("api/filediff", a=str(cp), path="logo.png")["binary"])
        plan = self.c.post("api/restore", {"id": cp, "paths": ["README.md"]})
        self.assertEqual(plan["counts"]["recreate"], 1)
        self.assertEqual(plan["total"], 1)
        run = self.c.post("api/restore", {"id": cp, "paths": ["README.md"], "dry_run": False})
        job = self._job(run["job"])
        self.assertEqual(job.state, "done")
        self.assertIn("Safety checkpoint", job.result.text)
        self.assertTrue((self.proj / "README.md").exists())
        self.c.post("api/watch", {"folder": fid, "on": False})
        self.assertFalse(self.c.get("api/summary")["folders"][0]["watched"])
        pruned = self.c.post("api/prune", {"keep_last": 1, "keep_daily": 0, "dry_run": True})
        self.assertEqual(len(pruned["dropped"]), 2)
        with self.assertRaises(AssertionError):
            self.c.get("api/diff", a="999")
        with self.assertRaises(AssertionError):
            self.c.post("api/checkpoint", {"folder": "nowhere"})


if __name__ == "__main__":
    unittest.main()
