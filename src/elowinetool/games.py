"""Game library imports and helpers."""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path
from typing import Any, Iterable

from .models import PREFIX_TYPES, Runner
from .settings import Settings
from .store import Store
from .utils import (
    EWTError,
    apk_package_id,
    appmanifests,
    expand,
    is_tool_app,
    now_iso,
    parse_vdf,
    slugify,
    steam_libraries,
)


IGNORED_EXE_NAMES = {
    "unins000.exe", "uninstall.exe", "setup.exe", "update.exe", "updater.exe",
    "dxwebsetup.exe", "vcredist_x86.exe", "vcredist_x64.exe", "dotnetfx.exe",
    "wineboot.exe", "regedit.exe", "cmd.exe", "autorun.exe", "install.exe",
    "uninst.exe", "win.com", "command.com", "arj.exe",
    "unitycrashhandler64.exe", "unitycrashhandler32.exe", "crashhandler.exe",
}

# RetroArch core IDs for ROM extensions. None means the file can be imported
# but no core can be guessed reliably.
RETRO_ROM_EXTENSIONS = {
    ".nes": "mesen", ".gba": "mgba", ".gb": "sameboy", ".gbc": "sameboy",
    ".smc": "snes9x", ".sfc": "snes9x", ".zip": None, ".7z": None,
    ".gen": "genesis_plus_gx", ".md": "genesis_plus_gx", ".bin": None,
    ".cue": "mednafen_psx", ".chd": "mednafen_psx", ".iso": None,
    ".n64": "mupen64plus_next", ".z64": "mupen64plus_next", ".v64": "mupen64plus_next",
    ".nds": "melonds", ".psp": "ppsspp", ".elf": "ppsspp",
    ".mame": "mame", ".fba": "fbneo", ".scummvm": "scummvm",
    ".jar": "freej2me_plus", ".jad": "freej2me_plus",
}

# Formats handled by standalone runners instead of RetroArch cores.
STANDALONE_ROM_EXTENSIONS = {
    ".swf": "ruffle",
    ".htm": "browser", ".html": "browser",
}

DOS_EXTENSIONS = {".exe", ".bat", ".com"}
DOS_SKIP_DIRS = {
    "src", "source", "sources", "install", "installer", "installation",
    "windows", "system", "system32", "drivers", "disk1", "disk2", "disk3",
    "patterns", "credits", "util", "utils", "tools", "arj",
}
DOS_SKIP_BAT_NAMES = {
    "autoexec.bat", "config.sys", "mem.bat", "x.bat", "test.bat", "make.bat",
    "unpack.bat", "flags.bat", "flags2.bat", "1.bat",
}
DOS_PREFERRED_BATS = {
    "runme.bat", "start.bat", "play.bat", "game.bat", "go.bat", "lemmings.bat",
}
DOC_FILE_STEMS = {
    "readme", "license", "copying", "notes", "changelog", "changes",
    "todo", "install", "credits", "about", "authors",
}

# Backwards-compatible public map; import_roms uses the more specific maps above.
ROM_EXTENSIONS = {
    **RETRO_ROM_EXTENSIONS,
    **STANDALONE_ROM_EXTENSIONS,
    ".exe": "dosbox", ".bat": "dosbox", ".com": "dosbox",
}


def make_game(
    name: str,
    runner_id: str | None = None,
    exe: str | None = None,
    source: str = "manual",
    **kwargs: Any,
) -> dict[str, Any]:
    game: dict[str, Any] = {
        "id": slugify(name),
        "name": name,
        "runner_id": runner_id,
        "exe": exe,
        "args": "",
        "workdir": "",
        "prefix_id": None,
        "core_id": None,
        "rom": None,
        "apk": None,
        "lepton_context": None,
        "waydroid_package": None,
        "env": {},
        "wrappers": {},
        "launch_command": None,
        "launch_via_steam": False,
        "use_protontricks": False,
        "metadata_only": False,
        "installed": True,
        "fixes": [],
        "source": source,
        "notes": "",
        "created_at": now_iso(),
    }
    game.update(kwargs)
    return game


def is_game_installed(game: dict[str, Any] | None) -> bool:
    """Whether a game is locally installed; older records default to installed."""
    raw = (game or {}).get("installed", True)
    if isinstance(raw, str):
        return raw.strip().lower() not in {"0", "false", "no", "off", ""}
    return raw is not False


def pick_runner(runners: list[Runner], settings: Settings) -> str | None:
    usable = [runner for runner in runners if runner.installed and runner.enabled]
    configured = settings.get("default_runner_id")
    if configured and any(r.id == configured for r in usable):
        return configured
    for runner in usable:
        if runner.type == "proton-ge":
            return runner.id
    for wanted in ("proton-experimental", "wine-system"):
        if any(r.id == wanted for r in usable):
            return wanted
    for runner in usable:
        if runner.type in PREFIX_TYPES:
            return runner.id
    return None


def ensure_game_prefix(
    game: dict[str, Any], store: Store, settings: Settings, runners: list[Runner]
) -> dict[str, Any] | None:
    """Create a lightweight prefix record on first launch; Wine/Proton does the heavy work."""
    runner = next((r for r in runners if r.id == game.get("runner_id")), None)
    if not runner or runner.type not in PREFIX_TYPES | {"lepton"}:
        return None
    prefix = store.get_prefix(game.get("prefix_id")) if game.get("prefix_id") else None
    if prefix:
        return prefix
    prefix_name = f"{game['name']} prefix"
    prefix_id = f"{game.get('id') or slugify(game['name'])}-prefix"
    existing = store.get_prefix(prefix_id)
    if existing and existing.get("runner_id") == runner.id:
        game["prefix_id"] = existing["id"]
        store.update_game(game["id"], {"prefix_id": existing["id"]})
        return existing
    prefix = {
        "id": prefix_id,
        "name": prefix_name,
        "path": str(expand(settings.get("prefixes_dir")) / prefix_id),
        "arch": "win64",
        "runner_id": runner.id,
        "notes": f"Auto-created for {game['name']}",
    }
    new_id = store.add_prefix(prefix)
    store.update_game(game["id"], {"prefix_id": new_id})
    return store.get_prefix(new_id)


NATIVE_IGNORED_NAMES = {
    "crashhandler", "updater", "update", "setup", "install", "uninstall",
    "workshop", "uploader", "benchmark", "server", "editor", "debug",
}


def _is_native_executable(path: Path) -> bool:
    """ELF binaries and shell launchers, but not shared libraries or data files."""
    if not path.is_file() or not os.access(path, os.X_OK):
        return False
    lowered = path.name.lower()
    if lowered in IGNORED_EXE_NAMES or lowered.startswith("lib") and ".so" in lowered:
        return False
    try:
        with path.open("rb") as handle:
            header = handle.read(4)
    except OSError:
        return False
    return header == b"\x7fELF" or header[:2] == b"#!"


def _native_score(path: Path, install_path: Path, name: str, appid: str) -> float:
    relative = path.relative_to(install_path)
    lowered = str(relative).lower()
    compact = {slugify(name).replace("-", ""), slugify(install_path.name).replace("-", ""), appid}
    score = 0.0
    if any(token and token in path.stem.lower() for token in compact):
        score += 100
    if any(word in lowered for word in NATIVE_IGNORED_NAMES):
        score -= 50
    machine = platform.machine().lower()
    if "arm64" in lowered or "aarch64" in lowered:
        score += 20 if "arm" in machine or "aarch" in machine else -20
    elif "x64" in lowered or "amd64" in lowered or "x86_64" in lowered:
        score += 20 if "x86_64" in machine or "amd64" in machine else -20
    score -= 10 * (len(relative.parts) - 1)
    try:
        score += min(path.stat().st_size / 1_000_000, 20)
    except OSError:
        pass
    return score


def _iter_files(root: Path, suffixes: set[str] | None, max_depth: int):
    """Yield matching files without walking deeper than ``max_depth``."""
    if max_depth < 1:
        return
    for dirpath, dirnames, filenames in os.walk(root):
        directory = Path(dirpath)
        depth = len(directory.relative_to(root).parts)
        if depth >= max_depth:
            dirnames[:] = []
        for filename in filenames:
            path = directory / filename
            if suffixes is not None and path.suffix.lower() not in suffixes:
                continue
            yield path


def find_native_executable(install_path: Path, name: str, appid: str) -> Path | None:
    """Best-effort detection of a game's Linux launcher (for reference only)."""
    candidates: list[Path] = []
    for path in _iter_files(install_path, None, 4):
        if _is_native_executable(path):
            candidates.append(path)
    if not candidates:
        return None
    return sorted(
        candidates,
        key=lambda path: (-_native_score(path, install_path, name, appid), len(path.parts), str(path)),
    )[0]


def find_windows_executable(install_path: Path) -> Path | None:
    """Find a single plausible Windows launcher, including nested ones.

    Some Steam titles (for example RPG Maker games) keep their only `.exe` in
    a subfolder. Ambiguous installs with several nested executables stay on the
    Steam-client handoff instead of guessing.
    """
    try:
        top_level = [
            path for path in install_path.iterdir()
            if path.is_file()
            and path.suffix.lower() == ".exe"
            and path.name.lower() not in IGNORED_EXE_NAMES
        ]
    except OSError:
        top_level = []
    if top_level:
        return top_level[0] if len(top_level) == 1 else None
    candidates: list[Path] = []
    for path in _iter_files(install_path, {".exe"}, 3):
        if not path.is_file() or path.name.lower() in IGNORED_EXE_NAMES:
            continue
        candidates.append(path)
    if not candidates:
        return None
    nested = sorted(candidates, key=lambda path: (len(path.relative_to(install_path).parts), str(path)))
    return nested[0] if len(nested) == 1 else None


def _link_steam_compat_prefix(
    store: Store,
    game_id: str,
    name: str,
    appid: str,
    runner_id: str | None,
    manifest: Path,
    runners: list[Runner],
) -> None:
    """Reuse Steam's Proton prefix when one exists for this app ID."""
    if not runner_id or not any(
        runner.id == runner_id and runner.type in PREFIX_TYPES for runner in runners
    ):
        return
    game = store.get_game(game_id)
    if not game or game.get("prefix_id"):
        return
    compat = manifest.parent / "compatdata" / appid
    if not (compat / "pfx").is_dir():
        return
    prefix_id = f"{game_id}-steam-prefix"
    prefix = {
        "id": prefix_id,
        "name": f"{name} (Steam Proton prefix)",
        "path": str(compat),
        "arch": "win64",
        "runner_id": runner_id,
        "external": True,
        "notes": "Reused from Steam compatdata to preserve existing Proton settings",
    }
    if store.get_prefix(prefix_id):
        store.update_prefix(prefix_id, prefix)
    else:
        store.add_prefix(prefix)
    store.update_game(game_id, {"prefix_id": prefix_id})


def import_steam(store: Store, settings: Settings, runners: list[Runner]) -> tuple[int, int]:
    """Import installed Steam games. Returns (created, updated)."""
    created = updated = 0
    runner_id = pick_runner(runners, settings)
    steam_runner = next((r for r in runners if r.type == "steam"), None)
    native_runner = next((r for r in runners if r.type == "native"), None)
    by_appid = {
        str(game.get("steam_appid") or ""): game
        for game in store.games().values() if game.get("steam_appid")
    }
    handoff_runners = {
        runner.id for runner in (steam_runner, native_runner) if runner is not None
    }
    with store.transaction():
        for manifest in appmanifests(steam_libraries()):
            try:
                data = parse_vdf(manifest)
            except (OSError, ValueError, RecursionError):
                continue
            app = data.get("AppState") or data.get("appstate") or {}
            appid = str(app.get("appid", ""))
            name = str(app.get("name", ""))
            installdir = str(app.get("installdir", ""))
            if not name or not installdir or not appid or is_tool_app(name, appid):
                continue
            install_path = manifest.parent / "common" / installdir
            if not install_path.is_dir():
                continue
            windows_exe_path = find_windows_executable(install_path)
            windows_exe = str(windows_exe_path) if windows_exe_path else None
            native_exe = find_native_executable(install_path, name, appid) if not windows_exe else None
            # Native Steam titles (and titles like Yume Nikki without a top-level
            # launcher) are launched through the Steam client by app ID.
            use_steam = not windows_exe
            if use_steam and not (steam_runner or native_runner and native_exe):
                continue
            chosen_runner = (
                runner_id if not use_steam
                else steam_runner.id if steam_runner
                else native_runner.id if native_runner and native_exe
                else None
            )
            reference_exe = windows_exe or (str(native_exe) if native_exe else None)
            notes = (
                "Imported from Steam (Windows executable)"
                if not use_steam else
                "Imported from Steam (native/Linux title; launched via Steam)"
                if steam_runner else
                "Imported from Steam (native/Linux title)"
            )
            existing = by_appid.get(appid)
            if existing:
                changes: dict[str, Any] = {
                    "name": name, "launch_via_steam": True, "installed": True,
                }
                if reference_exe and not existing.get("exe"):
                    changes["exe"] = reference_exe
                # Correct entries previously misclassified as Steam/native handoffs
                # once a real Windows executable is found.
                if (
                    chosen_runner
                    and chosen_runner != existing.get("runner_id")
                    and reference_exe
                    and existing.get("runner_id") in handoff_runners
                ):
                    changes["runner_id"] = chosen_runner
                    changes["notes"] = notes
                store.update_game(existing["id"], changes)
                _link_steam_compat_prefix(
                    store, existing["id"], name, appid, chosen_runner, manifest, runners
                )
                updated += 1
                continue
            game = make_game(
                name,
                runner_id=chosen_runner,
                exe=reference_exe,
                source="steam",
                steam_appid=appid,
                launch_via_steam=True,
                notes=notes,
                workdir=str(install_path),
            )
            game_id = store.add_game(game)
            by_appid[appid] = game
            _link_steam_compat_prefix(store, game_id, name, appid, chosen_runner, manifest, runners)
            created += 1
    return created, updated


def scan_directory(
    directory: str | Path,
    suffixes: set[str] | None = None,
    max_depth: int = 3,
) -> list[Path]:
    root = expand(directory)
    if not root.is_dir():
        raise EWTError(f"Directory not found: {root}")
    suffixes = suffixes or {".exe"}
    results: list[Path] = []
    for path in _iter_files(root, suffixes, max_depth):
        if not path.is_file():
            continue
        if path.name.lower() in IGNORED_EXE_NAMES:
            continue
        results.append(path)
    return sorted(results)


def _warn_missing_directory(path: Path, strict: bool) -> None:
    if strict:
        raise EWTError(f"Directory not found: {path}")
    print(f"warning: skipping missing directory: {path}", file=sys.stderr)


def scan_for_games(directory: str | Path, store: Store, settings: Settings, runners: list[Runner]) -> int:
    created = 0
    runner_id = pick_runner(runners, settings)
    known_exe = {str(g.get("exe") or "") for g in store.games().values()}
    with store.transaction():
        for exe in scan_directory(directory, {".exe"}):
            key = str(exe)
            if key in known_exe:
                continue
            name = exe.parent.name if exe.name.lower() == exe.parent.name.lower() else exe.stem
            store.add_game(make_game(name, runner_id=runner_id, exe=key, source="scan"))
            known_exe.add(key)
            created += 1
    return created


def import_apks(
    store: Store,
    settings: Settings,
    runners: list[Runner],
    directories: Iterable[str | Path] | None = None,
    strict: bool = False,
) -> int:
    runner = next(
        (r for r in runners if r.type == "waydroid" and r.installed and r.enabled),
        None,
    ) or next((r for r in runners if r.type == "lepton" and r.installed and r.enabled), None)
    if not runner:
        raise EWTError("No Android APK runner found (Waydroid or Lepton)")
    paths = list(directories) if directories else list(settings.get("extra_apk_paths", []) or [])
    downloads = Path.home() / "Downloads"
    if not any(expand(path).resolve() == downloads.resolve() for path in paths):
        paths.append(downloads)
    known_paths = {str(g.get("apk") or "") for g in store.games().values()}
    known_packages = {str(g.get("waydroid_package") or "") for g in store.games().values()}
    created = 0
    with store.transaction():
        for directory in paths:
            root = expand(directory)
            if not root.is_dir():
                _warn_missing_directory(root, strict)
                continue
            for apk in scan_directory(root, {".apk"}, max_depth=2):
                key = str(apk)
                package = apk_package_id(apk)
                if key in known_paths or (package and package in known_packages):
                    continue
                store.add_game(make_game(
                    apk.stem,
                    runner_id=runner.id,
                    apk=key,
                    source="apk",
                    waydroid_package=package,
                    notes=f"Android game for {runner.name}",
                ))
                known_paths.add(key)
                if package:
                    known_packages.add(package)
                created += 1
    return created


def _is_ps2_path(path: Path) -> bool:
    return any(
        "ps2" in part.lower() or "playstation2" in part.lower() or "playstation 2" in part.lower()
        for part in path.parts
    )


def _retro_core_id(path: Path, available: set[str]) -> str | None:
    suffix = path.suffix.lower()
    if suffix in {".cue", ".chd", ".iso"} and _is_ps2_path(path):
        return "pcsx2" if "pcsx2" in available else None
    core_id = RETRO_ROM_EXTENSIONS.get(suffix)
    return core_id if core_id is None or core_id in available else None


def _dos_skip(path: Path, root: Path) -> bool:
    try:
        parts = path.relative_to(root).parts[:-1]
    except ValueError:
        parts = path.parts[:-1]
    return any(part.lower() in DOS_SKIP_DIRS for part in parts)


def _dos_group_dir(path: Path) -> Path:
    """Group loose DOS executables in a Games folder as one game each."""
    parent = path.parent
    if parent.name.lower() in {"games", "dos", "roms"}:
        return parent / path.stem
    return parent


def _choose_dos_entrypoint(files: list[Path], group: Path) -> Path | None:
    preferred = next((path for path in files if path.name.lower() in DOS_PREFERRED_BATS), None)
    if preferred:
        return preferred
    group_name = slugify(group.name).replace("-", "")
    for path in files:
        if path.suffix.lower() not in {".exe", ".com"}:
            continue
        stem = slugify(path.stem).replace("-", "")
        if stem and (stem in group_name or group_name in stem):
            return path
    executables = [path for path in files if path.suffix.lower() in {".exe", ".com"}]
    if executables:
        return executables[0]
    batches = [path for path in files if path.name.lower() not in DOS_SKIP_BAT_NAMES]
    return batches[0] if batches else None


def _dos_game_name(group: Path, target: Path) -> str:
    return target.stem if group != target.parent else group.name


def _dos_entries(root: Path, max_depth: int = 7) -> list[tuple[Path, Path]]:
    groups: dict[Path, list[Path]] = {}
    for path in scan_directory(root, DOS_EXTENSIONS, max_depth=max_depth):
        if _dos_skip(path, root):
            continue
        if path.suffix.lower() == ".bat" and path.name.lower() in DOS_SKIP_BAT_NAMES:
            continue
        group = _dos_group_dir(path)
        groups.setdefault(group, []).append(path)
    entries: list[tuple[Path, Path]] = []
    for group, files in sorted(groups.items()):
        target = _choose_dos_entrypoint(files, group)
        if target:
            entries.append((group, target))
    return entries


def import_roms(
    store: Store,
    settings: Settings,
    runners: list[Runner],
    directories: Iterable[str | Path] | None = None,
    strict: bool = False,
) -> int:
    retro = next((r for r in runners if r.type == "retroarch" and r.installed and r.enabled), None)
    standalone: dict[str, Runner] = {}
    for runner in runners:
        if runner.installed and runner.enabled and runner.type in {"ruffle", "browser", "dosbox"}:
            standalone.setdefault(runner.type, runner)

    paths = list(directories) if directories else list(settings.get("extra_rom_paths", []) or [])
    extensions = set(RETRO_ROM_EXTENSIONS) | set(STANDALONE_ROM_EXTENSIONS)
    available = {str(core["id"]) for core in retro.cores} if retro else set()
    known_rom = {str(g.get("rom") or "") for g in store.games().values()}
    known_exe = {str(g.get("exe") or "") for g in store.games().values()}
    seen_files: set[str] = set()
    created = 0

    with store.transaction():
        for directory in paths:
            root = expand(directory)
            if not root.is_dir():
                _warn_missing_directory(root, strict)
                continue
            for rom in scan_directory(root, extensions, max_depth=4):
                suffix = rom.suffix.lower()
                if rom.stem.lower() in DOC_FILE_STEMS:
                    continue
                if suffix == ".bin":
                    # Disc images need their cue sheet, which is imported instead.
                    continue
                key = str(rom)
                if key in seen_files or key in known_rom:
                    continue
                seen_files.add(key)

                if suffix in STANDALONE_ROM_EXTENSIONS:
                    runner_type = STANDALONE_ROM_EXTENSIONS[suffix]
                    chosen = standalone.get(runner_type)
                    if not chosen:
                        continue
                    notes = (
                        "Flash game opened with Ruffle" if runner_type == "ruffle"
                        else "Saved web game opened in browser app mode"
                    )
                    game = make_game(
                        rom.stem, runner_id=chosen.id, rom=key, source="rom", notes=notes,
                    )
                else:
                    if not retro:
                        continue
                    core_id = _retro_core_id(rom, available)
                    game = make_game(
                        rom.stem, runner_id=retro.id, rom=key, core_id=core_id,
                        source="rom", notes="Select a RetroArch core if none is set",
                    )
                store.add_game(game)
                known_rom.add(key)
                created += 1

            dosbox = standalone.get("dosbox")
            if not dosbox:
                continue
            for group, target in _dos_entries(root):
                key = str(target)
                if key in seen_files or key in known_exe:
                    continue
                seen_files.add(key)
                game = make_game(
                    _dos_game_name(group, target), runner_id=dosbox.id, exe=key,
                    workdir=str(target.parent), source="dos",
                    notes="DOS game detected; adjust workdir/args if needed",
                )
                store.add_game(game)
                known_exe.add(key)
                created += 1
    return created
