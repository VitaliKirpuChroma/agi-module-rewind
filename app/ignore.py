"""Ignore rules: the defaults (version control, dependencies, caches, build
output, big files), patterns from the settings and a .rewindignore in the
folder, matched the way .gitignore matches (last match wins, ! re-includes,
a trailing / is for folders, a / inside anchors to the folder)."""

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

IGNORE_FILE = ".rewindignore"
DEFAULTS = (
    ".git/", ".hg/", ".svn/", "node_modules/", ".venv/", "venv/", "__pycache__/", ".mypy_cache/",
    ".pytest_cache/", ".ruff_cache/", ".tox/", ".gradle/", ".next/", ".nuxt/", ".parcel-cache/",
    ".turbo/", ".cache/", "build/", "dist/", "out/", "target/", "obj/", "coverage/", "*.pyc", "*.pyo",
    "*.o", "*.obj", "*.class", "*.tmp", "*.swp", "~$*", ".DS_Store", "Thumbs.db", "desktop.ini",
)


def _glob(pattern: str) -> str:
    out, i, n = "", 0, len(pattern)
    while i < n:
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("/**", i) and i + 3 == n:
            out += "(?:/.*)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        elif c == "[":
            end = pattern.find("]", i + 1)
            if end < 0:
                out += re.escape(c)
                i += 1
            else:
                body = pattern[i + 1:end].replace("\\", "\\\\")
                out += "[" + ("^" + body[1:] if body.startswith("!") else body) + "]"
                i = end + 1
        elif c == "\\" and i + 1 < n:
            out += re.escape(pattern[i + 1])
            i += 2
        else:
            out += re.escape(c)
            i += 1
    return out


@dataclass(frozen=True)
class Rule:
    source: str
    negate: bool
    dir_only: bool
    anchored: bool
    regex: "re.Pattern[str]"

    def matches(self, rel: str, is_dir: bool) -> bool:
        if self.dir_only and not is_dir:
            return False
        target = rel if self.anchored else rel.rsplit("/", 1)[-1]
        return bool(self.regex.match(target))


def parse(lines: Iterable[str]) -> List[Rule]:
    rules: List[Rule] = []
    for raw in lines:
        line = raw.rstrip("\n\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        line = line.strip()
        negate = line.startswith("!")
        if negate:
            line = line[1:]
        dir_only = line.endswith("/")
        line = line.rstrip("/")
        if not line:
            continue
        anchored = "/" in line
        line = line.lstrip("/")
        flags = re.IGNORECASE
        rules.append(Rule(raw.strip(), negate, dir_only, anchored, re.compile("^" + _glob(line) + "$", flags)))
    return rules


def split_patterns(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"[\n,;]", text or "") if p.strip()]


class Ignore:
    def __init__(self, rules: Sequence[Rule], max_bytes: int = 0):
        self.rules = list(rules)
        self.max_bytes = max_bytes

    @classmethod
    def for_folder(cls, folder: Path, extra: Sequence[str] = (), max_bytes: int = 0,
                   defaults: bool = True) -> "Ignore":
        lines: List[str] = list(DEFAULTS) if defaults else []
        lines += list(extra)
        try:
            lines += (Path(folder) / IGNORE_FILE).read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            pass
        return cls(parse(lines), max_bytes)

    def ignored(self, rel: str, is_dir: bool = False) -> bool:
        verdict = False
        for rule in self.rules:
            if rule.negate == verdict and rule.matches(rel, is_dir):
                verdict = not rule.negate
        return verdict

    def too_big(self, size: int) -> bool:
        return self.max_bytes > 0 and size > self.max_bytes

    def explain(self, rel: str, is_dir: bool = False) -> Optional[str]:
        found: Optional[Tuple[bool, str]] = None
        for rule in self.rules:
            if rule.matches(rel, is_dir):
                found = (rule.negate, rule.source)
        return None if found is None or found[0] else found[1]
