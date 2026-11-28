"""Portable JSON configuration profiles with personal data removed.

Exports never go into the repository. Imports are additive and backed up, and
both directions require an explicit confirmation before touching disk.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Callable, Iterable

from .config_bridge import backup_file
from .settings import Settings
from .store import Store
from .utils import EWTError, atomic_write_text, now_iso, read_json

FORMAT = "elowinetool-config"
VERSION = 1
_SECRET_MARKERS = (
    "password", "secret", "api_key", "apikey", "credential",
    "authorization", "access_key", "private_key",
)
_PATH_TOKEN = re.compile(r"(?<![\w])(~?/[A-Za-z0-9_./\-]+|[A-Za-z]:\\/[^\s]+|[A-Za-z]:\\[^\s]+)")


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _scrub_text(text: str, replacements: Iterable[tuple[str, str]]) -> str:
    for raw, placeholder in replacements:
        if raw:
            text = text.replace(raw, placeholder)

    def replace(match: re.Match[str]) -> str:
        value = match.group(0)
        name = Path(value.replace("\\", "/")).name
        return f"<PATH>/{name}" if name else "<PATH>"

    return _PATH_TOKEN.sub(replace, text)


def sanitize(value: Any, replacements: Iterable[tuple[str, str]] = ()) -> Any:
    """Recursively remove personal paths and credential-like fields."""
    if isinstance(value, dict):
        return {
            str(key): sanitize(item, replacements)
            for key, item in value.items()
            if not any(marker in str(key).casefold() for marker in _SECRET_MARKERS)
        }
    if isinstance(value, (list, tuple)):
        return [sanitize(item, replacements) for item in value]
    if isinstance(value, str):
        return _scrub_text(value, replacements)
    return value


def create_profile(store: Store, settings: Settings) -> dict[str, Any]:
    """Build a shareable snapshot of games, prefixes and preferences."""
    replacements = (
        (str(Path.home()), "<HOME>"),
        (str(settings.get("prefixes_dir") or ""), "<PREFIX_DIR>"),
        (str(settings.get("fixes_dir") or ""), "<FIXES_DIR>"),
    )
    profile: dict[str, Any] = {
        "format": FORMAT,
        "version": VERSION,
        "exported_at": now_iso(),
        "games": [sanitize(dict(item), replacements) for item in store.games().values()],
        "prefixes": [sanitize(dict(item), replacements) for item in store.prefixes().values()],
        "verb_sets": [sanitize(dict(item), replacements) for item in store.verb_sets().values()],
        "templates": [sanitize(dict(item), replacements) for item in store.templates().values()],
        "preferences": sanitize(dict(settings.get("preferences", {})), replacements),
    }
    return profile


def profile_preview(profile: dict[str, Any]) -> str:
    """Summarize a profile without changing anything."""
    return "\n".join([
        f"Config profile {profile.get('format', '?')} v{profile.get('version', '?')}",
        f"  games: {len(profile.get('games', []))}",
        f"  prefixes: {len(profile.get('prefixes', []))}",
        f"  verb sets: {len(profile.get('verb_sets', []))}",
        f"  templates: {len(profile.get('templates', []))}",
    ])


def _assert_export_target(target: Path, source_prefix: Path | None = None) -> None:
    root = _repo_root().resolve()
    resolved = target.resolve()
    if resolved == root or root in resolved.parents:
        raise EWTError("Refusing to write a config profile inside the repository")
    if source_prefix:
        prefix_root = source_prefix.resolve()
        if prefix_root == resolved or prefix_root in resolved.parents:
            raise EWTError("Refusing to write a config profile inside a prefix directory")
    if not resolved.parent.is_dir():
        raise EWTError(f"Export directory does not exist: {resolved.parent}")


def export_profile(
    profile: dict[str, Any],
    target: Path,
    confirm: Callable[[str], bool] | None = None,
    log: Callable[[str], None] | None = None,
    source_prefix: Path | None = None,
) -> Path:
    """Write a profile to a user-chosen location after confirmation."""
    emit = log or (lambda _message: None)
    _assert_export_target(target, source_prefix)
    resolved = target.resolve()
    preview = profile_preview(profile) + f"\nWrite to: {resolved}"
    if confirm is not None and not confirm(preview):
        emit("Profile export cancelled")
        return resolved
    if resolved.exists():
        backup = backup_file(resolved)
        emit(f"Existing profile backed up: {backup.name}")
    atomic_write_text(resolved, json.dumps(profile, indent=2, sort_keys=True) + "\n")
    emit(f"Exported config profile to {resolved}")
    return resolved


def read_profile(path: Path) -> dict[str, Any]:
    """Load and validate a profile file."""
    data = read_json(path, None, strict=True)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise EWTError(f"Not an EloWineTool config profile: {path}")
    if data.get("version") != VERSION:
        raise EWTError(f"Unsupported config profile version: {data.get('version')}")
    for key in ("games", "prefixes", "verb_sets", "templates"):
        if not isinstance(data.get(key, []), list):
            raise EWTError(f"Profile field {key!r} must be a list")
    return data


def import_preview(profile: dict[str, Any], store: Store) -> str:
    """Describe an additive import, including id collisions."""
    lines = [profile_preview(profile), "New records:"]
    for label, collection, existing in (
        ("games", profile.get("games", []), store.games()),
        ("prefixes", profile.get("prefixes", []), store.prefixes()),
        ("verb sets", profile.get("verb_sets", []), store.verb_sets()),
        ("templates", profile.get("templates", []), store.templates()),
    ):
        fresh = [item for item in collection
                 if str(item.get("id") or "") not in existing]
        renamed = len(collection) - len(fresh)
        lines.append(f"  {label}: {len(fresh)} added" + (f", {renamed} renamed" if renamed else ""))
    lines.append("Existing records are never overwritten; preferences are not changed.")
    return "\n".join(lines)


def import_profile(
    profile: dict[str, Any],
    store: Store,
    paths: Any,
    confirm: Callable[[str], bool] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Add profile records to the library after an explicit confirmation."""
    emit = log or (lambda _message: None)
    preview = import_preview(profile, store)
    if confirm is not None and not confirm(preview):
        emit("Profile import cancelled")
        return {}
    backup = backup_file(paths.state_file)
    added = {"games": 0, "prefixes": 0, "verb_sets": 0, "templates": 0}
    with store.transaction():
        for item in profile.get("prefixes", []):
            if isinstance(item, dict) and item.get("name"):
                store.add_prefix(dict(item))
                added["prefixes"] += 1
        for item in profile.get("games", []):
            if isinstance(item, dict) and item.get("name"):
                store.add_game(dict(item))
                added["games"] += 1
        for item in profile.get("verb_sets", []):
            if isinstance(item, dict) and item.get("name"):
                store.add_verb_set(dict(item))
                added["verb_sets"] += 1
        for item in profile.get("templates", []):
            if isinstance(item, dict) and item.get("name"):
                store.add_template(dict(item))
                added["templates"] += 1
    emit(f"Imported config profile; library backup: {backup.name}")
    return added
