"""Reusable performance presets built on existing wrapper and env fields."""

from __future__ import annotations

from typing import Any, Callable

from .config_bridge import backup_file
from .settings import Settings
from .store import Store
from .utils import EWTError, now_iso, slugify

SYNC_MODES = ("auto", "fsync", "esync", "none")
PROFILE_FIELDS = ("dxvk_hud", "mangohud", "vkbasalt", "fsr", "frame_cap", "sync_mode")


def _profiles(settings: Settings) -> dict[str, dict[str, Any]]:
    data = settings.data.setdefault("performance_profiles", {})
    if not isinstance(data, dict):
        data = {}
        settings.data["performance_profiles"] = data
    return data


def normalize_profile(values: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize one preset's fields."""
    sync = str(values.get("sync_mode") or "auto").strip().lower()
    if sync not in SYNC_MODES:
        raise EWTError(f"sync_mode must be one of: {', '.join(SYNC_MODES)}")
    cap = str(values.get("frame_cap") or "").strip()
    if cap:
        try:
            number = int(cap)
        except ValueError as exc:
            raise EWTError("frame_cap must be a whole number of frames per second") from exc
        if number <= 0:
            raise EWTError("frame_cap must be greater than zero")
    return {
        "dxvk_hud": str(values.get("dxvk_hud") or "").strip(),
        "mangohud": bool(values.get("mangohud", False)),
        "vkbasalt": bool(values.get("vkbasalt", False)),
        "fsr": bool(values.get("fsr", False)),
        "frame_cap": cap,
        "sync_mode": sync,
        "notes": str(values.get("notes") or ""),
    }


def save_profile(settings: Settings, name: str, values: dict[str, Any]) -> dict[str, Any]:
    """Create or update a named preset in settings."""
    clean = str(name).strip()
    if not clean:
        raise EWTError("Performance profile needs a name")
    profiles = _profiles(settings)
    base = slugify(clean) or "profile"
    profile_id = base
    counter = 2
    while profile_id in profiles and profiles[profile_id].get("name", "").casefold() != clean.casefold():
        profile_id = f"{base}-{counter}"
        counter += 1
    record = dict(normalize_profile(values), id=profile_id, name=clean)
    record.setdefault("created_at", now_iso())
    profiles[profile_id] = record
    settings.changed = True
    return dict(record)


def remove_profile(settings: Settings, profile_id: str) -> None:
    profiles = _profiles(settings)
    if profile_id not in profiles:
        raise EWTError(f"Unknown performance profile {profile_id!r}")
    profiles.pop(profile_id)
    settings.changed = True


def profile_env(profile: dict[str, Any]) -> dict[str, str]:
    """Environment variables contributed by a preset."""
    env: dict[str, str] = {}
    if profile.get("dxvk_hud"):
        env["DXVK_HUD"] = str(profile["dxvk_hud"])
    if profile.get("vkbasalt"):
        env["ENABLE_VKBASALT"] = "1"
    if profile.get("fsr"):
        env["WINE_FULLSCREEN_FSR"] = "1"
    if profile.get("frame_cap"):
        env["DXVK_FRAME_RATE"] = str(profile["frame_cap"])
    sync = profile.get("sync_mode", "auto")
    if sync == "fsync":
        env["WINEFSYNC"] = "1"
        env["WINEESYNC"] = "0"
    elif sync == "esync":
        env["WINEESYNC"] = "1"
        env["WINEFSYNC"] = "0"
    elif sync == "none":
        env["WINEFSYNC"] = "0"
        env["WINEESYNC"] = "0"
    return env


def preference_changes(profile: dict[str, Any]) -> dict[str, Any]:
    """Global preference patch for a preset."""
    return {
        "dxvk_hud": str(profile.get("dxvk_hud") or ""),
        "vkbasalt": bool(profile.get("vkbasalt", False)),
        "mangohud_env": bool(profile.get("mangohud", False)),
        "env": profile_env(profile),
    }


def describe_apply(
    profile: dict[str, Any],
    target: str,
    game: dict[str, Any] | None = None,
    prefix: dict[str, Any] | None = None,
) -> str:
    """Preview a preset application without changing anything."""
    lines = [f"Apply performance profile {profile['name']} to {target}:"]
    lines.extend(f"  {key}: {value}" for key, value in profile.items()
                 if key in PROFILE_FIELDS)
    for key, value in profile_env(profile).items():
        lines.append(f"  env {key}={value}")
    if game is not None:
        lines.append("  Existing game env keys are preserved unless the preset sets them.")
    if prefix is not None:
        lines.append(f"  Prefix sync (fsync): {profile.get('sync_mode', 'auto')}")
    return "\n".join(lines)


def apply_profile(
    settings: Settings,
    profile_id: str,
    store: Store | None = None,
    game_id: str | None = None,
    prefix_id: str | None = None,
    confirm: Callable[[str], bool] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Apply a preset globally, to one game, or to one prefix."""
    emit = log or (lambda _message: None)
    profile = _profiles(settings).get(profile_id)
    if not profile:
        raise EWTError(f"Unknown performance profile {profile_id!r}")
    if game_id and prefix_id:
        raise EWTError("Apply a profile to a game or a prefix, not both")
    game = store.get_game(game_id) if store and game_id else None
    prefix = store.get_prefix(prefix_id) if store and prefix_id else None
    if game_id and not game:
        raise EWTError(f"Unknown game {game_id!r}")
    if prefix_id and not prefix:
        raise EWTError(f"Unknown prefix {prefix_id!r}")
    target = (game or {}).get("name") or (prefix or {}).get("name") or "global preferences"
    preview = describe_apply(profile, str(target), game, prefix)
    if confirm is not None and not confirm(preview):
        emit("Performance profile application cancelled")
        return {}

    if game is not None:
        backup = backup_file(store.paths.state_file)  # type: ignore[union-attr]
        env = dict(game.get("env") or {})
        env.update(profile_env(profile))
        wrappers = dict(game.get("wrappers") or {})
        wrappers["mangohud"] = bool(profile.get("mangohud", False))
        store.update_game(game_id, {"env": env, "wrappers": wrappers})  # type: ignore[union-attr]
        emit(f"Applied {profile['name']} to {game['name']}; backup: {backup.name}")
        return {"profile": profile_id, "game": game_id, "env": env, "wrappers": wrappers}

    if prefix is not None:
        backup = backup_file(store.paths.state_file)  # type: ignore[union-attr]
        config = dict(prefix.get("config") or {})
        config["fsync"] = profile.get("sync_mode", "auto")
        store.update_prefix(prefix_id, {"config": config})  # type: ignore[union-attr]
        emit(f"Applied {profile['name']} to {prefix['name']}; backup: {backup.name}")
        return {"profile": profile_id, "prefix": prefix_id, "config": config}

    backup = backup_file(settings.paths.settings_file)
    changes = preference_changes(profile)
    env = dict(settings.get("preferences.env", {}) or {})
    env.update(changes["env"])
    changes["env"] = env
    for key, value in changes.items():
        settings.set(f"preferences.{key}", value)
    settings.save()
    emit(f"Applied {profile['name']} globally; backup: {backup.name}")
    return {"profile": profile_id, "preferences": changes}
