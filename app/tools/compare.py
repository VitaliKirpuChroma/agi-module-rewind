"""diff_checkpoint and show_file."""

import re

from kit import Result, ToolError, boolean, integer, obj, string
from kit.text import human_bytes, lines, more, table

from .. import diff as differ
from .common import RewindTool, size_change


class DiffCheckpoint(RewindTool):
    name = "diff_checkpoint"
    title = "What changed since a checkpoint"
    description = ("Show what changed between a checkpoint and the folder now (or a second checkpoint): files added, "
                   "changed and deleted, with sizes. With path, a unified line diff of that one file (binary files "
                   "are only noted). Use it before restoring, or to review what an agent did.")
    input_schema = obj({
        "id": integer("The checkpoint to compare from (see list_checkpoints).", minimum=1),
        "to": integer("A later checkpoint of the same folder to compare to. Leave out to compare to the folder now.",
                      minimum=0, default=0),
        "path": string("One file inside the folder, like src/app.py, to get its line diff.", default=""),
        "context": integer("Unchanged lines shown around each change in a file diff.", minimum=0, maximum=20, default=3),
        "limit": integer("How many files (or diff lines with path) to show.", minimum=1, maximum=1000, default=60),
        "offset": integer("How many to skip, for the next page.", minimum=0, default=0),
    }, required=["id"])
    read_only = True

    def run(self, args, ctx):
        a = self.rw.checkpoint(args["id"])
        b = self.rw.checkpoint(args["to"]) if args.get("to") else None
        if b is not None and b.id == a.id:
            raise ToolError("Compare two different checkpoints, or leave out 'to' to compare with now.")
        right_name = f"#{b.id}" if b else "now"
        items, old, new = self.rw.diff(a, b, ctx)
        if args.get("path", "").strip():
            return self._file(a, b, args, old, new, right_name)
        s = differ.summary(items)
        head = (f"#{a.id} ({a.label or a.kind}) -> {right_name} in {a.folder}: {s['added']} added, "
                f"{s['changed']} changed, {s['deleted']} deleted.")
        if not items:
            return Result(head + " Nothing differs.", data={"changes": []})
        page = items[args["offset"]:args["offset"] + args["limit"]]
        rows = [{"status": c.status, "path": c.path, "size": size_change(c.old_size, c.new_size)} for c in page]
        return Result(lines(head, table(rows, ["status", "path", "size"]),
                            more(len(page), len(items), args["offset"], "files"),
                            f"Pass path to see one file's lines; restore_checkpoint with id {a.id} and paths puts "
                            f"files back."),
                      data={"summary": s, "changes": [c.as_dict() for c in page]})

    def _file(self, a, b, args, old, new, right_name):
        rel = self.rw.rel(args["path"], a.folder)
        left_entry, right_entry = old.get(rel), new.get(rel)
        if left_entry is None and right_entry is None:
            raise ToolError(f"{rel} is in neither #{a.id} nor {right_name}. Call diff_checkpoint without path for the list.")
        if left_entry and right_entry and left_entry.hash == right_entry.hash:
            return f"{rel} is the same in #{a.id} and {right_name}."
        left = self.rw.blobs.read(left_entry.hash) if left_entry else b""
        if right_entry is None:
            right = b""
        elif b is not None:
            right = self.rw.blobs.read(right_entry.hash)
        else:
            right = self.rw.content(None, a.folder, rel) or b""
        lt, rt = differ.as_text(left), differ.as_text(right)
        if lt is None or rt is None:
            return (f"{rel} is binary: {human_bytes(len(left))} in #{a.id}, {human_bytes(len(right))} in {right_name}"
                    f"{' (deleted)' if right_entry is None else ''}{' (new)' if left_entry is None else ''}. "
                    f"show_file with export true saves the old copy to look at.")
        diff_lines = differ.unified(lt, rt, f"#{a.id}/{rel}", f"{right_name}/{rel}", args["context"])
        page = diff_lines[args["offset"]:args["offset"] + args["limit"]]
        added = sum(1 for x in diff_lines if x.startswith("+") and not x.startswith("+++"))
        removed = sum(1 for x in diff_lines if x.startswith("-") and not x.startswith("---"))
        return lines(f"{rel}: {added} lines added, {removed} removed (#{a.id} -> {right_name}).",
                     "\n".join(page), more(len(page), len(diff_lines), args["offset"], "diff lines"))


class ShowFile(RewindTool):
    name = "show_file"
    title = "Show a file at a checkpoint"
    description = ("Show a file's content as it was at a checkpoint, with line numbers, a page of lines at a time; "
                   "binary files give their size. With export true it saves that old copy to your files and gives "
                   "its path, without touching the folder.")
    input_schema = obj({
        "id": integer("The checkpoint (see list_checkpoints).", minimum=1),
        "path": string("The file inside the folder, like src/app.py."),
        "offset": integer("The first line to show, from 1.", minimum=1, default=1),
        "limit": integer("How many lines to show.", minimum=1, maximum=2000, default=200),
        "export": boolean("Also save the old copy as a file in your files.", default=False),
    }, required=["id", "path"])
    read_only = True

    def __init__(self, rewind, out_dir):
        super().__init__(rewind)
        self._out_dir = out_dir

    def run(self, args, ctx):
        cp = self.rw.checkpoint(args["id"])
        rel = self.rw.rel(args["path"], cp.folder)
        data = self.rw.content(cp, cp.folder, rel)
        if data is None:
            near = [p for p in self.rw.catalog.entries(cp.id) if p.rsplit("/", 1)[-1].lower() == rel.rsplit("/", 1)[-1].lower()]
            hint = f" Did you mean {', '.join(near[:3])}?" if near else " diff_checkpoint lists the files."
            raise ToolError(f"Checkpoint #{cp.id} has no file {rel}.{hint}")
        files = []
        if args["export"]:
            out = self._out_dir() / f"{re.sub(r'[^A-Za-z0-9._-]+', '_', rel)}.at-{cp.id}"
            out.write_bytes(data)
            files.append(str(out))
        text = differ.as_text(data)
        if text is None:
            return Result(lines(f"{rel} at #{cp.id} is binary, {human_bytes(len(data))}.",
                                f"Saved a copy to {files[0]}." if files else "Pass export true to save a copy."), files=files)
        all_lines = text.splitlines()
        start = args["offset"] - 1
        page = all_lines[start:start + args["limit"]]
        width = len(str(start + len(page)))
        body = "\n".join(f"{start + i + 1:>{width}}  {line}" for i, line in enumerate(page))
        end = start + len(page)
        tail = (f"Lines {start + 1}-{end} of {len(all_lines)}. Pass offset={end + 1} for the next ones."
                if end < len(all_lines) else "")
        return Result(lines(f"{rel} at #{cp.id} ({len(all_lines)} lines, {human_bytes(len(data))}):", body, tail,
                            f"Saved a copy to {files[0]}." if files else ""), files=files)
