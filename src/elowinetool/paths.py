"""XDG-aware storage locations for EloWineTool."""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path


APP_DIR = "elowinetool"
LEGACY_APP_DIR = "elowiinetool"


def _merge_tree(source: Path, target: Path) -> None:
    """Copy files from an old app directory without overwriting newer files."""
    for item in sorted(source.rglob("*")):
        destination = target / item.relative_to(source)
        if item.is_dir():
            destination.mkdir(parents=True, exist_ok=True)
        elif item.is_file() and not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, destination)


def _migrate_legacy(root: Path) -> None:
    """Move pre-rename `elowiinetool` config/data to `elowinetool`."""
    legacy = root / LEGACY_APP_DIR
    target = root / APP_DIR
    if not legacy.is_dir():
        return
    if not target.exists():
        try:
            legacy.rename(target)
        except OSError:
            shutil.copytree(legacy, target)
            shutil.rmtree(legacy, ignore_errors=True)
        return
    _merge_tree(legacy, target)
    shutil.rmtree(legacy, ignore_errors=True)


@dataclass(frozen=True)
class Paths:
    config: Path
    data: Path

    @classmethod
    def discover(cls) -> "Paths":
        config_root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        data_root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
        _migrate_legacy(config_root)
        _migrate_legacy(data_root)
        return cls(config_root / APP_DIR, data_root / APP_DIR)

    @property
    def settings_file(self) -> Path:
        return self.config / "settings.json"

    @property
    def state_file(self) -> Path:
        return self.data / "state.json"

    @property
    def recipes_dir(self) -> Path:
        return self.config / "recipes"

    @property
    def fixes_dir(self) -> Path:
        return self.data / "fixes"

    @property
    def prefixes_dir(self) -> Path:
        return self.data / "prefixes"

    @property
    def logs_dir(self) -> Path:
        return self.data / "logs"

    @property
    def desktop_dir(self) -> Path:
        return self.data.parent / "applications"

    @property
    def cache_dir(self) -> Path:
        return self.data / "cache"

    def ensure(self) -> None:
        for directory in (self.config, self.data, self.recipes_dir, self.fixes_dir, self.prefixes_dir, self.logs_dir, self.cache_dir, self.desktop_dir):
            directory.mkdir(parents=True, exist_ok=True)
