"""Persistent settings."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .paths import Paths
from .utils import EWTError, read_json, write_json


DEFAULT_SETTINGS: dict[str, Any] = {
    "version": 1,
    "fixes_dir": "",  # filled with Paths.fixes_dir on first load
    "prefixes_dir": "",  # filled with Paths.prefixes_dir on first load
    "extra_wine_paths": [],
    "extra_proton_paths": [],
    "extra_rom_paths": [],
    "extra_apk_paths": [],
    "extra_minecraft_paths": [],
    "default_runner_id": None,
    "disabled_runners": [],
    "preferences": {
        "gamemode": False,
        "mangohud": False,
        "vkbasalt": False,
        "gamescope": False,
        "gamescope_args": "--display-index 0 -f --",
        "umu": False,
        "wine_debug": "-all",
        "dxvk_hud": "",
        "env": {},
    },
    "ui": {"window_width": 1120, "window_height": 720},
    "discovery": {"last_scan": None},
}


class Settings:
    def __init__(self, paths: Paths):
        self.paths = paths
        self.paths.ensure()
        stored = read_json(paths.settings_file, {}, strict=True) or {}
        self.data = self._merge(DEFAULT_SETTINGS, stored)
        if not self.data["fixes_dir"]:
            self.data["fixes_dir"] = str(paths.fixes_dir)
        if not self.data["prefixes_dir"]:
            self.data["prefixes_dir"] = str(paths.prefixes_dir)
        self.changed = False

    @staticmethod
    def _merge(defaults: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
        result = deepcopy(defaults)
        for key, value in stored.items():
            if key not in result:
                result[key] = deepcopy(value)
                continue
            default = result[key]
            if isinstance(default, dict) and isinstance(value, dict):
                result[key] = Settings._merge(default, value)
            elif isinstance(default, dict) or isinstance(value, dict):
                # A scalar must not replace a structured default (or vice versa).
                continue
            else:
                result[key] = value
        return result

    def get(self, key: str, default: Any = None) -> Any:
        value: Any = self.data
        for part in key.split("."):
            if not isinstance(value, dict) or part not in value:
                return default
            value = value[part]
        return value

    def set(self, key: str, value: Any) -> None:
        parts = key.split(".")
        target = self.data
        for part in parts[:-1]:
            child = target.setdefault(part, {})
            if not isinstance(child, dict):
                raise EWTError(f"Cannot set {key!r}: {part!r} is not a settings group")
            target = child
        target[parts[-1]] = value
        self.changed = True

    def save(self) -> None:
        write_json(self.paths.settings_file, self.data)
        self.changed = False
