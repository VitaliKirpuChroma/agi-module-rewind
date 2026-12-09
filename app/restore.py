"""Restore: the plan that puts a folder (or some of its paths) back as a
checkpoint had it (files to bring back, to overwrite, and new ones to
remove), and carrying it out file by file with atomic writes."""

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable, Dict, List, Optional, Sequence

from .blobs import BlobStore
from .catalog import Entry

ACTIONS = ("recreate", "overwrite", "delete")


@dataclass(frozen=True)
class Step:
    action: str
    path: str
    size: int
    current_size: Optional[int]

    def as_dict(self) -> dict:
        return dict(self.__dict__)


@dataclass
class Plan:
    steps: List[Step] = field(default_factory=list)
    unchanged: int = 0

    def count(self, action: str) -> int:
        return sum(1 for s in self.steps if s.action == action)


def normalize(path: str) -> str:
    text = str(path or "").replace("\\", "/").strip().strip("/")
    parts = [p for p in PurePosixPath(text).parts if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError(f"'{path}' leaves the folder")
    return "/".join(parts)


def selector(paths: Sequence[str]) -> Callable[[str], bool]:
    wanted = [normalize(p) for p in paths if str(p).strip()]
    if not wanted or "" in wanted:
        return lambda rel: True
    keys = [w.lower() for w in wanted]

    def pick(rel: str) -> bool:
        low = rel.lower()
        return any(low == k or low.startswith(k + "/") for k in keys)
    return pick


def plan(target: Dict[str, Entry], now: Dict[str, Entry], paths: Sequence[str] = (),
         remove_new: bool = True) -> Plan:
    pick = selector(paths)
    out = Plan()
    for rel, e in target.items():
        if not pick(rel):
            continue
        cur = now.get(rel)
        if cur is None:
            out.steps.append(Step("recreate", rel, e.size, None))
        elif cur.hash != e.hash:
            out.steps.append(Step("overwrite", rel, e.size, cur.size))
        else:
            out.unchanged += 1
    if remove_new:
        for rel, cur in now.items():
            if rel not in target and pick(rel):
                out.steps.append(Step("delete", rel, 0, cur.size))
    out.steps.sort(key=lambda s: (ACTIONS.index(s.action), s.path.lower()))
    return out


def _writable(path: Path) -> None:
    try:
        mode = path.stat().st_mode
        if not mode & stat.S_IWRITE:
            os.chmod(path, mode | stat.S_IWRITE)
    except OSError:
        pass


def apply(root: Path, plan_: Plan, target: Dict[str, Entry], blobs: BlobStore,
          check: Optional[Callable[[], None]] = None,
          progress: Optional[Callable[[float, Optional[float], str], None]] = None) -> Dict[str, List]:
    root = Path(root)
    done: Dict[str, List] = {"restored": [], "deleted": [], "failed": []}
    emptied = set()
    total = len(plan_.steps)
    for i, step in enumerate(plan_.steps):
        if check is not None:
            check()
        if progress and i % 50 == 0:
            progress(i, total, step.path)
        path = root.joinpath(*step.path.split("/"))
        try:
            if step.action == "delete":
                _writable(path)
                path.unlink()
                done["deleted"].append(step.path)
                emptied.add(path.parent)
                continue
            entry = target[step.path]
            if path.is_dir():
                raise IsADirectoryError(f"a folder now stands where {step.path} was")
            if path.exists():
                _writable(path)
            blobs.write_to(entry.hash, path)
            try:
                os.chmod(path, entry.mode or 0o644)
            except OSError:
                pass
            try:
                os.utime(path, ns=(entry.mtime_ns, entry.mtime_ns))
            except OSError:
                pass
            done["restored"].append(step.path)
        except OSError as e:
            done["failed"].append((step.path, e.strerror or str(e)))
    keep = {root.joinpath(*p.split("/")[:-1]) for p in target}
    for folder in sorted(emptied, key=lambda p: len(p.parts), reverse=True):
        here = folder
        while here != root and root in here.parents and here not in keep:
            try:
                here.rmdir()
            except OSError:
                break
            here = here.parent
    if progress:
        progress(total, total, "restored")
    return done
