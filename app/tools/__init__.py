"""Rewind's tools, in the order the agent reads them."""

from .care import GetStatus, PruneCheckpoints
from .checkpoints import CreateCheckpoint, ListCheckpoints
from .compare import DiffCheckpoint, ShowFile
from .guard import GuardToolUse
from .restore import RestoreCheckpoint
from .watch import UnwatchFolder, WatchFolder


def all_tools(rewind, jobs, settings, out_dir):
    return [
        CreateCheckpoint(rewind, jobs),
        ListCheckpoints(rewind),
        DiffCheckpoint(rewind),
        ShowFile(rewind, out_dir),
        RestoreCheckpoint(rewind, jobs),
        WatchFolder(rewind, jobs, settings),
        UnwatchFolder(rewind),
        PruneCheckpoints(rewind, settings),
        GetStatus(rewind),
        GuardToolUse(rewind),
    ]
