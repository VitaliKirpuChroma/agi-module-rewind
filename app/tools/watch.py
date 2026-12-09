"""watch_folder and unwatch_folder."""

from pathlib import Path

from kit import Result, obj, string
from kit.text import lines

from .checkpoints import made_text
from .common import RewindTool


class WatchFolder(RewindTool):
    name = "watch_folder"
    title = "Protect a folder"
    description = ("Protect a folder: Rewind checks it every few seconds and takes a checkpoint by itself once changes "
                   "settle, and raises the big_change alarm when many files are deleted or changed at once. Takes a "
                   "first checkpoint now and gives its id.")
    input_schema = obj({"folder": string("Full path of the folder to protect, like C:\\Projects\\site.")},
                       required=["folder"])
    idempotent = True

    def __init__(self, rewind, jobs, settings):
        super().__init__(rewind, jobs)
        self._settings = settings

    def run(self, args, ctx):
        folder = self.rw.folder_path(args["folder"])
        record = self.rw.watch(folder, True)
        s = self._settings

        def work(jctx):
            made = self.rw.create(folder, "protected", "auto", jctx, skip_if_same=True)
            return Result(lines(
                f"Protecting {record.path}: checked every {s.poll_seconds:g} s, a checkpoint {s.settle_seconds:g} s "
                f"after changes stop, an alarm when {s.alarm_files} or more files are deleted or changed at once.",
                made_text(made)), data={"folder": record.path, "id": made.id})
        return self.jobs.run(ctx, "checkpoint", f"Protect {folder.name or folder}", work, wait=20)


class UnwatchFolder(RewindTool):
    name = "unwatch_folder"
    title = "Stop protecting a folder"
    description = ("Stop watching a folder for changes. Its checkpoints are kept and can still be compared and "
                   "restored; nothing in the folder is touched. Gives back how many checkpoints it keeps.")
    input_schema = obj({"folder": string("Full path of the protected folder.")}, required=["folder"])
    idempotent = True

    def run(self, args, ctx):
        folder = self.rw.known_folder(args["folder"])
        was = folder.watched
        self.rw.watch(Path(folder.path), False)
        kept = self.rw.catalog.count(folder.id)
        head = f"Stopped watching {folder.path}." if was else f"{folder.path} was not being watched."
        return f"{head} Its {kept} checkpoints are kept; watch_folder protects it again."
