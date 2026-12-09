"""guard_tool_use: the before_tool hook."""

import threading

from kit import obj, string
from kit.hooks import allow

from .common import RewindTool

WAIT = 10.0


class GuardToolUse(RewindTool):
    name = "guard_tool_use"
    title = "Checkpoint before a risky tool"
    description = ("Hook for 'before the AGI uses a tool' (args {\"tool\": \"{{tool}}\", \"args\": \"{{args}}\"}): "
                   "when the tool could change files, checkpoints the folder it would touch (a protected folder, else "
                   "its project folder) and lets it run with a note naming the checkpoint. Never blocks; answers "
                   "a hook verdict (JSON).")
    input_schema = obj({
        "tool": string("The name of the tool the AGI is about to use, like write_file."),
        "args": string("That tool's arguments as JSON text.", default=""),
    }, required=["tool"])
    read_only = True

    def run(self, args, ctx):
        tool = args["tool"].strip()
        box: dict = {}

        def work():
            try:
                box["done"] = self.rw.guard(tool, args.get("args", ""))
            except Exception as e:
                box["error"] = f"{type(e).__name__}: {e}"

        worker = threading.Thread(target=work, name="rewind-guard", daemon=True)
        worker.start()
        worker.join(WAIT)
        if worker.is_alive():
            return allow(f"Rewind is still checkpointing the folder {tool} may change; it finishes in the background.")
        if "error" in box:
            return allow(f"Rewind could not checkpoint before {tool}: {box['error']}")
        notes = []
        for d in box.get("done") or []:
            if "skipped" in d:
                notes.append(f"Rewind did not checkpoint {d['folder']} ({d['skipped']}).")
            elif d.get("same"):
                notes.append(f"Rewind checkpoint #{d['id']} already holds {d['folder']} as it is.")
            else:
                notes.append(f"Rewind saved {d['folder']} as checkpoint #{d['id']} before {tool}; "
                             f"restore_checkpoint with id {d['id']} undoes what it changes.")
        return allow(" ".join(notes))
