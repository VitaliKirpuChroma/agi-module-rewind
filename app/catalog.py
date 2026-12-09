"""The catalog in SQLite: protected folders, checkpoints (a manifest of
path, size, mtime, mode and hash per file) and the blobs they point at."""

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from kit import Store

MIGRATIONS = [
    """
    CREATE TABLE folders (
        id INTEGER PRIMARY KEY, path TEXT NOT NULL, key TEXT NOT NULL UNIQUE,
        watched INTEGER NOT NULL DEFAULT 0, added REAL NOT NULL);
    CREATE TABLE checkpoints (
        id INTEGER PRIMARY KEY, folder_id INTEGER NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
        created REAL NOT NULL, label TEXT NOT NULL DEFAULT '', kind TEXT NOT NULL,
        files INTEGER NOT NULL DEFAULT 0, bytes INTEGER NOT NULL DEFAULT 0,
        added INTEGER NOT NULL DEFAULT 0, changed INTEGER NOT NULL DEFAULT 0, deleted INTEGER NOT NULL DEFAULT 0,
        skipped INTEGER NOT NULL DEFAULT 0, seconds REAL NOT NULL DEFAULT 0);
    CREATE INDEX checkpoints_folder ON checkpoints(folder_id, created);
    CREATE TABLE entries (
        checkpoint_id INTEGER NOT NULL REFERENCES checkpoints(id) ON DELETE CASCADE,
        path TEXT NOT NULL, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL, mode INTEGER NOT NULL,
        hash TEXT NOT NULL, PRIMARY KEY (checkpoint_id, path)) WITHOUT ROWID;
    CREATE INDEX entries_hash ON entries(hash);
    CREATE TABLE blobs (hash TEXT PRIMARY KEY, size INTEGER NOT NULL, stored INTEGER NOT NULL) WITHOUT ROWID;
    """,
]


@dataclass(frozen=True)
class Entry:
    path: str
    size: int
    mtime_ns: int
    mode: int
    hash: str


@dataclass(frozen=True)
class Folder:
    id: int
    path: str
    watched: bool


@dataclass(frozen=True)
class Checkpoint:
    id: int
    folder_id: int
    folder: str
    created: float
    label: str
    kind: str
    files: int
    bytes: int
    added: int
    changed: int
    deleted: int
    skipped: int
    seconds: float

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def folder_key(path: Path) -> str:
    return os.path.normcase(str(path))


CP_SELECT = ("SELECT c.*, f.path AS folder FROM checkpoints c JOIN folders f ON f.id = c.folder_id ")


def _cp(row) -> Checkpoint:
    return Checkpoint(row["id"], row["folder_id"], row["folder"], row["created"], row["label"], row["kind"],
                      row["files"], row["bytes"], row["added"], row["changed"], row["deleted"], row["skipped"],
                      row["seconds"])


class Catalog:
    def __init__(self, path):
        self.db = Store(path, MIGRATIONS)

    def close(self) -> None:
        self.db.close()

    def folder(self, path: Path, create: bool = True) -> Optional[Folder]:
        key = folder_key(path)
        row = self.db.one("SELECT * FROM folders WHERE key = ?", (key,))
        if row is None and create:
            self.db.run("INSERT INTO folders (path, key, added) VALUES (?, ?, ?)", (str(path), key, time.time()))
            row = self.db.one("SELECT * FROM folders WHERE key = ?", (key,))
        return None if row is None else Folder(row["id"], row["path"], bool(row["watched"]))

    def folder_by_id(self, folder_id: int) -> Optional[Folder]:
        row = self.db.one("SELECT * FROM folders WHERE id = ?", (folder_id,))
        return None if row is None else Folder(row["id"], row["path"], bool(row["watched"]))

    def folders(self) -> List[Folder]:
        return [Folder(r["id"], r["path"], bool(r["watched"])) for r in self.db.rows("SELECT * FROM folders ORDER BY path")]

    def set_watched(self, folder_id: int, on: bool) -> None:
        self.db.run("UPDATE folders SET watched = ? WHERE id = ?", (1 if on else 0, folder_id))

    def checkpoint(self, cp_id: int) -> Optional[Checkpoint]:
        row = self.db.one(CP_SELECT + "WHERE c.id = ?", (cp_id,))
        return None if row is None else _cp(row)

    def latest(self, folder_id: int) -> Optional[Checkpoint]:
        row = self.db.one(CP_SELECT + "WHERE c.folder_id = ? ORDER BY c.id DESC LIMIT 1", (folder_id,))
        return None if row is None else _cp(row)

    def checkpoints(self, folder_id: Optional[int] = None, limit: int = 1000, offset: int = 0) -> List[Checkpoint]:
        if folder_id is None:
            rows = self.db.rows(CP_SELECT + "ORDER BY c.id DESC LIMIT ? OFFSET ?", (limit, offset))
        else:
            rows = self.db.rows(CP_SELECT + "WHERE c.folder_id = ? ORDER BY c.id DESC LIMIT ? OFFSET ?",
                                (folder_id, limit, offset))
        return [_cp(r) for r in rows]

    def count(self, folder_id: Optional[int] = None) -> int:
        if folder_id is None:
            return int(self.db.value("SELECT COUNT(*) FROM checkpoints", default=0))
        return int(self.db.value("SELECT COUNT(*) FROM checkpoints WHERE folder_id = ?", (folder_id,), default=0))

    def entries(self, cp_id: int) -> Dict[str, Entry]:
        rows = self.db.rows("SELECT path, size, mtime_ns, mode, hash FROM entries WHERE checkpoint_id = ?", (cp_id,))
        return {r["path"]: Entry(r["path"], r["size"], r["mtime_ns"], r["mode"], r["hash"]) for r in rows}

    def entry(self, cp_id: int, path: str) -> Optional[Entry]:
        r = self.db.one("SELECT path, size, mtime_ns, mode, hash FROM entries WHERE checkpoint_id = ? AND path = ?",
                        (cp_id, path))
        return None if r is None else Entry(r["path"], r["size"], r["mtime_ns"], r["mode"], r["hash"])

    def add_checkpoint(self, folder_id: int, label: str, kind: str, entries: Sequence[Entry], counts: dict,
                       skipped: int, seconds: float, new_blobs: Sequence[tuple]) -> int:
        with self.db.tx() as db:
            if new_blobs:
                db.executemany("INSERT OR IGNORE INTO blobs (hash, size, stored) VALUES (?, ?, ?)", list(new_blobs))
            cur = db.execute(
                "INSERT INTO checkpoints (folder_id, created, label, kind, files, bytes, added, changed, deleted,"
                " skipped, seconds) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (folder_id, time.time(), label, kind, len(entries), sum(e.size for e in entries),
                 counts.get("added", 0), counts.get("changed", 0), counts.get("deleted", 0), skipped, seconds))
            cp_id = cur.lastrowid
            db.executemany("INSERT INTO entries (checkpoint_id, path, size, mtime_ns, mode, hash) VALUES (?, ?, ?, ?, ?, ?)",
                           [(cp_id, e.path, e.size, e.mtime_ns, e.mode, e.hash) for e in entries])
        return int(cp_id)

    def known_blob(self, digest: str) -> bool:
        return self.db.one("SELECT 1 FROM blobs WHERE hash = ?", (digest,)) is not None

    def delete_checkpoints(self, ids: Sequence[int]) -> None:
        if not ids:
            return
        with self.db.tx() as db:
            db.executemany("DELETE FROM entries WHERE checkpoint_id = ?", [(i,) for i in ids])
            db.executemany("DELETE FROM checkpoints WHERE id = ?", [(i,) for i in ids])

    def orphan_blobs(self) -> List[str]:
        return [r["hash"] for r in self.db.rows(
            "SELECT b.hash FROM blobs b WHERE NOT EXISTS (SELECT 1 FROM entries e WHERE e.hash = b.hash)")]

    def forget_blobs(self, hashes: Sequence[str]) -> None:
        if hashes:
            self.db.run_many("DELETE FROM blobs WHERE hash = ?", [(h,) for h in hashes])

    def storage(self) -> dict:
        row = self.db.one("SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS size, COALESCE(SUM(stored), 0) AS stored FROM blobs")
        logical = self.db.value("SELECT COALESCE(SUM(bytes), 0) FROM checkpoints", default=0)
        return {"blobs": int(row["n"]), "unique_bytes": int(row["size"]), "stored_bytes": int(row["stored"]),
                "logical_bytes": int(logical)}

    def folder_storage(self, folder_id: int) -> int:
        return int(self.db.value(
            "SELECT COALESCE(SUM(b.stored), 0) FROM blobs b WHERE b.hash IN "
            "(SELECT e.hash FROM entries e JOIN checkpoints c ON c.id = e.checkpoint_id WHERE c.folder_id = ?)",
            (folder_id,), default=0))
