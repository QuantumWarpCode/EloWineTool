"""Read and safely update Lutris game configuration files."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from .config_bridge import FileChange, WriteReport, apply_changes, preview_changes
from .game_fields import parse_bool, parse_env_text
from .launchers import _lutris_records, _read_yaml
from .utils import EWTError

Confirm = Callable[[str], bool]
LUTRIS_TEXT_FIELDS = ("exe", "args", "prefix", "working_dir")
LUTRIS_BOOL_FIELDS = ("dxvk", "vkd3d", "fsync", "esync")


@dataclass(frozen=True)
class LutrisConfigEntry:
    name: str
    slug: str
    game_id: str | None
    runner: str
    path: Path
    config: dict[str, Any]

    @property
    def key(self) -> str:
        return str(self.game_id or self.slug or self.path.stem)


def _section(config: dict[str, Any], name: str) -> dict[str, Any]:
    value = config.get(name)
    if isinstance(value, dict):
        return value
    result: dict[str, Any] = {}
    config[name] = result
    return result


def _wine_section(config: dict[str, Any], create: bool = False) -> dict[str, Any]:
    """Use the same runner-options section for reading and writing settings."""
    runner_options = config.get("runner_options")
    if isinstance(runner_options, dict):
        return runner_options
    wine = config.get("wine")
    if isinstance(wine, dict):
        return wine
    return _section(config, "wine") if create else {}


def list_configs() -> list[LutrisConfigEntry]:
    """Return every installed Lutris game that has a YAML config file."""
    entries: list[LutrisConfigEntry] = []
    for record in _lutris_records():
        raw_path = record.get("config_file")
        if not raw_path:
            continue
        path = Path(raw_path)
        if not path.is_file():
            continue
        config = _read_yaml(path)
        if not config:
            continue
        entries.append(LutrisConfigEntry(
            name=str(record.get("name") or path.stem),
            slug=str(record.get("slug") or path.stem),
            game_id=str(record["id"]) if record.get("id") is not None else None,
            runner=str(record.get("runner") or config.get("runner") or ""),
            path=path,
            config=config,
        ))
    return entries


def find_config(needle: str) -> LutrisConfigEntry:
    """Resolve a game ID, name, slug, filename or full path to a config."""
    wanted = str(needle).strip().lower()
    entries = list_configs()
    for entry in entries:
        candidates = {
            entry.key.lower(), entry.name.lower(), entry.slug.lower(),
            entry.path.name.lower(), str(entry.path).lower(),
        }
        if wanted in candidates:
            return entry
    raise EWTError(f"Unknown Lutris config {needle!r}")


def describe(entry: LutrisConfigEntry) -> dict[str, Any]:
    """Flatten the useful parts of a Lutris config for inspection."""
    game = entry.config.get("game") if isinstance(entry.config.get("game"), dict) else {}
    settings = _wine_section(entry.config)
    system = entry.config.get("system") if isinstance(entry.config.get("system"), dict) else {}

    def value(key: str, default: Any = None) -> Any:
        return settings.get(key, default)

    return {
        "id": entry.key,
        "name": entry.name,
        "runner": entry.runner,
        "config_file": str(entry.path),
        "exe": game.get("exe"),
        "args": game.get("args"),
        "prefix": game.get("prefix"),
        "working_dir": game.get("working_dir"),
        "wine_version": value("version", ""),
        "dxvk": value("dxvk", False),
        "vkd3d": value("vkd3d", False),
        "fsync": value("fsync", False),
        "esync": value("esync", False),
        "env": dict(value("env", system.get("env", {})) or {}),
    }


def build_config(
    entry: LutrisConfigEntry, values: dict[str, Any], merge_env: bool = False
) -> dict[str, Any]:
    """Apply allowed editor values to a copy of a Lutris YAML config."""
    config = copy.deepcopy(entry.config)
    game = _section(config, "game")

    for key in LUTRIS_TEXT_FIELDS:
        if key in values:
            game[key] = str(values[key] or "").strip()
    wine_keys = {"wine_version", *LUTRIS_BOOL_FIELDS, "env"}
    if any(key in values for key in wine_keys):
        target = _wine_section(config, create=True)
        if "wine_version" in values:
            target["version"] = str(values["wine_version"] or "").strip()
        for key in LUTRIS_BOOL_FIELDS:
            if key in values:
                target[key] = parse_bool(values[key], key)
        if "env" in values:
            if isinstance(values["env"], dict):
                requested = {
                    str(key).strip(): str(value).strip()
                    for key, value in values["env"].items()
                }
            else:
                requested = dict(parse_env_text(str(values["env"] or "")))
            if merge_env:
                current = target.get("env")
                merged = {
                    str(key).strip(): str(value).strip()
                    for key, value in (current.items() if isinstance(current, dict) else [])
                }
                merged.update(requested)
                target["env"] = merged
            else:
                target["env"] = requested
    return config


def render_config(config: dict[str, Any]) -> str:
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - the importer degrades without PyYAML
        raise EWTError("PyYAML is required to write Lutris configs") from exc
    return yaml.safe_dump(config, sort_keys=False, allow_unicode=True, default_flow_style=False)


def propose_change(
    entry: LutrisConfigEntry, values: dict[str, Any], merge_env: bool = False
) -> FileChange:
    before = entry.path.read_text(encoding="utf-8", errors="replace")
    return FileChange(
        path=entry.path,
        before=before,
        after=render_config(build_config(entry, values, merge_env=merge_env)),
        label=f"Lutris: {entry.name}",
    )


def apply_config(
    entry: LutrisConfigEntry,
    values: dict[str, Any],
    confirm: Confirm,
    log: Callable[[str], None] | None = None,
    merge_env: bool = False,
) -> WriteReport:
    """Preview, back up and write a Lutris config after explicit confirmation."""
    return apply_changes(
        [propose_change(entry, values, merge_env=merge_env)],
        confirm=confirm, log=log,
    )


def dry_run(
    entry: LutrisConfigEntry, values: dict[str, Any], merge_env: bool = False
) -> str:
    """Return the config diff without writing anything."""
    return preview_changes([propose_change(entry, values, merge_env=merge_env)])


def parse_edits(values: Sequence[str]) -> dict[str, Any]:
    """Parse ``lutris edit`` key=value arguments."""
    result: dict[str, Any] = {}
    for pair in values:
        if "=" not in pair:
            raise EWTError(f"Expected key=value, got {pair!r}")
        key, raw = pair.split("=", 1)
        key = key.strip()
        if key == "env":
            result[key] = dict(parse_env_text(raw))
        elif key in LUTRIS_BOOL_FIELDS:
            result[key] = parse_bool(raw, key)
        elif key == "wine_version":
            result[key] = raw.strip()
        elif key in LUTRIS_TEXT_FIELDS:
            result[key] = raw.strip()
        else:
            allowed = ", ".join((*LUTRIS_TEXT_FIELDS, "env", "wine_version", *LUTRIS_BOOL_FIELDS))
            raise EWTError(f"Unknown Lutris config field {key!r} (allowed: {allowed})")
    return result
