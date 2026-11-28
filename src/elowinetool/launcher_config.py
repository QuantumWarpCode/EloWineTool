"""Read-only summaries of configuration owned by third-party launchers."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .launchers import _read_json, _read_yaml
from .lutris_config import describe, list_configs


@dataclass(frozen=True)
class LauncherConfigView:
    launcher: str
    name: str
    config_file: str
    data: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "launcher": self.launcher,
            "name": self.name,
            "config_file": self.config_file,
            "data": self.data,
        }


def _bottles_views() -> list[LauncherConfigView]:
    root = Path.home() / ".local/share/bottles/bottles"
    if not root.is_dir():
        return []
    views: list[LauncherConfigView] = []
    for config_file in sorted(root.glob("*/bottle.yml")):
        config = _read_yaml(config_file)
        if not config:
            continue
        programs = 0
        for field in ("Programs", "External_Programs"):
            group = config.get(field)
            if isinstance(group, dict):
                programs += len(group)
        views.append(LauncherConfigView(
            launcher="bottles",
            name=str(config.get("Name") or config_file.parent.name),
            config_file=str(config_file),
            data={
                "runner": config.get("Runner", ""),
                "arch": config.get("Arch", ""),
                "working_dir": config.get("WorkingDir", ""),
                "custom_path": bool(config.get("Custom_Path", False)),
                "programs": programs,
            },
        ))
    return views


def _heroic_views() -> list[LauncherConfigView]:
    root = Path.home() / ".config/heroic"
    if not root.is_dir():
        return []
    global_config = _read_json(root / "config.json") or {}
    defaults = global_config.get("defaultSettings") if isinstance(global_config, dict) else {}
    defaults = defaults if isinstance(defaults, dict) else {}
    views = [LauncherConfigView(
        launcher="heroic",
        name="Heroic defaults",
        config_file=str(root / "config.json"),
        data={
            "install_path": defaults.get("defaultInstallPath", ""),
            "wine_prefix": defaults.get("winePrefix", ""),
            "wine_version": defaults.get("wineVersion", ""),
        },
    )]
    config_dir = root / "GamesConfig"
    if config_dir.is_dir():
        for config_file in sorted(config_dir.glob("*.json")):
            config = _read_json(config_file) or {}
            if not isinstance(config, dict):
                continue
            views.append(LauncherConfigView(
                launcher="heroic",
                name=str(config.get("title") or config_file.stem),
                config_file=str(config_file),
                data={
                    "wine_prefix": config.get("winePrefix", ""),
                    "wine_version": config.get("wineVersion", ""),
                    "dxvk": config.get("dxvk", ""),
                    "vkd3d": config.get("vkd3d", ""),
                },
            ))
    return views


def _itch_views() -> list[LauncherConfigView]:
    database = Path.home() / ".config/itch/db/butler.db"
    if not database.is_file():
        return []
    count = 0
    locations = 0
    try:
        connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
        try:
            count = connection.execute("SELECT COUNT(*) FROM caves").fetchone()[0]
            locations = connection.execute("SELECT COUNT(*) FROM install_locations").fetchone()[0]
        finally:
            connection.close()
    except sqlite3.Error:
        pass
    return [LauncherConfigView(
        launcher="itch",
        name="itch.io library",
        config_file=str(database),
        data={"installed_games": count, "install_locations": locations},
    )]


def _lutris_views() -> list[LauncherConfigView]:
    return [
        LauncherConfigView(
            launcher="lutris",
            name=info["name"],
            config_file=info["config_file"],
            data={key: value for key, value in info.items() if key not in {"name", "config_file"}},
        )
        for entry in list_configs()
        for info in [describe(entry)]
    ]


def views(launchers: tuple[str, ...] | None = None) -> list[LauncherConfigView]:
    """Return read-only config summaries for the requested launchers."""
    builders = {
        "bottles": _bottles_views,
        "heroic": _heroic_views,
        "itch": _itch_views,
        "lutris": _lutris_views,
    }
    wanted = launchers or tuple(builders)
    unknown = [name for name in wanted if name not in builders]
    if unknown:
        raise ValueError(f"Unknown launchers: {', '.join(unknown)}")
    result: list[LauncherConfigView] = []
    for name in wanted:
        result.extend(builders[name]())
    return result


def describe_view(view: LauncherConfigView) -> str:
    lines = [f"{view.launcher}: {view.name}", f"Config: {view.config_file}"]
    lines.extend(f"{key}: {value}" for key, value in view.data.items())
    return "\n".join(lines)
