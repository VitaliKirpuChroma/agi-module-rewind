"""restore_checkpoint."""

from kit import Result, array, boolean, integer, obj, string
from kit.text import lines, table

from .common import RewindTool, size_change

VERBS = {"recreate": "bring back", "overwrite": "put back the old content", "delete": "remove (new since)"}


def restored_text(out, limit: int = 40) -> str:
    cp, plan = out.checkpoint, out.plan
    scope = f"#{cp.id} ({cp.label or cp.kind}) in {cp.folder}"
    if not plan.steps:
        return f"Nothing to restore: the folder already matches checkpoint {scope} ({plan.unchanged} files the same)."
    rows = [{"action": VERBS[s.action], "path": s.path, "size": size_change(s.current_size, s.size if s.action != "delete" else None)}
            for s in plan.steps[:limit]]
    extra = f"...and {len(plan.steps) - limit} more." if len(plan.steps) > limit else ""
    head = (f"{plan.count('recreate')} to bring back, {plan.count('overwrite')} to overwrite, "
            f"{plan.count('delete')} to remove; {plan.unchanged} already the same.")
    if out.dry_run:
        return lines(f"Dry run, nothing changed. Restoring {scope} would:", head,
                     table(rows, ["action", "path", "size"]), extra,
                     "To do it, call restore_checkpoint again with dry_run false (a safety checkpoint of the current "
                     "state is taken first, so it can be undone).")
    d = out.done
    failed = "; ".join(f"{p} ({why})" for p, why in d.get("failed", [])[:10])
    return lines(
        f"Restored {scope}: {len(d['restored'])} files put back, {len(d['deleted'])} removed"
        + (f", {len(d['failed'])} failed: {failed}" if d.get("failed") else "") + ".",
        f"Safety checkpoint #{out.safety} holds the state from just before; restore_checkpoint with id "
        f"{out.safety} undoes this restore.",
        table(rows, ["action", "path", "size"]), extra)


class RestoreCheckpoint(RewindTool):
    name = "restore_checkpoint"
    title = "Restore a checkpoint"
    description = ("Put a folder, or only the listed files and subfolders, back as they were at a checkpoint: "
                   "deleted files return, changed ones get their old content, files new since are removed. "
                   "dry_run (the default) only shows exactly what would change. A real restore first takes a "
                   "safety checkpoint and gives its id, so it can be undone.")
    input_schema = obj({
        "id": integer("The checkpoint to go back to (see list_checkpoints).", minimum=1),
        "paths": array("Files or subfolders inside the folder to restore, like ['src/app.py', 'docs']. "
                       "Leave out for the whole folder.", string("A path inside the folder.")),
        "dry_run": boolean("true: only show what would change. false: do it.", default=True),
        "remove_new": boolean("Remove files that were not in the checkpoint (within the chosen paths).", default=True),
    }, required=["id"])
    destructive = True

    def run(self, args, ctx):
        cp = self.rw.checkpoint(args["id"])
        paths = args.get("paths") or []

        def work(jctx):
            out = self.rw.restore(cp, paths, args["dry_run"], args["remove_new"], jctx)
            return Result(restored_text(out), data={
                "dry_run": out.dry_run, "safety": out.safety, "after": out.after,
                "steps": [s.as_dict() for s in out.plan.steps[:500]],
                "restored": len(out.done.get("restored", [])), "deleted": len(out.done.get("deleted", [])),
                "failed": out.done.get("failed", [])})
        title = ("Preview restore of #" if args["dry_run"] else "Restore #") + str(cp.id)
        return self.jobs.run(ctx, "restore", title, work, wait=20)
