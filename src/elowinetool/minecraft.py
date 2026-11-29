"""Detection of installed Minecraft Java and Bedrock editions.

This module never installs or downloads anything. It reads metadata from the
official launcher, Prism/MultiMC-family instances, mcpelauncher data, Bedrock
APKs, and Windows Bedrock installs inside Wine prefixes. Detected entries are
turned into ordinary EloWineTool games that launch through the launcher the
user already has installed.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

from .games import make_game
from .models import WINE_TYPES, Runner
from .settings import Settings
from .store import Store
from .utils import EWTError, expand, read_json, run_command, slugify


JAVA_ROOTS = (
    Path("~/.minecraft"),
    Path("~/.local/share/minecraft"),
    Path("~/.var/app/com.mojang.Minecraft/.minecraft"),
    Path("~/.var/app/com.mojang.Minecraft/data/.minecraft"),
)

PRISM_ROOTS = (
    Path("~/.local/share/PrismLauncher/instances"),
    Path("~/.config/PrismLauncher/instances"),
    Path("~/.var/app/org.prismlauncher.PrismLauncher/data/PrismLauncher/instances"),
    Path("~/.local/share/multimc/instances"),
    Path("~/.local/share/MultiMC/instances"),
    Path("~/.config/MultiMC/instances"),
    Path("~/.config/Polymc/instances"),
    Path("~/.var/app/net.multimc.MultiMC/data/MultiMC/instances"),
)

BEDROCK_ON_LINUX_ROOTS = (
    Path("~/.local/share/bedrock-on-linux"),
    Path("~/.var/app/io.github.Wyze3306.BedrockOnLinux/data/bedrock-on-linux"),
)

BEDROCK_DATA_ROOTS = (
    Path("~/.mcpelauncher"),
    Path("~/.mcpelauncher-ui"),
    Path("~/.local/share/mcpelauncher"),
    Path("~/.config/mcpelauncher"),
    Path("~/.var/app/io.mrarm.mcpelauncher/data/mcpelauncher"),
    Path("~/.var/app/io.mrarm.mcpelauncher/.mcpelauncher"),
    Path("~/.local/share/minecraft-bedrock"),
    Path("~/.minecraft-bedrock"),
)

BEDROCK_ON_LINUX_COMMAND = "bedrock-on-linux"

BEDROCK_COMMANDS = (
    ("mcpelauncher-ui-qt", "mcpelauncher UI (Qt)"),
    ("mcpelauncher-ui", "mcpelauncher UI"),
    ("mcpelauncher-client", "mcpelauncher client"),
    ("mcpelauncher", "mcpelauncher"),
    ("minecraft-bedrock", "Minecraft Bedrock launcher"),
    ("bedrock-launcher", "Bedrock launcher"),
    ("minecraftpe", "Minecraft PE"),
)

JAVA_COMMANDS = (
    # Distributions such as Arch ship a wrapper next to the raw launcher and
    # use it in the desktop entry to clear a stale webcache2/CEF_VERSION
    # marker. Prefer that wrapper so EWT launches the same way as the icon.
    ("minecraft-launcher.sh", "Official Minecraft Launcher"),
    ("minecraft-launcher", "Official Minecraft Launcher"),
    ("minecraft", "Minecraft launcher"),
)

PRISM_COMMANDS = (
    ("prismlauncher", "Prism Launcher", "org.prismlauncher.PrismLauncher"),
    ("multimc", "MultiMC", None),
    ("MultiMC", "MultiMC", None),
    ("polymc", "PolyMC", None),
    ("PolyMC", "PolyMC", None),
)

APK_NAME_RE = re.compile(r"minecraft|minecraftpe|com\.mojang\.minecraftpe", re.IGNORECASE)
VERSION_RE = re.compile(r"(\d+(?:\.\d+){1,4})")
_FLATPAK_INSTALLED: dict[str, bool] = {}
_IMPORTED_FIELDS = ("name", "runner_id", "exe", "apk", "rom", "args", "workdir", "notes")


@dataclass
class MinecraftInstallation:
    """One detected Minecraft edition/version."""

    id: str
    name: str
    edition: str
    version: str
    source: str
    path: Path
    runner_id: str | None = None
    exe: Path | None = None
    apk: Path | None = None
    args: str = ""
    workdir: str = ""
    notes: str = ""
    launcher: str = ""
    channel: str = ""

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        for key in ("path", "exe", "apk"):
            if result[key] is not None:
                result[key] = str(result[key])
        return result


def _home_roots(roots: Iterable[Path]) -> list[Path]:
    result: list[Path] = []
    for root in roots:
        path = Path.home() / str(root).lstrip("~/")
        if path not in result:
            result.append(path)
    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        extra = Path(data_home).expanduser() / "minecraft"
        if extra not in result:
            result.append(extra)
    return result


def _configured_paths(settings: Settings | None) -> list[Path]:
    if not settings:
        return []
    return [expand(str(raw)) for raw in (settings.get("extra_minecraft_paths", []) or [])]


def _roots(base: Iterable[Path], settings: Settings | None, children: Iterable[str] = ()) -> list[Path]:
    """Combine standard roots with user-configured Minecraft directories."""
    result = _home_roots(base)
    for extra in _configured_paths(settings):
        candidates = [extra, *(extra / child for child in children)]
        for candidate in candidates:
            if candidate not in result:
                result.append(candidate)
    return result


def _which(names: Iterable[str]) -> tuple[Path | None, str]:
    for name in names:
        found = shutil.which(name)
        if found:
            return Path(found).resolve(), name
    return None, ""


def _flatpak_command(app_id: str) -> Path | None:
    """Return the flatpak binary only when that app is actually installed."""
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return None
    if app_id not in _FLATPAK_INSTALLED:
        try:
            proc = run_command([flatpak, "info", app_id], capture=True, timeout=10)
            installed = proc.returncode == 0
        except EWTError:
            installed = (Path.home() / ".var/app" / app_id).is_dir()
        _FLATPAK_INSTALLED[app_id] = installed
    return Path(flatpak).resolve() if _FLATPAK_INSTALLED[app_id] else None


def _pick_runner(runners: Iterable[Runner], *, ids: Iterable[str] = (), types: Iterable[str] = ()) -> str | None:
    available = [runner for runner in runners if runner.installed and runner.enabled]
    for wanted in ids:
        for runner in available:
            if runner.id == wanted:
                return runner.id
    wanted_types = set(types)
    for runner in available:
        if runner.type in wanted_types:
            return runner.id
    return None


def _version_from_text(text: str) -> str:
    match = VERSION_RE.search(text or "")
    return match.group(1) if match else ""


def _read_ini(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if "=" not in line or line.lstrip().startswith("#"):
                continue
            key, value = line.split("=", 1)
            values[key.strip().lower()] = value.strip()
    except OSError:
        pass
    return values


def _dedupe(entries: Iterable[MinecraftInstallation]) -> list[MinecraftInstallation]:
    result: list[MinecraftInstallation] = []
    seen_ids: set[str] = set()
    seen_paths: set[tuple[str, str]] = set()
    for entry in entries:
        path_key = (entry.edition, str(entry.path.resolve()) if entry.path.exists() else str(entry.path))
        if entry.id in seen_ids or path_key in seen_paths:
            continue
        seen_ids.add(entry.id)
        seen_paths.add(path_key)
        result.append(entry)
    return sorted(result, key=lambda item: (item.edition, item.name.lower(), item.version))


def detect_minecraft(settings: Settings | None = None, runners: Iterable[Runner] | None = None) -> list[MinecraftInstallation]:
    """Return every Minecraft installation found on this machine."""
    runner_list = list(runners or [])
    native_id = _pick_runner(runner_list, ids=("native-linux",), types=("native",))
    wine_id = _pick_runner(runner_list, types=WINE_TYPES)
    lepton_id = _pick_runner(runner_list, types=("lepton",))

    entries: list[MinecraftInstallation] = []
    entries.extend(_official_java(native_id, settings))
    entries.extend(_modded_java(native_id, settings))
    entries.extend(_bedrock_on_linux(native_id, settings))
    apk_entries = _bedrock_apk(settings, lepton_id)
    entries.extend(_bedrock_linux(
        native_id,
        lepton_id,
        [entry.apk or entry.path for entry in apk_entries if entry.source == "android-apk"],
        settings,
    ))
    entries.extend(apk_entries)
    entries.extend(_bedrock_wine(wine_id, settings))
    return _dedupe(entries)


# -- Java Edition ----------------------------------------------------------
def _official_java(native_id: str | None, settings: Settings | None) -> list[MinecraftInstallation]:
    launcher, launcher_name = _which(name for name, _label in JAVA_COMMANDS)
    flatpak = _flatpak_command("com.mojang.Minecraft")
    roots = _roots(JAVA_ROOTS, settings, (".minecraft",))
    if launcher is None and flatpak and any(root.is_dir() for root in roots):
        launcher = flatpak
        launcher_name = "Official Minecraft Launcher (Flatpak)"

    entries: list[MinecraftInstallation] = []
    found_versions = False
    for root in roots:
        versions_root = root / "versions"
        if not versions_root.is_dir():
            continue
        # The launcher keeps each playable version in versions/<id>/<id>.json.
        # Top-level manifests such as version_manifest_v2.json and
        # jre_manifest.json are indexes, not installed game versions.
        manifests = [path for path in versions_root.glob("*/*.json") if path.is_file()]
        for manifest in sorted(manifests):
            data = read_json(manifest, None)
            if not isinstance(data, dict):
                continue
            if not data.get("id"):
                continue
            version = str(data["id"])
            channel = str(data.get("type") or "release")
            if not version:
                continue
            found_versions = True
            suffix = "" if channel == "release" else f" ({channel})"
            notes = f"Java Edition {version}{suffix} detected in {manifest}."
            if launcher:
                notes += " Launching opens the official launcher; select this version there."
            else:
                notes += " Launcher not found; install or enable a Java Edition launcher to play."
            args = "run com.mojang.Minecraft" if launcher_name.endswith("(Flatpak)") else ""
            entries.append(MinecraftInstallation(
                id=slugify(f"minecraft-java-{version}"),
                name=f"Minecraft Java {version}{suffix}",
                edition="Java",
                version=version,
                channel=channel,
                source="official-launcher",
                path=manifest,
                runner_id=native_id,
                exe=launcher,
                args=args,
                workdir=str(root),
                notes=notes,
                launcher=launcher_name or "Official Minecraft Launcher",
            ))

    if not found_versions and launcher:
        version_file = next(
            (root / "launcher" / ".version" for root in roots if (root / "launcher" / ".version").is_file()),
            None,
        )
        version = version_file.read_text(encoding="utf-8", errors="replace").strip() if version_file else ""
        args = "run com.mojang.Minecraft" if launcher_name.endswith("(Flatpak)") else ""
        entries.append(MinecraftInstallation(
            id="minecraft-java-launcher",
            name="Minecraft Java Launcher",
            edition="Java",
            version=version,
            channel="launcher",
            source="official-launcher",
            path=launcher,
            runner_id=native_id,
            exe=launcher,
            args=args,
            workdir=str(Path.home() / ".minecraft"),
            notes="Official Java launcher detected, but no downloaded versions were found yet. Open it to install a version.",
            launcher=launcher_name,
        ))
    return entries


def _modded_java(native_id: str | None, settings: Settings | None) -> list[MinecraftInstallation]:
    launcher, launcher_name, flatpak_id = _modded_launcher(settings)
    if launcher is None:
        return []

    entries: list[MinecraftInstallation] = []
    for root in _roots(
        PRISM_ROOTS,
        settings,
        ("instances", "PrismLauncher/instances", "MultiMC/instances", "Polymc/instances"),
    ):
        if not root.is_dir():
            continue
        for instance_dir in sorted(path for path in root.iterdir() if path.is_dir()):
            pack = read_json(instance_dir / "mmc-pack.json", None)
            if not isinstance(pack, dict):
                continue
            components = pack.get("components") or []
            minecraft_component = next(
                (component for component in components
                 if isinstance(component, dict)
                 and (component.get("uid") == "net.minecraft"
                      or "minecraft" in str(component.get("name", "")).lower())),
                None,
            )
            version = str(minecraft_component.get("version") or "") if minecraft_component else ""
            if not version:
                version = _version_from_text(instance_dir.name)
            config = _read_ini(instance_dir / "instance.cfg")
            display_name = config.get("name") or instance_dir.name
            launch_arg = shlex.quote(instance_dir.name)
            args = f"--launch {launch_arg}"
            if flatpak_id:
                args = f"run {shlex.quote(flatpak_id)} {args}"
            entries.append(MinecraftInstallation(
                id=slugify(f"minecraft-java-{display_name}-{version}"),
                name=f"Minecraft Java {display_name}",
                edition="Java",
                version=version,
                channel="instance",
                source="prism-instance",
                path=instance_dir,
                runner_id=native_id,
                exe=launcher,
                args=args,
                workdir=str(instance_dir.parent),
                notes=f"Java Edition instance from {launcher_name} (Minecraft {version or 'unknown'}).",
                launcher=launcher_name,
            ))
    return entries


def _modded_launcher(settings: Settings | None) -> tuple[Path | None, str, str | None]:
    for command, label, flatpak_id in PRISM_COMMANDS:
        found = shutil.which(command)
        if found:
            return Path(found).resolve(), label, None
    for command, label, flatpak_id in PRISM_COMMANDS:
        if not flatpak_id:
            continue
        found = _flatpak_command(flatpak_id)
        if found:
            roots = _roots(
                PRISM_ROOTS,
                settings,
                ("instances", "PrismLauncher/instances", "MultiMC/instances", "Polymc/instances"),
            )
            if any(root.is_dir() for root in roots):
                return found, f"{label} (Flatpak)", flatpak_id
    return None, "", None


# -- BedrockOnLinux --------------------------------------------------------
def _bedrock_on_linux(native_id: str | None, settings: Settings | None) -> list[MinecraftInstallation]:
    """Detect Windows Store Bedrock builds installed by BedrockOnLinux."""
    launcher, _command = _which((BEDROCK_ON_LINUX_COMMAND,))
    if launcher is None:
        return []
    launcher_name = "BedrockOnLinux"

    roots = _roots(BEDROCK_ON_LINUX_ROOTS, settings)
    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        extra = Path(data_home).expanduser() / "bedrock-on-linux"
        if extra not in roots:
            roots.append(extra)

    entries: list[MinecraftInstallation] = []
    for root in roots:
        config = read_json(root / "settings.json", None)
        if not isinstance(config, dict):
            continue
        current = str(config.get("mc_version") or "")
        game_dir_raw = config.get("game_dir")
        game_dir = Path(expand(str(game_dir_raw))).resolve() if game_dir_raw else None

        builds: list[tuple[str, str, Path]] = []
        games_root = root / "games"
        if games_root.is_dir():
            for edition_dir in sorted(path for path in games_root.iterdir() if path.is_dir()):
                for version_dir in sorted(path for path in edition_dir.iterdir() if path.is_dir()):
                    manifest = read_json(version_dir / ".bedrock-on-linux-install.json", None)
                    version = ""
                    if isinstance(manifest, dict):
                        version = str(manifest.get("version") or "")
                    # Shared support folders such as games/release/etc are not builds.
                    if not version and not re.fullmatch(r"\d+(?:\.\d+){1,4}", version_dir.name):
                        continue
                    version = version or version_dir.name
                    builds.append((version, edition_dir.name, version_dir))
        if not builds and game_dir:
            builds.append((current or game_dir.name, "release", game_dir))

        for version, edition, version_dir in builds:
            selected = (bool(current) and version == current) or (
                game_dir is not None and version_dir.resolve() == game_dir
            )
            suffix = "" if selected else " (not selected)"
            notes = (
                f"Bedrock Edition {version} ({edition}) installed by {launcher_name}. "
                f"Build folder: {version_dir}."
            )
            if selected:
                notes += " This is the selected build; 'bedrock-on-linux play' launches it."
            else:
                notes += " Switch builds in BedrockOnLinux to make this version playable."
            entries.append(MinecraftInstallation(
                id=slugify(f"minecraft-bedrock-bol-{edition}-{version}"),
                name=f"Minecraft Bedrock {version}{suffix}",
                edition="Bedrock",
                version=version,
                channel=edition,
                source="bedrock-on-linux",
                path=version_dir,
                runner_id=native_id if selected else None,
                exe=launcher if selected else None,
                args="play" if selected else "",
                workdir=str(root),
                notes=notes,
                launcher=launcher_name,
            ))
    return entries


# -- Bedrock Edition -------------------------------------------------------
def _bedrock_linux(
    native_id: str | None,
    lepton_id: str | None,
    extra_apks: Iterable[Path] = (),
    settings: Settings | None = None,
) -> list[MinecraftInstallation]:
    launcher, launcher_name = _which(name for name, _label in BEDROCK_COMMANDS)
    flatpak = _flatpak_command("io.mrarm.mcpelauncher")
    roots = _roots(BEDROCK_DATA_ROOTS, settings, (".mcpelauncher", ".mcpelauncher-ui", "minecraft-bedrock"))
    if launcher is None and flatpak:
        launcher = flatpak
        launcher_name = "mcpelauncher (Flatpak)"
    if launcher is None:
        return []

    version, apks = _bedrock_metadata(roots)
    apks = _dedupe_paths([*apks, *extra_apks])
    args = "run io.mrarm.mcpelauncher" if launcher_name.endswith("(Flatpak)") else ""
    entries: list[MinecraftInstallation] = []
    for apk in apks:
        apk_version = _version_from_text(apk.name) or version
        entries.append(MinecraftInstallation(
            id=slugify(f"minecraft-bedrock-{apk_version or apk.stem}"),
            name=f"Minecraft Bedrock {apk_version}".strip(),
            edition="Bedrock",
            version=apk_version,
            channel="release",
            source="mcpelauncher",
            path=apk,
            runner_id=native_id,
            exe=launcher,
            apk=apk if not native_id else None,
            args=args,
            workdir=str(apk.parent),
            notes=f"Bedrock Edition APK {apk.name} launched through {launcher_name}.",
            launcher=launcher_name,
        ))
    if not entries:
        entries.append(MinecraftInstallation(
            id="minecraft-bedrock-launcher",
            name="Minecraft Bedrock Launcher",
            edition="Bedrock",
            version=version,
            channel="launcher",
            source="mcpelauncher",
            path=launcher,
            runner_id=native_id,
            exe=launcher,
            args=args,
            notes=f"{launcher_name} detected; no Bedrock APK or version metadata found yet.",
            launcher=launcher_name,
        ))
    elif lepton_id and not native_id:
        for entry in entries:
            entry.runner_id = lepton_id
            entry.exe = None
            entry.apk = entry.path
    return entries


def _bedrock_metadata(roots: list[Path]) -> tuple[str, list[Path]]:
    version = ""
    apks: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for name in ("version.txt", "build.json", "version.json", "build.id"):
            candidate = root / name
            if candidate.is_file():
                version = version or _version_from_text(candidate.name) or _version_from_text(
                    candidate.read_text(encoding="utf-8", errors="replace")[:4096]
                )
        for path in sorted(_iter_files(root, ".apk", 3)):
            if APK_NAME_RE.search(path.name):
                apks.append(path)
    return version, _dedupe_paths(apks)


def _iter_files(root: Path, suffix: str, max_depth: int) -> Iterable[Path]:
    """Yield files with a given suffix without walking the whole tree."""
    if not root.is_dir() or max_depth < 1:
        return
    for directory, dirnames, filenames in os.walk(root):
        current = Path(directory)
        if len(current.relative_to(root).parts) >= max_depth:
            dirnames[:] = []
        for filename in filenames:
            if filename.lower().endswith(suffix):
                yield current / filename


def _dedupe_paths(paths: Iterable[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        key = str(path.resolve()) if path.exists() else str(path)
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def _bedrock_apk(settings: Settings | None, lepton_id: str | None) -> list[MinecraftInstallation]:
    directories: list[Path] = []
    if settings:
        directories.extend(expand(str(raw)) for raw in (settings.get("extra_apk_paths", []) or []))
    directories.extend(_configured_paths(settings))
    directories.extend([
        Path.home() / "Downloads",
        Path.home() / "Games",
        Path.home() / "Android",
        *_home_roots(BEDROCK_DATA_ROOTS),
    ])
    entries: list[MinecraftInstallation] = []
    seen: set[str] = set()
    for directory in directories:
        if not directory.is_dir():
            continue
        for apk in sorted(_iter_files(directory, ".apk", 2)):
            if not APK_NAME_RE.search(apk.name):
                continue
            key = str(apk.resolve())
            if key in seen:
                continue
            seen.add(key)
            version = _version_from_text(apk.name)
            entries.append(MinecraftInstallation(
                id=slugify(f"minecraft-bedrock-apk-{version or apk.stem}"),
                name=f"Minecraft Bedrock {version}".strip(),
                edition="Bedrock",
                version=version,
                channel="release",
                source="android-apk",
                path=apk,
                runner_id=lepton_id,
                apk=apk,
                workdir=str(apk.parent),
                notes="Bedrock Edition APK; available to Lepton when that runner is installed.",
                launcher="Lepton" if lepton_id else "",
            ))
    return entries


def _bedrock_wine(wine_id: str | None, settings: Settings | None) -> list[MinecraftInstallation]:
    roots: list[Path] = _roots(
        (Path("~/.wine"), Path("~/Games")),
        settings,
        (".wine", "Games"),
    )
    bottles = Path.home() / ".local/share/bottles/bottles"
    if bottles.is_dir():
        roots.extend(sorted(child for child in bottles.iterdir() if child.is_dir()))
    compatdata = Path.home() / ".local/share/Steam/steamapps/compatdata"
    if compatdata.is_dir():
        roots.extend(sorted(child / "pfx" for child in compatdata.iterdir() if (child / "pfx").is_dir()))

    entries: list[MinecraftInstallation] = []
    seen: set[str] = set()
    for root in roots:
        for path in _find_windows_bedrock(root):
            key = str(path.resolve())
            if key in seen:
                continue
            seen.add(key)
            version = _version_from_text(path.parent.name) or _version_from_text(root.name)
            entries.append(MinecraftInstallation(
                id=slugify(f"minecraft-bedrock-wine-{version or path.parent.name}"),
                name=f"Minecraft Bedrock {version}".strip(),
                edition="Bedrock",
                version=version,
                channel="release",
                source="windows-wine",
                path=path,
                runner_id=wine_id,
                exe=path,
                workdir=str(path.parent),
                notes="Windows Bedrock Edition installed inside a Wine prefix.",
                launcher="Wine",
            ))
    return entries


def _find_windows_bedrock(root: Path, max_depth: int = 8) -> list[Path]:
    if not root.is_dir():
        return []
    results: list[Path] = []
    for current, directories, files in os.walk(root):
        depth = len(Path(current).relative_to(root).parts)
        if depth >= max_depth:
            directories[:] = []
            continue
        directories[:] = [name for name in directories if name.lower() not in {"cache", "temp", "tmp", "logs"}]
        for name in files:
            lowered = name.lower()
            if lowered in {"minecraft.windows.exe", "minecraft.exe"}:
                candidate = Path(current) / name
                if "windowsapps" in str(candidate).lower() or lowered == "minecraft.windows.exe":
                    results.append(candidate)
    return results


# -- Library import --------------------------------------------------------
def _existing_game(store: Store, entry: MinecraftInstallation) -> dict[str, Any] | None:
    # Do not match on the launcher executable: every Java version shares it.
    # The installation path (manifest, instance, APK or prefix EXE) is unique.
    targets = {str(path) for path in (entry.path, entry.apk) if path}
    for game in store.games().values():
        if game.get("source") != "minecraft":
            continue
        if targets & {str(game.get(key) or "") for key in ("exe", "rom", "apk", "minecraft_path")}:
            return game
        if entry.id == game.get("minecraft_id"):
            return game
    return None


def import_minecraft(store: Store, settings: Settings | None, runners: Iterable[Runner] | None) -> tuple[int, int]:
    """Import detected Minecraft editions into the game library.

    Returns (created, updated). Entries without a usable runner are reported by
    ``ewt minecraft list`` but are not added as launchable games. Existing
    entries keep user edits unless the field still matches the last import.
    """
    created = updated = 0
    with store.transaction():
        for entry in detect_minecraft(settings, runners):
            if not entry.runner_id:
                continue
            fresh: dict[str, Any] = {
                "name": entry.name,
                "runner_id": entry.runner_id,
                "exe": str(entry.exe) if entry.exe else None,
                "apk": str(entry.apk) if entry.apk else None,
                "rom": None,
                "args": entry.args,
                "workdir": entry.workdir,
                "source": "minecraft",
                "notes": entry.notes,
                "minecraft_id": entry.id,
                "minecraft_edition": entry.edition,
                "minecraft_version": entry.version,
                "minecraft_source": entry.source,
                "minecraft_path": str(entry.path),
            }
            imported = {field: fresh[field] for field in _IMPORTED_FIELDS}
            existing = _existing_game(store, entry)
            if existing:
                changes: dict[str, Any] = {
                    key: value for key, value in fresh.items()
                    if key.startswith("minecraft_") or key == "source"
                }
                previous = existing.get("minecraft_imported") or {}
                for field, value in imported.items():
                    if field in previous:
                        unchanged = existing.get(field) == previous[field]
                    else:
                        unchanged = existing.get(field) in (None, "")
                    if unchanged:
                        changes[field] = value
                changes["minecraft_imported"] = imported
                store.update_game(existing["id"], changes)
                updated += 1
                continue
            game = make_game(**fresh)
            game["id"] = store.unique_id(entry.id, store.games())
            game["minecraft_imported"] = imported
            store.add_game(game)
            created += 1
    return created, updated
