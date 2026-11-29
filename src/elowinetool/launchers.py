"""Detect installed apps from launchers without using the launchers as runners."""

from __future__ import annotations

import json
import re
import shlex
import shutil
import sqlite3
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

from .games import make_game
from .models import PREFIX_TYPES, PROTON_TYPES, WINE_TYPES
from .store import Store
from .utils import EWTError, expand, run_command, slugify

LAUNCHERS = ("bottles", "heroic", "itch", "lutris")
# Storefront clients that are detected for metadata only. They are never
# registered as runners, never imported as games, and never launched from
# EloWineTool; Lutris-owned copies stay on the existing Lutris handoff path.
METADATA_LAUNCHERS = (
    ("gog-galaxy", "GOG Galaxy", "Storefront (metadata only)", ("gog-galaxy", "galaxyclient")),
    ("epic-games", "Epic Games Launcher", "Storefront (metadata only)", ("epicgameslauncher", "epic-games-launcher")),
    ("ea-app", "EA App", "Storefront (metadata only)", ("ea-app", "eadesktop")),
    ("ubisoft-connect", "Ubisoft Connect", "Storefront (metadata only)", ("ubisoft-connect", "uplay")),
)
_LUTRIS_CACHE: dict[str, tuple[tuple[Any, ...], list[dict[str, Any]]]] = {}


@dataclass
class LauncherInstallation:
    """An installed launcher app or game client, for inventory/launching only."""

    id: str
    name: str
    kind: str
    source: str
    command: list[str]
    path: Path | None = None
    version: str = ""
    details: str = ""
    metadata_only: bool = False

    @property
    def command_text(self) -> str:
        if self.metadata_only:
            return "Metadata only (not launchable)"
        return shlex.join(self.command)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["command"] = list(self.command)
        data["command_text"] = self.command_text
        if self.path is not None:
            data["path"] = str(self.path)
        return data


# (id, display name, kind, candidate commands)
LAUNCHER_APPS = (
    ("steam", "Steam", "Game client", ("steam",)),
    ("lutris", "Lutris", "Game launcher", ("lutris",)),
    ("bottles", "Bottles", "Wine manager", ("bottles", "bottles-cli")),
    ("heroic", "Heroic Games Launcher", "Game launcher", ("heroic",)),
    ("itch", "itch", "Game launcher", ("itch",)),
    ("minecraft-launcher", "Minecraft Launcher", "Java launcher", ("minecraft-launcher", "minecraft")),
    ("bedrock-on-linux", "BedrockOnLinux", "Bedrock launcher", ("bedrock-on-linux",)),
)

# Lutris entries that are launchers/storefronts rather than games.
LUTRIS_CLIENTS = (
    ("ea-app", "EA App", ("ea app", "ea-app", "electronic arts")),
    ("battle-net", "Battle.net", ("battle.net", "battlenet")),
    ("epic-games-store", "Epic Games Store", ("epic games", "epicgames", "legendary")),
    ("gog-galaxy", "GOG Galaxy", ("gog galaxy", "gog-galaxy")),
    ("ubisoft-connect", "Ubisoft Connect", ("ubisoft connect", "uplay")),
    ("origin", "Origin", ("origin",)),
    ("rockstar-games-launcher", "Rockstar Games Launcher", ("rockstar games launcher", "rockstar")),
    ("riot-client", "Riot Client", ("riot client", "riot-client")),
)

# Native metadata IDs mapped to the equivalent Lutris client entry, so a
# storefront detected both ways is reported once through its Lutris handoff.
_LUTRIS_CLIENT_FOR_METADATA = {
    "gog-galaxy": "gog-galaxy",
    "epic-games": "epic-games-store",
    "ea-app": "ea-app",
    "ubisoft-connect": "ubisoft-connect",
}

LUTRIS_RUNNER_TYPES = {
    "libretro": "retroarch",
    "dolphin": "dolphin",
    "ppsspp": "ppsspp",
    "scummvm": "scummvm",
    "dosbox": "dosbox",
}


def clear_launcher_caches() -> None:
    """Forget cached launcher inventories (mainly for tests and refreshes)."""
    _LUTRIS_CACHE.clear()


def detect_launchers(tools: dict[str, str] | None = None) -> list[LauncherInstallation]:
    """Return installed launcher apps and launcher-style clients.

    These are inventory entries only. They are not registered as EloWineTool
    runners; Lutris clients are launched through Lutris so its Wine/Proton
    configuration is preserved. Individual Lutris games are not listed here:
    they belong in the Games library through ``import_launchers()``.
    """
    entries: list[LauncherInstallation] = []
    seen: set[str] = set()

    def find_tool(name: str) -> Path | None:
        raw = (tools or {}).get(name)
        if raw:
            return Path(raw).expanduser().resolve()
        found = shutil.which(name)
        return Path(found).resolve() if found else None

    def add(entry: LauncherInstallation) -> None:
        if entry.id in seen or (not entry.command and not entry.metadata_only):
            return
        seen.add(entry.id)
        entries.append(entry)

    for launcher_id, display, kind, candidates in LAUNCHER_APPS:
        for candidate in candidates:
            path = find_tool(candidate)
            if not path:
                continue
            add(LauncherInstallation(
                id=launcher_id,
                name=display,
                kind=kind,
                source="command",
                command=[str(path)],
                path=path,
                version=_launcher_version(launcher_id, path),
                details=f"Detected from {candidate} on PATH.",
            ))
            break

    lutris = find_tool("lutris")
    if lutris:
        for entry in _lutris_client_entries(lutris):
            add(entry)

    for launcher_id, display, kind, candidates in METADATA_LAUNCHERS:
        lutris_id = _LUTRIS_CLIENT_FOR_METADATA[launcher_id]
        if f"lutris-{lutris_id}" in seen:
            continue
        for candidate in candidates:
            path = find_tool(candidate)
            if not path:
                continue
            add(LauncherInstallation(
                id=f"storefront-{launcher_id}",
                name=display,
                kind=kind,
                source="metadata",
                command=[],
                path=path,
                details=(
                    f"Detected from {candidate} on PATH. Metadata only: this client "
                    "is not a runner and cannot be launched by EloWineTool. "
                    "Configure games in the storefront itself."
                ),
                metadata_only=True,
            ))
            break
    return sorted(entries, key=lambda entry: (entry.kind.lower(), entry.name.lower()))


def launch_launcher(launcher: LauncherInstallation, dry_run: bool = False) -> subprocess.Popen[bytes] | None:
    """Start a detected launcher without blocking the caller."""
    if launcher.metadata_only:
        raise EWTError(f"{launcher.name} is metadata-only and cannot be launched")
    if not launcher.command:
        raise EWTError(f"Launcher {launcher.name} has no launch command")
    if dry_run:
        return None
    return subprocess.Popen(
        launcher.command,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )


def _launcher_version(launcher_id: str, path: Path) -> str:
    if launcher_id == "bedrock-on-linux":
        match = re.search(r"BedrockOnLinux-(\d+(?:\.\d+){1,3})", path.name)
        return match.group(1) if match else ""
    return ""


def _match_lutris_client(name: str, slug: str) -> tuple[str, str] | None:
    """Match launcher/storefront clients by name, not by a shared game slug.

    Some EA App games are installed with ``slug=ea-app`` in Lutris; treating
    the slug as a client match would hide those games from the inventory and
    from game import.
    """
    name_text = str(name or "").lower()
    for client_id, display, tokens in LUTRIS_CLIENTS:
        if any(token in name_text for token in tokens):
            return client_id, display
    if not name_text:
        slug_text = str(slug or "").lower()
        for client_id, display, tokens in LUTRIS_CLIENTS:
            if any(token in slug_text for token in tokens):
                return client_id, display
    return None


def _lutris_client_version(directory: Path | None) -> str:
    if not directory or not directory.is_dir():
        return ""
    shortcuts = directory / "drive_c/proton_shortcuts"
    if shortcuts.is_dir():
        for desktop in sorted(shortcuts.glob("*.desktop")):
            try:
                text = desktop.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            match = re.search(r"^Path=.*?/(\d+(?:\.\d+){2,})(?:/|$)", text, re.MULTILINE)
            if match:
                return match.group(1)
    return ""


def _lutris_records() -> list[dict[str, Any]]:
    """Combine Lutris database rows with their YAML configs.

    The database has the authoritative game names and IDs, while the YAML
    files carry the executable, arguments and Wine prefix. Several games can
    share the same Lutris slug, so config files are matched by their filename
    prefix before falling back to the slug. Results are cached until the
    database or config directory changes because inventory and import both
    call this function in one command.
    """
    data_root = Path.home() / ".local/share/lutris"
    database = data_root / "pga.db"
    configs_dir = data_root / "games"
    config_signature = tuple(
        (str(config_file), config_file.stat().st_mtime_ns, config_file.stat().st_size)
        for config_file in sorted(configs_dir.glob("*.yml"))
    ) if configs_dir.is_dir() else ()
    signature = (
        str(data_root),
        database.stat().st_mtime_ns if database.is_file() else -1,
        config_signature,
    )
    cached = _LUTRIS_CACHE.get(str(data_root))
    if cached is not None and cached[0] == signature:
        return [dict(record) for record in cached[1]]

    db_records: list[dict[str, Any]] = []
    if database.is_file():
        connection = None
        try:
            connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True, timeout=5)
            cursor = connection.execute(
                "SELECT id, name, slug, runner, executable, directory, configpath, service_id "
                "FROM games WHERE installed = 1"
            )
            for game_id, name, slug, runner, executable, directory, configpath, service_id in cursor:
                db_records.append({
                    "id": game_id,
                    "name": str(name or ""),
                    "slug": str(slug or ""),
                    "runner": str(runner or ""),
                    "executable": executable,
                    "directory": str(directory) if directory else None,
                    "configpath": str(configpath) if configpath else None,
                    "service_id": service_id,
                    "wine": {},
                })
        except sqlite3.Error:
            db_records = []
        finally:
            if connection is not None:
                connection.close()

    configs: list[dict[str, Any]] = []
    if configs_dir.is_dir():
        for config_file in sorted(configs_dir.glob("*.yml")):
            config = _read_yaml(config_file)
            game_config = config.get("game") if isinstance(config.get("game"), dict) else {}
            wine_config = config.get("wine") if isinstance(config.get("wine"), dict) else {}
            configs.append({
                "file": config_file,
                "name": str(
                    config.get("name") or game_config.get("name") or config_file.stem
                ),
                "slug": str(config.get("game_slug") or config_file.stem),
                "config_slug": str(config.get("slug") or config_file.stem),
                "exe": game_config.get("exe"),
                "args": game_config.get("args", ""),
                "prefix": game_config.get("prefix"),
                "working_dir": game_config.get("working_dir"),
                "runner": config.get("runner") or game_config.get("runner"),
                "wine": wine_config,
            })

    used: set[Path] = set()
    records: list[dict[str, Any]] = []
    for record in db_records:
        match = _match_lutris_config(record, configs, used)
        merged = dict(record)
        if match:
            used.add(match["file"])
            merged.update({
                "exe": match["exe"] or record.get("executable"),
                "executable": match["exe"] or record.get("executable"),
                "args": match["args"],
                "prefix": match["prefix"],
                "directory": match["working_dir"] or record.get("directory"),
                "wine": match["wine"] or record.get("wine", {}),
                "runner": record.get("runner") or match["runner"],
                "config_slug": match["config_slug"],
                "config_file": match["file"],
            })
        records.append(merged)

    for config in configs:
        if config["file"] in used:
            continue
        records.append({
            "id": None,
            "name": config["name"],
            "slug": config["slug"],
            "runner": config["runner"],
            "exe": config["exe"],
            "executable": config["exe"],
            "args": config["args"],
            "prefix": config["prefix"],
            "directory": config["working_dir"] or config["prefix"],
            "configpath": str(config["file"]),
            "service_id": None,
            "wine": config["wine"],
            "config_slug": config["config_slug"],
            "config_file": config["file"],
        })
    _LUTRIS_CACHE[str(data_root)] = (signature, records)
    return [dict(record) for record in records]


def _config_stem(value: Any) -> str:
    """Normalize a Lutris configpath, which is usually a bare file stem."""
    name = Path(str(value or "")).name
    if name.lower().endswith((".yml", ".yaml")):
        name = name.rsplit(".", 1)[0]
    return slugify(name)


def _match_lutris_config(
    record: dict[str, Any],
    configs: list[dict[str, Any]],
    used: set[Path],
) -> dict[str, Any] | None:
    name_key = slugify(str(record.get("name") or ""))
    db_slug = slugify(str(record.get("slug") or ""))
    configpath = _config_stem(record.get("configpath"))
    best: dict[str, Any] | None = None
    best_score = 0
    for config in configs:
        if config["file"] in used:
            continue
        stem = slugify(config["file"].stem)
        score = 0
        if configpath and configpath == stem:
            score = 120
        elif name_key and len(name_key) > 3 and (
            stem == name_key
            or stem.startswith(f"{name_key}-")
            or name_key.startswith(f"{stem}-")
        ):
            score = 100
        elif db_slug and slugify(config["slug"]) == db_slug:
            score = 50
        elif db_slug and slugify(config["config_slug"]) == db_slug:
            score = 45
        elif config["name"] == record.get("name"):
            score = 30
        if score > best_score:
            best, best_score = config, score
    return best


def _resolve_lutris_target(record: dict[str, Any]) -> Path | None:
    raw_exe = record.get("exe") or record.get("executable")
    if not raw_exe:
        return None
    prefix_raw = record.get("prefix") or record.get("directory")
    if prefix_raw:
        prefix = expand(str(prefix_raw))
        candidate = _windows_path(prefix, str(raw_exe))
        if candidate and candidate.exists():
            return candidate
    target = expand(str(raw_exe))
    return target if target.exists() else None


def _lutris_client_entries(lutris: Path) -> list[LauncherInstallation]:
    entries: list[LauncherInstallation] = []
    seen: set[str] = set()
    for record in _lutris_records():
        match = _match_lutris_client(str(record.get("name") or ""), str(record.get("slug") or ""))
        if not match:
            continue
        client_id, display = match
        if client_id in seen:
            continue
        seen.add(client_id)
        prefix_raw = record.get("prefix") or record.get("directory")
        path = expand(str(prefix_raw)) if prefix_raw else (
            Path(str(record["config_file"])) if record.get("config_file") else None
        )
        game_id = record.get("id")
        uri = f"lutris:rungameid/{game_id}" if game_id else f"lutris:rungame/{record.get('slug')}"
        entries.append(LauncherInstallation(
            id=f"lutris-{client_id}",
            name=display,
            kind="Game client",
            source="lutris",
            command=[str(lutris), uri],
            path=path,
            version=_lutris_client_version(path),
            details=f"Installed through Lutris ({record.get('runner') or 'wine'}) at {path}.",
        ))
    return entries


def import_launchers(
    store: Store,
    runners: list[Any],
    launchers: Iterable[str] | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, int]:
    """Import apps detected in third-party launchers.

    The launchers themselves are deliberately not registered as runners; each
    detected app is mapped to its underlying Wine/Proton/native/emulator runner.
    """
    emit = log or (lambda message: None)
    clear_launcher_caches()
    wanted = [name.lower() for name in (launchers or LAUNCHERS)]
    importers = {
        "bottles": _import_bottles,
        "heroic": _import_heroic,
        "itch": _import_itch,
        "lutris": _import_lutris,
    }
    counts: dict[str, int] = {}
    for name in wanted:
        if name not in importers:
            raise EWTError(f"Unknown launcher {name!r} (choose from: {', '.join(LAUNCHERS)})")
        try:
            counts[name] = importers[name](store, runners)
        except Exception as exc:  # noqa: BLE001 - one broken launcher must not block the others
            emit(f"WARNING: {name} import failed: {exc}")
            counts[name] = 0
    return counts


# -- shared helpers ---------------------------------------------------------
def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _read_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml  # system PyYAML; available on this machine
    except ImportError:
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - malformed launcher config is simply skipped
        return {}
    return data if isinstance(data, dict) else {}


def _enabled(runner: Any) -> bool:
    return bool(getattr(runner, "enabled", True))


def _choose_runner(
    runners: list[Any],
    hints: Iterable[str] = (),
    types: Iterable[str] = (),
) -> str | None:
    for hint in hints:
        wanted = slugify(str(hint))
        for runner in runners:
            if _enabled(runner) and runner.id == wanted:
                return runner.id
    for runner in runners:
        if _enabled(runner) and runner.type in set(types):
            return runner.id
    return None


def _native_runner(runners: list[Any]) -> str | None:
    return _choose_runner(runners, types=("native",))


def _windows_runner(runners: list[Any], *hints: str) -> str | None:
    return _choose_runner(runners, hints, WINE_TYPES) or _choose_runner(runners, types=PROTON_TYPES)


def _lutris_wine_runner(runners: list[Any]) -> str | None:
    """Prefer an installed Lutris Wine build for Lutris-managed Windows games."""
    for runner in runners:
        if _enabled(runner) and (
            getattr(runner, "type", "") == "lutris-wine"
            or str(getattr(runner, "id", "")).startswith("lutris-wine")
        ):
            return runner.id
    return None


def _handoff_runner(
    runners: list[Any], runner_slug: str, wine_config: dict[str, Any], target: Path | None
) -> str | None:
    """Runner metadata for games handed back to Lutris.

    The launch command still goes through Lutris, but the recorded runner should
    describe the game (e.g. Lutris Wine for a Windows executable) instead of
    always falling back to the native sentinel.
    """
    if runner_slug == "steam":
        return _choose_runner(runners, types=("steam",)) or _native_runner(runners)
    if runner_slug in LUTRIS_RUNNER_TYPES:
        return (
            _choose_runner(runners, hints=(f"{LUTRIS_RUNNER_TYPES[runner_slug]}-system",))
            or _native_runner(runners)
        )
    if (
        runner_slug == "wine"
        or (target is not None and target.suffix.lower() == ".exe")
    ):
        return (
            _lutris_wine_runner(runners)
            or _windows_runner(runners, wine_config.get("version", ""))
            or _native_runner(runners)
        )
    return _native_runner(runners)


def _windows_path(prefix: Path, raw: str | None) -> Path | None:
    if not raw:
        return None
    value = str(raw).strip().strip('"')
    if value.startswith(("/", "~")):
        return expand(value)
    normalized = value.replace("\\", "/").lstrip("/")
    # Lutris configs normally store Windows paths with an explicit drive_c
    # component; do not prepend a second one.
    if normalized.lower().startswith("drive_c/"):
        return prefix / normalized
    parts = normalized.split(":", 1)
    if len(parts) == 2 and len(parts[0]) == 1 and parts[0].isalpha():
        return prefix / "drive_c" / parts[1].lstrip("/")
    return prefix / "drive_c" / normalized


def _link_prefix(
    store: Store,
    game_id: str,
    name: str,
    path: Path | None,
    runner_id: str | None,
) -> None:
    """Create/reuse a prefix record only after its game was imported."""
    prefix_id = _prefix_id(store, name, path, runner_id)
    if prefix_id:
        store.update_game(game_id, {"prefix_id": prefix_id})


def _prefix_id(store: Store, name: str, path: Path | None, runner_id: str | None) -> str | None:
    if not path or not path.exists() or not runner_id:
        return None
    wanted = str(path.resolve())
    for prefix in store.prefixes().values():
        if expand(prefix["path"]).resolve() == Path(wanted):
            return prefix["id"]
    prefix_name = f"{name} prefix"
    prefix = {
        "id": store.unique_id(slugify(prefix_name), store.prefixes()),
        "name": prefix_name,
        "path": wanted,
        "arch": "win64",
        "runner_id": runner_id,
        "notes": "Imported from a third-party launcher",
    }
    return store.add_prefix(prefix)


def _game_source_ref(game: dict[str, Any]) -> str | None:
    stored = game.get("source_ref")
    if stored:
        return str(stored)
    command = game.get("launch_command")
    if isinstance(command, (list, tuple)) and len(command) >= 2:
        uri = str(command[1])
        if uri.startswith("lutris:"):
            return uri
    return None


def _duplicate(
    store: Store,
    source: str,
    path: Path | None,
    appid: str | None,
    source_ref: str | None = None,
) -> bool:
    target = str(path.resolve()) if path else None
    for game in store.games().values():
        if game.get("source") != source:
            continue
        if source_ref:
            existing_ref = _game_source_ref(game)
            if existing_ref:
                if existing_ref == source_ref:
                    return True
                # Other Lutris handoff games can share one launcher executable.
                continue
        if appid and str(game.get("steam_appid") or "") == appid:
            return True
        if target and any(str(game.get(key) or "") == target for key in ("exe", "rom", "apk")):
            return True
    return False


def _add_game(
    store: Store,
    name: str,
    source: str,
    runner_id: str | None,
    *,
    exe: Path | None = None,
    rom: Path | None = None,
    appid: str | None = None,
    args: str = "",
    workdir: Path | None = None,
    prefix_id: str | None = None,
    notes: str = "",
    launch_command: list[str] | None = None,
    source_ref: str | None = None,
) -> str | None:
    if not runner_id or _duplicate(store, source, exe or rom, appid, source_ref):
        return None
    game = make_game(
        name,
        runner_id=runner_id,
        exe=str(exe) if exe else None,
        rom=str(rom) if rom else None,
        steam_appid=appid,
        args=args,
        workdir=str(workdir) if workdir else "",
        prefix_id=prefix_id,
        source=source,
        notes=notes or f"Imported from {source}",
        launch_command=launch_command,
        source_ref=source_ref,
    )
    return store.add_game(game)


# -- Bottles ----------------------------------------------------------------
def _import_bottles(store: Store, runners: list[Any]) -> int:
    root = Path.home() / ".local/share/bottles/bottles"
    if not root.is_dir():
        return 0
    count = 0
    for config_file in sorted(root.glob("*/bottle.yml")):
        config = _read_yaml(config_file)
        name = str(config.get("Name") or config_file.parent.name)
        runner_id = _windows_runner(runners, config.get("Runner", ""))
        custom_path = config.get("WorkingDir") if config.get("Custom_Path") else None
        prefix_path = expand(custom_path) if custom_path else config_file.parent

        programs: list[dict[str, Any]] = []
        for field in ("Programs", "External_Programs"):
            group = config.get(field)
            if isinstance(group, dict):
                programs.extend(item for item in group.values() if isinstance(item, dict))
        try:
            proc = run_command(["bottles-cli", "-j", "programs", "-b", name], capture=True, timeout=15)
            data = json.loads(proc.stdout or "[]")
            if isinstance(data, list):
                programs.extend(item for item in data if isinstance(item, dict))
            elif isinstance(data, dict):
                programs.extend(item for item in data.values() if isinstance(item, dict))
        except (EWTError, ValueError):
            pass

        for program in programs:
            program_name = str(program.get("name") or program.get("executable") or "")
            raw_path = program.get("path") or program.get("executable")
            exe = _windows_path(prefix_path, raw_path)
            if not program_name or not exe or not exe.exists():
                continue
            folder = _windows_path(prefix_path, program.get("folder"))
            game_id = _add_game(
                store, program_name, "bottles", runner_id, exe=exe,
                args=str(program.get("arguments") or ""),
                workdir=folder or exe.parent,
            )
            if game_id:
                _link_prefix(store, game_id, name, prefix_path, runner_id)
                count += 1
    return count


# -- Heroic -----------------------------------------------------------------
def _import_heroic(store: Store, runners: list[Any]) -> int:
    config_root = Path.home() / ".config/heroic"
    if not config_root.is_dir():
        return 0
    global_config = _read_json(config_root / "config.json") or {}
    defaults = global_config.get("defaultSettings") or {}
    default_install = expand(defaults.get("defaultInstallPath") or Path.home() / "Games/Heroic")
    default_prefix_raw = defaults.get("winePrefix")
    default_prefix = expand(default_prefix_raw) if default_prefix_raw else None

    entries: dict[str, dict[str, Any]] = {}
    catalogs = [
        config_root / "sideload_apps/library.json",
        config_root / "store_cache/legendary_library.json",
        config_root / "store_cache/gog_library.json",
        config_root / "store_cache/nile_library.json",
        config_root / "store_cache/legendary_install_info.json",
        config_root / "store_cache/gog_install_info.json",
        config_root / "store_cache/nile_install_info.json",
    ]
    for catalog in catalogs:
        data = _read_json(catalog)
        values = data.values() if isinstance(data, dict) else (data or [])
        for item in values:
            if not isinstance(item, dict):
                continue
            key = str(item.get("app_name") or item.get("appName") or item.get("title") or "")
            if key:
                entries.setdefault(key, {}).update(item)

    count = 0
    for app_name, item in entries.items():
        install = item.get("install") if isinstance(item.get("install"), dict) else {}
        title = str(item.get("title") or item.get("name") or app_name)
        folder_name = str(install.get("folder_name") or item.get("folder_name") or app_name)
        installed_path = install.get("install_path")
        game_dir = expand(installed_path) if installed_path else default_install / folder_name
        executable = install.get("executable")
        exe = game_dir / executable if executable else game_dir
        if not exe.exists():
            continue

        game_config = _read_json(config_root / "GamesConfig" / f"{app_name}.json") or {}
        wine = game_config.get("wineVersion") or defaults.get("wineVersion") or {}
        wine_name = wine.get("name") or wine.get("bin") or ""
        wine_type = str(wine.get("type") or "").lower()
        platform = str(install.get("platform") or game_config.get("platform") or "")
        is_windows = platform.lower() == "windows" or exe.suffix.lower() == ".exe"

        if is_windows:
            if wine_type in {"proton", "umu"}:
                runner_id = _choose_runner(runners, types=PROTON_TYPES)
            else:
                runner_id = _windows_runner(runners, wine_name)
            prefix_raw = game_config.get("winePrefix") or default_prefix
            prefix_path = expand(prefix_raw) if prefix_raw else None
            notes = f"Heroic app {app_name} (Windows)"
        else:
            runner_id = _native_runner(runners)
            prefix_path = None
            notes = f"Heroic app {app_name} (Linux)"

        game_id = _add_game(
            store, title, "heroic", runner_id, exe=exe,
            workdir=game_dir, notes=notes,
        )
        if game_id:
            _link_prefix(store, game_id, title, prefix_path, runner_id)
            count += 1
    return count


# -- itch -------------------------------------------------------------------
def _import_itch(store: Store, runners: list[Any]) -> int:
    database = Path.home() / ".config/itch/db/butler.db"
    if not database.is_file():
        return 0
    uri = f"file:{database}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        rows = connection.execute(
            "SELECT g.title, c.install_folder_name, c.custom_install_folder, "
            "c.verdict, l.path FROM caves c "
            "JOIN games g ON g.id = c.game_id "
            "LEFT JOIN install_locations l ON l.id = c.install_location_id"
        ).fetchall()
    finally:
        connection.close()

    count = 0
    for title, folder_name, custom_folder, verdict_json, location in rows:
        game_dir = expand(custom_folder) if custom_folder else None
        if not game_dir and location and folder_name:
            game_dir = expand(location) / folder_name
        try:
            verdict = json.loads(verdict_json or "{}")
        except ValueError:
            verdict = {}
        base_path = expand(verdict.get("basePath")) if verdict.get("basePath") else game_dir
        candidates = verdict.get("candidates") or []
        linux_candidates = [c for c in candidates if "linux" in str(c.get("flavor", "")).lower()]
        windows_candidates = [c for c in candidates if "windows" in str(c.get("flavor", "")).lower() or str(c.get("path", "")).lower().endswith(".exe")]
        chosen = (linux_candidates or windows_candidates or candidates)[:1]
        if not chosen:
            continue
        raw_path = str(chosen[0].get("path") or "")
        if not raw_path:
            continue
        exe = Path(raw_path)
        if not exe.is_absolute() and base_path:
            exe = base_path / exe
        if not exe.exists():
            continue
        is_windows = bool(windows_candidates) and not linux_candidates
        runner_id = _windows_runner(runners) if is_windows else _native_runner(runners)
        if _add_game(
            store, str(title or exe.stem), "itch", runner_id, exe=exe,
            workdir=game_dir or exe.parent,
            notes=f"itch app ({'Windows' if is_windows else 'Linux'})",
        ):
            count += 1
    return count


# -- Lutris -----------------------------------------------------------------
def _import_lutris(store: Store, runners: list[Any]) -> int:
    lutris_bin = shutil.which("lutris")
    count = 0
    for record in _lutris_records():
        name = str(record.get("name") or "")
        slug = str(record.get("slug") or "")
        if not name or _match_lutris_client(name, slug):
            continue
        target = _resolve_lutris_target(record)
        has_lutris_id = bool(record.get("id"))
        if not target and not (lutris_bin and has_lutris_id):
            continue
        args = str(record.get("args") or "")
        prefix_raw = record.get("prefix") or record.get("directory")
        workdir = expand(str(prefix_raw)) if prefix_raw else (
            target.parent if target else None
        )
        runner_slug = str(record.get("runner") or "").lower()
        wine_config = record.get("wine") or {}

        # Games with a Lutris database ID are handed back to Lutris. This keeps
        # its Proton/Wine prefix, UMU environment and launcher protocol handling
        # intact; EloWineTool only stores the metadata and launch URI. Service
        # games may not expose a local executable at all, so the URI is enough.
        appid: str | None = None
        launch_command: list[str] | None = None
        source_ref: str | None = None
        if lutris_bin:
            uri = (
                f"lutris:rungameid/{record['id']}" if has_lutris_id
                else f"lutris:rungame/{slug}"
            )
            if has_lutris_id or slug:
                launch_command = [lutris_bin, uri]
                source_ref = uri
            runner_id = _handoff_runner(runners, runner_slug, wine_config, target)
            prefix_path = None
            is_rom = False
            notes = (
                f"Lutris app ({runner_slug or 'native'}); launched through Lutris "
                "to preserve its Wine/Proton configuration"
            )
        else:
            if not target:
                continue
            if runner_slug == "steam":
                appid = str(record.get("service_id") or "")
                runner_id = _choose_runner(runners, types=("steam",))
            elif runner_slug in LUTRIS_RUNNER_TYPES:
                runner_id = _choose_runner(runners, hints=(f"{LUTRIS_RUNNER_TYPES[runner_slug]}-system",))
            elif runner_slug == "wine" or target.suffix.lower() == ".exe":
                runner_id = _windows_runner(runners, wine_config.get("version", ""))
            else:
                runner_id = _native_runner(runners)
            prefix_path = expand(str(prefix_raw)) if prefix_raw and runner_id in PREFIX_TYPES else None
            is_rom = runner_slug in LUTRIS_RUNNER_TYPES or runner_slug == "libretro"
            notes = f"Lutris app ({runner_slug or 'native'})"

        game_id = _add_game(
            store, name, "lutris", runner_id,
            rom=target if is_rom else None,
            exe=None if is_rom else target,
            appid=appid, args=args, workdir=workdir,
            notes=notes, launch_command=launch_command, source_ref=source_ref,
        )
        if game_id and prefix_path:
            _link_prefix(store, game_id, name, prefix_path, runner_id)
        if game_id:
            count += 1
    return count
