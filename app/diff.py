"""Diffs: which files were added, changed or deleted between two manifests,
and a line diff of one file (unified text for the agent, aligned rows for
the page's side-by-side view); binary files are noted, not diffed."""

import difflib
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .catalog import Entry

STATUS_ORDER = {"deleted": 0, "changed": 1, "added": 2}
BINARY_SNIFF = 8192


@dataclass(frozen=True)
class Change:
    path: str
    status: str
    old_size: Optional[int]
    new_size: Optional[int]

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def changes(old: Dict[str, Entry], new: Dict[str, Entry]) -> List[Change]:
    out: List[Change] = []
    for path, e in new.items():
        before = old.get(path)
        if before is None:
            out.append(Change(path, "added", None, e.size))
        elif before.hash != e.hash:
            out.append(Change(path, "changed", before.size, e.size))
    for path, e in old.items():
        if path not in new:
            out.append(Change(path, "deleted", e.size, None))
    out.sort(key=lambda c: (STATUS_ORDER[c.status], c.path.lower()))
    return out


def summary(items: List[Change]) -> Dict[str, int]:
    out = {"added": 0, "changed": 0, "deleted": 0}
    for c in items:
        out[c.status] += 1
    return out


def is_binary(data: bytes) -> bool:
    head = data[:BINARY_SNIFF]
    if b"\x00" in head:
        return True
    try:
        head.decode("utf-8")
        return False
    except UnicodeDecodeError as e:
        return e.start < len(head) - 4


def as_text(data: bytes) -> Optional[str]:
    if is_binary(data):
        return None
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def unified(old: str, new: str, old_name: str, new_name: str, context: int = 3) -> List[str]:
    return list(difflib.unified_diff(old.splitlines(), new.splitlines(), old_name, new_name, n=context, lineterm=""))


def rows(old: str, new: str, context: int = 3) -> Tuple[List[dict], Dict[str, int]]:
    a, b = old.splitlines(), new.splitlines()
    out: List[dict] = []
    stats = {"added": 0, "removed": 0}
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for group in matcher.get_grouped_opcodes(context):
        if out:
            out.append({"t": "gap"})
        elif group and (group[0][1] > 0 or group[0][3] > 0):
            out.append({"t": "gap"})
        for tag, i1, i2, j1, j2 in group:
            if tag == "equal":
                for k in range(i2 - i1):
                    out.append({"t": "eq", "l": i1 + k + 1, "lt": a[i1 + k], "r": j1 + k + 1, "rt": b[j1 + k]})
                continue
            left = a[i1:i2] if tag in ("replace", "delete") else []
            right = b[j1:j2] if tag in ("replace", "insert") else []
            stats["removed"] += len(left)
            stats["added"] += len(right)
            for k in range(max(len(left), len(right))):
                row: Dict[str, object] = {"t": "chg"}
                if k < len(left):
                    row["l"], row["lt"] = i1 + k + 1, left[k]
                if k < len(right):
                    row["r"], row["rt"] = j1 + k + 1, right[k]
                if "lt" not in row:
                    row["t"] = "add"
                elif "rt" not in row:
                    row["t"] = "del"
                out.append(row)
    if out and out[-1]["t"] != "gap":
        seen_l = max((r.get("l") or 0) for r in out)
        seen_r = max((r.get("r") or 0) for r in out)
        if seen_l < len(a) or seen_r < len(b):
            out.append({"t": "gap"})
    return out, stats
