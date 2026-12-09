"""Pruning: which checkpoints to keep (the newest N, the newest of each day
for D days, always the newest one) and the rest to drop; blobs no
checkpoint points at any more are then deleted."""

import datetime
from typing import List, Sequence, Set, Tuple

from .catalog import Checkpoint


def choose(checkpoints: Sequence[Checkpoint], keep_last: int, keep_daily: int, now: float) -> Tuple[List[Checkpoint], List[Checkpoint]]:
    ordered = sorted(checkpoints, key=lambda c: (c.created, c.id), reverse=True)
    keep: Set[int] = set()
    if ordered:
        keep.add(ordered[0].id)
    for c in ordered[:max(0, keep_last)]:
        keep.add(c.id)
    if keep_daily > 0:
        today = datetime.date.fromtimestamp(now)
        seen_days: Set[datetime.date] = set()
        for c in ordered:
            day = datetime.date.fromtimestamp(c.created)
            if (today - day).days >= keep_daily or day in seen_days:
                continue
            seen_days.add(day)
            keep.add(c.id)
    kept = [c for c in ordered if c.id in keep]
    dropped = [c for c in ordered if c.id not in keep]
    return kept, dropped
