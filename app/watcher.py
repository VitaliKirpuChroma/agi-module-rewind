"""The watcher: a background thread that polls the protected folders, takes
a checkpoint once changes have settled, and raises the big_change alarm
(an event and a notice) when many files go or change at once. tick() does
one round and takes the time, so tests drive it without sleeping."""

import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .catalog import Folder

Sig = Dict[str, Tuple[int, int]]


@dataclass
class State:
    base_id: int = 0
    base: Sig = field(default_factory=dict)
    seen: Optional[Sig] = None
    since: float = 0.0
    alarmed: int = 0
    last: dict = field(default_factory=dict)


def changed(base: Sig, now: Sig) -> Dict[str, int]:
    added = sum(1 for p in now if p not in base)
    deleted = sum(1 for p in base if p not in now)
    touched = sum(1 for p, v in now.items() if p in base and base[p] != v)
    return {"added": added, "changed": touched, "deleted": deleted}


class Watcher:
    def __init__(self, rewind, clock=time.time):
        self.rewind = rewind
        self.clock = clock
        self.states: Dict[int, State] = {}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.ticks = 0

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, name="rewind-watcher", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.rewind.settings.poll_seconds):
            try:
                self.tick()
            except Exception:
                traceback.print_exc()

    def tick(self, now: Optional[float] = None) -> List[dict]:
        now = self.clock() if now is None else now
        self.ticks += 1
        happened: List[dict] = []
        watched = [f for f in self.rewind.catalog.folders() if f.watched]
        for gone in set(self.states) - {f.id for f in watched}:
            del self.states[gone]
        for folder in watched:
            try:
                got = self._one(folder, now)
            except Exception as e:
                got = {"folder": folder.path, "error": f"{type(e).__name__}: {e}"}
            if got:
                happened.append(got)
            self.states.setdefault(folder.id, State()).last = dict(got, at=now) if got else {}
        return happened

    def _one(self, folder: Folder, now: float) -> Optional[dict]:
        rw = self.rewind
        path = Path(folder.path)
        if not path.is_dir():
            return self._alarm_gone(folder, now)
        state = self.states.setdefault(folder.id, State())
        latest = rw.catalog.latest(folder.id)
        if latest is None:
            made = rw.create(path, "first checkpoint", "auto")
            return {"folder": folder.path, "checkpoint": made.id, "first": True}
        if state.base_id != latest.id:
            state.base_id = latest.id
            state.base = {p: (e.size, e.mtime_ns) for p, e in rw.catalog.entries(latest.id).items()}
            state.seen = None
        lock = rw.snap.lock(path)
        if not lock.acquire(blocking=False):
            return None
        try:
            found = rw.snap.scan(path)
        finally:
            lock.release()
        sig = {p: (s.size, s.mtime_ns) for p, s in found.files.items()}
        counts = changed(state.base, sig)
        if not any(counts.values()):
            state.seen = None
            return None
        out: Dict[str, object] = {"folder": folder.path, **counts}
        if self._big(counts, len(state.base)) and state.alarmed != latest.id:
            state.alarmed = latest.id
            self._alarm(folder, latest.id, counts)
            out["alarm"] = True
        if state.seen != sig:
            state.seen, state.since = sig, now
            out["settling"] = True
            return out
        if now - state.since < rw.settings.settle_seconds:
            out["settling"] = True
            return out
        words = ", ".join(f"{n} {k}" for k, n in counts.items() if n)
        made = rw.create(path, f"auto: {words}", "auto", skip_if_same=True)
        state.seen = None
        out["checkpoint"] = made.id
        if rw.settings.auto_prune and not made.same:
            rw.prune(folder, rw.settings.keep_last, rw.settings.keep_daily, dry_run=False)
        return out

    def _big(self, counts: Dict[str, int], base_files: int) -> bool:
        limit = self.rewind.settings.alarm_files
        lost = counts["deleted"] + counts["changed"]
        if lost >= limit:
            return True
        return base_files >= 4 and counts["deleted"] * 2 >= base_files

    def _alarm(self, folder: Folder, base_id: int, counts: Dict[str, int]) -> None:
        text = (f"{counts['deleted']} files deleted and {counts['changed']} changed at once in {folder.path}. "
                f"Checkpoint #{base_id} still has them: restore_checkpoint with id {base_id} brings them back "
                f"(it shows what it would do first).")
        self.rewind.agi.event("big_change", text, key=str(folder.id), name=Path(folder.path).name, notify=True)

    def _alarm_gone(self, folder: Folder, now: float) -> Optional[dict]:
        state = self.states.setdefault(folder.id, State())
        latest = self.rewind.catalog.latest(folder.id)
        if latest is None or state.alarmed == latest.id:
            return None
        state.alarmed = latest.id
        text = (f"The protected folder {folder.path} is gone ({latest.files} files). Checkpoint #{latest.id} has "
                f"them: restore_checkpoint with id {latest.id} puts it back.")
        self.rewind.agi.event("big_change", text, key=str(folder.id), name=Path(folder.path).name, notify=True)
        return {"folder": folder.path, "gone": True, "alarm": True}
