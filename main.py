"""Rewind's composition root: build(cfg) makes the parts and wires them
together; run as a program it serves them and starts the watcher."""

from pathlib import Path

from kit import App, Config, HttpAgi, Jobs, ToolRegistry, serve
from app.rewind import Rewind
from app.routes import Routes
from app.settings import Settings
from app.tools import all_tools
from app.watcher import Watcher

HERE = Path(__file__).resolve().parent
INSTRUCTIONS = ("Rewind is undo for files. Before risky edits call create_checkpoint on the folder; to undo, "
                "diff_checkpoint then restore_checkpoint (dry_run first). watch_folder protects a folder by itself.")


def build(cfg: Config, agi=None, watch: bool = False) -> App:
    settings = Settings.from_config(cfg)
    rewind = Rewind(cfg.data_dir, settings, agi if agi is not None else HttpAgi(cfg.agi_url, cfg.key))
    jobs = Jobs()
    watcher = Watcher(rewind)
    app = App(cfg, ToolRegistry(all_tools(rewind, jobs, settings, cfg.out_dir)), instructions=INSTRUCTIONS, jobs=jobs)
    app.page(HERE / "ui", subtitle="Undo for anything an agent does to your files")
    Routes(app, rewind, jobs, watcher, settings)
    app.rewind, app.watcher = rewind, watcher
    if watch:
        watcher.start()
    return app


if __name__ == "__main__":
    serve(build(Config.from_env(), watch=True))
