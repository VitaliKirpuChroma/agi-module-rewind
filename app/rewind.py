"""Rewind: the one place the tools, the page and the watcher go through to
checkpoint a folder, compare, read old files, restore (always behind a
safety checkpoint), prune and guard the AGI's risky tool calls."""

import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from kit import Context, ToolError

from . import diff as differ
from . import guard as guarding
from . import prune as pruning
from . import restore as restoring
from .blobs import BlobStore
from .catalog import Catalog, Checkpoint, Entry, Folder, folder_key
from .ignore import Ignore
from .settings import Settings
from .snapshot import Made, Snapshotter

MARKERS = (".git", ".hg", ".svn", "package.json", "pyproject.toml", "setup.py", "go.mod", "Cargo.toml",
           "pom.xml", "build.gradle", "CMakeLists.txt", "Makefile", ".rewindignore", "composer.json", "Gemfile")
NOT_FOLDERS = ("windows", "program files", "program files (x86)", "programdata", "bin", "etc", "usr", "sys",
               "proc", "dev", "lib", "sbin", "boot", "system")


@dataclass
class Restored:
    checkpoint: Checkpoint
    plan: restoring.Plan
    dry_run: bool
    safety: Optional[int] = None
    after: Optional[int] = None
    done: Dict[str, List] = field(default_factory=dict)


class Rewind:
    def __init__(self, data_dir: Path, settings: Settings, agi: Any, clock: Callable[[], float] = time.time):
        self.data_dir = Path(data_dir)
        self.settings = settings
        self.agi = agi
        self.clock = clock
        self.catalog = Catalog(self.data_dir / "rewind.db")
        self.blobs = BlobStore(self.data_dir / "blobs")
        self.snap = Snapshotter(self.catalog, self.blobs, self.rules, exclude=[self.data_dir])

    def close(self) -> None:
        self.catalog.close()

    def rules(self, folder: Path) -> Ignore:
        return Ignore.for_folder(folder, self.settings.ignore, self.settings.max_bytes)

    def folder_path(self, text: str) -> Path:
        raw = str(text or "").strip().strip('"')
        if not raw:
            raise ToolError("Say which folder: a full path like C:\\Projects\\site.")
        path = Path(os.path.expanduser(raw))
        if not path.is_absolute():
            raise ToolError(f"'{raw}' is not a full path; give the folder's full path, like C:\\Projects\\site.")
        try:
            path = path.resolve()
        except OSError:
            pass
        if not path.is_dir():
            raise ToolError(f"There is no folder {path}. Check the path (call list_checkpoints to see the folders Rewind knows).")
        if self._inside_data(path):
            raise ToolError("That is Rewind's own data folder; choose one of your folders.")
        return path

    def known_folder(self, text: str) -> Folder:
        raw = str(text or "").strip().strip('"')
        path = Path(os.path.expanduser(raw))
        try:
            path = path.resolve()
        except OSError:
            pass
        found = self.catalog.folder(path, create=False)
        if found is None:
            known = ", ".join(f.path for f in self.catalog.folders()[:8]) or "none yet"
            raise ToolError(f"Rewind has no checkpoints of {raw}. Folders it knows: {known}. "
                            f"Call create_checkpoint with that folder first.")
        return found

    def _inside_data(self, path: Path) -> bool:
        data = folder_key(self.data_dir.resolve())
        key = folder_key(path)
        return key == data or key.startswith(data + os.sep) or data.startswith(key + os.sep)

    def checkpoint(self, cp_id: Any) -> Checkpoint:
        try:
            number = int(str(cp_id).strip().lstrip("#"))
        except ValueError:
            raise ToolError(f"'{cp_id}' is not a checkpoint id; ids are numbers like 12 (see list_checkpoints).") from None
        found = self.catalog.checkpoint(number)
        if found is None:
            raise ToolError(f"There is no checkpoint #{number} (it may have been pruned). Call list_checkpoints for the ids.")
        return found

    def create(self, folder: Path, label: str = "", kind: str = "manual", ctx: Optional[Context] = None,
               skip_if_same: bool = False) -> Made:
        ctx = ctx or Context()
        made = self.snap.create(folder, label, kind, ctx.check, ctx.progress, skip_if_same)
        if not made.same:
            self._announce(made, label, kind)
        return made

    def _announce(self, made: Made, label: str, kind: str) -> None:
        name = Path(made.folder).name or made.folder
        text = (f"Checkpoint #{made.id} of {made.folder} ({kind}{': ' + label if label else ''}): "
                f"{made.added} added, {made.changed} changed, {made.deleted} deleted, {made.files} files.")
        self.agi.event("checkpoint_created", text, key=str(made.id), name=name)

    def diff(self, a: Checkpoint, b: Optional[Checkpoint], ctx: Optional[Context] = None
             ) -> Tuple[List[differ.Change], Dict[str, Entry], Dict[str, Entry]]:
        old = self.catalog.entries(a.id)
        if b is not None:
            if b.folder_id != a.folder_id:
                raise ToolError(f"Checkpoints #{a.id} and #{b.id} are of different folders; compare two of the same folder.")
            new = self.catalog.entries(b.id)
        else:
            folder = Path(a.folder)
            if not folder.is_dir():
                raise ToolError(f"The folder {a.folder} is gone; compare two checkpoints, or restore #{a.id} to bring it back.")
            new, _ = self.snap.current(folder, old, (ctx or Context()).check)
        return differ.changes(old, new), old, new

    def content(self, cp: Optional[Checkpoint], folder: str, path: str, entries: Optional[Dict[str, Entry]] = None
                ) -> Optional[bytes]:
        rel = self.rel(path, folder)
        if cp is None:
            target = Path(folder).joinpath(*rel.split("/"))
            return target.read_bytes() if target.is_file() else None
        entry = (entries or {}).get(rel) if entries is not None else self.catalog.entry(cp.id, rel)
        if entry is None:
            entry = self._entry_any_case(cp.id, rel)
        return None if entry is None else self.blobs.read(entry.hash)

    def _entry_any_case(self, cp_id: int, rel: str) -> Optional[Entry]:
        low = rel.lower()
        for path, e in self.catalog.entries(cp_id).items():
            if path.lower() == low:
                return e
        return None

    def rel(self, path: str, folder: str) -> str:
        text = str(path or "").strip().strip('"')
        p = Path(text)
        if p.is_absolute():
            try:
                text = str(p.resolve().relative_to(Path(folder).resolve()))
            except ValueError:
                raise ToolError(f"{path} is not inside {folder}; give a path inside it, like src/app.py.") from None
        try:
            rel = restoring.normalize(text)
        except ValueError as e:
            raise ToolError(str(e)) from None
        if not rel:
            raise ToolError("Say which file: a path inside the folder, like src/app.py.")
        return rel

    def restore(self, cp: Checkpoint, paths: Sequence[str] = (), dry_run: bool = True, remove_new: bool = True,
                ctx: Optional[Context] = None) -> Restored:
        ctx = ctx or Context()
        folder = Path(cp.folder)
        try:
            wanted = [restoring.normalize(p) if not Path(str(p)).is_absolute() else self.rel(p, cp.folder) for p in paths]
        except ValueError as e:
            raise ToolError(str(e)) from None
        target = self.catalog.entries(cp.id)
        if wanted and not remove_new:
            missing = [w for w in wanted if w and not any(restoring.selector([w])(r) for r in target)]
            if missing:
                raise ToolError(f"Checkpoint #{cp.id} has nothing at {', '.join(missing[:5])}. "
                                f"Call diff_checkpoint with id {cp.id} to see its files.")
        with self.snap.lock(folder):
            now = self.snap.current(folder, target, ctx.check)[0] if folder.is_dir() else {}
            plan = restoring.plan(target, now, wanted, remove_new)
            out = Restored(cp, plan, dry_run)
            if dry_run or not plan.steps:
                return out
            folder.mkdir(parents=True, exist_ok=True)
            safety = self.snap._create(folder, f"before restoring #{cp.id}", "safety", ctx.check, ctx.progress, False)
            out.safety = safety.id
            self._announce(safety, f"before restoring #{cp.id}", "safety")
            out.done = restoring.apply(folder, plan, target, self.blobs, ctx.check, ctx.progress)
            after = self.snap._create(folder, f"restored to #{cp.id}", "restore", ctx.check, None, False)
            out.after = after.id
        d = out.done
        self.agi.event("restore_done",
                       f"Restored {cp.folder} to checkpoint #{cp.id}: {len(d['restored'])} files put back, "
                       f"{len(d['deleted'])} removed, {len(d['failed'])} failed. Safety checkpoint #{out.safety}.",
                       key=str(cp.id), name=Path(cp.folder).name)
        return out

    def watch(self, folder: Path, on: bool) -> Folder:
        record = self.catalog.folder(folder)
        self.catalog.set_watched(record.id, on)
        return self.catalog.folder_by_id(record.id)

    def prune(self, folder: Optional[Folder], keep_last: int, keep_daily: int, dry_run: bool) -> dict:
        folders = [folder] if folder is not None else self.catalog.folders()
        dropped: List[Checkpoint] = []
        kept = 0
        now = self.clock()
        for f in folders:
            k, d = pruning.choose(self.catalog.checkpoints(f.id, limit=1000000), keep_last, keep_daily, now)
            kept += len(k)
            dropped += d
        freed = 0
        orphans: List[str] = []
        if not dry_run and dropped:
            self.catalog.delete_checkpoints([c.id for c in dropped])
            orphans = self.catalog.orphan_blobs()
            for digest in orphans:
                freed += self.blobs.delete(digest)
            self.catalog.forget_blobs(orphans)
        return {"kept": kept, "dropped": [c.id for c in dropped], "dropped_checkpoints": dropped,
                "freed_bytes": freed, "blobs_deleted": len(orphans), "dry_run": dry_run}

    def status(self) -> dict:
        store = self.catalog.storage()
        folders = []
        for f in self.catalog.folders():
            latest = self.catalog.latest(f.id)
            folders.append({"id": f.id, "path": f.path, "watched": f.watched, "checkpoints": self.catalog.count(f.id),
                            "latest": latest.as_dict() if latest else None, "exists": Path(f.path).is_dir(),
                            "stored_bytes": self.catalog.folder_storage(f.id)})
        ratio = store["logical_bytes"] / store["stored_bytes"] if store["stored_bytes"] else 0.0
        return {"folders": folders, "checkpoints": self.catalog.count(), "ratio": ratio, **store,
                "data_dir": str(self.data_dir)}

    def guard_target(self, path: Path) -> Tuple[Optional[Path], str]:
        try:
            path = Path(os.path.abspath(path))
        except (OSError, ValueError):
            return None, f"{path} is not a path"
        key = folder_key(path)
        if self._inside_data(path):
            return None, "Rewind's own data"
        best: Optional[Folder] = None
        for f in self.catalog.folders():
            fk = folder_key(Path(f.path))
            if (key == fk or key.startswith(fk.rstrip(os.sep) + os.sep)) and Path(f.path).is_dir():
                if best is None or len(fk) > len(folder_key(Path(best.path))):
                    best = f
        if best is not None:
            return Path(best.path), "protected folder"
        if not self.settings.guard_any_folder:
            return None, "not inside a protected folder (guard_any_folder is off)"
        start = path
        while not start.is_dir():
            if start.parent == start:
                return None, "no such folder"
            start = start.parent
        here = start
        for _ in range(8):
            if any((here / m).exists() for m in MARKERS):
                start = here
                break
            if here.parent == here:
                break
            here = here.parent
        if not self._sensible(start):
            return None, f"{start} is too broad to checkpoint"
        return start, "project folder"

    def _sensible(self, folder: Path) -> bool:
        home = Path.home()
        if folder.parent == folder or folder_key(folder) == folder_key(home) or folder_key(home).startswith(folder_key(folder) + os.sep):
            return False
        if any(part.lower() in NOT_FOLDERS for part in folder.parts[1:2]):
            return False
        return len(folder.parts) >= (2 if sys.platform == "win32" else 3)

    def guard(self, tool: str, args: Any, ctx: Optional[Context] = None) -> List[dict]:
        if not guarding.risky(tool):
            return []
        targets: Dict[str, Tuple[Path, str]] = {}
        for p in guarding.paths(args):
            folder, why = self._safe_target(p)
            if folder is not None:
                targets.setdefault(folder_key(folder), (folder, why))
        done = []
        for folder, why in list(targets.values())[:3]:
            found = self.snap.scan(folder, limit=self.settings.max_files)
            if len(found.files) > self.settings.max_files:
                done.append({"folder": str(folder), "skipped": f"more than {self.settings.max_files:,} files"})
                continue
            made = self.create(folder, f"before {tool}", "guard", ctx, skip_if_same=True)
            done.append({"folder": str(folder), "id": made.id, "same": made.same, "why": why,
                         "changed": made.added + made.changed + made.deleted})
        return done

    def _safe_target(self, p: Path) -> Tuple[Optional[Path], str]:
        try:
            return self.guard_target(p)
        except OSError as e:
            return None, str(e)
