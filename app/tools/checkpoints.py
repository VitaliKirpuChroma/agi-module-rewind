"""create_checkpoint and list_checkpoints."""

from kit import Result, ToolError, integer, obj, string
from kit.text import human_bytes, lines, more, table

from .common import RewindTool, cp_row, skipped_line


def made_text(made, label: str = "") -> str:
    if made.same:
        return (f"Nothing changed in {made.folder} since checkpoint #{made.id}, so it already covers "
                f"the current state ({made.files} files).")
    since = (f"Since #{made.previous}: {made.added} added, {made.changed} changed, {made.deleted} deleted."
             if made.previous else "The first checkpoint of this folder.")
    return lines(
        f"Checkpoint #{made.id} of {made.folder}{' (' + label + ')' if label else ''}: "
        f"{made.files} files, {human_bytes(made.bytes)}.",
        since,
        f"New content stored: {human_bytes(made.new_bytes)} ({human_bytes(made.stored_bytes)} compressed); "
        f"the rest was already stored.",
        skipped_line(made.skipped),
        f"Later: diff_checkpoint with id {made.id} shows what changed since; restore_checkpoint with id {made.id} goes back.")


class CreateCheckpoint(RewindTool):
    name = "create_checkpoint"
    title = "Create a checkpoint"
    description = ("Save the current state of a folder (every file not ignored) so it can be compared and restored "
                   "later; take one before risky edits. Stores only content that changed. Gives back the checkpoint "
                   "id and what changed since the last one. Big folders run as a job.")
    input_schema = obj({
        "folder": string("Full path of the folder to checkpoint, like C:\\Projects\\site."),
        "label": string("A short note on why, like 'before refactor'.", default="", max_length=120),
    }, required=["folder"])
    idempotent = True

    def run(self, args, ctx):
        folder = self.rw.folder_path(args["folder"])
        label = args.get("label", "").strip()

        def work(jctx):
            made = self.rw.create(folder, label, "manual", jctx)
            return Result(made_text(made, label), data={"id": made.id, "added": made.added,
                                                        "changed": made.changed, "deleted": made.deleted})
        return self.jobs.run(ctx, "checkpoint", f"Checkpoint {folder.name or folder}", work, wait=20)


class ListCheckpoints(RewindTool):
    name = "list_checkpoints"
    title = "List checkpoints"
    description = ("List the checkpoints of a folder, newest first, with when, why (kind and label) and how many "
                   "files were added, changed and deleted; without a folder, every protected folder and its latest "
                   "checkpoint. Use it to pick an id for diff_checkpoint or restore_checkpoint.")
    input_schema = obj({
        "folder": string("Full path of the folder. Leave out to list every folder Rewind knows.", default=""),
        "limit": integer("How many checkpoints to show.", minimum=1, maximum=200, default=20),
        "offset": integer("How many to skip, for the next page.", minimum=0, default=0),
    })
    read_only = True

    def run(self, args, ctx):
        if not args.get("folder", "").strip():
            st = self.rw.status()
            if not st["folders"]:
                return ("No checkpoints yet. Call create_checkpoint with a folder to take the first one, or "
                        "watch_folder to protect it automatically.")
            rows = [{"path": f["path"], "watched": f["watched"], "checkpoints": f["checkpoints"],
                     "latest": ("#" + str(f["latest"]["id"])) if f["latest"] else ""} for f in st["folders"]]
            return Result(lines(f"{len(rows)} folders, {st['checkpoints']} checkpoints.",
                                table(rows, [("path", "folder"), "watched", "checkpoints", "latest"]),
                                "Pass folder to list one folder's checkpoints."), data=rows)
        folder = self.rw.known_folder(args["folder"])
        total = self.rw.catalog.count(folder.id)
        items = self.rw.catalog.checkpoints(folder.id, args["limit"], args["offset"])
        if not items:
            raise ToolError(f"No checkpoints of {folder.path} at offset {args['offset']} (it has {total}).")
        rows = [cp_row(c) for c in items]
        return Result(lines(
            f"{total} checkpoints of {folder.path}" + (" (watched)" if folder.watched else "") + ", newest first. "
            "changes = +added ~changed -deleted since the one before.",
            table(rows, ["id", "when", "kind", "label", "files", "size", "changes"]),
            more(len(items), total, args["offset"], "checkpoints")), data=rows)
