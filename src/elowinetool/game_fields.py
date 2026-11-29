"""Typed per-game fields shared by the CLI and GUI editors."""

from __future__ import annotations

import json
import shlex
from typing import Any

from .utils import EWTError


WRAPPER_KEYS = ("gamemode", "gamescope", "mangohud")
# Controller metadata is advisory only: it documents an external Steam Input
# profile or Gamescope setup. It never changes argv, env, or Steam config.
CONTROLLER_BACKENDS = ("steam-input", "gamescope", "manual")
_CONTROLLER_FIELDS = ("profile", "backend", "notes")
STRING_FIELDS = (
    "prefix_id",
    "steam_appid",
    "waydroid_package",
    "lepton_context",
    "umu_gameid",
)
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
_FALSE_VALUES = frozenset({"0", "false", "no", "off"})


def parse_bool(value: Any, field: str = "value") -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in _TRUE_VALUES:
            return True
        if lowered in _FALSE_VALUES:
            return False
    raise EWTError(f"{field} must be true or false")


def _as_bool(value: Any, default: bool = False) -> bool:
    try:
        return parse_bool(value)
    except EWTError:
        return default


def _require_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise EWTError(f"{field} must be a JSON object")
    return value


def _parse_object(value: str, field: str) -> dict[str, Any]:
    try:
        parsed = json.loads(value)
    except ValueError as exc:
        raise EWTError(f"Invalid JSON for {field}: {exc}") from exc
    return _require_object(parsed, field)


def parse_wrappers(value: Any) -> dict[str, bool]:
    """Normalize wrapper flags so string ``"false"`` is never truthy."""
    result: dict[str, bool] = {}
    for key, raw in _require_object(value, "wrappers").items():
        result[str(key)] = parse_bool(raw, f"wrappers.{key}")
    return result


def parse_env(value: Any) -> dict[str, str]:
    return {str(key): str(item) for key, item in _require_object(value, "env").items()}


def parse_controller(value: Any) -> dict[str, str]:
    """Normalize advisory controller metadata without interpreting it."""
    parsed: dict[str, str] = {}
    for key, raw in _require_object(value, "controller").items():
        field = str(key)
        if field not in _CONTROLLER_FIELDS:
            raise EWTError(f"Unknown controller field {field!r}")
        text = str(raw or "").strip()
        if field == "backend":
            if text == "default":
                continue
            if text and text not in CONTROLLER_BACKENDS:
                choices = ", ".join(CONTROLLER_BACKENDS)
                raise EWTError(f"controller.backend must be one of: {choices}")
        if text:
            parsed[field] = text
    return parsed


def parse_launch_command(value: Any) -> list[str]:
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = shlex.split(text)
        value = parsed
    if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
        raise EWTError("launch_command must be a JSON list of strings or a shell command")
    return list(value)


def parse_edit_value(key: str, value: Any) -> Any:
    """Convert one ``games edit key=value`` argument to its stored type."""
    if key in {"launch_via_steam", "protontricks", "installed"}:
        return parse_bool(value, key)
    if key in {"env", "wrappers"}:
        parsed = _parse_object(value, key) if isinstance(value, str) else value
        return parse_wrappers(parsed) if key == "wrappers" else parse_env(parsed)
    if key == "launch_command":
        return parse_launch_command(value)
    if key == "controller":
        if isinstance(value, dict):
            return parse_controller(value)
        text = str(value or "").strip()
        if not text:
            return {}
        if text.startswith("{"):
            return parse_controller(_parse_object(text, key))
        return parse_controller({"notes": text})
    return value


def parse_game_edits(values: list[str]) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    for pair in values:
        if "=" not in pair:
            raise EWTError(f"Expected key=value, got {pair!r}")
        key, raw = pair.split("=", 1)
        stored_key = "use_protontricks" if key == "protontricks" else key
        changes[stored_key] = parse_edit_value(key, raw)
    return changes


def parse_env_text(text: str) -> dict[str, str]:
    """Parse the GUI's one ``KEY=value`` environment variable per line editor."""
    result: dict[str, str] = {}
    for line in text.splitlines():
        item = line.strip()
        if not item or item.startswith("#"):
            continue
        if "=" not in item:
            raise EWTError(f"Invalid environment variable (expected KEY=value): {line}")
        key, value = item.split("=", 1)
        key = key.strip()
        if not key:
            raise EWTError(f"Invalid environment variable (empty name): {line}")
        result[key] = value.strip()
    return result


def wrapper_override(game: dict[str, Any] | None, name: str) -> bool | None:
    """Return a normalized per-game wrapper override, or ``None`` for default."""
    raw = ((game or {}).get("wrappers") or {}).get(name)
    if raw is None:
        return None
    try:
        return parse_bool(raw)
    except EWTError:
        return None


def wrapper_setting(game: dict[str, Any] | None, name: str) -> str:
    """Return ``on``, ``off`` or ``default`` for a per-game wrapper override."""
    override = wrapper_override(game, name)
    return "default" if override is None else "on" if override else "off"


def _command_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return shlex.join(str(part) for part in value)
    return str(value)


def game_config_values(game: dict[str, Any] | None = None) -> dict[str, Any]:
    """Convert a game record into values for the GUI's config widgets."""
    game = game or {}
    controller = game.get("controller")
    controller = controller if isinstance(controller, dict) else {}
    backend = str(controller.get("backend") or "")
    values: dict[str, Any] = {
        "prefix_id": str(game.get("prefix_id") or ""),
        "launch_via_steam": _as_bool(game.get("launch_via_steam")),
        "protontricks": _as_bool(game.get("use_protontricks")),
        "steam_appid": str(game.get("steam_appid") or ""),
        "launch_command": _command_text(game.get("launch_command")),
        "waydroid_package": str(game.get("waydroid_package") or ""),
        "lepton_context": str(game.get("lepton_context") or ""),
        "umu_gameid": str(game.get("umu_gameid") or ""),
        "gamescope_args": str(game.get("gamescope_args") or ""),
        "env": "\n".join(
            f"{key}={value}"
            for key, value in (game.get("env") or {}).items()
        ),
        "cover": str(game.get("cover") or game.get("cover_path") or ""),
        "source": str(game.get("source") or "manual"),
        "notes": str(game.get("notes") or ""),
        "controller_profile": str(controller.get("profile") or ""),
        "controller_backend": backend if backend in CONTROLLER_BACKENDS else "default",
        "controller_notes": str(controller.get("notes") or ""),
    }
    for name in WRAPPER_KEYS:
        values[f"wrapper_{name}"] = wrapper_setting(game, name)
    return values


def _optional(value: Any) -> str | None:
    text = str(value or "").strip()
    return text or None


def build_game_changes(
    values: dict[str, Any],
    game: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convert GUI editor values into a game record patch."""
    changes: dict[str, Any] = {
        key: _optional(values.get(key)) for key in STRING_FIELDS
    }
    changes["launch_via_steam"] = _as_bool(values.get("launch_via_steam"))
    changes["use_protontricks"] = _as_bool(values.get("protontricks"))
    changes["launch_command"] = parse_launch_command(values.get("launch_command", "")) or None
    changes["gamescope_args"] = _optional(values.get("gamescope_args"))
    changes["env"] = parse_env_text(str(values.get("env") or ""))
    changes["cover"] = _optional(values.get("cover"))
    changes["cover_path"] = None
    changes["source"] = _optional(values.get("source")) or "manual"
    changes["notes"] = str(values.get("notes") or "")
    changes["controller"] = parse_controller({
        "profile": str(values.get("controller_profile") or ""),
        "backend": str(values.get("controller_backend") or ""),
        "notes": str(values.get("controller_notes") or ""),
    }) or None

    wrappers = dict((game or {}).get("wrappers") or {})
    for name in WRAPPER_KEYS:
        setting = values.get(f"wrapper_{name}", "default")
        if setting is True or setting == "on":
            wrappers[name] = True
        elif setting is False or setting == "off":
            wrappers[name] = False
        else:
            wrappers.pop(name, None)
    changes["wrappers"] = wrappers
    return changes
