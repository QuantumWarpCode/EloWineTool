"""Portable, path-free known launcher configs.

A known config describes *what* should be true, never where it lives. Importing
one only stores inert metadata in EloWineTool's local state. Applying it later
resolves local launcher configs, previews the diffs and writes them through the
same backup/confirm bridge used by ``ewt lutris edit`` and the Steam config
editors.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Iterable

from . import lutris_config, steam_compat
from .config_bridge import WriteReport, apply_changes, backup_if_exists, preview_changes
from .store import Store
from .utils import EWTError, now_iso, read_json, steam_is_running

FORMAT = "elowinetool-known-config"
VERSION = 1
SUPPORTED_LAUNCHERS = ("lutris", "steam")
LUTRIS_SETTING_KEYS = ("wine_version", "dxvk", "vkd3d", "fsync", "esync", "env")
STEAM_SETTING_KEYS = ("compat_tool",)
MATCH_KEYS_BY_LAUNCHER = {
    "lutris": ("names", "slugs", "runners"),
    "steam": ("names", "appids"),
}
SETTING_KEYS_BY_LAUNCHER = {
    "lutris": LUTRIS_SETTING_KEYS,
    "steam": STEAM_SETTING_KEYS,
}
ALLOWED_TOP_LEVEL_KEYS = frozenset({
    "format", "version", "id", "name", "description",
    "launcher", "match", "settings", "notes",
})
_SECRET_MARKERS = (
    "password", "passwd", "pwd", "passphrase", "secret",
    "api_key", "apikey", "credential", "authorization",
    "auth", "auth_token", "authkey", "access_key", "private_key",
    "token", "session", "cookie", "bearer", "otp",
)
_PATH_TOKEN = re.compile(
    r'(?<![\w])(?:~[/\\]|~[^/\s]+[/\\]|'
    r'[A-Za-z]:[\\/]|'
    r'\\\\[A-Za-z0-9_.\-]+\\|'
    r'/(?:home|mnt|usr|etc|var|opt|tmp|root|run|srv|media|proc|sys|dev|Users|Applications)/)'
)

Confirm = Callable[[str], bool]
Log = Callable[[str], None]


def _reject_personal_data(value: Any, where: str = "config") -> None:
    """Refuse secrets and absolute paths anywhere in a shared known config."""
    if isinstance(value, dict):
        for key, item in value.items():
            label = f"{where}.{key}"
            if any(marker in str(key).casefold() for marker in _SECRET_MARKERS):
                raise EWTError(f"Known config contains a credential-like field at {label}")
            _reject_personal_data(item, label)
        return
    if isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _reject_personal_data(item, f"{where}[{index}]")
        return
    if isinstance(value, str) and _PATH_TOKEN.search(value):
        raise EWTError(f"Known config contains a local path at {where}")


def read_known_config(path: Path) -> dict[str, Any]:
    """Load and validate a shareable known config file."""
    data = read_json(path, None, strict=True)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise EWTError(f"Not an EloWineTool known config: {path}")
    _reject_personal_data(data)
    if data.get("version") != VERSION:
        raise EWTError(f"Unsupported known config version: {data.get('version')}")
    unknown_fields = sorted(set(data) - ALLOWED_TOP_LEVEL_KEYS)
    if unknown_fields:
        raise EWTError(f"Unknown known config fields: {', '.join(unknown_fields)}")
    for key in ("id", "name"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise EWTError(f"Known config field {key!r} must be a non-empty string")

    launcher = data.get("launcher")
    if launcher not in SUPPORTED_LAUNCHERS:
        supported = ", ".join(SUPPORTED_LAUNCHERS)
        raise EWTError(f"Unsupported known config launcher {launcher!r}; supported: {supported}")

    match = data.get("match")
    if not isinstance(match, dict) or not match:
        raise EWTError("Known config field 'match' must be a non-empty object")
    allowed_match = MATCH_KEYS_BY_LAUNCHER[launcher]
    unknown_match = sorted(set(match) - set(allowed_match))
    if unknown_match:
        raise EWTError(
            f"Unsupported {launcher} known config match keys: {', '.join(unknown_match)}"
        )
    for key, values in match.items():
        if not isinstance(values, list) or not values or not all(
            isinstance(value, str) and value.strip() for value in values
        ):
            raise EWTError(f"Known config match.{key} must be a non-empty list of strings")

    settings = data.get("settings")
    if not isinstance(settings, dict) or not settings:
        raise EWTError("Known config field 'settings' must be a non-empty object")
    allowed = SETTING_KEYS_BY_LAUNCHER[launcher]
    unknown_settings = sorted(set(settings) - set(allowed))
    if unknown_settings:
        raise EWTError(
            f"Unsupported {launcher} known config settings: {', '.join(unknown_settings)}"
        )
    for key, value in settings.items():
        if key in ("wine_version", "compat_tool") and (
            not isinstance(value, str) or not value.strip()
        ):
            raise EWTError(f"Known config setting {key} must be a non-empty string")
        if launcher == "lutris" and key in ("dxvk", "vkd3d", "fsync", "esync") and not isinstance(value, bool):
            raise EWTError(f"Known config setting {key} must be a boolean")
        if launcher == "lutris" and key == "env" and (
            not isinstance(value, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
        ):
            raise EWTError("Known config setting env must be an object of string values")
    return data


def describe_known_config(config: dict[str, Any]) -> str:
    """Render a known config summary without resolving local paths."""
    settings = ", ".join(f"{key}={config['settings'][key]}" for key in sorted(config.get("settings", {})))
    return "\n".join([
        f"{config['name']} ({config['id']})",
        f"  launcher: {config['launcher']}",
        f"  match: {config.get('match', {})}",
        f"  settings: {settings}",
        "  stored paths/secrets: none",
    ])


def describe_import(config: dict[str, Any], store: Store) -> str:
    """Describe an inert import without touching local launcher configs."""
    record = store.get_known_config(config["id"])
    status = "already imported; the existing record will be kept"
    if not record:
        status = "new local record"
    return "\n".join([
        describe_known_config(config),
        f"  import: {status}",
        "Importing is inert; info and apply resolve local launcher configs.",
    ])


def import_known_config(
    config: dict[str, Any],
    store: Store,
    paths: Any,
    confirm: Confirm | None = None,
    log: Log | None = None,
) -> dict[str, Any]:
    """Store a known config after confirmation; never overwrite an existing one."""
    emit = log or (lambda _message: None)
    if confirm is not None and not confirm(describe_import(config, store)):
        emit("Known config import cancelled")
        return {"imported": False, "cancelled": True}

    record_id = str(config["id"])
    if store.get_known_config(record_id):
        emit(f"Known config already imported: {record_id}")
        return {"imported": False, "id": record_id, "reason": "already-imported"}

    backup = backup_if_exists(paths.state_file)
    stored = dict(config)
    stored["imported_at"] = now_iso()
    with store.transaction():
        stored_id = store.add_known_config(stored)
    detail = f"state backup: {backup.name}" if backup else "no prior state file to back up"
    emit(f"Imported known config {stored_id}; {detail}")
    return {"imported": True, "id": stored_id, "backup": str(backup) if backup else None}


def resolve_targets(
    config: dict[str, Any],
    entries: Iterable[Any] | None = None,
) -> list[Any]:
    """Resolve a known config's match rules against locally discovered configs."""
    launcher = config.get("launcher")
    if launcher not in SUPPORTED_LAUNCHERS:
        raise EWTError(f"Applying known configs for {launcher!r} is not supported")
    if entries is not None:
        available = list(entries)
    elif launcher == "lutris":
        available = list(lutris_config.list_configs())
    else:
        available = list(steam_compat.list_entries())
    match = config.get("match", {})

    def fields(entry: Any, key: str) -> list[str]:
        if launcher == "steam":
            return {
                "names": [entry.name],
                "appids": [entry.appid],
            }.get(key, [])
        return {
            "names": [entry.name],
            "slugs": [entry.slug],
            "runners": [entry.runner],
        }.get(key, [])

    def matches(entry: Any, key: str, values: list[str]) -> bool:
        allowed = {str(value).casefold() for value in values}
        return any(str(candidate).casefold() in allowed for candidate in fields(entry, key))

    return [
        entry for entry in available
        if all(matches(entry, key, values) for key, values in match.items())
    ]


def describe_resolved(entry: Any, config: dict[str, Any]) -> dict[str, Any]:
    """Describe a locally resolved match in the shape used by CLI output."""
    if config.get("launcher") == "steam":
        return steam_compat.describe(entry)
    return lutris_config.describe(entry)


def lutris_values(config: dict[str, Any]) -> dict[str, Any]:
    """Translate portable known-config settings into Lutris editor values."""
    settings = config.get("settings", {})
    return {key: settings[key] for key in LUTRIS_SETTING_KEYS if key in settings}


def already_satisfied(entry: Any, config: dict[str, Any]) -> bool:
    """Return true when a local config already has every requested setting."""
    if config.get("launcher") == "steam":
        desired = str(config.get("settings", {}).get("compat_tool", "")).strip()
        return bool(desired) and (
            str(entry.compat_tool) == desired
            and not str(entry.config or "")
            and str(entry.priority) == steam_compat.FORCED_PRIORITY
            and entry.installed
        )
    current = lutris_config.describe(entry)
    for key, desired in config.get("settings", {}).items():
        if key == "env":
            actual = {
                str(k).strip(): str(v).strip()
                for k, v in (current.get("env") or {}).items()
            }
            wanted = {str(k).strip(): str(v).strip() for k, v in desired.items()}
            if any(actual.get(name) != value for name, value in wanted.items()):
                return False
        elif str(current.get(key, "")) != str(desired):
            return False
    return True


def build_changes(
    config: dict[str, Any],
    entries: Iterable[Any] | None = None,
) -> list[Any]:
    """Build FileChange objects only for locally matched configs needing edits."""
    targets = [
        entry for entry in resolve_targets(config, entries)
        if not already_satisfied(entry, config)
    ]
    if config.get("launcher") == "steam":
        tool = str(config["settings"]["compat_tool"])
        return steam_compat.propose_changes(targets, tool)
    values = lutris_values(config)
    return [
        lutris_config.propose_change(entry, values, merge_env=True)
        for entry in targets
    ]


def apply_preview(config: dict[str, Any], changes: Iterable[Any]) -> str:
    """Render a readable preview, including how local matches were resolved."""
    changes = list(changes)
    active = [change for change in changes if change.changed]
    lines = [
        describe_known_config(config),
        f"  local configs needing changes: {len(active)}",
        "Paths below are resolved locally and are not stored in the imported config.",
    ]
    if active:
        lines.append(preview_changes(active))
    else:
        lines.append("No configuration changes are needed.")
    return "\n".join(lines)


def apply_known_config(
    config: dict[str, Any],
    changes: Iterable[Any],
    confirm: Confirm | None = None,
    log: Log | None = None,
) -> WriteReport:
    """Back up and write the locally resolved changes after confirmation."""
    emit = log or (lambda _message: None)
    active = [change for change in changes if change.changed]
    if not active:
        emit("No known config changes to apply")
        return WriteReport()
    if config.get("launcher") == "steam" and steam_is_running():
        raise EWTError("Steam is running; fully exit Steam before applying Steam known configs")
    if confirm is not None and not confirm(apply_preview(config, active)):
        emit("Known config apply cancelled")
        return WriteReport(cancelled=True)
    return apply_changes(active, confirm=None, log=emit)
