"""The page's JSON routes: the folders and their timelines, diffs (file
list and one file's aligned rows), the restore preview and run, new
checkpoints, watching and pruning."""

from pathlib import Path

from kit import HttpError, Result, ToolError

from . import diff as differ
from .tools.checkpoints import made_text
from .tools.restore import restored_text


class Routes:
    def __init__(self, app, rewind, jobs, watcher, settings):
        self.rw, self.jobs, self.watcher, self.settings = rewind, jobs, watcher, settings
        app.route("GET", "api/summary", self.summary)
        app.route("GET", "api/checkpoints", self.checkpoints)
        app.route("GET", "api/diff", self.diff)
        app.route("GET", "api/filediff", self.filediff)
        app.route("POST", "api/checkpoint", self.create)
        app.route("POST", "api/restore", self.restore)
        app.route("POST", "api/watch", self.watch)
        app.route("POST", "api/prune", self.prune)

    def _cp(self, value):
        try:
            return self.rw.checkpoint(value)
        except ToolError as e:
            raise HttpError(404, str(e)) from None

    def summary(self, req):
        st = self.rw.status()
        states = self.watcher.states if self.watcher else {}
        for f in st["folders"]:
            last = states.get(f["id"]).last if f["id"] in states else {}
            f["activity"] = last or {}
        s = self.settings
        st["settings"] = {"poll_seconds": s.poll_seconds, "settle_seconds": s.settle_seconds,
                          "alarm_files": s.alarm_files, "keep_last": s.keep_last, "keep_daily": s.keep_daily,
                          "max_file_mb": s.max_file_mb}
        st["jobs"] = [j.snapshot() for j in self.jobs.running()]
        return st

    def checkpoints(self, req):
        folder_id = req.int_arg("folder", 0)
        folder = self.rw.catalog.folder_by_id(folder_id)
        if folder is None:
            raise HttpError(404, "no such folder")
        limit = req.int_arg("limit", 200, 1, 2000)
        items = self.rw.catalog.checkpoints(folder.id, limit)
        return {"folder": {"id": folder.id, "path": folder.path, "watched": folder.watched},
                "total": self.rw.catalog.count(folder.id), "checkpoints": [c.as_dict() for c in items]}

    def diff(self, req):
        a = self._cp(req.arg("a"))
        b = self._cp(req.arg("b")) if req.arg("b") else None
        items, _, _ = self.rw.diff(a, b)
        return {"from": a.as_dict(), "to": b.as_dict() if b else None, "summary": differ.summary(items),
                "changes": [c.as_dict() for c in items[:5000]], "total": len(items)}

    def filediff(self, req):
        a = self._cp(req.arg("a"))
        b = self._cp(req.arg("b")) if req.arg("b") else None
        rel = self.rw.rel(req.arg("path"), a.folder)
        old_entry = self.rw.catalog.entry(a.id, rel)
        left = self.rw.blobs.read(old_entry.hash) if old_entry else b""
        if b is not None:
            new_entry = self.rw.catalog.entry(b.id, rel)
            right = self.rw.blobs.read(new_entry.hash) if new_entry else b""
            exists = new_entry is not None
        else:
            got = self.rw.content(None, a.folder, rel)
            right, exists = got or b"", got is not None
        out = {"path": rel, "old_size": len(left) if old_entry else None, "new_size": len(right) if exists else None}
        lt, rt = differ.as_text(left), differ.as_text(right)
        if lt is None or rt is None:
            return dict(out, binary=True, rows=[], stats={})
        if len(lt) + len(rt) > 4_000_000:
            return dict(out, binary=False, too_big=True, rows=[], stats={})
        rows, stats = differ.rows(lt, rt, req.int_arg("context", 3, 0, 50))
        return dict(out, binary=False, rows=rows[:20000], stats=stats)

    def create(self, req):
        body = req.json() or {}
        folder = self.rw.folder_path(body.get("folder", ""))
        label = str(body.get("label") or "").strip()[:120]
        watch = bool(body.get("watch"))
        if watch:
            self.rw.watch(folder, True)

        def work(ctx):
            made = self.rw.create(folder, label, "auto" if watch else "manual", ctx, skip_if_same=watch)
            return Result(made_text(made, label))
        job = self.jobs.start("checkpoint", f"Checkpoint {folder.name or folder}", work)
        return {"job": job.id}

    def restore(self, req):
        body = req.json() or {}
        cp = self._cp(body.get("id"))
        paths = [str(p) for p in body.get("paths") or [] if str(p).strip()]
        remove_new = body.get("remove_new", True) is not False
        if body.get("dry_run", True) is not False:
            out = self.rw.restore(cp, paths, True, remove_new)
            return {"steps": [s.as_dict() for s in out.plan.steps[:5000]], "total": len(out.plan.steps),
                    "unchanged": out.plan.unchanged,
                    "counts": {a: out.plan.count(a) for a in ("recreate", "overwrite", "delete")}}

        def work(ctx):
            return Result(restored_text(self.rw.restore(cp, paths, False, remove_new, ctx)))
        job = self.jobs.start("restore", f"Restore #{cp.id}", work)
        return {"job": job.id}

    def watch(self, req):
        body = req.json() or {}
        folder = self.rw.catalog.folder_by_id(int(body.get("folder") or 0))
        if folder is None:
            raise HttpError(404, "no such folder")
        self.rw.watch(Path(folder.path), bool(body.get("on")))
        return {"ok": True}

    def prune(self, req):
        body = req.json() or {}
        folder = self.rw.catalog.folder_by_id(int(body.get("folder") or 0)) if body.get("folder") else None
        got = self.rw.prune(folder, int(body.get("keep_last") or self.settings.keep_last),
                            int(body.get("keep_daily") if body.get("keep_daily") is not None else self.settings.keep_daily),
                            body.get("dry_run", True) is not False)
        got.pop("dropped_checkpoints", None)
        return got
