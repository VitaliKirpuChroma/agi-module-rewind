"""What the tools share: the base that holds Rewind and the jobs, and the
short wording of checkpoints, changes and sizes."""

import datetime
from typing import Iterable, List

from kit import Tool
from kit.text import human_bytes

from ..catalog import Checkpoint


class RewindTool(Tool):
    def __init__(self, rewind, jobs=None):
        self.rw = rewind
        self.jobs = jobs


def when(ts: float) -> str:
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def counts(c) -> str:
    return f"+{c.added} ~{c.changed} -{c.deleted}"


def cp_row(c: Checkpoint) -> dict:
    return {"id": c.id, "when": when(c.created), "kind": c.kind, "label": c.label or "",
            "files": c.files, "size": human_bytes(c.bytes), "changes": counts(c)}


def size_change(old, new) -> str:
    if old is None:
        return human_bytes(new)
    if new is None:
        return human_bytes(old)
    if old == new:
        return human_bytes(new)
    return f"{human_bytes(old)} -> {human_bytes(new)}"


def skipped_line(skipped: Iterable[tuple], limit: int = 5) -> str:
    items: List[tuple] = list(skipped)
    if not items:
        return ""
    shown = "; ".join(f"{p} ({why})" for p, why in items[:limit])
    more = f" and {len(items) - limit} more" if len(items) > limit else ""
    return f"Not stored: {shown}{more}."
