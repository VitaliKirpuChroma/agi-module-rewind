"""The guard: from an AGI tool's name and arguments, whether it could change
files and which paths it would touch (path-like arguments, absolute paths
inside commands, relative ones against a working folder it names)."""

import json
import os
import re
from pathlib import Path
from typing import Any, Iterable, List, Optional

RISKY = re.compile(r"(write|edit|patch|apply|replace|delete|remove|rm|move|rename|copy|create|save|mkdir|"
                   r"run|exec|shell|terminal|command|bash|powershell|cmd|script|install|build|format|"
                   r"refactor|generate|unzip|extract|git|restore|reset|clean|sync|upload)", re.IGNORECASE)
SAFE = re.compile(r"^(get|list|read|search|find|show|check|preview|analyze|explain|summarize|diff|status|"
                  r"view|open|look|describe|recall|query|fetch|browse|count)(_|$)", re.IGNORECASE)
PATH_KEYS = {"path", "paths", "file", "files", "file_path", "filepath", "filename", "folder", "folders",
             "dir", "directory", "target", "target_path", "destination", "dest", "source", "src", "to", "from",
             "output", "out", "out_dir", "output_dir", "root", "project", "workspace", "notebook_path",
             "old_path", "new_path", "location"}
CWD_KEYS = ("cwd", "workdir", "work_dir", "working_dir", "working_directory", "dir", "directory", "folder",
            "root", "project", "workspace")
TEXT_KEYS = {"command", "cmd", "text", "script", "input", "keys", "code", "args", "arguments", "line"}
WIN_PATH = re.compile(r"(?:\"([A-Za-z]:[\\/][^\"]*)\"|'([A-Za-z]:[\\/][^']*)'|([A-Za-z]:[\\/][^\s\"'|&;<>]*))")
NIX_ROOT = r"(?:~|/(?:home|Users|mnt|srv|opt|var|tmp|data|work|projects?))/"
NIX_PATH = re.compile(rf"(?:\"({NIX_ROOT}[^\"]*)\"|'({NIX_ROOT}[^']*)'|(?:^|[\s=])({NIX_ROOT}[^\s\"'|&;<>]*))")


def risky(tool: str) -> bool:
    name = (tool or "").strip().split("__")[-1]
    if not name:
        return False
    if SAFE.match(name):
        return False
    return bool(RISKY.search(name))


def parse_args(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    text = str(raw or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except ValueError:
        return text


def _strings(value: Any, key: str = "") -> Iterable[tuple]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k).lower())
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v, key)
    elif isinstance(value, str):
        yield key, value


def _from_text(text: str) -> List[str]:
    found: List[str] = []
    for m in WIN_PATH.finditer(text):
        found.append((m.group(1) or m.group(2) or m.group(3)).rstrip(".,)"))
    for m in NIX_PATH.finditer(text):
        found.append((m.group(1) or m.group(2) or m.group(3)).rstrip(".,)"))
    return found


def paths(args: Any) -> List[Path]:
    value = parse_args(args)
    if isinstance(value, str):
        return _dedupe(Path(os.path.expanduser(p)) for p in _from_text(value))
    base: Optional[Path] = None
    if isinstance(value, dict):
        for key in CWD_KEYS:
            got = value.get(key)
            if isinstance(got, str) and got.strip() and Path(os.path.expanduser(got.strip())).is_absolute():
                base = Path(os.path.expanduser(got.strip()))
                break
    out: List[Path] = []
    for key, text in _strings(value):
        text = text.strip()
        if not text:
            continue
        if key in PATH_KEYS and "\n" not in text and len(text) < 1024:
            p = Path(os.path.expanduser(text))
            if p.is_absolute():
                out.append(p)
            elif base is not None:
                out.append(base / p)
            continue
        if key in TEXT_KEYS or len(text) < 4096:
            out.extend(Path(os.path.expanduser(p)) for p in _from_text(text))
    if base is not None and not out:
        out.append(base)
    return _dedupe(out)


def _dedupe(items: Iterable[Path]) -> List[Path]:
    seen, out = set(), []
    for p in items:
        key = os.path.normcase(str(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out
