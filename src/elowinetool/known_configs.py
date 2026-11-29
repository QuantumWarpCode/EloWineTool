"""Portable, path-free known launcher configs.

A known config describes *what* should be true, never where it lives. Importing
one only stores inert metadata in EloWineTool's local state. Applying it later
resolves local launcher configs, previews the diffs and writes them through the
same backup/confirm bridge used by ``ewt lutris edit``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Iterable

from . import lutris_config
from .config_bridge import WriteReport, apply_changes, preview_changes
from .store import Store
from .utils import EWTError, now_iso, read_json

FORMAT = "elowinetool-known-config"
VERSION = 1
SUPPORTED_LAUNCHERS = ("lutris",)
LUTRIS_SETTING_KEYS = ("wine_version", "dxvk", "vkd3d", "fsync", "esync", "env")
MATCH_KEYS = ("names", "slugs", "runners")
_SECRET_MARKERS = (
    "password", "secret", "api_key", "apikey", "credential",
    "authorization", "access_key", "private_key",
)
_PATH_TOKEN = re.compile(r"(?<![\w])(~?/[A-Za-z0-9_./\-]+|[A-Za-z]:\\[^\s]+)")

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
    if data.get("version") != VERSION:
        raise EWTError(f"Unsupported known config version: {data.get('version')}")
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
    unknown_match = sorted(set(match) - set(MATCH_KEYS))
    if unknown_match:
        raise EWTError(f"Unknown known config match keys: {', '.join(unknown_match)}")
    for key, values in match.items():
        if not isinstance(values, list) or not values or not all(
            isinstance(value, str) and value.strip() for value in values
        ):
            raise EWTError(f"Known config match.{key} must be a non-empty list of strings")

    settings = data.get("settings")
    if not isinstance(settings, dict) or not settings:
        raise EWTError("Known config field 'settings' must be a non-empty object")
    allowed = LUTRIS_SETTING_KEYS if launcher == "lutris" else ()
    unknown_settings = sorted(set(settings) - set(allowed))
    if unknown_settings:
        raise EWTError(f"Unsupported Lutris known config settings: {', '.join(unknown_settings)}")
    for key, value in settings.items():
        if key == "wine_version" and not isinstance(value, str):
            raise EWTError("Known config setting wine_version must be a string")
        if key in ("dxvk", "vkd3d", "fsync", "esync") and not isinstance(value, bool):
            raise EWTError(f"Known config setting {key} must be a boolean")
        if key == "env" and (
            not isinstance(value, dict)
            or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())
        ):
            raise EWTError("Known config setting env must be an object of string values")

    _reject_personal_data(data)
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
        "Local launcher configs are resolved only when the known config is applied.",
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

    from .config_bridge import backup_file

    backup = backup_file(paths.state_file)
    stored = dict(config)
    stored["imported_at"] = now_iso()
    with store.transaction():
        store.add_known_config(stored)
    emit(f"Imported known config {record_id}; state backup: {backup.name}")
    return {"imported": True, "id": record_id, "backup": str(backup)}


def resolve_targets(
    config: dict[str, Any],
    entries: Iterable[lutris_config.LutrisConfigEntry] | None = None,
) -> list[lutris_config.LutrisConfigEntry]:
    """Resolve a known config's match rules against locally discovered configs."""
    if config.get("launcher") != "lutris":
        raise EWTError(f"Applying known configs for {config.get('launcher')!r} is not supported yet")
    available = list(entries if entries is not None else lutris_config.list_configs())
    match = config.get("match", {})

    def fields(entry: lutris_config.LutrisConfigEntry, key: str) -> list[str]:
        if key == "names":
            return [entry.name]
        if key == "slugs":
            return [entry.slug]
        if key == "runners":
            return [entry.runner]
        return []

    def matches(entry: lutris_config.LutrisConfigEntry, key: str, values: list[str]) -> bool:
        allowed = {str(value).casefold() for value in values}
        return any(str(candidate).casefold() in allowed for candidate in fields(entry, key))

    return [
        entry for entry in available
        if all(matches(entry, key, values) for key, values in match.items())
    ]


def lutris_values(config: dict[str, Any]) -> dict[str, Any]:
    """Translate portable known-config settings into Lutris editor values."""
    settings = config.get("settings", {})
    values: dict[str, Any] = {key: settings[key] for key in LUTRIS_SETTING_KEYS if key in settings}
    if "env" in values:
        env = values["env"]
        values["env"] = "\n".join(f"{key}={value}" for key, value in env.items())
    return values


def already_satisfied(
    entry: lutris_config.LutrisConfigEntry, config: dict[str, Any]
) -> bool:
    """Return true when a local config already has every requested setting."""
    current = lutris_config.describe(entry)
    for key, desired in config.get("settings", {}).items():
        if key == "env":
            actual = {str(k): str(v) for k, v in (current.get("env") or {}).items()}
            wanted = {str(k): str(v) for k, v in desired.items()}
            if actual != wanted:
                return False
        elif str(current.get(key, "")) != str(desired):
            return False
    return True


def build_changes(
    config: dict[str, Any],
    entries: Iterable[lutris_config.LutrisConfigEntry] | None = None,
) -> list[Any]:
    """Build FileChange objects only for locally matched configs needing edits."""
    values = lutris_values(config)
    return [
        lutris_config.propose_change(entry, values)
        for entry in resolve_targets(config, entries)
        if not already_satisfied(entry, config)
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
    if confirm is not None and not confirm(apply_preview(config, active)):
        emit("Known config apply cancelled")
        return WriteReport(cancelled=True)
    return apply_changes(active, confirm=None, log=emit)
