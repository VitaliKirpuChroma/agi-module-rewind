"""prune_checkpoints and get_status."""

from kit import Result, boolean, integer, obj, string
from kit.text import human_bytes, lines, table

from .common import RewindTool, counts, when


class PruneCheckpoints(RewindTool):
    name = "prune_checkpoints"
    title = "Prune old checkpoints"
    description = ("Free Rewind's storage by dropping old checkpoints: keeps the newest keep_last, the newest of each "
                   "day for keep_daily days, and always the latest. It deletes only Rewind's own stored copies, never "
                   "your files, but the dropped checkpoints can no longer be restored. dry_run (the default) lists "
                   "what would go.")
    input_schema = obj({})
    destructive = True

    def __init__(self, rewind, settings):
        super().__init__(rewind)
        self.input_schema = obj({
            "folder": string("Full path of one folder to prune. Leave out for every folder.", default=""),
            "keep_last": integer("Keep this many newest checkpoints per folder.", minimum=1, default=settings.keep_last),
            "keep_daily": integer("Also keep the newest checkpoint of each of the last this many days.", minimum=0,
                                  default=settings.keep_daily),
            "dry_run": boolean("true: only list what would be dropped. false: drop them.", default=True),
        })

    def run(self, args, ctx):
        folder = self.rw.known_folder(args["folder"]) if args.get("folder", "").strip() else None
        got = self.rw.prune(folder, args["keep_last"], args["keep_daily"], args["dry_run"])
        dropped = got["dropped_checkpoints"]
        rows = [{"id": c.id, "folder": c.folder, "when": when(c.created), "kind": c.kind, "changes": counts(c)}
                for c in dropped[:40]]
        rule = f"keeping the newest {args['keep_last']} and one a day for {args['keep_daily']} days"
        if not dropped:
            return Result(f"Nothing to prune ({rule}): {got['kept']} checkpoints kept.", data={"dropped": []})
        if got["dry_run"]:
            return Result(lines(f"Dry run, {rule}: {len(dropped)} checkpoints would be dropped, {got['kept']} kept. "
                                f"Only Rewind's stored copies go; your files are not touched.",
                                table(rows, ["id", "folder", "when", "kind", "changes"]),
                                "Call again with dry_run false to drop them."), data={"dropped": got["dropped"]})
        return Result(lines(f"Dropped {len(dropped)} checkpoints ({rule}); {got['kept']} kept. Freed "
                            f"{human_bytes(got['freed_bytes'])} ({got['blobs_deleted']} stored copies no checkpoint "
                            f"needed). Your files were not touched.",
                            table(rows, ["id", "folder", "when", "kind", "changes"])),
                      data={"dropped": got["dropped"], "freed_bytes": got["freed_bytes"]})


class GetStatus(RewindTool):
    name = "get_status"
    title = "Rewind status"
    description = ("Get what Rewind protects: each folder, whether it is watched, its checkpoint count and latest "
                   "checkpoint, plus storage used and the dedupe ratio (how much less is stored than was saved).")
    input_schema = obj({})
    read_only = True

    def run(self, args, ctx):
        st = self.rw.status()
        head = (f"{len(st['folders'])} folders, {st['checkpoints']} checkpoints. Stored "
                f"{human_bytes(st['stored_bytes'])} for {human_bytes(st['logical_bytes'])} of checkpointed files "
                f"({st['ratio']:.1f}x smaller; {st['blobs']} distinct contents).")
        if not st["folders"]:
            return Result(head + " Call watch_folder or create_checkpoint with a folder to start.", data=st)
        rows = []
        for f in st["folders"]:
            latest = f["latest"]
            rows.append({"folder": f["path"] + ("" if f["exists"] else " (gone)"), "watched": f["watched"],
                         "checkpoints": f["checkpoints"],
                         "latest": f"#{latest['id']} {when(latest['created'])}" if latest else "",
                         "stored": human_bytes(f["stored_bytes"])})
        return Result(lines(head, table(rows, ["folder", "watched", "checkpoints", "latest", "stored"])), data=st)
