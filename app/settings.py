"""The person's settings, read once from the module's config with sane
bounds, so the rest of the code works with plain numbers and lists."""

from dataclasses import dataclass, field
from typing import List

from .ignore import split_patterns


@dataclass(frozen=True)
class Settings:
    max_file_mb: float = 50.0
    ignore: List[str] = field(default_factory=list)
    poll_seconds: float = 5.0
    settle_seconds: float = 10.0
    alarm_files: int = 25
    keep_last: int = 50
    keep_daily: int = 30
    auto_prune: bool = True
    guard_any_folder: bool = True
    max_files: int = 50000

    @property
    def max_bytes(self) -> int:
        return int(self.max_file_mb * 1024 * 1024) if self.max_file_mb > 0 else 0

    @classmethod
    def from_config(cls, cfg) -> "Settings":
        def bounded(name: str, default: float, low: float, high: float) -> float:
            return min(high, max(low, cfg.number(name, default)))
        return cls(
            max_file_mb=bounded("max_file_mb", 50, 0, 100000),
            ignore=split_patterns(cfg.setting("ignore")),
            poll_seconds=bounded("poll_seconds", 5, 1, 3600),
            settle_seconds=bounded("settle_seconds", 10, 0, 3600),
            alarm_files=int(bounded("alarm_files", 25, 2, 1000000)),
            keep_last=int(bounded("keep_last", 50, 1, 100000)),
            keep_daily=int(bounded("keep_daily", 30, 0, 36500)),
            auto_prune=cfg.flag("auto_prune", True),
            guard_any_folder=cfg.flag("guard_any_folder", True),
            max_files=int(bounded("max_files", 50000, 100, 10000000)),
        )
