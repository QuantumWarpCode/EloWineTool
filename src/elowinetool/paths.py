"""XDG-aware storage locations for EloWineTool."""

from __future__ import annotations

import filecmp
import os
import shutil
from dataclasses import dataclass
from pathlib import Path


APP_DIR = "elowinetool"
LEGACY_APP_DIR = "elowiinetool"


def _merge_tree(source: Path, target: Path) -> bool:
    """Merge legacy files into target without discarding differing data.

    Returns True only when every legacy item is represented in the target. The
    caller must leave the legacy tree in place when this is False.
    """
    complete = True
    try:
        target.mkdir(parents=True, exist_ok=True)
        items = sorted(source.iterdir(), key=lambda item: item.name)
    except OSError:
        return False

    for item in items:
        destination = target / item.name
        try:
            if item.is_symlink():
                link = os.readlink(item)
                if destination.is_symlink():
                    if os.readlink(destination) != link:
                        complete = False
                elif destination.exists():
                    complete = False
                else:
                    os.symlink(link, destination)
                continue
            if item.is_dir():
                if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
                    complete = False
                else:
                    complete = _merge_tree(item, destination) and complete
                continue
            if item.is_file():
                if destination.is_symlink():
                    complete = False
                elif destination.exists():
                    if not filecmp.cmp(item, destination, shallow=False):
                        complete = False
                else:
                    shutil.copy2(item, destination)
                continue
            complete = False
        except OSError:
            complete = False
    return complete


def _migrate_legacy(root: Path) -> None:
    """Move pre-rename `elowiinetool` config/data to `elowinetool`."""
    legacy = root / LEGACY_APP_DIR
    target = root / APP_DIR
    if not legacy.is_dir():
        return
    if not (target.exists() or target.is_symlink()):
        try:
            legacy.rename(target)
        except OSError:
            try:
                shutil.copytree(legacy, target, symlinks=True)
            except OSError:
                pass
        return
    if not target.is_dir() or target.is_symlink():
        return
    if _merge_tree(legacy, target):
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
