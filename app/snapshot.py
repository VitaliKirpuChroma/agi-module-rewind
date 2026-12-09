"""Snapshots: walk a folder under its ignore rules, and make a checkpoint
that stores only what changed (a file whose size and mtime match the last
checkpoint keeps its hash without being read again)."""

import hashlib
import os
import stat
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .blobs import CHUNK, BlobStore
from .catalog import Catalog, Entry, folder_key
from .ignore import Ignore

Check = Optional[Callable[[], None]]
Progress = Optional[Callable[[float, Optional[float], str], None]]


@dataclass(frozen=True)
class Stat:
    path: str
    size: int
    mtime_ns: int
    mode: int


@dataclass
class Scan:
    files: Dict[str, Stat] = field(default_factory=dict)
    skipped: List[Tuple[str, str]] = field(default_factory=list)


@dataclass
class Made:
    id: int
    folder: str
    previous: Optional[int]
    added: int
    changed: int
    deleted: int
    files: int
    bytes: int
    new_bytes: int
    stored_bytes: int
    skipped: List[Tuple[str, str]]
    seconds: float
    same: bool = False


def scan(folder: Path, ignore: Ignore, check: Check = None, exclude: Sequence[Path] = (),
         limit: int = 0) -> Scan:
    out = Scan()
    skip_keys = {folder_key(Path(p)) for p in exclude}
    stack = [(Path(folder), "")]
    while stack:
        if check is not None:
            check()
        here, prefix = stack.pop()
        try:
            with os.scandir(here) as it:
                items = list(it)
        except OSError as e:
            out.skipped.append((prefix or ".", f"cannot read the folder: {e.strerror or e}"))
            continue
        for item in items:
            rel = prefix + item.name
            try:
                if item.is_symlink():
                    continue
                if item.is_dir():
                    if ignore.ignored(rel, True) or folder_key(Path(item.path)) in skip_keys:
                        continue
                    stack.append((Path(item.path), rel + "/"))
                    continue
                if not item.is_file() or ignore.ignored(rel, False):
                    continue
                st = item.stat()
            except OSError as e:
                out.skipped.append((rel, f"cannot read it: {e.strerror or e}"))
                continue
            if ignore.too_big(st.st_size):
                out.skipped.append((rel, f"bigger than the size limit ({st.st_size:,} bytes)"))
                continue
            out.files[rel] = Stat(rel, st.st_size, st.st_mtime_ns, stat.S_IMODE(st.st_mode))
            if limit and len(out.files) > limit:
                return out
    return out


def hash_file(path: Path, check: Check = None) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            if check is not None:
                check()
            chunk = f.read(CHUNK)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def compare_counts(old: Dict[str, Entry], new: Dict[str, Entry]) -> dict:
    added = sum(1 for p in new if p not in old)
    deleted = sum(1 for p in old if p not in new)
    changed = sum(1 for p, e in new.items() if p in old and old[p].hash != e.hash)
    return {"added": added, "changed": changed, "deleted": deleted}


class Snapshotter:
    def __init__(self, catalog: Catalog, blobs: BlobStore, rules: Callable[[Path], Ignore],
                 exclude: Sequence[Path] = ()):
        self.catalog = catalog
        self.blobs = blobs
        self.rules = rules
        self.exclude = list(exclude)
        self._locks: Dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def lock(self, folder: Path) -> threading.Lock:
        with self._guard:
            return self._locks.setdefault(folder_key(folder), threading.Lock())

    def scan(self, folder: Path, check: Check = None, limit: int = 0) -> Scan:
        return scan(folder, self.rules(folder), check, self.exclude, limit)

    def current(self, folder: Path, base: Dict[str, Entry], check: Check = None) -> Tuple[Dict[str, Entry], Scan]:
        found = self.scan(folder, check)
        now: Dict[str, Entry] = {}
        for rel, st in found.files.items():
            old = base.get(rel)
            if old is not None and old.size == st.size and old.mtime_ns == st.mtime_ns:
                now[rel] = Entry(rel, st.size, st.mtime_ns, st.mode, old.hash)
                continue
            try:
                digest = hash_file(Path(folder) / rel, check)
            except OSError as e:
                found.skipped.append((rel, f"cannot read it: {e.strerror or e}"))
                continue
            now[rel] = Entry(rel, st.size, st.mtime_ns, st.mode, digest)
        return now, found

    def create(self, folder: Path, label: str = "", kind: str = "manual", check: Check = None,
               progress: Progress = None, skip_if_same: bool = False) -> Made:
        folder = Path(folder)
        if not folder.is_dir():
            raise FileNotFoundError(f"there is no folder {folder}")
        with self.lock(folder):
            return self._create(folder, label, kind, check, progress, skip_if_same)

    def _create(self, folder: Path, label: str, kind: str, check: Check, progress: Progress,
                skip_if_same: bool) -> Made:
        started = time.monotonic()
        record = self.catalog.folder(folder)
        prev = self.catalog.latest(record.id)
        base = self.catalog.entries(prev.id) if prev else {}
        if progress:
            progress(0, None, f"looking through {folder.name or folder}")
        found = self.scan(folder, check)
        total = len(found.files)
        entries: Dict[str, Entry] = {}
        new_blobs: List[tuple] = []
        new_bytes = stored_bytes = 0
        for i, (rel, st) in enumerate(sorted(found.files.items())):
            if check is not None and i % 64 == 0:
                check()
            if progress and i % 200 == 0:
                progress(i, total, rel)
            old = base.get(rel)
            if old is not None and old.size == st.size and old.mtime_ns == st.mtime_ns:
                entries[rel] = Entry(rel, st.size, st.mtime_ns, st.mode, old.hash)
                continue
            try:
                digest, stored, size = self.blobs.put_file(folder / rel, check)
            except OSError as e:
                found.skipped.append((rel, f"cannot read it: {e.strerror or e}"))
                continue
            if stored or not self.catalog.known_blob(digest):
                stored = stored or (self.blobs.stored_size(digest) or 0)
                new_blobs.append((digest, size, stored))
                new_bytes += size
                stored_bytes += stored
            entries[rel] = Entry(rel, size, st.mtime_ns, st.mode, digest)
        counts = compare_counts(base, entries)
        seconds = time.monotonic() - started
        if skip_if_same and prev is not None and not any(counts.values()) and not new_blobs:
            return Made(prev.id, str(folder), prev.id, 0, 0, 0, len(entries), sum(e.size for e in entries.values()),
                        0, 0, found.skipped, seconds, same=True)
        ordered = [entries[k] for k in sorted(entries)]
        cp_id = self.catalog.add_checkpoint(record.id, label, kind, ordered, counts, len(found.skipped), seconds,
                                            new_blobs)
        if progress:
            progress(total, total, "saved")
        return Made(cp_id, str(folder), prev.id if prev else None, counts["added"], counts["changed"],
                    counts["deleted"], len(ordered), sum(e.size for e in ordered), new_bytes, stored_bytes,
                    found.skipped, seconds)
