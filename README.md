<p align="center">
  <a href="https://www.sinnon.net"><img src=".github/logo.svg" width="84" height="84" alt="SINNON.NET AGI"></a>
</p>

<h1 align="center">Rewind</h1>

<p align="center"><b>Undo for anything an agent does to your files: checkpoints of any folder, a diff of what changed, and one-step restore that can itself be undone.</b></p>

<p align="center">
  <a href="../../actions/workflows/ci.yml"><img src="../../actions/workflows/ci.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <a href="https://www.sinnon.net"><img src="https://img.shields.io/badge/for-SINNON.NET%20AGI-1f5fbf?logo=data:image/svg%2bxml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAyNiAyNiI+PGRlZnM+PHJhZGlhbEdyYWRpZW50IGlkPSJjb3JlIiBjeD0iNTAlIiBjeT0iNTAlIiByPSI1MCUiPjxzdG9wIG9mZnNldD0iMCIgc3RvcC1jb2xvcj0iI2ZmZmZmZiIvPjxzdG9wIG9mZnNldD0iLjM1IiBzdG9wLWNvbG9yPSIjOWZkMGZmIi8+PHN0b3Agb2Zmc2V0PSIxIiBzdG9wLWNvbG9yPSIjNGQ5ZmZmIiBzdG9wLW9wYWNpdHk9IjAiLz48L3JhZGlhbEdyYWRpZW50PjwvZGVmcz48cGF0aCBmaWxsPSIjZTlmMWZmIiBzdHJva2U9IiMwMDAwMDAzZCIgc3Ryb2tlLXdpZHRoPSIuMzUiIHN0cm9rZS1saW5lam9pbj0icm91bmQiIGQ9Ik0xMyAuMyAyNCA2LjY1IDEzIDEzIDIgNi42NVoiLz48cGF0aCBmaWxsPSIjMGExNDI2IiBkPSJNMiAxOS4zNSAxMyAyNS43IDEzIDEzIDIgNi42NVoiLz48cGF0aCBmaWxsPSIjMWY1ZmJmIiBkPSJNMjQgMTkuMzUgMTMgMjUuNyAxMyAxMyAyNCA2LjY1WiIvPjxwYXRoIGZpbGw9Im5vbmUiIHN0cm9rZT0iIzRkOWZmZiIgc3Ryb2tlLXdpZHRoPSIuNyIgZD0iTTQuMiA5LjZ2Ni44TTYuNiAxMXY2LjhNOC45IDEyLjR2Ni44TTE3LjEgMTIuNHY2LjhNMTkuNCAxMXY2LjhNMjEuOCA5LjZ2Ni44IiBvcGFjaXR5PSIuNTUiLz48Y2lyY2xlIGN4PSIxMyIgY3k9IjEzIiByPSI1IiBmaWxsPSJ1cmwoI2NvcmUpIi8+PGNpcmNsZSBjeD0iMTMiIGN5PSIxMyIgcj0iMS42IiBmaWxsPSIjZmZmIi8+PC9zdmc+Cg==" alt="For SINNON.NET AGI"></a>
</p>

<p align="center">
  <a href="https://www.sinnon.net"><b>sinnon.net</b></a> ·
  <a href="https://www.sinnon.net/support">Request a module or a feature</a> ·
  <a href="https://www.sinnon.net/support">Something does not work</a>
</p>

<p align="center">
  <img src="docs/screenshot.png" width="900" alt="An agent session as a timeline of checkpoints, with a side-by-side diff between two of them">
</p>

## What it does for you

- **Let your agent loose without fear.** Every edit, rename and delete in a
  protected folder can be put back: one file, a subfolder, or everything.
- **Works where git does not.** Untracked files, build output you care about,
  Word and Excel documents, photos, folders that were never a repository.
- **Catches the disaster as it happens.** When many files vanish or change at
  once, Rewind raises an alarm and tells you which checkpoint still has them.
- **Checkpoints before risky tools, by itself.** Add Rewind as a hook and the
  folder a tool is about to touch is saved first.
- **Costs little disk.** Each distinct file content is stored once, compressed;
  unchanged files cost nothing in the next checkpoint.
- **See it all on one page.** A timeline of checkpoints per folder, a colour
  diff (side by side or unified), and a restore preview you confirm.

## Try it

- "Protect my folder C:\Projects\site with Rewind."
- "What did you change in C:\Projects\site since the last checkpoint? Show me the diff of index.html."
- "Undo everything since checkpoint 12, but show me what it would do first."

## Tools

| Tool | What it does |
|---|---|
| `create_checkpoint` | Saves the current state of a folder (only what changed is stored); a job for big folders. |
| `list_checkpoints` | A folder's checkpoints with when, why and +added ~changed -deleted; or every folder. |
| `diff_checkpoint` | What changed between a checkpoint and now (or two checkpoints); a unified diff for one file. |
| `show_file` | A file's content at a checkpoint, paged; `export` saves the old copy to your files. |
| `restore_checkpoint` | Puts the folder or listed paths back; `dry_run` by default; always takes a safety checkpoint first. |
| `watch_folder` | Protects a folder: automatic checkpoints after changes settle, and the mass-change alarm. |
| `unwatch_folder` | Stops watching; checkpoints are kept. |
| `prune_checkpoints` | Drops old checkpoints by keep rules; deletes only Rewind's own copies, never your files. |
| `get_status` | Protected folders, storage used and the dedupe ratio. |
| `guard_tool_use` | Hook for "before the AGI uses a tool": checkpoints the folder a risky tool would touch. |
| `get_job`, `cancel_job` | Results and stopping of long checkpoints and restores. |

**The guard hook.** In the AGI: Hooks → new hook → *Before the AGI uses a
tool* → run Rewind's `guard_tool_use` with the input
`{"tool": "{{tool}}", "args": "{{args}}"}`. Tools that only read are let
through untouched; for the rest Rewind checkpoints the protected folder (or the
project folder: the nearest one with `.git`, `package.json`, `pyproject.toml`…)
the paths in the arguments point into, and the AGI gets a note with the
checkpoint id. It never blocks.

## Settings

| Setting | Default | What it is |
|---|---|---|
| `max_file_mb` | 50 | Files bigger than this are left out (0 keeps every size). |
| `ignore` | | More `.gitignore`-style patterns, comma or line separated. |
| `poll_seconds` | 5 | How often watched folders are looked at. |
| `settle_seconds` | 10 | Quiet time before an automatic checkpoint. |
| `alarm_files` | 25 | Files deleted or changed at once that raise `big_change` (also: half a folder deleted). |
| `keep_last` / `keep_daily` | 50 / 30 | Pruning keeps the newest N, and the newest of each day for D days. |
| `auto_prune` | on | Prune a watched folder after each automatic checkpoint. |
| `guard_any_folder` | on | The guard also covers project folders you have not protected. |
| `max_files` | 50000 | The guard skips folders with more files than this. |

Always ignored: `.git`, `node_modules`, `.venv`/`venv`, `__pycache__` and other
caches, `build`, `dist`, `out`, `target`, `obj`, `coverage`, compiled files and
Office lock files. A `.rewindignore` in a folder adds patterns (and `!dist/`
takes a default back).

## Events

| Event | When |
|---|---|
| `checkpoint_created` | A checkpoint was taken (key: its id, name: the folder). |
| `restore_done` | A folder was restored (text names the safety checkpoint). |
| `big_change` | Many files deleted or changed at once, or a protected folder vanished; you get a notice too. |

## Privacy

Everything stays on your PC. Rewind stores copies of the files in the folders
you checkpoint, compressed, in its own data folder (`blobs/`), and their list
in `rewind.db` next to them. Nothing is sent anywhere; the only calls out are
events and notices to your own AGI. `prune_checkpoints` or removing the module's
data deletes the copies.

## Layout

```
main.py              composition root: build(cfg) wires the parts; serve() and the watcher
module.json          id, run, page, settings, events
app/
  ignore.py          defaults + .gitignore-style rules + .rewindignore + size limit
  blobs.py           sha256-named, zlib-compressed blobs, written atomically
  catalog.py         SQLite: folders, checkpoints, manifests (path, size, mtime, mode, hash)
  snapshot.py        folder walk and incremental checkpoints
  diff.py            added/changed/deleted, unified and side-by-side line diffs
  restore.py         the restore plan and applying it
  prune.py           keep rules
  guard.py           risky tool names and the paths in their arguments
  watcher.py         polling thread, settling, the big_change alarm
  rewind.py          the service the tools, routes and watcher share
  routes.py          the page's JSON routes
  tools/             one file per group of tools
ui/                  app.js and app.css: timeline, diff viewer, restore sheet, storage
kit/                 the module kit (a copy)
tests/               unittest, temp folders only
```

## Tests

```
python -m unittest -v
agi module check .
```

The tests build trees in temp folders and use a recording AGI: snapshots and
dedupe, ignore rules, diffs, restore with its safety checkpoint and dry run,
deleted files and folders, the watcher's alarm (driven tick by tick, no
sleeping), pruning, the guard, every tool and the page's routes.

## License

MIT, see `LICENSE`.
