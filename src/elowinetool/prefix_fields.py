"""Typed, persistent configuration fields for EloWineTool-managed prefixes."""

from __future__ import annotations

from typing import Any, Iterable

from .game_fields import parse_bool, parse_env_text
from .utils import EWTError

PREFIX_CONFIG_CHOICES = {
    "windows_version": ("", "win10", "win81", "win8", "win7"),
    "renderer": ("auto", "gl", "gles", "vulkan"),
    "audio": ("auto", "alsa", "pulse", "oss"),
    "fsync": ("auto", "fsync", "esync", "none"),
}
PREFIX_CONFIG_BOOLS = ("dxvk", "vkd3d")


def prefix_config(prefix: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return a normalized copy of a prefix's config block."""
    raw = ((prefix or {}).get("config") or {})
    if not isinstance(raw, dict):
        return {}
    result: dict[str, Any] = {
        "windows_version": str(raw.get("windows_version") or ""),
        "dll_overrides": str(raw.get("dll_overrides") or ""),
        "renderer": str(raw.get("renderer") or "auto"),
        "audio": str(raw.get("audio") or "auto"),
        "fsync": str(raw.get("fsync") or "auto"),
        "dxvk": parse_bool(raw.get("dxvk", False)),
        "vkd3d": parse_bool(raw.get("vkd3d", False)),
        "virtual_desktop": str(raw.get("virtual_desktop") or ""),
        "env": {str(key): str(value) for key, value in (raw.get("env") or {}).items()},
        "notes": str(raw.get("notes") or ""),
    }
    return result


def prefix_config_values(prefix: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert a prefix config block into GUI/editor values."""
    config = prefix_config(prefix)
    values = dict(config)
    values["env"] = "\n".join(f"{key}={value}" for key, value in config["env"].items())
    return values


def _choice(key: str, value: Any) -> str:
    text = str(value or "").strip()
    allowed = PREFIX_CONFIG_CHOICES[key]
    if text and text not in allowed:
        raise EWTError(f"{key} must be one of: {', '.join(allowed)}")
    return text or allowed[0]


def build_prefix_changes(values: dict[str, Any]) -> dict[str, Any]:
    """Convert editor values into the ``config`` patch stored on a prefix."""
    config = {
        "windows_version": _choice("windows_version", values.get("windows_version")),
        "dll_overrides": str(values.get("dll_overrides") or "").strip(),
        "renderer": _choice("renderer", values.get("renderer") or "auto"),
        "audio": _choice("audio", values.get("audio") or "auto"),
        "fsync": _choice("fsync", values.get("fsync") or "auto"),
        "dxvk": parse_bool(values.get("dxvk", False), "dxvk"),
        "vkd3d": parse_bool(values.get("vkd3d", False), "vkd3d"),
        "virtual_desktop": str(values.get("virtual_desktop") or "").strip(),
        "env": parse_env_text(str(values.get("env") or "")),
        "notes": str(values.get("notes") or ""),
    }
    return {"config": config}


def parse_prefix_edits(values: Iterable[str]) -> dict[str, Any]:
    """Parse ``prefixes config <id> key=value`` CLI edits."""
    changes: dict[str, Any] = {}
    for pair in values:
        if "=" not in pair:
            raise EWTError(f"Expected key=value, got {pair!r}")
        key, raw = pair.split("=", 1)
        key = key.strip()
        if key == "env":
            changes[key] = parse_env_text(raw)
        elif key in PREFIX_CONFIG_BOOLS:
            changes[key] = parse_bool(raw, key)
        elif key in PREFIX_CONFIG_CHOICES:
            changes[key] = _choice(key, raw)
        elif key in {"dll_overrides", "virtual_desktop", "notes"}:
            changes[key] = raw.strip()
        else:
            raise EWTError(f"Unknown prefix config field {key!r}")
    return changes


def prefix_config_env(prefix: dict[str, Any] | None) -> dict[str, str]:
    """Environment variables contributed by a prefix config during launches."""
    config = prefix_config(prefix)
    env: dict[str, str] = {}
    if config["dll_overrides"]:
        env["WINEDLLOVERRIDES"] = config["dll_overrides"]
    if config["fsync"] == "fsync":
        env["WINEFSYNC"] = "1"
        env["WINEESYNC"] = "0"
    elif config["fsync"] == "esync":
        env["WINEESYNC"] = "1"
        env["WINEFSYNC"] = "0"
    elif config["fsync"] == "none":
        env["WINEFSYNC"] = "0"
        env["WINEESYNC"] = "0"
    env.update(config["env"])
    return env


def prefix_config_verbs(prefix: dict[str, Any] | None) -> list[str]:
    """Winetricks verbs that would apply the prefix's Windows version/DX stack."""
    config = prefix_config(prefix)
    verbs: list[str] = []
    if config["windows_version"]:
        verbs.append(config["windows_version"])
    if config["dxvk"]:
        verbs.append("dxvk")
    if config["vkd3d"]:
        verbs.append("vkd3d")
    return verbs
