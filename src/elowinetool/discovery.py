"""Auto-discovery of Wine, Proton, Steam tools, emulators, Lepton and helper tools."""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Iterable

from .catalog import merge_catalog
from .models import Runner
from .paths import Paths
from .settings import Settings
from .utils import (
    EWTError,
    expand,
    find_steam_roots,
    first_line,
    now_iso,
    parse_vdf,
    read_json,
    run_command,
    slugify,
    steam_libraries,
    which_all,
    write_json,
)


CORE_NAMES: dict[str, tuple[str, str]] = {
    "azahar": ("Azahar (3DS)", "Nintendo 3DS"),
    "mednafen_pce": ("Beetle PCE", "PC Engine"),
    "mednafen_pce_fast": ("Beetle PCE Fast", "PC Engine"),
    "mednafen_psx": ("Beetle PSX", "PlayStation"),
    "mednafen_psx_hw": ("Beetle PSX HW", "PlayStation"),
    "mednafen_supergrafx": ("Beetle SuperGrafx", "PC Engine"),
    "blastem": ("BlastEm", "Genesis / Mega Drive"),
    "bsnes": ("bsnes", "SNES"),
    "bsnes_hd_beta": ("bsnes-hd beta", "SNES"),
    "desmume": ("DeSmuME", "Nintendo DS"),
    "dolphin": ("Dolphin", "GameCube / Wii"),
    "dosbox_pure": ("DOSBox Pure", "DOS / Windows 9x games"),
    "fbneo": ("FBNeo", "Arcade"),
    "flycast": ("Flycast", "Dreamcast"),
    "freej2me_plus": ("FreeJ2ME+", "Java ME"),
    "gambatte": ("Gambatte", "Game Boy Color"),
    "genesis_plus_gx": ("Genesis Plus GX", "Genesis / Mega Drive"),
    "kronos": ("Kronos", "Saturn"),
    "pcsx2": ("LRPS2", "PlayStation 2"),
    "mame": ("MAME", "Arcade"),
    "mame2003_plus": ("MAME 2003-Plus", "Arcade"),
    "melonds": ("melonDS", "Nintendo DS"),
    "mesen": ("Mesen", "NES"),
    "mesen-s": ("Mesen-S", "SNES"),
    "mgba": ("mGBA", "Game Boy Advance"),
    "mupen64plus_next": ("Mupen64Plus-Next", "Nintendo 64"),
    "nestopia": ("Nestopia UE", "NES"),
    "parallel_n64": ("Parallel-N64", "Nintendo 64"),
    "picodrive": ("PicoDrive", "Genesis / 32X / Saturn"),
    "play": ("Play!", "PlayStation"),
    "ppsspp": ("PPSSPP", "PSP"),
    "sameboy": ("SameBoy", "Game Boy"),
    "scummvm": ("ScummVM", "Point-and-click adventures"),
    "snes9x": ("Snes9x", "SNES"),
    "yabause": ("Yabause", "Saturn"),
}

# (directory-name token, runner type, display label)
WINE_FLAVORS = (
    ("caffe", "caffe", "Caffe"),
    ("vaniglia", "vaniglia", "Vaniglia"),
    ("lutris", "lutris-wine", "Lutris Wine"),
    ("protosoda", "protosoda", "ProtoSoda"),
    ("soda", "soda", "Soda"),
    ("wine-ge", "wine-ge", "Wine-GE"),
    ("wine-staging", "wine-staging", "Wine Staging"),
)

DISCOVERY_CACHE_VERSION = 10


TOOL_NAMES = (
    "wine", "wine64", "wineserver", "wineboot", "winecfg", "winetricks",
    "protontricks", "protontricks-launch", "umu-run", "gamemoderun",
    "mangohud", "vkbasalt", "gamescope", "retroarch", "dosbox",
    "bottles", "bottles-cli", "lutris", "heroic", "itch", "umu", "steam",
    "steamtinkerlaunch", "luxtorpeda", "dolphin-emu", "ppsspp", "PPSSPPSDL",
    "ruffle", "chromium", "google-chrome", "firefox", "waydroid", "waydroid-extras",
)


class Discovery:
    def __init__(self, settings: Settings, paths: Paths):
        self.settings = settings
        self.paths = paths

    # -- public API ----------------------------------------------------
    def runners(self, refresh: bool = False) -> list[Runner]:
        cache_file = self.paths.cache_dir / "runners.json"
        cached = read_json(cache_file, None)
        cache_current = isinstance(cached, dict) and cached.get("cache_version") == DISCOVERY_CACHE_VERSION
        if not refresh and cache_current:
            runners = [Runner.from_dict(item) for item in cached.get("runners", [])]
            # Built-in runners must survive an older cache from a previous version.
            known_ids = {runner.id for runner in runners}
            for builtin in self._builtin_runners():
                if builtin.id not in known_ids:
                    runners.insert(0, builtin)
                    known_ids.add(builtin.id)
            disabled = set(self.settings.get("disabled_runners", []) or [])
            for runner in runners:
                # Catalog-only entries stay disabled until they are installed.
                runner.enabled = runner.installed and runner.id not in disabled
            if runners:
                return runners
        return self.scan()

    def tools(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for name in TOOL_NAMES:
            found = shutil.which(name)
            if found:
                result[name] = str(Path(found).resolve())
        for runner in self.runners():
            if runner.type == "lepton" and runner.installed and runner.binary.is_file():
                result.setdefault("lepton", str(runner.binary))
        return result

    def collect_installed(self) -> list[Runner]:
        """Collect installed runners without merging the catalog or writing anything."""
        runners: list[Runner] = []
        seen: set[str] = set()
        seen_paths: set[str] = set()

        def add(runner: Runner) -> None:
            key = str(runner.binary.resolve()) if runner.binary.exists() else str(runner.binary)
            if key in seen_paths:
                return
            if runner.id in seen:
                runner.id = self._unique_id(runner.id, seen)
            seen.add(runner.id)
            seen_paths.add(key)
            runners.append(runner)

        for runner in self._builtin_runners():
            add(runner)
        for runner in self._wine_runners():
            add(runner)
        for runner in self._proton_runners():
            add(runner)
        for runner in self._lepton_runners():
            add(runner)
        for runner in self._waydroid_runners():
            add(runner)
        for runner in self._steam_tool_runners():
            add(runner)
        for runner in self._retroarch_runners():
            add(runner)
        for runner in self._emulator_runners():
            add(runner)
        for runner in self._browser_runners():
            add(runner)
        return runners

    def scan(self) -> list[Runner]:
        runners = merge_catalog(self.collect_installed())
        disabled = set(self.settings.get("disabled_runners", []) or [])
        for runner in runners:
            runner.enabled = runner.installed and runner.id not in disabled
        self.settings.set("discovery.last_scan", now_iso())
        self.settings.save()
        self._save_cache(self.paths.cache_dir / "runners.json", runners)
        return runners

    @staticmethod
    def _unique_id(base: str, seen: set[str]) -> str:
        if base not in seen:
            return base
        index = 2
        while f"{base}-{index}" in seen:
            index += 1
        return f"{base}-{index}"

    def _save_cache(self, cache_file: Path, runners: list[Runner]) -> None:
        write_json(cache_file, {
            "cache_version": DISCOVERY_CACHE_VERSION,
            "scanned_at": now_iso(),
            "runners": [runner.to_dict() for runner in runners],
        })

    # -- Built-in runners ----------------------------------------------
    def _builtin_runners(self) -> Iterable[Runner]:
        """Runners that need no installation: Steam by app ID and direct Linux binaries."""
        steam_binary = shutil.which("steam")
        if not steam_binary:
            for candidate in (
                Path.home() / ".steam/steam/steam",
                Path.home() / ".local/share/Steam/steam",
            ):
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    steam_binary = str(candidate)
                    break
        if steam_binary and Path(steam_binary).is_file():
            yield Runner(
                id="steam-client",
                name="Steam client",
                type="steam",
                binary=Path(steam_binary).resolve(),
                version="",
                source="built-in",
                notes="Launches installed Steam games by app ID (steam://rungameid/<id>).",
            )
        env_binary = shutil.which("env") or "/usr/bin/env"
        if Path(env_binary).is_file():
            yield Runner(
                id="native-linux",
                name="Native Linux",
                type="native",
                binary=Path(env_binary).resolve(),
                source="built-in",
                notes="Runs Linux executables directly, without Wine or Proton.",
            )

    # -- Wine ----------------------------------------------------------
    def _wine_runners(self) -> Iterable[Runner]:
        candidates: list[tuple[Path, str | None]] = []
        for binary in which_all("wine"):
            candidates.append((binary, None))
        for raw in self.settings.get("extra_wine_paths", []) or []:
            candidates.extend((path, None) for path in self._expand_candidates(raw, "wine"))
        for root in (
            Path.home() / ".local/share/lutris/runners/wine",
            Path.home() / ".var/app/net.lutris.Lutris/data/lutris/runners/wine",
            Path.home() / ".local/share/bottles/runners",
            Path.home() / ".var/app/com.usebottles.bottles/data/bottles/runners",
        ):
            if root.is_dir():
                for child in sorted(root.iterdir()):
                    for sub in ("bin/wine", "files/bin/wine", "dist/bin/wine"):
                        candidate = child / sub
                        if candidate.is_file():
                            candidates.append((candidate, child.name))
                            break
        heroic_config = Path.home() / ".config/heroic/config.json"
        if heroic_config.is_file():
            try:
                config = json.loads(heroic_config.read_text(encoding="utf-8", errors="replace"))
                for raw in config.get("defaultSettings", {}).get("customWinePaths", []) or []:
                    candidates.extend((path, None) for path in self._expand_candidates(raw, "wine"))
            except (OSError, ValueError):
                pass

        seen_binaries: set[Path] = set()
        for binary, folder_hint in candidates:
            binary = binary.resolve()
            if binary in seen_binaries:
                continue
            if not binary.is_file() or not os.access(binary, os.X_OK):
                continue
            seen_binaries.add(binary)
            version = self._wine_version(binary)
            folder = self._wine_root_name(binary, folder_hint)
            system_wine = shutil.which("wine")
            if system_wine and binary == Path(system_wine).resolve():
                runner_id = "wine-system"
                name = "System Wine"
                source = "system"
                runner_type = "wine"
            else:
                runner_type, name = self._wine_flavor(folder)
                if runner_type == "wine":
                    runner_id = "wine-" + slugify(f"{folder}-{version}")
                else:
                    runner_id = slugify(name)
                source = str(binary.parent)
            server = binary.with_name("wineserver")
            yield Runner(
                id=runner_id,
                name=name,
                type=runner_type,
                binary=binary,
                version=version,
                source=source,
                directory=binary.parent,
                wineserver=server if server.is_file() else None,
            )

    @staticmethod
    def _wine_version(binary: Path) -> str:
        # Wine build directories often ship a VERSION file; reading it avoids
        # spawning one process per discovered binary on every refresh.
        for candidate in (
            binary.parent / "VERSION",
            binary.parent.parent / "VERSION",
            binary.parent.parent / "version",
        ):
            if candidate.is_file():
                try:
                    version = first_line(candidate.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    version = ""
                if version:
                    return version
        try:
            proc = run_command([binary, "--version"], capture=True, timeout=8)
            return first_line(proc.stdout or proc.stderr) or "unknown"
        except EWTError:
            return "unknown"

    @staticmethod
    def _wine_root_name(binary: Path, hint: str | None = None) -> str:
        """Find the runner directory name even when Wine lives under files/bin."""
        if hint:
            return hint
        if binary.parent.name == "bin":
            root = binary.parent.parent
            if root.name in {"files", "dist"}:
                root = root.parent
            if any((root / sub).is_file() for sub in ("bin/wine", "files/bin/wine", "dist/bin/wine")):
                return root.name
        return binary.parent.parent.name or binary.name

    @staticmethod
    def _wine_flavor(folder_name: str) -> tuple[str, str]:
        """Map a runner directory to its explicit type and display name."""
        lowered = folder_name.lower()
        for token, runner_type, label in WINE_FLAVORS:
            if token not in lowered:
                continue
            version = re.sub(rf"^{re.escape(token)}[-_ ]*", "", lowered).strip("-_ ")
            return runner_type, f"{label} {version}" if version else label
        return "wine", folder_name

    @staticmethod
    def _expand_candidates(raw: str, kind: str) -> list[Path]:
        path = expand(raw)
        results: list[Path] = []
        if path.is_file():
            results.append(path)
        elif path.is_dir():
            for sub in ("bin/wine", "wine", "files/bin/wine", "dist/bin/wine"):
                candidate = path / sub
                if candidate.is_file():
                    results.append(candidate)
            if kind == "proton" and (path / "proton").is_file():
                results.append(path)
        elif "*" in str(path) or "?" in str(path):
            for match in sorted(glob.glob(str(path))):
                candidate = Path(match)
                if candidate.is_file() and (kind != "proton" or candidate.name == "proton"):
                    results.append(candidate)
                elif candidate.is_dir():
                    for sub in ("bin/wine", "wine", "files/bin/wine", "dist/bin/wine"):
                        child = candidate / sub
                        if child.is_file():
                            results.append(child)
                    if kind == "proton" and (candidate / "proton").is_file():
                        results.append(candidate)
        return results

    # -- Proton / GE-Proton --------------------------------------------
    def _proton_runners(self) -> Iterable[Runner]:
        roots = find_steam_roots()
        directories: list[Path] = []
        for library in steam_libraries(roots):
            common = library / "steamapps" / "common"
            if common.is_dir():
                directories.extend(sorted(child for child in common.iterdir() if child.is_dir()))
            for root in (library / "compatibilitytools.d",):
                if root.is_dir():
                    directories.extend(sorted(child for child in root.iterdir() if child.is_dir()))
        for root in roots:
            compat = root / "compatibilitytools.d"
            if compat.is_dir():
                directories.extend(sorted(child for child in compat.iterdir() if child.is_dir()))
        compat_system = Path("/usr/share/steam/compatibilitytools.d")
        if compat_system.is_dir():
            directories.extend(sorted(child for child in compat_system.iterdir() if child.is_dir()))
        for raw in self.settings.get("extra_proton_paths", []) or []:
            path = expand(raw)
            if path.is_dir() and (path / "proton").is_file():
                directories.append(path)
            elif path.is_dir():
                directories.extend(sorted(child for child in path.iterdir() if child.is_dir()))

        seen_dirs: set[str] = set()
        for directory in directories:
            script = directory / "proton"
            if not script.is_file() or not os.access(script, os.X_OK):
                continue
            key = str(directory.resolve())
            if key in seen_dirs:
                continue
            seen_dirs.add(key)
            version = first_line((directory / "version").read_text(encoding="utf-8", errors="replace")) if (directory / "version").is_file() else ""
            name = directory.name
            manifest = directory / "toolmanifest.vdf"
            if manifest.is_file():
                try:
                    display = parse_vdf(manifest).get("manifest", {}).get("compattool", {}).get("displayname")
                    if display:
                        name = str(display)
                except (OSError, ValueError):
                    pass
            lowered = f"{name} {directory.name}".lower()
            runner_type = "proton-ge" if "ge-proton" in lowered or "proton-ge" in lowered else "proton"
            if "experimental" in lowered and "experimental" not in name.lower():
                name = f"{name} (Experimental)"
            if runner_type == "proton-ge" and version:
                match = re.search(r"(GE-Proton[\w.-]*)", version, re.IGNORECASE)
                name = match.group(1) if match else version
            runner_id = slugify(name) if runner_type == "proton-ge" else slugify(directory.name)
            if not version:
                version = "unknown"
            files_dir = directory / "files"
            wine_bin = files_dir / "bin" / "wine"
            if not wine_bin.is_file():
                wine_bin = directory / "dist" / "bin" / "wine"
            server = files_dir / "bin" / "wineserver"
            if not server.is_file():
                server = directory / "dist" / "bin" / "wineserver"
            yield Runner(
                id=runner_id,
                name=name,
                type=runner_type,
                binary=script,
                version=version.replace(" ", "-"),
                source=key,
                directory=directory,
                wineserver=server if server.is_file() else None,
                notes=f"Wine binary: {wine_bin}" if wine_bin.is_file() else "",
            )

    # -- Lepton --------------------------------------------------------
    def _lepton_runners(self) -> Iterable[Runner]:
        for library in steam_libraries():
            for candidate in (
                library / "steamapps/common/Lepton/lepton",
                library / "steamapps/common/Lepton/fauxdroid",
            ):
                if not candidate.is_file() or not os.access(candidate, os.X_OK):
                    continue
                root = candidate.parent
                version_file = root / "version.txt"
                version = (
                    first_line(version_file.read_text(encoding="utf-8", errors="replace"))
                    if version_file.is_file() else ""
                )
                yield Runner(
                    id="lepton-steam" if candidate.name == "lepton" else "lepton-fauxdroid",
                    name="Lepton" if candidate.name == "lepton" else "Lepton (fauxdroid)",
                    type="lepton",
                    binary=candidate.resolve(),
                    version=version,
                    source=str(root),
                    directory=root,
                    notes="Android games via Lepton/Waydroid. ARM64-only; set STEAM_COMPAT_INSTALL_PATH to the APK folder.",
                )

    # -- Waydroid -----------------------------------------------------
    def _waydroid_runners(self) -> Iterable[Runner]:
        binary = shutil.which("waydroid")
        if not binary:
            return
        path = Path(binary).resolve()
        version = ""
        try:
            proc = run_command([path, "--version"], timeout=10)
            if proc.returncode == 0:
                version = first_line(proc.stdout or proc.stderr or "")
        except Exception:
            version = ""
        notes = "Android apps in a Waydroid LXC container"
        if shutil.which("waydroid-extras"):
            notes += "; libndk ARM translation is available"
        notes += ". APKs are installed into Waydroid and launched by package ID."
        yield Runner(
            id="waydroid-system",
            name="Waydroid",
            type="waydroid",
            binary=path,
            version=version,
            source="system",
            notes=notes,
        )

    # -- Steam compatibility tools ------------------------------------
    def _steam_tool_runners(self) -> Iterable[Runner]:
        compat_roots = (
            Path("/usr/share/steam/compatibilitytools.d"),
            Path.home() / ".steam/steam/compatibilitytools.d",
            Path.home() / ".local/share/Steam/compatibilitytools.d",
        )
        for root in compat_roots:
            if not root.is_dir():
                continue
            for directory in sorted(root.iterdir()):
                script = directory / "luxtorpeda.sh"
                if not directory.is_dir() or not script.is_file():
                    continue
                version_file = directory / "version"
                version = first_line(version_file.read_text(encoding="utf-8", errors="replace")) if version_file.is_file() else ""
                yield Runner(
                    id="luxtorpeda-system",
                    name="Luxtorpeda",
                    type="luxtorpeda",
                    binary=script.resolve(),
                    version=version,
                    source=str(directory),
                    directory=directory,
                    notes="Steam compatibility tool that replaces Windows games with native Linux engines.",
                )
        for binary in which_all("steamtinkerlaunch"):
            binary = binary.resolve()
            yield Runner(
                id="steamtinkerlaunch-system",
                name="SteamTinkerLaunch",
                type="steamtinkerlaunch",
                binary=binary,
                version=self._tool_version(binary),
                source="system",
                directory=binary.parent,
                notes="Steam wrapper/compatibility tool with per-game Proton, mods and launch options.",
            )

    # -- Standalone emulators -----------------------------------------
    def _emulator_runners(self) -> Iterable[Runner]:
        # (runner type, candidate commands, label, note, version arguments)
        specs = (
            ("dolphin", ("dolphin-emu",), "Dolphin", "GameCube / Wii ISOs and WADs", ("--version",)),
            ("ppsspp", ("PPSSPPSDL", "ppsspp"), "PPSSPP", "PSP ISO/CSO/PBP images", ("--version",)),
            ("scummvm", ("scummvm",), "ScummVM", "classic point-and-click adventure games", ("--version",)),
            ("dosbox", ("dosbox",), "DOSBox", "DOS games and batch files", ("-version",)),
            ("ruffle", ("ruffle",), "Ruffle", "Adobe Flash SWF games", ("--version",)),
        )
        for runner_type, commands, label, note, version_args in specs:
            binary = next((found for command in commands for found in which_all(command)), None)
            if binary is None:
                continue
            binary = binary.resolve()
            yield Runner(
                id=f"{runner_type}-system",
                name=label,
                type=runner_type,
                binary=binary,
                version=self._tool_version(binary, version_args),
                source="system",
                directory=binary.parent,
                notes=f"Standalone emulator for {note}.",
            )

    def _browser_runners(self) -> Iterable[Runner]:
        """Browsers that can launch saved HTML/Unity web games in app mode."""
        commands = (
            ("chromium", "Chromium"),
            ("google-chrome", "Google Chrome"),
            ("chrome", "Chrome"),
            ("firefox", "Firefox"),
        )
        for command, label in commands:
            binary = next(iter(which_all(command)), None)
            if binary is None:
                continue
            binary = binary.resolve()
            yield Runner(
                id=f"browser-{command}-system",
                name=label,
                type="browser",
                binary=binary,
                version=self._tool_version(binary),
                source="system",
                directory=binary.parent,
                notes="Browser runner for locally saved HTML and Unity web games.",
            )

    @staticmethod
    def _tool_version(binary: Path, args: tuple[str, ...] = ("--version",)) -> str:
        try:
            proc = run_command([binary, *args], capture=True, timeout=8)
            return first_line(proc.stdout or proc.stderr) or ""
        except EWTError:
            return ""

    # -- RetroArch -----------------------------------------------------
    def _retroarch_runners(self) -> Iterable[Runner]:
        binaries = which_all("retroarch")
        if not binaries:
            return
        binary = binaries[0].resolve()
        cores = self._cores()
        try:
            proc = run_command([binary, "--version"], capture=True, timeout=8)
            version_line = next(
                (line.strip() for line in (proc.stdout or "").splitlines() if line.strip().startswith("Version:")),
                "unknown",
            )
            parts = version_line.split(":", 1)[1].strip().split()
            version = parts[0] if parts else "unknown"
        except (EWTError, IndexError):
            version = "unknown"
        yield Runner(
            id="retroarch-system",
            name="RetroArch",
            type="retroarch",
            binary=binary,
            version=version,
            source="system",
            directory=binary.parent,
            cores=cores,
            notes=f"{len(cores)} libretro cores detected",
        )

    @staticmethod
    def _cores() -> list[dict[str, Any]]:
        directories = [
            Path.home() / ".config/retroarch/cores",
            Path.home() / ".local/share/retroarch/cores",
            Path("/usr/lib/retroarch/cores"),
            Path("/usr/lib/libretro"),
            Path("/usr/local/lib/libretro"),
            Path("/opt/retroarch/cores"),
        ]
        cores: list[dict[str, Any]] = []
        seen: set[str] = set()
        for directory in directories:
            if not directory.is_dir():
                continue
            for core_file in sorted(directory.glob("*_libretro.so")):
                stem = core_file.name.removesuffix("_libretro.so")
                if stem in seen:
                    continue
                seen.add(stem)
                label, system = CORE_NAMES.get(stem, (stem.replace("_", " ").title(), "unknown"))
                cores.append({
                    "id": stem,
                    "name": label,
                    "system": system,
                    "path": str(core_file.resolve()),
                })
        return cores
